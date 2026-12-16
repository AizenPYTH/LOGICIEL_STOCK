"""Base Apple : modèles de MacBook, couleurs, processeurs, configurations de carte mère.

Les données livrées viennent de stock/data/apple_macbook.json (pages d'identification
et fiches techniques Apple). Elles sont recopiées dans la base au démarrage :
- une fiche modifiée à la main (modifie = 1) n'est jamais écrasée ;
- une information inconnue reste vide et s'affiche « non renseigné », jamais devinée.
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from datetime import datetime

from .config import dossier_ressources

# Pièces qui n'existent pas sur certains modèles (drapeau du modèle -> codes de pièce)
_SI_ABSENT = {"touch_bar": ["TB"], "touch_id": ["TID"], "wifi_carte": ["AIR"], "ventilateur": ["VEN"]}
# Composants soudés sur la carte mère : pas de pièce séparée
_SI_SOUDE = {"ram_soudee": ["RAM"], "ssd_soude": ["SSD"]}

FAMILLES = ["MacBook Air", "MacBook Pro", "MacBook"]


def _maintenant() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def normaliser(texte: str | None) -> str:
    """minuscules, sans accents ni ponctuation superflue : « Gris Sidéral » -> « gris sideral »."""
    texte = unicodedata.normalize("NFKD", texte or "")
    texte = "".join(c for c in texte if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", texte).strip()


def _liste(valeurs) -> str:
    return ",".join(str(int(v)) for v in valeurs or [])


def options(texte: str | None) -> list[int]:
    """« 8,16,24 » -> [8, 16, 24]."""
    return [int(v) for v in re.findall(r"\d+", texte or "")]


# --------------------------------------------------------------------------
# Chargement de la référence livrée
# --------------------------------------------------------------------------

def lire_reference() -> dict:
    with open(dossier_ressources() / "data" / "apple_macbook.json", encoding="utf-8") as f:
        return json.load(f)


def charger_reference(conn: sqlite3.Connection, forcer: bool = False) -> int:
    """Recopie la référence livrée dans la base. Renvoie le nombre de modèles ajoutés ou mis à jour."""
    donnees = lire_reference()
    version = str(donnees.get("version", 1))
    deja = conn.execute("SELECT valeur FROM parametres WHERE cle = 'apple_reference_version'").fetchone()
    if not forcer and deja and deja[0] == version:
        return 0
    source = donnees.get("source")
    for francais, anglais, alias in donnees.get("couleurs", []):
        conn.execute(
            "INSERT INTO apple_couleurs_noms (couleur, anglais, alias) VALUES (?, ?, ?)"
            " ON CONFLICT(couleur) DO UPDATE SET anglais = excluded.anglais, alias = excluded.alias",
            (francais, anglais, "|".join(alias)))
    nombre = 0
    for m in donnees.get("modeles", []):
        ligne = conn.execute("SELECT id, modifie FROM apple_modeles WHERE reference = ? AND annee IS ? AND periode IS ?",
                             (m["ref"], m.get("annee"), m.get("periode"))).fetchone()
        if ligne and ligne["modifie"]:
            continue
        valeurs = (
            m["famille"], m.get("pouces"), m.get("nom_apple"), m.get("id"), m.get("ecran"),
            _liste(m.get("ram")), 1 if m.get("ram_soudee", True) else 0,
            _liste(m.get("ssd")), 1 if m.get("ssd_soude") else 0,
            1 if m.get("touch_bar") else 0, 1 if m.get("touch_id") else 0,
            1 if m.get("wifi_carte") else 0, 0 if m.get("ventilateur") is False else 1,
            m.get("source") or source, 1, _maintenant(),
        )
        if ligne:
            modele_id = ligne["id"]
            conn.execute(
                "UPDATE apple_modeles SET famille = ?, pouces = ?, nom_apple = ?, identifiant = ?, ecran = ?,"
                " ram_options = ?, ram_soudee = ?, ssd_options = ?, ssd_soude = ?, touch_bar = ?, touch_id = ?,"
                " wifi_carte = ?, ventilateur = ?, source = ?, verifie = ?, maj_le = ? WHERE id = ?",
                valeurs + (modele_id,))
            conn.execute("DELETE FROM apple_couleurs WHERE modele_id = ?", (modele_id,))
        else:
            modele_id = conn.execute(
                "INSERT INTO apple_modeles (famille, pouces, nom_apple, identifiant, ecran, ram_options, ram_soudee,"
                " ssd_options, ssd_soude, touch_bar, touch_id, wifi_carte, ventilateur, source, verifie, maj_le,"
                " reference, annee, periode) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                valeurs + (m["ref"], m.get("annee"), m.get("periode"))).lastrowid
        for couleur in m.get("couleurs", []):
            conn.execute("INSERT OR IGNORE INTO apple_couleurs (modele_id, couleur) VALUES (?, ?)", (modele_id, couleur))
        _ecrire_processeurs(conn, modele_id, [(c[0], c[1], c[2]) for c in m.get("cpu", [])])
        nombre += 1
    conn.execute("INSERT INTO parametres (cle, valeur) VALUES ('apple_reference_version', ?)"
                 " ON CONFLICT(cle) DO UPDATE SET valeur = excluded.valeur", (version,))
    return nombre


def _ecrire_processeurs(conn, modele_id: int, processeurs: list[tuple]) -> None:
    """Met à jour les processeurs d'un modèle sans casser les Mac qui y sont déjà liés."""
    existants = {(r["nom"], r["frequence_ghz"]): r["id"]
                 for r in conn.execute("SELECT * FROM apple_processeurs WHERE modele_id = ?", (modele_id,))}
    gardes = set()
    for ordre, (nom, ghz, coeurs) in enumerate(processeurs):
        nom = (nom or "").strip()
        if not nom:
            continue
        ghz = float(ghz) if ghz not in (None, "") else None
        cle = (nom, ghz)
        if cle in existants:
            conn.execute("UPDATE apple_processeurs SET coeurs = ?, ordre = ? WHERE id = ?", (coeurs, ordre, existants[cle]))
        else:
            existants[cle] = conn.execute(
                "INSERT INTO apple_processeurs (modele_id, nom, frequence_ghz, coeurs, ordre) VALUES (?, ?, ?, ?, ?)",
                (modele_id, nom, ghz, coeurs, ordre)).lastrowid
        gardes.add(existants[cle])
    for cle, pid in existants.items():
        if pid not in gardes and not conn.execute("SELECT 1 FROM macs WHERE processeur_id = ?", (pid,)).fetchone():
            conn.execute("DELETE FROM apple_processeurs WHERE id = ?", (pid,))
    _ecrire_cartes_meres(conn, modele_id)


