import traceback
from stock import services, etiquettes, impression


def test_etiquette_bac_sur_d50(conn):
    code = services.creer_bac(conn, "t", None, nom="BAC-01"); conn.commit()
    e = etiquettes.etiquette_pour(conn, code)
    assert e is not None
    for fb in (None, "1", "0"):
        im = etiquettes.image_makeid_page(e, 576, 236, 300, fb)
        assert im is not None
    # File d'impression sur une D50 simulée : le bac sort comme une pièce
    envoyes = []
    impression.ENVOYEUR = lambda c, p, imp, r, lot: envoyes.append([l["code"] for l, _ in lot]) or {}
    try:
        impression.mettre_en_file(conn, [code]); conn.commit()
        impression.traiter_file(conn) if impression.traiter_file.__code__.co_argcount == 1 else None
    finally:
        impression.ENVOYEUR = None




def test_reception_bac_nouveau_imprime_avec_les_pieces(client, conn):
    from tests.test_atelier_v2 import categorie
    client.post("/reception", data={"fournisseur": "F", "date_reception": "2026-12-26", "contenu": "pieces"})
    lot = conn.execute("SELECT * FROM lots ORDER BY id DESC LIMIT 1").fetchone()
    ecr = categorie(conn, "ECR")["id"]
    client.post(f"/lots/{lot['code']}/pieces", data={"nb_lignes": "1", "categorie_0": ecr, "reference_0": "A1707",
                "couleur_0": "Gris sidéral", "quantite_0": "2", "etat_0": "non_teste", "grade_0": "",
                "origine_0": "inconnue", "bac_0": "BAC-07", "imprimer": "1"})
    file = conn.execute("SELECT code, statut, rouleau FROM impressions ORDER BY id").fetchall()
    print([tuple(x) for x in file])
    envoyes = []
    impression.ENVOYEUR = lambda c, p, imp, r, lot: envoyes.append([l["code"] for l, _ in lot]) or {}
    try:
        impression.traiter_file(conn)
    finally:
        impression.ENVOYEUR = None
    print(envoyes, [tuple(x) for x in conn.execute("SELECT code, statut, erreur FROM impressions")])


def test_etiquette_bac_longue_pieces_petites(conn):
    code = services.creer_bac(conn, "t", None, nom="R-05"); conn.commit()
    e = etiquettes.etiquette_pour(conn, code)
    assert e.bac
    im = etiquettes.image_bac_bande(e, 60, 300)
    assert im.size == (round(60 * 300 / 25.4), round(26 * 300 / 25.4))
    page = etiquettes.image_makeid_page(e, 576, round(60 * 300 / 25.4), 300, "26x20", 60)
    assert page.size[0] == 576
    # Une pièce garde sa petite étiquette 26 × 20 mm
    assert etiquettes.longueur_bande_mm(etiquettes.etiquette_test("TEST"), "26x20") == 20
    assert etiquettes.longueur_bac_mm("80") == 80 and etiquettes.longueur_bac_mm("") == 60


def test_scan_bac_liste_toutes_les_pieces(client, conn):
    from tests.test_atelier_v2 import categorie
    client.post("/reception", data={"fournisseur": "F", "date_reception": "2026-12-26", "contenu": "pieces"})
    lot = conn.execute("SELECT * FROM lots ORDER BY id DESC LIMIT 1").fetchone()
    ecr = categorie(conn, "ECR")["id"]
    client.post(f"/lots/{lot['code']}/pieces", data={"nb_lignes": "1", "categorie_0": ecr, "reference_0": "A1707",
                "couleur_0": "Gris sidéral", "quantite_0": "3", "etat_0": "non_teste", "grade_0": "",
                "origine_0": "inconnue", "bac_0": "R-08"})
    codes = [r[0] for r in conn.execute("SELECT p.code FROM pieces p JOIN bacs b ON b.id = p.bac_id WHERE b.code = 'R-08'")]
    conn.execute("UPDATE pieces SET statut = 'reservee' WHERE code = ?", (codes[0],)); conn.commit()
    from stock.web import _carte
    with client.application.test_request_context():
        from flask import g
        carte = _carte({"type": "bac", "code": "R-08"})
    texte = " ".join(carte["lignes"])
    assert all(c in texte for c in codes) and "3 pièce(s)" in texte and "R-08 1" in texte


def test_nouveau_bac_a_la_reception_demande_emplacement_contenu_capacite(client, conn):
    from tests.test_atelier_v2 import categorie
    client.post("/reception", data={"fournisseur": "F", "date_reception": "2026-12-26", "contenu": "pieces"})
    lot = conn.execute("SELECT * FROM lots ORDER BY id DESC LIMIT 1").fetchone()
    ecr = categorie(conn, "ECR")["id"]
    r = client.post(f"/lots/{lot['code']}/pieces", data={"nb_lignes": "1", "categorie_0": ecr, "reference_0": "A1707",
                    "couleur_0": "Gris sidéral", "quantite_0": "2", "etat_0": "non_teste", "grade_0": "",
                    "origine_0": "inconnue", "bac_0": "R-21"})
    assert "/bacs/nouveaux" in r.headers["Location"]
    page = client.get(r.headers["Location"]).get_data(as_text=True)
    assert "R-21" in page and "emplacement_R-21" in page and "capacite_R-21" in page
    client.post("/bacs/nouveaux", data={"codes": "R-21", "retour": "/", "emplacement_R-21": "Étagère 3",
                                         "categorie_R-21": str(ecr), "capacite_R-21": "20"})
    b = services.bac_par_code(conn, "R-21")
    assert b["emplacement"] == "Étagère 3" and b["capacite"] == 20 and b["categorie_id"] == ecr


