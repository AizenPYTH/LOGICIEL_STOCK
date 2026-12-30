"""Wolfy corrige des annonces eBay en ligne, avec OK, sauvegarde et annulation. Tout est simulé."""
from pathlib import Path

import pytest

from test_assistant import ia, outil, texte  # noqa: F401 (fixture)
from test_copie_annonces import ITEM
from test_ebay import FauxEbay, configurer, ebay  # noqa: F401 (fixture)

from stock import db
from stock.ebay import corrections
from stock.services import ErreurMetier


class Compte:
    """Annonces simulées : GetItem renvoie l'état courant ; les révisions le modifient."""

    def __init__(self, ebay):
        self.titres = {"226500000001": "TOP CASE APPLE MACBOOK AIR A1502 AZERTY FRANCE GRADE A"}
        self.revisions = []
        ebay.repondre("POST", "/ws/api.dll", corps=self.repondre)

    def repondre(self, corps, _params):
        t = corps.decode()
        nom = t.split("Request ")[0].split("<")[-1]
        if nom == "GetItem":
            n = t.split("<ItemID>")[1].split("<")[0]
            if n not in self.titres:
                return 200, ('<?xml version="1.0"?><GetItemResponse xmlns="urn:ebay:apis:eBLBaseComponents"><Ack>Failure'
                             "</Ack><Errors><LongMessage>Objet introuvable.</LongMessage><ErrorCode>17</ErrorCode>"
                             "</Errors></GetItemResponse>").encode()
            return 200, ITEM.format(n=n, titre=self.titres[n]).encode()
        self.revisions.append((nom, t))
        if nom == "ReviseFixedPriceItem" and "<Title>" in t:
            n = t.split("<ItemID>")[1].split("<")[0]
            self.titres[n] = t.split("<Title>")[1].split("</Title>")[0]
        return 200, (f'<?xml version="1.0"?><{nom}Response xmlns="urn:ebay:apis:eBLBaseComponents"><Ack>Success</Ack>'
                     f"</{nom}Response>").encode()


def annonce_locale(app):
    c = db.connecter(app.config["CHEMIN_DB"])
    c.execute("INSERT INTO ebay_annonces (item_id, sku, titre, prix, quantite, quantite_vendue, maj_le)"
              " VALUES ('226500000001', 'X-1', 'TOP CASE APPLE MACBOOK AIR A1502 AZERTY FRANCE GRADE A', '29.90', 5, 2, '2026-12-01')")
    c.commit()
    c.close()


def test_corriger_puis_annuler(app, conn, ebay):
    configurer(conn, connecte=True)
    annonce_locale(app)
    compte = Compte(ebay)
    donnees = Path(app.config["DOSSIER_DONNEES"])
    op = corrections.corriger(conn, donnees, [{
        "item_id": "226500000001", "titre": 'Top Case Apple MacBook Pro Retina 13" A1502 AZERTY France Grade A',
        "prix": 24.5, "quantite": 4, "caracteristiques": {"Modèle": "MacBook Pro A1502", "Marque": None}}])
    ligne = op["annonces"][0]
    assert ligne["ok"], ligne["message"]
    assert ligne["avant"]["titre"].startswith("TOP CASE APPLE MACBOOK AIR") and ligne["avant"]["prix"] == "29.90"
    assert ligne["avant"]["quantite"] == 3 and ligne["avant"]["caracteristiques"]["Marque"] == ["Xiaomi"]
    revise = next(t for n, t in compte.revisions if n == "ReviseFixedPriceItem")
    assert "MacBook Pro Retina 13&quot;" in revise or 'MacBook Pro Retina 13"' in revise
    assert "<Name>Modèle</Name><Value>MacBook Pro A1502</Value>" in revise and "Xiaomi" not in revise
    statut = next(t for n, t in compte.revisions if n == "ReviseInventoryStatus")
    assert "<StartPrice>24.50</StartPrice>" in statut and "<Quantity>4</Quantity>" in statut
    a = conn.execute("SELECT titre, prix, quantite FROM ebay_annonces WHERE item_id = '226500000001'").fetchone()
    assert a["titre"].startswith("Top Case Apple MacBook Pro") and a["prix"] == "24.50" and a["quantite"] == 6
    assert (corrections.dossier(donnees) / f"{op['id']}.json").is_file()

    compte.revisions.clear()
    r = corrections.annuler(conn, donnees, op["id"])
    assert r["remises"] == 1 and not r["erreurs"]
    revise = next(t for n, t in compte.revisions if n == "ReviseFixedPriceItem")
    assert "TOP CASE APPLE MACBOOK AIR A1502" in revise and "<Value>Xiaomi</Value>" in revise
    statut = next(t for n, t in compte.revisions if n == "ReviseInventoryStatus")
    assert "<StartPrice>29.90</StartPrice>" in statut and "<Quantity>3</Quantity>" in statut
    with pytest.raises(ErreurMetier):
        corrections.annuler(conn, donnees, op["id"])            # pas deux fois


