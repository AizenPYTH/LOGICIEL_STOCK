"""Adresse du PC sur le réseau local, à taper sur le téléphone Zebra."""

import socket


def adresses_locales() -> list[str]:
    adresses = []
    # Astuce classique : « connecter » une socket UDP ne fait rien sortir sur le
    # réseau mais révèle l'adresse de la carte réseau utilisée par défaut.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            adresses.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in adresses:
                adresses.append(ip)
    except OSError:
        pass
    adresses = [ip for ip in adresses if not ip.startswith("127.") and not ip.startswith("169.254.")]
    return adresses or ["127.0.0.1"]


def port_occupe(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0
