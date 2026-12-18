"""Interface simplifiée : parcours guidé d'une palette et d'un Mac, sections repliables, une action principale."""

from stock import parcours, services

from test_atelier_v2 import macs_recus


def test_parcours_palette_donne_la_prochaine_etape(client, conn, app):
    macs = macs_recus(conn, "2 A1466")
    conn.commit()
    lot = conn.execute("SELECT * FROM lots").fetchone()
    with app.test_request_context():
        p = parcours.palette(conn, lot)
    assert [e["cle"] for e in p["etapes"]] == ["reception", "identifier", "verifier", "diagnostic", "demontage",
                                                "etiquettes", "rangement"]
    assert p["etapes"][0]["etat"] == "fait" and p["prochaine"] is not None and not p["termine"]
    assert sum(1 for e in p["etapes"] if e["etat"] == "encours") == 1
    page = client.get(f"/lots/{lot['code']}").get_data(as_text=True)
    assert "Prochaine étape" in page and 'class="etapes-parcours"' in page and 'aria-current="step"' in page
    # Les informations secondaires restent sur la page, repliées
    for titre in ("Rentabilité", "Documents", "Informations de la palette", "Historique", "Supprimer la palette"):
        assert titre in page
    assert 'id="rentabilite"' in page and 'data-repli="lot-documents"' in page
    m = services.mac_par_code(conn, macs[0]["code"])
    with app.test_request_context():
        pm = parcours.mac(conn, m)
    assert [e["cle"] for e in pm["etapes"]] == ["identifier", "diagnostic", "demontage", "etiquettes", "rangement"]
    page = client.get(f"/macs/{m['code']}").get_data(as_text=True)
    assert "Où en est ce Mac ?" in page and 'id="identification"' in page and "Supprimer ce Mac" in page


def test_accueil_liste_ce_qu_il_y_a_a_faire(client, conn):
    macs_recus(conn, "2 A1466")
    conn.commit()
    page = client.get("/").get_data(as_text=True)
    assert "À faire maintenant" in page and "Mac à diagnostiquer" in page
    assert page.count('class="bouton primaire"') == 1  # une seule action principale


def test_demontage_replie_les_pieces_jamais_vendues(client, conn):
    """Démontage : seules les pièces vendues sur eBay sont montrées ; les autres (coque, charnières, caméra…)
    sont repliées sous « Autres pièces », non récupérées ou laissées dans leur ensemble, et restent envoyées."""
    from stock import atelier
    mac = services.mac_par_code(conn, macs_recus(conn, "1 A1466")[0]["code"])
    conn.commit()
    plan = {l["code"]: l for l in atelier.plan_demontage(conn, mac)}
    montrees = {c for c, l in plan.items() if not l["secondaire"]}
    assert {"ECR", "TC", "CM", "BAT", "TRK", "CLA", "DCIN"} <= montrees
    assert not montrees & {"COQ", "CHA", "CAM", "ANT", "MIC", "DISS", "DAL", "ALI", "AUT"}
    assert plan["COQ"]["decision"] == "non_recupere"            # jamais vendue : plus « Vendre » d'office
    assert plan["CAM"]["decision"] == "ensemble"                 # reste dans l'écran complet, comme avant
    assert plan["ECR"]["decision"] == "vente" and plan["BAT"]["decision"] == "ensemble"
    page = client.get(f"/macs/{mac['code']}/demontage").get_data(as_text=True)
    nb = sum(1 for l in plan.values() if l["secondaire"])
    assert f"Autres pièces ({nb})" in page and page.count(" secondaire ") == nb
    assert 'class="arbre arbre-simple reduit"' in page
    assert f'name="recuperation_{plan["COQ"]["id"]}" value="non_recuperable" checked' in page    # toujours envoyée
