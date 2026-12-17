"""Factures fournisseurs en PDF (format tableau, type Foxway).

La facture d'essai (tests/fixtures/facture_tableau_exemple.pdf) est FICTIVE : même mise
en page qu'une facture Foxway (colonnes, ligne coupée par le saut de page, frais de
port, totaux), sans aucune donnée réelle.
"""
from __future__ import annotations

import io
from pathlib import Path

import pytest

from stock import factures, reception, services

pytest.importorskip("pdfplumber")

FACTURE = Path(__file__).parent / "fixtures" / "facture_tableau_exemple.pdf"


@pytest.fixture
def lu(conn):
    return factures.lire(conn, FACTURE.read_bytes())


def test_entete_frais_et_totaux(lu):
    f = lu["facture"]
    assert f["numero"] == "9900123" and f["pro_forma"] and f["date"] == "2026-12-02"
    assert f["fournisseur"] == "Grossiste Exemple OU" and f["devise"] == "EUR"
    assert f["frais"] == [{"libelle": "Not Specified Fixed shipping", "montant": 50.0, "type": "transport"}]
    assert f["unites"] == 6 and f["total_articles"] == 360.2 and f["total_net"] == 410.2
    assert [c["ok"] for c in f["controles"]] == [True]


def ligne(lu, n):
    return next(x for x in lu["lignes"] if x["n"] == n)


def test_lignes_rangees_par_reference_puis_couleur(lu, conn):
    # Par référence Apple (A1706, A1707, A1708, A1932), toutes années ensemble ; sans référence à la fin.
    assert [x["n"] for x in lu["lignes"]] == [4, 2, 1, 3, 5]          # pas l'ordre de la facture
    assert [x["reference"] for x in lu["lignes"]] == ["A1706", "A1707", "A1708", "A1932", None]
    noms = factures.apple.noms_references(conn)
    assert factures.titre_groupe(ligne(lu, 1), noms) == 'MacBook Pro 13.3" A1708 — Argent'
    # Deux années d'une même référence et couleur : un seul groupe.
    autre = dict(ligne(lu, 1), annee=2017, produit_facture='MacBook Pro (13" 2017, 2 TBT3)')
    assert factures.groupes_modele_couleur([ligne(lu, 1), autre], noms) == {'MacBook Pro 13.3" A1708 — Argent': 2}


def test_chaque_ligne_lue(lu):
    resume = [(x["reference"], x["annee"], x["quantite"], x["couleur"], x["grade"], x["ram_go"], x["ssd_go"],
               x["clavier"], x["prix_unitaire"]) for x in sorted(lu["lignes"], key=lambda x: x["n"])]
    assert resume == [
        ("A1708", 2016, 1, "Argent", None, 8, 256, "QWERTY (Scandinave)", 45.05),
        ("A1707", 2017, 2, "Gris sidéral", None, None, None, "QWERTY (US)", 45.05),   # disque détruit : SSD inconnu
        ("A1932", 2018, 1, "Or", "B", 8, 128, "QWERTZ (DE/CH)", 120.0),              # grade d'aspect donné
        ("A1706", 2017, 1, "Gris sidéral", None, 16, 512, "QWERTY (International)", 60.0),
        (None, 2017, 1, "Argent", None, 8, 128, "QWERTY (IT)", 45.05),               # 2 ou 4 ports ? à choisir
    ]
    assert ligne(lu, 5)["references_possibles"] == ["A1706", "A1708"]


def test_ligne_coupee_par_le_saut_de_page_recollee(lu):
    x = ligne(lu, 4)
    assert x["produit_facture"] == 'MacBook Pro (13" 2017, 4 TBT3)'
    details = dict(x["details_facture"])
    assert details["Batterie"] == "High Cycle Count" and details["Processeur"] == "Core i5-7267U"


def test_fonctionnement_garde_dans_les_notes_pas_en_grade(lu):
    x = ligne(lu, 2)
    notes = factures.notes_mac(lu["facture"], x)
    assert "Fonctionnement : No Power" in notes and "Disque : Drive destroyed" in notes
    assert "Défaut : LCD fault" in notes and "Prix : 45,05 €" in notes and "n° 9900123" in notes
    assert x["grade"] is None


@pytest.mark.parametrize("nom, reference, annee", [
    ('Apple MacBook (Retina, 12" Early 2015)', "A1534", 2015),
    ('Apple MacBook Air (Retina, 13" 2018)', "A1932", 2018),
    ('Apple MacBook Pro (13" 2016, 2 TBT3)', "A1708", 2016),
    ('Apple MacBook Pro (13" 2016, 4 TBT3)', "A1706", 2016),
    ('Apple MacBook Pro (13" 2018, 4 TBT3)', "A1989", 2018),
    ('Apple MacBook Pro (13" 2019, 2 TBT3)', "A2159", 2019),
    ('Apple MacBook Pro (13" 2020, 2 TBT3)', "A2289", 2020),
    ('Apple Macbook Pro (13" 2020, M1)', "A2338", 2020),
    ('Apple MacBook Pro (15" 2017)', "A1707", 2017),
    ('Apple MacBook Pro (15" 2019)', "A1990", 2019),
    ('MacBook Pro A1708 Space Gray', "A1708", None),
])
def test_modele_d_apres_le_nom(conn, nom, reference, annee):
    m = factures.modele_depuis_nom(conn, nom)
    assert (m["reference"], m["annee"]) == (reference, annee)


