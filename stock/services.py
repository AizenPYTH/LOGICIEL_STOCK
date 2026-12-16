"""Règles métier : lots, Mac, diagnostic, démontage, pièces, bacs, traçabilité.

Toutes les fonctions reçoivent une connexion SQLite ouverte ; l'appelant
valide la transaction (commit) quand tout s'est bien passé.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime

RESULTATS = {"ok": "OK", "defectueux": "Défectueux", "non_teste": "Non testé"}

STATUTS_MAC = {
    "a_diagnostiquer": "À diagnostiquer",
    "diagnostique": "Diagnostiqué — à démonter",
    "demonte": "Démonté",
    "vendu_entier": "Vendu entier",
    "recycle": "Recyclé",
}

STATUTS_PIECE = {"en_stock": "En stock", "vendue": "Vendue", "rebut": "Rebut"}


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

def creer_lot(conn, operateur, fournisseur, date_reception, quantite=None, reference=None, notes=None) -> str:
    fournisseur = _texte(fournisseur)
    if not fournisseur:
        raise ErreurMetier("Le fournisseur est obligatoire.")
    date_reception = _texte(date_reception) or datetime.now().strftime("%Y-%m-%d")
    quantite = _entier(quantite, "Le nombre de Mac annoncé doit être un nombre.")
    code = f"LOT-{prochain_numero(conn, 'LOT'):03d}"
    conn.execute(
        "INSERT INTO lots (code, fournisseur, date_reception, quantite_annoncee, reference, notes, cree_le, cree_par)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (code, fournisseur, date_reception, quantite, _texte(reference), _texte(notes), maintenant(), operateur),
    )
    journaliser(conn, operateur, code, "Lot créé", f"{fournisseur} — {quantite or '?'} Mac annoncés")
    return code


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


def creer_mac(conn, operateur, lot, numero_serie=None, modele=None) -> str:
    code = f"MAC-{prochain_numero(conn, 'MAC'):03d}"
    conn.execute(
        "INSERT INTO macs (code, lot_id, numero_serie, modele, cree_le) VALUES (?, ?, ?, ?, ?)",
        (code, lot["id"], (_texte(numero_serie) or "").upper() or None, _texte(modele), maintenant()),
    )
    journaliser(conn, operateur, code, "Mac enregistré", f"Lot {lot['code']} — n° série {numero_serie or 'non renseigné'}")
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


def tests_du_mac(conn, mac_id) -> dict[int, sqlite3.Row]:
    return {
        r["categorie_id"]: r
        for r in conn.execute("SELECT * FROM tests WHERE mac_id = ?", (mac_id,))
    }


def enregistrer_diagnostic(conn, operateur, mac, resultats: dict, modele=None, numero_serie=None, notes=None,
                           global_force=None) -> str:
    """resultats : {categorie_id: (resultat, commentaire)}. Renvoie le résultat global.

    Le résultat global est déduit des tests (un seul défaut suffit pour
    « défectueux ») sauf si le technicien le choisit lui-même (global_force).
    """
    for categorie_id, (resultat, commentaire) in resultats.items():
        if resultat not in RESULTATS:
            raise ErreurMetier("Résultat de test inconnu.")
        conn.execute(
            "INSERT INTO tests (mac_id, categorie_id, resultat, commentaire) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(mac_id, categorie_id) DO UPDATE SET resultat = excluded.resultat, commentaire = excluded.commentaire",
            (mac["id"], categorie_id, resultat, _texte(commentaire)),
        )
    valeurs = [r for r, _ in resultats.values()]
    if global_force in RESULTATS:
        global_ = global_force
    elif "defectueux" in valeurs:
        global_ = "defectueux"
    elif "ok" in valeurs:
        global_ = "ok"  # OK sur tout ce qui a pu être testé
    else:
        global_ = "non_teste"

    statut = mac["statut"] if mac["statut"] != "a_diagnostiquer" else "diagnostique"
    numero_serie = (_texte(numero_serie) or "").upper() or mac["numero_serie"]
    if numero_serie and numero_serie != mac["numero_serie"]:
        doublon = conn.execute(
            "SELECT code FROM macs WHERE numero_serie = ? AND id != ?", (numero_serie, mac["id"])
        ).fetchone()
        if doublon:
            raise ErreurMetier(f"Le numéro de série {numero_serie} est déjà celui de {doublon['code']}.")
    conn.execute(
        "UPDATE macs SET diagnostic = ?, diagnostic_le = ?, diagnostic_par = ?, statut = ?,"
        " modele = COALESCE(?, modele), numero_serie = ?, notes = COALESCE(?, notes) WHERE id = ?",
        (global_, maintenant(), operateur, statut, _texte(modele), numero_serie, _texte(notes), mac["id"]),
    )
    nb_defauts = valeurs.count("defectueux")
    journaliser(
        conn, operateur, mac["code"], "Diagnostic enregistré",
        f"Résultat : {RESULTATS[global_]}" + (f" — {nb_defauts} élément(s) défectueux" if nb_defauts else ""),
    )
    return global_


def changer_statut_mac(conn, operateur, mac, statut: str) -> None:
    if statut not in STATUTS_MAC:
        raise ErreurMetier("Statut inconnu.")
    conn.execute("UPDATE macs SET statut = ? WHERE id = ?", (statut, mac["id"]))
    journaliser(conn, operateur, mac["code"], "Statut modifié", STATUTS_MAC[statut])


# --------------------------------------------------------------------------
# Étapes 3 et 4 — Démontage et création des pièces (à étiqueter)
# --------------------------------------------------------------------------

def demonter(conn, operateur, mac, pieces: list[dict]) -> list[str]:
    """pieces : [{categorie_id, quantite, description, dommage, dommage_note}].

    Crée une fiche (et donc un QR code) par pièce conservée, liée au Mac et
    donc au lot. Le résultat du test fait avant démontage est recopié.
    """
    if not pieces:
        raise ErreurMetier("Cochez au moins une pièce conservée.")
    tests = tests_du_mac(conn, mac["id"])
    codes = []
    for p in pieces:
        quantite = max(1, min(_entier(p.get("quantite"), "La quantité doit être un nombre.") or 1, 50))
        test = tests.get(int(p["categorie_id"]))
        resultat = test["resultat"] if test else "non_teste"
        for _ in range(quantite):
            code = f"P-{prochain_numero(conn, 'PIECE'):06d}"
            conn.execute(
                "INSERT INTO pieces (code, mac_id, categorie_id, description, test_avant_demontage, dommage,"
                " dommage_note, cree_le, cree_par) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    code, mac["id"], int(p["categorie_id"]), _texte(p.get("description")), resultat,
                    1 if p.get("dommage") else 0, _texte(p.get("dommage_note")), maintenant(), operateur,
                ),
            )
            journaliser(conn, operateur, code, "Pièce créée", f"Démontée de {mac['code']} (lot {mac['lot_code']})")
            codes.append(code)
    conn.execute(
        "UPDATE macs SET statut = 'demonte', demonte_le = COALESCE(demonte_le, ?), demonte_par = COALESCE(demonte_par, ?)"
        " WHERE id = ?",
        (maintenant(), operateur, mac["id"]),
    )
    journaliser(conn, operateur, mac["code"], "Démontage", f"{len(codes)} pièce(s) conservée(s)")
    return codes


SQL_PIECE = """
    SELECT p.*, c.nom AS categorie, c.code AS categorie_code,
           m.code AS mac_code, m.numero_serie, m.modele, m.diagnostic AS mac_diagnostic,
           l.code AS lot_code, l.fournisseur, l.date_reception,
           b.code AS bac_code, b.emplacement,
           a.statut AS annonce_statut, a.annonce_id AS ebay_annonce_id,
           (SELECT COUNT(*) FROM photos ph WHERE ph.piece_id = p.id) AS nb_photos
    FROM pieces p
    JOIN categories c ON c.id = p.categorie_id
    JOIN macs m ON m.id = p.mac_id
    JOIN lots l ON l.id = m.lot_id
    LEFT JOIN bacs b ON b.id = p.bac_id
    LEFT JOIN annonces a ON a.piece_id = p.id
