"""Sauvegardes, restauration contrôlée, vérification de la base, doubles envois, erreurs, écritures simultanées."""

import io
import threading
import zipfile
from pathlib import Path

import pytest

from stock import db, migrations, sauvegardes, services


def donnees(app) -> Path:
    return Path(app.config["DOSSIER_DONNEES"])


def lot(conn, nom="Fournisseur A"):
    code = services.creer_lot(conn, "Ali", nom, "2026-12-01")
    conn.commit()
    return code


def test_sauvegarde_manuelle_et_historique(app, conn):
    lot(conn)
    (donnees(app) / "documents" / "facture.pdf").write_bytes(b"%PDF-1.4 facture")
    (donnees(app) / "photos").mkdir(exist_ok=True)
    (donnees(app) / "photos" / "P-000001_1.jpg").write_bytes(b"\xff\xd8photo\xff\xd9")
    info = sauvegardes.creer(conn, donnees(app), "manuelle", "Ali", "avant inventaire")
    assert info["chemin"].exists() and info["type"] == "manuelle" and info["comptes"]["lots"] == 1
    with zipfile.ZipFile(info["chemin"]) as z:
        assert {"stock.db", "manifeste.json", "documents/facture.pdf"} <= set(z.namelist())
    # Les photos sont copiées une fois dans sauvegardes/photos, pas dans chaque archive.
    assert (donnees(app) / "sauvegardes" / "photos" / "P-000001_1.jpg").exists()
    liste = sauvegardes.lister(donnees(app))
    assert [s["nom"] for s in liste] == [info["nom"]] and liste[0]["note"] == "avant inventaire"
    assert sauvegardes.verifier_archive(info["chemin"])["ok"]


def test_sauvegarde_automatique_seulement_s_il_y_a_du_nouveau(app, conn, monkeypatch):
    lot(conn)
    premiere = sauvegardes.auto_si_besoin(conn, donnees(app))
    assert premiere and premiere["type"] == "auto"
    assert sauvegardes.auto_si_besoin(conn, donnees(app)) is None          # intervalle pas encore passé
    services.enregistrer_parametres(conn, {"sauvegarde_intervalle_heures": "1"})
    conn.commit()
    # Intervalle passé mais aucun changement depuis : pas de sauvegarde inutile.
    monkeypatch.setattr(sauvegardes, "derniere_auto", lambda d: {**premiere, "date": "2020-01-01 00:00:00"})
    assert sauvegardes.auto_si_besoin(conn, donnees(app)) is None
    lot(conn, "Autre fournisseur")
    assert sauvegardes.auto_si_besoin(conn, donnees(app))["type"] == "auto"
    # Désactivée : rien.
    services.enregistrer_parametres(conn, {"sauvegarde_auto": "0"})
    conn.commit()
    lot(conn, "Encore un")
    assert sauvegardes.auto_si_besoin(conn, donnees(app)) is None


def test_nettoyage_ne_touche_qu_aux_automatiques(app, conn):
    for _ in range(4):
        sauvegardes.creer(conn, donnees(app), "auto")
    sauvegardes.creer(conn, donnees(app), "manuelle")
    supprimees = sauvegardes.nettoyer(donnees(app), 2)
    assert len(supprimees) == 2
    types = sorted(s["type"] for s in sauvegardes.lister(donnees(app)))
    assert types == ["auto", "auto", "manuelle"]


def test_restauration_controlee(app, conn):
    lot(conn)
    (donnees(app) / "photos").mkdir(exist_ok=True)
    services.creer_bac(conn, "Ali", None, "Étagère A1")
    conn.commit()
    s = sauvegardes.creer(conn, donnees(app), "manuelle")
    lot(conn, "Fournisseur B")                                   # travail fait après la sauvegarde
    autre = db.connecter(app.config["CHEMIN_DB"])                # une autre connexion ouverte (comme les fils de fond)
    with pytest.raises(sauvegardes.ErreurSauvegarde):
        sauvegardes.restaurer(conn, donnees(app), "../stock.db")
    r = sauvegardes.restaurer(conn, donnees(app), s["nom"], "Ali")
    assert r["comptes"]["lots"] == 1
    assert autre.execute("SELECT COUNT(*) FROM lots").fetchone()[0] == 1   # les autres connexions voient la restauration
    autre.close()
    # L'état remplacé est gardé et restaurable : rien n'est perdu.
    avant = sauvegardes.verifier_archive(r["avant"]["chemin"])
    assert avant["ok"] and avant["comptes"]["lots"] == 2
    assert conn.execute("SELECT action FROM historique WHERE objet = 'BASE' ORDER BY id DESC").fetchone()[0] \
        == "Sauvegarde restaurée"
    # Les nouveaux codes ne réutilisent jamais un code existant.
    assert lot(conn, "C") == "LOT-002"


def test_restaurer_une_archive_de_la_version_0_3(app, conn):
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        z.write(Path(__file__).parent / "fixtures" / "base_v030.db", "stock.db")
    info = sauvegardes.importer(donnees(app), "cle_usb.zip", tampon.getvalue())
    assert info["type"] == "importee"
    sauvegardes.restaurer(conn, donnees(app), info["nom"])
    assert conn.execute("PRAGMA user_version").fetchone()[0] == migrations.VERSION
    assert services.piece_par_code(conn, "P-000001")["bac_code"] == "BAC-ECR-01"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_archive_invalide_refusee(app):
    with pytest.raises(sauvegardes.ErreurSauvegarde, match="illisible"):
        sauvegardes.importer(donnees(app), "x.zip", b"pas un zip")
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        z.writestr("stock.db", b"SQLite format 3\x00" + b"\x00" * 100)
    with pytest.raises(sauvegardes.ErreurSauvegarde):
        sauvegardes.importer(donnees(app), "abime.zip", tampon.getvalue())


