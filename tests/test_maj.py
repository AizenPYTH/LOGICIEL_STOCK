"""Mise à jour en un clic : vérification sur GitHub, téléchargement contrôlé, script de remplacement.

Tout est simulé (aucun accès à GitHub, aucun programme remplacé)."""

import hashlib
import io
import json
import os

import pytest

from stock import maj, sauvegardes


class Reponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def version(n, canal="stock-mac-1.1", exe=True, sha=True, draft=False):
    assets = []
    if exe:
        assets.append({"name": "LogicielStock.exe", "browser_download_url": f"https://x/{n}/LogicielStock.exe", "size": 6_000_000})
    if sha:
        assets.append({"name": "LogicielStock.exe.sha256", "browser_download_url": f"https://x/{n}/LogicielStock.exe.sha256"})
    return {"tag_name": f"{canal}-build-{n}", "name": f"Stock Mac n° {n}", "body": f"Nouveautés {n}", "draft": draft,
            "published_at": "2026-12-17T10:00:00Z", "assets": assets}


@pytest.fixture
def exe_fabrique(tmp_path, monkeypatch):
    """Simule l'exe fabriqué par GitHub : build.json n° 50, canal stock-mac-1.1."""
    ressources = tmp_path / "ressources"
    (ressources / "data").mkdir(parents=True)
    (ressources / "data" / "build.json").write_text(json.dumps(
        {"build": 50, "canal": "stock-mac-1.1", "commit": "abc1234", "date": "2026-12-16T09:00:00Z",
         "depot": "AizenPYTH/LOGICIEL_STOCK"}), encoding="utf-8")
    monkeypatch.setattr(maj, "dossier_ressources", lambda: ressources)
    monkeypatch.setattr(maj, "ETAT", {"verifie_le": None, "erreur": None, "disponible": None, "installation": None,
                                      "message": None})
    return ressources


def test_sans_fabrication_github_rien_n_est_verifie(monkeypatch):
    monkeypatch.setattr(maj, "_get", lambda *a, **k: pytest.fail("aucun accès réseau attendu"))
    assert maj.version_locale()["build"] is None
    assert maj.verifier(force=True)["disponible"] is None
    assert maj.demarrer_verifications() is None


def test_choisir_la_version_la_plus_recente_et_complete_du_meme_canal():
    versions = [version(49), version(50), version(53, sha=False), version(52), version(60, canal="main"),
                version(55, draft=True), version(51)]
    choisie = maj.choisir(versions, "stock-mac-1.1", 50)
    assert choisie["build"] == 52 and choisie["tag"] == "stock-mac-1.1-build-52"
    assert choisie["url_sha256"].endswith("52/LogicielStock.exe.sha256") and choisie["notes"] == "Nouveautés 52"
    assert maj.choisir([version(50), version(48)], "stock-mac-1.1", 50) is None
    assert maj.choisir([version(51, canal="stock-mac-1.10")], "stock-mac-1.1", 50) is None


def test_verifier_sur_github(exe_fabrique, monkeypatch):
    appels = []

    def faux_get(url, timeout=10):
        appels.append(url)
        return Reponse(json.dumps([version(51), version(49)]).encode())

    monkeypatch.setattr(maj, "_get", faux_get)
    e = maj.verifier(force=True)
    assert appels == ["https://api.github.com/repos/AizenPYTH/LOGICIEL_STOCK/releases?per_page=50"]
    assert e["disponible"]["build"] == 51 and e["erreur"] is None and e["locale"]["build"] == 50
    maj.verifier()  # moins de 6 h après : pas de nouvel appel
    assert len(appels) == 1

    def sans_reseau(url, timeout=10):
        raise OSError("pas de réseau")

    monkeypatch.setattr(maj, "_get", sans_reseau)
    e = maj.verifier(force=True)
    assert "pas d'Internet" in e["erreur"] and e["disponible"]["build"] == 51  # rien n'est perdu


def test_pages_et_bandeau(client, exe_fabrique, monkeypatch):
    assert "Vous avez la dernière version" in client.get("/mise-a-jour").get_data(as_text=True)
    maj.ETAT["disponible"] = maj.choisir([version(51)], "stock-mac-1.1", 50)
    accueil = client.get("/").get_data(as_text=True)
    assert "Nouvelle version disponible" in accueil and "n° 51" in accueil and "Version 1.1.0 · n° 50" in accueil
    page = client.get("/mise-a-jour").get_data(as_text=True)
    assert "Nouveautés 51" in page and "depuis le logiciel Windows" in page and "Mettre à jour maintenant" not in page
    monkeypatch.setattr(maj, "actif", lambda: True)
    page = client.get("/mise-a-jour").get_data(as_text=True)
    assert "Mettre à jour maintenant" in page and 'action="/mise-a-jour/installer"' in page
    assert client.get("/api/mise-a-jour").get_json() == {"installation": None, "disponible": True}


def _preparer_installation(tmp_path, monkeypatch, contenu, empreinte=None):
    exe = tmp_path / "programme" / "LogicielStock.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ ancien")
    monkeypatch.setattr(maj, "actif", lambda: True)
    monkeypatch.setattr(maj, "_exe_actuel", lambda: exe)
    maj.ETAT["disponible"] = maj.choisir([version(51)], "stock-mac-1.1", 50)
    maj.ETAT["disponible"]["taille"] = len(contenu)
    empreinte = empreinte or hashlib.sha256(contenu).hexdigest()

    def faux_get(url, timeout=10):
        return Reponse((empreinte + "  LogicielStock.exe\n").encode() if url.endswith(".sha256") else contenu)

    monkeypatch.setattr(maj, "_get", faux_get)
    lances, fermetures = [], []
    monkeypatch.setattr(maj, "_lancer_script", lambda script, params: lances.append((script, params)))
    monkeypatch.setattr(maj.time, "sleep", lambda s: None)
    return exe, lances, fermetures