"""


def piece_par_code(conn, code):
    return conn.execute(SQL_PIECE + " WHERE p.code = ?", (code,)).fetchone()


def pieces_par_codes(conn, codes: list[str]) -> list[sqlite3.Row]:
    if not codes:
        return []
    marques = ",".join("?" * len(codes))
    lignes = {r["code"]: r for r in conn.execute(SQL_PIECE + f" WHERE p.code IN ({marques})", codes)}
    return [lignes[c] for c in codes if c in lignes]


def modifier_piece(conn, operateur, piece, description, dommage, dommage_note) -> None:
    conn.execute(
        "UPDATE pieces SET description = ?, dommage = ?, dommage_note = ? WHERE id = ?",
        (_texte(description), 1 if dommage else 0, _texte(dommage_note), piece["id"]),
    )
    journaliser(conn, operateur, piece["code"], "Fiche modifiée", "Dommage signalé" if dommage else None)


# --------------------------------------------------------------------------
# Étape 5 — Bacs et stock
# --------------------------------------------------------------------------

def creer_bac(conn, operateur, categorie_id, emplacement=None, notes=None) -> str:
    categorie = conn.execute("SELECT * FROM categories WHERE id = ?", (categorie_id,)).fetchone() if categorie_id else None
    prefixe = f"BAC-{categorie['code']}" if categorie else "BAC-MIX"
    code = f"{prefixe}-{prochain_numero(conn, prefixe):02d}"
    conn.execute(
        "INSERT INTO bacs (code, categorie_id, emplacement, notes, cree_le) VALUES (?, ?, ?, ?, ?)",
        (code, categorie["id"] if categorie else None, _texte(emplacement), _texte(notes), maintenant()),
    )
    journaliser(conn, operateur, code, "Bac créé", f"Emplacement : {_texte(emplacement) or 'non défini'}")
    return code


def bac_par_code(conn, code):
    return conn.execute(
        "SELECT b.*, c.nom AS categorie, c.code AS categorie_code,"
        " (SELECT COUNT(*) FROM pieces p WHERE p.bac_id = b.id AND p.statut = 'en_stock') AS nb_pieces"
        " FROM bacs b LEFT JOIN categories c ON c.id = b.categorie_id WHERE b.code = ?",
        (code,),
    ).fetchone()


def ranger(conn, operateur, code_piece: str, code_bac: str) -> dict:
    piece = piece_par_code(conn, code_piece)
    bac = bac_par_code(conn, code_bac)
    if not piece:
        raise ErreurMetier(f"Pièce {code_piece} introuvable.")
    if not bac:
        raise ErreurMetier(f"Bac {code_bac} introuvable.")
    if piece["statut"] != "en_stock":
        raise ErreurMetier(f"{piece['code']} est marquée « {STATUTS_PIECE[piece['statut']]} » : remettez-la en stock d'abord.")
    if bac["categorie_id"] and bac["categorie_id"] != piece["categorie_id"]:
        raise ErreurMetier(
            f"{piece['code']} est un(e) {piece['categorie']} : ce bac est réservé à la catégorie {bac['categorie']}."
        )
    if piece["bac_id"] == bac["id"]:
        return {"deja": True, "piece": piece["code"], "bac": bac["code"]}
    conn.execute("UPDATE pieces SET bac_id = ? WHERE id = ?", (bac["id"], piece["id"]))
    ancien = f" (avant : {piece['bac_code']})" if piece["bac_code"] else ""
    journaliser(conn, operateur, piece["code"], "Rangée", f"Bac {bac['code']} — {bac['emplacement'] or 'emplacement non défini'}{ancien}")
    return {"deja": False, "piece": piece["code"], "bac": bac["code"]}


def deplacer_bac(conn, operateur, code_bac: str, emplacement: str) -> int:
    """Change l'emplacement du bac ; les pièces liées suivent. Renvoie le nombre de pièces."""
    bac = bac_par_code(conn, code_bac)
    if not bac:
        raise ErreurMetier(f"Bac {code_bac} introuvable.")
    emplacement = _texte(emplacement)
    if not emplacement:
        raise ErreurMetier("Indiquez le nouvel emplacement.")
    conn.execute("UPDATE bacs SET emplacement = ? WHERE id = ?", (emplacement, bac["id"]))
    journaliser(
        conn, operateur, bac["code"], "Bac déplacé",
        f"{bac['emplacement'] or 'non défini'} → {emplacement} ({bac['nb_pieces']} pièce(s) suivent)",
    )
    return bac["nb_pieces"]