def test_verification_et_reparation(app, conn):
    lot(conn)
    services.creer_mac(conn, "Ali", services.lot_par_code(conn, "LOT-001"))
    conn.execute("UPDATE compteurs SET valeur = 0 WHERE nom = 'MAC'")      # compteur en retard : doublon possible
    conn.commit()
    controles = {r["titre"]: r for r in sauvegardes.verifier_base(conn, donnees(app))}
    assert controles["Intégrité du fichier de la base"]["niveau"] == "ok"
    assert controles["Numérotation MAC-…"]["niveau"] == "erreur" and controles["Numérotation MAC-…"]["reparable"]
    sauvegardes.reparer(conn, "compteurs")
    controles = {r["titre"]: r for r in sauvegardes.verifier_base(conn, donnees(app))}
    assert controles["Numérotation MAC-…"]["niveau"] == "ok"
    assert services.creer_mac(conn, "Ali", services.lot_par_code(conn, "LOT-001")) == "MAC-002"


def test_pages_sauvegardes(client, app, conn):
    lot(conn)
    r = client.post("/parametres/sauvegardes", data={"action": "creer", "note": "test"}, follow_redirects=True)
    assert r.status_code == 200 and "Sauvegarde stock-" in r.get_data(as_text=True)
    nom = sauvegardes.lister(donnees(app))[0]["nom"]
    html = client.post("/parametres/sauvegardes", data={"action": "verifier"}).get_data(as_text=True)
    assert "Intégrité du fichier de la base" in html
    assert client.get(f"/parametres/sauvegardes/{nom}/restaurer").status_code == 200
    assert client.get(f"/parametres/sauvegardes/{nom}/telecharger").status_code == 200
    assert client.get("/parametres/sauvegardes/../stock.db/telecharger").status_code == 404
    # Sans le mot de confirmation, rien n'est restauré.
    lot(conn, "Après")
    client.post(f"/parametres/sauvegardes/{nom}/restaurer", data={"confirmation": "oui"})
    assert conn.execute("SELECT COUNT(*) FROM lots").fetchone()[0] == 2
    client.post(f"/parametres/sauvegardes/{nom}/restaurer", data={"confirmation": "restaurer"})
    assert conn.execute("SELECT COUNT(*) FROM lots").fetchone()[0] == 1
    r = client.post("/parametres/sauvegardes", data={"action": "reglages", "sauvegarde_intervalle_heures": "12",
                                                     "sauvegarde_conserver": "10", "sauvegarde_copie_dossier": ""},
                    follow_redirects=True)
    p = services.parametres(conn)
    assert p["sauvegarde_auto"] == "0" and p["sauvegarde_intervalle_heures"] == "12"


def test_copie_dans_un_second_dossier(app, conn, tmp_path):
    cle = tmp_path / "cle_usb"
    cle.mkdir()
    services.enregistrer_parametres(conn, {"sauvegarde_copie_dossier": str(cle)})
    conn.commit()
    info = sauvegardes.creer(conn, donnees(app), "manuelle")
    assert (cle / info["nom"]).exists() and "Copiée" in info["copie_externe"]


def test_double_clic_ignore(app, client, conn):
    app.config["ANTI_DOUBLON"] = True
    envoi = {"fournisseur": "Fournisseur double", "date_reception": "2026-12-01", "texte": "A1466"}
    client.post("/reception", data=envoi)
    r = client.post("/reception", data=envoi, follow_redirects=True)
    assert "deuxième envoi" in r.get_data(as_text=True)
    assert conn.execute("SELECT COUNT(*) FROM lots").fetchone()[0] == 1


def test_erreur_inattendue_notee_et_page_claire(app, client, monkeypatch):
    app.config["PAGE_ERREUR"] = True
    from stock import web
    monkeypatch.setattr(web.services, "statistiques", lambda c: 1 / 0)  # même le menu ne peut plus s'afficher
    r = client.get("/")
    assert r.status_code == 500 and "Une erreur inattendue est survenue" in r.get_data(as_text=True)
    monkeypatch.undo()
    from stock import produits
    monkeypatch.setattr(produits, "lister", lambda *a, **k: 1 / 0)
    r = client.get("/produits")
    html = r.get_data(as_text=True)
    assert r.status_code == 500 and "Une erreur inattendue est survenue" in html and "Journal des erreurs" in html
    import logging
    for h in logging.getLogger().handlers:
        h.flush()
    journal = (donnees(app) / "erreurs.log").read_text(encoding="utf-8")
    assert "ZeroDivisionError" in journal
    assert "ZeroDivisionError" in client.get("/parametres/sauvegardes").get_data(as_text=True)


def test_ecritures_simultanees(app):
    """Plusieurs postes / fils écrivent en même temps : pas de blocage, pas de code en double."""
    chemin = app.config["CHEMIN_DB"]
    c0 = db.connecter(chemin)
    lot_code = services.creer_lot(c0, "Ali", "Fournisseur", "2026-12-01")
    c0.commit()
    erreurs, codes = [], []

    def travail():
        c = db.connecter(chemin)
        try:
            for _ in range(15):
                code = services.creer_mac(c, "Ali", services.lot_par_code(c, lot_code))
                services.journaliser(c, "Ali", code, "Essai")
                c.commit()
                codes.append(code)
        except Exception as exc:  # noqa: BLE001
            erreurs.append(repr(exc))
        finally:
            c.close()
    fils = [threading.Thread(target=travail) for _ in range(8)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    assert erreurs == []
    assert len(codes) == 120 and len(set(codes)) == 120
    assert c0.execute("SELECT COUNT(*) FROM macs").fetchone()[0] == 120
    c0.close()
