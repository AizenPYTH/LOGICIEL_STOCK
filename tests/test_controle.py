"""Contrôle à la chaîne des écrans reçus seuls : grade, défauts, photos, annonces séparées."""

from stock import fiches, produits, services
from test_palette_pieces import _cat


def recevoir_ecrans(client, conn, n=4, grade="B"):
    client.post("/reception", data={"fournisseur": "Grossiste écrans", "date_reception": "2026-12-22",
                                    "prix_achat": "900", "contenu": "pieces"})
    lot = conn.execute("SELECT * FROM lots ORDER BY id DESC LIMIT 1").fetchone()
    client.post(f"/lots/{lot['code']}/pieces", data={
        "nb_lignes": "1", "categorie_0": str(_cat(conn, "ECR")), "reference_0": "A1706", "couleur_0": "Gris sidéral",
        "quantite_0": str(n), "etat_0": "fonctionnel", "grade_0": grade, "origine_0": "inconnue"})
    codes = [r[0] for r in conn.execute("SELECT p.code FROM pieces p JOIN macs m ON m.id = p.mac_id"
                                        " WHERE m.lot_id = ? ORDER BY p.id", (lot["id"],))]
    return lot, codes


def test_controle_a_la_chaine(client, conn):
    lot, (e1, e2, e3, e4) = recevoir_ecrans(client, conn)
    page = client.get("/controle").get_data(as_text=True)
    assert e1 in page and "4 écrans à contrôler" in page and "Petite tache jaunâtre" in page
    assert "/controle\"" in client.get("/").get_data(as_text=True)
    # 1 : parfait grade A ; 2 : parfait grade A ; 3 : petite tache, grade B ; 4 : HS
    r = client.post("/controle", data={"piece": e1, "etat_technique": "fonctionnel", "grade": "A"})
    assert r.status_code == 302 and f"precedent={e1}" in r.headers["Location"]
    assert e2 in client.get(r.headers["Location"]).get_data(as_text=True)
    client.post("/controle", data={"piece": e2, "etat_technique": "fonctionnel", "grade": "A"})
    client.post("/controle", data={"piece": e3, "etat_technique": "fonctionnel", "grade": "B",
                                   "defaut": ["tache_petite", "coque"], "autre": ""})
    client.post("/controle", data={"piece": e4, "etat_technique": "defectueux"})
    p = {c: services.piece_par_code(conn, c) for c in (e1, e2, e3, e4)}
    assert all(x["controle_le"] for x in p.values())
    assert p[e1]["groupe_id"] == p[e2]["groupe_id"]                    # parfaits identiques : une annonce × 2
    assert p[e3]["groupe_id"] not in (p[e1]["groupe_id"], p[e4]["groupe_id"])
    assert (p[e3]["grade"], p[e3]["dommage"]) == ("B", 1)
    assert p[e3]["dommage_note"] == "Petite tache jaunâtre visible sur fond blanc, coque (capot arrière) marquée"
    assert (p[e4]["grade"], p[e4]["etat_technique"]) == ("HS", "defectueux")
    assert "Rien à contrôler" in client.get("/controle").get_data(as_text=True)
    # Annonce de l'écran taché : défaut dans le titre et la description
    pr = produits.produit_de_piece(conn, p[e3])
    texte = fiches.pour_produit(conn, pr)
    assert "Petite Tache" in texte["titre"] and len(texte["titre"]) <= 80
    assert "Défaut constaté : Petite tache jaunâtre visible sur fond blanc" in texte["description"]
    pr_ok = produits.produit_de_piece(conn, p[e1])
    assert "Défaut" not in fiches.pour_produit(conn, pr_ok)["description"] and pr_ok["disponibles"] == 2


def test_controle_corrige_et_refuse_sans_grade(client, conn):
    lot, (e1, e2) = recevoir_ecrans(client, conn, 2)
    page = client.post("/controle", data={"piece": e1, "etat_technique": "fonctionnel"}, follow_redirects=True)
    assert "Choisissez le grade" in page.get_data(as_text=True)
    assert services.piece_par_code(conn, e1)["controle_le"] is None
    client.post("/controle", data={"piece": e1, "etat_technique": "fonctionnel", "grade": "B", "defaut": "pixel"})
    # Revenir dessus (scan) : elle s'ouvre avec ce qui a été coché, et redevient parfaite si on décoche tout
    page = client.get(f"/controle?code={e1}").get_data(as_text=True)
    assert "déjà contrôlée" in page and 'value="pixel" checked' in page
    client.post("/controle", data={"piece": e1, "etat_technique": "fonctionnel", "grade": "B"})
    p1 = services.piece_par_code(conn, e1)
    assert (p1["dommage"], p1["dommage_note"], p1["defauts"]) == (0, None, None)
    assert client.get(f"/controle/{e1}/photos").status_code == 200
    assert e2 in client.get(f"/controle?lot={lot['code']}").get_data(as_text=True)


def test_formulaire_vide_ne_desactive_pas_les_types_de_pieces(client, conn):
    actives = lambda: conn.execute("SELECT COUNT(*) FROM categories WHERE actif = 1").fetchone()[0]  # noqa: E731
    avant = actives()
    page = client.post("/parametres/donnees", data={"nouveau_code": "", "nouveau_nom": ""}, follow_redirects=True)
    assert "Indiquez le code" in page.get_data(as_text=True)
    client.post("/parametres/donnees", data={})
    assert actives() == avant > 0
    cat = conn.execute("SELECT id FROM categories WHERE code = 'ECR'").fetchone()[0]
    ids = [r[0] for r in conn.execute("SELECT id FROM categories WHERE actif = 1 AND id != ?", (cat,))]
    client.post("/parametres/donnees", data={"action": "nomenclature", **{f"actif_{i}": "1" for i in ids}})
    assert actives() == avant - 1
