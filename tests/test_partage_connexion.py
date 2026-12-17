"""Connexion eBay donnée à un collègue : fichier chiffré par mot de passe (aucun appel à eBay)."""
import io

import pytest

from stock.ebay import compte, partage, poste
from stock.services import ErreurMetier
from test_ebay import configurer


def test_export_puis_import_sur_un_autre_poste(conn, client, app, tmp_path):
    configurer(conn, connecte=True)
    compte.enregistrer(conn, {"ebay_utilisateur": "snowolf_store", "ebay_politique_livraison": "POL-1",
                              "ebay_emplacement": "ATELIER"})
    conn.commit()
    with pytest.raises(ErreurMetier, match="au moins 8"):
        partage.exporter(conn, "court")
    r = client.post("/ebay/connexion/exporter", data={"mot_de_passe": "chat-noir-42", "confirmation": "chat-noir-42"})
    assert r.status_code == 200 and "connexion-ebay.stockmac" in r.headers["Content-Disposition"]
    fichier = r.data
    original = compte.reglages(conn)
    # Rien n'est lisible sans le mot de passe.
    for secret in (original["ebay_client_secret"], original["ebay_jeton_refresh"], "snowolf_store"):
        assert secret.encode() not in fichier

    # Poste du collègue : base neuve, rien de configuré.
    from stock import create_app
    autre = create_app(tmp_path / "collegue")
    cl = autre.test_client()
    cl.set_cookie("operateur", "Collègue")
    page = cl.get("/parametres/ebay").get_data(as_text=True)
    assert "Recevoir la connexion" in page and "Donner la connexion" not in page
    envoi = lambda mdp: cl.post("/ebay/connexion/importer", content_type="multipart/form-data",  # noqa: E731
                                data={"fichier": (io.BytesIO(fichier), "connexion-ebay.stockmac"), "mot_de_passe": mdp})
    assert "Mot de passe incorrect" in cl.get(envoi("mauvais").headers["Location"]).get_data(as_text=True)
    from stock import db
    c2 = db.connecter(autre.config["CHEMIN_DB"])
    assert not compte.configure(compte.reglages(c2))
    assert "Compte eBay connecté : snowolf_store" in cl.get(envoi("chat-noir-42").headers["Location"]).get_data(as_text=True)
    recu = compte.reglages(c2)
    for cle in ("ebay_client_id", "ebay_client_secret", "ebay_runame", "ebay_jeton_refresh",
                "ebay_utilisateur", "ebay_politique_livraison", "ebay_emplacement"):
        assert recu[cle] == original[cle], cle
    assert compte.connecte(recu) and recu["ebay_jeton_acces"] == ""
    assert poste.prefixe(c2) == ""  # le préfixe se règle sur chaque poste, il ne voyage pas
    c2.close()


def test_fichier_etranger_ou_poste_non_connecte(conn):
    with pytest.raises(ErreurMetier, match="Connectez d'abord"):
        partage.exporter(conn, "chat-noir-42")
    with pytest.raises(ErreurMetier, match="pas une connexion eBay"):
        partage.importer(conn, b"n'importe quoi", "chat-noir-42")
    with pytest.raises(ErreurMetier, match="abîmé"):
        partage.importer(conn, partage.EN_TETE + b"%%%", "chat-noir-42")


def test_mots_de_passe_differents(conn, client):
    configurer(conn, connecte=True)
    conn.commit()
    r = client.post("/ebay/connexion/exporter", data={"mot_de_passe": "chat-noir-42", "confirmation": "chat-noir-43"},
                    follow_redirects=True)
    assert "pas identiques" in r.get_data(as_text=True)
