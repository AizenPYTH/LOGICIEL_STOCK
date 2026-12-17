"""Module eBay : connexion OAuth, préparation et publication d'annonces.

eBay n'est jamais appelé : le transport HTTP est remplacé par un faux serveur
qui enregistre chaque requête et répond comme l'API eBay.
"""

import base64
import json
import re
import time
import urllib.parse

import pytest

import outils  # noqa: E402
from stock import services
from stock.ebay import annonces, api, client, compte
from stock.ebay.client import ErreurEbay
from stock.services import ErreurMetier

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200 + b"\xff\xd9"


class FauxEbay:
    """Faux serveur eBay : règles (méthode, chemin regex) -> (statut, corps)."""

    def __init__(self):
        self.regles = []
        self.appels = []

    def repondre(self, methode, chemin, statut=200, corps=None):
        self.regles.insert(0, (methode, re.compile(chemin), statut, corps))

    def __call__(self, methode, url, entetes, corps, delai):
        u = urllib.parse.urlsplit(url)
        self.appels.append({"methode": methode, "hote": u.netloc, "chemin": u.path,
                            "params": dict(urllib.parse.parse_qsl(u.query)), "entetes": entetes, "corps": corps})
        for m, chemin, statut, reponse in self.regles:
            if m == methode and chemin.fullmatch(u.path):
                if callable(reponse):
                    statut, reponse = reponse(corps, dict(urllib.parse.parse_qsl(u.query)))
                if reponse is None:
                    return statut, b""
                if isinstance(reponse, bytes):
                    return statut, reponse
                return statut, json.dumps(reponse).encode()
        return 404, json.dumps({"errors": [{"errorId": 0, "message": f"non simulé : {methode} {u.path}"}]}).encode()

    def appel(self, methode, chemin):
        trouves = [a for a in self.appels if a["methode"] == methode and re.fullmatch(chemin, a["chemin"])]
        assert trouves, f"aucun appel {methode} {chemin}"
        return trouves[-1]

    def json(self, methode, chemin):
        return json.loads(self.appel(methode, chemin)["corps"])


@pytest.fixture
def ebay(monkeypatch):
    faux = FauxEbay()
    monkeypatch.setattr(client, "transport", faux)
    client._cache_application.clear()
    compte._ETATS_OAUTH.clear()
    api._arbres.clear()
    faux.repondre("POST", "/identity/v1/oauth2/token", corps={"access_token": "APP", "expires_in": 7200})
    faux.repondre("GET", "/commerce/taxonomy/v1/get_default_category_tree_id", corps={"categoryTreeId": "71"})
    return faux


def configurer(conn, connecte=False):
    valeurs = {"ebay_client_id": "MonApp-PRD", "ebay_client_secret": "SECRET-123", "ebay_runame": "Mon-RuName"}
    if connecte:
        valeurs.update({
            "ebay_jeton_acces": "UTIL", "ebay_jeton_expire": str(int(time.time() + 3600)),
            "ebay_jeton_refresh": "REFRESH", "ebay_refresh_expire": "0",
            "ebay_politique_livraison": "L1", "ebay_politique_paiement": "P1", "ebay_politique_retour": "R1",
            "ebay_emplacement": "atelier",
        })
    compte.enregistrer(conn, valeurs)
    conn.commit()


def piece_ecran(conn, resultat="ok", modele="MacBook Pro 13 2017 A1708", numero="C02XK1ABJG5H"):
    lot = services.lot_par_code(conn, services.creer_lot(conn, "Ali", "Fournisseur A", "2026-12-01", 10))
    crees, _ = services.ajouter_macs(conn, "Ali", lot, [numero], modele)
    mac = services.mac_par_code(conn, crees[0])
    ecran = conn.execute("SELECT id FROM categories WHERE code = 'ECR'").fetchone()["id"]
    outils.diagnostiquer(conn, "Ali", mac, {ecran: (resultat, None)})
    mac = services.mac_par_code(conn, crees[0])
    code = outils.demonter(conn, "Ali", mac, [{"categorie_id": ecran, "description": "Retina 13 pouces"}])[0]
    conn.commit()
    return services.piece_par_code(conn, code)


