"""Version 2 : réception assistée, diagnostic, démontage intelligent et en masse, regroupement en produits."""

import io

import pytest

import outils  # noqa: E402
from stock import atelier, produits, reception, services
from stock.services import ErreurMetier


def lot_vide(conn, fournisseur="Fournisseur Test"):
    code = services.creer_lot(conn, "Ali", fournisseur, "2026-12-01", prix_achat="1500")
    return services.lot_par_code(conn, code)


def recevoir(conn, texte, lot=None):
    lot = lot or lot_vide(conn)
    imp = reception.creer_import(conn, lot, "saisie", reception.lire_texte(conn, texte))
    _, lignes = reception.lire_import(conn, imp)
    return lot, imp, lignes


# --------------------------------------------------------------------------
# Réception
# --------------------------------------------------------------------------

def test_lecture_des_saisies_libres(conn):
    lignes = reception.lire_texte(conn, "15 × A1707 Silver\nA1708 x 3 gris sidéral\nC02XK0AAJ1WK A1502\nQté 4 A1466\n\n")
    assert [(x["quantite"], x["reference"], x["couleur"], x["numero_serie"]) for x in lignes] == [
        (15, "A1707", "Argent", None),
        (3, "A1708", "Gris sidéral", None),
        (1, "A1502", None, "C02XK0AAJ1WK"),
        (4, "A1466", None, None),
    ]


def test_import_detecte_les_erreurs_avant_creation(conn):
    lot, imp, lignes = recevoir(conn, "2 A9999\nA1466 gris sidéral\nC02XK0AAJ1WK A1502\nC02XK0AAJ1WK A1502")
    assert "inconnue de la base Apple" in lignes[0]["erreurs"][0]
    # Une couleur qui n'existe pas pour ce modèle n'est jamais acceptée.
    assert "n'existe pas pour A1466" in lignes[1]["erreurs"][0]
    assert any("en double" in e for e in lignes[3]["erreurs"])
    with pytest.raises(ErreurMetier, match="erreur"):
        reception.valider_import(conn, "Ali", lot, imp, lignes)
    assert conn.execute("SELECT COUNT(*) FROM macs").fetchone()[0] == 0  # rien n'a été créé

    # Corrections de l'utilisateur, puis validation.
    lignes[0]["reference"] = "A1707"
    lignes[1]["couleur"] = "Argent"
    lignes[3]["ignoree"] = True
    codes = reception.valider_import(conn, "Ali", lot, imp, lignes)
    assert len(codes) == 4
    macs = conn.execute("SELECT reference, couleur, numero_serie FROM macs ORDER BY id").fetchall()
    assert [tuple(m) for m in macs][2:] == [("A1466", "Argent", None), ("A1502", "Argent", "C02XK0AAJ1WK")]
    # La seule couleur existante d'un modèle est proposée d'office, sans être inventée pour les autres.
    _, _, l2 = recevoir(conn, "A1466")
    assert l2[0]["couleur"] == "Argent" and "seule couleur" in l2[0]["infos"][0]
    with pytest.raises(ErreurMetier, match="déjà été validé"):
        reception.valider_import(conn, "Ali", lot, imp, lignes)


def test_numero_de_serie_deja_en_stock(conn):
    lot, imp, lignes = recevoir(conn, "C02XK0AAJ1WK A1502")
    reception.valider_import(conn, "Ali", lot, imp, lignes)
    _, _, lignes = recevoir(conn, "C02XK0AAJ1WK A1502")
    assert "déjà enregistré (MAC-001)" in lignes[0]["erreurs"][0]


def test_import_csv_et_excel(conn):
    csv_ = "Modèle;Couleur;Qté;N° de série\nA1708;Space Gray;2;\nA1502;;1;C02XK0AAJ1WK\n".encode("utf-8")
    lignes = reception.lire_fichier(conn, "liste.csv", csv_)
    assert [(x["reference"], x["couleur"], x["quantite"], x["numero_serie"]) for x in lignes] == [
        ("A1708", "Gris sidéral", 2, None), ("A1502", None, 1, "C02XK0AAJ1WK")]

    openpyxl = pytest.importorskip("openpyxl")
    classeur = openpyxl.Workbook()
    feuille = classeur.active
    feuille.append(["Reference", "Color", "Quantity"])
    feuille.append(["A1466", "Silver", 5])
    tampon = io.BytesIO()
    classeur.save(tampon)
    lignes = reception.lire_fichier(conn, "palette.xlsx", tampon.getvalue())
    assert [(x["reference"], x["couleur"], x["quantite"]) for x in lignes] == [("A1466", "Argent", 5)]


