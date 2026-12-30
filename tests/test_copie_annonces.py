"""Copier des annonces eBay par leurs liens vers le compte connecté, et filtres des annonces.
Tout est simulé : aucun appel ne part vers eBay."""

from test_ebay import FauxEbay, configurer, ebay  # noqa: F401 (fixture)

from stock.ebay import classement, copie, synchro

ITEM = """<?xml version="1.0" encoding="utf-8"?><GetItemResponse xmlns="urn:ebay:apis:eBLBaseComponents">
<Ack>Success</Ack><Item><ItemID>{n}</ItemID><SKU>O5-{n}</SKU><Title>{titre}</Title>
<Description><![CDATA[<p>Écran testé.</p><script>alert(1)</script>]]></Description>
<PrimaryCategory><CategoryID>43304</CategoryID><CategoryName>Écrans LCD</CategoryName></PrimaryCategory>
<StartPrice currencyID="EUR">29.90</StartPrice><Quantity>5</Quantity>
<SellingStatus><QuantitySold>2</QuantitySold><ListingStatus>Active</ListingStatus></SellingStatus>
<ConditionID>3000</ConditionID><ConditionDisplayName>Occasion</ConditionDisplayName>
<ConditionDescription>Petite rayure</ConditionDescription>
<ItemSpecifics><NameValueList><Name>Marque</Name><Value>Xiaomi</Value></NameValueList>
<NameValueList><Name>Modèle</Name><Value>Redmi Note 10</Value></NameValueList></ItemSpecifics>
<PictureDetails><PictureURL>https://i.ebayimg.com/images/g/abc/s-l500.jpg</PictureURL>
<PictureURL>https://i.ebayimg.com/images/g/def/s-l500.jpg</PictureURL></PictureDetails>
<ProductListingDetails><EAN>Non applicable</EAN></ProductListingDetails>
<Seller><UserID>snowolf_store</UserID></Seller>
<ListingDetails><ViewItemURL>https://www.ebay.fr/itm/{n}</ViewItemURL></ListingDetails></Item></GetItemResponse>"""

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 200


def ok(nom, interieur=""):
    return (f'<?xml version="1.0"?><{nom}Response xmlns="urn:ebay:apis:eBLBaseComponents"><Ack>Success</Ack>'
            f"{interieur}</{nom}Response>").encode()


def trading_simule(ebay, envoyes):
    def repondre(corps, _params):
        texte = corps.decode()
        if "GetItemRequest" in texte:
            n = texte.split("<ItemID>")[1].split("<")[0]
            return 200, ITEM.format(n=n, titre=f"Ecran Complet Redmi Note 10 5G n{n}").encode()
        if "VerifyAddFixedPriceItemRequest" in texte:
            envoyes.append(("verifier", texte))
            return 200, ok("VerifyAddFixedPriceItem", "<Fees><Fee><Name>ListingFee</Name>"
                           "<Fee currencyID=\"EUR\">0.0</Fee></Fee></Fees>")
        if "AddFixedPriceItemRequest" in texte:
            envoyes.append(("publier", texte))
            return 200, ok("AddFixedPriceItem", f"<ItemID>99000{len(envoyes)}</ItemID>")
        return 500, b"inconnu"
    ebay.repondre("POST", "/ws/api.dll", corps=repondre)
    ebay.repondre("GET", r"/images/g/.*", corps=JPEG)
    compteur = {"n": 0}

    def media(_corps, _params):
        compteur["n"] += 1
        return 201, {"imageUrl": f"https://i.ebayimg.com/images/g/MOI{compteur['n']}/s-l1600.jpg"}
    ebay.repondre("POST", r".*/create_image_from_file", corps=media)


