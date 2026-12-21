"""Bibliothèque de photos de référence des petites pièces (ventilateur, trackpad, connecteur de charge…).

Règles :
- une photo n'est affichée pour un Mac que si la source écrit elle-même que la pièce va sur
  cette référence (« références vérifiées ») ; une compatibilité devinée reste « non vérifiée »
  et n'est jamais utilisée ;
- chaque image garde sa source (page, adresse de l'image), sa licence et l'usage commercial
  permis (oui / non / inconnu) ;
- ce sont des images d'AIDE (reconnaître la pièce au démontage, sur la fiche) : elles ne sont
  jamais ajoutées aux photos d'une pièce ou d'un produit, ni envoyées sur eBay ;
- pour les écrans complets et les top cases, les photos de l'utilisateur passent avant.

Le catalogue (texte : noms, numéros, références, sources) est dans data/bibliotheque_pieces.json ;
les images sont téléchargées sur le PC (dossier photos/bibliotheque) et jamais publiées.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from datetime import datetime
from pathlib import Path

from . import apple
from .services import ErreurMetier

CATALOGUE = Path(__file__).parent / "data" / "bibliotheque_pieces.json"
SOUS_DOSSIER = "bibliotheque"
PRIORITE_PERSONNELLE = ("ECR", "TC")          # vos photos d'abord
USAGES = {"oui": "Usage commercial autorisé", "non": "Usage commercial interdit",
          "inconnu": "Droits non confirmés : usage interne seulement"}
RE_REF = re.compile(r"^A\d{4}$")


def _maintenant() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _refs(valeur) -> list[str]:
    if isinstance(valeur, str):
        valeur = re.split(r"[,;\s]+", valeur)
    return sorted({str(x).strip().upper() for x in (valeur or []) if RE_REF.match(str(x).strip().upper())})


def lire_catalogue(chemin: Path | None = None) -> dict:
    chemin = chemin or CATALOGUE
    if not chemin.is_file():
        return {"pieces": []}
    return json.loads(chemin.read_text(encoding="utf-8"))


def _nom_fichier(entree: dict, contenu: bytes) -> str:
    empreinte = hashlib.sha256(contenu).hexdigest()
    extension = ".png" if contenu.startswith(b"\x89PNG") else (".webp" if contenu[8:12] == b"WEBP" else ".jpg")
    return f"{entree['categorie_code']}_{empreinte[:16]}{extension}"


def image_valide(contenu: bytes) -> bool:
    return bool(contenu) and len(contenu) < 15 * 1024 * 1024 and (
        contenu.startswith(b"\xff\xd8\xff") or contenu.startswith(b"\x89PNG") or contenu[8:12] == b"WEBP")


def telecharger_defaut(url: str) -> bytes:
    requete = urllib.request.Request(url, headers={"User-Agent": "StockMac/1.1 (bibliotheque de reference)"})
    with urllib.request.urlopen(requete, timeout=30) as r:  # noqa: S310 - adresses du catalogue (https)
        return r.read(16 * 1024 * 1024)


def importer(conn, dossier_photos: Path, entrees: list[dict] | None = None, telecharger=telecharger_defaut,
             limite: int | None = None) -> dict:
    """Ajoute les entrées du catalogue absentes et télécharge leurs images. Rien n'est supprimé ni remplacé."""
    entrees = entrees if entrees is not None else lire_catalogue()["pieces"]
    dossier = Path(dossier_photos) / SOUS_DOSSIER
    dossier.mkdir(parents=True, exist_ok=True)
    codes = {r[0] for r in conn.execute("SELECT code FROM categories")}
    bilan = {"ajoutees": 0, "deja": 0, "erreurs": []}
    for e in entrees[:limite] if limite else entrees:
        if e.get("categorie_code") not in codes:
            bilan["erreurs"].append(f"{e.get('nom')} : type de pièce inconnu ({e.get('categorie_code')}).")
            continue
        if not e.get("source_url") or not e.get("image_url", "").startswith("https://"):
            bilan["erreurs"].append(f"{e.get('nom')} : source ou adresse d'image manquante.")
            continue
        if conn.execute("SELECT 1 FROM bibliotheque_photos WHERE source_url = ? AND image_url = ?",
                        (e["source_url"], e["image_url"])).fetchone():
            bilan["deja"] += 1
            continue
        try:
            contenu = telecharger(e["image_url"])
        except Exception as exc:  # noqa: BLE001 — réseau : l'entrée sera reprise au prochain import
            bilan["erreurs"].append(f"{e.get('nom')} : image non téléchargée ({exc}).")
            continue
        if not image_valide(contenu):
            bilan["erreurs"].append(f"{e.get('nom')} : le fichier reçu n'est pas une image.")
            continue
        nom = _nom_fichier(e, contenu)
        (dossier / nom).write_bytes(contenu)
        verifiees = _refs(e.get("references_verifiees"))
        non_verifiees = [r for r in _refs(e.get("references_non_verifiees")) if r not in verifiees]
        conn.execute(
            "INSERT INTO bibliotheque_photos (categorie_code, nom, numero_661, references_verifiees,"
            " references_non_verifiees, annees, fichier, sha256, source_nom, source_url, image_url, licence,"
            " usage_commercial, ajoute_le) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (e["categorie_code"], e["nom"].strip(), (e.get("numero_661") or "").strip() or None, ",".join(verifiees),
             ",".join(non_verifiees), ",".join(str(int(a)) for a in e.get("annees") or []), nom, hashlib.sha256(contenu).hexdigest(), e.get("source_nom") or "?",
             e["source_url"], e["image_url"], e.get("licence") or "non précisée",
             e.get("usage_commercial") if e.get("usage_commercial") in USAGES else "inconnu", _maintenant()))
        bilan["ajoutees"] += 1
    return bilan


