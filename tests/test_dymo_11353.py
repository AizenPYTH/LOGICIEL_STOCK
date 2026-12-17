"""DYMO LabelWriter 450 Twin Turbo + étiquettes 11353 (13 × 25 mm, deux par rangée), rouleau gauche uniquement.

Le dessin est vérifié pixel par pixel et chaque QR est réellement décodé (zxing-cpp) : il doit donner
l'identifiant de SA pièce. Le vrai pilote et la vraie DYMO ne sont pas là : les essais sur la machine
restent à faire (README, procédure de test) et ne sont jamais déclarés réussis ici.
"""

import sqlite3

import pytest

from stock import atelier, dymo, etiquettes, impression, migrations, services
from test_atelier_v2 import lot_vide
from test_impression_dymo import FauxPilote, statuts

zxingcpp = pytest.importorskip("zxingcpp")

DPI = 300
MM = DPI / 25.4


def _decoder(img) -> list[str]:
    return [r.text for r in zxingcpp.read_barcodes(img.convert("L"))]


def _pieces(conn, n):
    """n pièces réelles d'un Mac démonté (pas d'identifiants inventés)."""
    lot = lot_vide(conn)
    m = services.mac_par_code(conn, services.creer_mac(conn, "Ali", lot, None, None, "A1466", "Argent", None, "A"))
    plan = atelier.plan_demontage(conn, m)
    decisions = {l["id"]: {"decision": "vente" if i < n else "non_recupere", "grade": "A", "origine": "inconnue"}
                 for i, l in enumerate(l for l in plan if not l["parent"])}
    decisions.update({l["id"]: {"decision": "non_recupere"} for l in plan if l["parent"]})
    atelier.appliquer_demontage(conn, "Ali", m, decisions, imprimer=False)
    conn.commit()
    return [r[0] for r in conn.execute("SELECT code FROM pieces WHERE mac_id = ? ORDER BY id", (m["id"],))]


@pytest.fixture
def pilote_11353(monkeypatch, conn):
    """Faux pilote dont la page fait exactement une rangée 11353 (26 × 25 mm à 300 dpi)."""
    faux = FauxPilote(taille=(round(26 * MM), round(25 * MM)))
    monkeypatch.setattr(dymo, "disponible", lambda: True)
    monkeypatch.setattr(dymo, "trouver", lambda nom: "DYMO LabelWriter 450 Twin Turbo")
    monkeypatch.setattr(dymo, "etat", lambda nom: {"pret": True, "message": "prête", "travaux": 0})
    monkeypatch.setattr(dymo, "imprimer", faux.imprimer)
    monkeypatch.setattr(dymo, "suivre", faux.suivre)
    monkeypatch.setattr(dymo, "supprimer_travail", lambda nom, t: faux.supprimes.append(t))
    monkeypatch.setattr(impression, "reveiller", lambda: None)
    services.enregistrer_parametres(conn, {"imprimante_mode": "dymo"})
    conn.commit()
    return faux


# --------------------------------------------------------------------------
# Réglages
# --------------------------------------------------------------------------

def test_reglages_par_defaut_11353_rouleau_gauche(conn):
    p = services.parametres(conn)
    assert impression.gauche_seul(p)
    r = impression.reglages_rouleau(p, "gauche")
    assert (r["par_rangee"], r["largeur_mm"], r["hauteur_mm"], r["espace_mm"]) == (2, 13.0, 25.0, 0.0)
    assert impression.rouleau_pour(p, "P-000001") == impression.rouleau_pour(p, "BAC-01") == "gauche"


def test_migration_garde_des_dimensions_reglees_a_la_main(tmp_path):
    conn = sqlite3.connect(tmp_path / "v6.db")
    conn.execute("CREATE TABLE parametres (cle TEXT PRIMARY KEY, valeur TEXT)")
    conn.execute("INSERT INTO parametres VALUES ('dymo_gauche_largeur_mm', '62'), ('dymo_gauche_hauteur_mm', '29')")
    migrations._v7(conn)
    p = dict(conn.execute("SELECT cle, valeur FROM parametres"))
    assert (p["dymo_gauche_largeur_mm"], p["dymo_gauche_hauteur_mm"]) == ("62", "29")
    assert p["dymo_rouleaux"] == "gauche" and p["dymo_gauche_par_rangee"] == "2"
    conn.execute("UPDATE parametres SET valeur = '57' WHERE cle = 'dymo_gauche_largeur_mm'")
    conn.execute("UPDATE parametres SET valeur = '32' WHERE cle = 'dymo_gauche_hauteur_mm'")
    migrations._v7(conn)  # réglages d'origine : passent au format 11353
    p = dict(conn.execute("SELECT cle, valeur FROM parametres"))
    assert (p["dymo_gauche_largeur_mm"], p["dymo_gauche_hauteur_mm"]) == ("13", "25")