# --------------------------------------------------------------------------
# Diagnostic et démontage
# --------------------------------------------------------------------------

def macs_recus(conn, texte="3 A1466"):
    lot, imp, lignes = recevoir(conn, texte)
    for x in lignes:
        if not x.get("modele_id") and x.get("modeles_possibles"):
            x["modele_id"] = x["modeles_possibles"][-1]["id"]
    return [services.mac_par_code(conn, c) for c in reception.valider_import(conn, "Ali", lot, imp, lignes)]


def categorie(conn, code):
    return conn.execute("SELECT * FROM categories WHERE code = ?", (code,)).fetchone()


def test_plan_suit_le_diagnostic(conn):
    mac = macs_recus(conn, "A1466")[0]
    outils.diagnostiquer(conn, "Ali", mac, {categorie(conn, "ECR")["id"]: ("defectueux", "lignes verticales")})
    mac = services.mac_par_code(conn, mac["code"])
    plan = {ligne["code"]: ligne for ligne in atelier.plan_demontage(conn, mac)}
    # La nomenclature du modèle : un A1466 n'a pas de Touch Bar.
    assert "TB" not in plan and {"ECR", "TC", "CM", "BAT"} <= set(plan)
    # Une pièce défectueuse au diagnostic n'est jamais proposée à la vente.
    assert plan["ECR"]["etat"] == "defectueux" and plan["ECR"]["decision"] == "non_recupere"
    assert plan["ECR"]["grade"] == "HS"
    # Composants d'un ensemble gardé entier : « reste dans l'ensemble » ; pièces de faible valeur non récupérées.
    assert plan["CLA"]["decision"] == "ensemble"
    assert plan["CHA"]["decision"] == "non_recupere"


def test_ensemble_et_dependances(conn):
    mac = macs_recus(conn, "A1466")[0]
    tc, cla, trk = (categorie(conn, c)["id"] for c in ("TC", "CLA", "TRK"))
    # Un composant ne peut pas rester dans un ensemble vendu en pièces détachées.
    with pytest.raises(ErreurMetier, match="ensemble qui n'est pas gardé entier"):
        atelier.appliquer_demontage(conn, "Ali", mac, {tc: {"decision": "inutilisable"}, cla: {"decision": "ensemble"}},
                                    imprimer=False)
    r = atelier.appliquer_demontage(conn, "Ali", mac, {
        tc: {"decision": "vente", "grade": "A"}, cla: {"decision": "ensemble"}, trk: {"decision": "ensemble"}},
        imprimer=False)
    top, clavier, trackpad = (services.piece_par_code(conn, c) for c in r["crees"])
    assert top["statut"] == "en_stock" and clavier["statut"] == "integree" and trackpad["statut"] == "integree"
    assert clavier["parent_id"] == top["id"]
    # Une pièce intégrée n'est jamais vendable à part : pas de produit, pas d'annonce possible.
    assert clavier["groupe_id"] is None and top["groupe_id"]
    assert produits.lire_attributs(top)["contenu"] == ["CLA", "TRK"] or set(produits.lire_attributs(top)["contenu"]) == {"CLA", "TRK"}
    # Relancer le démontage met à jour sans dupliquer ; vendre le clavier séparément le sort de l'ensemble.
    r2 = atelier.appliquer_demontage(conn, "Ali", mac, {
        tc: {"decision": "vente", "grade": "A"}, cla: {"decision": "vente", "grade": "B"}, trk: {"decision": "ensemble"}},
        imprimer=False)
    assert r2["crees"] == []
    clavier = services.piece_par_code(conn, clavier["code"])
    assert clavier["statut"] == "en_stock" and clavier["parent_id"] is None and clavier["groupe_id"]
    assert conn.execute("SELECT COUNT(*) FROM pieces").fetchone()[0] == 3


