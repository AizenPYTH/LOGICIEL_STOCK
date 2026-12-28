"""Règles métier : lots, Mac, diagnostic, démontage, pièces, bacs, traçabilité.

Toutes les fonctions reçoivent une connexion SQLite ouverte ; l'appelant
valide la transaction (commit) quand tout s'est bien passé.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime

RESULTATS = {"ok": "Fonctionnel", "defectueux": "Défectueux", "absent": "Absent", "non_teste": "Non testé",
             "test_impossible": "Test impossible"}

STATUTS_MAC = {
    "a_diagnostiquer": "À diagnostiquer",
    "diagnostique": "Diagnostiqué — à démonter",
    "demonte": "Démonté",
    "vendu_entier": "Vendu entier",
    "recycle": "Recyclé",
    "piece_seule": "Pièce achetée seule",
}

STATUTS_PIECE = {
    "en_stock": "Disponible",
    "integree": "Dans un ensemble",
    "interne": "Usage interne",
    "reservee": "Réservée (vente)",
    "vendue": "Vendue",
    "rebut": "Rebut",
}
# Statuts où la pièce est physiquement dans l'atelier
STATUTS_PRESENTS = ("en_stock", "integree", "interne", "reservee")


class ErreurMetier(Exception):
    """Erreur à afficher telle quelle à l'utilisateur."""


# --------------------------------------------------------------------------
# Outils
# --------------------------------------------------------------------------

def maintenant() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def prochain_numero(conn: sqlite3.Connection, nom: str) -> int:
    conn.execute("INSERT OR IGNORE INTO compteurs (nom, valeur) VALUES (?, 0)", (nom,))
    conn.execute("UPDATE compteurs SET valeur = valeur + 1 WHERE nom = ?", (nom,))
    return conn.execute("SELECT valeur FROM compteurs WHERE nom = ?", (nom,)).fetchone()[0]


def journaliser(conn, operateur, objet, action, details=None) -> None:
    conn.execute(
        "INSERT INTO historique (horodatage, operateur, objet, action, details) VALUES (?, ?, ?, ?, ?)",
        (maintenant(), operateur or None, objet, action, details),
    )


def _texte(valeur) -> str | None:
    if valeur is None:
        return None
    valeur = str(valeur).strip()
    return valeur or None


def _entier(valeur, message) -> int | None:
    valeur = _texte(valeur)
    if valeur is None:
        return None
    try:
        return int(valeur)
    except ValueError:
        raise ErreurMetier(message) from None


# --------------------------------------------------------------------------
# Paramètres et catégories
# --------------------------------------------------------------------------

def parametres(conn) -> dict:
    return {r["cle"]: r["valeur"] for r in conn.execute("SELECT cle, valeur FROM parametres")}


def enregistrer_parametres(conn, valeurs: dict) -> None:
    conn.executemany(
        "INSERT INTO parametres (cle, valeur) VALUES (?, ?) "
        "ON CONFLICT(cle) DO UPDATE SET valeur = excluded.valeur",
        [(cle, "" if v is None else str(v).strip()) for cle, v in valeurs.items()],
    )


def categories(conn, actives_seulement: bool = True) -> list[sqlite3.Row]:
    sql = "SELECT * FROM categories"
    if actives_seulement:
        sql += " WHERE actif = 1"
    return conn.execute(sql + " ORDER BY ordre, nom").fetchall()


def ajouter_categorie(conn, code: str, nom: str) -> None:
    code = (_texte(code) or "").upper()
    nom = _texte(nom)
    if not code or not nom:
        raise ErreurMetier("Indiquez un code court (ex. ECR) et un nom.")
    if not code.isalnum() or len(code) > 5:
        raise ErreurMetier("Le code doit faire 5 lettres ou chiffres au maximum (ex. ECR).")
    if conn.execute("SELECT 1 FROM categories WHERE code = ?", (code,)).fetchone():
        raise ErreurMetier(f"Le code {code} existe déjà.")
    ordre = conn.execute("SELECT COALESCE(MAX(ordre), 0) + 1 FROM categories").fetchone()[0]
    conn.execute("INSERT INTO categories (code, nom, ordre) VALUES (?, ?, ?)", (code, nom, ordre))


def modifier_categorie(conn, categorie_id: int, nom: str, actif: bool) -> None:
    nom = _texte(nom)
    if not nom:
        raise ErreurMetier("Le nom de la catégorie ne peut pas être vide.")
    conn.execute("UPDATE categories SET nom = ?, actif = ? WHERE id = ?", (nom, 1 if actif else 0, categorie_id))


# --------------------------------------------------------------------------
# Étape 1 — Réception de la palette
# --------------------------------------------------------------------------

def _prix(valeur) -> float | None:
    valeur = _texte(valeur)
    if valeur is None:
        return None
    try:
        return round(float(valeur.replace(" ", "").replace("€", "").replace(",", ".")), 2)
    except ValueError:
        raise ErreurMetier("Le prix doit être un nombre (ex. 2450 ou 2450,50).") from None


def fournisseur_id(conn, nom: str) -> int:
    """Trouve le fournisseur par son nom, ou le crée."""
    nom = _texte(nom)
    if not nom:
        raise ErreurMetier("Le fournisseur est obligatoire.")
    ligne = conn.execute("SELECT id FROM fournisseurs WHERE nom = ? COLLATE NOCASE", (nom,)).fetchone()
    if ligne:
        return ligne["id"]
    return conn.execute("INSERT INTO fournisseurs (nom, cree_le) VALUES (?, ?)", (nom, maintenant())).lastrowid


def fournisseurs(conn) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT f.*, (SELECT COUNT(*) FROM lots l WHERE l.fournisseur_id = f.id) AS nb_lots,"
        " (SELECT COUNT(*) FROM macs m JOIN lots l ON l.id = m.lot_id WHERE l.fournisseur_id = f.id AND m.statut != 'piece_seule') AS nb_macs,"
        " (SELECT SUM(l.prix_achat) FROM lots l WHERE l.fournisseur_id = f.id) AS total_achats,"
        " (SELECT MAX(l.date_reception) FROM lots l WHERE l.fournisseur_id = f.id) AS dernier_lot"
        " FROM fournisseurs f ORDER BY f.nom").fetchall()


def fournisseur(conn, fid):
    return conn.execute("SELECT * FROM fournisseurs WHERE id = ?", (fid,)).fetchone()


