"""Photos eBay : envoi par la Media API (createImageFromFile).

L'ancien appel UploadSiteHostedPictures (API Trading) a été arrêté par eBay le
30 septembre 2026 et répond 404 (« envoi de la photo refusé »). eBay n'est jamais
appelé ici : faux transport HTTP (test_ebay.FauxEbay). Aucune annonce réelle.
"""
from __future__ import annotations

import io

import pytest
from PIL import Image

from stock.ebay import api, client
from stock.ebay.client import ErreurEbay

from test_ebay import FauxEbay

CREER = "/commerce/media/v1_beta/image/create_image_from_file"


@pytest.fixture
def faux(monkeypatch):
    f = FauxEbay()
    monkeypatch.setattr(client, "transport", f)
    monkeypatch.setattr(client, "BLOCAGE", None)
    monkeypatch.setattr(client.time, "sleep", lambda s: None)
    return f


def jpeg(largeur, hauteur, orientation=None) -> bytes:
    sortie = io.BytesIO()
    image = Image.new("RGB", (largeur, hauteur), (200, 30, 30))
    if orientation:
        exif = Image.Exif()
        exif[0x0112] = orientation
        image.save(sortie, "JPEG", exif=exif)
    else:
        image.save(sortie, "JPEG")
    return sortie.getvalue()


def image_envoyee(appel) -> Image.Image:
    corps = appel["corps"]
    debut = corps.index(b"\r\n\r\n") + 4
    fin = corps.rindex(b"\r\n--")
    return Image.open(io.BytesIO(corps[debut:fin]))


def test_envoi_media_api_production(faux):
    faux.repondre("POST", CREER, 201, {"imageUrl": "https://i.ebayimg.com/images/g/abc/s-l1600.jpg",
                                        "expirationDate": "2027-01-16T00:00:00.000Z"})
    url = api.televerser_photo("production", "UTIL", jpeg(800, 600), "PR-000123 écran (1).jpg")
    assert url == "https://i.ebayimg.com/images/g/abc/s-l1600.jpg"
    appel = faux.appel("POST", CREER)
    assert appel["hote"] == "apim.ebay.com"
    assert appel["entetes"]["Authorization"] == "Bearer UTIL"
    # Nom de fichier ASCII simple (pas d'accent ni d'espace dans l'en-tête multipart).
    assert b'filename="PR-000123_cran_1_.jpg"' in appel["corps"]
    assert not any(a["chemin"] == "/ws/api.dll" for a in faux.appels)


def test_sandbox_utilise_hote_sandbox(faux):
    faux.repondre("POST", CREER, 201, {"imageUrl": "https://i.ebayimg.com/x.jpg"})
    api.televerser_photo("sandbox", "UTIL", jpeg(100, 100), "a.jpg")
    assert faux.appel("POST", CREER)["hote"] == "apim.sandbox.ebay.com"


def test_adresse_relue_depuis_location(faux, monkeypatch):
    def avec_location(methode, url, entetes, corps, delai):
        statut, brut = faux(methode, url, entetes, corps, delai)
        if url.endswith("/create_image_from_file"):
            return statut, brut, {"Location": "https://apim.ebay.com/commerce/media/v1_beta/image/IMG-42"}
        return statut, brut
    monkeypatch.setattr(client, "transport", avec_location)
    faux.repondre("POST", CREER, 201, None)
    faux.repondre("GET", "/commerce/media/v1_beta/image/IMG-42", 200, {"imageUrl": "https://i.ebayimg.com/42.jpg"})
    assert api.televerser_photo("production", "UTIL", jpeg(100, 100), "a.jpg") == "https://i.ebayimg.com/42.jpg"
    assert faux.appel("GET", "/commerce/media/v1_beta/image/IMG-42")["entetes"]["Authorization"] == "Bearer UTIL"


def test_grande_photo_reduite_a_1600(faux):
    faux.repondre("POST", CREER, 201, {"imageUrl": "https://i.ebayimg.com/x.jpg"})
    api.televerser_photo("production", "UTIL", jpeg(4000, 3000), "grande.jpg")
    image = image_envoyee(faux.appel("POST", CREER))
    assert image.format == "JPEG" and image.size == (1600, 1200)


def test_photo_conforme_envoyee_sans_reencodage(faux):
    faux.repondre("POST", CREER, 201, {"imageUrl": "https://i.ebayimg.com/x.jpg"})
    original = jpeg(1200, 900)
    api.televerser_photo("production", "UTIL", original, "ok.jpg")
    assert original in faux.appel("POST", CREER)["corps"]


def test_photo_de_telephone_redressee(faux):
    faux.repondre("POST", CREER, 201, {"imageUrl": "https://i.ebayimg.com/x.jpg"})
    api.televerser_photo("production", "UTIL", jpeg(800, 600, orientation=6), "tel.jpg")
    assert image_envoyee(faux.appel("POST", CREER)).size == (600, 800)


def test_png_converti_en_jpeg(faux):
    faux.repondre("POST", CREER, 201, {"imageUrl": "https://i.ebayimg.com/x.jpg"})
    sortie = io.BytesIO()
    Image.new("RGBA", (300, 200), (0, 0, 255, 128)).save(sortie, "PNG")
    api.televerser_photo("production", "UTIL", sortie.getvalue(), "capture.png")
    appel = faux.appel("POST", CREER)
    assert image_envoyee(appel).format == "JPEG" and b'filename="capture.jpg"' in appel["corps"]


def test_erreurs_lisibles(faux):
    faux.repondre("POST", CREER, 403, {"errors": [{"errorId": 1100, "message": "Insufficient permissions"}]})
    with pytest.raises(ErreurEbay, match="reconnectez le compte eBay"):
        api.televerser_photo("production", "UTIL", jpeg(100, 100), "a.jpg")
    faux.repondre("POST", CREER, 400, {"errors": [{"errorId": 190201, "message": "too large"}]})
    with pytest.raises(ErreurEbay, match="trop lourde"):
        api.televerser_photo("production", "UTIL", jpeg(100, 100), "a.jpg")
    faux.repondre("POST", CREER, 401, {"errors": [{"errorId": 1001, "message": ""}]})
    with pytest.raises(ErreurEbay, match="reconnectez"):
        api.televerser_photo("production", "UTIL", jpeg(100, 100), "a.jpg")


def test_limite_de_debit_reessayee(faux):
    reponses = iter([(429, {"errors": [{"errorId": 2001, "message": "Too many requests"}]}),
                     (201, {"imageUrl": "https://i.ebayimg.com/ok.jpg"})])
    faux.repondre("POST", CREER, corps=lambda corps, params: next(reponses))
    assert api.televerser_photo("production", "UTIL", jpeg(100, 100), "a.jpg") == "https://i.ebayimg.com/ok.jpg"
    assert sum(1 for a in faux.appels if a["chemin"] == CREER) == 2
