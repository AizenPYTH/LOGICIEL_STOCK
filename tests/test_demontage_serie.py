"""Démontage en série : écran de contrôle exact, exceptions par Mac, modification groupée, pas de double récupération."""

import re
import threading

import outils  # noqa: E402
from stock import atelier, db, services
from test_atelier_v2 import categorie, macs_recus


def compter(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def preparer(conn, texte="6 A1466", defaut_sur=None):
    """Mac reçus et diagnostiqués ; le premier est démonté et sert de modèle."""
    macs = macs_recus(conn, texte)
    ecr = categorie(conn, "ECR")["id"]
    bat = categorie(conn, "BAT")["id"]
    for i, m in enumerate(macs):
        etats = {ecr: ("ok", None), bat: ("ok", None)}
        if defaut_sur is not None and i == defaut_sur:
            etats[ecr] = ("defectueux", "dalle fissurée")
        outils.diagnostiquer(conn, "Ali", m, etats)
    source = services.mac_par_code(conn, macs[0]["code"])
    plan = atelier.plan_demontage(conn, source)
    atelier.appliquer_demontage(conn, "Ali", source, {l["id"]: {"decision": l["decision"], "grade": l["grade"]} for l in plan},
                                imprimer=False)
    conn.commit()
    autres = [services.mac_par_code(conn, m["code"]) for m in macs[1:]]
    return source, autres, atelier.decisions_du_mac(conn, source["id"])


def test_l_ecran_de_controle_montre_exactement_ce_qui_sera_cree(conn):
    source, macs, modele = preparer(conn, defaut_sur=2)
    avant = {t: compter(conn, t) for t in ("pieces", "produits", "groupes", "historique", "impressions", "demontages")}
    compteur = conn.execute("SELECT valeur FROM compteurs WHERE nom = 'PIECE'").fetchone()[0]
    sim = atelier.simuler_en_masse(conn, "Ali", modele, macs)
    # Rien n'a été écrit : ni pièce, ni numéro, ni étiquette, ni historique.
    assert {t: compter(conn, t) for t in avant} == avant
    assert conn.execute("SELECT valeur FROM compteurs WHERE nom = 'PIECE'").fetchone()[0] == compteur
    assert not conn.in_transaction
    assert sim["macs"] == 5 and sim["exceptions"] >= 1
    ecran = categorie(conn, "ECR")["nom"]
    mac3 = next(r for r in sim["resultats"] if r["mac"] == macs[1]["code"])
    assert any(nom == ecran and "défectueux" in texte for nom, texte in mac3["exceptions"])
    assert ecran not in {d["categorie"] for d in mac3["details"]}
    # La validation produit exactement l'aperçu (même empreinte, mêmes nombres).
    resultats = atelier.appliquer_en_masse(conn, "Ali", modele, macs, imprimer=False)
    for r in resultats:
        r["details"] = atelier._details_crees(conn, r["crees"], set())
    assert atelier.empreinte_resultats(resultats) == sim["empreinte"]
    assert compter(conn, "pieces") - avant["pieces"] == sim["pieces"]
    assert sum(r["a_vendre"] for r in resultats) == sim["a_vendre"]


def test_exceptions_propres_a_un_mac(conn):
    source, macs, modele = preparer(conn, "4 A1466", defaut_sur=2)
    bat, ecr = categorie(conn, "BAT"), categorie(conn, "ECR")
    perso = {
        macs[0]["code"]: {"BAT": {"decision": "inutilisable"}},           # batterie gonflée vue au démontage
        macs[1]["code"]: {"ECR": {"decision": "vente", "grade": "A"}},     # écran défectueux : refus
        macs[2]["code"]: {"BAT": {"decision": "vente", "grade": "C"}},  # sortie du top case, vendue seule
    }
    r = {x["mac"]: x for x in atelier.appliquer_en_masse(conn, "Ali", modele, macs, perso=perso, imprimer=False)}
    assert all(x["ok"] for x in r.values())

    def piece(mac, cat):
        return conn.execute("SELECT p.* FROM pieces p JOIN macs m ON m.id = p.mac_id WHERE m.code = ? AND p.categorie_id = ?"
                            " AND p.statut != 'rebut'", (mac["code"], cat["id"])).fetchone()
    assert piece(macs[0], bat) is None
    assert piece(macs[1], ecr) is None  # jamais retenu, même demandé
    assert any("défectueux" in t for _, t in r[macs[1]["code"]]["exceptions"])
    assert piece(macs[2], bat)["grade"] == "C"
    assert piece(macs[2], bat)["groupe_id"] != piece(source, bat)["groupe_id"]  # grade différent -> autre produit


def test_configurations_differentes_signalees(conn):
    macs = macs_recus(conn, "3 A1466")
    conn.execute("UPDATE macs SET couleur = 'Argent'")
    conn.execute("UPDATE macs SET couleur = NULL, ram_go = 16 WHERE code = ?", (macs[2]["code"],))
    macs = [services.mac_par_code(conn, m["code"]) for m in macs]
    diff = atelier.differences_de_configuration(macs)
    assert diff[macs[0]["code"]] == []
    assert "Couleur : non renseigné (modèle : Argent)" in diff[macs[2]["code"]]
    assert any(d.startswith("Mémoire : 16 Go") for d in diff[macs[2]["code"]])


def test_pas_de_double_recuperation(conn, app):
    source, macs, modele = preparer(conn, "4 A1466")
    atelier.appliquer_en_masse(conn, "Ali", modele, macs, imprimer=False)
    conn.commit()
    n = compter(conn, "pieces")
    # Relancer sur les mêmes Mac (double validation, autre poste…) : mises à jour, aucune pièce en double.
    atelier.appliquer_en_masse(conn, "Ali", modele, macs, imprimer=False)
    conn.commit()
    assert compter(conn, "pieces") == n

    # Deux postes valident le même démontage en même temps.
    autres = macs_recus(conn, "3 A1466")
    conn.commit()
    erreurs = []

    def poste():
        c = db.connecter(app.config["CHEMIN_DB"])
        try:
            cibles = [services.mac_par_code(c, m["code"]) for m in autres]
            atelier.appliquer_en_masse(c, "Poste", modele, cibles, imprimer=False)
            c.commit()
        except Exception as exc:  # noqa: BLE001
            erreurs.append(repr(exc))
        finally:
            c.close()
    fils = [threading.Thread(target=poste) for _ in range(3)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    assert erreurs == []
    par_mac = conn.execute(
        "SELECT m.code, p.categorie_id, COUNT(*) AS n FROM pieces p JOIN macs m ON m.id = p.mac_id"
        " WHERE p.statut != 'rebut' GROUP BY m.code, p.categorie_id HAVING n > 1").fetchall()
    assert par_mac == []
    assert compter(conn, "pieces") == n + 3 * (n // 4)


def test_modifier_une_piece_sur_plusieurs_mac(conn):
    source, macs, modele = preparer(conn, "4 A1466")
    atelier.appliquer_en_masse(conn, "Ali", modele, macs, imprimer=False)
    tous = [source] + macs
    bat = categorie(conn, "BAT")

    def batteries():
        return {r["code"]: r for r in conn.execute("SELECT * FROM pieces WHERE categorie_id = ? AND statut != 'rebut'",
                                                   (bat["id"],))}
    avant = batteries()
    assert len(avant) == 4 and {b["statut"] for b in avant.values()} == {"integree"}
    produits_tc = conn.execute("SELECT COUNT(DISTINCT groupe_id) FROM pieces p JOIN categories c ON c.id = p.categorie_id"
                               " WHERE c.code = 'TC'").fetchone()[0]
    # Les batteries sortent des top cases pour être vendues seules : mêmes pièces, mêmes QR codes.
    n = compter(conn, "pieces")
    apercu = atelier.simuler(conn, atelier.modifier_piece_sur_macs, "Ali", tous, "BAT", decision="vente", imprimer=False)
    assert compter(conn, "pieces") == n and all(r["ok"] for r in apercu)
    atelier.modifier_piece_sur_macs(conn, "Ali", tous, "BAT", decision="vente", imprimer=False)
    apres = batteries()
    assert set(apres) == set(avant) and {b["statut"] for b in apres.values()} == {"en_stock"}
    assert compter(conn, "pieces") == n
    # Le top case sans batterie devient un autre produit (l'acheteur ne reçoit pas la même chose).
    tc = conn.execute("SELECT p.attributs FROM pieces p JOIN categories c ON c.id = p.categorie_id WHERE c.code = 'TC'"
                      " LIMIT 1").fetchone()
    assert "BAT" not in tc["attributs"]
    assert produits_tc == 1
    # Une batterie vendue bloque son Mac ; les autres passent en grade C.
    vendue = next(iter(apres))
    services.sortir_piece(conn, "Ali", vendue, "vendue")
    resultats = atelier.modifier_piece_sur_macs(conn, "Ali", tous, "BAT", grade="C", imprimer=False)
    assert sum(1 for r in resultats if r["ok"]) == 3
    assert "vendue" in next(r for r in resultats if not r["ok"])["erreur"]
    final = batteries()
    assert sorted(b["grade"] for c, b in final.items() if c != vendue) == ["C", "C", "C"]
    assert final[vendue]["grade"] == avant[vendue]["grade"]


def test_ensemble_qui_n_est_plus_garde_entier(conn):
    source, macs, modele = preparer(conn, "2 A1466")
    atelier.appliquer_en_masse(conn, "Ali", modele, macs, imprimer=False)
    tc = categorie(conn, "TC")
    enfants = conn.execute("SELECT c.code FROM categories c WHERE c.parent_code = 'TC'").fetchall()
    assert enfants
    resultats = atelier.modifier_piece_sur_macs(conn, "Ali", [source] + macs, "TC", decision="non_recupere", imprimer=False)
    assert all(r["ok"] for r in resultats), resultats
    # Plus aucun composant n'est « dans un ensemble » qui n'existe plus.
    orphelins = conn.execute("SELECT COUNT(*) FROM pieces p JOIN categories c ON c.id = p.categorie_id"
                             " WHERE c.parent_code = 'TC' AND p.statut = 'integree'").fetchone()[0]
    assert orphelins == 0
    assert conn.execute("SELECT COUNT(*) FROM pieces WHERE categorie_id = ? AND statut != 'rebut'", (tc["id"],)).fetchone()[0] == 0


def test_ecran_de_controle_web(client, conn):
    source, macs, modele = preparer(conn, "4 A1466")
    sans_diag = macs_recus(conn, "A1466")[0]
    conn.commit()
    url = f"/demontage/masse?source={source['code']}&portee=modele"
    html = client.get(url).get_data(as_text=True)
    assert "Écran de contrôle" in html and "pas diagnostiqué" in html
    # Par défaut, seuls les Mac diagnostiqués sont cochés.
    assert re.search(rf'name="cible" value="{sans_diag["code"]}"\s+aria', html)
    empreinte = re.search(r'name="empreinte" value="([0-9a-f]+)"', html).group(1)
    base = {"source": source["code"], "portee": "modele", "macs": "", "perso": "{}",
            "cible": [m["code"] for m in macs]}
    # Modification groupée sur les Mac cochés : rien n'est écrit, l'aperçu change.
    n = compter(conn, "pieces")
    r = client.post("/demontage/masse", data={**base, "action": "grouper", "groupe_piece": "BAT", "groupe_decision": "inutilisable"})
    html2 = r.get_data(as_text=True)
    assert "choix appliqué à 3 Mac" in html2 and compter(conn, "pieces") == n
    # Une validation qui ne correspond plus à l'aperçu affiché est refusée sans rien créer.
    r = client.post("/demontage/masse", data={**base, "action": "appliquer", "empreinte": "0000"})
    assert "Quelque chose a changé" in r.get_data(as_text=True) and compter(conn, "pieces") == n
    r = client.post("/demontage/masse", data={**base, "action": "appliquer", "empreinte": empreinte}, follow_redirects=True)
    assert "Démontage en masse terminé" in r.get_data(as_text=True)
    assert compter(conn, "pieces") > n
    # Exceptions d'un Mac : ouverture du panneau et choix propre.
    assert client.get("/demontage/modifier-piece").status_code == 200
    r = client.post("/demontage/modifier-piece", data={"cible": [m["code"] for m in macs], "piece": "BAT", "grade": "C",
                                                       "action": "apercu"})
    assert "Voir l'effet" in r.get_data(as_text=True) and "→" in r.get_data(as_text=True)


def test_panneau_d_exceptions_web(client, conn):
    source, macs, modele = preparer(conn, "3 A1466")
    base = {"source": source["code"], "portee": "modele", "macs": "", "perso": "{}", "cible": [m["code"] for m in macs]}
    html = client.post("/demontage/masse", data={**base, "action": f"ouvrir:{macs[0]['code']}"}).get_data(as_text=True)
    assert f"Choix propres à {macs[0]['code']}" in html
    champ = f"p_{macs[0]['code']}_BAT"
    assert f'name="{champ}"' in html
    html = client.post("/demontage/masse", data={**base, "ouvert": macs[0]["code"], champ: "inutilisable",
                                                 "action": "actualiser"}).get_data(as_text=True)
    assert "1 choix propre à ce Mac" in html
    assert compter(conn, "pieces") == sum(1 for d in modele.values() if d["decision"] in atelier.CREE_PIECE)


def test_composants_d_un_ensemble_vendu(conn):
    source, macs, modele = preparer(conn, "2 A1466")
    tc = conn.execute("SELECT p.* FROM pieces p JOIN categories c ON c.id = p.categorie_id WHERE c.code = 'TC'"
                      " AND p.mac_id = ?", (source["id"],)).fetchone()
    bat = conn.execute("SELECT p.* FROM pieces p JOIN categories c ON c.id = p.categorie_id WHERE c.code = 'BAT'"
                       " AND p.mac_id = ?", (source["id"],)).fetchone()
    assert bat["parent_id"] == tc["id"] and bat["statut"] == "integree"
    services.sortir_piece(conn, "Ali", tc["code"], "vendue")
    assert services.piece_par_code(conn, bat["code"])["statut"] == "vendue"
    # La batterie est partie avec le top case : impossible de la « sortir » pour la revendre.
    r = atelier.modifier_piece_sur_macs(conn, "Ali", [source], "BAT", decision="vente", imprimer=False)
    assert not r[0]["ok"] and "on n'y touche plus" in r[0]["erreur"]
    plan = {l["code"]: l for l in atelier.plan_demontage(conn, services.mac_par_code(conn, source["code"]))}
    assert plan["BAT"]["verrouillee"] and plan["TC"]["verrouillee"]
    decisions = {l["id"]: {"decision": l["decision"], "grade": l["grade"]} for l in plan.values()}
    decisions[plan["BAT"]["id"]]["decision"] = "vente"
    import pytest
    from stock.services import ErreurMetier
    with pytest.raises(ErreurMetier, match="ne peut plus en sortir"):
        atelier.appliquer_demontage(conn, "Ali", services.mac_par_code(conn, source["code"]), decisions, imprimer=False)
    # Refaire le démontage du Mac sans rien changer laisse l'ensemble vendu intact.
    decisions[plan["BAT"]["id"]]["decision"] = "ensemble"
    atelier.appliquer_demontage(conn, "Ali", services.mac_par_code(conn, source["code"]), decisions, imprimer=False)
    bat2 = services.piece_par_code(conn, bat["code"])
    assert bat2["parent_id"] == tc["id"] and bat2["statut"] == "vendue"  # partie avec son top case
