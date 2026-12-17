"""Mode démonstration : un jeu de données fictif, entièrement séparé des vraies données.

Garanties :
- dossier à part (« donnees-DEMO » à côté du dossier réel) : la vraie base n'est jamais ouverte ;
- la base elle-même porte la marque « mode_demo » : bannière permanente dans toutes les pages
  et « DÉMO » imprimé sur chaque étiquette ; une base réelle ne peut pas être ouverte en démonstration ;
- numérotation à part (LOT-9xx, MAC-9xx, P-9xxxxx, PR-9xxxx, BAC-…-9x) : rien ne ressemble au vrai stock ;
- eBay coupé : aucune requête ne part, rien ne peut être publié ni retiré ;
- « Réinitialiser » remet le jeu d'origine en un clic.

Les données sont fictives et le disent : fournisseur « DÉMO – Fournisseur fictif », photos dessinées
« PHOTO DE DÉMONSTRATION », ventes simulées (acheteurs « demo-acheteur-… »). La base Apple n'est pas touchée.
"""

from __future__ import annotations

import shutil
from datetime import date, timedelta
from pathlib import Path

from . import atelier, photos, produits, reception, rentabilite, services
from .services import ErreurMetier

PARAMETRE = "mode_demo"
SUFFIXE_DOSSIER = "-DEMO"
OPERATEUR = "Démo"
FOURNISSEUR = "DÉMO – Fournisseur fictif"
PORT_DEMO = 8775

# Numérotation à part : les codes de démonstration ne ressemblent jamais au vrai stock.
COMPTEURS = {"LOT": 900, "MAC": 900, "PIECE": 900000, "PRODUIT": 90000}
COMPTEUR_BACS = 90

# Tables vidées par « Réinitialiser » (dans cet ordre : les dépendances d'abord).
# Gardées : base Apple, types de pièces, points de diagnostic, fiches d'annonce, paramètres.
TABLES_DONNEES = [
    "controles_envoi", "ventes_pieces", "ebay_ventes", "ebay_annonces", "ebay_memoire", "annonces", "photos", "impressions",
    "historique", "frais_lots", "demontages", "diagnostics", "tests", "pieces", "produits", "groupes", "gabarits",
    "bacs", "macs", "imports", "documents", "lots", "fournisseurs", "compteurs",
]


class ErreurDemo(Exception):
    """Le dossier demandé pour la démonstration contient des données réelles."""


def dossier_demo(dossier_reel: Path) -> Path:
    """Le dossier de démonstration, à côté du dossier réel : …\\donnees-DEMO."""
    dossier_reel = Path(dossier_reel)
    if dossier_reel.name.endswith(SUFFIXE_DOSSIER):
        return dossier_reel
    return dossier_reel.parent / f"{dossier_reel.name}{SUFFIXE_DOSSIER}"


def est_demo(conn) -> bool:
    ligne = conn.execute("SELECT valeur FROM parametres WHERE cle = ?", (PARAMETRE,)).fetchone()
    return bool(ligne and ligne[0] == "1")


def a_des_donnees(conn) -> bool:
    return any(conn.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone() for t in ("lots", "macs", "pieces", "produits"))


def _lecture_seule(chemin: Path):
    import sqlite3
    return sqlite3.connect(f"{Path(chemin).resolve().as_uri()}?mode=ro", uri=True, timeout=5)


def verifier_dossier(chemin_db: Path) -> None:
    """Avant toute ouverture en écriture : refuse une base existante qui n'est pas celle de la démonstration
    et contient des données (lecture seule : la base réelle n'est pas modifiée d'un octet)."""
    import sqlite3
    chemin = Path(chemin_db)
    if not chemin.exists() or chemin.stat().st_size == 0:
        return
    try:
        source = _lecture_seule(chemin)
        try:
            if est_demo(source) or not a_des_donnees(source):
                return
        finally:
            source.close()
    except sqlite3.Error:
        pass  # illisible ou ancienne structure : on ne prend aucun risque
    raise ErreurDemo(
        f"Le dossier {chemin.parent} contient des données réelles : le mode démonstration refuse de l'utiliser. "
        f"Il travaille toujours dans un dossier à part, terminé par « {SUFFIXE_DOSSIER} ».")


PREFIXES_IMPRESSION = ("dymo_", "etiquette_", "imprimante_", "impression_")