def modifier_fournisseur(conn, operateur, fid, nom, contact=None, telephone=None, email=None, notes=None) -> None:
    nom = _texte(nom)
    if not nom:
        raise ErreurMetier("Le nom du fournisseur est obligatoire.")
    autre = conn.execute("SELECT id FROM fournisseurs WHERE nom = ? COLLATE NOCASE AND id != ?", (nom, fid)).fetchone()
    if autre:
        raise ErreurMetier(f"Un autre fournisseur s'appelle déjà « {nom} ».")
    conn.execute("UPDATE fournisseurs SET nom = ?, contact = ?, telephone = ?, email = ?, notes = ? WHERE id = ?",
                 (nom, _texte(contact), _texte(telephone), _texte(email), _texte(notes), fid))
    conn.execute("UPDATE lots SET fournisseur = ? WHERE fournisseur_id = ?", (nom, fid))
    journaliser(conn, operateur, f"FOURNISSEUR-{fid}", "Fournisseur modifié", nom)


def nom_palette(valeur) -> str | None:
    nom = re.sub(r"\s+", " ", (valeur or "")).strip()
    if len(nom) > 40:
        raise ErreurMetier("Nom de la palette : 40 caractères au maximum.")
    return nom or None


def creer_lot(conn, operateur, fournisseur, date_reception, quantite=None, reference=None, notes=None,
              prix_achat=None, devise="EUR", nom_lot=None) -> str:
    fid = fournisseur_id(conn, fournisseur)
    nom = conn.execute("SELECT nom FROM fournisseurs WHERE id = ?", (fid,)).fetchone()[0]
    date_reception = _texte(date_reception) or datetime.now().strftime("%Y-%m-%d")
    quantite = _entier(quantite, "Le nombre de Mac annoncé doit être un nombre.")
    code = f"LOT-{prochain_numero(conn, 'LOT'):03d}"
    conn.execute(
        "INSERT INTO lots (code, fournisseur, fournisseur_id, date_reception, quantite_annoncee, reference, notes,"
        " prix_achat, devise, cree_le, cree_par, nom) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (code, nom, fid, date_reception, quantite, _texte(reference), _texte(notes), _prix(prix_achat),
         _texte(devise) or "EUR", maintenant(), operateur, nom_palette(nom_lot)),
    )
    journaliser(conn, operateur, code, "Lot créé", f"{nom} — {quantite or '?'} Mac annoncés"
                + (f" — {_prix(prix_achat):.2f} € d'achat" if _prix(prix_achat) else ""))
    return code


def modifier_lot(conn, operateur, lot, fournisseur, date_reception, quantite=None, reference=None, notes=None,
                 prix_achat=None, nom_lot=False) -> None:
    fid = fournisseur_id(conn, fournisseur)
    nom = conn.execute("SELECT nom FROM fournisseurs WHERE id = ?", (fid,)).fetchone()[0]
    conn.execute(
        "UPDATE lots SET fournisseur = ?, fournisseur_id = ?, date_reception = ?, quantite_annoncee = ?, reference = ?,"
        " notes = ?, prix_achat = ? WHERE id = ?",
        (nom, fid, _texte(date_reception) or lot["date_reception"], _entier(quantite, "Quantité : un nombre."),
         _texte(reference), _texte(notes), _prix(prix_achat), lot["id"]))
    if nom_lot is not False:
        conn.execute("UPDATE lots SET nom = ? WHERE id = ?", (nom_palette(nom_lot), lot["id"]))
    journaliser(conn, operateur, lot["code"], "Lot modifié", None)


def lots(conn) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT l.*, COALESCE(SUM(CASE WHEN m.statut != 'piece_seule' THEN 1 ELSE 0 END), 0) AS nb_macs,"
        " SUM(CASE WHEN m.statut = 'a_diagnostiquer' THEN 1 ELSE 0 END) AS nb_a_diagnostiquer,"
        " SUM(CASE WHEN m.statut = 'diagnostique' THEN 1 ELSE 0 END) AS nb_a_demonter,"
        " SUM(CASE WHEN m.statut NOT IN ('a_diagnostiquer', 'diagnostique') THEN 1 ELSE 0 END) AS nb_termines,"
        " (SELECT COUNT(*) FROM pieces p JOIN macs m2 ON m2.id = p.mac_id WHERE m2.lot_id = l.id"
        "  AND p.statut IN ('en_stock', 'reservee', 'vendue')) AS nb_pieces,"
        " (SELECT COUNT(*) FROM pieces p JOIN macs m2 ON m2.id = p.mac_id WHERE m2.lot_id = l.id"
        "  AND p.statut = 'vendue') AS nb_vendues"
        " FROM lots l LEFT JOIN macs m ON m.lot_id = l.id GROUP BY l.id ORDER BY l.id DESC").fetchall()


def lot_par_code(conn, code):
    return conn.execute("SELECT * FROM lots WHERE code = ?", (code,)).fetchone()


def ajouter_document(conn, operateur, lot, nom_origine: str, fichier: str) -> None:
    conn.execute(
        "INSERT INTO documents (lot_id, nom_origine, fichier, ajoute_le) VALUES (?, ?, ?, ?)",
        (lot["id"], nom_origine, fichier, maintenant()),
    )
    journaliser(conn, operateur, lot["code"], "Document joint", nom_origine)


def lire_numeros_serie(texte: str) -> list[str]:
    """Découpe une liste collée (une par ligne, ou séparées par ; , tabulation)."""
    numeros = []
    for brut in (texte or "").replace(";", "\n").replace(",", "\n").replace("\t", "\n").splitlines():
        numero = brut.strip().upper()
        if numero and numero not in numeros:
            numeros.append(numero)
    return numeros


def creer_mac(conn, operateur, lot, numero_serie=None, modele=None, reference=None, couleur=None, modele_id=None,
              grade=None) -> str:
    if grade and grade not in ("A", "B", "C", "HS"):
        raise ErreurMetier("Grade du Mac : A, B, C ou HS.")
    code = f"MAC-{prochain_numero(conn, 'MAC'):03d}"
    conn.execute(
        "INSERT INTO macs (code, lot_id, numero_serie, modele, reference, couleur, modele_id, grade, cree_le)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (code, lot["id"], (_texte(numero_serie) or "").upper() or None, _texte(modele) or _texte(reference),
         (_texte(reference) or "").upper() or None, _texte(couleur), modele_id, grade or None, maintenant()),
    )
    details = " ".join(x for x in [_texte(reference), _texte(couleur), f"grade {grade}" if grade else None] if x)
    journaliser(conn, operateur, code, "Mac enregistré",
                f"Lot {lot['code']}" + (f" — {details}" if details else "")
                + f" — n° série {numero_serie or 'non renseigné'}")
    return code


