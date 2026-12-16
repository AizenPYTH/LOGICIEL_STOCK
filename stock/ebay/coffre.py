"""Coffre des secrets eBay (Client Secret, jetons).

Sous Windows, les secrets sont chiffrés avec DPAPI : seul le compte Windows qui
les a enregistrés peut les relire (comme le « safeStorage » d'EBAY MANAGER).
Ailleurs (poste de développement, tests), on se contente d'un encodage base64 :
ce n'est pas un chiffrement, juste pour ne pas afficher le secret en clair.
"""

from __future__ import annotations

import base64

_ENTROPIE = b"LogicielStock-eBay"


def chiffrer(texte: str | None) -> str:
    if not texte:
        return ""
    donnees = texte.encode("utf-8")
    try:
        import win32crypt  # type: ignore[import-not-found]

        blob = win32crypt.CryptProtectData(donnees, "LogicielStock", _ENTROPIE, None, None, 0)
        return "dpapi:" + base64.b64encode(blob).decode("ascii")
    except Exception:  # noqa: BLE001 - pas Windows ou DPAPI indisponible
        return "b64:" + base64.b64encode(donnees).decode("ascii")


def dechiffrer(valeur: str | None) -> str:
    if not valeur:
        return ""
    try:
        if valeur.startswith("dpapi:"):
            import win32crypt  # type: ignore[import-not-found]

            _desc, donnees = win32crypt.CryptUnprotectData(
                base64.b64decode(valeur[6:]), _ENTROPIE, None, None, 0
            )
            return donnees.decode("utf-8")
        if valeur.startswith("b64:"):
            return base64.b64decode(valeur[4:]).decode("utf-8")
    except Exception:  # noqa: BLE001 - secret illisible (autre compte Windows, fichier copié...)
        return ""
    return valeur
