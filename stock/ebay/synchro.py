"""Synchronisation avec eBay : toutes les annonces du compte et les ventes.

- Annonces : API Trading GetMyeBaySelling (comme « Mes annonces » d'EBAY MANAGER), qui voit
  aussi les annonces créées ailleurs. Relue au démarrage puis toutes les 6 heures (quota Trading).
- Ventes : API Fulfillment (commandes modifiées depuis la dernière lecture), toutes les 3 minutes
  comme EBAY MANAGER. Une vente d'une pièce du stock la sort automatiquement du stock, en notant
  le bac où aller la chercher.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree as ET

from .. import db, services
from ..services import ErreurMetier, journaliser, maintenant
from . import client, compte, poste, produits_ebay
from .client import ErreurEbay

journal = logging.getLogger(__name__)

NS = "{urn:ebay:apis:eBLBaseComponents}"
PAR_PAGE = 200
MAX_PAGES = 60                       # 12 000 annonces
JOURS_HISTORIQUE = 90                # première lecture des ventes
INTERVALLE_VENTES = 3 * 60           # secondes
INTERVALLE_ANNONCES = 6 * 3600
OPERATEUR = "eBay"
CODE_PIECE = re.compile(r"^P-\d{4,}$", re.I)


# --------------------------------------------------------------------------
# Lecture des annonces (Trading GetMyeBaySelling)
# --------------------------------------------------------------------------

def _t(el, chemin: str) -> str:
    if el is None:
        return ""
    trouve = el.find("/".join(NS + p for p in chemin.split("/")))
    return (trouve.text or "").strip() if trouve is not None and trouve.text else ""


def _entier(texte: str, defaut: int = 0) -> int:
    try:
        return int(float(texte))
    except (TypeError, ValueError):
        return defaut


def _date_locale(iso: str) -> str:
    """« 2026-12-16T09:15:00.000Z » -> « 2026-12-16 10:15:00 » (heure du PC)."""
    if not iso:
        return maintenant()
    try:
        d = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return maintenant()
    if d.tzinfo:
        d = d.astimezone().replace(tzinfo=None)
    return d.strftime("%Y-%m-%d %H:%M:%S")


def _iso_ebay(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _verifier_trading(racine) -> None:
    ack = _t(racine, "Ack")
    if ack in ("Success", "Warning"):
        return
    messages = [(e.text or "").strip() for e in racine.iter(NS + "LongMessage")] or \
               [(e.text or "").strip() for e in racine.iter(NS + "ShortMessage")]
    texte = " | ".join(m for m in messages if m) or f"réponse {ack or 'inconnue'}"
    if re.search(r"usage limit|call usage|rate limit", texte, re.I):
        texte = "quota d'appels eBay atteint pour aujourd'hui, nouvel essai plus tard (" + texte + ")"
    raise ErreurEbay("eBay : " + texte)


def lire_annonce(item) -> dict:
    vente = item.find(NS + "SellingStatus")
    prix_el = vente.find(NS + "CurrentPrice") if vente is not None else None
    if prix_el is None:
        prix_el = item.find(NS + "BuyItNowPrice")
    prix = (prix_el.text or "").strip() if prix_el is not None else ""
    quantite = _entier(_t(item, "Quantity"), 1)
    variations = item.find(NS + "Variations")
    if variations is not None:  # annonce à variantes : quantités cumulées
        quantite = sum(_entier(_t(v, "Quantity")) for v in variations.findall(NS + "Variation")) or quantite
    photo = _t(item, "PictureDetails/GalleryURL") or _t(item, "PictureDetails/PictureURL")
    return {
        "item_id": _t(item, "ItemID"),
        "sku": _t(item, "SKU") or None,
        "titre": _t(item, "Title") or _t(item, "ItemID"),
        "prix": f"{float(prix):.2f}" if prix else None,
        "devise": prix_el.get("currencyID") if prix_el is not None else None,
        "quantite": quantite,
        "quantite_vendue": _entier(_t(vente, "QuantitySold")),
        "photo": photo if photo.startswith("https://") else (photo.replace("http://", "https://", 1) or None),
        "url": _t(item, "ListingDetails/ViewItemURL") or None,
        "mise_en_ligne_le": _date_locale(_t(item, "ListingDetails/StartTime")) if _t(item, "ListingDetails/StartTime") else None,
    }


def page_annonces(environnement: str, jeton: str, page: int) -> tuple[list[dict], int, int]:
    corps = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<GetMyeBaySellingRequest xmlns="urn:ebay:apis:eBLBaseComponents">'
        "<ErrorLanguage>fr_FR</ErrorLanguage><WarningLevel>High</WarningLevel>"
        "<DetailLevel>ReturnAll</DetailLevel>"
        "<ActiveList><Include>true</Include>"
        f"<Pagination><EntriesPerPage>{PAR_PAGE}</EntriesPerPage><PageNumber>{page}</PageNumber></Pagination>"
        "</ActiveList></GetMyeBaySellingRequest>"
    ).encode("utf-8")
    brut = client.trading(environnement, jeton, "GetMyeBaySelling", corps, "text/xml")
    try:
        racine = ET.fromstring(brut)
    except ET.ParseError as exc:
        raise ErreurEbay("eBay : réponse illisible pour la liste des annonces.") from exc
    _verifier_trading(racine)
    actives = racine.find(NS + "ActiveList")
    if actives is None:
        return [], 1, 0
    annonces = [lire_annonce(i) for i in actives.iter(NS + "Item") if _t(i, "ItemID")]
    pages = max(1, _entier(_t(actives, "PaginationResult/TotalNumberOfPages"), 1))
    total = _entier(_t(actives, "PaginationResult/TotalNumberOfEntries"), len(annonces))
    return annonces, pages, total


# --------------------------------------------------------------------------
# Lien annonce / vente <-> pièce
# --------------------------------------------------------------------------

def piece_pour(conn, sku: str | None, item_id: str | None):
    """La pièce vendue par cette annonce : par SKU (= code de la pièce) ou par n° d'annonce."""
    code = poste.code_du_sku(conn, sku)
    if code and CODE_PIECE.match(code):
        p = services.piece_par_code(conn, code)
        if p:
            return p
    if item_id:
        ligne = conn.execute(
            "SELECT p.code FROM pieces p WHERE p.id = (SELECT piece_id FROM ebay_annonces WHERE item_id = ?)"
            " OR p.id = (SELECT piece_id FROM annonces WHERE annonce_id = ? LIMIT 1) LIMIT 1",
            (item_id, item_id),
        ).fetchone()
        if ligne:
            return services.piece_par_code(conn, ligne["code"])
    return None


