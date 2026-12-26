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


