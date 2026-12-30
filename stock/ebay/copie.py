"""Copier des annonces eBay sur le compte connecté, à partir de leurs liens.

On colle un ou plusieurs liens : une annonce (…/itm/123…), une recherche ou une catégorie
(…/sch/…, …/b/…), la boutique d'un vendeur (…/str/…, …/usr/…). Le logiciel :

1. retrouve les numéros d'annonce (lien direct, recherche eBay Browse, sinon lecture de la page) ;
2. lit chaque annonce chez eBay (Trading GetItem : titre, description, catégorie, état,
   caractéristiques, toutes les photos, quantité, EAN) ;
3. montre un aperçu modifiable (prix, quantité, titre, cases à cocher) ;
4. « Vérifier » : eBay contrôle chaque annonce sans rien publier (VerifyAddFixedPriceItem, frais) ;
5. « Publier » : les photos sont recopiées chez eBay au nom du compte connecté (Media API),
   puis l'annonce est créée (AddFixedPriceItem) avec les conditions de vente choisies.

Le lot en cours est gardé dans un fichier JSON (dossier des données) : il survit à un redémarrage.
Rien n'est publié sans un clic sur « Publier ».
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
import threading
import time
import urllib.parse
import uuid
from pathlib import Path
from xml.etree import ElementTree as ET

from .. import db
from ..services import journaliser, maintenant
from . import client, compte, synchro
from .client import ErreurEbay
from .trading import EAN_NON_APPLICABLE, NS, _appel, _cdata, _t, _x, adresse_expedition

journal = logging.getLogger(__name__)

MAX_ANNONCES = 400
MAX_PHOTOS = 24
PAGES_HTML = 5
OPERATEUR = "Copie d'annonces"

ETATS = {"1000": "Neuf", "1500": "Neuf autre", "1750": "Neuf avec défauts", "2000": "Reconditionné certifié",
         "2010": "Excellent - Reconditionné", "2020": "Très bon - Reconditionné", "2030": "Bon - Reconditionné",
         "2500": "Reconditionné par le vendeur", "2750": "Comme neuf", "3000": "Occasion",
         "4000": "Très bon état", "5000": "Bon état", "6000": "État correct", "7000": "Pour pièces / ne fonctionne pas"}

RE_ITEM = re.compile(r"/itm/(?:[^/?#\"']+/)?(\d{9,15})")
RE_NUMERO = re.compile(r"^\s*(\d{9,15})\s*$")
AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
         "Chrome/131.0 Safari/537.36")


# --------------------------------------------------------------------------
# Lot en cours (fichier JSON)
# --------------------------------------------------------------------------

_verrou = threading.RLock()
_travail = {"actif": False, "arret": False}


def arreter() -> bool:
    """Demande l'arrêt du travail en cours (lecture, vérification, publication) après l'annonce en cours."""
    if not _travail["actif"]:
        return False
    _travail["arret"] = True
    return True


def _chemin(dossier: Path) -> Path:
    return Path(dossier) / "copies" / "lot.json"


def lire_lot(dossier: Path) -> dict | None:
    chemin = _chemin(dossier)
    with _verrou:
        if not chemin.exists():
            return None
        try:
            return json.loads(chemin.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None


def ecrire_lot(dossier: Path, lot: dict | None) -> None:
    chemin = _chemin(dossier)
    with _verrou:
        if lot is None:
            chemin.unlink(missing_ok=True)
            return
        chemin.parent.mkdir(parents=True, exist_ok=True)
        provisoire = chemin.with_suffix(".tmp")
        provisoire.write_text(json.dumps(lot, ensure_ascii=False), encoding="utf-8")
        provisoire.replace(chemin)


def _chemin_historique(dossier: Path) -> Path:
    return _chemin(dossier).parent / "historique.json"


def historique(dossier: Path) -> dict:
    """Annonces déjà copiées : {numéro d'origine: {"le": date, "vers": "fichier" | nom du compte}}."""
    try:
        return json.loads(_chemin_historique(dossier).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def noter_faites(dossier: Path, numeros: list[str], vers: str) -> None:
    h = historique(dossier)
    for n in numeros:
        h[str(n)] = {"le": maintenant()[:16], "vers": vers}
    chemin = _chemin_historique(dossier)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    tmp = chemin.with_suffix(".tmp")
    tmp.write_text(json.dumps(h, ensure_ascii=False), encoding="utf-8")
    tmp.replace(chemin)


def oublier_historique(dossier: Path) -> None:
    try:
        _chemin_historique(dossier).unlink()
    except OSError:
        pass


def retirer_faites(dossier: Path) -> int:
    """Retire du lot les annonces déjà copiées (avant, ou pendant ce lot)."""
    lot = lire_lot(dossier)
    if not lot or lot.get("etat") != "pret":
        return 0
    avant = len(lot["annonces"])
    lot["annonces"] = [a for a in lot["annonces"]
                       if not a.get("deja_fait") and not (a.get("resultat") or {}).get("annonce_id")]
    ecrire_lot(dossier, lot)
    return avant - len(lot["annonces"])


def en_cours() -> bool:
    return bool(_travail["actif"])


# --------------------------------------------------------------------------
# Des liens aux numéros d'annonce
# --------------------------------------------------------------------------

def decouper_liens(texte: str) -> list[str]:
    morceaux = re.split(r"[\s,;]+", texte or "")
    return list(dict.fromkeys(m.strip() for m in morceaux if m.strip()))[:50]


def numero_direct(lien: str) -> str | None:
    """Numéro d'annonce d'un lien …/itm/… (ou d'un numéro collé seul)."""
    m = RE_NUMERO.match(lien) or RE_ITEM.search(lien)
    if m:
        return m.group(1)
    q = urllib.parse.parse_qs(urllib.parse.urlparse(lien).query)
    for cle in ("item", "itemId", "_trkparms_itemid"):
        if q.get(cle) and RE_NUMERO.match(q[cle][0]):
            return q[cle][0]
    return None


def criteres_recherche(lien: str) -> dict:
    """Ce qu'un lien de recherche / catégorie / vendeur demande : mots, catégorie, vendeur."""
    u = urllib.parse.urlparse(lien)
    q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items() if v}
    chemin = u.path
    categorie = q.get("_sacat") if q.get("_sacat") not in (None, "", "0") else None
    m = re.search(r"/sch/(\d+)/", chemin) or re.search(r"/b/[^/]+/(\d+)(?:/|$)", chemin)
    if m and not categorie:
        categorie = m.group(1)
    vendeur = q.get("_ssn") or q.get("_sasl")
    m = re.search(r"/usr/([^/?#]+)", chemin)
    if m and not vendeur:
        vendeur = urllib.parse.unquote(m.group(1))
    def entier(cle):
        try:
            return max(1, int(q.get(cle) or 0)) if q.get(cle) else None
        except ValueError:
            return None
    etats = [x for x in re.split(r"[|,]", q.get("LH_ItemCondition") or "") if x.isdigit()]
    return {"mots": (q.get("_nkw") or "").strip(), "categorie": categorie, "vendeur": vendeur,
            "boutique": bool(re.search(r"/str/", chemin)), "store_cat": q.get("store_cat"),
            "par_page": entier("_ipg"), "page": entier("_pgn"), "etats": etats, "tri": q.get("_sop")}


# Tri eBay du site (_sop) → tri de l'API. Sans tri : les plus récentes d'abord (ordre stable, pages sans doublon).
TRIS_SITE = {"15": "price", "16": "-price", "1": "endingSoonest", "10": "newlyListed"}


def tranche(crit: dict) -> tuple[int, int | None]:
    """(début, nombre) : avec _ipg dans le lien, seulement cette page (page 2 de 120 = annonces 121 à 240)."""
    if not crit.get("par_page"):
        return 0, None
    return (crit.get("page") or 1) - 1, crit["par_page"]


def _recherche_browse(conn, crit: dict, limite: int) -> list[str]:
    """API Browse : recherche par mots et/ou catégorie, filtrée sur le vendeur. Vide si impossible."""
    if not (crit["mots"] or crit["categorie"]):
        return []
    r = compte.reglages(conn)
    jeton = compte.jeton_application(conn)
    params = {"q": crit["mots"] or None, "category_ids": crit["categorie"], "limit": 200,
              "sort": TRIS_SITE.get(crit.get("tri") or "", "newlyListed")}
    filtres = []
    if crit["vendeur"]:
        filtres.append("sellers:{%s}" % crit["vendeur"])
    if crit.get("etats"):
        filtres.append("conditionIds:{%s}" % "|".join(crit["etats"]))
    if filtres:
        params["filter"] = ",".join(filtres)
    page, par_page = tranche(crit)
    offset = page * par_page if par_page else 0
    if par_page:
        limite = min(limite, par_page)
    # eBay : le point de départ (offset) doit être 0 ou un multiple du nombre demandé (limit).
    taille = 200
    while offset % taille:
        taille -= 1
    params["limit"] = taille
    numeros = []
    while len(numeros) < limite:
        params["offset"] = offset
        d = client.rest(r["ebay_environnement"], jeton, "GET", "/buy/browse/v1/item_summary/search", params=params)
        crit["total_ebay"] = int(d.get("total") or 0)
        lot = d.get("itemSummaries") or []
        for it in lot:
            n = it.get("legacyItemId") or (str(it.get("itemId") or "").split("|") + ["", ""])[1]
            if n and n not in numeros:
                numeros.append(n)
        offset += len(lot)
        if not lot or offset >= int(d.get("total") or 0) or offset >= 10000:
            break
    return numeros[:limite]


def _page_suivante(lien: str, page: int) -> str:
    u = urllib.parse.urlparse(lien)
    q = urllib.parse.parse_qs(u.query)
    q["_pgn"] = [str(page)]
    return urllib.parse.urlunparse(u._replace(query=urllib.parse.urlencode(q, doseq=True)))


def _numeros_de_la_page(lien: str, limite: int) -> list[str]:
    """Dernier recours (boutique, catégorie de boutique) : lit la page eBay et relève les liens /itm/."""
    numeros = []
    une_seule = "_ipg=" in lien or "_pgn=" in lien
    for page in range(1, (1 if une_seule else PAGES_HTML) + 1):
        url = lien if page == 1 else _page_suivante(lien, page)
        try:
            statut, brut = client.envoyer("GET", url, {"User-Agent": AGENT, "Accept": "text/html",
                                                       "Accept-Language": "fr-FR,fr;q=0.9"}, delai=30.0)
        except ErreurEbay:
            break
        if statut >= 400:
            break
        avant = len(numeros)
        for m in RE_ITEM.finditer(brut.decode("utf-8", "replace")):
            if m.group(1) not in numeros:
                numeros.append(m.group(1))
        if len(numeros) == avant or len(numeros) >= limite:
            break
    return numeros[:limite]


def numeros_depuis_liens(conn, liens: list[str], limite: int = MAX_ANNONCES) -> tuple[list[str], list[str]]:
    """Renvoie (numéros d'annonce, messages d'explication par lien)."""
    numeros, messages = [], []
    for lien in liens:
        reste = limite - len(numeros)
        if reste <= 0:
            messages.append(f"Limite de {limite} annonces par lot atteinte : liens suivants ignorés.")
            break
        n = numero_direct(lien)
        if n:
            if n not in numeros:
                numeros.append(n)
            continue
        if not lien.lower().startswith(("http://", "https://")):
            messages.append(f"« {lien[:60]} » n'est ni un lien eBay ni un numéro d'annonce : ignoré.")
            continue
        crit = criteres_recherche(lien)
        trouves = []
        try:
            trouves = _recherche_browse(conn, crit, reste)
        except ErreurEbay as exc:
            journal.info("Recherche Browse impossible pour %s : %s", lien, exc)
        if not trouves:
            trouves = _numeros_de_la_page(lien, reste)
        nouveaux = [x for x in trouves if x not in numeros]
        numeros += nouveaux
        page, par_page = tranche(crit)
        if nouveaux and par_page:
            messages.append(f"Page {page + 1} de {par_page} : {len(nouveaux)} annonce(s) (n° {page * par_page + 1} à "
                            f"{page * par_page + len(nouveaux)}, les plus récentes d'abord). Pour la suite, collez le même "
                            f"lien avec &_pgn={page + 2} à la fin.")
        elif nouveaux:
            messages.append(f"{len(nouveaux)} annonce(s) trouvée(s) avec {lien[:80]}")
        elif par_page and crit.get("total_ebay") is not None:
            messages.append(f"eBay ne trouve que {crit['total_ebay']} annonce(s) pour ce lien : la page {page + 1} "
                            f"(à partir de la {page * par_page + 1}ᵉ) est vide. Collez le lien sans _ipg ni _pgn : "
                            "les annonces déjà copiées arrivent décochées, puis « Retirer les déjà copiées ».")
        else:
            messages.append(f"Aucune annonce trouvée avec {lien[:80]}. Pour une catégorie de boutique, ouvrez-la sur "
                            "eBay, cliquez « Voir tout » ou faites une recherche dans la boutique, puis collez ce lien ; "
                            "sinon collez directement les liens des annonces.")
    return numeros[:limite], messages


# --------------------------------------------------------------------------
# Lecture d'une annonce (Trading GetItem)
# --------------------------------------------------------------------------

def _grande_photo(url: str) -> str:
    url = url.replace("http://", "https://", 1)
    return re.sub(r"/s-l\d+\.(jpg|jpeg|png|webp)", r"/s-l1600.\1", url)


def lire_item(racine) -> dict:
    item = racine.find(NS + "Item")
    if item is None:
        raise ErreurEbay("eBay : annonce introuvable.")
    vente = item.find(NS + "SellingStatus")
    prix_el = item.find(NS + "StartPrice")
    if prix_el is None and vente is not None:
        prix_el = vente.find(NS + "CurrentPrice")
    prix = (prix_el.text or "").strip() if prix_el is not None and prix_el.text else ""
    aspects = {}
    specs = item.find(NS + "ItemSpecifics")
    if specs is not None:
        for nv in specs.findall(NS + "NameValueList"):
            nom = _t(nv, "Name")
            valeurs = [(v.text or "").strip() for v in nv.findall(NS + "Value") if (v.text or "").strip()]
            if nom and valeurs:
                aspects[nom] = valeurs
    photos = []
    details = item.find(NS + "PictureDetails")
    if details is not None:
        for p in details.findall(NS + "PictureURL"):
            if p.text and p.text.strip():
                u = _grande_photo(p.text.strip())
                if u not in photos:
                    photos.append(u)
    quantite = synchro._entier(_t(item, "Quantity"), 1) - synchro._entier(_t(vente, "QuantitySold"))
    etat_id = _t(item, "ConditionID")
    description = _t(item, "Description")
    description = re.sub(r"(?is)<script.*?</script>", "", description)
    return {
        "item_id": _t(item, "ItemID"),
        "url": _t(item, "ListingDetails/ViewItemURL") or None,
        "titre": _t(item, "Title")[:80],
        "prix": f"{float(prix):.2f}" if prix else "",
        "devise": prix_el.get("currencyID") if prix_el is not None else "EUR",
        "quantite": max(1, quantite),
        "categorie_id": _t(item, "PrimaryCategory/CategoryID"),
        "categorie_nom": _t(item, "PrimaryCategory/CategoryName"),
        "etat_id": etat_id,
        "etat_nom": _t(item, "ConditionDisplayName") or ETATS.get(etat_id, etat_id or "—"),
        "etat_description": _t(item, "ConditionDescription")[:1000],
        "description": description,
        "aspects": aspects,
        "photos": photos[:MAX_PHOTOS],
        "ean": _t(item, "ProductListingDetails/EAN") or "",
        "sku_source": _t(item, "SKU")[:50],
        "sku": _t(item, "SKU")[:50] or None,
        "vendeur": _t(item, "Seller/UserID"),
        "statut_source": _t(vente, "ListingStatus"),
        "variantes": item.find(NS + "Variations") is not None,
    }


def _jeton_lecture(conn) -> str:
    """Lire une annonce publique marche avec n'importe quel compte : le principal, sinon l'autre."""
    r = compte.reglages(conn)
    if compte.connecte(r):
        return compte.jeton_utilisateur(conn)
    return compte.jeton_destination(conn)


def acces_destination(conn, destination: str) -> tuple[str, str, dict, str]:
    """(environnement, jeton, adresse d'expédition, TVA) du compte qui reçoit les copies."""
    r = compte.reglages(conn)
    env = r["ebay_environnement"]
    if destination == "autre":
        adresse = {"code_postal": r.get("ebay_dest_code_postal") or "", "ville": r.get("ebay_dest_ville") or "",
                   "pays": "FR"}
        return env, compte.jeton_destination(conn), adresse, ""
    jeton = compte.jeton_utilisateur(conn)
    tva = (r.get("ebay_tva") or "").replace(",", ".").strip()
    return env, jeton, adresse_expedition(env, jeton, r.get("ebay_emplacement") or ""), tva


def politiques_disponibles(conn, destination: str) -> dict:
    r = compte.reglages(conn)
    cle = "ebay_dest_politiques_cache" if destination == "autre" else "ebay_politiques_cache"
    return compte.json_cache(r, cle, {})


def lire_annonce(conn, numero: str, jeton: str | None = None) -> dict:
    try:
        return _lire_annonce(conn, numero, jeton)
    except ErreurEbay as exc:
        if not compte.est_jeton_expire(exc):
            raise
        compte.oublier_jeton_acces(conn)          # jeton expiré : on le renouvelle et on réessaie une fois
        return _lire_annonce(conn, numero, None)


def _lire_annonce(conn, numero: str, jeton: str | None = None) -> dict:
    r = compte.reglages(conn)
    racine = _appel(r["ebay_environnement"], jeton or _jeton_lecture(conn), "GetItem",
                    f"<ItemID>{_x(numero)}</ItemID><DetailLevel>ReturnAll</DetailLevel>"
                    "<IncludeItemSpecifics>true</IncludeItemSpecifics>")
    return lire_item(racine)


# --------------------------------------------------------------------------
# Création sur le compte connecté
# --------------------------------------------------------------------------

def _article(a: dict, politiques: dict, adresse: dict, photos: list[str], tva: str) -> str:
    specs = "".join(
        "<NameValueList><Name>" + _x(nom) + "</Name>" + "".join(f"<Value>{_x(v)}</Value>" for v in valeurs if v)
        + "</NameValueList>"
        for nom, valeurs in (a.get("aspects") or {}).items() if valeurs)
    images = "".join(f"<PictureURL>{_x(u)}</PictureURL>" for u in photos if str(u).startswith("https://"))
    etat = a.get("etat_id") or ""
    morceaux = [
        f"<Title>{_x(a['titre'][:80])}</Title>",
        f"<Description>{_cdata(a['description'] or a['titre'])}</Description>",
        f"<SKU>{_x(a['sku'])}</SKU>" if a.get("sku") else "",
        f"<PrimaryCategory><CategoryID>{_x(a['categorie_id'])}</CategoryID></PrimaryCategory>",
        f"<StartPrice currencyID=\"EUR\">{float(a['prix']):.2f}</StartPrice>",
        f"<Quantity>{int(a.get('quantite') or 1)}</Quantity>",
        f"<ConditionID>{_x(etat)}</ConditionID>" if etat else "",
        f"<ConditionDescription>{_x(a['etat_description'])}</ConditionDescription>"
        if a.get("etat_description") and etat not in ("1000",) else "",
        f"<ItemSpecifics>{specs}</ItemSpecifics>" if specs else "",
        f"<PictureDetails>{images}</PictureDetails>" if images else "",
        f"<ProductListingDetails><EAN>{_x(a.get('ean') or EAN_NON_APPLICABLE)}</EAN></ProductListingDetails>",
        f"<VATDetails><VATPercent>{_x(tva)}</VATPercent></VATDetails>" if tva else "",
        "<ListingType>FixedPriceItem</ListingType><ListingDuration>GTC</ListingDuration>",
        "<Site>France</Site><Currency>EUR</Currency>",
        f"<Country>{_x(adresse.get('pays') or 'FR')}</Country>",
        f"<PostalCode>{_x(adresse.get('code_postal'))}</PostalCode>" if adresse.get("code_postal") else "",
        f"<Location>{_x(adresse.get('ville') or 'France')}</Location>",
        "<SellerProfiles>"
        f"<SellerShippingProfile><ShippingProfileID>{_x(politiques['livraison'])}</ShippingProfileID></SellerShippingProfile>"
        f"<SellerReturnProfile><ReturnProfileID>{_x(politiques['retour'])}</ReturnProfileID></SellerReturnProfile>"
        f"<SellerPaymentProfile><PaymentProfileID>{_x(politiques['paiement'])}</PaymentProfileID></SellerPaymentProfile>"
        "</SellerProfiles>",
    ]
    return "<Item>" + "".join(morceaux) + "</Item>"


def _type_image(brut: bytes) -> str | None:
    if brut[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if brut[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if brut[:4] == b"RIFF" and brut[8:12] == b"WEBP":
        return "image/webp"
    if brut[:4] in (b"GIF8",):
        return "image/gif"
    return None


def recopier_photos(env: str, jeton: str, urls: list[str]) -> tuple[list[str], int]:
    """Télécharge chaque photo et la renvoie chez eBay au nom du compte connecté (elle lui appartient
    ensuite, même si l'annonce d'origine disparaît). Une photo qui échoue garde son adresse d'origine."""
    resultat, echecs = [], 0
    for url in urls[:MAX_PHOTOS]:
        try:
            if url.startswith("file:"):            # photo gardée sur le PC (sauvegarde des annonces)
                from urllib.request import url2pathname
                try:
                    statut, brut = 200, Path(url2pathname(urllib.parse.urlparse(url).path)).read_bytes()
                except OSError as exc:
                    raise ErreurEbay(f"photo introuvable sur le PC ({exc})") from exc
            else:
                statut, brut = client.envoyer("GET", url, {"User-Agent": AGENT, "Accept": "image/*"}, delai=45.0)
            type_contenu = _type_image(brut) if statut < 400 else None
            if not type_contenu:
                raise ErreurEbay(f"photo illisible ({statut})")
            resultat.append(client.media_image(env, jeton, brut, type_contenu)["imageUrl"])
        except ErreurEbay as exc:
            journal.info("Photo %s non recopiée : %s", url, exc)
            resultat.append(url)
            echecs += 1
    return resultat, echecs


def _politiques(conn, lot: dict) -> dict:
    r = compte.reglages(conn)
    choix = lot.get("politiques") or {}
    if lot.get("destination") == "autre":
        p = {k: choix.get(k) or "" for k in ("livraison", "retour", "paiement")}
    else:
        p = {k: choix.get(k) or r[f"ebay_politique_{k}"] for k in ("livraison", "retour", "paiement")}
    manque = [k for k, v in p.items() if not v]
    if manque:
        raise ErreurEbay("Choisissez les conditions de vente (" + ", ".join(manque) + ") en haut de la page, "
                         "ou dans Paramètres → eBay.")
    return p


def _frais(racine) -> str:
    """Frais d'insertion annoncés par eBay (« ListingFee » = total des frais de mise en ligne)."""
    for f in racine.iter(NS + "Fee"):
        montant = f.find(NS + "Fee")
        if _t(f, "Name") == "ListingFee" and montant is not None and montant.text:
            try:
                return f"{float(montant.text):.2f}"
            except ValueError:
                break
    return ""


def _prete(a: dict) -> str | None:
    """Raison pour laquelle l'annonce ne peut pas partir, ou None."""
    if a.get("erreur"):
        return a["erreur"]
    if a.get("variantes"):
        return "Annonce à variantes : pas encore prise en charge."
    if not a.get("categorie_id"):
        return "Catégorie inconnue."
    try:
        if float(str(a.get("prix") or "0").replace(",", ".")) <= 0:
            return "Prix manquant."
    except ValueError:
        return "Prix illisible."
    if not a.get("photos"):
        return "Aucune photo."
    return None


# --------------------------------------------------------------------------
# Travail en arrière-plan : lecture, vérification, publication
# --------------------------------------------------------------------------

def _maj(dossier: Path, lot: dict, **champs) -> None:
    lot.update(champs)
    ecrire_lot(dossier, lot)


def _lire(chemin_db, dossier: Path, lot: dict) -> None:
    conn = db.connecter(chemin_db)
    try:
        numeros, messages = numeros_depuis_liens(conn, lot["liens"])
        lot["messages"] = messages
        lot["progres"] = {"faits": 0, "total": len(numeros), "en_cours": ""}
        ecrire_lot(dossier, lot)
        r = compte.reglages(conn)
        autre = lot.get("destination") == "autre"
        fichier = lot.get("destination") == "fichier"
        moi = "" if fichier else (r.get("ebay_dest_utilisateur" if autre else "ebay_utilisateur") or "").lower()
        titres = set() if autre or fichier else {x[0].strip().lower() for x in
                                      conn.execute("SELECT titre FROM ebay_annonces WHERE statut = 'en_ligne'")}
        deja = historique(dossier)
        for n in numeros:
            if _travail["arret"]:
                lot["messages"] = lot.get("messages", []) + [f"Lecture arrêtée : {len(lot['annonces'])} annonce(s) lue(s)."]
                break
            lot["progres"]["en_cours"] = n
            try:
                a = lire_annonce(conn, n)
            except ErreurEbay as exc:
                a = {"item_id": n, "titre": f"Annonce {n}", "erreur": str(exc), "photos": [], "aspects": {}}
            a["choisie"] = True
            a["doublon"] = bool(a.get("titre") and a["titre"].strip().lower() in titres)
            a["meme_compte"] = bool(moi and (a.get("vendeur") or "").lower() == moi)
            if n in deja:
                a["deja_fait"] = deja[n]
            if a["doublon"] or a["meme_compte"] or a.get("deja_fait") or _prete(a):
                a["choisie"] = False
            lot["annonces"].append(a)
            lot["progres"]["faits"] += 1
            ecrire_lot(dossier, lot)
        _maj(dossier, lot, etat="pret")
    except Exception as exc:  # noqa: BLE001
        journal.exception("Lecture des liens")
        _maj(dossier, lot, etat="pret", messages=lot.get("messages", []) + [f"Lecture interrompue : {exc}"])
    finally:
        conn.close()


def _envoyer(chemin_db, dossier: Path, lot: dict, verifier: bool, operateur) -> None:
    conn = db.connecter(chemin_db)
    try:
        autre = lot.get("destination") == "autre"
        env, jeton, adresse, tva = acces_destination(conn, lot.get("destination") or "principal")
        politiques = _politiques(conn, lot)
        if autre and not adresse.get("code_postal"):
            raise ErreurEbay("Indiquez le code postal et la ville d'expédition de l'autre compte en haut de la page.")
        choisies = [a for a in lot["annonces"] if a.get("choisie") and not _prete(a)
                    and not (a.get("resultat") or {}).get("annonce_id")]
        lot["progres"] = {"faits": 0, "total": len(choisies), "en_cours": ""}
        ecrire_lot(dossier, lot)
        for a in choisies:
            if _travail["arret"]:
                lot["messages"] = lot.get("messages", []) + ["Arrêté à votre demande."]
                break
            lot["progres"]["en_cours"] = a["titre"][:60]
            ecrire_lot(dossier, lot)
            try:
                if verifier:
                    racine = _appel(env, jeton, "VerifyAddFixedPriceItem",
                                    _article(a, politiques, adresse, a["photos"], tva))
                    a["resultat"] = {"statut": "verifiee", "frais": _frais(racine),
                                     "message": "Acceptée par eBay (rien n'a été publié)."}
                else:
                    photos, echecs = recopier_photos(env, jeton, a["photos"])
                    racine = _appel(env, jeton, "AddFixedPriceItem", _article(a, politiques, adresse, photos, tva))
                    numero = _t(racine, "ItemID")
                    if not numero:
                        raise ErreurEbay("eBay n'a pas renvoyé de numéro d'annonce.")
                    url = ("https://www.sandbox.ebay.fr/itm/" if env == "sandbox" else "https://www.ebay.fr/itm/") + numero
                    noter_faites(dossier, [a["item_id"]], lot.get("compte_nom") or "compte")
                    a["resultat"] = {"statut": "publiee", "annonce_id": numero, "url": url, "frais": _frais(racine),
                                     "message": "En ligne." + (f" {echecs} photo(s) gardée(s) à l'adresse d'origine."
                                                               if echecs else "")}
                    if not autre:
                        synchro.enregistrer_annonce(conn, {
                            "item_id": numero, "sku": a.get("sku"), "titre": a["titre"][:80],
                            "prix": f"{float(a['prix']):.2f}", "devise": "EUR", "quantite": int(a.get("quantite") or 1),
                            "quantite_vendue": 0, "photo": photos[0] if photos else None, "url": url,
                            "mise_en_ligne_le": maintenant()}, source="logiciel")
                    journaliser(conn, operateur, f"annonce eBay {numero}", "copiée",
                                f"Copie de l'annonce {a['item_id']}"
                                + (f" sur le compte {lot.get('compte_nom')}" if autre else ""))
                    conn.commit()
            except ErreurEbay as exc:
                conn.rollback()
                a["resultat"] = {"statut": "erreur", "message": str(exc)}
            except Exception as exc:  # noqa: BLE001 - on continue avec les suivantes
                conn.rollback()
                journal.exception("Copie de l'annonce %s", a.get("item_id"))
                a["resultat"] = {"statut": "erreur", "message": f"Erreur inattendue : {exc}"}
            lot["progres"]["faits"] += 1
            ecrire_lot(dossier, lot)
        _maj(dossier, lot, etat="pret")
    except Exception as exc:  # noqa: BLE001
        journal.exception("Envoi des copies")
        _maj(dossier, lot, etat="pret", messages=lot.get("messages", []) + [str(exc)])
    finally:
        conn.close()


def _lancer(cible, *args) -> bool:
    with _verrou:
        if _travail["actif"]:
            return False
        _travail["actif"] = True
        _travail["arret"] = False

    def tache():
        try:
            cible(*args)
        finally:
            _travail["actif"] = False
    threading.Thread(target=tache, daemon=True, name="copie-annonces").start()
    return True


def lancer_lecture(chemin_db, dossier: Path, texte: str, destination: str = "principal", compte_nom: str = "") -> bool:
    liens = decouper_liens(texte)
    if not liens:
        return False
    lot = {"id": uuid.uuid4().hex[:8], "cree_le": maintenant(), "liens": liens, "etat": "lecture",
           "destination": destination if destination in ("autre", "fichier") else "principal",
           "compte_nom": compte_nom,
           "messages": [], "annonces": [], "progres": {"faits": 0, "total": 0, "en_cours": ""}, "politiques": {}}
    ecrire_lot(dossier, lot)
    return _lancer(_lire, chemin_db, dossier, lot)


def lancer_envoi(chemin_db, dossier: Path, verifier: bool, operateur) -> bool:
    lot = lire_lot(dossier)
    if not lot or lot.get("etat") != "pret":
        return False
    lot["etat"] = "verification" if verifier else "publication"
    ecrire_lot(dossier, lot)
    if not _lancer(_envoyer, chemin_db, dossier, lot, verifier, operateur):
        lot["etat"] = "pret"
        ecrire_lot(dossier, lot)
        return False
    return True


def _exporter(dossier: Path, lot: dict) -> None:
    from . import export_fichier
    try:
        reglages = lot.get("export") or {}
        lot["progres"] = {"faits": 0, "total": 0, "en_cours": "préparation du fichier"}
        ecrire_lot(dossier, lot)
        def avancer(faits, total):
            lot["progres"] = {"faits": faits, "total": total, "en_cours": f"photo {faits} / {total}"}
            ecrire_lot(dossier, lot)
        contenu, nombre = export_fichier.construire_zip(
            lot, reglages, export_fichier.telecharger_photo if reglages.get("photos") else None, avancer)
        nom = f"snowolf-annonces-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"
        sortie = _chemin(dossier).parent / "exports"
        sortie.mkdir(parents=True, exist_ok=True)
        (sortie / nom).write_bytes(contenu)
        lot["export"]["fichier"], lot["export"]["nombre"] = nom, nombre
        faites = [a["item_id"] for a in lot["annonces"] if a.get("choisie") and not a.get("erreur")]
        noter_faites(dossier, faites, "fichier")
        for a in lot["annonces"]:
            if a["item_id"] in faites:
                a["deja_fait"] = {"le": maintenant()[:16], "vers": "fichier", "ce_lot": True}
        _maj(dossier, lot, etat="pret")
    except Exception as exc:  # noqa: BLE001
        journal.exception("Export des annonces")
        _maj(dossier, lot, etat="pret", messages=lot.get("messages", []) + [f"Fichier non créé : {exc}"])


def dossier_exports(dossier: Path) -> Path:
    return _chemin(dossier).parent / "exports"


def lancer_export(dossier: Path, f) -> bool:
    lot = appliquer_formulaire(dossier, f)
    if not lot or lot.get("etat") != "pret":
        return False
    lot["export"] = {"livraison": (f.get("nom_livraison") or "").strip()[:80],
                     "retour": (f.get("nom_retour") or "").strip()[:80],
                     "paiement": (f.get("nom_paiement") or "").strip()[:80],
                     "code_postal": (f.get("code_postal") or "").strip()[:10],
                     "ville": (f.get("ville") or "").strip()[:60],
                     "photos": bool(f.get("photos"))}
    lot["etat"] = "export"
    ecrire_lot(dossier, lot)
    if not _lancer(_exporter, dossier, lot):
        lot["etat"] = "pret"
        ecrire_lot(dossier, lot)
        return False
    return True


def appliquer_formulaire(dossier: Path, f) -> dict | None:
    """Enregistre les choix de la page : cases, titres, prix, quantités, conditions de vente, ajustements."""
    lot = lire_lot(dossier)
    if not lot or lot.get("etat") != "pret":
        return lot
    lot["politiques"] = {k: f.get(f"politique_{k}", "") for k in ("livraison", "retour", "paiement")}
    choisies = set(f.getlist("choisies"))
    pourcent = (f.get("ajuster_pourcent") or "").replace(",", ".").replace("%", "").strip()
    quantite_pour_toutes = (f.get("quantite_toutes") or "").strip()
    prefixe = (f.get("prefixe_sku") or "").strip()[:20]
    lot["prefixe_sku"] = prefixe
    for a in lot["annonces"]:
        n = a["item_id"]
        if (a.get("resultat") or {}).get("annonce_id"):
            continue
        a["choisie"] = n in choisies
        titre = (f.get(f"titre_{n}") or "").strip()
        if titre:
            a["titre"] = titre[:80]
        prix = (f.get(f"prix_{n}") or "").replace(",", ".").replace("€", "").strip()
        try:
            if prix:
                a["prix"] = f"{float(prix):.2f}"
            if pourcent and a.get("prix"):
                a["prix"] = f"{max(0.99, float(a['prix']) * (1 + float(pourcent) / 100)):.2f}"
        except ValueError:
            pass
        q = quantite_pour_toutes or (f.get(f"quantite_{n}") or "").strip()
        if q.isdigit() and int(q) > 0:
            a["quantite"] = int(q)
        # Le SKU de l'annonce d'origine est gardé tel quel ; un préfixe se met devant (sans SKU : préfixe + numéro).
        base = a.get("sku_source") or ""
        a["sku"] = f"{prefixe}{base or n}"[:50] if prefixe else (base or None)
        if a.get("resultat", {}).get("statut") == "verifiee":
            a["resultat"] = None   # modifiée : à revérifier
    ecrire_lot(dossier, lot)
    return lot


def resume(lot: dict | None) -> dict:
    if not lot:
        return {}
    annonces = lot.get("annonces") or []
    return {
        "total": len(annonces),
        "choisies": sum(1 for a in annonces if a.get("choisie") and not _prete(a)
                        and not (a.get("resultat") or {}).get("annonce_id")),
        "publiees": sum(1 for a in annonces if (a.get("resultat") or {}).get("statut") == "publiee"),
        "verifiees": sum(1 for a in annonces if (a.get("resultat") or {}).get("statut") == "verifiee"),
        "erreurs": sum(1 for a in annonces if (a.get("resultat") or {}).get("statut") == "erreur"),
        "doublons": sum(1 for a in annonces if a.get("doublon")),
        "deja_faites": sum(1 for a in annonces if a.get("deja_fait") and not a["deja_fait"].get("ce_lot")),
        "retirables": sum(1 for a in annonces if a.get("deja_fait") or (a.get("resultat") or {}).get("annonce_id")),
    }


raison_bloquante = _prete


def oublier(dossier: Path) -> bool:
    if en_cours():
        return False
    ecrire_lot(dossier, None)
    return True


def attendre(secondes: float = 5.0) -> None:
    """Pour les tests : attend la fin du travail en arrière-plan."""
    fin = time.time() + secondes
    while _travail["actif"] and time.time() < fin:
        time.sleep(0.02)


__all__ = ["lancer_lecture", "lancer_envoi", "appliquer_formulaire", "lire_lot", "resume", "oublier", "ET"]
