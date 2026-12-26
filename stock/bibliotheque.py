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

CATALOGUE = Path(__file__).parent / "data" / "bibliotheque_pieces.json"            # MacBook (Meifixes)
CATALOGUES = (CATALOGUE, Path(__file__).parent / "data" / "bibliotheque_iphone.json")   # + iPhone (iFixit)
SOUS_DOSSIER = "bibliotheque"
PRIORITE_PERSONNELLE = ("ECR", "TC")          # vos photos d'abord
USAGES = {"oui": "Usage commercial autorisé", "non": "Usage commercial interdit",
          "inconnu": "Droits non confirmés : usage interne seulement"}
RE_REF = re.compile(r"^(A\d{4}|IPHONE[ A-Z0-9]*)$")     # A1706… ou un modèle d'iPhone (« IPHONE 13 PRO »)


def _maintenant() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _refs(valeur) -> list[str]:
    if isinstance(valeur, str):
        valeur = re.split(r"[,;]+", valeur) if "IPHONE" in valeur.upper() else re.split(r"[,;\s]+", valeur)
    return sorted({str(x).strip().upper() for x in (valeur or []) if RE_REF.match(str(x).strip().upper())})


def lire_catalogue(chemin: Path | None = None) -> dict:
    """Un catalogue, ou tous (MacBook + iPhone) réunis."""
    if chemin is not None:
        return json.loads(chemin.read_text(encoding="utf-8")) if chemin.is_file() else {"pieces": []}
    tous = {"pieces": [], "sources": []}
    for c in CATALOGUES:
        if c.is_file():
            d = json.loads(c.read_text(encoding="utf-8"))
            tous["pieces"] += d.get("pieces", [])
            tous["sources"].append({k: d.get(k) for k in ("source", "date", "droits")})
    return tous


def _ligne_valeurs(e: dict, fichier=None, sha=None) -> tuple:
    verifiees = _refs(e.get("references_verifiees"))
    non_verifiees = [r for r in _refs(e.get("references_non_verifiees")) if r not in verifiees]
    return (e["categorie_code"], e["nom"].strip(), (e.get("numero_661") or "").strip() or None, ",".join(verifiees),
            ",".join(non_verifiees), ",".join(str(int(a)) for a in e.get("annees") or []), fichier, sha,
            e.get("source_nom") or "?", e["source_url"], e["image_url"], e.get("licence") or "non précisée",
            e.get("usage_commercial") if e.get("usage_commercial") in USAGES else "inconnu", _maintenant())


INSERT = ("INSERT INTO bibliotheque_photos (categorie_code, nom, numero_661, references_verifiees,"
          " references_non_verifiees, annees, fichier, sha256, source_nom, source_url, image_url, licence,"
          " usage_commercial, ajoute_le) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")


def synchroniser(conn) -> int:
    """Le catalogue fourni avec le logiciel entre dans la bibliothèque (fiches seulement ; chaque image
    est téléchargée la première fois qu'elle s'affiche). Rien n'est supprimé ni modifié."""
    entrees = lire_catalogue()["pieces"]
    signature = f"{len(entrees)}:{sum(len(e.get('image_url') or '') for e in entrees)}"
    ligne = conn.execute("SELECT valeur FROM parametres WHERE cle = 'bibliotheque_catalogue'").fetchone()
    if ligne and ligne[0] == signature:
        return 0
    codes = {r[0] for r in conn.execute("SELECT code FROM categories")}
    connues = {(r[0], r[1]) for r in conn.execute("SELECT source_url, image_url FROM bibliotheque_photos")}
    nouvelles = []
    for e in entrees:
        cle = (e.get("source_url"), e.get("image_url"))
        if e.get("categorie_code") in codes and cle[0] and (cle[1] or "").startswith("https://") and cle not in connues:
            connues.add(cle)
            nouvelles.append(_ligne_valeurs(e))
    conn.executemany(INSERT, nouvelles)
    conn.execute("INSERT INTO parametres (cle, valeur) VALUES ('bibliotheque_catalogue', ?)"
                 " ON CONFLICT(cle) DO UPDATE SET valeur = excluded.valeur", (signature,))
    return len(nouvelles)