def test_liens_reconnus():
    assert copie.numero_direct("https://www.ebay.fr/itm/Ecran-Redmi/226512345678?hash=x") == "226512345678"
    assert copie.numero_direct("https://www.ebay.fr/itm/226512345678") == "226512345678"
    assert copie.numero_direct(" 226512345678 ") == "226512345678"
    assert copie.numero_direct("https://www.ebay.fr/sch/i.html?_nkw=x") is None
    c = copie.criteres_recherche("https://www.ebay.fr/sch/i.html?_ssn=snowolf_store&_nkw=ecran+redmi&_sacat=0")
    assert c["mots"] == "ecran redmi" and c["vendeur"] == "snowolf_store" and c["categorie"] is None
    c = copie.criteres_recherche("https://www.ebay.fr/b/Ecrans-LCD/43304/bn_1234")
    assert c["categorie"] == "43304"
    assert copie.criteres_recherche("https://www.ebay.fr/str/snowolfstore/Ecrans/_i.html?store_cat=7")["boutique"]
    assert copie.decouper_liens("a\nb , a ; c") == ["a", "b", "c"]


def test_copie_complete(client, app, conn, ebay):
    configurer(conn, connecte=True)
    envoyes = []
    trading_simule(ebay, envoyes)
    r = client.post("/ebay/copier", data={"action": "lire", "liens": "https://www.ebay.fr/itm/226500000001\n226500000002"})
    assert r.status_code == 302
    copie.attendre()
    page = client.get("/ebay/copier").get_data(as_text=True)
    assert "Ecran Complet Redmi Note 10 5G n226500000001" in page and "n226500000002" in page
    lot = copie.lire_lot(app.config["DOSSIER_DONNEES"])
    a = lot["annonces"][0]
    assert a["quantite"] == 3 and a["prix"] == "29.90" and len(a["photos"]) == 2
    assert a["photos"][0].endswith("/s-l1600.jpg") and "<script" not in a["description"]
    assert a["aspects"]["Modèle"] == ["Redmi Note 10"] and a["choisie"]

    # Vérifier : rien n'est publié
    formulaire = {"action": "verifier", "choisies": ["226500000001"], "prix_226500000001": "25",
                  "quantite_226500000001": "2", "politique_livraison": "L1", "politique_retour": "R1",
                  "politique_paiement": "P1"}
    client.post("/ebay/copier", data=formulaire)
    copie.attendre()
    assert [e[0] for e in envoyes] == ["verifier"]
    assert "Acceptée par eBay" in client.get("/ebay/copier").get_data(as_text=True)
    assert not ebay.appels or all("create_image_from_file" not in x["chemin"] for x in ebay.appels)

    # Publier : photos recopiées sur le compte, annonce créée, notée dans « Tout le compte eBay »
    formulaire["action"] = "publier"
    client.post("/ebay/copier", data=formulaire)
    copie.attendre()
    publie = [t for e, t in envoyes if e == "publier"]
    assert len(publie) == 1
    xml = publie[0]
    assert "MOI1/s-l1600.jpg" in xml and "MOI2" in xml and "abc/s-l" not in xml
    assert "<StartPrice currencyID=\"EUR\">25.00</StartPrice>" in xml and "<Quantity>2</Quantity>" in xml
    assert "<ConditionID>3000</ConditionID>" in xml and "Petite rayure" in xml
    assert "<ShippingProfileID>L1</ShippingProfileID>" in xml and "<CategoryID>43304</CategoryID>" in xml
    assert "<Name>Modèle</Name><Value>Redmi Note 10</Value>" in xml
    ligne = conn.execute("SELECT * FROM ebay_annonces WHERE item_id LIKE '99000%'").fetchone()
    assert ligne and ligne["source"] == "logiciel" and ligne["quantite"] == 2
    page = client.get("/ebay/copier").get_data(as_text=True)
    assert "1 annonce en ligne" in page
    # Republier ne recrée pas l'annonce déjà copiée
    client.post("/ebay/copier", data=formulaire)
    copie.attendre()
    assert len([e for e in envoyes if e[0] == "publier"]) == 1


def test_doublon_decoche_et_compte_non_connecte(client, app, conn, ebay):
    configurer(conn, connecte=False)
    r = client.post("/ebay/copier", data={"action": "lire", "liens": "226500000001"}, follow_redirects=True)
    assert "compte eBay qui doit recevoir les annonces" in r.get_data(as_text=True)
    configurer(conn, connecte=True)
    synchro.enregistrer_annonce(conn, {"item_id": "111", "titre": "Ecran Complet Redmi Note 10 5G n226500000001",
                                       "prix": "10.00", "quantite": 1})
    conn.commit()
    trading_simule(ebay, [])
    client.post("/ebay/copier", data={"action": "lire", "liens": "226500000001"})
    copie.attendre()
    a = copie.lire_lot(app.config["DOSSIER_DONNEES"])["annonces"][0]
    assert a["doublon"] and not a["choisie"]
    client.post("/ebay/copier", data={"action": "oublier"})
    assert copie.lire_lot(app.config["DOSSIER_DONNEES"]) is None