def ajouter_macs(conn, operateur, lot, numeros_serie: list[str], modele=None) -> tuple[list[str], list[str]]:
    """Crée un Mac par numéro de série. Renvoie (codes créés, numéros ignorés car déjà connus)."""
    crees, ignores = [], []
    for numero in numeros_serie:
        if conn.execute("SELECT 1 FROM macs WHERE numero_serie = ?", (numero,)).fetchone():
            ignores.append(numero)
            continue
        crees.append(creer_mac(conn, operateur, lot, numero, modele))
    return crees, ignores


# --------------------------------------------------------------------------
# Étape 2 — Diagnostic
# --------------------------------------------------------------------------

def mac_par_code(conn, code):
    return conn.execute(
        "SELECT m.*, l.code AS lot_code, l.fournisseur FROM macs m JOIN lots l ON l.id = m.lot_id WHERE m.code = ?",
        (code,),
    ).fetchone()


def changer_statut_mac(conn, operateur, mac, statut: str) -> None:
    if statut not in STATUTS_MAC:
        raise ErreurMetier("Statut inconnu.")
    conn.execute("UPDATE macs SET statut = ? WHERE id = ?", (statut, mac["id"]))
    journaliser(conn, operateur, mac["code"], "Statut modifié", STATUTS_MAC[statut])


# --------------------------------------------------------------------------
# Étapes 3 et 4 — Démontage et création des pièces (à étiqueter)
# --------------------------------------------------------------------------

SQL_PIECE = """
    SELECT p.*, c.nom AS categorie, c.code AS categorie_code, c.parent_code AS categorie_parent, c.role AS categorie_role,
           m.code AS mac_code, m.numero_serie, m.modele, m.reference AS mac_reference, m.couleur AS mac_couleur,
           m.diagnostic AS mac_diagnostic, m.modele_id, m.statut AS mac_statut,
           l.code AS lot_code, l.fournisseur, l.date_reception, l.type AS lot_type,
           b.code AS bac_code, b.emplacement, b.zone,
           par.code AS parent_code_piece,
           g.libelle AS groupe_libelle, pr.code AS produit_code, pr.id AS produit_id,
           COALESCE(a.statut, ap.statut) AS annonce_statut, COALESCE(a.annonce_id, ap.annonce_id) AS ebay_annonce_id,
           (SELECT COUNT(*) FROM photos ph WHERE ph.piece_id = p.id) AS nb_photos
    FROM pieces p
    JOIN categories c ON c.id = p.categorie_id
    JOIN macs m ON m.id = p.mac_id
    JOIN lots l ON l.id = m.lot_id
    LEFT JOIN bacs b ON b.id = p.bac_id
    LEFT JOIN pieces par ON par.id = p.parent_id
    LEFT JOIN groupes g ON g.id = p.groupe_id
    LEFT JOIN produits pr ON pr.groupe_id = p.groupe_id
    LEFT JOIN annonces a ON a.piece_id = p.id
    LEFT JOIN annonces ap ON ap.produit_id = pr.id
"""


def piece_par_code(conn, code):
    return conn.execute(SQL_PIECE + " WHERE p.code = ?", (code,)).fetchone()


def pieces_par_codes(conn, codes: list[str]) -> list[sqlite3.Row]:
    if not codes:
        return []
    marques = ",".join("?" * len(codes))
    lignes = {r["code"]: r for r in conn.execute(SQL_PIECE + f" WHERE p.code IN ({marques})", codes)}
    return [lignes[c] for c in codes if c in lignes]


def composants(conn, piece_id) -> list[sqlite3.Row]:
    """Pièces restées à l'intérieur d'un ensemble (clavier dans le top case…)."""
    return conn.execute(SQL_PIECE + " WHERE p.parent_id = ? AND p.statut != 'rebut' ORDER BY c.ordre", (piece_id,)).fetchall()


# --------------------------------------------------------------------------
# Étape 5 — Bacs et stock
# --------------------------------------------------------------------------

def creer_bac(conn, operateur, categorie_id, emplacement=None, notes=None, zone=None, capacite=None, nom=None) -> str:
    import re
    categorie = conn.execute("SELECT * FROM categories WHERE id = ?", (categorie_id,)).fetchone() if categorie_id else None
    nom = (nom or "").strip().upper().replace(" ", "-")
    if nom:
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,19}", nom):
            raise ErreurMetier("Nom du bac : lettres, chiffres et tirets, 20 caractères au plus (ex. R-05).")
        if bac_par_code(conn, nom):
            raise ErreurMetier(f"Le bac {nom} existe déjà.")
        code = nom
    else:
        prefixe = f"BAC-{categorie['code']}" if categorie else "BAC-MIX"
        code = f"{prefixe}-{prochain_numero(conn, prefixe):02d}"
    conn.execute(
        "INSERT INTO bacs (code, categorie_id, emplacement, notes, zone, cree_le, capacite) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (code, categorie["id"] if categorie else None, _texte(emplacement), _texte(notes), _texte(zone), maintenant(),
         lire_capacite(capacite)),
    )
    journaliser(conn, operateur, code, "Bac créé", f"Emplacement : {_texte(emplacement) or 'non défini'}"
                + (f" — capacité {lire_capacite(capacite)}" if lire_capacite(capacite) else ""))
    return code


STATUTS_DANS_BAC = "('en_stock', 'interne', 'reservee')"


def lire_capacite(valeur) -> int | None:
    """Capacité saisie : nombre de pièces ; vide ou 0 = sans limite."""
    texte = str(valeur or "").strip()
    if not texte:
        return None
    if not texte.isdigit() or int(texte) > 100000:
        raise ErreurMetier("Capacité du bac : un nombre de pièces (vide = sans limite).")
    return int(texte) or None


def places_libres(conn, bac) -> int | None:
    """Places restantes dans un bac ; None = sans limite."""
    if not bac["capacite"]:
        return None
    n = conn.execute(f"SELECT COUNT(*) FROM pieces WHERE bac_id = ? AND statut IN {STATUTS_DANS_BAC}", (bac["id"],)).fetchone()[0]
    return max(0, bac["capacite"] - n)


