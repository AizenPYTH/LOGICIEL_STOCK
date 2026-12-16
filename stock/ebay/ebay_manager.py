"""Reprise des réglages eBay d'EBAY MANAGER, installé sur le même PC.

EBAY MANAGER (Electron) range ses réglages dans %APPDATA%\\ebay-manager :
- settings.json       : environnement, politiques et emplacement préférés (en clair) ;
- secrets.enc.json    : Client ID, Client Secret, RuName, jetons — chacun chiffré par
                        « safeStorage » d'Electron : "v10" + nonce (12 o) + AES-256-GCM ;
- Local State         : la clé AES, elle-même protégée par DPAPI (session Windows).

Le logiciel relit ces fichiers sans jamais les modifier. Ça ne fonctionne que sur la
session Windows où EBAY MANAGER a été configuré (c'est le principe de DPAPI).
"""

from __future__ import annotations

import base64
import json
import os
import re
from datetime import datetime
from pathlib import Path

from .client import ErreurEbay

NOMS_DOSSIER = ("ebay-manager", "EBAY MANAGER")

CLES = {
    "client_id": "ebay.clientId",
    "client_secret": "ebay.clientSecret",
    "runame": "ebay.ruName",
    "jeton_refresh": "ebay.refreshToken",
    "scopes": "ebay.grantedScopes",
}


def _dpapi_windows(blob: bytes) -> bytes:
    import win32crypt  # type: ignore[import-not-found]

    return win32crypt.CryptUnprotectData(blob, None, None, None, 0)[1]


# Remplacée dans les tests (DPAPI n'existe que sous Windows).
dpapi = _dpapi_windows


def dossier() -> Path | None:
    """Dossier des données d'EBAY MANAGER, s'il existe sur ce PC."""
    force = os.environ.get("EBAY_MANAGER_DOSSIER")
    candidats = [Path(force)] if force else [
        Path(os.environ.get("APPDATA", "")) / nom for nom in NOMS_DOSSIER if os.environ.get("APPDATA")
    ]
    for d in candidats:
        if (d / "secrets.enc.json").is_file():
            return d
    return None


def disponible() -> bool:
    return dossier() is not None


