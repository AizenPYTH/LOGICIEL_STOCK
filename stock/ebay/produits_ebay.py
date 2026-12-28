"""Annonces eBay des produits : une annonce par groupe de pièces identiques, avec une quantité.

- SKU eBay = code du produit (PR-00012) ; quantité publiée = pièces disponibles du groupe.
- Chaque pièce physique garde son QR code. À la vente, le logiciel réserve les pièces du
  groupe (d'abord celles qui sont rangées, la plus ancienne en premier) ; au moment de
  préparer le colis, le Zebra confirme la pièce qui part réellement (une pièce identique
  peut remplacer celle qui était réservée).
- Titre, état, description et caractéristiques sont construits uniquement à partir des
  informations enregistrées : rien n'est inventé, une valeur inconnue reste vide.
"""

from __future__ import annotations

import html
import json
import logging
import re
import threading
import time
from pathlib import Path

from .. import db, fiches, photos, produits, services
from ..services import ErreurMetier, journaliser, maintenant
from . import trading
from . import api, compte, poste
from .annonces import (CATEGORIE_EBAY_AUTRES, CATEGORIES_EBAY_PAR_DEFAUT, DEPENDANTES_DU_MAC, TYPE_PAR_CATEGORIE,
                       _norm, _prix, lire_aspects_formulaire, memoire, reglages_manquants, url_annonce)
from .client import ErreurEbay

journal = logging.getLogger(__name__)

CODE_PRODUIT = re.compile(r"^PR-\d{4,}$", re.I)
MAX_LOT = 150                       # annonces préparées ou publiées en une fois

# Catégories des ensembles (absentes de la version 1)
CATEGORIES_ENSEMBLES = {
    "TC": ("31568", "Claviers de portable"),
}

TEXTES_GRADE = {
    "A": "Grade A : très bon état, traces d'usage très légères ou invisibles. Testée fonctionnelle.",
    "B": "Grade B : bon état, légères traces d'usage visibles (micro-rayures). Testée fonctionnelle.",
    "C": "Grade C : état d'usage, rayures ou marques visibles. Testée fonctionnelle.",
    "HS": "HS : vendue pour pièces détachées, ne fonctionne pas ou partiellement. Aucune garantie de fonctionnement.",
    "D": "Grade D : l'écran fonctionne parfaitement, mais le bas de l'écran (sous l'affichage, là où est écrit"
         " « MacBook ») est cassé. Voir les photos.",
    "N": "Pour pièces : l'écran s'allume, mais l'affichage se dérègle quand on bouge la nappe de connexion."
         " Aucune garantie de fonctionnement.",
    "E": "Pour pièces : présence d'eau à l'intérieur de l'écran. Aucune garantie de fonctionnement.",
    "X": "Pour pièces : écran noir, n'affiche rien. Aucune garantie de fonctionnement.",
}


def _attrs(pr) -> dict:
    try:
        return json.loads(pr["attributs"] or "{}")
    except (TypeError, ValueError):
        return {}


def annonce_du_produit(conn, produit_id: int):
    return conn.execute("SELECT * FROM annonces WHERE produit_id = ?", (produit_id,)).fetchone()


RE_SKU = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._\-]| (?=\S)){0,49}$")   # « R-01 17 » : un espace entre deux mots


def _cle(ligne, nom):
    return ((ligne[nom] if ligne is not None and nom in ligne.keys() else None) or "").strip()


def sku_de(conn, pr, ligne=None) -> str:
    """SKU affiché sur eBay : le nom du bac tel quel (« X-01 », identique sur plusieurs annonces si besoin),
    sinon le code du produit. Une annonce déjà en ligne garde le SKU avec lequel elle a été publiée."""
    ligne = ligne if ligne is not None else annonce_du_produit(conn, pr["id"])
    if _cle(ligne, "statut") == "publiee" and _cle(ligne, "sku_ebay"):
        return _cle(ligne, "sku_ebay")
    return _cle(ligne, "sku") or sku_numero(conn, pr) or poste.sku(conn, pr["code"])


def sku_numero(conn, pr) -> str:
    """« R-01 17 » : carton et numéro de la pièce, pour une annonce d'une seule pièce numérotée ; sinon vide."""
    if not str(pr["cle"]).startswith("UNIQUE|"):
        return ""
    r = conn.execute("SELECT b.code, p.numero FROM pieces p JOIN bacs b ON b.id = p.bac_id"
                     " WHERE p.groupe_id = ? AND p.numero IS NOT NULL ORDER BY p.id LIMIT 1", (pr["groupe_id"],)).fetchone()
    return f"{r['code']} {r['numero']}" if r else ""


def par_trading(ligne) -> bool:
    """Annonce à SKU personnalisé (nom de bac) : publiée par l'API Trading, où le SKU n'est qu'une étiquette
    et peut être le même sur plusieurs annonces. Une annonce déjà en ligne par l'API Inventory y reste."""
    if ligne is None:
        return False
    if _cle(ligne, "statut") == "publiee" and ligne["annonce_id"]:
        return _cle(ligne, "api") == "trading"
    return bool(_cle(ligne, "sku"))


def verifier_sku(conn, pr, sku: str | None) -> str | None:
    """SKU saisi (nom du bac) : vide = automatique. Plusieurs annonces peuvent avoir le même.
    Inchangeable une fois l'annonce en ligne (eBay ne renomme pas un SKU)."""
    s = (sku or "").strip()
    if not s or s.upper() == poste.sku(conn, pr["code"]).upper():
        s = None
    ligne = annonce_du_produit(conn, pr["id"])
    actuel = _cle(ligne, "sku") or None
    if (s or None) == actuel:
        return actuel
    if ligne is not None and ligne["annonce_id"] and ligne["statut"] == "publiee":
        raise ErreurMetier(f"{pr['code']} : l'annonce est en ligne, son SKU ne peut plus changer chez eBay."
                           " Retirez-la puis republiez-la avec le nouveau SKU.")
    if s is None:
        return None
    if not RE_SKU.match(s) or len(s) > 38:
        raise ErreurMetier(f"{pr['code']} : SKU invalide : 38 caractères au plus, lettres, chiffres, tiret, point, souligné ou un espace entre deux mots (ex. « R-01 17 »).")
    if CODE_PRODUIT.match(s) and s.upper() != pr["code"]:
        raise ErreurMetier(f"{pr['code']} : « {s} » est le code d'un autre produit.")
    return s


def produit_pour(conn, sku: str | None, item_id: str | None = None):
    """Le produit vendu par une annonce : SKU envoyé à eBay, nom de bac s'il n'est qu'à un seul produit,
    SKU PR-… ou n° d'annonce publiée par ce logiciel."""
    if item_id:   # le n° d'annonce d'abord : plusieurs annonces peuvent avoir le même SKU (nom du bac)
        ligne = conn.execute("SELECT produit_id FROM annonces WHERE annonce_id = ? AND produit_id IS NOT NULL LIMIT 1",
                             (str(item_id),)).fetchone()
        if ligne:
            return produits.produit_par_id(conn, ligne["produit_id"])
    if sku and sku.strip():
        lignes = conn.execute("SELECT DISTINCT produit_id FROM annonces WHERE UPPER(sku_ebay) = UPPER(?)"
                              " AND produit_id IS NOT NULL AND statut = 'publiee'", (sku.strip(),)).fetchall()
        if len(lignes) == 1:
            return produits.produit_par_id(conn, lignes[0]["produit_id"])
        lignes = conn.execute("SELECT DISTINCT produit_id FROM annonces WHERE UPPER(sku) = UPPER(?) AND produit_id IS NOT NULL",
                              (sku.strip(),)).fetchall()
        if len(lignes) == 1:
            return produits.produit_par_id(conn, lignes[0]["produit_id"])
    code = poste.code_du_sku(conn, sku)
    if code and CODE_PRODUIT.match(code):
        pr = produits.produit_par_code(conn, code)
        if pr:
            return pr
    if item_id:
        ligne = conn.execute("SELECT produit_id FROM annonces WHERE annonce_id = ? AND produit_id IS NOT NULL LIMIT 1",
                             (item_id,)).fetchone()
        if ligne:
            return produits.produit_par_id(conn, ligne["produit_id"])
    return None