def _ecrire_cartes_meres(conn, modele_id: int) -> None:
    """Configurations de carte mère : processeur × RAM soudée (numéro 820- à compléter à la main)."""
    modele = conn.execute("SELECT * FROM apple_modeles WHERE id = ?", (modele_id,)).fetchone()
    rams = options(modele["ram_options"]) if modele["ram_soudee"] else []
    for p in conn.execute("SELECT id FROM apple_processeurs WHERE modele_id = ?", (modele_id,)).fetchall():
        for ram in rams or [None]:
            if not conn.execute("SELECT 1 FROM apple_cartes_meres WHERE modele_id = ? AND processeur_id = ? AND ram_go IS ?",
                                (modele_id, p["id"], ram)).fetchone():
                conn.execute("INSERT INTO apple_cartes_meres (modele_id, processeur_id, ram_go) VALUES (?, ?, ?)",
                             (modele_id, p["id"], ram))


# --------------------------------------------------------------------------
# Consultation
# --------------------------------------------------------------------------

def modeles(conn, reference: str | None = None, famille: str | None = None) -> list[sqlite3.Row]:
    sql = "SELECT * FROM apple_modeles WHERE 1 = 1"
    args: list = []
    if reference:
        sql += " AND reference = ?"
        args.append(reference.upper())
    if famille:
        sql += " AND famille = ?"
        args.append(famille)
    return conn.execute(sql + " ORDER BY famille, pouces, reference, annee, periode", args).fetchall()


