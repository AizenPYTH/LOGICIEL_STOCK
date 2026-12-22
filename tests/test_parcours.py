"""Le parcours complet du schéma : camion -> lot -> Mac -> pièces -> bac."""

import io

import pytest

import outils  # noqa: E402
from stock import atelier, services
from stock.services import ErreurMetier


def cat(conn, code):
    return conn.execute("SELECT * FROM categories WHERE code = ?", (code,)).fetchone()


def preparer_mac(conn, numero="C02XK1ABJG5H"):
    lot_code = services.creer_lot(conn, "Ali", "Fournisseur A", "2026-12-01", 10)
    lot = services.lot_par_code(conn, lot_code)
    crees, _ = services.ajouter_macs(conn, "Ali", lot, [numero], "MacBook Pro 13 2017")
    atelier.mettre_a_jour_mac(conn, "Ali", services.mac_par_code(conn, crees[0]), {"reference": "A1708"})
    conn.commit()
    return services.mac_par_code(conn, crees[0])


def test_identifiants_au_format_du_schema(conn):
    mac = preparer_mac(conn)
    assert mac["lot_code"] == "LOT-001"
    assert mac["code"] == "MAC-001"
    codes = outils.demonter(conn, "Ali", mac, [{"categorie_id": cat(conn, "ECR")["id"]}])
    assert codes == ["P-000001"]
    assert services.creer_bac(conn, "Ali", cat(conn, "ECR")["id"], "Étagère A2") == "BAC-ECR-01"
    assert services.creer_bac(conn, "Ali", cat(conn, "ECR")["id"]) == "BAC-ECR-02"
    assert services.creer_bac(conn, "Ali", cat(conn, "BAT")["id"]) == "BAC-BAT-01"


def test_tracabilite_ecran_jusqu_au_lot(conn):
    mac = preparer_mac(conn)
    ecran, batterie = cat(conn, "ECR"), cat(conn, "BAT")
    outils.diagnostiquer(conn, "Ali", mac, {
        ecran["id"]: ("ok", None),
        batterie["id"]: ("defectueux", "ne charge plus"),
    })
    mac = services.mac_par_code(conn, mac["code"])
    assert mac["statut"] == "diagnostique"
    assert mac["diagnostic"] == "defectueux"

    codes = outils.demonter(conn, "Sam", mac, [
        {"categorie_id": ecran["id"]},
        {"categorie_id": batterie["id"], "dommage": True, "dommage_note": "gonflée"},
    ])
    bac = services.creer_bac(conn, "Sam", ecran["id"], "Étagère A2")
    services.ranger(conn, "Sam", codes[0], bac)
    conn.commit()

    piece = services.piece_par_code(conn, codes[0])
    assert piece["test_avant_demontage"] == "ok"          # recopié du diagnostic
    assert piece["mac_code"] == mac["code"]
    assert piece["lot_code"] == "LOT-001"
    assert piece["emplacement"] == "Étagère A2"
    trace = services.trace_piece(piece)
    produit = piece["produit_code"]
    assert produit and produit.startswith("PR-")                 # regroupée dans un produit commercial
    assert [m["code"] for m in trace] == ["LOT-001", "MAC-001", codes[0], produit, bac]

    autre = services.piece_par_code(conn, codes[1])
    assert autre["test_avant_demontage"] == "defectueux"
    assert autre["dommage"] == 1
    assert services.mac_par_code(conn, mac["code"])["statut"] == "demonte"


def test_deplacer_un_bac_deplace_ses_pieces(conn):
    mac = preparer_mac(conn)
    ram = cat(conn, "RAM")
    codes = outils.demonter(conn, "Ali", mac, [{"categorie_id": ram["id"], "quantite": 2}])
    assert len(codes) == 2  # une étiquette par barrette
    bac = services.creer_bac(conn, "Ali", ram["id"], "Étagère A2")
    for c in codes:
        services.ranger(conn, "Ali", c, bac)
    assert services.deplacer_bac(conn, "Ali", bac, "Étagère C1") == 2
    for c in codes:
        assert services.piece_par_code(conn, c)["emplacement"] == "Étagère C1"


def test_bac_refuse_une_autre_categorie(conn):
    mac = preparer_mac(conn)
    codes = outils.demonter(conn, "Ali", mac, [{"categorie_id": cat(conn, "SSD")["id"]}])
    bac_ecran = services.creer_bac(conn, "Ali", cat(conn, "ECR")["id"])
    with pytest.raises(ErreurMetier, match="réservé"):
        services.ranger(conn, "Ali", codes[0], bac_ecran)
    bac_mixte = services.creer_bac(conn, "Ali", None)
    assert bac_mixte.startswith("BAC-MIX-")
    services.ranger(conn, "Ali", codes[0], bac_mixte)


