"""Photos 1.1 : jamais de partage automatique entre produits dont les caractéristiques ou l'état diffèrent."""

import pytest
from test_atelier_v2 import categorie, macs_recus

import outils
from stock import migrations, photos, produits, services
from stock.services import ErreurMetier


def produit_ecran(conn, grade="A", nombre=1, dommage=None):
    macs = macs_recus(conn, f"{nombre} A1466")
    ecr = categorie(conn, "ECR")["id"]
    codes = [outils.demonter(conn, "Ali", m, [{"categorie_id": ecr, "grade": grade, "dommage": dommage}])[0] for m in macs]
    conn.commit()
    return produits.produit_de_piece(conn, services.piece_par_code(conn, codes[0])), macs


def produit_batterie(conn, grade="A"):
    mac = macs_recus(conn, "A1466")[0]
    code = outils.demonter(conn, "Ali", mac, [{"categorie_id": categorie(conn, "BAT")["id"], "grade": grade}])[0]
    conn.commit()
    return produits.produit_de_piece(conn, services.piece_par_code(conn, code))


def test_comparer_les_signatures():
    sig = photos.signature("ECR|reference=A1466|couleur=Argent|grade=A|origine=inconnue")
    assert sig == {"type": "ECR", "reference": "A1466", "couleur": "Argent", "grade": "A", "origine": "inconnue"}
    assert photos.comparer(sig, dict(sig))["verdict"] == "identique"
    # Grade, couleur, origine différents : interdit (cela se voit sur la photo ou change l'état annoncé).
    for k, v in (("grade", "B"), ("couleur", "Gris sidéral"), ("origine", "apple"), ("reference", "A1369")):
        assert photos.comparer(sig, {**sig, k: v})["verdict"] == "interdit", k
    # Jeu « tous grades » : jamais automatique, seulement proposé.
    r = photos.comparer(sig, {**sig, "grade": photos.TOUS})
    assert r["verdict"] == "a_confirmer" and r["differences"] == [("grade", "A", "tous")]
    # Grade inconnu d'un côté : interdit.
    assert photos.comparer({**sig, "grade": "?"}, dict(sig))["verdict"] == "interdit"
    assert photos.comparer({**sig, "grade": "?"}, {**sig, "grade": "?"})["verdict"] == "interdit"
    # Seules les caractéristiques du type de pièce comptent ; une différence de configuration est à confirmer.
    cm = photos.signature("CM|reference=A1466|annee=2017|processeur=i5 1.8GHz|ram=8|ssd=?|grade=A|origine=inconnue")
    assert photos.comparer(cm, {**cm, "processeur": "i7 2.2GHz"})["verdict"] == "a_confirmer"
    assert photos.comparer(sig, {**sig, "processeur": "i7"})["verdict"] == "identique"
    # Une pièce à défaut particulier ne partage rien, dans aucun sens.
    assert photos.comparer(photos.signature("UNIQUE|P-000001"), sig)["verdict"] == "interdit"
    assert photos.comparer(sig, photos.signature("UNIQUE|P-000001"))["verdict"] == "interdit"


def test_phototheque_utilisee_seulement_si_strictement_identique(conn):
    bat_a = produit_batterie(conn, "A")
    bat_b = produit_batterie(conn, "B")
    cat = bat_a["categorie_id"]
    # Jeu saisi à la main « tous grades » (comme en 1.0) : plus jamais appliqué automatiquement.
    photos.ajouter(conn, "lib_tous.jpg", lib_categorie_id=cat, lib_reference="A1466")
    assert photos.pour_produit(conn, bat_a) == ([], "")
    props = photos.propositions(conn, bat_a)
    assert [(p["source"], p["verdict"]) for p in props] == [("photothèque", "a_confirmer")]
    # Jeu grade A : sert au produit grade A (la batterie n'a pas de couleur), jamais au grade B.
    photos.ajouter(conn, "lib_a.jpg", lib_categorie_id=cat, lib_reference="A1466", lib_grade="A")
    liste, provenance = photos.pour_produit(conn, bat_a)
    assert provenance == "photothèque" and [p["fichier"] for p in liste] == ["lib_a.jpg"]
    assert photos.pour_produit(conn, bat_b) == ([], "")
    verdicts = {p["nom"]: p["verdict"] for p in photos.propositions(conn, bat_b)}
    assert verdicts["Photothèque — A1466 · toutes couleurs · grade A"] == "interdit"
    # Écran (la couleur compte) : un jeu sans couleur n'est jamais automatique.
    ecran, _ = produit_ecran(conn, "A")
    photos.ajouter(conn, "lib_ecran.jpg", lib_categorie_id=ecran["categorie_id"], lib_reference="A1466", lib_grade="A")
    assert photos.pour_produit(conn, ecran) == ([], "")
    assert photos.propositions(conn, ecran)[0]["verdict"] == "a_confirmer"


