"""Parcours simple depuis la fiche du Mac : je coche ce que je vends → pièces, étiquettes, atelier d'annonces."""

from stock import atelier, services
from test_atelier_v2 import lot_vide


def _mac(conn, grade="A"):
    lot = lot_vide(conn)
    code = services.creer_mac(conn, "Ali", lot, None, None, "A1466", "Argent", None, grade)
    conn.commit()
    return services.mac_par_code(conn, code)


def test_fiche_du_mac_propose_la_vente(client, conn):
    m = _mac(conn)
    page = client.get(f"/macs/{m['code']}").get_data(as_text=True)
    assert "Vendre les pièces de ce Mac" in page and 'name="vendre"' in page
    assert f'action="/macs/{m["code"]}/vendre"' in page


def test_vendre_la_selection(client, conn):
    m = _mac(conn)
    plan = atelier.plan_demontage(conn, m)
    parents = [l for l in plan if not l["parent"]]
    choisies = [l for l in parents if l["code"] in ("ECR", "TC", "CM", "COQ")] or parents[:3]
    enfants = [l for l in plan if l["parent"] == "TC" and l["decision"] == "ensemble"]
    r = client.post(f"/macs/{m['code']}/vendre",
                    data={"vendre": [str(l["id"]) for l in choisies + enfants],
                          **{f"grade_{l['id']}": "C" for l in choisies}})
    assert r.status_code == 302 and "/ebay/revue?codes=PR-" in r.headers["Location"]
    vente = conn.execute("SELECT * FROM pieces WHERE mac_id = ? AND statut = 'en_stock'", (m["id"],)).fetchall()
    assert len(vente) == len(choisies)
    assert {p["grade"] for p in vente} == {"C"}
    # Composants du top case : restés dedans, pas vendus à part
    if enfants:
        assert conn.execute("SELECT COUNT(*) FROM pieces WHERE mac_id = ? AND statut = 'integree'", (m["id"],)).fetchone()[0] == len(enfants)
    # Toutes les étiquettes d'un coup
    file = {x[0] for x in conn.execute("SELECT code FROM impressions")}
    assert file == {p["code"] for p in vente}
    # Brouillons d'annonces dans l'atelier, rien publié
    annonces = conn.execute("SELECT statut FROM annonces").fetchall()
    assert annonces and {a[0] for a in annonces} <= {"brouillon"}
    assert client.get(r.headers["Location"]).status_code == 200
    # Recliquer : pas de doublon de pièces ni d'étiquettes
    r = client.post(f"/macs/{m['code']}/vendre", data={"vendre": [str(l["id"]) for l in choisies + enfants]})
    assert conn.execute("SELECT COUNT(*) FROM pieces WHERE mac_id = ? AND statut = 'en_stock'", (m["id"],)).fetchone()[0] == len(choisies)
    assert conn.execute("SELECT COUNT(*) FROM impressions").fetchone()[0] == len(vente)
    assert "déjà imprimées" in client.get(r.headers["Location"]).get_data(as_text=True)


def test_rien_coche(client, conn):
    m = _mac(conn)
    r = client.post(f"/macs/{m['code']}/vendre", data={})
    assert r.status_code == 302
    assert "Cochez au moins une pièce" in client.get(r.headers["Location"]).get_data(as_text=True)
    assert conn.execute("SELECT COUNT(*) FROM pieces").fetchone()[0] == 0


def test_mode_navigateur_ouvre_la_page_d_etiquettes(client, conn):
    m = _mac(conn)
    conn.execute("INSERT OR REPLACE INTO parametres (cle, valeur) VALUES ('imprimante_mode', 'navigateur')")
    conn.commit()
    premiere = atelier.plan_demontage(conn, m)[0]
    r = client.post(f"/macs/{m['code']}/vendre", data={"vendre": [str(premiere["id"])]})
    assert "/etiquettes/apercu" in r.headers["Location"] and "imprimer=1" in r.headers["Location"]


def test_composant_vendu_a_part(client, conn):
    m = _mac(conn)
    plan = atelier.plan_demontage(conn, m)
    top = next(l for l in plan if l["code"] == "TC")
    clavier = next(l for l in plan if l["parent"] == "TC" and l["decision"] == "ensemble")
    client.post(f"/macs/{m['code']}/vendre",
                data={"vendre": [str(top["id"]), str(clavier["id"])], "a_part": [str(clavier["id"])]})
    statuts = {r["categorie_id"]: r["statut"] for r in conn.execute("SELECT * FROM pieces WHERE mac_id = ?", (m["id"],))}
    assert statuts == {top["id"]: "en_stock", clavier["id"]: "en_stock"}
    assert conn.execute("SELECT COUNT(*) FROM impressions").fetchone()[0] == 2
