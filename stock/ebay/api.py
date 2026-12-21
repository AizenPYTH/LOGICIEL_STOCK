"""Appels eBay de haut niveau : catégories, caractéristiques, états, photos, publication.

Les requêtes reprennent celles d'EBAY MANAGER (taxonomy.ts, inventory.ts,
pictures.ts) : mêmes chemins, mêmes corps, mêmes codes d'erreur tolérés.
"""

from __future__ import annotations

import re
import uuid

from . import client
from .client import ErreurEbay

_arbres: dict[str, str] = {}


# --------------------------------------------------------------------------
# Taxonomy (jeton « application »)
# --------------------------------------------------------------------------

def arbre(environnement: str, jeton_app: str) -> str:
    if environnement not in _arbres:
        d = client.rest(environnement, jeton_app, "GET", "/commerce/taxonomy/v1/get_default_category_tree_id",
                        params={"marketplace_id": client.MARKETPLACE})
        _arbres[environnement] = str(d.get("categoryTreeId") or "71")
    return _arbres[environnement]


def suggestions(environnement: str, jeton_app: str, texte: str) -> list[dict]:
    q = (texte or "").strip()[:350]
    if len(q) < 2:
        return []
    d = client.rest(environnement, jeton_app, "GET",
                    f"/commerce/taxonomy/v1/category_tree/{arbre(environnement, jeton_app)}/get_category_suggestions",
                    params={"q": q})
    resultat = []
    for s in d.get("categorySuggestions") or []:
        cat = s.get("category") or {}
        ancetres = [a.get("categoryName") for a in reversed(s.get("categoryTreeNodeAncestors") or []) if a.get("categoryName")]
        resultat.append({"id": str(cat.get("categoryId")), "nom": cat.get("categoryName"),
                         "chemin": " › ".join(ancetres + [cat.get("categoryName") or ""])})
    return resultat


def aspects(environnement: str, jeton_app: str, categorie_id: str) -> list[dict]:
    d = client.rest(environnement, jeton_app, "GET",
                    f"/commerce/taxonomy/v1/category_tree/{arbre(environnement, jeton_app)}/get_item_aspects_for_category",
                    params={"category_id": categorie_id})
    resultat = []
    for a in d.get("aspects") or []:
        contrainte = a.get("aspectConstraint") or {}
        usage = (contrainte.get("aspectUsage") or "").upper()
        obligatoire = bool(contrainte.get("aspectRequired")) or usage == "REQUIRED"
        resultat.append({
            "nom": a.get("localizedAspectName"),
            "obligatoire": obligatoire,
            "recommande": not obligatoire and usage == "RECOMMENDED",
            "liste_fermee": (contrainte.get("aspectMode") or "") == "SELECTION_ONLY",
            "multiple": (contrainte.get("itemToAspectCardinality") or "SINGLE") == "MULTI",
            "valeurs": [v.get("localizedValue") for v in a.get("aspectValues") or [] if v.get("localizedValue")][:300],
        })
    return resultat


def etats_autorises(environnement: str, jeton_app: str, categorie_id: str) -> list[str]:
    """Identifiants « Trading » des états autorisés (1000, 3000, 7000...) ; [] si inconnu."""
    try:
        d = client.rest(environnement, jeton_app, "GET",
                        f"/sell/metadata/v1/marketplace/{client.MARKETPLACE}/get_item_condition_policies",
                        params={"filter": "categoryIds:{" + str(categorie_id) + "}"})
    except ErreurEbay:
        return []
    politiques = d.get("itemConditionPolicies") or []
    politique = next((x for x in politiques if str(x.get("categoryId")) == str(categorie_id)), None)
    if politique is None and len(politiques) == 1 and not politiques[0].get("categoryId"):
        politique = politiques[0]
    if politique is None:
        return []
    return [str(c.get("conditionId")) for c in politique.get("itemConditions") or [] if c.get("conditionId")]


