"""Annonces eBay par produit (groupe de pièces identiques) : préparation, publication, quantités, ventes.

eBay n'est jamais appelé : faux transport HTTP (voir test_ebay.FauxEbay).
"""

import pytest

import outils  # noqa: E402
from stock import impression, photos, produits, services
from stock.ebay import produits_ebay, synchro
from stock.services import ErreurMetier
from test_ebay import JPEG, configurer, ebay  # noqa: F401 - fixture eBay partagée
from test_atelier_v2 import categorie, macs_recus


def ecrans_identiques(conn, nombre=3, grade="A"):
    macs = macs_recus(conn, f"{nombre} A1466")
    ecr = categorie(conn, "ECR")["id"]
    codes = [outils.demonter(conn, "Ali", m, [{"categorie_id": ecr, "grade": grade}])[0] for m in macs]
    conn.commit()
    pr = produits.produit_de_piece(conn, services.piece_par_code(conn, codes[0]))
    return pr, codes


def test_preparation_en_masse_et_refus_original(conn):
    configurer(conn)
    pr, codes = ecrans_identiques(conn)
    assert pr["disponibles"] == 3
    r = produits_ebay.preparer(conn, "Ali", [pr["code"], "PR-99999"])
    assert r["crees"] == [pr["code"]] and r["ignores"] == ["PR-99999 : produit introuvable"]
    assert produits_ebay.preparer(conn, "Ali", [pr["code"]])["existants"] == [pr["code"]]
    a = produits_ebay.brouillon(conn, pr)
    assert a["titre"].startswith("Apple MacBook Air A1466") and "Grade A" in a["titre"]
    assert "ORIGINAL" not in a["titre"].upper().split() and len(a["titre"]) <= 80
    assert a["categorie_id"] == "31569"
    # Le mot ORIGINAL n'est jamais accepté sans origine Apple prouvée.
    with pytest.raises(ErreurMetier, match="ORIGINAL"):
        produits_ebay.enregistrer(conn, "Ali", pr, {**a, "titre": "ORIGINAL " + a["titre"][:60]})
    with pytest.raises(ErreurMetier, match="trop long"):
        produits_ebay.enregistrer(conn, "Ali", pr, {**a, "titre": "x" * 81})
    produits_ebay.enregistrer(conn, "Ali", pr, {**a, "prix": "79,90"})
    pr = produits.produit_par_code(conn, pr["code"])
    assert float(pr["prix"]) == 79.9
    # Sans photo : la publication est bloquée avant tout appel à eBay.
    assert "photo" in produits_ebay.problemes(produits_ebay.brouillon(conn, pr), pr, 0)


def preparer_publication(conn, ebay, tmp_path):
    configurer(conn, connecte=True)
    pr, codes = ecrans_identiques(conn)
    a = produits_ebay.brouillon(conn, pr)
    produits_ebay.enregistrer(conn, "Ali", pr, {**a, "prix": "79,90", "aspects": {"Marque": ["Apple"]}})
    (tmp_path / "PR-00001_1.jpg").write_bytes(JPEG)
    photos.ajouter(conn, "PR-00001_1.jpg", produit_id=pr["id"])
    conn.commit()
    ebay.repondre("GET", r"/commerce/taxonomy/v1/category_tree/71/get_item_aspects_for_category", corps={"aspects": [
        {"localizedAspectName": "Marque", "aspectConstraint": {"aspectRequired": True}},
        {"localizedAspectName": "Modèle compatible", "aspectConstraint": {"aspectRequired": True}},
    ]})
    ebay.repondre("POST", "/ws/api.dll", corps=(
        b'<?xml version="1.0"?><UploadSiteHostedPicturesResponse><Ack>Success</Ack><SiteHostedPictureDetails>'
        b"<FullURL>https://i.ebayimg.com/00/s/abc/$_57.JPG</FullURL></SiteHostedPictureDetails>"
        b"</UploadSiteHostedPicturesResponse>"))
    ebay.repondre("PUT", r"/sell/inventory/v1/inventory_item/PR-00001", 204)
    ebay.repondre("GET", "/sell/inventory/v1/offer", 404, {"errors": [{"errorId": 25713, "message": "No offer"}]})
    ebay.repondre("POST", "/sell/inventory/v1/offer", 201, {"offerId": "OFFRE-9"})
    ebay.repondre("POST", r"/sell/inventory/v1/offer/OFFRE-9/publish", corps={"listingId": "390000000001"})
    ebay.repondre("POST", "/sell/inventory/v1/bulk_update_price_quantity", corps={"responses": []})
    return produits.produit_par_code(conn, pr["code"]), codes


