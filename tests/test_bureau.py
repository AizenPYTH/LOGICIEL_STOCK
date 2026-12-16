"""Fenêtre du logiciel : reconnaissance du retour eBay (comme EBAY MANAGER) et mode « bureau »."""

from pathlib import Path

import pytest

from stock import bureau

RETOUR_OK = ("https://signin.ebay.com/ws/eBayISAPI.dll?ThirdPartyAuthSucessFailure&isAuthSuccessful=true"
             "&state=abc&code=v%5E1.1%23i%5E1%23r%5E1&expires_in=299")


@pytest.mark.parametrize("adresse, attendu", [
    (RETOUR_OK, RETOUR_OK),
    ("https://auth2.ebay.com/oauth2/ThirdPartyAuthSucessFailure?state=x&code=v%5E1.1&expires_in=299", True),
    # La page d'autorisation elle-même (response_type=code) n'est pas un retour.
    ("https://auth.ebay.com/oauth2/authorize?client_id=A&response_type=code&redirect_uri=R&scope=s&state=x", None),
    ("https://auth.ebay.com/oauth2/authorize?code=piege", None),
    # Page eBay avec un « code » mais sans la preuve d'une autorisation réussie.
    ("https://signin.ebay.com/ws/eBayISAPI.dll?SignIn&code=abc", None),
    # Adresse de retour personnalisée (hors eBay) : le code suffit.
    ("https://atelier.example/retour-ebay?code=v%5E1.1%23i&state=x", True),
    ("http://localhost:3000/callback#code=v%5E1.1&state=x", True),
    ("https://www.ebay.fr/", None),
    ("", None),
    (None, None),
])
def test_adresse_de_retour_ebay(adresse, attendu):
    resultat = bureau.adresse_de_retour_ebay(adresse)
    if attendu is True:
        assert resultat == adresse
    else:
        assert resultat == attendu


def test_refus_ebay():
    assert bureau.refus_ebay("https://signin.ebay.com/ws/eBayISAPI.dll?ThirdPartyAuthSucessFailure&isAuthSuccessful=false")
    assert not bureau.refus_ebay(RETOUR_OK)


def test_mode_bureau_par_cookie(client):
    html = client.get("/parametres/ebay").get_data(as_text=True)
    assert "<body data-bureau" not in html
    r = client.get("/?fenetre=bureau")
    assert "fenetre=bureau" in r.headers.get("Set-Cookie", "")
    assert "<body data-bureau" in r.get_data(as_text=True)
    # Le cookie garde le mode sur les pages suivantes.
    assert "<body data-bureau" in client.get("/parametres/donnees").get_data(as_text=True)
    assert "data-ouvrir-dossier" in client.get("/parametres/donnees").get_data(as_text=True)


def test_connexion_ebay_en_un_clic_dans_la_fenetre(client, conn):
    from test_ebay import configurer

    configurer(conn)
    client.get("/?fenetre=bureau")
    html = client.get("/parametres/ebay").get_data(as_text=True)
    assert "le logiciel récupère la connexion tout seul" in html
    assert 'id="form-code-ebay" style="margin-top:14px" hidden' in html
    # Dans un navigateur : les trois étapes du copier-coller.
    client.delete_cookie("fenetre")
    html = client.get("/parametres/ebay").get_data(as_text=True)
    assert "copiez <strong>l'adresse complète</strong>" in html


def test_logiciel_reconnu(client):
    assert client.get("/api/logiciel").get_json()["logiciel"] == "Stock Mac"


def test_fenetre_seulement_sous_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(bureau.sys, "platform", "linux")
    with pytest.raises(bureau.FenetreImpossible):
        bureau.ouvrir_fenetre("http://127.0.0.1:8765", tmp_path)


def test_repere_de_l_accueil_pour_les_controles_de_l_exe(client):
    """La fabrication de l'exe (fenêtre et serveur) cherche ce texte sur l'accueil."""
    from stock import bureau
    html = client.get("/").get_data(as_text=True)
    assert bureau.MARQUEUR_ACCUEIL in html.replace("&#39;", "'")
    workflow = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "exe-windows.yml").read_text(encoding="utf-8")
    assert '-match "De la palette"' in workflow and "stock/data;stock/data" in workflow
