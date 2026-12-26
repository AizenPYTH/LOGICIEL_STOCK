"""Sauvegardes : automatiques, manuelles, historique, vérification et restauration contrôlée.

Dans donnees/sauvegardes/ :
  * stock-AAAA-MM-JJ_HHMMSS-<type>.zip : copie cohérente de la base (API de sauvegarde SQLite,
    sûre même pendant que le logiciel travaille), documents des palettes et manifeste.json
    (version, date, nombre de lignes par table, contrôle d'intégrité, empreinte SHA-256) ;
  * photos/ : copie de chaque photo, ajoutée une seule fois et jamais effacée (les photos ne
    sont pas recopiées dans chaque archive : pas de dizaines de gigaoctets en double).

Types : auto (au démarrage puis toutes les N heures s'il y a eu des changements), manuelle,
avant-restauration, importee (archive apportée depuis une clé USB).
Une restauration vérifie d'abord l'archive, sauvegarde l'état actuel, puis recopie la base par
l'API SQLite dans la base ouverte (les autres connexions voient le nouveau contenu) et applique
les migrations si l'archive vient d'une ancienne version.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path

journal = logging.getLogger("stock.sauvegardes")

TYPES = {"auto": "Automatique", "manuelle": "Manuelle", "avant-restauration": "Avant restauration",
         "avant-suppression": "Avant suppression",
         "importee": "Importée", "avant-maj": "Avant mise à jour", "transfert": "Transfert (avec photos)"}
TABLES_COMPTEES = ["lots", "macs", "pieces", "produits", "bacs", "annonces", "photos", "ebay_ventes", "historique"]
_NOM = re.compile(r"^stock-(\d{4}-\d{2}-\d{2})_(\d{6})-([a-z-]+)\.zip$")
_verrou = threading.Lock()


class ErreurSauvegarde(Exception):
    pass


def dossier(donnees: Path) -> Path:
    d = Path(donnees) / "sauvegardes"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sha256(chemin: Path) -> str:
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def _comptes(conn) -> dict:
    resultat = {}
    for t in TABLES_COMPTEES:
        try:
            resultat[t] = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        except sqlite3.Error:
            resultat[t] = None
    return resultat


def _dernier_evenement(conn) -> int:
    try:
        return conn.execute("SELECT COALESCE(MAX(id), 0) FROM historique").fetchone()[0]
    except sqlite3.Error:
        return 0


def _copier_photos(donnees: Path) -> int:
    """Photos nouvelles -> sauvegardes/photos (une seule fois). Renvoie le nombre copié."""
    source = Path(donnees) / "photos"
    cible = dossier(donnees) / "photos"
    cible.mkdir(exist_ok=True)
    n = 0
    if source.is_dir():
        for f in source.iterdir():
            if f.is_file() and not (cible / f.name).exists():
                shutil.copy2(f, cible / f.name)
                n += 1
    return n


def creer(conn, donnees: Path, type_: str = "manuelle", operateur: str | None = None, note: str | None = None,
          avec_photos: bool | None = None) -> dict:
    """Crée une archive. Renvoie sa description (voir lister)."""
    from . import __version__
    if type_ not in TYPES:
        raise ErreurSauvegarde("Type de sauvegarde inconnu.")
    donnees = Path(donnees)
    with _verrou:
        maintenant = datetime.now()
        nom = f"stock-{maintenant:%Y-%m-%d_%H%M%S}-{type_}.zip"
        chemin = dossier(donnees) / nom
        while chemin.exists():  # deux sauvegardes dans la même seconde
            time.sleep(1)
            maintenant = datetime.now()
            nom = f"stock-{maintenant:%Y-%m-%d_%H%M%S}-{type_}.zip"
            chemin = dossier(donnees) / nom
        with tempfile.TemporaryDirectory() as tmp:
            copie = Path(tmp) / "stock.db"
            dest = sqlite3.connect(copie)
            try:
                conn.backup(dest)
                integrite = dest.execute("PRAGMA integrity_check").fetchone()[0]
                dest.row_factory = sqlite3.Row
                comptes = _comptes(dest)
                version_base = dest.execute("PRAGMA user_version").fetchone()[0]
                dernier = _dernier_evenement(dest)
            finally:
                dest.close()
            manifeste = {
                "logiciel": __version__, "version_base": version_base, "date": maintenant.strftime("%Y-%m-%d %H:%M:%S"),
                "type": type_, "operateur": operateur, "note": note, "comptes": comptes, "integrite": integrite,
                "sha256_base": _sha256(copie), "dernier_evenement": dernier,
            }
            partiel = chemin.with_suffix(".partiel")
            with zipfile.ZipFile(partiel, "w", zipfile.ZIP_DEFLATED) as z:
                z.write(copie, "stock.db")
                dossiers = ["documents"]
                if avec_photos or (avec_photos is None and type_ in ("manuelle", "transfert")):
                    dossiers.append("photos")      # archive complète : utilisable seule sur un autre PC
                for sous in dossiers:
                    d = donnees / sous
                    if d.is_dir():
                        for f in d.iterdir():
                            if f.is_file():
                                z.write(f, f"{sous}/{f.name}")
                z.writestr("manifeste.json", json.dumps(manifeste, ensure_ascii=False, indent=2))
            partiel.replace(chemin)  # jamais d'archive à moitié écrite sous le nom définitif
        manifeste["photos_copiees"] = _copier_photos(donnees)
    copie_externe = _copie_externe(conn, chemin)
    info = _decrire(chemin, manifeste)
    info["copie_externe"] = copie_externe
    journal.info("Sauvegarde %s créée (%s)", nom, type_)
    return info


def _copie_externe(conn, chemin: Path) -> str | None:
    """Copie aussi l'archive dans le dossier choisi (clé USB, OneDrive…), si réglé et accessible."""
    from .services import parametres
    cible = (parametres(conn).get("sauvegarde_copie_dossier") or "").strip()
    if not cible:
        return None
    try:
        d = Path(cible)
        if not d.is_dir():
            return f"Dossier de copie introuvable : {cible}"
        shutil.copy2(chemin, d / chemin.name)
        _copier_photos_vers(Path(chemin).parent.parent, d / "photos")   # photos : une fois chacune, jamais effacées
        return f"Copiée dans {cible}"
    except OSError as exc:
        journal.warning("Copie de la sauvegarde dans %s impossible : %s", cible, exc)
        return f"Copie impossible dans {cible} : {exc}"


