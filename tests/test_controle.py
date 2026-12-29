"""Contrôle à la chaîne des écrans reçus seuls : grade, défauts, photos, annonces séparées."""
import re

from stock import fiches, migrations, produits, services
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
    assert "A1932 A2179 2018-2020" in texte["titre"] and "Grade A" in texte["titre"] and len(texte["titre"]) <= 80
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


def test_carton_numerote_une_annonce_par_ecran_et_tri_par_modele(client, conn):
    from stock.ebay import produits_ebay
    client.post("/reception", data={"fournisseur": "G", "date_reception": "2026-12-23", "prix_achat": "1", "contenu": "pieces"})
    lot = conn.execute("SELECT * FROM lots ORDER BY id DESC LIMIT 1").fetchone()
    lignes = [("A1989", "gris", 1), ("A1932", "argent", 1), ("A1932", "gris", 2)]
    data = {"nb_lignes": str(len(lignes))}
    for i, (r, col, q) in enumerate(lignes):
        data.update({f"categorie_{i}": str(_cat(conn, "ECR")), f"reference_{i}": r, f"couleur_{i}": col,
                     f"quantite_{i}": str(q), f"etat_{i}": "non_teste", f"grade_{i}": "", f"origine_{i}": "apple"})
    client.post(f"/lots/{lot['code']}/pieces", data=data)
    from stock import atelier
    ordre = [(produits.lire_attributs(p)["reference"], produits.lire_attributs(p)["couleur"]) for p in atelier.a_controler(conn)]
    assert ordre == [("A1932", "Argent"), ("A1932", "Gris sidéral"), ("A1932", "Gris sidéral"), ("A1989", "Gris sidéral")]
    page = client.get("/controle?carton=R-01").get_data(as_text=True)
    assert "Cet écran sera le <strong>R-01 1</strong>" in page
    codes = [p["code"] for p in atelier.a_controler(conn)]
    places = []
    for code in codes[1:3]:                               # les deux A1932 gris, parfaits, même grade
        r = client.post("/controle", data={"piece": code, "etat_technique": "fonctionnel", "grade": "A", "carton": "R-01"},
                        follow_redirects=True).get_data(as_text=True)
        places.append(re.search(r"→ (R-01 \d+)", r).group(1))
    assert places == ["R-01 1", "R-01 2"]
    assert "Cet écran sera le <strong>R-01 3</strong>" in client.get("/controle?carton=R-01").get_data(as_text=True)
    p1, p2 = (services.piece_par_code(conn, c) for c in codes[1:3])
    pr1, pr2 = produits.produit_de_piece(conn, p1), produits.produit_de_piece(conn, p2)
    assert pr1["id"] != pr2["id"] and pr1["disponibles"] == pr2["disponibles"] == 1   # une annonce par écran
    a1, a2 = produits_ebay.brouillon(conn, pr1), produits_ebay.brouillon(conn, pr2)
    assert (a1["sku"], a2["sku"]) == ("R-01 1", "R-01 2") and a1["titre"] == a2["titre"]
    for pr, a in ((pr1, a1), (pr2, a2)):
        produits_ebay.enregistrer(conn, "Test", pr, a)
    conn.commit()
    verif = {"pr": pr2, "a": {**a2, "prix": "50", "etat": "USED_GOOD", "categorie_id": "1"}, "nb_photos": 1}
    produits_ebay.controle(conn, [verif])
    assert not [x for x in verif["problemes"] if "titre" in x]
    assert any("même titre" in x for x in verif["avertissements"])
    # Corriger un écran déjà numéroté ne change pas son numéro
    client.post("/controle", data={"piece": codes[1], "etat_technique": "fonctionnel", "grade": "B", "carton": "R-01"})
    assert services.piece_par_code(conn, codes[1])["numero"] == 1
    assert conn.execute("PRAGMA user_version").fetchone()[0] == migrations.VERSION


def test_imprimer_les_etiquettes_des_ecrans_a_controler(client, conn):
    lot, codes = recevoir_ecrans(client, conn, 3)
    page = client.get("/controle").get_data(as_text=True)
    assert "Imprimer les 3 étiquettes" in page
    r = client.post("/etiquettes/imprimer", data={"codes": codes, "retour": "/controle"})
    assert r.status_code == 302