def modele(conn, modele_id) -> sqlite3.Row | None:
    if not modele_id:
        return None
    return conn.execute("SELECT * FROM apple_modeles WHERE id = ?", (modele_id,)).fetchone()


def references(conn) -> list[dict]:
    """Une ligne par numéro de modèle (A1466…) : famille, taille, années, couleurs possibles."""
    lignes = conn.execute(
        "SELECT reference, MIN(famille) AS famille, MIN(pouces) AS pouces, MIN(annee) AS debut, MAX(annee) AS fin,"
        " COUNT(*) AS nb FROM apple_modeles GROUP BY reference ORDER BY famille, pouces, debut").fetchall()
    return [dict(r, couleurs=couleurs_de(conn, r["reference"])) for r in lignes]


def reference_connue(conn, reference: str) -> bool:
    return bool(conn.execute("SELECT 1 FROM apple_modeles WHERE reference = ?", ((reference or "").upper(),)).fetchone())


def couleurs_de(conn, reference: str, modele_id=None) -> list[str]:
    """Couleurs qui existent pour cette référence (ou ce modèle précis), dans l'ordre Apple."""
    if modele_id:
        lignes = conn.execute("SELECT couleur FROM apple_couleurs WHERE modele_id = ? ORDER BY rowid", (modele_id,))
    else:
        lignes = conn.execute(
            "SELECT c.couleur FROM apple_couleurs c JOIN apple_modeles m ON m.id = c.modele_id"
            " WHERE m.reference = ? GROUP BY c.couleur ORDER BY MIN(c.rowid)", ((reference or "").upper(),))
    return [r[0] for r in lignes]


def toutes_couleurs(conn) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM apple_couleurs_noms ORDER BY rowid").fetchall()


def trouver_couleur(conn, texte: str | None) -> str | None:
    """Reconnaît une couleur écrite librement (« space grey », « gris sidéral », « silver »…)."""
    cible = normaliser(texte)
    if not cible:
        return None
    meilleure, longueur = None, 0
    for r in toutes_couleurs(conn):
        for nom in [r["couleur"], r["anglais"] or ""] + (r["alias"] or "").split("|"):
            n = normaliser(nom)
            if n and (cible == n or re.search(rf"\b{re.escape(n)}\b", cible)) and len(n) > longueur:
                meilleure, longueur = r["couleur"], len(n)
    return meilleure


def couleur_en(conn, couleur: str | None, langue: str = "en") -> str:
    if not couleur:
        return ""
    if langue != "en":
        return couleur
    ligne = conn.execute("SELECT anglais FROM apple_couleurs_noms WHERE couleur = ?", (couleur,)).fetchone()
    return (ligne["anglais"] if ligne and ligne["anglais"] else couleur)


def processeurs(conn, modele_id) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM apple_processeurs WHERE modele_id = ? ORDER BY ordre, id", (modele_id,)).fetchall()


def processeur(conn, processeur_id) -> sqlite3.Row | None:
    if not processeur_id:
        return None
    return conn.execute("SELECT * FROM apple_processeurs WHERE id = ?", (processeur_id,)).fetchone()


def cartes_meres(conn, modele_id) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT cm.*, p.nom AS processeur, p.frequence_ghz FROM apple_cartes_meres cm"
        " LEFT JOIN apple_processeurs p ON p.id = cm.processeur_id WHERE cm.modele_id = ?"
        " ORDER BY p.ordre, cm.ram_go", (modele_id,)).fetchall()


def nom_processeur(p) -> str:
    """« Intel Core i5 double cœur 2,9 GHz » ; fréquence omise quand Apple ne la publie pas."""
    if not p:
        return ""
    ghz = p["frequence_ghz"]
    return p["nom"] + (f" {ghz:g} GHz".replace(".", ",") if ghz else "")