def _copier_photos_vers(donnees: Path, cible: Path) -> int:
    source = Path(donnees) / "photos"
    if not source.is_dir():
        return 0
    cible.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in source.iterdir():
        if f.is_file() and not (cible / f.name).exists():
            shutil.copy2(f, cible / f.name)
            n += 1
    return n


def dossier_onedrive() -> Path | None:
    """Dossier OneDrive de Windows (synchronisé dans le cloud Microsoft), s'il existe."""
    import os
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        v = os.environ.get(var)
        if v and Path(v).is_dir():
            return Path(v) / "Stock Mac - sauvegardes"
    return None


# --------------------------------------------------------------------------
# Transfert vers un autre PC (réseau local, code à 6 chiffres)
# --------------------------------------------------------------------------

_transferts: dict[str, dict] = {}
DUREE_TRANSFERT = 30 * 60


def ouvrir_transfert(nom: str) -> str:
    """Code à 6 chiffres valable 30 minutes pour que l'autre PC récupère l'archive `nom`."""
    import secrets
    _transferts.clear()                  # un seul transfert à la fois
    code = f"{secrets.randbelow(1_000_000):06d}"
    _transferts[code] = {"nom": nom, "fin": time.time() + DUREE_TRANSFERT, "essais": 0}
    return code


def transfert_ouvert() -> dict | None:
    for code, t in list(_transferts.items()):
        if t["fin"] > time.time():
            return {"code": code, **t}
    return None


_essais_rates = {"n": 0}


