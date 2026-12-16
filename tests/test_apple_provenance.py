"""Base Apple 1.1 : provenance de chaque information (vérifié / possible / inconnu), recherche, enrichissement."""

import pytest
from test_atelier_v2 import macs_recus

from stock import apple, migrations


def fiche(conn, reference, annee=None):
    return next(m for m in apple.modeles(conn, reference=reference) if annee is None or m["annee"] == annee)


def infos(conn, m):
    return {x["champ"]: x for x in apple.provenance(conn, apple.modele(conn, m["id"]))}


def test_reference_livree_jamais_presentee_comme_verifiee(conn):
    assert conn.execute("SELECT COUNT(*) FROM apple_infos").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM apple_modeles WHERE origine = 'reference' AND verifie = 1").fetchone()[0] == 0
    p = infos(conn, fiche(conn, "A1466", 2017))
    assert {x["statut"] for x in p.values()} == {"possible"}
    assert p["couleurs"]["source_type"] == "livree" and p["couleurs"]["source"].startswith("Apple")
    # Une information absente de la référence est « inconnue », jamais devinée.
    m3 = next(m for m in apple.modeles(conn) if not m["ram_options"])
    p = infos(conn, m3)
    assert p["ram"]["statut"] == "inconnu" and p["ram"]["valeur"] == "" and p["ram"]["source"] is None


def test_qualifier_selon_la_source(conn):
    m = fiche(conn, "A1466", 2017)
    with pytest.raises(apple.ErreurApple, match="source Apple ou un Mac"):
        apple.qualifier(conn, "Ali", m["id"], ["ecran"], "verifie", "tiers", "forum macrumors")
    with pytest.raises(apple.ErreurApple, match="Précisez la source"):
        apple.qualifier(conn, "Ali", m["id"], ["ecran"], "verifie", "apple", "")
    with pytest.raises(apple.ErreurApple, match="Date"):
        apple.qualifier(conn, "Ali", m["id"], ["ecran"], "verifie", "apple", "x", date="16/12/2026")
    assert apple.qualifier(conn, "Ali", m["id"], ["couleurs", "ecran"], "verifie", "apple",
                           "support.apple.com/kb/SP757", confiance="faible", date="2026-12-15") == 2
    p = infos(conn, m)
    assert p["couleurs"]["statut"] == "verifie" and p["couleurs"]["confiance"] == "haute"  # vérifié = confiance haute
    assert p["couleurs"]["date"] == "2026-12-15" and p["couleurs"]["par"] == "Ali"
    assert p["processeurs"]["statut"] == "possible"
    apple.qualifier(conn, "Ali", m["id"], ["processeurs"], "possible", "fournisseur", "liste palette LOT-002")
    assert infos(conn, m)["processeurs"]["confiance"] == "moyenne"
    journal = conn.execute("SELECT * FROM historique WHERE objet = 'A1466' AND action = 'Base Apple'").fetchall()
    assert len(journal) == 2 and "vérifié" in journal[0]["details"]
    # On ne confirme pas ce qui n'est pas renseigné.
    vide = next(m for m in apple.modeles(conn) if not m["ram_options"])
    with pytest.raises(apple.ErreurApple, match="pas renseignées"):
        apple.qualifier(conn, "Ali", vide["id"], ["ram"], "verifie", "mac", "MAC-001")
    # Tout vérifié : l'ancien drapeau « vérifié » de la fiche suit.
    apple.qualifier(conn, "Ali", m["id"], list(apple.CHAMPS), "verifie", "mac", "MAC-001")
    assert apple.modele(conn, m["id"])["verifie"] == 1


