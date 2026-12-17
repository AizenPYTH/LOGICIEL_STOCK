import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stock import create_app, db  # noqa: E402
from stock import impression  # noqa: E402
from stock.ebay import client as client_ebay  # noqa: E402


@pytest.fixture(autouse=True)
def _sans_detection_dymo(monkeypatch):
    """Le PC de test (Windows en CI) n'a pas de DYMO : sans cela tout basculerait sur la feuille A4."""
    monkeypatch.setattr(impression, "DETECTION_SANS_DYMO", False)


@pytest.fixture(autouse=True)
def _ebay_debloque():
    """Le mode démonstration coupe eBay pour tout le programme : chaque test repart sans blocage."""
    client_ebay.bloquer(None)
    yield
    client_ebay.bloquer(None)


@pytest.fixture
def app(tmp_path):
    app = create_app(tmp_path / "donnees", port=8765)
    app.config["TESTING"] = True
    return app


@pytest.fixture
def client(app):
    c = app.test_client()
    c.set_cookie("operateur", "Test")
    return c


@pytest.fixture
def conn(app):
    c = db.connecter(app.config["CHEMIN_DB"])
    yield c
    c.close()
