"""Évolutions de la base, appliquées au démarrage sans perdre les données existantes.

La version de la base est rangée dans « PRAGMA user_version ». Chaque migration
ajoute des colonnes ou des tables ; quand SQLite ne permet pas de modifier une
table (colonne devenue facultative), la table est reconstruite et ses lignes
recopiées à l'identique.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime

VERSION = 19

# Nomenclature des pièces MacBook : code, nom, parent (ensemble qui la contient),
# rôle, attributs qui distinguent deux pièces commercialement différentes,
# nom utilisé dans les titres d'annonces.
NOMENCLATURE = [
    # code, nom, parent, rôle, attributs, nom pour les titres
    ("ECR", "Écran complet", None, "ensemble", "reference,couleur", "Écran LCD Complet"),
    ("DAL", "Dalle LCD", "ECR", "composant", "reference", "Dalle LCD"),
    ("CAM", "Caméra FaceTime", "ECR", "composant", "reference", "Caméra FaceTime"),
    ("NAPE", "Nappe écran", "ECR", "composant", "reference", "Nappe Écran"),
    ("CHA", "Charnières", "ECR", "composant", "reference,couleur", "Charnières"),
    ("ANT", "Antennes Wi-Fi", "ECR", "composant", "reference", "Antennes Wi-Fi"),
    ("TC", "Top case", None, "ensemble", "reference,couleur,clavier,contenu", "Top Case"),
    ("CLA", "Clavier", "TC", "composant", "reference,clavier", "Clavier"),
    ("TRK", "Trackpad", "TC", "composant", "reference,couleur", "Trackpad"),
    ("HP", "Haut-parleurs", "TC", "composant", "reference", "Haut-parleurs"),
    ("BAT", "Batterie", "TC", "composant", "reference", "Batterie"),
    ("TB", "Touch Bar", "TC", "composant", "reference", "Touch Bar"),
    ("TID", "Touch ID", "TC", "composant", "reference", "Touch ID"),
    ("NAPT", "Nappe trackpad", "TC", "composant", "reference", "Nappe Trackpad"),
    ("NAPB", "Nappe batterie", "TC", "composant", "reference", "Nappe Batterie"),
    ("MIC", "Microphone", "TC", "composant", "reference", "Microphone"),
    ("CM", "Carte mère", None, "ensemble", "reference,annee,processeur,ram,ssd", "Carte Mère"),
    ("SSD", "SSD", "CM", "composant", "reference,ssd", "SSD"),
    ("RAM", "Mémoire RAM", "CM", "composant", "ram", "Mémoire RAM"),
    ("AIR", "Carte Wi-Fi / Bluetooth", "CM", "composant", "reference", "Carte Wi-Fi Bluetooth"),
    ("DISS", "Dissipateur", "CM", "composant", "reference", "Dissipateur"),
    ("VEN", "Ventilateur", None, "piece", "reference", "Ventilateur"),
    ("COQ", "Coque inférieure", None, "piece", "reference,couleur", "Coque Inférieure"),
    ("IO", "Carte I/O / ports", None, "piece", "reference", "Carte I/O"),
    ("DCIN", "Connecteur de charge", None, "piece", "reference", "Connecteur de Charge"),
    ("NAP", "Nappes / câbles", None, "piece", "reference", "Nappe"),
    ("ALI", "Chargeur", None, "accessoire", "reference", "Chargeur"),
    ("AUT", "Autre", None, "piece", "reference", "Pièce"),
]

# Points de diagnostic : code, nom, pièces concernées (un défaut ici = pièces non retenues d'office).
POINTS_DIAGNOSTIC = [
    ("ECRAN", "Écran", "ECR,DAL,NAPE"),
    ("CARTE_MERE", "Carte mère", "CM"),
    ("CLAVIER", "Clavier", "CLA"),
    ("TRACKPAD", "Trackpad", "TRK"),
    ("BATTERIE", "Batterie", "BAT"),
    ("VENTILATEUR", "Ventilateur", "VEN"),
    ("HAUT_PARLEURS", "Haut-parleurs", "HP"),
    ("WEBCAM", "Webcam", "CAM"),
    ("WIFI", "Wi-Fi / Bluetooth", "AIR,ANT"),
    ("CONNECTEURS", "Connecteurs internes / nappes", "NAP,NAPT,NAPB"),
    ("PORTS", "Ports (USB, charge, jack)", "IO,DCIN"),
    ("STOCKAGE", "Stockage (SSD)", "SSD"),
    ("TOUCH_BAR", "Touch Bar", "TB"),
    ("TOUCH_ID", "Touch ID", "TID"),
    ("MICRO", "Microphone", "MIC"),
]

# Ancienne catégorie (diagnostic v1) -> point de diagnostic
ANCIENS_TESTS = {"ECR": "ECRAN", "CM": "CARTE_MERE", "BAT": "BATTERIE", "CLA": "CLAVIER", "TRK": "TRACKPAD",
                 "SSD": "STOCKAGE", "HP": "HAUT_PARLEURS", "CAM": "WEBCAM", "VEN": "VENTILATEUR", "NAP": "CONNECTEURS"}


def _colonnes(conn, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _ajouter(conn, table: str, colonne: str, definition: str) -> None:
    if colonne not in _colonnes(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {colonne} {definition}")


def _maintenant() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def appliquer(conn: sqlite3.Connection) -> int:
    """Amène la base à la dernière version. Renvoie la version atteinte."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version < 2:
        _v2(conn)
        conn.execute("PRAGMA user_version = 2")
        conn.commit()
    if version < 3:
        _v3(conn)
        conn.execute("PRAGMA user_version = 3")
        conn.commit()
    if version < 4:
        _v4(conn)
        conn.execute("PRAGMA user_version = 4")
        conn.commit()
    if version < 5:
        _v5(conn)
        conn.execute("PRAGMA user_version = 5")
        conn.commit()
    if version < 6:
        _v6(conn)
        conn.execute("PRAGMA user_version = 6")
        conn.commit()
    if version < 7:
        _v7(conn)
        conn.execute("PRAGMA user_version = 7")
        conn.commit()
    if version < 8:
        _v8(conn)
        conn.execute("PRAGMA user_version = 8")
        conn.commit()
    if version < 9:
        _v9(conn)
        conn.execute("PRAGMA user_version = 9")
        conn.commit()
    if version < 10:
        _v10(conn)
        conn.execute("PRAGMA user_version = 10")
        conn.commit()
    if version < 11:
        _v11(conn)
        conn.execute("PRAGMA user_version = 11")
        conn.commit()
    if version < 12:
        _v12(conn)
        conn.execute("PRAGMA user_version = 12")
        conn.commit()
    if version < 13:
        _v13(conn)
        conn.execute("PRAGMA user_version = 13")
        conn.commit()
    if version < 14:
        _v14(conn)
        conn.execute("PRAGMA user_version = 14")
        conn.commit()
    if version < 15:
        _v15(conn)
        conn.execute("PRAGMA user_version = 15")
        conn.commit()
    if version < 16:
        _ajouter(conn, "annonces", "api", "TEXT")   # 'trading' : annonce suivie par son n° (SKU libre, partageable)
        conn.execute("PRAGMA user_version = 16")
        conn.commit()
    if version < 17:
        # Contrôle à la chaîne (écrans, top cases reçus seuls) : quand, par qui, défauts cochés.
        _ajouter(conn, "pieces", "controle_le", "TEXT")
        _ajouter(conn, "pieces", "controle_par", "TEXT")
        _ajouter(conn, "pieces", "defauts", "TEXT")   # codes séparés par des virgules (tache_petite,coque…)
        conn.execute("PRAGMA user_version = 17")
        conn.commit()
    if version < 18:
        # Numéro de la pièce dans son carton (R-01 17) : une annonce par pièce, SKU « R-01 17 ».
        _ajouter(conn, "pieces", "numero", "INTEGER")
        conn.execute("PRAGMA user_version = 18")
        conn.commit()
    if version < 19:
        _v19(conn)
        conn.execute("PRAGMA user_version = 19")
        conn.commit()
    _index_rapidite(conn)
    from . import apple
    apple.charger_reference(conn)  # base Apple : ajoute les nouveautés sans toucher aux modifications
    conn.commit()
    return VERSION


