"""Concurrence sur eBay : qui vend la même pièce, à quel prix, combien ils en ont vendu, et votre place.

Lecture seule : API Browse d'eBay (annonces publiques en ligne), avec la clé d'application du logiciel.
eBay ne donne pas l'historique des ventes terminées des autres vendeurs : seulement les annonces en ligne,
et pour beaucoup d'entre elles le nombre d'exemplaires déjà vendus.
"""
from __future__ import annotations

import re
import statistics
import threading
import time
import unicodedata

from . import classement, client, compte
from .client import ErreurEbay

DUREE_CACHE = 6 * 3600          # une recherche est gardée 6 heures (quota eBay)
MAX_DETAILS = 12                # annonces dont on lit le nombre de ventes (1 appel chacune)
_cache: dict[tuple, tuple[float, dict]] = {}
_verrou = threading.Lock()

MOTS_VIDES = set("""avec sans pour de du des le la les un une et ou en sur au aux d l a the for with and of new neuf
occasion original originale origine oem complet complete complète bloc lcd vitre tactile piece pièce pieces pièces
remplacement replacement compatible noir noire black blanc white gris grey gray argent silver or gold bleu blue
rouge red vert green violet rose pink jaune yellow chassis châssis frame cadre qualite qualité qualité grade
reconditionne reconditionné reconditionnee reconditionnée garantie livraison rapide france stock outil outils
kit + - / | x""".split())


def _ascii(texte: str) -> str:
    return unicodedata.normalize("NFKD", texte or "").encode("ascii", "ignore").decode().lower()


def mots_cles(titre: str, nombre: int = 6) -> str:
    """Mots utiles d'un titre (marque, modèle, pièce) pour chercher la même pièce chez les autres."""
    garde: list[str] = []
    for brut in re.split(r"[\s,;()\[\]/|+]+", titre or ""):
        m = brut.strip(".-:!*\"'")
        if not m or _ascii(m) in MOTS_VIDES or len(m) == 1 and not m.isdigit():
            continue
        if _ascii(m) not in (_ascii(x) for x in garde):
            garde.append(m)
        if len(garde) >= nombre:
            break
    return " ".join(garde)


def _correspond(titre: str, mots: str) -> bool:
    """Chaque mot de la recherche doit être dans le titre (sans accents ni majuscules) : écarte le hors-sujet."""
    t = " " + re.sub(r"[^a-z0-9]+", " ", _ascii(titre)) + " "
    for m in re.split(r"\s+", _ascii(mots).strip()):
        m = re.sub(r"[^a-z0-9]+", "", m)
        if m and f" {m} " not in t and not (len(m) > 3 and m in t):
            return False
    return True


def _montant(objet) -> float | None:
    try:
        return round(float((objet or {}).get("value")), 2)
    except (TypeError, ValueError):
        return None


def _resume(it: dict) -> dict:
    prix = _montant(it.get("price"))
    port = None
    for option in it.get("shippingOptions") or []:
        cout = _montant(option.get("shippingCost"))
        if cout is not None:
            port = cout if port is None else min(port, cout)
    vendeur = it.get("seller") or {}
    numero = it.get("legacyItemId") or (str(it.get("itemId") or "").split("|") + ["", ""])[1]
    try:
        pourcent = float(vendeur.get("feedbackPercentage") or 0)
    except ValueError:
        pourcent = 0.0
    return {
        "item_id": numero, "id_browse": it.get("itemId"), "titre": it.get("title") or "",
        "prix": prix, "port": port, "total": round(prix + (port or 0), 2) if prix is not None else None,
        "vendeur": vendeur.get("username") or "", "note": int(vendeur.get("feedbackScore") or 0),
        "pourcent": pourcent, "pays": (it.get("itemLocation") or {}).get("country") or "",
        "etat": it.get("condition") or "", "url": it.get("itemWebUrl") or f"https://www.ebay.fr/itm/{numero}",
        "photo": (it.get("image") or {}).get("imageUrl"), "vendus": None,
    }


def _vendus(env: str, jeton: str, id_browse: str) -> int | None:
    try:
        d = client.rest(env, jeton, "GET", f"/buy/browse/v1/item/{id_browse}",
                        params={"fieldgroups": "COMPACT"})
    except ErreurEbay:
        return None
    for dispo in d.get("estimatedAvailabilities") or []:
        if dispo.get("estimatedSoldQuantity") is not None:
            return int(dispo["estimatedSoldQuantity"])
    return None


def fiable(v: dict) -> bool:
    return v["note"] >= 50 and v["pourcent"] >= 97