def test_numeroter_d_avance_puis_etiquette_r01(client, conn):
    from stock import etiquettes
    lot, codes = recevoir_ecrans(client, conn, 3)
    r = client.post("/controle/numeroter", data={"type": "ECR", "carton": "R-01", "nombre": "2"}, follow_redirects=True)
    assert "2 écran(s) numéroté(s) : R-01 1 à R-01 2" in r.get_data(as_text=True)
    client.post("/controle/numeroter", data={"type": "ECR", "carton": "R-02", "nombre": "5"})
    assert [services.piece_par_code(conn, c)["numero"] for c in codes] == [1, 2, 1]
    e = etiquettes.etiquette_pour(conn, codes[2])
    assert e.titre == "R-02 1" if hasattr(e, "titre") else "R-02 1" in str(e)
    page = client.get("/controle").get_data(as_text=True)
    assert "R-02 1" in page and "Numéroter les" not in page
    # Le contrôle garde le numéro donné d'avance, même si un autre carton est tapé
    client.post("/controle", data={"piece": codes[0], "etat_technique": "fonctionnel", "grade": "A", "carton": "R-09"})
    p0 = services.piece_par_code(conn, codes[0])
    assert p0["numero"] == 1 and p0["bac_code"] == "R-01"


def test_tourner_une_photo(client, conn, tmp_path):
    from io import BytesIO
    from PIL import Image
    lot, codes = recevoir_ecrans(client, conn, 1)
    buf = BytesIO(); Image.new("RGB", (40, 20), "red").save(buf, "JPEG")
    client.post(f"/pieces/{codes[0]}/photos", data={"photos": (BytesIO(buf.getvalue()), "a.jpg")},
                content_type="multipart/form-data")
    ph = conn.execute("SELECT * FROM photos WHERE piece_id = ?", (services.piece_par_code(conn, codes[0])["id"],)).fetchone()
    assert ph is not None
    conn.execute("UPDATE photos SET url_ebay = 'https://x' WHERE id = ?", (ph["id"],)); conn.commit()
    r = client.post(f"/photos/{ph['id']}/tourner", headers={"X-Requested-With": "fetch"})
    assert r.get_json()["ok"]
    apres = conn.execute("SELECT * FROM photos WHERE id = ?", (ph["id"],)).fetchone()
    assert apres["fichier"] != ph["fichier"] and apres["url_ebay"] is None
    img = Image.open(BytesIO(client.get(f"/photos/{ph['id']}").data))
    assert img.size == (20, 40)
    assert "↻" in client.get(f"/controle?code={codes[0]}").get_data(as_text=True)


def test_bouton_tourner_aussi_sur_la_fiche_piece(client, conn):
    from io import BytesIO
    from PIL import Image
    lot, codes = recevoir_ecrans(client, conn, 1)
    buf = BytesIO(); Image.new("RGB", (40, 20), "red").save(buf, "JPEG")
    client.post(f"/pieces/{codes[0]}/photos", data={"photos": (BytesIO(buf.getvalue()), "a.jpg")},
                content_type="multipart/form-data")
    page = client.get(f"/pieces/{codes[0]}").get_data(as_text=True)
    assert "/tourner" in page and "↻" in page


def test_galerie_hors_du_formulaire_de_controle(client, conn):
    """Écran qui a déjà des photos : les formulaires de la galerie ne doivent pas couper le formulaire de contrôle
    (sinon « Enregistrer et suivant » ne fait plus rien)."""
    from io import BytesIO
    from PIL import Image
    lot, codes = recevoir_ecrans(client, conn, 1)
    buf = BytesIO(); Image.new("RGB", (40, 20), "red").save(buf, "JPEG")
    client.post(f"/pieces/{codes[0]}/photos", data={"photos": (BytesIO(buf.getvalue()), "a.jpg")},
                content_type="multipart/form-data")
    page = client.get(f"/controle?code={codes[0]}").get_data(as_text=True)
    debut = page.index('id="form-controle"')
    fin = page.index("</form>", debut)
    assert "<form" not in page[debut:fin]
    assert 'form="form-controle"' in page