def test_sortie_et_remise_en_stock(conn):
    mac = preparer_mac(conn)
    code = outils.demonter(conn, "Ali", mac, [{"categorie_id": cat(conn, "CLA")["id"]}])[0]
    bac = services.creer_bac(conn, "Ali", cat(conn, "CLA")["id"])
    services.ranger(conn, "Ali", code, bac)
    services.sortir_piece(conn, "Ali", code, "vendue", "commande 123")
    p = services.piece_par_code(conn, code)
    assert p["statut"] == "vendue" and p["bac_id"] is None
    with pytest.raises(ErreurMetier):
        services.sortir_piece(conn, "Ali", code)
    with pytest.raises(ErreurMetier):
        services.ranger(conn, "Ali", code, bac)
    services.remettre_en_stock(conn, "Ali", code)
    assert services.piece_par_code(conn, code)["statut"] == "en_stock"


def test_resolution_des_scans(conn):
    mac = preparer_mac(conn, "C02XK1ABJG5H")
    code = outils.demonter(conn, "Ali", mac, [{"categorie_id": cat(conn, "ECR")["id"]}])[0]
    conn.commit()
    assert services.resoudre(conn, " p-000001 ") == {"type": "piece", "code": "P-000001"}
    assert services.resoudre(conn, "C02XK1ABJG5H")["code"] == mac["code"]
    assert services.resoudre(conn, "SC02XK1ABJG5H")["code"] == mac["code"]  # préfixe « S » du carton Apple
    assert services.resoudre(conn, "LOT-001")["type"] == "lot"
    assert services.resoudre(conn, "P-999999") is None
    assert services.resoudre(conn, "") is None
    # Douchette réglée en QWERTY sur un PC AZERTY
    assert services.resoudre(conn, 'P)ààààà&')["code"] == code
    assert services.resoudre(conn, "?QC)àà&")["code"] == mac["code"]


def test_numeros_de_serie_colles_depuis_excel(conn):
    assert services.lire_numeros_serie("c02aaa\r\nC02BBB\n\nC02AAA\tC02CCC; c02ddd") == ["C02AAA", "C02BBB", "C02CCC", "C02DDD"]
    lot = services.lot_par_code(conn, services.creer_lot(conn, None, "F", None))
    crees, ignores = services.ajouter_macs(conn, None, lot, ["A1", "A2"])
    crees2, ignores2 = services.ajouter_macs(conn, None, lot, ["A2", "A3"])
    assert len(crees) == 2 and crees2 == ["MAC-003"] and ignores2 == ["A2"]


def test_historique_garde_qui_a_fait_quoi(conn):
    mac = preparer_mac(conn)
    outils.demonter(conn, "Karim", mac, [{"categorie_id": cat(conn, "ECR")["id"]}])
    lignes = services.historique(conn, "P-000001")
    assert lignes[0]["operateur"] == "Karim"
    assert "MAC-001" in lignes[0]["details"]


# --------------------------------------------------------------------------
# Par l'interface web
# --------------------------------------------------------------------------

def recevoir(client, texte="C02XK0AAJ1WK A1466\nC02XK0BBJ1WK A1466", fournisseur="Recycleur Nord", **autres):
    """Réception d'une palette par la page (liste collée), puis validation de l'import."""
    r = client.post("/reception", data={"fournisseur": fournisseur, "date_reception": "2026-12-15", "texte": texte, **autres},
                    content_type="multipart/form-data")
    assert r.status_code == 302 and "/reception/import/" in r.headers["Location"], r.get_data(as_text=True)[:500]
    r = client.post(r.headers["Location"], data={"action": "valider"})
    assert r.status_code == 302 and "/lots/LOT-" in r.headers["Location"]
    return r


def points(conn):
    return {p["code"]: p["id"] for p in conn.execute("SELECT id, code FROM points_diagnostic")}