# --------------------------------------------------------------------------
# Version 2 : base Apple, nomenclature, diagnostic détaillé, démontage par ensembles,
# grades et origine, groupes et produits commerciaux, file d'impression.
# --------------------------------------------------------------------------

def _v2(conn: sqlite3.Connection) -> None:
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("BEGIN")
    try:
        _v2_tables(conn)
        _v2_nomenclature(conn)
        _v2_fournisseurs(conn)
        _v2_diagnostic(conn)
        _v2_reconstruire_photos(conn)
        _v2_reconstruire_annonces(conn)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
    erreurs = conn.execute("PRAGMA foreign_key_check").fetchall()
    if erreurs:
        raise RuntimeError(f"Migration : références incohérentes ({len(erreurs)}).")


def _v2_tables(conn) -> None:
    instructions = [
        """CREATE TABLE IF NOT EXISTS fournisseurs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, nom TEXT NOT NULL UNIQUE COLLATE NOCASE,
            contact TEXT, telephone TEXT, email TEXT, notes TEXT, cree_le TEXT NOT NULL)""",
        # Base Apple
        """CREATE TABLE IF NOT EXISTS apple_modeles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reference TEXT NOT NULL,             -- A1466 (numéro de modèle gravé sous le Mac)
            famille TEXT NOT NULL,               -- MacBook Air, MacBook Pro…
            pouces REAL, annee INTEGER, periode TEXT,
            nom_apple TEXT,                      -- MacBook Air (13-inch, 2017)
            identifiant TEXT,                    -- MacBookAir7,2
            ecran TEXT, ram_options TEXT, ram_soudee INTEGER NOT NULL DEFAULT 1,
            ssd_options TEXT, ssd_soude INTEGER NOT NULL DEFAULT 0,
            touch_bar INTEGER NOT NULL DEFAULT 0, touch_id INTEGER NOT NULL DEFAULT 0,
            wifi_carte INTEGER NOT NULL DEFAULT 0, ventilateur INTEGER NOT NULL DEFAULT 1,
            source TEXT, verifie INTEGER NOT NULL DEFAULT 0,
            origine TEXT NOT NULL DEFAULT 'reference',  -- reference (livrée) | utilisateur
            modifie INTEGER NOT NULL DEFAULT 0,         -- 1 : modifié à la main, jamais écrasé
            notes TEXT, maj_le TEXT,
            UNIQUE (reference, annee, periode))""",
        "CREATE INDEX IF NOT EXISTS idx_apple_modeles_ref ON apple_modeles(reference)",
        """CREATE TABLE IF NOT EXISTS apple_couleurs (
            modele_id INTEGER NOT NULL REFERENCES apple_modeles(id) ON DELETE CASCADE,
            couleur TEXT NOT NULL, PRIMARY KEY (modele_id, couleur))""",
        """CREATE TABLE IF NOT EXISTS apple_processeurs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            modele_id INTEGER NOT NULL REFERENCES apple_modeles(id) ON DELETE CASCADE,
            nom TEXT NOT NULL, frequence_ghz REAL, coeurs INTEGER, ordre INTEGER NOT NULL DEFAULT 0)""",
        """CREATE TABLE IF NOT EXISTS apple_cartes_meres (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            modele_id INTEGER NOT NULL REFERENCES apple_modeles(id) ON DELETE CASCADE,
            processeur_id INTEGER REFERENCES apple_processeurs(id) ON DELETE CASCADE,
            ram_go INTEGER, numero TEXT,         -- 820-xxxxx : à renseigner, jamais deviné
            note TEXT, UNIQUE (modele_id, processeur_id, ram_go))""",
        """CREATE TABLE IF NOT EXISTS apple_couleurs_noms (
            couleur TEXT PRIMARY KEY, anglais TEXT, alias TEXT)""",
        # Diagnostic détaillé
        """CREATE TABLE IF NOT EXISTS points_diagnostic (
            id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL UNIQUE, nom TEXT NOT NULL,
            pieces TEXT, ordre INTEGER NOT NULL DEFAULT 0, actif INTEGER NOT NULL DEFAULT 1)""",
        """CREATE TABLE IF NOT EXISTS diagnostics (
            mac_id INTEGER NOT NULL REFERENCES macs(id) ON DELETE CASCADE,
            point_id INTEGER NOT NULL REFERENCES points_diagnostic(id),
            etat TEXT NOT NULL,                  -- ok | defectueux | absent | non_teste
            commentaire TEXT, maj_le TEXT, maj_par TEXT,
            PRIMARY KEY (mac_id, point_id))""",
        # Démontage : une décision par type de pièce et par Mac
        """CREATE TABLE IF NOT EXISTS demontages (
            mac_id INTEGER NOT NULL REFERENCES macs(id) ON DELETE CASCADE,
            categorie_id INTEGER NOT NULL REFERENCES categories(id),
            decision TEXT NOT NULL,              -- vente | ensemble | interne | inutilisable | non_recupere | absent
            grade TEXT, origine TEXT, quantite INTEGER NOT NULL DEFAULT 1, note TEXT,
            maj_le TEXT, maj_par TEXT, PRIMARY KEY (mac_id, categorie_id))""",
        """CREATE TABLE IF NOT EXISTS gabarits (
            id INTEGER PRIMARY KEY AUTOINCREMENT, nom TEXT NOT NULL, reference TEXT,
            decisions TEXT NOT NULL, mac_source TEXT, cree_le TEXT NOT NULL, maj_le TEXT NOT NULL)""",
        # Groupes de pièces identiques et produits commerciaux
        """CREATE TABLE IF NOT EXISTS groupes (
            id INTEGER PRIMARY KEY AUTOINCREMENT, cle TEXT NOT NULL UNIQUE,
            categorie_id INTEGER NOT NULL REFERENCES categories(id),
            reference TEXT, couleur TEXT, grade TEXT, origine TEXT,
            attributs TEXT, libelle TEXT NOT NULL, cree_le TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS produits (
            id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL UNIQUE,   -- PR-00012 (SKU eBay)
            groupe_id INTEGER NOT NULL UNIQUE REFERENCES groupes(id),
            prix TEXT, notes TEXT, cree_le TEXT NOT NULL, maj_le TEXT NOT NULL)""",
        # Pièces attribuées à une vente eBay (plusieurs si quantité > 1)
        """CREATE TABLE IF NOT EXISTS ventes_pieces (
            commande_id TEXT NOT NULL, ligne_id TEXT NOT NULL,
            piece_id INTEGER NOT NULL REFERENCES pieces(id),
            statut TEXT NOT NULL DEFAULT 'reservee',    -- reservee | preparee
            maj_le TEXT NOT NULL, PRIMARY KEY (commande_id, ligne_id, piece_id))""",
        # Import des listes fournisseurs (analyse à valider avant création)
        """CREATE TABLE IF NOT EXISTS imports (
            id INTEGER PRIMARY KEY AUTOINCREMENT, lot_id INTEGER NOT NULL REFERENCES lots(id) ON DELETE CASCADE,
            source TEXT, lignes TEXT NOT NULL, statut TEXT NOT NULL DEFAULT 'a_valider',
            cree_le TEXT NOT NULL, valide_le TEXT)""",
        # Historique des prix d'annonce (prix de départ, baisses proposées et validées)
        """CREATE TABLE IF NOT EXISTS prix_historique (
            id INTEGER PRIMARY KEY AUTOINCREMENT, produit_id INTEGER NOT NULL REFERENCES produits(id) ON DELETE CASCADE,
            prix REAL NOT NULL, raison TEXT NOT NULL, le TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS idx_prix_historique ON prix_historique(produit_id, id)",
        # Assistant IA : dépense estimée par jour (limite réglable)
        """CREATE TABLE IF NOT EXISTS assistant_usage (
            jour TEXT PRIMARY KEY, cout REAL NOT NULL DEFAULT 0, demandes INTEGER NOT NULL DEFAULT 0)""",
        # File d'impression des étiquettes
        """CREATE TABLE IF NOT EXISTS impressions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT NOT NULL,                  -- identifiant imprimé (P-000245, BAC-…)
            rouleau TEXT,                        -- gauche | droit (DYMO Twin Turbo)
            statut TEXT NOT NULL DEFAULT 'en_attente',  -- en_attente | envoyee | imprimee | erreur | annulee
            origine TEXT NOT NULL DEFAULT 'auto',       -- auto | manuel | reimpression | test
            tentatives INTEGER NOT NULL DEFAULT 0, erreur TEXT, imprimante TEXT,
            travail_windows INTEGER,             -- n° du travail dans la file Windows (suivi jusqu'à la sortie)
            operateur TEXT, cree_le TEXT NOT NULL, imprime_le TEXT)""",
        "CREATE INDEX IF NOT EXISTS idx_impressions_statut ON impressions(statut, id)",
        # Jamais deux impressions en attente du même code (double clic, double validation…)
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_impressions_unique ON impressions(code) WHERE statut = 'en_attente'",
    ]
    for sql in instructions:
        if sql:
            conn.execute(sql)

    # Colonnes ajoutées aux tables existantes
    _ajouter(conn, "impressions", "poste", "TEXT")
    _ajouter(conn, "lots", "nom", "TEXT")   # nom libre de la palette (« Foxway décembre »), le code LOT-… reste   # étiquette demandée depuis un poste connecté
    for colonne, definition in [
        ("parent_code", "TEXT"), ("role", "TEXT NOT NULL DEFAULT 'piece'"), ("attributs", "TEXT"),
        ("nom_titre", "TEXT"), ("description", "TEXT"),
    ]:
        _ajouter(conn, "categories", colonne, definition)
    for colonne, definition in [
        ("fournisseur_id", "INTEGER REFERENCES fournisseurs(id)"), ("prix_achat", "REAL"),
        ("devise", "TEXT DEFAULT 'EUR'"), ("facture", "TEXT"),
    ]:
        _ajouter(conn, "lots", colonne, definition)
    for colonne, definition in [
        ("reference", "TEXT"), ("modele_id", "INTEGER REFERENCES apple_modeles(id)"), ("couleur", "TEXT"),
        ("processeur_id", "INTEGER REFERENCES apple_processeurs(id)"), ("ram_go", "INTEGER"), ("ssd_go", "INTEGER"),
        ("clavier", "TEXT"), ("grade", "TEXT"), ("prix_achat", "REAL"), ("cycles_batterie", "INTEGER"),
        ("origine_constatee", "INTEGER NOT NULL DEFAULT 0"), ("origine_note", "TEXT"),
    ]:
        _ajouter(conn, "macs", colonne, definition)
    for colonne, definition in [
        ("parent_id", "INTEGER REFERENCES pieces(id)"), ("grade", "TEXT"),
        ("origine", "TEXT NOT NULL DEFAULT 'inconnue'"), ("preuve_origine", "TEXT"),
        ("groupe_id", "INTEGER REFERENCES groupes(id)"), ("attributs", "TEXT"),
    ]:
        _ajouter(conn, "pieces", colonne, definition)
    _ajouter(conn, "bacs", "zone", "TEXT")
    _ajouter(conn, "ebay_ventes", "produit_id", "INTEGER REFERENCES produits(id) ON DELETE SET NULL")
    _ajouter(conn, "ebay_annonces", "produit_id", "INTEGER REFERENCES produits(id) ON DELETE SET NULL")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pieces_groupe ON pieces(groupe_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pieces_parent ON pieces(parent_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_macs_reference ON macs(reference)")


def _v2_nomenclature(conn) -> None:
    existants = {r["code"] for r in conn.execute("SELECT code FROM categories")}
    for i, (code, nom, parent, role, attributs, titre) in enumerate(NOMENCLATURE):
        i += 1
        if code in existants:
            conn.execute(
                "UPDATE categories SET parent_code = ?, role = ?, attributs = ?, nom_titre = ?,"
                " ordre = ?, nom = CASE WHEN code IN ('CLA', 'COQ', 'ALI') THEN ? ELSE nom END WHERE code = ?",
                (parent, role, attributs, titre, i, nom, code))
        else:
            conn.execute(
                "INSERT INTO categories (code, nom, ordre, actif, parent_code, role, attributs, nom_titre)"
                " VALUES (?, ?, ?, 1, ?, ?, ?, ?)", (code, nom, i, parent, role, attributs, titre))
    # L'imprimante de l'atelier est une DYMO LabelWriter : elle devient le mode par défaut
    # si l'impression n'avait jamais été réglée (mode « navigateur » d'origine).
    conn.execute("UPDATE parametres SET valeur = 'dymo' WHERE cle = 'imprimante_mode' AND valeur = 'navigateur'")
    for i, (code, nom, pieces) in enumerate(POINTS_DIAGNOSTIC):
        conn.execute("INSERT OR IGNORE INTO points_diagnostic (code, nom, pieces, ordre) VALUES (?, ?, ?, ?)",
                     (code, nom, pieces, i))
    for cle, valeur in {
        "impression_auto": "1", "impression_integrees": "0", "impression_nom": "1",
        "dymo_imprimante": "", "dymo_rouleau_pieces": "gauche", "dymo_rouleau_autres": "droit",
        "dymo_gauche_format": "", "dymo_gauche_largeur_mm": "57", "dymo_gauche_hauteur_mm": "32",
        "dymo_gauche_code": "qr",
        "dymo_droit_format": "", "dymo_droit_largeur_mm": "57", "dymo_droit_hauteur_mm": "32",
        "dymo_droit_code": "qr_code128",
        "titre_couleur_langue": "en", "grade_par_defaut": "B",
    }.items():
        conn.execute("INSERT OR IGNORE INTO parametres (cle, valeur) VALUES (?, ?)", (cle, valeur))


def _v2_fournisseurs(conn) -> None:
    for (nom,) in conn.execute("SELECT DISTINCT fournisseur FROM lots WHERE fournisseur IS NOT NULL").fetchall():
        conn.execute("INSERT OR IGNORE INTO fournisseurs (nom, cree_le) VALUES (?, ?)", (nom.strip(), _maintenant()))
    conn.execute("UPDATE lots SET fournisseur_id = (SELECT f.id FROM fournisseurs f WHERE f.nom = TRIM(lots.fournisseur))"
                 " WHERE fournisseur_id IS NULL")


def _v2_diagnostic(conn) -> None:
    """Recopie les tests de la version 1 (par catégorie) dans le diagnostic détaillé."""
    points = {r["code"]: r["id"] for r in conn.execute("SELECT id, code FROM points_diagnostic")}
    lignes = conn.execute(
        "SELECT t.mac_id, t.resultat, t.commentaire, c.code, m.diagnostic_le, m.diagnostic_par"
        " FROM tests t JOIN categories c ON c.id = t.categorie_id JOIN macs m ON m.id = t.mac_id").fetchall()
    for t in lignes:
        point = points.get(ANCIENS_TESTS.get(t["code"], ""))
        if point:
            conn.execute(
                "INSERT OR IGNORE INTO diagnostics (mac_id, point_id, etat, commentaire, maj_le, maj_par)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (t["mac_id"], point, t["resultat"], t["commentaire"], t["diagnostic_le"], t["diagnostic_par"]))
    # Pièces déjà créées : grade inconnu (à renseigner), origine inconnue (aucune preuve)
    conn.execute("UPDATE pieces SET grade = CASE WHEN test_avant_demontage = 'defectueux' THEN 'HS' END"
                 " WHERE grade IS NULL")


def _v2_reconstruire_photos(conn) -> None:
    if "produit_id" in _colonnes(conn, "photos"):
        return
    conn.execute("""CREATE TABLE photos_v2 (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        piece_id INTEGER REFERENCES pieces(id) ON DELETE CASCADE,       -- photo d'une pièce précise (défaut…)
        produit_id INTEGER REFERENCES produits(id) ON DELETE CASCADE,   -- photo du produit (groupe)
        mac_id INTEGER REFERENCES macs(id) ON DELETE CASCADE,           -- photo de diagnostic
        point_id INTEGER REFERENCES points_diagnostic(id),
        lib_categorie_id INTEGER REFERENCES categories(id),             -- photothèque : type de pièce
        lib_reference TEXT, lib_couleur TEXT, lib_grade TEXT,           -- … pour ce modèle, couleur, grade
        fichier TEXT NOT NULL, ordre INTEGER NOT NULL DEFAULT 0, url_ebay TEXT, legende TEXT,
        ajoute_le TEXT NOT NULL)""")
    conn.execute("INSERT INTO photos_v2 (id, piece_id, fichier, ordre, url_ebay, ajoute_le)"
                 " SELECT id, piece_id, fichier, ordre, url_ebay, ajoute_le FROM photos")
    conn.execute("DROP TABLE photos")
    conn.execute("ALTER TABLE photos_v2 RENAME TO photos")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_photos_piece ON photos(piece_id, ordre)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_photos_produit ON photos(produit_id, ordre)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_photos_lib ON photos(lib_categorie_id, lib_reference)")


def _v2_reconstruire_annonces(conn) -> None:
    if "produit_id" in _colonnes(conn, "annonces"):
        return
    conn.execute("""CREATE TABLE annonces_v2 (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        piece_id INTEGER UNIQUE REFERENCES pieces(id),          -- ancienne annonce d'une seule pièce
        produit_id INTEGER UNIQUE REFERENCES produits(id),      -- annonce d'un produit (quantité)
        titre TEXT, description TEXT, prix TEXT, etat TEXT,
        categorie_ebay_id TEXT, categorie_ebay_nom TEXT, aspects TEXT,
        quantite INTEGER,                                       -- quantité publiée sur eBay
        offre_id TEXT, annonce_id TEXT,
        statut TEXT NOT NULL DEFAULT 'brouillon',               -- brouillon | publiee | erreur | terminee | vendue
        erreur TEXT, cree_le TEXT NOT NULL, maj_le TEXT NOT NULL, publie_le TEXT)""")
    conn.execute(
        "INSERT INTO annonces_v2 (id, piece_id, titre, description, prix, etat, categorie_ebay_id, categorie_ebay_nom,"
        " aspects, quantite, offre_id, annonce_id, statut, erreur, cree_le, maj_le, publie_le)"
        " SELECT id, piece_id, titre, description, prix, etat, categorie_ebay_id, categorie_ebay_nom, aspects, 1,"
        " offre_id, annonce_id, statut, erreur, cree_le, maj_le, publie_le FROM annonces")
    conn.execute("DROP TABLE annonces")
    conn.execute("ALTER TABLE annonces_v2 RENAME TO annonces")


# --------------------------------------------------------------------------
# Version 3 (1.1.0) : fiches commerciales par type de pièce, quantité publiée
# limitable. Uniquement des ajouts : aucune donnée existante n'est modifiée.
# --------------------------------------------------------------------------

def _v3(conn: sqlite3.Connection) -> None:
    conn.commit()
    conn.execute("BEGIN")
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS fiches (
            categorie_code TEXT PRIMARY KEY,
            titre TEXT,
            description TEXT,
            maj_le TEXT NOT NULL,
            maj_par TEXT
        )""")
        _ajouter(conn, "annonces", "quantite_max", "INTEGER")
        # L'ancien pied de description livré disait « Pièce d'origine » pour toutes les pièces, même d'origine
        # inconnue. Remplacé seulement s'il n'a pas été modifié ; un texte personnalisé est conservé tel quel.
        conn.execute(
            "UPDATE parametres SET valeur = ? WHERE cle = 'ebay_pied_description' AND valeur = ?",
            ("Pièce démontée dans notre atelier, contrôlée et emballée avec soin. Expédition rapide et suivie.",
             "Pièce d'origine démontée dans notre atelier, contrôlée et emballée avec soin. Expédition rapide et suivie."))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


