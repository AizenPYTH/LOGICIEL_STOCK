"""Reprise des réglages d'EBAY MANAGER, import des annonces existantes et ventes eBay."""

import base64
import json
import os
import re
import time

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from test_ebay import FauxEbay, configurer, ebay, piece_ecran  # noqa: F401 (fixture)

import outils  # noqa: E402
from stock import services
from stock.ebay import compte, ebay_manager, synchro
from stock.ebay.client import ErreurEbay

APP_ID = "Atelier-StockMac-PRD-1a2b3c4d5-6e7f8a9b"


# --------------------------------------------------------------------------
# Faux EBAY MANAGER : mêmes fichiers et même chiffrement qu'Electron (safeStorage)
# --------------------------------------------------------------------------

@pytest.fixture
def faux_em(tmp_path, monkeypatch):
    dossier = tmp_path / "ebay-manager"
    dossier.mkdir()
    cle = os.urandom(32)
    # DPAPI simulé : le « blob protégé » est la clé précédée de PROT.
    monkeypatch.setattr(ebay_manager, "dpapi", lambda blob: blob[4:] if blob.startswith(b"PROT") else 1 / 0)
    (dossier / "Local State").write_text(json.dumps(
        {"os_crypt": {"encrypted_key": base64.b64encode(b"DPAPI" + b"PROT" + cle).decode()}}), encoding="utf-8")

    def chiffrer(texte):
        nonce = os.urandom(12)
        return base64.b64encode(b"v10" + nonce + AESGCM(cle).encrypt(nonce, texte.encode(), None)).decode()

    secrets = {"ebay.clientId": APP_ID, "ebay.clientSecret": "PRD-secret-42", "ebay.ruName": "Atelier-StockMac-PRD-rn",
               "ebay.refreshToken": "v^1.1#i^1#r^1#REFRESH-EM", "ebay.grantedScopes": "https://api.ebay.com/oauth/api_scope"}
    (dossier / "secrets.enc.json").write_text(json.dumps({k: chiffrer(v) for k, v in secrets.items()}), encoding="utf-8")
    (dossier / "settings.json").write_text(json.dumps({
        "ebayEnvironment": "production", "preferredFulfillmentPolicyId": "F-COLIS", "preferredPaymentPolicyId": "P-1",
        "preferredReturnPolicyId": "R-30", "preferredMerchantLocationKey": "marseille"}), encoding="utf-8")
    monkeypatch.setenv("EBAY_MANAGER_DOSSIER", str(dossier))
    return dossier


def test_lecture_des_reglages_d_ebay_manager(faux_em):
    em = ebay_manager.lire()
    assert em["client_id"] == APP_ID and em["client_secret"] == "PRD-secret-42"
    assert em["runame"] == "Atelier-StockMac-PRD-rn" and em["jeton_refresh"] == "v^1.1#i^1#r^1#REFRESH-EM"
    assert em["environnement"] == "production"
    assert em["politique_livraison"] == "F-COLIS" and em["emplacement"] == "marseille"


def test_reprise_complete_sans_rien_saisir(conn, faux_em):
    assert ebay_manager.importer_si_besoin(conn)
    conn.commit()
    r = compte.reglages(conn)
    assert compte.configure(r) and compte.connecte(r)
    assert r["ebay_jeton_refresh"] == "v^1.1#i^1#r^1#REFRESH-EM"
    assert (r["ebay_politique_livraison"], r["ebay_politique_paiement"], r["ebay_politique_retour"]) == ("F-COLIS", "P-1", "R-30")
    assert r["ebay_emplacement"] == "marseille" and r["ebay_repris_le"]
    brut = conn.execute("SELECT valeur FROM parametres WHERE cle = 'ebay_client_secret'").fetchone()["valeur"]
    assert "PRD-secret-42" not in brut
    # Déjà configuré : plus de reprise automatique (les réglages faits ici sont gardés).
    compte.enregistrer(conn, {"ebay_politique_paiement": "P-2"})
    assert not ebay_manager.importer_si_besoin(conn)
    assert compte.reglages(conn)["ebay_politique_paiement"] == "P-2"


