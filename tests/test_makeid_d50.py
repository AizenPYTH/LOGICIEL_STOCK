"""Étiqueteuse MakeID Label Printer D50 (poste du collègue), cartouches continues ZD26-8 (26 mm) et ZD50-8
(50 mm) : une étiquette par pièce et par impression Windows, longueur ajustée au contenu, aucun format DYMO
imposé. Simulation seulement : l'essai sur une vraie D50 reste à faire et n'est pas déclaré réussi ici."""
import pytest

from stock import dymo, etiquettes, impression, services
from test_dymo_11353 import _pieces
from test_impression_dymo import FauxPilote

zxingcpp = pytest.importorskip("zxingcpp")

MM = 300 / 25.4
NOM = "MakeID Label Printer D50"
VRAI_TROUVER = dymo.trouver
PIECE = etiquettes.Etiquette("P-004217", "Connecteur de charge",
                             ["MacBook Pro 13\" A1708 (2016)", "Gris sidéral · Grade B", "MAC-012 · LOT-003"])


def _decoder(img):
    return [r.text for r in zxingcpp.read_barcodes(img.convert("L"))]


def _textes(e, fb):
    return [t for t, _ in etiquettes._plan_bande(e, 300, etiquettes.bande(fb))["blocs"]]


def test_reconnue_et_choisie_sans_dymo(monkeypatch):
    assert dymo.est_makeid(NOM) and dymo.est_dymo(NOM) and dymo.est_makeid("Étiquettes", "MAKEID D50 Driver")
    assert not dymo.est_makeid("DYMO LabelWriter 550") and not dymo.est_makeid("HP LaserJet")
    monkeypatch.setattr(dymo, "trouver", VRAI_TROUVER)
    monkeypatch.setattr(dymo, "disponible", lambda: True)
    liste = [{"nom": "HP LaserJet", "pilote": "HP", "dymo": False}, {"nom": NOM, "pilote": "MakeID", "dymo": True}]
    monkeypatch.setattr(dymo, "imprimantes", lambda: liste)
    assert dymo.trouver(None) == NOM
    liste.append({"nom": "DYMO LabelWriter 450 Twin Turbo", "pilote": "DYMO", "dymo": True})
    assert dymo.trouver(None) == "DYMO LabelWriter 450 Twin Turbo"       # une DYMO branchée reste prioritaire


def test_aucun_format_dymo_impose_et_autres_imprimantes_inchangees():
    params = impression.params_pour({"dymo_gauche_par_rangee": "2", "dymo_gauche_format": "11353"}, NOM)
    assert impression.reglages_rouleau(params, "gauche")["par_rangee"] == 1 and not params["dymo_gauche_format"]
    for autre in ("DYMO LabelWriter 450 Twin Turbo", "DYMO LabelWriter 550", None):
        assert impression.params_pour({"x": "1"}, autre) == {"x": "1"}


@pytest.mark.parametrize("fb, largeur", [("26", 26), ("50", 50)])
def test_bande_largeur_exacte_qr_lisible_longueur_au_contenu(fb, largeur):
    img = etiquettes.image_bande(PIECE, 300, format_bande=fb)
    assert abs(img.height / MM - largeur) < 0.1                          # largeur de la bande, exacte
    assert _decoder(img) == ["P-004217"]                                  # QR unique de la pièce
    court = etiquettes.image_bande(etiquettes.Etiquette("PR-00012", "SSD", []), 300, format_bande=fb)
    assert court.width < img.width                                        # moins de texte : bande plus courte
    lg = etiquettes.longueur_bande_mm(PIECE, fb)
    assert img.width / MM <= lg <= img.width / MM + 1.5                   # découpe au plus juste (+1 mm)
    noirs = img.convert("L").point(lambda v: 255 - v).getbbox()
    assert noirs[1] >= round(2.5 * MM) - 1 and noirs[3] <= img.height - round(2.5 * MM) + 1   # bords de bande blancs


def test_contenu_26_compact_et_50_complet():
    assert _textes(PIECE, "26") == ["P-004217", "Conn. charge"]           # QR + identifiant + nom abrégé
    assert _textes(PIECE, "50") == ["P-004217", "Connecteur de", "charge", "MBP 13\" A1708", "Grade B"]
    assert _textes(etiquettes.Etiquette("PR-00012", "SSD", []), "50") == ["PR-00012", "SSD"]   # rien d'inventé


@pytest.fixture
def pilote_d50(monkeypatch, conn):
    # Format du pilote D50 (« D50:  60 mm ») : toute la tête (576 points = 48,8 mm) × longueur.
    faux = FauxPilote(taille=(576, round(60 * MM)))
    monkeypatch.setattr(dymo, "disponible", lambda: True)
    monkeypatch.setattr(dymo, "trouver", lambda nom=None: NOM)
    monkeypatch.setattr(dymo, "etat", lambda nom: {"pret": True, "message": "prête", "travaux": 0})
    monkeypatch.setattr(dymo, "imprimer", faux.imprimer)
    monkeypatch.setattr(dymo, "suivre", faux.suivre)
    monkeypatch.setattr(impression, "reveiller", lambda: None)
    services.enregistrer_parametres(conn, {"imprimante_mode": "dymo"})
    conn.commit()
    return faux


def test_une_impression_par_piece_longueur_sur_mesure(conn, pilote_d50):
    codes = _pieces(conn, 3)
    assert impression.mettre_en_file(conn, codes, origine="manuel") == 3
    conn.commit()
    impression.traiter_file(conn)
    envois = pilote_d50.envois
    assert len(envois) == 3 and all(x["pages"] == 1 for x in envois)    # une coupe par étiquette
    assert all(x["rouleau"] is None and not x["strict"] and x["format_auto"] is None for x in envois)
    assert all(x["taille_mm"] is None and 30 < x["longueur_makeid"] < 70 for x in envois)   # format du pilote, pas sur mesure
    assert [_decoder(x["images"][0]) for x in envois] == [[c] for c in codes]


