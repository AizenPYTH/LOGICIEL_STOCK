"""Annonces en masse : SKU modifiable, photos ajoutées sur place, retrait groupé, description « boutique ».

eBay n'est jamais appelé : faux transport HTTP (test_ebay.FauxEbay). Aucune annonce réelle n'est publiée.
"""

import io
from pathlib import Path

import pytest

from stock import fiches, photos, produits
from stock.ebay import produits_ebay
from stock.services import ErreurMetier
from test_ebay import JPEG, configurer, ebay  # noqa: F401 - fixture eBay partagée
from test_produits_ebay import ecrans_identiques, preparer_publication


def test_sku_personnalise(conn):
    configurer(conn)
    pr, _ = ecrans_identiques(conn, 2)
    autre, _ = ecrans_identiques(conn, 1, grade="B")
    a = produits_ebay.brouillon(conn, pr)
    assert a["sku"] == "" and produits_ebay.sku_de(conn, pr) == pr["code"]
    produits_ebay.enregistrer(conn, "Ali", pr, {**a, "sku": "ECR-A1466-A"})
    assert produits_ebay.sku_de(conn, pr) == "ECR-A1466-A"
    assert produits_ebay.produit_pour(conn, "ecr-a1466-a")["id"] == pr["id"]   # une vente retrouve le produit
    b = produits_ebay.brouillon(conn, autre)
    # Même nom de bac pour une autre annonce : accepté
    produits_ebay.enregistrer(conn, "Ali", autre, {**b, "sku": "ECR-A1466-A"})
    assert produits_ebay.brouillon(conn, autre)["sku"] == "ECR-A1466-A"
    assert produits_ebay.produit_pour(conn, "ECR-A1466-A") is None   # bac partagé : pas de produit unique
    with pytest.raises(ErreurMetier, match="SKU invalide"):
        produits_ebay.enregistrer(conn, "Ali", autre, {**b, "sku": "avec espace"})
    with pytest.raises(ErreurMetier, match="SKU invalide"):
        produits_ebay.enregistrer(conn, "Ali", autre, {**b, "sku": "X" * 39})
    with pytest.raises(ErreurMetier, match="autre produit"):
        produits_ebay.enregistrer(conn, "Ali", autre, {**b, "sku": pr["code"]})
    # Vide = retour au SKU automatique
    produits_ebay.enregistrer(conn, "Ali", pr, {**produits_ebay.brouillon(conn, pr), "sku": ""})
    assert produits_ebay.sku_de(conn, pr) == pr["code"]
    assert produits_ebay.produit_pour(conn, "ECR-A1466-A")["id"] == autre["id"]


def test_meme_bac_pour_deux_annonces_publiees(conn, ebay, tmp_path):
    pr, _ = preparer_publication(conn, ebay, tmp_path)
    autre, _ = ecrans_identiques(conn, 1, grade="B")
    for p in (pr, autre):
        produits_ebay.enregistrer(conn, "Ali", p, {**produits_ebay.brouillon(conn, p), "prix": "50", "sku": "X-01"})
    (tmp_path / "autre.jpg").write_bytes(JPEG)
    photos.ajouter(conn, "autre.jpg", produit_id=autre["id"])
    conn.commit()
    ebay.repondre("PUT", r"/sell/inventory/v1/inventory_item/X-01", 204)
    produits_ebay.publier(conn, "Ali", produits.produit_par_code(conn, pr["code"]), tmp_path)
    conn.commit()
    # Le second ne peut pas écraser l'article eBay du premier : son SKU commence par le nom du bac
    assert produits_ebay.sku_de(conn, autre) == f"X-01-{autre['code']}"
    ebay.repondre("PUT", rf"/sell/inventory/v1/inventory_item/X-01-{autre['code']}", 204)
    produits_ebay.publier(conn, "Ali", produits.produit_par_code(conn, autre["code"]), tmp_path)
    conn.commit()
    assert any(x["chemin"].endswith(f"/inventory_item/X-01-{autre['code']}") for x in ebay.appels)
    # Les ventes retrouvent chacune leur produit ; le SKU envoyé reste fixe
    assert produits_ebay.produit_pour(conn, "X-01")["id"] == pr["id"]
    assert produits_ebay.produit_pour(conn, f"X-01-{autre['code']}")["id"] == autre["id"]
    assert produits_ebay.sku_de(conn, pr) == "X-01"


