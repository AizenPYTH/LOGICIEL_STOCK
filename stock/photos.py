"""Photos : d'une pièce (défaut particulier), d'un produit (le groupe), d'un point de diagnostic,
ou de la photothèque (un type de pièce pour un modèle, une couleur, un grade).

Règle : une photo n'est jamais partagée AUTOMATIQUEMENT entre deux produits dont les
caractéristiques ou l'état diffèrent. Pour une annonce, on prend dans l'ordre :
1. les photos du produit ;
2. un jeu de la photothèque dont CHAQUE caractéristique est celle du produit (type, référence,
   couleur, clavier, contenu, configuration, grade, origine) — jamais pour une pièce à défaut ;
3. les photos d'une pièce du groupe (pièces identiques par construction).
Tout le reste (produit voisin, jeu « tous grades »…) n'est que PROPOSÉ, avec ses différences,
et appliqué seulement par un clic ; une différence d'état ou d'aspect (grade, origine, couleur,
clavier) l'interdit.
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


# Une photo prise à l'appareil fait 4:3 ou 16:9 (rapport 1,33 à 1,78). Une capture d'écran
# de téléphone est bien plus allongée (19,5:9 sur iPhone, 20:9 sur Android : 2,1 à 2,2).
RAPPORT_CAPTURE = 1.9
ALERTE_CAPTURE = "ressemble à une capture d'écran de téléphone"


def ressemble_capture(source) -> bool:
    """Vrai si l'image (chemin ou octets) est en hauteur et très allongée, comme une capture d'écran."""
    try:
        from io import BytesIO
        from PIL import Image
        with Image.open(BytesIO(source) if isinstance(source, (bytes, bytearray)) else source) as image:
            largeur, hauteur = image.size
    except Exception:  # noqa: BLE001 — image illisible : on ne signale rien de plus
        return False
    return largeur > 0 and hauteur / largeur >= RAPPORT_CAPTURE


def captures(liste, dossier) -> set[int]:
    """Identifiants des photos de la liste qui ressemblent à des captures d'écran."""
    from pathlib import Path
    return {ph["id"] for ph in liste if ressemble_capture(Path(dossier) / ph["fichier"])}


def ajouter(conn, fichier: str, piece_id=None, produit_id=None, mac_id=None, point_id=None,
            lib_categorie_id=None, lib_reference=None, lib_couleur=None, lib_grade=None, legende=None,
            lib_cle=None, url_ebay=None) -> int:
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
        " fichier, ordre, legende, ajoute_le, lib_cle, url_ebay) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (piece_id, produit_id, mac_id, point_id, lib_categorie_id, lib_reference, lib_couleur, lib_grade, fichier, ordre,
         legende, _maintenant(), lib_cle, url_ebay)).lastrowid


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


def bibliotheque(conn, categorie_id, reference=None, couleur=None, grade=None, cle=None):
    return conn.execute(
        "SELECT * FROM photos WHERE lib_categorie_id = ? AND lib_reference IS ? AND lib_couleur IS ? AND lib_grade IS ?"
        " AND lib_cle IS ? ORDER BY ordre, id", (categorie_id, reference, couleur, grade, cle)).fetchall()


# --------------------------------------------------------------------------
# Signatures : ce qui doit être identique pour partager des photos
# --------------------------------------------------------------------------

# Différence qui se voit ou qui change l'état annoncé : jamais de photos communes.
INTERDITS = {"type": "type de pièce", "reference": "référence du Mac", "grade": "grade", "origine": "origine",
             "couleur": "couleur", "clavier": "clavier", "unique": "pièce à défaut particulier"}
NOMS = {**INTERDITS, "annee": "année", "processeur": "processeur", "ram": "RAM", "ssd": "SSD", "contenu": "contenu"}
TOUS = "*"  # jeu de photothèque valable « tous grades / toutes couleurs » : jamais automatique


def signature(cle: str | None) -> dict:
    """« ECR|reference=A1466|couleur=Argent|grade=A|origine=inconnue » -> {type, reference, couleur, grade, origine}."""
    if not cle:
        return {}
    if cle.startswith("UNIQUE|"):
        return {"unique": cle[len("UNIQUE|"):]}
    morceaux = cle.split("|")
    sig = {"type": morceaux[0]}
    for m in morceaux[1:]:
        k, _, v = m.partition("=")
        sig[k] = v
    return sig


def signature_jeu(conn, ph) -> dict:
    """Signature d'un jeu de la photothèque : exacte s'il vient d'un produit, partielle s'il a été saisi à la main."""
    if ph["lib_cle"]:
        return signature(ph["lib_cle"])
    code = conn.execute("SELECT code FROM categories WHERE id = ?", (ph["lib_categorie_id"],)).fetchone()
    return {"type": code[0] if code else "?", "reference": ph["lib_reference"] or TOUS, "couleur": ph["lib_couleur"] or TOUS,
            "grade": ph["lib_grade"] or TOUS, "origine": "inconnue"}


