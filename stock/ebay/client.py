"""Accès HTTP à eBay : jetons OAuth et API REST (Sell Inventory, Account, Taxonomy...).

Mêmes requêtes que le client d'EBAY MANAGER (src/main/ebay/client.ts, oauth.ts) :
en-têtes fr-FR, place de marché EBAY_FR, erreurs lues dans errors[0].
Le transport est une simple fonction remplaçable, pour les tests.
"""

from __future__ import annotations

import base64
import json
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

MARKETPLACE = "EBAY_FR"
SITE_ID_TRADING = "71"  # eBay France

SCOPES_UTILISATEUR = [
    "https://api.ebay.com/oauth/api_scope",
    "https://api.ebay.com/oauth/api_scope/sell.inventory",
    "https://api.ebay.com/oauth/api_scope/sell.account",
    "https://api.ebay.com/oauth/api_scope/sell.fulfillment.readonly",
    "https://api.ebay.com/oauth/api_scope/commerce.identity.readonly",
]
SCOPE_APPLICATION = "https://api.ebay.com/oauth/api_scope"


class ErreurEbay(Exception):
    """Erreur eBay à afficher à l'utilisateur."""

    def __init__(self, message: str, statut: int = 0, codes: list[int] | None = None):
        super().__init__(message)
        self.statut = statut
        self.codes = codes or []


def hote_api(environnement: str) -> str:
    return "https://api.sandbox.ebay.com" if environnement == "sandbox" else "https://api.ebay.com"


def hote_media(environnement: str) -> str:
    """Hôte de la Media API (photos) : différent de celui des autres API REST."""
    return "https://apim.sandbox.ebay.com" if environnement == "sandbox" else "https://apim.ebay.com"


def hote_auth(environnement: str) -> str:
    return "https://auth.sandbox.ebay.com" if environnement == "sandbox" else "https://auth.ebay.com"


# --------------------------------------------------------------------------
# Transport (remplacé dans les tests)
# --------------------------------------------------------------------------

def _transport_urllib(methode: str, url: str, entetes: dict, corps: bytes | None, delai: float):
    """Renvoie (statut, corps, en-têtes de la réponse)."""
    requete = urllib.request.Request(url, data=corps, method=methode, headers=entetes)
    from ..tls import contexte as _ctx
    contexte = _ctx()
    try:
        with urllib.request.urlopen(requete, timeout=delai, context=contexte) as r:
            return r.status, r.read(), dict(r.headers.items())
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers.items()) if exc.headers else {}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ErreurEbay(f"eBay injoignable : vérifiez la connexion Internet du PC ({exc}).") from exc


transport = _transport_urllib


# Mode démonstration : aucune requête ne part vers eBay (message affiché à la place).
BLOCAGE: str | None = None


def bloquer(raison: str | None) -> None:
    global BLOCAGE
    BLOCAGE = raison


def envoyer_complet(methode: str, url: str, entetes: dict, corps: bytes | None = None, delai: float = 45.0):
    """Renvoie (statut, corps, en-têtes en minuscules) ; un faux transport peut ne renvoyer que (statut, corps)."""
    if BLOCAGE:
        raise ErreurEbay(BLOCAGE)
    reponse = transport(methode, url, entetes, corps, delai)
    en_tetes = reponse[2] if len(reponse) > 2 else {}
    return reponse[0], reponse[1], {str(k).lower(): v for k, v in (en_tetes or {}).items()}


def envoyer(methode: str, url: str, entetes: dict, corps: bytes | None = None, delai: float = 45.0):
    statut, brut, _ = envoyer_complet(methode, url, entetes, corps, delai)
    return statut, brut


# --------------------------------------------------------------------------
# Erreurs
# --------------------------------------------------------------------------