# --------------------------------------------------------------------------
# Mise en page : dimensions exactes, deux zones indépendantes
# --------------------------------------------------------------------------

def test_zones_aux_dimensions_exactes_sans_chevauchement():
    r = etiquettes.Rangee()
    L, H = round(26 * MM), round(25 * MM)
    zones = etiquettes.zones_rangee(r, L, H, DPI)
    assert len(zones) == 2
    for x, y, zl, zh in zones:
        assert abs(zl / MM - 13) < 0.1 and abs(zh / MM - 25) < 0.1        # 13 × 25 mm, jamais étiré
        assert 0 <= x and x + zl <= L and 0 <= y and y + zh <= H          # aucun débordement
    (x1, _, l1, _), (x2, _, _, _) = zones
    assert x1 + l1 <= x2                                                   # aucun chevauchement
    # Espace et décalage d'étalonnage : appliqués au dixième de millimètre près
    r = etiquettes.Rangee(espace_mm=2, decalage_x_mm=0.5)
    (a, _, la, _), (b, _, _, _) = etiquettes.zones_rangee(r, round(28 * MM), H, DPI)
    assert abs((b - a - la) / MM - 2) < 0.1
    # Page couchée (pilote en sens inverse) : les zones suivent
    zones = etiquettes.zones_rangee(etiquettes.Rangee(disposition="verticale"), H, L, DPI)
    assert zones[0][1] + zones[0][3] <= zones[1][1]


def test_deux_qr_differents_chacun_dans_sa_zone_et_qui_renvoient_a_sa_piece(conn):
    codes = _pieces(conn, 2)
    e = [etiquettes.etiquette_pour(conn, c) for c in codes]
    L, H = round(26 * MM), round(25 * MM)
    r = etiquettes.Rangee()
    page = etiquettes.image_rangee(e, r, L, H, DPI)
    for code, (x, y, zl, zh) in zip(codes, etiquettes.zones_rangee(r, L, H, DPI)):
        zone = page.crop((x, y, x + zl, y + zh))
        lu = _decoder(zone)
        assert lu == [code]                                          # un QR par zone, le bon
        assert services.resoudre(conn, lu[0])["code"] == code          # le scan ouvre SA pièce
    assert sorted(_decoder(page)) == sorted(codes)


def test_qr_assez_grand_pour_le_zebra():
    e = etiquettes.Etiquette("P-000245", "Ventilateur", ["MacBook Pro A1707", "Grade A", "MAC-012 · LOT-003"])
    petite = etiquettes.image_petite(e, round(13 * MM), round(25 * MM), DPI)
    noirs = [(x, y) for y in range(int(petite.height * 0.6)) for x in range(petite.width) if not petite.getpixel((x, y))]
    cote = (max(x for x, _ in noirs) - min(x for x, _ in noirs) + 1) / MM
    assert cote >= 10                    # ≥ 10 mm de côté : modules d'environ 0,5 mm
    assert _decoder(petite) == ["P-000245"]


def test_nom_de_la_piece_imprime_sous_le_qr():
    """Sur les 7 étiquettes d'un Mac, on sait laquelle va sur le ventilateur, laquelle sur le trackpad."""
    from PIL import ImageChops
    vide = etiquettes.image_petite(etiquettes.Etiquette("P-000245", "", []), round(13 * MM), round(25 * MM), DPI)
    avec = etiquettes.image_petite(etiquettes.Etiquette("P-000245", "Ventilateur", []), round(13 * MM), round(25 * MM), DPI)
    assert ImageChops.difference(vide.convert("L"), avec.convert("L")).getbbox()  # le nom est bien dessiné
    lignes = etiquettes._lignes_courtes(etiquettes.Etiquette("P-1", "Trackpad", ["MacBook Pro 13\" A1708", "Grade B",
                                                                                  "MAC-012 · LOT-003"]), True)
    assert lignes == ["Trackpad", "A1708 Gr.B", "MAC-012"]


def test_jamais_le_meme_identifiant_sur_les_deux_etiquettes():
    e = etiquettes.Etiquette("P-000245", "Écran", [])
    with pytest.raises(ValueError, match="deux fois"):
        etiquettes.image_rangee([e, e], etiquettes.Rangee(), 307, 295, DPI)


def test_nombre_impair_derniere_place_blanche():
    a, b, c = (etiquettes.Etiquette(f"P-00000{i}", "Pièce", []) for i in (1, 2, 3))
    pages = impression.pages_en_rangees([a, b, c], 2)
    assert pages == [[a, b], [c, None]]
    r = etiquettes.Rangee()
    page = etiquettes.image_rangee(pages[1], r, round(26 * MM), round(25 * MM), DPI)
    x, y, zl, zh = etiquettes.zones_rangee(r, page.width, page.height, DPI)[1]
    assert page.crop((x, y, x + zl, y + zh)).getbbox() is None or \
        page.crop((x, y, x + zl, y + zh)).convert("L").getextrema() == (255, 255)   # rien d'imprimé
    assert _decoder(page) == ["P-000003"]