def reglages_impression(chemin_db_reel: Path) -> dict:
    """Réglages d'imprimante de la vraie base, lus en lecture seule (rien n'y est écrit),
    pour que les étiquettes de démonstration sortent au même format. Vide si illisible."""
    import sqlite3
    chemin = Path(chemin_db_reel)
    if not chemin.exists():
        return {}
    try:
        source = _lecture_seule(chemin)
        try:
            lignes = source.execute("SELECT cle, valeur FROM parametres").fetchall()
        finally:
            source.close()
    except sqlite3.Error:
        return {}
    return {cle: valeur for cle, valeur in lignes if cle.startswith(PREFIXES_IMPRESSION)}


def preparer(conn, dossier: Path, reglages: dict | None = None) -> bool:
    """Ouvre (ou crée) la base de démonstration. Refuse une base réelle. Renvoie vrai si le jeu a été créé.
    reglages : réglages d'imprimante repris de la vraie base à la création (impression automatique coupée)."""
    if not est_demo(conn):
        if a_des_donnees(conn):
            raise ErreurDemo(
                f"Le dossier {dossier} contient des données réelles : le mode démonstration refuse de l'utiliser. "
                f"Il travaille toujours dans un dossier à part, terminé par « {SUFFIXE_DOSSIER} ».")
        valeurs = {**(reglages or {}), "impression_auto": "0", PARAMETRE: "1"}
        conn.executemany("INSERT INTO parametres (cle, valeur) VALUES (?, ?)"
                         " ON CONFLICT(cle) DO UPDATE SET valeur = excluded.valeur", list(valeurs.items()))
        remplir(conn, Path(dossier) / "photos")
        conn.commit()
        return True
    return False


def reinitialiser(conn, dossier_photos: Path) -> None:
    """Efface toutes les données de démonstration et recrée le jeu d'origine."""
    if not est_demo(conn):
        raise ErreurMetier("Réinitialisation refusée : ce n'est pas la base de démonstration.")
    for table in TABLES_DONNEES:
        conn.execute(f"DELETE FROM {table}")
    marques = ",".join("?" * len(TABLES_DONNEES))
    conn.execute(f"DELETE FROM sqlite_sequence WHERE name IN ({marques})", TABLES_DONNEES)
    if Path(dossier_photos).exists():
        shutil.rmtree(dossier_photos, ignore_errors=True)
    remplir(conn, dossier_photos)


# --------------------------------------------------------------------------
# Le jeu de démonstration
# --------------------------------------------------------------------------

def _jour(decalage: int) -> str:
    return (date.today() - timedelta(days=decalage)).isoformat()


def _compteurs(conn) -> None:
    for nom, valeur in COMPTEURS.items():
        conn.execute("INSERT INTO compteurs (nom, valeur) VALUES (?, ?) ON CONFLICT(nom) DO UPDATE SET valeur ="
                     " MAX(valeur, excluded.valeur)", (nom, valeur))
    for (code,) in conn.execute("SELECT code FROM categories").fetchall():
        conn.execute("INSERT INTO compteurs (nom, valeur) VALUES (?, ?) ON CONFLICT(nom) DO UPDATE SET valeur ="
                     " MAX(valeur, excluded.valeur)", (f"BAC-{code}", COMPTEUR_BACS))
    conn.execute("INSERT INTO compteurs (nom, valeur) VALUES ('BAC-MIX', ?) ON CONFLICT(nom) DO UPDATE SET valeur ="
                 " MAX(valeur, excluded.valeur)", (COMPTEUR_BACS,))


def _recevoir(conn, texte: str, jours: int, prix: str | None, quantite: int, reference: str, choisir_annee: bool) -> tuple:
    code = services.creer_lot(conn, OPERATEUR, FOURNISSEUR, _jour(jours), quantite=str(quantite), reference=reference,
                              notes="Palette fictive du mode démonstration.", prix_achat=prix)
    lot = services.lot_par_code(conn, code)
    imp = reception.creer_import(conn, lot, "saisie", reception.lire_texte(conn, texte))
    _, lignes = reception.lire_import(conn, imp)
    if choisir_annee:
        for x in lignes:
            if not x.get("modele_id") and x.get("modeles_possibles"):
                x["modele_id"] = x["modeles_possibles"][-1]["id"]
    macs = reception.valider_import(conn, OPERATEUR, lot, imp, lignes)
    return lot, [services.mac_par_code(conn, m) for m in macs]


def _premiere_option(texte) -> int | None:
    for morceau in str(texte or "").split(","):
        if morceau.strip().isdigit():
            return int(morceau)
    return None


