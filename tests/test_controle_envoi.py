"""Contrôle d'envoi : la pièce scannée au colis est la bonne (OK) ou non (NON), et chaque scan est gardé."""

from stock import envoi, services
from stock.ebay import produits_ebay, synchro
from test_atelier_v2 import categorie, macs_recus
from test_ebay import ebay  # noqa: F401 - fixture eBay partagée
from test_produits_ebay import preparer_publication

import outils  # noqa: E402

COMMANDE = {"orderId": "12-00009-00009", "orderFulfillmentStatus": "NOT_STARTED", "buyer": {"username": "client9"},
            "creationDate": "2026-12-15T10:00:00.000Z",
            "lineItems": [{"lineItemId": "L1", "sku": "PR-00001", "legacyItemId": "390000000001", "title": "Écran",
                           "quantity": 1, "total": {"value": "79.90", "currency": "EUR"}}]}


def test_scan_au_colis_ok_ou_non_et_preuve_gardee(client, conn, ebay, tmp_path):
    pr, codes = preparer_publication(conn, ebay, tmp_path)
    produits_ebay.publier(conn, "Ali", pr, tmp_path)
    synchro.traiter_commande(conn, COMMANDE)
    conn.commit()
    reservee = produits_ebay.pieces_de_vente(conn, "12-00009-00009", "L1")[0]["code"]

    # Une autre pièce, d'un autre produit : NON.
    mac = macs_recus(conn, "A1466")[0]
    autre = outils.demonter(conn, "Ali", mac, [{"categorie_id": categorie(conn, "CM")["id"], "grade": "B"}])[0]
    r = envoi.controler(conn, "Ali", "12-00009-00009", "L1", autre)
    assert not r["ok"] and r["titre"].startswith("NON") and "Vendu :" in r["message"]
    assert services.piece_par_code(conn, autre)["statut"] == "en_stock"          # rien n'a bougé

    # Code inconnu : NON.
    assert not envoi.controler(conn, "Ali", "12-00009-00009", "L1", "P-999999")["ok"]

    # La pièce réservée : OK, elle part dans le colis.
    r = envoi.controler(conn, "Ali", "12-00009-00009", "L1", reservee)
    assert r["ok"] and r["titre"].startswith("OK") and r["complet"] and "Colis complet : 1/1" in r["message"]
    assert services.piece_par_code(conn, reservee)["statut"] == "vendue"

    # Une pièce identique en plus : le colis est déjà complet, NON.
    identique = next(c for c in codes if c != reservee)
    r = envoi.controler(conn, "Ali", "12-00009-00009", "L1", identique)
    assert not r["ok"] and "déjà complet" in r["message"]
    conn.commit()

    # Les preuves sont gardées (OK et NON), et visibles sur la page de la vente.
    preuves = envoi.controles(conn, "12-00009-00009", "L1")
    assert [p["resultat"] for p in reversed(preuves)] == ["erreur", "erreur", "ok", "erreur"]
    page = client.get("/ventes/12-00009-00009/L1/controle").get_data(as_text=True)
    assert "Preuves de contrôle" in page and reservee in page
    assert "contrôlé" in client.get("/ventes?onglet=toutes").get_data(as_text=True)


def test_piece_identique_remplace_la_reservee(client, conn, ebay, tmp_path):
    pr, codes = preparer_publication(conn, ebay, tmp_path)
    produits_ebay.publier(conn, "Ali", pr, tmp_path)
    synchro.traiter_commande(conn, COMMANDE)
    conn.commit()
    reservee = produits_ebay.pieces_de_vente(conn, "12-00009-00009", "L1")[0]["code"]
    identique = next(c for c in codes if c != reservee)
    page = client.post("/ventes/12-00009-00009/L1/controle", data={"code": identique}).get_data(as_text=True)
    assert 'data-verdict="ok"' in page and "bien la bonne pièce" in page
    assert services.piece_par_code(conn, identique)["statut"] == "vendue"
    assert services.piece_par_code(conn, reservee)["statut"] == "en_stock"