def test_toutes_les_pieces_original_par_defaut(conn):
    mac = macs_recus(conn, "A1466")[0]
    assert all(l["origine"] == "apple" for l in atelier.plan_demontage(conn, mac))
    ecr = categorie(conn, "ECR")["id"]
    r = atelier.appliquer_demontage(conn, "Ali", mac, {ecr: {"decision": "vente", "origine": "apple", "grade": "A"}},
                                    imprimer=False)
    p = services.piece_par_code(conn, r["crees"][0])
    assert p["origine"] == "apple" and "démontée d'un MacBook Apple" in p["preuve_origine"]
    assert produits.titre_ebay(conn, produits.produit_de_piece(conn, p)).startswith("Écran ORIGINAL Apple")


def test_original_apple_exige_une_preuve(conn):
    services.enregistrer_parametres(conn, {"pieces_original_par_defaut": "0"})   # réglage désactivé
    mac = macs_recus(conn, "A1466")[0]
    ecr = categorie(conn, "ECR")["id"]
    with pytest.raises(ErreurMetier, match="demande une preuve"):
        atelier.appliquer_demontage(conn, "Ali", mac, {ecr: {"decision": "vente", "origine": "apple"}}, imprimer=False)
    r = atelier.appliquer_demontage(conn, "Ali", mac, {ecr: {"decision": "vente", "origine": "apple", "grade": "A"}},
                                    preuve_origine="Mac jamais ouvert, vis d'origine", imprimer=False)
    p = services.piece_par_code(conn, r["crees"][0])
    assert p["origine"] == "apple" and "jamais ouvert" in p["preuve_origine"] and "Ali" in p["preuve_origine"]
    pr = produits.produit_de_piece(conn, p)
    assert produits.titre_ebay(conn, pr).startswith("Écran ORIGINAL Apple MacBook Air 13\" A1466")


def test_titre_sans_original_sans_preuve(conn):
    mac = macs_recus(conn, "A1466")[0]
    r = outils.demonter(conn, "Ali", mac, [{"categorie_id": categorie(conn, "ECR")["id"], "grade": "A"}])
    pr = produits.produit_de_piece(conn, services.piece_par_code(conn, r[0]))
    assert "ORIGINAL" not in produits.titre_ebay(conn, pr).upper().split()


def test_demontage_en_masse_respecte_chaque_diagnostic(conn):
    services.enregistrer_parametres(conn, {"pieces_original_par_defaut": "0"})   # origine constatée Mac par Mac
    macs = macs_recus(conn, "4 A1466")
    ecr, tc, cm = (categorie(conn, c)["id"] for c in ("ECR", "TC", "CM"))
    # Le 3e Mac a un écran défectueux.
    outils.diagnostiquer(conn, "Ali", macs[2], {ecr: ("defectueux", "fissure")})
    source = macs[0]
    atelier.appliquer_demontage(conn, "Ali", source, {
        ecr: {"decision": "vente", "grade": "A"}, tc: {"decision": "vente", "grade": "B"},
        cm: {"decision": "vente", "grade": "B", "origine": "apple"}},
        preuve_origine="Carte jamais réparée", imprimer=False)
    cibles = atelier.macs_cibles(conn, services.mac_par_code(conn, source["code"]), "modele")
    assert [m["code"] for m in cibles] == [m["code"] for m in macs[1:]]
    modele = {d["categorie"]["code"]: {"decision": d["decision"], "grade": d["grade"], "origine": d["origine"] or "inconnue",
                                       "quantite": 1} for d in atelier.plan_demontage(conn, services.mac_par_code(conn, source["code"]))}
    resultats = atelier.appliquer_en_masse(conn, "Ali", modele, cibles)
    assert all(r["ok"] for r in resultats)
    defectueux = next(r for r in resultats if r["mac"] == macs[2]["code"])
    assert any("défectueux au diagnostic" in texte for _, texte in defectueux["exceptions"])
    ecran_mac3 = conn.execute("SELECT * FROM pieces p JOIN macs m ON m.id = p.mac_id WHERE m.code = ? AND p.categorie_id = ?",
                              (macs[2]["code"], ecr)).fetchone()
    assert ecran_mac3 is None  # jamais sélectionné automatiquement
    # « Original Apple » n'est pas recopié sans confirmation explicite de l'utilisateur.
    cartes = conn.execute("SELECT p.origine FROM pieces p WHERE p.categorie_id = ? ORDER BY p.id", (cm,)).fetchall()
    assert [c["origine"] for c in cartes] == ["apple", "inconnue", "inconnue", "inconnue"]
    # Les 4 écrans / 3 écrans identiques sont regroupés en un seul produit (chaque pièce garde son code).
    ecrans = conn.execute("SELECT code, groupe_id FROM pieces WHERE categorie_id = ? AND statut = 'en_stock'", (ecr,)).fetchall()
    assert len(ecrans) == 3 and len({e["groupe_id"] for e in ecrans}) == 1
    assert len({e["code"] for e in ecrans}) == 3