def ajouter_fichier(conn, dossier_photos: Path, categorie_code: str, nom: str, contenu: bytes, references: str,
                    numero_661: str | None = None, source_nom: str = "Photo personnelle",
                    licence: str = "photo personnelle", usage: str = "oui") -> int:
    """Photo de référence ajoutée à la main (la sienne) : références saisies par l'utilisateur = vérifiées."""
    if not image_valide(contenu):
        raise ErreurMetier("Envoyez une image JPEG, PNG ou WebP de moins de 15 Mo.")
    refs = _refs(references)
    if not refs:
        raise ErreurMetier("Indiquez au moins une référence de Mac (A1706…) sur laquelle va cette pièce.")
    dossier = Path(dossier_photos) / SOUS_DOSSIER
    dossier.mkdir(parents=True, exist_ok=True)
    fichier = _nom_fichier({"categorie_code": categorie_code}, contenu)
    (dossier / fichier).write_bytes(contenu)
    return conn.execute(
        "INSERT INTO bibliotheque_photos (categorie_code, nom, numero_661, references_verifiees, fichier, sha256,"
        " source_nom, source_url, image_url, licence, usage_commercial, ajoute_le)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (categorie_code, nom or categorie_code, numero_661, ",".join(refs), fichier, hashlib.sha256(contenu).hexdigest(),
         source_nom, f"local:{fichier}", None, licence, usage if usage in USAGES else "inconnu", _maintenant())).lastrowid


def annee_compatible(ligne, annee) -> bool:
    """Années écrites par la source (« Mid 2009 - Mid 2012 » = 2009 à 2012). Année du Mac inconnue :
    la photo n'est retenue que si la source ne précise pas d'année ou n'en donne qu'une plage unique."""
    annees = [int(a) for a in (ligne["annees"] or "").split(",") if a]
    if not annees:
        return True
    if not annee:
        return False
    return min(annees) <= int(annee) <= max(annees)


def pour(conn, categorie_code: str, reference: str | None, annee=None, limite: int = 3) -> list:
    """Photos de référence d'un type de pièce pour une référence de Mac — compatibilité vérifiée seulement."""
    if not reference:
        return []
    lignes = conn.execute(
        "SELECT * FROM bibliotheque_photos WHERE categorie_code = ? AND fichier IS NOT NULL"
        " AND (',' || references_verifiees || ',') LIKE ? ORDER BY usage_commercial = 'oui' DESC, id",
        (categorie_code, f"%,{reference.upper()},%")).fetchall()
    return [x for x in lignes if annee_compatible(x, annee)][:limite]


def pour_mac(conn, reference: str | None, annee=None) -> dict[str, dict]:
    """{code de catégorie: photo} pour la page de démontage d'un Mac."""
    if not reference:
        return {}
    resultat: dict[str, dict] = {}
    for ligne in conn.execute(
            "SELECT * FROM bibliotheque_photos WHERE fichier IS NOT NULL AND (',' || references_verifiees || ',') LIKE ?"
            " ORDER BY usage_commercial = 'oui' DESC, id", (f"%,{reference.upper()},%",)):
        if annee_compatible(ligne, annee):
            resultat.setdefault(ligne["categorie_code"], ligne)
    return resultat


