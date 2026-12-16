"""Mode démonstration : données fictives à part, base réelle intouchable, eBay coupé, remise à zéro."""

import hashlib

import pytest
from test_ebay import JPEG, configurer, ebay  # noqa: F401 - fixture eBay partagée
from test_interface import PAGES, actions

from stock import create_app, db, demo, etiquettes, photos, produits, services
from stock.ebay import client as client_ebay
from stock.ebay import ebay_manager, produits_ebay
from stock.ebay.client import ErreurEbay


def application(dossier, demo_=True):
    app = create_app(dossier, port=8775, demo=demo_)
    app.config["TESTING"] = True
    return app


def navigateur(app):
    c = app.test_client()
    c.set_cookie("operateur", "Test")
    return c


def empreinte(chemin):
    return hashlib.sha256(chemin.read_bytes()).hexdigest()


@pytest.fixture
def app_demo(tmp_path):
    return application(tmp_path / "donnees")


@pytest.fixture
def base_demo(app_demo):
    c = db.connecter(app_demo.config["CHEMIN_DB"])
    yield c
    c.close()


def test_dossier_a_part_et_jeu_fictif(tmp_path, app_demo, base_demo):
    # Le dossier réel n'est même pas créé : tout est dans « donnees-DEMO ».
    assert app_demo.config["DOSSIER_DONNEES"] == tmp_path / "donnees-DEMO"
    assert not (tmp_path / "donnees").exists()
    assert app_demo.config["DEMO"] and demo.est_demo(base_demo)
    c = base_demo
    compte = {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("lots", "macs", "pieces", "produits", "bacs", "annonces", "photos", "ebay_ventes", "frais_lots")}
    assert compte["lots"] == 2 and compte["macs"] == 12 and compte["bacs"] == 4 and compte["ebay_ventes"] >= 3
    assert compte["pieces"] > 20 and compte["produits"] > 5 and compte["annonces"] == compte["produits"]
    # Tout est marqué fictif et numéroté à part du vrai stock.
    assert {r[0] for r in c.execute("SELECT nom FROM fournisseurs")} == {demo.FOURNISSEUR}
    assert all(r[0].startswith("LOT-9") for r in c.execute("SELECT code FROM lots"))
    assert all(r[0].startswith("MAC-9") for r in c.execute("SELECT code FROM macs"))
    assert all(r[0].startswith("P-9") for r in c.execute("SELECT code FROM pieces"))
    assert all(r[0].startswith("PR-9") for r in c.execute("SELECT code FROM produits"))
    assert all(r[0].endswith(("-91", "-92")) for r in c.execute("SELECT code FROM bacs"))
    assert all(r[0].startswith("DEMO-") for r in c.execute("SELECT commande_id FROM ebay_ventes"))
    # Les étapes du parcours sont toutes représentées : à diagnostiquer, démontés, rangés, à ranger, réservés, vendus.
    statuts_macs = {r[0] for r in c.execute("SELECT statut FROM macs")}
    assert {"a_diagnostiquer", "demonte"} <= statuts_macs
    statuts = {r[0] for r in c.execute("SELECT statut FROM pieces")}
    assert {"en_stock", "reservee", "vendue"} <= statuts
    assert c.execute("SELECT COUNT(*) FROM pieces WHERE statut = 'en_stock' AND bac_id IS NULL").fetchone()[0] > 0
    assert c.execute("SELECT COUNT(*) FROM pieces WHERE bac_id IS NOT NULL").fetchone()[0] > 0
    # Aucune annonce n'est « en ligne » : ce ne sont que des brouillons.
    assert {r[0] for r in c.execute("SELECT DISTINCT statut FROM annonces")} == {"brouillon"}
    # Les photos sont des images dessinées, présentes sur le disque.
    for (fichier,) in c.execute("SELECT fichier FROM photos"):
        assert (app_demo.config["DOSSIER_DONNEES"] / "photos" / fichier).read_bytes().startswith(b"\xff\xd8\xff")
    # Base Apple et types de pièces non touchés.
    assert c.execute("SELECT COUNT(*) FROM apple_modeles").fetchone()[0] > 40
    assert c.execute("SELECT COUNT(*) FROM apple_infos").fetchone()[0] == 0
    # Impression automatique coupée par défaut dans la démonstration.
    assert services.parametres(c)["impression_auto"] == "0"


