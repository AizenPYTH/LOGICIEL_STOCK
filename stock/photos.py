"""Photos : d'une pièce (défaut particulier), d'un produit (le groupe), d'un point de diagnostic,
ou de la photothèque (un type de pièce pour un modèle, une couleur, un grade).

Pour une annonce, on prend dans l'ordre : photos du produit, sinon photothèque (même modèle,
couleur et grade, puis tout grade), sinon photos d'une des pièces du groupe.
Une pièce avec un défaut particulier forme son propre produit : ses photos lui restent.
"""

from __future__ import annotations

from datetime import datetime

TAILLE_MAX = 15 * 1024 * 1024


def _maintenant() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def nom_fichier(prefixe: str, numero: int) -> str:
    return f"{prefixe}_{datetime.now():%Y%m%d%H%M%S%f}_{numero}.jpg"


def jpeg_valide(contenu: bytes) -> bool:
    return len(contenu) <= TAILLE_MAX and contenu.startswith(b"\xff\xd8\xff")


def ajouter(conn, fichier: str, piece_id=None, produit_id=None, mac_id=None, point_id=None,
            lib_categorie_id=None, lib_reference=None, lib_couleur=None, lib_grade=None, legende=None) -> int:
    if piece_id:
        filtre, valeur = "piece_id = ?", piece_id
    elif produit_id:
        filtre, valeur = "produit_id = ?", produit_id
    elif mac_id:
        filtre, valeur = "mac_id = ?", mac_id
    else:
        filtre, valeur = "lib_categorie_id = ?", lib_categorie_id
    ordre = conn.execute(f"SELECT COALESCE(MAX(ordre), 0) + 1 FROM photos WHERE {filtre}", (valeur,)).fetchone()[0]
    return conn.execute(
        "INSERT INTO photos (piece_id, produit_id, mac_id, point_id, lib_categorie_id, lib_reference, lib_couleur, lib_grade,"
        " fichier, ordre, legende, ajoute_le) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (piece_id, produit_id, mac_id, point_id, lib_categorie_id, lib_reference, lib_couleur, lib_grade, fichier, ordre,
         legende, _maintenant())).lastrowid


def de_piece(conn, piece_id):
    return conn.execute("SELECT * FROM photos WHERE piece_id = ? ORDER BY ordre, id", (piece_id,)).fetchall()


def de_produit(conn, produit_id):
    return conn.execute("SELECT * FROM photos WHERE produit_id = ? ORDER BY ordre, id", (produit_id,)).fetchall()


def du_mac(conn, mac_id, point_id=None):
    if point_id:
        return conn.execute("SELECT * FROM photos WHERE mac_id = ? AND point_id = ? ORDER BY ordre, id",
                            (mac_id, point_id)).fetchall()
    return conn.execute("SELECT ph.*, pt.nom AS point FROM photos ph LEFT JOIN points_diagnostic pt ON pt.id = ph.point_id"
                        " WHERE ph.mac_id = ? ORDER BY pt.ordre, ph.ordre, ph.id", (mac_id,)).fetchall()


def bibliotheque(conn, categorie_id, reference=None, couleur=None, grade=None):
    return conn.execute(
        "SELECT * FROM photos WHERE lib_categorie_id = ? AND lib_reference IS ? AND lib_couleur IS ? AND lib_grade IS ?"
        " ORDER BY ordre, id", (categorie_id, reference, couleur, grade)).fetchall()


def pour_produit(conn, produit) -> tuple[list, str]:
    """Photos à utiliser pour ce produit et leur provenance."""
    propres = de_produit(conn, produit["id"])
    if propres:
        return propres, "produit"
    for grade in (produit["grade"], None):
        for couleur in (produit["couleur"], None):
            lib = bibliotheque(conn, produit["categorie_id"], produit["reference"], couleur, grade)
            if lib:
                return lib, "photothèque"
    pieces = conn.execute(
        "SELECT ph.* FROM photos ph JOIN pieces p ON p.id = ph.piece_id WHERE p.groupe_id = ?"
        " ORDER BY p.id, ph.ordre, ph.id", (produit["groupe_id"],)).fetchall()
    if pieces:
        premiere = pieces[0]["piece_id"]
        return [ph for ph in pieces if ph["piece_id"] == premiere], "pièce"
    return [], ""


def appliquer_au_produit(conn, piece_id: int, produit_id: int) -> int:
    """« Une photo pour tout le groupe » : copie les photos d'une pièce sur son produit."""
    n = 0
    for ph in de_piece(conn, piece_id):
        if not conn.execute("SELECT 1 FROM photos WHERE produit_id = ? AND fichier = ?", (produit_id, ph["fichier"])).fetchone():
            ajouter(conn, ph["fichier"], produit_id=produit_id)
            n += 1
    return n


def supprimer(conn, photo_id: int):
    """Retire la photo ; renvoie le fichier s'il n'est plus utilisé ailleurs (à effacer du disque)."""
    ph = conn.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
    if not ph:
        return None, None
    conn.execute("DELETE FROM photos WHERE id = ?", (photo_id,))
    encore = conn.execute("SELECT 1 FROM photos WHERE fichier = ?", (ph["fichier"],)).fetchone()
    return ph, (None if encore else ph["fichier"])
