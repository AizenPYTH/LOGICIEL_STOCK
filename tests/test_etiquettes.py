import re

import pytest

from stock import etiquettes
from stock.etiquettes import Etiquette, Format


def boites(zpl):
    """Positions ^FO x,y de chaque élément."""
    return [tuple(map(int, m)) for m in re.findall(r"\^FO(\d+),(\d+)", zpl)]


@pytest.mark.parametrize("dpi", [203, 300])
@pytest.mark.parametrize("taille", [(50, 25), (40, 20), (57, 32), (100, 50)])
@pytest.mark.parametrize("code", ["qr", "code128", "qr_code128"])
def test_tout_reste_dans_l_etiquette(dpi, taille, code):
    f = Format(largeur_mm=taille[0], hauteur_mm=taille[1], dpi=dpi, code=code)
    e = Etiquette("BAC-ECR-01", "Écran", ["MAC-045 • LOT-001", "Testé OK", "MacBook Pro 13 pouces 2017 A1708 Retina"])
    p = etiquettes.planifier(e, f)
    if p.qr:
        x, y, t = p.qr
        assert x >= 0 and y >= 0
        assert x + t * etiquettes.MODULES_QR <= p.largeur and y + t * etiquettes.MODULES_QR <= p.hauteur
    if p.barres:
        x, y, mw, h = p.barres
        assert x >= 0 and x + etiquettes._modules_code128_zpl(e.code) * mw <= p.largeur
        assert y + h <= p.hauteur
    zones = ([p.code + ("",)] if p.code else []) + ([p.titre] if p.titre else []) + p.lignes
    for x, y, h, l, _ in zones:
        assert x + l <= p.largeur and y + h <= p.hauteur, (x, y, h, l)
    z = etiquettes.zpl_une(e, f)
    assert z.startswith("^XA") and z.endswith("^XZ")
    assert f"^PW{round(taille[0] * dpi / 25.4)}" in z
    assert "^CI28" in z  # accents en UTF-8
    for x, y in boites(z):
        assert x < p.largeur and y < p.hauteur


def test_zpl_contient_le_code_dans_le_qr():
    z = etiquettes.zpl([Etiquette("P-000125", "Écran", ["MAC-045 • LOT-001"])], Format())
    assert "^BQN,2," in z and "^FDMA,P-000125^FS" in z
    assert "Écran".upper() in z


def test_zpl_code128():
    z = etiquettes.zpl([Etiquette("P-000125", "Écran", [])], Format(code="code128"))
    assert "^BCN" in z and "^FDP-000125^FS" in z and "^BQ" not in z


def test_caracteres_de_commande_neutralises():
    z = etiquettes.zpl_une(Etiquette("LOT-001", "PALETTE", ["Fournisseur ^XZ ~JA"]), Format())
    assert z.count("^XZ") == 1 and "~JA" not in z


def test_format_depuis_parametres_invalides():
    f = Format.depuis_parametres({"etiquette_largeur_mm": "abc", "etiquette_dpi": "999", "etiquette_code": "x"})
    assert f.largeur_mm == 50 and f.dpi == 203 and f.code == "qr"
    f = Format.depuis_parametres({"etiquette_largeur_mm": "62,5", "etiquette_dpi": "300"})
    assert f.largeur_mm == 62.5 and f.dpi == 300


def test_svg():
    assert etiquettes.svg_qr("P-000125").startswith("<svg")
    s = etiquettes.svg_code128("P-000125")
    assert s.startswith("<svg") and "<rect" in s
