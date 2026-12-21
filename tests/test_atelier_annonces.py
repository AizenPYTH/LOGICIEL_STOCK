"""Atelier d'annonces : fiches commerciales, modifications groupées, contrôle avant publication, quantité affichée.

eBay n'est jamais appelé : faux transport HTTP (test_ebay.FauxEbay). Aucune annonce réelle n'est publiée.
"""

import pytest

import outils  # noqa: E402
from stock import fiches, produits, services
from stock.ebay import produits_ebay
from stock.services import ErreurMetier
from test_atelier_v2 import categorie, macs_recus
from test_ebay import configurer, ebay  # noqa: F401 - fixture eBay partagée
from test_produits_ebay import ecrans_identiques, preparer_publication


def carte_mere(conn, ram=8, ssd=256):
    """Carte mère d'un A1466 (RAM soudée, SSD amovible) dont le processeur n'a pas été renseigné."""
    mac = macs_recus(conn, "A1466")[0]
    conn.execute("UPDATE macs SET ram_go = ?, ssd_go = ?, processeur_id = NULL WHERE id = ?", (ram, ssd, mac["id"]))
    mac = services.mac_par_code(conn, mac["code"])
    code = outils.demonter(conn, "Ali", mac, [{"categorie_id": categorie(conn, "CM")["id"], "grade": "A"}])[0]
    conn.commit()
    return produits.produit_de_piece(conn, services.piece_par_code(conn, code))


# --------------------------------------------------------------------------
# Fiches commerciales : rien d'inventé
# --------------------------------------------------------------------------

def test_fiche_carte_mere_n_invente_rien(conn):
    pr = carte_mere(conn)
    texte = fiches.pour_produit(conn, pr)
    d = texte["description"]
    # RAM soudée sur un A1466 : elle fait partie de la carte, la ligne est remplie avec la valeur enregistrée.
    # Présentation « boutique » (par défaut) : la ligne devient une rangée du tableau des caractéristiques.
    assert "Mémoire soudée sur la carte</td>" in d and ">8 Go</td>" in d
    # SSD amovible : la capacité du Mac n'est pas celle de la carte, la ligne disparaît.
    assert "Stockage soudé" not in d and "256" not in d
    # Processeur non renseigné : la ligne est retirée, jamais devinée.
    assert "Processeur" not in d
    assert "- Processeur : {processeur}" in texte["lignes_retirees"]
    assert "- Stockage soudé sur la carte : {ssd}" in texte["lignes_retirees"]
    assert "{" not in d and "A1466" in d and len(texte["titre"]) <= 80


def test_ram_non_soudee_jamais_sur_la_carte(conn):
    pr = carte_mere(conn)
    # Même carte, mais la base Apple dit que la RAM n'est pas soudée : la RAM du Mac ne concerne pas la carte.
    import json
    attrs = json.loads(pr["attributs"])
    attrs["ram_soudee"] = False
    faux = dict(pr)
    faux["attributs"] = json.dumps(attrs)
    v = fiches.valeurs(conn, faux)
    assert v["ram"] == "" and v["ssd"] == ""
    # Pas de processeur, de RAM ni de clavier sur un écran, même si le Mac d'origine les a.
    ecran, _ = ecrans_identiques(conn, 1)
    v = fiches.valeurs(conn, ecran)
    assert v["processeur"] == v["ram"] == v["ssd"] == v["clavier"] == ""


def test_fiche_personnalisee_et_champs_inconnus(conn):
    pr, _ = ecrans_identiques(conn, 2)
    with pytest.raises(ErreurMetier, match="inconnu"):
        fiches.enregistrer(conn, "Ali", "ECR", "{titre_auto}", "Fréquence : {frequence}")
    with pytest.raises(ErreurMetier, match="vides"):
        fiches.enregistrer(conn, "Ali", "ECR", "", "x")
    fiches.enregistrer(conn, "Ali", "ECR", "Dalle {modele} {grade_titre} {processeur}",
                       "# {titre}\nTaille : {pouces}\nProcesseur : {processeur}\n- Code : {code} & <b>vu</b>")
    f = fiches.fiche(conn, "ECR")
    assert f["personnalisee"] and f["maj_par"] == "Ali"
    texte = fiches.pour_produit(conn, pr)
    # Le champ inconnu pour un écran (processeur) est retiré du titre, et sa ligne de la description.
    assert texte["titre"].startswith("Dalle Apple MacBook Air") and "A1466" in texte["titre"]
    assert texte["titre"].endswith("Grade A")
    assert "processeur" in texte["absents_titre"]
    assert "Processeur" not in texte["description"]
    # Le texte de la fiche est échappé : pas de HTML injecté par mégarde.
    assert "&amp; &lt;b&gt;vu&lt;/b&gt;" in texte["description"]
    assert f">Code</td>" in texte["description"] and f">{pr['code']} &amp;" in texte["description"]
    # Présentation simple (réglage) : la même fiche en liste.
    services.enregistrer_parametres(conn, {"ebay_gabarit": "simple"}) if hasattr(services, "enregistrer_parametres") \
        else conn.execute("INSERT OR REPLACE INTO parametres (cle, valeur) VALUES ('ebay_gabarit', 'simple')")
    assert f"<li>Code : {pr['code']}" in fiches.pour_produit(conn, pr)["description"]
    # Un nouveau brouillon suit la fiche ; la remise d'origine revient au modèle livré.
    assert produits_ebay.brouillon(conn, pr)["titre"] == texte["titre"]
    fiches.reinitialiser(conn, "Ali", "ECR")
    assert not fiches.fiche(conn, "ECR")["personnalisee"]
    assert "Couleur du capot" in fiches.fiche(conn, "ECR")["description"]


