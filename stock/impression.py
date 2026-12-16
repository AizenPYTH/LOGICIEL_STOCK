"""Envoi des étiquettes à l'imprimante.

Modes (réglés dans Paramètres) :
  * navigateur    : le logiciel ouvre une page d'étiquettes et la fenêtre
                    d'impression Windows (toutes marques d'imprimantes).
  * zebra_reseau  : envoi direct du ZPL à l'adresse IP de l'imprimante (port 9100).
  * zebra_windows : envoi direct du ZPL à une imprimante installée sous
                    Windows (Zebra en USB), sans passer par le pilote graphique.
"""

from __future__ import annotations

import socket
import sys


class ErreurImpression(Exception):
    pass


def envoyer_reseau(ip: str, port: int, donnees: bytes, delai: float = 6.0) -> None:
    if not ip:
        raise ErreurImpression("Adresse IP de l'imprimante non renseignée (Paramètres).")
    try:
        with socket.create_connection((ip, int(port or 9100)), timeout=delai) as s:
            s.sendall(donnees)
    except OSError as exc:
        raise ErreurImpression(f"Imprimante injoignable à {ip}:{port} ({exc}). Vérifiez qu'elle est allumée et sur le même réseau.") from exc


def imprimantes_windows() -> list[str]:
    if sys.platform != "win32":
        return []
    try:
        import win32print  # type: ignore
    except ImportError:
        return []
    drapeaux = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
    return sorted(p[2] for p in win32print.EnumPrinters(drapeaux))


def envoyer_windows(nom: str, donnees: bytes) -> None:
    if sys.platform != "win32":
        raise ErreurImpression("L'impression directe vers une imprimante Windows ne fonctionne que sous Windows.")
    if not nom:
        raise ErreurImpression("Choisissez l'imprimante Windows dans Paramètres.")
    try:
        import win32print  # type: ignore
    except ImportError as exc:
        raise ErreurImpression("Module d'impression Windows absent.") from exc
    try:
        h = win32print.OpenPrinter(nom)
        try:
            win32print.StartDocPrinter(h, 1, ("Etiquettes stock", None, "RAW"))
            try:
                win32print.StartPagePrinter(h)
                win32print.WritePrinter(h, donnees)
                win32print.EndPagePrinter(h)
            finally:
                win32print.EndDocPrinter(h)
        finally:
            win32print.ClosePrinter(h)
    except Exception as exc:  # pywintypes.error
        raise ErreurImpression(f"Échec de l'envoi à « {nom} » : {exc}") from exc


def envoyer_zpl(params: dict, texte_zpl: str) -> None:
    donnees = texte_zpl.encode("utf-8")
    mode = params.get("imprimante_mode")
    if mode == "zebra_reseau":
        envoyer_reseau(params.get("imprimante_ip", "").strip(), int(params.get("imprimante_port") or 9100), donnees)
    elif mode == "zebra_windows":
        envoyer_windows(params.get("imprimante_windows", ""), donnees)
    else:
        raise ErreurImpression("Le mode d'impression actuel passe par le navigateur.")