def changer_capacite(conn, operateur, code, capacite) -> int | None:
    bac = bac_par_code(conn, code)
    if not bac:
        raise ErreurMetier(f"Bac {code} introuvable.")
    cap = lire_capacite(capacite)
    conn.execute("UPDATE bacs SET capacite = ? WHERE id = ?", (cap, bac["id"]))
    journaliser(conn, operateur, code, "Capacité du bac", str(cap) if cap else "sans limite")
    return cap


def bac_par_code(conn, code):
    return conn.execute(
        "SELECT b.*, c.nom AS categorie, c.code AS categorie_code,"
        " (SELECT COUNT(*) FROM pieces p WHERE p.bac_id = b.id AND p.statut IN ('en_stock', 'interne', 'reservee')) AS nb_pieces"
        " FROM bacs b LEFT JOIN categories c ON c.id = b.categorie_id WHERE b.code = ?",
        (code,),
    ).fetchone()


def bac_propose(conn, piece, reservees: dict | None = None):
    """Bac où ranger une pièce : celui où sont déjà les pièces du même produit s'il reste de la place,
    sinon un bac de sa catégorie qui n'est pas plein (le plus rempli d'abord, pour finir les bacs
    entamés). Bacs sans capacité : seulement s'il n'y en a qu'un (pas de doute). Résultat :
    la ligne du bac + « reste » (places libres, None = sans limite)."""
    reservees = reservees or {}

    def avec_reste(b):
        d = dict(b)
        d["reste"] = places_libres(conn, b)
        if d["reste"] is not None:
            d["reste"] = max(0, d["reste"] - reservees.get(b["id"], 0))
        return d
    if piece["groupe_id"]:
        for r in conn.execute(
                "SELECT b.*, COUNT(*) AS n FROM pieces p JOIN bacs b ON b.id = p.bac_id WHERE p.groupe_id = ? AND p.id != ?"
                f" AND p.statut IN {STATUTS_DANS_BAC} GROUP BY b.id ORDER BY n DESC, b.code", (piece["groupe_id"], piece["id"])):
            d = avec_reste(r)
            if d["reste"] is None or d["reste"] > 0:
                return d
    bacs = [avec_reste(b) for b in conn.execute("SELECT * FROM bacs WHERE categorie_id = ? ORDER BY code",
                                                 (piece["categorie_id"],))]
    libres = [b for b in bacs if b["reste"] is None or b["reste"] > 0]
    limites = [b for b in libres if b["reste"] is not None]
    if limites:
        return min(limites, key=lambda b: (b["reste"], b["code"]))
    return libres[0] if len(bacs) == 1 and libres else None


def conseil_rangement(conn, piece) -> str | None:
    """« Rangez P-000123 dans BAC-ECR-01 (Étagère A2) : il reste 1 place. »"""
    if piece["bac_id"] or piece["statut"] not in ("en_stock", "interne", "reservee"):
        return None
    b = bac_propose(conn, piece)
    if not b:
        return None
    reste = b["reste"]
    apres = None if reste is None else reste - 1
    place = "" if apres is None else (" : ce sera la dernière place" if apres == 0
                                       else f" : il restera {apres} place{'s' if apres > 1 else ''}")
    return f"Rangez {piece['code']} dans {b['code']}" + (f" ({b['emplacement']})" if b["emplacement"] else "") + place + "."


def conseils_rangement_produit(conn, pr) -> list[str]:
    """Pour une annonce créée : où ranger chaque pièce du produit qui n'a pas encore de bac.
    Les places sont comptées au fur et à mesure (deux pièces → un bac à 2 places libres se remplit)."""
    if not pr["groupe_id"]:
        return []
    messages, reservees = [], {}
    for p in conn.execute(SQL_PIECE + " WHERE p.groupe_id = ? AND p.bac_id IS NULL AND p.statut IN ('en_stock', 'interne')"
                          " ORDER BY p.id", (pr["groupe_id"],)).fetchall():
        b = bac_propose(conn, p, reservees)   # places déjà promises aux pièces précédentes déduites
        if not b:
            messages.append(f"{p['code']} : aucun bac {p['categorie']} libre — créez-en un (Rangement).")
            continue
        reservees[b["id"]] = reservees.get(b["id"], 0) + 1
        reste = None if b["reste"] is None else b["reste"] - 1
        place = "" if reste is None else (" — ce sera la dernière place" if reste == 0
                                           else f" — il restera {reste} place{'s' if reste > 1 else ''}")
        messages.append(f"Rangez {p['code']} ({p['categorie']}) dans {b['code']}"
                        + (f", {b['emplacement']}" if b["emplacement"] else "") + place + ".")
    return messages


SANS_RANGEMENT_AUTO = ("ECR", "TC")


def ranger_automatiquement(conn, operateur, piece_ids) -> list[str]:
    """Pièces neuves (en stock ou gardées) sans bac : rangées dans le bac proposé quand il n'y a pas de doute.
    Le QR de la pièce donne alors son emplacement dès l'impression de l'étiquette."""
    rangees = []
    for pid in piece_ids:
        p = conn.execute("SELECT p.*, c.code AS categorie_code FROM pieces p JOIN categories c ON c.id = p.categorie_id"
                         " WHERE p.id = ?", (pid,)).fetchone()
        if not p or p["bac_id"] or p["statut"] not in ("en_stock", "interne"):
            continue
        if p["categorie_code"] in SANS_RANGEMENT_AUTO:
            continue  # écrans, top cases : carton choisi (ou créé) sur la page Contrôle, jamais imposé
        bac = bac_propose(conn, p)
        if bac:
            conn.execute("UPDATE pieces SET bac_id = ? WHERE id = ?", (bac["id"], pid))
            journaliser(conn, operateur, p["code"], "Emplacement attribué",
                        f"Bac {bac['code']} — {bac['emplacement'] or 'emplacement non défini'} (à y ranger)")
            rangees.append(p["code"])
    return rangees