def test_modifier_la_fiche_requalifie_seulement_ce_qui_change(conn):
    m = fiche(conn, "A1466", 2017)
    apple.qualifier(conn, "Ali", m["id"], ["couleurs", "ecran"], "verifie", "apple", "support.apple.com/kb/SP757")
    donnees = {k: m[k] for k in ("reference", "famille", "pouces", "annee", "periode", "nom_apple", "identifiant",
                                 "ram_options", "ssd_options", "ram_soudee", "ssd_soude", "touch_bar", "touch_id",
                                 "wifi_carte", "ventilateur")}
    donnees.update(couleurs=apple.couleurs_de(conn, "A1466", m["id"]), ecran="1440 × 900 (TN)",
                   processeurs="\n".join(f"{p['nom']} | {p['frequence_ghz'] or ''}" for p in apple.processeurs(conn, m["id"])))
    # « Vérifié » sur une saisie sans source : refusé avant toute écriture.
    with pytest.raises(apple.ErreurApple):
        apple.enregistrer_modele(conn, {**donnees, "info_statut": "verifie", "info_source_type": "saisie"}, m["id"], "Ali")
    apple.enregistrer_modele(conn, {**donnees, "info_source_type": "fournisseur", "info_source": "facture F-12"}, m["id"], "Ali")
    p = infos(conn, m)
    assert p["ecran"]["statut"] == "possible" and p["ecran"]["source"] == "facture F-12"
    assert p["couleurs"]["statut"] == "verifie"           # inchangé : garde sa provenance
    assert p["identite"]["source_type"] == "livree"       # jamais confirmé : reste « référence livrée »
    assert apple.modele(conn, m["id"])["modifie"] == 1
    # Vider une information la rend « inconnue » et efface sa provenance.
    apple.enregistrer_modele(conn, {**donnees, "ecran": ""}, m["id"], "Ali")
    assert infos(conn, m)["ecran"]["statut"] == "inconnu"
    assert not conn.execute("SELECT 1 FROM apple_infos WHERE modele_id = ? AND champ = 'ecran'", (m["id"],)).fetchone()
    # Nouveau modèle : chaque information saisie prend la provenance indiquée.
    nouveau = apple.enregistrer_modele(conn, {"reference": "A9999", "famille": "MacBook Pro", "annee": "2030",
                                              "couleurs": ["Argent"], "info_statut": "verifie", "info_source_type": "mac",
                                              "info_source": "MAC-099"}, None, "Ali")
    p = infos(conn, apple.modele(conn, nouveau))
    assert p["couleurs"]["statut"] == "verifie" and p["annee"]["source"] == "MAC-099"
    assert p["ram"]["statut"] == "inconnu" and p["processeurs"]["statut"] == "inconnu"


def test_rechargement_de_la_reference(conn):
    m = fiche(conn, "A1466", 2017)
    apple.qualifier(conn, "Ali", m["id"], ["couleurs", "ecran"], "verifie", "apple", "support.apple.com/kb/SP757")
    # Simule une référence qui change la valeur d'une information confirmée.
    conn.execute("UPDATE apple_modeles SET ecran = 'ancien' WHERE id = ?", (m["id"],))
    apple.charger_reference(conn, forcer=True)
    p = infos(conn, m)
    assert p["ecran"]["valeur"] == "1440 × 900" and p["ecran"]["statut"] == "possible"
    assert p["couleurs"]["statut"] == "verifie"  # inchangée : la confirmation est gardée
    assert apple.modele(conn, m["id"])["verifie"] == 0


def test_recherche_rapide(conn):
    def refs(q):
        return {(m["reference"], m["annee"]) for m in apple.rechercher(conn, q)}
    assert refs("MacBookPro14,1") == {("A1708", 2017)}
    assert ("A1708", 2017) in refs("pro 13 2017") and all(a == 2017 for _, a in refs("pro 13 2017"))
    assert ("A1708", 2017) in refs("i5 2.3") and ("A1708", 2017) in refs("i5 2,3")
    assert all(r == "A1466" for r, _ in refs("A1466")) and len(refs("A1466")) == 5
    assert ("A1932", 2018) in refs("space gray air")
    assert refs("touch bar 2016") and all(a == 2016 for _, a in refs("touch bar 2016"))
    assert refs("zzz introuvable") == set()
    assert len(apple.rechercher(conn, "")) == len(apple.modeles(conn))
    carte = apple.cartes_meres(conn, fiche(conn, "A1708", 2017)["id"])[0]
    apple.enregistrer_numero_carte(conn, carte["id"], "820-00875", lu_sur_carte=True)
    assert refs("820-00875") == {("A1708", 2017)}


