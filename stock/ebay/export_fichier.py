"""Fichier d'annonces pour un autre compte eBay, sans rien connecter.

SNOWOLF lit les annonces (avec le compte du logiciel), puis écrit un zip :
- un CSV par catégorie, au format du modèle officiel eBay France (Seller Hub → Rapports → Importations),
- les photos en grand (facultatif), au cas où,
- un LISEZ-MOI.
Le propriétaire de l'autre compte importe le CSV depuis son navigateur : aucun compte n'est relié à l'autre.
"""
from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from datetime import datetime
from pathlib import Path

from . import client

ENTETE_INFO = ["Info", "Version=1.0.0", "Template=fx_category_template_EBAY_FR"]
ACTION = "*Action(SiteID=France|Country=FR|Currency=EUR|Version=1193|CC=UTF-8)"
AVANT_ASPECTS = [ACTION, "CustomLabel", "*Category", "StoreCategory", "*Title", "Subtitle", "Relationship",
                 "RelationshipDetails", "ScheduleTime", "*ConditionID", "ConditionDescription", "VAT%"]
APRES_ASPECTS = [
    "PicURL", "GalleryType", "VideoID", "*Description", "*Format", "*Duration", "*StartPrice", "BuyItNowPrice",
    "BestOfferEnabled", "BestOfferAutoAcceptPrice", "MinimumBestOfferPrice", "*Quantity", "ImmediatePayRequired",
    "*Location", "PostalCode", "ShippingType", "ShippingService-1:Option", "ShippingService-1:Cost",
    "ShippingService-2:Option", "ShippingService-2:Cost", "*DispatchTimeMax", "PromotionalShippingDiscount",
    "ShippingDiscountProfileID", "DomesticRateTable", "*ReturnsAcceptedOption", "ReturnsWithinOption",
    "RefundOption", "ShippingCostPaidByOption", "AdditionalDetails", "ShippingProfileName", "ReturnProfileName",
    "PaymentProfileName"]
MAX_PHOTOS = 24


def _cellule(v) -> str:
    s = "" if v is None else str(v)
    s = s.replace("\r", " ").replace("\n", " ")
    if any(c in s for c in ';"') or s != s.strip():
        s = '"' + s.replace('"', '""') + '"'
    return s


def _ligne(valeurs) -> str:
    return ";".join(_cellule(v) for v in valeurs)


def _nom_fichier(texte: str) -> str:
    t = unicodedata.normalize("NFKD", texte or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "-", t).strip("-")[:40] or "categorie"


def csv_categorie(annonces: list[dict], reglages: dict) -> str:
    """Un CSV au format du modèle eBay France pour des annonces d'une même catégorie."""
    aspects: list[str] = []
    for a in annonces:
        for nom in (a.get("aspects") or {}):
            if nom not in aspects:
                aspects.append(nom)
    colonnes = AVANT_ASPECTS + [f"C:{n}" for n in aspects] + APRES_ASPECTS
    lignes = [_ligne(ENTETE_INFO), _ligne(colonnes)]
    livraison, retour, paiement = (reglages.get(k, "").strip() for k in ("livraison", "retour", "paiement"))
    for a in annonces:
        v = dict.fromkeys(colonnes, "")
        v[ACTION] = "Add"
        v["CustomLabel"] = a.get("sku") or ""
        v["*Category"] = a.get("categorie_id") or ""
        v["*Title"] = (a.get("titre") or "")[:80]
        v["*ConditionID"] = a.get("etat_id") or ""
        v["ConditionDescription"] = a.get("etat_description") or ""
        for nom, valeurs in (a.get("aspects") or {}).items():
            v[f"C:{nom}"] = "|".join(valeurs)
        v["PicURL"] = "|".join((a.get("photos") or [])[:MAX_PHOTOS])
        v["*Description"] = a.get("description") or a.get("titre") or ""
        v["*Format"] = "FixedPrice"
        v["*Duration"] = "GTC"
        v["*StartPrice"] = a.get("prix") or ""
        v["*Quantity"] = a.get("quantite") or 1
        v["*Location"] = reglages.get("ville", "")
        v["PostalCode"] = reglages.get("code_postal", "")
        v["ShippingProfileName"], v["ReturnProfileName"], v["PaymentProfileName"] = livraison, retour, paiement
        if not livraison:
            v["*DispatchTimeMax"] = reglages.get("delai") or "2"
        if not retour:
            v["*ReturnsAcceptedOption"] = "ReturnsAccepted"
            v["ReturnsWithinOption"] = "Days_30"
            v["ShippingCostPaidByOption"] = "Buyer"
        lignes.append(_ligne(v[c] for c in colonnes))
    return "\ufeff" + "\r\n".join(lignes) + "\r\n"