def sortir_piece(conn, operateur, code_piece: str, statut: str = "vendue", note=None) -> None:
    if statut not in ("vendue", "rebut"):
        raise ErreurMetier("Sortie inconnue.")
    piece = piece_par_code(conn, code_piece)
    if not piece:
        raise ErreurMetier(f"Pièce {code_piece} introuvable.")
    if piece["statut"] != "en_stock":
        raise ErreurMetier(f"{piece['code']} est déjà sortie du stock ({STATUTS_PIECE[piece['statut']]}).")
    conn.execute(
        "UPDATE pieces SET statut = ?, sortie_le = ?, bac_id = NULL WHERE id = ?",
        (statut, maintenant(), piece["id"]),
    )
    detail = f"Retirée du bac {piece['bac_code']}" if piece["bac_code"] else "N'était dans aucun bac"
    journaliser(conn, operateur, piece["code"], STATUTS_PIECE[statut], detail + (f" — {note}" if _texte(note) else ""))


def remettre_en_stock(conn, operateur, code_piece: str) -> None:
    piece = piece_par_code(conn, code_piece)
    if not piece:
        raise ErreurMetier(f"Pièce {code_piece} introuvable.")
    conn.execute("UPDATE pieces SET statut = 'en_stock', sortie_le = NULL WHERE id = ?", (piece["id"],))
    journaliser(conn, operateur, piece["code"], "Remise en stock", "À ranger dans un bac")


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
        return {"type": "piece", "code": ligne["code"]} if ligne else None
    if code.startswith("BAC-"):
        ligne = conn.execute("SELECT code FROM bacs WHERE code = ?", (code,)).fetchone()
        return {"type": "bac", "code": ligne["code"]} if ligne else None
    if code.startswith("MAC-"):
        ligne = conn.execute("SELECT code FROM macs WHERE code = ?", (code,)).fetchone()
        return {"type": "mac", "code": ligne["code"]} if ligne else None
    if code.startswith("LOT-"):
        ligne = conn.execute("SELECT code FROM lots WHERE code = ?", (code,)).fetchone()
        return {"type": "lot", "code": ligne["code"]} if ligne else None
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
    """Chaîne lot -> Mac -> pièce -> bac pour l'affichage (schéma 2)."""
    return [
        {"code": piece["lot_code"], "titre": "PALETTE", "texte": f"{piece['fournisseur']} — reçue le {date_fr(piece['date_reception'])}"},
        {"code": piece["mac_code"], "titre": "ORDINATEUR",
         "texte": f"{piece['modele'] or 'Modèle non renseigné'} — n° série {piece['numero_serie'] or '?'}"},
        {"code": piece["code"], "titre": piece["categorie"].upper(),
         "texte": f"Test avant démontage : {RESULTATS[piece['test_avant_demontage']]}"
                  + (" — dommage signalé" if piece["dommage"] else "")},
        {"code": piece["bac_code"] or "À RANGER", "titre": "RANGEMENT",
         "texte": f"Emplacement actuel : {piece['emplacement'] or 'non défini'}" if piece["bac_code"]
                  else "Pas encore dans un bac"}
        if piece["statut"] == "en_stock" else
        {"code": STATUTS_PIECE[piece["statut"]].upper(), "titre": "SORTIE DU STOCK",
         "texte": f"Le {date_fr(piece['sortie_le'])}" if piece["sortie_le"] else "Sortie du stock"},
    ]