def ranger(conn, operateur, code_piece: str, code_bac: str) -> dict:
    piece = piece_par_code(conn, code_piece)
    bac = bac_par_code(conn, code_bac)
    if not piece:
        raise ErreurMetier(f"Pièce {code_piece} introuvable.")
    if not bac:
        raise ErreurMetier(f"Bac {code_bac} introuvable.")
    if piece["statut"] not in ("en_stock", "interne", "reservee"):
        if piece["statut"] == "integree":
            raise ErreurMetier(f"{piece['code']} est dans l'ensemble {piece['parent_code_piece']} : rangez l'ensemble.")
        raise ErreurMetier(f"{piece['code']} est marquée « {STATUTS_PIECE[piece['statut']]} » : remettez-la en stock d'abord.")
    if bac["categorie_id"] and bac["categorie_id"] != piece["categorie_id"]:
        raise ErreurMetier(
            f"{piece['code']} est un(e) {piece['categorie']} : ce bac est réservé à la catégorie {bac['categorie']}."
        )
    if piece["bac_id"] == bac["id"]:
        return {"deja": True, "piece": piece["code"], "bac": bac["code"]}
    if places_libres(conn, bac) == 0:
        raise ErreurMetier(f"Le bac {bac['code']} est plein ({bac['capacite']} pièces) : choisissez un autre bac"
                           " ou augmentez sa capacité.")
    conn.execute("UPDATE pieces SET bac_id = ? WHERE id = ?", (bac["id"], piece["id"]))
    ancien = f" (avant : {piece['bac_code']})" if piece["bac_code"] else ""
    journaliser(conn, operateur, piece["code"], "Rangée", f"Bac {bac['code']} — {bac['emplacement'] or 'emplacement non défini'}{ancien}")
    return {"deja": False, "piece": piece["code"], "bac": bac["code"]}


def article_a_ranger(conn, code: str) -> dict:
    """Rangement, 1er scan : la pièce ou le produit à ranger (rien n'est écrit).

    Un produit (PR-…) range toutes ses pièces en stock ; une pièce restée dans son ensemble se range avec lui.
    """
    from . import produits
    saisie = (code or "").strip()
    if not saisie:
        raise ErreurMetier("Scannez d'abord la pièce ou le produit à ranger.")
    trouve = resoudre(conn, saisie)
    if not trouve:
        raise ErreurMetier(f"Code inconnu : {saisie}.")
    if trouve["type"] == "piece":
        piece = piece_par_code(conn, trouve["code"])
        if piece["statut"] == "integree":
            raise ErreurMetier(f"{piece['code']} est dans l'ensemble {piece['parent_code_piece']} : scannez l'ensemble.")
        if piece["statut"] not in ("en_stock", "interne", "reservee"):
            raise ErreurMetier(f"{piece['code']} est marquée « {STATUTS_PIECE[piece['statut']]} » : elle ne se range pas.")
        return {"type": "piece", "code": piece["code"], "nom": piece["groupe_libelle"] or piece["categorie"],
                "pieces": [piece["code"]], "bacs_actuels": [piece["bac_code"]] if piece["bac_code"] else []}
    if trouve["type"] == "produit":
        produit = produits.produit_par_code(conn, trouve["code"])
        pieces = produits.pieces_du_groupe(conn, produit["groupe_id"])
        if not pieces:
            raise ErreurMetier(f"{produit['code']} n'a aucune pièce en stock à ranger.")
        return {"type": "produit", "code": produit["code"], "nom": produit["libelle"], "pieces": [x["code"] for x in pieces],
                "bacs_actuels": sorted({x["bac_code"] for x in pieces if x["bac_code"]})}
    if trouve["type"] == "bac":
        raise ErreurMetier(f"{trouve['code']} est un bac : scannez d'abord la pièce ou le produit, puis le bac.")
    raise ErreurMetier(f"{trouve['code']} n'est ni une pièce ni un produit : scannez l'étiquette de la pièce ou du produit.")


def bac_de_destination(conn, code: str):
    """Rangement, 2e scan : le bac de destination."""
    saisie = (code or "").strip()
    if not saisie:
        raise ErreurMetier("Scannez le bac de destination.")
    trouve = resoudre(conn, saisie)
    if not trouve:
        raise ErreurMetier(f"Bac inconnu : {saisie}.")
    if trouve["type"] != "bac":
        raise ErreurMetier(f"{trouve['code']} n'est pas un bac : scannez l'étiquette du bac de destination.")
    return bac_par_code(conn, trouve["code"])


def ranger_article(conn, operateur, code_article: str, code_bac: str) -> dict:
    """Étape Rangement : associe la pièce (ou toutes les pièces en stock d'un produit) au bac scanné.
    Refusé si l'un des deux scans manque ou n'est pas valable ; rien n'est écrit en cas d'erreur."""
    article = article_a_ranger(conn, code_article)
    bac = bac_de_destination(conn, code_bac)
    resultats = [ranger(conn, operateur, code, bac["code"]) for code in article["pieces"]]
    return {"article": article, "bac": bac["code"], "emplacement": bac["emplacement"],
            "rangees": [r["piece"] for r in resultats if not r["deja"]],
            "deja": [r["piece"] for r in resultats if r["deja"]]}


def supprimer_bac(conn, operateur, code_bac: str) -> None:
    """Supprime un bac vide. Un bac qui contient encore des pièces est refusé (rien ne se perd)."""
    bac = bac_par_code(conn, code_bac)
    if not bac:
        raise ErreurMetier(f"Bac {code_bac} introuvable.")
    n = conn.execute(f"SELECT COUNT(*) FROM pieces WHERE bac_id = ? AND statut IN {STATUTS_DANS_BAC}", (bac["id"],)).fetchone()[0]
    if n:
        raise ErreurMetier(f"Le bac {bac['code']} contient encore {n} pièce(s) : rangez-les ailleurs avant de le supprimer.")
    conn.execute("UPDATE pieces SET bac_id = NULL WHERE bac_id = ?", (bac["id"],))   # pièces vendues : l'historique reste
    conn.execute("DELETE FROM bacs WHERE id = ?", (bac["id"],))
    journaliser(conn, operateur, bac["code"], "Bac supprimé", "Bac vide supprimé")


