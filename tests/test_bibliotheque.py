"""Bibliothèque de photos de référence : compatibilité vérifiée, années, source et licence, priorité aux photos
personnelles (écran, top case), jamais dans une annonce. Aucun accès réseau : téléchargement simulé."""

from test_atelier_v2 import categorie, macs_recus

import outils
from stock import bibliotheque, services
from test_ebay import JPEG


def entree(code, refs, annees=(), non_verifiees=(), n=1):
    return {"categorie_code": code, "nom": f"{code} test {n}", "numero_661": "923-00001",
            "references_verifiees": list(refs), "references_non_verifiees": list(non_verifiees), "annees": list(annees),
            "source_nom": "Source test", "source_url": f"https://exemple.test/p/{code}{n}",
            "image_url": f"https://exemple.test/i/{code}{n}.jpg", "licence": "Tous droits réservés",
            "usage_commercial": "non"}


def test_catalogue_livre_est_lisible():
    cat = bibliotheque.lire_catalogue(bibliotheque.CATALOGUE)
    assert len(cat["pieces"]) > 500 and "Meifixes" in cat["source"]
    for e in cat["pieces"]:
        assert e["references_verifiees"] and e["source_url"].startswith("https://meifixes.com/products/")
        assert e["image_url"].startswith("https://meifixes.com/cdn/shop/") and e["usage_commercial"] == "non"
        assert not {"A1281", "A1322", "A2669"} & set(e["references_verifiees"])   # n° de batterie, pas des Mac


def test_catalogue_iphone(conn):
    cat = bibliotheque.lire_catalogue(bibliotheque.CATALOGUES[1])
    assert len(cat["pieces"]) > 400 and "iFixit" in cat["source"]
    for e in cat["pieces"]:
        assert e["source_url"].startswith("https://www.ifixit.com/products/") and e["usage_commercial"] == "non"
        assert e["modele"].upper() in e["references_verifiees"]          # rangée par iFixit sous ce(s) modèle(s)
        assert all(r.startswith("IPHONE") for r in e["references_verifiees"])
    assert len({(e["source_url"], e["image_url"]) for e in cat["pieces"]}) == len(cat["pieces"])
    assert bibliotheque.nom_modele("IPHONE 13 PRO MAX") == "iPhone 13 Pro Max"


def test_page_bibliotheque_par_modele(app, client, conn, tmp_path):
    """Le catalogue entre tout seul ; un modèle montre ses composants ; l'image est téléchargée à l'affichage."""
    page = client.get("/bibliotheque").get_data(as_text=True)
    total = conn.execute("SELECT COUNT(*) FROM bibliotheque_photos").fetchone()[0]
    assert total > 1500 and not conn.execute("SELECT 1 FROM bibliotheque_photos WHERE fichier IS NOT NULL").fetchone()
    assert "/bibliotheque/modele/A1706" in page and "/bibliotheque/modele/IPHONE%2013" in page
    assert client.get("/bibliotheque").status_code == 200
    assert conn.execute("SELECT COUNT(*) FROM bibliotheque_photos").fetchone()[0] == total     # pas de doublon
    mac = client.get("/bibliotheque/modele/A1706").get_data(as_text=True)
    assert "Top case" in mac and "Écran complet" in mac and "/bibliotheque/" in mac
    tel = client.get("/bibliotheque/modele/IPHONE 13").get_data(as_text=True)
    assert "iPhone 13" in tel and "Batterie" in tel and "Caméras" in tel
    assert client.get("/bibliotheque/modele/A0000").status_code == 404
    ligne = conn.execute("SELECT * FROM bibliotheque_photos LIMIT 1").fetchone()
    assert bibliotheque.fichier_local(conn, tmp_path, ligne, telecharger=lambda url: JPEG)
    assert bibliotheque.fichier_local(conn, tmp_path, conn.execute("SELECT * FROM bibliotheque_photos WHERE id = ?",
                                      (ligne["id"],)).fetchone(), telecharger=lambda url: 1 / 0)   # gardée : pas de réseau
    autre = conn.execute("SELECT * FROM bibliotheque_photos WHERE id != ? LIMIT 1", (ligne["id"],)).fetchone()
    assert bibliotheque.fichier_local(conn, tmp_path, autre, telecharger=lambda url: 1 / 0) is None   # hors ligne


def test_import_et_compatibilite(app, conn, tmp_path):
    entrees = [entree("VEN", ["A1466"], [2013, 2017]), entree("VEN", ["A1466"], [2010], n=2),
               entree("TRK", [], non_verifiees=["A1466"]), entree("XXX", ["A1466"])]
    r = bibliotheque.importer(conn, tmp_path, entrees, telecharger=lambda url: JPEG)
    assert r["ajoutees"] == 3 and len(r["erreurs"]) == 1
    assert bibliotheque.importer(conn, tmp_path, entrees, telecharger=lambda url: JPEG)["deja"] == 3   # rien en double
    assert [x["nom"] for x in bibliotheque.pour(conn, "VEN", "A1466", 2015)] == ["VEN test 1"]
    assert [x["nom"] for x in bibliotheque.pour(conn, "VEN", "A1466", 2010)] == ["VEN test 2"]
    assert bibliotheque.pour(conn, "VEN", "A1466", None) == []        # année inconnue + source précise : rien
    assert bibliotheque.pour(conn, "TRK", "A1466") == []              # compatibilité non vérifiée : jamais affichée
    assert bibliotheque.pour(conn, "VEN", "A1708", 2015) == []
    assert (tmp_path / "bibliotheque").is_dir()
    # Une image qui n'en est pas une est refusée
    assert bibliotheque.importer(conn, tmp_path, [entree("HP", ["A1466"])], telecharger=lambda u: b"<html>")["erreurs"]


