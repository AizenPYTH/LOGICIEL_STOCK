"""Téléphone Zebra : suivi de la connexion et accès réservé au réseau local.

Même principe qu'EBAY MANAGER (src/main/zebra/webServer.ts) : la page web du
téléphone envoie un signal toutes les 5 secondes ; le PC affiche « Zebra
connecté » tant qu'il le reçoit. Le serveur refuse toute adresse qui n'est pas
du réseau local.
"""

from __future__ import annotations

import ipaddress
import threading
import time

_contacts: dict[str, dict] = {}
_verrou = threading.Lock()

DELAI_CONNECTE = 15        # secondes sans signal avant d'afficher « déconnecté »
_CGNAT = ipaddress.ip_network("100.64.0.0/10")  # VPN de type Tailscale


def adresse_locale(adresse: str | None) -> bool:
    """Vrai pour le PC lui-même et les adresses privées (Wi-Fi, Ethernet, VPN local)."""
    if not adresse:
        return False
    try:
        ip = ipaddress.ip_address(adresse.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback or ip.is_private or ip.is_link_local or (ip.version == 4 and ip in _CGNAT)


def est_ce_pc(adresse: str | None) -> bool:
    try:
        return ipaddress.ip_address((adresse or "").split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def noter_contact(adresse: str | None, agent: str = "") -> None:
    if not adresse or est_ce_pc(adresse):
        return
    with _verrou:
        _contacts[adresse] = {"vu": time.time(), "agent": (agent or "")[:200]}


def dernier_contact() -> tuple[str, dict] | None:
    with _verrou:
        if not _contacts:
            return None
        return max(_contacts.items(), key=lambda kv: kv[1]["vu"])


def etat() -> dict:
    dernier = dernier_contact()
    if not dernier:
        return {"classe": "", "texte": "aucun contact", "connecte": False, "adresse": None, "il_y_a": None}
    adresse, info = dernier
    ecart = int(time.time() - info["vu"])
    if ecart <= DELAI_CONNECTE:
        return {"classe": "ok", "texte": "connecté", "connecte": True, "adresse": adresse, "il_y_a": ecart}
    if ecart < 60:
        texte = f"vu il y a {ecart} s"
    elif ecart < 3600:
        texte = f"vu il y a {ecart // 60} min"
    else:
        texte = f"vu il y a {ecart // 3600} h"
    return {"classe": "attente" if ecart < 3600 else "", "texte": texte, "connecte": False,
            "adresse": adresse, "il_y_a": ecart}


def oublier() -> None:
    with _verrou:
        _contacts.clear()