def ranger_dans_bac_choisi(conn, operateur, codes_pieces: list[str], code_bac: str) -> dict:
    """Pièces cochées → le bac tapé ou choisi. Un nom de bac qui n'existe pas encore crée le bac (pour la
    catégorie des pièces si elles sont toutes du même type)."""
    import re
    codes = [c for c in (codes_pieces or []) if c]
    if not codes:
        raise ErreurMetier("Cochez les pièces à ranger.")
    saisie = (code_bac or "").strip().upper().replace(" ", "-")
    if not saisie:
        raise ErreurMetier("Choisissez le bac, ou tapez le nom d'un nouveau bac (ex. R-05).")
    bac = bac_par_code(conn, saisie)
    cree = False
    if not bac:
        trouve = resoudre(conn, saisie)
        if trouve and trouve["type"] == "bac":
            bac = bac_par_code(conn, trouve["code"])
        elif trouve:
            raise ErreurMetier(f"{trouve['code']} n'est pas un bac.")
    if not bac:
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,19}", saisie):
            raise ErreurMetier("Nom du bac : lettres, chiffres et tirets, 20 caractères au plus (ex. R-05).")
        pieces = [piece_par_code(conn, c) for c in codes]
        cats = {p["categorie_id"] for p in pieces if p}
        conn.execute("INSERT INTO bacs (code, categorie_id, cree_le) VALUES (?, ?, ?)",
                     (saisie, cats.pop() if len(cats) == 1 else None, maintenant()))
        journaliser(conn, operateur, saisie, "Bac créé", "Depuis la liste « À ranger »")
        bac, cree = bac_par_code(conn, saisie), True
    from .atelier import numeroter
    rangees, numerotees = [], []
    for c in codes:
        p = conn.execute("SELECT p.*, ca.code AS categorie_code FROM pieces p JOIN categories ca ON ca.id = p.categorie_id"
                         " WHERE p.code = ?", (c,)).fetchone()
        if p and p["categorie_code"] in SANS_RANGEMENT_AUTO and p["statut"] in ("en_stock", "interne", "reservee"):
            # Écran, top case : numéro suivant dans le bac (« R-05 17 »), écrit sur l'étiquette et SKU de l'annonce.
            avant = (p["bac_id"], p["numero"])
            numeroter(conn, operateur, p, bac["code"])
            apres = conn.execute("SELECT bac_id, numero FROM pieces WHERE id = ?", (p["id"],)).fetchone()
            if tuple(apres) != avant:
                rangees.append(c)
                numerotees.append(c)
        else:
            r = ranger(conn, operateur, c, bac["code"])
            if not r["deja"]:
                rangees.append(c)
    if numerotees:
        from . import impression
        impression.mettre_en_file(conn, numerotees, origine="reimpression", operateur=operateur)
    return {"bac": bac["code"], "cree": cree, "rangees": rangees, "numerotees": numerotees}


def deplacer_bac(conn, operateur, code_bac: str, emplacement: str, zone=None) -> int:
    """Change l'emplacement du bac ; les pièces liées suivent. Renvoie le nombre de pièces."""
    bac = bac_par_code(conn, code_bac)
    if not bac:
        raise ErreurMetier(f"Bac {code_bac} introuvable.")
    emplacement = _texte(emplacement)
    if not emplacement:
        raise ErreurMetier("Indiquez le nouvel emplacement.")
    conn.execute("UPDATE bacs SET emplacement = ?, zone = COALESCE(?, zone) WHERE id = ?", (emplacement, _texte(zone), bac["id"]))
    journaliser(
        conn, operateur, bac["code"], "Bac déplacé",
        f"{bac['emplacement'] or 'non défini'} → {emplacement} ({bac['nb_pieces']} pièce(s) suivent)",
    )
    return bac["nb_pieces"]


def sortir_piece(conn, operateur, code_piece: str, statut: str = "vendue", note=None) -> None:
    """Vendue ou mise au rebut. Les composants restés dans un ensemble partent avec lui."""
    if statut not in ("vendue", "rebut"):
        raise ErreurMetier("Sortie inconnue.")
    piece = piece_par_code(conn, code_piece)
    if not piece:
        raise ErreurMetier(f"Pièce {code_piece} introuvable.")
    if piece["statut"] not in ("en_stock", "reservee", "interne"):
        if piece["statut"] == "integree":
            raise ErreurMetier(f"{piece['code']} est dans l'ensemble {piece['parent_code_piece']} :"
                               " séparez-la d'abord (fiche de la pièce) ou sortez l'ensemble entier.")
        raise ErreurMetier(f"{piece['code']} est déjà sortie du stock ({STATUTS_PIECE[piece['statut']]}).")
    conn.execute(
        "UPDATE pieces SET statut = ?, sortie_le = ?, bac_id = NULL WHERE id = ?",
        (statut, maintenant(), piece["id"]),
    )
    detail = f"Retirée du bac {piece['bac_code']}" if piece["bac_code"] else "N'était dans aucun bac"
    journaliser(conn, operateur, piece["code"], STATUTS_PIECE[statut], detail + (f" — {note}" if _texte(note) else ""))
    for enfant in conn.execute("SELECT id, code FROM pieces WHERE parent_id = ? AND statut = 'integree'", (piece["id"],)).fetchall():
        conn.execute("UPDATE pieces SET statut = ?, sortie_le = ? WHERE id = ?", (statut, maintenant(), enfant["id"]))
        journaliser(conn, operateur, enfant["code"], STATUTS_PIECE[statut], f"Partie avec son ensemble {piece['code']}")


def remettre_en_stock(conn, operateur, code_piece: str) -> None:
    piece = piece_par_code(conn, code_piece)
    if not piece:
        raise ErreurMetier(f"Pièce {code_piece} introuvable.")
    conn.execute("UPDATE pieces SET statut = 'en_stock', sortie_le = NULL WHERE id = ?", (piece["id"],))
    for enfant in conn.execute("SELECT id, code FROM pieces WHERE parent_id = ? AND statut IN ('vendue', 'rebut')",
                               (piece["id"],)).fetchall():
        conn.execute("UPDATE pieces SET statut = 'integree', sortie_le = NULL WHERE id = ?", (enfant["id"],))
    journaliser(conn, operateur, piece["code"], "Remise en stock", "À ranger dans un bac")
    from . import produits
    produits.regrouper(conn, piece["id"])


def emplacements_connus(conn) -> list[str]:
    return [
        r[0] for r in conn.execute(
            "SELECT DISTINCT emplacement FROM bacs WHERE emplacement IS NOT NULL AND emplacement != '' ORDER BY emplacement"
        )
    ]


# --------------------------------------------------------------------------
# Scan et recherche
# --------------------------------------------------------------------------

