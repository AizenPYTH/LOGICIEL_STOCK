import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stock import create_app, db  # noqa: E402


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