def test_parcours_complet_par_les_pages(client, conn):
    recevoir(client, documents=(io.BytesIO(b"liste"), "liste fournisseur.pdf"))
    page = client.get("/lots/LOT-001").get_data(as_text=True)
    assert "MAC-001" in page and "MAC-002" in page and "liste fournisseur.pdf" in page

    pt = points(conn)
    r = client.post("/macs/MAC-001/diagnostic", data={f"etat_{pt['ECRAN']}": "ok", "suite": "suivant"})
    assert r.headers["Location"].endswith("/macs/MAC-002/diagnostic?precedent=MAC-001")   # retour possible au précédent

    ecran = cat(conn, "ECR")["id"]
    r = client.post("/macs/MAC-001/demontage", data={f"decision_{ecran}": "vente", f"quantite_{ecran}": "1",
                                                      f"grade_{ecran}": "A", "suite": "fiche"})
    assert r.status_code == 302
    page = client.get("/macs/MAC-001").get_data(as_text=True)
    assert "P-000001" in page

    client.post("/bacs", data={"categorie_id": str(ecran), "emplacement": "Étagère A2", "nombre": "1"})
    r = client.post("/pieces/P-000001/ranger", data={"bac": "bac-ecr-01"})
    page = client.get("/pieces/P-000001").get_data(as_text=True)
    assert "LOT-001" in page and "MAC-001" in page and "BAC-ECR-01" in page and "Étagère A2" in page

    assert client.get("/aller?code=P-000001").headers["Location"].endswith("/pieces/P-000001")
    assert client.get("/aller?code=C02XK0AAJ1WK").headers["Location"].endswith("/macs/MAC-001")
    assert client.get("/aller?code=PR-00001").headers["Location"].endswith("/produits/PR-00001")
    for url in ["/", "/reception", "/lots", "/macs", "/diagnostic", "/demontage", "/produits", "/produits/PR-00001",
                "/produits/PR-00001/ebay", "/pieces", "/pieces?etat=a_ranger", "/bacs", "/bacs/BAC-ECR-01", "/scan",
                "/historique", "/parametres", "/parametres/donnees", "/impressions", "/apple", "/ebay", "/ebay/revue",
                "/ventes", "/recherche?q=MAC", "/etiquettes/apercu?codes=P-000001,BAC-ECR-01,MAC-001,LOT-001",
                "/etiquettes/apercu?test=1", "/etiquettes/image/P-000001.png"]:
        assert client.get(url).status_code == 200, url
    assert client.get("/pieces/P-999999").status_code == 404


def test_api_du_telephone(client, conn):
    recevoir(client, "C02XK0AAJ1WK A1466")
    ssd = cat(conn, "SSD")["id"]
    client.post("/macs/MAC-001/demontage", data={f"decision_{ssd}": "vente", f"quantite_{ssd}": "2"})
    client.post("/bacs", data={"categorie_id": str(ssd), "emplacement": "Étagère A1"})

    r = client.post("/api/scan", json={"code": "P-000001", "mode": "rechercher"}).get_json()
    assert r["ok"] and r["carte"]["type"] == "piece"
    assert [e["titre"] for e in r["carte"]["trace"]][:4] == ["PALETTE", "MACBOOK", "PIÈCE PHYSIQUE", "PRODUIT COMMERCIAL"]
    assert r["carte"]["emplacement"]["bac"] is None

    r = client.post("/api/scan", json={"code": "P-000001", "mode": "ranger"}).get_json()
    assert not r["ok"] and "BAC" in r["message"]
    r = client.post("/api/scan", json={"code": "BAC-SSD-01", "mode": "ranger"}).get_json()
    assert r["ok"] and r["action"] == "bac_actif"
    r = client.post("/api/scan", json={"code": "P-000001", "mode": "ranger", "bac": "BAC-SSD-01"}).get_json()
    assert r["ok"] and r["action"] == "rangee"
    assert r["carte"]["emplacement"]["bac"] == "BAC-SSD-01" and r["carte"]["emplacement"]["lieu"] == "Étagère A1"

    r = client.post("/api/scan", json={"code": "P-000001", "mode": "deplacer"}).get_json()
    assert not r["ok"]
    r = client.post("/api/bac/deplacer", json={"bac": "BAC-SSD-01", "emplacement": "Étagère Z9", "zone": "Réserve"}).get_json()
    assert r["ok"]
    assert services.piece_par_code(conn, "P-000001")["emplacement"] == "Étagère Z9"

    r = client.post("/api/scan", json={"code": "P-000002", "mode": "sortie"}).get_json()
    assert r["ok"]
    r = client.post("/api/scan", json={"code": "P-000002", "mode": "sortie"}).get_json()
    assert not r["ok"]

    r = client.post("/api/scan", json={"code": "INCONNU", "mode": "rechercher"})
    assert r.status_code == 404 and not r.get_json()["ok"]

    # Réimpression du QR depuis le téléphone : mise en file d'impression, sans doublon
    r = client.post("/api/piece/action", json={"code": "P-000001", "action": "reimprimer"}).get_json()
    assert r["ok"]
    assert conn.execute("SELECT COUNT(*) FROM impressions WHERE code = 'P-000001' AND statut = 'en_attente'").fetchone()[0] == 1

    hist = services.historique(conn, "P-000001")
    assert any(h["operateur"] == "Test" for h in hist)