def test_autre_session_windows(faux_em, monkeypatch):
    monkeypatch.setattr(ebay_manager, "dpapi", lambda blob: 1 / 0)
    with pytest.raises(ErreurEbay, match="même compte Windows"):
        ebay_manager.lire()


def test_ebay_manager_absent(monkeypatch, tmp_path):
    monkeypatch.setenv("EBAY_MANAGER_DOSSIER", str(tmp_path / "rien"))
    assert not ebay_manager.disponible()
    with pytest.raises(ErreurEbay, match="pas été trouvé"):
        ebay_manager.lire()


def test_bouton_reprendre(client, conn, faux_em, ebay):
    html = client.get("/parametres/ebay").get_data(as_text=True)
    assert "Reprendre les réglages d&#39;EBAY MANAGER" in html or "Reprendre les réglages d'EBAY MANAGER" in html
    ebay.repondre("POST", "/identity/v1/oauth2/token", corps={"access_token": "ACCES-EM", "expires_in": 7200})
    ebay.repondre("GET", "/commerce/identity/v1/user/", corps={"username": "atelier-mac"})
    for chemin, cle, ident in (("fulfillment_policy", "fulfillmentPolicies", "fulfillmentPolicyId"),
                               ("payment_policy", "paymentPolicies", "paymentPolicyId"),
                               ("return_policy", "returnPolicies", "returnPolicyId")):
        ebay.repondre("GET", f"/sell/account/v1/{chemin}", corps={cle: [{ident: "X", "name": "x"}]})
    ebay.repondre("GET", "/sell/inventory/v1/location", corps={"locations": []})
    r = client.post("/ebay/reprendre", follow_redirects=True)
    texte = r.get_data(as_text=True)
    assert "aucune saisie nécessaire" in texte and "atelier-mac" in texte
    refresh = [a for a in ebay.appels if a["chemin"] == "/identity/v1/oauth2/token"][-1]
    assert b"grant_type=refresh_token" in refresh["corps"]


# --------------------------------------------------------------------------
# Annonces existantes (GetMyeBaySelling)
# --------------------------------------------------------------------------

def item_xml(item_id, titre, prix="39.90", sku=None, quantite=1, vendus=0):
    return (f"<Item><ItemID>{item_id}</ItemID><Title>{titre}</Title>{f'<SKU>{sku}</SKU>' if sku else ''}"
            f"<Quantity>{quantite}</Quantity><SellingStatus><CurrentPrice currencyID=\"EUR\">{prix}</CurrentPrice>"
            f"<QuantitySold>{vendus}</QuantitySold></SellingStatus>"
            f"<PictureDetails><GalleryURL>https://i.ebayimg.com/{item_id}.jpg</GalleryURL></PictureDetails>"
            f"<ListingDetails><StartTime>2026-11-02T10:00:00.000Z</StartTime>"
            f"<ViewItemURL>https://www.ebay.fr/itm/{item_id}</ViewItemURL></ListingDetails></Item>")


def reponse_mes_annonces(pages):
    def repondre(corps, _params):
        assert b"<GetMyeBaySellingRequest" in corps
        page = int(re.search(rb"<PageNumber>(\d+)</PageNumber>", corps).group(1))
        items = "".join(pages[page - 1])
        xml = ('<?xml version="1.0" encoding="UTF-8"?><GetMyeBaySellingResponse xmlns="urn:ebay:apis:eBLBaseComponents">'
               f"<Ack>Success</Ack><ActiveList><ItemArray>{items}</ItemArray><PaginationResult>"
               f"<TotalNumberOfPages>{len(pages)}</TotalNumberOfPages><TotalNumberOfEntries>{sum(map(len, pages))}"
               "</TotalNumberOfEntries></PaginationResult></ActiveList></GetMyeBaySellingResponse>")
        return 200, xml.encode()
    return repondre