def test_rouvrir_ne_recree_pas(tmp_path, app_demo, base_demo):
    services.creer_lot(base_demo, "Test", "Autre fournisseur", "2026-12-01")
    base_demo.commit()
    application(tmp_path / "donnees")
    assert base_demo.execute("SELECT COUNT(*) FROM lots").fetchone()[0] == 3


def test_refuse_une_base_reelle(tmp_path):
    # Une vraie base (avec des données) dont le dossier se termine par -DEMO : jamais ouverte en démonstration.
    reelle = create_app(tmp_path / "stock-DEMO", port=8765)
    c = db.connecter(reelle.config["CHEMIN_DB"])
    services.creer_lot(c, "Ali", "Vrai fournisseur", "2026-12-01")
    c.commit()
    c.close()
    avant = empreinte(reelle.config["CHEMIN_DB"])
    with pytest.raises(demo.ErreurDemo, match="données réelles"):
        create_app(tmp_path / "stock-DEMO", port=8775, demo=True)
    # Refus en lecture seule : la vraie base n'a pas changé d'un octet.
    assert empreinte(reelle.config["CHEMIN_DB"]) == avant
    c = db.connecter(reelle.config["CHEMIN_DB"])
    assert not demo.est_demo(c) and c.execute("SELECT COUNT(*) FROM lots").fetchone()[0] == 1
    c.close()


def test_base_reelle_lue_seulement_pour_le_format_des_etiquettes(tmp_path):
    reelle = create_app(tmp_path / "donnees", port=8765)
    c = db.connecter(reelle.config["CHEMIN_DB"])
    services.enregistrer_parametres(c, {"dymo_gauche_largeur_mm": "89", "dymo_imprimante": "DYMO LabelWriter 450 Twin Turbo",
                                        "impression_auto": "1", "ebay_client_id": "VRAI-ID"})
    services.creer_lot(c, "Ali", "Vrai fournisseur", "2026-12-01")
    c.commit()
    c.close()
    fichiers = {p.name: empreinte(p) for p in (tmp_path / "donnees").iterdir() if p.is_file()}
    app = application(tmp_path / "donnees")
    d = db.connecter(app.config["CHEMIN_DB"])
    p = services.parametres(d)
    assert p["dymo_gauche_largeur_mm"] == "89" and p["dymo_imprimante"] == "DYMO LabelWriter 450 Twin Turbo"
    assert p["impression_auto"] == "0"          # la démonstration n'imprime pas d'elle-même
    assert p.get("ebay_client_id", "") == ""    # rien d'eBay n'est repris
    assert {r[0] for r in d.execute("SELECT nom FROM fournisseurs")} == {demo.FOURNISSEUR}
    d.close()
    # Les fichiers de la vraie base n'ont pas changé d'un octet.
    assert {p.name: empreinte(p) for p in (tmp_path / "donnees").iterdir() if p.is_file() and p.name in fichiers} == fichiers


def test_ebay_coupe(app_demo, base_demo, ebay, monkeypatch):  # noqa: F811 - fixture
    # Même avec un compte configuré (ici fictif) et un faux eBay prêt à répondre : aucune requête ne part.
    configurer(base_demo, connecte=True)
    pr = produits.produit_par_code(base_demo, base_demo.execute(
        "SELECT pr.code FROM produits pr JOIN annonces a ON a.produit_id = pr.id WHERE a.prix IS NOT NULL LIMIT 1").fetchone()[0])
    (app_demo.config["DOSSIER_DONNEES"] / "photos" / "x.jpg").write_bytes(JPEG)
    photos.ajouter(base_demo, "x.jpg", produit_id=pr["id"])
    base_demo.commit()
    with pytest.raises(ErreurEbay, match="Mode démonstration"):
        produits_ebay.publier(base_demo, "Test", produits.produit_par_code(base_demo, pr["code"]),
                              app_demo.config["DOSSIER_DONNEES"] / "photos")
    with pytest.raises(ErreurEbay, match="Mode démonstration"):
        client_ebay.envoyer("GET", "https://api.ebay.com/sell/inventory/v1/offer", {})
    assert ebay.appels == []

    # Les actions qui iraient chercher le vrai compte sont refusées avant même d'arriver à la page.
    def interdit(*_a, **_k):
        raise AssertionError("EBAY MANAGER ne doit pas être lu en démonstration")
    monkeypatch.setattr(ebay_manager, "importer", interdit)
    nav = navigateur(app_demo)
    for methode, url in (("post", "/ebay/reprendre"), ("get", "/ebay/connexion"), ("post", "/ebay/code"),
                         ("post", "/ebay/synchroniser"), ("post", "/parametres/ebay")):
        r = getattr(nav, methode)(url, data={"ebay_client_id": "VRAI-ID"} if methode == "post" else None)
        assert r.status_code == 302 and r.headers["Location"].endswith("/parametres/ebay"), url
    assert services.parametres(base_demo).get("ebay_client_id") == "MonApp-PRD"
    # Atelier d'annonces : les modifications sont gardées, la publication est refusée d'emblée.
    r = nav.post("/ebay/revue", data={"action": "publier", "publier": [pr["code"]], "lignes": [pr["code"]]},
                 follow_redirects=True)
    assert "Vos modifications sont enregistrées" in r.get_data(as_text=True)
    page = nav.get("/parametres/ebay").get_data(as_text=True)
    assert "eBay est désactivé" in page
    assert "désactivé (démo)" in page
    assert ebay.appels == []