def test_classement_des_titres():
    cas = {
        "Ecran Complet Incell Galaxy A15 4G/5G (A155F/A156B)  (Avec châssis)": ("Samsung", "Téléphone", "Écran", "Compatible"),
        "Ecran Complet Moto G54 5G (avec châssis) (ReLife)": ("Motorola", "Téléphone", "Écran", "Reconditionné"),
        "Ecran Complet TFT Oppo A94 5G (Avec châssis)": ("Oppo", "Téléphone", "Écran", "Compatible"),
        "Ecran Complet Gris Xiaomi Pad 6 (Avec Châssis) (ReLife)": ("Xiaomi", "Tablette", "Écran", "Reconditionné"),
        "Caméra Arrière iPhone 13 Pro/13 Pro Max Reconditionnée": ("Apple", "Téléphone", "Caméra", "Reconditionné"),
        "Antenne NFC Original Samsung Galaxy S9+ (G965F)": ("Samsung", "Téléphone", "Antenne", "Original"),
        "Nappe Trackpad Macbook Air 13 Début 2020 M1 (A2179/A2337)": ("Apple", "MacBook", "Nappe", "Non précisé"),
        "Carte T-Con LG 6870C-0505A – LM340UW1-SSA1 – Écran 34": ("LG", "TV / moniteur", "Carte électronique", "Non précisé"),
        "Boîtier Écran LCD Nintendo Switch V1 avec Écran et Batterie": ("Nintendo", "Console", "Écran", "Non précisé"),
        "CONNECTEUR DE CHARGE MAGSAFE 3 POUR MACBOOK AIR 13": ("Apple", "MacBook", "Connecteur de charge", "Non précisé"),
        "Haut parleur-023.40030.0001-Acer Aspire V Nitro VN7-791G": ("Acer", "PC portable", "Haut-parleur / micro", "Non précisé"),
        "Ecran Complet Noir Honor X8a (Avec Châssis)": ("Honor", "Téléphone", "Écran", "Non précisé"),
        "Ecran Complet Noir Wiko Y81 (ReLife)": ("Wiko", "Téléphone", "Écran", "Reconditionné"),
        "Carte mère + Topcase complet MacBook Pro 13": ("Apple", "MacBook", "Carte mère", "Non précisé"),
        "Ventilateur Apple MacBook Pro 13″ Retina Touch Bar A2289 Original": ("Apple", "MacBook", "Ventilateur / dissipateur", "Original"),
    }
    for titre, attendu in cas.items():
        cl = classement.classer(titre)
        assert (cl["marque"], cl["appareil"], cl["type"], cl["qualite"]) == attendu, titre
    assert classement.classer("ORIGINAL Apple MacBook Air A1932 Écran LCD Complet Gold Grade B")["grade"] == "B"