def test_import_de_toutes_les_annonces(conn, ebay):
    configurer(conn, connecte=True)
    p = piece_ecran(conn)
    ebay.repondre("POST", "/ws/api.dll", corps=reponse_mes_annonces([
        [item_xml("111", "Écran MacBook Pro 13 2017", sku=p["code"]), item_xml("222", "Clavier AZERTY MacBook Air")],
        [item_xml("333", "Lot de vis MacBook", prix="4.5", quantite=10, vendus=3)],
    ]))
    resultat = synchro.importer_annonces(conn)
    assert resultat == {"en_ligne": 3, "nouvelles": 3, "terminees": 0, "reliees": 1, "complet": True}
    appel = ebay.appel("POST", "/ws/api.dll")
    assert appel["entetes"]["X-EBAY-API-CALL-NAME"] == "GetMyeBaySelling" and appel["entetes"]["X-EBAY-API-SITEID"] == "71"

    e = {x["item_id"]: x for x in conn.execute("SELECT * FROM ebay_annonces")}
    assert e["111"]["piece_id"] == p["id"] and e["222"]["piece_id"] is None
    assert e["333"]["prix"] == "4.50" and e["333"]["quantite"] - e["333"]["quantite_vendue"] == 7
    assert e["111"]["photo"] == "https://i.ebayimg.com/111.jpg"
    # La pièce reliée apparaît « En ligne » (plus dans « À mettre en vente »).
    a = conn.execute("SELECT * FROM annonces WHERE piece_id = ?", (p["id"],)).fetchone()
    assert a["statut"] == "publiee" and a["annonce_id"] == "111"
    assert services.statistiques(conn)["ebay_en_ligne"] == 3

    # L'annonce 222 a été terminée sur eBay : elle n'est plus « en ligne » ici.
    ebay.repondre("POST", "/ws/api.dll", corps=reponse_mes_annonces([[item_xml("111", "Écran", sku=p["code"]),
                                                                      item_xml("333", "Lot de vis")]]))
    assert synchro.importer_annonces(conn)["terminees"] == 1
    assert conn.execute("SELECT statut FROM ebay_annonces WHERE item_id = '222'").fetchone()[0] == "terminee"


def test_quota_trading_atteint(conn, ebay):
    configurer(conn, connecte=True)
    ebay.repondre("POST", "/ws/api.dll", corps=(
        b'<GetMyeBaySellingResponse xmlns="urn:ebay:apis:eBLBaseComponents"><Ack>Failure</Ack><Errors>'
        b"<LongMessage>Call usage limit has been reached.</LongMessage></Errors></GetMyeBaySellingResponse>"))
    with pytest.raises(ErreurEbay, match="quota"):
        synchro.importer_annonces(conn)


# --------------------------------------------------------------------------
# Ventes (Fulfillment)
# --------------------------------------------------------------------------

def commande(order_id, lignes, statut="NOT_STARTED", annulee=False, quand=None):
    if quand is None:   # commande récente (les vieilles commandes ne sont pas annoncées comme nouvelles)
        from datetime import datetime, timedelta, timezone
        quand = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return {
        "orderId": order_id, "creationDate": quand, "orderFulfillmentStatus": statut, "orderPaymentStatus": "PAID",
        "buyer": {"username": "acheteur_59"},
        "cancelStatus": {"cancelState": "CANCELED" if annulee else "NONE_REQUESTED"},
        "fulfillmentStartInstructions": [{"shippingStep": {"shipTo": {
            "fullName": "Jean Dupont", "contactAddress": {"city": "Lille", "postalCode": "59000", "countryCode": "FR",
                                                          "addressLine1": "1 rue X"}}}}],
        "lineItems": [{"lineItemId": f"{order_id}-{i}", "legacyItemId": item, "sku": sku, "title": titre, "quantity": 1,
                       "total": {"value": prix, "currency": "EUR"}} for i, (item, sku, titre, prix) in enumerate(lignes)],
    }