def test_modele_douteux_jamais_choisi_au_hasard(conn):
    m = factures.modele_depuis_nom(conn, 'Apple MacBook Pro (13" 2017)')
    assert m["reference"] is None and m["possibles"] == ["A1706", "A1708"]


@pytest.mark.parametrize("texte, valeur", [("5 205,00", 5205.0), ("45,05", 45.05), ("1.234,50", 1234.5),
                                           ("1,234.50", 1234.5), ("90,10 €", 90.1), ("", None)])
def test_montants(texte, valeur):
    assert factures.montant(texte) == valeur


def test_pdf_sans_tableau_lu_comme_avant(conn):
    from test_atelier_v2 import pdf_texte
    pytest.importorskip("pypdf")
    contenu = pdf_texte(["FACTURE 2026-118", "Qte 4 MacBook Air A1466 Silver"])
    lignes, facture = reception.lire_fichier_complet(conn, "facture.pdf", contenu)
    assert facture is None and [(x["reference"], x["quantite"]) for x in lignes if x["reference"]] == [("A1466", 4)]


def envoyer_facture(client, **champs):
    donnees = {"fournisseur": "", "date_reception": "2026-12-05", "texte": "",
               "liste": (io.BytesIO(FACTURE.read_bytes()), "PI-9900123.pdf"), **champs}
    return client.post("/reception", data=donnees, content_type="multipart/form-data")


def test_reception_d_une_facture_de_bout_en_bout(client, conn, app):
    r = envoyer_facture(client)
    assert r.status_code == 302 and "/reception/import/" in r.headers["Location"]
    lot = conn.execute("SELECT * FROM lots").fetchone()
    assert lot["fournisseur"] == "Grossiste Exemple OU" and lot["reference"] == "9900123"
    doc = conn.execute("SELECT * FROM documents WHERE lot_id = ?", (lot["id"],)).fetchone()
    assert doc["nom_origine"] == "PI-9900123.pdf"
    assert (Path(app.config["DOSSIER_DOCUMENTS"]) / doc["fichier"]).read_bytes() == FACTURE.read_bytes()

    page = client.get(r.headers["Location"]).get_data(as_text=True)
    assert "Facture Grossiste Exemple OU n° 9900123" in page
    assert '<div class="grade-fournisseur"' in page and ">Grade D</div>" in page and ">No Power</div>" in page
    assert "= total de la facture 410.20" in page
    assert "référence Apple à indiquer (A1706 ou A1708)" in page
    assert 'disabled' in page.split('value="valider"')[1][:80]       # erreur : création bloquée

    # On choisit la référence de la ligne douteuse, puis on crée les Mac.
    imp_id = int(r.headers["Location"].rstrip("/").rsplit("/", 1)[1])
    _, lignes = reception.lire_import(conn, imp_id)
    formulaire = {"action": "valider"}
    for i, x in enumerate(lignes):
        formulaire.update({f"reference_{i}": x["reference"] or "A1708", f"couleur_{i}": x["couleur"] or "",
                           f"grade_{i}": x["grade"] or "", f"quantite_{i}": str(x["quantite"]),
                           f"serie_{i}": "", f"annee_{i}": str(x["annee"] or ""), f"modele_{i}": str(x["modele_id"] or "")})
    r = client.post(f"/reception/import/{imp_id}", data=formulaire)
    assert r.status_code == 302

    macs = conn.execute("SELECT * FROM macs ORDER BY id").fetchall()
    assert len(macs) == 6
    # Créés rangés par référence puis couleur, toutes années ensemble (pas dans l'ordre de la facture) :
    # la ligne 5 (A1708 2017, référence choisie dans le tableau) rejoint la ligne 1 (A1708 2016, même couleur).
    assert [m["reference"] for m in macs] == ["A1706", "A1707", "A1707", "A1708", "A1708", "A1932"]
    assert [m["prix_achat"] for m in macs] == [60.0, 45.05, 45.05, 45.05, 45.05, 120.0]
    assert [m["grade"] for m in macs] == [None, None, None, None, None, "B"]
    assert [m["grade_fournisseur"] for m in macs] == ["Grade E", "No Power", "No Power", "Grade D", "Grade D",
                                                      "Working · aspect Grade B"]
    a1708, no_power = macs[3], macs[1]                    # ligne 1 de la facture ; ligne 2 (No Power)
    page_lot = client.get(f"/lots/{conn.execute('SELECT code FROM lots').fetchone()[0]}").get_data(as_text=True)
    # 4 groupes : les A1708 Argent de 2016 et de 2017 sont ensemble.
    assert "No Power" in page_lot and page_lot.count('class="intertitre"') == 4
    assert '<strong>MacBook Pro 13.3&#34; A1708 — Argent</strong> <span class="doux">· 2 Mac</span>' in page_lot
    assert "grade fournisseur : Grade D" in client.get(f"/macs/{a1708['code']}").get_data(as_text=True)
    # Recherche produit : traçabilité de la facture (n°, date, palette, prix, lien vers le PDF)
    carte = client.get(f"/recherche-produit?code={a1708['code']}").get_data(as_text=True)
    assert "Traçabilité — facture d&#39;achat" in carte or "Traçabilité — facture d'achat" in carte
    assert "n° 9900123" in carte and "02/12/2026" in carte and "45,05 €" in carte and "PI-9900123.pdf" in carte
    assert (a1708["ram_go"], a1708["ssd_go"], a1708["clavier"]) == (8, 256, "QWERTY (Scandinave)")
    assert a1708["processeur_id"] is not None          # seul i5 du A1708 2016 dans la base Apple
    assert "Fonctionnement : No Power" in no_power["notes"] and "LCD fault" in no_power["notes"]
    lot = conn.execute("SELECT * FROM lots").fetchone()
    assert lot["facture"] == "9900123" and lot["prix_achat"] == 360.2 and lot["quantite_annoncee"] == 6
    frais = conn.execute("SELECT type, libelle, montant, date FROM frais_lots").fetchall()
    assert [tuple(f) for f in frais] == [("transport", "Not Specified Fixed shipping", 50.0, "2026-12-02")]

    # La même facture importée une 2e fois dans la palette : frais et document pas en double.
    r = envoyer_facture(client, lot=lot["code"])
    assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1
    imp2 = int(r.headers["Location"].rstrip("/").rsplit("/", 1)[1])
    lot = services.lot_par_code(conn, lot["code"])
    _, lignes = reception.lire_import(conn, imp2)
    for x in lignes:
        x["reference"] = x["reference"] or "A1708"
    reception.valider_import(conn, "Test", lot, imp2, lignes)
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM frais_lots").fetchone()[0] == 1
    assert conn.execute("SELECT prix_achat FROM lots").fetchone()[0] == 360.2   # déjà rempli : pas écrasé