def _noter_annonce_de_la_piece(conn, piece_id: int, a: dict) -> None:
    """Une annonce eBay existante reliée à une pièce : la pièce apparaît « En ligne »."""
    existante = conn.execute("SELECT * FROM annonces WHERE piece_id = ?", (piece_id,)).fetchone()
    if existante is None:
        conn.execute(
            "INSERT INTO annonces (piece_id, titre, prix, annonce_id, statut, cree_le, maj_le, publie_le)"
            " VALUES (?, ?, ?, ?, 'publiee', ?, ?, ?)",
            (piece_id, a["titre"], a.get("prix"), a["item_id"], maintenant(), maintenant(),
             a.get("mise_en_ligne_le") or maintenant()),
        )
    elif not existante["annonce_id"] or existante["annonce_id"] == a["item_id"]:
        conn.execute("UPDATE annonces SET annonce_id = ?, statut = 'publiee', erreur = NULL, maj_le = ?"
                     " WHERE piece_id = ? AND statut <> 'vendue'", (a["item_id"], maintenant(), piece_id))


def _noter_annonce_du_produit(conn, produit_id: int, a: dict) -> None:
    """Annonce d'un produit (SKU PR-…) vue chez eBay : l'annonce du produit apparaît « En ligne »."""
    existante = conn.execute("SELECT * FROM annonces WHERE produit_id = ?", (produit_id,)).fetchone()
    if existante is None:
        conn.execute(
            "INSERT INTO annonces (produit_id, titre, prix, annonce_id, quantite, statut, cree_le, maj_le, publie_le)"
            " VALUES (?, ?, ?, ?, ?, 'publiee', ?, ?, ?)",
            (produit_id, a["titre"], a.get("prix"), a["item_id"], max(0, (a.get("quantite") or 1) - (a.get("quantite_vendue") or 0)),
             maintenant(), maintenant(), a.get("mise_en_ligne_le") or maintenant()))
    elif not existante["annonce_id"] or existante["annonce_id"] == a["item_id"]:
        conn.execute("UPDATE annonces SET annonce_id = ?, statut = 'publiee', maj_le = ? WHERE produit_id = ?"
                     " AND statut IN ('publiee', 'terminee', 'brouillon', 'erreur')", (a["item_id"], maintenant(), produit_id))