REPLIS_ETAT = {
    "FOR_PARTS_OR_NOT_WORKING": ("7000",),
    "NEW": ("1000", "1500"),
    "NEW_OTHER": ("1500", "1000"),
}
REPLI_OCCASION = ("3000", "4000", "5000", "6000", "2500")


def etat_pour_categorie(etat: str, autorises: list[str]) -> str:
    """État accepté par la catégorie eBay. Ex. « Claviers de portable », « Cartes mères » : seulement
    « Occasion » (3000), pas « très bon état » (4000) → on envoie l'état d'occasion autorisé le plus proche.
    Jamais d'occasion transformée en neuf, ni de pièce HS en état de marche."""
    from .compte import ETAT_PAR_ID, ETATS
    identifiant = {e: i for e, i, _ in ETATS}.get(etat)
    if not autorises or identifiant in autorises:
        return etat
    for i in REPLIS_ETAT.get(etat, REPLI_OCCASION):
        if i in autorises:
            return ETAT_PAR_ID[i]
    return etat   # aucun état compatible : eBay expliquera


# --------------------------------------------------------------------------
# Photos : hébergement chez eBay (Media API, createImageFromFile)
# --------------------------------------------------------------------------
# L'ancien appel UploadSiteHostedPictures (API Trading) a été arrêté par eBay le
# 30 septembre 2026 : il répond 404. La Media API le remplace.

COTE_MAX_PHOTO = 1600


def jpeg_pour_ebay(contenu: bytes) -> bytes:
    """Photo prête pour eBay : JPEG, bien orientée, au plus 1600 px de côté.

    Une photo déjà conforme est envoyée telle quelle (pas de perte de qualité) ;
    un fichier illisible par Pillow est envoyé tel quel et eBay jugera.
    """
    try:
        import io
        from PIL import Image, ImageOps
        with Image.open(io.BytesIO(contenu)) as image:
            orientation = image.getexif().get(0x0112, 1)
            if (image.format == "JPEG" and orientation in (0, 1)
                    and max(image.size) <= COTE_MAX_PHOTO and image.mode in ("RGB", "L")):
                return contenu
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((COTE_MAX_PHOTO, COTE_MAX_PHOTO))
            sortie = io.BytesIO()
            image.save(sortie, "JPEG", quality=92, optimize=True)
            return sortie.getvalue()
    except Exception:   # noqa: BLE001 — Pillow absent ou fichier non image : envoi brut
        return contenu


def televerser_photo(environnement: str, jeton_acces: str, contenu: bytes, nom: str) -> str:
    """Envoie une photo chez eBay et renvoie son adresse https (i.ebayimg.com)."""
    frontiere = "----LogicielStock" + uuid.uuid4().hex
    nom_simple = re.sub(r"[^A-Za-z0-9._-]+", "_", nom.rsplit(".", 1)[0])[:80] or "photo"
    corps = b"".join([
        f'--{frontiere}\r\nContent-Disposition: form-data; name="image"; filename="{nom_simple}.jpg"\r\n'
        "Content-Type: image/jpeg\r\n\r\n".encode("ascii"),
        jpeg_pour_ebay(contenu),
        f"\r\n--{frontiere}--\r\n".encode("ascii"),
    ])
    donnees = client.media_image(environnement, jeton_acces, corps, f"multipart/form-data; boundary={frontiere}")
    return donnees["imageUrl"]


# --------------------------------------------------------------------------
# Inventory : article, offre, publication
# --------------------------------------------------------------------------

def _offres(env, jeton_acces, sku) -> list[dict]:
    try:
        d = client.rest(env, jeton_acces, "GET", "/sell/inventory/v1/offer",
                        params={"sku": sku, "marketplace_id": client.MARKETPLACE, "limit": 25})
    except ErreurEbay as exc:
        if exc.statut == 404 or client.est_offre_indisponible(exc):
            return []
        raise
    return d.get("offers") or []


LIMITE_DESCRIPTION_ARTICLE = 4000   # product.description de l'Inventory API (l'annonce, elle, prend tout le HTML)


