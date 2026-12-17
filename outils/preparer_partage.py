"""Fabrique « StockMac-partage.zip » : le logiciel à donner à quelqu'un d'autre.

    python outils/preparer_partage.py dist/LogicielStock.exe dist/StockMac-partage.zip

Le zip contient le même exe, un dossier « donnees » NEUF (base vide, seulement la base
Apple de référence) déjà réglé pour un poste sans compte eBay, sans imprimante d'étiquettes
et sans téléphone Zebra, et un mode d'emploi. Aucune donnée, aucun réglage ni aucune clé
eBay du poste qui le fabrique n'y entre : la base est créée de zéro dans un dossier temporaire.
"""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

DOSSIER = "Stock Mac"
REGLAGES = {
    "poste_ebay": "0",            # menus et boutons eBay masqués
    "poste_zebra": "0",           # état du téléphone Zebra masqué
    "imprimante_mode": "navigateur",  # « Imprimer » ouvre la fenêtre d'impression de Windows (ou PDF)
    "impression_auto": "0",       # rien ne part tout seul à l'imprimante
    "impression_feuille": "a4",   # étiquettes sur une feuille A4 à découper (imprimante ordinaire)
}

LISEZMOI = """STOCK MAC — mode d'emploi
=========================

1. Décompressez ce zip dans un dossier à vous (par exemple Documents\\Stock Mac).
   Ne le lancez pas depuis l'intérieur du zip.
2. Double-cliquez sur LogicielStock.exe.
   - Windows peut afficher « Windows a protégé votre ordinateur » : cliquez
     « Informations complémentaires » puis « Exécuter quand même ».
   - Windows peut demander l'accès au réseau : vous pouvez refuser, le logiciel
     fonctionne quand même sur cet ordinateur.
3. Le logiciel s'ouvre dans sa fenêtre. Vos données sont dans le dossier « donnees »,
   à côté de l'exe : pour sauvegarder, copiez ce dossier.

Ce poste est réglé sans compte eBay, sans imprimante d'étiquettes et sans téléphone Zebra.
Tout le reste fonctionne : palettes, factures fournisseur, MacBook, diagnostic, démontage,
pièces, photos, rangement, ventes notées à la main, rentabilité, sauvegardes.
- Une pièce vendue : ouvrez sa fiche (ou scannez-la) puis « Vendue ».
- « Imprimer » ouvre la fenêtre d'impression de Windows avec les étiquettes sur une feuille A4
  à découper (n'importe quelle imprimante, ou « Microsoft Print to PDF »).
- Pas de Zebra ? Le téléphone sert de scanner avec son appareil photo :
  Paramètres > Téléphone, scannez le QR code avec le téléphone (même Wi-Fi que le PC).
- Pour changer ces choix : Paramètres > « Ce poste ».

Mises à jour : quand une nouvelle version sort, un bandeau « Nouvelle version disponible »
apparaît. Un clic l'installe ; vos données sont gardées (sauvegarde faite avant).
"""


def preparer(exe: Path, sortie: Path) -> Path:
    from stock import create_app

    with tempfile.TemporaryDirectory() as tmp:
        donnees = Path(tmp) / "donnees"
        app = create_app(donnees)
        base = app.config["CHEMIN_DB"]
        conn = sqlite3.connect(base)
        conn.executemany("INSERT INTO parametres (cle, valeur) VALUES (?, ?)"
                         " ON CONFLICT(cle) DO UPDATE SET valeur = excluded.valeur", list(REGLAGES.items()))
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.close()
        # Base vide : aucun Mac, aucune palette, aucune pièce, aucun compte eBay.
        verif = sqlite3.connect(base)
        for table in ("lots", "macs", "pieces"):
            if verif.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]:
                raise SystemExit(f"La base du partage n'est pas vide ({table}).")
        if verif.execute("SELECT COUNT(*) FROM parametres WHERE cle LIKE 'ebay_jeton%' AND valeur != ''").fetchone()[0]:
            raise SystemExit("La base du partage contient un jeton eBay.")
        verif.close()

        sortie.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(sortie, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(exe, f"{DOSSIER}/LogicielStock.exe")
            z.write(base, f"{DOSSIER}/donnees/stock.db")
            z.writestr(f"{DOSSIER}/LISEZMOI.txt", LISEZMOI.replace("\n", "\r\n").encode("utf-8-sig"))
    return sortie


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    print("Créé :", preparer(Path(sys.argv[1]), Path(sys.argv[2])))
