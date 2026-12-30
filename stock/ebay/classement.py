"""Classement automatique des annonces eBay d'après leur titre : marque, appareil, type de pièce, qualité.

Pensé pour des pièces détachées de téléphones, tablettes, MacBook, consoles et TV : « Ecran Complet
Incell Galaxy A15 4G/5G » → Samsung · Téléphone · Écran · Compatible. Rien n'est enregistré : le
classement est recalculé à chaque affichage, il suit donc les titres modifiés.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache


def _simple(texte: str) -> str:
    t = unicodedata.normalize("NFD", texte or "").encode("ascii", "ignore").decode("ascii")
    return " " + re.sub(r"[^a-z0-9+]+", " ", t.lower()) + " "


def _r(motif: str):
    return re.compile(motif)


# (marque, motif) — dans l'ordre : le premier qui correspond gagne.
MARQUES = [
    ("Apple", _r(r" (iphone|ipad|macbook|imac|mac mini|mac pro|apple|airpods|ipod|isight|magsafe|a1[0-9]{3}|a2[0-9]{3}|a3[0-9]{3}|661 [0-9]{4,5}) ")),
    ("Samsung", _r(r" (samsung|galaxy|sm [a-z][0-9]{3}) ")),
    ("Xiaomi", _r(r" (xiaomi|redmi|poco|mi [0-9]{1,2}[a-z]?|mi pad|pocophone) ")),
    ("Motorola", _r(r" (motorola|moto [a-z]?[0-9]+|moto e|moto g|edge [0-9]{2}) ")),
    ("Oppo", _r(r" (oppo|find x[0-9]) ")),
    ("OnePlus", _r(r" (oneplus|one plus|nord) ")),
    ("Huawei", _r(r" (huawei|p[0-9]{2} lite|mate [0-9]{2}|nova [0-9]) ")),
    ("Honor", _r(r" (honor) ")),
    ("Google", _r(r" (google|pixel) ")),
    ("Realme", _r(r" (realme) ")),
    ("Vivo", _r(r" (vivo) ")),
    ("Nokia", _r(r" (nokia) ")),
    ("Wiko", _r(r" (wiko) ")),
    ("Sony", _r(r" (sony|xperia|playstation|ps4|ps5) ")),
    ("LG", _r(r" (lg) ")),
    ("Nintendo", _r(r" (nintendo|switch|joy con) ")),
    ("Microsoft", _r(r" (microsoft|surface|xbox) ")),
    ("Lenovo", _r(r" (lenovo|thinkpad) ")),
    ("Asus", _r(r" (asus|rog) ")),
    ("Acer", _r(r" (acer|aspire|nitro) ")),
    ("HP", _r(r" (hp|elitebook|probook|pavilion) ")),
    ("Dell", _r(r" (dell|latitude|xps) ")),
]

APPAREILS = [
    ("MacBook", _r(r" (macbook|retina|a1[2-9][0-9]{2}|a2[0-9]{3}|a3[01][0-9]{2}|661 [0-9]{4,5}) ")),
    ("Mac de bureau", _r(r" (imac|mac mini|mac pro|mac studio) ")),
    ("Tablette", _r(r" (ipad|pad [0-9]|pad|tab [a-z0-9]|tablette|galaxy tab|surface pro) ")),
    ("Console", _r(r" (switch|nintendo|playstation|ps[345]|xbox|joy con|manette) ")),
    ("TV / moniteur", _r(r" (tv|t con|kd [0-9]{2}|television|moniteur|lm[0-9]{3}) ")),
    ("PC portable", _r(r" (aspire|thinkpad|elitebook|probook|pavilion|latitude|xps|vivobook|zenbook|ordinateur portable|laptop|pc portable) ")),
    ("Montre", _r(r" (watch|montre) ")),
    ("Écouteurs", _r(r" (airpods|ecouteur|buds) ")),
]
MARQUES_TELEPHONE = {"Samsung", "Xiaomi", "Motorola", "Oppo", "OnePlus", "Huawei", "Honor", "Google", "Realme",
                     "Vivo", "Nokia", "Wiko", "Sony"}

# Types de pièce : l'ordre compte (« Nappe trackpad » est une nappe, « Carte T-Con … écran 34" » une carte).
TYPES = [
    ("Nappe", _r(r" (nappe|flex|cable lcd|cable ecran|connecteur ecran) ")),
    ("Connecteur de charge", _r(r" (connecteur de charge|port de charge|charging port|dock de charge|connecteur charge|carte de charge|magsafe [0-9] connecteur|connecteur magsafe|prise usb c|port usb c) ")),
    ("Carte mère", _r(r" (carte mere|logic board|motherboard|logicboard) ")),
    ("Carte électronique", _r(r" (t con|tcon|carte antenne|carte wifi|carte son|carte audio|carte usb|carte alimentation|carte d alimentation|carte bouton|carte fille|carte led|board) ")),
    ("Écran", _r(r" (ecrans?|lcd|displays?|screens?|oled|amoled|dalle|vitre tactile|tactile|retina display|bloc ecran) ")),
    ("Batterie", _r(r" (batteries?|battery|accus?) ")),
    ("Caméra", _r(r" (cameras?|webcams?|isight|objectif|lentille camera) ")),
    ("Haut-parleur / micro", _r(r" (haut parleur|hautparleur|haut parleurs|speaker|buzzer|ecouteur interne|micro|microphone) ")),
    ("Clavier / top case", _r(r" (clavier|keyboard|top case|topcase|repose poignet) ")),
    ("Trackpad", _r(r" (trackpad|touchpad|pave tactile) ")),
    ("Ventilateur / dissipateur", _r(r" (ventilateur|fan|dissipateur|radiateur|heatsink) ")),
    ("Antenne", _r(r" (antenne|nfc|wifi|bluetooth) ")),
    ("Chargeur / câble", _r(r" (chargeur|adaptateur secteur|alimentation|cable usb|cable de charge) ")),
    ("Stockage / RAM", _r(r" (ssd|disque dur|hdd|nvme|ram|memoire) ")),
    ("Châssis / coque", _r(r" (chassis|coque|boitier|cache batterie|vitre arriere|back cover|cadre|bottom case|capot) ")),
    ("Bouton / Touch ID", _r(r" (touch id|face id|bouton|nappe power|power button) ")),
]

QUALITES = [
    ("Original", _r(r" (original|originale|oem|genuine|d origine|origine apple|apple original) ")),
    ("Reconditionné", _r(r" (reconditionnee?s?|relife|refurbished|refurb|service pack) ")),
    ("Compatible", _r(r" (compatible|incell|tft|aftermarket|replacement|remplacement|copie|generique) ")),
]

GRADES = _r(r" grade ([abcde]) ")


@lru_cache(maxsize=20000)
def classer(titre: str) -> dict:
    t = _simple(titre)
    marque = next((m for m, motif in MARQUES if motif.search(t)), "Autre")
    appareil = next((a for a, motif in APPAREILS if motif.search(t)), None)
    if appareil is None:
        if marque == "Apple" and " iphone " in t:
            appareil = "Téléphone"
        elif marque in MARQUES_TELEPHONE or re.search(r" (iphone|smartphone|telephone|portable [0-9]g|[45]g) ", t):
            appareil = "Téléphone"
        else:
            appareil = "Autre"
    if " iphone " in t:
        appareil = "Téléphone"
    type_piece = next((x for x, motif in TYPES if motif.search(t)), "Autre")
    qualite = next((q for q, motif in QUALITES if motif.search(t)), "Non précisé")
    g = GRADES.search(t)
    return {"marque": marque, "appareil": appareil, "type": type_piece, "qualite": qualite,
            "grade": g.group(1).upper() if g else None}


FILTRES = ("marque", "appareil", "type", "qualite")

TRIS = {
    "recentes": "Plus récentes",
    "anciennes": "Plus anciennes",
    "prix_bas": "Prix croissant",
    "prix_haut": "Prix décroissant",
    "ventes": "Plus vendues",
    "stock": "Plus de stock",
    "titre": "Titre (A → Z)",
}


def _prix(e) -> float:
    try:
        return float(e["prix"] or 0)
    except (TypeError, ValueError):
        return 0.0


def filtrer(lignes: list, choix: dict) -> tuple[list, dict]:
    """Applique les filtres choisis. Renvoie (lignes gardées, compteurs par valeur de filtre).

    Les compteurs d'un filtre tiennent compte de tous les autres filtres (comme sur un site marchand),
    pour qu'on voie tout de suite combien d'annonces chaque choix donnerait."""
    classes = [(e, classer(e["titre"] or "")) for e in lignes]

    def garde(e, cl, sauf=None) -> bool:
        for f in FILTRES:
            if f != sauf and choix.get(f) and cl[f] != choix[f]:
                return False
        if sauf != "grade" and choix.get("grade") and cl["grade"] != choix["grade"]:
            return False
        dispo = (e["quantite"] or 0) - (e["quantite_vendue"] or 0)
        if choix.get("stock") == "epuise" and dispo > 0:
            return False
        if choix.get("stock") == "un" and dispo != 1:
            return False
        if choix.get("stock") == "plusieurs" and dispo < 2:
            return False
        if choix.get("ventes") == "jamais" and (e["quantite_vendue"] or 0) > 0:
            return False
        if choix.get("ventes") == "vendues" and not (e["quantite_vendue"] or 0):
            return False
        p = _prix(e)
        if choix.get("prix_min") is not None and p < choix["prix_min"]:
            return False
        if choix.get("prix_max") is not None and p > choix["prix_max"]:
            return False
        if choix.get("avant_le") and (e["mise_en_ligne_le"] or "9999") > choix["avant_le"]:
            return False
        return True

    compteurs = {f: {} for f in FILTRES + ("grade",)}
    for e, cl in classes:
        for f in compteurs:
            if cl[f] and garde(e, cl, sauf=f):
                compteurs[f][cl[f]] = compteurs[f].get(cl[f], 0) + 1
    gardees = [dict(e) | {"classe": cl} for e, cl in classes if garde(e, cl)]
    tri = choix.get("tri") or "recentes"
    cle = {
        "recentes": lambda e: e.get("mise_en_ligne_le") or e.get("maj_le") or "",
        "anciennes": lambda e: e.get("mise_en_ligne_le") or e.get("maj_le") or "",
        "prix_bas": _prix, "prix_haut": _prix,
        "ventes": lambda e: e.get("quantite_vendue") or 0,
        "stock": lambda e: (e.get("quantite") or 0) - (e.get("quantite_vendue") or 0),
        "titre": lambda e: _simple(e.get("titre") or ""),
    }.get(tri, lambda e: e.get("mise_en_ligne_le") or "")
    gardees.sort(key=cle, reverse=tri in ("recentes", "prix_haut", "ventes", "stock"))
    for f in compteurs:
        compteurs[f] = dict(sorted(compteurs[f].items(), key=lambda kv: (-kv[1], kv[0])))
    return gardees, compteurs