def test_filtres_de_la_page(client, conn):
    for i, (titre, prix, vendus) in enumerate([
        ("Ecran Complet Incell Galaxy A15 4G/5G", "19.90", 0),
        ("Ecran Complet Incell Galaxy A34 5G", "24.90", 3),
        ("Ecran Complet Redmi Note 10 5G", "21.00", 0),
        ("Batterie Apple A1496 MacBook Air 13", "35.00", 1),
    ]):
        synchro.enregistrer_annonce(conn, {"item_id": f"50{i}", "titre": titre, "prix": prix, "quantite": 2,
                                           "quantite_vendue": vendus})
    conn.commit()
    page = client.get("/ebay?onglet=sur_ebay&marque=Samsung").get_data(as_text=True)
    assert "Galaxy A15" in page and "Galaxy A34" in page and "Redmi" not in page.split("<tbody>")[1].split("</tbody>")[0]
    assert ">Samsung <span class=\"compteur\">2</span>" in page
    page = client.get("/ebay?onglet=sur_ebay&type=Batterie").get_data(as_text=True)
    corps = page.split("<tbody>")[1].split("</tbody>")[0]
    assert "A1496" in corps and "Galaxy" not in corps
    page = client.get("/ebay?onglet=sur_ebay&ventes=jamais&tri=prix_bas&q=ecran").get_data(as_text=True)
    corps = page.split("<tbody>")[1].split("</tbody>")[0]
    assert corps.index("Galaxy A15") < corps.index("Redmi") and "A34" not in corps
    page = client.get("/ebay?onglet=sur_ebay&prix_min=22&prix_max=30").get_data(as_text=True)
    corps = page.split("<tbody>")[1].split("</tbody>")[0]
    assert "A34" in corps and "A15" not in corps and "A1496" not in corps
    assert client.get("/ebay?onglet=sur_ebay&q=redmi+10+ecran").get_data(as_text=True).count("Redmi Note 10") >= 1


def test_copie_vers_un_autre_compte(client, app, conn, ebay):
    import time
    from stock.ebay import compte
    configurer(conn, connecte=True)
    compte.enregistrer(conn, {"ebay_utilisateur": "snowolf_store", "ebay_dest_jeton_acces": "DEST",
                              "ebay_dest_jeton_expire": str(int(time.time() + 3600)), "ebay_dest_jeton_refresh": "RD",
                              "ebay_dest_utilisateur": "collegue_pieces",
                              "ebay_dest_politiques_cache": '{"livraison": [{"id": "DL", "nom": "Colissimo"}]}'})
    conn.commit()
    page = client.get("/ebay/copier").get_data(as_text=True)
    assert "collegue_pieces" in page and 'value="autre"' in page
    envoyes = []
    trading_simule(ebay, envoyes)
    client.post("/ebay/copier", data={"action": "lire", "liens": "226500000007", "destination": "autre"})
    copie.attendre()
    lot = copie.lire_lot(app.config["DOSSIER_DONNEES"])
    assert lot["destination"] == "autre" and lot["compte_nom"] == "collegue_pieces"
    a = lot["annonces"][0]
    assert a["choisie"] and not a["doublon"]
    page = client.get("/ebay/copier").get_data(as_text=True)
    assert "Colissimo" in page
    # Sans conditions de vente ni lieu d'expédition de l'autre compte : rien ne part
    base = {"choisies": ["226500000007"], "politique_livraison": "DL"}
    client.post("/ebay/copier", data={**base, "action": "publier"})
    copie.attendre()
    assert not [e for e in envoyes if e[0] == "publier"]
    assert "conditions de vente" in copie.lire_lot(app.config["DOSSIER_DONNEES"])["messages"][-1]
    client.post("/ebay/copier", data={"action": "adresse_destination", "code_postal": "69001", "ville": "Lyon"})
    client.post("/ebay/copier", data={**base, "politique_retour": "DR", "politique_paiement": "DP", "action": "publier"})
    copie.attendre()
    publie = [t for e, t in envoyes if e == "publier"]
    assert len(publie) == 1 and "<ShippingProfileID>DL</ShippingProfileID>" in publie[0]
    assert "<PostalCode>69001</PostalCode>" in publie[0] and "VATDetails" not in publie[0]
    ajout = [x for x in ebay.appels if x["chemin"] == "/ws/api.dll" and b"AddFixedPriceItemRequest" in (x["corps"] or b"")]
    assert any("DEST" in str(v) for v in ajout[-1]["entetes"].values())
    medias = [x for x in ebay.appels if "create_image_from_file" in x["chemin"]]
    assert medias and all("DEST" in x["entetes"]["Authorization"] for x in medias)
    # Les copies sur l'autre compte n'entrent pas dans les annonces du compte principal
    assert not conn.execute("SELECT 1 FROM ebay_annonces WHERE item_id LIKE '99000%'").fetchone()


