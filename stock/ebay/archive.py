"""Sauvegarde complète des annonces eBay du compte, sur le PC (lecture seule : rien n'est modifié sur eBay).

Pourquoi : si eBay retire les annonces (compte suspendu, contrôle d'identité…), les photos hébergées
chez eBay peuvent disparaître avec elles. Ici, chaque annonce est gardée en entier sur le disque :

    archive_ebay/
      index.json                      une ligne par annonce (titre, SKU, prix, en ligne ou non…)
      etat.json                       avancement du travail en cours
      reglages.json                   sauvegarde automatique, dossier de copie
      annonces/<n° d'annonce>/
        annonce.json                  tout ce que SNOWOLF sait lire (titre, SKU, prix, catégorie, état,
                                      caractéristiques, description, conditions de vente, photos…)
        annonce.xml                   la réponse eBay complète (GetItem), au cas où
        description.html              la description telle qu'affichée sur eBay
        photos/01.jpg, 02.jpg…        chaque photo en grand (1600 px)
      exports/                        les zips « tout en un » créés à la demande

Les annonces qui disparaissent d'eBay ne sont jamais effacées : elles sont marquées « plus en ligne ».
Liste par GetMyeBaySelling (comme la synchronisation), détail par GetItem (comme la copie d'annonces).
Les passages suivants ne relisent que les annonces nouvelles, modifiées, incomplètes ou vieilles d'un mois.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import shutil
import threading
import time
import zipfile
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

from .. import db
from ..services import maintenant
from . import client, compte, synchro
from .client import ErreurEbay

journal = logging.getLogger(__name__)

NOM_DOSSIER = "archive_ebay"
LECTURES_PAR_JOUR = 3000          # GetItem : quota Trading de l'application partagé avec la synchronisation
RELIRE_APRES_JOURS = 30
ESSAIS_PHOTOS = 3          # une photo qu'eBay ne donne jamais (lien mort) ne bloque pas la sauvegarde indéfiniment
MAX_PAGES = synchro.MAX_PAGES
REGLAGES_DEFAUT = {"auto": True, "jour": 6, "heure": 21, "copie_dossier": ""}   # dimanche 21 h
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]

_verrou = threading.Lock()
_verrou_fichiers = threading.RLock()
_travail = {"actif": False, "arret": False}


# --------------------------------------------------------------------------
# Fichiers
# --------------------------------------------------------------------------

def racine(donnees: Path) -> Path:
    r = Path(donnees) / NOM_DOSSIER
    (r / "annonces").mkdir(parents=True, exist_ok=True)
    return r


def _lire_json(chemin: Path, defaut):
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaut


def _ecrire_json(chemin: Path, valeur) -> None:
    with _verrou_fichiers:
        tmp = chemin.with_name(chemin.name + ".tmp")
        tmp.write_text(json.dumps(valeur, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, chemin)


def lire_index(r: Path) -> dict:
    return _lire_json(r / "index.json", {})


def lire_etat(r: Path) -> dict:
    etat = _lire_json(r / "etat.json", {})
    etat.setdefault("etat", "repos")
    etat.setdefault("messages", [])
    etat.setdefault("progres", {"faits": 0, "total": 0, "en_cours": ""})
    if etat["etat"] not in ("repos", "fini", "erreur") and not _travail["actif"]:
        etat["etat"] = "interrompu"          # le logiciel a été fermé pendant le travail
    return etat


def lire_reglages(r: Path) -> dict:
    return {**REGLAGES_DEFAUT, **_lire_json(r / "reglages.json", {})}


def enregistrer_reglages(r: Path, f) -> dict:
    reg = lire_reglages(r)
    reg["auto"] = f.get("auto") in ("1", "on", "true", True)
    try:
        reg["jour"] = min(6, max(0, int(f.get("jour", reg["jour"]))))
        reg["heure"] = min(23, max(0, int(f.get("heure", reg["heure"]))))
    except (TypeError, ValueError):
        pass
    reg["copie_dossier"] = (f.get("copie_dossier") or "").strip().strip('"')
    _ecrire_json(r / "reglages.json", reg)
    return reg


def dossier_annonce(r: Path, item_id: str) -> Path:
    if not str(item_id).isdigit():
        raise ValueError("numéro d'annonce invalide")
    return r / "annonces" / str(item_id)


def lire_annonce(r: Path, item_id: str) -> dict | None:
    try:
        d = dossier_annonce(r, item_id)
    except ValueError:
        return None
    a = _lire_json(d / "annonce.json", None)
    if a is not None:
        a["photos_locales"] = sorted(p.name for p in (d / "photos").glob("*") if p.suffix in (".jpg", ".png", ".webp", ".gif"))
    return a


# --------------------------------------------------------------------------
# Lecture eBay
# --------------------------------------------------------------------------

def _get_item(conn, numero: str) -> tuple[dict, bytes]:
    """(annonce lue par SNOWOLF, réponse eBay brute). Jeton renouvelé une fois s'il a expiré."""
    from . import copie
    from .trading import _appel, _x
    interieur = (f"<ItemID>{_x(numero)}</ItemID><DetailLevel>ReturnAll</DetailLevel>"
                 "<IncludeItemSpecifics>true</IncludeItemSpecifics>")
    r = compte.reglages(conn)
    try:
        racine_xml = _appel(r["ebay_environnement"], compte.jeton_utilisateur(conn), "GetItem", interieur)
    except ErreurEbay as exc:
        if not compte.est_jeton_expire(exc):
            raise
        compte.oublier_jeton_acces(conn)
        racine_xml = _appel(r["ebay_environnement"], compte.jeton_utilisateur(conn), "GetItem", interieur)
    a = copie.lire_item(racine_xml)
    item = racine_xml.find(copie.NS + "Item")
    t = lambda chemin: copie._t(item, chemin)  # noqa: E731
    # Ce que la copie n'a pas besoin de lire, mais qu'une sauvegarde doit garder.
    toutes = []
    details = item.find(copie.NS + "PictureDetails")
    if details is not None:
        for p in details.findall(copie.NS + "PictureURL"):
            if p.text and p.text.strip():
                u = copie._grande_photo(p.text.strip())
                if u not in toutes:
                    toutes.append(u)
    a["photos"] = toutes                                   # toutes, pas seulement les 24 premières
    a["politiques"] = {"livraison": t("SellerProfiles/SellerShippingProfile/ShippingProfileName"),
                       "livraison_id": t("SellerProfiles/SellerShippingProfile/ShippingProfileID"),
                       "retour": t("SellerProfiles/SellerReturnProfile/ReturnProfileName"),
                       "retour_id": t("SellerProfiles/SellerReturnProfile/ReturnProfileID"),
                       "paiement": t("SellerProfiles/SellerPaymentProfile/PaymentProfileName"),
                       "paiement_id": t("SellerProfiles/SellerPaymentProfile/PaymentProfileID")}
    a["lieu"] = {"ville": t("Location"), "code_postal": t("PostalCode"), "pays": t("Country")}
    a["categorie_boutique"] = t("Storefront/StoreCategoryID")
    a["format"] = t("ListingType")
    a["duree"] = t("ListingDuration")
    a["mise_en_ligne_le"] = t("ListingDetails/StartTime")
    a["fin_le"] = t("ListingDetails/EndTime")
    a["vendus"] = synchro._entier(t("SellingStatus/QuantitySold"))
    a["offre_directe"] = t("BestOfferDetails/BestOfferEnabled") == "true"
    a["sous_titre"] = t("SubTitle")
    return a, ET.tostring(racine_xml, encoding="utf-8")


