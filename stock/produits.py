"""Regroupement des pièces commercialement identiques et produits commerciaux.

Quatre niveaux distincts :
- pièce physique   (pieces)   : un objet, un QR code, son propre historique ;
- groupe           (groupes)  : pièces interchangeables pour un acheteur (même type, même
                                 caractéristiques, même grade, même origine) ;
- produit          (produits) : la fiche commerciale du groupe (code PR-00012 = SKU eBay) ;
- annonce eBay     (annonces) : la mise en vente du produit, avec une quantité.

Une pièce avec un dommage particulier n'est jamais mélangée aux autres : elle forme
son propre groupe (photos et description à part).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from . import apple

GRADES = {"A": "Grade A", "B": "Grade B", "C": "Grade C", "HS": "HS — pour pièces"}
# Grades propres aux écrans (fiche « Grades des écrans ») : D marche (petit défaut), N, E, X sont pour pièces.
GRADES_ECRAN = {"D": "D — petit défaut (bas de l'écran cassé)", "N": "N — nappe (dysfonctionne quand on la bouge)",
                "E": "E — eau dans l'écran", "X": "X — écran noir"}
GRADES_TOUS = {**GRADES, **GRADES_ECRAN}
GRADES_POUR_PIECES = ("HS", "N", "E", "X")
TITRES_GRADE = {"HS": "HS Pour Pièces", "D": "Grade D Bas Cassé", "N": "Nappe HS Pour Pièces",
                "E": "Eau HS Pour Pièces", "X": "Écran Noir HS Pour Pièces"}


def pour_pieces(grade) -> bool:
    return grade in GRADES_POUR_PIECES


def titre_grade(grade, categorie_code=None) -> str:
    """Fin du titre eBay selon le grade : « Grade A », « HS Pour Pièces », « Écran Noir HS Pour Pièces »…"""
    if grade in TITRES_GRADE:
        return TITRES_GRADE[grade]
    return f"Grade {grade}" if grade and categorie_code in GRADE_AFFICHE else ""
ORIGINES = {
    "apple": "Original Apple",
    "compatible": "Compatible",
    "reconditionne": "Reconditionné",
    "inconnue": "Origine inconnue",
}
CLAVIERS = ["AZERTY (FR)", "QWERTY (US)", "QWERTY (UK)", "QWERTY (International)", "QWERTZ (DE/CH)", "QWERTY (IT)",
            "QWERTY (ES)", "QWERTY (Scandinave)", "Arabe", "Autre"]

# Libellés des caractéristiques
_NOMS_ATTRIBUTS = {"reference": "Référence Apple", "annee": "Année", "couleur": "Couleur", "processeur": "Processeur",
                   "ram": "RAM", "ssd": "SSD", "clavier": "Clavier", "contenu": "Contenu"}


def _maintenant() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def attributs_mac(conn, mac) -> dict:
    """Caractéristiques du Mac recopiées sur chaque pièce qui en sort."""
    m = apple.modele(conn, mac["modele_id"])
    p = apple.processeur(conn, mac["processeur_id"])
    famille = m["famille"] if m else None
    pouces = m["pouces"] if m else None
    if not m and mac["reference"]:
        # Année inconnue : la famille et la taille restent sûres si toutes les années de la référence concordent.
        variantes = {(x["famille"], x["pouces"]) for x in apple.modeles(conn, reference=mac["reference"])}
        if len(variantes) == 1:
            famille, pouces = variantes.pop()
    return {
        "reference": mac["reference"] or (m["reference"] if m else None),
        "famille": famille,
        "pouces": pouces,
        "annee": m["annee"] if m else None,
        "periode": m["periode"] if m else None,
        "couleur": mac["couleur"],
        "processeur": apple.processeur_court(p) or None,
        "processeur_nom": apple.nom_processeur(p) or None,
        "ram": mac["ram_go"],
        "ssd": mac["ssd_go"],
        "clavier": mac["clavier"],
        "ram_soudee": bool(m["ram_soudee"]) if m else None,
        "ssd_soude": bool(m["ssd_soude"]) if m else None,
    }


def lire_attributs(piece) -> dict:
    try:
        return json.loads(piece["attributs"] or "{}")
    except (ValueError, TypeError):
        return {}


def _attributs_utiles(categorie, attrs: dict) -> list[str]:
    noms = [a for a in (categorie["attributs"] or "reference").split(",") if a]
    if categorie["code"] == "CM":
        if attrs.get("ram_soudee") is False:
            noms = [a for a in noms if a != "ram"]
        if attrs.get("ssd_soude") is False:
            noms = [a for a in noms if a != "ssd"]
    return noms


def _valeur(nom: str, v) -> str:
    if v in (None, ""):
        return "?"
    if nom == "contenu":
        return ",".join(sorted(v)) if isinstance(v, list) else str(v)
    return str(v)


def a_completer(categorie, piece, attrs: dict) -> list[str]:
    """Ce qui manque pour ranger la pièce avec ses semblables (pièces reprises de l'ancienne version…)."""
    manque = []
    if "reference" in _attributs_utiles(categorie, attrs) and not attrs.get("reference"):
        manque.append("référence du Mac (A1466…)")
    if not piece["grade"]:
        manque.append("grade")
    return manque


def cle_groupe(categorie, piece, attrs: dict) -> str:
    if piece["dommage"] or ("numero" in piece.keys() and piece["numero"]):
        # Défaut noté, ou numéro dans un carton (R-01 17) : une annonce pour cette pièce seule.
        return f"UNIQUE|{piece['code']}"
    morceaux = [categorie["code"]]
    for nom in _attributs_utiles(categorie, attrs):
        morceaux.append(f"{nom}={_valeur(nom, attrs.get(nom))}")
    morceaux.append(f"grade={piece['grade'] or '?'}")
    morceaux.append(f"origine={piece['origine'] or 'inconnue'}")
    return "|".join(morceaux)


def noms_contenu(conn, codes) -> list[str]:
    if not codes:
        return []
    noms = {r["code"]: r["nom"] for r in conn.execute("SELECT code, nom FROM categories")}
    return [noms.get(c, c).lower() for c in codes]


def libelle_groupe(conn, categorie, attrs: dict, grade, origine, dommage=False) -> str:
    """Nom lisible : « Carte mère — MacBook Pro 13" A1708 2017 · i5 2.3GHz · 8 Go — Grade A »."""
    morceaux = []
    modele = " ".join(str(x) for x in [attrs.get("famille"), f'{attrs["pouces"]:g}"' if attrs.get("pouces") else None,
                                         attrs.get("reference")] if x)
    if "annee" in _attributs_utiles(categorie, attrs) and attrs.get("annee"):
        modele += f" {attrs['annee']}"
    if modele:
        morceaux.append(modele)
    details = []
    for nom in _attributs_utiles(categorie, attrs):
        v = attrs.get(nom)
        if nom in ("reference", "annee") or v in (None, ""):
            continue
        if nom in ("ram", "ssd"):
            details.append(f"{nom.upper()} {v} Go")
        elif nom == "contenu":
            contenu = noms_contenu(conn, v)
            details.append("avec " + ", ".join(contenu) if contenu else "nu")
        else:
            details.append(str(v))
    texte = categorie["nom"] + (" — " + " ".join(morceaux) if morceaux else "")
    if details:
        texte += " · " + " · ".join(details)
    texte += f" — {GRADES.get(grade, 'grade ?')}"
    if origine == "apple":
        texte += " — Original Apple"
    if dommage:
        texte += " — défaut signalé"
    return texte


def regrouper(conn, piece_id: int) -> int | None:
    """Range la pièce dans son groupe (créé avec son produit au besoin). Renvoie l'id du groupe."""
    piece = conn.execute("SELECT * FROM pieces WHERE id = ?", (piece_id,)).fetchone()
    if piece is None:
        return None
    if piece["parent_id"] or piece["statut"] in ("integree", "interne", "rebut"):
        if piece["groupe_id"] and piece["statut"] not in ("vendue",):
            conn.execute("UPDATE pieces SET groupe_id = NULL WHERE id = ?", (piece_id,))
        return None
    if piece["statut"] == "vendue" and piece["groupe_id"]:
        return piece["groupe_id"]  # une pièce vendue garde le produit sous lequel elle est partie
    categorie = conn.execute("SELECT * FROM categories WHERE id = ?", (piece["categorie_id"],)).fetchone()
    attrs = lire_attributs(piece)
    if a_completer(categorie, piece, attrs):
        # Référence du Mac ou grade inconnus : jamais mélangée à d'autres pièces sous une même annonce.
        if piece["groupe_id"]:
            conn.execute("UPDATE pieces SET groupe_id = NULL WHERE id = ?", (piece_id,))
        return None
    cle = cle_groupe(categorie, piece, attrs)
    groupe = conn.execute("SELECT id FROM groupes WHERE cle = ?", (cle,)).fetchone()
    if groupe:
        groupe_id = groupe["id"]
    else:
        libelle = libelle_groupe(conn, categorie, attrs, piece["grade"], piece["origine"], bool(piece["dommage"]))
        couleur = attrs.get("couleur") if "couleur" in _attributs_utiles(categorie, attrs) else None
        groupe_id = conn.execute(
            "INSERT INTO groupes (cle, categorie_id, reference, couleur, grade, origine, attributs, libelle, cree_le)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (cle, categorie["id"], attrs.get("reference"), couleur, piece["grade"], piece["origine"],
             json.dumps({k: attrs.get(k) for k in _attributs_utiles(categorie, attrs)} | {
                 "famille": attrs.get("famille"), "pouces": attrs.get("pouces"), "processeur_nom": attrs.get("processeur_nom"),
                 "ram_soudee": attrs.get("ram_soudee"), "ssd_soude": attrs.get("ssd_soude")}, ensure_ascii=False),
             libelle, _maintenant())).lastrowid
        from .services import prochain_numero
        code = f"PR-{prochain_numero(conn, 'PRODUIT'):05d}"
        conn.execute("INSERT INTO produits (code, groupe_id, cree_le, maj_le) VALUES (?, ?, ?, ?)",
                     (code, groupe_id, _maintenant(), _maintenant()))
    if piece["groupe_id"] != groupe_id:
        conn.execute("UPDATE pieces SET groupe_id = ? WHERE id = ?", (groupe_id, piece_id))
    return groupe_id