def test_bouton_tourner_sur_toutes_les_pages_de_l_ecran(client, conn):
    from io import BytesIO
    from PIL import Image
    lot, codes = recevoir_ecrans(client, conn, 1)
    buf = BytesIO(); Image.new("RGB", (40, 20), "red").save(buf, "JPEG")
    client.post(f"/pieces/{codes[0]}/photos", data={"photos": (BytesIO(buf.getvalue()), "a.jpg")},
                content_type="multipart/form-data")
    client.post("/controle", data={"piece": codes[0], "etat_technique": "fonctionnel", "grade": "A", "carton": "R-01"})
    pr = produits.produit_de_piece(conn, services.piece_par_code(conn, codes[0]))
    for url in (f"/pieces/{codes[0]}", f"/pieces/{codes[0]}/ebay", f"/produits/{pr['code']}", f"/produits/{pr['code']}/ebay",
                f"/controle?code={codes[0]}"):
        page = client.get(url).get_data(as_text=True)
        assert "data-tourner-photo" in page, url


def test_fiche_ecran_precedent_suivant(client, conn):
    lot, codes = recevoir_ecrans(client, conn, 3)
    from stock import atelier
    ordre = [p["code"] for p in atelier.a_controler(conn)]
    page = client.get(f"/pieces/{ordre[1]}").get_data(as_text=True)
    assert "<strong>2</strong> / 3" in page
    assert f'href="/pieces/{ordre[2]}"' in page and f'href="/pieces/{ordre[0]}"' in page
    page = client.get(f"/pieces/{ordre[2]}/ebay").get_data(as_text=True)
    assert "<strong>3</strong> / 3" in page and f'/pieces/{ordre[1]}/ebay' in page


def test_annonces_ecrans_titre_description_prix_livraison(client, conn):
    from stock.ebay import produits_ebay, compte
    client.post("/reception", data={"fournisseur": "G", "date_reception": "2026-12-22", "prix_achat": "900", "contenu": "pieces"})
    lot = conn.execute("SELECT * FROM lots ORDER BY id DESC LIMIT 1").fetchone()
    lignes = [("A1932", "Gris sidéral"), ("A1989", "Argent"), ("A1706", "Gris sidéral")]
    data = {"nb_lignes": "3"}
    for i, (r, c) in enumerate(lignes):
        data.update({f"categorie_{i}": str(_cat(conn, "ECR")), f"reference_{i}": r, f"couleur_{i}": c, f"quantite_{i}": "1",
                     f"etat_{i}": "non_teste", f"grade_{i}": "", f"origine_{i}": "apple"})
    client.post(f"/lots/{lot['code']}/pieces", data=data)
    codes = [r[0] for r in conn.execute("SELECT p.code FROM pieces p JOIN macs m ON m.id = p.mac_id WHERE m.lot_id = ?"
                                        " ORDER BY p.id", (lot["id"],))]
    attendus = [
        ('Écran ORIGINAL Apple MacBook Air 13" A1932 A2179 2018-2020 Gris Sidéral Grade A', "189.00"),
        ('Écran ORIGINAL Apple MacBook Pro 13" A1989 A2159 Argent Grade B Petite Tache', "155.00"),
        ('Écran ORIGINAL MacBook Pro 13" A1706 A1708 Gris Sidéral Grade C Coque Marquée', "115.00"),
    ]
    for code, g, d, (titre, prix) in zip(codes, "ABC", ([], ["tache_petite"], ["coque", "rayure_dalle"]), attendus):
        client.post("/controle", data={"piece": code, "etat_technique": "fonctionnel", "grade": g, "defaut": d, "carton": "R-01"})
        pr = produits.produit_de_piece(conn, services.piece_par_code(conn, code))
        a = produits_ebay.brouillon(conn, pr)
        assert (a["titre"], a["prix"]) == (titre, prix) and len(a["titre"]) <= 80
        assert "FONCTIONNE PARFAITEMENT" in a["description"] and f"Le grade ({g}) concerne uniquement" in a["description"]
        assert "Colissimo suivi 5 €, Chronopost express 13 €, Colissimo international 15 €" in a["description"]
        assert "TVA (20 %)" in a["description"]
        if d:
            assert "Défaut constaté" in a["description"]
    # Livraison propre aux écrans
    compte.enregistrer(conn, {"ebay_politique_livraison": "111", "ebay_politique_livraison_ecrans": "369362422023"})
    pr = produits.produit_de_piece(conn, services.piece_par_code(conn, codes[0]))
    assert produits_ebay.reglages_pour(conn, pr)["ebay_politique_livraison"] == "369362422023"
    assert produits_ebay.reglages_pour(conn, pr)["ebay_tva"] == "20"