def test_publication_d_un_produit_avec_quantite(conn, ebay, tmp_path):
    pr, codes = preparer_publication(conn, ebay, tmp_path)
    r = produits_ebay.publier(conn, "Ali", pr, tmp_path)
    conn.commit()
    assert r["annonce_id"] == "390000000001"
    article = ebay.json("PUT", r"/sell/inventory/v1/inventory_item/PR-00001")
    # Une annonce pour les 3 écrans identiques : quantité = pièces disponibles.
    assert article["availability"]["shipToLocationAvailability"]["quantity"] == 3
    # Caractéristique obligatoire complétée avec les données enregistrées (référence du Mac), jamais inventée.
    assert article["product"]["aspects"]["Modèle compatible"] == ["Apple MacBook Air A1466"] or \
        "A1466" in article["product"]["aspects"]["Modèle compatible"][0]
    assert ebay.json("POST", "/sell/inventory/v1/offer")["availableQuantity"] == 3
    miroir = conn.execute("SELECT * FROM ebay_annonces WHERE item_id = '390000000001'").fetchone()
    assert miroir["produit_id"] == pr["id"] and miroir["sku"] == "PR-00001"
    assert produits_ebay.quantites_a_corriger(conn) == []

    # Une pièce sort du stock autrement (rebut) : la quantité eBay est corrigée.
    services.sortir_piece(conn, "Ali", codes[2], "rebut", "cassée en rangeant")
    assert [x["code"] for x in produits_ebay.quantites_a_corriger(conn)] == ["PR-00001"]
    bilan = produits_ebay.corriger_quantites(conn, "Ali")
    assert bilan == {"maj": 1, "erreurs": []}
    corps = ebay.json("POST", "/sell/inventory/v1/bulk_update_price_quantity")
    assert corps["requests"][0]["sku"] == "PR-00001"
    assert corps["requests"][0]["offers"] == [{"offerId": "OFFRE-9", "availableQuantity": 2}]
    assert produits_ebay.quantites_a_corriger(conn) == []


def test_vente_reserve_puis_preparation_au_zebra(conn, ebay, tmp_path):
    pr, codes = preparer_publication(conn, ebay, tmp_path)
    produits_ebay.publier(conn, "Ali", pr, tmp_path)
    bac = services.creer_bac(conn, "Ali", None, "Étagère B2", zone="Atelier")
    services.ranger(conn, "Ali", codes[1], bac)
    conn.commit()
    commande = {"orderId": "12-00001-00001", "orderFulfillmentStatus": "NOT_STARTED", "buyer": {"username": "client1"},
                "creationDate": "2026-12-15T10:00:00.000Z",
                "lineItems": [{"lineItemId": "L1", "sku": "PR-00001", "legacyItemId": "390000000001", "title": "Écran",
                               "quantity": 1, "total": {"value": "79.90", "currency": "EUR"}}]}
    synchro.traiter_commande(conn, commande)
    conn.commit()
    # La pièce déjà rangée est réservée en premier, avec son emplacement.
    resa = produits_ebay.pieces_de_vente(conn, "12-00001-00001", "L1")
    assert [(x["code"], x["bac_code"], x["emplacement"]) for x in resa] == [(codes[1], bac, "Étagère B2")]
    assert services.piece_par_code(conn, codes[1])["statut"] == "reservee"
    assert produits.produit_par_code(conn, "PR-00001")["disponibles"] == 2
    # eBay a déjà baissé sa quantité : pas de correction inutile.
    assert produits_ebay.quantites_a_corriger(conn) == []
    # Rejouer la synchro ne réserve pas une deuxième pièce.
    synchro.traiter_commande(conn, commande)
    assert len(produits_ebay.pieces_de_vente(conn, "12-00001-00001", "L1")) == 1

    # Au Zebra : on scanne une pièce identique, elle part à la place de la réservée.
    r = produits_ebay.preparer_piece(conn, "Ali", codes[0])
    assert r["remplace"] == codes[1] and "client1" in r["message"]
    assert services.piece_par_code(conn, codes[0])["statut"] == "vendue"
    assert services.piece_par_code(conn, codes[1])["statut"] == "en_stock"
    with pytest.raises(ErreurMetier, match="Aucune commande"):
        produits_ebay.preparer_piece(conn, "Ali", codes[1])
    assert "déjà préparée" in produits_ebay.preparer_piece(conn, "Ali", codes[0])["message"]


def test_annulation_libere_les_pieces(conn, ebay, tmp_path):
    pr, codes = preparer_publication(conn, ebay, tmp_path)
    commande = {"orderId": "12-00002-00002", "orderFulfillmentStatus": "NOT_STARTED", "buyer": {"username": "client2"},
                "creationDate": "2026-12-15T10:00:00.000Z",
                "lineItems": [{"lineItemId": "L1", "sku": "PR-00001", "title": "Écran", "quantity": 2,
                               "total": {"value": "159.80", "currency": "EUR"}}]}
    synchro.traiter_commande(conn, commande)
    assert len(produits_ebay.pieces_de_vente(conn, "12-00002-00002", "L1")) == 2
    synchro.traiter_commande(conn, {**commande, "cancelStatus": {"cancelState": "CANCELED"}})
    assert produits_ebay.pieces_de_vente(conn, "12-00002-00002", "L1") == []
    assert produits.produit_par_code(conn, "PR-00001")["disponibles"] == 3


