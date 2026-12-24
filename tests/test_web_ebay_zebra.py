"""Pages web : téléphone Zebra (réseau local, signal), photos et annonces eBay."""

import io
import json
import zipfile
from pathlib import Path

import pytest

import outils  # noqa: E402
from stock import atelier, services, zebra
from stock.ebay import annonces, compte

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64 + b"\xff\xd9"
ZEBRA = {"REMOTE_ADDR": "192.168.1.42"}


@pytest.fixture(autouse=True)
def zebra_vierge():
    zebra.oublier()
    yield
    zebra.oublier()


@pytest.fixture
def piece(conn):
    lot = services.lot_par_code(conn, services.creer_lot(conn, "Ali", "Fournisseur A", "2026-12-01", 10))
    crees, _ = services.ajouter_macs(conn, "Ali", lot, ["C02XK1ABJG5H"], "MacBook Pro 13 2017 A1708")
    atelier.mettre_a_jour_mac(conn, "Ali", services.mac_par_code(conn, crees[0]), {"reference": "A1708"})
    mac = services.mac_par_code(conn, crees[0])
    ecran = conn.execute("SELECT id FROM categories WHERE code = 'ECR'").fetchone()["id"]
    outils.diagnostiquer(conn, "Ali", mac, {ecran: ("ok", None)})
    code = outils.demonter(conn, "Ali", services.mac_par_code(conn, crees[0]), [{"categorie_id": ecran}])[0]
    conn.commit()
    return code


# --------------------------------------------------------------------------
# Zebra
# --------------------------------------------------------------------------

@pytest.mark.parametrize("adresse", ["8.8.8.8", "2001:4860:4860::8888"])
def test_internet_refuse(client, adresse):
    r = client.get("/scan", environ_base={"REMOTE_ADDR": adresse})
    assert r.status_code == 403
    assert "Réseau local uniquement" in r.get_data(as_text=True)


@pytest.mark.parametrize("adresse", ["127.0.0.1", "192.168.1.42", "10.0.0.7", "172.16.4.2", "100.101.102.103",
                                     "fe80::1", "::ffff:192.168.1.42"])
def test_reseau_local_accepte(client, adresse):
    assert client.get("/api/statut", environ_base={"REMOTE_ADDR": adresse}).status_code == 200


def test_signal_du_telephone(client):
    assert client.get("/api/etat").get_json()["zebra"]["texte"] == "aucun contact"
    client.get("/api/statut")                      # le PC lui-même ne compte pas
    assert not zebra.etat()["connecte"]
    r = client.get("/api/statut", environ_base=ZEBRA)
    assert r.get_json()["ok"] is True
    e = zebra.etat()
    assert e["connecte"] and e["adresse"] == "192.168.1.42"
    assert client.get("/api/etat").get_json()["zebra"]["classe"] == "ok"


def test_page_scan_du_telephone(client):
    html = client.get("/scan", environ_base=ZEBRA).get_data(as_text=True)
    assert 'inputmode="none"' in html
    assert "/api/statut" in html
    assert zebra.etat()["connecte"]


def test_page_reglages_zebra(client):
    html = client.get("/parametres/zebra").get_data(as_text=True)
    assert "localport=8765" in html
    assert "DataWedge" in html


# --------------------------------------------------------------------------
# Photos
# --------------------------------------------------------------------------

def test_photos_depuis_le_zebra(client, conn, piece, app):
    r = client.post(f"/pieces/{piece}/photos", environ_base=ZEBRA, headers={"X-Requested-With": "fetch"},
                    data={"photos": [(io.BytesIO(JPEG), "a.jpg"), (io.BytesIO(JPEG), "b.jpg"),
                                     (io.BytesIO(b"\x89PNG\r\n\x1a\n"), "c.png")]},
                    content_type="multipart/form-data")
    d = r.get_json()
    assert r.status_code == 200 and d["ok"] and d["total"] == 2
    assert "1 fichier(s) refusé(s)" in d["message"]
    assert zebra.etat()["connecte"]                 # l'envoi de photos compte comme un signal

    p = services.piece_par_code(conn, piece)
    liste = annonces.photos(conn, p["id"])
    assert [ph["ordre"] for ph in liste] == [1, 2]
    with client.get(f"/photos/{liste[0]['id']}") as r:
        assert r.status_code == 200 and r.mimetype == "image/jpeg" and r.data == JPEG

    archive = zipfile.ZipFile(io.BytesIO(client.get("/sauvegarde").data))
    assert sum(n.startswith("photos/") for n in archive.namelist()) == 2

    fichier = Path(app.config["DOSSIER_DONNEES"]) / "photos" / liste[0]["fichier"]
    assert fichier.is_file()
    client.post(f"/photos/{liste[0]['id']}/supprimer")
    assert not fichier.exists()
    assert len(annonces.photos(conn, p["id"])) == 1