def test_installer_sauvegarde_telecharge_verifie_puis_lance_le_script(app, conn, tmp_path, exe_fabrique, monkeypatch):
    from stock import db
    contenu = b"MZ" + b"\0" * maj.TAILLE_MINI
    exe, lances, fermetures = _preparer_installation(tmp_path, monkeypatch, contenu)
    donnees = app.config["DOSSIER_DONNEES"]
    maj.installer(lambda: db.connecter(app.config["CHEMIN_DB"]), donnees, "Ali", quitter=lambda: fermetures.append(1))

    assert maj.ETAT["installation"]["erreur"] is None and fermetures == [1]
    assert [s["type"] for s in sauvegardes.lister(donnees)] == ["avant-maj"]          # données sauvegardées avant
    nouveau = exe.with_name("LogicielStock.nouveau.exe")
    assert nouveau.read_bytes() == contenu and exe.read_bytes() == b"MZ ancien"       # l'actuel n'est pas touché
    script, params = lances[0]
    p = json.loads(params.read_text(encoding="utf-8"))
    assert p["exe"] == str(exe) and p["nouveau"] == str(nouveau) and p["build"] == 51
    assert p["pids"][0] == os.getpid() and p["delai"] == maj.DELAI_DEMARRAGE
    assert p["ancien"].endswith("version-precedente.exe") and p["resultat"].endswith("resultat.json")
    texte = script.read_text(encoding="utf-8-sig")
    assert script.read_bytes().startswith(b"\xef\xbb\xbf")                            # BOM : accents lus par PowerShell
    assert "Move-Item -LiteralPath $p.ancien -Destination $p.exe" in texte              # retour à l'ancienne version
    assert "STOCKMAC_MAJ_OK" in texte and "Wait-Process" in texte


def test_fichier_abime_rien_n_est_remplace(app, conn, tmp_path, exe_fabrique, monkeypatch):
    from stock import db
    contenu = b"MZ" + b"\0" * maj.TAILLE_MINI
    exe, lances, fermetures = _preparer_installation(tmp_path, monkeypatch, contenu, empreinte="0" * 64)
    maj.installer(lambda: db.connecter(app.config["CHEMIN_DB"]), app.config["DOSSIER_DONNEES"], "Ali",
                  quitter=lambda: fermetures.append(1))
    assert "abîmé" in maj.ETAT["installation"]["erreur"]
    assert lances == [] and fermetures == [] and not exe.with_name("LogicielStock.nouveau.exe").exists()
    assert exe.read_bytes() == b"MZ ancien"


def test_hors_exe_windows_l_installation_est_refusee(app, exe_fabrique, monkeypatch):
    monkeypatch.setattr(maj, "_get", lambda *a, **k: pytest.fail("aucun téléchargement attendu"))
    maj.ETAT["disponible"] = maj.choisir([version(51)], "stock-mac-1.1", 50)
    maj.installer(lambda: None, app.config["DOSSIER_DONNEES"], quitter=lambda: pytest.fail("ne doit pas quitter"))
    assert "logiciel Windows" in maj.ETAT["installation"]["erreur"]


def test_relance_avec_les_memes_options(monkeypatch):
    monkeypatch.setattr(maj.sys, "argv", ["LogicielStock.exe", "--demo", "--port", "8800", "--verifier-fenetre", "x.json"])
    assert maj._arguments_relance() == ["--demo", "--port", "8800"]


def test_apres_la_mise_a_jour(app, client, exe_fabrique, monkeypatch, tmp_path):
    # La nouvelle version prévient le script dès que son serveur répond.
    marqueur = tmp_path / "demarrage-ok.txt"
    monkeypatch.setenv(maj.VARIABLE_MARQUEUR, str(marqueur))
    from stock import bureau
    monkeypatch.setattr(bureau, "deja_ouvert", lambda adresse: True)
    fils = []
    monkeypatch.setattr(maj.threading, "Thread", lambda target, **k: fils.append(target) or type("F", (), {"start": lambda s: None})())
    travail = app.config["DOSSIER_DONNEES"] / "mise-a-jour"
    travail.mkdir(exist_ok=True)
    (travail / "resultat.json").write_text(json.dumps({"ok": True, "texte": "réussi"}), encoding="utf-8-sig")
    maj.signaler_demarrage("http://127.0.0.1:8765", app.config["DOSSIER_DONNEES"])
    fils[0]()
    assert marqueur.exists() and maj.VARIABLE_MARQUEUR not in os.environ
    assert not (travail / "resultat.json").exists()        # pas de second message au prochain lancement
    assert "Mise à jour installée : version 50." in client.get("/").get_data(as_text=True)
    # Retour à l'ancienne version : le message du script s'affiche une fois, sur la première page.
    (travail / "resultat.json").write_text(json.dumps({"ok": False, "texte": "L'ancienne version a été remise."}),
                                           encoding="utf-8-sig")
    assert maj.lire_resultat(app.config["DOSSIER_DONNEES"])["ok"] is False
    assert not (travail / "resultat.json").exists()
    assert "L&#39;ancienne version a été remise." in client.get("/").get_data(as_text=True)
    assert "ancienne version a été remise" not in client.get("/").get_data(as_text=True)