@pytest.fixture
def boutique(conn, ebay):
    """Compte connecté, une pièce rangée dans un bac et en vente, une annonce ancienne importée."""
    configurer(conn, connecte=True)
    p = piece_ecran(conn)
    ecran = conn.execute("SELECT id FROM categories WHERE code = 'ECR'").fetchone()["id"]
    bac = services.creer_bac(conn, "Ali", ecran, "Étagère A2")
    services.ranger(conn, "Ali", p["code"], bac)
    synchro.enregistrer_annonce(conn, {"item_id": "111", "sku": p["code"], "titre": "Écran", "prix": "59.00"})
    synchro.enregistrer_annonce(conn, {"item_id": "222", "titre": "Clavier AZERTY MacBook Air", "prix": "25.00"})
    conn.commit()
    return services.piece_par_code(conn, p["code"])


def test_une_vente_sort_la_piece_du_stock(conn, ebay, boutique):
    commandes = [commande("12-0001", [("111", boutique["code"], "Écran MacBook Pro", "59.00")]),
                 commande("12-0002", [("222", None, "Clavier AZERTY MacBook Air", "25.00")])]
    ebay.repondre("GET", "/sell/fulfillment/v1/order", corps={"orders": commandes, "total": 2})
    resultat = synchro.synchroniser_ventes(conn)
    assert resultat == {"nouvelles": 2, "sorties": 1, "annulees": 0, "commandes": 2}

    filtre = ebay.appel("GET", "/sell/fulfillment/v1/order")["params"]["filter"]
    assert filtre.startswith("lastmodifieddate:[") and filtre.endswith("..]")

    p = services.piece_par_code(conn, boutique["code"])
    assert p["statut"] == "vendue"
    v = conn.execute("SELECT * FROM ebay_ventes WHERE commande_id = '12-0001'").fetchone()
    assert v["bac_code"] == "BAC-ECR-01" and v["emplacement"] == "Étagère A2"   # où aller la chercher
    assert v["ville"] == "59000 Lille" and v["acheteur"] == "acheteur_59" and v["montant"] == "59.00"
    assert "1 rue X" not in json.dumps(dict(v))                                  # pas d'adresse complète stockée
    assert services.historique(conn, p["code"])[0]["action"] == "Vendue"
    assert "commande 12-0001" in services.historique(conn, p["code"])[0]["details"]
    assert conn.execute("SELECT statut FROM annonces WHERE piece_id = ?", (p["id"],)).fetchone()[0] == "vendue"
    assert conn.execute("SELECT statut FROM ebay_annonces WHERE item_id = '111'").fetchone()[0] == "vendue"

    e = synchro.etat(conn)
    assert e["a_expedier"] == 2 and e["a_verifier"] == 1     # le clavier n'est relié à aucune pièce
    assert len(synchro.nouvelles_ventes(conn)) == 2

    # Relue plus tard : expédiée, sans double sortie ni doublon.
    commandes[0]["orderFulfillmentStatus"] = "FULFILLED"
    assert synchro.synchroniser_ventes(conn) == {"nouvelles": 0, "sorties": 0, "annulees": 0, "commandes": 2}
    assert conn.execute("SELECT COUNT(*) FROM ebay_ventes").fetchone()[0] == 2
    assert conn.execute("SELECT statut_envoi FROM ebay_ventes WHERE commande_id = '12-0001'").fetchone()[0] == "expediee"


def test_vente_annulee_puis_remise_en_stock(conn, ebay, boutique):
    c = commande("12-0003", [("111", boutique["code"], "Écran", "59.00")])
    ebay.repondre("GET", "/sell/fulfillment/v1/order", corps={"orders": [c], "total": 1})
    synchro.synchroniser_ventes(conn)
    c["cancelStatus"]["cancelState"] = "CANCELED"
    assert synchro.synchroniser_ventes(conn)["annulees"] == 1
    assert services.piece_par_code(conn, boutique["code"])["statut"] == "vendue"  # jamais remise en stock seule
    assert synchro.etat(conn)["a_verifier"] == 1
    assert synchro.remettre_apres_annulation(conn, "Ali", "12-0003", "12-0003-0") == boutique["code"]
    assert services.piece_par_code(conn, boutique["code"])["statut"] == "en_stock"
    assert synchro.etat(conn)["a_verifier"] == 0