def test_etiquettes_marquees_demo(app_demo, base_demo, tmp_path):
    code = base_demo.execute("SELECT code FROM pieces WHERE statut = 'en_stock' LIMIT 1").fetchone()[0]
    e = etiquettes.etiquette_pour(base_demo, code)
    assert e.titre.startswith("DÉMO · ")
    assert etiquettes.etiquette_pour(base_demo, "TEST-GAUCHE").titre.startswith("DÉMO · ")
    nav = navigateur(app_demo)
    r = nav.get(f"/etiquettes/apercu?codes={code}")  # page d'étiquettes seule (sans le bandeau du logiciel)
    assert r.status_code == 200 and "DÉMO · " in r.get_data(as_text=True)
    r = nav.get(f"/etiquettes/zpl?codes={code}")
    assert r.status_code == 200 and "DÉMO · " in r.get_data(as_text=True)
    # Image envoyée à la DYMO : « DÉMO » dessiné même quand le nom de la pièce est masqué.
    from PIL import Image, ImageChops
    avec = etiquettes.image(e, 600, 300, mode="qr", avec_nom=False)
    sans = etiquettes.image(etiquettes.Etiquette(e.code, "Ventilateur", e.lignes), 600, 300, mode="qr", avec_nom=False)
    assert ImageChops.difference(avec.convert("L"), sans.convert("L")).getbbox() is not None
    assert isinstance(avec, Image.Image)
    # Hors démonstration : jamais de mention DÉMO.
    reelle = create_app(tmp_path / "reel", port=8765)
    c = db.connecter(reelle.config["CHEMIN_DB"])
    assert not etiquettes.etiquette_pour(c, "TEST-GAUCHE").titre.startswith("DÉMO")
    c.close()


def test_bandeau_sur_toutes_les_pages(app_demo, base_demo):
    nav = navigateur(app_demo)
    accueil = nav.get("/").get_data(as_text=True)
    urls = PAGES + [url for _, url, *_ in actions(accueil)]
    exemples = {
        "/macs/" + base_demo.execute("SELECT code FROM macs ORDER BY id").fetchone()[0],
        "/pieces/" + base_demo.execute("SELECT code FROM pieces ORDER BY id").fetchone()[0],
        "/produits/" + base_demo.execute("SELECT code FROM produits ORDER BY id").fetchone()[0],
        "/lots/LOT-901", "/bacs/" + base_demo.execute("SELECT code FROM bacs ORDER BY id").fetchone()[0],
    }
    for url in list(dict.fromkeys(urls)) + sorted(exemples):
        r = nav.get(url)
        page = r.get_data(as_text=True)
        assert r.status_code == 200, url
        assert "MODE DÉMONSTRATION" in page and "<title>DÉMO · " in page, url
        for motif in ("sqlite3.Row", "Traceback", "{{", "{%"):
            assert motif not in page, (url, motif)
    scan = nav.get("/scan").get_data(as_text=True)
    assert "MODE DÉMONSTRATION" in scan


def test_logiciel_normal_sans_bandeau(client):
    page = client.get("/").get_data(as_text=True)
    assert "MODE DÉMONSTRATION" not in page and "<title>DÉMO" not in page
    assert client.post("/demo/reinitialiser").status_code == 404
    r = client.post("/demo/ouvrir", follow_redirects=True)
    assert "non lancée pendant les tests" in r.get_data(as_text=True)
    assert client.get("/api/logiciel").get_json()["demo"] is False


