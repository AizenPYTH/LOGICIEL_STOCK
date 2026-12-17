"""Grade de chaque Mac (liste du fournisseur ou fiche) et couleurs d'une ligne de plusieurs Mac."""

import io

import pytest

from stock import atelier, reception, services
from stock.services import ErreurMetier
from test_atelier_v2 import lot_vide, recevoir


def test_grade_lu_dans_un_tableau(conn):
    openpyxl = pytest.importorskip("openpyxl")
    classeur = openpyxl.Workbook()
    f = classeur.active
    f.append(["N° de série", "Référence", "Année", "Couleur", "Grade"])
    f.append(["TESTMAC0001", "A2337", 2020, "Gris sidéral", "A"])
    f.append(["TESTMAC0002", "A2337", 2020, "Or", "b+"])
    f.append(["TESTMAC0003", "A1466", 2017, "Argent", "Pour pièces"])
    f.append(["TESTMAC0004", "A1466", 2017, "Argent", "Z"])
    tampon = io.BytesIO()
    classeur.save(tampon)
    lignes = reception.verifier(conn, reception.lire_fichier(conn, "palette.xlsx", tampon.getvalue()))
    assert [x["grade"] for x in lignes] == ["A", "B", "HS", None]
    assert "Grade « Z » non reconnu" in lignes[3]["avertissements"][0]
    assert not any(x["erreurs"] for x in lignes)


def test_grade_ecrit_dans_la_liste_et_garde_sur_chaque_mac(conn):
    lot, imp, lignes = recevoir(conn, "2 A1466 Argent grade C\nA1707 Gris sidéral 2017 HS")
    assert [x["grade"] for x in lignes] == ["C", "HS"]
    codes = reception.valider_import(conn, "Ali", lot, imp, lignes)
    assert [services.mac_par_code(conn, c)["grade"] for c in codes] == ["C", "C", "HS"]


def test_couleur_d_une_ligne_de_plusieurs_mac(conn):
    # Couleur écrite par le fournisseur : donnée aux 15 Mac, et c'est dit.
    _, _, lignes = recevoir(conn, "15x A1707 Gris sidéral")
    assert any("indiquée par la liste du fournisseur" in i for i in lignes[0]["infos"])
    # Pas de couleur : à préciser Mac par Mac, jamais choisie à la place de l'utilisateur.
    _, _, lignes = recevoir(conn, "15x A1707")
    assert lignes[0]["couleur"] is None
    assert any("Mac par Mac" in a for a in lignes[0]["avertissements"])
    # Couleur choisie dans l'aperçu pour 15 Mac : avertissement clair.
    lignes[0]["couleur"] = "Argent"
    lignes = reception.verifier(conn, lignes)
    assert any("sera donnée aux 15 Mac" in a for a in lignes[0]["avertissements"])
    # Modèle qui n'existe qu'en une couleur (A1502 : Argent) : rempli, et expliqué.
    _, _, lignes = recevoir(conn, "10x A1502")
    assert lignes[0]["couleur"] == "Argent" and "seule couleur qui existe" in lignes[0]["infos"][0]


def test_grade_du_mac_propose_pour_ses_pieces(conn):
    lot = lot_vide(conn)
    a = services.mac_par_code(conn, services.creer_mac(conn, "Ali", lot, None, None, "A1466", "Argent", None, "A"))
    hs = services.mac_par_code(conn, services.creer_mac(conn, "Ali", lot, None, None, "A1466", "Argent", None, "HS"))
    sans = services.mac_par_code(conn, services.creer_mac(conn, "Ali", lot, None, None, "A1466", "Argent"))
    grades = lambda m: {x["grade"] for x in atelier.plan_demontage(conn, m) if x["etat"] != "defectueux"}  # noqa: E731
    assert grades(a) == {"A"}
    assert grades(hs) == {"B"} and grades(sans) == {"B"}  # un Mac HS ne rend pas toutes ses pièces HS
    # Le grade se change sur la fiche du Mac.
    atelier.mettre_a_jour_mac(conn, "Ali", sans, {"grade": "C"})
    assert grades(services.mac_par_code(conn, sans["code"])) == {"C"}
    with pytest.raises(ErreurMetier, match="Grade du Mac"):
        atelier.mettre_a_jour_mac(conn, "Ali", sans, {"grade": "Z"})


def test_aperçu_d_import_et_fiche_du_mac(client, conn):
    r = client.post("/reception", data={"fournisseur": "Test", "date_reception": "2026-12-17",
                                        "texte": "10x A1502 grade B\n5x A1707"}, content_type="multipart/form-data")
    apercu = r.headers["Location"]
    page = client.get(apercu).get_data(as_text=True)
    assert 'name="grade_0"' in page and "À préciser Mac par Mac" in page
    r = client.post(apercu, data={"action": "valider", "reference_0": "A1502", "quantite_0": "10", "grade_0": "B",
                                  "reference_1": "A1707", "quantite_1": "5", "grade_1": "C"})
    lot = conn.execute("SELECT * FROM lots ORDER BY id DESC").fetchone()
    grades = [m["grade"] for m in conn.execute("SELECT grade FROM macs WHERE lot_id = ? ORDER BY id", (lot["id"],))]
    assert grades == ["B"] * 10 + ["C"] * 5
    assert 'name="grade"' in client.get("/macs/MAC-001").get_data(as_text=True)
