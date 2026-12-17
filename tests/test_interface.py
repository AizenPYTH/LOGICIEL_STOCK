"""Interface 1.1 : actions rapides, raccourcis, tableaux triables, pages sans fuite de données techniques."""

import json
import re

from test_atelier_v2 import categorie, macs_recus

import outils

PAGES = ["/", "/reception", "/lots", "/macs", "/diagnostic", "/demontage", "/produits", "/pieces",
         "/bacs", "/impressions", "/historique", "/ebay", "/ebay/revue", "/ebay/fiches", "/ventes", "/rentabilite",
         "/apple", "/apple/modeles/nouveau", "/parametres", "/parametres/sauvegardes", "/photos/manquantes",
         "/photos/phototheque", "/recherche?q=A1466", "/mise-a-jour"]


def actions(page: str) -> list:
    bloc = re.search(r'<script type="application/json" id="actions-rapides"[^>]*>(.*?)</script>', page, re.DOTALL)
    return json.loads(bloc.group(1))


def test_actions_rapides_menent_toutes_a_une_page(client):
    liste = actions(client.get("/").get_data(as_text=True))
    assert len(liste) >= 25
    raccourcis = [a[4] for a in liste if a[4]]
    assert len(raccourcis) == len(set(raccourcis))  # pas deux pages sur le même raccourci
    for titre, url, *_ in liste:
        assert client.get(url).status_code == 200, (titre, url)


def test_pages_sans_fuite_technique(client, app):
    for url in PAGES:
        r = client.get(url)
        page = r.get_data(as_text=True)
        assert r.status_code == 200, url
        for motif in ("sqlite3.Row", "Traceback", "Une erreur inattendue", "{{", "{%"):
            assert motif not in page, (url, motif)
        # Le numéro de version du menu n'est jamais écrasé par une variable de la page (bug de la 1.0 sur /apple).
        assert f'title="Mise à jour du logiciel">Version {app.config["VERSION"]}</a>' in page, url


def test_tableaux_triables(client, conn):
    mac = macs_recus(conn, "2 A1466")[0]
    outils.demonter(conn, "Ali", mac, [{"categorie_id": categorie(conn, "ECR")["id"], "grade": "A"}])
    conn.commit()
    for url in ("/macs", "/pieces", "/produits", "/lots", "/apple", "/rentabilite"):
        assert "<table data-triable" in client.get(url).get_data(as_text=True), url
