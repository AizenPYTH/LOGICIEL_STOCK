"""Rentabilité des palettes : montants connus et estimés séparés, aucune répartition arbitraire.

Les ventes sont simulées avec des commandes eBay au format de l'API (aucun appel réseau).
"""

import pytest

from stock import produits, rentabilite, services
from stock.ebay import produits_ebay, synchro
from stock.services import ErreurMetier
from test_ebay import configurer
from test_produits_ebay import ecrans_identiques


def commande(numero, lignes, frais=None, date="2026-12-10T10:00:00.000Z"):
    c = {"orderId": f"12-0000{numero}", "orderFulfillmentStatus": "NOT_STARTED", "buyer": {"username": "client"},
         "creationDate": date,
         "lineItems": [{"lineItemId": f"L{i}", "sku": sku, "title": "Écran", "quantity": q,
                        "total": {"value": total, "currency": "EUR"}} for i, (sku, q, total) in enumerate(lignes, 1)]}
    if frais is not None:
        c["totalMarketplaceFee"] = {"value": frais, "currency": "EUR"}
    return c


def palette_avec_vente(conn, frais="10.50"):
    """Palette (1500 € d'achat) : 2 écrans identiques affichés à 80 €, un vendu 79,90 €."""
    configurer(conn)
    pr, codes = ecrans_identiques(conn, 2)
    produits_ebay.preparer(conn, "Ali", [pr["code"]])
    a = produits_ebay.brouillon(conn, pr)
    produits_ebay.enregistrer(conn, "Ali", pr, {**a, "prix": "80"})
    synchro.traiter_commande(conn, commande(1, [(pr["code"], 1, "79.90")], frais))
    conn.commit()
    lot_id = services.mac_par_code(conn, services.piece_par_code(conn, codes[0])["mac_code"])["lot_id"]
    return conn.execute("SELECT * FROM lots WHERE id = ?", (lot_id,)).fetchone(), pr


def test_marge_d_une_palette_frais_ebay_connus(conn):
    lot, pr = palette_avec_vente(conn)
    rentabilite.ajouter_frais(conn, "Ali", lot, "transport", "Palette DHL", "100", "2026-12-02")
    v = conn.execute("SELECT * FROM ebay_ventes").fetchone()
    assert v["frais_ebay"] == 10.5 and v["frais_source"] == "ebay"
    b = rentabilite.Calcul(conn).bilan_lot(lot["id"])
    assert (b.achat, b.frais_lot, b.ventes, b.nb_vendues) == (1500.0, 100.0, 79.9, 1)
    assert b.frais_ebay_reels == 10.5 and b.frais_ebay_estimes == 0
    # Tout est connu : marge réalisée exacte, sans part estimée.
    assert b.marge_realisee == round(79.9 - 1600 - 10.5, 2) and b.part_estimee == 0
    assert b.reste_a_couvrir == round(1600 + 10.5 - 79.9, 2)
    # Le stock (1 écran à 80 €) est estimé au prix affiché ; frais estimés au taux constaté (10,50 / 79,90).
    calc = rentabilite.Calcul(conn)
    assert calc.source_taux == "constaté" and calc.constate["taux"] == round(100 * 10.5 / 79.9, 2)
    assert b.nb_stock == 1 and b.stock_valeur == 80.0
    assert b.frais_stock_estimes == round(80 * calc.taux / 100, 2)
    assert b.marge_finale == round(b.marge_realisee + 80 - b.frais_stock_estimes, 2)


def test_frais_inconnus_jamais_inventes(conn):
    lot, pr = palette_avec_vente(conn, frais=None)
    b = rentabilite.Calcul(conn).bilan_lot(lot["id"])
    # eBay n'a pas donné les frais et aucun taux n'est réglé : ni zéro supposé, ni estimation.
    assert b.frais_ebay_reels == 0 and b.frais_ebay_estimes == 0 and b.frais_ebay_inconnus == 1
    assert b.frais_stock_estimes == 0
    # Avec un taux réglé, l'estimation apparaît, séparée des montants connus.
    rentabilite.enregistrer_reglages(conn, "Ali", "aucune", "12", "0,35", "6,5")
    b = rentabilite.Calcul(conn).bilan_lot(lot["id"])
    assert b.frais_ebay_estimes == round(79.9 * 0.12 + 0.35, 2) and b.frais_ebay_inconnus == 0
    assert b.envoi_estime == 6.5 and b.envoi_stock_estime == 6.5
    assert b.part_estimee == round(b.frais_ebay_estimes + 6.5, 2)
    # Les frais arrivent ensuite avec la commande : le connu remplace l'estimé.
    synchro.traiter_commande(conn, commande(1, [(pr["code"], 1, "79.90")], "11.20"))
    b = rentabilite.Calcul(conn).bilan_lot(lot["id"])
    assert b.frais_ebay_reels == 11.2 and b.frais_ebay_estimes == 0