# --------------------------------------------------------------------------
# Version 4 : rentabilité des palettes (frais du lot, frais eBay connus).
# --------------------------------------------------------------------------

def _v4(conn: sqlite3.Connection) -> None:
    conn.commit()
    conn.execute("BEGIN")
    try:
        # Frais annexes d'une palette (transport, douane, réparation…) : montants réellement payés.
        conn.execute("""CREATE TABLE IF NOT EXISTS frais_lots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lot_id INTEGER NOT NULL REFERENCES lots(id) ON DELETE CASCADE,
            type TEXT NOT NULL DEFAULT 'autre',
            libelle TEXT NOT NULL,
            montant REAL NOT NULL,
            date TEXT,
            cree_le TEXT NOT NULL,
            cree_par TEXT
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_frais_lots_lot ON frais_lots(lot_id)")
        # Frais eBay d'une ligne de vente, tels qu'eBay les donne (commande) : NULL = pas encore connus.
        _ajouter(conn, "ebay_ventes", "frais_ebay", "REAL")
        _ajouter(conn, "ebay_ventes", "frais_source", "TEXT")  # ebay | ebay_reparti
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


# --------------------------------------------------------------------------
# Version 5 : photothèque à signature complète (caractéristiques + état du produit d'origine).
# --------------------------------------------------------------------------

def _v5(conn: sqlite3.Connection) -> None:
    conn.commit()
    conn.execute("BEGIN")
    try:
        # Signature exacte (clé du groupe) des photos versées à la photothèque depuis un produit.
        # NULL pour les jeux saisis à la main ou venus d'une version précédente : ils ne servent
        # automatiquement que si chaque caractéristique du produit est identique (voir photos.py).
        _ajouter(conn, "photos", "lib_cle", "TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_photos_lib_cle ON photos(lib_cle)")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


# --------------------------------------------------------------------------
# Version 6 : base Apple — provenance de chaque information (vérifié / possible / inconnu,
# source, date, confiance) et des numéros de carte mère.
# --------------------------------------------------------------------------

def _v6(conn: sqlite3.Connection) -> None:
    conn.commit()
    conn.execute("BEGIN")
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS apple_infos (
            modele_id INTEGER NOT NULL REFERENCES apple_modeles(id) ON DELETE CASCADE,
            champ TEXT NOT NULL,                 -- annee | identite | ecran | couleurs | processeurs | ram | ssd | equipement
            statut TEXT NOT NULL,                -- verifie | possible (inconnu = information vide, jamais stocké)
            source_type TEXT NOT NULL,           -- apple | mac | fournisseur | tiers | livree | saisie | v10
            source TEXT, confiance TEXT NOT NULL, date_info TEXT, par TEXT, maj_le TEXT NOT NULL,
            PRIMARY KEY (modele_id, champ))""")
        for colonne, definition in [("numero_statut", "TEXT"), ("numero_source", "TEXT"), ("numero_le", "TEXT")]:
            _ajouter(conn, "apple_cartes_meres", colonne, definition)
        maintenant = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        # Numéros 820- saisis avant la 1.1 : on ne sait pas s'ils ont été lus sur une carte -> « possible ».
        conn.execute("UPDATE apple_cartes_meres SET numero_statut = 'possible',"
                     " numero_source = 'Saisi avant la version 1.1 (source non notée)', numero_le = ?"
                     " WHERE numero IS NOT NULL AND numero_statut IS NULL", (maintenant,))
        # Fiches créées par l'utilisateur et cochées « Données vérifiées » en 1.0 : cette déclaration est gardée
        # (champ par champ, pour les informations renseignées). La référence livrée était marquée vérifiée
        # automatiquement : elle redevient « possible » tant que personne ne l'a confirmée.
        from . import apple
        for m in conn.execute("SELECT * FROM apple_modeles WHERE origine = 'utilisateur' AND verifie = 1").fetchall():
            for champ, valeur in apple.valeurs_champs(conn, m).items():
                if valeur:
                    conn.execute(
                        "INSERT OR IGNORE INTO apple_infos (modele_id, champ, statut, source_type, source, confiance,"
                        " date_info, par, maj_le) VALUES (?, ?, 'verifie', 'v10', ?, 'haute', ?, NULL, ?)",
                        (m["id"], champ, m["source"] or "Déclaré vérifié en version 1.0", m["maj_le"], maintenant))
        conn.execute("UPDATE apple_modeles SET verifie = 0 WHERE origine = 'reference'")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


