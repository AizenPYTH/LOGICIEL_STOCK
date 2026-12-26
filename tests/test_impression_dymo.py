"""File d'impression en mode DYMO avec un faux pilote Windows : envoi, suivi du travail, DYMO débranchée.

Le vrai pilote n'existe que sous Windows : l'exe est contrôlé à sa fabrication (GitHub) par
« lancer.py --verifier-impression », qui imprime réellement par le pilote Windows.
"""

import pytest

from stock import dymo, impression, services


class FauxPilote:
    """file : travail -> état renvoyé par suivre() ; sortie_auto : les travaux quittent la file au premier suivi."""

    def __init__(self, taille=(400, 220)):
        self.taille = taille
        self.pret = True
        self.envois = []
        self.file = {}
        self.supprimes = []
        self.sortie_auto = False

    def imprimer(self, nom, pages, rouleau=None, format_papier=None, titre="", fichier_sortie=None, strict=False,
                 format_auto=None, taille_mm=None, longueur_makeid=None):
        images = [dessiner(*self.taille, 300) for dessiner in pages]  # le dessin réel des étiquettes
        assert all(img.size == self.taille for img in images)
        travail = 100 + len(self.envois)
        self.envois.append({"nom": nom, "rouleau": rouleau, "pages": len(pages), "travail": travail, "images": images,
                            "strict": strict, "format_auto": format_auto, "taille_mm": taille_mm, "longueur_makeid": longueur_makeid})
        self.file[travail] = {"etat": "en_cours", "pages": 0}
        return {"travail": travail, "rouleau": rouleau, "format": format_papier, "methode": "faux"}

    def suivre(self, nom, travaux):
        etats = {t: self.file.get(t, {"etat": "imprime", "pages": None}) for t in travaux}
        if self.sortie_auto:
            for t in travaux:
                self.file.pop(t, None)
        return etats


@pytest.fixture
def pilote(monkeypatch, conn):
    faux = FauxPilote()
    monkeypatch.setattr(dymo, "disponible", lambda: True)
    monkeypatch.setattr(dymo, "trouver", lambda nom: "DYMO LabelWriter 450 Twin Turbo")
    monkeypatch.setattr(dymo, "etat", lambda nom: {"pret": faux.pret, "message": "prête" if faux.pret else "hors ligne",
                                                   "travaux": 0})
    monkeypatch.setattr(dymo, "imprimer", faux.imprimer)
    monkeypatch.setattr(dymo, "suivre", faux.suivre)
    monkeypatch.setattr(dymo, "supprimer_travail", lambda nom, t: faux.supprimes.append(t))
    monkeypatch.setattr(impression, "reveiller", lambda: None)
    services.enregistrer_parametres(conn, {"imprimante_mode": "dymo"})
    conn.commit()
    return faux


@pytest.fixture
def deux_rouleaux(conn):
    """Réglage « deux rouleaux », une étiquette par page (fonctionnement de la version 1.0, toujours possible)."""
    services.enregistrer_parametres(conn, {"dymo_rouleaux": "deux", "dymo_gauche_par_rangee": "1",
                                           "dymo_gauche_largeur_mm": "57", "dymo_gauche_hauteur_mm": "32"})
    conn.commit()


def statuts(conn):
    return [r["statut"] for r in conn.execute("SELECT statut FROM impressions ORDER BY id")]


def test_envoi_puis_suivi_du_travail_windows(conn, pilote, deux_rouleaux):
    impression.imprimer_test(conn, "gauche")
    impression.imprimer_test(conn, "droit")
    bilan = impression.traiter_file(conn)
    assert bilan["envoyees"] == 2 and statuts(conn) == ["envoyee", "envoyee"]
    assert [e["rouleau"] for e in pilote.envois] == ["gauche", "droit"]
    assert [r["travail_windows"] for r in conn.execute("SELECT travail_windows FROM impressions ORDER BY id")] == [100, 101]
    impression.traiter_file(conn)                     # encore dans la file Windows
    assert statuts(conn) == ["envoyee", "envoyee"]
    pilote.file.clear()                               # sorties de la DYMO
    impression.traiter_file(conn)
    assert statuts(conn) == ["imprimee", "imprimee"]
    assert len(pilote.envois) == 2                    # jamais renvoyées


def test_dymo_debranchee_pendant_l_impression(conn, pilote, deux_rouleaux, monkeypatch):
    monkeypatch.setattr(impression, "LOT_MAX", 3)
    for code in ("TEST-GAUCHE",):
        impression.imprimer_test(conn, "gauche")
    impression.mettre_en_file(conn, ["MAC-001", "BAC-ECR-01"], origine="test", rouleau="gauche")
    # Les codes inconnus de la base passent en erreur, pas d'envoi pour eux.
    impression.traiter_file(conn)
    assert statuts(conn) == ["envoyee", "erreur", "erreur"]
    conn.execute("DELETE FROM impressions WHERE statut = 'erreur'")
    impression.imprimer_test(conn, "droit")
    impression.traiter_file(conn)
    # Débranchée : le travail 101 est bloqué dans Windows, aucune étiquette sortie.
    pilote.file = {100: {"etat": "imprime"}, 101: {"etat": "bloque", "pages": 0, "message": "hors ligne"}}
    pilote.pret = False
    impression.traiter_file(conn)
    assert pilote.supprimes == [101]                  # retiré de la file Windows
    assert statuts(conn) == ["imprimee", "en_attente"]
    assert "renvoi automatique" in conn.execute("SELECT erreur FROM impressions WHERE statut = 'en_attente'").fetchone()[0]
    impression.traiter_file(conn)                     # toujours débranchée : rien n'est envoyé
    assert len(pilote.envois) == 2
    pilote.pret = True                                # rebranchée : l'étiquette repart seule
    impression.traiter_file(conn)
    assert statuts(conn) == ["imprimee", "envoyee"] and len(pilote.envois) == 3
    pilote.file.clear()                               # sortie de la DYMO
    impression.traiter_file(conn)
    assert statuts(conn) == ["imprimee", "imprimee"] and len(pilote.envois) == 3


def test_controle_de_fabrication_de_l_exe(pilote, tmp_path, monkeypatch):
    """Le même contrôle que sur le serveur de fabrication, ici avec le faux pilote."""
    pilote.sortie_auto = True
    resultat = impression.controle_file("DYMO LabelWriter 450 Twin Turbo")
    assert resultat["ok"], resultat
    assert [x["statut"] for x in resultat["lignes"]] == ["imprimee"] * 3
    assert [(x["code"], x["rouleau"]) for x in resultat["lignes"]] == [
        ("TEST-A", "gauche"), ("TEST-B", "gauche"), ("TEST-DROIT", "droit")]
    assert [e["pages"] for e in pilote.envois] == [1, 1]   # la paire tient sur une seule rangée