# Lecteur USB réglé en clavier QWERTY branché sur un PC AZERTY :
# « P-000125 » arrive comme « P)àààé"( ». On corrige si rien n'est trouvé.
_QWERTY_VERS_AZERTY = str.maketrans({
    "&": "1", "é": "2", '"': "3", "'": "4", "(": "5", "-": "6", "è": "7", "_": "8", "ç": "9", "à": "0",
    ")": "-", "Q": "A", "A": "Q", "W": "Z", "Z": "W", "?": "M", "q": "a", "a": "q", "w": "z", "z": "w", ",": "m",
})


def _chercher_code(conn, code: str) -> dict | None:
    if code.startswith("P-"):
        ligne = conn.execute("SELECT code FROM pieces WHERE code = ?", (code,)).fetchone()
        if ligne:
            return {"type": "piece", "code": ligne["code"]}
    if code.startswith("PR-"):
        ligne = conn.execute("SELECT code FROM produits WHERE code = ?", (code,)).fetchone()
        if ligne:
            return {"type": "produit", "code": ligne["code"]}
    if code.startswith("BAC-"):
        ligne = conn.execute("SELECT code FROM bacs WHERE code = ?", (code,)).fetchone()
        if ligne:
            return {"type": "bac", "code": ligne["code"]}
    if code.startswith("MAC-"):
        ligne = conn.execute("SELECT code FROM macs WHERE code = ?", (code,)).fetchone()
        if ligne:
            return {"type": "mac", "code": ligne["code"]}
    if code.startswith("LOT-"):
        ligne = conn.execute("SELECT code FROM lots WHERE code = ?", (code,)).fetchone()
        if ligne:
            return {"type": "lot", "code": ligne["code"]}
    # Bac au nom choisi (R-05, ECRANS…) : son nom est son code
    ligne = conn.execute("SELECT code FROM bacs WHERE code = ?", (code,)).fetchone()
    if ligne:
        return {"type": "bac", "code": ligne["code"]}
    # Numéro de série Apple (sur l'étiquette du boîtier il est parfois précédé d'un « S »)
    for serie in (code, code[1:] if code.startswith("S") and len(code) >= 11 else None):
        if serie:
            ligne = conn.execute("SELECT code FROM macs WHERE numero_serie = ?", (serie,)).fetchone()
            if ligne:
                return {"type": "mac", "code": ligne["code"]}
    return None


def resoudre(conn, saisie: str) -> dict | None:
    """Trouve à quoi correspond un code scanné : pièce, bac, Mac, lot ou n° de série."""
    brut = (saisie or "").strip()
    if not brut:
        return None
    trouve = _chercher_code(conn, brut.upper())
    if trouve:
        return trouve
    corrige = brut.translate(_QWERTY_VERS_AZERTY).upper()
    if corrige != brut.upper():
        trouve = _chercher_code(conn, corrige)
        if trouve:
            trouve["corrige_clavier"] = True
            return trouve
    return None


def date_fr(valeur: str | None) -> str:
    """AAAA-MM-JJ -> JJ/MM/AAAA (laisse le reste tel quel)."""
    if valeur and len(valeur) >= 10 and valeur[4] == "-" and valeur[7] == "-":
        return f"{valeur[8:10]}/{valeur[5:7]}/{valeur[0:4]}"
    return valeur or ""


def trace_piece(piece) -> list[dict]:
    """Chaîne PALETTE -> MAC -> PIÈCE -> PRODUIT -> ANNONCE / RANGEMENT pour l'affichage."""
    seule = "mac_statut" in piece.keys() and piece["mac_statut"] == "piece_seule"
    chaine = [
        {"code": piece["lot_code"], "titre": "ACHAT À L'UNITÉ" if seule else "PALETTE",
         "texte": f"{piece['fournisseur']} — {'achetée' if seule else 'reçue'} le {date_fr(piece['date_reception'])}",
         "lien": ("lot", piece["lot_code"])},
    ]
    if not seule:  # une pièce achetée seule ne vient d'aucun Mac
        chaine.append({"code": piece["mac_code"], "titre": "MACBOOK",
                       "texte": f"{piece['modele'] or piece['mac_reference'] or 'Modèle non renseigné'} — n° série {piece['numero_serie'] or '?'}",
                       "lien": ("mac", piece["mac_code"])})
    chaine += [
        {"code": piece["code"], "titre": "PIÈCE PHYSIQUE",
         "texte": f"{piece['categorie']} — diagnostic : {RESULTATS.get(piece['test_avant_demontage'], '?')}"
                  + (" — défaut signalé" if piece["dommage"] else ""), "lien": ("piece", piece["code"])},
    ]
    if seule:
        chaine[-1]["texte"] = f"{piece['categorie']} achetée seule" + (" — défaut signalé" if piece["dommage"] else "")
    if piece["parent_code_piece"]:
        chaine.append({"code": piece["parent_code_piece"], "titre": "DANS L'ENSEMBLE",
                       "texte": "Reste montée dans cet ensemble", "lien": ("piece", piece["parent_code_piece"])})
    if piece["produit_code"]:
        chaine.append({"code": piece["produit_code"], "titre": "PRODUIT COMMERCIAL",
                       "texte": piece["groupe_libelle"] or "", "lien": ("produit", piece["produit_code"])})
    if piece["ebay_annonce_id"]:
        chaine.append({"code": piece["ebay_annonce_id"], "titre": "ANNONCE EBAY",
                       "texte": "En ligne" if piece["annonce_statut"] == "publiee" else (piece["annonce_statut"] or ""),
                       "lien": None})
    if piece["statut"] in ("en_stock", "interne", "reservee"):
        chaine.append({"code": piece["bac_code"] or "À RANGER", "titre": "RANGEMENT",
                       "texte": (f"{piece['emplacement'] or 'emplacement non défini'}" + (f" — zone {piece['zone']}" if piece["zone"] else ""))
                       if piece["bac_code"] else "Pas encore dans un bac",
                       "lien": ("bac", piece["bac_code"]) if piece["bac_code"] else None})
    elif piece["statut"] in ("vendue", "rebut"):
        chaine.append({"code": STATUTS_PIECE[piece["statut"]].upper(), "titre": "SORTIE DU STOCK",
                       "texte": f"Le {date_fr(piece['sortie_le'])}" if piece["sortie_le"] else "Sortie du stock", "lien": None})
    return chaine


def historique(conn, objet=None, limite=200) -> list[sqlite3.Row]:
    if objet:
        return conn.execute(
            "SELECT * FROM historique WHERE objet = ? ORDER BY id DESC LIMIT ?", (objet, limite)
        ).fetchall()
    return conn.execute("SELECT * FROM historique ORDER BY id DESC LIMIT ?", (limite,)).fetchall()