# --------------------------------------------------------------------------
# Connexion du compte
# --------------------------------------------------------------------------

def test_url_de_consentement(conn, ebay):
    configurer(conn)
    url = compte.url_consentement(conn)
    assert url.startswith("https://auth.ebay.com/oauth2/authorize?")
    params = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert params["client_id"] == "MonApp-PRD"
    assert params["redirect_uri"] == "Mon-RuName"
    assert params["response_type"] == "code"
    assert "https://api.ebay.com/oauth/api_scope/sell.inventory" in params["scope"].split(" ")
    assert "+" not in url.split("scope=")[1].split("&")[0]  # espaces en %20 comme EBAY MANAGER
    assert params["state"] in compte._ETATS_OAUTH


def test_url_de_consentement_sans_identifiants(conn, ebay):
    with pytest.raises(ErreurEbay):
        compte.url_consentement(conn)


@pytest.mark.parametrize("colle, attendu", [
    ("https://signin.ebay.com/ws/eBayISAPI.dll?ThirdPartyAuthSucessFailure&isAuthSuccessful=true"
     "&state=abc&code=v%5E1.1%23i%5E1%23r%5E1&expires_in=299", ("v^1.1#i^1#r^1", "abc")),
    ("v%5E1.1%23i%5E1", ("v^1.1#i^1", None)),
    ("v^1.1#i^1", ("v^1.1#i^1", None)),
    ("n'importe quoi", ("", None)),
])
def test_extraire_le_code(colle, attendu):
    assert compte.extraire_code(colle) == attendu


def test_connexion_puis_rafraichissement_du_jeton(conn, ebay):
    configurer(conn)
    etat_oauth = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(compte.url_consentement(conn)).query))["state"]
    ebay.repondre("POST", "/identity/v1/oauth2/token", corps={
        "access_token": "ACCES-1", "expires_in": 7200, "refresh_token": "REFRESH-1",
        "refresh_token_expires_in": 47304000})
    ebay.repondre("GET", "/commerce/identity/v1/user/", corps={"username": "atelier-mac"})

    adresse = f"https://auth2.ebay.com/oauth2/ThirdPartyAuthSucessFailure?state={etat_oauth}&code=v%5E1.1%23i%5E1&expires_in=299"
    assert compte.connecter_avec_code(conn, adresse) == "atelier-mac"
    conn.commit()

    echange = ebay.appel("POST", "/identity/v1/oauth2/token")
    formulaire = dict(urllib.parse.parse_qsl(echange["corps"].decode()))
    assert formulaire == {"grant_type": "authorization_code", "code": "v^1.1#i^1", "redirect_uri": "Mon-RuName"}
    assert echange["entetes"]["Authorization"] == "Basic " + base64.b64encode(b"MonApp-PRD:SECRET-123").decode()

    r = compte.reglages(conn)
    assert r["ebay_jeton_refresh"] == "REFRESH-1" and r["ebay_utilisateur"] == "atelier-mac"
    assert compte.etat(conn)["connecte"]
    brut = conn.execute("SELECT valeur FROM parametres WHERE cle = 'ebay_jeton_refresh'").fetchone()["valeur"]
    assert "REFRESH-1" not in brut  # jamais en clair dans la base

    # Le même code ne peut pas être rejoué (state à usage unique).
    with pytest.raises(ErreurEbay):
        compte.connecter_avec_code(conn, adresse)

    # Jeton expiré : rafraîchi sans redemander l'accord, le refresh token est conservé.
    compte.enregistrer(conn, {"ebay_jeton_expire": "0"})
    ebay.repondre("POST", "/identity/v1/oauth2/token", corps={"access_token": "ACCES-2", "expires_in": 7200})
    assert compte.jeton_utilisateur(conn) == "ACCES-2"
    formulaire = dict(urllib.parse.parse_qsl(ebay.appel("POST", "/identity/v1/oauth2/token")["corps"].decode()))
    assert formulaire == {"grant_type": "refresh_token", "refresh_token": "REFRESH-1"}
    assert compte.reglages(conn)["ebay_jeton_refresh"] == "REFRESH-1"