def fichier_local(conn, dossier_photos: Path, ligne, telecharger=None) -> str | None:
    """Nom du fichier de l'image sur le PC ; téléchargée et gardée la première fois. None : pas d'image."""
    dossier = Path(dossier_photos) / SOUS_DOSSIER
    if ligne["fichier"] and (dossier / ligne["fichier"]).is_file():
        return ligne["fichier"]
    url = ligne["image_url"] or ""
    if not url.startswith("https://"):
        return None
    if telecharger is None and _en_pause(url):
        return None  # échec récent (hors ligne) : on n'attend pas à chaque image
    try:
        contenu = (telecharger or telecharger_defaut)(url)
    except Exception:  # noqa: BLE001 — hors ligne : réessayé plus tard
        if telecharger is None:
            _noter_echec(url)
        return None
    if not image_valide(contenu):
        return None
    dossier.mkdir(parents=True, exist_ok=True)
    nom = _nom_fichier({"categorie_code": ligne["categorie_code"]}, contenu)
    (dossier / nom).write_bytes(contenu)
    conn.execute("UPDATE bibliotheque_photos SET fichier = ?, sha256 = ? WHERE id = ?",
                 (nom, hashlib.sha256(contenu).hexdigest(), ligne["id"]))
    return nom


def _nom_fichier(entree: dict, contenu: bytes) -> str:
    empreinte = hashlib.sha256(contenu).hexdigest()
    extension = ".png" if contenu.startswith(b"\x89PNG") else (".webp" if contenu[8:12] == b"WEBP" else ".jpg")
    return f"{entree['categorie_code']}_{empreinte[:16]}{extension}"


def image_valide(contenu: bytes) -> bool:
    return bool(contenu) and len(contenu) < 15 * 1024 * 1024 and (
        contenu.startswith(b"\xff\xd8\xff") or contenu.startswith(b"\x89PNG") or contenu[8:12] == b"WEBP")


# Hors ligne, chaque image attendait 30 s et bloquait le logiciel : après un échec, l'adresse (et son site,
# si le site ne répond pas du tout) est mise en pause quelques minutes, puis réessayée.
_ECHECS: dict[str, float] = {}
PAUSE_ECHEC = 300


def _site(url: str) -> str:
    return url.split("/", 3)[2] if url.count("/") >= 2 else url


def _en_pause(url: str) -> bool:
    import time
    maintenant_ = time.monotonic()
    return any(maintenant_ - _ECHECS.get(cle, -1e9) < PAUSE_ECHEC for cle in (url, _site(url)))


def _noter_echec(url: str) -> None:
    import time
    _ECHECS[url] = _ECHECS[_site(url)] = time.monotonic()


def telecharger_defaut(url: str) -> bytes:
    requete = urllib.request.Request(url, headers={"User-Agent": "StockMac/1.1 (bibliotheque de reference)"})
    from .tls import contexte
    with urllib.request.urlopen(requete, timeout=12, context=contexte()) as r:  # noqa: S310 - adresses du catalogue (https)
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
        existante = conn.execute("SELECT * FROM bibliotheque_photos WHERE source_url = ? AND image_url = ?",
                                 (e["source_url"], e["image_url"])).fetchone()
        if existante is not None:
            if existante["fichier"] and (dossier / existante["fichier"]).is_file():
                bilan["deja"] += 1
            elif fichier_local(conn, dossier_photos, existante, telecharger):
                bilan["ajoutees"] += 1
            else:
                bilan["erreurs"].append(f"{e.get('nom')} : image non téléchargée.")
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
        conn.execute(INSERT, _ligne_valeurs(e, nom, hashlib.sha256(contenu).hexdigest()))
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
        "SELECT * FROM bibliotheque_photos WHERE categorie_code = ?"
        " AND (',' || references_verifiees || ',') LIKE ? ORDER BY usage_commercial = 'oui' DESC, id",
        (categorie_code, f"%,{reference.upper()},%")).fetchall()
    return [x for x in lignes if annee_compatible(x, annee)][:limite]