def description_article(html_desc: str) -> str:
    """Texte de la fiche article eBay : la description sans mise en page, 4000 caractères au plus.
    La description HTML complète part dans l'offre (listingDescription), c'est elle que voit l'acheteur."""
    import html as _html
    texte = re.sub(r"(?is)<(style|script)[^>]*>.*?</\1>", " ", html_desc or "")
    texte = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d|table)>", "\n", texte)
    texte = _html.unescape(re.sub(r"<[^>]+>", " ", texte))
    texte = "\n".join(" ".join(l.split()) for l in texte.splitlines())
    texte = re.sub(r"\n{2,}", "\n", texte).strip()
    if len(texte) > LIMITE_DESCRIPTION_ARTICLE:
        texte = texte[:LIMITE_DESCRIPTION_ARTICLE - 1].rsplit(" ", 1)[0] + "…"
    return texte or "Pièce détachée d'occasion."


def corps_article(a: dict) -> dict:
    produit = {
        "title": a["titre"],
        "description": description_article(a["description"]),
        "imageUrls": [u for u in a["photos"] if u.startswith("https://")][:24],
        "aspects": a.get("aspects") or {},
        # eBay.fr exige un EAN : pour une pièce d'occasion, « Non applicable » (comme EBAY MANAGER).
        "ean": [a.get("ean") or "Non applicable"],
    }
    # Jamais de product.mpn : déclenche la validation Marque/MPN côté eBay (cf. EBAY MANAGER).
    return {
        "product": produit,
        "condition": a["etat"],
        "availability": {"shipToLocationAvailability": {"quantity": int(a.get("quantite") or 1)}},
    }


def corps_offre(a: dict, r: dict) -> dict:
    corps = {
        "sku": a["sku"],
        "marketplaceId": client.MARKETPLACE,
        "format": "FIXED_PRICE",
        "availableQuantity": int(a.get("quantite") or 1),
        "pricingSummary": {"price": {"value": f"{float(a['prix']):.2f}", "currency": "EUR"}},
        "categoryId": str(a["categorie_id"]),
        "merchantLocationKey": r["ebay_emplacement"],
        "listingDuration": "GTC",
        "listingDescription": a["description"],
        "listingPolicies": {
            "fulfillmentPolicyId": r["ebay_politique_livraison"],
            "paymentPolicyId": r["ebay_politique_paiement"],
            "returnPolicyId": r["ebay_politique_retour"],
        },
    }
    tva = (r.get("ebay_tva") or "").replace(",", ".").strip()
    if tva:
        corps["tax"] = {"vatPercentage": float(tva)}
    return corps


ETATS_OCCASION_DETAILLES = ("USED_VERY_GOOD", "USED_GOOD", "USED_ACCEPTABLE")


def est_refus_etat(exc: Exception) -> bool:
    texte = str(exc).upper()
    return "CONDITION" in texte or "25021" in texte or "CODE D'ÉTAT" in texte


def publier(environnement: str, jeton_acces: str, a: dict, r: dict) -> dict:
    """Crée/met à jour l'article et son offre puis publie. Renvoie offre_id et annonce_id.

    Filet de sécurité : si eBay refuse un état d'occasion détaillé (« très bon état » 4000…) pour la
    catégorie, on republie aussitôt en « Occasion » (3000), accepté par toutes les catégories de pièces.
    Jamais transformé en neuf ni en « pour pièces »."""
    try:
        return _publier(environnement, jeton_acces, a, r)
    except ErreurEbay as exc:
        if not (est_refus_etat(exc) and a.get("etat") in ETATS_OCCASION_DETAILLES):
            raise
        a["etat_refuse"] = a["etat"]
        a["etat"] = "USED_EXCELLENT"
        return _publier(environnement, jeton_acces, a, r)