def test_numeros_de_carte_mere(conn):
    m = fiche(conn, "A1708", 2017)
    a, b = apple.cartes_meres(conn, m["id"])[:2]
    apple.enregistrer_numero_carte(conn, a["id"], "820-00875", lu_sur_carte=True)
    apple.enregistrer_numero_carte(conn, b["id"], "820-00840", source="liste fournisseur")
    cartes = {c["id"]: c for c in apple.cartes_meres(conn, m["id"])}
    assert (cartes[a["id"]]["numero_statut"], cartes[a["id"]]["numero_source"]) == ("verifie", "Lu sur la carte")
    assert (cartes[b["id"]]["numero_statut"], cartes[b["id"]]["numero_source"]) == ("possible", "liste fournisseur")
    with pytest.raises(apple.ErreurApple):
        apple.enregistrer_numero_carte(conn, a["id"], "661-12345", lu_sur_carte=True)
    apple.enregistrer_numero_carte(conn, b["id"], "")
    assert apple.cartes_meres(conn, m["id"])[1]["numero_statut"] is None


def test_ecarts_releves_sur_les_mac_et_constat(conn):
    mac = macs_recus(conn, "A1466")[0]
    m = apple.modele(conn, conn.execute("SELECT modele_id FROM macs WHERE id = ?", (mac["id"],)).fetchone()[0])
    connues = apple.options(m["ram_options"])
    hors = max(connues) * 2
    conn.execute("UPDATE macs SET ram_go = ?, ssd_go = ? WHERE id = ?", (hors, apple.options(m["ssd_options"])[0], mac["id"]))
    e = apple.ecarts(conn)
    assert [(x["champ"], x["valeur"], x["macs"]) for x in e] == [("ram", hors, [mac["code"]])]
    assert apple.ecarts(conn, m["id"]) == e
    with pytest.raises(apple.ErreurApple, match="rien n'est ajouté"):
        apple.ajouter_constat(conn, "Ali", m["id"], "ram", hors, "MAC-999")
    with pytest.raises(apple.ErreurApple):
        apple.ajouter_constat(conn, "Ali", m["id"], "ram", hors + 1, mac["code"])
    apple.ajouter_constat(conn, "Ali", m["id"], "ram", hors, mac["code"])
    m2 = apple.modele(conn, m["id"])
    assert apple.options(m2["ram_options"]) == sorted(connues + [hors]) and m2["modifie"] == 1
    p = infos(conn, m2)["ram"]
    assert p["statut"] == "possible" and p["source_type"] == "mac" and f"constaté sur {mac['code']}" in p["source"]
    assert apple.ecarts(conn) == []
    # La mémoire soudée crée la configuration de carte mère correspondante (numéro 820- à renseigner).
    if m2["ram_soudee"]:
        assert any(c["ram_go"] == hors for c in apple.cartes_meres(conn, m["id"]))