def test_piece_a_defaut_jamais_partagee(conn):
    sain, _ = produit_ecran(conn, "A")
    abime, macs = produit_ecran(conn, "B", dommage="rayure")
    assert abime["cle"].startswith("UNIQUE|")
    cat = sain["categorie_id"]
    photos.ajouter(conn, "lib_b.jpg", lib_categorie_id=cat, lib_reference="A1466", lib_couleur=abime["couleur"], lib_grade="B")
    photos.ajouter(conn, "sain.jpg", produit_id=sain["id"])
    # Ni la photothèque, ni un produit voisin : la pièce abîmée a ses propres photos.
    assert photos.pour_produit(conn, abime) == ([], "")
    assert photos.propositions(conn, abime) == []
    with pytest.raises(ErreurMetier, match="défaut particulier"):
        photos.verser_a_la_phototheque(conn, abime)
    # Les photos prises au diagnostic de son Mac montrent la même pièce : proposées comme identiques.
    point = next(r["id"] for r in conn.execute("SELECT id, pieces FROM points_diagnostic")
                 if "ECR" in (r["pieces"] or "").split(","))
    photos.ajouter(conn, "diag.jpg", mac_id=macs[0]["id"], point_id=point)
    props = photos.propositions(conn, abime)
    assert [(p["source"], p["verdict"]) for p in props] == [("diagnostic", "identique")]
    assert photos.reprendre(conn, abime, "diagnostic", props[0]["id"]) == 1
    assert [p["fichier"] for p in photos.de_produit(conn, abime["id"])] == ["diag.jpg"]
    # Et ses photos ne partent jamais vers un autre produit.
    autre, _ = produit_ecran(conn, "C")
    assert all(p["source"] != "produit" or p["id"] != abime["code"] or p["verdict"] == "interdit"
               for p in photos.propositions(conn, autre))


def test_reprendre_refuse_ou_demande_confirmation(conn):
    a, _ = produit_ecran(conn, "A")
    b, _ = produit_ecran(conn, "B")
    photos.ajouter(conn, "a1.jpg", produit_id=a["id"], url_ebay="https://i.ebayimg.com/a1.jpg")
    photos.ajouter(conn, "a2.jpg", produit_id=a["id"])
    # Grade différent : refusé, même avec confirmation.
    prop = next(p for p in photos.propositions(conn, b) if p["source"] == "produit")
    assert prop["verdict"] == "interdit" and ("grade", "B", "A") in prop["differences"]
    with pytest.raises(ErreurMetier, match="grade"):
        photos.reprendre(conn, b, "produit", a["code"], confirme=True)
    # Jeu « tous grades » : copié seulement après confirmation.
    photos.ajouter(conn, "tous.jpg", lib_categorie_id=b["categorie_id"], lib_reference="A1466", lib_couleur=b["couleur"],
                   url_ebay="https://i.ebayimg.com/tous.jpg")
    jeu = next(p for p in photos.propositions(conn, b) if p["source"] == "photothèque")
    assert jeu["verdict"] == "a_confirmer"
    with pytest.raises(ErreurMetier, match="Confirmez"):
        photos.reprendre(conn, b, "photothèque", jeu["id"])
    assert photos.de_produit(conn, b["id"]) == []
    assert photos.reprendre(conn, b, "photothèque", jeu["id"], confirme=True) == 1
    copie = photos.de_produit(conn, b["id"])[0]
    assert copie["fichier"] == "tous.jpg" and copie["url_ebay"] == "https://i.ebayimg.com/tous.jpg"  # pas de renvoi à eBay
    assert photos.reprendre(conn, b, "photothèque", jeu["id"], confirme=True) == 0  # déjà là
    with pytest.raises(ErreurMetier, match="plus disponibles"):
        photos.reprendre(conn, b, "produit", "PR-99999")


def test_verser_a_la_phototheque_garde_la_signature_exacte(conn):
    a, _ = produit_ecran(conn, "A")
    photos.ajouter(conn, "a1.jpg", produit_id=a["id"])
    assert photos.verser_a_la_phototheque(conn, a) == 1
    assert photos.verser_a_la_phototheque(conn, a) == 0  # pas de doublon
    jeu = conn.execute("SELECT * FROM photos WHERE lib_categorie_id IS NOT NULL").fetchone()
    assert jeu["lib_cle"] == a["cle"] and jeu["lib_grade"] == "A" and jeu["lib_reference"] == "A1466"
    assert photos.comparer(photos.signature(a["cle"]), photos.signature_jeu(conn, jeu))["verdict"] == "identique"
    # Le jeu exact sert au produit même s'il perd ses propres photos…
    conn.execute("DELETE FROM photos WHERE produit_id = ?", (a["id"],))
    assert photos.pour_produit(conn, a)[1] == "photothèque"
    # … mais pas à un écran d'un autre grade.
    b, _ = produit_ecran(conn, "B")
    assert photos.pour_produit(conn, b) == ([], "")