def test_palette_sans_prix_d_achat(conn):
    lot, _ = palette_avec_vente(conn)
    conn.execute("UPDATE lots SET prix_achat = NULL WHERE id = ?", (lot["id"],))
    autre, _ = ecrans_identiques(conn, 1)
    calc = rentabilite.Calcul(conn)
    b = calc.bilan_lot(lot["id"])
    assert b.marge_realisee is None and b.marge_finale is None and b.ventes == 79.9
    total = calc.total()
    # La palette sans prix n'est pas comptée à zéro : elle est exclue de la marge, et signalée.
    assert total.exclues == 1
    assert total.marge_realisee == sum(calc.bilan_lot(i).marge_realisee for i in calc.lots if i != lot["id"])
    assert total.ventes == 79.9


def test_frais_d_une_commande_a_plusieurs_lignes(conn):
    configurer(conn)
    a, _ = ecrans_identiques(conn, 2, "A")
    b, _ = ecrans_identiques(conn, 1, "B")
    synchro.traiter_commande(conn, commande(2, [(a["code"], 2, "150.00"), (b["code"], 1, "50.00")], "20.00"))
    lignes = {r["ligne_id"]: r for r in conn.execute("SELECT * FROM ebay_ventes")}
    # eBay ne donne que le total : réparti au prorata des montants, et marqué comme tel.
    assert lignes["L1"]["frais_ebay"] == 15.0 and lignes["L2"]["frais_ebay"] == 5.0
    assert lignes["L1"]["frais_source"] == lignes["L2"]["frais_source"] == "ebay_reparti"
    calc = rentabilite.Calcul(conn)
    lot_a = services.mac_par_code(conn, conn.execute(
        "SELECT m.code FROM pieces p JOIN macs m ON m.id = p.mac_id WHERE p.groupe_id = ?", (a["groupe_id"],)).fetchone()[0])
    bilan = calc.bilan_lot(lot_a["lot_id"])
    # Quantité 2 : chaque pièce compte pour la moitié de la ligne.
    assert bilan.ventes == 150.0 and bilan.nb_vendues == 2 and bilan.frais_ebay_reels == 15.0
    # Par mois : des pièces, pas des lignes de commande (2 + 1).
    assert calc.mois()[0]["nb_ventes"] == 3


def test_methodes_de_repartition_par_modele(conn):
    lot, _ = palette_avec_vente(conn)
    calc = rentabilite.Calcul(conn)
    a1466 = next(g for g in calc.modeles() if g["reference"] == "A1466")["bilan"]
    # Par défaut, aucune répartition : ventes exactes, pas de marge par modèle.
    assert a1466.ventes == 79.9 and a1466.marge_realisee is None and a1466.sans_cout == 2
    rentabilite.enregistrer_reglages(conn, "Ali", "par_mac", "", "", "")
    g = next(g for g in rentabilite.Calcul(conn).modeles() if g["reference"] == "A1466")["bilan"]
    assert g.cout_estime == 1500.0 and g.achat == 0 and g.part_estimee >= 1500
    rentabilite.enregistrer_reglages(conn, "Ali", "valeur_vente", "", "", "")
    g = next(g for g in rentabilite.Calcul(conn).modeles() if g["reference"] == "A1466")["bilan"]
    assert g.cout_estime == 1500.0  # un seul modèle dans la palette : tout lui revient
    # Prix saisi Mac par Mac : connu là où il est saisi, inconnu ailleurs.
    rentabilite.enregistrer_reglages(conn, "Ali", "prix_mac", "", "", "")
    macs = conn.execute("SELECT id FROM macs WHERE lot_id = ? ORDER BY id", (lot["id"],)).fetchall()
    conn.execute("UPDATE macs SET prix_achat = 700 WHERE id = ?", (macs[0]["id"],))
    g = next(g for g in rentabilite.Calcul(conn).modeles() if g["reference"] == "A1466")["bilan"]
    assert g.achat == 700 and g.sans_cout == 1 and g.marge_realisee is None
    from stock import atelier
    mac = conn.execute("SELECT * FROM macs WHERE id = ?", (macs[1]["id"],)).fetchone()
    with pytest.raises(ErreurMetier):
        atelier.mettre_a_jour_mac(conn, "Ali", mac, {"prix_achat": "huit cents"})
    atelier.mettre_a_jour_mac(conn, "Ali", mac, {"prix_achat": "800,00"})
    g = next(g for g in rentabilite.Calcul(conn).modeles() if g["reference"] == "A1466")["bilan"]
    assert g.achat == 1500 and g.sans_cout == 0 and g.marge_realisee == round(79.9 - 1500 - 10.5, 2)
    with pytest.raises(ErreurMetier):
        rentabilite.enregistrer_reglages(conn, "Ali", "au_hasard", "", "", "")
    with pytest.raises(ErreurMetier, match="entre 0 et 50"):
        rentabilite.enregistrer_reglages(conn, "Ali", "aucune", "80", "", "")