def test_autorisation_d_un_autre_logiciel_refusee(conn, ebay):
    configurer(conn)
    compte.url_consentement(conn)
    with pytest.raises(ErreurEbay, match="expiré|ne vient pas"):
        compte.connecter_avec_code(conn, "https://x/?state=inconnu&code=v%5E1.1")


def test_actualiser_choisit_la_seule_politique(conn, ebay):
    configurer(conn, connecte=True)
    compte.enregistrer(conn, {"ebay_politique_livraison": "", "ebay_emplacement": ""})
    ebay.repondre("GET", "/sell/account/v1/fulfillment_policy",
                  corps={"fulfillmentPolicies": [{"fulfillmentPolicyId": "F9", "name": "Colissimo"}]})
    ebay.repondre("GET", "/sell/account/v1/payment_policy", corps={"paymentPolicies": [
        {"paymentPolicyId": "P1", "name": "A"}, {"paymentPolicyId": "P2", "name": "B"}]})
    ebay.repondre("GET", "/sell/account/v1/return_policy", corps={"returnPolicies": []})
    ebay.repondre("GET", "/sell/inventory/v1/location", corps={"locations": [
        {"merchantLocationKey": "atelier", "name": "Atelier",
         "location": {"address": {"postalCode": "59000", "city": "Lille"}}}]})
    resultat = compte.actualiser(conn)
    r = compte.reglages(conn)
    assert r["ebay_politique_livraison"] == "F9"
    assert r["ebay_politique_paiement"] == "P1"   # gardée : elle existe toujours
    assert r["ebay_politique_retour"] == ""        # aucune : à créer sur eBay
    assert r["ebay_emplacement"] == "atelier"
    assert resultat["emplacements"][0]["ville"] == "59000 Lille"
    assert ebay.appel("GET", "/sell/account/v1/payment_policy")["params"]["marketplace_id"] == "EBAY_FR"


# --------------------------------------------------------------------------
# Brouillon pré-rempli
# --------------------------------------------------------------------------

def test_brouillon_pre_rempli(conn):
    p = piece_ecran(conn)
    a = annonces.brouillon(conn, p)
    assert len(a["titre"]) <= 80
    assert a["titre"].startswith("Écran") and "Apple MacBook Pro" in a["titre"] and a["titre"].endswith("Testé OK")
    assert a["categorie_id"] == "31569"            # Écrans/panneaux LCD portable sur eBay.fr
    assert a["etat"] == "USED_EXCELLENT"           # testé OK -> Occasion
    assert "C02XK1ABJG5H" not in a["description"]  # le n° de série du Mac n'est pas publié
    assert p["code"] in a["description"]


def test_piece_defectueuse_vendue_pour_pieces(conn):
    p = piece_ecran(conn, resultat="defectueux")
    a = annonces.brouillon(conn, p)
    assert a["etat"] == "FOR_PARTS_OR_NOT_WORKING"
    assert a["titre"].endswith("pour pièces")


def test_titre_toujours_80_caracteres_au_plus(conn):
    p = piece_ecran(conn, modele="MacBook Pro 16 pouces 2019 A2141 Intel Core i9 2,4 GHz 64 Go 8 To Radeon Pro 5600M")
    assert len(annonces.titre_auto(p)) <= 80


def test_caracteristiques_pre_remplies(conn):
    p = piece_ecran(conn)
    definitions = [{"nom": n, "obligatoire": o, "recommande": True, "liste_fermee": False, "multiple": False,
                    "valeurs": []} for n, o in [("Marque", True), ("Marque compatible", True),
                                                ("Gamme de produits compatible", False), ("Taille d'écran", False),
                                                ("Type", True)]]
    remplis = {a["nom"]: a["valeur"] for a in annonces.remplir_aspects(definitions, p, {}, {})}
    assert remplis["Marque"] == "Apple"
    assert remplis["Marque compatible"] == "Pour Apple"
    assert remplis["Gamme de produits compatible"] == "Pour Apple MacBook Pro"
    assert remplis["Taille d'écran"].startswith("13")
    assert remplis["Type"]