def test_fournisseur_obligatoire_sans_facture(client, conn):
    r = client.post("/reception", data={"fournisseur": "", "texte": "2 A1466"}, follow_redirects=True)
    assert "Indiquez le fournisseur" in r.get_data(as_text=True)
    assert conn.execute("SELECT COUNT(*) FROM lots").fetchone()[0] == 0


def test_facture_mise_dans_autres_documents_lue_quand_meme(client, conn):
    r = client.post("/reception", data={"fournisseur": "", "texte": "",
                                         "documents": (io.BytesIO(FACTURE.read_bytes()), "PI-9900123.pdf")},
                    content_type="multipart/form-data")
    assert "/reception/import/" in r.headers["Location"]
    lot = conn.execute("SELECT * FROM lots").fetchone()
    assert lot["fournisseur"] == "Grossiste Exemple OU"
    doc = conn.execute("SELECT * FROM documents").fetchall()
    assert len(doc) == 1                                   # rangée une seule fois, et complète
    from pathlib import Path as P
    dossier = P(client.application.config["DOSSIER_DOCUMENTS"])
    assert (dossier / doc[0]["fichier"]).read_bytes() == FACTURE.read_bytes()


def test_rien_a_analyser_le_dit_clairement(client, conn):
    r = client.post("/reception", data={"fournisseur": "", "texte": ""}, follow_redirects=True)
    assert "Rien à analyser" in r.get_data(as_text=True)
    assert conn.execute("SELECT COUNT(*) FROM lots").fetchone()[0] == 0


def test_fichier_sans_mac_refuse_sans_creer_de_palette(client, conn):
    r = client.post("/reception", data={"fournisseur": "Foxway", "texte": "",
                                         "liste": (io.BytesIO(b"bonjour\nrien ici\n"), "notes.txt")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert "Aucun Mac trouvé dans « notes.txt »" in r.get_data(as_text=True)
    assert conn.execute("SELECT COUNT(*) FROM lots").fetchone()[0] == 0


def test_page_reception_zone_principale(client):
    page = client.get("/reception").get_data(as_text=True)
    assert "data-depot-principal" in page and "Facture ou liste du fournisseur" in page
    assert 'data-occupe="Lecture de la facture' in page and "data-reception-message" in page
