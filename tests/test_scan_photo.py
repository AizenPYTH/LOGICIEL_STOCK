"""Téléphone ordinaire : scan d'une étiquette par l'appareil photo (photo → code → même chemin que le Zebra)."""
from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image

from stock import lecture_codes

pytest.importorskip("zxingcpp")

PHOTO = Path(__file__).parent / "fixtures" / "qr_photo_exemple.jpg"  # étiquette DYMO 11353 photographiée de travers


def _envoyer(client, contenu: bytes):
    return client.post("/api/scan/photo", data={"photo": (io.BytesIO(contenu), "scan.jpg")},
                       headers={"Accept": "application/json", "X-Requested-With": "fetch"},
                       content_type="multipart/form-data")


def test_lecture_d_une_vraie_photo_d_etiquette():
    assert lecture_codes.lire(PHOTO.read_bytes()) == ["P-004217"]


def test_api_photo_puis_scan_comme_le_zebra(client):
    r = _envoyer(client, PHOTO.read_bytes())
    assert r.status_code == 200 and r.get_json() == {"ok": True, "codes": ["P-004217"]}
    # Le code lu suit ensuite le chemin habituel du scan (ici : code inconnu dans cette base vide).
    r = client.post("/api/scan", json={"code": "P-004217", "mode": "rechercher"})
    assert r.get_json()["ok"] is False


def test_photo_sans_code_et_fichier_illisible(client):
    vide = io.BytesIO()
    Image.new("RGB", (800, 600), (200, 200, 200)).save(vide, "JPEG")
    r = _envoyer(client, vide.getvalue())
    assert r.status_code == 400 and "Aucun code lu" in r.get_json()["message"]
    r = _envoyer(client, b"pas une photo")
    assert r.status_code == 400 and "pas une photo lisible" in r.get_json()["message"]


def test_deux_etiquettes_sur_la_photo(client):
    import segno
    image = Image.new("L", (1400, 700), 255)
    for i, code in enumerate(("P-000001", "BAC-ECR-01")):
        tampon = io.BytesIO()
        segno.make(code, error="m").save(tampon, kind="png", scale=12, border=4)
        image.paste(Image.open(tampon).convert("L"), (80 + i * 700, 120))
    sortie = io.BytesIO()
    image.save(sortie, "JPEG", quality=90)
    codes = _envoyer(client, sortie.getvalue()).get_json()["codes"]
    assert sorted(codes) == ["BAC-ECR-01", "P-000001"]


def test_page_du_telephone_propose_l_appareil_photo(client):
    page = client.get("/scan").get_data(as_text=True)
    assert "Scanner avec l'appareil photo" in page and 'capture="environment"' in page and "/api/scan/photo" in page
    reglages = client.get("/parametres/zebra").get_data(as_text=True)
    assert "Téléphone ordinaire" in reglages and "Réglage du Zebra (DataWedge)" in reglages


def test_verifier_exe(tmp_path):
    rapport = tmp_path / "qr.json"
    assert lecture_codes.verifier_exe(str(PHOTO), str(rapport)) == 0
    assert '"P-004217"' in rapport.read_text(encoding="utf-8")