def test_refus_avant_tout_envoi(app, conn, ebay):
    configurer(conn, connecte=True)
    compte = Compte(ebay)
    donnees = Path(app.config["DOSSIER_DONNEES"])
    for mauvais in ([{"item_id": "226500000001", "titre": "x" * 81}], [{"item_id": "226500000001", "quantite": 0}],
                    [{"item_id": "abc", "prix": 3}], [{"item_id": "226500000001"}], []):
        with pytest.raises(ErreurMetier):
            corrections.corriger(conn, donnees, mauvais)
    assert compte.revisions == []
    op = corrections.corriger(conn, donnees, [{"item_id": "226599999999", "prix": 5}])
    assert not op["annonces"][0]["ok"] and "introuvable" in op["annonces"][0]["message"] and compte.revisions == []


def test_wolfy_demande_le_ok_puis_corrige(client, app, conn, ebay, ia):
    configurer(conn, connecte=True)
    annonce_locale(app)
    compte = Compte(ebay)
    prevoir, cid = ia
    entree = {"annonces": [{"item_id": "226500000001", "titre": 'Top Case Apple MacBook Pro 13" A1502 AZERTY France Grade A'}]}
    prevoir(("tool_use", [outil("corriger_annonces", entree)]), ("end_turn", [texte("Titre corrigé.")]))
    d = client.post("/assistant/api/message", json={"conversation": cid, "texte": "corrige le titre"}).get_json()
    assert d["attente"]["outil"] == "corriger_annonces"
    resume = d["attente"]["resume"]
    assert "226500000001" in resume and "MACBOOK AIR" in resume and "MacBook Pro 13" in resume
    assert compte.revisions == []                               # rien avant le OK
    d = client.post("/assistant/api/confirmer", json={"conversation": cid, "ok": True}).get_json()
    assert d["ok"] and d["evenements"][-1]["texte"] == "Titre corrigé."
    assert any(n == "ReviseFixedPriceItem" for n, _ in compte.revisions)
    page = client.get("/ebay/corrections").get_data(as_text=True)
    assert "226500000001" in page and "Annuler cette correction" in page
    op = corrections.lister(Path(app.config["DOSSIER_DONNEES"]))[0]
    r = client.post("/ebay/corrections", data={"operation": op["id"]}, follow_redirects=True)
    assert "remises comme avant" in r.get_data(as_text=True)
    assert compte.titres["226500000001"].startswith("TOP CASE APPLE MACBOOK AIR")


def test_wolfy_refus_rien_ne_part(client, app, conn, ebay, ia):
    configurer(conn, connecte=True)
    compte = Compte(ebay)
    prevoir, cid = ia
    prevoir(("tool_use", [outil("corriger_annonces", {"annonces": [{"item_id": "226500000001", "prix": 9}]})]),
            ("end_turn", [texte("D'accord, je ne touche à rien.")]))
    client.post("/assistant/api/message", json={"conversation": cid, "texte": "baisse"})
    client.post("/assistant/api/confirmer", json={"conversation": cid, "ok": False})
    assert compte.revisions == []
