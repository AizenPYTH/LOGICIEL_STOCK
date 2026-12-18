"""Étape Rangement : scan de la pièce ou du produit, scan du bac, enregistrement seulement si les deux sont valides."""

from test_atelier_v2 import categorie, macs_recus

import outils
from stock import produits, services


def _stock(conn):
    """Un Mac démonté : 2 SSD (un produit) et un écran, puis des bacs créés (rien n'est rangé d'office)."""
    mac = macs_recus(conn, "1 A1466")[0]
    ssd, ecr = categorie(conn, "SSD")["id"], categorie(conn, "ECR")["id"]
    codes = outils.demonter(conn, "Ali", mac, [{"categorie_id": ssd, "quantite": 2, "grade": "A"},
                                                {"categorie_id": ecr, "grade": "B"}])
    bac_ssd = services.creer_bac(conn, "Ali", ssd, "Étagère S1")
    bac_ecr = services.creer_bac(conn, "Ali", ecr, "Étagère E1")
    bac_mix = services.creer_bac(conn, "Ali", None, "Carton")
    conn.commit()
    pieces = {services.piece_par_code(conn, c)["categorie_code"]: services.piece_par_code(conn, c) for c in codes}
    return pieces, bac_ssd, bac_ecr, bac_mix


def test_page_rangement_dans_le_menu(client):
    page = client.get("/rangement").get_data(as_text=True)
    assert "1. Pièce ou produit à ranger" in page and "2. Bac de destination" in page
    assert "data-enregistrer disabled" in page                       # bouton bloqué tant que rien n'est scanné
    assert 'href="/rangement"' in client.get("/").get_data(as_text=True)


def test_ranger_une_piece(client, conn):
    pieces, _, bac_ecr, _ = _stock(conn)
    ecran = pieces["ECR"]
    r = client.post("/api/rangement/verifier", json={"article": ecran["code"].lower()})
    assert r.json["ok"] and r.json["code"] == ecran["code"] and "aucun bac" in r.json["message"]
    r = client.post("/api/rangement/verifier", json={"article": ecran["code"], "bac": bac_ecr})
    assert r.json["ok"] and r.json["code"] == bac_ecr and "Étagère E1" in r.json["message"]
    assert services.piece_par_code(conn, ecran["code"])["bac_id"] is None     # la vérification n'écrit rien

    r = client.post("/rangement", data={"article": ecran["code"], "bac": bac_ecr})
    assert r.status_code == 302
    p = services.piece_par_code(conn, ecran["code"])
    assert p["bac_code"] == bac_ecr and p["emplacement"] == "Étagère E1"
    page = client.get("/rangement").get_data(as_text=True)
    assert f"{ecran['code']} rangé dans {bac_ecr}" in page and "Derniers rangements" in page


def test_ranger_un_produit_range_toutes_ses_pieces(client, conn):
    pieces, bac_ssd, _, _ = _stock(conn)
    produit = produits.produit_de_piece(conn, pieces["SSD"])
    r = client.post("/api/rangement/verifier", json={"article": produit["code"]})
    assert r.json["ok"] and "2 pièce(s)" in r.json["message"]
    client.post("/rangement", data={"article": produit["code"], "bac": bac_ssd})
    assert [p["bac_code"] for p in produits.pieces_du_groupe(conn, produit["groupe_id"])] == [bac_ssd, bac_ssd]


def test_scans_manquants_ou_invalides_refuses(client, conn):
    pieces, bac_ssd, bac_ecr, bac_mix = _stock(conn)
    ecran = pieces["ECR"]["code"]
    cas = [
        ({"article": "", "bac": bac_ecr}, "Scannez d'abord la pièce ou le produit"),
        ({"article": ecran, "bac": ""}, "Scannez le bac de destination"),
        ({"article": "P-999999", "bac": bac_ecr}, "Code inconnu"),
        ({"article": ecran, "bac": "BAC-XXX-99"}, "Bac inconnu"),
        ({"article": bac_ecr, "bac": bac_ecr}, "est un bac"),
        ({"article": ecran, "bac": ecran}, "n'est pas un bac"),
        ({"article": ecran, "bac": bac_ssd}, "ce bac est réservé"),             # mauvaise catégorie
        ({"article": "MAC-001", "bac": bac_ecr}, "ni une pièce ni un produit"),
    ]
    for data, attendu in cas:
        r = client.post("/api/rangement/verifier", json=data)
        assert not r.json["ok"] and attendu in r.json["message"], (data, r.json)
        page = client.post("/rangement", data=data).get_data(as_text=True)
        assert attendu.replace("'", "&#39;") in page, data
    assert services.piece_par_code(conn, ecran)["bac_id"] is None
    assert conn.execute("SELECT COUNT(*) FROM historique WHERE action = 'Rangée'").fetchone()[0] == 0
    # Un bac sans catégorie accepte tout.
    assert client.post("/rangement", data={"article": ecran, "bac": bac_mix}).status_code == 302
    assert services.piece_par_code(conn, ecran)["bac_code"] == bac_mix


def test_piece_vendue_ou_dans_un_ensemble_ne_se_range_pas(client, conn):
    pieces, _, _, _ = _stock(conn)
    services.sortir_piece(conn, "Ali", pieces["ECR"]["code"], "vendue")
    conn.commit()
    r = client.post("/api/rangement/verifier", json={"article": pieces["ECR"]["code"]})
    assert not r.json["ok"] and "ne se range pas" in r.json["message"]


def test_deja_range_au_meme_endroit(client, conn):
    pieces, _, bac_ecr, _ = _stock(conn)
    ecran = pieces["ECR"]["code"]
    client.post("/rangement", data={"article": ecran, "bac": bac_ecr})
    r = client.post("/api/rangement/verifier", json={"article": ecran, "bac": bac_ecr})
    assert r.json["ok"] and r.json["deja"]
    client.post("/rangement", data={"article": ecran, "bac": bac_ecr})
    assert "déjà à cet emplacement" in client.get("/rangement").get_data(as_text=True)
