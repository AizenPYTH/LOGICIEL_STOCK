"""Prix suggéré, baisses de prix des invendus, bilan du matin, qualité des photos."""
import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from stock import automatismes, create_app, db, produits, qualite_photos


def _demo(tmp_path):
    app = create_app(tmp_path, demo=True)
    app.config["TESTING"] = True
    return app


def test_baisse_proposee_puis_appliquee_jamais_sous_le_plancher(tmp_path):
    app = _demo(tmp_path)
    c = db.connecter(app.config["CHEMIN_DB"])
    pr = c.execute(produits.SQL_PRODUIT + " WHERE (SELECT COUNT(*) FROM pieces p WHERE p.groupe_id = g.id"
                   " AND p.statut = 'en_stock') > 0 LIMIT 1").fetchone()
    c.execute("DELETE FROM annonces WHERE produit_id = ?", (pr["id"],))
    c.execute("INSERT INTO annonces (produit_id, titre, description, prix, statut, annonce_id, publie_le, cree_le, maj_le)"
              " VALUES (?, 'Écran test', '', '100.00', 'publiee', '999', datetime('now','localtime','-40 days'),"
              " datetime('now','localtime','-40 days'), datetime('now','localtime','-40 days'))", (pr["id"],))
    c.execute("DELETE FROM ebay_ventes")
    c.commit()
    b = {x["code"]: x for x in automatismes.baisses_proposees(c)}[pr["code"]]
    assert b["prix"] == 100 and b["nouveau"] == 95 and b["plancher"] == 70 and b["jours"] >= 39
    client = app.test_client()
    # démo : jamais d'envoi eBay
    r = client.post("/baisses-prix", data={"baisser": pr["code"]}, follow_redirects=True)
    assert "démonstration" in r.get_data(as_text=True).lower()
    app.config["DEMO"] = False
    client.post("/baisses-prix", data={"baisser": pr["code"]})
    assert c.execute("SELECT prix FROM annonces WHERE produit_id = ?", (pr["id"],)).fetchone()[0] == "95.00"
    # Plus de proposition juste après une baisse ; jamais sous 70 € (70 % du prix de départ 100 €)
    assert pr["code"] not in {x["code"] for x in automatismes.baisses_proposees(c)}
    c.execute("UPDATE annonces SET prix = '71.00' WHERE produit_id = ?", (pr["id"],))
    c.execute("UPDATE prix_historique SET le = datetime('now','localtime','-40 days')")
    c.commit()
    assert {x["code"]: x for x in automatismes.baisses_proposees(c)}[pr["code"]]["nouveau"] == 70
    c.close()


def test_prix_suggere_d_apres_les_ventes(tmp_path):
    app = _demo(tmp_path)
    c = db.connecter(app.config["CHEMIN_DB"])
    v = c.execute("SELECT v.*, p.groupe_id FROM ebay_ventes v JOIN pieces p ON p.id = v.piece_id"
                  " WHERE v.annulee = 0 LIMIT 1").fetchone()
    pr = c.execute(produits.SQL_PRODUIT + " WHERE g.id = ?", (v["groupe_id"],)).fetchone()
    s = automatismes.prix_suggere(c, pr)
    assert s and s["n"] >= 1 and s["prix"] >= 10
    page = app.test_client().get("/pret-a-publier").get_data(as_text=True)
    assert "Prix suggéré" in page
    assert set(app.test_client().get("/api/bilan-matin").get_json()) >= {"prets", "sans_photo", "baisses", "a_expedier"}
    c.close()


def _photo(chemin: Path, flou=0, sombre=False):
    im = Image.new("RGB", (2400, 1800), (25, 25, 28) if sombre else (230, 230, 226))
    d = ImageDraw.Draw(im)
    for i in range(0, 2400, 40):
        d.line((i, 0, i, 1800), fill=(10, 10, 10) if not sombre else (60, 60, 60), width=3)
    if flou:
        im = im.filter(ImageFilter.GaussianBlur(flou))
    im.save(chemin, "JPEG")


def test_qualite_photos(tmp_path):
    _photo(tmp_path / "nette.jpg")
    _photo(tmp_path / "floue.jpg", flou=12)
    _photo(tmp_path / "sombre.jpg", sombre=True)
    assert not qualite_photos.analyser(tmp_path / "nette.jpg")["floue"]
    assert qualite_photos.analyser(tmp_path / "floue.jpg")["floue"]
    assert qualite_photos.analyser(tmp_path / "sombre.jpg")["sombre"]
    liste = [{"fichier": "floue.jpg"}, {"fichier": "sombre.jpg"}, {"fichier": "nette.jpg"}]
    assert qualite_photos.alertes(liste, tmp_path) == ["photo 1 floue ?", "photo 2 sombre ?"]
    assert qualite_photos.ordre_pour_ebay(liste, tmp_path)[0]["fichier"] == "nette.jpg"
    # 1re photo correcte : l'ordre choisi est gardé
    assert qualite_photos.ordre_pour_ebay(liste[2:] + liste[:2], tmp_path)[0]["fichier"] == "nette.jpg"
    brut = (tmp_path / "sombre.jpg").read_bytes()
    corrige = Image.open(io.BytesIO(qualite_photos.corrigee(brut))).convert("L")
    from PIL import ImageStat
    assert ImageStat.Stat(corrige).mean[0] > ImageStat.Stat(Image.open(tmp_path / "sombre.jpg").convert("L")).mean[0]
