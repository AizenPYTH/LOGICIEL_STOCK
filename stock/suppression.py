"""Suppression d'un Mac, d'une palette ou d'une pièce — avec garde-fous.

Rien de ce qui a une suite commerciale n'est supprimé : une pièce vendue, réservée
pour une commande eBay, liée à une vente ou en vente sur eBay bloque la suppression
(le message dit laquelle et quoi faire). Une sauvegarde complète est faite juste
avant (Fiabilité → Sauvegardes, type « Avant suppression ») et l'historique garde
la trace : « MAC-012 supprimé par Ali — A1708 Gris sidéral, 3 pièces ».

Les codes ne sont jamais réutilisés (compteurs) : une ancienne étiquette scannée
ne peut pas tomber sur un autre objet.
"""

from __future__ import annotations

from .services import ErreurMetier, journaliser


def _bloquants_pieces(conn, pieces) -> list[str]:
    bloquants = []
    for p in pieces:
        if p["statut"] == "vendue":
            bloquants.append(f"{p['code']} est vendue (gardée pour l'historique des ventes).")
            continue
        if p["statut"] == "reservee" or conn.execute("SELECT 1 FROM ventes_pieces WHERE piece_id = ?", (p["id"],)).fetchone():
            bloquants.append(f"{p['code']} est réservée pour une commande eBay.")
            continue
        if conn.execute("SELECT 1 FROM ebay_ventes WHERE piece_id = ?", (p["id"],)).fetchone():
            bloquants.append(f"{p['code']} est liée à une vente eBay.")
            continue
        if conn.execute("SELECT 1 FROM annonces WHERE piece_id = ? AND statut = 'publiee'", (p["id"],)).fetchone() or \
                conn.execute("SELECT 1 FROM ebay_annonces WHERE piece_id = ? AND statut = 'en_ligne'", (p["id"],)).fetchone():
            bloquants.append(f"{p['code']} est en vente sur eBay : terminez l'annonce d'abord.")
            continue
        if p["statut"] == "en_stock" and p["groupe_id"]:
            produit = conn.execute(
                "SELECT pr.code FROM produits pr JOIN annonces a ON a.produit_id = pr.id"
                " WHERE pr.groupe_id = ? AND a.statut = 'publiee'", (p["groupe_id"],)).fetchone()
            if produit:
                bloquants.append(f"{p['code']} compte dans l'annonce eBay en ligne du produit {produit['code']} :"
                                 " diminuez la quantité ou terminez l'annonce d'abord.")
    return bloquants


def _pieces_du_mac(conn, mac_id: int):
    return conn.execute("SELECT * FROM pieces WHERE mac_id = ? ORDER BY id", (mac_id,)).fetchall()


def bilan_mac(conn, mac) -> dict:
    """Ce que la suppression emporterait, et ce qui l'empêche."""
    pieces = _pieces_du_mac(conn, mac["id"])
    bloquants = []
    if mac["statut"] == "vendu_entier":
        bloquants.append(f"{mac['code']} a été vendu entier (gardé pour l'historique des ventes).")
    bloquants += _bloquants_pieces(conn, pieces)
    return {"code": mac["code"], "pieces": len(pieces), "codes_pieces": [p["code"] for p in pieces],
            "bloquants": bloquants}


def bilan_lot(conn, lot) -> dict:
    macs = conn.execute("SELECT * FROM macs WHERE lot_id = ? ORDER BY id", (lot["id"],)).fetchall()
    bloquants, pieces = [], 0
    for m in macs:
        b = bilan_mac(conn, m)
        bloquants += b["bloquants"]
        pieces += b["pieces"]
    documents = conn.execute("SELECT COUNT(*) FROM documents WHERE lot_id = ?", (lot["id"],)).fetchone()[0]
    frais = conn.execute("SELECT COUNT(*) FROM frais_lots WHERE lot_id = ?", (lot["id"],)).fetchone()[0]
    return {"code": lot["code"], "macs": len(macs), "pieces": pieces, "documents": documents, "frais": frais,
            "bloquants": bloquants}


def bilan_piece(conn, piece) -> dict:
    enfants = conn.execute("SELECT * FROM pieces WHERE parent_id = ?", (piece["id"],)).fetchall()
    return {"code": piece["code"], "enfants": [e["code"] for e in enfants],
            "bloquants": _bloquants_pieces(conn, [piece, *enfants])}


