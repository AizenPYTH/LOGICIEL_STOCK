"""Contrôle d'envoi : on scanne la pièce au moment de faire le colis d'une vente eBay.

Le logiciel dit tout de suite si c'est la bonne pièce (OK) ou non (et pourquoi), et garde
chaque scan comme preuve : quelle pièce, pour quelle commande, quand, par qui.

- pièce réservée pour cette vente : OK, elle passe « dans le colis » et sort du stock ;
- pièce identique (même produit) encore en stock : OK, elle remplace la pièce réservée
  (qui reste en stock) ;
- pièce reliée à cette vente (ancienne annonce par pièce) : OK ;
- tout le reste (autre produit, réservée pour une autre commande, déjà vendue…) : NON.
"""

from __future__ import annotations

from . import services
from .services import ErreurMetier, journaliser, maintenant


def vente(conn, commande_id: str, ligne_id: str):
    return conn.execute(
        "SELECT v.*, pr.code AS produit_code, g.libelle AS produit_libelle, pr.groupe_id AS produit_groupe_id"
        " FROM ebay_ventes v LEFT JOIN produits pr ON pr.id = v.produit_id LEFT JOIN groupes g ON g.id = pr.groupe_id"
        " WHERE v.commande_id = ? AND v.ligne_id = ?", (commande_id, ligne_id)).fetchone()


def attendu(conn, v) -> dict:
    """Ce que l'acheteur a acheté : le produit (libellé), la quantité et les pièces réservées."""
    from .ebay import produits_ebay
    pieces = produits_ebay.pieces_de_vente(conn, v["commande_id"], v["ligne_id"]) if v["produit_id"] else []
    libelle = v["produit_libelle"]
    groupe_id = v["produit_groupe_id"]
    piece_liee = None
    if v["piece_id"]:
        piece_liee = conn.execute("SELECT p.code, p.groupe_id, g.libelle, c.nom AS categorie FROM pieces p"
                                  " JOIN categories c ON c.id = p.categorie_id LEFT JOIN groupes g ON g.id = p.groupe_id"
                                  " WHERE p.id = ?", (v["piece_id"],)).fetchone()
        if piece_liee:
            libelle = libelle or piece_liee["libelle"] or piece_liee["categorie"]
            groupe_id = groupe_id or piece_liee["groupe_id"]
    prepares = sum(1 for x in pieces if x["statut_vente"] == "preparee")
    return {"libelle": libelle or v["titre"], "groupe_id": groupe_id, "quantite": v["quantite"] or 1,
            "pieces": pieces, "prepares": prepares, "piece_liee": piece_liee["code"] if piece_liee else None}


def controles(conn, commande_id: str, ligne_id: str) -> list:
    return conn.execute("SELECT * FROM controles_envoi WHERE commande_id = ? AND ligne_id = ? ORDER BY id DESC",
                        (commande_id, ligne_id)).fetchall()


def ventes_controlees(conn) -> set:
    return {(r[0], r[1]) for r in conn.execute("SELECT DISTINCT commande_id, ligne_id FROM controles_envoi WHERE resultat = 'ok'")}


