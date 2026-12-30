"""Sauvegarde complète des annonces eBay sur le PC. Tout est simulé : aucun appel ne part vers eBay."""
import io
import zipfile
from datetime import datetime
from pathlib import Path

from test_copie_annonces import ITEM, JPEG
from test_ebay import FauxEbay, configurer, ebay  # noqa: F401 (fixture)

from stock.ebay import archive, copie

PNG = b"\x89PNG\r\n\x1a\n" + b"1" * 100


def liste(items, page=1, pages=1):
    lignes = "".join(
        f"<Item><ItemID>{n}</ItemID><Title>{t}</Title><SKU>SKU-{n}</SKU><Quantity>3</Quantity>"
        f"<SellingStatus><CurrentPrice currencyID=\"EUR\">{p}</CurrentPrice><QuantitySold>0</QuantitySold></SellingStatus>"
        f"<PictureDetails><GalleryURL>https://i.ebayimg.com/images/g/{n}/s-l140.jpg</GalleryURL></PictureDetails></Item>"
        for n, t, p in items)
    return (f'<?xml version="1.0"?><GetMyeBaySellingResponse xmlns="urn:ebay:apis:eBLBaseComponents"><Ack>Success</Ack>'
            f"<ActiveList><ItemArray>{lignes}</ItemArray><PaginationResult><TotalNumberOfPages>{pages}</TotalNumberOfPages>"
            f"<TotalNumberOfEntries>{len(items)}</TotalNumberOfEntries></PaginationResult></ActiveList>"
            "</GetMyeBaySellingResponse>").encode()


class Boutique:
    """Le compte simulé : ses annonces en ligne et le compte des lectures GetItem."""

    def __init__(self, ebay, items):
        self.items = list(items)
        self.lectures = []
        self.photos_ko = set()
        ebay.repondre("POST", "/ws/api.dll", corps=self.repondre)
        ebay.repondre("GET", r"/images/g/.*", corps=self.photo)

    def repondre(self, corps, _params):
        texte = corps.decode()
        if "GetMyeBaySellingRequest" in texte:
            page = int(texte.split("<PageNumber>")[1].split("<")[0])
            moitie = (len(self.items) + 1) // 2
            morceau = self.items[:moitie] if page == 1 else self.items[moitie:]
            brut = liste(morceau, page, 2).replace(f"<TotalNumberOfEntries>{len(morceau)}".encode(),
                                                   f"<TotalNumberOfEntries>{len(self.items)}".encode())
            return 200, brut
        if "GetItemRequest" in texte:
            n = texte.split("<ItemID>")[1].split("<")[0]
            self.lectures.append(n)
            titre = next(t for i, t, _ in self.items if i == n)
            xml = ITEM.format(n=n, titre=titre).replace(
                "<Seller>", "<SellerProfiles><SellerShippingProfile><ShippingProfileID>11</ShippingProfileID>"
                "<ShippingProfileName>Lettre suivie (11)</ShippingProfileName></SellerShippingProfile>"
                "<SellerReturnProfile><ReturnProfileID>22</ReturnProfileID><ReturnProfileName>30 days (22)</ReturnProfileName>"
                "</SellerReturnProfile><SellerPaymentProfile><PaymentProfileID>33</PaymentProfileID>"
                "<PaymentProfileName>eBay Managed Payments (33)</PaymentProfileName></SellerPaymentProfile></SellerProfiles>"
                "<Location>Marseille</Location><PostalCode>13001</PostalCode><Seller>")
            return 200, xml.encode()
        return 500, b"inconnu"

    def photo(self, _corps, _params):
        return (404, b"") if self.photos_ko else (200, JPEG)


ITEMS = [("226500000001", "Ecran Redmi Note 10", "29.90"), ("226500000002", "Batterie iPhone 12", "19.90"),
         ("226500000003", "Connecteur de charge iPhone XR", "9.90")]


def sauvegarder(app, complet=False):
    assert archive.lancer(app.config["CHEMIN_DB"], Path(app.config["DOSSIER_DONNEES"]), complet=complet)
    archive.attendre()


