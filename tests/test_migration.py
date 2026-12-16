"""Mise à jour de vraies bases des versions 0.3.0 et 1.0.0 : aucune donnée perdue, tout reste utilisable.

tests/fixtures/base_v030.db a été créée avec le code de la version 0.3.0 (palette, 2 Mac,
diagnostic, 4 pièces dont une rangée, une vendue au comptoir, une vendue sur eBay, un bac,
une annonce publiée avec photo, une vente eBay, réglages d'impression Zebra).
"""

import shutil
import sqlite3
from pathlib import Path

import pytest
from test_ebay import ebay  # noqa: F401 - faux eBay : aucun appel réel

from stock import (
    apple,
    atelier,
    create_app,
    db,
    migrations,
    produits,
    rentabilite,
    sauvegardes,
    services,
)
from stock.ebay import produits_ebay

SOURCE = Path(__file__).parent / "fixtures" / "base_v030.db"


@pytest.fixture
def ancienne(tmp_path):
    dossier = tmp_path / "donnees"
    dossier.mkdir()
    shutil.copy(SOURCE, dossier / "stock.db")
    return dossier


def test_migration_sans_perte(ancienne):
    app = create_app(ancienne, port=8765)
    app.config["TESTING"] = True
    conn = db.connecter(app.config["CHEMIN_DB"])
    assert conn.execute("PRAGMA user_version").fetchone()[0] == migrations.VERSION
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

    # Sauvegarde complète de l'ancienne base avant la mise à jour, intacte et restaurable.
    copies = [x for x in sauvegardes.lister(ancienne) if x["type"] == "avant-maj"]
    assert len(copies) == 1
    v = sauvegardes.verifier_archive(copies[0]["chemin"])
    assert v["ok"] and v["version"] == 0 and v["comptes"]["pieces"] == 4 and v["comptes"]["macs"] == 2

    compte = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("lots", "macs", "pieces", "bacs", "annonces", "photos", "ebay_annonces", "ebay_ventes")}
    assert compte == {"lots": 1, "macs": 2, "pieces": 4, "bacs": 1, "annonces": 1, "photos": 1, "ebay_annonces": 1,
                      "ebay_ventes": 1}
    assert conn.execute("SELECT COUNT(*) FROM historique").fetchone()[0] >= 14

    # Lot -> fournisseur, Mac, pièces : mêmes codes, mêmes liens, même traçabilité.
    lot = conn.execute("SELECT * FROM lots").fetchone()
    assert lot["code"] == "LOT-001" and lot["fournisseur"] == "Recyclage Nord" and lot["fournisseur_id"]
    mac = services.mac_par_code(conn, "MAC-001")
    assert mac["numero_serie"] == "C02XK0AAJ1WK" and mac["diagnostic"] == "defectueux"
    p1 = services.piece_par_code(conn, "P-000001")
    assert p1["mac_code"] == "MAC-001" and p1["lot_code"] == "LOT-001" and p1["bac_code"] == "BAC-ECR-01"
    assert p1["emplacement"] == "Étagère A1" and p1["statut"] == "en_stock"
    p2 = services.piece_par_code(conn, "P-000002")
    assert p2["dommage"] == 1 and p2["dommage_note"] == "rayure"
    assert [services.piece_par_code(conn, c)["statut"] for c in ("P-000003", "P-000004")] == ["vendue", "vendue"]
    # Diagnostic de l'ancienne version repris dans le diagnostic détaillé (batterie gonflée).
    diag = {r["nom"]: (r["etat"], r["commentaire"]) for r in conn.execute(
        "SELECT pt.nom, d.etat, d.commentaire FROM diagnostics d JOIN points_diagnostic pt ON pt.id = d.point_id"
        " WHERE d.mac_id = ?", (mac["id"],))}
    assert diag["Batterie"] == ("defectueux", "gonflée")
    assert ("ok", "touche Q dure") in diag.values()
    # Pièces reprises : grade et référence du Mac inconnus -> jamais mélangées sous une même annonce.
    assert produits.produit_de_piece(conn, p1) is None
    categorie = conn.execute("SELECT * FROM categories WHERE id = ?", (p1["categorie_id"],)).fetchone()
    assert produits.a_completer(categorie, p1, produits.lire_attributs(p1)) == ["référence du Mac (A1466…)", "grade"]
    annonce = conn.execute("SELECT * FROM annonces").fetchone()
    assert annonce["piece_id"] == p1["id"] and annonce["annonce_id"] == "111222333444" and annonce["statut"] == "publiee"
    assert conn.execute("SELECT fichier FROM photos").fetchone()[0] == "P-000001_1.jpg"
    vente = conn.execute("SELECT * FROM ebay_ventes").fetchone()
    assert vente["commande_id"] == "09-11111-22222" and vente["acheteur"] == "ancien_client"
    # Réglages conservés (imprimante Zebra réseau), nouveaux réglages ajoutés.
    params = services.parametres(conn)
    assert params["imprimante_mode"] == "zebra_reseau" and params["imprimante_ip"] == "192.168.1.50"
    assert params["dymo_rouleau_pieces"] == "gauche"
    # De nouveaux numéros continuent après les anciens.
    assert services.prochain_numero(conn, "PIECE") == 5
    conn.close()

    # Toutes les pages s'ouvrent sur la base migrée.
    client = app.test_client()
    client.set_cookie("operateur", "Test")
    for url in ["/", "/lots", "/lots/LOT-001", "/macs", "/macs/MAC-001", "/macs/MAC-001/diagnostic",
                "/macs/MAC-001/demontage", "/pieces/P-000001", "/pieces/P-000003", "/produits", "/bacs",
                "/bacs/BAC-ECR-01", "/ebay", "/ebay?onglet=pieces", "/ventes", "/historique", "/impressions",
                "/parametres", "/scan"]:
        assert client.get(url).status_code == 200, url

    assert "à compléter" in client.get("/pieces/P-000001").get_data(as_text=True)

    # On précise le Mac puis le grade : la pièce rejoint son produit.
    conn = db.connecter(app.config["CHEMIN_DB"])
    atelier.mettre_a_jour_mac(conn, "Ali", services.mac_par_code(conn, "MAC-001"), {"reference": "A1466", "couleur": "Argent"})
    atelier.modifier_piece(conn, "Ali", services.piece_par_code(conn, "P-000001"), grade="B")
    conn.commit()
    pr = produits.produit_de_piece(conn, services.piece_par_code(conn, "P-000001"))
    assert pr and pr["reference"] == "A1466" and pr["grade"] == "B" and pr["disponibles"] == 1
    conn.close()

    # Redémarrer ne refait pas la migration ni une nouvelle copie.
    create_app(ancienne, port=8765)
    assert len([x for x in sauvegardes.lister(ancienne) if x["type"] == "avant-maj"]) == 1