def test_cartouche_50_et_test_d_impression(conn, pilote_d50):
    pilote_d50.taille = (round(50 * MM), round(95 * MM))
    services.enregistrer_parametres(conn, {"makeid_bande": "50"})
    assert impression.imprimer_test(conn, "gauche") == 1                 # une seule étiquette de test
    conn.commit()
    impression.traiter_file(conn)
    envoi = pilote_d50.envois[0]
    assert envoi["longueur_makeid"] and _decoder(envoi["images"][0]) == ["P-000245"]


def test_page_trop_petite_mise_en_page_de_secours():
    page = etiquettes.image_bande_page(PIECE, round(26 * MM), round(20 * MM), 300, "26")
    assert page.size == (round(26 * MM), round(20 * MM)) and _decoder(page) == ["P-004217"]


def test_parametres_et_apercu(client, monkeypatch):
    monkeypatch.setattr(dymo, "disponible", lambda: True)
    monkeypatch.setattr(dymo, "trouver", lambda nom=None: NOM)
    monkeypatch.setattr(dymo, "imprimantes", lambda: [{"nom": NOM, "pilote": "MakeID", "dymo": True, "port": "USB"}])
    monkeypatch.setattr(dymo, "formats", lambda nom: [])
    monkeypatch.setattr(dymo, "rouleaux", lambda nom: [])
    monkeypatch.setattr(dymo, "etat", lambda nom: {"pret": True, "message": "prête", "travaux": 0})
    page = client.get("/parametres").get_data(as_text=True)
    assert "ZD26-8" in page and "ZD50-8" in page and "makeid_bande" in page
    r = client.post("/parametres", data={"imprimante_mode": "dymo", "makeid_bande": "50"})
    assert r.status_code == 302
    assert 'value="50" selected' in client.get("/parametres").get_data(as_text=True)
    for fb, largeur in (("26", 26), ("50", 50)):
        r = client.get(f"/etiquettes/bande/TEST.png?format={fb}")
        from PIL import Image
        import io
        img = Image.open(io.BytesIO(r.data))
        assert r.status_code == 200 and abs(img.height / MM - largeur) < 0.1
    assert client.get("/etiquettes/image/TEST.png").status_code == 200


def test_etiquettes_predecoupees_26x20():
    """Cassette prédécoupée 26 × 20 mm : longueur fixe, QR et identifiant dans l'étiquette."""
    from stock import etiquettes
    e = etiquettes.etiquette_test()
    assert etiquettes.longueur_bande_mm(e, "26x20") == 20.0
    img = etiquettes.image_bande(e, 300, format_bande="26x20")
    assert img.size == (round(20 * 300 / 25.4), round(26 * 300 / 25.4))
    assert img.getbbox() is not None or min(img.getdata()) == 0      # quelque chose est imprimé
    page = etiquettes.image_bande_page(e, round(26 * 300 / 25.4), round(20 * 300 / 25.4), 300, "26x20")
    assert page.size == (round(26 * 300 / 25.4), round(20 * 300 / 25.4))
    assert "26x20" in etiquettes.BANDES and etiquettes.bande("26x20")["fixe"] == 20.0


def test_d50_reconnue_meme_sans_le_mot_makeid():
    from stock import dymo
    for nom in ("D50", "D50 Printer", "D5025K00408V01", "Label Printer", "ZD50"):
        assert dymo.est_makeid(nom) == (nom != "Label Printer"), nom
    assert dymo.est_makeid("Étiquettes", "D50 Label Printer Driver") and dymo.est_makeid("wewin D50", "wewin D50")
    assert not dymo.est_makeid("HP LaserJet M501") and not dymo.est_makeid("Canon MD500")


def test_papier_du_pilote_d50():
    from stock import dymo
    noms = ["D50:    5 mm", "D50:  15 mm", "D50:  20 mm", "D50:  25 mm", "Letter"]
    assert dymo.papier_makeid(noms, 20) == "D50:  20 mm"
    assert dymo.papier_makeid(noms, 21.2) == "D50:  25 mm"
    assert dymo.papier_makeid(["A4", "Letter"], 20) is None


def test_page_d50_etiquette_centree_en_travers():
    from stock import etiquettes
    e = etiquettes.etiquette_test()
    page = etiquettes.image_makeid_page(e, 576, 236, 300, "26x20")   # « D50:  20 mm » : 48,8 × 20 mm
    assert page.size == (576, 236)
    noir = [x for x in range(576) if any(page.getpixel((x, y)) == 0 for y in range(236))]
    assert noir and min(noir) >= (576 - 307) // 2 - 2 and max(noir) <= (576 + 307) // 2 + 2   # 26 mm au milieu


def test_suivi_impossible_ne_bloque_pas_les_envois(conn, pilote_d50, monkeypatch):
    """Un ancien travail envoyé à une imprimante en erreur ou supprimée : les nouvelles étiquettes partent quand même."""
    codes = _pieces(conn, 1)
    conn.execute("INSERT INTO impressions (code, statut, imprimante, travail_windows, origine, cree_le) VALUES (?, 'envoyee', 'Ancienne', 32, 'test', '2026-12-26')",
                 (codes[0],))
    impression.mettre_en_file(conn, codes, origine="manuel")
    conn.commit()
    def panne(nom, travaux):
        raise RuntimeError("EnumJobs impossible")
    monkeypatch.setattr(dymo, "suivre", panne)
    impression.traiter_file(conn)
    assert len(pilote_d50.envois) == 1