# --------------------------------------------------------------------------
# Pré-remplissage (uniquement des données enregistrées)
# --------------------------------------------------------------------------

def modele_compatible(pr) -> str:
    a = _attrs(pr)
    morceaux = ["Apple", a.get("famille"), f'{a["pouces"]:g}"' if a.get("pouces") else None, pr["reference"]]
    if a.get("annee"):
        morceaux.append(str(a["annee"]))
    return " ".join(str(m) for m in morceaux if m) if (a.get("famille") or pr["reference"]) else ""


def valeur_auto(nom: str, pr, obligatoire: bool = False) -> str:
    """Valeur d'une caractéristique eBay déduite des informations enregistrées, sinon « »."""
    n = _norm(nom)
    a = _attrs(pr)
    code = pr["categorie_code"]
    if n == "marque":
        return "Apple"
    if n == "marque compatible":
        return "Pour Apple"
    if n == "gamme de produits compatible":
        return f"Pour Apple {a['famille']}" if a.get("famille") else ""
    if n in ("modele compatible", "modele"):
        base = modele_compatible(pr)
        if base and code == "ECR" and pr["reference"]:
            # Écran identique sur le modèle jumeau (A1706/A1708…) : les deux références, pour la recherche eBay.
            from .. import apple as _apple
            jumeaux = [j for j in _apple.references_meme_ecran(pr["reference"]) if j and j not in base]
            if jumeaux:
                base = base.replace(pr["reference"], " / ".join([pr["reference"], *jumeaux]), 1)
        return base
    if n == "type":
        return TYPE_PAR_CATEGORIE.get(code) or pr["nom_titre"] or pr["categorie"]
    if (n.startswith("taille d'ecran") or n == "taille de l'ecran") and a.get("pouces"):
        return f'{a["pouces"]:g}"'.replace(".", ",")
    if n == "couleur" and pr["couleur"]:
        return pr["couleur"]
    if n.startswith("capacite"):
        if code == "SSD" and a.get("ssd"):
            return f"{a['ssd']} Go"
        if code == "RAM" and a.get("ram"):
            return f"{a['ram']} Go"
        return ""
    if code == "CM":
        if n in ("processeur", "modele du processeur", "type de processeur") and a.get("processeur_nom"):
            return a["processeur_nom"]
        if n in ("taille de la memoire ram", "capacite de la ram", "memoire ram", "ram") and a.get("ram"):
            return f"{a['ram']} Go"
    if n in ("annee de sortie", "annee de fabrication") and a.get("annee"):
        return str(a["annee"])
    if n in ("disposition du clavier", "langue du clavier", "disposition des touches") and a.get("clavier"):
        return a["clavier"]
    if n in ("ean", "upc"):
        return "Non applicable"
    if n in ("numero de piece fabricant", "mpn") and obligatoire:
        return pr["code"]
    return ""


ASPECTS_DE_BASE = ["Marque", "Type", "Marque compatible", "Gamme de produits compatible", "Modèle compatible"]


def aspects_initiaux(pr, memo_aspects: dict) -> dict:
    """Caractéristiques d'un brouillon créé en masse (sans interroger eBay)."""
    aspects: dict[str, list[str]] = {}
    for nom, valeur in (memo_aspects or {}).items():
        if _norm(nom) in DEPENDANTES_DU_MAC:
            continue
        auto = valeur_auto(nom, pr)
        if auto:
            aspects[nom] = [auto]
        elif valeur:
            aspects[nom] = valeur if isinstance(valeur, list) else [valeur]
    extra = ["Couleur"] + (["Taille d'écran"] if pr["categorie_code"] == "ECR" else [])
    for nom in ASPECTS_DE_BASE + extra:
        if nom not in aspects:
            v = valeur_auto(nom, pr)
            if v:
                aspects[nom] = [v]
    return aspects


def remplir_aspects(definitions: list[dict], pr, deja: dict, memo: dict) -> list[dict]:
    resultat = []
    for d in definitions:
        nom = d["nom"]
        valeur = deja.get(nom)
        if valeur is None:
            valeur = valeur_auto(nom, pr, d.get("obligatoire", False)) or None
        if valeur is None and _norm(nom) not in DEPENDANTES_DU_MAC:
            valeur = memo.get(nom)
        if isinstance(valeur, list):
            valeur = " ; ".join(valeur)
        resultat.append({**d, "valeur": valeur or ""})
    return resultat


def texte_grade(conn, grade: str | None) -> str:
    p = services.parametres(conn)
    return (p.get(f"texte_grade_{grade}") or TEXTES_GRADE.get(grade or "", "")).strip()


def description_auto(conn, pr, titre: str, pied: str = "", provenance_photos: str = "") -> str:
    """Description HTML : caractéristiques enregistrées, grade, origine, contenu, photos."""
    def e(texte):
        return html.escape(str(texte), quote=False)

    lignes = [f"  <li><b>{e(nom)} :</b> {e(valeur)}</li>" for nom, valeur in produits.caracteristiques(conn, pr)]
    modele = modele_compatible(pr)
    morceaux = [
        '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.5;color:#222">',
        f'<h2 style="font-size:18px">{e(titre)}</h2>',
    ]
    if pr["origine"] == "apple":
        morceaux.append("<p>Pièce d'origine Apple, démontée dans notre atelier.</p>")
    else:
        morceaux.append("<p>Pièce démontée dans notre atelier.</p>")
    if modele:
        morceaux.append(f"<p>Compatible : <b>{e(modele)}</b>. Vérifiez la référence (A1xxx) gravée sous votre Mac.</p>")
    morceaux += ["<ul>", *lignes, "</ul>"]
    grade = texte_grade(conn, pr["grade"])
    if grade:
        morceaux.append(f"<p>{e(grade)}</p>")
    if provenance_photos == "piece" or (provenance_photos and pr["cle"].startswith("UNIQUE|")):
        morceaux.append("<p>Les photos montrent la pièce exacte que vous recevrez.</p>")
    elif provenance_photos:
        morceaux.append("<p>Photos représentatives : vous recevrez une pièce de même référence, même couleur et même grade.</p>")
    if pied:
        morceaux.append(f"<p>{e(pied)}</p>")
    morceaux.append("</div>")
    return "\n".join(morceaux)


def categorie_par_defaut(pr) -> tuple[str, str]:
    code = pr["categorie_code"]
    return CATEGORIES_EBAY_PAR_DEFAUT.get(code) or CATEGORIES_ENSEMBLES.get(code) or CATEGORIE_EBAY_AUTRES