def _nettoyer_produits(conn, groupe_ids) -> None:
    """Produit resté sans aucune pièce : son brouillon d'annonce part avec lui.

    Un produit qui a des photos, une annonce en ligne ou terminée, ou une vente, est gardé :
    une future pièce identique le retrouvera (même groupe) avec ses photos et son texte.
    """
    for gid in {g for g in groupe_ids if g}:
        if conn.execute("SELECT 1 FROM pieces WHERE groupe_id = ?", (gid,)).fetchone():
            continue
        produit = conn.execute("SELECT id FROM produits WHERE groupe_id = ?", (gid,)).fetchone()
        if produit:
            pid = produit["id"]
            garde = (conn.execute("SELECT 1 FROM photos WHERE produit_id = ?", (pid,)).fetchone()
                     or conn.execute("SELECT 1 FROM annonces WHERE produit_id = ? AND statut IN ('publiee', 'terminee')",
                                     (pid,)).fetchone()
                     or conn.execute("SELECT 1 FROM ebay_ventes WHERE produit_id = ?", (pid,)).fetchone()
                     or conn.execute("SELECT 1 FROM ebay_annonces WHERE produit_id = ?", (pid,)).fetchone())
            if garde:
                continue
            conn.execute("DELETE FROM annonces WHERE produit_id = ?", (pid,))
            conn.execute("DELETE FROM produits WHERE id = ?", (pid,))
        conn.execute("DELETE FROM groupes WHERE id = ?", (gid,))


def _effacer_pieces(conn, pieces) -> None:
    ids = [p["id"] for p in pieces]
    if not ids:
        return
    groupes = [p["groupe_id"] for p in pieces]
    marques = ",".join("?" * len(ids))
    codes = [p["code"] for p in pieces]
    conn.execute(f"UPDATE pieces SET parent_id = NULL WHERE parent_id IN ({marques})", ids)
    # Brouillons d'annonce (jamais une annonce en ligne : vérifié avant) et étiquettes pas encore imprimées.
    conn.execute(f"DELETE FROM annonces WHERE piece_id IN ({marques}) AND statut != 'publiee'", ids)
    conn.execute(f"DELETE FROM impressions WHERE statut = 'en_attente' AND code IN ({','.join('?' * len(codes))})", codes)
    conn.execute(f"DELETE FROM pieces WHERE id IN ({marques})", ids)
    _nettoyer_produits(conn, groupes)


def _sauvegarde(conn, donnees, operateur, note: str) -> None:
    if donnees is None:
        return
    from . import sauvegardes
    try:
        sauvegardes.creer(conn, donnees, "avant-suppression", operateur, note)
    except Exception as exc:   # noqa: BLE001 — sans sauvegarde, on ne supprime pas
        raise ErreurMetier(f"Sauvegarde impossible avant la suppression ({exc}) : rien n'a été supprimé.") from exc


def supprimer_mac(conn, operateur, mac, donnees=None, sauvegarder: bool = True) -> dict:
    b = bilan_mac(conn, mac)
    if b["bloquants"]:
        raise ErreurMetier("Suppression impossible : " + " ".join(b["bloquants"][:5])
                           + (f" (+{len(b['bloquants']) - 5} autre(s))" if len(b["bloquants"]) > 5 else ""))
    if sauvegarder:
        _sauvegarde(conn, donnees, operateur, f"Avant suppression de {mac['code']}")
    _effacer_pieces(conn, _pieces_du_mac(conn, mac["id"]))
    conn.execute("DELETE FROM impressions WHERE statut = 'en_attente' AND code = ?", (mac["code"],))
    conn.execute("DELETE FROM macs WHERE id = ?", (mac["id"],))
    details = " ".join(x for x in [mac["reference"], mac["couleur"], f"n° série {mac['numero_serie']}"
                                   if mac["numero_serie"] else None] if x)
    journaliser(conn, operateur, mac["code"], "Mac supprimé",
                (details + " — " if details else "") + f"{b['pieces']} pièce(s) supprimée(s)"
                + (f" : {', '.join(b['codes_pieces'][:20])}" if b["codes_pieces"] else ""))
    lot = conn.execute("SELECT code FROM lots WHERE id = ?", (mac["lot_id"],)).fetchone()
    if lot:
        journaliser(conn, operateur, lot["code"], "Mac supprimé", mac["code"])
    return b