def test_regroupement_par_grade_et_dommage(conn):
    macs = macs_recus(conn, "3 A1466")
    ecr = categorie(conn, "ECR")["id"]
    a = outils.demonter(conn, "Ali", macs[0], [{"categorie_id": ecr, "grade": "A"}])[0]
    b = outils.demonter(conn, "Ali", macs[1], [{"categorie_id": ecr, "grade": "A"}])[0]
    c = outils.demonter(conn, "Ali", macs[2], [{"categorie_id": ecr, "grade": "B"}])[0]
    pa, pb, pc = (services.piece_par_code(conn, x) for x in (a, b, c))
    assert pa["groupe_id"] == pb["groupe_id"] != pc["groupe_id"]
    pr = produits.produit_de_piece(conn, pa)
    assert pr["disponibles"] == 2
    # Un défaut individuel (rayure) sépare la pièce de ses jumelles : jamais vendue comme parfaite.
    atelier.modifier_piece(conn, "Ali", pb, dommage=True, dommage_note="rayure coin gauche")
    pb = services.piece_par_code(conn, b)
    assert pb["groupe_id"] != pa["groupe_id"]
    assert produits.produit_par_code(conn, pr["code"])["disponibles"] == 1
    historique = [h["action"] for h in services.historique(conn, b)]
    assert "Pièce créée" in historique


def pdf_texte(lignes: list[str]) -> bytes:
    """Petit PDF avec du texte (comme une facture fournisseur), fabriqué sans bibliothèque."""
    flux = "BT /F1 11 Tf 50 780 Td 14 TL " + " ".join(f"({x}) Tj T*" for x in lignes) + " ET"
    objets = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(flux)} >>\nstream\n{flux}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    sortie = b"%PDF-1.4\n"
    positions = []
    for i, o in enumerate(objets, start=1):
        positions.append(len(sortie))
        sortie += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(sortie)
    sortie += f"xref\n0 {len(objets) + 1}\n0000000000 65535 f \n".encode()
    sortie += "".join(f"{p:010d} 00000 n \n" for p in positions).encode()
    sortie += f"trailer\n<< /Size {len(objets) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return sortie


def test_import_facture_pdf(conn):
    pytest.importorskip("pypdf")
    contenu = pdf_texte(["FACTURE 2026-118  Recyclage Nord", "Qte 4 MacBook Air A1466 Silver",
                         "2 x MacBook Pro A1708 Space Gray", "Total HT 1500 EUR"])
    lignes = reception.verifier(conn, reception.lire_fichier(conn, "facture.pdf", contenu))
    actives = [(x["quantite"], x["reference"], x["couleur"]) for x in lignes if not x.get("ignoree")]
    assert actives == [(4, "A1466", "Argent"), (2, "A1708", "Gris sidéral")]
    assert reception.resume(lignes)["macs"] == 6
    with pytest.raises(ErreurMetier, match="illisible"):
        reception.lire_fichier(conn, "abime.pdf", b"%PDF-1.4 rien")


def test_passer_toutes_les_pieces_en_original(client, conn):
    services.enregistrer_parametres(conn, {"pieces_original_par_defaut": "0"})
    mac = macs_recus(conn, "A1466")[0]
    r = outils.demonter(conn, "Ali", mac, [{"categorie_id": categorie(conn, "ECR")["id"], "grade": "A"},
                                           {"categorie_id": categorie(conn, "CM")["id"], "grade": "B"}])
    conn.commit()
    assert len(atelier.pieces_non_originales(conn)) == 2
    assert "2 pièce(s) en stock ne sont pas encore" in client.get("/parametres/donnees").get_data(as_text=True)
    client.post("/parametres/donnees", data={"action": "tout_original"})
    for code in r:
        p = services.piece_par_code(conn, code)
        assert p["origine"] == "apple" and "MacBook Apple" in p["preuve_origine"]
    assert atelier.pieces_non_originales(conn) == []


