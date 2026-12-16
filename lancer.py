"""Point d'entrée du logiciel (c'est ce fichier qui devient LogicielStock.exe).

Double-clic : Stock Mac s'ouvre dans sa propre fenêtre, comme une application
Windows. Le serveur tourne derrière pour le téléphone Zebra et la synchronisation
eBay. Fermer la fenêtre arrête le logiciel.

Options (pour le dépannage) :
  --navigateur   ouvre le logiciel dans le navigateur au lieu de la fenêtre
  --serveur      serveur seul, sans fenêtre (le téléphone Zebra fonctionne)
  --port N       autre port réseau que 8765
"""

import argparse
import json
import logging
import os
import sys
import threading
import traceback
import webbrowser
from pathlib import Path

from stock import __version__, bureau, create_app
from stock.config import PORT_PAR_DEFAUT, dossier_donnees
from stock.reseau import adresses_locales, port_occupe


def afficher_adresses(port: int, dossier) -> None:
    print("=" * 64)
    print(f"  STOCK MAC — version {__version__}")
    print("=" * 64)
    print(f"  Sur ce PC          : http://localhost:{port}")
    for ip in adresses_locales():
        print(f"  Téléphone Zebra    : http://{ip}:{port}/scan")
    print(f"  Données            : {dossier}")
    print("=" * 64)


def dans_le_navigateur(adresse: str, raison: str | None = None) -> None:
    webbrowser.open(adresse)
    texte = "Stock Mac est ouvert dans votre navigateur.\n\n"
    if raison:
        texte = (f"La fenêtre du logiciel n'a pas pu s'ouvrir : {raison}\n\n"
                 "Stock Mac s'ouvre donc dans votre navigateur. Pour avoir la fenêtre, installez "
                 "« Microsoft Edge WebView2 Runtime » (gratuit, site de Microsoft).\n\n")
    if sys.platform == "win32":
        bureau.message(texte + "Laissez ce message ouvert : cliquer sur OK ferme le logiciel "
                               "(le téléphone Zebra ne pourra plus se connecter).")
    else:
        print(texte + "Ctrl+C pour fermer le logiciel.")
        threading.Event().wait()


def main() -> int:
    parser = argparse.ArgumentParser(description="Stock Mac — gestion des Mac et pièces détachées")
    parser.add_argument("--port", type=int, default=PORT_PAR_DEFAUT, help=f"port réseau (défaut {PORT_PAR_DEFAUT})")
    parser.add_argument("--navigateur", action="store_true", help="ouvrir dans le navigateur au lieu de la fenêtre")
    parser.add_argument("--serveur", "--sans-navigateur", dest="serveur", action="store_true",
                        help="serveur seul, sans fenêtre (téléphone Zebra et synchronisation eBay)")
    parser.add_argument("--verifier-fenetre", metavar="FICHIER", help=argparse.SUPPRESS)
    parser.add_argument("--verifier-impression", metavar="FICHIER", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.verifier_impression:  # contrôle de fabrication : impression Windows réelle, sans fenêtre
        from stock import impression
        return impression.verifier_exe(args.verifier_impression)

    dossier = dossier_donnees()
    bureau.preparer_journal(dossier)
    adresse = f"http://127.0.0.1:{args.port}"

    if port_occupe(args.port):
        if not bureau.deja_ouvert(adresse):
            bureau.message(f"Le port {args.port} est déjà utilisé par un autre programme.\n\n"
                           f"Fermez ce programme, ou lancez Stock Mac avec « --port 8766 ».", erreur=True)
            return 1
        if args.serveur:
            return 0
        if not args.navigateur and bureau.mettre_au_premier_plan():
            return 0  # déjà ouvert : on ramène sa fenêtre devant
        # Serveur déjà lancé sans fenêtre (--serveur) : on ouvre seulement l'affichage.
        try:
            if args.navigateur:
                raise bureau.FenetreImpossible("")
            bureau.ouvrir_fenetre(adresse, dossier, args.verifier_fenetre)
        except bureau.FenetreImpossible:
            webbrowser.open(adresse)
        return 0

    app = create_app(port=args.port)
    afficher_adresses(args.port, app.config["DOSSIER_DONNEES"])
    bureau.demarrer_serveur(app, args.port)
    bureau.demarrer_services(app.config["CHEMIN_DB"])

    if args.serveur:
        print("Serveur seul : fermez ce programme pour arrêter le logiciel.")
        threading.Event().wait()
        return 0
    if args.navigateur:
        dans_le_navigateur(adresse)
        return 0
    try:
        bureau.ouvrir_fenetre(adresse, app.config["DOSSIER_DONNEES"], args.verifier_fenetre)
    except bureau.FenetreImpossible as exc:
        if args.verifier_fenetre:
            Path(args.verifier_fenetre).write_text(json.dumps({"ok": False, "erreur": str(exc)}), encoding="utf-8")
            return 1
        dans_le_navigateur(adresse, str(exc))
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception as exc:  # noqa: BLE001 - sans console, l'erreur doit se voir
        traceback.print_exc()
        bureau.message(f"Stock Mac n'a pas pu démarrer :\n\n{exc}\n\nDétails dans donnees\\journal.txt.", erreur=True)
        code = 1
    # Fenêtre fermée = logiciel arrêté, même si une fenêtre eBay attendait encore
    # (sinon le serveur pourrait continuer à tourner sans fenêtre).
    logging.shutdown()
    os._exit(code)