def test_suivant_juste_sous_les_photos(client, conn):
    lot, codes = recevoir_ecrans(client, conn, 2)
    page = client.get(f"/pieces/{codes[0]}").get_data(as_text=True)
    assert page.count("data-nav-suivante") == 2          # en haut de la fiche et juste sous les photos
    assert page.index("piece-photos") < page.rindex("data-nav-suivante")


def test_suivant_sur_la_fiche_produit_et_son_annonce(client, conn):
    from io import BytesIO
    from PIL import Image
    lot, codes = recevoir_ecrans(client, conn, 3)
    for i, code in enumerate(codes):
        buf = BytesIO(); Image.new("RGB", (40, 20), "red").save(buf, "JPEG")
        client.post(f"/pieces/{code}/photos", data={"photos": (BytesIO(buf.getvalue()), "a.jpg")},
                    content_type="multipart/form-data")
        client.post("/controle", data={"piece": code, "etat_technique": "fonctionnel", "grade": "A", "carton": "R-01"})
    prs = [produits.produit_de_piece(conn, services.piece_par_code(conn, c))["code"] for c in codes]
    page = client.get(f"/produits/{prs[1]}").get_data(as_text=True)
    assert "<strong>2</strong> / 3" in page and page.count("data-nav-suivante") == 2
    assert f'href="/produits/{prs[2]}"' in page and "data-tourner-photo" in page
    assert page.index("data-tourner-photo") < page.rindex("data-nav-suivante")     # sous les photos
    page = client.get(f"/produits/{prs[2]}/ebay").get_data(as_text=True)
    assert "<strong>3</strong> / 3" in page and f"/produits/{prs[1]}/ebay" in page


def test_fiche_produit_sku_sachet_et_prix_conseille(client, conn):
    from stock.ebay import produits_ebay
    lot, codes = recevoir_ecrans(client, conn, 1)
    pr0 = produits.produit_de_piece(conn, services.piece_par_code(conn, codes[0]))
    produits_ebay.enregistrer(conn, "Test", pr0, {**produits_ebay.brouillon(conn, pr0), "sku": ""})   # préparée avant
    conn.execute("UPDATE annonces SET sku = NULL"); conn.commit()
    client.post("/controle", data={"piece": codes[0], "etat_technique": "fonctionnel", "grade": "A", "carton": "R-01"})
    pr = produits.produit_de_piece(conn, services.piece_par_code(conn, codes[0]))
    page = client.get(f"/produits/{pr['code']}").get_data(as_text=True)
    assert "R-01 1" in page


def test_ecran_original_reference_sans_compatible(client, conn):
    lot, codes = recevoir_ecrans(client, conn, 1)
    client.post("/controle", data={"piece": codes[0], "etat_technique": "fonctionnel", "grade": "A"})
    pr = produits.produit_de_piece(conn, services.piece_par_code(conn, codes[0]))
    texte = " ".join(f"{k} {v}" for k, v in produits.caracteristiques(conn, {**dict(pr), "origine": "apple"}))
    assert "(compatible)" not in texte and "Référence" in texte
    texte = " ".join(f"{k} {v}" for k, v in produits.caracteristiques(conn, {**dict(pr), "origine": "inconnue"}))
    assert "(compatible)" in texte                      # origine non prouvée : on reste prudent