def _garder(conn, operateur, v, code, piece_id, ok: bool, message: str) -> None:
    conn.execute("INSERT INTO controles_envoi (commande_id, ligne_id, code_scanne, piece_id, resultat, message, operateur,"
                 " horodatage) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (v["commande_id"], v["ligne_id"], code, piece_id, "ok" if ok else "erreur", message, operateur, maintenant()))
    journaliser(conn, operateur, code or v["commande_id"], "Contrôle d'envoi " + ("OK" if ok else "REFUSÉ"),
                f"commande {v['commande_id']} : {message}")


def controler(conn, operateur, commande_id: str, ligne_id: str, saisie: str) -> dict:
    """Vérifie la pièce scannée pour cette vente. Renvoie {ok, titre, message, scanne, complet}.

    Le résultat (OK ou non) est toujours enregistré : c'est la preuve de ce qui a été mis dans le colis.
    """
    from .ebay import produits_ebay
    v = vente(conn, commande_id, ligne_id)
    if not v:
        raise ErreurMetier("Vente introuvable.")
    saisie = (saisie or "").strip()
    if not saisie:
        raise ErreurMetier("Scannez l'étiquette de la pièce.")
    att = attendu(conn, v)
    trouve = services.resoudre(conn, saisie)
    code = trouve["code"] if trouve else saisie.upper()

    def non(message, piece=None):
        _garder(conn, operateur, v, code, piece["id"] if piece else None, False, message)
        return {"ok": False, "titre": "NON — ce n'est pas la bonne pièce", "message": message,
                "scanne": _decrire(piece) if piece else code, "complet": False}

    if v["annulee"]:
        return non("Commande annulée : n'envoyez rien.")
    if not trouve or trouve["type"] != "piece":
        return non(f"{code} n'est pas une pièce du stock" + (f" (c'est un {trouve['type']})" if trouve else "") + ".")
    p = services.piece_par_code(conn, code)
    resa = {x["code"]: x for x in att["pieces"]}

    if code in resa or (att["piece_liee"] == code):
        if code in resa and resa[code]["statut_vente"] == "preparee":
            message = f"{code} déjà vérifiée : elle est dans le colis."
        elif code in resa:
            produits_ebay.preparer_piece(conn, operateur, code)
            message = f"{code} est bien la pièce réservée pour cette commande."
        else:
            message = f"{code} est bien la pièce vendue avec cette annonce."
        return _ok(conn, operateur, v, code, p, message)

    if p["statut"] == "en_stock" and att["groupe_id"] and p["groupe_id"] == att["groupe_id"]:
        libre = next((x for x in att["pieces"] if x["statut_vente"] == "reservee"), None)
        if not libre:
            return non(f"Le colis est déjà complet ({att['quantite']} pièce(s)) : ne mettez pas {code}.", p)
        _remplacer(conn, operateur, v, libre["code"], p)
        produits_ebay.preparer_piece(conn, operateur, code)
        return _ok(conn, operateur, v, code, p,
                   f"{code} est identique au produit vendu ({att['libelle']}) : elle part à la place de {libre['code']},"
                   " qui reste en stock.")

    autre = conn.execute("SELECT commande_id FROM ventes_pieces WHERE piece_id = ? AND commande_id != ?",
                         (p["id"], v["commande_id"])).fetchone()
    if autre:
        return non(f"{code} est réservée pour une autre commande ({autre['commande_id']}). Reposez-la.", p)
    if p["statut"] not in ("en_stock", "reservee"):
        return non(f"{code} est « {services.STATUTS_PIECE.get(p['statut'], p['statut'])} » : elle ne peut pas partir.", p)
    return non(f"Vendu : {att['libelle']}. Scanné : {_decrire(p)}.", p)


def _decrire(p) -> str:
    return f"{p['code']} — {p['groupe_libelle'] or p['categorie']}" + (f" (grade {p['grade']})" if p["grade"] else "")


def _ok(conn, operateur, v, code, p, message) -> dict:
    _garder(conn, operateur, v, code, p["id"], True, message)
    att = attendu(conn, vente(conn, v["commande_id"], v["ligne_id"]))
    faits = att["prepares"] if att["pieces"] else 1
    complet = faits >= att["quantite"]
    suite = (f"Colis complet : {faits}/{att['quantite']} pièce(s) vérifiée(s)." if complet
             else f"{faits}/{att['quantite']} pièce(s) vérifiée(s) : scannez la suivante.")
    return {"ok": True, "titre": "OK — c'est bien la bonne pièce", "message": f"{message} {suite}",
            "scanne": _decrire(p), "complet": complet}


def _remplacer(conn, operateur, v, code_reserve: str, p) -> None:
    """La pièce scannée (identique, en stock) prend la réservation ; l'autre reste en stock."""
    ancienne = services.piece_par_code(conn, code_reserve)
    conn.execute("UPDATE pieces SET statut = 'en_stock' WHERE id = ? AND statut = 'reservee'", (ancienne["id"],))
    conn.execute("DELETE FROM ventes_pieces WHERE commande_id = ? AND ligne_id = ? AND piece_id = ?",
                 (v["commande_id"], v["ligne_id"], ancienne["id"]))
    conn.execute("INSERT INTO ventes_pieces (commande_id, ligne_id, piece_id, statut, maj_le) VALUES (?, ?, ?, 'reservee', ?)",
                 (v["commande_id"], v["ligne_id"], p["id"], maintenant()))
    conn.execute("UPDATE pieces SET statut = 'reservee' WHERE id = ?", (p["id"],))
    journaliser(conn, operateur, code_reserve, "Réservation transférée",
                f"remplacée par {p['code']} (identique) pour la commande {v['commande_id']} — reste en stock")
