"""Parcours guidé : où en est une palette (ou un Mac), et quelle est la prochaine étape.

Lecture seule : ces fonctions comptent ce qui est déjà en base pour l'affichage, elles ne
changent rien. Chaque étape : {cle, titre, etat (fait | encours | afaire), detail, action}.
« action » décrit le bouton de la prochaine étape : {texte, url} ou {texte, codes} (impression).
"""

from __future__ import annotations

from flask import url_for


def _etapes(liste: list[dict]) -> dict:
    """Marque la première étape non faite comme « en cours » ; renvoie aussi la prochaine action."""
    courante = None
    for e in liste:
        if e.get("fait"):
            e["etat"] = "fait"
        elif courante is None:
            e["etat"] = "encours"
            courante = e
        else:
            e["etat"] = "afaire"
    faites = sum(1 for e in liste if e["etat"] == "fait")
    return {"etapes": liste, "prochaine": courante, "faites": faites, "total": len(liste),
            "termine": courante is None}


def _a_etiqueter(conn, condition: str, valeurs: tuple) -> list[str]:
    """Pièces dont l'étiquette n'est jamais sortie (ni envoyée, ni imprimée)."""
    return [r[0] for r in conn.execute(
        "SELECT p.code FROM pieces p JOIN macs m ON m.id = p.mac_id WHERE " + condition +
        " AND p.statut != 'rebut' AND NOT EXISTS (SELECT 1 FROM impressions i WHERE i.code = p.code"
        " AND i.statut IN ('envoyee', 'imprimee', 'en_attente')) ORDER BY p.id", valeurs)]


def palette(conn, lot) -> dict:
    """Les 7 étapes d'une palette, de la réception au rangement des pièces."""
    lid = lot["id"]
    un = lambda sql, *v: conn.execute(sql, v).fetchone()[0]  # noqa: E731
    nb_macs = un("SELECT COUNT(*) FROM macs WHERE lot_id = ?", lid)
    a_valider = conn.execute("SELECT id FROM imports WHERE lot_id = ? AND statut = 'a_valider' ORDER BY id DESC",
                             (lid,)).fetchone()
    a_identifier = un("SELECT COUNT(*) FROM macs WHERE lot_id = ? AND statut IN ('a_diagnostiquer', 'diagnostique')"
                      " AND (reference IS NULL OR couleur IS NULL OR modele_id IS NULL)", lid)
    sans_grade = un("SELECT COUNT(*) FROM macs WHERE lot_id = ? AND statut IN ('a_diagnostiquer', 'diagnostique')"
                    " AND grade IS NULL", lid)
    a_diagnostiquer = conn.execute("SELECT code FROM macs WHERE lot_id = ? AND statut = 'a_diagnostiquer' ORDER BY id",
                                   (lid,)).fetchall()
    commence = un("SELECT COUNT(*) FROM macs WHERE lot_id = ? AND statut != 'a_diagnostiquer'", lid) > 0
    a_demonter = conn.execute("SELECT code FROM macs WHERE lot_id = ? AND statut IN ('a_diagnostiquer', 'diagnostique')"
                              " ORDER BY statut = 'diagnostique' DESC, id", (lid,)).fetchall()
    nb_pieces = un("SELECT COUNT(*) FROM pieces p JOIN macs m ON m.id = p.mac_id WHERE m.lot_id = ? AND p.statut != 'rebut'",
                   lid)
    etiquettes = _a_etiqueter(conn, "m.lot_id = ?", (lid,))
    a_ranger = un("SELECT COUNT(*) FROM pieces p JOIN macs m ON m.id = p.mac_id WHERE m.lot_id = ?"
                  " AND p.statut IN ('en_stock', 'interne') AND p.bac_id IS NULL", lid)
    code = lot["code"]
    return _etapes([
        {"cle": "reception", "titre": "Réceptionner", "fait": nb_macs > 0 and not a_valider,
         "detail": f"{nb_macs} Mac" if nb_macs else "aucun Mac",
         "action": {"texte": "Vérifier et créer les Mac", "url": url_for("stock.import_apercu", import_id=a_valider["id"])}
         if a_valider else {"texte": "Importer la liste ou la facture", "url": url_for("stock.reception", lot=code)}},
        {"cle": "identifier", "titre": "Identifier", "fait": nb_macs > 0 and a_identifier == 0,
         "detail": f"{a_identifier} à compléter" if a_identifier else "complet",
         "action": {"texte": "Identifier les Mac", "url": url_for("stock.lot_identifier", code=code)}},
        {"cle": "verifier", "titre": "Vérifier", "fait": nb_macs > 0 and a_identifier == 0 and (sans_grade == 0 or commence),
         "detail": f"{sans_grade} sans grade" if sans_grade and not commence else "grade, couleur",
         "action": {"texte": "Vérifier les informations", "url": url_for("stock.lot_identifier", code=code)}},
        {"cle": "diagnostic", "titre": "Diagnostiquer", "fait": nb_macs > 0 and not a_diagnostiquer,
         "detail": f"{len(a_diagnostiquer)} à tester" if a_diagnostiquer else "fait",
         "action": {"texte": f"Diagnostiquer {a_diagnostiquer[0]['code']}",
                    "url": url_for("stock.mac_diagnostic", code=a_diagnostiquer[0]["code"])} if a_diagnostiquer else None},
        {"cle": "demontage", "titre": "Démonter", "fait": nb_macs > 0 and not a_demonter,
         "detail": f"{len(a_demonter)} à démonter" if a_demonter else "fait",
         "action": {"texte": f"Démonter {a_demonter[0]['code']}",
                    "url": url_for("stock.mac_demontage", code=a_demonter[0]["code"])} if a_demonter else None},
        {"cle": "etiquettes", "titre": "Étiqueter", "fait": nb_pieces > 0 and not etiquettes,
         "detail": f"{len(etiquettes)} à imprimer" if etiquettes else (f"{nb_pieces} pièce(s)" if nb_pieces else "—"),
         "action": {"texte": f"Imprimer {len(etiquettes)} étiquette(s)", "codes": etiquettes} if etiquettes else None},
        {"cle": "rangement", "titre": "Ranger", "fait": nb_pieces > 0 and a_ranger == 0,
         "detail": f"{a_ranger} à ranger" if a_ranger else ("rangées" if nb_pieces else "—"),
         "action": {"texte": f"Ranger {a_ranger} pièce(s)", "url": url_for("stock.bacs")} if a_ranger else None},
    ])


