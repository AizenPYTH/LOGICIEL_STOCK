"""Accès à la base SQLite."""

import sqlite3
from pathlib import Path

from .config import dossier_ressources

CATEGORIES_PAR_DEFAUT = [
    ("ECR", "Écran"),
    ("CM", "Carte mère"),
    ("BAT", "Batterie"),
    ("CLA", "Clavier / Topcase"),
    ("TRK", "Trackpad"),
    ("SSD", "Stockage (SSD / disque)"),
    ("RAM", "Mémoire RAM"),
    ("HP", "Haut-parleurs"),
    ("CAM", "Caméra"),
    ("VEN", "Ventilateur"),
    ("ALI", "Alimentation / Chargeur"),
    ("COQ", "Coque / Châssis"),
    ("NAP", "Nappes / Câbles"),
    ("AUT", "Autre"),
]

PARAMETRES_PAR_DEFAUT = {
    # navigateur : impression par la fenêtre d'impression (toutes marques)
    # zebra_reseau : envoi ZPL direct à une imprimante Zebra en réseau (port 9100)
    # zebra_windows : envoi ZPL direct à une imprimante Zebra installée sous Windows (USB)
    "imprimante_mode": "navigateur",
    "imprimante_ip": "",
    "imprimante_port": "9100",
    "imprimante_windows": "",
    "etiquette_largeur_mm": "50",
    "etiquette_hauteur_mm": "25",
    "etiquette_dpi": "203",
    "etiquette_code": "qr",          # qr | code128 | qr_code128
    "etiquette_decalage_x": "0",     # réglage fin en points (ZPL ^LH)
    "etiquette_decalage_y": "0",
}


def connecter(chemin_db: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(chemin_db, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 15000")
    return conn


def initialiser(chemin_db: Path) -> None:
    """Crée les tables si besoin et ajoute les valeurs par défaut."""
    conn = connecter(chemin_db)
    try:
        schema = (dossier_ressources() / "schema.sql").read_text(encoding="utf-8")
        conn.executescript(schema)
        if conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 0:
            conn.executemany(
                "INSERT INTO categories (code, nom, ordre) VALUES (?, ?, ?)",
                [(code, nom, i) for i, (code, nom) in enumerate(CATEGORIES_PAR_DEFAUT)],
            )
        conn.executemany(
            "INSERT OR IGNORE INTO parametres (cle, valeur) VALUES (?, ?)",
            list(PARAMETRES_PAR_DEFAUT.items()),
        )
        conn.commit()
    finally:
        conn.close()
