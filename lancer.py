"""Point d'entrée du logiciel (c'est ce fichier qui devient LogicielStock.exe).

Démarre le serveur sur le PC, ouvre le navigateur, et affiche l'adresse à
saisir sur le téléphone Zebra. Fermer cette fenêtre arrête le logiciel.
"""

import argparse
import sys
import threading
import time
import webbrowser

from stock import __version__, create_app
from stock.config import PORT_PAR_DEFAUT, dossier_donnees
from stock.reseau import adresses_locales, port_occupe


def main() -> int:
    parser = argparse.ArgumentParser(description="Logiciel de gestion des Mac et pièces détachées")
    parser.add_argument("--port", type=int, default=PORT_PAR_DEFAUT, help=f"port réseau (défaut {PORT_PAR_DEFAUT})")
    parser.add_argument("--sans-navigateur", action="store_true", help="ne pas ouvrir le navigateur au démarrage")
    args = parser.parse_args()

    adresse_pc = f"http://localhost:{args.port}"
    if port_occupe(args.port):
        print("Le logiciel est déjà ouvert : ouverture du navigateur.")
        webbrowser.open(adresse_pc)
        time.sleep(2)
        return 0

    app = create_app(port=args.port)
    print("=" * 64)
    print(f"  LOGICIEL STOCK MAC — version {__version__}")
    print("=" * 64)
    print(f"  Sur ce PC          : {adresse_pc}")
    for ip in adresses_locales():
        print(f"  Téléphone Zebra    : http://{ip}:{args.port}/scan")
    print(f"  Données            : {dossier_donnees()}")
    print("-" * 64)
    print("  Laissez cette fenêtre ouverte. La fermer arrête le logiciel.")
    print("=" * 64)

    if not args.sans_navigateur:
        threading.Timer(1.2, lambda: webbrowser.open(adresse_pc)).start()

    from waitress import serve
    serve(app, host="0.0.0.0", port=args.port, threads=8, ident="LogicielStock")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # garder la fenêtre ouverte pour lire l'erreur
        print(f"\nErreur au démarrage : {exc}")
        input("Appuyez sur Entrée pour fermer…")
        sys.exit(1)