# --------------------------------------------------------------------------
# Consultation
# --------------------------------------------------------------------------

SQL_PRODUIT = """
    SELECT pr.*, g.libelle, g.cle, g.categorie_id, g.reference, g.couleur, g.grade, g.origine, g.attributs,
           c.code AS categorie_code, c.nom AS categorie, c.nom_titre,
           (SELECT COUNT(*) FROM pieces p WHERE p.groupe_id = g.id AND p.statut = 'en_stock') AS disponibles,
           (SELECT COUNT(*) FROM pieces p WHERE p.groupe_id = g.id AND p.statut = 'reservee') AS reservees,
           (SELECT COUNT(*) FROM pieces p WHERE p.groupe_id = g.id AND p.statut = 'vendue') AS vendues,
           (SELECT COUNT(*) FROM pieces p WHERE p.groupe_id = g.id AND p.statut = 'en_stock' AND p.bac_id IS NULL) AS a_ranger,
           a.id AS annonce_id_local, a.statut AS annonce_statut, a.annonce_id AS ebay_item_id, a.quantite AS annonce_quantite,
           a.prix AS annonce_prix,
           (SELECT COUNT(*) FROM photos ph WHERE ph.produit_id = pr.id) AS nb_photos
    FROM produits pr
    JOIN groupes g ON g.id = pr.groupe_id
    JOIN categories c ON c.id = g.categorie_id
    LEFT JOIN annonces a ON a.produit_id = pr.id
"""