def test_lecture_du_formulaire_et_du_prix():
    assert annonces.lire_aspects_formulaire(["Marque", "Couleur", ""], ["Apple", "Gris ; Argent", "x"]) == {
        "Marque": ["Apple"], "Couleur": ["Gris", "Argent"]}
    assert annonces._prix("45,9 €") == "45.90"
    assert annonces._prix("") == ""
    for mauvais in ("abc", "0", "-3"):
        with pytest.raises(ErreurMetier):
            annonces._prix(mauvais)


def test_memoire_par_categorie(conn):
    p = piece_ecran(conn)
    annonces.enregistrer(conn, "Ali", p, {
        "titre": "Écran", "prix": "45", "etat": "USED_EXCELLENT", "categorie_id": "31569",
        "categorie_nom": "Ecrans", "aspects": {"Marque": ["Apple"], "Modèle compatible": ["Apple MacBook Pro 13"]}})
    conn.commit()
    memo = annonces.memoire(conn, p["categorie_id"])
    assert memo["categorie_ebay_id"] == "31569"
    assert memo["aspects"] == {"Marque": ["Apple"]}  # le modèle dépend du Mac : pas mémorisé

    # L'écran suivant du même modèle reprend la catégorie et le prix.
    suivante = piece_ecran(conn, numero="C02YY2BBJG5H")
    assert annonces.prix_deja_utilise(conn, suivante) == "45.00"
    assert annonces.brouillon(conn, suivante)["prix"] == "45.00"
    assert annonces.prix_deja_utilise(conn, piece_ecran(conn, modele="MacBook Air 2015", numero="C1")) is None


# --------------------------------------------------------------------------
# Publication
# --------------------------------------------------------------------------

def preparer_publication(conn, ebay, tmp_path):
    configurer(conn, connecte=True)
    p = piece_ecran(conn)
    a = annonces.brouillon(conn, p)
    annonces.enregistrer(conn, "Ali", p, {**a, "prix": "45,9", "aspects": {
        "Marque": ["Apple"], "Type": ["Écran complet"], "Marque compatible": ["Pour Apple"]}})
    (tmp_path / "P-000001_1.jpg").write_bytes(JPEG)
    annonces.ajouter_photo(conn, "Ali", p, "P-000001_1.jpg")
    conn.commit()
    ebay.repondre("GET", r"/commerce/taxonomy/v1/category_tree/71/get_item_aspects_for_category", corps={"aspects": [
        {"localizedAspectName": "Marque", "aspectConstraint": {"aspectRequired": True}},
        {"localizedAspectName": "Type", "aspectConstraint": {"aspectRequired": True}},
    ]})
    ebay.repondre("POST", "/commerce/media/v1_beta/image/create_image_from_file", 201, {
        "imageUrl": "https://i.ebayimg.com/00/s/MTYwMA==/z/abc/$_57.JPG?set_id=8800005007",
        "expirationDate": "2027-01-16T10:00:00.000Z"})
    ebay.repondre("PUT", r"/sell/inventory/v1/inventory_item/P-000001", 204)
    ebay.repondre("GET", "/sell/inventory/v1/offer", 404, {"errors": [{"errorId": 25713, "message": "No offer"}]})
    ebay.repondre("POST", "/sell/inventory/v1/offer", 201, {"offerId": "OFFRE-1"})
    ebay.repondre("POST", r"/sell/inventory/v1/offer/OFFRE-1/publish", corps={"listingId": "387654321012"})
    return services.piece_par_code(conn, p["code"])