def test_publication_avec_sku_personnalise_puis_bloque(conn, ebay, tmp_path):
    pr, _ = preparer_publication(conn, ebay, tmp_path)
    produits_ebay.enregistrer(conn, "Ali", pr, {**produits_ebay.brouillon(conn, pr), "sku": "MON-SKU-1"})
    conn.commit()
    ebay.repondre("PUT", r"/sell/inventory/v1/inventory_item/MON-SKU-1", 204)
    produits_ebay.publier(conn, "Ali", produits.produit_par_code(conn, pr["code"]), tmp_path)
    conn.commit()
    assert any(x["chemin"].endswith("/inventory_item/MON-SKU-1") for x in ebay.appels)
    with pytest.raises(ErreurMetier, match="en ligne"):
        produits_ebay.enregistrer(conn, "Ali", pr, {**produits_ebay.brouillon(conn, pr), "sku": "AUTRE"})


def test_revue_sku_photo_et_retrait_groupe(app, client, conn, ebay, tmp_path):
    pr, _ = preparer_publication(conn, ebay, tmp_path)
    dossier = Path(app.config["DOSSIER_DONNEES"]) / "photos"
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / "PR-00001_1.jpg").write_bytes(JPEG)
    page = client.get("/ebay/revue").get_data(as_text=True)
    assert f'name="sku_{pr["code"]}"' in page and "data-ajout-photos" in page
    assert f'data-photos-produit="/produits/{pr["code"]}/photos"' in page
    # SKU modifié depuis la liste
    client.post("/ebay/revue", data={"lignes": pr["code"], "action": "enregistrer", f"titre_{pr['code']}": "Écran A1466",
                                     f"prix_{pr['code']}": "79,90", f"sku_{pr['code']}": "LOT-ECR-7",
                                     f"etat_{pr['code']}": "USED_EXCELLENT", f"categorie_{pr['code']}": "31569"})
    assert produits_ebay.sku_de(conn, pr) == "LOT-ECR-7"
    # Photo ajoutée sur place (même envoi que la page produit)
    r = client.post(f"/produits/{pr['code']}/photos", data={"photos": (io.BytesIO(JPEG), "p.jpg")},
                    headers={"Accept": "application/json", "X-Requested-With": "fetch"}, content_type="multipart/form-data")
    assert r.status_code == 200 and r.json["ok"]
    # Publication puis retrait groupé
    ebay.repondre("PUT", r"/sell/inventory/v1/inventory_item/LOT-ECR-7", 204)
    client.post("/ebay/revue", data={"publier": pr["code"], "action": "publier"})
    assert produits_ebay.annonce_du_produit(conn, pr["id"])["statut"] == "publiee"
    page = client.get("/ebay/revue").get_data(as_text=True)
    assert 'name="retirer"' in page and "LOT-ECR-7" in page
    ebay.repondre("POST", r"/sell/inventory/v1/offer/OFFRE-9/withdraw", corps={})
    client.post("/ebay/revue", data={"retirer": pr["code"], "action": "retirer"})
    assert produits_ebay.annonce_du_produit(conn, pr["id"])["statut"] == "terminee"
    assert any(x["chemin"].endswith("/offer/OFFRE-9/withdraw") for x in ebay.appels)
    # Retirée : elle revient dans la liste, prête à être republiée
    assert "retirée d'eBay" in client.get("/ebay/revue").get_data(as_text=True)


def test_description_boutique(conn):
    configurer(conn)
    pr, _ = ecrans_identiques(conn, 1)
    d = fiches.pour_produit(conn, pr, provenance_photos="produit")["description"]
    for attendu in ("SNOWOLF", "VENDEUR FRANÇAIS", "max-width:700px", "Compatibilité", "Livraison",
                    "Retours — 30 jours", "Vérifiez la référence et le modèle exact", "#f3f6f9", "A1466"):
        assert attendu in d, attendu
    assert "{" not in d
    # Photos représentatives : jamais « contractuelles »
    assert "contractuelles" not in d and "Photos représentatives" in d


def test_photo_ajoutee_puis_retiree_sur_place(app, client, conn):
    pr, _ = ecrans_identiques(conn, 1)
    r = client.post(f"/produits/{pr['code']}/photos", data={"photos": (io.BytesIO(JPEG), "p.jpg")},
                    headers={"Accept": "application/json", "X-Requested-With": "fetch"}, content_type="multipart/form-data")
    ph = r.json["photos"][0]
    page = client.get("/ebay/revue").get_data(as_text=True) + client.get(f"/produits/{pr['code']}/ebay").get_data(as_text=True)
    assert f'data-retirer-photo="{ph["supprimer"]}"' in page
    r = client.post(ph["supprimer"], headers={"X-Requested-With": "fetch"})
    assert r.json["ok"] and not conn.execute("SELECT 1 FROM photos WHERE id = ?", (ph["id"],)).fetchone()