def enregistrer_annonce(conn, a: dict, source: str = "importee", piece_id: int | None = None,
                        produit_id: int | None = None) -> bool:
    """Ajoute ou met à jour une annonce relue chez eBay. Renvoie True si elle est nouvelle."""
    if source == "importee" and poste.etranger(conn, a.get("sku"), a["item_id"]):
        return False  # annonce publiée par un autre poste Stock Mac sur ce compte
    avant = conn.execute("SELECT piece_id, produit_id FROM ebay_annonces WHERE item_id = ?", (a["item_id"],)).fetchone()
    if produit_id is None and not (avant and avant["produit_id"]):
        pr = produits_ebay.produit_pour(conn, a.get("sku"), a["item_id"])
        produit_id = pr["id"] if pr else None
        if pr:
            source = "logiciel"
    if produit_id or (avant and avant["produit_id"]):
        conn.execute(
            "INSERT INTO ebay_annonces (item_id, sku, titre, prix, devise, quantite, quantite_vendue, photo, url, statut,"
            " produit_id, source, mise_en_ligne_le, vu_le, maj_le) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'en_ligne', ?, ?, ?, ?, ?)"
            " ON CONFLICT(item_id) DO UPDATE SET sku = excluded.sku, titre = excluded.titre, prix = excluded.prix,"
            " quantite = excluded.quantite, quantite_vendue = excluded.quantite_vendue,"
            " photo = COALESCE(excluded.photo, ebay_annonces.photo), url = COALESCE(excluded.url, ebay_annonces.url),"
            " statut = 'en_ligne', produit_id = COALESCE(ebay_annonces.produit_id, excluded.produit_id),"
            " mise_en_ligne_le = COALESCE(ebay_annonces.mise_en_ligne_le, excluded.mise_en_ligne_le),"
            " vu_le = excluded.vu_le, maj_le = excluded.maj_le",
            (a["item_id"], a.get("sku"), a["titre"], a.get("prix"), a.get("devise") or "EUR", a.get("quantite", 1),
             a.get("quantite_vendue", 0), a.get("photo"), a.get("url"), produit_id, source, a.get("mise_en_ligne_le"),
             maintenant(), maintenant()))
        _noter_annonce_du_produit(conn, produit_id or avant["produit_id"], a)
        return avant is None
    if piece_id is None and not (avant and avant["piece_id"]):
        p = piece_pour(conn, a.get("sku"), a["item_id"])
        piece_id = p["id"] if p else None
        if p and conn.execute("SELECT 1 FROM annonces WHERE annonce_id = ?", (a["item_id"],)).fetchone():
            source = "logiciel"
    conn.execute(
        "INSERT INTO ebay_annonces (item_id, sku, titre, prix, devise, quantite, quantite_vendue, photo, url, statut,"
        " piece_id, source, mise_en_ligne_le, vu_le, maj_le) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'en_ligne', ?, ?, ?, ?, ?)"
        " ON CONFLICT(item_id) DO UPDATE SET sku = excluded.sku, titre = excluded.titre, prix = excluded.prix,"
        " devise = excluded.devise, quantite = excluded.quantite, quantite_vendue = excluded.quantite_vendue,"
        " photo = COALESCE(excluded.photo, ebay_annonces.photo), url = COALESCE(excluded.url, ebay_annonces.url),"
        " statut = 'en_ligne', piece_id = COALESCE(ebay_annonces.piece_id, excluded.piece_id),"
        " mise_en_ligne_le = COALESCE(ebay_annonces.mise_en_ligne_le, excluded.mise_en_ligne_le),"
        " vu_le = excluded.vu_le, maj_le = excluded.maj_le",
        (a["item_id"], a.get("sku"), a["titre"], a.get("prix"), a.get("devise") or "EUR", a.get("quantite", 1),
         a.get("quantite_vendue", 0), a.get("photo"), a.get("url"), piece_id, source, a.get("mise_en_ligne_le"),
         maintenant(), maintenant()),
    )
    lien = piece_id or (avant["piece_id"] if avant else None)
    if lien:
        _noter_annonce_de_la_piece(conn, lien, a)
    return avant is None