def _cle_aes(d: Path) -> bytes | None:
    try:
        etat = json.loads((d / "Local State").read_text(encoding="utf-8"))
        brute = base64.b64decode(etat["os_crypt"]["encrypted_key"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if brute.startswith(b"DPAPI"):
        brute = brute[5:]
    return dpapi(brute)


def _dechiffrer(valeur_b64: str, cle: bytes | None) -> str:
    blob = base64.b64decode(valeur_b64)
    if blob[:3] in (b"v10", b"v11"):
        if not cle:
            raise ValueError("clé AES absente")
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        return AESGCM(cle).decrypt(blob[3:15], blob[15:], None).decode("utf-8")
    return dpapi(blob).decode("utf-8")  # ancien format : DPAPI seul


def lire() -> dict:
    """Réglages eBay d'EBAY MANAGER. Lève ErreurEbay avec une explication si impossible."""
    d = dossier()
    if not d:
        raise ErreurEbay("EBAY MANAGER n'a pas été trouvé sur ce PC (dossier %APPDATA%\\ebay-manager).")
    try:
        chiffres = json.loads((d / "secrets.enc.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ErreurEbay(f"Réglages d'EBAY MANAGER illisibles ({exc}).") from exc
    try:
        cle = _cle_aes(d)
    except Exception as exc:  # noqa: BLE001 - DPAPI : autre session Windows, pas Windows...
        raise ErreurEbay("Les réglages d'EBAY MANAGER sont protégés par une autre session Windows : ouvrez ce "
                         "logiciel avec le même compte Windows qu'EBAY MANAGER.") from exc
    valeurs = {}
    for nom, cle_em in CLES.items():
        if not chiffres.get(cle_em):
            valeurs[nom] = ""
            continue
        try:
            valeurs[nom] = _dechiffrer(chiffres[cle_em], cle).strip()
        except Exception as exc:  # noqa: BLE001
            raise ErreurEbay("Impossible de déchiffrer les réglages d'EBAY MANAGER : ouvrez ce logiciel avec le "
                             "même compte Windows qu'EBAY MANAGER.") from exc
    if not (valeurs["client_id"] and valeurs["client_secret"] and valeurs["runame"]):
        raise ErreurEbay("EBAY MANAGER n'a pas encore de Client ID, Client Secret et RuName enregistrés.")

    try:
        reglages = json.loads((d / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        reglages = {}
    # L'App ID eBay indique lui-même l'environnement (…-PRD-… ou …-SBX-…).
    if re.search(r"-SBX-", valeurs["client_id"], re.I):
        valeurs["environnement"] = "sandbox"
    elif re.search(r"-PRD-", valeurs["client_id"], re.I):
        valeurs["environnement"] = "production"
    else:
        valeurs["environnement"] = "sandbox" if reglages.get("ebayEnvironment") == "sandbox" else "production"
    valeurs["politique_livraison"] = (reglages.get("preferredFulfillmentPolicyId")
                                      or reglages.get("preferredFulfillmentPolicyIdColis") or "")
    valeurs["politique_paiement"] = reglages.get("preferredPaymentPolicyId") or ""
    valeurs["politique_retour"] = reglages.get("preferredReturnPolicyId") or ""
    valeurs["emplacement"] = reglages.get("preferredMerchantLocationKey") or ""
    valeurs["dossier"] = str(d)
    return valeurs


def importer(conn) -> dict:
    """Recopie les réglages d'EBAY MANAGER dans ce logiciel. Renvoie ce qui a été repris."""
    from . import compte

    em = lire()
    actuels = compte.reglages(conn)
    valeurs = {
        "ebay_client_id": em["client_id"],
        "ebay_client_secret": em["client_secret"],
        "ebay_runame": em["runame"],
        "ebay_environnement": em["environnement"],
        "ebay_repris_le": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    compte_change = (actuels["ebay_client_id"] != em["client_id"]
                     or actuels["ebay_environnement"] != em["environnement"])
    if em["jeton_refresh"] and (compte_change or not compte.connecte(actuels)):
        # Même application eBay : le jeton d'EBAY MANAGER vaut aussi ici, aucune reconnexion.
        valeurs.update({"ebay_jeton_refresh": em["jeton_refresh"], "ebay_refresh_expire": "0",
                        "ebay_jeton_acces": "", "ebay_jeton_expire": "0"})
        if compte_change:
            valeurs["ebay_utilisateur"] = ""
    for nom in ("politique_livraison", "politique_paiement", "politique_retour", "emplacement"):
        cle = "ebay_emplacement" if nom == "emplacement" else f"ebay_{nom}"
        if em[nom] and (compte_change or not actuels[cle]):
            valeurs[cle] = em[nom]
    compte.enregistrer(conn, valeurs)
    return {"jeton": bool(em["jeton_refresh"]), "environnement": em["environnement"],
            "politiques": bool(em["politique_livraison"] or em["politique_paiement"] or em["politique_retour"])}


def verifier_connexion(conn) -> str:
    """Après la reprise : jeton valide, pseudo eBay, politiques et emplacements relus. Renvoie le pseudo."""
    from . import compte

    jeton = compte.jeton_utilisateur(conn)
    r = compte.reglages(conn)
    if not r["ebay_utilisateur"]:
        compte.enregistrer(conn, {"ebay_utilisateur": compte._pseudo(r["ebay_environnement"], jeton)})
    compte.actualiser(conn)
    return compte.reglages(conn)["ebay_utilisateur"]


def importer_si_besoin(conn) -> bool:
    """Au démarrage : si eBay n'est pas encore configuré ici et qu'EBAY MANAGER l'est, on reprend."""
    from . import compte

    if compte.configure(compte.reglages(conn)) or not disponible():
        return False
    try:
        importer(conn)
    except ErreurEbay:
        return False
    return True
