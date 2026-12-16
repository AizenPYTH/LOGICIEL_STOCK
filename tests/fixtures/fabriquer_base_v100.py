# Script qui a fabriqué base_v100.db. Il ne tourne que dans une copie de la version 1.0.0 (commit f6ada69) :
#   git worktree add ../v100 f6ada69 && cp tests/fixtures/fabriquer_base_v100.py ../v100/tests/test_fabriquer_base_v100.py
#   cd ../v100 && SORTIE_V100=$PWD/base_v100.db python -m pytest -q tests/test_fabriquer_base_v100.py
# eBay n'y est jamais appelé : faux transport des tests de la 1.0.0.

"""Fabrique tests/fixtures/base_v100.db avec le code de la version 1.0.0 (pas de vraie publication : faux eBay)."""

import os
import sqlite3

from test_atelier_v2 import categorie, macs_recus
from test_ebay import JPEG, configurer, ebay  # noqa: F401
from test_produits_ebay import preparer_publication

import outils
from stock import apple, impression, photos, produits, services
from stock.ebay import produits_ebay, synchro

SORTIE = os.environ["SORTIE_V100"]


def test_fabriquer(conn, ebay, tmp_path):  # noqa: F811
    # Palette 1 : 3 A1466 démontés, écrans regroupés dans un produit publié (faux eBay), une vente préparée.
    pr, codes = preparer_publication(conn, ebay, tmp_path)
    produits_ebay.publier(conn, "Ali", pr, tmp_path)
    mac1 = services.mac_par_code(conn, "MAC-001")
    bat, tc, cm = categorie(conn, "BAT")["id"], categorie(conn, "TC")["id"], categorie(conn, "CM")["id"]
    autres = outils.demonter(conn, "Sam", mac1, [
        {"categorie_id": bat, "grade": "B"},
        {"categorie_id": tc, "grade": "A"},
        {"categorie_id": cm, "dommage": True, "dommage_note": "ne démarre pas"},
    ])
    par_cat = {services.piece_par_code(conn, c)["categorie_id"]: c for c in autres}
    autres = [par_cat[bat], par_cat[tc], par_cat[cm]]
    bac_ecr = services.creer_bac(conn, "Ali", categorie(conn, "ECR")["id"], "Étagère A2", zone="Atelier")
    bac_bat = services.creer_bac(conn, "Ali", bat, "Étagère B1", zone="Atelier")
    services.ranger(conn, "Ali", codes[1], bac_ecr)
    services.ranger(conn, "Ali", autres[0], bac_bat)
    conn.commit()
    commande = {"orderId": "12-00001-00001", "orderFulfillmentStatus": "NOT_STARTED", "buyer": {"username": "client1"},
                "creationDate": "2026-12-10T10:00:00.000Z",
                "lineItems": [{"lineItemId": "L1", "sku": "PR-00001", "legacyItemId": "390000000001", "title": "Écran",
                               "quantity": 1, "total": {"value": "79.90", "currency": "EUR"}}]}
    synchro.traiter_commande(conn, commande)
    produits_ebay.preparer_piece(conn, "Ali", codes[0])
    services.sortir_piece(conn, "Sam", autres[1], "vendue", "vente comptoir")

    # Palette 2 : 2 A1708, une diagnostiquée (écran défectueux), l'autre en attente.
    macs = macs_recus(conn, "2 A1708")
    outils.diagnostiquer(conn, "Ali", macs[0], {categorie(conn, "ECR")["id"]: ("defectueux", "lignes verticales")},
                         ram="8", ssd="256")

    # Photo d'une pièce, impressions (une imprimée, une en attente), réglage DYMO choisi.
    (tmp_path / "P-000006_1.jpg").write_bytes(JPEG)
    photos.ajouter(conn, "P-000006_1.jpg", piece_id=services.piece_par_code(conn, autres[0])["id"])
    ids = [impression.mettre_en_file(conn, [c], origine="auto", operateur="Ali") for c in (codes[1], autres[0])]
    impression.marquer_imprimees(conn, [ids[0]], "DYMO LabelWriter 450 Twin Turbo")
    services.enregistrer_parametres(conn, {"dymo_imprimante": "DYMO LabelWriter 450 Twin Turbo",
                                           "dymo_gauche_largeur_mm": "54", "dymo_gauche_hauteur_mm": "25"})

    # Base Apple : fiche ajoutée et déclarée vérifiée par l'utilisateur, numéro de carte mère saisi.
    conn.execute(
        "INSERT INTO apple_modeles (reference, famille, annee, periode, ecran, source, verifie, origine, modifie, maj_le)"
        " VALUES ('A9998', 'MacBook Pro', 2031, '2031', 'Retina', 'facture fournisseur', 1, 'utilisateur', 1,"
        " '2026-12-01 10:00:00')")
    a1708 = next(m for m in apple.modeles(conn, "A1708"))
    conn.execute("UPDATE apple_cartes_meres SET numero = '820-00875' WHERE id = (SELECT MIN(id) FROM apple_cartes_meres"
                 " WHERE modele_id = ?)", (a1708["id"],))
    conn.commit()

    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
    if os.path.exists(SORTIE):
        os.remove(SORTIE)
    cible = sqlite3.connect(SORTIE)
    conn.backup(cible)
    cible.execute("PRAGMA journal_mode = DELETE")
    cible.execute("VACUUM")
    cible.close()
    print({t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in
           ("lots", "macs", "pieces", "produits", "bacs", "annonces", "photos", "impressions", "ebay_annonces",
            "ebay_ventes", "diagnostics", "historique")})
    print(produits.produit_par_code(conn, "PR-00001")["disponibles"])
