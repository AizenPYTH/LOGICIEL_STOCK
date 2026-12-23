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


def test_liste_collee_de_pieces_sans_annee_ni_ports(client, conn):
    page = client.post("/reception", data={
        "fournisseur": "Grossiste écrans", "date_reception": "2026-12-22", "prix_achat": "900", "contenu": "pieces",
        "texte": "9 X A1932 gris\n21 X A1989 gris\n1 X A1706 argent\n3 top case A2338 gris\n5 x iPhone 13"},
        follow_redirects=True).get_data(as_text=True)
    assert "Thunderbolt" not in page and "Liste lue" in page
    assert 'value="A1932"' in page and 'value="21"' in page and 'value="Gris sidéral"' in page
    assert 'value="iPhone 13"' in page and 'value="A2338"' in page
    lot = conn.execute("SELECT * FROM lots ORDER BY id DESC LIMIT 1").fetchone()
    # Rien n'est créé tant que l'utilisateur n'a pas vérifié et enregistré
    assert conn.execute("SELECT COUNT(*) FROM macs WHERE lot_id = ?", (lot["id"],)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM imports WHERE lot_id = ?", (lot["id"],)).fetchone()[0] == 0
    import re
    sel = lambda i: re.search(rf'name="categorie_{i}">(.*?)</select>', page, re.S).group(1)  # noqa: E731
    nom = lambda i: re.search(r'<option value="\d+" selected>([^<]+)', sel(i)).group(1)  # noqa: E731
    assert [nom(i) for i in range(5)] == ["Écran complet", "Écran complet", "Écran complet", "Top case", "Téléphone"]


def test_a_tester_bloque_l_annonce_puis_annees_et_compatibles(client, conn):
    from stock.ebay import produits_ebay
    client.post("/reception", data={"fournisseur": "G", "date_reception": "2026-12-22", "prix_achat": "1", "contenu": "pieces"})
    lot = conn.execute("SELECT * FROM lots ORDER BY id DESC LIMIT 1").fetchone()
    page = client.get(f"/lots/{lot['code']}/pieces").get_data(as_text=True)
    assert '<option value="" selected>À tester</option>' in page and 'value="non_teste" selected' in page
    client.post(f"/lots/{lot['code']}/pieces", data={
        "nb_lignes": "1", "categorie_0": str(_cat(conn, "ECR")), "reference_0": "A1932", "couleur_0": "gris",
        "quantite_0": "3", "etat_0": "non_teste", "grade_0": "", "origine_0": "inconnue"})
    e1, e2, e3 = [r[0] for r in conn.execute("SELECT p.code FROM pieces p JOIN macs m ON m.id = p.mac_id"
                                               " WHERE m.lot_id = ? ORDER BY p.id", (lot["id"],))]
    p1 = services.piece_par_code(conn, e1)
    assert (p1["grade"], p1["etat_technique"]) == (None, "non_teste")
    assert produits.produit_de_piece(conn, p1) is None       # sans grade : aucun produit, aucune annonce possible
    assert e1 in client.get("/controle").get_data(as_text=True)
    # Contrôle de deux écrans parfaits en A : produit à part, publiable ; le troisième reste bloqué
    for e in (e1, e2):
        client.post("/controle", data={"piece": e, "etat_technique": "fonctionnel", "grade": "A"})
    pr = produits.produit_de_piece(conn, services.piece_par_code(conn, e1))
    assert pr["disponibles"] == 2 and pr["grade"] == "A"
    verif = {"pr": pr, "a": {"titre": "x", "prix": "50", "categorie_id": "1", "etat": "USED_GOOD"}, "nb_photos": 1}
    produits_ebay.controle(conn, [verif])
    assert not [p for p in verif["problemes"] if "contrôlée" in p]
    assert produits.produit_de_piece(conn, services.piece_par_code(conn, e3)) is None
    # Ancienne pièce reçue avec un grade (version précédente), pas contrôlée : l'annonce est bloquée
    conn.execute("UPDATE pieces SET grade = 'A', grade_esthetique = 'A' WHERE code = ?", (e3,))
    produits.regrouper(conn, services.piece_par_code(conn, e3)["id"])
    conn.commit()
    verif = {"pr": produits.produit_de_piece(conn, services.piece_par_code(conn, e3)),
             "a": {"titre": "x", "prix": "50", "categorie_id": "1", "etat": "USED_GOOD"}, "nb_photos": 1}
    produits_ebay.controle(conn, [verif])
    assert "1 pièce pas encore contrôlée (Atelier → Contrôle)" in verif["problemes"]
    texte = fiches.pour_produit(conn, pr)
    assert "A1932 2018 2019" in texte["titre"] and "Grade A" in texte["titre"] and len(texte["titre"]) <= 80
    assert "A1932 (2018, 2019) et MacBook Air 13,3\" A2179 (2020)" in texte["description"]


def test_liste_d_ecrans_avec_macbook_coche_part_en_pieces(client, conn):
    page = client.post("/reception", data={
        "fournisseur": "Grossiste écrans", "date_reception": "2026-12-23", "prix_achat": "900", "contenu": "macs",
        "texte": "9 x écran A1932 gris\n4 x 661-10357 argent\n21 X LCD A1989 gris"}, follow_redirects=True).get_data(as_text=True)
    assert "pas des MacBook" in page and 'value="A1932"' in page and "Thunderbolt" not in page
    lot = conn.execute("SELECT * FROM lots ORDER BY id DESC LIMIT 1").fetchone()
    assert conn.execute("SELECT COUNT(*) FROM macs WHERE lot_id = ?", (lot["id"],)).fetchone()[0] == 0
    # Une vraie liste de MacBook reste une liste de MacBook
    r = client.post("/reception", data={"fournisseur": "Foxway", "date_reception": "2026-12-23", "prix_achat": "900",
                                        "contenu": "macs", "texte": "15 x A1707 Silver\n8 x A1466 2017"})
    assert "/reception/import/" in r.headers["Location"]


def test_tableau_rempli_depuis_la_liste_s_enregistre_en_original(client, conn):
    page = client.post("/reception", data={"fournisseur": "G", "date_reception": "2026-12-23", "prix_achat": "900",
                                           "contenu": "pieces", "texte": "21 x A1989 gris\n2 x A1932 or"}).get_data(as_text=True)
    lot = conn.execute("SELECT * FROM lots ORDER BY id DESC LIMIT 1").fetchone()
    # Le tableau affiché par /reception doit s'envoyer à la palette, pas revenir à /reception
    assert f'action="/lots/{lot["code"]}/pieces"' in page
    assert '<option value="apple" selected>Original Apple</option>' in page
    import re
    data = {}
    for nom, val in re.findall(r'name="((?:categorie|reference|couleur|quantite|etat|grade|origine)_\d+|nb_lignes)"[^>]*?value="([^"]*)"', page):
        data[nom] = val
    for nom, contenu in re.findall(r'<select name="((?:categorie|etat|grade|origine)_\d+)">(.*?)</select>', page, re.S):
        choisi = re.search(r'<option value="([^"]*)" selected', contenu)
        data[nom] = choisi.group(1) if choisi else ""
    r = client.post(f"/lots/{lot['code']}/pieces", data=data)
    assert r.status_code == 302
    pieces = conn.execute("SELECT p.origine, p.preuve_origine FROM pieces p JOIN macs m ON m.id = p.mac_id WHERE m.lot_id = ?",
                          (lot["id"],)).fetchall()
    assert len(pieces) == 23 and {p["origine"] for p in pieces} == {"apple"}
    assert "Déclarée Original Apple" in pieces[0]["preuve_origine"]