# --------------------------------------------------------------------------
# File d'impression (DYMO / Zebra) — l'envoi réel est remplacé par ENVOYEUR
# --------------------------------------------------------------------------

@pytest.fixture
def envois(monkeypatch):
    lots = []

    def envoyer(conn, params, imprimante, rouleau, lot):
        lots.append((rouleau, [e.code for _, e in lot]))
        return {"travail": None}
    monkeypatch.setattr(impression, "ENVOYEUR", envoyer)
    monkeypatch.setattr(impression, "reveiller", lambda: None)
    return lots


def test_file_sans_doublon_et_rouleaux(conn, envois):
    pr, codes = ecrans_identiques(conn, 2)
    # Paramètres : étiquettes des pièces sur le rouleau droit, le reste (Mac, bacs, palettes) sur le gauche.
    services.enregistrer_parametres(conn, {"dymo_rouleaux": "deux", "dymo_gauche_par_rangee": "1",
                                           "dymo_rouleau_pieces": "droit", "dymo_rouleau_autres": "gauche"})
    assert impression.mettre_en_file(conn, codes) == 2
    assert impression.mettre_en_file(conn, codes) == 0  # double validation : pas de doublon
    assert impression.mettre_en_file(conn, ["MAC-001"]) == 1
    bilan = impression.traiter_file(conn)
    assert bilan["imprimees"] == 3
    assert sorted(envois) == sorted([("droit", codes), ("gauche", ["MAC-001"])])
    # Déjà imprimée : une nouvelle validation n'imprime pas une seconde étiquette…
    assert impression.mettre_en_file(conn, [codes[0]]) == 0
    # … mais « Réimprimer » le fait.
    assert impression.reimprimer(conn, codes[0]) == 1
    impression.traiter_file(conn)
    assert envois[-1] == ("droit", [codes[0]])
    assert impression.imprimer_test(conn, "gauche") == 1
    impression.traiter_file(conn)
    # L'étiquette de test est un exemple (P-000245) imprimé sur le rouleau demandé.
    assert envois[-1] == ("gauche", ["P-000245"])
    assert conn.execute("SELECT statut FROM impressions WHERE code = 'TEST-GAUCHE'").fetchone()[0] == "imprimee"


def test_erreur_d_impression_puis_relance(conn, monkeypatch):
    pr, codes = ecrans_identiques(conn, 1)
    monkeypatch.setattr(impression, "reveiller", lambda: None)

    def panne(*args):
        raise RuntimeError("plus d'étiquettes")
    monkeypatch.setattr(impression, "ENVOYEUR", panne)
    impression.mettre_en_file(conn, codes)
    for _ in range(impression.ESSAIS_MAX):
        impression.traiter_file(conn)
    ligne = conn.execute("SELECT * FROM impressions WHERE code = ?", (codes[0],)).fetchone()
    assert ligne["statut"] == "erreur" and "plus d'étiquettes" in ligne["erreur"]
    monkeypatch.setattr(impression, "ENVOYEUR", lambda *a: {"travail": None})
    assert impression.relancer_erreurs(conn) == 1
    assert impression.traiter_file(conn)["imprimees"] == 1


def test_dymo_absente_les_etiquettes_attendent(conn, monkeypatch):
    """Sans DYMO (ici : pas sous Windows), rien n'est envoyé ni perdu : la file attend."""
    pr, codes = ecrans_identiques(conn, 1)
    monkeypatch.setattr(impression, "reveiller", lambda: None)
    services.enregistrer_parametres(conn, {"imprimante_mode": "dymo"})
    impression.mettre_en_file(conn, codes)
    bilan = impression.traiter_file(conn)
    assert bilan["imprimees"] == 0 and bilan["message"]
    assert conn.execute("SELECT statut FROM impressions").fetchone()[0] == "en_attente"


def test_choix_du_rouleau_par_le_pilote():
    from stock import dymo
    assert dymo.est_dymo("DYMO LabelWriter 450 Twin Turbo") and dymo.est_dymo("Étiquettes", "LabelWriter 450 Twin Turbo")
    assert not dymo.est_dymo("Microsoft Print to PDF")
    noms, codes = ["Automatic", "Left Roll", "Right Roll"], [7, 15, 16]
    assert dymo._choisir_bac(noms, codes, "gauche") == 15
    assert dymo._choisir_bac(noms, codes, "droit") == 16
    assert dymo._choisir_bac(["Rouleau gauche", "Rouleau droit"], [1, 2], "droit") == 2
    assert dymo._choisir_bac(noms, codes, None) is None
    # Par défaut : rouleau gauche uniquement, pour tout
    assert impression.rouleau_pour({"dymo_rouleau_pieces": "droit"}, "P-000245") == "gauche"
    assert impression.rouleau_pour({}, "BAC-ECR-01") == "gauche"
    params = {"dymo_rouleaux": "deux", "dymo_rouleau_pieces": "gauche"}
    assert impression.rouleau_pour(params, "P-000245") == "gauche"
    assert impression.rouleau_pour(params, "BAC-ECR-01") == "droit"