def prix_deja_utilise(conn, pr) -> str | None:
    """Prix d'une annonce précédente du même type de pièce, même modèle, même grade."""
    ligne = conn.execute(
        "SELECT COALESCE(a.prix, x.prix) AS prix FROM produits x JOIN groupes g ON g.id = x.groupe_id"
        " LEFT JOIN annonces a ON a.produit_id = x.id"
        " WHERE g.categorie_id = ? AND COALESCE(g.reference, '') = COALESCE(?, '') AND COALESCE(g.grade, '') = COALESCE(?, '')"
        " AND x.id <> ? AND COALESCE(a.prix, x.prix, '') <> '' ORDER BY COALESCE(a.maj_le, x.maj_le) DESC LIMIT 1",
        (pr["categorie_id"], pr["reference"], pr["grade"], pr["id"])).fetchone()
    return ligne["prix"] if ligne else None


def quantite_publiee(disponibles: int, quantite_max) -> int:
    """Quantité affichée sur eBay : les pièces disponibles, plafonnées si l'utilisateur l'a demandé."""
    disponibles = int(disponibles or 0)
    if quantite_max in (None, ""):
        return disponibles
    return max(0, min(disponibles, int(quantite_max)))


def _depuis_ligne(ligne) -> dict:
    try:
        aspects = json.loads(ligne["aspects"] or "{}")
    except ValueError:
        aspects = {}
    return {
        "titre": ligne["titre"] or "", "description": ligne["description"] or "", "prix": ligne["prix"] or "",
        "etat": ligne["etat"], "categorie_id": ligne["categorie_ebay_id"] or "",
        "categorie_nom": ligne["categorie_ebay_nom"] or "", "aspects": aspects, "statut": ligne["statut"],
        "erreur": ligne["erreur"], "annonce_id": ligne["annonce_id"], "offre_id": ligne["offre_id"],
        "publie_le": ligne["publie_le"], "quantite": ligne["quantite"], "maj_le": ligne["maj_le"],
        "quantite_max": ligne["quantite_max"] if "quantite_max" in ligne.keys() else None,
        "sku": (ligne["sku"] if "sku" in ligne.keys() else None) or "",
    }


def reglages_pour(conn, pr) -> dict:
    """Réglages eBay pour ce produit : les écrans complets partent avec leur propre politique de livraison (colis)."""
    r = dict(compte.reglages(conn))
    if pr["categorie_code"] == "ECR" and r.get("ebay_politique_livraison_ecrans"):
        r["ebay_politique_livraison"] = r["ebay_politique_livraison_ecrans"]
    return r


# Prix conseillés (TTC) des écrans complets d'origine, d'après les ventes passées de la boutique
# (déc. 2026) ; c'est un point de départ : le prix reste modifiable annonce par annonce.
PRIX_CONSEILLES_ECRANS = {      # juste sous les écrans d'origine d'occasion les moins chers vus sur eBay.fr (déc. 2026)
    ("A1932", "A"): 189, ("A1932", "B"): 169, ("A1932", "C"): 139,
    ("A2179", "A"): 189, ("A2179", "B"): 169, ("A2179", "C"): 139,
    ("A1989", "A"): 179, ("A1989", "B"): 155, ("A1989", "C"): 125,
    ("A2159", "A"): 179, ("A2159", "B"): 155, ("A2159", "C"): 125,
    ("A1706", "A"): 155, ("A1706", "B"): 139, ("A1706", "C"): 115,
    ("A1708", "A"): 155, ("A1708", "B"): 139, ("A1708", "C"): 115,
}


def prix_conseille(pr) -> str:
    if pr["categorie_code"] != "ECR" or pr["origine"] != "apple":
        return ""
    p = PRIX_CONSEILLES_ECRANS.get((pr["reference"] or "", pr["grade"] or ""))
    return f"{p:.2f}" if p else ""


def brouillon(conn, pr) -> dict:
    """L'annonce enregistrée du produit, sinon un brouillon entièrement pré-rempli."""
    existante = annonce_du_produit(conn, pr["id"])
    memo = memoire(conn, pr["categorie_id"])
    if existante:
        return {**_depuis_ligne(existante), "memoire": memo}
    _, provenance = photos.pour_produit(conn, pr)
    defaut = categorie_par_defaut(pr)
    texte = fiches.pour_produit(conn, pr, provenance)  # fiche commerciale du type de pièce
    return {
        "titre": texte["titre"],
        "description": texte["description"],
        "prix": pr["prix"] or prix_deja_utilise(conn, pr) or prix_conseille(pr) or "",
        "etat": produits.condition_ebay(conn, pr["grade"]),
        "categorie_id": memo.get("categorie_ebay_id") or defaut[0],
        "categorie_nom": memo.get("categorie_ebay_nom") or defaut[1],
        "aspects": aspects_initiaux(pr, memo.get("aspects", {})), "memoire": memo,
        "statut": None, "erreur": None, "annonce_id": None, "offre_id": None, "publie_le": None,
        "quantite": None, "maj_le": None, "quantite_max": None, "sku": sku_numero(conn, pr),
    }


def problemes(a: dict, pr, nb_photos: int) -> list[str]:
    """Ce qui empêche la publication, vérifiable sans eBay (affiché dans la revue)."""
    manque = []
    if not a.get("titre"):
        manque.append("titre")
    elif len(a["titre"]) > 80:
        manque.append(f"titre trop long ({len(a['titre'])})")
    if not a.get("prix"):
        manque.append("prix")
    if not a.get("categorie_id"):
        manque.append("catégorie")
    if not a.get("etat"):
        manque.append("état")
    if nb_photos == 0:
        manque.append("photo")
    if not pr["disponibles"]:
        manque.append("aucune pièce disponible")
    if "ORIGINAL" in (a.get("titre") or "").upper().split() and pr["origine"] != "apple":
        manque.append("« ORIGINAL » sans origine Apple confirmée")
    return manque