def comparer(conn, mots: str, mon_prix: float | None = None, details: bool = True, limite: int = 100) -> dict:
    """Annonces en ligne qui correspondent aux mots, triées par prix livré, avec votre place."""
    mots = re.sub(r"\s+", " ", (mots or "").strip())[:120]
    if len(mots) < 3:
        raise ErreurEbay("Indiquez la pièce à comparer, par exemple « écran Redmi Note 10 ».")
    r = compte.reglages(conn)
    moi = (r.get("ebay_utilisateur") or "").lower()
    cle = (_ascii(mots), bool(details), moi)
    with _verrou:
        trouve = _cache.get(cle)
    if trouve and time.time() - trouve[0] < DUREE_CACHE:
        resultat = dict(trouve[1])
    else:
        env, jeton = r["ebay_environnement"], compte.jeton_application(conn)
        d = client.rest(env, jeton, "GET", "/buy/browse/v1/item_summary/search",
                        params={"q": mots, "limit": min(200, max(10, limite)), "sort": "price",
                                "filter": "buyingOptions:{FIXED_PRICE},itemLocationCountry:{FR|DE|ES|IT|BE|NL|PT|CN|HK|GB|PL}"})
        annonces = [_resume(it) for it in d.get("itemSummaries") or []]
        annonces = [a for a in annonces if a["total"] is not None and _correspond(a["titre"], mots)]
        annonces.sort(key=lambda a: a["total"])
        if details:
            a_lire = [a for a in annonces if a["vendeur"].lower() != moi][:MAX_DETAILS] + \
                     [a for a in annonces if a["vendeur"].lower() == moi][:3]
            for a in a_lire:
                if a.get("id_browse"):
                    a["vendus"] = _vendus(env, jeton, a["id_browse"])
        resultat = {"mots": mots, "total_ebay": int(d.get("total") or 0), "annonces": annonces,
                    "lu_le": time.strftime("%d/%m %H:%M"), "details": details}
        with _verrou:
            _cache[cle] = (time.time(), resultat)
    annonces = resultat["annonces"]
    miennes = [a for a in annonces if moi and a["vendeur"].lower() == moi]
    autres = [a for a in annonces if not (moi and a["vendeur"].lower() == moi)]
    if mon_prix is None and miennes:
        mon_prix = miennes[0]["total"]
    totaux = [a["total"] for a in autres]
    moins_chers = [a for a in autres if mon_prix is not None and a["total"] < mon_prix]
    fiables = [a for a in autres if fiable(a)]
    conseil = None
    if mon_prix is not None and fiables and fiables[0]["total"] < mon_prix:
        conseil = max(0.99, round(fiables[0]["total"] - 0.10, 2))
    plus_vendus = sorted((a for a in autres if a["vendus"]), key=lambda a: -a["vendus"])[:5]
    return {**resultat, "moi": r.get("ebay_utilisateur") or "", "mon_prix": mon_prix, "miennes": miennes,
            "concurrents": autres, "nombre": len(autres),
            "place": (len(moins_chers) + 1) if mon_prix is not None else None,
            "moins_cher": autres[0] if autres else None,
            "mediane": round(statistics.median(totaux), 2) if totaux else None,
            "moins_chers_que_moi": moins_chers, "conseil": conseil, "plus_vendus": plus_vendus}


def comparer_annonce(conn, item_id: str, mots: str | None = None, details: bool = True) -> dict:
    a = conn.execute("SELECT item_id, titre, prix FROM ebay_annonces WHERE item_id = ?", (str(item_id),)).fetchone()
    if not a:
        raise ErreurEbay(f"Annonce {item_id} inconnue du logiciel : synchronisez les annonces eBay.")
    try:
        prix = float(a["prix"])
    except (TypeError, ValueError):
        prix = None
    res = comparer(conn, mots or mots_cles(a["titre"]), None, details)
    # Votre prix livré si l'annonce est dans les résultats, sinon le prix de l'annonce (sans port).
    a_moi = next((x for x in res["miennes"] if x["item_id"] == a["item_id"]), None)
    if a_moi is None and prix is not None:
        res = comparer(conn, res["mots"], prix, details)
    res["annonce"] = {"item_id": a["item_id"], "titre": a["titre"], "prix": prix}
    return res


def analyser(conn, marque: str = "", type_piece: str = "", appareil: str = "", mots: str = "",
             maximum: int = 20) -> dict:
    """Passe vos annonces en ligne en revue (filtre marque / pièce / appareil / mots) : où êtes-vous trop cher ?"""
    maximum = max(1, min(int(maximum or 20), 40))
    lignes = conn.execute("SELECT item_id, titre, prix, quantite, quantite_vendue FROM ebay_annonces "
                          "WHERE statut = 'en_ligne' ORDER BY COALESCE(quantite_vendue, 0) DESC, item_id").fetchall()
    choisies = []
    for l in lignes:
        c = classement.classer(l["titre"])
        if marque and _ascii(marque) not in _ascii(c.get("marque") or ""):
            continue
        if type_piece and _ascii(type_piece) not in _ascii(c.get("type") or ""):
            continue
        if appareil and _ascii(appareil) not in _ascii(c.get("appareil") or ""):
            continue
        if mots and not _correspond(l["titre"], mots):
            continue
        choisies.append(l)
        if len(choisies) >= maximum:
            break
    resultats, erreurs = [], 0
    for l in choisies:
        try:
            res = comparer_annonce(conn, l["item_id"], details=False)
        except ErreurEbay:
            erreurs += 1
            continue
        resultats.append({
            "item_id": l["item_id"], "titre": l["titre"], "mon_prix": res["mon_prix"], "recherche": res["mots"],
            "concurrents": res["nombre"], "place": res["place"],
            "moins_cher": ({k: res["moins_cher"][k] for k in ("vendeur", "total", "url")}
                           if res["moins_cher"] else None),
            "mediane": res["mediane"], "conseil": res["conseil"]})
    trop_chers = [x for x in resultats if x["place"] and x["place"] > 1]
    trop_chers.sort(key=lambda x: (x["mon_prix"] or 0) - ((x["moins_cher"] or {}).get("total") or 0), reverse=True)
    return {"analysees": len(resultats), "erreurs": erreurs, "trop_chers": trop_chers,
            "les_moins_chers": [x for x in resultats if x["place"] == 1],
            "sans_concurrent": [x for x in resultats if not x["concurrents"]]}


def vider_cache() -> None:
    with _verrou:
        _cache.clear()