# --------------------------------------------------------------------------
# Modifications groupées et contrôle
# --------------------------------------------------------------------------

def deux_produits(conn):
    """Deux annonces préparées : écrans grade A (x3) et grade B (x2)."""
    configurer(conn)
    a, _ = ecrans_identiques(conn, 3, "A")
    b, _ = ecrans_identiques(conn, 2, "B")
    produits_ebay.preparer(conn, "Ali", [a["code"], b["code"]])
    conn.commit()
    return a, b


def test_prix_en_groupe(conn):
    a, b = deux_produits(conn)
    r = produits_ebay.modifier_en_groupe(conn, "Ali", [a["code"], b["code"]], "prix", {"mode": "fixer", "valeur": "49,5"})
    assert r == {"faits": [a["code"], b["code"]], "refus": []}
    assert produits_ebay.brouillon(conn, produits.produit_par_code(conn, a["code"]))["prix"] in ("49.50", "49.5")
    produits_ebay.modifier_en_groupe(conn, "Ali", [a["code"]], "prix", {"mode": "pourcent", "valeur": "10"})
    assert float(produits_ebay.brouillon(conn, produits.produit_par_code(conn, a["code"]))["prix"]) == 54.45
    produits_ebay.modifier_en_groupe(conn, "Ali", [a["code"]], "prix", {"mode": "arrondir_90"})
    assert float(produits_ebay.brouillon(conn, produits.produit_par_code(conn, a["code"]))["prix"]) == 54.9
    with pytest.raises(ErreurMetier):
        produits_ebay._nouveau_prix("10", "fixer", "0")
    r = produits_ebay.modifier_en_groupe(conn, "Ali", [a["code"]], "prix", {"mode": "fixer", "valeur": "abc"})
    assert r["faits"] == [] and "prix invalide" in r["refus"][0].lower()


def test_titres_en_groupe_et_refus_individuels(conn):
    a, b = deux_produits(conn)
    codes = [a["code"], b["code"]]
    r = produits_ebay.modifier_en_groupe(conn, "Ali", codes, "ajouter", {"texte": "Testé", "position": "fin"})
    assert r["faits"] == codes
    titres = [produits_ebay.brouillon(conn, produits.produit_par_code(conn, c))["titre"] for c in codes]
    assert all(t.endswith(" Testé") for t in titres)
    # Déjà présent : rien n'est ajouté une seconde fois.
    assert produits_ebay.modifier_en_groupe(conn, "Ali", codes, "ajouter", {"texte": "Testé"})["faits"] == []
    r = produits_ebay.modifier_en_groupe(conn, "Ali", codes, "remplacer", {"chercher": " Testé", "remplacer": ""})
    assert r["faits"] == codes
    # Un ajout qui ferait dépasser 80 caractères est refusé pour cette annonce, pas pour les autres.
    long = "x" * 60
    r = produits_ebay.modifier_en_groupe(conn, "Ali", codes, "ajouter", {"texte": long})
    assert r["faits"] == [] and len(r["refus"]) == 2 and "trop long" in r["refus"][0]
    # « ORIGINAL » sans origine Apple prouvée : refusé.
    r = produits_ebay.modifier_en_groupe(conn, "Ali", codes, "ajouter", {"texte": "ORIGINAL", "position": "debut"})
    assert r["faits"] == [] and "ORIGINAL" in r["refus"][0]
    # Régénérer depuis la fiche remet le titre de la fiche commerciale.
    produits_ebay.modifier_en_groupe(conn, "Ali", codes, "ajouter", {"texte": "Promo"})
    produits_ebay.modifier_en_groupe(conn, "Ali", codes, "regenerer", {"quoi": "titre"})
    assert "Promo" not in produits_ebay.brouillon(conn, produits.produit_par_code(conn, a["code"]))["titre"]