def importer_annonces(conn, max_pages: int = MAX_PAGES) -> dict:
    """Relit toutes les annonces en ligne du compte. Les annonces disparues passent en « terminée »."""
    r = compte.reglages(conn)
    jeton = compte.jeton_utilisateur(conn)
    vus, nouvelles, page, pages = set(), 0, 1, 1
    while True:
        lot, pages, _total = page_annonces(r["ebay_environnement"], jeton, page)
        for a in lot:
            vus.add(a["item_id"])
            nouvelles += enregistrer_annonce(conn, a)
        conn.commit()
        if page >= pages or page >= max_pages:
            break
        page += 1
    complet = page >= pages
    terminees = 0
    if complet:
        disparues = [x["item_id"] for x in conn.execute("SELECT item_id FROM ebay_annonces WHERE statut = 'en_ligne'")
                     if x["item_id"] not in vus]
        for item_id in disparues:
            conn.execute("UPDATE ebay_annonces SET statut = 'terminee', maj_le = ? WHERE item_id = ?",
                         (maintenant(), item_id))
            conn.execute("UPDATE annonces SET statut = 'terminee', maj_le = ? WHERE annonce_id = ? AND statut = 'publiee'",
                         (maintenant(), item_id))
        terminees = len(disparues)
    compte.enregistrer(conn, {"ebay_synchro_annonces_le": str(int(time.time()))})
    conn.commit()
    reliees = conn.execute("SELECT COUNT(*) FROM ebay_annonces WHERE statut = 'en_ligne' AND piece_id IS NOT NULL").fetchone()[0]
    return {"en_ligne": len(vus), "nouvelles": nouvelles, "terminees": terminees, "reliees": reliees,
            "complet": complet}


def noter_publication(conn, p, a: dict, resultat: dict, photo: str | None, environnement: str) -> None:
    """Après une publication par ce logiciel : l'annonce rejoint la liste des annonces eBay."""
    from .annonces import url_annonce

    enregistrer_annonce(conn, {
        "item_id": resultat["annonce_id"], "sku": a.get("sku") or p["code"], "titre": a["titre"], "prix": a["prix"],
        "devise": "EUR", "quantite": 1, "quantite_vendue": 0, "photo": photo, "url": url_annonce(resultat["annonce_id"], environnement),
        "mise_en_ligne_le": maintenant(),
    }, source="logiciel", piece_id=p["id"])


# --------------------------------------------------------------------------
# Ventes (Fulfillment API)
# --------------------------------------------------------------------------

def _montant(ligne: dict) -> tuple[str | None, str | None]:
    for cle in ("total", "lineItemCost"):
        m = ligne.get(cle) or {}
        if m.get("value"):
            try:
                return f"{float(m['value']):.2f}", m.get("currency") or "EUR"
            except ValueError:
                continue
    return None, None


def _ville(commande: dict) -> str | None:
    instructions = commande.get("fulfillmentStartInstructions") or [{}]
    adresse = (((instructions[0] or {}).get("shippingStep") or {}).get("shipTo") or {}).get("contactAddress") or {}
    ville = " ".join(x for x in (adresse.get("postalCode"), adresse.get("city")) if x)
    pays = adresse.get("countryCode")
    if pays and pays != "FR":
        ville = f"{ville} ({pays})".strip()
    return ville or None


def _sortir_pour_vente(conn, p, vente: dict) -> bool:
    """Sort la pièce du stock (vendue sur eBay) en gardant la trace de son bac."""
    if p["statut"] != "en_stock":
        return False
    conn.execute("UPDATE ebay_ventes SET bac_code = ?, emplacement = ? WHERE commande_id = ? AND ligne_id = ?",
                 (p["bac_code"], p["emplacement"], vente["commande_id"], vente["ligne_id"]))
    montant = f" — {vente['montant'].replace('.', ',')} €" if vente.get("montant") else ""
    acheteur = f" — {vente['acheteur']}" if vente.get("acheteur") else ""
    services.sortir_piece(conn, OPERATEUR, p["code"], "vendue",
                          f"vendue sur eBay, commande {vente['commande_id']}{acheteur}{montant}")
    conn.execute("UPDATE ebay_ventes SET sortie_auto = 1, piece_id = ? WHERE commande_id = ? AND ligne_id = ?",
                 (p["id"], vente["commande_id"], vente["ligne_id"]))
    conn.execute("UPDATE annonces SET statut = 'vendue', maj_le = ? WHERE piece_id = ?", (maintenant(), p["id"]))
    return True


