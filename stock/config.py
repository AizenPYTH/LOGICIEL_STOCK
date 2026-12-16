"""Emplacements des fichiers : ressources embarquées et dossier des données."""

import os
import sys
from pathlib import Path

NOM_APPLI = "Logiciel Stock Mac"
PORT_PAR_DEFAUT = 8765


def dossier_ressources() -> Path:
    """Dossier du paquet `stock` (templates, static, schema.sql), y compris dans l'exe."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "stock"
    return Path(__file__).resolve().parent


def _dossier_programme() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _inscriptible(dossier: Path) -> bool:
    try:
        dossier.mkdir(parents=True, exist_ok=True)
        essai = dossier / ".essai_ecriture"
        essai.write_text("ok", encoding="utf-8")
        essai.unlink()
        return True
    except OSError:
        return False


def dossier_donnees() -> Path:
    """Dossier où sont la base et les documents.

    Ordre : variable STOCK_DONNEES, sinon dossier « donnees » à côté du
    programme (pratique pour sauvegarder : on copie le dossier), sinon
    %LOCALAPPDATA%\\LogicielStock si le programme est dans un dossier protégé.
    """
    force = os.environ.get("STOCK_DONNEES")
    if force:
        dossier = Path(force)
        dossier.mkdir(parents=True, exist_ok=True)
        return dossier

    a_cote = _dossier_programme() / "donnees"
    if _inscriptible(a_cote):
        return a_cote

    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    dossier = Path(base) / "LogicielStock"
    dossier.mkdir(parents=True, exist_ok=True)
    return dossier
