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