def test_publication_complete(conn, ebay, tmp_path):
    p = preparer_publication(conn, ebay, tmp_path)
    resultat = annonces.publier(conn, "Ali", p, tmp_path)
    conn.commit()
    assert resultat["annonce_id"] == "387654321012"
    assert resultat["url"] == "https://www.ebay.fr/itm/387654321012"

    # Photo : Media API (l'ancien UploadSiteHostedPictures est arrêté par eBay depuis le 30/09/2026).
    photo = ebay.appel("POST", "/commerce/media/v1_beta/image/create_image_from_file")
    assert photo["hote"] == "apim.ebay.com"
    assert photo["entetes"]["Authorization"] == "Bearer UTIL"
    assert photo["entetes"]["Content-Type"].startswith("multipart/form-data; boundary=")
    assert b'name="image"; filename="P-000001_1.jpg"' in photo["corps"] and JPEG in photo["corps"]
    assert b"XML Payload" not in photo["corps"]
    assert not [a for a in ebay.appels if a["chemin"] == "/ws/api.dll"]

    article = ebay.json("PUT", r"/sell/inventory/v1/inventory_item/P-000001")
    assert article["product"]["ean"] == ["Non applicable"]
    assert "mpn" not in article["product"]
    assert article["product"]["imageUrls"] == ["https://i.ebayimg.com/00/s/MTYwMA==/z/abc/$_57.JPG?set_id=8800005007"]
    assert article["product"]["aspects"]["Marque"] == ["Apple"]
    assert article["condition"] == "USED_EXCELLENT"
    assert article["availability"]["shipToLocationAvailability"]["quantity"] == 1

    offre = ebay.json("POST", "/sell/inventory/v1/offer")
    assert offre["pricingSummary"]["price"] == {"value": "45.90", "currency": "EUR"}
    assert offre["categoryId"] == "31569" and offre["marketplaceId"] == "EBAY_FR"
    assert offre["format"] == "FIXED_PRICE" and offre["listingDuration"] == "GTC"
    assert offre["listingPolicies"] == {"fulfillmentPolicyId": "L1", "paymentPolicyId": "P1", "returnPolicyId": "R1"}
    assert offre["merchantLocationKey"] == "atelier"
    assert offre["tax"] == {"vatPercentage": 20.0}
    assert ebay.appel("POST", "/sell/inventory/v1/offer")["entetes"]["X-EBAY-C-MARKETPLACE-ID"] == "EBAY_FR"

    ligne = annonces.annonce_de(conn, p["id"])
    assert ligne["statut"] == "publiee" and ligne["offre_id"] == "OFFRE-1"
    assert annonces.photos(conn, p["id"])[0]["url_ebay"].startswith("https://i.ebayimg.com/")
    assert services.historique(conn, p["code"])[0]["action"] == "Mise en vente eBay"
    miroir = conn.execute("SELECT * FROM ebay_annonces WHERE item_id = '387654321012'").fetchone()
    assert miroir["source"] == "logiciel" and miroir["piece_id"] == p["id"] and miroir["statut"] == "en_ligne"

    # Republier ne renvoie pas la photo et met à jour l'annonce existante.
    nb_photos = sum(1 for a in ebay.appels if a["chemin"].endswith("/create_image_from_file"))
    ebay.repondre("GET", "/sell/inventory/v1/offer", corps={"offers": [
        {"offerId": "OFFRE-1", "listing": {"listingId": "387654321012", "listingStatus": "ACTIVE"}}]})
    ebay.repondre("PUT", r"/sell/inventory/v1/offer/OFFRE-1", 204)
    deuxieme = annonces.publier(conn, "Ali", services.piece_par_code(conn, p["code"]), tmp_path)
    assert deuxieme["deja"] and deuxieme["annonce_id"] == "387654321012"
    assert sum(1 for a in ebay.appels if a["chemin"].endswith("/create_image_from_file")) == nb_photos


