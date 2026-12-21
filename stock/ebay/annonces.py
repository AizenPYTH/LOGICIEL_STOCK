"""Annonces eBay des pièces : brouillon pré-rempli, photos, publication, retrait.

Tout ce que le logiciel sait déjà sur la pièce (catégorie, Mac d'origine,
résultat du test, dommage, précision) sert à remplir l'annonce : on ne retape rien.
La catégorie eBay et les caractéristiques choisies sont mémorisées par
catégorie de pièce pour les annonces suivantes.
"""

from __future__ import annotations

import html
import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path

from ..services import ErreurMetier, journaliser, maintenant
from . import api, compte, poste
from .client import ErreurEbay

STATUTS_ANNONCE = {"brouillon": "Brouillon", "publiee": "En ligne", "erreur": "Erreur", "terminee": "Retirée",
                   "vendue": "Vendue"}

# Catégories eBay.fr par défaut, relevées sur eBay.fr pour des pièces de MacBook.
CATEGORIES_EBAY_PAR_DEFAUT = {
    "ECR": ("31569", "Ecrans/panneaux LCD portable"),
    "CM": ("1244", "Cartes mères"),
    "BAT": ("14295", "Batteries de portable"),
    "CLA": ("31568", "Claviers de portable"),
    "TRK": ("175676", "Repose-poignets/pavés tactiles"),
    "SSD": ("175669", "Solid-state Drives (SSD)"),
    "RAM": ("170083", "Mémoire (RAM)"),
    "ALI": ("31510", "Chargeurs/adaptateurs portable"),
}
CATEGORIE_EBAY_AUTRES = ("168061", "Portables : pièces de rechange › Autres")

NOM_DANS_TITRE = {
    "ECR": "Écran complet", "CM": "Carte mère", "BAT": "Batterie", "CLA": "Clavier Topcase", "TRK": "Trackpad",
    "SSD": "SSD", "RAM": "Mémoire RAM", "HP": "Haut-parleurs", "CAM": "Caméra FaceTime", "VEN": "Ventilateur",
    "ALI": "Chargeur", "COQ": "Coque", "NAP": "Nappe",
}
TYPE_PAR_CATEGORIE = {
    "ECR": "Écran complet", "CLA": "Clavier complet", "TRK": "Pavé tactile", "HP": "Haut-parleurs",
    "CAM": "Caméra", "VEN": "Ventilateur", "COQ": "Boîtier inférieur", "NAP": "Limande", "CM": "Carte-mère",
}
# Caractéristiques qui dépendent du Mac d'origine : jamais reprises de la mémoire.
DEPENDANTES_DU_MAC = {"modele compatible", "modele", "gamme de produits compatible", "taille d'ecran",
                      "numero de piece fabricant", "mpn", "capacite de stockage", "capacite totale", "capacite"}

ETAT_PAR_TEST = {"ok": "ebay_etat_ok", "defectueux": "ebay_etat_defectueux", "non_teste": "ebay_etat_non_teste"}