# --------------------------------------------------------------------------
# Version 7 : étiquettes DYMO 11353 (13 × 25 mm, deux par rangée) sur le rouleau gauche uniquement.
# --------------------------------------------------------------------------

def _v7(conn: sqlite3.Connection) -> None:
    """Les dimensions du rouleau gauche ne changent que si elles étaient encore celles d'origine (57 × 32) :
    un réglage fait à la main est gardé. Le rouleau droit garde ses réglages (utilisable en « deux rouleaux »)."""
    for cle, valeur in {
        "dymo_rouleaux": "gauche", "dymo_gauche_par_rangee": "2", "dymo_gauche_espace_mm": "0",
        "dymo_gauche_decalage_x_mm": "0", "dymo_gauche_decalage_y_mm": "0", "dymo_gauche_disposition": "auto",
        "dymo_droit_par_rangee": "1",
    }.items():
        conn.execute("INSERT OR IGNORE INTO parametres (cle, valeur) VALUES (?, ?)", (cle, valeur))
    origine = {r[0]: r[1] for r in conn.execute(
        "SELECT cle, valeur FROM parametres WHERE cle IN ('dymo_gauche_largeur_mm', 'dymo_gauche_hauteur_mm')")}
    if origine.get("dymo_gauche_largeur_mm", "57") == "57" and origine.get("dymo_gauche_hauteur_mm", "32") == "32":
        for cle, valeur in (("dymo_gauche_largeur_mm", "13"), ("dymo_gauche_hauteur_mm", "25")):
            conn.execute("INSERT OR REPLACE INTO parametres (cle, valeur) VALUES (?, ?)", (cle, valeur))