def comparer(sig_produit: dict, sig_source: dict) -> dict:
    """{verdict: identique | a_confirmer | interdit, differences: [(nom, valeur produit, valeur source)]}.

    Seules comptent les caractéristiques qui distinguent ce type de pièce (celles de la signature du produit).
    """
    if "unique" in sig_produit or "unique" in sig_source:
        return {"verdict": "interdit", "differences": [("pièce à défaut particulier", "ses propres photos", "")]}
    differences, verdict = [], "identique"
    for k, v in sig_produit.items():
        autre = sig_source.get(k)
        if autre == v and v != "?":
            continue
        nom = NOMS.get(k, k)
        if autre is None or autre == TOUS:
            differences.append((nom, v, "non précisé" if autre is None else "tous"))
            verdict = "a_confirmer" if verdict == "identique" else verdict
        elif v == "?" or autre == "?":
            differences.append((nom, "inconnu" if v == "?" else v, "inconnu" if autre == "?" else autre))
            verdict = "interdit" if k in INTERDITS else ("a_confirmer" if verdict == "identique" else verdict)
        else:
            differences.append((nom, v, autre))
            verdict = "interdit" if k in INTERDITS else ("a_confirmer" if verdict == "identique" else verdict)
    return {"verdict": verdict, "differences": differences}


def _jeux_photothequee(conn, categorie_id):
    """Jeux de la photothèque d'un type de pièce : [(première photo, photos)]."""
    jeux: dict = {}
    for ph in conn.execute("SELECT * FROM photos WHERE lib_categorie_id = ? ORDER BY ordre, id", (categorie_id,)):
        cle = (ph["lib_reference"], ph["lib_couleur"], ph["lib_grade"], ph["lib_cle"])
        jeux.setdefault(cle, []).append(ph)
    return list(jeux.values())


def pour_produit(conn, produit) -> tuple[list, str]:
    """Photos à utiliser pour ce produit et leur provenance (voir la règle en tête de fichier)."""
    propres = de_produit(conn, produit["id"])
    if propres:
        return propres, "produit"
    sig = signature(produit["cle"]) if "cle" in produit.keys() else {}  # noqa: SIM118 - sqlite3.Row
    if sig and "unique" not in sig:
        for jeu in _jeux_photothequee(conn, produit["categorie_id"]):
            if comparer(sig, signature_jeu(conn, jeu[0]))["verdict"] == "identique":
                return jeu, "photothèque"
    pieces = conn.execute(
        "SELECT ph.* FROM photos ph JOIN pieces p ON p.id = ph.piece_id WHERE p.groupe_id = ?"
        " ORDER BY p.id, ph.ordre, ph.id", (produit["groupe_id"],)).fetchall()
    if pieces:
        premiere = pieces[0]["piece_id"]
        return [ph for ph in pieces if ph["piece_id"] == premiere], "pièce"
    return [], ""


def propositions(conn, produit, limite: int = 12) -> list[dict]:
    """Photos d'ailleurs qui pourraient servir, avec leurs différences : jamais appliquées sans un clic.

    Sources : autres produits du même type et de la même référence qui ont leurs photos, jeux de la
    photothèque, et pour une pièce à défaut les photos du diagnostic de son Mac (la même pièce physique).
    """
    sig = signature(produit["cle"])
    resultat = []
    if "unique" in sig:
        piece = conn.execute("SELECT p.mac_id, c.code FROM pieces p JOIN categories c ON c.id = p.categorie_id"
                             " WHERE p.groupe_id = ? LIMIT 1", (produit["groupe_id"],)).fetchone()
        if piece:
            points = [r["id"] for r in conn.execute("SELECT id, pieces FROM points_diagnostic")
                      if piece["code"] in (r["pieces"] or "").split(",")]
            for point_id in points:
                liste = du_mac(conn, piece["mac_id"], point_id)
                if liste:
                    resultat.append({"source": "diagnostic", "id": f"{piece['mac_id']}-{point_id}", "photos": liste,
                                     "nom": "Photos du diagnostic de cette pièce", "verdict": "identique",
                                     "differences": [], "detail": "prises avant démontage, sur la même pièce"})
        return resultat
    voisins = conn.execute(
        "SELECT pr.id, pr.code, g.cle, g.libelle FROM produits pr JOIN groupes g ON g.id = pr.groupe_id"
        " WHERE g.categorie_id = ? AND g.reference IS ? AND pr.id != ?"
        " AND EXISTS (SELECT 1 FROM photos ph WHERE ph.produit_id = pr.id) ORDER BY pr.id DESC LIMIT 60",
        (produit["categorie_id"], produit["reference"], produit["id"])).fetchall()
    for v in voisins:
        c = comparer(sig, signature(v["cle"]))
        resultat.append({"source": "produit", "id": v["code"], "photos": de_produit(conn, v["id"]),
                         "nom": f"{v['code']} — {v['libelle']}", **c})
    for jeu in _jeux_photothequee(conn, produit["categorie_id"]):
        ph = jeu[0]
        if ph["lib_reference"] not in (None, produit["reference"]):
            continue
        c = comparer(sig, signature_jeu(conn, ph))
        nom = "Photothèque — " + " · ".join(x for x in (ph["lib_reference"] or "toutes références", ph["lib_couleur"]
                                                        or "toutes couleurs", f"grade {ph['lib_grade']}" if ph["lib_grade"]
                                                        else "tous grades") if x)
        resultat.append({"source": "photothèque", "id": str(ph["id"]), "photos": jeu, "nom": nom, **c})
    ordre = {"identique": 0, "a_confirmer": 1, "interdit": 2}
    resultat.sort(key=lambda x: (ordre[x["verdict"]], len(x["differences"])))
    return resultat[:limite]