def traiter_commande(conn, commande: dict) -> dict:
    """Enregistre les lignes d'une commande ; sort du stock les pièces reconnues."""
    resultat = {"nouvelles": 0, "sorties": 0, "annulees": 0}
    commande_id = commande.get("orderId")
    if not commande_id:
        return resultat
    annulee = 1 if ((commande.get("cancelStatus") or {}).get("cancelState") == "CANCELED"
                    or commande.get("orderPaymentStatus") == "FULLY_REFUNDED") else 0   # remboursée = rien à envoyer
    envoi_commande = "expediee" if commande.get("orderFulfillmentStatus") == "FULFILLED" else "a_expedier"
    acheteur = (commande.get("buyer") or {}).get("username")
    creee = _date_locale(commande.get("creationDate", ""))
    ancienne = creee < (datetime.now() - timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")
    for li in commande.get("lineItems") or []:
        ligne_id = li.get("lineItemId")
        if not ligne_id:
            continue
        # Statut d'envoi de la ligne elle-même (commande à plusieurs objets envoyés séparément).
        statut_ligne = li.get("lineItemFulfillmentStatus")
        envoi = ("expediee" if statut_ligne == "FULFILLED" else "a_expedier") if statut_ligne else envoi_commande
        item_id, sku = li.get("legacyItemId") or li.get("itemId"), li.get("sku")
        if poste.etranger(conn, sku, item_id):
            continue  # vente d'un produit d'un autre poste Stock Mac : c'est lui qui la traite
        montant, devise = _montant(li)
        avant = conn.execute("SELECT * FROM ebay_ventes WHERE commande_id = ? AND ligne_id = ?",
                             (commande_id, ligne_id)).fetchone()
        vente = {"commande_id": commande_id, "ligne_id": ligne_id, "montant": montant, "acheteur": acheteur}
        if avant is None:
            conn.execute(
                "INSERT INTO ebay_ventes (commande_id, ligne_id, item_id, sku, titre, quantite, montant, devise, acheteur,"
                " ville, vendue_le, statut_paiement, statut_envoi, annulee, cree_le, maj_le, vue)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (commande_id, ligne_id, item_id, sku, li.get("title"), li.get("quantity") or 1, montant, devise,
                 acheteur, _ville(commande), creee,
                 commande.get("orderPaymentStatus"), envoi, annulee, maintenant(), maintenant(),
                 1 if ancienne else 0),   # une vieille commande relue n'est pas annoncée comme « nouvelle vente »
            )
            resultat["nouvelles"] += 1
            if item_id:
                q = li.get("quantity") or 1
                conn.execute(
                    "UPDATE ebay_annonces SET quantite_vendue = quantite_vendue + ?, maj_le = ?,"
                    " statut = CASE WHEN quantite_vendue + ? >= quantite THEN 'vendue' ELSE statut END WHERE item_id = ?",
                    (q, maintenant(), q, item_id),
                )
        else:
            conn.execute(
                "UPDATE ebay_ventes SET statut_paiement = ?, statut_envoi = ?, annulee = ?, maj_le = ?"
                " WHERE commande_id = ? AND ligne_id = ?",
                (commande.get("orderPaymentStatus"), envoi, annulee, maintenant(), commande_id, ligne_id),
            )
            if annulee and not avant["annulee"]:
                resultat["annulees"] += 1
                produits_ebay.liberer_vente(conn, commande_id, ligne_id)
                code = conn.execute("SELECT code FROM pieces WHERE id = ?", (avant["piece_id"],)).fetchone() \
                    if avant["piece_id"] else None
                if code:
                    journaliser(conn, OPERATEUR, code["code"], "Vente eBay annulée",
                                f"commande {commande_id} : à remettre en stock si la pièce n'est pas partie")
        pr = produits_ebay.produit_pour(conn, sku, item_id)
        if pr:
            # Annonce d'un produit (quantité) : on réserve des pièces identiques, confirmées au Zebra.
            conn.execute("UPDATE ebay_ventes SET produit_id = ? WHERE commande_id = ? AND ligne_id = ?",
                         (pr["id"], commande_id, ligne_id))
            if not annulee and envoi == "a_expedier":
                vente["acheteur"] = acheteur
                resultat["sorties"] += len(produits_ebay.reserver_pour_vente(
                    conn, pr, vente, li.get("quantity") or 1, signaler=avant is None))
            continue
        p = None
        deja = conn.execute("SELECT piece_id, sortie_auto FROM ebay_ventes WHERE commande_id = ? AND ligne_id = ?",
                            (commande_id, ligne_id)).fetchone()
        if not annulee and not deja["sortie_auto"]:
            p = piece_pour(conn, sku, item_id)
            if p:
                conn.execute("UPDATE ebay_ventes SET piece_id = ? WHERE commande_id = ? AND ligne_id = ?",
                             (p["id"], commande_id, ligne_id))
                if avant is None or not avant["piece_id"]:
                    resultat["sorties"] += _sortir_pour_vente(conn, p, vente)
    enregistrer_frais(conn, commande)
    return resultat