# --------------------------------------------------------------------------
# Version 8 : factures fournisseurs en PDF (en-tête, frais et totaux gardés avec l'import).
# --------------------------------------------------------------------------

def _v8(conn: sqlite3.Connection) -> None:
    """Ajoute seulement une colonne : aucune donnée existante n'est modifiée."""
    _ajouter(conn, "imports", "facture", "TEXT")


# --------------------------------------------------------------------------
# Version 9 : grade écrit par le fournisseur (facture ou liste), gardé tel quel sur chaque Mac.
# --------------------------------------------------------------------------

def _v9(conn: sqlite3.Connection) -> None:
    """Ajoute une colonne ; le grade A/B/C/HS des Mac existants ne change pas.

    Les Mac déjà créés depuis une facture PDF ont, dans leurs notes, « Fonctionnement : … » et
    « Aspect : … » (texte écrit à l'import) : leur grade fournisseur en est repris, rien d'autre.
    """
    import re
    _ajouter(conn, "macs", "grade_fournisseur", "TEXT")
    lignes = conn.execute("SELECT id, notes FROM macs WHERE grade_fournisseur IS NULL AND notes LIKE 'Facture%'"
                          " AND (notes LIKE '%Fonctionnement : %' OR notes LIKE '%Aspect : %')").fetchall()
    for mac_id, notes in lignes:
        fonction = re.search(r"Fonctionnement : ([^·\n]+)", notes)
        aspect = re.search(r"Aspect : ([^·\n]+)", notes)
        fonction = fonction.group(1).strip() if fonction else ""
        aspect = aspect.group(1).strip() if aspect else ""
        texte = f"{fonction} · aspect {aspect}" if fonction and aspect else (fonction or aspect)
        if texte:
            conn.execute("UPDATE macs SET grade_fournisseur = ? WHERE id = ?", (texte[:60], mac_id))