def _norm(texte: str) -> str:
    t = unicodedata.normalize("NFKD", texte or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", t.replace("’", "'")).strip().lower()


def url_annonce(annonce_id: str, environnement: str = "production") -> str:
    if environnement == "sandbox":
        return f"https://sandbox.ebay.com/itm/{annonce_id}"
    return f"https://www.ebay.fr/itm/{annonce_id}"


# --------------------------------------------------------------------------
# Pré-remplissage
# --------------------------------------------------------------------------

def _modele_apple(p) -> str:
    modele = (p["modele"] or "").strip()
    if not modele:
        return ""
    return modele if "apple" in modele.lower() else f"Apple {modele}"


def _couper(texte: str, longueur: int) -> str:
    if len(texte) <= longueur:
        return texte
    coupe = texte[:longueur + 1].rsplit(" ", 1)[0].rstrip(" -–—,")
    return coupe or texte[:longueur]


def titre_auto(p) -> str:
    """Ex. « Écran complet d'origine Apple MacBook Pro 13" 2017 A1708 - Testé OK » (80 caractères max)."""
    nom = NOM_DANS_TITRE.get(p["categorie_code"]) or p["categorie"]
    reste = " ".join(x for x in ((p["description"] or "").strip(), _modele_apple(p) or "Apple MacBook") if x)
    suffixe = {"ok": "Testé OK", "defectueux": "pour pièces"}.get(p["test_avant_demontage"], "")
    candidats = []
    for origine in (True, False):
        base = f"{nom} d'origine {reste}" if origine else f"{nom} {reste}"
        if suffixe:
            candidats.append(f"{base} - {suffixe}")
        candidats.append(base)
    candidats.sort(key=lambda c: (" - " not in c, "d'origine" not in c))
    for candidat in candidats:
        if len(candidat) <= 80:
            return candidat
    return _couper(f"{nom} {reste}", 80)


def etat_auto(p, r: dict) -> str:
    return r.get(ETAT_PAR_TEST.get(p["test_avant_demontage"], "ebay_etat_non_teste")) or "FOR_PARTS_OR_NOT_WORKING"


def description_auto(p, titre: str, pied: str = "") -> str:
    """Description HTML lisible (une balise par ligne) pour pouvoir la retoucher à la main."""
    def e(texte):
        return html.escape(str(texte), quote=False)

    etat = {
        "ok": "Testée et fonctionnelle avant démontage.",
        "defectueux": "Défectueuse au test : vendue pour pièces détachées, sans garantie de fonctionnement.",
        "non_teste": "Non testée : vendue en l'état, pour pièces détachées.",
    }.get(p["test_avant_demontage"], "")
    lignes = [f"  <li><b>Pièce :</b> {e(p['categorie'])}{(' — ' + e(p['description'])) if p['description'] else ''}</li>"]
    if p["modele"]:
        lignes.append(f"  <li><b>Démontée d'un :</b> {e(_modele_apple(p))}</li>")
    lignes.append(f"  <li><b>État :</b> {e(etat)}</li>")
    if p["dommage"]:
        lignes.append(f"  <li><b>Défaut constaté :</b> {e(p['dommage_note'] or 'voir photos')}</li>")
    lignes.append(f"  <li><b>Référence :</b> {e(p['code'])}</li>")
    morceaux = [
        '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.5;color:#222">',
        f'<h2 style="font-size:18px">{e(titre)}</h2>',
        "<p>Pièce d'origine Apple, démontée dans notre atelier.</p>",
        "<ul>", *lignes, "</ul>",
    ]
    if pied:
        morceaux.append(f"<p>{e(pied)}</p>")
    morceaux += ["<p>Les photos montrent la pièce exacte que vous recevrez.</p>", "</div>"]
    return "\n".join(morceaux)


def _gamme(modele: str) -> str:
    m = modele.lower()
    for nom in ("MacBook Pro", "MacBook Air", "MacBook", "iMac", "Mac mini"):
        if nom.lower() in m:
            return f"Pour Apple {nom}"
    return ""


def _taille_ecran(texte: str) -> str:
    t = re.search(r"\b(\d{2}(?:[.,]\d)?)\s*(?:\"|”|''|pouces?\b|po\b|inch)", texte or "", re.I)
    return f"{t.group(1).replace('.', ',')}\"" if t else ""


def _capacite(texte: str) -> str:
    t = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(go|gb|to|tb)\b", texte or "", re.I)
    if not t:
        return ""
    unite = "To" if t.group(2).lower() in ("to", "tb") else "Go"
    return f"{t.group(1)} {unite}"


def valeur_auto(nom: str, p, obligatoire: bool = False) -> str:
    n = _norm(nom)
    texte = f"{p['description'] or ''} {p['modele'] or ''}"
    if n == "marque":
        return "Apple"
    if n == "marque compatible":
        return "Pour Apple"
    if n == "gamme de produits compatible":
        return _gamme(p["modele"] or "")
    if n in ("modele compatible", "modele"):
        return _modele_apple(p)
    if n == "type":
        return TYPE_PAR_CATEGORIE.get(p["categorie_code"]) or p["categorie"]
    if n.startswith("taille d'ecran") or n == "taille de l'ecran":
        return _taille_ecran(texte)
    if n.startswith("capacite"):
        return _capacite(texte)
    if n in ("ean", "upc"):
        return "Non applicable"
    if n in ("numero de piece fabricant", "mpn") and obligatoire:
        return p["code"]
    return ""


def memoire(conn, categorie_id: int) -> dict:
    ligne = conn.execute("SELECT * FROM ebay_memoire WHERE categorie_id = ?", (categorie_id,)).fetchone()
    if not ligne:
        return {}
    try:
        aspects = json.loads(ligne["aspects"] or "{}")
    except ValueError:
        aspects = {}
    return {"categorie_ebay_id": ligne["categorie_ebay_id"], "categorie_ebay_nom": ligne["categorie_ebay_nom"],
            "aspects": aspects}


def remplir_aspects(definitions: list[dict], p, deja: dict, memo: dict) -> list[dict]:
    """Ajoute à chaque caractéristique sa valeur : celle déjà saisie, sinon mémorisée, sinon déduite."""
    resultat = []
    for a in definitions:
        nom = a["nom"]
        valeur = deja.get(nom)
        if valeur is None and _norm(nom) not in DEPENDANTES_DU_MAC:
            valeur = memo.get(nom)
        if valeur is None:
            valeur = valeur_auto(nom, p, a.get("obligatoire", False))
        if isinstance(valeur, list):
            valeur = " ; ".join(valeur)
        resultat.append({**a, "valeur": valeur or ""})
    return resultat


def prix_deja_utilise(conn, p) -> str | None:
    ligne = conn.execute(
        "SELECT a.prix FROM annonces a JOIN pieces x ON x.id = a.piece_id JOIN macs m ON m.id = x.mac_id"
        " WHERE x.categorie_id = ? AND COALESCE(m.modele, '') = COALESCE(?, '') AND COALESCE(a.prix, '') <> ''"
        " AND x.id <> ? ORDER BY a.maj_le DESC LIMIT 1",
        (p["categorie_id"], p["modele"], p["id"]),
    ).fetchone()
    return ligne["prix"] if ligne else None


def annonce_de(conn, piece_id: int):
    return conn.execute("SELECT * FROM annonces WHERE piece_id = ?", (piece_id,)).fetchone()


def brouillon(conn, p) -> dict:
    """Données de l'éditeur d'annonce : l'annonce enregistrée, sinon un brouillon pré-rempli."""
    r = compte.reglages(conn)
    existante = annonce_de(conn, p["id"])
    memo = memoire(conn, p["categorie_id"])
    if existante:
        try:
            aspects = json.loads(existante["aspects"] or "{}")
        except ValueError:
            aspects = {}
        return {
            "titre": existante["titre"], "description": existante["description"], "prix": existante["prix"] or "",
            "etat": existante["etat"], "categorie_id": existante["categorie_ebay_id"] or "",
            "categorie_nom": existante["categorie_ebay_nom"] or "", "aspects": aspects, "memoire": memo,
            "statut": existante["statut"], "erreur": existante["erreur"], "annonce_id": existante["annonce_id"],
            "offre_id": existante["offre_id"], "publie_le": existante["publie_le"],
        }
    defaut = CATEGORIES_EBAY_PAR_DEFAUT.get(p["categorie_code"], CATEGORIE_EBAY_AUTRES)
    titre = titre_auto(p)
    return {
        "titre": titre, "description": description_auto(p, titre, r.get("ebay_pied_description", "")),
        "prix": prix_deja_utilise(conn, p) or "", "etat": etat_auto(p, r),
        "categorie_id": memo.get("categorie_ebay_id") or defaut[0],
        "categorie_nom": memo.get("categorie_ebay_nom") or defaut[1],
        "aspects": {}, "memoire": memo, "statut": None, "erreur": None, "annonce_id": None, "offre_id": None,
        "publie_le": None,
    }


def lire_aspects_formulaire(noms: list[str], valeurs: list[str]) -> dict:
    aspects = {}
    for nom, valeur in zip(noms, valeurs):
        nom, valeur = (nom or "").strip(), (valeur or "").strip()
        if nom and valeur:
            aspects[nom] = [v.strip() for v in valeur.split(";") if v.strip()][:30]
    return aspects


def _prix(valeur) -> str:
    texte = str(valeur or "").replace("€", "").replace(" ", "").replace(",", ".").strip()
    if not texte:
        return ""
    try:
        prix = float(texte)
    except ValueError:
        raise ErreurMetier("Prix invalide : indiquez un nombre, par exemple 45 ou 45,90.") from None
    if prix <= 0:
        raise ErreurMetier("Le prix doit être supérieur à 0.")
    return f"{prix:.2f}"


def enregistrer(conn, operateur, p, donnees: dict) -> None:
    """Enregistre le brouillon (ou les modifications) de l'annonce de la pièce."""
    titre = (donnees.get("titre") or "").strip()
    if len(titre) > 80:
        raise ErreurMetier(f"Titre trop long : {len(titre)} caractères (80 au maximum sur eBay).")
    categorie_id = (donnees.get("categorie_id") or "").strip()
    if categorie_id and not categorie_id.isdigit():
        raise ErreurMetier("Numéro de catégorie eBay invalide.")
    aspects = donnees.get("aspects") or {}
    valeurs = (
        titre, donnees.get("description") or "", _prix(donnees.get("prix")), donnees.get("etat") or None,
        categorie_id or None, (donnees.get("categorie_nom") or "").strip() or None,
        json.dumps(aspects, ensure_ascii=False), maintenant(),
    )
    if annonce_de(conn, p["id"]):
        conn.execute(
            "UPDATE annonces SET titre = ?, description = ?, prix = ?, etat = ?, categorie_ebay_id = ?,"
            " categorie_ebay_nom = ?, aspects = ?, maj_le = ? WHERE piece_id = ?",
            (*valeurs, p["id"]),
        )
    else:
        conn.execute(
            "INSERT INTO annonces (titre, description, prix, etat, categorie_ebay_id, categorie_ebay_nom, aspects,"
            " maj_le, piece_id, cree_le) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (*valeurs, p["id"], maintenant()),
        )
        journaliser(conn, operateur, p["code"], "Annonce eBay préparée", titre)
    if categorie_id:
        conn.execute(
            "INSERT INTO ebay_memoire (categorie_id, categorie_ebay_id, categorie_ebay_nom, aspects, maj_le)"
            " VALUES (?, ?, ?, ?, ?) ON CONFLICT(categorie_id) DO UPDATE SET categorie_ebay_id = excluded.categorie_ebay_id,"
            " categorie_ebay_nom = excluded.categorie_ebay_nom, aspects = excluded.aspects, maj_le = excluded.maj_le",
            (p["categorie_id"], categorie_id, valeurs[5], json.dumps(
                {k: v for k, v in aspects.items() if _norm(k) not in DEPENDANTES_DU_MAC}, ensure_ascii=False),
             maintenant()),
        )


# --------------------------------------------------------------------------
# Photos
# --------------------------------------------------------------------------

def photos(conn, piece_id: int):
    return conn.execute("SELECT * FROM photos WHERE piece_id = ? ORDER BY ordre, id", (piece_id,)).fetchall()


def ajouter_photo(conn, operateur, p, fichier: str) -> int:
    ordre = conn.execute("SELECT COALESCE(MAX(ordre), 0) + 1 FROM photos WHERE piece_id = ?", (p["id"],)).fetchone()[0]
    cur = conn.execute("INSERT INTO photos (piece_id, fichier, ordre, ajoute_le) VALUES (?, ?, ?, ?)",
                       (p["id"], fichier, ordre, maintenant()))
    return cur.lastrowid


def nom_fichier_photo(code_piece: str, numero: int) -> str:
    return f"{code_piece}_{datetime.now():%Y%m%d%H%M%S%f}_{numero}.jpg"


# --------------------------------------------------------------------------
# Publication
# --------------------------------------------------------------------------

def verifier(a: dict, r: dict, nb_photos: int) -> list[str]:
    problemes = []
    if not a.get("titre"):
        problemes.append("le titre")
    if not a.get("prix"):
        problemes.append("le prix")
    if not a.get("categorie_id"):
        problemes.append("la catégorie eBay")
    if not a.get("etat"):
        problemes.append("l'état")
    if nb_photos == 0:
        problemes.append("au moins une photo")
    return problemes + reglages_manquants(r)


def reglages_manquants(r: dict) -> list[str]:
    problemes = []
    if not compte.connecte(r):
        problemes.append("la connexion du compte eBay (Paramètres → eBay)")
    if not (r.get("ebay_politique_livraison") and r.get("ebay_politique_paiement") and r.get("ebay_politique_retour")):
        problemes.append("les politiques de vente (Paramètres → eBay)")
    if not r.get("ebay_emplacement"):
        problemes.append("l'emplacement d'expédition (Paramètres → eBay)")
    return problemes


def publier(conn, operateur, p, dossier_photos: Path) -> dict:
    """Envoie les photos manquantes, crée l'article et l'offre, publie. Lève ErreurEbay/ErreurMetier."""
    r = compte.reglages(conn)
    ligne = annonce_de(conn, p["id"])
    if not ligne:
        raise ErreurMetier("Enregistrez d'abord l'annonce.")
    a = {
        "sku": poste.sku(conn, p["code"]), "titre": ligne["titre"], "description": ligne["description"], "prix": ligne["prix"],
        "etat": ligne["etat"], "categorie_id": ligne["categorie_ebay_id"],
        "aspects": json.loads(ligne["aspects"] or "{}"),
    }
    liste = photos(conn, p["id"])
    manque = verifier(a, r, len(liste))
    if manque:
        raise ErreurMetier("Avant de publier, il manque : " + ", ".join(manque) + ".")
    env = r["ebay_environnement"]
    try:
        jeton = compte.jeton_utilisateur(conn)
        app = compte.jeton_application(conn)
        definitions = api.aspects(env, app, a["categorie_id"])
        a["etat"] = api.etat_pour_categorie(a["etat"], api.etats_autorises(env, app, a["categorie_id"]))
        vides = [d["nom"] for d in definitions if d["obligatoire"] and not a["aspects"].get(d["nom"])]
        if vides:
            raise ErreurMetier("Caractéristiques obligatoires à remplir : " + ", ".join(vides) + ".")
        urls = []
        for ph in liste:
            if not ph["url_ebay"]:
                chemin = dossier_photos / ph["fichier"]
                if not chemin.is_file():
                    raise ErreurMetier(f"Photo introuvable sur le disque : {ph['fichier']}.")
                url = api.televerser_photo(env, jeton, chemin.read_bytes(), ph["fichier"])
                conn.execute("UPDATE photos SET url_ebay = ? WHERE id = ?", (url, ph["id"]))
                conn.commit()
                urls.append(url)
            else:
                urls.append(ph["url_ebay"])
        a["photos"] = urls
        resultat = api.publier(env, jeton, a, r)
    except ErreurEbay as exc:
        conn.execute("UPDATE annonces SET statut = 'erreur', erreur = ?, maj_le = ? WHERE piece_id = ?",
                     (str(exc), maintenant(), p["id"]))
        journaliser(conn, operateur, p["code"], "Publication eBay refusée", str(exc)[:300])
        conn.commit()
        raise
    conn.execute(
        "UPDATE annonces SET statut = 'publiee', erreur = NULL, offre_id = ?, annonce_id = ?, publie_le = ?, maj_le = ?"
        " WHERE piece_id = ?",
        (resultat["offre_id"], resultat["annonce_id"], maintenant(), maintenant(), p["id"]),
    )
    journaliser(conn, operateur, p["code"], "Annonce eBay mise à jour" if resultat["deja"] else "Mise en vente eBay",
                f"annonce {resultat['annonce_id']} — {float(a['prix']):.2f} €".replace(".", ","))
    from . import synchro

    synchro.noter_publication(conn, p, a, resultat, urls[0] if urls else None, env)
    resultat["url"] = url_annonce(resultat["annonce_id"], env)
    return resultat


def retirer(conn, operateur, p) -> None:
    ligne = annonce_de(conn, p["id"])
    if not ligne or not ligne["offre_id"]:
        raise ErreurMetier("Cette pièce n'a pas d'annonce en ligne.")
    r = compte.reglages(conn)
    api.retirer(r["ebay_environnement"], compte.jeton_utilisateur(conn), ligne["offre_id"])
    conn.execute("UPDATE annonces SET statut = 'terminee', maj_le = ? WHERE piece_id = ?", (maintenant(), p["id"]))
    conn.execute("UPDATE ebay_annonces SET statut = 'terminee', maj_le = ? WHERE item_id = ?",
                 (maintenant(), ligne["annonce_id"]))
    journaliser(conn, operateur, p["code"], "Annonce eBay retirée", ligne["annonce_id"])