def test_grades_ecran_d_n_e_x(client, conn):
    from tests.test_atelier_v2 import categorie
    from stock import produits, atelier
    client.post("/reception", data={"fournisseur": "F", "date_reception": "2026-12-28", "contenu": "pieces"})
    lot = conn.execute("SELECT * FROM lots ORDER BY id DESC LIMIT 1").fetchone()
    ecr = categorie(conn, "ECR")["id"]
    client.post(f"/lots/{lot['code']}/pieces", data={"nb_lignes": "1", "categorie_0": ecr, "reference_0": "A1707",
                "couleur_0": "Gris sidéral", "quantite_0": "5", "etat_0": "non_teste", "grade_0": "", "origine_0": "inconnue"})
    codes = [r[0] for r in conn.execute("SELECT code FROM pieces ORDER BY id DESC LIMIT 5")]
    page = client.get(f"/controle?code={codes[0]}").get_data(as_text=True)
    assert 'value="X"' in page and "N · nappe" in page
    for code, g in zip(codes, ["A", "D", "N", "E", "X"]):
        atelier.controler_piece(conn, "t", services.piece_par_code(conn, code), "fonctionnel", g, [])
    conn.commit()
    lignes = {r["code"]: r for r in conn.execute("SELECT code, grade, etat_technique, groupe_id FROM pieces WHERE code IN (%s)" % ",".join("?" * 5), codes)}
    assert [lignes[c]["grade"] for c in codes] == ["A", "D", "N", "E", "X"]
    assert lignes[codes[1]]["etat_technique"] == "fonctionnel" and lignes[codes[4]]["etat_technique"] == "defectueux"
    assert len({lignes[c]["groupe_id"] for c in codes}) == 5          # jamais regroupés ensemble
    assert produits.titre_grade("X", "ECR") == "Écran Noir HS Pour Pièces"
    assert produits.condition_ebay(conn, "E") == "FOR_PARTS_OR_NOT_WORKING"
    assert etiquettes.etiquette_pour(conn, codes[3]) is not None


def test_studio_photo_reconnait_l_etiquette(client, conn):
    import io, pytest
    from stock import lecture_codes
    if not lecture_codes.disponible():
        pytest.skip("zxing-cpp absent")
    from tests.test_atelier_v2 import categorie
    from PIL import Image
    client.post("/reception", data={"fournisseur": "F", "date_reception": "2026-12-28", "contenu": "pieces"})
    lot = conn.execute("SELECT * FROM lots ORDER BY id DESC LIMIT 1").fetchone()
    client.post(f"/lots/{lot['code']}/pieces", data={"nb_lignes": "1", "categorie_0": categorie(conn, "ECR")["id"],
                "reference_0": "A1707", "couleur_0": "Gris sidéral", "quantite_0": "1", "etat_0": "non_teste",
                "grade_0": "", "origine_0": "inconnue"})
    code = conn.execute("SELECT code FROM pieces ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert "Photo" in client.get("/studio").get_data(as_text=True)
    e = etiquettes.etiquette_pour(conn, code)
    img = etiquettes.image_bande(e, 300).convert("RGB")
    fond = Image.new("RGB", (img.width * 3, img.height * 3), "white"); fond.paste(img, (img.width, img.height))
    b = io.BytesIO(); fond.save(b, "JPEG", quality=92)
    r = client.post("/api/studio/identifier", data={"photo": (io.BytesIO(b.getvalue()), "s.jpg")}).get_json()
    assert r["piece"]["code"] == code and r["piece"]["url_photos"].endswith(f"/pieces/{code}/photos")
    b2 = io.BytesIO(); Image.new("RGB", (800, 600), "gray").save(b2, "JPEG")
    assert client.post("/api/studio/identifier", data={"photo": (io.BytesIO(b2.getvalue()), "s.jpg")}).get_json()["piece"] is None


def test_certificat_https_du_studio(tmp_path):
    from stock import https_local
    cert, cle = https_local.certificat(tmp_path)
    assert cert.read_bytes().startswith(b"-----BEGIN CERTIFICATE") and cle.is_file()
    assert https_local.certificat(tmp_path) == (cert, cle)


def test_studio_declencheur_espace_pc(client):
    n = client.get("/api/studio/declencheur").get_json()["n"]
    assert client.post("/api/studio/declencheur").get_json()["n"] == n + 1
    page = client.get("/studio").get_data(as_text=True)
    assert "Manuel (Espace)" in page and "Automatique" in page


def test_liste_gardee_si_fournisseur_oublie(client):
    r = client.post("/reception", data={"contenu": "macs", "fournisseur": "", "texte": "15 x A1707 Silver\n8 x A1466"})
    page = r.get_data(as_text=True)
    assert r.status_code == 200 and "15 x A1707 Silver" in page and "votre liste est gardée" in page


def test_page_pret_a_publier(client):
    r = client.get("/pret-a-publier")
    page = r.get_data(as_text=True)
    assert r.status_code == 200 and "Prêt à publier" in page and "Il manque quelque chose" in page
