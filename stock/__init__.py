"""Logiciel de gestion des Mac et pièces détachées."""

from __future__ import annotations

from pathlib import Path

from flask import Flask

from . import db
from .config import PORT_PAR_DEFAUT, dossier_donnees, dossier_ressources

__version__ = "1.0.0"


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
    _journal_des_erreurs(donnees)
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


def _journal_des_erreurs(donnees: Path) -> None:
    """Avertissements et erreurs -> donnees/erreurs.log (lisible dans Paramètres → Sauvegardes et fiabilité)."""
    import logging
    from logging.handlers import RotatingFileHandler

    fichier = str((donnees / "erreurs.log").resolve())
    racine = logging.getLogger()
    for h in list(racine.handlers):
        if getattr(h, "_stock_erreurs", False):
            if h.baseFilename == fichier:
                return
            racine.removeHandler(h)
            h.close()
    try:
        h = RotatingFileHandler(fichier, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8", delay=True)
    except OSError:
        return
    h._stock_erreurs = True
    h.setLevel(logging.WARNING)
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s : %(message)s", "%Y-%m-%d %H:%M:%S"))
    racine.addHandler(h)
    if racine.level > logging.INFO or racine.level == logging.NOTSET:
        racine.setLevel(logging.INFO)
