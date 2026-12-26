from stock import services, etiquettes


def test_bac_au_nom_libre_trouve_et_imprimable(conn):
    for nom in ["R-05", "B-01", "ECRAN", "12", "P-01", "BAC01"]:
        code = services.creer_bac(conn, "t", None, nom=nom); conn.commit()
        assert services.resoudre(conn, code)["type"] == "bac"
        assert etiquettes.etiquette_pour(conn, code) is not None
