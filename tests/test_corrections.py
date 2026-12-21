"""Revenir en arrière après le diagnostic, le démontage ou une pièce prête : fonctionnement et grade corrigeables."""

import outils
from stock import atelier, produits, services
from test_atelier_v2 import categorie, macs_recus


def ecran_demonte(conn, etat="ok"):
    mac = macs_recus(conn, "A1466")[0]
    ecr = categorie(conn, "ECR")["id"]
    outils.diagnostiquer(conn, "Ali", mac, {ecr: (etat, None)})
    mac = services.mac_par_code(conn, mac["code"])
    r = atelier.appliquer_demontage(conn, "Ali", mac, {ecr: {"decision": "vente", "etat_technique": "fonctionnel",
                                                             "grade_esthetique": "A", "origine": "compatible"}},
                                    imprimer=False)
    conn.commit()
    return services.mac_par_code(conn, mac["code"]), services.piece_par_code(conn, r["crees"][0])


def test_piece_prete_finalement_defectueuse_puis_reparee(conn):
    mac, p = ecran_demonte(conn)
    assert (p["grade"], p["etat_technique"]) == ("A", "fonctionnel")
    produit_ok = p["groupe_id"]
    atelier.modifier_piece(conn, "Ali", p, etat_technique="defectueux")
    p = services.piece_par_code(conn, p["code"])
    assert (p["grade"], p["etat_technique"], p["grade_esthetique"]) == ("HS", "defectueux", "A")
    assert p["groupe_id"] != produit_ok  # passe dans le produit HS
    d = conn.execute("SELECT * FROM demontages WHERE mac_id = ? AND categorie_id = ?",
                     (mac["id"], p["categorie_id"])).fetchone()
    assert (d["grade"], d["etat_technique"]) == ("HS", "defectueux")  # rouvrir le démontage garde la correction
    # Finalement elle marche : retour au grade A et au produit d'origine.
    atelier.modifier_piece(conn, "Ali", p, "A", etat_technique="fonctionnel")
    p = services.piece_par_code(conn, p["code"])
    assert (p["grade"], p["etat_technique"], p["groupe_id"]) == ("A", "fonctionnel", produit_ok)
    # Ancien formulaire : choisir un grade A/B/C sur une pièce HS la remet fonctionnelle.
    atelier.modifier_piece(conn, "Ali", p, "HS")
    atelier.modifier_piece(conn, "Ali", services.piece_par_code(conn, p["code"]), "B")
    p = services.piece_par_code(conn, p["code"])
    assert (p["grade"], p["etat_technique"]) == ("B", "fonctionnel")


def test_diagnostic_corrige_apres_demontage(conn):
    mac, p = ecran_demonte(conn)
    ecr = categorie(conn, "ECR")["id"]
    outils.diagnostiquer(conn, "Ali", mac, {ecr: ("defectueux", "taches")})
    p = services.piece_par_code(conn, p["code"])
    assert (p["grade"], p["etat_technique"]) == ("HS", "defectueux")
    outils.diagnostiquer(conn, "Ali", services.mac_par_code(conn, mac["code"]), {ecr: ("ok", None)})
    p = services.piece_par_code(conn, p["code"])
    assert (p["grade"], p["etat_technique"]) == ("A", "fonctionnel")
    assert services.mac_par_code(conn, mac["code"])["statut"] == "demonte"


def test_correction_depuis_les_pages(client, conn):
    mac, p = ecran_demonte(conn)
    pr = produits.produit_de_piece(conn, p)
    page = client.get(f"/produits/{pr['code']}").get_data(as_text=True)
    assert 'name="etat_technique"' in page and "Fonctionnement et grade" in page
    r = client.post(f"/pieces/{p['code']}", data={"rapide": "1", "etat_technique": "defectueux", "grade": "A",
                                                 "retour": f"/produits/{pr['code']}"})
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/produits/{pr['code']}")
    assert services.piece_par_code(conn, p["code"])["grade"] == "HS"
    fiche = client.get(f"/pieces/{p['code']}").get_data(as_text=True)
    assert "Fonctionnement" in fiche and 'value="defectueux" selected' in fiche
    client.post(f"/pieces/{p['code']}", data={"etat_technique": "fonctionnel", "grade": "B", "origine": "compatible"})
    assert services.piece_par_code(conn, p["code"])["grade"] == "B"
    # Diagnostic rouvert sur le Mac démonté : le message dit quelles pièces ont suivi.
    point = next(pt for pt in conn.execute("SELECT id, pieces FROM points_diagnostic")
                 if "ECR" in (pt["pieces"] or "").split(","))
    r = client.post(f"/macs/{mac['code']}/diagnostic", data={f"etat_{point['id']}": "defectueux"},
                    follow_redirects=True)
    assert f"{p['code']} : défectueux" in r.get_data(as_text=True)
    assert services.piece_par_code(conn, p["code"])["grade"] == "HS"