def historique(conn, objet=None, limite=200) -> list[sqlite3.Row]:
    if objet:
        return conn.execute(
            "SELECT * FROM historique WHERE objet = ? ORDER BY id DESC LIMIT ?", (objet, limite)
        ).fetchall()
    return conn.execute("SELECT * FROM historique ORDER BY id DESC LIMIT ?", (limite,)).fetchall()


def statistiques(conn) -> dict:
    un = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
    return {
        "lots": un("SELECT COUNT(*) FROM lots"),
        "a_diagnostiquer": un("SELECT COUNT(*) FROM macs WHERE statut = 'a_diagnostiquer'"),
        "a_demonter": un("SELECT COUNT(*) FROM macs WHERE statut = 'diagnostique'"),
        "en_stock": un("SELECT COUNT(*) FROM pieces WHERE statut = 'en_stock'"),
        "a_ranger": un("SELECT COUNT(*) FROM pieces WHERE statut = 'en_stock' AND bac_id IS NULL"),
        "bacs": un("SELECT COUNT(*) FROM bacs"),
        "ebay_en_ligne": un("SELECT COUNT(*) FROM ebay_annonces WHERE statut = 'en_ligne'") + un(
            "SELECT COUNT(*) FROM annonces a WHERE a.statut = 'publiee'"
            " AND NOT EXISTS (SELECT 1 FROM ebay_annonces e WHERE e.item_id = a.annonce_id)"),
        "ventes_a_expedier": un("SELECT COUNT(*) FROM ebay_ventes WHERE statut_envoi = 'a_expedier' AND annulee = 0"),
        "ebay_brouillons": un("SELECT COUNT(*) FROM annonces WHERE statut IN ('brouillon', 'erreur')"),
        "ebay_a_vendre": un(
            "SELECT COUNT(*) FROM pieces p LEFT JOIN annonces a ON a.piece_id = p.id"
            " WHERE p.statut = 'en_stock' AND (a.id IS NULL OR a.statut <> 'publiee')"
        ),
    }


def rechercher(conn, q: str) -> dict:
    motif = f"%{(q or '').strip()}%"
    return {
        "lots": conn.execute(
            "SELECT * FROM lots WHERE code LIKE ? OR fournisseur LIKE ? OR reference LIKE ? ORDER BY id DESC LIMIT 50",
            (motif, motif, motif),
        ).fetchall(),
        "macs": conn.execute(
            "SELECT m.*, l.code AS lot_code FROM macs m JOIN lots l ON l.id = m.lot_id"
            " WHERE m.code LIKE ? OR m.numero_serie LIKE ? OR m.modele LIKE ? ORDER BY m.id DESC LIMIT 50",
            (motif, motif, motif),
        ).fetchall(),
        "pieces": conn.execute(
            SQL_PIECE + " WHERE p.code LIKE ? OR p.description LIKE ? OR m.modele LIKE ? ORDER BY p.id DESC LIMIT 100",
            (motif, motif, motif),
        ).fetchall(),
    }