def produit_par_code(conn, code: str):
    return conn.execute(SQL_PRODUIT + " WHERE pr.code = ?", ((code or "").upper(),)).fetchone()


def produit_par_id(conn, produit_id):
    return conn.execute(SQL_PRODUIT + " WHERE pr.id = ?", (produit_id,)).fetchone()


def produit_de_piece(conn, piece):
    if not piece["groupe_id"]:
        return None
    return conn.execute(SQL_PRODUIT + " WHERE pr.groupe_id = ?", (piece["groupe_id"],)).fetchone()


def lister(conn, q: str = "", categorie: str = "", reference: str = "", grade: str = "", avec_stock: bool = True,
           annonce: str = "", limite: int = 500) -> list[sqlite3.Row]:
    sql = SQL_PRODUIT + " WHERE 1 = 1"
    args: list = []
    if q:
        sql += " AND (g.libelle LIKE ? OR pr.code LIKE ? OR g.reference LIKE ?)"
        args += [f"%{q}%"] * 3
    if categorie:
        sql += " AND c.code = ?"
        args.append(categorie)
    if reference:
        sql += " AND g.reference = ?"
        args.append(reference.upper())
    if grade:
        sql += " AND g.grade = ?"
        args.append(grade)
    if avec_stock:
        sql += " AND EXISTS (SELECT 1 FROM pieces p WHERE p.groupe_id = g.id AND p.statut IN ('en_stock', 'reservee'))"
    if annonce == "sans":
        sql += " AND (a.id IS NULL OR a.statut NOT IN ('publiee'))"
    elif annonce == "en_ligne":
        sql += " AND a.statut = 'publiee'"
    elif annonce == "brouillon":
        sql += " AND a.statut IN ('brouillon', 'erreur')"
    sql += " ORDER BY c.ordre, g.reference, g.libelle LIMIT ?"
    args.append(limite)
    return conn.execute(sql, args).fetchall()


