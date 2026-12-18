"""PC sans DYMO (collègue avec une imprimante ordinaire) : « Imprimer » passe par la fenêtre d'impression
de Windows, étiquettes sur une feuille A4 ; le test imprime deux QR que le scan reconnaît."""
import pytest

from stock import dymo, impression


@pytest.fixture
def sans_dymo(monkeypatch):
    monkeypatch.setattr(dymo, "disponible", lambda: True)
    monkeypatch.setattr(dymo, "trouver", lambda nom=None: None)
    monkeypatch.setattr(dymo, "imprimantes", lambda: [])
    monkeypatch.setattr(impression, "imprimantes_windows", lambda: ["HP LaserJet MFP", "Microsoft Print to PDF"])
    monkeypatch.setattr(impression, "ENVOYEUR", None)
    monkeypatch.setattr(impression, "DETECTION_SANS_DYMO", True)
    impression._cache_sans_dymo.update(cle=None, valeur=False, le=0.0)
    yield
    impression._cache_sans_dymo.update(cle=None, valeur=False, le=0.0)


def test_mode_reel_bascule_sur_feuille_a4(sans_dymo):
    params = {"imprimante_mode": "dymo"}
    assert impression.sans_dymo(params) and impression.mode_reel(params) == "navigateur"
    etat = impression.verifier_imprimante(params)
    assert etat["pret"] and "HP LaserJet MFP" in etat["message"]
    # Un autre mode choisi à la main n'est pas touché.
    assert impression.mode_reel({"imprimante_mode": "zebra_reseau"}) == "zebra_reseau"


def test_dymo_installee_inchangee(monkeypatch):
    monkeypatch.setattr(dymo, "disponible", lambda: True)
    monkeypatch.setattr(dymo, "trouver", lambda nom=None: object())
    monkeypatch.setattr(impression, "ENVOYEUR", None)
    monkeypatch.setattr(impression, "DETECTION_SANS_DYMO", True)
    impression._cache_sans_dymo.update(cle=None, valeur=False, le=0.0)
    assert impression.mode_reel({"imprimante_mode": "dymo"}) == "dymo"
    impression._cache_sans_dymo.update(cle=None, valeur=False, le=0.0)


def test_imprimer_et_tester_sur_feuille_a4(app, client, sans_dymo):
    r = client.post("/etiquettes/imprimer", data={"codes": "P-000245"})
    assert r.status_code == 302 and "/etiquettes/apercu" in r.headers["Location"]
    r = client.post("/parametres/test-impression", data={})
    assert r.status_code == 302 and "test=1" in r.headers["Location"]
    page = client.get(r.headers["Location"]).get_data(as_text=True)
    assert "size: A4" in page and "TEST-A" in page and "TEST-B" in page
    reglages = client.get("/parametres").get_data(as_text=True)
    assert "feuille A4" in reglages and "HP LaserJet MFP" in reglages


def test_scan_etiquette_de_test(client):
    for code in ("TEST-A", "test-b", "P-000245"):
        r = client.post("/api/scan", json={"code": code})
        d = r.get_json()
        assert r.status_code == 200 and d["ok"] and "bien lue" in d["message"]


def test_labelwriter_550_un_seul_rouleau():
    # 550 : une seule source dans le pilote, pas de rouleau gauche à exiger (sinon rien ne s'imprimerait).
    assert not dymo.deux_rouleaux("DYMO LabelWriter 550", ["Automatically Select"])
    assert not dymo.deux_rouleaux("DYMO LabelWriter 550 Turbo", [])
    assert dymo.deux_rouleaux("DYMO LabelWriter 450 Twin Turbo", [])
    assert dymo.deux_rouleaux("Etiquettes", ["Left Roll", "Right Roll", "Both Rolls"])
    assert dymo.est_dymo("DYMO LabelWriter 550")