def test_piece_demontee_rangee_dans_le_seul_bac_de_sa_categorie(client, conn):
    bat = categorie(conn, "BAT")["id"]
    bac = services.creer_bac(conn, "Ali", bat, "Étagère A2")
    mac = macs_recus(conn, "A1466")[0]
    r = outils.demonter(conn, "Ali", mac, [{"categorie_id": bat, "grade": "A"}])
    conn.commit()
    p = services.piece_par_code(conn, r[0])
    assert p["bac_code"] == bac and p["emplacement"] == "Étagère A2"
    carte = client.get(f"/recherche-produit?code={r[0]}").get_data(as_text=True)
    assert f"Bac {bac} — Étagère A2" in carte and "Libellé" in carte
    # Deux bacs pour la même catégorie : pas de choix au hasard, l'emplacement se choisit au rangement.
    services.creer_bac(conn, "Ali", bat, "Étagère B1")
    mac2 = macs_recus(conn, "A1466")[0]
    r2 = outils.demonter(conn, "Ali", mac2, [{"categorie_id": bat, "grade": "C"}])
    assert services.piece_par_code(conn, r2[0])["bac_code"] is None


def test_ecran_jamais_range_d_office(conn):
    """Écrans et top cases : le carton se choisit (ou se crée) sur la page Contrôle, même s'il existe un bac vide."""
    ecr = categorie(conn, "ECR")["id"]
    services.creer_bac(conn, "Ali", ecr, "Étagère A2")
    mac = macs_recus(conn, "A1466")[0]
    r = outils.demonter(conn, "Ali", mac, [{"categorie_id": ecr, "grade": "A"}])
    assert services.piece_par_code(conn, r[0])["bac_code"] is None


def test_ranger_dans_un_bac_choisi_ou_cree(client, conn):
    """Liste « À ranger » : je coche mes écrans et je tape le bac ; un nouveau nom crée le bac."""
    ecr = categorie(conn, "ECR")["id"]
    mac = macs_recus(conn, "A1466")[0]
    codes = outils.demonter(conn, "Ali", mac, [{"categorie_id": ecr, "grade": "A"}])
    conn.commit()
    r = client.post("/bacs", data={"action": "ranger_choisi", "bac": "r-05", "pieces": codes})
    assert r.status_code == 302
    p = services.piece_par_code(conn, codes[0])
    assert p["bac_code"] == "R-05" and p["numero"] == 1            # numéro automatique : « R-05 1 »
    assert "R-05" in client.get("/bacs").get_data(as_text=True)
    from stock import etiquettes
    assert etiquettes.etiquette_pour(conn, codes[0]).titre == "R-05 1"
    assert conn.execute("SELECT COUNT(*) FROM impressions WHERE code = ? AND statut = 'en_attente'", (codes[0],)).fetchone()[0] == 1


def test_controle_ecran_deja_dans_un_bac(client, conn):
    """Bac = carton : l'écran rangé dans R-07 apparaît dans ce bac au Contrôle et y reçoit son numéro."""
    ecr = categorie(conn, "ECR")["id"]
    mac = macs_recus(conn, "A1466")[0]
    codes = outils.demonter(conn, "Ali", mac, [{"categorie_id": ecr, "grade": "A"}])
    conn.commit()
    p = services.piece_par_code(conn, codes[0])
    conn.execute("INSERT INTO bacs (code, cree_le) VALUES ('R-07', '2026-12-26')")
    conn.execute("UPDATE pieces SET bac_id = (SELECT id FROM bacs WHERE code = 'R-07') WHERE id = ?", (p["id"],))
    conn.commit()
    page = client.get(f"/controle?code={codes[0]}").get_data(as_text=True)
    assert "Déjà dans le bac <strong>R-07</strong>" in page and 'value="R-07"' in page and "Carton" not in page
    client.post("/controle", data={"piece": codes[0], "type": "ECR", "etat_technique": "fonctionnel", "grade": "A"})
    p = services.piece_par_code(conn, codes[0])
    assert p["bac_code"] == "R-07" and p["numero"] == 1