def pieces_du_groupe(conn, groupe_id, statuts=("en_stock", "reservee")) -> list[sqlite3.Row]:
    from .services import SQL_PIECE
    marques = ",".join("?" * len(statuts))
    return conn.execute(SQL_PIECE + f" WHERE p.groupe_id = ? AND p.statut IN ({marques}) ORDER BY p.id",
                        (groupe_id, *statuts)).fetchall()


def caracteristiques(conn, produit) -> list[tuple[str, str]]:
    """Caractéristiques enregistrées, pour l'affichage et les annonces (jamais inventées)."""
    attrs = json.loads(produit["attributs"] or "{}")
    lignes = []
    if attrs.get("famille"):
        lignes.append(("Modèle", " ".join(str(x) for x in [attrs.get("famille"),
                                                           f'{attrs["pouces"]:g}"' if attrs.get("pouces") else None] if x)))
    for nom, v in attrs.items():
        if nom not in _NOMS_ATTRIBUTS or v in (None, ""):
            continue
        if nom == "processeur" and attrs.get("processeur_nom"):
            v = attrs["processeur_nom"]
        if nom in ("ram", "ssd"):
            v = f"{v} Go"
        if nom == "contenu":
            v = ", ".join(noms_contenu(conn, v)) or "aucun composant"
        if nom == "reference" and (produit["origine"] or "") != "apple":
            v = f"{v} (compatible)"
        lignes.append((_NOMS_ATTRIBUTS[nom], str(v)))
    lignes.append(("Grade", GRADES.get(produit["grade"], "non renseigné")))
    lignes.append(("Origine", ORIGINES.get(produit["origine"] or "inconnue")))
    return lignes


_ESSENTIELS_TC = ("CLA", "TRK", "BAT", "HP", "TB", "TID")
_MOTS_TITRE = {"CLA": "Clavier", "TRK": "Trackpad", "BAT": "Batterie", "HP": "HP", "TB": "Touch Bar", "TID": "Touch ID"}


GRADE_AFFICHE = ("ECR", "TC")    # le grade n'est écrit que pour l'écran complet et le top case


def contenu_titre(conn, contenu: list[str]) -> str:
    """Top case : « Clavier Complet » (tout est dedans) ou « Vide » ; le détail est dans la description."""
    essentiels = [c for c in contenu if c in _ESSENTIELS_TC]
    if {"CLA", "TRK", "BAT", "HP"} <= set(essentiels):
        return "Clavier Complet"
    if not essentiels:
        return "Vide"
    return "Incomplet"


ANNEES_DANS_TITRE = ("ECR", "TC")


