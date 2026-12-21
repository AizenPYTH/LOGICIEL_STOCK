"""Palettes qui contiennent des pièces ou des téléphones (pas des MacBook) ; diagnostic ; recherche MacBook."""

from stock import services
from test_atelier_v2 import macs_recus


def _cat(conn, code):
    return conn.execute("SELECT id FROM categories WHERE code = ?", (code,)).fetchone()[0]


def test_palette_d_ecrans_et_de_telephones(client, conn):
    r = client.post("/reception", data={"fournisseur": "Grossiste écrans", "date_reception": "2026-12-21",
                                        "prix_achat": "900", "contenu": "pieces"})
    assert "/pieces" in r.headers["Location"]
    lot = conn.execute("SELECT * FROM lots ORDER BY id DESC LIMIT 1").fetchone()
    page = client.get(f"/lots/{lot['code']}/pieces").get_data(as_text=True)
    assert "Téléphone" in page and "Écran complet" in page
    r = client.post(f"/lots/{lot['code']}/pieces", data={
        "nb_lignes": "3",
        "categorie_0": str(_cat(conn, "ECR")), "reference_0": "A1706", "couleur_0": "Gris sidéral", "quantite_0": "12",
        "etat_0": "fonctionnel", "grade_0": "A", "origine_0": "inconnue",
        "categorie_1": str(_cat(conn, "TEL")), "reference_1": "iPhone 13", "quantite_1": "5",
        "etat_1": "fonctionnel", "grade_1": "B", "origine_1": "inconnue",
        "categorie_2": ""})
    assert r.status_code == 302
    n = lambda code: conn.execute("SELECT COUNT(*) FROM pieces p JOIN categories c ON c.id = p.categorie_id"  # noqa: E731
                                  " JOIN macs m ON m.id = p.mac_id WHERE m.lot_id = ? AND c.code = ?", (lot["id"], code)).fetchone()[0]
    assert n("ECR") == 12 and n("TEL") == 5
    # Pas de faux MacBook : la palette compte 0 Mac, le prix n'est pas réparti
    assert next(x for x in services.lots(conn) if x["id"] == lot["id"])["nb_macs"] == 0
    assert conn.execute("SELECT prix_achat FROM lots WHERE id = ?", (lot["id"],)).fetchone()[0] == 900
    fiche = client.get(f"/lots/{lot['code']}").get_data(as_text=True)
    assert "Pièces et téléphones reçus" in fiche and "IPHONE 13" in fiche
    assert "UNI-" not in client.get("/macs").get_data(as_text=True)
    # Ligne incomplète : message clair, rien de créé
    page = client.post(f"/lots/{lot['code']}/pieces", data={"nb_lignes": "1", "categorie_0": str(_cat(conn, "TEL")),
                                                           "reference_0": "", "quantite_0": "2"}).get_data(as_text=True)
    assert "Ligne 1" in page and "modèle du téléphone" in page and n("TEL") == 5


def test_diagnostic_precedent_et_grade(client, conn):
    macs = macs_recus(conn, "2 A1466")
    conn.commit()
    premier = macs[0]["code"]
    r = client.post(f"/macs/{premier}/diagnostic", data={"suite": "suivant", "grade_final": "A"})
    assert f"precedent={premier}" in r.headers["Location"]
    assert services.mac_par_code(conn, premier)["grade"] == "A"
    page = client.get(r.headers["Location"]).get_data(as_text=True)
    assert f"Mac précédent ({premier})" in page and 'name="grade_final"' in page
    assert 'value="fiche" class="primaire"' in page


def test_recherche_macbook_par_reference_pendant_la_frappe(client, conn):
    macs_recus(conn, "2 A1706\n1 A1466")
    conn.commit()
    page = client.get("/macs?q=A1706").get_data(as_text=True)
    assert 'data-recherche-auto="#resultats-macs"' in page and 'id="resultats-macs"' in page
    assert page.count('name="codes"') == 2