def test_connexion_de_l_autre_compte(client, conn, ebay):
    from stock.ebay import compte
    configurer(conn, connecte=True)
    compte.enregistrer(conn, {"ebay_utilisateur": "snowolf_store"})
    conn.commit()
    r = client.post("/ebay/copier", data={"action": "lien_destination"})
    assert "auth.ebay.com" in r.headers["Location"]
    page = client.get(r.headers["Location"]).get_data(as_text=True)
    assert "https://auth.ebay.com/oauth2/authorize" in page
    etat = page.split("state=")[1].split('"')[0].split("&")[0]
    ebay.repondre("POST", "/identity/v1/oauth2/token", corps={"access_token": "D1", "expires_in": 7200,
                                                              "refresh_token": "RD1", "refresh_token_expires_in": 9999})
    ebay.repondre("GET", "/commerce/identity/v1/user/", corps={"username": "snowolf_store"})
    r = client.post("/ebay/copier", data={"action": "connecter_destination",
                                          "adresse": f"https://x.fr/ok?state={etat}&code=v%5E1.1abc"},
                    follow_redirects=True)
    assert "compte principal" in r.get_data(as_text=True)
    assert not compte.destination_connectee(compte.reglages(conn))


def test_fichier_pour_un_autre_compte(client, app, conn, ebay):
    """Rien n'est connecté à l'autre compte : on obtient un zip au format du modèle eBay France."""
    import io
    import zipfile
    from stock.ebay import compte
    configurer(conn, connecte=True)
    compte.enregistrer(conn, {"ebay_utilisateur": "snowolf_store"})
    conn.commit()
    envoyes = []
    trading_simule(ebay, envoyes)
    page = client.get("/ebay/copier").get_data(as_text=True)
    assert 'value="fichier"' in page
    client.post("/ebay/copier", data={"action": "lire", "liens": "226500000007\n226500000008", "destination": "fichier"})
    copie.attendre()
    lot = copie.lire_lot(app.config["DOSSIER_DONNEES"])
    assert lot["destination"] == "fichier"
    assert all(a["choisie"] for a in lot["annonces"])      # ses propres annonces restent cochées
    page = client.get("/ebay/copier").get_data(as_text=True)
    assert "Créer le fichier" in page and "Publier les annonces" not in page
    client.post("/ebay/copier", data={
        "action": "exporter", "choisies": ["226500000007", "226500000008"], "prix_226500000008": "19,90",
        "nom_livraison": "Colissimo 48h", "nom_retour": "Retours 30 jours", "nom_paiement": "Paiement eBay",
        "code_postal": "69001", "ville": "Lyon", "photos": "1"})
    copie.attendre()
    lot = copie.lire_lot(app.config["DOSSIER_DONNEES"])
    assert lot["etat"] == "pret" and lot["export"]["nombre"] == 2
    page = client.get("/ebay/copier").get_data(as_text=True)
    assert "Fichier prêt" in page
    r = client.get(f"/ebay/copier/fichier/{lot['export']['fichier']}")
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.data))
    noms = z.namelist()
    assert "LISEZ-MOI.txt" in noms and any(n.startswith("photos/226500000007/") for n in noms)
    fichiers_csv = [n for n in noms if n.endswith(".csv")]
    assert len(fichiers_csv) == 1
    texte = z.read(fichiers_csv[0]).decode("utf-8")
    assert texte.startswith("\ufeffInfo;Version=1.0.0;Template=fx_category_template_EBAY_FR\r\n")
    lignes = texte.lstrip("\ufeff").split("\r\n")
    entete = lignes[1].split(";")
    assert entete[0] == "*Action(SiteID=France|Country=FR|Currency=EUR|Version=1193|CC=UTF-8)"
    ligne = dict(zip(entete, lignes[3].split(";")))
    assert ligne[entete[0]] == "Add" and ligne["*Format"] == "FixedPrice" and ligne["*Duration"] == "GTC"
    assert ligne["*StartPrice"] == "19.90" and ligne["ShippingProfileName"] == "Colissimo 48h"
    assert ligne["*Location"] == "Lyon" and ligne["PostalCode"] == "69001"
    assert ligne["CustomLabel"] == "O5-226500000008"          # même SKU que sur le compte d'origine
    assert ligne["PicURL"].startswith("https://") and "C:Marque" in entete
    assert not [e for e in envoyes if e[0] in ("publier", "verifier")]   # rien n'est publié
    assert client.get("/ebay/copier/fichier/..%2Fstock.db").status_code == 404