def _decoder(brut: bytes):
    if not brut:
        return {}
    try:
        return json.loads(brut.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {"_texte": brut[:500].decode("utf-8", "replace")}


def erreur_depuis_reponse(statut: int, donnees) -> ErreurEbay:
    message, codes = "", []
    if isinstance(donnees, dict):
        erreurs = donnees.get("errors") or []
        if erreurs and isinstance(erreurs, list):
            premiere = erreurs[0] or {}
            message = premiere.get("longMessage") or premiere.get("message") or ""
            codes = [e.get("errorId") for e in erreurs if isinstance(e, dict) and e.get("errorId")]
            params = [p.get("value") for p in premiere.get("parameters") or [] if isinstance(p, dict)]
            if params and not any(p and p in message for p in params):
                message += " (" + ", ".join(str(p) for p in params if p) + ")"
        message = message or donnees.get("error_description") or donnees.get("error") or donnees.get("_texte") or ""
    if statut == 401:
        message = message or "Session eBay expirée : reconnectez le compte dans Paramètres → eBay."
    return ErreurEbay(f"eBay ({statut}) : {message or 'erreur inconnue'}", statut, codes)


def est_offre_indisponible(exc: ErreurEbay) -> bool:
    return any(c in (25710, 25713) for c in exc.codes)


def est_deja_existante(exc: ErreurEbay) -> bool:
    return any(c in (25001, 25002) for c in exc.codes)


# --------------------------------------------------------------------------
# OAuth
# --------------------------------------------------------------------------

def _basic(client_id: str, client_secret: str) -> str:
    return "Basic " + base64.b64encode(f"{client_id}:{client_secret}".encode()).decode("ascii")


def jeton(environnement: str, client_id: str, client_secret: str, formulaire: dict) -> dict:
    """Appel à /identity/v1/oauth2/token ; renvoie la réponse JSON d'eBay."""
    if not client_id or not client_secret:
        raise ErreurEbay("Renseignez le Client ID et le Client Secret eBay dans Paramètres → eBay.")
    statut, brut = envoyer(
        "POST", f"{hote_api(environnement)}/identity/v1/oauth2/token",
        {"Authorization": _basic(client_id, client_secret), "Content-Type": "application/x-www-form-urlencoded",
         "Accept": "application/json"},
        urllib.parse.urlencode(formulaire).encode("ascii"),
    )
    donnees = _decoder(brut)
    if statut >= 400 or not donnees.get("access_token"):
        raise erreur_depuis_reponse(statut, donnees)
    return donnees


_cache_application: dict[tuple, tuple[str, float]] = {}
_verrou = threading.Lock()


def jeton_application(environnement: str, client_id: str, client_secret: str) -> str:
    """Jeton « application » (client_credentials) pour la Taxonomy API, gardé en mémoire."""
    cle = (environnement, client_id)
    with _verrou:
        en_cache = _cache_application.get(cle)
        if en_cache and en_cache[1] > time.time() + 60:
            return en_cache[0]
    donnees = jeton(environnement, client_id, client_secret,
                    {"grant_type": "client_credentials", "scope": SCOPE_APPLICATION})
    with _verrou:
        _cache_application[cle] = (donnees["access_token"], time.time() + int(donnees.get("expires_in", 7200)))
    return donnees["access_token"]


# --------------------------------------------------------------------------
# Appels REST
# --------------------------------------------------------------------------

def rest(environnement: str, jeton_acces: str, methode: str, chemin: str,
         donnees=None, params: dict | None = None, hote: str | None = None):
    url = (hote or hote_api(environnement)) + chemin
    if params:
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    entetes = {
        "Authorization": f"Bearer {jeton_acces}",
        "Accept": "application/json",
        "Accept-Language": "fr-FR",
        "Content-Language": "fr-FR",
        "X-EBAY-C-MARKETPLACE-ID": MARKETPLACE,
    }
    corps = None
    if donnees is not None:
        entetes["Content-Type"] = "application/json"
        corps = json.dumps(donnees, ensure_ascii=False).encode("utf-8")
    statut, brut = envoyer(methode, url, entetes, corps)
    reponse = _decoder(brut)
    if statut >= 400:
        raise erreur_depuis_reponse(statut, reponse)
    return reponse


CHEMIN_MEDIA_IMAGE = "/commerce/media/v1_beta/image"


def _erreur_photo(statut: int, donnees) -> ErreurEbay:
    exc = erreur_depuis_reponse(statut, donnees)
    if statut == 403:
        return ErreurEbay("eBay (403) : envoi de la photo refusé — reconnectez le compte eBay "
                          "(Paramètres → eBay → Se connecter) pour redonner les droits.", statut, exc.codes)
    if 190201 in exc.codes:
        return ErreurEbay(f"eBay ({statut}) : photo trop lourde pour eBay.", statut, exc.codes)
    if 190202 in exc.codes:
        return ErreurEbay(f"eBay ({statut}) : dimensions de la photo refusées par eBay.", statut, exc.codes)
    return ErreurEbay("Photo refusée — " + str(exc), statut, exc.codes)


def media_image(environnement: str, jeton_acces: str, corps: bytes, type_contenu: str) -> dict:
    """Media API : envoie une photo chez eBay (createImageFromFile) et renvoie {imageUrl, …}.

    Remplace UploadSiteHostedPictures (API Trading), arrêté par eBay le 30 septembre 2026.
    """
    hote = hote_media(environnement)
    entetes = {"Authorization": f"Bearer {jeton_acces}", "Accept": "application/json",
               "Content-Type": type_contenu}
    for essai in range(3):
        statut, brut, en_tetes = envoyer_complet("POST", f"{hote}{CHEMIN_MEDIA_IMAGE}/create_image_from_file",
                                                 entetes, corps, delai=90.0)
        if statut != 429 or essai == 2:
            break
        time.sleep(2 * (essai + 1))   # limite eBay : 50 photos par 5 secondes
    donnees = _decoder(brut)
    if statut >= 400:
        raise _erreur_photo(statut, donnees)
    if isinstance(donnees, dict) and donnees.get("imageUrl"):
        return donnees
    # Adresse absente de la réponse : on la relit avec l'identifiant donné dans l'en-tête Location.
    trouve = re.search(r"/image/([^/?#]+)", en_tetes.get("location") or "")
    if not trouve:
        raise ErreurEbay("Photo envoyée mais eBay n'a pas renvoyé son adresse : réessayez.", statut)
    identifiant = urllib.parse.quote(trouve.group(1), safe="")
    statut, brut = envoyer("GET", f"{hote}{CHEMIN_MEDIA_IMAGE}/{identifiant}",
                           {"Authorization": f"Bearer {jeton_acces}", "Accept": "application/json"})
    donnees = _decoder(brut)
    if statut >= 400:
        raise _erreur_photo(statut, donnees)
    if not (isinstance(donnees, dict) and donnees.get("imageUrl")):
        raise ErreurEbay("Photo envoyée mais eBay n'a pas renvoyé son adresse : réessayez.", statut)
    return donnees


def trading(environnement: str, jeton_acces: str, appel: str, corps: bytes, type_contenu: str) -> bytes:
    """Appel à l'API Trading (XML) — synchronisation des annonces (GetMyeBaySelling…)."""
    url = ("https://api.sandbox.ebay.com" if environnement == "sandbox" else "https://api.ebay.com") + "/ws/api.dll"
    entetes = {
        "X-EBAY-API-COMPATIBILITY-LEVEL": "1193",
        "X-EBAY-API-CALL-NAME": appel,
        "X-EBAY-API-SITEID": SITE_ID_TRADING,
        "X-EBAY-API-IAF-TOKEN": jeton_acces,
        "Content-Type": type_contenu,
    }
    statut, brut = envoyer("POST", url, entetes, corps, delai=90.0)
    if statut >= 400:
        raise ErreurEbay(f"eBay ({statut}) : appel {appel} refusé.", statut)
    return brut
