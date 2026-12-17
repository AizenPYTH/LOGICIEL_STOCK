"""Accès à la base SQLite."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

from . import migrations
from .config import dossier_ressources

PARAMETRES_PAR_DEFAUT = {
    # dymo : DYMO LabelWriter (450 Twin Turbo…) par son pilote Windows, sans fenêtre
    # navigateur : impression par la fenêtre d'impression (toutes marques)
    # zebra_reseau : envoi ZPL direct à une imprimante Zebra en réseau (port 9100)
    # zebra_windows : envoi ZPL direct à une imprimante Zebra installée sous Windows (USB)
    "imprimante_mode": "dymo",
    "imprimante_ip": "",
    "imprimante_port": "9100",
    "imprimante_windows": "",
    "etiquette_largeur_mm": "50",
    "etiquette_hauteur_mm": "25",
    "etiquette_dpi": "203",
    "etiquette_code": "qr",          # qr | code128 | qr_code128
    "etiquette_decalage_x": "0",     # réglage fin en points (ZPL ^LH)
    "etiquette_decalage_y": "0",
    # Pièces démontées d'un MacBook Apple : « Original Apple » par défaut (preuve écrite automatiquement)
    "pieces_original_par_defaut": "1",
}


def connecter(chemin_db: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(chemin_db, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 15000")
    return conn


@contextmanager
def point_de_reprise(conn: sqlite3.Connection, nom: str = "etape"):
    """Partie annulable d'une transaction : en cas d'erreur, seule cette partie est défaite, le reste attend
    la validation (commit) ou l'annulation (rollback) de l'ensemble.

    La transaction est ouverte si besoin : un SAVEPOINT pris hors transaction l'ouvrirait lui-même,
    et sa libération validerait aussitôt sur le disque ce qui devait rester annulable.
    """
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")  # verrou d'écriture pris d'emblée : attend son tour au lieu d'échouer
    conn.execute(f"SAVEPOINT {nom}")
    try:
        yield
    except BaseException:
        conn.execute(f"ROLLBACK TO {nom}")
        conn.execute(f"RELEASE {nom}")
        raise
    conn.execute(f"RELEASE {nom}")


@contextmanager
def simulation(conn: sqlite3.Connection):
    """Tout ce qui est écrit dans le bloc est annulé à la sortie (aperçu exact avant de valider) ;
    ce qui était en cours avant le bloc n'est pas touché."""
    ouverte = conn.in_transaction
    if not ouverte:
        conn.execute("BEGIN IMMEDIATE")
    conn.execute("SAVEPOINT simulation")
    try:
        yield
    finally:
        conn.execute("ROLLBACK TO simulation")
        conn.execute("RELEASE simulation")
        if not ouverte:
            conn.rollback()  # libère aussi le verrou d'écriture


def initialiser(chemin_db: Path) -> None:
    """Crée les tables si besoin et ajoute les valeurs par défaut."""
    conn = connecter(chemin_db)
    try:
        mettre_a_niveau(conn, chemin_db)
    finally:
        conn.close()


def mettre_a_niveau(conn: sqlite3.Connection, chemin_db: Path) -> None:
    """Schéma, réglages par défaut et migrations (au démarrage, et après une restauration)."""
    copie_avant_migration(conn, chemin_db)
    schema = (dossier_ressources() / "schema.sql").read_text(encoding="utf-8")
    conn.executescript(schema)
    conn.executemany(
        "INSERT OR IGNORE INTO parametres (cle, valeur) VALUES (?, ?)",
        list(PARAMETRES_PAR_DEFAUT.items()),
    )
    conn.commit()
    # Nomenclature des pièces, base Apple, nouvelles tables : sans perte des données existantes
    migrations.appliquer(conn)


def copie_avant_migration(conn: sqlite3.Connection, chemin_db: Path) -> Path | None:
    """Base d'une ancienne version : sauvegarde complète (base + documents) avant toute modification,
    rangée avec les autres sauvegardes (Paramètres → Sauvegardes) et restaurable."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    existante = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'pieces'").fetchone()
    if not existante or version >= migrations.VERSION:
        return None
    from . import sauvegardes
    info = sauvegardes.creer(conn, Path(chemin_db).parent, "avant-maj",
                             note=f"avant la mise à jour de la base (version {version} → {migrations.VERSION})")
    return info["chemin"]