def archive_du_code(donnees: Path, code: str) -> Path:
    t = _transferts.get((code or "").strip())
    if not t or t["fin"] < time.time():
        _essais_rates["n"] += 1
        if _essais_rates["n"] >= 20:         # trop d'essais : on ferme tout
            _transferts.clear()
            _essais_rates["n"] = 0
        raise ErreurSauvegarde("Code inconnu ou expiré.")
    return trouver(donnees, t["nom"])


def recevoir(donnees: Path, adresse: str, code: str, port_defaut: int) -> dict:
    """Télécharge l'archive de l'autre PC (réseau local seulement), la vérifie et l'ajoute à l'historique."""
    import ipaddress
    import urllib.request
    adresse = (adresse or "").strip().removeprefix("http://").split("/", 1)[0]
    hote, _, port = adresse.partition(":")
    try:
        ip = ipaddress.ip_address(hote)
    except ValueError:
        raise ErreurSauvegarde("Adresse invalide : tapez les chiffres affichés sur l'autre PC (ex. 192.168.1.20).")
    if not (ip.is_private or ip.is_loopback):
        raise ErreurSauvegarde("Seulement un PC du même réseau (adresse 192.168… ou 10…).")
    port = int(port) if port.isdigit() else port_defaut
    code = "".join(ch for ch in (code or "") if ch.isdigit())
    if len(code) != 6:
        raise ErreurSauvegarde("Le code fait 6 chiffres.")
    url = f"http://{ip}:{port}/transfert/{code}"
    with tempfile.TemporaryDirectory() as tmp:
        essai = Path(tmp) / "archive.zip"
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(url, timeout=30) as r, open(essai, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
        except Exception as exc:  # noqa: BLE001
            code_http = getattr(exc, "code", None)
            if code_http in (403, 404):
                raise ErreurSauvegarde("L'autre PC refuse : code faux ou expiré. Recréez un code sur l'autre PC.")
            raise ErreurSauvegarde(f"Impossible de joindre l'autre PC ({ip}) : vérifiez que Stock Mac y est ouvert "
                                   f"et que les deux PC sont sur le même Wi-Fi. ({exc})")
        v = verifier_archive(essai)
        if not v["ok"]:
            raise ErreurSauvegarde("Archive reçue mais refusée : " + " ".join(v["messages"]))
        cible = dossier(donnees) / f"stock-{datetime.now():%Y-%m-%d_%H%M%S}-importee.zip"
        shutil.copy2(essai, cible)
    return _decrire(cible)


def lire_manifeste(chemin: Path) -> dict:
    try:
        with zipfile.ZipFile(chemin) as z:
            return json.loads(z.read("manifeste.json").decode("utf-8"))
    except (KeyError, zipfile.BadZipFile, OSError, ValueError):
        return {}


def _decrire(chemin: Path, manifeste: dict | None = None) -> dict:
    m = manifeste if manifeste is not None else lire_manifeste(chemin)
    trouve = _NOM.match(chemin.name)
    type_ = m.get("type") or (trouve.group(3) if trouve else "importee")
    return {
        "nom": chemin.name, "chemin": chemin, "taille": chemin.stat().st_size if chemin.exists() else 0,
        "date": m.get("date") or (datetime.fromtimestamp(chemin.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
                                  if chemin.exists() else ""),
        "type": type_, "type_texte": TYPES.get(type_, type_), "logiciel": m.get("logiciel"), "note": m.get("note"),
        "operateur": m.get("operateur"), "comptes": m.get("comptes") or {}, "integrite": m.get("integrite"),
        "manifeste": bool(m),
    }


def lister(donnees: Path) -> list[dict]:
    fichiers = [f for f in dossier(donnees).glob("*.zip") if f.is_file()]
    return sorted((_decrire(f) for f in fichiers), key=lambda x: x["date"], reverse=True)


def trouver(donnees: Path, nom: str) -> Path:
    """Le fichier d'une sauvegarde, par son nom seul (jamais un chemin fourni par la page)."""
    if not nom or "/" in nom or "\\" in nom or not nom.endswith(".zip"):
        raise ErreurSauvegarde("Sauvegarde introuvable.")
    chemin = dossier(donnees) / nom
    if not chemin.is_file():
        raise ErreurSauvegarde("Sauvegarde introuvable.")
    return chemin


def supprimer(donnees: Path, nom: str) -> None:
    trouver(donnees, nom).unlink()


def verifier_archive(chemin: Path) -> dict:
    """Ouvre l'archive et contrôle la base qu'elle contient. {ok, messages, manifeste, comptes}."""
    messages, ok = [], True
    m = lire_manifeste(chemin)
    try:
        with zipfile.ZipFile(chemin) as z:
            if z.testzip() is not None:
                raise ErreurSauvegarde("archive abîmée")
            if "stock.db" not in z.namelist():
                raise ErreurSauvegarde("pas de base « stock.db » dans l'archive")
            with tempfile.TemporaryDirectory() as tmp:
                z.extract("stock.db", tmp)
                copie = Path(tmp) / "stock.db"
                if m.get("sha256_base") and _sha256(copie) != m["sha256_base"]:
                    ok = False
                    messages.append("L'empreinte de la base ne correspond pas au manifeste.")
                c = sqlite3.connect(copie)
                try:
                    integrite = c.execute("PRAGMA integrity_check").fetchone()[0]
                    tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                    comptes = _comptes(c)
                    version = c.execute("PRAGMA user_version").fetchone()[0]
                    demo = "parametres" in tables and bool(c.execute(
                        "SELECT 1 FROM parametres WHERE cle = 'mode_demo' AND valeur = '1'").fetchone())
                finally:
                    c.close()
    except (zipfile.BadZipFile, ErreurSauvegarde, sqlite3.DatabaseError, OSError) as exc:
        return {"ok": False, "messages": [f"Archive illisible : {exc}"], "manifeste": m, "comptes": {}}
    if integrite != "ok":
        ok = False
        messages.append(f"Base abîmée : {integrite}")
    manquantes = {"lots", "macs", "pieces", "historique"} - tables
    if manquantes:
        ok = False
        messages.append("Ce n'est pas une sauvegarde de Stock Mac (tables manquantes : " + ", ".join(sorted(manquantes)) + ").")
    if ok:
        messages.append(f"Base intacte (version {version}) : " + ", ".join(
            f"{v} {k}" for k, v in comptes.items() if v is not None and k in ("lots", "macs", "pieces", "produits")) + ".")
    if demo:
        messages.append("Sauvegarde de la DÉMONSTRATION (données fictives).")
    return {"ok": ok, "messages": messages, "manifeste": m, "comptes": comptes, "version": version, "demo": demo}


def importer(donnees: Path, nom_origine: str, contenu: bytes) -> dict:
    """Archive apportée de l'extérieur (clé USB…) : rangée avec les autres après vérification."""
    with tempfile.TemporaryDirectory() as tmp:
        essai = Path(tmp) / "archive.zip"
        essai.write_bytes(contenu)
        v = verifier_archive(essai)
        if not v["ok"]:
            raise ErreurSauvegarde(f"{nom_origine} : " + " ".join(v["messages"]))
        cible = dossier(donnees) / f"stock-{datetime.now():%Y-%m-%d_%H%M%S}-importee.zip"
        shutil.copy2(essai, cible)
    return _decrire(cible)


def restaurer(conn, donnees: Path, nom: str, operateur: str | None = None) -> dict:
    """Restauration contrôlée. Renvoie {avant: sauvegarde de l'état remplacé, comptes, photos_restaurees}."""
    from . import db, migrations
    chemin = trouver(donnees, nom)
    v = verifier_archive(chemin)
    if not v["ok"]:
        raise ErreurSauvegarde("Restauration refusée : " + " ".join(v["messages"]))
    if (v.get("version") or 0) > migrations.VERSION:
        raise ErreurSauvegarde("Cette sauvegarde vient d'une version plus récente du logiciel : mettez d'abord le logiciel à jour.")
    from .demo import est_demo
    if v.get("demo") and not est_demo(conn):
        raise ErreurSauvegarde("Restauration refusée : c'est une sauvegarde de la démonstration (données fictives). "
                               "Elle ne peut pas remplacer vos vraies données.")
    if est_demo(conn) and not v.get("demo"):
        raise ErreurSauvegarde("Restauration refusée : la démonstration ne reprend pas de vraies données. "
                               "Restaurez cette sauvegarde dans Stock Mac ouvert normalement.")
    conn.commit()
    avant = creer(conn, donnees, "avant-restauration", operateur, f"avant de restaurer {nom}")
    donnees = Path(donnees)
    with _verrou, tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(chemin) as z:
        z.extract("stock.db", tmp)
        source = sqlite3.connect(Path(tmp) / "stock.db")
        try:
            source.backup(conn)  # remplace le contenu de la base ouverte, page par page, sous verrou SQLite
        finally:
            source.close()
        for membre in z.namelist():
            if membre.startswith(("documents/", "photos/")) and not membre.endswith("/"):
                sous, nom_fichier = membre.split("/", 1)
                if "/" in nom_fichier or nom_fichier.startswith("."):
                    continue
                cible = donnees / sous / nom_fichier
                cible.parent.mkdir(parents=True, exist_ok=True)
                with z.open(membre) as f, open(cible, "wb") as sortie:
                    shutil.copyfileobj(f, sortie)
    # Archive d'une ancienne version : même mise à jour qu'au démarrage (copie, schéma, migrations).
    db.mettre_a_niveau(conn, donnees / "stock.db")
    restaurees = _restaurer_photos(conn, donnees)
    from .services import journaliser
    journaliser(conn, operateur, "BASE", "Sauvegarde restaurée",
                f"{nom} — état précédent gardé dans {avant['nom']}")
    conn.commit()
    return {"avant": avant, "comptes": _comptes(conn), "photos_restaurees": restaurees}


def _restaurer_photos(conn, donnees: Path) -> int:
    """Photos citées par la base mais absentes du dossier : reprises dans la copie des sauvegardes."""
    copie = dossier(donnees) / "photos"
    cible = Path(donnees) / "photos"
    cible.mkdir(exist_ok=True)
    n = 0
    for (fichier,) in conn.execute("SELECT DISTINCT fichier FROM photos"):
        if fichier and not (cible / fichier).exists() and (copie / fichier).exists():
            shutil.copy2(copie / fichier, cible / fichier)
            n += 1
    return n


# --------------------------------------------------------------------------
# Sauvegarde automatique
# --------------------------------------------------------------------------

def _reglages(conn) -> dict:
    from .services import parametres
    p = parametres(conn)

    def entier(cle, defaut, mini):
        try:
            return max(mini, int(p.get(cle) or defaut))
        except ValueError:
            return defaut
    return {"actif": p.get("sauvegarde_auto", "1") == "1", "heures": entier("sauvegarde_intervalle_heures", 6, 1),
            "conserver": entier("sauvegarde_conserver", 30, 3)}


def derniere_auto(donnees: Path) -> dict | None:
    autos = [s for s in lister(donnees) if s["type"] == "auto"]
    return autos[0] if autos else None


def auto_si_besoin(conn, donnees: Path, force: bool = False) -> dict | None:
    """Sauvegarde automatique si l'intervalle est passé ET qu'il y a eu des changements depuis la dernière."""
    r = _reglages(conn)
    if not r["actif"] and not force:
        return None
    derniere = derniere_auto(donnees)
    if derniere and not force:
        try:
            age_h = (datetime.now() - datetime.strptime(derniere["date"], "%Y-%m-%d %H:%M:%S")).total_seconds() / 3600
        except ValueError:
            age_h = 999
        m = lire_manifeste(derniere["chemin"])
        if age_h < r["heures"] or m.get("dernier_evenement") == _dernier_evenement(conn):
            return None
    info = creer(conn, donnees, "auto", "Sauvegarde automatique")
    nettoyer(donnees, r["conserver"])
    return info


def a_la_fermeture(chemin_db: Path, donnees: Path) -> dict | None:
    """Fenêtre fermée : une sauvegarde s'il y a eu du travail depuis la dernière (rien si rien n'a changé)."""
    from . import db
    conn = db.connecter(chemin_db)
    try:
        r = _reglages(conn)
        if not r["actif"]:
            return None
        derniere = derniere_auto(donnees)
        if derniere and lire_manifeste(derniere["chemin"]).get("dernier_evenement") == _dernier_evenement(conn):
            return None
        info = creer(conn, donnees, "auto", "Sauvegarde à la fermeture du logiciel")
        nettoyer(donnees, r["conserver"])
        return info
    finally:
        conn.close()


def nettoyer(donnees: Path, conserver: int) -> list[str]:
    """Ne garde que les `conserver` dernières sauvegardes automatiques (les autres types sont gardés)."""
    autos = [s for s in lister(donnees) if s["type"] == "auto"]
    supprimees = []
    for s in autos[conserver:]:
        try:
            s["chemin"].unlink()
            supprimees.append(s["nom"])
        except OSError:
            pass
    return supprimees


def demarrer(chemin_db: Path, donnees: Path) -> threading.Thread:
    """Fil de fond : une sauvegarde au démarrage (s'il y a du nouveau), puis vérification chaque heure."""
    from . import db

    def boucle():
        while True:
            try:
                conn = db.connecter(chemin_db)
                try:
                    auto_si_besoin(conn, donnees)
                finally:
                    conn.close()
            except Exception:  # noqa: BLE001 - une sauvegarde ratée ne doit jamais arrêter le logiciel
                journal.exception("Sauvegarde automatique")
            time.sleep(3600)
    fil = threading.Thread(target=boucle, name="sauvegardes", daemon=True)
    fil.start()
    return fil


# --------------------------------------------------------------------------
# Vérification de la base ouverte
# --------------------------------------------------------------------------

def verifier_base(conn, donnees: Path | None = None) -> list[dict]:
    """Contrôles techniques et de cohérence. [{niveau: ok|attention|erreur, titre, detail, reparable}]."""
    resultats = []

    def noter(niveau, titre, detail="", reparable=None):
        resultats.append({"niveau": niveau, "titre": titre, "detail": detail, "reparable": reparable})

    integrite = conn.execute("PRAGMA integrity_check").fetchone()[0]
    noter("ok" if integrite == "ok" else "erreur", "Intégrité du fichier de la base",
          "aucune page abîmée" if integrite == "ok" else integrite)
    fk = conn.execute("PRAGMA foreign_key_check").fetchall()
    noter("ok" if not fk else "erreur", "Liens entre les tables",
          "tous les liens sont valides" if not fk else f"{len(fk)} lien(s) cassé(s)")
    for nom, prefixe, table in (("PIECE", "P-", "pieces"), ("MAC", "MAC-", "macs"), ("PRODUIT", "PR-", "produits")):
        maxi = conn.execute(f"SELECT MAX(CAST(SUBSTR(code, {len(prefixe) + 1}) AS INTEGER)) FROM {table}"
                            f" WHERE code LIKE ?", (prefixe + "%",)).fetchone()[0] or 0
        compteur = conn.execute("SELECT valeur FROM compteurs WHERE nom = ?", (nom,)).fetchone()
        valeur = compteur[0] if compteur else 0
        if valeur < maxi:
            noter("erreur", f"Numérotation {prefixe}…", f"compteur à {valeur} alors que {prefixe}{maxi} existe :"
                  " risque de code en double", "compteurs")
        else:
            noter("ok", f"Numérotation {prefixe}…", f"prochain : {prefixe}{valeur + 1}")
    vendues_rangees = conn.execute("SELECT COUNT(*) FROM pieces WHERE statut IN ('vendue', 'rebut') AND bac_id IS NOT NULL"
                                   ).fetchone()[0]
    if vendues_rangees:
        noter("attention", "Pièces sorties encore liées à un bac", f"{vendues_rangees} pièce(s)", "bacs")
    resa = conn.execute("SELECT COUNT(*) FROM pieces p WHERE p.statut = 'reservee' AND NOT EXISTS"
                        " (SELECT 1 FROM ventes_pieces vp WHERE vp.piece_id = p.id)").fetchone()[0]
    if resa:
        noter("attention", "Pièces réservées sans commande", f"{resa} pièce(s) : vérifiez-les dans Ventes eBay")
    integ = conn.execute("SELECT COUNT(*) FROM pieces WHERE statut IN ('integree', 'interne', 'rebut') AND groupe_id IS NOT NULL"
                         ).fetchone()[0]
    sans_groupe = conn.execute("SELECT COUNT(*) FROM pieces WHERE statut = 'en_stock' AND groupe_id IS NULL AND parent_id IS NULL"
                               " AND grade IS NOT NULL AND attributs LIKE '%\"reference\": \"A%'").fetchone()[0]
    if integ or sans_groupe:
        noter("attention", "Regroupement des pièces", f"{integ + sans_groupe} pièce(s) à reclasser", "groupes")
    else:
        noter("ok", "Regroupement des pièces", "chaque pièce est dans le bon produit")
    doublons = conn.execute("SELECT numero_serie, COUNT(*) FROM macs WHERE numero_serie IS NOT NULL AND numero_serie != ''"
                            " GROUP BY numero_serie HAVING COUNT(*) > 1").fetchall()
    noter("ok" if not doublons else "attention", "Numéros de série en double",
          "aucun" if not doublons else ", ".join(d[0] for d in doublons[:5]))
    if donnees is not None:
        manquantes = [f for (f,) in conn.execute("SELECT DISTINCT fichier FROM photos")
                      if f and not (Path(donnees) / "photos" / f).exists()]
        if manquantes:
            copie = dossier(donnees) / "photos"
            recuperables = sum(1 for f in manquantes if (copie / f).exists())
            noter("attention", "Photos manquantes", f"{len(manquantes)} fichier(s), dont {recuperables} récupérable(s)"
                  " dans les sauvegardes", "photos" if recuperables else None)
        else:
            noter("ok", "Photos", "tous les fichiers sont présents")
    return resultats


def reparer(conn, quoi: str, donnees: Path | None = None) -> str:
    """Réparations sûres uniquement (aucune donnée effacée)."""
    from . import produits
    if quoi == "compteurs":
        for nom, prefixe, table in (("PIECE", "P-", "pieces"), ("MAC", "MAC-", "macs"), ("PRODUIT", "PR-", "produits")):
            maxi = conn.execute(f"SELECT MAX(CAST(SUBSTR(code, {len(prefixe) + 1}) AS INTEGER)) FROM {table}"
                                f" WHERE code LIKE ?", (prefixe + "%",)).fetchone()[0] or 0
            conn.execute("INSERT OR IGNORE INTO compteurs (nom, valeur) VALUES (?, 0)", (nom,))
            conn.execute("UPDATE compteurs SET valeur = MAX(valeur, ?) WHERE nom = ?", (maxi, nom))
        return "Numérotation remise à niveau."
    if quoi == "bacs":
        n = conn.execute("UPDATE pieces SET bac_id = NULL WHERE statut IN ('vendue', 'rebut') AND bac_id IS NOT NULL").rowcount
        return f"{n} pièce(s) sortie(s) détachée(s) de leur bac."
    if quoi == "groupes":
        ids = [r[0] for r in conn.execute("SELECT id FROM pieces WHERE statut != 'vendue'")]
        for pid in ids:
            produits.regrouper(conn, pid)
        return f"{len(ids)} pièce(s) reclassée(s)."
    if quoi == "photos" and donnees is not None:
        return f"{_restaurer_photos(conn, donnees)} photo(s) récupérée(s) depuis les sauvegardes."
    raise ErreurSauvegarde("Réparation inconnue.")