def _signature(resume: dict) -> str:
    return "|".join(str(resume.get(k) or "") for k in ("titre", "prix", "quantite", "sku", "photo"))


def _extension(brut: bytes) -> str | None:
    from .copie import _type_image
    return {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}.get(_type_image(brut) or "")


def _telecharger(url: str) -> bytes:
    from .copie import AGENT
    statut, brut = client.envoyer("GET", url, {"User-Agent": AGENT, "Accept": "image/*"}, delai=45.0)
    if statut >= 400 or not brut:
        raise ErreurEbay(f"photo illisible ({statut})")
    return brut


def _photos(d: Path, urls: list[str], anciennes: list[str]) -> tuple[int, int]:
    """Télécharge les photos manquantes. (photos présentes, échecs). Les photos déjà là ne sont pas refaites,
    sauf si la liste des photos de l'annonce a changé."""
    dossier = d / "photos"
    dossier.mkdir(exist_ok=True)
    if anciennes and anciennes != urls:
        for vieux in dossier.glob("*"):
            vieux.unlink(missing_ok=True)
    presentes, echecs = 0, 0
    for i, url in enumerate(urls, 1):
        if any(dossier.glob(f"{i:02d}.*")):
            presentes += 1
            continue
        if _travail["arret"]:
            break
        try:
            brut = _telecharger(url)
            ext = _extension(brut)
            if not ext:
                raise ErreurEbay("pas une image")
            tmp = dossier / f"{i:02d}.part"
            tmp.write_bytes(brut)
            os.replace(tmp, dossier / f"{i:02d}{ext}")
            presentes += 1
        except Exception as exc:  # noqa: BLE001 - une photo manquante ne bloque pas la sauvegarde
            journal.info("Photo %s non sauvegardée : %s", url, exc)
            echecs += 1
    return presentes, echecs