def test_lien_par_page(conn, ebay):
    """_ipg=120 : seulement 120 annonces ; _pgn=2 : les 120 suivantes ; LH_ItemCondition=1000 : neuves."""
    configurer(conn, connecte=True)
    vus = []

    def recherche(_corps, params):
        vus.append(params)
        debut, n = int(params["offset"]), int(params["limit"])
        if debut % n:
            return 400, {"errors": [{"errorId": 12023, "message": "offset must be a multiple of limit"}]}
        return 200, {"total": 400, "itemSummaries": [{"legacyItemId": str(226500000000 + i)}
                                                     for i in range(debut, min(400, debut + n))]}
    ebay.repondre("GET", "/buy/browse/v1/item_summary/search", corps=recherche)
    ebay.repondre("POST", "/identity/v1/oauth2/token", corps={"access_token": "APP", "expires_in": 7200})
    lien = ("https://www.ebay.fr/sch/43304/i.html?_dkr=1&_ssn=snowwolfsas&store_name=snowolfstore&_oac=1"
            "&LH_ItemCondition=1000&_ipg=120")
    numeros, messages = copie.numeros_depuis_liens(conn, [lien])
    assert len(numeros) == 120 and numeros[0] == "226500000000"
    assert vus[0]["filter"] == "sellers:{snowwolfsas},conditionIds:{1000}" and vus[0]["category_ids"] == "43304"
    assert "&_pgn=2" in messages[0]
    numeros2, _ = copie.numeros_depuis_liens(conn, [lien + "&_pgn=2"])
    assert len(numeros2) == 120 and numeros2[0] == "226500000120" and not set(numeros) & set(numeros2)
    numeros4, _ = copie.numeros_depuis_liens(conn, [lien + "&_pgn=4"])
    assert len(numeros4) == 40


def test_deja_copiees_decochees_et_retirees(client, app, conn, ebay):
    from stock.ebay import compte
    configurer(conn, connecte=True)
    compte.enregistrer(conn, {"ebay_utilisateur": "snowolf_store"})
    conn.commit()
    trading_simule(ebay, [])
    d = app.config["DOSSIER_DONNEES"]
    client.post("/ebay/copier", data={"action": "lire", "liens": "226500000007", "destination": "fichier"})
    copie.attendre()
    client.post("/ebay/copier", data={"action": "exporter", "choisies": ["226500000007"], "ville": "Lyon"})
    copie.attendre()
    assert "226500000007" in copie.historique(d)
    client.post("/ebay/copier", data={"action": "oublier"})
    assert "déjà copiée" in client.get("/ebay/copier").get_data(as_text=True)
    client.post("/ebay/copier", data={"action": "lire", "liens": "226500000007\n226500000008", "destination": "fichier"})
    copie.attendre()
    lot = copie.lire_lot(d)
    a7, a8 = lot["annonces"]
    assert a7["deja_fait"] and not a7["choisie"] and a8["choisie"]
    page = client.get("/ebay/copier").get_data(as_text=True)
    assert "déjà mise dans un fichier" in page and "Retirer les 1 déjà copiée" in page
    client.post("/ebay/copier", data={"action": "retirer_faites"})
    assert [a["item_id"] for a in copie.lire_lot(d)["annonces"]] == ["226500000008"]
    client.post("/ebay/copier", data={"action": "oublier"})
    client.post("/ebay/copier", data={"action": "oublier_historique"})
    assert copie.historique(d) == {}