def test_categorie_etat_quantite_en_groupe(conn):
    a, b = deux_produits(conn)
    codes = [a["code"], b["code"]]
    assert produits_ebay.modifier_en_groupe(conn, "Ali", codes, "categorie", {"categorie_id": "abc"})["faits"] == []
    produits_ebay.modifier_en_groupe(conn, "Ali", codes, "categorie", {"categorie_id": "175673"})
    # La dernière catégorie choisie est mémorisée pour le type de pièce ; une annonce restée sur une autre est signalée.
    produits_ebay.modifier_en_groupe(conn, "Ali", [b["code"]], "categorie", {"categorie_id": "58058"})
    produits_ebay.modifier_en_groupe(conn, "Ali", codes, "etat", {"etat": "FOR_PARTS_OR_NOT_WORKING"})
    produits_ebay.modifier_en_groupe(conn, "Ali", [a["code"]], "quantite_max", {"quantite_max": "1"})
    r = produits_ebay.modifier_en_groupe(conn, "Ali", [b["code"]], "quantite_max", {"quantite_max": "0"})
    assert r["faits"] == [] and "1 au minimum" in r["refus"][0]
    pa = produits.produit_par_code(conn, a["code"])
    ba = produits_ebay.brouillon(conn, pa)
    assert ba["categorie_id"] == "175673" and ba["etat"] == "FOR_PARTS_OR_NOT_WORKING" and ba["quantite_max"] == 1
    pb = produits.produit_par_code(conn, b["code"])
    lignes = [{"pr": pa, "a": ba, "nb_photos": 1}, {"pr": pb, "a": produits_ebay.brouillon(conn, pb), "nb_photos": 1}]
    produits_ebay.controle(conn, lignes)
    assert lignes[0]["quantite_publiee"] == 1 and lignes[1]["quantite_publiee"] == 2
    # b est resté sur 58058 alors que le type de pièce utilise 175673 (dernier choix) ou 31569 (par défaut).
    assert any("catégorie inhabituelle" in x for x in lignes[1]["avertissements"])
    assert not any("catégorie" in x for x in lignes[0]["avertissements"])
    assert any("1 affichée(s) sur 3" in x for x in lignes[0]["avertissements"])
    # Vider le plafond : toutes les pièces sont de nouveau affichées.
    produits_ebay.modifier_en_groupe(conn, "Ali", [a["code"]], "quantite_max", {"quantite_max": ""})
    assert produits_ebay.brouillon(conn, pa)["quantite_max"] is None


def test_controle_titres_identiques_et_champs_oublies(conn):
    a, b = deux_produits(conn)
    pa, pb = produits.produit_par_code(conn, a["code"]), produits.produit_par_code(conn, b["code"])
    ba = produits_ebay.brouillon(conn, pa)
    produits_ebay.enregistrer(conn, "Ali", pb, {**produits_ebay.brouillon(conn, pb), "titre": ba["titre"]})
    produits_ebay.enregistrer(conn, "Ali", pa, {**ba, "description": "<p>Écran {pouces}</p>", "prix": "20"})
    lignes = [{"pr": p, "a": produits_ebay.brouillon(conn, p), "nb_photos": 1} for p in (pa, pb)]
    produits_ebay.controle(conn, lignes)
    assert f"titre identique à {b['code']}" in lignes[0]["problemes"]
    assert f"titre identique à {a['code']}" in lignes[1]["problemes"]
    assert "champ {…} non remplacé" in lignes[0]["problemes"]


def test_annonce_en_ligne_non_modifiee_en_groupe(conn):
    a, b = deux_produits(conn)
    conn.execute("UPDATE annonces SET statut = 'publiee' WHERE produit_id = ?", (a["id"],))
    r = produits_ebay.modifier_en_groupe(conn, "Ali", [a["code"], b["code"]], "etat", {"etat": "USED_GOOD"})
    assert r["faits"] == [b["code"]] and "déjà en ligne" in r["refus"][0]
    with pytest.raises(ErreurMetier, match="inconnue"):
        produits_ebay.modifier_en_groupe(conn, "Ali", [a["code"]], "supprimer_tout", {})


# --------------------------------------------------------------------------
# Publication simulée : quantité plafonnée, contrôle appliqué
# --------------------------------------------------------------------------