# --------------------------------------------------------------------------
# File d'impression : 2 par 2, rouleau gauche uniquement
# --------------------------------------------------------------------------

def test_file_remplit_les_rangees_deux_par_deux(conn, pilote_11353):
    codes = _pieces(conn, 5)
    assert impression.mettre_en_file(conn, codes, origine="manuel") == 5
    conn.commit()
    impression.traiter_file(conn)
    envoi = pilote_11353.envois[0]
    assert envoi["pages"] == 3 and envoi["rouleau"] == "gauche"
    assert envoi["strict"] is True and envoi["format_auto"] == "11353"
    lus = [sorted(_decoder(img)) for img in envoi["images"]]
    assert lus == [sorted(codes[0:2]), sorted(codes[2:4]), [codes[4]]]   # dans l'ordre, la 6e place reste vide
    assert statuts(conn) == ["envoyee"] * 5


def test_jamais_le_rouleau_droit(conn, pilote_11353):
    codes = _pieces(conn, 2)
    # Étiquette mise en file pour le droit avant le réglage : elle part quand même à gauche
    conn.execute("INSERT INTO impressions (code, rouleau, statut, origine, cree_le) VALUES (?, 'droit', 'en_attente', 'manuel', '')",
                 (codes[0],))
    impression.mettre_en_file(conn, [codes[1]], origine="manuel", rouleau="droit")
    conn.commit()
    assert {r[0] for r in conn.execute("SELECT rouleau FROM impressions WHERE code = ?", (codes[1],))} == {"gauche"}
    impression.traiter_file(conn)
    assert [e["rouleau"] for e in pilote_11353.envois] == ["gauche"]
    with pytest.raises(impression.ErreurImpression, match="rouleau droit"):
        impression.imprimer_test(conn, "droit")


def test_pilote_choisit_le_rouleau_gauche_par_son_nom():
    noms, codes = ["Auto Select", "Left Roll", "Right Roll"], [7, 15, 16]
    assert dymo._choisir_bac(noms, codes, "gauche") == 15
    assert dymo._choisir_bac(["Both Rolls (Auto)", "Rouleau gauche", "Rouleau droit"], [1, 2, 3], "gauche") == 2
    # Pas de rouleau gauche reconnu : aucun choix au hasard (l'impression stricte s'arrête)
    assert dymo._choisir_bac(["Automatic", "Tray"], [1, 2], "gauche") is None
    assert dymo._choisir_bac(["Right Roll", "Auto"], [1, 2], "gauche") is None
    assert dymo.choisir_format(["11354 Multi-Purpose", "11353 Multi-Purpose"], None, "11353") == "11353 Multi-Purpose"
    assert dymo.choisir_format(["11354 Multi-Purpose"], None, "11353") is None


def test_rangee_bloquee_deux_etiquettes_par_page_sortie(conn, pilote_11353):
    codes = _pieces(conn, 4)
    impression.mettre_en_file(conn, codes, origine="manuel")
    conn.commit()
    impression.traiter_file(conn)
    pilote_11353.file[100] = {"etat": "bloque", "pages": 1, "message": "hors ligne"}
    impression._suivre_travaux(conn, services.parametres(conn))
    assert statuts(conn) == ["imprimee", "imprimee", "en_attente", "en_attente"]


def test_impression_de_test_deux_qr_differents(conn, pilote_11353):
    impression.imprimer_test(conn, "gauche")       # base vide : TEST-A et TEST-B
    conn.commit()
    assert [r[0] for r in conn.execute("SELECT code FROM impressions ORDER BY id")] == ["TEST-A", "TEST-B"]
    impression.traiter_file(conn)
    assert sorted(_decoder(pilote_11353.envois[0]["images"][0])) == ["TEST-A", "TEST-B"]
    codes = _pieces(conn, 3)                       # avec des pièces : les deux dernières, scannables
    assert impression.codes_test_paire(conn) == codes[1:]


def test_page_parametres_et_apercu(client, conn):
    page = client.get("/parametres").get_data(as_text=True)
    assert "DYMO 11353" in page and "Rouleau gauche uniquement" in page
    r = client.get("/etiquettes/rangee.png")
    assert r.status_code == 200
    from io import BytesIO

    from PIL import Image
    img = Image.open(BytesIO(r.data))
    assert abs(img.width / MM - 26) < 0.1 and abs(img.height / MM - 25) < 0.1
    assert sorted(_decoder(img)) == ["TEST-A", "TEST-B"]