def test_remise_a_zero(app_demo, base_demo):
    c = base_demo
    pieces_avant = c.execute("SELECT COUNT(*) FROM pieces").fetchone()[0]
    apple_avant = c.execute("SELECT COUNT(*) FROM apple_modeles").fetchone()[0]
    fichiers_avant = sorted(p.name for p in (app_demo.config["DOSSIER_DONNEES"] / "photos").iterdir())
    # On « joue » avec la démonstration : nouvelle palette, pièce sortie, photo en plus.
    services.creer_lot(c, "Test", "Essai", "2026-12-01")
    code = c.execute("SELECT code FROM pieces WHERE statut = 'en_stock' LIMIT 1").fetchone()[0]
    services.sortir_piece(c, "Test", code, "rebut", "essai")
    (app_demo.config["DOSSIER_DONNEES"] / "photos" / "en-trop.jpg").write_bytes(JPEG)
    c.commit()
    nav = navigateur(app_demo)
    r = nav.post("/demo/reinitialiser", follow_redirects=True)
    assert "Démonstration remise à zéro" in r.get_data(as_text=True)
    assert c.execute("SELECT COUNT(*) FROM lots").fetchone()[0] == 2
    assert c.execute("SELECT COUNT(*) FROM pieces").fetchone()[0] == pieces_avant
    assert c.execute("SELECT MIN(code) FROM lots").fetchone()[0] == "LOT-901"
    assert c.execute("SELECT COUNT(*) FROM pieces WHERE statut = 'rebut'").fetchone()[0] == 0
    assert c.execute("SELECT COUNT(*) FROM apple_modeles").fetchone()[0] == apple_avant
    assert sorted(p.name for p in (app_demo.config["DOSSIER_DONNEES"] / "photos").iterdir()) == fichiers_avant
    assert demo.est_demo(c)
    # La remise à zéro est impossible sur une base qui n'est pas celle de la démonstration.
    c.execute("UPDATE parametres SET valeur = '0' WHERE cle = ?", (demo.PARAMETRE,))
    with pytest.raises(services.ErreurMetier, match="pas la base de démonstration"):
        demo.reinitialiser(c, app_demo.config["DOSSIER_DONNEES"] / "photos")
    c.rollback()


def test_dossier_demo():
    from pathlib import Path
    assert demo.dossier_demo(Path("C:/Stock/donnees")) == Path("C:/Stock/donnees-DEMO")
    assert demo.dossier_demo(Path("C:/Stock/donnees-DEMO")) == Path("C:/Stock/donnees-DEMO")


def test_sauvegardes_jamais_melangees(tmp_path, app_demo, base_demo):
    import shutil

    from stock import sauvegardes
    reelle = create_app(tmp_path / "reel", port=8765)
    c = db.connecter(reelle.config["CHEMIN_DB"])
    services.creer_lot(c, "Ali", "Vrai fournisseur", "2026-12-01")
    c.commit()
    s_reelle = sauvegardes.creer(c, reelle.config["DOSSIER_DONNEES"], "manuelle")
    s_demo = sauvegardes.creer(base_demo, app_demo.config["DOSSIER_DONNEES"], "manuelle")
    assert sauvegardes.verifier_archive(s_demo["chemin"])["demo"] is True
    assert sauvegardes.verifier_archive(s_reelle["chemin"])["demo"] is False
    # Chaque sauvegarde déposée dans l'autre dossier (comme « Importer une sauvegarde ») : refusée des deux côtés.
    shutil.copy(s_demo["chemin"], sauvegardes.dossier(reelle.config["DOSSIER_DONNEES"]) / "stock-venue-de-la-demo.zip")
    shutil.copy(s_reelle["chemin"], sauvegardes.dossier(app_demo.config["DOSSIER_DONNEES"]) / "stock-venue-du-reel.zip")
    with pytest.raises(sauvegardes.ErreurSauvegarde, match="sauvegarde de la démonstration"):
        sauvegardes.restaurer(c, reelle.config["DOSSIER_DONNEES"], "stock-venue-de-la-demo.zip")
    with pytest.raises(sauvegardes.ErreurSauvegarde, match="ne reprend pas de vraies données"):
        sauvegardes.restaurer(base_demo, app_demo.config["DOSSIER_DONNEES"], "stock-venue-du-reel.zip")
    assert {r[0] for r in c.execute("SELECT nom FROM fournisseurs")} == {"Vrai fournisseur"}
    assert demo.est_demo(base_demo) and not demo.est_demo(c)
    # Restaurer une sauvegarde de la démonstration dans la démonstration reste possible.
    assert sauvegardes.restaurer(base_demo, app_demo.config["DOSSIER_DONNEES"], s_demo["nom"])["comptes"]["lots"] == 2
    c.close()