def statistiques(conn) -> dict:
    un = lambda sql: conn.execute(sql).fetchone()[0] or 0  # noqa: E731
    return {
        "lots": un("SELECT COUNT(*) FROM lots"),
        "macs": un("SELECT COUNT(*) FROM macs WHERE statut != 'piece_seule'"),
        "a_diagnostiquer": un("SELECT COUNT(*) FROM macs WHERE statut = 'a_diagnostiquer'"),
        "a_demonter": un("SELECT COUNT(*) FROM macs WHERE statut = 'diagnostique'"),
        "a_controler": un("SELECT COUNT(*) FROM pieces p JOIN macs m ON m.id = p.mac_id JOIN categories c ON c.id = p.categorie_id"
                          " WHERE m.statut = 'piece_seule' AND p.statut = 'en_stock' AND p.controle_le IS NULL"
                          " AND c.code IN ('ECR', 'TC')"),
        "demontes": un("SELECT COUNT(*) FROM macs WHERE statut = 'demonte'"),
        "en_stock": un("SELECT COUNT(*) FROM pieces WHERE statut = 'en_stock'"),
        "a_ranger": un("SELECT COUNT(*) FROM pieces WHERE statut IN ('en_stock', 'interne') AND bac_id IS NULL"),
        "reservees": un("SELECT COUNT(*) FROM pieces WHERE statut = 'reservee'"),
        "integrees": un("SELECT COUNT(*) FROM pieces WHERE statut = 'integree'"),
        "vendues": un("SELECT COUNT(*) FROM pieces WHERE statut = 'vendue'"),
        "produits": un("SELECT COUNT(*) FROM groupes g WHERE EXISTS (SELECT 1 FROM pieces p WHERE p.groupe_id = g.id"
                       " AND p.statut = 'en_stock')"),
        "bacs": un("SELECT COUNT(*) FROM bacs"),
        "ebay_en_ligne": un("SELECT COUNT(*) FROM ebay_annonces WHERE statut = 'en_ligne'") + un(
            "SELECT COUNT(*) FROM annonces a WHERE a.statut = 'publiee'"
            " AND NOT EXISTS (SELECT 1 FROM ebay_annonces e WHERE e.item_id = a.annonce_id)"),
        "ventes_a_expedier": un("SELECT COUNT(*) FROM ebay_ventes WHERE statut_envoi = 'a_expedier' AND annulee = 0"),
        "ebay_brouillons": un("SELECT COUNT(*) FROM annonces WHERE statut IN ('brouillon', 'erreur')"),
        "ebay_a_vendre": un(
            "SELECT COUNT(*) FROM groupes g LEFT JOIN produits pr ON pr.groupe_id = g.id"
            " LEFT JOIN annonces a ON a.produit_id = pr.id"
            " WHERE EXISTS (SELECT 1 FROM pieces p WHERE p.groupe_id = g.id AND p.statut = 'en_stock')"
            " AND (a.id IS NULL OR a.statut NOT IN ('publiee'))"),
        "impressions_attente": un("SELECT COUNT(*) FROM impressions WHERE statut = 'en_attente'"),
        "impressions_erreur": un("SELECT COUNT(*) FROM impressions WHERE statut = 'erreur'"),
    }


def rechercher(conn, q: str) -> dict:
    from . import apple
    p661 = apple.piece_661(q)
    if p661 and p661["references"]:
        # Numéro de pièce Apple 661-… : les écrans, pièces et Mac des références qu'il désigne.
        refs = p661["references"]
        marques = ",".join("?" * len(refs))
        return {
            "p661": p661, "lots": [],
            "macs": conn.execute("SELECT m.*, l.code AS lot_code FROM macs m JOIN lots l ON l.id = m.lot_id"
                                 f" WHERE m.reference IN ({marques}) AND m.statut != 'piece_seule' ORDER BY m.id DESC LIMIT 50",
                                 refs).fetchall(),
            "pieces": conn.execute(SQL_PIECE + f" WHERE c.code = ? AND COALESCE(json_extract(p.attributs, '$.reference'),"
                                   f" m.reference) IN ({marques}) AND p.statut IN ('en_stock', 'reservee')"
                                   " ORDER BY p.id DESC LIMIT 100", (p661["piece"], *refs)).fetchall(),
            "produits": conn.execute(
                "SELECT pr.code, g.libelle, (SELECT COUNT(*) FROM pieces p WHERE p.groupe_id = g.id AND p.statut = 'en_stock') AS nb"
                f" FROM produits pr JOIN groupes g ON g.id = pr.groupe_id JOIN categories c ON c.id = g.categorie_id"
                f" WHERE c.code = ? AND g.reference IN ({marques}) ORDER BY pr.id DESC LIMIT 50", (p661["piece"], *refs)).fetchall(),
        }
    motif = f"%{(q or '').strip()}%"
    return {"p661": p661,
        "lots": conn.execute(
            "SELECT * FROM lots WHERE code LIKE ? OR fournisseur LIKE ? OR reference LIKE ? OR nom LIKE ?"
            " ORDER BY id DESC LIMIT 50",
            (motif, motif, motif, motif),
        ).fetchall(),
        "macs": conn.execute(
            "SELECT m.*, l.code AS lot_code FROM macs m JOIN lots l ON l.id = m.lot_id"
            " WHERE m.code LIKE ? OR m.numero_serie LIKE ? OR m.modele LIKE ? OR m.reference LIKE ? ORDER BY m.id DESC LIMIT 50",
            (motif, motif, motif, motif),
        ).fetchall(),
        "pieces": conn.execute(
            SQL_PIECE + " WHERE p.code LIKE ? OR p.description LIKE ? OR m.modele LIKE ? OR m.reference LIKE ?"
            " OR g.libelle LIKE ? ORDER BY p.id DESC LIMIT 100",
            (motif, motif, motif, motif, motif),
        ).fetchall(),
        "produits": conn.execute(
            "SELECT pr.code, g.libelle, (SELECT COUNT(*) FROM pieces p WHERE p.groupe_id = g.id AND p.statut = 'en_stock') AS nb"
            " FROM produits pr JOIN groupes g ON g.id = pr.groupe_id WHERE pr.code LIKE ? OR g.libelle LIKE ?"
            " ORDER BY pr.id DESC LIMIT 50", (motif, motif)).fetchall(),
    }
