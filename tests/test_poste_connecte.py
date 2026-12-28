"""Plusieurs PC sur le même réseau : poste connecté au PC principal."""
import socket
import threading
from pathlib import Path

from werkzeug.serving import make_server

from stock import create_app, db, impression, poste, services


def _port_libre():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_poste_connecte_affiche_le_principal_et_imprime_chez_lui(tmp_path):
    port = _port_libre()
    principal = create_app(tmp_path / "principal", port=port)
    principal.config["TESTING"] = True
    serveur = make_server("127.0.0.1", port, principal, threaded=True)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        c = db.connecter(principal.config["CHEMIN_DB"])
        cat = c.execute("SELECT id FROM categories WHERE code = 'ECR'").fetchone()["id"]
        bac = services.creer_bac(c, "test", cat, emplacement="Étagère 1", nom="R-77")
        c.commit()
        c.close()

        dossier_poste = tmp_path / "poste"
        dossier_poste.mkdir()
        poste.ecrire(dossier_poste, f"127.0.0.1:{port}", "Atelier 2")
        app = create_app(dossier_poste, port=_port_libre())
        app.config["TESTING"] = True
        client = app.test_client()

        # Les pages viennent du principal (son bac R-77), mais les Paramètres restent ceux de ce PC
        assert "R-77" in client.get("/rangement").get_data(as_text=True)
        assert "Page de <strong>ce PC</strong>" in client.get("/parametres").get_data(as_text=True)

        # Étiquette demandée depuis le poste : gardée de côté par le principal, jamais imprimée là-bas
        client.post("/etiquettes/imprimer", data={"codes": bac})
        c = db.connecter(principal.config["CHEMIN_DB"])
        ligne = c.execute("SELECT statut, poste FROM impressions WHERE code = ?", (bac,)).fetchone()
        assert ligne["poste"] == "Atelier 2" and ligne["statut"] == "en_attente"
        assert impression.traiter_file(c)["envoyees"] == 0
        c.close()

        # Le poste la récupère et la met dans SA file, avec le texte préparé par le principal
        cp = db.connecter(app.config["CHEMIN_DB"])
        assert poste.recuperer_une_fois(cp, f"127.0.0.1:{port}", "Atelier 2") == 1
        assert cp.execute("SELECT COUNT(*) FROM impressions WHERE code = ? AND statut = 'en_attente'",
                          (bac,)).fetchone()[0] == 1
        from stock import etiquettes
        e = etiquettes.etiquette_pour(cp, bac)
        assert e is not None and e.bac
        cp.close()
    finally:
        serveur.shutdown()
        poste.ETIQUETTES_DISTANTES.clear()


def test_poste_injoignable_page_claire(tmp_path):
    poste.ecrire(tmp_path, f"127.0.0.1:{_port_libre()}", "X")
    app = create_app(tmp_path)
    app.config["TESTING"] = True
    r = app.test_client().get("/")
    assert r.status_code == 503 and "PC principal ne répond pas" in r.get_data(as_text=True)


def test_page_plusieurs_pc(client):
    page = client.get("/poste").get_data(as_text=True)
    assert "Poste connecté" in page and "Adresse de ce PC" in page
    r = client.post("/poste", data={"mode": "connecte", "principal": "pas une adresse !"}, follow_redirects=True)
    assert "Adresse invalide" in r.get_data(as_text=True)