def processeur_court(p) -> str:
    """Pour les titres : « i5 2.9GHz », « M1 », « M2 Pro »."""
    if not p:
        return ""
    nom = p["nom"]
    puce = re.search(r"\b(i[3579]|m[357]|Core M|M[1-9](?: Pro| Max| Ultra)?)\b", nom)
    court = puce.group(1) if puce else nom
    return court + (f" {p['frequence_ghz']:g}GHz" if p["frequence_ghz"] else "")


def libelle_modele(m) -> str:
    """« MacBook Pro 13" A1708 (2017) »."""
    if not m:
        return ""
    pouces = f' {m["pouces"]:g}"' if m["pouces"] else ""
    return f'{m["famille"]}{pouces} {m["reference"]} ({m["periode"] or m["annee"] or "année ?"})'


def modeles_par_reference(conn) -> dict[str, list[dict]]:
    """Pour les listes déroulantes : {A1466: [{id, libellé, couleurs, processeurs…}]}."""
    resultat: dict[str, list[dict]] = {}
    for m in modeles(conn):
        resultat.setdefault(m["reference"], []).append({
            "id": m["id"], "libelle": libelle_modele(m), "annee": m["annee"], "periode": m["periode"],
            "couleurs": couleurs_de(conn, m["reference"], m["id"]),
            "processeurs": [{"id": p["id"], "nom": nom_processeur(p)} for p in processeurs(conn, m["id"])],
            "ram": options(m["ram_options"]), "ssd": options(m["ssd_options"]),
            "ram_soudee": m["ram_soudee"], "ssd_soude": m["ssd_soude"],
        })
    return resultat


def pieces_applicables(conn, m) -> list[sqlite3.Row]:
    """Nomenclature du modèle : toutes les pièces, sauf celles que ce modèle n'a pas."""
    exclues: set[str] = set()
    if m is not None:
        for drapeau, codes in _SI_ABSENT.items():
            if not m[drapeau]:
                exclues.update(codes)
        for drapeau, codes in _SI_SOUDE.items():
            if m[drapeau]:
                exclues.update(codes)
    return [c for c in conn.execute("SELECT * FROM categories WHERE actif = 1 ORDER BY ordre, nom")
            if c["code"] not in exclues]


def identifier(conn, reference: str | None, annee=None, couleur=None) -> list[sqlite3.Row]:
    """Modèles possibles pour une référence (et une année si connue)."""
    lignes = modeles(conn, reference=reference)
    if annee:
        precis = [m for m in lignes if m["annee"] == int(annee)]
        if precis:
            lignes = precis
    if couleur:
        avec = [m for m in lignes if couleur in couleurs_de(conn, m["reference"], m["id"])]
        if avec:
            lignes = avec
    return lignes


# --------------------------------------------------------------------------
# Modification par l'utilisateur (sans toucher au code)
# --------------------------------------------------------------------------

class ErreurApple(Exception):
    pass


