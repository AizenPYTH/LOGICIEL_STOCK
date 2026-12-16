"""Mise à jour d'une vraie base de la version 0.3.0 : aucune donnée perdue, tout reste utilisable.

tests/fixtures/base_v030.db a été créée avec le code de la version 0.3.0 (palette, 2 Mac,
diagnostic, 4 pièces dont une rangée, une vendue au comptoir, une vendue sur eBay, un bac,
une annonce publiée avec photo, une vente eBay, réglages d'impression Zebra).
"""

import shutil
from pathlib import Path

import pytest

from stock import atelier, create_app, db, migrations, produits, sauvegardes, services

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