def _annees_courtes(annees: list[int]) -> str:
    annees = sorted(set(annees))
    if not annees:
        return ""
    return str(annees[0]) if len(annees) == 1 else f"{annees[0]}-{annees[-1]}"


def titre_ecran(conn, produit) -> str:
    """Titre d'un écran complet, pensé pour la recherche eBay en français :
    « Écran ORIGINAL Apple MacBook Air 13" A1932 A2179 2018-2020 Gris Sidéral Grade A [défaut] ».
    80 caractères max : on retire d'abord le défaut, puis les années, « Apple », le modèle jumeau ;
    jamais ORIGINAL, la référence, la couleur ni le grade."""
    attrs = json.loads(produit["attributs"] or "{}")
    ref = produit["reference"] or ""
    jumeaux = apple.references_meme_ecran(ref) if ref else []
    annees = [] if attrs.get("annee") else [a for r in [ref, *jumeaux] if r for a in apple.annees_reference(conn, r)]
    annee = str(attrs["annee"]) if attrs.get("annee") else _annees_courtes(annees)
    famille = attrs.get("famille") or ""
    if not famille and ref:
        ms = apple.modeles(conn, reference=ref)
        famille = ms[0]["famille"] if ms else ""
    pouces = attrs.get("pouces")
    if not pouces and ref:
        ms = apple.modeles(conn, reference=ref)
        pouces = ms[0]["pouces"] if ms else None
    taille = f'{int(float(pouces))}"' if pouces else ""
    couleur = " ".join(m[:1].upper() + m[1:] for m in (produit["couleur"] or "").split())
    grade = titre_grade(produit["grade"], "ECR")
    defauts = []
    if str(produit["cle"]).startswith("UNIQUE|") and not pour_pieces(produit["grade"]):
        from .atelier import defauts_controle
        ligne = conn.execute("SELECT defauts FROM pieces WHERE groupe_id = ? AND defauts IS NOT NULL ORDER BY id LIMIT 1",
                             (produit["groupe_id"],)).fetchone()
        liste = defauts_controle("ECR")
        defauts = [liste[d][2] for d in ((ligne["defauts"] or "").split(",") if ligne else []) if d in liste]

    def composer(avec_defauts=2, avec_annee=True, avec_apple=True, avec_jumeaux=True):
        return " ".join(m for m in [
            "Écran", "ORIGINAL" if produit["origine"] == "apple" else None, "Apple" if avec_apple else None,
            famille or "MacBook", taille, ref, *(jumeaux if avec_jumeaux else []), annee if avec_annee else None,
            couleur, grade, *defauts[:avec_defauts]] if m)

    # Un défaut passe avant les années (l'acheteur le voit tout de suite, moins de retours).
    for essai in (dict(), dict(avec_defauts=1), dict(avec_defauts=1, avec_annee=False),
                  dict(avec_defauts=1, avec_annee=False, avec_apple=False), dict(avec_defauts=0),
                  dict(avec_defauts=0, avec_annee=False), dict(avec_defauts=0, avec_annee=False, avec_apple=False),
                  dict(avec_defauts=0, avec_annee=False, avec_apple=False, avec_jumeaux=False)):
        titre = composer(**essai)
        if len(titre) <= 80:
            return titre
    return titre[:80].rsplit(" ", 1)[0]


