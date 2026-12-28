"""Logiciel de gestion des Mac et pièces détachées."""

from __future__ import annotations

from pathlib import Path

from flask import Flask

from . import db
from .config import PORT_PAR_DEFAUT, dossier_donnees, dossier_ressources

__version__ = "1.1.0"


MESSAGE_EBAY_DEMO = ("Mode démonstration : eBay est désactivé, rien n'est envoyé ni publié. "
                     "Fermez la démonstration et ouvrez Stock Mac normalement pour utiliser votre compte eBay.")


def create_app(dossier: Path | None = None, port: int = PORT_PAR_DEFAUT, demo: bool = False) -> Flask:
    """demo=True : base de démonstration, dans un dossier à part (jamais le dossier réel)."""
    ressources = dossier_ressources()
    app = Flask(
        __name__,
        template_folder=str(ressources / "templates"),
        static_folder=str(ressources / "static"),
    )
    from . import demo as mode_demo
    if demo:
        reel = Path(dossier) if dossier else dossier_donnees()
        donnees = mode_demo.dossier_demo(reel)
        mode_demo.verifier_dossier(donnees / "stock.db")  # avant toute écriture : jamais une base réelle
    else:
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
    conn = db.connecter(app.config["CHEMIN_DB"])
    try:
        if demo and not mode_demo.est_demo(conn):
            # Refuse une base réelle. Format des étiquettes repris (en lecture seule) de la vraie base.
            reglages = mode_demo.reglages_impression(reel / "stock.db") if reel != donnees else None
            mode_demo.preparer(conn, donnees, reglages)
        app.config["DEMO"] = mode_demo.est_demo(conn)
    finally:
        conn.close()
    if app.config["DEMO"]:
        from .ebay import client
        client.bloquer(MESSAGE_EBAY_DEMO)
        # Cookie de session à part : démonstration et logiciel réel peuvent être ouverts en même temps.
        app.config["SESSION_COOKIE_NAME"] = "session_demo"

    from .web import bp
    app.register_blueprint(bp)
    if not app.config["DEMO"]:
        from . import poste
        reglage = poste.lire(donnees)
        if reglage["principal"]:   # poste connecté : les pages viennent du PC principal
            poste.installer(app, reglage["principal"], reglage["nom"] or __import__("socket").gethostname()[:30])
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