def _diagnostiquer(conn, mac, defaut: tuple[str, str] | None = None) -> None:
    """Tous les points testés « ok », sauf le défaut indiqué (type de pièce, commentaire)."""
    from . import apple
    modele = apple.modele(conn, mac["modele_id"])
    infos = {}
    if modele:
        infos = {"ram_go": _premiere_option(modele["ram_options"]), "ssd_go": _premiere_option(modele["ssd_options"])}
    etats = {}
    for pt in conn.execute("SELECT id, pieces FROM points_diagnostic ORDER BY ordre"):
        pieces = [x.strip() for x in (pt["pieces"] or "").split(",")]
        if defaut and defaut[0] in pieces:
            etats[pt["id"]] = ("defectueux", defaut[1])
        else:
            etats[pt["id"]] = ("ok", None)
    atelier.enregistrer_diagnostic(conn, OPERATEUR, mac, etats, {k: v for k, v in infos.items() if v} or None)


def _demonter(conn, mac, grade: str) -> list[str]:
    mac = services.mac_par_code(conn, mac["code"])
    decisions = {}
    for ligne in atelier.plan_demontage(conn, mac):
        decisions[ligne["id"]] = {"decision": ligne["decision"],
                                  "grade": ligne["grade"] if ligne["grade"] == "HS" else grade,
                                  "origine": "inconnue", "quantite": ligne["quantite"]}
    return atelier.appliquer_demontage(conn, OPERATEUR, mac, decisions, imprimer=False)["crees"]


def _photo(dossier: Path, nom: str, titre: str, sous_titre: str) -> None:
    from PIL import Image, ImageDraw

    from .etiquettes import _police
    img = Image.new("RGB", (900, 900), (238, 240, 244))
    dessin = ImageDraw.Draw(img)
    dessin.rounded_rectangle((110, 230, 790, 640), 36, fill=(64, 70, 86))
    dessin.rounded_rectangle((150, 270, 750, 600), 18, fill=(92, 100, 120))
    dessin.rectangle((0, 0, 900, 110), fill=(214, 64, 69))
    dessin.text((450, 56), "PHOTO DE DÉMONSTRATION", font=_police("DejaVuSans-Bold.ttf", 46), fill="white", anchor="mm")
    dessin.text((450, 420), titre[:28], font=_police("DejaVuSans-Bold.ttf", 52), fill="white", anchor="mm")
    dessin.text((450, 760), sous_titre[:44], font=_police("DejaVuSans.ttf", 30), fill=(60, 64, 76), anchor="mm")
    dessin.text((450, 820), "Donnée fictive — pas une vraie pièce", font=_police("DejaVuSans.ttf", 26),
                fill=(140, 144, 156), anchor="mm")
    dossier.mkdir(parents=True, exist_ok=True)
    img.save(dossier / nom, "JPEG", quality=85)


def _commande(numero: int, jours: int, lignes: list[tuple[str, int, str]], frais: str | None) -> dict:
    commande = {
        "orderId": f"DEMO-{numero:05d}", "orderFulfillmentStatus": "NOT_STARTED", "orderPaymentStatus": "PAID",
        "buyer": {"username": f"demo-acheteur-{numero}"},
        "creationDate": f"{_jour(jours)}T10:00:00.000Z",
        "lineItems": [{"lineItemId": f"DEMO-{numero}-{i}", "sku": sku, "title": f"(démo) {sku}", "quantity": q,
                       "total": {"value": total, "currency": "EUR"}}
                      for i, (sku, q, total) in enumerate(lignes, 1)],
    }
    if frais:
        commande["totalMarketplaceFee"] = {"value": frais, "currency": "EUR"}
    return commande


