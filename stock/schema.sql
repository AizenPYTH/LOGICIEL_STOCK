-- Schéma de la base du logiciel de stock (SQLite).
-- Chaîne de traçabilité : lot -> mac -> piece -> bac (-> emplacement).

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS compteurs (
    nom    TEXT PRIMARY KEY,
    valeur INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS parametres (
    cle    TEXT PRIMARY KEY,
    valeur TEXT
);

CREATE TABLE IF NOT EXISTS categories (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    code   TEXT NOT NULL UNIQUE,          -- ex. ECR (sert dans BAC-ECR-01)
    nom    TEXT NOT NULL,                 -- ex. Écran
    ordre  INTEGER NOT NULL DEFAULT 0,
    actif  INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS lots (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    code              TEXT NOT NULL UNIQUE,   -- LOT-001
    fournisseur       TEXT NOT NULL,
    date_reception    TEXT NOT NULL,          -- AAAA-MM-JJ
    quantite_annoncee INTEGER,
    reference         TEXT,                   -- bon de livraison, facture...
    notes             TEXT,
    cree_le           TEXT NOT NULL,
    cree_par          TEXT
);

CREATE TABLE IF NOT EXISTS documents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    lot_id      INTEGER NOT NULL REFERENCES lots(id) ON DELETE CASCADE,
    nom_origine TEXT NOT NULL,
    fichier     TEXT NOT NULL,                -- nom du fichier dans le dossier documents
    ajoute_le   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS macs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    code             TEXT NOT NULL UNIQUE,    -- MAC-045
    lot_id           INTEGER NOT NULL REFERENCES lots(id),
    numero_serie     TEXT,
    modele           TEXT,
    statut           TEXT NOT NULL DEFAULT 'a_diagnostiquer',
                     -- a_diagnostiquer | diagnostique | demonte | vendu_entier | recycle
    diagnostic       TEXT,                    -- ok | defectueux | non_teste (résultat global)
    diagnostic_le    TEXT,
    diagnostic_par   TEXT,
    demonte_le       TEXT,
    demonte_par      TEXT,
    notes            TEXT,
    cree_le          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_macs_serie ON macs(numero_serie);
CREATE INDEX IF NOT EXISTS idx_macs_lot ON macs(lot_id);

CREATE TABLE IF NOT EXISTS tests (
    mac_id       INTEGER NOT NULL REFERENCES macs(id) ON DELETE CASCADE,
    categorie_id INTEGER NOT NULL REFERENCES categories(id),
    resultat     TEXT NOT NULL,               -- ok | defectueux | non_teste
    commentaire  TEXT,
    PRIMARY KEY (mac_id, categorie_id)
);

CREATE TABLE IF NOT EXISTS bacs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    code         TEXT NOT NULL UNIQUE,        -- BAC-ECR-01
    categorie_id INTEGER REFERENCES categories(id),
    emplacement  TEXT,                        -- ex. Étagère A2
    notes        TEXT,
    cree_le      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pieces (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    code              TEXT NOT NULL UNIQUE,   -- P-000125
    mac_id            INTEGER NOT NULL REFERENCES macs(id),
    categorie_id      INTEGER NOT NULL REFERENCES categories(id),
    description       TEXT,
    test_avant_demontage TEXT NOT NULL DEFAULT 'non_teste',  -- copié du diagnostic du Mac
    dommage           INTEGER NOT NULL DEFAULT 0,             -- dommage constaté à l'extraction
    dommage_note      TEXT,
    bac_id            INTEGER REFERENCES bacs(id),
    statut            TEXT NOT NULL DEFAULT 'en_stock',       -- en_stock | vendue | rebut
    cree_le           TEXT NOT NULL,
    cree_par          TEXT,
    sortie_le         TEXT
);
CREATE INDEX IF NOT EXISTS idx_pieces_mac ON pieces(mac_id);
CREATE INDEX IF NOT EXISTS idx_pieces_bac ON pieces(bac_id);

CREATE TABLE IF NOT EXISTS historique (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    horodatage TEXT NOT NULL,
    operateur  TEXT,
    objet      TEXT NOT NULL,                 -- code concerné : LOT-001, MAC-045, P-000125, BAC-ECR-01
    action     TEXT NOT NULL,
    details    TEXT
);
CREATE INDEX IF NOT EXISTS idx_historique_objet ON historique(objet);

-- Photos des pièces (prises au téléphone Zebra ou envoyées depuis le PC).
CREATE TABLE IF NOT EXISTS photos (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    piece_id  INTEGER NOT NULL REFERENCES pieces(id) ON DELETE CASCADE,
    fichier   TEXT NOT NULL,                  -- nom du fichier dans le dossier photos
    ordre     INTEGER NOT NULL DEFAULT 0,
    url_ebay  TEXT,                           -- adresse de la photo hébergée par eBay (après envoi)
    ajoute_le TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_photos_piece ON photos(piece_id, ordre);

-- Annonces eBay : une par pièce (SKU eBay = code de la pièce).
CREATE TABLE IF NOT EXISTS annonces (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    piece_id           INTEGER NOT NULL UNIQUE REFERENCES pieces(id),
    titre              TEXT,
    description        TEXT,
    prix               TEXT,                  -- "45.00"
    etat               TEXT,                  -- USED_EXCELLENT, FOR_PARTS_OR_NOT_WORKING...
    categorie_ebay_id  TEXT,
    categorie_ebay_nom TEXT,
    aspects            TEXT,                  -- JSON {"Marque": ["Apple"], ...}
    offre_id           TEXT,
    annonce_id         TEXT,                  -- n° de l'annonce sur eBay (listingId)
    statut             TEXT NOT NULL DEFAULT 'brouillon',  -- brouillon | publiee | erreur | terminee
    erreur             TEXT,
    cree_le            TEXT NOT NULL,
    maj_le             TEXT NOT NULL,
    publie_le          TEXT
);

-- Mémoire par catégorie de pièce : dernière catégorie eBay et caractéristiques utilisées,
-- pour ne jamais ressaisir la même chose d'une annonce à l'autre.
CREATE TABLE IF NOT EXISTS ebay_memoire (
    categorie_id       INTEGER PRIMARY KEY REFERENCES categories(id),
    categorie_ebay_id  TEXT,
    categorie_ebay_nom TEXT,
    aspects            TEXT,
    maj_le             TEXT
);

-- Toutes les annonces du compte eBay, telles que relues chez eBay (y compris celles créées
-- avant ce logiciel ou par EBAY MANAGER). Reliées à une pièce quand le SKU est son code.
CREATE TABLE IF NOT EXISTS ebay_annonces (
    item_id          TEXT PRIMARY KEY,        -- n° de l'annonce eBay
    sku              TEXT,
    titre            TEXT NOT NULL,
    prix             TEXT,                    -- "45.00"
    devise           TEXT,
    quantite         INTEGER NOT NULL DEFAULT 1,
    quantite_vendue  INTEGER NOT NULL DEFAULT 0,
    photo            TEXT,                    -- adresse https de la photo principale
    url              TEXT,
    statut           TEXT NOT NULL DEFAULT 'en_ligne',  -- en_ligne | vendue | terminee
    piece_id         INTEGER REFERENCES pieces(id) ON DELETE SET NULL,
    source           TEXT NOT NULL DEFAULT 'importee',  -- importee | logiciel
    mise_en_ligne_le TEXT,
    vu_le            TEXT,                    -- dernière fois relue chez eBay
    maj_le           TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ebay_annonces_piece ON ebay_annonces(piece_id);
CREATE INDEX IF NOT EXISTS idx_ebay_annonces_sku ON ebay_annonces(sku);

-- Ventes eBay (une ligne par article d'une commande), relues toutes les 3 minutes.
CREATE TABLE IF NOT EXISTS ebay_ventes (
    commande_id     TEXT NOT NULL,
    ligne_id        TEXT NOT NULL,
    item_id         TEXT,
    sku             TEXT,
    titre           TEXT,
    quantite        INTEGER NOT NULL DEFAULT 1,
    montant         TEXT,                     -- total de la ligne "45.90"
    devise          TEXT,
    acheteur        TEXT,                     -- pseudo eBay
    ville           TEXT,                     -- « 13001 Marseille (FR) » : pour info, pas l'adresse
    vendue_le       TEXT NOT NULL,
    statut_paiement TEXT,
    statut_envoi    TEXT NOT NULL DEFAULT 'a_expedier',  -- a_expedier | expediee
    annulee         INTEGER NOT NULL DEFAULT 0,
    piece_id        INTEGER REFERENCES pieces(id) ON DELETE SET NULL,
    bac_code        TEXT,                     -- où prendre la pièce (relevé au moment de la vente)
    emplacement     TEXT,
    sortie_auto     INTEGER NOT NULL DEFAULT 0,  -- 1 : la pièce a été sortie du stock par cette vente
    vue             INTEGER NOT NULL DEFAULT 0,  -- 0 : nouvelle vente pas encore signalée sur le PC
    cree_le         TEXT NOT NULL,
    maj_le          TEXT NOT NULL,
    PRIMARY KEY (commande_id, ligne_id)
);
CREATE INDEX IF NOT EXISTS idx_ebay_ventes_piece ON ebay_ventes(piece_id);
CREATE INDEX IF NOT EXISTS idx_ebay_ventes_date ON ebay_ventes(vendue_le);
