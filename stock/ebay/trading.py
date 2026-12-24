"""Publication par l'API Trading d'eBay (AddFixedPriceItem) pour les annonces à SKU personnalisé.

Pourquoi : avec l'API Inventory, le SKU est la clé de l'article (un seul article par SKU). Le vendeur
utilise le SKU comme NOM DU BAC (« X-01 ») et plusieurs annonces doivent pouvoir l'afficher tel quel,
comme celles créées dans le Seller Hub. Avec l'API Trading, le SKU n'est qu'une étiquette : il peut
être identique sur plusieurs annonces. L'annonce est alors suivie par son n° (ItemID).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

from . import client
from .client import ErreurEbay

NS = "{urn:ebay:apis:eBLBaseComponents}"
ID_ETAT = {"NEW": "1000", "NEW_OTHER": "1500", "SELLER_REFURBISHED": "2500", "USED_EXCELLENT": "3000",
           "USED_VERY_GOOD": "4000", "USED_GOOD": "5000", "USED_ACCEPTABLE": "6000",
           "FOR_PARTS_OR_NOT_WORKING": "7000"}
EAN_NON_APPLICABLE = "Non applicable"


def _x(valeur) -> str:
    return escape(str(valeur if valeur is not None else ""))


def _cdata(texte: str) -> str:
    return "<![CDATA[" + (texte or "").replace("]]>", "]]]]><![CDATA[>") + "]]>"


def _t(el, chemin):
    if el is None:
        return ""
    trouve = el.find("/".join(NS + p for p in chemin.split("/")))
    return (trouve.text or "").strip() if trouve is not None and trouve.text else ""


def _appel(environnement, jeton, nom, interieur: str):
    corps = (f'<?xml version="1.0" encoding="utf-8"?><{nom}Request xmlns="urn:ebay:apis:eBLBaseComponents">'
             f"<ErrorLanguage>fr_FR</ErrorLanguage><WarningLevel>High</WarningLevel>{interieur}</{nom}Request>")
    brut = client.trading(environnement, jeton, nom, corps.encode("utf-8"), "text/xml")
    try:
        racine = ET.fromstring(brut)
    except ET.ParseError as exc:
        raise ErreurEbay(f"eBay : réponse illisible ({nom}).") from exc
    if _t(racine, "Ack") not in ("Success", "Warning"):
        erreurs = [e for e in racine.iter(NS + "Errors") if _t(e, "SeverityCode") != "Warning"] or \
            list(racine.iter(NS + "Errors"))
        textes = []
        for e in erreurs:
            texte = _t(e, "LongMessage") or _t(e, "ShortMessage")
            code = _t(e, "ErrorCode")
            params = [(p.text or "").strip() for p in e.iter(NS + "Value")]
            textes.append(texte + (f" ({', '.join([code] + params)})" if code else ""))
        raise ErreurEbay("eBay : " + (" | ".join(t for t in textes if t) or "annonce refusée"))
    return racine


def adresse_expedition(environnement, jeton, cle: str) -> dict:
    """Code postal, ville et pays de l'emplacement d'expédition choisi (Paramètres → eBay)."""
    try:
        d = client.rest(environnement, jeton, "GET", f"/sell/inventory/v1/location/{cle}")
    except ErreurEbay:
        d = {}
    adresse = (d.get("location") or {}).get("address") or {}
    return {"code_postal": adresse.get("postalCode") or "", "ville": adresse.get("city") or "",
            "pays": adresse.get("country") or "FR"}


def _article(a: dict, r: dict, adresse: dict, item_id: str | None = None) -> str:
    specs = "".join(
        "<NameValueList><Name>" + _x(nom) + "</Name>" + "".join(f"<Value>{_x(v)}</Value>" for v in valeurs if v)
        + "</NameValueList>"
        for nom, valeurs in (a.get("aspects") or {}).items() if valeurs)
    photos = "".join(f"<PictureURL>{_x(u)}</PictureURL>" for u in a.get("photos") or [] if str(u).startswith("https://"))
    tva = (r.get("ebay_tva") or "").replace(",", ".").strip()
    morceaux = [
        f"<ItemID>{_x(item_id)}</ItemID>" if item_id else "",
        f"<Title>{_x(a['titre'])}</Title>",
        f"<Description>{_cdata(a['description'])}</Description>",
        f"<SKU>{_x(a['sku'])}</SKU>",
        f"<StartPrice currencyID=\"EUR\">{float(a['prix']):.2f}</StartPrice>",
        f"<Quantity>{int(a.get('quantite') or 1)}</Quantity>",
        f"<ConditionID>{ID_ETAT.get(a.get('etat') or '', '3000')}</ConditionID>",
        # Comme les anciennes annonces : « testé et fonctionnel » sous l'état Occasion (jamais pour « pour pièces »).
        "<ConditionDescription>Pièce testée et fonctionnelle. Voir photos.</ConditionDescription>"
        if ID_ETAT.get(a.get('etat') or '', '3000') == "3000" else "",
        f"<ItemSpecifics>{specs}</ItemSpecifics>" if specs else "",
        f"<PictureDetails>{photos}</PictureDetails>" if photos else "",
        f"<ProductListingDetails><EAN>{_x(a.get('ean') or EAN_NON_APPLICABLE)}</EAN></ProductListingDetails>",
        f"<VATDetails><VATPercent>{_x(tva)}</VATPercent></VATDetails>" if tva else "",
    ]
    if not item_id:
        morceaux += [
            f"<PrimaryCategory><CategoryID>{_x(a['categorie_id'])}</CategoryID></PrimaryCategory>",
            "<ListingType>FixedPriceItem</ListingType><ListingDuration>GTC</ListingDuration>",
            "<Site>France</Site><Currency>EUR</Currency>",
            f"<Country>{_x(adresse.get('pays') or 'FR')}</Country>",
            f"<PostalCode>{_x(adresse.get('code_postal'))}</PostalCode>" if adresse.get("code_postal") else "",
            f"<Location>{_x(adresse.get('ville') or 'France')}</Location>",
            "<SellerProfiles>"
            f"<SellerShippingProfile><ShippingProfileID>{_x(r['ebay_politique_livraison'])}</ShippingProfileID></SellerShippingProfile>"
            f"<SellerReturnProfile><ReturnProfileID>{_x(r['ebay_politique_retour'])}</ReturnProfileID></SellerReturnProfile>"
            f"<SellerPaymentProfile><PaymentProfileID>{_x(r['ebay_politique_paiement'])}</PaymentProfileID></SellerPaymentProfile>"
            "</SellerProfiles>",
        ]
    return "<Item>" + "".join(morceaux) + "</Item>"


def est_refus_etat(exc: Exception) -> bool:
    texte = str(exc).upper()
    return "CONDITION" in texte or "ÉTAT" in texte or "21917" in texte


def publier(environnement: str, jeton: str, a: dict, r: dict, item_id: str | None = None) -> dict:
    """Met en ligne (AddFixedPriceItem) ou met à jour l'annonce déjà en ligne (ReviseFixedPriceItem).
    Le SKU part tel quel : plusieurs annonces peuvent avoir le même. État d'occasion détaillé refusé
    par la catégorie : republié aussitôt en « Occasion » (3000)."""
    adresse = adresse_expedition(environnement, jeton, r.get("ebay_emplacement") or "") if not item_id else {}
    appel = "ReviseFixedPriceItem" if item_id else "AddFixedPriceItem"
    try:
        racine = _appel(environnement, jeton, appel, _article(a, r, adresse, item_id))
    except ErreurEbay as exc:
        if not (est_refus_etat(exc) and a.get("etat") in ("USED_VERY_GOOD", "USED_GOOD", "USED_ACCEPTABLE")):
            raise
        a["etat_refuse"], a["etat"] = a["etat"], "USED_EXCELLENT"
        racine = _appel(environnement, jeton, appel, _article(a, r, adresse, item_id))
    nouvel_id = _t(racine, "ItemID") or item_id
    if not nouvel_id:
        raise ErreurEbay("eBay n'a pas renvoyé de numéro d'annonce.")
    return {"offre_id": None, "annonce_id": nouvel_id, "deja": bool(item_id)}


def retirer(environnement: str, jeton: str, item_id: str) -> None:
    try:
        _appel(environnement, jeton, "EndFixedPriceItem",
               f"<ItemID>{_x(item_id)}</ItemID><EndingReason>NotAvailable</EndingReason>")
    except ErreurEbay as exc:
        if not re.search(r"already|déjà|ended|terminée", str(exc), re.I):
            raise


def _refus_quantite_zero(exc: Exception) -> bool:
    return bool(re.search(r"quantit|out of stock|rupture|21916|515\b", str(exc), re.I))


def mettre_a_jour_quantites(environnement: str, jeton: str, demandes: list[dict]) -> list[dict]:
    """demandes : [{"item_id", "sku", "quantite"}] — ReviseInventoryStatus, 4 annonces par appel.

    Quantité 0 (tout vendu ou sorti) : eBay la refuse si l'option « rupture de stock » n'est pas activée
    sur le compte. L'annonce est alors terminée (résultat "termine") plutôt que de rester en ligne
    avec une pièce qui n'existe plus."""
    resultats = {}
    positifs = [d for d in demandes if int(d["quantite"]) > 0]
    for i in range(0, len(positifs), 4):
        lot = positifs[i:i + 4]
        blocs = "".join(f"<InventoryStatus><ItemID>{_x(d['item_id'])}</ItemID>"
                        f"<Quantity>{int(d['quantite'])}</Quantity></InventoryStatus>" for d in lot)
        try:
            _appel(environnement, jeton, "ReviseInventoryStatus", blocs)
            resultats.update({id(d): {"sku": d["sku"], "ok": True, "message": ""} for d in lot})
        except ErreurEbay as exc:
            resultats.update({id(d): {"sku": d["sku"], "ok": False, "message": str(exc)} for d in lot})
    for d in demandes:
        if int(d["quantite"]) > 0:
            continue
        try:
            _appel(environnement, jeton, "ReviseInventoryStatus",
                   f"<InventoryStatus><ItemID>{_x(d['item_id'])}</ItemID><Quantity>0</Quantity></InventoryStatus>")
            resultats[id(d)] = {"sku": d["sku"], "ok": True, "message": ""}
        except ErreurEbay as exc:
            if not _refus_quantite_zero(exc):
                resultats[id(d)] = {"sku": d["sku"], "ok": False, "message": str(exc)}
                continue
            try:
                retirer(environnement, jeton, d["item_id"])
                resultats[id(d)] = {"sku": d["sku"], "ok": True, "message": "", "termine": True}
            except ErreurEbay as exc2:
                resultats[id(d)] = {"sku": d["sku"], "ok": False, "message": str(exc2)}
    return [resultats[id(d)] for d in demandes]
