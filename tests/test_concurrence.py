"""Concurrence eBay : comparaison simulée (aucun appel réel)."""
from stock import assistant
from stock.ebay import concurrence, synchro

from test_ebay import configurer, ebay  # noqa: F401 (fixture)


def item(n, titre, prix, port, vendeur, note=500, pourcent="99.5"):
    return {"itemId": f"v1|{n}|0", "legacyItemId": str(n), "title": titre, "price": {"value": str(prix), "currency": "EUR"},
            "shippingOptions": [{"shippingCost": {"value": str(port), "currency": "EUR"}}],
            "seller": {"username": vendeur, "feedbackScore": note, "feedbackPercentage": pourcent},
            "itemLocation": {"country": "FR"}, "condition": "Neuf", "itemWebUrl": f"https://www.ebay.fr/itm/{n}"}


def preparer(conn, ebay):
    configurer(conn, connecte=True)
    from stock.ebay import compte
    compte.enregistrer(conn, {"ebay_utilisateur": "snowolf_store"})
    synchro.enregistrer_annonce(conn, {"item_id": "226500000001", "titre": "Ecran Complet Redmi Note 10 5G (Avec châssis)",
                                       "prix": "24.90", "quantite": 3, "quantite_vendue": 5, "photo": None})
    conn.commit()
    concurrence.vider_cache()
    appels = []

    def recherche(_corps, params):
        appels.append(params)
        return 200, {"total": 5, "itemSummaries": [
            item(1, "Ecran LCD Redmi Note 10 5G noir", 19.90, 0, "pieces_pas_cheres", 1200),
            item(2, "Ecran Redmi Note 10 5G avec chassis", 21.50, 1.50, "nouveau_vendeur", 3, "100"),
            item(226500000001, "Ecran Complet Redmi Note 10 5G (Avec châssis)", 24.90, 0, "snowolf_store"),
            item(3, "Ecran Redmi Note 10 5G original", 29.00, 0, "reparateur_pro", 800),
            item(4, "Coque Samsung Galaxy A52", 5.00, 0, "autre")]}
    ebay.repondre("GET", "/buy/browse/v1/item_summary/search", corps=recherche)
    ebay.repondre("GET", r"/buy/browse/v1/item/.*", corps={"estimatedAvailabilities": [{"estimatedSoldQuantity": 42}]})
    ebay.repondre("POST", "/identity/v1/oauth2/token", corps={"access_token": "APP", "expires_in": 7200})
    return appels


def test_comparer_une_annonce(conn, ebay):
    preparer(conn, ebay)
    r = concurrence.comparer_annonce(conn, "226500000001")
    assert r["mots"] == "Ecran Redmi Note 10 5G"
    assert r["nombre"] == 3                       # la coque Samsung est écartée, mon annonce aussi
    assert r["mon_prix"] == 24.90 and r["place"] == 3
    assert r["moins_cher"]["vendeur"] == "pieces_pas_cheres"
    assert r["conseil"] == 19.80                  # sous le moins cher fiable
    assert r["plus_vendus"][0]["vendus"] == 42


def test_page_et_wolfy(client, app, conn, ebay):
    appels = preparer(conn, ebay)
    page = client.get("/ebay/concurrence?annonce=226500000001").get_data(as_text=True)
    assert "pieces_pas_cheres" in page and "19.80 €" in page and "Vous" in page
    n = len(appels)
    client.get("/ebay/concurrence?annonce=226500000001")
    assert len(appels) == n                       # gardé en cache : pas de nouvel appel eBay
    page = client.get("/ebay/concurrence?analyse=1&marque=Xiaomi").get_data(as_text=True)
    assert "1 annonce analysée" in page and "226500000001" in page
    ctx = assistant.Contexte(app.config["CHEMIN_DB"], app.config["DOSSIER_DONNEES"], "test")
    r = assistant.concurrence(ctx, recherche="Ecran Redmi Note 10 5G", mon_prix=20.5)
    assert r["ma_place"] == 2 and r["moins_cher"]["total"] == 19.9
    assert "concurrence" in assistant.OUTILS and assistant.OUTILS["concurrence"].resume is None   # lecture seule
    a = assistant.analyse_concurrence(ctx, type_piece="Écran")
    assert a["trop_chers"][0]["item_id"] == "226500000001"
    assert "Comparer" in client.get("/ebay?onglet=sur_ebay").get_data(as_text=True)