def test_v3_pied_de_description(conn):
    """1.0 → 1.1 : l'ancien pied livré (« Pièce d'origine » pour tout) est corrigé, un texte personnalisé est gardé."""
    ancien = "Pièce d'origine démontée dans notre atelier, contrôlée et emballée avec soin. Expédition rapide et suivie."
    conn.execute("INSERT OR REPLACE INTO parametres (cle, valeur) VALUES ('ebay_pied_description', ?)", (ancien,))
    conn.commit()
    migrations._v3(conn)
    assert conn.execute("SELECT valeur FROM parametres WHERE cle = 'ebay_pied_description'").fetchone()[0] \
        .startswith("Pièce démontée dans notre atelier")
    perso = "Pièce d'origine Apple, testée par nos soins."
    conn.execute("UPDATE parametres SET valeur = ? WHERE cle = 'ebay_pied_description'", (perso,))
    conn.commit()
    migrations._v3(conn)  # rejouer la migration ne change rien
    assert conn.execute("SELECT valeur FROM parametres WHERE cle = 'ebay_pied_description'").fetchone()[0] == perso


# --------------------------------------------------------------------------
# Version 1.0.0 -> 1.1.0
# --------------------------------------------------------------------------

SOURCE_V100 = Path(__file__).parent / "fixtures" / "base_v100.db"
"""Créée avec le code de la version 1.0.0 (commit f6ada69), sans aucun appel réel à eBay : 2 palettes, 5 Mac (3 A1466
démontés, 1 A1708 diagnostiqué, 1 en attente), 6 pièces dont 2 rangées, 4 produits, une annonce publiée (faux eBay) avec
une vente préparée au Zebra, une vente au comptoir, 2 photos, 2 impressions (une faite, une en attente), réglages DYMO
choisis, une fiche Apple ajoutée et déclarée vérifiée, un numéro de carte mère saisi."""