def test_page_annonces_simple_et_suppression_des_essais(client, conn):
    from stock.ebay import produits_ebay
    lot, codes = recevoir_ecrans(client, conn, 2)
    for c in codes:
        client.post("/controle", data={"piece": c, "etat_technique": "fonctionnel", "grade": "A", "carton": "R-09"})
    prs = [produits.produit_de_piece(conn, services.piece_par_code(conn, c)) for c in codes]
    for pr in prs:
        produits_ebay.enregistrer(conn, "Test", pr, produits_ebay.brouillon(conn, pr))
    conn.execute("UPDATE pieces SET statut = 'interne' WHERE code = ?", (codes[0],)); conn.commit()   # ancien essai
    page = client.get("/ebay?onglet=brouillons").get_data(as_text=True)
    assert "1. Sans annonce" in page and "2. Préparées, pas encore sur eBay" in page and "3. En ligne sur eBay" in page
    assert "plus en stock" in page and "Supprimer les 1 essai(s) plus en stock" in page
    assert client.get("/ebay?onglet=erreurs").status_code == 200
    client.post("/ebay/brouillons/supprimer", data={"sans_stock": "1"})
    restants = [r[0] for r in conn.execute("SELECT produit_id FROM annonces")]
    assert restants == [prs[1]["id"]]
    client.post("/ebay/brouillons/supprimer", data={"produits": [prs[1]["code"]]})
    assert conn.execute("SELECT COUNT(*) FROM annonces").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM produits WHERE id IN (?, ?)", (prs[0]["id"], prs[1]["id"])).fetchone()[0] == 2


def test_atelier_supprimer_un_essai_interrompu(client, conn):
    from stock.ebay import produits_ebay
    lot, codes = recevoir_ecrans(client, conn, 1)
    client.post("/controle", data={"piece": codes[0], "etat_technique": "fonctionnel", "grade": "A"})
    pr = produits.produit_de_piece(conn, services.piece_par_code(conn, codes[0]))
    produits_ebay.enregistrer(conn, "Test", pr, produits_ebay.brouillon(conn, pr))
    conn.execute("UPDATE annonces SET offre_id = 'OFF-1', statut = 'erreur'"); conn.commit()   # essai interrompu
    r = client.post("/ebay/revue", data={"action": "supprimer", "publier": [pr["code"]]}, follow_redirects=True)
    assert "1 annonce(s) supprimée(s)" in r.get_data(as_text=True)
    assert conn.execute("SELECT COUNT(*) FROM annonces").fetchone()[0] == 0
    produits_ebay.enregistrer(conn, "Test", pr, produits_ebay.brouillon(conn, pr))
    conn.execute("UPDATE annonces SET annonce_id = '1234', statut = 'publiee'"); conn.commit()  # vraie annonce : protégée
    client.post("/ebay/revue", data={"action": "supprimer", "publier": [pr["code"]]})
    assert conn.execute("SELECT COUNT(*) FROM annonces").fetchone()[0] == 1


def test_atelier_prix_enregistre_tout_seul(client, conn):
    from stock.ebay import produits_ebay
    lot, codes = recevoir_ecrans(client, conn, 1)
    client.post("/controle", data={"piece": codes[0], "etat_technique": "fonctionnel", "grade": "A"})
    pr = produits.produit_de_piece(conn, services.piece_par_code(conn, codes[0]))
    b = produits_ebay.brouillon(conn, pr)
    produits_ebay.enregistrer(conn, "Test", pr, {**b, "prix": ""})
    conn.execute("UPDATE annonces SET prix = NULL"); conn.commit()
    page = client.get("/ebay/revue").get_data(as_text=True)
    assert 'data-probleme="prix"' in page
    r = client.post("/ebay/revue", headers={"X-Requested-With": "fetch"},
                    data={"action": "enregistrer", "lignes": [pr["code"]], f"titre_{pr['code']}": b["titre"],
                          f"prix_{pr['code']}": "189", f"etat_{pr['code']}": b.get("etat") or "",
                          f"categorie_{pr['code']}": b["categorie_id"]})
    assert r.status_code == 204
    assert float(produits_ebay.annonce_du_produit(conn, pr["id"])["prix"]) == 189
    assert 'data-probleme="prix"' not in client.get("/ebay/revue").get_data(as_text=True)