def test_sauvegarde_complete_puis_seulement_les_changements(client, app, conn, ebay):
    configurer(conn, connecte=True)
    boutique = Boutique(ebay, ITEMS)
    r = client.post("/ebay/sauvegarde", data={"action": "lancer"})
    assert r.status_code == 302
    archive.attendre()
    racine = archive.racine(Path(app.config["DOSSIER_DONNEES"]))
    index = archive.lire_index(racine)
    assert sorted(index) == [n for n, _, _ in ITEMS] and len(boutique.lectures) == 3
    d = racine / "annonces" / "226500000001"
    a = archive.lire_annonce(racine, "226500000001")
    assert a["titre"] == "Ecran Redmi Note 10" and a["sku"] == "O5-226500000001" and a["prix"] == "29.90"
    assert a["aspects"]["Marque"] == ["Xiaomi"] and a["politiques"]["livraison"] == "Lettre suivie (11)"
    assert a["lieu"]["code_postal"] == "13001" and "<script" not in a["description"]
    assert a["photos_locales"] == ["01.jpg", "02.jpg"] and (d / "photos" / "01.jpg").read_bytes() == JPEG
    assert (d / "annonce.xml").read_bytes().startswith(b"<") and "Écran testé" in (d / "description.html").read_text("utf-8")
    assert index["226500000001"]["photos_ok"] == 2 and archive.lire_etat(racine)["derniere_complete"]

    # Deuxième passage : rien n'a changé, rien n'est relu.
    sauvegarder(app)
    assert len(boutique.lectures) == 3

    # Une annonce change de prix, une autre disparaît d'eBay : seule la première est relue, l'autre est gardée.
    boutique.items = [ITEMS[0], (ITEMS[1][0], ITEMS[1][1], "17.90")]
    sauvegarder(app)
    assert boutique.lectures[3:] == ["226500000002"]
    index = archive.lire_index(racine)
    assert index["226500000003"]["en_ligne"] is False and index["226500000003"]["retiree_le"]
    assert (racine / "annonces" / "226500000003" / "photos" / "01.jpg").exists()
    page = client.get("/ebay/sauvegarde").get_data(as_text=True)
    assert "Batterie iPhone 12" in page and "plus en ligne depuis" in page and "Sauvegarder mes annonces" in page
    page = client.get("/ebay/sauvegarde?filtre=retirees").get_data(as_text=True)
    assert "Connecteur de charge" in page and "Batterie iPhone 12" not in page
    # « Tout relire » relit même ce qui est à jour.
    sauvegarder(app, complet=True)
    assert len(boutique.lectures) == 6


def test_fiche_photos_et_securite(client, app, conn, ebay):
    configurer(conn, connecte=True)
    Boutique(ebay, ITEMS[:1])
    sauvegarder(app)
    page = client.get("/ebay/sauvegarde/annonce/226500000001").get_data(as_text=True)
    assert "O5-226500000001" in page and "Redmi Note 10" in page and "eBay Managed Payments (33)" in page
    photo = client.get("/ebay/sauvegarde/photo/226500000001/01.jpg")
    assert photo.status_code == 200 and photo.data == JPEG
    desc = client.get("/ebay/sauvegarde/description/226500000001")
    assert desc.status_code == 200 and "default-src 'none'" in desc.headers["Content-Security-Policy"]
    assert client.get("/ebay/sauvegarde/photo/226500000001/..%2Findex.json").status_code == 404
    assert client.get("/ebay/sauvegarde/photo/..%2F..%2Fx/01.jpg").status_code == 404
    assert client.get("/ebay/sauvegarde/annonce/abc").status_code == 404
    assert client.get("/ebay/sauvegarde/fichier/..%2Fstock.db").status_code == 404
    csv = client.get("/ebay/sauvegarde/inventaire.csv").get_data(as_text=True)
    assert csv.startswith("\ufeffN° annonce;Titre;SKU") and "226500000001;Ecran Redmi Note 10;O5-226500000001;29,90" in csv


def test_photos_manquantes_reessayees(client, app, conn, ebay):
    configurer(conn, connecte=True)
    boutique = Boutique(ebay, ITEMS[:1])
    boutique.photos_ko = {"tout"}
    sauvegarder(app)
    racine = archive.racine(Path(app.config["DOSSIER_DONNEES"]))
    assert archive.lire_index(racine)["226500000001"]["photos_ok"] == 0
    assert "photo(s) non téléchargées" in archive.lire_etat(racine)["messages"][0]
    boutique.photos_ko = set()
    sauvegarder(app)                               # relue car incomplète
    assert archive.lire_index(racine)["226500000001"]["photos_ok"] == 2 and len(boutique.lectures) == 2


def test_limite_du_jour_et_reprise(client, app, conn, ebay, monkeypatch):
    configurer(conn, connecte=True)
    boutique = Boutique(ebay, ITEMS)
    monkeypatch.setattr(archive, "LECTURES_PAR_JOUR", 2)
    sauvegarder(app)
    racine = archive.racine(Path(app.config["DOSSIER_DONNEES"]))
    etat = archive.lire_etat(racine)
    assert len(boutique.lectures) == 2 and etat["reste"] == 1 and not etat.get("derniere_complete")
    assert "restent à sauvegarder" in etat["messages"][0]
    reg = archive.lire_reglages(racine)
    etat["debut"] = "2026-01-01 10:00:00"          # il y a longtemps : la reprise automatique doit se faire
    assert archive._a_faire(reg, etat, datetime(2026, 1, 1, 14, 0))
    etat["debut"] = "2026-01-01 13:30:00"          # il y a 30 minutes : on attend
    assert not archive._a_faire(reg, etat, datetime(2026, 1, 1, 14, 0))


