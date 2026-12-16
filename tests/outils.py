"""Raccourcis de test : diagnostic par type de pièce et démontage de quelques pièces (version 2)."""

from stock import atelier


def diagnostiquer(conn, operateur, mac, resultats: dict, **infos) -> str:
    """resultats : {categorie_id: (etat, commentaire)} -> points de diagnostic correspondants."""
    codes = {c["id"]: c["code"] for c in conn.execute("SELECT id, code FROM categories")}
    points = conn.execute("SELECT id, pieces FROM points_diagnostic").fetchall()
    etats = {}
    for cid, (etat, commentaire) in resultats.items():
        point = next(p for p in points if codes[cid] in (p["pieces"] or "").split(","))
        etats[point["id"]] = (etat, commentaire)
    return atelier.enregistrer_diagnostic(conn, operateur, mac, etats, infos or None)


def demonter(conn, operateur, mac, pieces: list[dict], **options) -> list[str]:
    """pieces : [{categorie_id, quantite, description, dommage, dommage_note, grade, origine}] -> codes créés."""
    decisions = {
        int(p["categorie_id"]): {
            "decision": p.get("decision", "vente"), "quantite": p.get("quantite", 1), "description": p.get("description"),
            "dommage": p.get("dommage"), "dommage_note": p.get("dommage_note"), "grade": p.get("grade"),
            "origine": p.get("origine", "inconnue"),
        } for p in pieces
    }
    return atelier.appliquer_demontage(conn, operateur, mac, decisions, imprimer=False, **options)["crees"]