# --------------------------------------------------------------------------
# Version 10 : contrôle d'envoi (scan de la pièce au moment du colis), gardé comme preuve.
# --------------------------------------------------------------------------

def _v10(conn: sqlite3.Connection) -> None:
    """Nouvelle table seulement : aucune donnée existante n'est modifiée."""
    conn.execute("""CREATE TABLE IF NOT EXISTS controles_envoi (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        commande_id TEXT NOT NULL,
        ligne_id    TEXT NOT NULL,
        code_scanne TEXT,
        piece_id    INTEGER REFERENCES pieces(id) ON DELETE SET NULL,
        resultat    TEXT NOT NULL,            -- ok | erreur
        message     TEXT,
        operateur   TEXT,
        horodatage  TEXT NOT NULL
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_controles_envoi_vente ON controles_envoi (commande_id, ligne_id)")


# --------------------------------------------------------------------------
# Version 11 : diagnostic par familles (4 états), démontage en trois axes
# (état technique, grade esthétique, récupération).
# --------------------------------------------------------------------------

FAMILLES_DIAGNOSTIC = [
    ("ecran", "Écran"),
    ("top_case", "Top case (clavier, trackpad, rétroéclairage)"),
    ("alimentation", "Batterie et alimentation"),
    ("carte_mere", "Carte mère"),
    ("connectivite", "Connectivité"),
    ("audio", "Audio et refroidissement"),
]
FAMILLE_DES_POINTS = {
    "ECRAN": "ecran", "WEBCAM": "ecran",
    "CLAVIER": "top_case", "TRACKPAD": "top_case", "RETROECLAIRAGE": "top_case", "TOUCH_BAR": "top_case",
    "TOUCH_ID": "top_case",
    "BATTERIE": "alimentation", "CHARGE": "alimentation",
    "CARTE_MERE": "carte_mere", "STOCKAGE": "carte_mere",
    "WIFI": "connectivite", "PORTS": "connectivite", "CONNECTEURS": "connectivite",
    "HAUT_PARLEURS": "audio", "MICRO": "audio", "VENTILATEUR": "audio",
}
POINTS_V11 = [
    ("RETROECLAIRAGE", "Rétroéclairage du clavier", "CLA"),
    ("CHARGE", "Connecteur de charge (MagSafe / USB-C)", "DCIN"),
]


def _v11(conn: sqlite3.Connection) -> None:
    """Ajoute des colonnes et deux points de contrôle ; aucune valeur existante n'est modifiée.

    - points_diagnostic.famille : rangement des points par famille (écran, top case…) ;
    - demontages / pieces : etat_technique (fonctionnel, defectueux, non_teste, test_impossible) et
      grade_esthetique (A, B, C), à côté du grade existant (A, B, C ou HS, qui reste tel quel).
    Les valeurs connues sont reprises : grade HS ou décision « HS » = défectueux ; grade A/B/C = grade esthétique.
    """
    _ajouter(conn, "points_diagnostic", "famille", "TEXT")
    ordre = conn.execute("SELECT COALESCE(MAX(ordre), 0) FROM points_diagnostic").fetchone()[0]
    for i, (code, nom, pieces) in enumerate(POINTS_V11, start=1):
        conn.execute("INSERT OR IGNORE INTO points_diagnostic (code, nom, pieces, ordre) VALUES (?, ?, ?, ?)",
                     (code, nom, pieces, ordre + i))
    for code, famille in FAMILLE_DES_POINTS.items():
        conn.execute("UPDATE points_diagnostic SET famille = ? WHERE code = ? AND famille IS NULL", (famille, code))
    conn.execute("UPDATE points_diagnostic SET famille = 'connectivite' WHERE famille IS NULL")
    for table in ("demontages", "pieces"):
        _ajouter(conn, table, "etat_technique", "TEXT")
        _ajouter(conn, table, "grade_esthetique", "TEXT")
        conn.execute(f"UPDATE {table} SET grade_esthetique = grade WHERE grade_esthetique IS NULL AND grade IN ('A', 'B', 'C')")
    conn.execute("UPDATE demontages SET etat_technique = 'defectueux' WHERE etat_technique IS NULL"
                 " AND (grade = 'HS' OR decision = 'inutilisable')")
    conn.execute("UPDATE pieces SET etat_technique = CASE WHEN grade = 'HS' THEN 'defectueux'"
                 " WHEN test_avant_demontage = 'ok' THEN 'fonctionnel' WHEN test_avant_demontage = 'defectueux' THEN 'defectueux'"
                 " ELSE 'non_teste' END WHERE etat_technique IS NULL")


def _v12(conn) -> None:
    """Pièces achetées seules (sans palette ni facture) : leur achat est un « lot » de type « unite »."""
    _ajouter(conn, "lots", "type", "TEXT")
    # SKU (libellé personnalisé eBay) choisi par l'utilisateur ; vide = code du produit (avec le préfixe du poste).
    _ajouter(conn, "annonces", "sku", "TEXT")


def _v13(conn) -> None:
    """Bibliothèque de photos de référence des pièces (sources externes, licence, compatibilité vérifiée).

    Table à part : ces images ne sont jamais des photos de pièce ou de produit, ni envoyées à eBay."""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS bibliotheque_photos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            categorie_code TEXT NOT NULL,          -- VEN, TRK, DCIN, HP, NAP…
            nom TEXT NOT NULL,                     -- nom donné par la source
            numero_661 TEXT,                       -- référence Apple de la pièce (661-…, 923-…, 821-…)
            references_verifiees TEXT,             -- A1706,A1708 : écrites par la source pour cette pièce
            references_non_verifiees TEXT,         -- vues mais non confirmées : jamais utilisées pour l'affichage
            annees TEXT,                           -- « 2016,2017 » : années écrites par la source (vide = toutes)
            fichier TEXT,                          -- dans le dossier photos/bibliotheque
            sha256 TEXT,
            source_nom TEXT NOT NULL,
            source_url TEXT NOT NULL,              -- page d'où vient la photo
            image_url TEXT,                        -- adresse d'origine de l'image
            licence TEXT,                          -- ex. « CC BY-SA 4.0 », « tous droits réservés »
            usage_commercial TEXT NOT NULL DEFAULT 'inconnu',   -- oui | non | inconnu
            ajoute_le TEXT NOT NULL,
            UNIQUE (source_url, image_url))""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_biblio_cat ON bibliotheque_photos(categorie_code)")


def _v15(conn) -> None:
    """Capacité des bacs (nombre de pièces) : vide = sans limite. Un bac plein n'est plus proposé."""
    _ajouter(conn, "bacs", "capacite", "INTEGER")
    # Palettes de téléphones (ou lots mixtes) : un type de pièce « Téléphone » vendu entier.
    if not conn.execute("SELECT 1 FROM categories WHERE code = 'TEL'").fetchone():
        ordre = conn.execute("SELECT COALESCE(MAX(ordre), 0) + 1 FROM categories").fetchone()[0]
        conn.execute("INSERT INTO categories (code, nom, ordre, actif, parent_code, role, attributs, nom_titre)"
                     " VALUES ('TEL', 'Téléphone', ?, 1, NULL, 'piece', 'reference,couleur', 'Téléphone')", (ordre,))


def _v14(conn) -> None:
    """Le SKU saisi est un nom de bac, partageable entre annonces. eBay exige un SKU unique par article :
    sku_ebay garde celui réellement envoyé (le nom du bac, ou « bac-PR-xxxxx » s'il est déjà pris)."""
    _ajouter(conn, "annonces", "sku_ebay", "TEXT")
    # Annonces déjà publiées avec un SKU personnalisé : il a été envoyé tel quel.
    conn.execute("UPDATE annonces SET sku_ebay = sku WHERE sku IS NOT NULL AND TRIM(sku) <> ''"
                 " AND annonce_id IS NOT NULL AND sku_ebay IS NULL")


INDEX_RAPIDITE = [
    "pieces(statut)", "pieces(bac_id)", "pieces(mac_id)", "pieces(categorie_id)", "pieces(code)",
    "macs(lot_id)", "macs(statut)", "annonces(piece_id)", "annonces(produit_id)", "annonces(statut)",
    "ebay_annonces(piece_id)", "ebay_annonces(produit_id)", "ebay_annonces(statut)",
    "ebay_ventes(piece_id)", "ebay_ventes(produit_id)", "ebay_ventes(statut_envoi)", "ebay_ventes(vendue_le)",
    "impressions(code)", "historique(objet)", "historique(action)", "produits(groupe_id)",
]


def _index_rapidite(conn) -> None:
    """Index des listes et recherches les plus utilisées (créés une fois ; sans effet sur les données)."""
    import re
    for cible in INDEX_RAPIDITE:
        table, colonne = re.match(r"(\w+)\((\w+)\)", cible).groups()
        try:
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_r_{table}_{colonne} ON {table}({colonne})")
        except Exception:  # noqa: BLE001 — table ou colonne absente sur une ancienne base : ignoré
            pass
    conn.commit()


def _v19(conn) -> None:
    """Rattrapage pour les bases déjà en service : ces ajouts n'avaient été prévus que pour les bases neuves.
    Uniquement des créations (table, index, colonne vide) : aucune donnée existante n'est modifiée."""
    conn.execute("""CREATE TABLE IF NOT EXISTS prix_historique (
        id INTEGER PRIMARY KEY AUTOINCREMENT, produit_id INTEGER NOT NULL REFERENCES produits(id) ON DELETE CASCADE,
        prix REAL NOT NULL, raison TEXT NOT NULL, le TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_prix_historique ON prix_historique(produit_id, id)")
    conn.execute("""CREATE TABLE IF NOT EXISTS assistant_usage (
        jour TEXT PRIMARY KEY, cout REAL NOT NULL DEFAULT 0, demandes INTEGER NOT NULL DEFAULT 0)""")
    _ajouter(conn, "impressions", "poste", "TEXT")
    _ajouter(conn, "lots", "nom", "TEXT")
