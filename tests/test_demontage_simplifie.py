"""Démontage simplifié (1.1) : récupération, état technique et grade esthétique séparés,
vérification avant validation, Modifier / Annuler, migration v11 sans perte."""

import shutil
import sqlite3
from pathlib import Path

from test_atelier_v2 import categorie, macs_recus

import outils
from stock import atelier, create_app, db, migrations, services


def _plan(conn, mac):
    return {l["code"]: l for l in atelier.plan_demontage(conn, mac)}


def _formulaire(plan, **choix):
    """Formulaire tel que l'envoie l'écran : chaque pièce non verrouillée avec ses trois réglages."""
    data = {}
    for code, l in plan.items():
        if l["verrouillee"]:
            continue
        recup, etat, grade = choix.get(code, (l["recuperation"], l["etat_technique"], l["grade_esthetique"]))
        data[f"recuperation_{l['id']}"] = recup
        data[f"etat_{l['id']}"] = etat
        data[f"grade_esthetique_{l['id']}"] = grade
        data[f"origine_{l['id']}"] = "inconnue"
        data[f"quantite_{l['id']}"] = "1"
    return data


def _nb_pieces(conn, mac):
    return conn.execute("SELECT COUNT(*) FROM pieces WHERE mac_id = ?", (mac["id"],)).fetchone()[0]


def _mac(conn):
    mac = services.mac_par_code(conn, macs_recus(conn, "1 A1466")[0]["code"])
    conn.commit()
    return mac


def test_ecran_sans_vendre_ni_garder_avec_trois_reglages(client, conn):
    mac = _mac(conn)
    page = client.get(f"/macs/{mac['code']}/demontage").get_data(as_text=True)
    assert ">Vendre<" not in page and ">Garder<" not in page
    assert "Récupérée" in page and "Non récup." in page and "Absente" in page
    assert "État technique" in page and "Grade esthétique" in page
    assert "Retour" in page and "Annuler" in page and "Vérifier avant de valider" in page
    # HS n'est pas un grade esthétique : seuls A, B, C sont proposés.
    ecran = _plan(conn, mac)["ECR"]
    assert f'name="grade_esthetique_{ecran["id"]}"' in page and ">HS</option>" not in page


def test_verifier_n_enregistre_rien_puis_valider(client, conn):
    mac = _mac(conn)
    plan = _plan(conn, mac)
    data = _formulaire(plan, ECR=("recuperee", "fonctionnel", "A"), CLA=("recuperee", "non_teste", "B"))
    r = client.post(f"/macs/{mac['code']}/demontage", data={**data, "etape": "verifier"})
    page = r.get_data(as_text=True)
    assert r.status_code == 200 and "Valider le démontage" in page and "Modifier" in page
    assert "encore enregistré" in page
    assert "Pièces récupérées sans test" in page and "Clavier" in page.split("Pièces récupérées sans test")[1][:300]
    assert _nb_pieces(conn, mac) == 0
    assert conn.execute("SELECT COUNT(*) FROM demontages WHERE mac_id = ?", (mac["id"],)).fetchone()[0] == 0
    # Les saisies sont gardées dans la page de vérification.
    assert f'name="grade_esthetique_{plan["ECR"]["id"]}" value="A"' in page

    r = client.post(f"/macs/{mac['code']}/demontage", data={**data, "etape": "valider"})
    assert r.status_code == 302
    ecran = conn.execute("SELECT * FROM pieces WHERE mac_id = ? AND categorie_id = ?",
                         (mac["id"], plan["ECR"]["id"])).fetchone()
    assert (ecran["etat_technique"], ecran["grade_esthetique"], ecran["grade"]) == ("fonctionnel", "A", "A")
    clavier = conn.execute("SELECT * FROM pieces WHERE mac_id = ? AND categorie_id = ?",
                           (mac["id"], plan["CLA"]["id"])).fetchone()
    assert clavier["etat_technique"] == "non_teste" and clavier["grade"] == "B"


def test_annuler_ne_garde_rien(client, conn):
    mac = _mac(conn)
    data = _formulaire(_plan(conn, mac))
    r = client.post(f"/macs/{mac['code']}/demontage", data={**data, "etape": "annuler"})
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/macs/{mac['code']}")
    assert _nb_pieces(conn, mac) == 0
    assert "été enregistré" in client.get(f"/macs/{mac['code']}").get_data(as_text=True)


def test_modifier_revient_au_formulaire_avec_les_saisies(client, conn):
    mac = _mac(conn)
    plan = _plan(conn, mac)
    data = _formulaire(plan, ECR=("recuperee", "defectueux", "C"), TRK=("absente", "non_teste", "B"))
    page = client.post(f"/macs/{mac['code']}/demontage", data={**data, "etape": "modifier"}).get_data(as_text=True)
    assert "Vérifier avant de valider" in page
    e, t = plan["ECR"]["id"], plan["TRK"]["id"]
    assert f'name="recuperation_{e}" value="recuperee" checked' in page
    assert f'name="recuperation_{t}" value="absente" checked' in page
    bloc = page.split(f'name="etat_{e}"')[1].split("</select>")[0]
    assert 'value="defectueux" selected' in bloc
    bloc = page.split(f'name="grade_esthetique_{e}"')[1].split("</select>")[0]
    assert 'value="C" selected' in bloc
    assert _nb_pieces(conn, mac) == 0