def test_photo_refusee_si_pas_jpeg(client, piece):
    r = client.post(f"/pieces/{piece}/photos", headers={"Accept": "application/json"},
                    data={"photos": [(io.BytesIO(b"GIF89a"), "x.gif")]}, content_type="multipart/form-data")
    assert r.status_code == 400 and not r.get_json()["ok"]


# --------------------------------------------------------------------------
# eBay
# --------------------------------------------------------------------------

def test_reglages_ebay_secret_garde_et_chiffre(client, conn):
    client.post("/parametres/ebay", data={"ebay_client_id": "MonApp-PRD", "ebay_client_secret": "SECRET-123",
                                          "ebay_runame": "Mon-RuName", "ebay_environnement": "production"})
    client.post("/parametres/ebay", data={"ebay_client_id": "MonApp-PRD", "ebay_client_secret": "",
                                          "ebay_runame": "Mon-RuName", "ebay_environnement": "production",
                                          "ebay_tva": ""})
    r = compte.reglages(conn)
    assert r["ebay_client_secret"] == "SECRET-123"   # champ vide : secret conservé
    assert r["ebay_tva"] == ""
    brut = conn.execute("SELECT valeur FROM parametres WHERE cle = 'ebay_client_secret'").fetchone()["valeur"]
    assert "SECRET-123" not in brut
    html = client.get("/parametres/ebay").get_data(as_text=True)
    assert "SECRET-123" not in html                   # jamais réaffiché
    assert compte.etat(conn)["texte"] == "à connecter"

    r = client.get("/ebay/connexion")
    assert r.status_code == 302 and r.location.startswith("https://auth.ebay.com/oauth2/authorize?")


def test_connexion_sans_identifiants(client):
    r = client.get("/ebay/connexion", follow_redirects=True)
    assert "Client ID" in r.get_data(as_text=True)


def test_hub_et_editeur_d_annonce(client, conn, piece):
    produit = services.piece_par_code(conn, piece)["produit_code"]
    html = client.get("/ebay").get_data(as_text=True)
    assert produit in html and "1. Sans annonce" in html     # une annonce par produit (quantité)

    html = client.get(f"/pieces/{piece}/ebay").get_data(as_text=True)
    assert "Apple MacBook Pro" in html and "31569" in html

    aspects = client.get(f"/api/ebay/aspects?piece={piece}&categorie=31569").get_json()
    assert aspects["ok"] is False                     # eBay pas configuré : caractéristiques de base
    valeurs = {a["nom"]: a["valeur"] for a in aspects["aspects"]}
    assert valeurs["Marque"] == "Apple" and valeurs["Marque compatible"] == "Pour Apple"

    r = client.post(f"/pieces/{piece}/ebay", data={
        "action": "enregistrer", "titre": "Écran d'origine Apple MacBook Pro 13 2017", "prix": "49,90",
        "etat": "USED_EXCELLENT", "categorie_id": "31569", "categorie_nom": "Ecrans/panneaux LCD portable",
        "description": "<p>Écran</p>", "aspect_nom": ["Marque", "Type"], "aspect_valeur": ["Apple", "Écran complet"]})
    assert r.status_code == 302
    a = annonces.annonce_de(conn, services.piece_par_code(conn, piece)["id"])
    assert a["statut"] == "brouillon" and a["prix"] == "49.90"
    assert json.loads(a["aspects"]) == {"Marque": ["Apple"], "Type": ["Écran complet"]}
    assert "Préparées, pas encore sur eBay" in client.get("/ebay?onglet=brouillons").get_data(as_text=True)

    # Publier sans compte connecté : refus clair, rien n'est cassé.
    r = client.post(f"/pieces/{piece}/ebay", data={"action": "publier", "titre": a["titre"], "prix": "49,90",
                                                    "etat": "USED_EXCELLENT", "categorie_id": "31569"},
                    follow_redirects=True)
    assert "il manque" in r.get_data(as_text=True)


def test_titre_trop_long_refuse(client, conn, piece):
    r = client.post(f"/pieces/{piece}/ebay", data={"action": "enregistrer", "titre": "x" * 81},
                    follow_redirects=True)
    assert "Titre trop long" in r.get_data(as_text=True)
    assert annonces.annonce_de(conn, services.piece_par_code(conn, piece)["id"]) is None


def test_colonne_ebay_dans_la_liste_des_pieces(client, conn, piece):
    html = client.get("/pieces").get_data(as_text=True)
    assert piece in html and services.piece_par_code(conn, piece)["produit_code"] in html