def test_relier_une_annonce_existante_a_une_piece(conn, ebay, boutique):
    autre = piece_ecran(conn, numero="C02ZZ9ZZJG5H")
    ebay.repondre("GET", "/sell/fulfillment/v1/order", corps={"orders": [
        commande("12-0004", [("222", None, "Clavier", "25.00")])], "total": 1})
    synchro.synchroniser_ventes(conn)
    assert services.piece_par_code(conn, autre["code"])["statut"] == "en_stock"
    synchro.relier_annonce(conn, "Ali", "222", autre["code"].lower())
    # La vente déjà reçue pour cette annonce sort la pièce du stock.
    assert services.piece_par_code(conn, autre["code"])["statut"] == "vendue"
    assert conn.execute("SELECT piece_id FROM ebay_ventes WHERE commande_id = '12-0004'").fetchone()[0] == autre["id"]
    with pytest.raises(services.ErreurMetier):
        synchro.relier_annonce(conn, "Ali", "222", "P-999999")


def test_synchro_complete_et_erreur_gardee(app, conn, ebay, boutique):
    ebay.repondre("GET", "/sell/fulfillment/v1/order", 500, {"errors": [{"errorId": 1, "message": "panne eBay"}]})
    resultat = synchro.synchroniser(app.config["CHEMIN_DB"])
    assert not resultat["ok"] and "panne eBay" in resultat["message"]
    assert "panne eBay" in synchro.etat(conn)["erreur"]
    ebay.repondre("GET", "/sell/fulfillment/v1/order", corps={"orders": [], "total": 0})
    ebay.repondre("POST", "/ws/api.dll", corps=reponse_mes_annonces([[item_xml("111", "Écran", sku=boutique["code"])]]))
    assert synchro.synchroniser(app.config["CHEMIN_DB"])["ok"]
    e = synchro.etat(conn)
    assert e["erreur"] == "" and e["ventes_le"] == "à l'instant" and not e["en_cours"]


def test_pages_ventes_et_annonces(client, conn, ebay, boutique):
    html = client.get("/ebay?onglet=sur_ebay&q=Clavier").get_data(as_text=True)
    assert "Clavier AZERTY MacBook Air" in html and "1 annonce" in html
    html = client.get("/ebay?onglet=sur_ebay&filtre=non_reliees").get_data(as_text=True)
    assert "Clavier AZERTY" in html and "BAC-ECR-01" not in html

    ebay.repondre("GET", "/sell/fulfillment/v1/order", corps={"orders": [
        commande("12-0005", [("111", boutique["code"], "Écran MacBook Pro 13", "59.00")]),
        commande("12-0006", [("222", None, "Clavier AZERTY MacBook Air", "25.00")])], "total": 2})
    synchro.synchroniser_ventes(conn)

    etat = client.get("/api/etat").get_json()
    assert "nouvelles_ventes" not in etat  # plus d'alerte de vente à l'écran : seulement le compteur du menu
    assert etat["synchro"]["a_expedier"] == 2
    page = client.get("/").get_data(as_text=True)
    assert '<span>Ventes</span>\n    <span class="compteur chaud">2</span>' in page  # le compteur du menu reste

    html = client.get("/ventes").get_data(as_text=True)
    assert "BAC-ECR-01" in html and "Étagère A2" in html and "Clavier AZERTY" in html
    assert synchro.nouvelles_ventes(conn) == []      # vues en ouvrant la page
    assert "Ventes eBay" in html

    autre = piece_ecran(conn, numero="C02YY8YYJG5H")
    r = client.post("/ventes/12-0006/12-0006-0/relier", data={"code": autre["code"]}, follow_redirects=True)
    assert "la pièce est sortie du stock" in r.get_data(as_text=True)
    assert services.piece_par_code(conn, autre["code"])["statut"] == "vendue"

    html = client.get(f"/pieces/{boutique['code']}").get_data(as_text=True)
    assert "Vendue sur eBay" in html and "acheteur_59" in html


def test_bouton_synchroniser(client, conn, ebay, boutique):
    ebay.repondre("GET", "/sell/fulfillment/v1/order", corps={"orders": [], "total": 0})
    ebay.repondre("POST", "/ws/api.dll", corps=reponse_mes_annonces([[item_xml("444", "Batterie A1708")]]))
    r = client.post("/ebay/synchroniser", follow_redirects=True)
    assert "Synchronisation terminée" in r.get_data(as_text=True)
    assert "Batterie A1708" in r.get_data(as_text=True)              # retour sur l'onglet « Sur eBay »


