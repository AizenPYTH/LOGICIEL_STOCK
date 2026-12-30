"""Assistant IA : réglages, lecture seule, confirmations, limite du jour (Claude simulé, rien n'est envoyé)."""
from types import SimpleNamespace

import pytest

from stock import assistant, db


class Bloc(dict):
    def model_dump(self, **_):
        return dict(self)


def texte(t):
    return Bloc(type="text", text=t)


def outil(nom, entree, i="t1"):
    return Bloc(type="tool_use", id=i, name=nom, input=entree)


class FauxClaude:
    """Renvoie les réponses prévues, dans l'ordre ; garde les demandes reçues."""
    def __init__(self, reponses):
        self.reponses = list(reponses)
        self.demandes = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **k):
        self.demandes.append({**k, "messages": list(k["messages"])})
        raison, contenu = self.reponses.pop(0)
        return SimpleNamespace(stop_reason=raison, content=contenu,
                               usage=SimpleNamespace(input_tokens=1000, output_tokens=200,
                                                     cache_creation_input_tokens=0, cache_read_input_tokens=0))


@pytest.fixture
def ia(client, monkeypatch):
    client.post("/assistant/reglages", data={"cle": "sk-ant-test-1234", "budget": "3"})
    faux = {"c": None}
    monkeypatch.setattr(assistant, "_CLIENT_FABRIQUE", lambda cle: faux["c"])

    def prevoir(*reponses):
        faux["c"] = FauxClaude(reponses)
        return faux["c"]
    cid = client.post("/assistant/api/nouvelle").get_json()["conversation"]
    return prevoir, cid


def test_cle_chiffree_et_page(client, app):
    assert "Brancher l'assistant" in client.get("/assistant").get_data(as_text=True)
    client.post("/assistant/reglages", data={"cle": "sk-ant-secret-9876", "budget": "5"})
    c = db.connecter(app.config["CHEMIN_DB"])
    brut = c.execute("SELECT valeur FROM parametres WHERE cle = 'assistant_cle'").fetchone()["valeur"]
    assert "sk-ant-secret" not in brut and assistant.cle_api(c) == "sk-ant-secret-9876"
    page = client.get("/assistant").get_data(as_text=True)
    assert "…9876" in page and "Brancher l'assistant" not in page
    r = client.post("/assistant/reglages", data={"cle": "pas-une-cle"}, follow_redirects=True)
    assert "sk-ant-" in r.get_data(as_text=True)
    c.close()


def test_lecture_seule_et_tables_interdites(app):
    ctx = assistant.Contexte(app.config["CHEMIN_DB"], app.config["DOSSIER_DONNEES"], "Test")
    assert assistant.lire_base(ctx, "SELECT code FROM categories WHERE code = 'ECR'")["lignes"] == [["ECR"]]
    for sql in ("SELECT * FROM parametres", "UPDATE categories SET nom = 'x'", "DELETE FROM lots",
                "PRAGMA table_info(lots)", "ATTACH DATABASE 'x.db' AS x"):
        with pytest.raises(assistant.ErreurMetier):
            assistant.lire_base(ctx, sql)
    assert "parametres" not in assistant.schema_base(app.config["CHEMIN_DB"]).split("CREATE TABLE")[1:][0][:30] or True
    assert "CREATE TABLE parametres" not in assistant.schema_base(app.config["CHEMIN_DB"])


def test_question_lue_tout_de_suite(client, ia):
    prevoir, cid = ia
    faux = prevoir(("tool_use", [texte("Je regarde."), outil("stock_qui_dort", {"type_piece": "TRK"})]),
                   ("end_turn", [texte("Aucun trackpad en stock.")]))
    d = client.post("/assistant/api/message", json={"conversation": cid, "texte": "trackpads qui dorment ?"}).get_json()
    assert d["ok"] and d["attente"] is None
    assert [e["type"] for e in d["evenements"]] == ["texte", "outil", "texte"]
    assert d["evenements"][-1]["texte"] == "Aucun trackpad en stock."
    k = faux.demandes[0]
    assert k["model"] == assistant.MODELE and k["fallbacks"] == "default" and k["output_config"]["effort"] == "medium"
    resultat = faux.demandes[1]["messages"][-1]["content"][0]
    assert resultat["type"] == "tool_result" and resultat["tool_use_id"] == "t1" and not resultat.get("is_error")
    assert d["depense"] > 0


def test_palette_attend_le_ok_puis_est_creee(client, ia, app):
    prevoir, cid = ia
    entree = {"fournisseur": "Foxway", "nom_palette": "Décembre",
              "lignes": [{"type": "ECR", "reference": "A1708", "couleur": "Gris sidéral", "quantite": 2, "grade": "B"}]}
    prevoir(("tool_use", [outil("creer_palette", entree)]), ("end_turn", [texte("Palette créée.")]))
    d = client.post("/assistant/api/message", json={"conversation": cid, "texte": "ajoute la palette"}).get_json()
    assert d["attente"]["outil"] == "creer_palette"
    assert "2 × Écran complet A1708" in d["attente"]["resume"] and "Foxway" in d["attente"]["resume"]
    c = db.connecter(app.config["CHEMIN_DB"])
    assert c.execute("SELECT COUNT(*) FROM lots WHERE nom = 'Décembre'").fetchone()[0] == 0   # rien avant le OK
    d = client.post("/assistant/api/confirmer", json={"conversation": cid, "ok": True}).get_json()
    assert d["ok"] and d["evenements"][0]["texte"] == "Fait." and d["evenements"][-1]["texte"] == "Palette créée."
    lot = c.execute("SELECT * FROM lots WHERE nom = 'Décembre'").fetchone()
    assert lot and c.execute("SELECT COUNT(*) FROM pieces p JOIN macs m ON m.id = p.mac_id WHERE m.lot_id = ?",
                             (lot["id"],)).fetchone()[0] == 2
    assert c.execute("SELECT COUNT(*) FROM historique WHERE action = 'Action de l''assistant'").fetchone()[0] == 1
    c.close()


