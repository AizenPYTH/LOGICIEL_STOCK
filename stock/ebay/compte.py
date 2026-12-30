"""Compte eBay du vendeur : réglages, connexion OAuth, jetons, politiques et emplacement.

Le parcours de connexion reprend celui d'EBAY MANAGER : eBay n'accepte ni
« localhost » ni schéma personnalisé comme adresse de retour ; on ouvre donc la
page de consentement eBay dans le navigateur, puis l'utilisateur colle ici
l'adresse de la page sur laquelle il arrive (elle contient « code=... »).
La page Paramètres → eBay essaie aussi de la lire seule dans le presse-papiers.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
import urllib.parse

from . import client
from .client import ErreurEbay
from .coffre import chiffrer, dechiffrer

SECRETS = ("ebay_client_secret", "ebay_jeton_acces", "ebay_jeton_refresh", "ebay_dest_jeton_acces", "ebay_dest_jeton_refresh")

REGLAGES_PAR_DEFAUT = {
    "ebay_client_id": "",
    "ebay_client_secret": "",
    "ebay_runame": "",
    "ebay_environnement": "production",
    "ebay_jeton_acces": "",
    "ebay_jeton_expire": "0",
    "ebay_jeton_refresh": "",
    "ebay_refresh_expire": "0",
    "ebay_utilisateur": "",
    "ebay_politique_livraison": "",
    "ebay_politique_livraison_ecrans": "",   # écrans (colis) : ex. Colissimo 5 €, Chronopost 13 €, international 15 €
    "ebay_politique_paiement": "",
    "ebay_politique_retour": "",
    "ebay_emplacement": "",
    "ebay_politiques_cache": "",
    "ebay_emplacements_cache": "",
    "ebay_tva": "20",
    "ebay_etat_ok": "USED_EXCELLENT",
    "ebay_etat_defectueux": "FOR_PARTS_OR_NOT_WORKING",
    "ebay_etat_non_teste": "FOR_PARTS_OR_NOT_WORKING",
    "ebay_pied_description": "Pièce démontée dans notre atelier, contrôlée et emballée avec soin. "
                             "Expédition rapide et suivie.",
    # Mise en page des descriptions (modèle de la boutique SNOWOLF ; « simple » = ancienne présentation)
    "ebay_gabarit": "boutique",
    "ebay_boutique_nom": "SNOWOLF",
    "ebay_boutique_slogan": "VENDEUR FRANÇAIS",
    "ebay_boutique_logo": "https://i.ebayimg.com/00/s/NTAwWDQ2NQ==/z/R9IAAeSw1nRqlqcD/$_1.JPG?set_id=8800005007",
    "ebay_boutique_accroche": "Expédition rapide · Préparation soignée · Vendeur eBay établi",
    "ebay_texte_livraison": "Expédition rapide depuis la France. Chaque pièce est protégée et emballée avec soin"
                            " pour arriver en parfait état.",
    "ebay_texte_retours": "Retours acceptés sous 30 jours, conformément aux conditions de l'annonce.",
    "ebay_repris_le": "",               # réglages repris d'EBAY MANAGER le…
    "ebay_synchro_annonces_le": "",     # dernière relecture complète des annonces (horodatage)
    "ebay_synchro_ventes_le": "",       # dernière relecture des ventes (horodatage)
    "ebay_synchro_ventes_depuis": "",   # date ISO eBay à partir de laquelle relire les commandes
    "ebay_synchro_erreur": "",
    # Second compte, uniquement pour « Copier des annonces » vers le compte de quelqu'un d'autre.
    # Il ne remplace jamais le compte principal (stock, ventes, synchronisation).
    "ebay_dest_jeton_acces": "",
    "ebay_dest_jeton_expire": "0",
    "ebay_dest_jeton_refresh": "",
    "ebay_dest_refresh_expire": "0",
    "ebay_dest_utilisateur": "",
    "ebay_dest_politiques_cache": "",
    "ebay_dest_emplacements_cache": "",
    "ebay_dest_code_postal": "",
    "ebay_dest_ville": "",
}

# Libellés des états eBay (Inventory API) ; id = identifiant « Trading » (1000…).
ETATS = [
    ("NEW", "1000", "Neuf"),
    ("NEW_OTHER", "1500", "Ouvert (jamais utilisé)"),
    ("SELLER_REFURBISHED", "2500", "Reconditionné par le vendeur"),
    ("USED_EXCELLENT", "3000", "Occasion"),
    ("USED_VERY_GOOD", "4000", "Occasion — très bon état"),
    ("USED_GOOD", "5000", "Occasion — bon état"),
    ("USED_ACCEPTABLE", "6000", "Occasion — état correct"),
    ("FOR_PARTS_OR_NOT_WORKING", "7000", "Pour pièces détachées / ne fonctionne pas"),
]
ETAT_PAR_ID = {i: e for e, i, _ in ETATS}
LIBELLE_ETAT = {e: libelle for e, _, libelle in ETATS}


# --------------------------------------------------------------------------
# Réglages
# --------------------------------------------------------------------------

def reglages(conn) -> dict:
    valeurs = dict(REGLAGES_PAR_DEFAUT)
    for ligne in conn.execute("SELECT cle, valeur FROM parametres WHERE cle LIKE 'ebay_%'"):
        valeurs[ligne["cle"]] = ligne["valeur"] or ""
    for cle in SECRETS:
        valeurs[cle] = dechiffrer(valeurs.get(cle))
    return valeurs


def enregistrer(conn, valeurs: dict) -> None:
    lignes = []
    for cle, valeur in valeurs.items():
        if cle not in REGLAGES_PAR_DEFAUT:
            continue
        valeur = "" if valeur is None else str(valeur).strip()
        lignes.append((cle, chiffrer(valeur) if cle in SECRETS else valeur))
    conn.executemany(
        "INSERT INTO parametres (cle, valeur) VALUES (?, ?) ON CONFLICT(cle) DO UPDATE SET valeur = excluded.valeur",
        lignes,
    )


def configure(r: dict) -> bool:
    return bool(r.get("ebay_client_id") and r.get("ebay_client_secret") and r.get("ebay_runame"))


def connecte(r: dict) -> bool:
    if not r.get("ebay_jeton_refresh"):
        return False
    fin = float(r.get("ebay_refresh_expire") or 0)
    return fin == 0 or fin > time.time()


def etat(conn) -> dict:
    r = reglages(conn)
    if connecte(r):
        texte = r.get("ebay_utilisateur") or "connecté"
    elif configure(r):
        texte = "à connecter"
    else:
        texte = "non configuré"
    return {"connecte": connecte(r), "configure": configure(r), "texte": texte,
            "sandbox": r.get("ebay_environnement") == "sandbox"}


def json_cache(r: dict, cle: str, defaut):
    try:
        return json.loads(r.get(cle) or "") or defaut
    except ValueError:
        return defaut


# --------------------------------------------------------------------------
# Connexion (consentement OAuth)
# --------------------------------------------------------------------------

_ETATS_OAUTH: dict[str, float] = {}
_verrou = threading.Lock()
DUREE_ETAT = 15 * 60


def url_consentement(conn) -> str:
    r = reglages(conn)
    if not configure(r):
        raise ErreurEbay("Renseignez d'abord le Client ID, le Client Secret et le RuName, puis enregistrez.")
    etat_oauth = secrets.token_urlsafe(24)
    with _verrou:
        maintenant = time.time()
        for cle in [c for c, t in _ETATS_OAUTH.items() if t < maintenant]:
            del _ETATS_OAUTH[cle]
        _ETATS_OAUTH[etat_oauth] = maintenant + DUREE_ETAT
    params = {
        "client_id": r["ebay_client_id"],
        "response_type": "code",
        "redirect_uri": r["ebay_runame"],
        "scope": " ".join(client.SCOPES_UTILISATEUR),
        "state": etat_oauth,
    }
    return (client.hote_auth(r["ebay_environnement"]) + "/oauth2/authorize?"
            + urllib.parse.urlencode(params, quote_via=urllib.parse.quote))


def extraire_code(texte: str) -> tuple[str, str | None]:
    """Code d'autorisation (et « state ») depuis l'adresse collée ou le code brut."""
    t = (texte or "").strip().strip('"').strip("'")
    if not t:
        return "", None
    etat_oauth = None
    trouve = re.search(r"[?&#]state=([^&#\s]+)", t)
    if trouve:
        etat_oauth = urllib.parse.unquote(trouve.group(1))
    if "code=" in t:
        code = t.split("code=", 1)[1]
        code = re.split(r"&(?:state|expires_in|scope)=|\s", code)[0].split("&", 1)[0]
        return urllib.parse.unquote(code).strip(), etat_oauth
    if t.startswith("v%5E") or t.startswith("v^"):
        return urllib.parse.unquote(t), None
    return "", None


def _verifier_etat(etat_oauth: str | None) -> None:
    with _verrou:
        maintenant = time.time()
        if etat_oauth:
            fin = _ETATS_OAUTH.pop(etat_oauth, 0)
            if fin < maintenant:
                raise ErreurEbay("Cette autorisation ne vient pas de ce logiciel ou a expiré : cliquez à nouveau sur "
                                 "« Connecter mon compte eBay ».")
            return
        valides = [c for c, t in _ETATS_OAUTH.items() if t >= maintenant]
        if not valides:
            raise ErreurEbay("Cliquez d'abord sur « Connecter mon compte eBay » puis collez l'adresse obtenue.")
        _ETATS_OAUTH.pop(valides[0], None)


def _enregistrer_jetons(conn, donnees: dict, garder_refresh: str = "") -> None:
    maintenant = time.time()
    valeurs = {
        "ebay_jeton_acces": donnees["access_token"],
        "ebay_jeton_expire": str(int(maintenant + int(donnees.get("expires_in", 7200)) - 60)),
    }
    if donnees.get("refresh_token"):
        valeurs["ebay_jeton_refresh"] = donnees["refresh_token"]
        duree = int(donnees.get("refresh_token_expires_in") or 0)
        valeurs["ebay_refresh_expire"] = str(int(maintenant + duree)) if duree else "0"
    elif garder_refresh:
        valeurs["ebay_jeton_refresh"] = garder_refresh
    enregistrer(conn, valeurs)


def connecter_avec_code(conn, texte: str) -> str:
    """Échange le code contre des jetons ; renvoie le pseudo eBay (ou '')."""
    code, etat_oauth = extraire_code(texte)
    if not code:
        raise ErreurEbay("Aucun code trouvé : collez l'adresse complète de la page eBay (elle contient « code= »).")
    _verifier_etat(etat_oauth)
    r = reglages(conn)
    donnees = client.jeton(r["ebay_environnement"], r["ebay_client_id"], r["ebay_client_secret"], {
        "grant_type": "authorization_code", "code": code, "redirect_uri": r["ebay_runame"],
    })
    _enregistrer_jetons(conn, donnees)
    pseudo = _pseudo(r["ebay_environnement"], donnees["access_token"])
    enregistrer(conn, {"ebay_utilisateur": pseudo})
    return pseudo


def _pseudo(environnement: str, jeton_acces: str) -> str:
    """Pseudo eBay du compte connecté (informatif : jamais bloquant)."""
    hote_apiz = "https://apiz.sandbox.ebay.com" if environnement == "sandbox" else "https://apiz.ebay.com"
    for hote in (hote_apiz, None):
        try:
            d = client.rest(environnement, jeton_acces, "GET", "/commerce/identity/v1/user/", hote=hote)
            if d.get("username"):
                return d["username"]
        except ErreurEbay:
            continue
    return ""


def deconnecter(conn) -> None:
    enregistrer(conn, {"ebay_jeton_acces": "", "ebay_jeton_expire": "0", "ebay_jeton_refresh": "",
                       "ebay_refresh_expire": "0", "ebay_utilisateur": ""})


def jeton_utilisateur(conn) -> str:
    """Jeton d'accès valide ; rafraîchi (et enregistré) s'il expire dans moins de 30 s."""
    r = reglages(conn)
    if r["ebay_jeton_acces"] and float(r["ebay_jeton_expire"] or 0) > time.time() + 300:
        return r["ebay_jeton_acces"]
    if not connecte(r):
        raise ErreurEbay("Compte eBay non connecté : Paramètres → eBay → « Connecter mon compte eBay ».")
    donnees = client.jeton(r["ebay_environnement"], r["ebay_client_id"], r["ebay_client_secret"], {
        "grant_type": "refresh_token", "refresh_token": r["ebay_jeton_refresh"],
    })
    _enregistrer_jetons(conn, donnees, garder_refresh=r["ebay_jeton_refresh"])
    conn.commit()
    return donnees["access_token"]


def oublier_jeton_acces(conn) -> None:
    """eBay dit que le jeton est expiré (horloge du PC décalée, autre poste…) : le prochain appel le renouvelle."""
    conn.execute("UPDATE parametres SET valeur = '0' WHERE cle = 'ebay_jeton_expire'")
    conn.commit()


def est_jeton_expire(exc) -> bool:
    texte = str(exc)
    return "21917053" in texte or "IAF" in texte and "expir" in texte.lower() or "Invalid access token" in texte


def jeton_application(conn) -> str:
    r = reglages(conn)
    return client.jeton_application(r["ebay_environnement"], r["ebay_client_id"], r["ebay_client_secret"])


# --------------------------------------------------------------------------
# Politiques de vente et emplacement d'expédition
# --------------------------------------------------------------------------

TYPES_POLITIQUES = [
    ("livraison", "fulfillment_policy", "fulfillmentPolicies", "fulfillmentPolicyId"),
    ("paiement", "payment_policy", "paymentPolicies", "paymentPolicyId"),
    ("retour", "return_policy", "returnPolicies", "returnPolicyId"),
]


def actualiser(conn) -> dict:
    """Relit chez eBay les politiques et emplacements ; choisit d'office s'il n'y en a qu'un."""
    r = reglages(conn)
    env, jeton_acces = r["ebay_environnement"], jeton_utilisateur(conn)
    politiques = {}
    for nom, chemin, cle_liste, cle_id in TYPES_POLITIQUES:
        d = client.rest(env, jeton_acces, "GET", f"/sell/account/v1/{chemin}", params={"marketplace_id": client.MARKETPLACE})
        politiques[nom] = [{"id": str(p.get(cle_id)), "nom": p.get("name") or str(p.get(cle_id))}
                           for p in d.get(cle_liste) or [] if p.get(cle_id)]
    d = client.rest(env, jeton_acces, "GET", "/sell/inventory/v1/location", params={"limit": 100})
    emplacements = []
    for e in d.get("locations") or []:
        adresse = (e.get("location") or {}).get("address") or {}
        emplacements.append({
            "cle": e.get("merchantLocationKey"), "nom": e.get("name") or e.get("merchantLocationKey"),
            "ville": " ".join(x for x in (adresse.get("postalCode"), adresse.get("city")) if x),
            "actif": e.get("merchantLocationStatus", "ENABLED") == "ENABLED",
        })
    valeurs = {"ebay_politiques_cache": json.dumps(politiques, ensure_ascii=False),
               "ebay_emplacements_cache": json.dumps(emplacements, ensure_ascii=False)}
    for nom, *_ in TYPES_POLITIQUES:
        ids = [p["id"] for p in politiques[nom]]
        if r[f"ebay_politique_{nom}"] not in ids:
            valeurs[f"ebay_politique_{nom}"] = ids[0] if len(ids) == 1 else ""
    cles = [e["cle"] for e in emplacements if e["actif"]]
    if r["ebay_emplacement"] not in cles:
        valeurs["ebay_emplacement"] = cles[0] if cles else ""
    enregistrer(conn, valeurs)
    return {"politiques": politiques, "emplacements": emplacements}


def creer_emplacement(conn, cle: str, nom: str, adresse: str, code_postal: str, ville: str, pays: str = "FR") -> str:
    cle = "".join(c for c in (cle or "").lower().replace(" ", "-") if c.isalnum() or c in "-_")[:36]
    if not (cle and code_postal and ville):
        raise ErreurEbay("Indiquez au moins un identifiant, le code postal et la ville de l'entrepôt.")
    r = reglages(conn)
    champs = {"addressLine1": (adresse or "").strip(), "city": ville.strip(), "stateOrProvince": ville.strip(),
              "postalCode": code_postal.strip(), "country": (pays or "FR").strip().upper()}
    client.rest(r["ebay_environnement"], jeton_utilisateur(conn), "POST", f"/sell/inventory/v1/location/{cle}", {
        "name": nom or cle,
        "merchantLocationStatus": "ENABLED",
        "locationTypes": ["WAREHOUSE"],
        "location": {"address": {k: v for k, v in champs.items() if v}},
    })
    enregistrer(conn, {"ebay_emplacement": cle})
    return cle


# --------------------------------------------------------------------------
# Second compte (destinataire des copies d'annonces)
# --------------------------------------------------------------------------

def destination_connectee(r: dict) -> bool:
    if not r.get("ebay_dest_jeton_refresh"):
        return False
    fin = float(r.get("ebay_dest_refresh_expire") or 0)
    return fin == 0 or fin > time.time()


def connecter_destination(conn, texte: str) -> str:
    """Comme connecter_avec_code, mais range les jetons dans le second compte."""
    code, etat_oauth = extraire_code(texte)
    if not code:
        raise ErreurEbay("Aucun code trouvé : collez l'adresse complète de la page eBay (elle contient « code= »).")
    _verifier_etat(etat_oauth)
    r = reglages(conn)
    donnees = client.jeton(r["ebay_environnement"], r["ebay_client_id"], r["ebay_client_secret"], {
        "grant_type": "authorization_code", "code": code, "redirect_uri": r["ebay_runame"],
    })
    pseudo = _pseudo(r["ebay_environnement"], donnees["access_token"])
    if pseudo and pseudo.lower() == (r.get("ebay_utilisateur") or "").lower():
        raise ErreurEbay(f"C'est le compte principal ({pseudo}) : connectez l'autre compte (déconnectez-vous d'eBay "
                         "dans le navigateur, ou ouvrez le lien dans une fenêtre privée).")
    maintenant = time.time()
    duree = int(donnees.get("refresh_token_expires_in") or 0)
    enregistrer(conn, {
        "ebay_dest_jeton_acces": donnees["access_token"],
        "ebay_dest_jeton_expire": str(int(maintenant + int(donnees.get("expires_in", 7200)) - 60)),
        "ebay_dest_jeton_refresh": donnees.get("refresh_token") or "",
        "ebay_dest_refresh_expire": str(int(maintenant + duree)) if duree else "0",
        "ebay_dest_utilisateur": pseudo,
        "ebay_dest_politiques_cache": "", "ebay_dest_emplacements_cache": "",
    })
    return pseudo


def jeton_destination(conn) -> str:
    r = reglages(conn)
    if r["ebay_dest_jeton_acces"] and float(r["ebay_dest_jeton_expire"] or 0) > time.time() + 30:
        return r["ebay_dest_jeton_acces"]
    if not destination_connectee(r):
        raise ErreurEbay("L'autre compte eBay n'est pas connecté : « Copier des annonces » → « Connecter l'autre compte ».")
    donnees = client.jeton(r["ebay_environnement"], r["ebay_client_id"], r["ebay_client_secret"], {
        "grant_type": "refresh_token", "refresh_token": r["ebay_dest_jeton_refresh"],
    })
    enregistrer(conn, {"ebay_dest_jeton_acces": donnees["access_token"],
                       "ebay_dest_jeton_expire": str(int(time.time() + int(donnees.get("expires_in", 7200)) - 60))})
    conn.commit()
    return donnees["access_token"]


def actualiser_destination(conn) -> dict:
    """Relit les conditions de vente et lieux d'expédition de l'autre compte."""
    r = reglages(conn)
    env, jeton_acces = r["ebay_environnement"], jeton_destination(conn)
    politiques = {}
    for nom, chemin, cle_liste, cle_id in TYPES_POLITIQUES:
        d = client.rest(env, jeton_acces, "GET", f"/sell/account/v1/{chemin}", params={"marketplace_id": client.MARKETPLACE})
        politiques[nom] = [{"id": str(p.get(cle_id)), "nom": p.get("name") or str(p.get(cle_id))}
                           for p in d.get(cle_liste) or [] if p.get(cle_id)]
    try:
        d = client.rest(env, jeton_acces, "GET", "/sell/inventory/v1/location", params={"limit": 100})
    except ErreurEbay:
        d = {}
    emplacements = []
    for e in d.get("locations") or []:
        adresse = (e.get("location") or {}).get("address") or {}
        emplacements.append({"cle": e.get("merchantLocationKey"), "nom": e.get("name") or e.get("merchantLocationKey"),
                             "code_postal": adresse.get("postalCode") or "", "ville": adresse.get("city") or "",
                             "pays": adresse.get("country") or "FR"})
    valeurs = {"ebay_dest_politiques_cache": json.dumps(politiques, ensure_ascii=False),
               "ebay_dest_emplacements_cache": json.dumps(emplacements, ensure_ascii=False)}
    if emplacements and not r.get("ebay_dest_code_postal"):
        valeurs["ebay_dest_code_postal"] = emplacements[0]["code_postal"]
        valeurs["ebay_dest_ville"] = emplacements[0]["ville"]
    enregistrer(conn, valeurs)
    return {"politiques": politiques, "emplacements": emplacements}


def deconnecter_destination(conn) -> None:
    enregistrer(conn, {"ebay_dest_jeton_acces": "", "ebay_dest_jeton_expire": "0", "ebay_dest_jeton_refresh": "",
                       "ebay_dest_refresh_expire": "0", "ebay_dest_utilisateur": "",
                       "ebay_dest_politiques_cache": "", "ebay_dest_emplacements_cache": ""})