def test_rendez_vous_de_la_semaine():
    reg = {"auto": True, "jour": 6, "heure": 21}
    dimanche_soir = datetime(2026, 12, 27, 21, 30)   # un dimanche
    assert archive._a_faire(reg, {"debut": "2026-12-20 21:05:00"}, dimanche_soir)
    assert not archive._a_faire(reg, {"debut": "2026-12-27 21:01:00"}, dimanche_soir)
    assert not archive._a_faire(reg, {"debut": "2026-12-20 21:05:00"}, datetime(2026, 12, 27, 20, 0))
    assert archive._a_faire(reg, {}, dimanche_soir)
    assert not archive._a_faire({**reg, "auto": False}, {}, dimanche_soir)


def test_fichier_tout_en_un(client, app, conn, ebay):
    configurer(conn, connecte=True)
    Boutique(ebay, ITEMS[:2])
    sauvegarder(app)
    client.post("/ebay/sauvegarde", data={"action": "exporter"})
    archive.attendre()
    racine = archive.racine(Path(app.config["DOSSIER_DONNEES"]))
    nom = archive.lire_etat(racine)["export"]
    r = client.get(f"/ebay/sauvegarde/fichier/{nom}")
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.data))
    noms = z.namelist()
    assert "inventaire.csv" in noms and "LISEZ-MOI.txt" in noms
    assert "annonces/226500000001/photos/01.jpg" in noms and "annonces/226500000002/annonce.json" in noms
    csv = z.read(next(n for n in noms if n.startswith("republier/"))).decode("utf-8")
    lignes = csv.split("\r\n")
    assert lignes[1].startswith("*Action(SiteID=France") and "Lettre suivie (11)" in csv and "30 days (22)" in csv
    assert ";13001;" in csv and "O5-226500000001" in csv
    assert "Lettre suivie (11)" in z.read("LISEZ-MOI.txt").decode("utf-8")


def test_copie_vers_un_autre_dossier(client, app, conn, ebay, tmp_path):
    configurer(conn, connecte=True)
    Boutique(ebay, ITEMS[:1])
    client.post("/ebay/sauvegarde", data={"action": "reglages", "auto": "1", "jour": "4", "heure": "20",
                                          "copie_dossier": str(tmp_path / "OneDrive")})
    racine = archive.racine(Path(app.config["DOSSIER_DONNEES"]))
    reg = archive.lire_reglages(racine)
    assert reg["jour"] == 4 and reg["heure"] == 20 and reg["auto"] is True
    sauvegarder(app)
    copie_photo = tmp_path / "OneDrive" / "SNOWOLF - annonces eBay" / "annonces" / "226500000001" / "photos" / "01.jpg"
    assert copie_photo.read_bytes() == JPEG
    assert "fichier(s) copiés" in " ".join(archive.lire_etat(racine)["messages"])


def test_remettre_en_ligne_avec_les_photos_du_pc(client, app, conn, ebay):
    configurer(conn, connecte=True)
    Boutique(ebay, ITEMS[:2])
    sauvegarder(app)
    r = client.post("/ebay/sauvegarde", data={"action": "remettre", "numeros": ["226500000001", "226500000002"]})
    assert r.status_code == 302 and "/ebay/copier" in r.headers["Location"]
    lot = copie.lire_lot(Path(app.config["DOSSIER_DONNEES"]) / "copies")
    assert lot["etat"] == "pret" and lot["destination"] == "principal" and len(lot["annonces"]) == 2
    a = lot["annonces"][0]
    assert a["choisie"] and a["photos"][0].startswith("file:") and a["sku"] == "O5-226500000001"
    # Les photos partent du PC, pas des liens eBay (qui ont pu disparaître).
    envoyees = []
    ebay.repondre("POST", r".*/create_image_from_file", corps=lambda c, p: (envoyees.append(c) or 201,
                                                                          {"imageUrl": "https://i.ebayimg.com/images/g/N/s-l1600.jpg"}))
    urls, echecs = copie.recopier_photos("PRODUCTION", "UTIL", a["photos"])
    assert echecs == 0 and urls == ["https://i.ebayimg.com/images/g/N/s-l1600.jpg"] * 2
    assert all(JPEG in c for c in envoyees)


def test_page_sans_compte(client, app, conn, ebay):
    page = client.get("/ebay/sauvegarde").get_data(as_text=True)
    assert "Connectez d'abord" in page or "Connectez votre compte eBay" in page
    assert "Aucune annonce sauvegardée" in page
    assert "Sauvegarde des annonces" in client.get("/ebay").get_data(as_text=True)


def test_photo_morte_ne_bloque_pas(tmp_path, monkeypatch):
    from datetime import datetime
    from stock.ebay import archive
    (tmp_path / "annonce.json").write_text("{}")
    monkeypatch.setattr(archive, "_signature", lambda r: "s")
    entree = {"signature": "s", "photos": 3, "photos_ok": 2, "lu_le": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    assert archive._a_relire({**entree, "essais_photos": 1}, {}, datetime.now(), tmp_path) == 2
    assert archive._a_relire({**entree, "essais_photos": archive.ESSAIS_PHOTOS}, {}, datetime.now(), tmp_path) is None
