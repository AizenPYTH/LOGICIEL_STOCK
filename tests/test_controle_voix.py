"""Contrôle à la voix : Wolfy comprend (Claude simulé), remplit le contrôle, signale les incohérences."""
import json
from types import SimpleNamespace

from stock import assistant, controle_voix
from tests.test_controle import recevoir_ecrans


class FauxHaiku:
    def __init__(self, reponse: dict, raison="end_turn"):
        self.reponse, self.raison, self.demandes = reponse, raison, []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **k):
        self.demandes.append(k)
        return SimpleNamespace(stop_reason=self.raison, content=[SimpleNamespace(type="text", text=json.dumps(self.reponse))],
                               usage=SimpleNamespace(input_tokens=900, output_tokens=80,
                                                     cache_creation_input_tokens=0, cache_read_input_tokens=0))


def _rep(**k):
    base = {"grade": "", "etat": "fonctionnel", "defauts": [], "autre": "", "incoherence": "",
            "suivant": False, "annuler": False, "reponse": ""}
    return {**base, **k}


def _brancher(client, monkeypatch, reponse, raison="end_turn"):
    client.post("/assistant/reglages", data={"cle": "sk-ant-test-1234", "budget": "3"})
    faux = FauxHaiku(reponse, raison)
    monkeypatch.setattr(assistant, "_CLIENT_FABRIQUE", lambda cle: faux)
    return faux


def test_wolfy_comprend_et_passe_au_suivant(client, conn, monkeypatch):
    recevoir_ecrans(client, conn, n=2)
    code = conn.execute("SELECT code FROM pieces ORDER BY id LIMIT 1").fetchone()["code"]
    page = client.get("/controle").get_data(as_text=True)
    assert 'id="wolfy-mains-libres"' in page and "controle_voix.js" in page
    faux = _brancher(client, monkeypatch, _rep(grade="B", defauts=["tache_petite", "inconnu"], autre="tache en haut à gauche",
                                                suivant=True, reponse="B, tache en haut à gauche."))
    d = client.post("/controle/voix", json={"piece": code, "texte": "grade B petite tache en haut à gauche suivant",
                                            "etat": {}}).get_json()
    assert d["ok"] and d["grade"] == "B" and d["defauts"] == ["tache_petite"] and d["suivant"]
    k = faux.demandes[0]
    assert k["model"] == "claude-haiku-5-5" and k["output_config"]["format"]["type"] == "json_schema"
    assert "tache_petite" in k["output_config"]["format"]["schema"]["properties"]["defauts"]["items"]["enum"]
    assert "en haut à gauche" in k["messages"][0]["content"]
    assert conn.execute("SELECT controle_le FROM pieces WHERE code = ?", (code,)).fetchone()[0] is None   # rien d'enregistré ici
    assert assistant.depense_du_jour(conn) > 0


def test_incoherence_bloque_le_suivant(client, conn, monkeypatch):
    recevoir_ecrans(client, conn, n=1)
    code = conn.execute("SELECT code FROM pieces ORDER BY id LIMIT 1").fetchone()["code"]
    _brancher(client, monkeypatch, _rep(grade="A", defauts=["tache_grande"], suivant=True,
                                         incoherence="Grade A avec une grande tache, tu confirmes ?"))
    d = client.post("/controle/voix", json={"piece": code, "texte": "grade A grosse tache suivant"}).get_json()
    assert d["ok"] and not d["suivant"] and "confirmes" in d["reponse"]
    _brancher(client, monkeypatch, _rep(suivant=True, reponse="ok"))
    d = client.post("/controle/voix", json={"piece": code, "texte": "suivant"}).get_json()
    assert not d["suivant"] and "grade" in d["reponse"]          # « suivant » sans grade : Wolfy le demande
    _brancher(client, monkeypatch, _rep(grade="D"), raison="refusal")
    d = client.post("/controle/voix", json={"piece": code, "texte": "bla"}).get_json()
    assert not d["ok"] and "compris" in d["erreur"]


def test_sans_cle(client, conn):
    recevoir_ecrans(client, conn, n=1)
    code = conn.execute("SELECT code FROM pieces ORDER BY id LIMIT 1").fetchone()["code"]
    d = client.post("/controle/voix", json={"piece": code, "texte": "grade A"}).get_json()
    assert not d["ok"] and "clé" in d["erreur"]
    assert controle_voix.MODELE == "claude-haiku-5-5"