def _publier(environnement: str, jeton_acces: str, a: dict, r: dict) -> dict:
    sku = a["sku"]
    client.rest(environnement, jeton_acces, "PUT", f"/sell/inventory/v1/inventory_item/{sku}", corps_article(a))
    offre = corps_offre(a, r)
    existantes = _offres(environnement, jeton_acces, sku)
    en_ligne = next((o for o in existantes if (o.get("listing") or {}).get("listingId")
                     and (o.get("listing") or {}).get("listingStatus", "ACTIVE") in ("ACTIVE", "")), None)
    if en_ligne:
        # Déjà en ligne : on met l'offre à jour, eBay répercute sur l'annonce.
        client.rest(environnement, jeton_acces, "PUT", f"/sell/inventory/v1/offer/{en_ligne['offerId']}", offre)
        return {"offre_id": en_ligne["offerId"], "annonce_id": en_ligne["listing"]["listingId"], "deja": True}
    brouillon = next((o for o in existantes if o.get("offerId") and not (o.get("listing") or {}).get("listingId")), None)
    if brouillon:
        client.rest(environnement, jeton_acces, "PUT", f"/sell/inventory/v1/offer/{brouillon['offerId']}", offre)
        offre_id = brouillon["offerId"]
    else:
        try:
            offre_id = client.rest(environnement, jeton_acces, "POST", "/sell/inventory/v1/offer", offre).get("offerId")
        except ErreurEbay as exc:
            if not client.est_deja_existante(exc):
                raise
            reprise = _offres(environnement, jeton_acces, sku)
            if not reprise:
                raise
            offre_id = reprise[0]["offerId"]
            client.rest(environnement, jeton_acces, "PUT", f"/sell/inventory/v1/offer/{offre_id}", offre)
    if not offre_id:
        raise ErreurEbay("eBay n'a pas renvoyé de numéro d'offre.")
    d = client.rest(environnement, jeton_acces, "POST", f"/sell/inventory/v1/offer/{offre_id}/publish", {})
    if not d.get("listingId"):
        raise ErreurEbay("eBay n'a pas renvoyé de numéro d'annonce.")
    return {"offre_id": offre_id, "annonce_id": str(d["listingId"]), "deja": False}


def retirer(environnement: str, jeton_acces: str, offre_id: str) -> None:
    """Termine l'annonce (l'offre reste chez eBay et pourra être republiée)."""
    try:
        client.rest(environnement, jeton_acces, "POST", f"/sell/inventory/v1/offer/{offre_id}/withdraw", {})
    except ErreurEbay as exc:
        if client.est_offre_indisponible(exc) or "not published" in str(exc).lower():
            return
        raise


def mettre_a_jour_quantites(environnement: str, jeton_acces: str, demandes: list[dict]) -> list[dict]:
    """Change la quantité de plusieurs annonces en ligne (25 par appel, bulk_update_price_quantity).

    demandes : [{"sku": "PR-00012", "offre_id": "…", "quantite": 4}]
    Renvoie [{"sku", "ok", "message"}] dans le même ordre.
    """
    resultats: list[dict] = []
    for i in range(0, len(demandes), 25):
        paquet = demandes[i:i + 25]
        corps = {"requests": [{
            "sku": d["sku"],
            "shipToLocationAvailability": {"quantity": int(d["quantite"])},
            "offers": [{"offerId": d["offre_id"], "availableQuantity": int(d["quantite"])}] if d.get("offre_id") else [],
        } for d in paquet]}
        reponse = client.rest(environnement, jeton_acces, "POST", "/sell/inventory/v1/bulk_update_price_quantity", corps)
        par_sku = {}
        for r in reponse.get("responses") or []:
            erreurs = r.get("errors") or []
            statut = int(r.get("statusCode") or (400 if erreurs else 200))
            message = "; ".join(e.get("longMessage") or e.get("message") or "" for e in erreurs)
            if r.get("sku"):
                par_sku.setdefault(r["sku"], (statut < 300 and not erreurs, message))
        for d in paquet:
            ok, message = par_sku.get(d["sku"], (True, ""))
            resultats.append({"sku": d["sku"], "ok": ok, "message": message})
    return resultats
