"""Recherche rapide d'un MacBook par modèle dans les palettes (liste des palettes et fiche d'une palette)."""

from test_atelier_v2 import macs_recus

from stock import services


def _deux_palettes(conn):
    a = macs_recus(conn, "2 A1466")
    b = macs_recus(conn, "1 A1706")
    conn.execute("UPDATE macs SET couleur = 'Gris sidéral', numero_serie = 'C02XYZ123ABC' WHERE id = ?", (b[0]["id"],))
    conn.commit()
    return a, b


def test_recherche_par_reference_et_par_nom(client, conn):
    a, b = _deux_palettes(conn)
    page = client.get("/lots?q=a1706").get_data(as_text=True)
    assert "data-resultats-macs" in page and b[0]["code"] in page and a[0]["code"] not in page.split("data-resultats-macs")[1].split("</section>")[0]
    assert f'href="/macs/{b[0]["code"]}"' in page and "Ouvrir la fiche" in page
    # Par le nom du modèle (venu de la base Apple), sans accents ni guillemets, plusieurs mots.
    bloc = client.get('/lots?q=Pro 13"').get_data(as_text=True).split("data-resultats-macs")[1].split("</section>")[0]
    assert b[0]["code"] in bloc and a[0]["code"] not in bloc
    bloc = client.get("/lots?q=air 13").get_data(as_text=True).split("data-resultats-macs")[1].split("</section>")[0]
    assert a[0]["code"] in bloc and a[1]["code"] in bloc and b[0]["code"] not in bloc
    bloc = client.get("/lots?q=gris sideral").get_data(as_text=True).split("data-resultats-macs")[1].split("</section>")[0]
    assert b[0]["code"] in bloc and a[0]["code"] not in bloc
    bloc = client.get("/lots?q=XYZ123").get_data(as_text=True).split("data-resultats-macs")[1].split("</section>")[0]
    assert b[0]["code"] in bloc


def test_recherche_dans_une_palette(client, conn):
    a, b = _deux_palettes(conn)
    lot_a = services.mac_par_code(conn, a[0]["code"])["lot_code"]
    bloc = client.get(f"/lots/{lot_a}?q=A1706").get_data(as_text=True)
    assert "Aucun MacBook ne correspond" in bloc
    bloc = client.get(f"/lots/{lot_a}?q=A1466").get_data(as_text=True).split("data-resultats-macs")[1].split("</section>")[0]
    assert a[0]["code"] in bloc and a[1]["code"] in bloc and b[0]["code"] not in bloc


def test_sans_recherche_rien_ne_change(client, conn):
    _deux_palettes(conn)
    page = client.get("/lots").get_data(as_text=True)
    assert "Chercher un MacBook" in page and "data-resultats-macs" not in page