def enregistrer_frais(conn, commande: dict) -> None:
    """Frais eBay de la commande (totalMarketplaceFee), quand eBay les donne.

    Une seule ligne : frais exacts. Plusieurs lignes : eBay ne donne que le total de la commande,
    réparti au prorata du montant de chaque ligne et marqué « réparti ». Absents : rien n'est écrit
    (la rentabilité les estime alors à part, clairement signalés comme estimés).
    """
    brut = (commande.get("totalMarketplaceFee") or {}).get("value")
    try:
        frais = round(float(brut), 2) if brut not in (None, "") else None
    except ValueError:
        frais = None
    if frais is None:
        return
    lignes = [(li["lineItemId"], _montant(li)[0]) for li in commande.get("lineItems") or [] if li.get("lineItemId")]
    if not lignes:
        return
    if len(lignes) == 1:
        parts = [(lignes[0][0], frais, "ebay")]
    else:
        total = sum(float(m or 0) for _, m in lignes)
        if total <= 0:
            return
        parts = [(lid, round(frais * float(m or 0) / total, 2), "ebay_reparti") for lid, m in lignes]
    for ligne_id, montant, source in parts:
        conn.execute("UPDATE ebay_ventes SET frais_ebay = ?, frais_source = ?, maj_le = ? WHERE commande_id = ?"
                     " AND ligne_id = ?", (montant, source, maintenant(), commande["orderId"], ligne_id))


def synchroniser_ventes(conn, max_pages: int = 50, complet: bool = False) -> dict:
    """Relit les commandes modifiées depuis la dernière fois (90 jours la première fois, ou si `complet`)."""
    r = compte.reglages(conn)
    jeton = compte.jeton_utilisateur(conn)
    debut = datetime.now(timezone.utc)
    depuis = (None if complet else r.get("ebay_synchro_ventes_depuis")) or _iso_ebay(debut - timedelta(days=JOURS_HISTORIQUE))
    total = {"nouvelles": 0, "sorties": 0, "annulees": 0, "commandes": 0}
    offset, limite = 0, 100
    for _ in range(max_pages):
        d = client.rest(r["ebay_environnement"], jeton, "GET", "/sell/fulfillment/v1/order",
                        params={"filter": f"lastmodifieddate:[{depuis}..]", "limit": limite, "offset": offset})
        commandes = d.get("orders") or []
        for c in commandes:
            for cle, n in traiter_commande(conn, c).items():
                total[cle] += n
            total["commandes"] += 1
        conn.commit()
        offset += len(commandes)
        if len(commandes) < limite or offset >= int(d.get("total") or 0):
            break
    # Marge de 10 minutes : une commande modifiée pendant la lecture sera relue la prochaine fois.
    compte.enregistrer(conn, {"ebay_synchro_ventes_depuis": _iso_ebay(debut - timedelta(minutes=10)),
                              "ebay_synchro_ventes_le": str(int(time.time()))})
    conn.commit()
    return total


# --------------------------------------------------------------------------
# Actions manuelles
# --------------------------------------------------------------------------

def relier_annonce(conn, operateur, item_id: str, code_piece: str) -> None:
    a = conn.execute("SELECT * FROM ebay_annonces WHERE item_id = ?", (item_id,)).fetchone()
    if not a:
        raise ErreurMetier("Annonce eBay introuvable.")
    p = services.piece_par_code(conn, (code_piece or "").strip().upper())
    if not p:
        raise ErreurMetier(f"Pièce {code_piece} introuvable : scannez ou tapez le code de l'étiquette (P-…).")
    autre = conn.execute("SELECT item_id FROM ebay_annonces WHERE piece_id = ? AND item_id <> ? AND statut = 'en_ligne'",
                         (p["id"], item_id)).fetchone()
    if autre:
        raise ErreurMetier(f"{p['code']} est déjà reliée à l'annonce {autre['item_id']}.")
    conn.execute("UPDATE ebay_annonces SET piece_id = ?, maj_le = ? WHERE item_id = ?", (p["id"], maintenant(), item_id))
    if a["statut"] == "en_ligne":
        _noter_annonce_de_la_piece(conn, p["id"], dict(a))
    journaliser(conn, operateur, p["code"], "Reliée à une annonce eBay", f"{item_id} — {a['titre']}")
    # Ventes déjà reçues pour cette annonce : la pièce sort du stock.
    for v in conn.execute("SELECT * FROM ebay_ventes WHERE item_id = ? AND piece_id IS NULL AND annulee = 0",
                          (item_id,)).fetchall():
        conn.execute("UPDATE ebay_ventes SET piece_id = ? WHERE commande_id = ? AND ligne_id = ?",
                     (p["id"], v["commande_id"], v["ligne_id"]))
        _sortir_pour_vente(conn, services.piece_par_code(conn, p["code"]), dict(v))