LISEZ_MOI = """ANNONCES À IMPORTER SUR VOTRE COMPTE EBAY
=========================================

{nombre} annonce(s), {fichiers} fichier(s) CSV (un par catégorie eBay).
Préparé le {date} avec SNOWOLF. Aucun compte n'a été relié au vôtre : ce sont de simples fichiers.

COMMENT FAIRE (5 minutes, depuis un navigateur)
1. Ouvrez ebay.fr, connectez-vous à VOTRE compte.
2. Allez dans Seller Hub → Rapports → Importations (ou : https://www.ebay.fr/sh/reports/uploads).
3. Cliquez « Importer un modèle » (ou « Importer »), choisissez un fichier annonces-....csv, validez.
4. Recommencez pour chaque fichier CSV de ce dossier.
5. Après quelques minutes, eBay donne un « rapport de résultats » à télécharger dans la même page :
   il dit, ligne par ligne, quelles annonces sont en ligne et pourquoi une autre a été refusée.

CONDITIONS DE VENTE (expédition, retours, paiement)
{politiques}

PHOTOS
Les photos sont indiquées par lien : eBay les recopie sur votre compte pendant l'import.
{photos}

RÈGLE EBAY
Un même objet ne doit pas être en vente sur deux comptes en même temps.
"""


def construire_zip(lot: dict, reglages: dict, telecharger=None, progres=None) -> tuple[bytes, int]:
    """Renvoie (contenu du zip, nombre d'annonces). `telecharger(url) -> bytes` pour joindre les photos."""
    choisies = [a for a in lot.get("annonces") or [] if a.get("choisie") and not a.get("erreur")]
    par_categorie: dict[str, list[dict]] = {}
    for a in choisies:
        par_categorie.setdefault(a.get("categorie_id") or "0", []).append(a)
    tampon = io.BytesIO()
    manquees = 0
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        for cat, annonces in par_categorie.items():
            nom = _nom_fichier(annonces[0].get("categorie_nom") or "")
            z.writestr(f"annonces-{cat}-{nom}.csv", csv_categorie(annonces, reglages).encode("utf-8"))
        if telecharger:
            total = sum(len((a.get("photos") or [])[:MAX_PHOTOS]) for a in choisies)
            faites = 0
            for a in choisies:
                for i, url in enumerate((a.get("photos") or [])[:MAX_PHOTOS], 1):
                    faites += 1
                    if progres and (faites % 5 == 0 or faites == total):
                        progres(faites, total)
                    try:
                        z.writestr(f"photos/{a['item_id']}/{i:02d}.jpg", telecharger(url),
                                   compress_type=zipfile.ZIP_STORED)
                    except Exception:  # noqa: BLE001 - une photo manquante ne bloque pas le fichier
                        manquees += 1
        noms = [reglages.get(k, "").strip() for k in ("livraison", "retour", "paiement")]
        if all(noms):
            politiques = (f"Le fichier utilise vos conditions nommées : expédition « {noms[0]} », retours « {noms[1]} »,"
                          f" paiement « {noms[2]} ». Si eBay ne les trouve pas, vérifiez l'orthographe exacte\n"
                          "dans Compte → Préférences d'entreprise → Conditions de vente.")
        else:
            politiques = ("Certaines conditions ne sont pas indiquées dans le fichier : eBay prendra vos conditions par\n"
                          "défaut, ou refusera l'annonce en le disant dans le rapport. Vous pouvez ensuite les choisir\n"
                          "en modification groupée (Seller Hub → Annonces → cocher → Modifier).")
        photos = ("Le dossier photos/ contient aussi chaque photo en grand (photos/<numéro d'annonce>/), au cas où."
                  if telecharger else "Si une photo manque après l'import, ajoutez-la en modifiant l'annonce.")
        if manquees:
            photos += f"\n({manquees} photo(s) n'ont pas pu être jointes au dossier ; leur lien reste dans le CSV.)"
        z.writestr("LISEZ-MOI.txt", LISEZ_MOI.format(
            nombre=len(choisies), fichiers=len(par_categorie), date=datetime.now().strftime("%d/%m/%Y %H:%M"),
            politiques=politiques, photos=photos).replace("\n", "\r\n").encode("utf-8"))
    return tampon.getvalue(), len(choisies)


def telecharger_photo(url: str) -> bytes:
    statut, brut = client.envoyer("GET", url, {"User-Agent": "Mozilla/5.0", "Accept": "image/*"}, delai=30.0)
    if statut >= 400 or not brut:
        raise client.ErreurEbay(f"photo illisible ({statut})")
    return brut