def supprimer_macs(conn, operateur, macs, donnees=None) -> list[str]:
    """Plusieurs Mac d'un coup : tout ou rien, une seule sauvegarde."""
    bloquants = [x for m in macs for x in bilan_mac(conn, m)["bloquants"]]
    if bloquants:
        raise ErreurMetier("Suppression impossible : " + " ".join(bloquants[:5])
                           + (f" (+{len(bloquants) - 5} autre(s))" if len(bloquants) > 5 else ""))
    if not macs:
        raise ErreurMetier("Aucun Mac choisi.")
    _sauvegarde(conn, donnees, operateur, f"Avant suppression de {len(macs)} Mac")
    for m in macs:
        supprimer_mac(conn, operateur, m, sauvegarder=False)
    return [m["code"] for m in macs]


def supprimer_lot(conn, operateur, lot, donnees=None) -> dict:
    b = bilan_lot(conn, lot)
    if b["bloquants"]:
        raise ErreurMetier("Suppression de la palette impossible : " + " ".join(b["bloquants"][:5])
                           + (f" (+{len(b['bloquants']) - 5} autre(s))" if len(b["bloquants"]) > 5 else ""))
    _sauvegarde(conn, donnees, operateur, f"Avant suppression de la palette {lot['code']}")
    for m in conn.execute("SELECT * FROM macs WHERE lot_id = ?", (lot["id"],)).fetchall():
        supprimer_mac(conn, operateur, m, sauvegarder=False)
    # Documents, imports et frais de la palette partent avec elle (ON DELETE CASCADE) ;
    # les fichiers des documents restent dans la sauvegarde faite juste avant.
    conn.execute("DELETE FROM lots WHERE id = ?", (lot["id"],))
    journaliser(conn, operateur, lot["code"], "Palette supprimée",
                f"{lot['fournisseur']} — {b['macs']} Mac, {b['pieces']} pièce(s), {b['documents']} document(s),"
                f" {b['frais']} frais")
    return b


def supprimer_lots(conn, operateur, lots, donnees=None) -> dict:
    """Plusieurs palettes d'un coup, une seule sauvegarde. Une palette bloquée (pièce vendue, réservée,
    en ligne…) est gardée et signalée ; les autres sont supprimées."""
    faits, refus = [], []
    a_faire = []
    for lot in lots:
        b = bilan_lot(conn, lot)
        if b["bloquants"]:
            refus.append(f"{lot['code']} gardée : " + " ".join(b["bloquants"][:2]))
        else:
            a_faire.append(lot)
    if a_faire:
        _sauvegarde(conn, donnees, operateur, f"Avant suppression de {len(a_faire)} palette(s)")
        for lot in a_faire:
            for m in conn.execute("SELECT * FROM macs WHERE lot_id = ?", (lot["id"],)).fetchall():
                supprimer_mac(conn, operateur, m, sauvegarder=False)
            b = bilan_lot(conn, lot)
            conn.execute("DELETE FROM lots WHERE id = ?", (lot["id"],))
            journaliser(conn, operateur, lot["code"], "Palette supprimée", f"{lot['fournisseur']} — suppression groupée")
            faits.append(lot["code"])
    return {"faits": faits, "refus": refus}


def supprimer_piece(conn, operateur, piece, donnees=None) -> dict:
    b = bilan_piece(conn, piece)
    if b["bloquants"]:
        raise ErreurMetier("Suppression impossible : " + " ".join(b["bloquants"][:5]))
    _sauvegarde(conn, donnees, operateur, f"Avant suppression de {piece['code']}")
    enfants = conn.execute("SELECT * FROM pieces WHERE parent_id = ?", (piece["id"],)).fetchall()
    _effacer_pieces(conn, [*enfants, piece])
    mac = conn.execute("SELECT code FROM macs WHERE id = ?", (piece["mac_id"],)).fetchone()
    journaliser(conn, operateur, piece["code"], "Pièce supprimée",
                (f"du {mac['code']}" if mac else "") + (f" — avec {', '.join(b['enfants'])}" if b["enfants"] else ""))
    return b


ACTIONS_SUPPRESSION = ("Mac supprimé", "Pièce supprimée", "Palette supprimée")


def trace_suppression(conn, code: str):
    """Si ce code a été supprimé : la ligne d'historique (date, opérateur, détails), sinon None."""
    if not code:
        return None
    return conn.execute(
        f"SELECT * FROM historique WHERE objet = ? AND action IN ({','.join('?' * len(ACTIONS_SUPPRESSION))})"
        " ORDER BY id DESC LIMIT 1", (code.strip().upper(), *ACTIONS_SUPPRESSION)).fetchone()