def relier_vente(conn, operateur, commande_id: str, ligne_id: str, code_piece: str) -> None:
    v = conn.execute("SELECT * FROM ebay_ventes WHERE commande_id = ? AND ligne_id = ?", (commande_id, ligne_id)).fetchone()
    if not v:
        raise ErreurMetier("Vente introuvable.")
    p = services.piece_par_code(conn, (code_piece or "").strip().upper())
    if not p:
        raise ErreurMetier(f"Pièce {code_piece} introuvable : scannez ou tapez le code de l'étiquette (P-…).")
    conn.execute("UPDATE ebay_ventes SET piece_id = ? WHERE commande_id = ? AND ligne_id = ?", (p["id"], commande_id, ligne_id))
    if v["item_id"]:
        conn.execute("UPDATE ebay_annonces SET piece_id = COALESCE(piece_id, ?) WHERE item_id = ?", (p["id"], v["item_id"]))
    if not v["annulee"] and not _sortir_pour_vente(conn, p, dict(v)):
        journaliser(conn, operateur, p["code"], "Reliée à une vente eBay", f"commande {commande_id}")


def remettre_apres_annulation(conn, operateur, commande_id: str, ligne_id: str) -> str:
    v = conn.execute("SELECT v.*, p.code FROM ebay_ventes v LEFT JOIN pieces p ON p.id = v.piece_id"
                     " WHERE v.commande_id = ? AND v.ligne_id = ?", (commande_id, ligne_id)).fetchone()
    if not v or not v["code"]:
        raise ErreurMetier("Aucune pièce reliée à cette vente.")
    services.remettre_en_stock(conn, operateur, v["code"])
    conn.execute("UPDATE ebay_ventes SET sortie_auto = 0 WHERE commande_id = ? AND ligne_id = ?", (commande_id, ligne_id))
    conn.execute("UPDATE annonces SET statut = 'terminee', maj_le = ? WHERE piece_id = ? AND statut = 'vendue'",
                 (maintenant(), v["piece_id"]))
    return v["code"]


# --------------------------------------------------------------------------
# État et synchronisation en arrière-plan
# --------------------------------------------------------------------------

_verrou = threading.Lock()
_en_cours: dict = {"actif": False, "quoi": "", "resultat": None}


def en_cours() -> bool:
    return _en_cours["actif"]


def _il_y_a(horodatage: str) -> str:
    try:
        ecart = int(time.time() - float(horodatage))
    except (TypeError, ValueError):
        return "jamais"
    if ecart < 60:
        return "à l'instant"
    if ecart < 3600:
        return f"il y a {ecart // 60} min"
    if ecart < 86400:
        return f"il y a {ecart // 3600} h"
    return f"il y a {ecart // 86400} j"


def etat(conn) -> dict:
    r = compte.reglages(conn)
    un = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
    return {
        "en_cours": en_cours(),
        "quoi": _en_cours["quoi"],
        "annonces_le": _il_y_a(r.get("ebay_synchro_annonces_le")),
        "ventes_le": _il_y_a(r.get("ebay_synchro_ventes_le")),
        "jamais": not r.get("ebay_synchro_annonces_le") and not r.get("ebay_synchro_ventes_le"),
        "erreur": r.get("ebay_synchro_erreur") or "",
        "sur_ebay": un("SELECT COUNT(*) FROM ebay_annonces WHERE statut = 'en_ligne'"),
        "a_expedier": un("SELECT COUNT(*) FROM ebay_ventes WHERE statut_envoi = 'a_expedier' AND annulee = 0"),
        "a_verifier": un("SELECT COUNT(*) FROM ebay_ventes v LEFT JOIN pieces p ON p.id = v.piece_id"
                         " WHERE (v.piece_id IS NULL AND v.annulee = 0 AND v.statut_envoi = 'a_expedier')"
                         " OR (v.annulee = 1 AND v.sortie_auto = 1 AND p.statut = 'vendue')"),
    }