def test_description_boutique_longue_publiee(conn, ebay, tmp_path):
    """eBay limite la fiche article à 4000 caractères : le HTML complet part dans l'offre."""
    pr, _ = preparer_publication(conn, ebay, tmp_path)
    longue = "<div style=\"max-width:700px\">" + "<p>Texte de la boutique très complet.</p>" * 200 + "</div>"
    produits_ebay.enregistrer(conn, "Ali", pr, {**produits_ebay.brouillon(conn, pr), "description": longue})
    conn.commit()
    assert len(longue) > 4000
    produits_ebay.publier(conn, "Ali", produits.produit_par_code(conn, pr["code"]), tmp_path)
    article = ebay.json("PUT", r"/sell/inventory/v1/inventory_item/PR-00001")
    assert 0 < len(article["product"]["description"]) <= 4000 and "<" not in article["product"]["description"]
    assert ebay.json("POST", "/sell/inventory/v1/offer")["listingDescription"] == longue


def test_etat_adapte_a_la_categorie(conn, ebay, tmp_path):
    """« Claviers de portable » n'accepte que 3000 (Occasion) : le grade B (4000) est envoyé en 3000."""
    from stock.ebay import api
    assert api.etat_pour_categorie("USED_VERY_GOOD", ["1000", "3000", "7000"]) == "USED_EXCELLENT"
    assert api.etat_pour_categorie("FOR_PARTS_OR_NOT_WORKING", ["1000", "3000", "7000"]) == "FOR_PARTS_OR_NOT_WORKING"
    assert api.etat_pour_categorie("USED_GOOD", []) == "USED_GOOD"            # politique inconnue : inchangé
    assert api.etat_pour_categorie("USED_GOOD", ["1000"]) == "USED_GOOD"      # jamais transformé en neuf
    pr, _ = preparer_publication(conn, ebay, tmp_path)
    produits_ebay.enregistrer(conn, "Ali", pr, {**produits_ebay.brouillon(conn, pr), "etat": "USED_VERY_GOOD"})
    conn.commit()
    ebay.repondre("GET", r"/sell/metadata/v1/marketplace/EBAY_FR/get_item_condition_policies", corps={
        "itemConditionPolicies": [{"itemConditions": [{"conditionId": "1000"}, {"conditionId": "3000"}, {"conditionId": "7000"}]}]})
    produits_ebay.publier(conn, "Ali", produits.produit_par_code(conn, pr["code"]), tmp_path)
    assert ebay.json("PUT", r"/sell/inventory/v1/inventory_item/PR-00001")["condition"] == "USED_EXCELLENT"
    assert produits_ebay.annonce_du_produit(conn, pr["id"])["etat"] == "USED_EXCELLENT"


def test_etat_refuse_par_ebay_republie_en_occasion(conn, ebay, tmp_path):
    """Même si eBay ne dit pas d'avance quels états il accepte, un refus « CONDITION_ID » est corrigé tout seul."""
    pr, _ = preparer_publication(conn, ebay, tmp_path)
    produits_ebay.enregistrer(conn, "Ali", pr, {**produits_ebay.brouillon(conn, pr), "etat": "USED_VERY_GOOD"})
    conn.commit()
    essais = []

    def publication(corps, params):
        essais.append(1)
        if len(essais) == 1:
            return 400, {"errors": [{"errorId": 25021, "message": "Le code d'état spécifié n'est pas valide pour le numéro"
                                     " de catégorie principale sélectionné.", "parameters": [{"value": "4000"},
                                     {"value": "Claviers de portable"}, {"value": "CONDITION_ID"}]}]}
        return 200, {"listingId": "390000000001"}
    ebay.repondre("POST", r"/sell/inventory/v1/offer/OFFRE-9/publish", corps=publication)
    r = produits_ebay.publier(conn, "Ali", produits.produit_par_code(conn, pr["code"]), tmp_path)
    assert r["annonce_id"] == "390000000001" and len(essais) == 2
    assert ebay.json("PUT", r"/sell/inventory/v1/inventory_item/PR-00001")["condition"] == "USED_EXCELLENT"
    assert produits_ebay.annonce_du_produit(conn, pr["id"])["etat"] == "USED_EXCELLENT"


def test_politique_d_etat_demandee_pour_la_bonne_categorie(conn, ebay):
    from stock.ebay import api
    ebay.repondre("GET", r"/sell/metadata/v1/marketplace/EBAY_FR/get_item_condition_policies", corps={
        "itemConditionPolicies": [{"categoryId": "1", "itemConditions": [{"conditionId": "4000"}]},
                                  {"categoryId": "31570", "itemConditions": [{"conditionId": "3000"}]}]})
    assert api.etats_autorises("production", "APP", "31570") == ["3000"]
    assert ebay.appel("GET", r"/sell/metadata/v1/marketplace/EBAY_FR/get_item_condition_policies")["params"] == \
        {"filter": "categoryIds:{31570}"}
