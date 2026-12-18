"""Diagnostic (1.1) : points rangés par catégorie, 4 états par point, alertes de contrôles complémentaires
qui ne notent jamais un autre point défectueux d'office."""

from test_atelier_v2 import macs_recus

from stock import atelier, services


def _points(conn, mac):
    return {p["code"]: p for p in atelier.points_du_mac(conn, services.mac_par_code(conn, mac["code"]))}


def _formulaire(points, **etats):
    return {f"etat_{p['id']}": etats.get(code, "non_teste") for code, p in points.items()}


def test_points_ranges_par_categorie(client, conn):
    mac = macs_recus(conn, "1 A1706")[0]
    conn.commit()
    points = atelier.points_du_mac(conn, mac)
    familles = atelier.points_par_famille(points)
    noms = [f["nom"] for f in familles]
    assert noms == ["Écran", "Top case (clavier, trackpad, rétroéclairage)", "Batterie et alimentation", "Carte mère",
                    "Connectivité", "Audio et refroidissement"]
    par_code = {f["code"]: {p["code"] for p in f["points"]} for f in familles}
    assert {"CLAVIER", "TRACKPAD", "RETROECLAIRAGE"} <= par_code["top_case"]
    assert {"BATTERIE", "CHARGE"} <= par_code["alimentation"]
    assert "VENTILATEUR" in par_code["audio"] and "WIFI" in par_code["connectivite"]
    page = client.get(f"/macs/{mac['code']}/diagnostic").get_data(as_text=True)
    for nom in noms:
        assert nom in page
    for etat in ("Fonctionnel", "Défectueux", "Non testé", "Test impossible"):
        assert etat in page


def test_quatre_etats_enregistres(client, conn):
    mac = macs_recus(conn, "1 A1706")[0]
    conn.commit()
    pts = _points(conn, mac)
    data = _formulaire(pts, ECRAN="ok", CLAVIER="defectueux", BATTERIE="test_impossible")
    data[f"commentaire_{pts['CLAVIER']['id']}"] = "touche A"
    assert client.post(f"/macs/{mac['code']}/diagnostic", data=data).status_code == 302
    apres = _points(conn, mac)
    assert (apres["ECRAN"]["etat"], apres["CLAVIER"]["etat"], apres["BATTERIE"]["etat"], apres["WIFI"]["etat"]) == (
        "ok", "defectueux", "test_impossible", "non_teste")
    assert apres["CLAVIER"]["commentaire"] == "touche A"
    assert services.mac_par_code(conn, mac["code"])["diagnostic"] == "defectueux"
    # Un état inconnu est refusé sans rien écrire.
    data = _formulaire(pts, ECRAN="cassé")
    client.post(f"/macs/{mac['code']}/diagnostic", data=data)
    assert _points(conn, mac)["ECRAN"]["etat"] == "ok"


def test_alertes_sans_rien_noter_defectueux(client, conn):
    mac = macs_recus(conn, "1 A1706")[0]
    conn.commit()
    pts = _points(conn, mac)
    client.post(f"/macs/{mac['code']}/diagnostic", data=_formulaire(pts, ECRAN="defectueux", BATTERIE="defectueux"))
    apres = _points(conn, mac)
    # Seuls les points choisis sont défectueux : aucun point lié (carte mère, charge, nappes…) n'a changé.
    assert {c for c, p in apres.items() if p["etat"] == "defectueux"} == {"ECRAN", "BATTERIE"}
    alertes = atelier.alertes_diagnostic(list(apres.values()))
    assert [a["point"] for a in alertes] == [apres["ECRAN"]["nom"], apres["BATTERIE"]["nom"]]
    assert "carte mère" in alertes[0]["texte"]
    page = client.get(f"/macs/{mac['code']}/diagnostic").get_data(as_text=True)
    assert "Contrôles complémentaires conseillés" in page and "rien n" in page
    # Un point non testé ou en « test impossible » ne déclenche pas d'alerte.
    client.post(f"/macs/{mac['code']}/diagnostic", data=_formulaire(pts, ECRAN="test_impossible"))
    assert atelier.alertes_diagnostic(list(_points(conn, mac).values())) == []


def test_test_impossible_reste_a_tester_au_demontage(conn):
    mac = macs_recus(conn, "1 A1706")[0]
    pts = _points(conn, mac)
    atelier.enregistrer_diagnostic(conn, "Ali", mac, {pts["BATTERIE"]["id"]: ("test_impossible", None)})
    plan = {l["code"]: l for l in atelier.plan_demontage(conn, services.mac_par_code(conn, mac["code"]))}
    assert plan["BAT"]["etat_technique"] == "test_impossible"
    assert plan["BAT"]["decision"] != "inutilisable"            # pas traité comme défectueux