def test_impression_zebra_reseau(client, conn):
    """Le ZPL part bien vers l'imprimante réseau (fausse imprimante locale), via la file d'impression."""
    import socket
    import threading

    from stock import impression

    serveur = socket.socket()
    serveur.bind(("127.0.0.1", 0))
    serveur.listen(1)
    recu = []

    def ecouter():
        s, _ = serveur.accept()
        morceaux = []
        while True:
            d = s.recv(65536)
            if not d:
                break
            morceaux.append(d)
        recu.append(b"".join(morceaux))
        s.close()

    t = threading.Thread(target=ecouter, daemon=True)
    t.start()
    client.post("/parametres", data={
        "imprimante_mode": "zebra_reseau", "imprimante_ip": "127.0.0.1",
        "imprimante_port": str(serveur.getsockname()[1]),
    })
    recevoir(client, "C02XK0AAJ1WK A1466")
    r = client.post("/etiquettes/imprimer", data={"codes": "LOT-001", "retour": "/lots/LOT-001"})
    assert r.headers["Location"].endswith("/lots/LOT-001")
    bilan = impression.traiter_file(conn)
    conn.commit()
    t.join(5)
    serveur.close()
    assert bilan["erreurs"] == 0
    zpl = recu[0].decode("utf-8")
    assert zpl.startswith("^XA") and "LOT-001" in zpl and zpl.strip().endswith("^XZ")


def test_retour_ne_sort_pas_du_logiciel(client):
    r = client.post("/operateur", data={"operateur": "Ali", "retour": "https://exemple.com/"})
    assert r.headers["Location"] == "/"
    r = client.post("/operateur", data={"operateur": "Ali", "retour": "//exemple.com"})
    assert r.headers["Location"] == "/"


def test_sauvegarde_zip(client):
    import zipfile

    recevoir(client, "C02XK0AAJ1WK A1466", documents=(io.BytesIO(b"x"), "doc.txt"))
    r = client.get("/sauvegarde")
    noms = zipfile.ZipFile(io.BytesIO(r.data)).namelist()
    assert "stock.db" in noms and any(n.startswith("documents/") for n in noms)


def test_envoi_depuis_un_autre_site_refuse(client):
    r = client.post("/reception", data={"fournisseur": "Pirate"}, headers={"Origin": "https://exemple.com"})
    assert r.status_code == 403
    r = client.post("/reception", data={"fournisseur": "OK"}, headers={"Origin": "http://localhost"})
    assert r.status_code == 302


def test_saisies_non_numeriques(client, conn):
    r = client.post("/reception", data={"fournisseur": "F", "quantite": "beaucoup"}, follow_redirects=True)
    assert "nombre" in r.get_data(as_text=True)
    recevoir(client, "C02XK0AAJ1WK A1466")
    ecran = cat(conn, "ECR")["id"]
    r = client.post("/macs/MAC-001/demontage", data={f"decision_{ecran}": "vente", f"quantite_{ecran}": "x"})
    assert r.status_code == 200 and "quantité" in r.get_data(as_text=True)


def test_pages_sensibles_reservees_au_pc(client):
    """Un téléphone du Wi-Fi scanne et prend des photos, mais ne voit ni les clés eBay, ni les sauvegardes."""
    wifi = {"REMOTE_ADDR": "192.168.1.42"}
    for chemin in ("/parametres/ebay", "/parametres/sauvegardes", "/sauvegarde", "/mise-a-jour"):
        assert client.get(chemin, environ_base=wifi).status_code == 403, chemin
        assert client.get(chemin).status_code in (200, 302), chemin
    assert client.post("/ebay/connexion/exporter", data={"mot_de_passe": "12345678"}, environ_base=wifi).status_code == 403
    assert client.get("/scan", environ_base=wifi).status_code == 200
    assert client.get("/macs", environ_base=wifi).status_code == 200