def enregistrer(conn, operateur, pr, donnees: dict) -> None:
    titre = (donnees.get("titre") or "").strip()
    if len(titre) > 80:
        raise ErreurMetier(f"{pr['code']} : titre trop long ({len(titre)} caractères, 80 au maximum).")
    if "ORIGINAL" in titre.upper().split() and pr["origine"] != "apple":
        raise ErreurMetier(f"{pr['code']} : « ORIGINAL » n'est autorisé que si l'origine Apple est confirmée"
                           " (fiche de la pièce → Origine).")
    categorie_id = (donnees.get("categorie_id") or "").strip()
    if categorie_id and not categorie_id.isdigit():
        raise ErreurMetier("Numéro de catégorie eBay invalide.")
    aspects = donnees.get("aspects")
    existante = annonce_du_produit(conn, pr["id"])
    if aspects is None:
        aspects = json.loads(existante["aspects"] or "{}") if existante else {}
    prix = _prix(donnees.get("prix"))
    sku = verifier_sku(conn, pr, donnees["sku"]) if "sku" in donnees else (
        existante["sku"] if existante is not None and "sku" in existante.keys() else None)
    valeurs = (
        titre, donnees.get("description") or "", prix, donnees.get("etat") or None, categorie_id or None,
        (donnees.get("categorie_nom") or "").strip() or None, json.dumps(aspects, ensure_ascii=False), maintenant(),
    )
    if existante:
        conn.execute(
            "UPDATE annonces SET titre = ?, description = ?, prix = ?, etat = ?, categorie_ebay_id = ?,"
            " categorie_ebay_nom = ?, aspects = ?, maj_le = ?, sku = ?,"
            " statut = CASE WHEN statut = 'erreur' THEN 'brouillon' ELSE statut END WHERE produit_id = ?",
            (*valeurs, sku, pr["id"]))
        if sku != (existante["sku"] if "sku" in existante.keys() else None):
            # Nouveau nom de bac : le SKU envoyé à eBay sera recalculé à la prochaine publication.
            conn.execute("UPDATE annonces SET sku_ebay = NULL WHERE produit_id = ?", (pr["id"],))
            journaliser(conn, operateur, pr["code"], "SKU eBay modifié", sku or f"automatique ({poste.sku(conn, pr['code'])})")
    else:
        conn.execute(
            "INSERT INTO annonces (titre, description, prix, etat, categorie_ebay_id, categorie_ebay_nom, aspects,"
            " maj_le, produit_id, cree_le, sku) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (*valeurs, pr["id"], maintenant(), sku))
        journaliser(conn, operateur, pr["code"], "Annonce eBay préparée", titre)
    if prix:
        conn.execute("UPDATE produits SET prix = ?, maj_le = ? WHERE id = ?", (prix, maintenant(), pr["id"]))
    if categorie_id:
        conn.execute(
            "INSERT INTO ebay_memoire (categorie_id, categorie_ebay_id, categorie_ebay_nom, aspects, maj_le)"
            " VALUES (?, ?, ?, ?, ?) ON CONFLICT(categorie_id) DO UPDATE SET categorie_ebay_id = excluded.categorie_ebay_id,"
            " categorie_ebay_nom = excluded.categorie_ebay_nom, aspects = excluded.aspects, maj_le = excluded.maj_le",
            (pr["categorie_id"], categorie_id, valeurs[5], json.dumps(
                {k: v for k, v in aspects.items() if _norm(k) not in DEPENDANTES_DU_MAC}, ensure_ascii=False),
             maintenant()))


def preparer(conn, operateur, codes: list[str], dossier_photos: Path | None = None) -> dict:
    """Crée en une fois les brouillons des produits cochés (ceux qui en ont déjà un sont gardés).
    Sans photo, un produit reçoit la photo de référence autorisée de la bibliothèque (sauf écran et clavier)."""
    resultat = {"crees": [], "existants": [], "ignores": []}
    for code in codes[:MAX_LOT]:
        pr = produits.produit_par_code(conn, code)
        if not pr:
            resultat["ignores"].append(f"{code} : produit introuvable")
            continue
        if not pr["disponibles"] and not pr["annonce_id_local"]:
            resultat["ignores"].append(f"{code} : aucune pièce disponible")
            continue
        if annonce_du_produit(conn, pr["id"]):
            resultat["existants"].append(pr["code"])
            continue
        if dossier_photos is not None:
            from .. import bibliotheque
            if bibliotheque.poser_sur_produit(conn, pr, dossier_photos):
                journaliser(conn, operateur, pr["code"], "Photo de référence ajoutée", "bibliothèque (usage autorisé)")
        a = brouillon(conn, pr)
        enregistrer(conn, operateur, pr, a)
        resultat["crees"].append(pr["code"])
    return resultat


# --------------------------------------------------------------------------
# Atelier d'annonces : modifications groupées, contrôle avant publication
# --------------------------------------------------------------------------

ACTIONS_GROUPEES = {
    "prix": "Prix", "regenerer": "Régénérer depuis la fiche", "remplacer": "Remplacer dans les titres",
    "ajouter": "Ajouter aux titres", "categorie": "Catégorie eBay", "etat": "État", "quantite_max": "Quantité maximale",
}


def _nouveau_prix(actuel, mode: str, valeur) -> float | None:
    ancien = _prix(actuel)
    ancien = float(ancien) if ancien not in (None, "") else None
    if mode == "fixer":
        nouveau = _prix(valeur)
        if nouveau in (None, "") or float(nouveau) <= 0:
            raise ErreurMetier("Indiquez un prix supérieur à 0.")
        return float(nouveau)
    if ancien is None:
        return None  # pas de prix : rien à augmenter ni à arrondir
    if mode == "pourcent":
        try:
            taux = float(str(valeur).replace(",", ".").replace("%", "").strip())
        except ValueError:
            raise ErreurMetier("Pourcentage invalide (ex. 10 ou -5).") from None
        return round(max(0.01, ancien * (1 + taux / 100)), 2)
    if mode == "arrondir_90":
        import math
        entier = math.floor(ancien)
        return entier + 0.90 if ancien - entier <= 0.90 else entier + 1.90
    if mode == "arrondir":
        return float(round(ancien))
    raise ErreurMetier("Choix de prix inconnu.")


def modifier_en_groupe(conn, operateur, codes: list[str], action: str, params: dict) -> dict:
    """Applique une même modification aux annonces cochées (brouillons ou en erreur).

    Chaque annonce est contrôlée comme une saisie à la main : un titre qui dépasserait 80 caractères
    ou un « ORIGINAL » sans preuve est refusé pour cette annonce, les autres sont modifiées.
    """
    if action not in ACTIONS_GROUPEES:
        raise ErreurMetier("Modification inconnue.")
    faits, refus = [], []
    for code in codes[:MAX_LOT]:
        pr = produits.produit_par_code(conn, code)
        if not pr:
            continue
        a = brouillon(conn, pr)
        if a.get("statut") == "publiee":
            refus.append(f"{code} : déjà en ligne, modifiez-la depuis sa fiche")
            continue
        donnees = dict(a)
        brut = ""
        try:
            if action == "prix":
                nouveau = _nouveau_prix(a.get("prix"), params.get("mode", "fixer"), params.get("valeur"))
                if nouveau is None:
                    refus.append(f"{code} : pas encore de prix")
                    continue
                donnees["prix"] = f"{nouveau:.2f}"
            elif action == "regenerer":
                _, provenance = photos.pour_produit(conn, pr)
                texte = fiches.pour_produit(conn, pr, provenance)
                if params.get("quoi") in ("titre", "tout"):
                    donnees["titre"] = texte["titre"]
                if params.get("quoi") in ("description", "tout"):
                    v = fiches.valeurs(conn, pr, donnees["titre"], provenance)
                    donnees["description"] = fiches.rendre_description(
                        conn, fiches.fiche(conn, pr["categorie_code"])["description"], v, pr)[0]
            elif action == "remplacer":
                chercher = params.get("chercher") or ""
                if not chercher:
                    raise ErreurMetier("Indiquez le texte à remplacer.")
                if chercher not in (a.get("titre") or ""):
                    continue
                donnees["titre"] = re.sub(r"\s+", " ", a["titre"].replace(chercher, params.get("remplacer") or "")).strip()
            elif action == "ajouter":
                ajout = (params.get("texte") or "").strip()
                if not ajout:
                    raise ErreurMetier("Indiquez le texte à ajouter.")
                if ajout in (a.get("titre") or ""):
                    continue
                donnees["titre"] = f"{ajout} {a['titre']}" if params.get("position") == "debut" else f"{a['titre']} {ajout}"
            elif action == "categorie":
                cat = (params.get("categorie_id") or "").strip()
                if not cat.isdigit():
                    raise ErreurMetier("Numéro de catégorie eBay invalide.")
                if cat != a.get("categorie_id"):
                    donnees.update(categorie_id=cat, categorie_nom="", aspects=aspects_initiaux(pr, {}))
            elif action == "etat":
                if not params.get("etat"):
                    raise ErreurMetier("Choisissez l'état.")
                donnees["etat"] = params["etat"]
            elif action == "quantite_max":
                brut = (params.get("quantite_max") or "").strip()
                if brut and (not brut.isdigit() or int(brut) < 1):
                    raise ErreurMetier("Quantité maximale : un nombre entier, 1 au minimum (vide = toutes les pièces).")
            enregistrer(conn, operateur, pr, donnees)
            if action == "quantite_max":
                conn.execute("UPDATE annonces SET quantite_max = ?, maj_le = ? WHERE produit_id = ?",
                             (int(brut) if brut else None, maintenant(), pr["id"]))
            faits.append(code)
        except ErreurMetier as exc:
            message = str(exc)
            refus.append(message if message.startswith(code) else f"{code} : {message}")
    if faits:
        journaliser(conn, operateur, "EBAY", "Modification groupée d'annonces",
                    f"{ACTIONS_GROUPEES[action]} — {len(faits)} annonce(s)")
    return {"faits": faits, "refus": refus}


def controle(conn, lignes: list[dict]) -> None:
    """Contrôle avant publication, ajouté à chaque ligne : problemes (bloquants) et avertissements.

    lignes : [{"pr", "a", "nb_photos"}] — complétées sur place.
    """
    titres: dict[str, set[str]] = {}
    for x in lignes:
        titres.setdefault((x["a"].get("titre") or "").strip().lower(), set()).add(x["pr"]["code"])
    # Titres déjà utilisés par d'autres annonces de ce logiciel (en ligne ou préparées).
    for r in conn.execute("SELECT a.titre, pr.code FROM annonces a JOIN produits pr ON pr.id = a.produit_id"
                          " WHERE a.titre IS NOT NULL AND a.statut IN ('brouillon', 'erreur', 'publiee')"):
        titres.setdefault(r["titre"].strip().lower(), set()).add(r["code"])
    for x in lignes:
        pr, a = x["pr"], x["a"]
        pbs = problemes(a, pr, x["nb_photos"])
        avert = []
        prix = _prix(a.get("prix"))
        if a.get("prix") and (prix in (None, "") or float(prix) <= 0):
            pbs.append("prix invalide")
        cle = (a.get("titre") or "").strip().lower()
        jumeaux = sorted(titres.get(cle, set()) - {pr["code"]})
        if cle and jumeaux:
            if sku_numero(conn, pr):
                # Pièce numérotée (R-01 17) : même titre que ses semblables, mais ses propres photos.
                avert.append("même titre que " + ", ".join(jumeaux[:3]) + " (photos propres à cette pièce)")
            else:
                pbs.append("titre identique à " + ", ".join(jumeaux[:3]))
        if fiches.CHAMP.search(a.get("titre") or "") or fiches.CHAMP.search(a.get("description") or ""):
            pbs.append("champ {…} non remplacé")
        attendue = categorie_par_defaut(pr)[0]
        memo = memoire(conn, pr["categorie_id"]).get("categorie_ebay_id")
        if x.get("captures"):
            n = len(x["captures"])
            avert.append(f"{n} photo{'s' if n > 1 else ''} {photos.ALERTE_CAPTURE}")
        if a.get("categorie_id") and a["categorie_id"] not in (attendue, memo):
            avert.append(f"catégorie inhabituelle pour « {pr['categorie']} » ({memo or attendue} habituellement)")
        q_max = a.get("quantite_max")
        if q_max not in (None, "") and int(q_max) < (pr["disponibles"] or 0):
            avert.append(f"{quantite_publiee(pr['disponibles'], q_max)} affichée(s) sur {pr['disponibles']} disponibles")
        from ..atelier import non_controlees
        attente = non_controlees(conn, pr["groupe_id"])
        if attente:
            deja = conn.execute("SELECT statut FROM annonces WHERE produit_id = ?", (pr["id"],)).fetchone()
            if not deja or deja["statut"] != "publiee":
                pbs.append(f"{attente} pièce{'s' if attente > 1 else ''} pas encore contrôlée{'s' if attente > 1 else ''}"
                           " (Atelier → Contrôle)")
        x["problemes"] = pbs
        x["avertissements"] = avert
        x["quantite_publiee"] = quantite_publiee(pr["disponibles"], q_max)


# --------------------------------------------------------------------------
# Publication
# --------------------------------------------------------------------------

def _photos_ebay(conn, env, jeton, liste, dossier_photos: Path) -> list[str]:
    from .. import qualite_photos
    from ..services import parametres
    corriger = parametres(conn).get("photos_correction", "1") != "0"
    urls = []
    # 1re photo floue ou sombre : la meilleure passe devant (l'ordre choisi est gardé sinon)
    for ph in qualite_photos.ordre_pour_ebay(liste[:24], dossier_photos):
        if ph["url_ebay"]:
            urls.append(ph["url_ebay"])
            continue
        chemin = dossier_photos / ph["fichier"]
        if not chemin.is_file():
            raise ErreurMetier(f"Photo introuvable sur le disque : {ph['fichier']}.")
        contenu = chemin.read_bytes()
        if corriger:   # copie envoyée à eBay : luminosité et contraste corrigés ; le fichier d'origine ne change pas
            contenu = qualite_photos.corrigee(contenu)
        url = api.televerser_photo(env, jeton, contenu, ph["fichier"])
        # Même fichier utilisé ailleurs (photothèque, autre produit) : une seule mise en ligne.
        conn.execute("UPDATE photos SET url_ebay = ? WHERE fichier = ?", (url, ph["fichier"]))
        conn.commit()
        urls.append(url)
    return urls


def publier(conn, operateur, pr, dossier_photos: Path) -> dict:
    """Publie (ou met à jour) l'annonce du produit avec la quantité disponible."""
    r = reglages_pour(conn, pr)
    ligne = annonce_du_produit(conn, pr["id"])
    if not ligne:
        raise ErreurMetier(f"{pr['code']} : préparez d'abord l'annonce.")
    if not _cle(ligne, "sku") and _cle(ligne, "statut") != "publiee" and sku_numero(conn, pr):
        # Annonce préparée avant la numérotation du sachet : elle prend son SKU « R-01 17 » (API Trading).
        conn.execute("UPDATE annonces SET sku = ? WHERE produit_id = ?", (sku_numero(conn, pr), pr["id"]))
        ligne = annonce_du_produit(conn, pr["id"])
    a = _depuis_ligne(ligne)
    a.update(sku=sku_de(conn, pr, ligne), categorie_id=ligne["categorie_ebay_id"],
             quantite=quantite_publiee(pr["disponibles"], ligne["quantite_max"]))
    liste, _ = photos.pour_produit(conn, pr)
    # Même contrôle que l'atelier d'annonces : photo, prix, titre en double, champ {…} oublié.
    verif = {"pr": pr, "a": a, "nb_photos": len(liste)}
    controle(conn, [verif])
    manque = verif["problemes"] + reglages_manquants(r)
    if manque:
        raise ErreurMetier(f"{pr['code']} : il manque " + ", ".join(manque) + ".")
    env = r["ebay_environnement"]
    try:
        jeton = compte.jeton_utilisateur(conn)
        jeton_app = compte.jeton_application(conn)
        definitions = api.aspects(env, jeton_app, a["categorie_id"])
        etat = api.etat_pour_categorie(a["etat"], api.etats_autorises(env, jeton_app, a["categorie_id"]))
        if etat != a["etat"]:
            journaliser(conn, operateur, pr["code"], "État eBay adapté à la catégorie",
                        f"{compte.LIBELLE_ETAT.get(a['etat'], a['etat'])} → {compte.LIBELLE_ETAT.get(etat, etat)}")
            conn.execute("UPDATE annonces SET etat = ? WHERE produit_id = ?", (etat, pr["id"]))
            a["etat"] = etat
        # Caractéristiques obligatoires vides : on complète avec les données enregistrées, jamais au hasard.
        for d in definitions:
            if d["obligatoire"] and not a["aspects"].get(d["nom"]):
                v = valeur_auto(d["nom"], pr, True)
                if v:
                    a["aspects"][d["nom"]] = [v]
        vides = [d["nom"] for d in definitions if d["obligatoire"] and not a["aspects"].get(d["nom"])]
        if vides:
            raise ErreurMetier(f"{pr['code']} : caractéristiques obligatoires à remplir : " + ", ".join(vides) + ".")
        a["photos"] = _photos_ebay(conn, env, jeton, liste, dossier_photos)
        if par_trading(ligne):
            deja = ligne["annonce_id"] if (ligne["statut"] == "publiee" and _cle(ligne, "api") == "trading") else None
            resultat = trading.publier(env, jeton, a, r, item_id=deja)
            resultat["api"] = "trading"
        else:
            resultat = api.publier(env, jeton, a, r)
        if a.get("etat_refuse"):
            journaliser(conn, operateur, pr["code"], "État eBay adapté à la catégorie",
                        f"{compte.LIBELLE_ETAT.get(a['etat_refuse'], a['etat_refuse'])} refusé par eBay → "
                        f"{compte.LIBELLE_ETAT.get(a['etat'], a['etat'])}")
            conn.execute("UPDATE annonces SET etat = ? WHERE produit_id = ?", (a["etat"], pr["id"]))
    except (ErreurEbay, ErreurMetier) as exc:
        conn.rollback()
        conn.execute("UPDATE annonces SET statut = CASE WHEN statut = 'publiee' THEN statut ELSE 'erreur' END,"
                     " erreur = ?, maj_le = ? WHERE produit_id = ?", (str(exc), maintenant(), pr["id"]))
        journaliser(conn, operateur, pr["code"], "Publication eBay refusée", str(exc)[:300])
        conn.commit()
        raise
    conn.execute(
        "UPDATE annonces SET statut = 'publiee', erreur = NULL, offre_id = ?, annonce_id = ?, quantite = ?,"
        " aspects = ?, publie_le = COALESCE(publie_le, ?), maj_le = ?, sku_ebay = ?, api = ? WHERE produit_id = ?",
        (resultat["offre_id"], resultat["annonce_id"], a["quantite"], json.dumps(a["aspects"], ensure_ascii=False),
         maintenant(), maintenant(), a["sku"], resultat.get("api"), pr["id"]))
    if not conn.execute("SELECT 1 FROM prix_historique WHERE produit_id = ?", (pr["id"],)).fetchone():
        try:   # prix de départ : base du plancher des baisses proposées
            conn.execute("INSERT INTO prix_historique (produit_id, prix, raison, le) VALUES (?, ?, 'depart', ?)",
                         (pr["id"], float(a["prix"]), maintenant()))
        except (TypeError, ValueError):
            pass
    journaliser(conn, operateur, pr["code"], "Annonce eBay mise à jour" if resultat["deja"] else "Mise en vente eBay",
                f"annonce {resultat['annonce_id']} — {a['quantite']} pièce(s) à {float(a['prix']):.2f} €".replace(".", ",", 1))
    from . import synchro
    synchro.enregistrer_annonce(conn, {
        "item_id": resultat["annonce_id"], "sku": a["sku"], "titre": a["titre"], "prix": a["prix"], "devise": "EUR",
        "quantite": a["quantite"], "quantite_vendue": 0, "photo": a["photos"][0] if a["photos"] else None,
        "url": url_annonce(resultat["annonce_id"], env), "mise_en_ligne_le": maintenant(),
    }, source="logiciel", produit_id=pr["id"])
    resultat["url"] = url_annonce(resultat["annonce_id"], env)
    return resultat


def retirer(conn, operateur, pr) -> None:
    ligne = annonce_du_produit(conn, pr["id"])
    if not ligne or not ligne["annonce_id"] or ligne["statut"] != "publiee":
        raise ErreurMetier("Ce produit n'a pas d'annonce en ligne.")
    r = compte.reglages(conn)
    if _cle(ligne, "api") == "trading":
        trading.retirer(r["ebay_environnement"], compte.jeton_utilisateur(conn), ligne["annonce_id"])
    else:
        api.retirer(r["ebay_environnement"], compte.jeton_utilisateur(conn), ligne["offre_id"])
    # SKU libéré : une autre annonce du même bac pourra reprendre « X-01 » tout court.
    conn.execute("UPDATE annonces SET statut = 'terminee', maj_le = ?, sku_ebay = NULL WHERE produit_id = ?",
                 (maintenant(), pr["id"]))
    conn.execute("UPDATE ebay_annonces SET statut = 'terminee', maj_le = ? WHERE item_id = ?",
                 (maintenant(), ligne["annonce_id"]))
    journaliser(conn, operateur, pr["code"], "Annonce eBay retirée", ligne["annonce_id"])


# --------------------------------------------------------------------------
# Quantités : le stock fait foi
# --------------------------------------------------------------------------

def quantites_a_corriger(conn) -> list:
    """Annonces en ligne dont la quantité ne correspond plus aux pièces disponibles."""
    return conn.execute(
        produits.SQL_PRODUIT + " WHERE a.statut = 'publiee' AND a.annonce_id IS NOT NULL"
        " AND COALESCE(a.quantite, -1) <> MIN((SELECT COUNT(*) FROM pieces p WHERE p.groupe_id = g.id AND p.statut = 'en_stock'),"
        " COALESCE(a.quantite_max, 1000000))"
    ).fetchall()


def corriger_quantites(conn, operateur=None) -> dict:
    """Envoie à eBay la quantité réelle de chaque annonce de produit (pièce ajoutée, sortie, vendue…)."""
    lignes = quantites_a_corriger(conn)
    if not lignes:
        return {"maj": 0, "erreurs": []}
    r = compte.reglages(conn)
    demandes = []
    for pr in lignes:
        ligne = annonce_du_produit(conn, pr["id"])
        demandes.append({"sku": sku_de(conn, pr, ligne), "code": pr["code"], "offre_id": ligne["offre_id"],
                         "item_id": ligne["annonce_id"], "trading": _cle(ligne, "api") == "trading",
                         "produit_id": pr["id"], "avant": pr["annonce_quantite"],
                         "quantite": quantite_publiee(pr["disponibles"], ligne["quantite_max"])})
    env, jeton = r["ebay_environnement"], compte.jeton_utilisateur(conn)
    par_offre = [d for d in demandes if not d["trading"]]
    par_item = [d for d in demandes if d["trading"]]
    res_offre = iter(api.mettre_a_jour_quantites(env, jeton, par_offre) if par_offre else [])
    res_item = iter(trading.mettre_a_jour_quantites(env, jeton, par_item) if par_item else [])
    resultats = [next(res_item) if d["trading"] else next(res_offre) for d in demandes]
    maj, erreurs = 0, []
    for d, res in zip(demandes, resultats):
        if res.get("termine"):  # quantité 0 refusée par eBay : annonce terminée (plus rien à vendre)
            conn.execute("UPDATE annonces SET statut = 'terminee', quantite = 0, erreur = NULL, sku_ebay = NULL,"
                         " maj_le = ? WHERE produit_id = ?", (maintenant(), d["produit_id"]))
            conn.execute("UPDATE ebay_annonces SET statut = 'terminee', maj_le = ? WHERE item_id = ?",
                         (maintenant(), d["item_id"]))
            journaliser(conn, operateur or "eBay", d["code"], "Annonce eBay terminée",
                        "plus aucune pièce disponible")
            maj += 1
        elif res["ok"]:
            conn.execute("UPDATE annonces SET quantite = ?, erreur = NULL, maj_le = ? WHERE produit_id = ?",
                         (d["quantite"], maintenant(), d["produit_id"]))
            conn.execute("UPDATE ebay_annonces SET quantite = quantite_vendue + ?, maj_le = ? WHERE item_id = ?"
                         " AND statut = 'en_ligne'", (d["quantite"], maintenant(), d["item_id"]))
            journaliser(conn, operateur or "eBay", d["code"], "Quantité eBay mise à jour",
                        f"{d['avant'] if d['avant'] is not None else '?'} → {d['quantite']}")
            maj += 1
        else:
            erreurs.append(f"{d['code']} : {res['message'] or 'refusé par eBay'}")
            conn.execute("UPDATE annonces SET erreur = ?, maj_le = ? WHERE produit_id = ?",
                         (f"Quantité non mise à jour : {res['message']}"[:500], maintenant(), d["produit_id"]))
    return {"maj": maj, "erreurs": erreurs}


# --------------------------------------------------------------------------
# Ventes : réservation des pièces, préparation au Zebra, annulation
# --------------------------------------------------------------------------

def reserver_pour_vente(conn, pr, vente: dict, quantite: int, signaler: bool = True) -> list[str]:
    """Réserve `quantite` pièces du groupe pour une ligne de commande. Renvoie leurs codes."""
    deja = conn.execute("SELECT COUNT(*) FROM ventes_pieces WHERE commande_id = ? AND ligne_id = ?",
                        (vente["commande_id"], vente["ligne_id"])).fetchone()[0]
    manque = max(0, quantite - deja)
    if not manque:
        return []
    candidates = conn.execute(
        "SELECT p.id, p.code, p.numero, b.code AS bac_code, b.emplacement FROM pieces p LEFT JOIN bacs b ON b.id = p.bac_id"
        " WHERE p.groupe_id = ? AND p.statut = 'en_stock' ORDER BY (p.bac_id IS NULL), p.id LIMIT ?",
        (pr["groupe_id"], manque)).fetchall()
    codes = []
    detail = f"commande {vente['commande_id']}" + (f" — {vente['acheteur']}" if vente.get("acheteur") else "")
    for p in candidates:
        conn.execute("UPDATE pieces SET statut = 'reservee' WHERE id = ?", (p["id"],))
        conn.execute("INSERT OR IGNORE INTO ventes_pieces (commande_id, ligne_id, piece_id, statut, maj_le)"
                     " VALUES (?, ?, ?, 'reservee', ?)", (vente["commande_id"], vente["ligne_id"], p["id"], maintenant()))
        ou = (f" — à prendre dans {p['bac_code']}" + (f", sachet n° {p['numero']}" if p["numero"] else "")
              + f" ({p['emplacement'] or 'emplacement ?'})") if p["bac_code"] else " — pas encore rangée"
        journaliser(conn, "eBay", p["code"], "Réservée pour une vente eBay", detail + ou)
        codes.append(p["code"])
    if candidates:
        premiere = candidates[0]
        conn.execute("UPDATE ebay_ventes SET piece_id = COALESCE(piece_id, ?), bac_code = COALESCE(bac_code, ?),"
                     " emplacement = COALESCE(emplacement, ?), sortie_auto = 1 WHERE commande_id = ? AND ligne_id = ?",
                     (premiere["id"], premiere["bac_code"], premiere["emplacement"], vente["commande_id"], vente["ligne_id"]))
    if len(candidates) < manque and signaler:
        journaliser(conn, "eBay", pr["code"], "Vente eBay : stock insuffisant",
                    f"{detail} : {quantite} demandée(s), {deja + len(candidates)} réservée(s)")
    # eBay a déjà baissé sa quantité : on suit, pour ne pas renvoyer une correction inutile.
    conn.execute("UPDATE annonces SET quantite = MAX(0, COALESCE(quantite, 0) - ?), maj_le = ? WHERE produit_id = ?",
                 (len(candidates), maintenant(), pr["id"]))
    return codes


def liberer_vente(conn, commande_id: str, ligne_id: str, motif: str = "vente annulée") -> list[str]:
    """Annulation : les pièces encore réservées reviennent en stock (celles déjà préparées restent à vérifier)."""
    lignes = conn.execute(
        "SELECT vp.piece_id, p.code FROM ventes_pieces vp JOIN pieces p ON p.id = vp.piece_id"
        " WHERE vp.commande_id = ? AND vp.ligne_id = ? AND vp.statut = 'reservee'", (commande_id, ligne_id)).fetchall()
    for x in lignes:
        conn.execute("UPDATE pieces SET statut = 'en_stock' WHERE id = ? AND statut = 'reservee'", (x["piece_id"],))
        conn.execute("DELETE FROM ventes_pieces WHERE commande_id = ? AND ligne_id = ? AND piece_id = ?",
                     (commande_id, ligne_id, x["piece_id"]))
        journaliser(conn, "eBay", x["code"], "Réservation levée", f"{motif} (commande {commande_id})")
    if lignes:
        reste = conn.execute("SELECT COUNT(*) FROM ventes_pieces WHERE commande_id = ? AND ligne_id = ?",
                             (commande_id, ligne_id)).fetchone()[0]
        if not reste:
            conn.execute("UPDATE ebay_ventes SET sortie_auto = 0 WHERE commande_id = ? AND ligne_id = ?",
                         (commande_id, ligne_id))
    return [x["code"] for x in lignes]


def pieces_de_vente(conn, commande_id: str, ligne_id: str) -> list:
    return conn.execute(
        "SELECT vp.statut AS statut_vente, p.code, p.statut, b.code AS bac_code, b.emplacement, b.zone"
        " FROM ventes_pieces vp JOIN pieces p ON p.id = vp.piece_id LEFT JOIN bacs b ON b.id = p.bac_id"
        " WHERE vp.commande_id = ? AND vp.ligne_id = ? ORDER BY p.id", (commande_id, ligne_id)).fetchall()


def _vente(conn, commande_id, ligne_id):
    return conn.execute("SELECT * FROM ebay_ventes WHERE commande_id = ? AND ligne_id = ?",
                        (commande_id, ligne_id)).fetchone()


def _confirmer(conn, operateur, piece_code: str, vente) -> None:
    acheteur = f" — {vente['acheteur']}" if vente["acheteur"] else ""
    services.sortir_piece(conn, operateur, piece_code, "vendue",
                          f"colis préparé pour la commande eBay {vente['commande_id']}{acheteur}")


def preparer_piece(conn, operateur, code: str) -> dict:
    """Zebra, mode « Commande » : la pièce scannée part dans le colis.

    - pièce réservée pour une commande : elle est confirmée et sort du stock ;
    - pièce disponible identique (même produit) à une pièce réservée : elle la remplace
      (la pièce réservée reste en stock) ;
    - sinon : refus explicite (aucune commande ne l'attend).
    """
    p = services.piece_par_code(conn, code)
    if not p:
        raise ErreurMetier(f"Pièce {code} introuvable.")
    vp = conn.execute("SELECT * FROM ventes_pieces WHERE piece_id = ? ORDER BY statut = 'reservee' DESC LIMIT 1",
                      (p["id"],)).fetchone()
    if vp and vp["statut"] == "preparee":
        return {"message": f"{p['code']} déjà préparée pour la commande {vp['commande_id']}.", "commande": vp["commande_id"]}
    remplace = None
    if p["statut"] == "reservee" and vp:
        vente = _vente(conn, vp["commande_id"], vp["ligne_id"])
    elif p["statut"] == "en_stock" and p["groupe_id"]:
        vp = conn.execute(
            "SELECT vp.*, x.code AS code_reserve FROM ventes_pieces vp JOIN pieces x ON x.id = vp.piece_id"
            " JOIN ebay_ventes v ON v.commande_id = vp.commande_id AND v.ligne_id = vp.ligne_id"
            " WHERE x.groupe_id = ? AND vp.statut = 'reservee' AND v.annulee = 0 ORDER BY v.vendue_le, x.id LIMIT 1",
            (p["groupe_id"],)).fetchone()
        if not vp:
            raise ErreurMetier(f"Aucune commande en attente pour {p['code']} ni pour une pièce identique.")
        vente = _vente(conn, vp["commande_id"], vp["ligne_id"])
        remplace = vp["code_reserve"]
        conn.execute("UPDATE pieces SET statut = 'en_stock' WHERE id = ? AND statut = 'reservee'", (vp["piece_id"],))
        conn.execute("DELETE FROM ventes_pieces WHERE commande_id = ? AND ligne_id = ? AND piece_id = ?",
                     (vp["commande_id"], vp["ligne_id"], vp["piece_id"]))
        conn.execute("INSERT INTO ventes_pieces (commande_id, ligne_id, piece_id, statut, maj_le) VALUES (?, ?, ?, 'reservee', ?)",
                     (vp["commande_id"], vp["ligne_id"], p["id"], maintenant()))
        journaliser(conn, operateur, remplace, "Réservation transférée",
                    f"remplacée par {p['code']} (identique) pour la commande {vp['commande_id']} — reste en stock")
    else:
        legacy = conn.execute("SELECT commande_id FROM ebay_ventes WHERE piece_id = ? AND annulee = 0 ORDER BY vendue_le DESC",
                              (p["id"],)).fetchone()
        if p["statut"] == "vendue" and legacy:
            return {"message": f"{p['code']} : vendue sur eBay (commande {legacy['commande_id']}), déjà sortie du stock.",
                    "commande": legacy["commande_id"]}
        raise ErreurMetier(f"{p['code']} n'est attendue par aucune commande ({services.STATUTS_PIECE[p['statut']]}).")
    if vente is None or vente["annulee"]:
        raise ErreurMetier(f"La commande de {p['code']} a été annulée : ne l'envoyez pas, remettez-la en stock.")
    _confirmer(conn, operateur, p["code"], vente)
    conn.execute("UPDATE ventes_pieces SET statut = 'preparee', maj_le = ? WHERE commande_id = ? AND ligne_id = ? AND piece_id = ?",
                 (maintenant(), vp["commande_id"], vp["ligne_id"], p["id"]))
    total = conn.execute("SELECT COUNT(*), SUM(statut = 'preparee') FROM ventes_pieces WHERE commande_id = ? AND ligne_id = ?",
                         (vp["commande_id"], vp["ligne_id"])).fetchone()
    message = f"{p['code']} préparée — commande {vp['commande_id']}"
    if vente["acheteur"]:
        message += f" ({vente['acheteur']})"
    if remplace:
        message += f", à la place de {remplace} (identique, reste en stock)"
    if (vente["quantite"] or 1) > 1:
        message += f" — {total[1] or 0}/{vente['quantite']} pièce(s)"
    return {"message": message, "commande": vp["commande_id"], "remplace": remplace}


# --------------------------------------------------------------------------
# Publication en masse en arrière-plan (50 à 100 annonces)
# --------------------------------------------------------------------------

_verrou = threading.Lock()
_travail: dict = {"actif": False, "total": 0, "faits": 0, "reussies": [], "echecs": [], "debut": 0.0, "fin": 0.0,
                  "en_cours": ""}


def etat_publication() -> dict:
    t = dict(_travail)
    t["reussies"] = list(_travail["reussies"])
    t["echecs"] = list(_travail["echecs"])
    t["duree"] = int((t["fin"] or time.time()) - t["debut"]) if t["debut"] else 0
    return t


def publier_en_masse(chemin_db, codes: list[str], operateur, dossier_photos: Path) -> dict:
    """Publie les produits un par un avec sa propre connexion ; une erreur n'arrête pas les suivants."""
    if not _verrou.acquire(blocking=False):
        return etat_publication()
    codes = list(dict.fromkeys(c.strip().upper() for c in codes if c and c.strip()))[:MAX_LOT]
    _travail.update(actif=True, total=len(codes), faits=0, reussies=[], echecs=[], debut=time.time(), fin=0.0, en_cours="")
    conn = db.connecter(chemin_db)
    try:
        for code in codes:
            _travail["en_cours"] = code
            pr = produits.produit_par_code(conn, code)
            try:
                if not pr:
                    raise ErreurMetier(f"{code} : produit introuvable.")
                res = publier(conn, operateur, pr, dossier_photos)
                conn.commit()
                _travail["reussies"].append({"code": code, "annonce": res["annonce_id"], "url": res["url"],
                                             "deja": res["deja"]})
            except (ErreurEbay, ErreurMetier) as exc:
                conn.rollback()
                _travail["echecs"].append({"code": code, "message": str(exc)})
            except Exception as exc:  # noqa: BLE001 - on continue avec les suivants
                conn.rollback()
                journal.exception("Publication de %s", code)
                _travail["echecs"].append({"code": code, "message": f"Erreur inattendue : {exc}"})
            _travail["faits"] += 1
    finally:
        conn.close()
        _travail.update(actif=False, fin=time.time(), en_cours="")
        _verrou.release()
    return etat_publication()


def lancer_publication(chemin_db, codes, operateur, dossier_photos: Path) -> bool:
    if _travail["actif"]:
        return False
    threading.Thread(target=publier_en_masse, args=(chemin_db, codes, operateur, dossier_photos), daemon=True,
                     name="publication-ebay").start()
    return True
