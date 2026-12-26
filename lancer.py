"""Point d'entrée du logiciel (c'est ce fichier qui devient LogicielStock.exe).

Double-clic : Stock Mac s'ouvre dans sa propre fenêtre, comme une application
Windows. Le serveur tourne derrière pour le téléphone Zebra et la synchronisation
eBay. Fermer la fenêtre arrête le logiciel.

Options (pour le dépannage) :
  --navigateur   ouvre le logiciel dans le navigateur au lieu de la fenêtre
  --serveur      serveur seul, sans fenêtre (le téléphone Zebra fonctionne)
  --port N       autre port réseau que 8765
  --demo         mode démonstration : données fictives dans un dossier à part
                 (« donnees-DEMO »), port 8775, eBay désactivé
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

from stock import __version__, bureau, create_app, demo, maj
from stock.config import PORT_PAR_DEFAUT, dossier_donnees
from stock.reseau import adresses_locales, port_occupe


def afficher_adresses(port: int, dossier, en_demo: bool = False) -> None:
    print("=" * 64)
    print(f"  STOCK MAC — version {__version__}" + ("  —  MODE DÉMONSTRATION (données fictives)" if en_demo else ""))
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
    parser.add_argument("--port", type=int, default=None,
                        help=f"port réseau (défaut {PORT_PAR_DEFAUT}, {demo.PORT_DEMO} en démonstration)")
    parser.add_argument("--demo", action="store_true",
                        help="mode démonstration : données fictives dans un dossier à part, eBay désactivé")
    parser.add_argument("--navigateur", action="store_true", help="ouvrir dans le navigateur au lieu de la fenêtre")
    parser.add_argument("--serveur", "--sans-navigateur", dest="serveur", action="store_true",
                        help="serveur seul, sans fenêtre (téléphone Zebra et synchronisation eBay)")
    parser.add_argument("--verifier-fenetre", metavar="FICHIER", help=argparse.SUPPRESS)
    parser.add_argument("--verifier-impression", metavar="FICHIER", help=argparse.SUPPRESS)
    parser.add_argument("--verifier-facture", nargs=2, metavar=("PDF", "RAPPORT"), help=argparse.SUPPRESS)
    parser.add_argument("--verifier-qr", nargs=2, metavar=("PHOTO", "RAPPORT"), help=argparse.SUPPRESS)
    parser.add_argument("--verifier-chiffrement", metavar="RAPPORT", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.verifier_chiffrement:  # contrôle de fabrication : fichier de connexion eBay chiffré, depuis l'exe
        from stock.ebay import partage
        return partage.verifier_exe(args.verifier_chiffrement)
    if args.verifier_qr:  # contrôle de fabrication : lecture d'un QR sur une photo depuis l'exe
        from stock import lecture_codes
        return lecture_codes.verifier_exe(*args.verifier_qr)
    if args.verifier_facture:  # contrôle de fabrication : lecture d'une facture PDF depuis l'exe
        from stock import factures
        return factures.verifier_exe(*args.verifier_facture)

    if args.verifier_impression:  # contrôle de fabrication : impression Windows réelle, sans fenêtre
        from stock import impression
        return impression.verifier_exe(args.verifier_impression)

    port = args.port or (demo.PORT_DEMO if args.demo else PORT_PAR_DEFAUT)
    dossier = demo.dossier_demo(dossier_donnees()) if args.demo else dossier_donnees()
    if args.demo:
        dossier.mkdir(parents=True, exist_ok=True)
    titre = bureau.TITRE + (" — DÉMONSTRATION" if args.demo else "")
    bureau.preparer_journal(dossier)
    adresse = f"http://127.0.0.1:{port}"

    if port_occupe(port):
        if not bureau.deja_ouvert(adresse):
            bureau.message(f"Le port {port} est déjà utilisé par un autre programme.\n\n"
                           f"Fermez ce programme, ou lancez Stock Mac avec « --port {port + 1} ».", erreur=True)
            return 1
        if args.serveur:
            return 0
        if not args.navigateur and bureau.mettre_au_premier_plan(titre):
            return 0  # déjà ouvert : on ramène sa fenêtre devant
        # Serveur déjà lancé sans fenêtre (--serveur) : on ouvre seulement l'affichage.
        try:
            if args.navigateur:
                raise bureau.FenetreImpossible("")
            bureau.ouvrir_fenetre(adresse, dossier, args.verifier_fenetre, titre)
        except bureau.FenetreImpossible:
            webbrowser.open(adresse)
        return 0

    app = create_app(port=port, demo=args.demo)
    en_demo = app.config["DEMO"]  # aussi vrai si le dossier choisi est celui de la démonstration
    if en_demo:
        titre = bureau.TITRE + " — DÉMONSTRATION"
    afficher_adresses(port, app.config["DOSSIER_DONNEES"], en_demo)
    maj.lire_resultat(app.config["DOSSIER_DONNEES"])  # message après une mise à jour (réussie ou annulée)
    bureau.demarrer_serveur(app, port)
    maj.signaler_demarrage(adresse, app.config["DOSSIER_DONNEES"])  # nouvelle version lancée par la mise à jour : « je démarre bien »
    bureau.demarrer_services(app.config["CHEMIN_DB"], demo=en_demo)
    maj.demarrer_verifications()  # nouvelle version disponible ? (au démarrage puis toutes les 6 h)

    if args.serveur:
        print("Serveur seul : fermez ce programme pour arrêter le logiciel.")
        threading.Event().wait()
        return 0
    if args.navigateur:
        dans_le_navigateur(adresse)
        return 0
    try:
        bureau.ouvrir_fenetre(adresse, app.config["DOSSIER_DONNEES"], args.verifier_fenetre, titre)
        if not en_demo and not args.verifier_fenetre:
            try:  # fenêtre fermée : sauvegarde du travail du jour (si quelque chose a changé)
                from stock import sauvegardes
                sauvegardes.a_la_fermeture(app.config["CHEMIN_DB"], app.config["DOSSIER_DONNEES"])
            except Exception:  # noqa: BLE001
                logging.getLogger("stock").exception("Sauvegarde à la fermeture")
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
