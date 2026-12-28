"""Supprimer un Mac, une palette, une pièce : garde-fous, sauvegarde avant, historique gardé."""

import io

from stock import atelier, db, sauvegardes, services
from test_atelier_v2 import lot_vide


def _mac(conn, lot=None):
    lot = lot or lot_vide(conn)
    code = services.creer_mac(conn, "Ali", lot, None, None, "A1466", "Argent", None, "B")
    conn.commit()
    return services.mac_par_code(conn, code)


def _vendre(client, conn, m, codes=("ECR", "TC", "CM")):
    plan = atelier.plan_demontage(conn, m)
    choisies = [l for l in plan if not l["parent"] and l["code"] in codes]
    client.post(f"/macs/{m['code']}/vendre", data={"vendre": [str(l["id"]) for l in choisies]})
    return conn.execute("SELECT * FROM pieces WHERE mac_id = ? ORDER BY id", (m["id"],)).fetchall()


def _sauvegardes_avant_suppression(app):
    return [s for s in sauvegardes.lister(app.config["DOSSIER_DONNEES"]) if s["type"] == "avant-suppression"]


def test_supprimer_un_mac_et_ses_pieces(client, conn, app):
    m = _mac(conn)
    pieces = _vendre(client, conn, m)
    assert pieces and conn.execute("SELECT COUNT(*) FROM annonces").fetchone()[0]
    page = client.get(f"/macs/{m['code']}").get_data(as_text=True)
    assert "Supprimer ce Mac" in page and f'action="/macs/{m["code"]}/supprimer"' in page

    r = client.post(f"/macs/{m['code']}/supprimer")
    assert r.status_code == 302 and "/lots/" in r.headers["Location"]
    assert "supprimé avec ses" in client.get(r.headers["Location"]).get_data(as_text=True)
    assert conn.execute("SELECT COUNT(*) FROM macs").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM pieces").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM annonces").fetchone()[0] == 0          # brouillons
    assert conn.execute("SELECT COUNT(*) FROM impressions WHERE statut = 'en_attente'").fetchone()[0] == 0
    # Trace dans l'historique, sauvegarde juste avant, code jamais réutilisé.
    hist = services.historique(conn, m["code"], 5)
    assert hist[0]["action"] == "Mac supprimé" and pieces[0]["code"] in hist[0]["details"]
    assert len(_sauvegardes_avant_suppression(app)) == 1
    nouveau = _mac(conn)
    assert nouveau["code"] != m["code"]


def test_piece_vendue_bloque_la_suppression(client, conn):
    m = _mac(conn)
    pieces = _vendre(client, conn, m)
    conn.execute("UPDATE pieces SET statut = 'vendue' WHERE id = ?", (pieces[0]["id"],))
    conn.commit()
    page = client.get(f"/macs/{m['code']}").get_data(as_text=True)
    assert "Suppression impossible pour l'instant" in page and "est vendue" in page
    r = client.post(f"/macs/{m['code']}/supprimer", follow_redirects=True)
    assert "Suppression impossible" in r.get_data(as_text=True)
    assert conn.execute("SELECT COUNT(*) FROM macs").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM pieces").fetchone()[0] == len(pieces)


def test_annonce_en_ligne_bloque_la_suppression(client, conn):
    m = _mac(conn)
    pieces = _vendre(client, conn, m)
    conn.execute("UPDATE annonces SET statut = 'publiee' WHERE produit_id = (SELECT id FROM produits WHERE groupe_id = ?)",
                 (pieces[0]["groupe_id"],))
    conn.commit()
    r = client.post(f"/macs/{m['code']}/supprimer", follow_redirects=True)
    assert "annonce eBay en ligne du produit" in r.get_data(as_text=True)
    assert conn.execute("SELECT COUNT(*) FROM pieces").fetchone()[0] == len(pieces)