TABLES_V100 = ("lots", "fournisseurs", "macs", "diagnostics", "pieces", "groupes", "produits", "bacs", "annonces",
               "photos", "impressions", "ebay_annonces", "ebay_ventes", "ventes_pieces", "documents", "compteurs")


def test_migration_depuis_la_version_1_0_0(tmp_path, ebay):  # noqa: F811 - fixture
    dossier = tmp_path / "donnees"
    dossier.mkdir()
    shutil.copy(SOURCE_V100, dossier / "stock.db")
    avant = sqlite3.connect(f"file:{dossier / 'stock.db'}?mode=ro", uri=True)
    assert avant.execute("PRAGMA user_version").fetchone()[0] == 2
    lignes_avant = {t: sorted(map(tuple, avant.execute(f"SELECT * FROM {t}"))) for t in TABLES_V100}
    params_avant = dict(avant.execute("SELECT cle, valeur FROM parametres"))
    historique_avant = avant.execute("SELECT COUNT(*) FROM historique").fetchone()[0]
    avant.close()

    app = create_app(dossier, port=8765)
    app.config["TESTING"] = True
    assert app.config["DEMO"] is False  # une vraie base n'est jamais prise pour la démonstration
    conn = db.connecter(app.config["CHEMIN_DB"])
    assert conn.execute("PRAGMA user_version").fetchone()[0] == migrations.VERSION
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

    # Copie complète avant la mise à jour : la base 1.0 telle quelle, restaurable.
    copies = [x for x in sauvegardes.lister(dossier) if x["type"] == "avant-maj"]
    assert len(copies) == 1
    v = sauvegardes.verifier_archive(copies[0]["chemin"])
    assert v["ok"] and v["version"] == 2 and v["comptes"]["pieces"] == 6 and v["comptes"]["macs"] == 5

    # Aucune ligne perdue ni modifiée dans les données de l'atelier (les nouvelles colonnes s'ajoutent à la fin).
    for t, lignes in lignes_avant.items():
        apres = sorted(tuple(r)[:len(lignes[0])] if lignes else tuple(r) for r in conn.execute(f"SELECT * FROM {t}"))
        assert apres == lignes, t
    assert conn.execute("SELECT COUNT(*) FROM historique").fetchone()[0] >= historique_avant
    # Réglages gardés à l'identique, sauf l'ancien pied de description livré (corrigé : il disait « d'origine »).
    params = services.parametres(conn)
    changes = {k for k, val in params_avant.items() if params.get(k) != val}
    assert changes <= {"ebay_pied_description", "apple_reference_version"}, changes
    assert params["impression_auto"] == "1" and params["dymo_imprimante"] == "DYMO LabelWriter 450 Twin Turbo"
    assert params["dymo_gauche_largeur_mm"] == "54" and params["dymo_rouleau_pieces"] == "gauche"

    # Traçabilité intacte : lot -> Mac -> pièce -> produit -> bac, vente eBay préparée au Zebra.
    p2 = services.piece_par_code(conn, "P-000002")
    assert (p2["lot_code"], p2["mac_code"], p2["bac_code"], p2["emplacement"]) == (
        "LOT-001", "MAC-002", "BAC-ECR-01", "Étagère A2")
    assert [x["code"] for x in produits_ebay.pieces_de_vente(conn, "12-00001-00001", "L1")] == ["P-000001"]
    assert services.piece_par_code(conn, "P-000001")["statut"] == "vendue"
    pr = produits.produit_par_code(conn, "PR-00001")
    assert pr["disponibles"] == 2 and float(pr["prix"]) == 79.9
    annonce = conn.execute("SELECT * FROM annonces WHERE produit_id = ?", (pr["id"],)).fetchone()
    assert annonce["statut"] == "publiee" and annonce["annonce_id"] == "390000000001"
    p5 = services.piece_par_code(conn, "P-000005")
    assert p5["dommage"] == 1 and p5["dommage_note"] == "ne démarre pas"
    assert [r["statut"] for r in conn.execute("SELECT statut FROM impressions ORDER BY id")] == ["imprimee", "en_attente"]

    # Base Apple : la déclaration « vérifiée » de l'utilisateur est gardée, la référence livrée ne l'est plus d'office.
    fiche = conn.execute("SELECT * FROM apple_modeles WHERE reference = 'A9998'").fetchone()
    info = {x["champ"]: x for x in apple.provenance(conn, apple.modele(conn, fiche["id"]))}
    assert info["ecran"]["statut"] == "verifie" and info["ecran"]["source"] == "facture fournisseur"
    assert conn.execute("SELECT COUNT(*) FROM apple_modeles WHERE origine = 'reference' AND verifie = 1").fetchone()[0] == 0
    carte = conn.execute("SELECT * FROM apple_cartes_meres WHERE numero = '820-00875'").fetchone()
    assert carte["numero_statut"] == "possible"

    # Rentabilité calculée sur les données de la 1.0 : prix d'achat saisi, vente eBay connue, vente au comptoir
    # sans montant signalée comme telle (rien d'inventé), stock sans prix compté à part.
    b = rentabilite.Calcul(conn).bilan_lot(services.lot_par_code(conn, "LOT-001")["id"])
    assert (b.achat, b.sans_cout, b.ventes, b.nb_vendues, b.vendues_sans_montant) == (1500.0, 0, 79.9, 1, 1)
    assert b.stock_sans_prix == 2

    # Le travail continue : numéros à la suite, démontage du Mac resté en attente.
    mac5 = services.mac_par_code(conn, "MAC-005")
    ecr = conn.execute("SELECT id FROM categories WHERE code = 'ECR'").fetchone()[0]
    atelier.enregistrer_diagnostic(conn, "Ali", mac5, {}, {"ram": "8", "ssd": "256"})
    crees = atelier.appliquer_demontage(conn, "Ali", services.mac_par_code(conn, "MAC-005"), {ecr: {
        "decision": "vente", "quantite": 1, "grade": "B", "origine": "inconnue"}}, imprimer=False)["crees"]
    assert crees == ["P-000007"]
    assert services.creer_bac(conn, "Ali", ecr) == "BAC-ECR-02"
    conn.commit()
    conn.close()

    client = app.test_client()
    client.set_cookie("operateur", "Test")
    for url in ["/", "/lots/LOT-001", "/lots/LOT-002", "/macs/MAC-001", "/macs/MAC-004/diagnostic", "/pieces/P-000002",
                "/produits/PR-00001", "/bacs/BAC-ECR-01", "/ebay", "/ebay/revue", "/ventes", "/rentabilite",
                "/apple", "/impressions", "/photos/manquantes", "/parametres/sauvegardes", "/scan"]:
        r = client.get(url)
        assert r.status_code == 200, url
        assert "bandeau-demo" not in r.get_data(as_text=True), url
    assert ebay.appels == []  # ouvrir les pages n'appelle jamais eBay

    # Redémarrer : pas de nouvelle migration ni de nouvelle copie.
    create_app(dossier, port=8765)
    assert len([x for x in sauvegardes.lister(dossier) if x["type"] == "avant-maj"]) == 1