def test_migration_v6(conn):
    user = conn.execute(
        "INSERT INTO apple_modeles (reference, famille, annee, periode, ecran, source, verifie, origine, modifie, maj_le)"
        " VALUES ('A9998', 'MacBook Pro', 2031, '2031', 'Retina', 'note perso', 1, 'utilisateur', 1, '2026-01-02 10:00:00')"
    ).lastrowid
    non_verifie = conn.execute(
        "INSERT INTO apple_modeles (reference, famille, annee, periode, ecran, verifie, origine, modifie, maj_le)"
        " VALUES ('A9997', 'MacBook Pro', 2031, '2031', 'Retina', 0, 'utilisateur', 1, '2026-01-02 10:00:00')").lastrowid
    carte = apple.cartes_meres(conn, fiche(conn, "A1708", 2017)["id"])[0]
    conn.execute("UPDATE apple_cartes_meres SET numero = '820-00875', numero_statut = NULL WHERE id = ?", (carte["id"],))
    conn.execute("UPDATE apple_modeles SET verifie = 1 WHERE origine = 'reference'")  # comme la 1.0
    conn.commit()
    migrations._v6(conn)
    # Fiche créée et déclarée vérifiée en 1.0 : déclaration gardée, champ par champ.
    p = infos(conn, apple.modele(conn, user))
    assert p["ecran"]["statut"] == "verifie" and p["ecran"]["source_type"] == "v10" and p["ecran"]["source"] == "note perso"
    assert p["couleurs"]["statut"] == "inconnu"
    assert infos(conn, apple.modele(conn, non_verifie))["ecran"]["statut"] == "possible"
    # Référence livrée : plus « vérifiée » d'office ; numéro 820- d'origine inconnue : « possible ».
    assert conn.execute("SELECT COUNT(*) FROM apple_modeles WHERE origine = 'reference' AND verifie = 1").fetchone()[0] == 0
    c = conn.execute("SELECT * FROM apple_cartes_meres WHERE id = ?", (carte["id"],)).fetchone()
    assert c["numero_statut"] == "possible" and "avant la version 1.1" in c["numero_source"]
    migrations._v6(conn)  # rejouable sans doublon
    assert conn.execute("SELECT COUNT(*) FROM apple_infos WHERE modele_id = ?", (user,)).fetchone()[0] == len(
        [x for x in p.values() if x["statut"] != "inconnu"])


def test_pages_base_apple(client, conn):
    m = fiche(conn, "A1708", 2017)
    page = client.get("/apple").get_data(as_text=True)
    assert "Informations vérifiées" in page and 'data-recherche="' in page and "fiabilite" in page
    assert client.get("/apple", query_string={"q": "MacBookPro14,1"}).get_data(as_text=True).count('<tr data-recherche="') == 1
    for etat in ("a_confirmer", "manquantes", "verifies", "modifies", "en_stock"):
        assert client.get("/apple", query_string={"etat": etat}).status_code == 200
    r = client.post(f"/apple/modeles/{m['id']}", data={"action": "qualifier", "champs": ["couleurs"], "statut": "verifie",
                                                       "source_type": "apple", "source": "support.apple.com/kb/SP754",
                                                       "date": "2026-12-16"}, follow_redirects=True)
    t = r.get_data(as_text=True)
    assert "1 information(s) mise(s) à jour" in t and "support.apple.com/kb/SP754" in t
    r = client.post(f"/apple/modeles/{m['id']}", data={"action": "qualifier", "champs": ["ecran"], "statut": "verifie",
                                                       "source_type": "tiers", "source": "forum"}, follow_redirects=True)
    assert "« Vérifié » demande" in r.get_data(as_text=True)
    # Numéro de carte mère : trouvé par la recherche globale et le scan.
    carte = apple.cartes_meres(conn, m["id"])[0]
    client.post(f"/apple/modeles/{m['id']}", data={"action": "carte", "carte_id": carte["id"], "numero": "820-00875", "lu": "1"})
    assert client.get("/aller", query_string={"code": "820-00875"}).headers["Location"].endswith(f"/apple/modeles/{m['id']}")
    t = client.get("/recherche", query_string={"q": "MacBookPro14,1"}).get_data(as_text=True)
    assert "Modèles Apple" in t and "A1708" in t
    # Référence vue sur un Mac mais absente : proposée à la création, formulaire pré-rempli.
    mac = macs_recus(conn, "A1466")[0]
    conn.execute("UPDATE macs SET reference = 'A9990' WHERE id = ?", (mac["id"],))
    conn.commit()
    assert "Références absentes de la base" in client.get("/apple").get_data(as_text=True)
    t = client.get("/apple/modeles/nouveau", query_string={"reference": "A9990"}).get_data(as_text=True)
    assert 'value="A9990"' in t
    # Dupliquer : pré-rempli sauf l'année, à préciser.
    t = client.get("/apple/modeles/nouveau", query_string={"depuis": m["id"]}).get_data(as_text=True)
    assert "Copie de A1708" in t and 'name="annee" value=""' in t and 'value="A1708"' in t