def mac(conn, m) -> dict:
    """Les étapes d'un Mac : identifier, diagnostiquer, démonter, étiqueter, ranger."""
    un = lambda sql, *v: conn.execute(sql, v).fetchone()[0]  # noqa: E731
    vendu = m["statut"] in ("vendu_entier", "recycle")
    identifie = bool(m["reference"] and m["couleur"] and m["modele_id"])
    nb_pieces = un("SELECT COUNT(*) FROM pieces WHERE mac_id = ? AND statut != 'rebut'", m["id"])
    etiquettes = _a_etiqueter(conn, "p.mac_id = ?", (m["id"],))
    a_ranger = un("SELECT COUNT(*) FROM pieces WHERE mac_id = ? AND statut IN ('en_stock', 'interne') AND bac_id IS NULL",
                  m["id"])
    code = m["code"]
    return _etapes([
        {"cle": "identifier", "titre": "Identifier", "fait": identifie or vendu,
         "detail": "référence, couleur, année" if not identifie else (m["reference"] or ""),
         "action": {"texte": "Compléter l'identification", "url": url_for("stock.mac", code=code) + "#identification"}},
        {"cle": "diagnostic", "titre": "Diagnostiquer", "fait": bool(m["diagnostic_le"]) or m["statut"] != "a_diagnostiquer",
         "detail": "fait" if m["diagnostic_le"] else "à faire",
         "action": {"texte": "Faire le diagnostic", "url": url_for("stock.mac_diagnostic", code=code)}},
        {"cle": "demontage", "titre": "Démonter", "fait": m["statut"] not in ("a_diagnostiquer", "diagnostique"),
         "detail": f"{nb_pieces} pièce(s)" if nb_pieces else "à faire",
         "action": {"texte": "Démonter", "url": url_for("stock.mac_demontage", code=code)}},
        {"cle": "etiquettes", "titre": "Étiqueter", "fait": (nb_pieces > 0 or vendu) and not etiquettes,
         "detail": f"{len(etiquettes)} à imprimer" if etiquettes else "—",
         "action": {"texte": f"Imprimer {len(etiquettes)} étiquette(s)", "codes": etiquettes} if etiquettes else None},
        {"cle": "rangement", "titre": "Ranger", "fait": (nb_pieces > 0 or vendu) and a_ranger == 0,
         "detail": f"{a_ranger} à ranger" if a_ranger else "—",
         "action": {"texte": f"Ranger {a_ranger} pièce(s)", "url": url_for("stock.bacs")} if a_ranger else None},
    ])