def test_fiche_piece_demontage_et_priorite_personnelle(app, client, conn):
    import pathlib
    dossier = pathlib.Path(app.config["DOSSIER_DONNEES"]) / "photos"
    bibliotheque.importer(conn, dossier, [entree("VEN", ["A1466"]), entree("ECR", ["A1466"])],
                          telecharger=lambda url: JPEG)
    conn.commit()
    mac = macs_recus(conn, "1 A1466")[0]
    codes = outils.demonter(conn, "Ali", mac, [{"categorie_id": categorie(conn, "VEN")["id"], "grade": "B"},
                                                {"categorie_id": categorie(conn, "ECR")["id"], "grade": "A"}])
    conn.commit()
    pieces = {services.piece_par_code(conn, c)["categorie_code"]: c for c in codes}
    fiche = client.get(f"/pieces/{pieces['VEN']}").get_data(as_text=True)
    assert "data-photos-reference" in fiche and "Source test" in fiche and "/bibliotheque/" in fiche
    ecran = client.get(f"/pieces/{pieces['ECR']}").get_data(as_text=True)
    assert "data-photos-reference" in ecran                            # aucune photo personnelle : référence montrée
    # Une photo personnelle de l'écran passe avant : la référence disparaît
    from stock import photos
    (dossier / "perso.jpg").write_bytes(JPEG)
    photos.ajouter(conn, "perso.jpg", piece_id=services.piece_par_code(conn, pieces["ECR"])["id"])
    conn.commit()
    assert "data-photos-reference" not in client.get(f"/pieces/{pieces['ECR']}").get_data(as_text=True)
    assert "ref-mini" in client.get(f"/macs/{mac['code']}/demontage").get_data(as_text=True)
    # Jamais dans les photos d'annonce
    assert not conn.execute("SELECT 1 FROM photos WHERE fichier LIKE 'VEN_%'").fetchone()
    page = client.get("/bibliotheque?type=VEN").get_data(as_text=True)
    assert "Usage commercial interdit" in page and "exemple.test" in page
    img = conn.execute("SELECT id FROM bibliotheque_photos LIMIT 1").fetchone()["id"]
    assert client.get(f"/bibliotheque/{img}/image").status_code == 200


def test_ajout_photo_personnelle(client, conn):
    import io
    r = client.post("/bibliotheque", data={"categorie_code": "VEN", "nom": "Ventilo", "references": "a1466, A1708",
                                           "photo": (io.BytesIO(JPEG), "v.jpg")}, content_type="multipart/form-data")
    assert r.status_code == 302
    ligne = conn.execute("SELECT * FROM bibliotheque_photos").fetchone()
    assert ligne["references_verifiees"] == "A1466,A1708" and ligne["usage_commercial"] == "oui"


def test_pose_automatique_sur_annonce_si_autorisee(app, client, conn):
    import pathlib
    from stock import produits
    from stock.ebay import produits_ebay
    from test_ebay import configurer
    configurer(conn)
    dossier = pathlib.Path(app.config["DOSSIER_DONNEES"]) / "photos"
    bibliotheque.importer(conn, dossier, [entree("VEN", ["A1466"]), entree("ECR", ["A1466"])], telecharger=lambda u: JPEG)
    mac = macs_recus(conn, "1 A1466")[0]
    codes = outils.demonter(conn, "Ali", mac, [{"categorie_id": categorie(conn, "VEN")["id"], "grade": "B"},
                                                {"categorie_id": categorie(conn, "ECR")["id"], "grade": "A"}])
    conn.commit()
    par_type = {services.piece_par_code(conn, c)["categorie_code"]: services.piece_par_code(conn, c) for c in codes}
    ven, ecr = (produits.produit_de_piece(conn, par_type[k]) for k in ("VEN", "ECR"))
    # Usage commercial interdit : rien n'est posé
    produits_ebay.preparer(conn, "Ali", [ven["code"]], dossier)
    assert not conn.execute("SELECT 1 FROM photos WHERE produit_id = ?", (ven["id"],)).fetchone()
    conn.execute("DELETE FROM annonces")
    assert bibliotheque.autoriser_source(conn, "Source test", "e-mail du 21/12/2026") == 2
    produits_ebay.preparer(conn, "Ali", [ven["code"], ecr["code"]], dossier)
    assert conn.execute("SELECT 1 FROM photos WHERE produit_id = ?", (ven["id"],)).fetchone()
    assert not conn.execute("SELECT 1 FROM photos WHERE produit_id = ?", (ecr["id"],)).fetchone()   # écran : jamais
    assert "Photos représentatives" in produits_ebay.brouillon(conn, produits.produit_par_code(conn, ven["code"]))["description"]