def remplir(conn, dossier_photos: Path) -> dict:
    """Crée le jeu de démonstration complet : deux palettes, Mac diagnostiqués et démontés, bacs,
    produits avec brouillons d'annonce, photos dessinées, ventes simulées, frais de palette."""
    from .ebay import produits_ebay, synchro

    dossier_photos = Path(dossier_photos)
    _compteurs(conn)
    cat = {r["code"]: r for r in conn.execute("SELECT * FROM categories")}

    # Palette 1 : reçue il y a un mois, entièrement traitée.
    lot1, macs1 = _recevoir(conn, "4 A1466 Argent\n2 A1708 Gris sidéral\n2 A2337 Or", 30, "1450", 8,
                            "DEMO-PAL-1", choisir_annee=True)
    rentabilite.ajouter_frais(conn, OPERATEUR, lot1, "transport", "Livraison de la palette (démo)", "120", _jour(30))
    defauts = {1: ("ECR", "Dalle fissurée (démo)"), 6: ("BAT", "Batterie gonflée (démo)")}
    for i, mac in enumerate(macs1):
        _diagnostiquer(conn, mac, defauts.get(i))
    for i, mac in enumerate(macs1[:7]):  # le dernier Mac attend son démontage
        _demonter(conn, mac, "A" if i % 3 == 0 else "B")

    # Palette 2 : reçue il y a trois jours, Mac à diagnostiquer (l'année reste à préciser au diagnostic).
    _recevoir(conn, "2 A1932 Gris sidéral\n2 A2338 Argent", 3, "980", 4, "DEMO-PAL-2", choisir_annee=False)

    # Bacs : écrans, batteries, cartes mères, top cases ; on range tout sauf quelques pièces « à ranger ».
    bacs = {}
    for i, code in enumerate(("ECR", "BAT", "CM", "TC")):
        if code in cat:
            bacs[code] = services.creer_bac(conn, OPERATEUR, cat[code]["id"], emplacement=f"Étagère démo {i + 1}",
                                            zone="DÉMO")
    a_ranger = 0
    for p in conn.execute("SELECT p.code, c.code AS cat FROM pieces p JOIN categories c ON c.id = p.categorie_id"
                          " WHERE p.statut = 'en_stock' AND p.bac_id IS NULL ORDER BY p.id").fetchall():
        if p["cat"] in bacs:
            if p["cat"] == "BAT" and a_ranger < 2:
                a_ranger += 1
                continue
            services.ranger(conn, OPERATEUR, p["code"], bacs[p["cat"]])

    # Produits : brouillons d'annonce, prix fictifs sur une partie, photos dessinées sur une autre.
    codes = [r["code"] for r in conn.execute("SELECT code FROM produits ORDER BY id")]
    produits_ebay.preparer(conn, OPERATEUR, codes)
    prix = {"ECR": "89,00", "CM": "119,00", "TC": "69,00", "BAT": "34,90", "CLA": "29,90", "TRK": "24,90"}
    for i, code in enumerate(codes):
        pr = produits.produit_par_code(conn, code)
        categorie = pr["categorie_code"]
        if i % 2 == 0:
            nom = f"{code}_demo.jpg"
            _photo(dossier_photos, nom, code, pr["libelle"] or "")
            photos.ajouter(conn, nom, produit_id=pr["id"], legende="Photo de démonstration")
        if i < 10 and categorie in prix:
            produits_ebay.enregistrer(conn, OPERATEUR, pr, {**produits_ebay.brouillon(conn, pr), "prix": prix[categorie]})

    # Ventes simulées (aucune n'existe sur eBay), au prix des brouillons : pièces réservées, à préparer au Zebra.
    vendables = [(r["code"], f"{float(r['prix']):.2f}") for r in conn.execute(
        "SELECT pr.code, a.prix FROM produits pr JOIN annonces a ON a.produit_id = pr.id"
        " JOIN pieces p ON p.groupe_id = pr.groupe_id WHERE p.statut = 'en_stock' AND CAST(a.prix AS REAL) > 0"
        " GROUP BY pr.id HAVING COUNT(p.id) >= 1 ORDER BY pr.id")]
    ventes = 0
    if len(vendables) >= 3:
        (a, prix_a), (b, prix_b), (c, prix_c) = vendables[:3]
        synchro.traiter_commande(conn, _commande(1, 12, [(a, 1, prix_a)], f"{float(prix_a) * 0.13:.2f}"))
        synchro.traiter_commande(conn, _commande(2, 5, [(b, 1, prix_b), (c, 1, prix_c)],
                                                 f"{(float(prix_b) + float(prix_c)) * 0.13:.2f}"))
        synchro.traiter_commande(conn, _commande(3, 1, [(c, 1, prix_c)], None))  # frais pas encore connus
        ventes = 3
        # La première commande est déjà préparée (pièce scannée au Zebra) : elle sort du stock.
        for (code,) in conn.execute("SELECT p.code FROM ventes_pieces vp JOIN pieces p ON p.id = vp.piece_id"
                                    " WHERE vp.commande_id = 'DEMO-00001' AND vp.statut = 'reservee'").fetchall():
            produits_ebay.preparer_piece(conn, OPERATEUR, code)
    services.journaliser(conn, OPERATEUR, "DÉMO", "Jeu de démonstration créé",
                         "Données fictives : deux palettes, Mac, pièces, bacs, annonces en brouillon, ventes simulées.")
    return {"lots": 2, "macs": len(macs1) + 4, "produits": len(codes), "ventes": ventes}