def test_piece_defectueuse_recuperee_est_hs_et_garde_son_grade_esthetique(client, conn):
    mac = _mac(conn)
    plan = _plan(conn, mac)
    data = _formulaire(plan, ECR=("recuperee", "defectueux", "A"))
    page = client.post(f"/macs/{mac['code']}/demontage", data={**data, "etape": "verifier"}).get_data(as_text=True)
    assert '<span class="badge hs">HS</span>' in page
    client.post(f"/macs/{mac['code']}/demontage", data={**data, "etape": "valider"})
    p = conn.execute("SELECT * FROM pieces WHERE mac_id = ? AND categorie_id = ?", (mac["id"], plan["ECR"]["id"])).fetchone()
    assert p is not None and p["statut"] == "en_stock"
    assert (p["etat_technique"], p["grade"], p["grade_esthetique"]) == ("defectueux", "HS", "A")


def test_piece_absente_sans_grade_et_sans_piece(client, conn):
    mac = _mac(conn)
    plan = _plan(conn, mac)
    data = _formulaire(plan, TRK=("absente", "fonctionnel", "A"))
    client.post(f"/macs/{mac['code']}/demontage", data={**data, "etape": "valider"})
    d = conn.execute("SELECT * FROM demontages WHERE mac_id = ? AND categorie_id = ?", (mac["id"], plan["TRK"]["id"])).fetchone()
    assert d["decision"] == "absent" and d["grade_esthetique"] is None
    assert conn.execute("SELECT COUNT(*) FROM pieces WHERE mac_id = ? AND categorie_id = ?",
                        (mac["id"], plan["TRK"]["id"])).fetchone()[0] == 0


def test_saisie_invalide_refusee_sans_rien_ecrire(client, conn):
    mac = _mac(conn)
    plan = _plan(conn, mac)
    data = _formulaire(plan)
    data[f"recuperation_{plan['ECR']['id']}"] = "vendre"
    r = client.post(f"/macs/{mac['code']}/demontage", data={**data, "etape": "valider"}, follow_redirects=True)
    assert "choisissez la récupération" in r.get_data(as_text=True)
    data = _formulaire(plan, ECR=("recuperee", "cassé", "A"))
    r = client.post(f"/macs/{mac['code']}/demontage", data={**data, "etape": "verifier"})
    assert "Vérifier avant de valider" in r.get_data(as_text=True)          # retour au formulaire
    data = _formulaire(plan, ECR=("recuperee", "fonctionnel", "D"))
    r = client.post(f"/macs/{mac['code']}/demontage", data={**data, "etape": "valider"})
    assert _nb_pieces(conn, mac) == 0


def test_diagnostic_defectueux_pre_rempli_et_recuperable(client, conn):
    mac = _mac(conn)
    outils.diagnostiquer(conn, "Ali", mac, {categorie(conn, "ECR")["id"]: ("defectueux", "lignes")})
    conn.commit()
    mac = services.mac_par_code(conn, mac["code"])
    plan = _plan(conn, mac)
    assert plan["ECR"]["etat_technique"] == "defectueux"
    page = client.get(f"/macs/{mac['code']}/demontage").get_data(as_text=True)
    assert "vous pouvez quand même les récupérer" in page


def test_valider_et_suivant_puis_ancien_formulaire_toujours_accepte(client, conn):
    a, _b = macs_recus(conn, "2 A1466")
    conn.commit()
    ecran = categorie(conn, "ECR")["id"]
    # Ancien format (decision_*) : la série et la fiche du Mac l'utilisent encore.
    r = client.post(f"/macs/{a['code']}/demontage", data={f"decision_{ecran}": "vente", f"quantite_{ecran}": "1"})
    assert r.status_code == 302
    p = conn.execute("SELECT * FROM pieces WHERE mac_id = ? AND categorie_id = ?", (a["id"], ecran)).fetchone()
    assert p["etat_technique"] == "non_teste" and p["grade_esthetique"] in ("A", "B", "C")


def test_migration_v11_reprend_etat_et_grade(tmp_path):
    dossier = tmp_path / "donnees"
    dossier.mkdir()
    shutil.copy(Path(__file__).parent / "fixtures" / "base_v100.db", dossier / "stock.db")
    avant = sqlite3.connect(dossier / "stock.db")
    avant.execute("UPDATE pieces SET grade = 'HS' WHERE code = 'P-000006'")
    avant.commit()
    lignes_avant = sorted(map(tuple, avant.execute("SELECT * FROM pieces")))
    points_avant = avant.execute("SELECT COUNT(*) FROM points_diagnostic").fetchone()[0]
    avant.close()

    app = create_app(dossier, port=8765)
    conn = db.connecter(app.config["CHEMIN_DB"])
    assert conn.execute("PRAGMA user_version").fetchone()[0] == migrations.VERSION >= 11
    apres = sorted(tuple(r)[:len(lignes_avant[0])] for r in conn.execute("SELECT * FROM pieces"))
    assert apres == lignes_avant                                     # rien de perdu ni de modifié
    p = {r["code"]: r for r in conn.execute("SELECT * FROM pieces")}
    assert (p["P-000005"]["grade_esthetique"], p["P-000005"]["etat_technique"]) == ("B", "non_teste")
    assert (p["P-000006"]["grade_esthetique"], p["P-000006"]["etat_technique"]) == (None, "defectueux")
    d = conn.execute("SELECT grade, grade_esthetique FROM demontages").fetchall()
    assert all(r["grade_esthetique"] == r["grade"] for r in d)
    # Points de diagnostic : tous classés par famille, deux nouveaux ajoutés (rétroéclairage, charge).
    pts = conn.execute("SELECT code, famille FROM points_diagnostic").fetchall()
    assert len(pts) == points_avant + 2 and all(r["famille"] for r in pts)
    assert {"RETROECLAIRAGE", "CHARGE"} <= {r["code"] for r in pts}
    conn.close()
    create_app(dossier, port=8765)                                    # relancer ne refait rien
    conn = db.connecter(app.config["CHEMIN_DB"])
    assert conn.execute("SELECT COUNT(*) FROM points_diagnostic").fetchone()[0] == points_avant + 2
    conn.close()
