"""Un collègue, avec son propre stock, publie sur le même compte eBay (préfixe de poste) ; étiquettes sur feuille A4.

eBay n'est jamais appelé : faux transport HTTP (test_ebay.FauxEbay). Aucune annonce réelle.
"""

from stock import produits, services
from stock.ebay import poste, produits_ebay, synchro
from test_ebay import ebay  # noqa: F401 - fixture eBay partagée
from test_produits_ebay import preparer_publication


def _vente(commande_id, sku, item_id):
    return {"orderId": commande_id, "orderFulfillmentStatus": "NOT_STARTED", "buyer": {"username": "client"},
            "creationDate": "2026-12-17T10:00:00.000Z",
            "lineItems": [{"lineItemId": "L1", "sku": sku, "legacyItemId": item_id, "title": "Écran", "quantity": 1,
                           "total": {"value": "79.90", "currency": "EUR"}}]}


def _annonce(item_id, sku):
    return {"item_id": item_id, "sku": sku, "titre": "Écran", "prix": "79.90", "devise": "EUR", "quantite": 1,
            "quantite_vendue": 0}


def test_poste_du_collegue_ne_touche_jamais_aux_annonces_du_poste_principal(conn, client, ebay, tmp_path):
    services.enregistrer_parametres(conn, {poste.PARAMETRE: "b"})
    assert poste.prefixe(conn) == "B"
    pr, codes = preparer_publication(conn, ebay, tmp_path)
    ebay.repondre("PUT", r"/sell/inventory/v1/inventory_item/B-PR-00001", 204)
    produits_ebay.publier(conn, "Ali", pr, tmp_path)
    conn.commit()
    # Son PR-00001 part sous le SKU B-PR-00001 : l'annonce PR-00001 du poste principal n'est pas remplacée.
    assert [a["chemin"] for a in ebay.appels if a["methode"] == "PUT"] == ["/sell/inventory/v1/inventory_item/B-PR-00001"]
    miroir = conn.execute("SELECT * FROM ebay_annonces WHERE item_id = '390000000001'").fetchone()
    assert miroir["sku"] == "B-PR-00001" and miroir["produit_id"] == pr["id"]
    services.sortir_piece(conn, "Ali", codes[2], "rebut", "cassée")
    assert produits_ebay.corriger_quantites(conn, "Ali") == {"maj": 1, "erreurs": []}
    assert ebay.json("POST", "/sell/inventory/v1/bulk_update_price_quantity")["requests"][0]["sku"] == "B-PR-00001"

    # Annonces et ventes du poste principal (même compte) : ignorées ici, ses pièces ne sont pas touchées.
    assert synchro.enregistrer_annonce(conn, _annonce("110000000001", "PR-00001")) is False
    assert synchro.enregistrer_annonce(conn, _annonce("110000000002", "SKU-EBAY-MANAGER")) is False
    synchro.traiter_commande(conn, _vente("12-00000-00001", "PR-00001", "110000000001"))
    assert conn.execute("SELECT COUNT(*) FROM ebay_ventes").fetchone()[0] == 0
    assert produits.produit_par_code(conn, "PR-00001")["disponibles"] == 2
    # Sa propre vente : reconnue et réservée comme d'habitude.
    synchro.traiter_commande(conn, _vente("12-00000-00002", "B-PR-00001", "390000000001"))
    assert produits.produit_par_code(conn, "PR-00001")["disponibles"] == 1

    # Le préfixe est verrouillé : ses SKU sont déjà chez eBay.
    client.post("/parametres", data={"action": "poste", "poste_ebay": "1", "poste_prefixe_sku": "C"})
    assert poste.prefixe(conn) == "B"
    assert "Verrouillé" in client.get("/parametres").get_data(as_text=True)


def test_poste_principal_sans_prefixe_inchange(conn):
    assert poste.prefixe(conn) == "" and poste.sku(conn, "PR-00001") == "PR-00001"
    # Ses annonces habituelles (EBAY MANAGER, sans SKU…) sont relues comme avant.
    assert synchro.enregistrer_annonce(conn, _annonce("110000000002", "SKU-EBAY-MANAGER")) is True
    assert synchro.enregistrer_annonce(conn, _annonce("110000000003", None)) is True
    # Celles d'un poste collègue (B-PR-…, B-P-…) sont ignorées, et ses ventes aussi.
    assert synchro.enregistrer_annonce(conn, _annonce("390000000001", "B-PR-00001")) is False
    assert synchro.enregistrer_annonce(conn, _annonce("390000000002", "B-P-000012")) is False
    synchro.traiter_commande(conn, _vente("12-00000-00003", "B-PR-00001", "390000000001"))
    assert conn.execute("SELECT COUNT(*) FROM ebay_ventes").fetchone()[0] == 0
    synchro.traiter_commande(conn, _vente("12-00000-00004", "SKU-EBAY-MANAGER", "110000000002"))
    assert conn.execute("SELECT COUNT(*) FROM ebay_ventes").fetchone()[0] == 1


def test_reglage_du_prefixe(client, conn):
    client.post("/parametres", data={"action": "poste", "poste_ebay": "1", "poste_imprimante": "1",
                                     "poste_prefixe_sku": "B-1"})
    assert poste.prefixe(conn) == ""
    client.post("/parametres", data={"action": "poste", "poste_ebay": "1", "poste_imprimante": "1",
                                     "poste_prefixe_sku": "b"})
    assert poste.prefixe(conn) == "B"
    client.post("/parametres", data={"action": "poste", "poste_ebay": "1", "poste_imprimante": "1",
                                     "poste_prefixe_sku": ""})
    assert poste.prefixe(conn) == ""


def test_imprimante_ordinaire_feuille_a4(client, conn):
    page = client.get("/etiquettes/apercu?test=1").get_data(as_text=True)
    assert "size: A4" not in page and "Tout sur une feuille A4" in page
    page = client.get("/etiquettes/apercu?test=1&feuille=a4").get_data(as_text=True)
    assert "size: A4" in page and "Découpez" in page and "Une étiquette par page" in page
    # « Pas d'imprimante d'étiquettes » : feuille A4 par défaut ; recocher remet la DYMO automatique.
    client.post("/parametres", data={"action": "poste", "poste_ebay": "1"})
    p = services.parametres(conn)
    assert (p["imprimante_mode"], p["impression_auto"], p["impression_feuille"]) == ("navigateur", "0", "a4")
    assert "size: A4" in client.get("/etiquettes/apercu?test=1").get_data(as_text=True)
    client.post("/parametres", data={"action": "poste", "poste_ebay": "1", "poste_imprimante": "1"})
    p = services.parametres(conn)
    assert (p["imprimante_mode"], p["impression_auto"], p["impression_feuille"]) == ("dymo", "1", "etiquette")