def test_publication_avec_quantite_max(conn, ebay, tmp_path):
    pr, codes = preparer_publication(conn, ebay, tmp_path)
    produits_ebay.modifier_en_groupe(conn, "Ali", [pr["code"]], "quantite_max", {"quantite_max": "2"})
    conn.commit()
    r = produits_ebay.publier(conn, "Ali", produits.produit_par_code(conn, pr["code"]), tmp_path)
    conn.commit()
    assert r["annonce_id"] == "390000000001"
    # 3 écrans en stock, 2 affichés.
    assert ebay.json("POST", "/sell/inventory/v1/offer")["availableQuantity"] == 2
    assert produits_ebay.quantites_a_corriger(conn) == []
    # Une pièce sort : il en reste 2, toujours 2 affichées, rien à corriger.
    services.sortir_piece(conn, "Ali", codes[2], "rebut", "cassée")
    assert produits_ebay.quantites_a_corriger(conn) == []
    # Une deuxième sort : 1 disponible, eBay doit passer à 1.
    services.sortir_piece(conn, "Ali", codes[1], "rebut", "cassée")
    assert [x["code"] for x in produits_ebay.quantites_a_corriger(conn)] == [pr["code"]]
    assert produits_ebay.corriger_quantites(conn, "Ali") == {"maj": 1, "erreurs": []}
    corps = ebay.json("POST", "/sell/inventory/v1/bulk_update_price_quantity")
    assert corps["requests"][0]["offers"] == [{"offerId": "OFFRE-9", "availableQuantity": 1}]


def test_publication_refusee_si_champ_oublie(conn, ebay, tmp_path):
    pr, _ = preparer_publication(conn, ebay, tmp_path)
    a = produits_ebay.brouillon(conn, pr)
    produits_ebay.enregistrer(conn, "Ali", pr, {**a, "description": "<p>Couleur : {couleur}</p>"})
    conn.commit()
    with pytest.raises(ErreurMetier, match="non remplacé"):
        produits_ebay.publier(conn, "Ali", pr, tmp_path)
    # Rien n'a été envoyé à eBay pour cet article.
    assert not [x for x in ebay.appels if x["methode"] == "PUT"]


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------

def test_pages_de_l_atelier(app, client, conn):
    app.config["PAGE_ERREUR"] = True
    a, b = deux_produits(conn)
    page = client.get("/ebay/revue").get_data(as_text=True)
    assert "Atelier d'annonces" in page and 'data-cocher-groupe="type-ECR"' in page
    assert 'data-cocher-groupe="grade-A"' in page and 'data-cocher-groupe="grade-B"' in page
    # Modification groupée depuis la page : les cases cochées restent cochées après.
    r = client.post("/ebay/revue", data={"action": "groupe", "groupe_action": "prix", "g_mode": "fixer",
                                         "g_valeur": "35", "publier": [a["code"], b["code"]],
                                         "lignes": [a["code"], b["code"]]})
    assert r.status_code == 302 and "coches=" in r.headers["Location"]
    page = client.get(r.headers["Location"]).get_data(as_text=True)
    assert "2 annonce(s) modifiée(s)" in page
    assert float(produits_ebay.brouillon(conn, produits.produit_par_code(conn, b["code"]))["prix"]) == 35
    # Sans modification choisie : message clair.
    r = client.post("/ebay/revue", data={"action": "groupe", "publier": [a["code"]], "lignes": [a["code"]]},
                    follow_redirects=True)
    assert "Choisissez la modification" in r.get_data(as_text=True)

    # Fiches commerciales : liste, aperçu sur un vrai produit, enregistrement, application aux brouillons.
    assert "Fiches commerciales" in client.get("/ebay/fiches").get_data(as_text=True)
    page = client.get("/ebay/fiches/ECR").get_data(as_text=True)
    assert "Couleur du capot" in page and a["code"] in page and "laissée" in page
    r = client.post("/ebay/fiches/ECR", data={"action": "enregistrer", "titre": "{titre_auto}",
                                              "description": "Taille {frequence}"}, follow_redirects=True)
    assert "inconnu" in r.get_data(as_text=True) and not fiches.fiche(conn, "ECR")["personnalisee"]
    client.post("/ebay/fiches/ECR", data={"action": "enregistrer", "titre": "{titre_auto} Testé",
                                          "description": "# {titre}\nRéférence : {reference}"})
    assert fiches.fiche(conn, "ECR")["personnalisee"]
    r = client.post("/ebay/fiches/ECR", data={"action": "appliquer"}, follow_redirects=True)
    assert "2 brouillon(s)" in r.get_data(as_text=True)
    assert produits_ebay.brouillon(conn, produits.produit_par_code(conn, a["code"]))["titre"].endswith("Testé")
    client.post("/ebay/fiches/ECR", data={"action": "reinitialiser"})
    assert not fiches.fiche(conn, "ECR")["personnalisee"]
    assert client.get("/ebay/fiches/XYZ").status_code == 404

    # Aperçu de l'annonce : rien n'est envoyé, le contrôle est affiché.
    page = client.get(f"/ebay/apercu/{a['code']}").get_data(as_text=True)
    assert "Aper\u00e7u de l&#39;annonce" in page and "Pas encore publiable" in page and "photo" in page
    assert client.get("/ebay/apercu/PR-99999").status_code == 404