def a_photo_personnelle(conn, piece) -> bool:
    """La pièce (ou son produit, ou la photothèque pour son modèle) a déjà une photo de l'utilisateur."""
    if conn.execute("SELECT 1 FROM photos WHERE piece_id = ?", (piece["id"],)).fetchone():
        return True
    if piece["groupe_id"] and conn.execute(
            "SELECT 1 FROM photos ph JOIN produits pr ON pr.id = ph.produit_id WHERE pr.groupe_id = ?",
            (piece["groupe_id"],)).fetchone():
        return True
    reference = piece["mac_reference"] if "mac_reference" in piece.keys() else None
    return bool(reference and conn.execute(
        "SELECT 1 FROM photos WHERE lib_categorie_id = ? AND lib_reference = ?",
        (piece["categorie_id"], reference)).fetchone())


def pour_piece(conn, piece) -> list:
    """Photos de référence à montrer sur la fiche d'une pièce. Écran complet et top case : seulement
    s'il n'existe aucune photo personnelle (les vôtres restent prioritaires)."""
    if piece["categorie_code"] in PRIORITE_PERSONNELLE and a_photo_personnelle(conn, piece):
        return []
    try:
        attrs = json.loads(piece["attributs"] or "{}")
    except ValueError:
        attrs = {}
    reference = (piece["mac_reference"] if "mac_reference" in piece.keys() else None) or attrs.get("reference")
    return pour(conn, piece["categorie_code"], reference, attrs.get("annee"))


def bilan(conn) -> dict:
    lignes = conn.execute("SELECT * FROM bibliotheque_photos ORDER BY categorie_code, nom").fetchall()
    refs: set[str] = set()
    for x in lignes:
        refs.update(r for r in (x["references_verifiees"] or "").split(",") if r)
    noms = apple.noms_references(conn)
    return {
        "total": len(lignes),
        "par_type": {k: sum(1 for x in lignes if x["categorie_code"] == k) for k in sorted({x["categorie_code"] for x in lignes})},
        "references": sorted(refs), "noms": noms,
        "sans_compatibilite": sum(1 for x in lignes if not x["references_verifiees"]),
        "usage": {k: sum(1 for x in lignes if x["usage_commercial"] == k) for k in USAGES},
    }


# --------------------------------------------------------------------------
# Pose automatique sur les annonces (photos autorisées au commerce seulement)
# --------------------------------------------------------------------------

SANS_POSE_AUTO = ("ECR", "DAL", "TC", "CLA")    # écran et clavier : vos propres photos uniquement


def photo_pour_annonce(conn, pr):
    """Photo de référence utilisable sur l'annonce d'un produit : compatibilité vérifiée (référence et année)
    ET usage commercial autorisé. Jamais pour l'écran ni le clavier / top case."""
    if pr["categorie_code"] in SANS_POSE_AUTO:
        return None
    try:
        attrs = json.loads(pr["attributs"] or "{}")
    except (TypeError, ValueError):
        attrs = {}
    for ligne in pour(conn, pr["categorie_code"], pr["reference"], attrs.get("annee"), limite=20):
        if ligne["usage_commercial"] == "oui":
            return ligne
    return None


def poser_sur_produit(conn, pr, dossier_photos: Path) -> bool:
    """Produit sans aucune photo : la photo de référence autorisée devient sa photo (retirable avec ×).
    La description dit alors « photos représentatives »."""
    from . import photos
    if photos.pour_produit(conn, pr)[0]:
        return False
    ligne = photo_pour_annonce(conn, pr)
    if not ligne:
        return False
    source = Path(dossier_photos) / SOUS_DOSSIER / ligne["fichier"]
    if not source.is_file():
        return False
    nom = f"{pr['code']}_ref_{ligne['fichier']}"
    (Path(dossier_photos) / nom).write_bytes(source.read_bytes())
    photos.ajouter(conn, nom, produit_id=pr["id"],
                   legende=f"Photo de référence — {ligne['source_nom']} ({ligne['licence']})")
    return True


def autoriser_source(conn, source_nom: str, preuve: str) -> int:
    """Accord écrit obtenu d'une source : ses images passent en « usage commercial autorisé »."""
    preuve = (preuve or "").strip()
    if len(preuve) < 5:
        raise ErreurMetier("Indiquez la preuve de l'accord écrit (date, e-mail, nom de la personne).")
    return conn.execute("UPDATE bibliotheque_photos SET usage_commercial = 'oui', licence = licence || ? WHERE source_nom = ?"
                        " AND usage_commercial != 'oui'", (f" — accord écrit : {preuve}", source_nom)).rowcount