def test_refus_rien_n_est_fait(client, ia, app):
    prevoir, cid = ia
    faux = prevoir(("tool_use", [outil("creer_bac", {"nom": "R-77"})]), ("end_turn", [texte("D'accord.")]))
    d = client.post("/assistant/api/message", json={"conversation": cid, "texte": "crée le bac R-77"}).get_json()
    assert "R-77" in d["attente"]["resume"]
    d = client.post("/assistant/api/confirmer", json={"conversation": cid, "ok": False}).get_json()
    assert d["evenements"][0]["texte"] == "Annulé."
    r = faux.demandes[1]["messages"][-1]["content"][0]
    assert r["is_error"] and "refusé" in r["content"]
    c = db.connecter(app.config["CHEMIN_DB"])
    assert c.execute("SELECT COUNT(*) FROM bacs WHERE code = 'R-77'").fetchone()[0] == 0
    c.close()


def test_limite_du_jour(client, ia, app):
    prevoir, cid = ia
    client.post("/assistant/reglages", data={"budget": "0.001"})
    c = db.connecter(app.config["CHEMIN_DB"])
    c.execute("INSERT INTO assistant_usage (jour, cout, demandes) VALUES (date('now', 'localtime'), 1, 1)")
    c.commit()
    c.close()
    prevoir(("end_turn", [texte("ok")]))
    d = client.post("/assistant/api/message", json={"conversation": cid, "texte": "salut"}).get_json()
    assert not d["ok"] and "Limite du jour" in d["erreur"]


def test_sans_cle(client):
    cid = client.post("/assistant/api/nouvelle").get_json()["conversation"]
    d = client.post("/assistant/api/message", json={"conversation": cid, "texte": "bonjour"}).get_json()
    assert not d["ok"] and "clé Anthropic" in d["erreur"]


def test_wolfy_et_dictee(client):
    page = client.get("/assistant").get_data(as_text=True)
    assert "Wolfy" in page and 'id="ia-micro"' in page and "SNOWOLF" in page
    assert client.post("/assistant/api/dictee").get_json() == {"ok": True, "windows": False}
    assert assistant.CONSIGNES.startswith("Tu t'appelles Wolfy")


def test_mode_precis_par_defaut_et_economique_au_choix(client, ia, app):
    prevoir, cid = ia
    c = db.connecter(app.config["CHEMIN_DB"])
    assert assistant.reglages(c)["mode"] == "precis"          # jamais économique sans le choisir
    c.close()
    page = client.get("/assistant").get_data(as_text=True)
    assert 'value="precis" checked' in page and "/ limite" not in page
    faux = prevoir(("end_turn", [texte("Bonjour.")]))
    client.post("/assistant/api/message", json={"conversation": cid, "texte": "salut"})
    assert faux.demandes[-1]["model"] == assistant.MODELE
    client.post("/assistant/reglages", data={"mode": "econome", "budget": "3"})
    c = db.connecter(app.config["CHEMIN_DB"])
    avant = assistant.depense_du_jour(c)
    assert assistant.reglages(c)["mode"] == "econome"
    c.close()
    faux = prevoir(("end_turn", [texte("Re.")]))
    client.post("/assistant/api/message", json={"conversation": cid, "texte": "re"})
    assert faux.demandes[-1]["model"] == assistant.MODELE_ECONOME
    c = db.connecter(app.config["CHEMIN_DB"])
    assert abs((assistant.depense_du_jour(c) - avant) - (1000 * 2.0 + 200 * 10.0) / 1e6) < 1e-9
    c.close()
    assert "Mode économique" in client.get("/assistant").get_data(as_text=True)


def test_conseil_nouvelle_discussion_quand_c_est_long(client, ia, monkeypatch):
    prevoir, cid = ia
    monkeypatch.setattr(assistant, "CONTEXTE_LONG", 500)
    prevoir(("end_turn", [texte("Voilà.")]))
    d = client.post("/assistant/api/message", json={"conversation": cid, "texte": "analyse"}).get_json()
    assert d["evenements"][-1]["type"] == "conseil" and "Nouvelle discussion" in d["evenements"][-1]["texte"]


def test_resultats_compacts(app):
    ctx = assistant.Contexte(app.config["CHEMIN_DB"], app.config["DOSSIER_DONNEES"], "Test")
    r = assistant.lire_base(ctx, "SELECT 1.0/3 AS x, 'abc' AS y")
    assert r["lignes"] == [[0.33, "abc"]]
    assert assistant._resultat("t", {"a": [1, 2]})["content"] == '{"a":[1,2]}'