def nouvelles_ventes(conn, limite: int = 5) -> list[dict]:
    lignes = conn.execute(
        "SELECT v.commande_id, v.ligne_id, v.titre, v.montant, v.acheteur, v.bac_code, v.emplacement, p.code"
        " FROM ebay_ventes v LEFT JOIN pieces p ON p.id = v.piece_id"
        " WHERE v.vue = 0 AND v.annulee = 0 ORDER BY v.vendue_le DESC LIMIT ?", (limite,)).fetchall()
    return [dict(x) for x in lignes]


def marquer_vues(conn, cles: list[tuple[str, str]] | None = None) -> None:
    if cles is None:
        conn.execute("UPDATE ebay_ventes SET vue = 1 WHERE vue = 0")
    else:
        conn.executemany("UPDATE ebay_ventes SET vue = 1 WHERE commande_id = ? AND ligne_id = ?", cles)


def synchroniser(chemin_db, annonces: bool = True, ventes: bool = True, complet: bool = False) -> dict:
    """Un passage complet (ventes puis annonces) avec sa propre connexion. Ne lève pas d'erreur."""
    if not _verrou.acquire(blocking=False):
        return {"ok": False, "message": "Synchronisation déjà en cours."}
    _en_cours.update(actif=True, quoi="ventes" if ventes else "annonces")
    conn = db.connecter(chemin_db)
    resultat: dict = {"ok": True}
    try:
        if not compte.connecte(compte.reglages(conn)):
            return {"ok": False, "message": "Compte eBay non connecté."}
        if ventes:
            resultat["ventes"] = synchroniser_ventes(conn, complet=complet)
            # Le stock fait foi : quantités des annonces de produits recalées sur les pièces disponibles.
            _en_cours["quoi"] = "quantités"
            resultat["quantites"] = produits_ebay.corriger_quantites(conn)
            conn.commit()
        if annonces:
            _en_cours["quoi"] = "annonces"
            resultat["annonces"] = importer_annonces(conn)
        compte.enregistrer(conn, {"ebay_synchro_erreur": ""})
        conn.commit()
    except Exception as exc:  # noqa: BLE001 - on garde la dernière erreur pour l'afficher
        conn.rollback()
        message = str(exc) if isinstance(exc, (ErreurEbay, ErreurMetier)) else f"Erreur inattendue : {exc}"
        journal.warning("Synchronisation eBay : %s", message)
        compte.enregistrer(conn, {"ebay_synchro_erreur": message[:500]})
        conn.commit()
        resultat = {"ok": False, "message": message}
    finally:
        conn.close()
        _en_cours.update(actif=False, quoi="", resultat=resultat)
        _verrou.release()
    return resultat


def lancer_en_arriere_plan(chemin_db, annonces: bool = True, ventes: bool = True, complet: bool = False) -> bool:
    if en_cours():
        return False
    threading.Thread(target=synchroniser, args=(chemin_db, annonces, ventes, complet), daemon=True,
                     name="synchro-ebay").start()
    return True


def _a_faire(horodatage: str, intervalle: int) -> bool:
    try:
        return time.time() - float(horodatage) >= intervalle
    except (TypeError, ValueError):
        return True


def demarrer(chemin_db) -> threading.Thread:
    """Synchronisation automatique tant que le logiciel est ouvert."""
    def boucle():
        time.sleep(5)
        while True:
            try:
                conn = db.connecter(chemin_db)
                try:
                    r = compte.reglages(conn)
                finally:
                    conn.close()
                if compte.connecte(r):
                    ventes = _a_faire(r.get("ebay_synchro_ventes_le"), INTERVALLE_VENTES)
                    annonces = _a_faire(r.get("ebay_synchro_annonces_le"), INTERVALLE_ANNONCES)
                    if ventes or annonces:
                        synchroniser(chemin_db, annonces=annonces, ventes=ventes)
            except Exception:  # noqa: BLE001 - la boucle ne doit jamais s'arrêter
                journal.exception("Boucle de synchronisation eBay")
            time.sleep(30)

    t = threading.Thread(target=boucle, daemon=True, name="synchro-ebay-auto")
    t.start()
    return t