def test_supprimer_une_piece(client, conn):
    m = _mac(conn)
    pieces = _vendre(client, conn, m)
    p = pieces[0]
    assert "Supprimer cette pièce" in client.get(f"/pieces/{p['code']}").get_data(as_text=True)
    r = client.post(f"/pieces/{p['code']}/supprimer")
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/macs/{m['code']}")
    restantes = {x["code"] for x in conn.execute("SELECT code FROM pieces")}
    assert p["code"] not in restantes and len(restantes) >= len(pieces) - 1 - 10
    assert services.historique(conn, p["code"], 3)[0]["action"] == "Pièce supprimée"


def test_supprimer_les_mac_coches_d_une_palette(client, conn):
    lot = lot_vide(conn)
    a, b, c = _mac(conn, lot), _mac(conn, lot), _mac(conn, lot)
    page = client.get(f"/lots/{lot['code']}").get_data(as_text=True)
    assert "Supprimer les Mac cochés" in page
    client.post(f"/lots/{lot['code']}/supprimer-macs", data={"codes": [a["code"], c["code"]]})
    assert [x[0] for x in conn.execute("SELECT code FROM macs")] == [b["code"]]


def test_supprimer_une_palette(client, conn, app):
    lot = lot_vide(conn)
    m = _mac(conn, lot)
    _vendre(client, conn, m)
    client.post(f"/lots/{lot['code']}/documents", data={"documents": (io.BytesIO(b"facture"), "facture.pdf")},
                content_type="multipart/form-data")
    client.post(f"/lots/{lot['code']}/frais", data={"type": "transport", "montant": "90", "libelle": "Port"})
    assert "Supprimer la palette" in client.get(f"/lots/{lot['code']}").get_data(as_text=True)

    # Plus rien à taper : un clic (fenêtre OK / Annuler dans la page), sauvegarde faite juste avant.
    r = client.post(f"/lots/{lot['code']}/supprimer")
    assert r.status_code == 302 and r.headers["Location"].endswith("/lots")
    for table in ("lots", "macs", "pieces", "documents", "frais_lots", "imports"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table
    assert services.historique(conn, lot["code"], 3)[0]["action"] == "Palette supprimée"
    assert len(_sauvegardes_avant_suppression(app)) == 1
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_scanner_un_code_supprime(client, conn):
    m = _mac(conn)
    client.post(f"/macs/{m['code']}/supprimer")
    page = client.get(f"/recherche-produit?code={m['code']}").get_data(as_text=True)
    assert f"{m['code']} a été supprimé" in page and "Mac supprimé le" in page
    r = client.post("/api/scan", json={"code": m["code"]})
    assert "a été supprimé le" in r.get_json()["message"]


def test_suppression_groupee_palettes_et_bacs(client, app):
    conn = db.connecter(app.config["CHEMIN_DB"])
    a, b = lot_vide(conn), lot_vide(conn)
    _mac(conn, a)
    conn.commit()
    r = client.post("/lots/supprimer", data={"lots": [a["code"], b["code"]]}, follow_redirects=True)
    assert "2 palette(s) supprimée(s)" in r.get_data(as_text=True)
    assert conn.execute("SELECT COUNT(*) FROM lots WHERE code IN (?, ?)", (a["code"], b["code"])).fetchone()[0] == 0
    assert len(_sauvegardes_avant_suppression(app)) == 1   # une seule sauvegarde pour le lot

    cat = conn.execute("SELECT id FROM categories WHERE code = 'ECR'").fetchone()["id"]
    b1 = services.creer_bac(conn, "t", cat, nom="R-91")
    b2 = services.creer_bac(conn, "t", cat, nom="R-92")
    conn.commit()
    page = client.get("/rangement").get_data(as_text=True)
    assert 'name="bacs" value="R-91"' in page and "Supprimer la sélection" in page
    r = client.post("/bacs/supprimer", data={"bacs": [b1, b2]}, follow_redirects=True)
    assert "2 bac(s) supprimé(s)" in r.get_data(as_text=True)
    assert conn.execute("SELECT COUNT(*) FROM bacs WHERE code IN ('R-91', 'R-92')").fetchone()[0] == 0
    conn.close()