def _a_relire(entree: dict | None, resume: dict, maintenant_dt: datetime, d: Path) -> int | None:
    """Priorité de relecture (petit = d'abord), ou None si l'annonce est à jour."""
    if not entree or not (d / "annonce.json").exists():
        return 0
    if entree.get("signature") != _signature(resume):
        return 1
    if entree.get("photos_ok", 0) < entree.get("photos", 0) and entree.get("essais_photos", 0) < ESSAIS_PHOTOS:
        return 2
    try:
        lu = datetime.strptime(entree.get("lu_le") or "", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return 3
    if maintenant_dt - lu > timedelta(days=RELIRE_APRES_JOURS):
        return 3
    return None


def _quota(etat: dict) -> int:
    jour = datetime.now().strftime("%Y-%m-%d")
    if etat.get("quota_jour") != jour:
        etat["quota_jour"], etat["quota_lectures"] = jour, 0
    return max(0, LECTURES_PAR_JOUR - etat.get("quota_lectures", 0))


def _liste_actives(conn, etat: dict, r: Path) -> dict[str, dict]:
    reg = compte.reglages(conn)
    jeton = compte.jeton_utilisateur(conn)
    actives, page, pages = {}, 1, 1
    while page <= min(pages, MAX_PAGES):
        if _travail["arret"]:
            raise InterruptedError
        try:
            lot, pages, total = synchro.page_annonces(reg["ebay_environnement"], jeton, page)
        except ErreurEbay as exc:
            if not compte.est_jeton_expire(exc):
                raise
            compte.oublier_jeton_acces(conn)
            jeton = compte.jeton_utilisateur(conn)
            continue
        for a in lot:
            actives[a["item_id"]] = a
        etat["progres"] = {"faits": len(actives), "total": total, "en_cours": f"liste des annonces, page {page} / {pages}"}
        _ecrire_json(r / "etat.json", etat)
        page += 1
    return actives


def _sauvegarder(chemin_db, donnees: Path, complet: bool = False) -> None:
    r = racine(donnees)
    etat = lire_etat(r)
    etat.update({"etat": "liste", "debut": maintenant(), "fin": None, "messages": [],
                 "progres": {"faits": 0, "total": 0, "en_cours": "liste des annonces"}})
    _ecrire_json(r / "etat.json", etat)
    conn = db.connecter(chemin_db)
    index = lire_index(r)
    try:
        actives = _liste_actives(conn, etat, r)
        maintenant_dt = datetime.now()
        horodatage = maintenant_dt.strftime("%Y-%m-%d %H:%M:%S")
        # Ce qui a disparu d'eBay reste dans la sauvegarde, marqué « plus en ligne ».
        retirees = 0
        for n, e in index.items():
            if n not in actives and e.get("en_ligne", True):
                e["en_ligne"], e["retiree_le"] = False, horodatage
                retirees += 1
        for n, a in actives.items():
            e = index.setdefault(n, {})
            e.update({"en_ligne": True, "vu_le": horodatage, "titre": a.get("titre") or e.get("titre"),
                      "sku": a.get("sku") or "", "prix": a.get("prix"), "quantite": a.get("quantite")})
            e.pop("retiree_le", None)
        a_faire = []
        for n, a in actives.items():
            prio = 0 if complet else _a_relire(index[n] if index[n].get("lu_le") else None, a, maintenant_dt,
                                               dossier_annonce(r, n))
            if prio is not None:
                a_faire.append((prio, index[n].get("lu_le") or "", n))
        a_faire.sort()
        restant = _quota(etat)
        lot = [n for _, _, n in a_faire][:restant]
        etat.update({"etat": "lecture", "en_ligne": len(actives), "retirees": retirees,
                     "progres": {"faits": 0, "total": len(lot), "en_cours": ""}})
        _ecrire_json(r / "etat.json", etat)
        _ecrire_json(r / "index.json", index)
        erreurs, photos_ratees = 0, 0
        for i, n in enumerate(lot, 1):
            if _travail["arret"]:
                raise InterruptedError
            etat["progres"]["en_cours"] = (actives[n].get("titre") or n)[:70]
            try:
                annonce, brut = _get_item(conn, n)
            except ErreurEbay as exc:
                texte = str(exc)
                if "518" in texte or "limite d'appels" in texte.lower() or "call limit" in texte.lower():
                    etat["messages"].append("eBay limite le nombre de lectures par jour : la suite se fera demain, "
                                            "tout seul.")
                    break
                erreurs += 1
                index[n]["erreur"] = texte[:300]
                etat["quota_lectures"] = etat.get("quota_lectures", 0) + 1
                continue
            etat["quota_lectures"] = etat.get("quota_lectures", 0) + 1
            d = dossier_annonce(r, n)
            d.mkdir(parents=True, exist_ok=True)
            anciennes = (_lire_json(d / "annonce.json", {}) or {}).get("photos") or []
            annonce["sauvegarde_le"] = horodatage
            (d / "annonce.xml").write_bytes(brut)
            (d / "description.html").write_text(annonce.get("description") or "", encoding="utf-8")
            _ecrire_json(d / "annonce.json", annonce)
            presentes, ratees = _photos(d, annonce["photos"], anciennes)
            photos_ratees += ratees
            index[n].update({"lu_le": horodatage, "signature": _signature(actives[n]), "titre": annonce.get("titre"),
                             "sku": annonce.get("sku") or "", "categorie": annonce.get("categorie_nom") or "",
                             "etat": annonce.get("etat_nom") or "", "photos": len(annonce["photos"]),
                             "photos_ok": presentes,
                             "essais_photos": (index[n].get("essais_photos", 0) + 1) if presentes < len(annonce["photos"]) else 0})
            index[n].pop("erreur", None)
            etat["progres"]["faits"] = i
            if i % 10 == 0 or i == len(lot):
                _ecrire_json(r / "index.json", index)
            _ecrire_json(r / "etat.json", etat)
        _ecrire_json(r / "index.json", index)
        reste = sum(1 for n, a in actives.items()
                    if _a_relire(index[n] if index[n].get("lu_le") else None, a, datetime.now(), dossier_annonce(r, n))
                    is not None)
        etat["reste"] = reste
        if reste == 0:
            etat["derniere_complete"] = maintenant()
        msg = f"{len(actives)} annonce(s) en ligne sur eBay, {etat['progres']['faits']} relue(s) cette fois."
        if reste:
            msg += f" {reste} restent à sauvegarder : la suite se fera au prochain passage."
        if retirees:
            msg += f" {retirees} annonce(s) ne sont plus en ligne : elles restent dans la sauvegarde."
        if erreurs:
            msg += f" {erreurs} annonce(s) illisibles (réessayées au prochain passage)."
        if photos_ratees:
            msg += f" {photos_ratees} photo(s) non téléchargées (réessayées au prochain passage)."
        etat["messages"].insert(0, msg)
        etat["bilan"] = msg
        copie = _copier_ailleurs(r)
        if copie:
            etat["messages"].append(copie)
        etat.update({"etat": "fini", "fin": maintenant()})
    except InterruptedError:
        _ecrire_json(r / "index.json", index)
        etat.update({"etat": "fini", "fin": maintenant()})
        etat["messages"].insert(0, "Arrêté à votre demande. Ce qui est déjà sauvegardé est gardé ; "
                                   "la prochaine sauvegarde reprend où elle s'est arrêtée.")
    except Exception as exc:  # noqa: BLE001
        journal.exception("Sauvegarde des annonces eBay")
        _ecrire_json(r / "index.json", index)
        etat.update({"etat": "erreur", "fin": maintenant()})
        etat["messages"].insert(0, f"Sauvegarde interrompue : {exc}")
    finally:
        _ecrire_json(r / "etat.json", etat)
        conn.close()


# --------------------------------------------------------------------------
# Copie vers un autre dossier (OneDrive, disque externe…)
# --------------------------------------------------------------------------

def _copier_ailleurs(r: Path) -> str | None:
    cible_txt = lire_reglages(r).get("copie_dossier") or ""
    if not cible_txt:
        return None
    cible = Path(cible_txt) / "SNOWOLF - annonces eBay"
    try:
        cible.mkdir(parents=True, exist_ok=True)
        copies = 0
        for src in r.rglob("*"):
            if src.is_dir() or "exports" in src.relative_to(r).parts or src.suffix in (".tmp", ".part"):
                continue
            dst = cible / src.relative_to(r)
            st = src.stat()
            if dst.exists() and dst.stat().st_size == st.st_size and dst.stat().st_mtime >= st.st_mtime:
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copies += 1
        return f"Copie dans « {cible} » à jour ({copies} fichier(s) copiés)."
    except OSError as exc:
        return f"La copie dans « {cible_txt} » n'a pas pu se faire : {exc}"


# --------------------------------------------------------------------------
# Export « tout en un » : inventaire Excel + fichiers d'import eBay + photos
# --------------------------------------------------------------------------

def _plus_frequent(valeurs) -> str:
    c = Counter(v for v in valeurs if v)
    return c.most_common(1)[0][0] if c else ""


def inventaire_csv(r: Path) -> str:
    index = lire_index(r)
    tampon = io.StringIO()
    w = csv.writer(tampon, delimiter=";", lineterminator="\r\n")
    w.writerow(["N° annonce", "Titre", "SKU", "Prix", "Quantité", "Catégorie", "État", "Photos sauvegardées",
                "En ligne", "Plus en ligne depuis", "Sauvegardée le", "Lien"])
    for n, e in sorted(index.items(), key=lambda x: (x[1].get("titre") or "").lower()):
        w.writerow([n, e.get("titre") or "", e.get("sku") or "", (e.get("prix") or "").replace(".", ","),
                    e.get("quantite") or "", e.get("categorie") or "", e.get("etat") or "",
                    f"{e.get('photos_ok', 0)} / {e.get('photos', 0)}", "oui" if e.get("en_ligne", True) else "non",
                    e.get("retiree_le") or "", e.get("lu_le") or "", f"https://www.ebay.fr/itm/{n}"])
    return "\ufeff" + tampon.getvalue()


LISEZ_MOI = """SAUVEGARDE DE VOS ANNONCES EBAY
===============================

{nombre} annonce(s), {photos} photo(s). Faite le {date} avec SNOWOLF.

CONTENU
- inventaire.csv : la liste de toutes les annonces (s'ouvre avec Excel) : titre, SKU, prix, quantité,
  catégorie, état, en ligne ou non, lien.
- annonces/<n° d'annonce>/ : tout sur chaque annonce
    annonce.json      toutes les informations lues par SNOWOLF
    annonce.xml       la réponse complète d'eBay
    description.html  la description (double-clic pour l'ouvrir dans le navigateur)
    photos/           les photos en grand
- republier/ : des fichiers au format d'import eBay France (Seller Hub → Rapports → Importations),
  un par catégorie, pour tout remettre en ligne si besoin. Les conditions de vente indiquées sont celles
  que vos annonces utilisaient : {politiques}.

REMETTRE EN LIGNE
- Le plus sûr : dans SNOWOLF, page « Sauvegarde des annonces eBay », cochez les annonces puis
  « Remettre en ligne » : SNOWOLF renvoie aussi les photos depuis le PC.
- Ou importez les fichiers du dossier republier/ dans Seller Hub. Les photos y sont indiquées par
  leur lien eBay : si eBay les a supprimées, ajoutez-les depuis le dossier photos/ de l'annonce.
"""


def _exporter(donnees: Path) -> None:
    from . import export_fichier
    r = racine(donnees)
    etat = lire_etat(r)
    etat.update({"etat": "export", "debut": maintenant(), "fin": None, "messages": [],
                 "progres": {"faits": 0, "total": 0, "en_cours": "préparation"}})
    _ecrire_json(r / "etat.json", etat)
    try:
        index = lire_index(r)
        annonces = [a for a in (lire_annonce(r, n) for n in index) if a]
        fichiers = [p for n in index for p in dossier_annonce(r, n).rglob("*") if p.is_file()]
        etat["progres"]["total"] = len(fichiers)
        dossier = r / "exports"
        dossier.mkdir(exist_ok=True)
        for vieux in sorted(dossier.glob("*.zip"))[:-2]:          # on garde les 2 derniers
            vieux.unlink(missing_ok=True)
        nom = f"sauvegarde-annonces-ebay-{datetime.now():%Y%m%d-%H%M%S}.zip"
        tmp = dossier / (nom + ".part")
        pol = {k: _plus_frequent((a.get("politiques") or {}).get(k) for a in annonces)
               for k in ("livraison", "retour", "paiement")}
        reglages = {**pol, "ville": _plus_frequent((a.get("lieu") or {}).get("ville") for a in annonces),
                    "code_postal": _plus_frequent((a.get("lieu") or {}).get("code_postal") for a in annonces)}
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            z.writestr("inventaire.csv", inventaire_csv(r).encode("utf-8"))
            par_cat: dict[str, list[dict]] = {}
            for a in annonces:
                if not a.get("variantes"):
                    par_cat.setdefault(a.get("categorie_id") or "0", []).append(a)
            for cat, liste in par_cat.items():
                z.writestr(f"republier/annonces-{cat}-{export_fichier._nom_fichier(liste[0].get('categorie_nom') or '')}.csv",
                           export_fichier.csv_categorie(liste, reglages).encode("utf-8"))
            photos = 0
            for i, p in enumerate(fichiers, 1):
                if _travail["arret"]:
                    raise InterruptedError
                rel = p.relative_to(r).as_posix()
                photo = p.parent.name == "photos"
                photos += photo
                z.write(p, rel, compress_type=zipfile.ZIP_STORED if photo else zipfile.ZIP_DEFLATED)
                if i % 25 == 0 or i == len(fichiers):
                    etat["progres"] = {"faits": i, "total": len(fichiers), "en_cours": f"fichier {i} / {len(fichiers)}"}
                    _ecrire_json(r / "etat.json", etat)
            texte_pol = (", ".join(f"{k} « {v} »" for k, v in pol.items() if v) or "aucune trouvée")
            z.writestr("LISEZ-MOI.txt", LISEZ_MOI.format(nombre=len(index), photos=photos,
                       date=datetime.now().strftime("%d/%m/%Y %H:%M"), politiques=texte_pol)
                       .replace("\n", "\r\n").encode("utf-8"))
        os.replace(tmp, dossier / nom)
        etat.update({"etat": "fini", "fin": maintenant(), "export": nom})
        etat["messages"].insert(0, f"Fichier prêt : {len(index)} annonce(s), {photos} photo(s).")
    except InterruptedError:
        for p in (r / "exports").glob("*.part"):
            p.unlink(missing_ok=True)
        etat.update({"etat": "fini", "fin": maintenant()})
        etat["messages"].insert(0, "Création du fichier arrêtée.")
    except Exception as exc:  # noqa: BLE001
        journal.exception("Export de la sauvegarde eBay")
        etat.update({"etat": "erreur", "fin": maintenant()})
        etat["messages"].insert(0, f"Le fichier n'a pas pu être créé : {exc}")
    finally:
        _ecrire_json(r / "etat.json", etat)


def chemin_export(donnees: Path, nom: str) -> Path | None:
    import re
    if not re.fullmatch(r"sauvegarde-annonces-ebay-[0-9-]+\.zip", nom or ""):
        return None
    p = racine(donnees) / "exports" / nom
    return p if p.is_file() else None


# --------------------------------------------------------------------------
# Remettre en ligne : prépare un lot dans « Copier des annonces » (photos envoyées depuis le PC)
# --------------------------------------------------------------------------

def preparer_remise_en_ligne(conn, donnees: Path, numeros: list[str]) -> int:
    from . import copie
    r = racine(donnees)
    en_ligne = {x[0].strip().lower() for x in conn.execute("SELECT titre FROM ebay_annonces WHERE statut = 'en_ligne'")}
    annonces = []
    for n in numeros:
        a = lire_annonce(r, n)
        if not a:
            continue
        d = dossier_annonce(r, n) / "photos"
        locales = [(d / p).resolve().as_uri() for p in a.get("photos_locales") or []]
        a = {k: v for k, v in a.items() if k != "photos_locales"}
        a["photos"] = (locales or a.get("photos") or [])[:copie.MAX_PHOTOS]
        a["choisie"] = True
        a["doublon"] = bool(a.get("titre") and a["titre"].strip().lower() in en_ligne)
        a["meme_compte"] = False
        a["depuis_sauvegarde"] = True
        if a["doublon"] or copie._prete(a):
            a["choisie"] = False
        annonces.append(a)
    if not annonces:
        return 0
    import uuid
    lot = {"id": uuid.uuid4().hex[:8], "cree_le": maintenant(), "liens": [], "etat": "pret",
           "destination": "principal", "compte_nom": compte.reglages(conn).get("ebay_utilisateur") or "",
           "messages": [f"{len(annonces)} annonce(s) reprises de la sauvegarde. Celles déjà en ligne sont décochées. "
                        "Les photos sont renvoyées depuis le PC."],
           "annonces": annonces, "progres": {"faits": 0, "total": 0, "en_cours": ""}, "politiques": {}}
    copie.ecrire_lot(Path(donnees) / "copies", lot)
    return len(annonces)


# --------------------------------------------------------------------------
# Travail en arrière-plan et résumé
# --------------------------------------------------------------------------

def en_cours() -> bool:
    return _travail["actif"]


def arreter() -> bool:
    if _travail["actif"]:
        _travail["arret"] = True
        return True
    return False


def _lancer(cible, *args) -> bool:
    with _verrou:
        if _travail["actif"]:
            return False
        _travail["actif"], _travail["arret"] = True, False

    def tache():
        try:
            cible(*args)
        finally:
            _travail["actif"] = False
    threading.Thread(target=tache, daemon=True, name="sauvegarde-annonces-ebay").start()
    return True


def lancer(chemin_db, donnees: Path, complet: bool = False) -> bool:
    return _lancer(_sauvegarder, chemin_db, Path(donnees), complet)


def lancer_export(donnees: Path) -> bool:
    return _lancer(_exporter, Path(donnees))


def attendre(secondes: float = 10.0) -> None:
    fin = time.time() + secondes
    while _travail["actif"] and time.time() < fin:
        time.sleep(0.02)


def _taille(r: Path) -> int:
    total = 0
    for p in (r / "annonces").rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            pass
    return total


def resume(donnees: Path, recherche: str = "", filtre: str = "", limite: int = 200) -> dict:
    r = racine(donnees)
    index = lire_index(r)
    etat = lire_etat(r)
    reg = lire_reglages(r)
    mots = [m for m in recherche.lower().split() if m]
    lignes = []
    for n, e in index.items():
        if filtre == "retirees" and e.get("en_ligne", True):
            continue
        if filtre == "incompletes" and e.get("photos_ok", 0) >= e.get("photos", 0) and e.get("lu_le"):
            continue
        texte = f"{n} {e.get('titre') or ''} {e.get('sku') or ''}".lower()
        if all(m in texte for m in mots):
            premiere = next((p.name for p in sorted((dossier_annonce(r, n) / "photos").glob("01.*"))), None)
            lignes.append({"item_id": n, **e, "miniature": premiere})
    lignes.sort(key=lambda x: (x.get("en_ligne", True), (x.get("titre") or "").lower()))
    return {
        "etat": etat, "reglages": reg, "jours": JOURS, "actif": en_cours(),
        "total": len(index),
        "en_ligne": sum(1 for e in index.values() if e.get("en_ligne", True)),
        "retirees": sum(1 for e in index.values() if not e.get("en_ligne", True)),
        "photos": sum(e.get("photos_ok", 0) for e in index.values()),
        "photos_attendues": sum(e.get("photos", 0) for e in index.values()),
        "incompletes": sum(1 for e in index.values() if e.get("en_ligne", True) and (
            not e.get("lu_le") or (e.get("photos_ok", 0) < e.get("photos", 0) and e.get("essais_photos", 0) < ESSAIS_PHOTOS))),
        "photos_perdues": sum(e.get("photos", 0) - e.get("photos_ok", 0) for e in index.values()
                              if e.get("essais_photos", 0) >= ESSAIS_PHOTOS),
        "taille_mo": round(_taille(r) / 1e6) if index else 0,
        "dossier": str(r),
        "lignes": lignes[:limite], "nb_lignes": len(lignes),
        "prochaine": prochaine_auto(reg, etat),
    }


# --------------------------------------------------------------------------
# Sauvegarde automatique (chaque semaine, et reprise tant qu'elle n'est pas complète)
# --------------------------------------------------------------------------

def prochaine_auto(reg: dict, etat: dict) -> str | None:
    if not reg.get("auto"):
        return None
    now = datetime.now()
    cible = now.replace(hour=int(reg["heure"]), minute=0, second=0, microsecond=0)
    cible += timedelta(days=(int(reg["jour"]) - now.weekday()) % 7)
    if cible <= now:
        cible += timedelta(days=7)
    return f"{JOURS[cible.weekday()]} {cible:%d/%m à %H h}"


def _a_faire(reg: dict, etat: dict, maintenant_dt: datetime) -> bool:
    if not reg.get("auto"):
        return False
    try:
        debut = datetime.strptime(etat.get("debut") or "", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        debut = None
    if (etat.get("reste") or etat.get("etat") in ("erreur", "interrompu")) and (debut is None or maintenant_dt - debut > timedelta(hours=3)):
        return True                     # sauvegarde pas encore complète (quota du jour) : on reprend
    rendez_vous = maintenant_dt.replace(hour=int(reg["heure"]), minute=0, second=0, microsecond=0)
    rendez_vous -= timedelta(days=(maintenant_dt.weekday() - int(reg["jour"])) % 7)
    if rendez_vous > maintenant_dt:
        rendez_vous -= timedelta(days=7)
    return debut is None or debut < rendez_vous


def demarrer(chemin_db, donnees: Path) -> threading.Thread:
    def boucle():
        time.sleep(120)
        while True:
            try:
                r = racine(donnees)
                conn = db.connecter(chemin_db)
                try:
                    pret = compte.connecte(compte.reglages(conn))
                finally:
                    conn.close()
                if pret and not en_cours() and _a_faire(lire_reglages(r), lire_etat(r), datetime.now()):
                    lancer(chemin_db, donnees)
            except Exception:  # noqa: BLE001 - la boucle ne doit jamais s'arrêter
                journal.exception("Sauvegarde automatique des annonces eBay")
            time.sleep(600)

    t = threading.Thread(target=boucle, daemon=True, name="sauvegarde-annonces-auto")
    t.start()
    return t