def test_annonce_ecran_comme_les_anciennes(client, conn):
    import json
    from stock.ebay import produits_ebay, trading, compte
    from stock import fiches
    lot, codes = recevoir_ecrans(client, conn, 1)
    client.post("/controle", data={"piece": codes[0], "etat_technique": "fonctionnel", "grade": "A"})
    pr = produits.produit_de_piece(conn, services.piece_par_code(conn, codes[0]))
    asp = produits_ebay.aspects_initiaux(pr, {})
    assert "A1708" in asp["Modèle compatible"][0] or "A2179" in asp["Modèle compatible"][0]
    assert asp.get("Taille d'écran")
    xml = trading._article({"titre": "T", "description": "d", "sku": "R-01 1", "prix": "155", "etat": "USED_EXCELLENT",
                            "aspects": asp, "photos": [], "categorie_id": "31569"}, {**compte.reglages(conn), "ebay_tva": "20"}, {})
    assert "testée et fonctionnelle" in xml and "<VATPercent>20</VATPercent>" in xml
    r = {"ebay_politique_retour": "1", "ebay_politiques_cache": json.dumps({"retour": [{"id": "1", "nom": "Retours acceptés,Acheteur,14 jours"}]})}
    assert fiches._jours_retour(r) == 14


def test_filtre_pieces_garde_et_suivant_dans_le_filtre(client, conn):
    from stock.ebay import produits_ebay
    lot, codes = recevoir_ecrans(client, conn, 3)
    for c in codes:
        client.post("/controle", data={"piece": c, "etat_technique": "fonctionnel", "grade": "A", "carton": "R-07"})
    prs = [produits.produit_de_piece(conn, services.piece_par_code(conn, c)) for c in codes]
    produits_ebay.enregistrer(conn, "Test", prs[1], produits_ebay.brouillon(conn, prs[1]))
    conn.execute("UPDATE annonces SET statut = 'publiee', annonce_id = '999'"); conn.commit()   # le 2e est en ligne
    page = client.get("/produits?annonce=sans").get_data(as_text=True)
    assert prs[0]["code"] in page and prs[1]["code"] not in page
    page = client.get("/produits").get_data(as_text=True)          # retour à la liste : filtre gardé
    assert prs[1]["code"] not in page and "Tout afficher" in page
    page = client.get(f"/produits/{prs[0]['code']}").get_data(as_text=True)
    assert f'href="/produits/{prs[2]["code"]}"' in page and "<strong>1</strong> / 2" in page   # saute celui en ligne
    page = client.get("/produits?reset=1").get_data(as_text=True)
    assert prs[1]["code"] in page


def test_transfert_vers_un_autre_pc_avec_photos(app, client, conn, tmp_path):
    """PC 1 prépare un code ; PC 2 récupère le stock par le réseau local, photos comprises, puis restaure."""
    import threading
    from pathlib import Path
    from werkzeug.serving import make_server
    from stock import create_app, sauvegardes
    lot, codes = recevoir_ecrans(client, conn, 2)
    photos = Path(app.config["DOSSIER_DONNEES"]) / "photos"
    photos.mkdir(exist_ok=True)
    (photos / "ecran1.jpg").write_bytes(b"\xff\xd8photo")
    page = client.post("/parametres/sauvegardes", data={"action": "transfert_creer"}, follow_redirects=True).get_data(as_text=True)
    code = sauvegardes.transfert_ouvert()["code"]
    assert code in page and "Valable 30 minutes" in page
    assert client.get("/transfert/000000" if code != "000000" else "/transfert/111111").status_code == 404
    serveur = make_server("127.0.0.1", 0, app)
    port = serveur.server_port
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        app2 = create_app(tmp_path / "pc2", port=8765)
        app2.config["TESTING"] = True
        c2 = app2.test_client()
        r = c2.post("/parametres/sauvegardes", data={"action": "transfert_recevoir", "adresse": f"127.0.0.1:{port}",
                                                     "code": code})
        assert r.status_code == 302 and "/restaurer" in r.headers["Location"]
        r = c2.post(r.headers["Location"], data={"confirmation": "RESTAURER"}, follow_redirects=True)
        assert r.status_code == 200
        from stock import db as dbm
        c = dbm.connecter(app2.config["CHEMIN_DB"])
        assert c.execute("SELECT COUNT(*) FROM pieces").fetchone()[0] == conn.execute("SELECT COUNT(*) FROM pieces").fetchone()[0]
        assert (Path(app2.config["DOSSIER_DONNEES"]) / "photos" / "ecran1.jpg").read_bytes() == b"\xff\xd8photo"
        # mauvais code : message clair, rien de remplacé
        r = c2.post("/parametres/sauvegardes", data={"action": "transfert_recevoir", "adresse": f"127.0.0.1:{port}",
                                                     "code": "12345"}, follow_redirects=True)
        assert "6 chiffres" in r.get_data(as_text=True)
        r = c2.post("/parametres/sauvegardes", data={"action": "transfert_recevoir", "adresse": "8.8.8.8", "code": "123456"},
                    follow_redirects=True)
        assert "même réseau" in r.get_data(as_text=True)
    finally:
        serveur.shutdown()


