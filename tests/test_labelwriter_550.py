"""DYMO LabelWriter 550 (poste du collègue) + étiquettes 11353 / S0722530 : 13 × 25 mm, deux côte à côte (26 × 25 mm).

Un seul rouleau : aucun choix de rouleau gauche / droit. Chaque QR est réellement décodé (zxing-cpp).
Simulation seulement : l'impression sur une vraie 550 reste à essayer et n'est pas déclarée réussie ici.
"""
import pytest
from PIL import ImageFont

from stock import dymo, etiquettes, impression, services
from test_dymo_11353 import _pieces
from test_impression_dymo import FauxPilote

zxingcpp = pytest.importorskip("zxingcpp")

DPI = 300
MM = DPI / 25.4
NOM_550 = "DYMO LabelWriter 550"


def _decoder(img):
    return [r.text for r in zxingcpp.read_barcodes(img.convert("L"))]


@pytest.fixture
def pilote_550(monkeypatch, conn):
    faux = FauxPilote(taille=(round(26 * MM), round(25 * MM)))
    monkeypatch.setattr(dymo, "disponible", lambda: True)
    monkeypatch.setattr(dymo, "trouver", lambda nom=None: NOM_550)
    monkeypatch.setattr(dymo, "etat", lambda nom: {"pret": True, "message": "prête", "travaux": 0})
    monkeypatch.setattr(dymo, "imprimer", faux.imprimer)
    monkeypatch.setattr(dymo, "suivre", faux.suivre)
    monkeypatch.setattr(impression, "reveiller", lambda: None)
    services.enregistrer_parametres(conn, {"imprimante_mode": "dymo"})
    conn.commit()
    return faux


def test_pas_de_rouleau_a_choisir_sur_la_550():
    # Le pilote de la 550 n'a qu'une source : rien n'est imposé et l'impression n'est jamais refusée.
    for sources in ([], ["Automatically Select"], ["Sélection automatique"], ["Roll"]):
        codes = list(range(len(sources)))
        assert dymo.source_papier(f"{NOM_550} {NOM_550}", sources, codes, "gauche", strict=True) is None
    assert not dymo.deux_rouleaux("DYMO LabelWriter 550 Turbo", ["Automatically Select"])


def test_twin_turbo_inchangee():
    sources, codes = ["Auto", "Rouleau gauche", "Rouleau droit"], [7, 2, 3]
    modele = "Etiquettes atelier DYMO LabelWriter 450 Twin Turbo"   # imprimante renommée : le pilote la trahit
    assert dymo.source_papier(modele, sources, codes, "gauche", strict=True) == 2
    with pytest.raises(dymo.ErreurDymo, match="introuvable"):
        dymo.source_papier(modele, ["Auto"], [7], "gauche", strict=True)


def test_deux_identifiants_differents_aux_dimensions_exactes():
    r = etiquettes.Rangee()
    a = etiquettes.Etiquette("P-004217", "Connecteur de charge", ["MacBook Pro A1708", "Grade B", "MAC-012"])
    b = etiquettes.Etiquette("PR-00012", "Écran complet", ["MacBook Air A1466", "Grade A"])
    page = etiquettes.image_rangee([a, b], r, round(26 * MM), round(25 * MM), DPI)
    zones = etiquettes.zones_rangee(r, page.width, page.height, DPI)
    marge = round(etiquettes.MARGE_PETITE_MM * MM)
    for (x, y, zl, zh), e in zip(zones, (a, b)):
        assert abs(zl / MM - 13) < 0.1 and abs(zh / MM - 25) < 0.1        # 13 × 25 mm exactement
        zone = page.crop((x, y, x + zl, y + zh))
        assert _decoder(zone) == [e.code]                                 # chaque QR donne SA pièce
        gauche, haut, droite, bas = zone.convert("L").point(lambda v: 255 - v).getbbox()
        assert gauche >= marge - 1 and haut >= marge - 1 and droite <= zl - marge + 1 and bas <= zh - marge + 1
    assert sorted(_decoder(page)) == ["P-004217", "PR-00012"]


def test_qr_grand_et_aucun_texte_minuscule(monkeypatch):
    tailles = []
    vraie = etiquettes._police
    monkeypatch.setattr(etiquettes, "_police", lambda nom, t: tailles.append(t) or vraie(nom, t))
    for nom in ("Carte Wi-Fi / Bluetooth", "Connecteur de charge", "Haut-parleurs", "Charnières", "SSD"):
        e = etiquettes.Etiquette("P-000245", nom, ["MacBook Pro 13\" A1708", "Grade B", "MAC-012 · LOT-003"])
        petite = etiquettes.image_petite(e, round(13 * MM), round(25 * MM), DPI)
        assert _decoder(petite) == ["P-000245"]
    assert min(tailles) >= round(etiquettes.TEXTE_MINI_MM * MM)            # rien sous 2 mm
    qr = etiquettes.image_petite(etiquettes.Etiquette("P-000245", "", []), round(13 * MM), round(25 * MM), DPI)
    _, haut, _, bas = qr.convert("L").crop((0, 0, qr.width, int(qr.height * 0.5))).point(lambda v: 255 - v).getbbox()
    assert (bas - haut) / MM >= 10                                         # QR d'au moins 10 mm


def test_nom_abrege_seulement_si_necessaire():
    from PIL import Image, ImageDraw
    d = ImageDraw.Draw(Image.new("1", (10, 10)))
    taille, mini, larg = round(2.2 * MM), round(2.0 * MM), round(11.6 * MM)
    assert etiquettes._nom_court(d, "Batterie", [taille, mini], larg, 2)[0] == ["Batterie"]
    assert etiquettes._nom_court(d, "Écran complet", [taille, mini], larg, 2)[0] == ["Écran", "complet"]
    lignes, _ = etiquettes._nom_court(d, "Connecteur de charge", [taille, mini], larg, 2)
    assert lignes == ["Conn.", "charge"] and not any("…" in x for x in lignes)
    assert isinstance(etiquettes._police("DejaVuSans-Bold.ttf", taille), ImageFont.FreeTypeFont)


def test_file_550_deux_par_rangee(conn, pilote_550):
    codes = _pieces(conn, 3)
    assert impression.mettre_en_file(conn, codes, origine="manuel") == 3
    conn.commit()
    impression.traiter_file(conn)
    envoi = pilote_550.envois[0]
    assert envoi["nom"] == NOM_550 and envoi["pages"] == 2 and envoi["format_auto"] == "11353"
    lus = [sorted(_decoder(img)) for img in envoi["images"]]
    assert lus == [sorted(codes[0:2]), [codes[2]]]                        # 3e étiquette seule, place voisine vide