def reprendre(conn, produit, source: str, source_id: str, confirme: bool = False) -> int:
    """Copie (par référence, sans dupliquer les fichiers) les photos d'une proposition sur le produit."""
    from .services import ErreurMetier
    choix = next((x for x in propositions(conn, produit, limite=1000)
                  if x["source"] == source and x["id"] == source_id), None)
    if not choix:
        raise ErreurMetier("Ces photos ne sont plus disponibles pour ce produit.")
    if choix["verdict"] == "interdit":
        raise ErreurMetier("Photos refusées : le produit diffère par "
                           + ", ".join(f"{n} ({a} / {b})" for n, a, b in choix["differences"]) + ".")
    if choix["verdict"] == "a_confirmer" and not confirme:
        raise ErreurMetier("Confirmez d'abord : ces photos ne montrent pas forcément la même pièce ("
                           + ", ".join(n for n, _, _ in choix["differences"]) + ").")
    n = 0
    for ph in choix["photos"]:
        if not conn.execute("SELECT 1 FROM photos WHERE produit_id = ? AND fichier = ?", (produit["id"], ph["fichier"])).fetchone():
            ajouter(conn, ph["fichier"], produit_id=produit["id"], url_ebay=ph["url_ebay"])
            n += 1
    return n


def verser_a_la_phototheque(conn, produit) -> int:
    """Photos du produit -> photothèque, avec sa signature exacte (servent aux produits strictement identiques)."""
    if str(produit["cle"]).startswith("UNIQUE|"):
        from .services import ErreurMetier
        raise ErreurMetier("Photos d'une pièce à défaut particulier : elles ne montrent qu'elle, pas de photothèque.")
    n = 0
    for ph in de_produit(conn, produit["id"]):
        if conn.execute("SELECT 1 FROM photos WHERE lib_cle = ? AND fichier = ?", (produit["cle"], ph["fichier"])).fetchone():
            continue
        ajouter(conn, ph["fichier"], lib_categorie_id=produit["categorie_id"], lib_reference=produit["reference"],
                lib_couleur=produit["couleur"], lib_grade=produit["grade"], lib_cle=produit["cle"], url_ebay=ph["url_ebay"])
        n += 1
    return n


def manquantes(conn) -> list[dict]:
    """Produits à vendre (pièces disponibles ou annonce préparée) qui n'ont aucune photo utilisable."""
    from . import produits as produits_mod
    lignes = conn.execute(produits_mod.SQL_PRODUIT + " WHERE (SELECT COUNT(*) FROM pieces p WHERE p.groupe_id = g.id"
                          " AND p.statut IN ('en_stock', 'reservee')) > 0 OR a.statut IN ('brouillon', 'erreur')"
                          " ORDER BY c.ordre, g.reference, g.libelle").fetchall()
    resultat = []
    for pr in lignes:
        if pour_produit(conn, pr)[0]:
            continue
        props = propositions(conn, pr)
        resultat.append({"pr": pr, "unique": str(pr["cle"]).startswith("UNIQUE|"),
                         "identique": next((x for x in props if x["verdict"] == "identique"), None),
                         "a_confirmer": sum(1 for x in props if x["verdict"] == "a_confirmer")})
    return resultat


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


def tourner(conn, photo_id: int, dossier) -> str | None:
    """Tourne la photo d'un quart de tour vers la droite. Le fichier est réécrit sous un nouveau nom (le navigateur
    et eBay reprennent la nouvelle version) ; toutes les fiches qui partagent ce fichier suivent."""
    from pathlib import Path
    from PIL import Image, ImageOps
    ph = conn.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
    if not ph:
        return None
    ancien = Path(dossier) / ph["fichier"]
    base = Path(ph["fichier"]).stem.split("_t")[0]
    nouveau_nom = f"{base}_t{datetime.now().strftime('%Y%m%d%H%M%S%f')}.jpg"
    with Image.open(ancien) as image:
        image = ImageOps.exif_transpose(image).convert("RGB").rotate(-90, expand=True)
        image.save(Path(dossier) / nouveau_nom, "JPEG", quality=92)
    conn.execute("UPDATE photos SET fichier = ?, url_ebay = NULL WHERE fichier = ?", (nouveau_nom, ph["fichier"]))
    return str(ancien)