def test_planification(conn):
    assert synchro._a_faire("", 180)
    assert not synchro._a_faire(str(time.time()), 180)
    assert synchro._a_faire(str(time.time() - 200), 180)


def test_plus_de_100_annonces_sur_ebay(client, conn):
    """Bug 1.1 : avec plus de 100 annonces (plusieurs pages), « Annonces eBay » plantait (numéro de page)."""
    for i in range(130):
        conn.execute("INSERT INTO ebay_annonces (item_id, sku, titre, prix, devise, quantite, statut, source, vu_le, maj_le)"
                     " VALUES (?, ?, ?, '19.90', 'EUR', 1, 'en_ligne', 'ebay', '2026-12-17 09:00:00', '2026-12-17 09:00:00')",
                     (f"39{i:010d}", f"SKU-{i}", f"Annonce numéro {i}"))
    conn.commit()
    for url in ("/ebay", "/ebay?onglet=sur_ebay", "/ebay?onglet=sur_ebay&page=2", "/ebay?onglet=sur_ebay&page=abc"):
        r = client.get(url)
        assert r.status_code == 200, url
        assert "Une erreur inattendue" not in r.get_data(as_text=True), url
    page2 = client.get("/ebay?onglet=sur_ebay&page=2").get_data(as_text=True)
    assert "Page 2 / 2" in page2 and "Précédente" in page2
    assert 'class="rail-lien actif"' in page2  # le menu reconnaît toujours la page ouverte


def test_ventes_vieilles_remboursees_et_lignes_envoyees(conn, ebay, boutique, client):
    """Vieille commande relue : pas « nouvelle » ni « à expédier ». Remboursée : rien à envoyer.
    Ligne déjà envoyée dans une commande à plusieurs objets : expédiée."""
    vieille = commande("12-0100", [("999", "X-1", "Vieux clavier", "10.00")], quand="2026-11-01T08:00:00.000Z")
    rembourse = commande("12-0101", [("998", "X-2", "Trackpad", "20.00")])
    rembourse["orderPaymentStatus"] = "FULLY_REFUNDED"
    deux = commande("12-0102", [("997", "X-3", "Nappe", "5.00"), ("996", "X-4", "Batterie", "30.00")],
                    statut="IN_PROGRESS")
    deux["lineItems"][0]["lineItemFulfillmentStatus"] = "FULFILLED"
    deux["lineItems"][1]["lineItemFulfillmentStatus"] = "NOT_STARTED"
    for c in (vieille, rembourse, deux):
        synchro.traiter_commande(conn, c)
    conn.commit()
    nouvelles = {v["titre"] for v in synchro.nouvelles_ventes(conn, 10)}
    assert "Vieux clavier" not in nouvelles and "Batterie" in nouvelles
    page = client.get("/ventes?onglet=a_expedier").get_data(as_text=True)
    assert "Batterie" in page
    assert "Vieux clavier" not in page and "Trackpad" not in page and "Nappe" not in page
    assert "Vieux clavier" in client.get("/ventes?onglet=toutes").get_data(as_text=True)


def test_relire_les_ventes_relit_tout(conn, ebay, boutique, client):
    """« Relire les ventes » repart de 90 jours, pour remettre à jour les statuts de toutes les commandes."""
    from stock.ebay import compte
    compte.enregistrer(conn, {"ebay_synchro_ventes_depuis": "2026-12-25T00:00:00.000Z"})
    conn.commit()
    ebay.reponses.clear() if hasattr(ebay, "reponses") else None
    client.post("/ebay/synchroniser", data={"annonces": "0", "complet": "1"})
    filtres = [a["params"]["filter"] for a in ebay.appels if a.get("params", {}).get("filter", "").startswith("lastmodified")] \
        if hasattr(ebay, "appels") else []
    assert filtres and "2026-12-25" not in filtres[-1]