def test_photos_manquantes_et_reprise_groupee(client, conn):
    a, _ = produit_ecran(conn, "A")
    b, _ = produit_ecran(conn, "B")
    bat = produit_batterie(conn, "A")
    photos.ajouter(conn, "lib_bat.jpg", lib_categorie_id=bat["categorie_id"], lib_reference="A1466", lib_grade="B")
    # Jeu exact pour l'écran A (versé depuis un produit) puis retiré du produit : reprise d'un clic.
    photos.ajouter(conn, "a1.jpg", produit_id=a["id"])
    photos.verser_a_la_phototheque(conn, a)
    conn.execute("DELETE FROM photos WHERE produit_id = ?", (a["id"],))
    conn.commit()
    lignes = {x["pr"]["code"]: x for x in photos.manquantes(conn)}
    # L'écran A a un jeu exact : il ne manque pas (utilisé automatiquement). B et la batterie manquent.
    assert a["code"] not in lignes and {b["code"], bat["code"]} <= set(lignes)
    assert lignes[b["code"]]["identique"] is None and lignes[bat["code"]]["identique"] is None
    r = client.get("/photos/manquantes")
    assert r.status_code == 200
    page = r.get_data(as_text=True)
    assert b["code"] in page and bat["code"] in page and a["code"] not in page
    assert "Reprendre les photos identiques" not in page  # rien d'identique à reprendre
    # Un produit identique à la batterie reçoit ses photos : la reprise groupée les copie… sur rien d'autre.
    photos.ajouter(conn, "bat_a.jpg", lib_categorie_id=bat["categorie_id"], lib_reference="A1466", lib_grade="A")
    conn.commit()
    assert photos.pour_produit(conn, bat)[1] == "photothèque"
    assert bat["code"] not in {x["pr"]["code"] for x in photos.manquantes(conn)}
    r = client.post("/photos/manquantes", follow_redirects=True)
    assert r.status_code == 200 and "pour 0 produit" in r.get_data(as_text=True)
    assert photos.de_produit(conn, b["id"]) == []  # jamais les photos d'un autre grade


def test_reprise_groupee_des_photos_de_diagnostic(client, conn):
    abime, macs = produit_ecran(conn, "B", dommage="coin enfoncé")
    point = next(r["id"] for r in conn.execute("SELECT id, pieces FROM points_diagnostic")
                 if "ECR" in (r["pieces"] or "").split(","))
    photos.ajouter(conn, "diag.jpg", mac_id=macs[0]["id"], point_id=point)
    conn.commit()
    x = next(x for x in photos.manquantes(conn) if x["pr"]["code"] == abime["code"])
    assert x["unique"] and x["identique"]["source"] == "diagnostic"
    page = client.get("/photos/manquantes").get_data(as_text=True)
    assert "défaut particulier" in page and "Reprendre les photos identiques (1)" in page
    r = client.post("/photos/manquantes", follow_redirects=True)
    assert "pour 1 produit" in r.get_data(as_text=True)
    assert [p["fichier"] for p in photos.de_produit(conn, abime["id"])] == ["diag.jpg"]


def test_pages_produit_et_phototheque(client, conn):
    a, _ = produit_ecran(conn, "A")
    b, _ = produit_ecran(conn, "B")
    photos.ajouter(conn, "a1.jpg", produit_id=a["id"])
    conn.commit()
    page = client.get(f"/produits/{b['code']}").get_data(as_text=True)
    assert "propositions-photos" in page and a["code"] in page and "interdit" in page
    # Verser à la photothèque depuis la fiche produit, puis voir le jeu exact.
    r = client.post(f"/produits/{a['code']}", data={"action": "photothèque"}, follow_redirects=True)
    assert "strictement identiques" in r.get_data(as_text=True)
    jeu = conn.execute("SELECT * FROM photos WHERE lib_cle IS NOT NULL").fetchone()
    assert jeu["lib_cle"] == a["cle"]
    page = client.get("/photos/phototheque").get_data(as_text=True)
    assert "Photos manquantes" in page
    r = client.get("/photos/phototheque", query_string={"categorie_id": jeu["lib_categorie_id"], "reference": "A1466",
                                                 "couleur": jeu["lib_couleur"] or "", "grade": "A", "cle": a["cle"]})
    assert r.status_code == 200 and f'/photos/{jeu["id"]}?v=' in r.get_data(as_text=True)
    # Reprise refusée depuis la fiche (grade différent) : message clair, rien de copié.
    r = client.post(f"/produits/{b['code']}", data={"action": "reprendre", "source": "produit", "source_id": a["code"],
                                                    "confirme": "1"}, follow_redirects=True)
    assert "refusées" in r.get_data(as_text=True) and photos.de_produit(conn, b["id"]) == []


def test_migration_v5_colonne_lib_cle(conn):
    colonnes = {r[1] for r in conn.execute("PRAGMA table_info(photos)")}
    assert "lib_cle" in colonnes
    migrations._v5(conn)  # rejouable
    assert conn.execute("PRAGMA user_version").fetchone()[0] == migrations.VERSION >= 5