def enregistrer_modele(conn, donnees: dict, modele_id=None) -> int:
    """Crée ou modifie une fiche modèle. Une fiche modifiée n'est plus écrasée par la référence livrée."""
    reference = (donnees.get("reference") or "").strip().upper()
    if not re.fullmatch(r"A\d{4}", reference):
        raise ErreurApple("La référence doit être de la forme A1466 (numéro gravé sous le Mac).")
    famille = (donnees.get("famille") or "").strip()
    if famille not in FAMILLES:
        raise ErreurApple("Choisissez la famille (MacBook Air, MacBook Pro ou MacBook).")

    def nombre(cle, conv=float):
        v = str(donnees.get(cle) or "").strip().replace(",", ".")
        if not v:
            return None
        try:
            return conv(v)
        except ValueError:
            raise ErreurApple(f"Valeur incorrecte : {v}") from None

    annee = nombre("annee", int)
    valeurs = (
        reference, famille, nombre("pouces"), annee, (donnees.get("periode") or "").strip() or (str(annee) if annee else None),
        (donnees.get("nom_apple") or "").strip() or None, (donnees.get("identifiant") or "").strip() or None,
        (donnees.get("ecran") or "").strip() or None,
        _liste(options(donnees.get("ram_options"))), 1 if donnees.get("ram_soudee") else 0,
        _liste(options(donnees.get("ssd_options"))), 1 if donnees.get("ssd_soude") else 0,
        1 if donnees.get("touch_bar") else 0, 1 if donnees.get("touch_id") else 0,
        1 if donnees.get("wifi_carte") else 0, 1 if donnees.get("ventilateur") else 0,
        (donnees.get("source") or "").strip() or None, 1 if donnees.get("verifie") else 0,
        (donnees.get("notes") or "").strip() or None, _maintenant(),
    )
    try:
        if modele_id:
            conn.execute(
                "UPDATE apple_modeles SET reference = ?, famille = ?, pouces = ?, annee = ?, periode = ?, nom_apple = ?,"
                " identifiant = ?, ecran = ?, ram_options = ?, ram_soudee = ?, ssd_options = ?, ssd_soude = ?,"
                " touch_bar = ?, touch_id = ?, wifi_carte = ?, ventilateur = ?, source = ?, verifie = ?, notes = ?,"
                " maj_le = ?, modifie = 1 WHERE id = ?", valeurs + (int(modele_id),))
        else:
            modele_id = conn.execute(
                "INSERT INTO apple_modeles (reference, famille, pouces, annee, periode, nom_apple, identifiant, ecran,"
                " ram_options, ram_soudee, ssd_options, ssd_soude, touch_bar, touch_id, wifi_carte, ventilateur,"
                " source, verifie, notes, maj_le, origine, modifie)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'utilisateur', 1)", valeurs).lastrowid
    except sqlite3.IntegrityError:
        raise ErreurApple("Ce modèle (même référence, année et période) existe déjà.") from None
    modele_id = int(modele_id)
    couleurs = [c for c in donnees.get("couleurs", []) if c]
    conn.execute("DELETE FROM apple_couleurs WHERE modele_id = ?", (modele_id,))
    for c in couleurs:
        conn.execute("INSERT OR IGNORE INTO apple_couleurs (modele_id, couleur) VALUES (?, ?)", (modele_id, c))
    procs = []
    for ligne in (donnees.get("processeurs") or "").splitlines():
        morceaux = [x.strip() for x in ligne.split("|")]
        if not morceaux[0]:
            continue
        ghz = morceaux[1].replace(",", ".").lower().replace("ghz", "").strip() if len(morceaux) > 1 else ""
        coeurs = morceaux[2] if len(morceaux) > 2 else ""
        try:
            procs.append((morceaux[0], float(ghz) if ghz else None, int(coeurs) if coeurs else None))
        except ValueError:
            raise ErreurApple(f"Processeur mal écrit : « {ligne} » (forme : nom | GHz | cœurs)") from None
    _ecrire_processeurs(conn, modele_id, procs)
    return modele_id


def enregistrer_numero_carte(conn, carte_id: int, numero: str | None, note: str | None = None) -> None:
    numero = (numero or "").strip().upper() or None
    if numero and not re.fullmatch(r"820-\d{4,5}(-[A-Z0-9]+)?", numero):
        raise ErreurApple("Numéro de carte mère attendu de la forme 820-00875 (gravé sur la carte).")
    conn.execute("UPDATE apple_cartes_meres SET numero = ?, note = ? WHERE id = ?", (numero, (note or "").strip() or None, carte_id))
    conn.execute("UPDATE apple_modeles SET modifie = 1 WHERE id = (SELECT modele_id FROM apple_cartes_meres WHERE id = ?)",
                 (carte_id,))


def ajouter_couleur(conn, francais: str, anglais: str, alias: str = "") -> None:
    francais = (francais or "").strip()
    if not francais:
        raise ErreurApple("Indiquez le nom de la couleur.")
    conn.execute("INSERT INTO apple_couleurs_noms (couleur, anglais, alias) VALUES (?, ?, ?)"
                 " ON CONFLICT(couleur) DO UPDATE SET anglais = excluded.anglais, alias = excluded.alias",
                 (francais, (anglais or "").strip() or None, "|".join(a.strip() for a in alias.split(",") if a.strip())))
