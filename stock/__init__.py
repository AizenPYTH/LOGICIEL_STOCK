"""Logiciel de gestion des Mac et pièces détachées."""

from __future__ import annotations

from pathlib import Path

from flask import Flask

from . import db
from .config import PORT_PAR_DEFAUT, dossier_donnees, dossier_ressources

__version__ = "0.2.0"


def create_app(dossier: Path | None = None, port: int = PORT_PAR_DEFAUT) -> Flask:
    ressources = dossier_ressources()
    app = Flask(
        __name__,
        template_folder=str(ressources / "templates"),
        static_folder=str(ressources / "static"),
    )
    donnees = Path(dossier) if dossier else dossier_donnees()
    (donnees / "documents").mkdir(parents=True, exist_ok=True)
    app.config.update(
        DOSSIER_DONNEES=donnees,
        CHEMIN_DB=donnees / "stock.db",
        DOSSIER_DOCUMENTS=donnees / "documents",
        PORT=port,
        MAX_CONTENT_LENGTH=50 * 1024 * 1024,
        SECRET_KEY=_cle_secrete(donnees),
        VERSION=__version__,
    )
    db.initialiser(app.config["CHEMIN_DB"])

    from .web import bp
    app.register_blueprint(bp)
    return app


def _cle_secrete(donnees: Path) -> str:
    """Clé des cookies de session, créée une fois et gardée dans le dossier des données."""
    import secrets

    fichier = donnees / ".cle"
    if fichier.exists():
        return fichier.read_text(encoding="utf-8").strip()
    cle = secrets.token_hex(32)
    fichier.write_text(cle, encoding="utf-8")
    return cle