def pour_mac(conn, reference: str | None, annee=None) -> dict[str, dict]:
    """{code de catégorie: photo} pour la page de démontage d'un Mac."""
    if not reference:
        return {}
    resultat: dict[str, dict] = {}
    for ligne in conn.execute(
            "SELECT * FROM bibliotheque_photos WHERE (',' || references_verifiees || ',') LIKE ?"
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
    fichier = fichier_local(conn, dossier_photos, ligne)
    if not fichier:
        return False
    source = Path(dossier_photos) / SOUS_DOSSIER / fichier
    nom = f"{pr['code']}_ref_{fichier}"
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


# --------------------------------------------------------------------------
# Page « Bibliothèque » : un modèle → tous ses composants en photo
# --------------------------------------------------------------------------

def _cle_iphone(nom: str) -> tuple:
    """Tri des iPhone dans l'ordre de sortie (approché par le numéro)."""
    n = re.search(r"\d+", nom)
    gen = {"IPHONE 1ST GENERATION": 1, "IPHONE 3G": 3, "IPHONE 3GS": 3.5, "IPHONE X": 10, "IPHONE XS": 10.2,
           "IPHONE XS MAX": 10.3, "IPHONE XR": 10.1, "IPHONE SE": 6.9, "IPHONE SE 2020": 11.5, "IPHONE SE 2022": 13.5,
           "IPHONE AIR": 17.5}.get(nom)
    return (gen if gen is not None else (float(n.group()) if n else 99), nom)


def modeles(conn) -> dict[str, list[dict]]:
    """{'MacBook': [{reference, nom, photos}], 'iPhone': [...]} : modèles qui ont des photos de référence."""
    compte: dict[str, int] = {}
    for (refs,) in conn.execute("SELECT references_verifiees FROM bibliotheque_photos"):
        for r in (refs or "").split(","):
            if r:
                compte[r] = compte.get(r, 0) + 1
    noms = apple.noms_references(conn)
    mac = [{"reference": r, "nom": noms.get(r, f"MacBook {r}"), "photos": n} for r, n in compte.items() if r.startswith("A")]
    iphone = [{"reference": r, "nom": nom_modele(r), "photos": n} for r, n in compte.items() if r.startswith("IPHONE")]
    return {"MacBook": sorted(mac, key=lambda x: (x["nom"].split(" A")[0], x["reference"])),
            "iPhone": sorted(iphone, key=lambda x: _cle_iphone(x["reference"]))}


def nom_modele(reference: str) -> str:
    """« IPHONE 13 PRO MAX » → « iPhone 13 Pro Max »."""
    if not reference.startswith("IPHONE"):
        return reference
    mots = reference.split()[1:]
    return "iPhone " + " ".join(m if re.match(r"^(\d+[A-Z]?|X[SR]?|SE|3GS?|4S)$", m) else m.capitalize() for m in mots)


NOMS_IPHONE = {"ECR": "Écran", "CAM": "Caméras", "COQ": "Châssis, boutons, tiroir SIM", "AUT": "Vibreur, Face ID, Touch ID",
               "NAP": "Nappes", "ANT": "Antennes", "DCIN": "Connecteur de charge", "CM": "Carte mère"}


def pour_modele(conn, reference: str) -> list[dict]:
    """Toutes les photos d'un modèle, rangées par type de pièce (vos photos de la photothèque d'abord)."""
    reference = reference.upper()
    noms = {r["code"]: r["nom"] for r in conn.execute("SELECT code, nom FROM categories")}
    if reference.startswith("IPHONE"):
        noms.update(NOMS_IPHONE)
    ordre = {r["code"]: i for i, r in enumerate(conn.execute("SELECT code FROM categories ORDER BY ordre, id"))}
    groupes: dict[str, dict] = {}
    for ph in conn.execute(
            "SELECT ph.id, ph.fichier, c.code FROM photos ph JOIN categories c ON c.id = ph.lib_categorie_id"
            " WHERE UPPER(ph.lib_reference) = ? ORDER BY ph.id", (reference,)):
        g = groupes.setdefault(ph["code"], {"code": ph["code"], "nom": noms.get(ph["code"], ph["code"]), "perso": [], "ref": []})
        g["perso"].append(ph)
    for ligne in conn.execute(
            "SELECT * FROM bibliotheque_photos WHERE (',' || references_verifiees || ',') LIKE ?"
            " ORDER BY source_nom = 'Photo personnelle' DESC, nom", (f"%,{reference},%",)):
        g = groupes.setdefault(ligne["categorie_code"], {"code": ligne["categorie_code"],
                                                         "nom": noms.get(ligne["categorie_code"], ligne["categorie_code"]),
                                                         "perso": [], "ref": []})
        g["ref"].append(ligne)
    return sorted(groupes.values(), key=lambda g: ordre.get(g["code"], 999))


# --------------------------------------------------------------------------
# Téléchargement en arrière-plan : les photos sont déjà sur le PC quand on ouvre la Bibliothèque
# --------------------------------------------------------------------------

def precharger(conn, dossier_photos: Path, telecharger=None, paralleles: int = 4, echecs_max: int = 8) -> dict:
    """Télécharge les images du catalogue pas encore sur le PC (4 à la fois). S'arrête après plusieurs
    échecs d'affilée (hors ligne) : les images restantes se téléchargeront au prochain démarrage."""
    from concurrent.futures import ThreadPoolExecutor
    dossier = Path(dossier_photos) / SOUS_DOSSIER
    lignes = [l for l in conn.execute("SELECT * FROM bibliotheque_photos WHERE image_url LIKE 'https://%' ORDER BY id")
              if not (l["fichier"] and (dossier / l["fichier"]).is_file())]
    bilan = {"telechargees": 0, "echecs": 0, "restantes": len(lignes)}
    if not lignes:
        return bilan
    charger = telecharger or telecharger_defaut

    def un(ligne):
        try:
            contenu = charger(ligne["image_url"])
            return ligne, contenu if image_valide(contenu) else None
        except Exception:  # noqa: BLE001 — hors ligne, site lent : réessayé plus tard
            return ligne, None

    suite = 0
    with ThreadPoolExecutor(max_workers=paralleles) as pool:
        for debut in range(0, len(lignes), paralleles * 4):
            for ligne, contenu in pool.map(un, lignes[debut:debut + paralleles * 4]):
                if contenu is None:
                    bilan["echecs"] += 1
                    suite += 1
                    continue
                suite = 0
                dossier.mkdir(parents=True, exist_ok=True)
                nom = _nom_fichier({"categorie_code": ligne["categorie_code"]}, contenu)
                (dossier / nom).write_bytes(contenu)
                conn.execute("UPDATE bibliotheque_photos SET fichier = ?, sha256 = ? WHERE id = ?",
                             (nom, hashlib.sha256(contenu).hexdigest(), ligne["id"]))
                bilan["telechargees"] += 1
            conn.commit()
            if suite >= echecs_max:
                break
    bilan["restantes"] = len(lignes) - bilan["telechargees"]
    return bilan


def precharger_en_arriere_plan(chemin_db, dossier_photos: Path):
    import threading

    def tache():
        from . import db
        try:
            conn = db.connecter(chemin_db)
            try:
                if synchroniser(conn):
                    conn.commit()
                precharger(conn, dossier_photos)
            finally:
                conn.close()
        except Exception:  # noqa: BLE001 — jamais bloquant
            import logging
            logging.getLogger(__name__).exception("Téléchargement des photos de la bibliothèque")

    t = threading.Thread(target=tache, daemon=True, name="bibliotheque-photos")
    t.start()
    return t