def test_publication_refusee_par_ebay(conn, ebay, tmp_path):
    p = preparer_publication(conn, ebay, tmp_path)
    ebay.repondre("POST", r"/sell/inventory/v1/offer/OFFRE-1/publish", 400, {"errors": [
        {"errorId": 25021, "message": "Prix invalide pour cette catégorie."}]})
    with pytest.raises(ErreurEbay, match="Prix invalide"):
        annonces.publier(conn, "Ali", p, tmp_path)
    ligne = annonces.annonce_de(conn, p["id"])
    assert ligne["statut"] == "erreur" and "Prix invalide" in ligne["erreur"]
    # La photo déjà envoyée est gardée : elle ne repartira pas au prochain essai.
    assert annonces.photos(conn, p["id"])[0]["url_ebay"]


def test_caracteristique_obligatoire_manquante(conn, ebay, tmp_path):
    p = preparer_publication(conn, ebay, tmp_path)
    ebay.repondre("GET", r"/commerce/taxonomy/v1/category_tree/71/get_item_aspects_for_category", corps={"aspects": [
        {"localizedAspectName": "Numéro de pièce fabricant", "aspectConstraint": {"aspectUsage": "REQUIRED"}}]})
    with pytest.raises(ErreurMetier, match="Numéro de pièce fabricant"):
        annonces.publier(conn, "Ali", p, tmp_path)
    assert not any(a["chemin"].startswith("/sell/inventory/v1/inventory_item") for a in ebay.appels)


def test_offre_deja_existante_reprise(conn, ebay, tmp_path):
    p = preparer_publication(conn, ebay, tmp_path)
    ebay.repondre("POST", "/sell/inventory/v1/offer", 400, {"errors": [{"errorId": 25002, "message": "exists"}]})
    # Premier GET : aucune offre ; après le conflit : l'offre existante (brouillon).
    reponses = iter([(404, {"errors": [{"errorId": 25713}]}), (200, {"offers": [{"offerId": "OFFRE-7"}]})])
    transport = client.transport

    def faux(methode, url, entetes, corps, delai):
        if methode == "GET" and urllib.parse.urlsplit(url).path == "/sell/inventory/v1/offer":
            statut, rep = next(reponses)
            transport.appels.append({"methode": methode, "chemin": "/sell/inventory/v1/offer", "corps": None,
                                     "entetes": entetes, "params": {}, "hote": ""})
            return statut, json.dumps(rep).encode()
        return transport(methode, url, entetes, corps, delai)

    client.transport = faux
    try:
        ebay.repondre("PUT", r"/sell/inventory/v1/offer/OFFRE-7", 204)
        ebay.repondre("POST", r"/sell/inventory/v1/offer/OFFRE-7/publish", corps={"listingId": "111"})
        assert annonces.publier(conn, "Ali", p, tmp_path)["annonce_id"] == "111"
    finally:
        client.transport = transport


def test_publication_impossible_sans_photo_ni_reglages(conn, ebay):
    configurer(conn)
    p = piece_ecran(conn)
    annonces.enregistrer(conn, "Ali", p, {**annonces.brouillon(conn, p), "prix": "30"})
    with pytest.raises(ErreurMetier) as exc:
        annonces.publier(conn, "Ali", p, None)
    message = str(exc.value)
    assert "au moins une photo" in message and "connexion du compte eBay" in message
    assert ebay.appels == []


def test_retirer_une_annonce(conn, ebay, tmp_path):
    p = preparer_publication(conn, ebay, tmp_path)
    annonces.publier(conn, "Ali", p, tmp_path)
    ebay.repondre("POST", r"/sell/inventory/v1/offer/OFFRE-1/withdraw", corps={"listingId": "387654321012"})
    annonces.retirer(conn, "Ali", p)
    assert annonces.annonce_de(conn, p["id"])["statut"] == "terminee"


def test_coffre_aller_retour():
    from stock.ebay import coffre
    chiffre = coffre.chiffrer("v^1.1#secret")
    assert chiffre.startswith(("dpapi:", "b64:")) and "secret" not in chiffre
    assert coffre.dechiffrer(chiffre) == "v^1.1#secret"
    assert coffre.dechiffrer("") == "" and coffre.chiffrer(None) == ""
    assert coffre.dechiffrer("dpapi:illisible") == ""   # copié depuis un autre compte Windows
