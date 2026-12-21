"""Numéros Apple 661-… convertis en référence A… et pièces achetées seules (sans palette ni facture)."""

import pytest
from test_atelier_v2 import categorie, macs_recus

from stock import apple, atelier, reception, services
from stock.services import ErreurMetier


def test_table_661():
    assert apple.reference_depuis_661("661-05095") == "A1706" or apple.piece_661("661-05095")["references"]
    assert set(apple.piece_661("661 05095")["references"]) == {"A1706", "A1708"}
    assert apple.reference_depuis_661("Écran 661-15732 gris") == "A2251" or \
        "A2251" in apple.piece_661("661-15732")["references"]
    inconnu = apple.piece_661("661-99999")
    assert inconnu and not inconnu["connu"] and "à compléter" in apple.decrire_661(inconnu)
    assert apple.piece_661("A1706") is None and apple.piece_661("1661-0509") is None


def test_lecture_ligne_reception_convertit_le_661(conn):
    ligne = reception.lire_ligne(conn, "MacBook Pro 661-17548", 1)
    assert ligne["reference"] == "A2338" and ligne["lu_661"] and "661-17548" not in (ligne.get("modele") or "")


def test_recherche_et_scan(client, conn):
    page = client.get("/recherche?q=661-05095").get_data(as_text=True)
    assert "data-p661" in page and "A1706" in page and "A1708" in page
    r = client.post("/api/scan", json={"code": "661-05095"})
    assert r.json["ok"] and "A1706" in r.json["message"]


def test_fiche_mac_refuse_un_661_ambigu(conn):
    mac = macs_recus(conn, "1 A1466")[0]
    with pytest.raises(ErreurMetier):
        atelier.mettre_a_jour_mac(conn, "Ali", mac, {"reference": "661-05095"})


def test_piece_seule_avec_661(client, conn):
    ecr = categorie(conn, "ECR")["id"]
    r = atelier.ajouter_piece_seule(conn, "Ali", ecr, "661-17548", quantite=2, grade_esthetique="A",
                                    provenance="Leboncoin", prix_achat="80", imprimer=False)
    conn.commit()
    assert r["reference"] == "A2338" and len(r["pieces"]) == 2
    p = services.piece_par_code(conn, r["pieces"][0])
    assert p["statut"] == "en_stock" and p["grade"] == "A" and p["origine"] == "inconnue" and p["mac_statut"] == "piece_seule"
    lot = services.lot_par_code(conn, r["lot"])
    assert lot["type"] == "unite" and lot["prix_achat"] == 80
    # Le support n'est pas un MacBook : ni dans la liste, ni dans les comptes
    assert r["mac"] not in client.get("/macs").get_data(as_text=True)
    assert services.statistiques(conn)["macs"] == 0
    assert next(x for x in services.lots(conn) if x["code"] == r["lot"])["nb_macs"] == 0
    fiche = client.get(f"/pieces/{p['code']}").get_data(as_text=True)
    assert "achetée seule" in fiche and "661-17548" not in fiche
    assert "Achats à l&#39;unité" in client.get("/lots").get_data(as_text=True)
    assert p["code"] in client.get(f"/lots/{r['lot']}").get_data(as_text=True)


def test_piece_seule_original_demande_une_preuve(conn):
    ecr = categorie(conn, "ECR")["id"]
    with pytest.raises(ErreurMetier):
        atelier.ajouter_piece_seule(conn, "Ali", ecr, "A1466", origine="apple", imprimer=False)
    with pytest.raises(ErreurMetier):
        atelier.ajouter_piece_seule(conn, "Ali", ecr, "", imprimer=False)
    with pytest.raises(ErreurMetier):
        atelier.ajouter_piece_seule(conn, "Ali", ecr, "661-05095", imprimer=False)   # ambigu A1706 / A1708


def test_page_ajouter_piece_seule(client, conn):
    page = client.get("/pieces/ajouter?reference=661-17548").get_data(as_text=True)
    assert "data-piece-seule" in page and "data-p661" in page
    ecr = categorie(conn, "ECR")["id"]
    r = client.post("/pieces/ajouter", data={"categorie_id": ecr, "reference": "A1466", "quantite": "1",
                                             "etat_technique": "fonctionnel", "grade_esthetique": "B",
                                             "origine": "inconnue"})
    assert r.status_code == 302 and "/pieces/P-" in r.headers["Location"]