def test_sauvegarde_onedrive_copie_archives_et_photos(app, client, conn, tmp_path, monkeypatch):
    from pathlib import Path
    od = tmp_path / "OneDrive"
    od.mkdir()
    monkeypatch.setenv("OneDrive", str(od))
    photos = Path(app.config["DOSSIER_DONNEES"]) / "photos"
    photos.mkdir(exist_ok=True)
    (photos / "p.jpg").write_bytes(b"x")
    page = client.get("/parametres/sauvegardes").get_data(as_text=True)
    assert "Activer la sauvegarde OneDrive" in page
    page = client.post("/parametres/sauvegardes", data={"action": "onedrive"}, follow_redirects=True).get_data(as_text=True)
    cible = od / "Stock Mac - sauvegardes"
    assert "Sauvegarde OneDrive activée" in page
    assert list(cible.glob("stock-*-manuelle.zip")) and (cible / "photos" / "p.jpg").exists()
    import zipfile
    with zipfile.ZipFile(next(cible.glob("*.zip"))) as z:
        assert "photos/p.jpg" in z.namelist()


def test_https_utilise_aussi_les_certificats_du_logiciel():
    import ssl
    from stock import tls
    ctx = tls.contexte()
    assert isinstance(ctx, ssl.SSLContext) and ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.cert_store_stats()["x509_ca"] > 50
    m = tls.message(Exception("<urlopen error [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed>"))
    assert "date et l'heure" in m


def test_bibliotheque_prechargee_en_arriere_plan(conn, tmp_path):
    """Les photos de la bibliothèque se téléchargent à l'avance (4 à la fois) : la page s'affiche sans attendre."""
    from stock import bibliotheque
    bibliotheque.synchroniser(conn)
    conn.commit()
    lignes = conn.execute("SELECT id FROM bibliotheque_photos WHERE image_url LIKE 'https://%' LIMIT 1000").fetchall()
    assert lignes
    jpeg = b"\xff\xd8\xff" + b"0" * 100
    vus = []
    def faux(url):
        vus.append(url)
        return jpeg + url.encode()
    conn.execute("DELETE FROM bibliotheque_photos WHERE id NOT IN (SELECT id FROM bibliotheque_photos ORDER BY id LIMIT 30)")
    r = bibliotheque.precharger(conn, tmp_path / "photos", telecharger=faux)
    assert r["telechargees"] == 30 and r["restantes"] == 0
    assert bibliotheque.precharger(conn, tmp_path / "photos", telecharger=faux)["telechargees"] == 0   # déjà sur le PC
    # Hors ligne : arrêt après quelques échecs, sans tout essayer
    conn.execute("UPDATE bibliotheque_photos SET fichier = NULL")
    def panne(url):
        raise OSError("hors ligne")
    r = bibliotheque.precharger(conn, tmp_path / "vide", telecharger=panne)
    assert r["telechargees"] == 0 and r["echecs"] < 30


def test_rapidite_index_lenteurs_miniatures(client, conn, tmp_path):
    from stock import migrations
    noms = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert "idx_r_pieces_statut" in noms and "idx_r_ebay_ventes_piece_id" in noms
    from stock import web_fiabilite
    r = web_fiabilite.resume_lenteurs(["2026-12-26 10:00:00   0.80 s  GET /pieces/P-000123", "2026-12-26 10:01:00   1.20 s  GET /pieces/P-000124"])
    assert r[0]["page"] == "/pieces/…" and r[0]["fois"] == 2
    page = client.get("/parametres/sauvegardes").get_data(as_text=True)
    assert "Pages lentes" in page
    from PIL import Image
    from stock.web_ebay import miniature
    Image.new("RGB", (2000, 1500), "white").save(tmp_path / "a.jpg")
    m = miniature(tmp_path, "a.jpg")
    assert m and max(Image.open(m).size) == 480
