"""Logiciel à partager (poste sans eBay, sans imprimante, sans Zebra) et alerte « capture d'écran »."""
from __future__ import annotations

import importlib.util
import io
import sqlite3
import zipfile
from pathlib import Path

from PIL import Image

from stock import create_app, photos, services

RACINE = Path(__file__).resolve().parent.parent


def _module_partage():
    spec = importlib.util.spec_from_file_location("preparer_partage", RACINE / "outils" / "preparer_partage.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_zip_de_partage_base_neuve_sans_ebay(tmp_path):
    exe = tmp_path / "LogicielStock.exe"
    exe.write_bytes(b"MZ faux exe")
    sortie = _module_partage().preparer(exe, tmp_path / "StockMac-partage.zip")
    with zipfile.ZipFile(sortie) as z:
        assert sorted(z.namelist()) == ["Stock Mac/LISEZMOI.txt", "Stock Mac/LogicielStock.exe", "Stock Mac/donnees/stock.db"]
        assert z.read("Stock Mac/LogicielStock.exe") == b"MZ faux exe"
        assert "Paramètres > « Ce poste »" in z.read("Stock Mac/LISEZMOI.txt").decode("utf-8-sig")
        z.extractall(tmp_path / "ami")
    donnees = tmp_path / "ami" / "Stock Mac" / "donnees"
    c = sqlite3.connect(donnees / "stock.db")
    p = dict(c.execute("SELECT cle, valeur FROM parametres"))
    assert (p["poste_ebay"], p["poste_zebra"], p["imprimante_mode"], p["impression_auto"]) == ("0", "0", "navigateur", "0")
    assert not any(p.get(k) for k in ("ebay_client_id", "ebay_client_secret", "ebay_jeton_refresh", "ebay_jeton_acces"))
    for table in ("lots", "macs", "pieces", "photos", "annonces"):
        assert c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    c.close()

    # L'exe de l'ami ouvre cette base : réglages gardés, eBay et Zebra masqués, tout le reste répond.
    app = create_app(donnees)
    client = app.test_client()
    client.set_cookie("operateur", "Ami")
    for url in ("/", "/lots", "/reception", "/macs", "/produits", "/pieces", "/bacs", "/ventes", "/rentabilite",
                "/parametres", "/recherche-produit"):
        r = client.get(url)
        assert r.status_code == 200, url
        page = r.get_data(as_text=True)
        assert "Annonces eBay" not in page and 'data-point="ebay"' not in page and 'data-point="zebra"' not in page, url
    assert "pièce vendue se note sur sa fiche" in client.get("/ventes").get_data(as_text=True)


def test_reglage_ce_poste(client, conn):
    assert "Annonces eBay" in client.get("/").get_data(as_text=True)  # par défaut : rien ne change
    client.post("/parametres", data={"action": "poste", "poste_imprimante": "1", "poste_zebra": "1"})
    p = services.parametres(conn)
    assert p["poste_ebay"] == "0" and p["imprimante_mode"] != "navigateur"
    page = client.get("/").get_data(as_text=True)
    assert "Annonces eBay" not in page and 'data-point="zebra"' in page
    client.post("/parametres", data={"action": "poste", "poste_ebay": "1", "poste_zebra": "1"})
    p = services.parametres(conn)
    assert (p["poste_ebay"], p["imprimante_mode"], p["impression_auto"]) == ("1", "navigateur", "0")
    assert "Annonces eBay" in client.get("/").get_data(as_text=True)


def _jpeg(largeur, hauteur) -> bytes:
    sortie = io.BytesIO()
    Image.new("RGB", (largeur, hauteur), (30, 30, 30)).save(sortie, "JPEG")
    return sortie.getvalue()


def test_capture_d_ecran_reperee():
    assert photos.ressemble_capture(_jpeg(738, 1600))       # capture d'iPhone réduite à 1600 px
    assert photos.ressemble_capture(_jpeg(720, 1600))       # Android 20:9
    assert not photos.ressemble_capture(_jpeg(1600, 1200))  # photo 4:3
    assert not photos.ressemble_capture(_jpeg(900, 1600))   # photo 16:9 en hauteur
    assert not photos.ressemble_capture(b"pas une image")