def titre_ebay(conn, produit, langue_couleur: str = "en") -> str:
    """Titre construit uniquement à partir des caractéristiques enregistrées (80 caractères max)."""
    if produit["categorie_code"] == "ECR" and produit["reference"]:
        return titre_ecran(conn, produit)
    attrs = json.loads(produit["attributs"] or "{}")
    original = produit["origine"] == "apple"
    annees = None
    if produit["categorie_code"] in ANNEES_DANS_TITRE and not attrs.get("annee"):
        # Pièce reçue seule (écran, top case) : elle va sur toutes les années de sa référence.
        annees = " ".join(str(x) for x in apple.annees_reference(conn, produit["reference"])) or None
    morceaux = ["ORIGINAL" if original else None, "Apple", attrs.get("famille"), produit["reference"], annees,
                produit["nom_titre"] or produit["categorie"]]
    if produit["categorie_code"] == "CM":
        morceaux += [str(attrs["annee"]) if attrs.get("annee") else None, attrs.get("processeur"),
                     f"{attrs['ram']}GB" if attrs.get("ram") else None, f"{attrs['ssd']}GB" if attrs.get("ssd") else None]
    if produit["categorie_code"] in ("SSD",) and attrs.get("ssd"):
        morceaux.append(f"{attrs['ssd']}GB")
    if produit["categorie_code"] in ("RAM",) and attrs.get("ram"):
        morceaux.append(f"{attrs['ram']}GB")
    if attrs.get("clavier") and produit["categorie_code"] in ("CLA", "TC"):
        morceaux.append(attrs["clavier"].split(" ")[0])
    if produit["categorie_code"] == "TC" and "contenu" in attrs:
        morceaux.append(contenu_titre(conn, attrs.get("contenu") or []))
    morceaux.append(apple.couleur_en(conn, produit["couleur"], langue_couleur) or None)
    morceaux.append(titre_grade(produit["grade"], produit["categorie_code"]) or None)  # HS toujours annoncée comme telle
    titre = " ".join(m for m in morceaux if m)
    if annees and len(titre) > 80:
        titre = " ".join(m for m in morceaux if m and m != annees)     # les années passent après le grade
    while len(titre) > 80:
        # On retire d'abord les éléments les moins utiles, jamais le modèle ni le grade
        for jetable in ("Apple ", "MacBook "):
            if jetable in titre and len(titre) > 80:
                titre = titre.replace(jetable, "", 1)
        if len(titre) > 80:
            titre = titre[:80].rsplit(" ", 1)[0]
    return titre


def condition_ebay(conn, grade: str | None) -> str:
    """État eBay selon le grade (réglable dans Paramètres > eBay)."""
    from .services import parametres
    p = parametres(conn)
    defaut = {"A": "USED_EXCELLENT", "B": "USED_VERY_GOOD", "C": "USED_GOOD", "D": "USED_ACCEPTABLE",
              "HS": "FOR_PARTS_OR_NOT_WORKING", "N": "FOR_PARTS_OR_NOT_WORKING", "E": "FOR_PARTS_OR_NOT_WORKING",
              "X": "FOR_PARTS_OR_NOT_WORKING"}
    return p.get(f"ebay_etat_grade_{grade}") or defaut.get(grade or "", "USED_GOOD")


def statistiques(conn) -> dict:
    un = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
    return {
        "produits": un("SELECT COUNT(*) FROM groupes g WHERE EXISTS (SELECT 1 FROM pieces p WHERE p.groupe_id = g.id"
                       " AND p.statut = 'en_stock')"),
        "pieces_vente": un("SELECT COUNT(*) FROM pieces WHERE statut = 'en_stock'"),
    }


def voisins(conn, produit) -> dict | None:
    """Produits du même type encore en stock, dans l'ordre modèle, couleur, grade, n° de sachet :
    pour passer de l'un à l'autre (« Suivant ») sans revenir à la liste."""
    codes = [r["code"] for r in conn.execute(
        "SELECT x.code FROM produits x JOIN groupes g ON g.id = x.groupe_id WHERE g.categorie_id = ?"
        " AND EXISTS (SELECT 1 FROM pieces p WHERE p.groupe_id = g.id AND p.statut IN ('en_stock', 'reservee'))"
        " ORDER BY COALESCE(g.reference, ''), COALESCE(g.couleur, ''), COALESCE(g.grade, ''),"
        " (SELECT MIN(COALESCE(b.code, '') || printf('%06d', COALESCE(p.numero, 0))) FROM pieces p"
        "  LEFT JOIN bacs b ON b.id = p.bac_id WHERE p.groupe_id = g.id), x.id",
        (produit["categorie_id"],))]
    if len(codes) < 2 or produit["code"] not in codes:
        return None
    i = codes.index(produit["code"])
    return {"precedente": codes[i - 1] if i > 0 else None, "suivante": codes[i + 1] if i + 1 < len(codes) else None,
            "rang": i + 1, "total": len(codes)}