def test_reception_ecrans_directement_dans_un_bac(client, conn):
    """5 écrans A1707 reçus avec le bac R-09 (nouveau) : numérotés R-09 1 à 5, étiquettes avec le numéro."""
    from stock import etiquettes
    client.post("/reception", data={"fournisseur": "Grossiste écrans", "date_reception": "2026-12-26",
                                    "prix_achat": "500", "contenu": "pieces"})
    lot = conn.execute("SELECT * FROM lots ORDER BY id DESC LIMIT 1").fetchone()
    assert "liste-bacs" in client.get(f"/lots/{lot['code']}/pieces").get_data(as_text=True)
    ecr = categorie(conn, "ECR")["id"]
    r = client.post(f"/lots/{lot['code']}/pieces", data={"nb_lignes": "1", "categorie_0": ecr, "reference_0": "A1707",
                    "couleur_0": "Gris sidéral", "quantite_0": "5", "etat_0": "non_teste", "grade_0": "",
                    "origine_0": "inconnue", "bac_0": "r-09"})
    assert r.status_code == 302
    rows = conn.execute("SELECT p.code, p.numero FROM pieces p JOIN bacs b ON b.id = p.bac_id"
                        " WHERE b.code = 'R-09' ORDER BY p.numero").fetchall()
    assert [x["numero"] for x in rows] == [1, 2, 3, 4, 5]
    assert etiquettes.etiquette_pour(conn, rows[2]["code"]).titre == "R-09 3"
    page = client.get(f"/controle?code={rows[0]['code']}").get_data(as_text=True)
    assert "R-09 1" in page


def test_bacs_nom_suppression_couleur_unique_et_rangement_visible(client, conn):
    # Nom choisi à la création
    client.post("/bacs", data={"nom": "r-11", "categorie_id": "", "nombre": "1"})
    assert services.bac_par_code(conn, "R-11")
    # Rangement : bacs et pièces à ranger visibles sans cliquer
    ecr = categorie(conn, "ECR")["id"]
    mac = macs_recus(conn, "A1466")[0]
    codes = outils.demonter(conn, "Ali", mac, [{"categorie_id": ecr, "grade": "A"}])
    conn.commit()
    page = client.get("/rangement").get_data(as_text=True)
    assert "R-11" in page and codes[0] in page and "Ranger les pièces cochées dans" in page and 'name="nom"' in page
    # Suppression : refusée s'il y a des pièces, faite si vide
    client.post("/bacs", data={"action": "ranger_choisi", "bac": "R-11", "pieces": codes})
    client.post("/bacs/R-11/supprimer")
    assert services.bac_par_code(conn, "R-11")
    client.post("/bacs", data={"nom": "R-12", "nombre": "1"})
    client.post("/bacs/R-12/supprimer")
    assert services.bac_par_code(conn, "R-12") is None
    # A1502 n'existe qu'en argent : couleur remplie d'office à la réception
    from stock import apple
    couleurs = apple.couleurs_de(conn, "A1502")
    if len(couleurs) == 1:
        client.post("/reception", data={"fournisseur": "F", "date_reception": "2026-12-26", "contenu": "pieces"})
        lot = conn.execute("SELECT * FROM lots ORDER BY id DESC LIMIT 1").fetchone()
        client.post(f"/lots/{lot['code']}/pieces", data={"nb_lignes": "1", "categorie_0": ecr, "reference_0": "A1502",
                    "quantite_0": "2", "etat_0": "non_teste", "grade_0": "", "origine_0": "inconnue", "bac_0": "R-13"})
        assert conn.execute("SELECT couleur FROM macs WHERE lot_id = ? AND statut = 'piece_seule'", (lot["id"],)).fetchone()[0] == couleurs[0]


def test_bac_meme_rouleau_que_les_pieces(conn):
    from stock import impression
    p = {"dymo_rouleaux": "deux", "dymo_rouleau_pieces": "gauche"}
    assert impression.params_pour(p, "DYMO LabelWriter 550")["dymo_rouleaux"] == "gauche"
    assert impression.params_pour(p, "DYMO LabelWriter 450 Twin Turbo")["dymo_rouleaux"] == "deux"
    services.enregistrer_parametres(conn, p) if hasattr(services, "enregistrer_parametres") else None
    impression.mettre_en_file(conn, ["BAC-ZZ"], rouleau=impression.rouleau_pour(p, "P-"))
    assert conn.execute("SELECT rouleau FROM impressions WHERE code = 'BAC-ZZ'").fetchone()[0] == "gauche"