def test_arreter_la_lecture(client, app, conn, ebay):
    import time
    configurer(conn, connecte=True)
    envoyes = []
    trading_simule(ebay, envoyes)
    lent = ebay.reponses if hasattr(ebay, "reponses") else None  # noqa: F841
    original = copie.lire_annonce

    def lente(*a, **k):
        time.sleep(0.05)
        return original(*a, **k)
    copie.lire_annonce = lente
    try:
        liens = "\n".join(str(226500000100 + i) for i in range(60))
        client.post("/ebay/copier", data={"action": "lire", "liens": liens, "destination": "fichier"})
        time.sleep(0.3)
        assert "Arrêter" in client.get("/ebay/copier").get_data(as_text=True)
        client.post("/ebay/copier", data={"action": "arreter"})
    finally:
        copie.lire_annonce = original
    lot = copie.lire_lot(app.config["DOSSIER_DONNEES"])
    assert lot["etat"] == "pret" and 0 < len(lot["annonces"]) < 60
    assert "Lecture arrêtée" in lot["messages"][-1]
    assert "Nouveau lot" in client.get("/ebay/copier").get_data(as_text=True)


def test_lien_de_240(conn, ebay):
    configurer(conn, connecte=True)

    def recherche(_corps, params):
        debut, n = int(params["offset"]), int(params["limit"])
        if debut % n:
            return 400, {"errors": [{"errorId": 12023, "message": "offset must be a multiple of limit"}]}
        return 200, {"total": 400, "itemSummaries": [{"legacyItemId": str(226500000000 + i)}
                                                     for i in range(debut, min(400, debut + n))]}
    ebay.repondre("GET", "/buy/browse/v1/item_summary/search", corps=recherche)
    ebay.repondre("POST", "/identity/v1/oauth2/token", corps={"access_token": "APP", "expires_in": 7200})
    lien = "https://www.ebay.fr/sch/43304/i.html?_ssn=snowwolfsas&LH_ItemCondition=1000&_ipg=240"
    n1, _ = copie.numeros_depuis_liens(conn, [lien])
    assert len(n1) == 240 and len(set(n1)) == 240
    n1b, _ = copie.numeros_depuis_liens(conn, [lien + "&_pgn=2"])
    assert len(n1b) == 160 and n1b[0] == "226500000240"
    n2, _ = copie.numeros_depuis_liens(conn, [lien.replace("_ipg=240", "_ipg=120") + "&_pgn=3"])
    assert len(n2) == 120 and n2[0] == "226500000240" and not set(n1) & set(n2)
    n3, _ = copie.numeros_depuis_liens(conn, [lien.replace("_ipg=240", "_ipg=120") + "&_pgn=4"])
    assert len(n3) == 40 and len(set(n1 + n2 + n3)) == 400


def test_jeton_expire_renouvele(client, app, conn, ebay):
    """eBay répond « jeton IAF expiré » (21917053) : le logiciel renouvelle le jeton et continue."""
    configurer(conn, connecte=True)
    envoyes = []
    trading_simule(ebay, envoyes)
    refus = {"n": 0}
    normal = ebay.reponses[("POST", "/ws/api.dll")] if hasattr(ebay, "reponses") and ("POST", "/ws/api.dll") in getattr(ebay, "reponses", {}) else None  # noqa: F841

    def repondre(corps, params):
        texte = corps.decode()
        if "GetItemRequest" in texte and refus["n"] == 0:
            refus["n"] += 1
            return 200, ("<?xml version='1.0'?><GetItemResponse xmlns='urn:ebay:apis:eBLBaseComponents'><Ack>Failure</Ack>"
                         "<Errors><ShortMessage>Le jeton IAF indiqué est expiré.</ShortMessage>"
                         "<LongMessage>Le jeton IAF indiqué est expiré.</LongMessage><ErrorCode>21917053</ErrorCode>"
                         "<SeverityCode>Error</SeverityCode></Errors></GetItemResponse>").encode()
        n = texte.split("<ItemID>")[1].split("<")[0]
        return 200, ITEM.format(n=n, titre=f"Ecran Redmi n{n}").encode()
    ebay.repondre("POST", "/ws/api.dll", corps=repondre)
    ebay.repondre("POST", "/identity/v1/oauth2/token", corps={"access_token": "NEUF", "expires_in": 7200})
    client.post("/ebay/copier", data={"action": "lire", "liens": "226500000007\n226500000008", "destination": "fichier"})
    copie.attendre()
    lot = copie.lire_lot(app.config["DOSSIER_DONNEES"])
    assert refus["n"] == 1 and len(lot["annonces"]) == 2 and not any(a.get("erreur") for a in lot["annonces"])
