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
    texte = unicodedata.normalize("NFKD", (texte or "").replace("œ", "oe").replace("Œ", "oe").replace("æ", "ae"))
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
        avant = valeurs_champs(conn, modele(conn, ligne["id"])) if ligne else {}
        valeurs = (
            m["famille"], m.get("pouces"), m.get("nom_apple"), m.get("id"), m.get("ecran"),
            _liste(m.get("ram")), 1 if m.get("ram_soudee", True) else 0,
            _liste(m.get("ssd")), 1 if m.get("ssd_soude") else 0,
            1 if m.get("touch_bar") else 0, 1 if m.get("touch_id") else 0,
            1 if m.get("wifi_carte") else 0, 0 if m.get("ventilateur") is False else 1,
            m.get("source") or source, 0, _maintenant(),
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
        if avant:  # une information confirmée qui change dans la référence redevient « possible »
            changes, vides = _champs_changes(avant, valeurs_champs(conn, modele(conn, modele_id)))
            for champ in changes + vides:
                conn.execute("DELETE FROM apple_infos WHERE modele_id = ? AND champ = ?", (modele_id, champ))
            _maj_verifie(conn, modele_id)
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


def noms_references(conn) -> dict[str, str]:
    """{A1708: 'MacBook Pro 13" A1708'} : le modèle sans l'année, pour ranger toutes les années ensemble."""
    noms = {}
    for r in conn.execute("SELECT reference, MIN(famille) AS famille, MIN(pouces) AS pouces FROM apple_modeles"
                          " GROUP BY reference"):
        pouces = f' {r["pouces"]:g}"' if r["pouces"] else ""
        noms[r["reference"]] = f'{r["famille"]}{pouces} {r["reference"]}'
    return noms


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


# Catégories qui ne sont pas des pièces de MacBook (palettes de téléphones) : jamais dans un démontage.
HORS_MAC = ("TEL",)


def pieces_applicables(conn, m) -> list[sqlite3.Row]:
    """Nomenclature du modèle : toutes les pièces, sauf celles que ce modèle n'a pas (ni les téléphones)."""
    exclues: set[str] = set(HORS_MAC)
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


def enregistrer_modele(conn, donnees: dict, modele_id=None, operateur=None) -> int:
    """Crée ou modifie une fiche modèle. Une fiche modifiée n'est plus écrasée par la référence livrée.

    Les informations nouvelles ou modifiées prennent la provenance indiquée dans le formulaire
    (info_statut, info_source_type, info_source, info_confiance) : « possible, saisie sans source » par défaut.
    """
    statut = donnees.get("info_statut") or "possible"
    source_type = donnees.get("info_source_type") or "saisie"
    info_source, info_confiance, info_date = _controler_source(statut, source_type, donnees.get("info_source"),
                                                               donnees.get("info_confiance") or None, None)
    ancien = modele(conn, modele_id) if modele_id else None
    avant = valeurs_champs(conn, ancien) if ancien else {}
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
        # source générale de la fiche : celle de la création (la provenance fine est dans apple_infos)
        ancien["source"] if ancien else (info_source or (donnees.get("source") or "").strip() or None), 0,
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
    changes, vides = _champs_changes(avant, valeurs_champs(conn, modele(conn, modele_id)))
    for champ in vides:
        conn.execute("DELETE FROM apple_infos WHERE modele_id = ? AND champ = ?", (modele_id, champ))
    for champ in changes:
        _ecrire_info(conn, modele_id, champ, statut, source_type, info_source, info_confiance, info_date, operateur)
    _maj_verifie(conn, modele_id)
    if changes or vides:
        from .services import journaliser
        journaliser(conn, operateur, reference, "Base Apple",
                    ("Fiche créée" if not avant else "Fiche modifiée") + " : "
                    + ", ".join(CHAMPS[c] for c in changes + vides) + f" ({STATUTS[statut].lower()},"
                    f" {TYPES_SOURCE[source_type][0]}{' — ' + info_source if info_source else ''})")
    return modele_id


def enregistrer_numero_carte(conn, carte_id: int, numero: str | None, note: str | None = None,
                             lu_sur_carte: bool = False, source: str | None = None) -> None:
    """Numéro 820- d'une configuration : « vérifié » s'il est lu sur une carte, sinon « possible » avec sa source."""
    numero = (numero or "").strip().upper() or None
    if numero and not re.fullmatch(r"820-\d{4,5}(-[A-Z0-9]+)?", numero):
        raise ErreurApple("Numéro de carte mère attendu de la forme 820-00875 (gravé sur la carte).")
    source = (source or "").strip() or None
    if numero:
        statut = "verifie" if lu_sur_carte else "possible"
        source = source or ("Lu sur la carte" if lu_sur_carte else "Source non précisée")
    else:
        statut, source = None, None
    conn.execute("UPDATE apple_cartes_meres SET numero = ?, note = ?, numero_statut = ?, numero_source = ?, numero_le = ?"
                 " WHERE id = ?", (numero, (note or "").strip() or None, statut, source,
                                   _maintenant() if numero else None, carte_id))
    conn.execute("UPDATE apple_modeles SET modifie = 1 WHERE id = (SELECT modele_id FROM apple_cartes_meres WHERE id = ?)",
                 (carte_id,))


def ajouter_couleur(conn, francais: str, anglais: str, alias: str = "") -> None:
    francais = (francais or "").strip()
    if not francais:
        raise ErreurApple("Indiquez le nom de la couleur.")
    conn.execute("INSERT INTO apple_couleurs_noms (couleur, anglais, alias) VALUES (?, ?, ?)"
                 " ON CONFLICT(couleur) DO UPDATE SET anglais = excluded.anglais, alias = excluded.alias",
                 (francais, (anglais or "").strip() or None, "|".join(a.strip() for a in alias.split(",") if a.strip())))


# --------------------------------------------------------------------------
# Provenance : chaque information est vérifiée, possible ou inconnue, avec sa source
# --------------------------------------------------------------------------

CHAMPS = {
    "annee": "Année et période", "identite": "Nom Apple et identifiant", "ecran": "Écran",
    "couleurs": "Couleurs", "processeurs": "Processeurs", "ram": "Mémoire", "ssd": "Stockage",
    "equipement": "Équipement (Touch Bar, Touch ID, Wi-Fi, ventilateur)",
}
STATUTS = {"verifie": "Vérifié", "possible": "Possible", "inconnu": "Inconnu"}
# type de source -> (libellé, confiance par défaut, peut prouver « vérifié »)
TYPES_SOURCE = {
    "apple": ("Apple : site, fiche technique, document officiel", "haute", True),
    "mac": ("Constaté sur un Mac en main", "haute", True),
    "fournisseur": ("Fournisseur : facture, liste de palette", "moyenne", False),
    "tiers": ("Site tiers, forum, revendeur", "faible", False),
    "saisie": ("Saisie sans source", "faible", False),
    "livree": ("Référence livrée avec le logiciel", "moyenne", False),
    "v10": ("Déclaré vérifié en version 1.0", "haute", True),
}
TYPES_CHOISIS = ("apple", "mac", "fournisseur", "tiers", "saisie")  # ceux qu'on choisit dans un formulaire
CONFIANCES = {"haute": "Haute", "moyenne": "Moyenne", "faible": "Faible"}


def _memoire(texte_options, soude, mot) -> str:
    valeurs = options(texte_options)
    if not valeurs:
        return ""
    return " / ".join(str(v) for v in valeurs) + " Go · " + (mot + " soudé" + ("e" if mot == "mémoire" else "")
                                                            if soude else mot + (" amovible"))


def valeurs_champs(conn, m) -> dict[str, str]:
    """Valeur lisible de chaque information du modèle ; vide = inconnue."""
    equipement = [nom for drapeau, nom in (("touch_bar", "Touch Bar"), ("touch_id", "Touch ID"),
                                           ("wifi_carte", "carte Wi-Fi séparée")) if m[drapeau]]
    equipement.append("ventilateur" if m["ventilateur"] else "sans ventilateur")
    return {
        "annee": str(m["periode"] or m["annee"] or ""),
        "identite": " · ".join(x for x in (m["nom_apple"], m["identifiant"]) if x),
        "ecran": m["ecran"] or "",
        "couleurs": ", ".join(couleurs_de(conn, m["reference"], m["id"])),
        "processeurs": ", ".join(nom_processeur(p) for p in processeurs(conn, m["id"])),
        "ram": _memoire(m["ram_options"], m["ram_soudee"], "mémoire"),
        "ssd": _memoire(m["ssd_options"], m["ssd_soude"], "SSD"),
        "equipement": ", ".join(equipement),
    }


def _defaut(m) -> dict:
    """Provenance d'une information renseignée que personne n'a encore confirmée."""
    if m["origine"] == "reference":
        return {"statut": "possible", "source_type": "livree", "confiance": "moyenne", "date": m["maj_le"], "par": None,
                "source": m["source"] or "Référence livrée avec le logiciel"}
    return {"statut": "possible", "source_type": "saisie", "confiance": "faible", "date": m["maj_le"], "par": None,
            "source": m["source"]}


def provenance(conn, m, valeurs: dict | None = None) -> list[dict]:
    """Une ligne par information : valeur, statut (vérifié / possible / inconnu), source, confiance, date."""
    valeurs = valeurs if valeurs is not None else valeurs_champs(conn, m)
    lignes = {r["champ"]: r for r in conn.execute("SELECT * FROM apple_infos WHERE modele_id = ?", (m["id"],))}
    resultat = []
    for champ, nom in CHAMPS.items():
        valeur, r = valeurs.get(champ, ""), lignes.get(champ)
        if not valeur:
            info = {"statut": "inconnu", "source_type": None, "source": None, "confiance": None, "date": None, "par": None}
        elif r:
            info = {"statut": r["statut"], "source_type": r["source_type"], "source": r["source"],
                    "confiance": r["confiance"], "date": r["date_info"], "par": r["par"]}
        else:
            info = _defaut(m)
        resultat.append({"champ": champ, "nom": nom, "valeur": valeur, **info})
    return resultat


def bilan(lignes: list[dict]) -> dict:
    compte = {s: 0 for s in STATUTS}
    for x in lignes:
        compte[x["statut"]] += 1
    return compte


def _maj_verifie(conn, modele_id) -> None:
    """Ancien drapeau « vérifié » de la fiche : vrai seulement si chaque information renseignée l'est."""
    m = modele(conn, modele_id)
    lignes = [x for x in provenance(conn, m) if x["statut"] != "inconnu"]
    conn.execute("UPDATE apple_modeles SET verifie = ? WHERE id = ?",
                 (1 if lignes and all(x["statut"] == "verifie" for x in lignes) else 0, modele_id))


def _controler_source(statut: str, source_type: str, source: str | None, confiance: str | None,
                      date: str | None) -> tuple[str, str, str]:
    if statut not in ("verifie", "possible"):
        raise ErreurApple("Statut attendu : vérifié ou possible.")
    if source_type not in TYPES_CHOISIS:
        raise ErreurApple("Choisissez d'où vient l'information.")
    source = (source or "").strip()
    if statut == "verifie":
        if not TYPES_SOURCE[source_type][2]:
            raise ErreurApple("« Vérifié » demande une source Apple ou un Mac en main ; une information de fournisseur,"
                              " de forum ou sans source reste « possible ».")
        if not source:
            raise ErreurApple("Précisez la source : adresse de la page Apple, document, ou code du Mac (MAC-012).")
        confiance = "haute"
    confiance = confiance or TYPES_SOURCE[source_type][1]
    if confiance not in CONFIANCES:
        raise ErreurApple("Confiance attendue : haute, moyenne ou faible.")
    date = (date or "").strip() or datetime.now().strftime("%Y-%m-%d")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise ErreurApple("Date attendue au format AAAA-MM-JJ.")
    return source, confiance, date


def _ecrire_info(conn, modele_id, champ, statut, source_type, source, confiance, date, operateur) -> None:
    conn.execute(
        "INSERT INTO apple_infos (modele_id, champ, statut, source_type, source, confiance, date_info, par, maj_le)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(modele_id, champ) DO UPDATE SET statut = excluded.statut,"
        " source_type = excluded.source_type, source = excluded.source, confiance = excluded.confiance,"
        " date_info = excluded.date_info, par = excluded.par, maj_le = excluded.maj_le",
        (modele_id, champ, statut, source_type, source or None, confiance, date, operateur or None, _maintenant()))


def qualifier(conn, operateur, modele_id, champs, statut: str, source_type: str, source: str | None = None,
              confiance: str | None = None, date: str | None = None) -> int:
    """Confirme (vérifié) ou requalifie (possible) des informations d'un modèle, avec leur source.

    Une information vide reste « inconnue » : on ne confirme pas ce qui n'est pas renseigné.
    """
    m = modele(conn, modele_id)
    if not m:
        raise ErreurApple("Modèle introuvable.")
    champs = [c for c in champs or [] if c]
    if not champs:
        raise ErreurApple("Cochez au moins une information.")
    inconnus = [c for c in champs if c not in CHAMPS]
    if inconnus:
        raise ErreurApple(f"Information inconnue : {', '.join(inconnus)}.")
    source, confiance, date = _controler_source(statut, source_type, source, confiance, date)
    valeurs = valeurs_champs(conn, m)
    faits = [c for c in champs if valeurs[c]]
    if not faits:
        raise ErreurApple("Ces informations ne sont pas renseignées : complétez d'abord la fiche.")
    for champ in faits:
        _ecrire_info(conn, m["id"], champ, statut, source_type, source, confiance, date, operateur)
    _maj_verifie(conn, m["id"])
    from .services import journaliser
    journaliser(conn, operateur, m["reference"], "Base Apple",
                f"{', '.join(CHAMPS[c] for c in faits)} : {STATUTS[statut].lower()}"
                f" ({TYPES_SOURCE[source_type][0]}{' — ' + source if source else ''})")
    return len(faits)


def _champs_changes(avant: dict, apres: dict) -> tuple[list[str], list[str]]:
    """(informations nouvelles ou modifiées, informations devenues vides)."""
    changes = [c for c in CHAMPS if apres.get(c) and apres.get(c) != avant.get(c)]
    vides = [c for c in CHAMPS if not apres.get(c) and avant.get(c)]
    return changes, vides


# --------------------------------------------------------------------------
# Recherche rapide
# --------------------------------------------------------------------------

def index_recherche(conn) -> dict[int, str]:
    """Texte cherchable de chaque modèle : référence, nom, années, identifiant, couleurs (fr/en),
    processeurs, écran, numéros de carte mère."""
    morceaux: dict[int, list[str]] = {}
    anglais = {r["couleur"]: f"{r['anglais'] or ''} {(r['alias'] or '').replace('|', ' ')}" for r in toutes_couleurs(conn)}
    for m in conn.execute("SELECT * FROM apple_modeles"):
        morceaux[m["id"]] = [m["reference"], m["famille"], f'{m["pouces"]:g} pouces' if m["pouces"] else "",
                             str(m["annee"] or ""), m["periode"] or "", m["nom_apple"] or "", m["identifiant"] or "",
                             m["ecran"] or "", " ".join(f"{v} go" for v in options(m["ram_options"]) + options(m["ssd_options"])),
                             "touch bar" if m["touch_bar"] else "", "touch id" if m["touch_id"] else "",
                             "" if m["ventilateur"] else "sans ventilateur"]
    for r in conn.execute("SELECT modele_id, couleur FROM apple_couleurs"):
        morceaux.get(r["modele_id"], []).extend([r["couleur"], anglais.get(r["couleur"], "")])
    for p in conn.execute("SELECT * FROM apple_processeurs"):
        ghz = f"{p['frequence_ghz']:g}" if p["frequence_ghz"] else ""
        morceaux.get(p["modele_id"], []).extend([p["nom"], processeur_court(p), ghz, ghz.replace(".", ",")])
    for c in conn.execute("SELECT modele_id, numero FROM apple_cartes_meres WHERE numero IS NOT NULL"):
        morceaux.get(c["modele_id"], []).append(c["numero"])
    # Texte normalisé (recherche du serveur) suivi des écritures brutes (filtre instantané de la page).
    return {mid: _cle_recherche(" ".join(x for x in liste if x)) + " " + " ".join(x.lower() for x in liste if x)
            for mid, liste in morceaux.items()}


def _cle_recherche(texte: str) -> str:
    # « 2.3 », « 2,3 » et « MacBookPro14,1 » gardent leur séparateur décimal sous une forme cherchable.
    return normaliser(re.sub(r"(\d)[.,](\d)", r"\1d\2", texte or ""))


def rechercher(conn, q: str, index: dict | None = None) -> list[sqlite3.Row]:
    """Modèles dont le texte contient tous les mots cherchés (« pro 13 2017 », « 820-00875 », « i5 2.3 »…)."""
    mots = _cle_recherche(q).split()
    if not mots:
        return modeles(conn)
    index = index if index is not None else index_recherche(conn)
    ids = {mid for mid, texte in index.items() if all(_contient(texte, mot) for mot in mots)}
    return [m for m in modeles(conn) if m["id"] in ids]


def _contient(texte: str, mot: str) -> bool:
    # « a1466 » cherche la référence exacte ou un début ; un chiffre seul cherche un mot qui commence par lui.
    return re.search(rf"(?:^|\s){re.escape(mot)}", texte) is not None


# --------------------------------------------------------------------------
# Enrichissement à partir du stock réel
# --------------------------------------------------------------------------

def ecarts(conn, modele_id=None) -> list[dict]:
    """Mémoire ou stockage relevés sur vos Mac qui ne figurent pas dans les options connues du modèle.

    Soit le Mac a été mal saisi, soit la fiche est incomplète : à examiner, jamais corrigé tout seul.
    """
    sql = ("SELECT mc.code, mc.modele_id, mc.ram_go, mc.ssd_go, m.reference, m.periode, m.annee, m.ram_options,"
           " m.ssd_options FROM macs mc JOIN apple_modeles m ON m.id = mc.modele_id"
           " WHERE (mc.ram_go IS NOT NULL OR mc.ssd_go IS NOT NULL)")
    args: list = []
    if modele_id:
        sql += " AND mc.modele_id = ?"
        args.append(modele_id)
    vus: dict = {}
    for r in conn.execute(sql + " ORDER BY mc.id", args):
        for champ, valeur, texte in (("ram", r["ram_go"], r["ram_options"]), ("ssd", r["ssd_go"], r["ssd_options"])):
            connues = options(texte)
            if valeur and valeur not in connues:
                cle = (r["modele_id"], champ, valeur)
                x = vus.setdefault(cle, {"modele_id": r["modele_id"], "reference": r["reference"],
                                         "periode": r["periode"] or r["annee"], "champ": champ, "nom": CHAMPS[champ],
                                         "valeur": valeur, "connues": connues, "macs": []})
                x["macs"].append(r["code"])
    return list(vus.values())


def references_absentes(conn) -> list[dict]:
    """Références notées sur vos Mac mais absentes de la base Apple."""
    return [dict(r) for r in conn.execute(
        "SELECT reference, COUNT(*) AS nb, GROUP_CONCAT(code, ', ') AS macs FROM macs"
        " WHERE reference IS NOT NULL AND reference != '' AND reference NOT IN (SELECT reference FROM apple_modeles)"
        " GROUP BY reference ORDER BY nb DESC")]


def ajouter_constat(conn, operateur, modele_id, champ: str, valeur, mac_code: str) -> None:
    """Ajoute aux options du modèle une mémoire ou un stockage constaté sur un Mac précis."""
    m = modele(conn, modele_id)
    if not m or champ not in ("ram", "ssd"):
        raise ErreurApple("Constat impossible.")
    try:
        valeur = int(valeur)
    except (TypeError, ValueError):
        raise ErreurApple("Valeur incorrecte.") from None
    colonne = "ram_go" if champ == "ram" else "ssd_go"
    mac = conn.execute(f"SELECT code FROM macs WHERE code = ? AND modele_id = ? AND {colonne} = ?",
                       ((mac_code or "").upper(), m["id"], valeur)).fetchone()
    if not mac:
        raise ErreurApple(f"Aucun Mac {mac_code} de ce modèle avec {valeur} Go : rien n'est ajouté.")
    avant = options(m[f"{champ}_options"])
    if valeur in avant:
        return
    conn.execute(f"UPDATE apple_modeles SET {champ}_options = ?, modifie = 1, maj_le = ? WHERE id = ?",
                 (_liste(sorted(avant + [valeur])), _maintenant(), m["id"]))
    if champ == "ram":
        _ecrire_cartes_meres(conn, m["id"])
    ancienne = next(x for x in provenance(conn, m) if x["champ"] == champ)
    source = f"{valeur} Go constaté sur {mac['code']}"
    if ancienne["statut"] != "inconnu" and ancienne["source"]:
        source = f"{ancienne['source']} ; {source}"
    # La valeur est sûre, la liste peut rester incomplète : l'information est « possible ».
    _ecrire_info(conn, m["id"], champ, "possible", "mac", source[:500], "moyenne", datetime.now().strftime("%Y-%m-%d"),
                 operateur)
    _maj_verifie(conn, m["id"])
    from .services import journaliser
    journaliser(conn, operateur, m["reference"], "Base Apple", f"{CHAMPS[champ]} : {valeur} Go ajouté (constaté sur {mac['code']})")


# --------------------------------------------------------------------------
# Numéros de pièce Apple 661-… (ensembles écran) -> référence du MacBook
# --------------------------------------------------------------------------
# Un 661 saisi ou scanné est reconnu et converti en A1706… ; il n'est jamais imprimé ni mis dans une annonce.

RE_661 = re.compile(r"(?<![0-9A-Za-z])661\s?-?\s?(\d{4,5})(?![0-9])")
_TABLE_661: dict | None = None


def table_661() -> dict[str, dict]:
    global _TABLE_661
    if _TABLE_661 is None:
        with open(dossier_ressources() / "data" / "references_661.json", encoding="utf-8") as f:
            _TABLE_661 = {e["numero"]: e for e in json.load(f)["numeros"]}
    return _TABLE_661


def numeros_661(texte: str) -> list[str]:
    """Les numéros 661 écrits dans un texte, normalisés (« 661 05095 », « 66105095 » -> « 661-05095 »)."""
    return [f"661-{m.group(1)}" for m in RE_661.finditer(texte or "")]


def piece_661(texte: str) -> dict | None:
    """Premier 661 du texte : {numero, references, piece, couleur, sources, note, connu}."""
    numeros = numeros_661(texte)
    if not numeros:
        return None
    entree = table_661().get(numeros[0])
    if not entree:
        return {"numero": numeros[0], "references": [], "piece": None, "couleur": None, "sources": [], "note": None,
                "connu": False}
    return entree | {"connu": True}


def reference_depuis_661(texte: str) -> str | None:
    """La référence A… quand le 661 n'en désigne qu'une ; sinon None (inconnu ou plusieurs possibles)."""
    p = piece_661(texte)
    return p["references"][0] if p and len(p["references"]) == 1 else None


def decrire_661(p: dict) -> str:
    """« 661-05095 : écran complet de MacBook A1706 ou A1708 » (pour les messages)."""
    if not p["connu"]:
        return f"{p['numero']} : numéro de pièce Apple inconnu de la liste (à compléter)."
    refs = " ou ".join(p["references"])
    couleur = f", {p['couleur'].lower()}" if p["couleur"] else ""
    note = f" ({p['note']})" if p["note"] else ""
    return f"{p['numero']} : écran complet de MacBook {refs}{couleur}{note}."


def annees_reference(conn, reference: str | None) -> list[int]:
    """Années de sortie d'une référence (A1932 -> [2018, 2019]) d'après la base Apple."""
    if not reference or not re.fullmatch(r"A\d{4}", reference or ""):
        return []
    return sorted({m["annee"] for m in modeles(conn, reference=reference) if m["annee"]})


def references_meme_ecran(reference: str | None) -> list[str]:
    """Autres références qui prennent le même écran complet, d'après les numéros 661 de la table
    (A1932 -> [A2179]). Rien n'est déduit : seules les associations de la table comptent."""
    if not reference:
        return []
    autres: set[str] = set()
    for e in table_661().values():
        refs = e.get("references") or []
        if e.get("piece") == "ECR" and reference in refs:
            autres.update(r for r in refs if r != reference)
    return sorted(autres)