def test_vue_par_mois_et_par_fournisseur(conn):
    lot, pr = palette_avec_vente(conn)
    rentabilite.ajouter_frais(conn, "Ali", lot, "douane", "", "40", "2026-11-28")
    # Une vente d'une ancienne annonce, reliée à aucune pièce.
    synchro.traiter_commande(conn, commande(3, [("ANCIEN-SKU", 1, "25.00")], "3.00", "2026-11-15T10:00:00.000Z"))
    calc = rentabilite.Calcul(conn)
    mois = {m["mois"]: m for m in calc.mois()}
    assert mois["2026-12"]["achats"] == 1500 and mois["2026-12"]["ventes"] == 79.9 and mois["2026-12"]["nb_ventes"] == 1
    assert mois["2026-11"]["frais_lots"] == 40 and mois["2026-11"]["ventes"] == 25.0
    assert mois["2026-11"]["non_reliees"] == 25.0 and mois["2026-11"]["frais_reels"] == 3.0
    assert mois["2026-12"]["resultat"] == round(79.9 - 1500 - 10.5, 2)
    assert calc.non_reliees() == {"n": 1, "montant": 25.0}
    # La vente non reliée ne gonfle aucune palette.
    assert calc.bilan_lot(lot["id"]).ventes == 79.9
    f = calc.fournisseurs()
    assert len(f) == 1 and f[0]["nom"] == "Fournisseur Test" and f[0]["bilan"].frais_lot == 40


def test_frais_du_lot_controles(conn):
    lot, _ = palette_avec_vente(conn)
    with pytest.raises(ErreurMetier, match="montant"):
        rentabilite.ajouter_frais(conn, "Ali", lot, "transport", "", "0")
    with pytest.raises(ErreurMetier):
        rentabilite.ajouter_frais(conn, "Ali", lot, "cadeau", "", "10")
    with pytest.raises(ErreurMetier, match="nombre"):
        rentabilite.ajouter_frais(conn, "Ali", lot, "transport", "", "abc")
    rentabilite.ajouter_frais(conn, "Ali", lot, "reparation", "Nappes neuves", "12,40")
    f = rentabilite.frais_du_lot(conn, lot["id"])
    assert [(x["libelle"], x["montant"], x["date"]) for x in f] == [("Nappes neuves", 12.4, lot["date_reception"])]
    rentabilite.supprimer_frais(conn, "Ali", lot, f[0]["id"])
    assert rentabilite.frais_du_lot(conn, lot["id"]) == []
    assert any("Frais supprimé" in h["action"] for h in services.historique(conn, lot["code"], 10))


def test_pages_rentabilite(app, client, conn):
    app.config["PAGE_ERREUR"] = True
    lot, pr = palette_avec_vente(conn)
    for vue in ("palettes", "fournisseurs", "modeles", "mois"):
        r = client.get(f"/rentabilite?vue={vue}")
        assert r.status_code == 200, vue
    page = client.get("/rentabilite").get_data(as_text=True)
    assert lot["code"] in page and "≈" in page and "Marge réalisée" in page
    r = client.post("/rentabilite?vue=modeles", data={"methode": "par_mac", "taux_ebay": "12,9", "fixe_ebay": "",
                                                      "envoi": "5"}, follow_redirects=True)
    assert "Réglages du calcul enregistrés" in r.get_data(as_text=True)
    assert rentabilite.reglages(conn) == {"methode": "par_mac", "taux_ebay": 12.9, "fixe_ebay": None, "envoi": 5.0}
    r = client.post("/rentabilite", data={"methode": "aucune", "taux_ebay": "abc"}, follow_redirects=True)
    assert "nombre" in r.get_data(as_text=True) and rentabilite.reglages(conn)["taux_ebay"] == 12.9
    # Page de la palette : carte rentabilité, ajout et suppression d'un frais.
    r = client.post(f"/lots/{lot['code']}/frais", data={"type": "transport", "montant": "90", "libelle": "Transporteur"},
                    follow_redirects=True)
    page = r.get_data(as_text=True)
    assert "Frais ajouté" in page and 'id="rentabilite"' in page and "Transporteur" in page
    fid = rentabilite.frais_du_lot(conn, lot["id"])[0]["id"]
    client.post(f"/lots/{lot['code']}/frais", data={"supprimer": str(fid)})
    assert rentabilite.frais_du_lot(conn, lot["id"]) == []
    assert client.post("/lots/LOT-999/frais", data={}).status_code == 404
