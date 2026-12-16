"""Contenu et mise en page des étiquettes.

Deux sorties pour la même étiquette :
  * ZPL : langage des imprimantes Zebra (et des modèles compatibles ZPL).
    L'imprimante dessine elle-même le QR code et le code-barres.
  * HTML/SVG : aperçu à l'écran et impression par le navigateur, pour
    n'importe quelle imprimante d'étiquettes installée sous Windows.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import barcode
import segno

from . import services

MODULES_QR = 21  # nos codes (≤ 12 caractères) tiennent dans un QR version 1


@dataclass
class Etiquette:
    code: str                      # contenu du QR / code-barres
    titre: str                     # ex. « Écran »
    lignes: list[str] = field(default_factory=list)


@dataclass
class Format:
    largeur_mm: float = 50
    hauteur_mm: float = 25
    dpi: int = 203
    code: str = "qr"               # qr | code128 | qr_code128
    decalage_x: int = 0
    decalage_y: int = 0

    @classmethod
    def depuis_parametres(cls, p: dict) -> "Format":
        def nombre(cle, defaut, type_=float):
            try:
                return type_(str(p.get(cle, defaut)).replace(",", "."))
            except ValueError:
                return defaut
        return cls(
            largeur_mm=max(15.0, nombre("etiquette_largeur_mm", 50)),
            hauteur_mm=max(10.0, nombre("etiquette_hauteur_mm", 25)),
            dpi=int(nombre("etiquette_dpi", 203, int)) if p.get("etiquette_dpi") in ("203", "300", "600") else 203,
            code=p.get("etiquette_code") if p.get("etiquette_code") in ("qr", "code128", "qr_code128") else "qr",
            decalage_x=int(nombre("etiquette_decalage_x", 0, int)),
            decalage_y=int(nombre("etiquette_decalage_y", 0, int)),
        )

    @property
    def points_par_mm(self) -> float:
        return self.dpi / 25.4


# --------------------------------------------------------------------------
# Contenu
# --------------------------------------------------------------------------

def _court(texte, n=40):
    texte = (texte or "").strip()
    return texte if len(texte) <= n else texte[:n].rstrip()


def etiquette_pour(conn, code: str) -> Etiquette | None:
    trouve = services.resoudre(conn, code)
    if not trouve:
        return None
    code = trouve["code"]
    if trouve["type"] == "piece":
        p = services.piece_par_code(conn, code)
        test = {"ok": "Testé OK", "defectueux": "DÉFECTUEUX", "non_teste": "Non testé"}[p["test_avant_demontage"]]
        if p["dommage"]:
            test += " + abîmé"
        lignes = [f"{p['mac_code']} • {p['lot_code']}", test]
        if p["modele"] or p["description"]:
            lignes.append(_court(p["description"] or p["modele"]))
        return Etiquette(code, p["categorie"], lignes)
    if trouve["type"] == "bac":
        b = services.bac_par_code(conn, code)
        return Etiquette(code, b["categorie"] or "Toutes catégories", ["Bac de rangement"])
    if trouve["type"] == "mac":
        m = services.mac_par_code(conn, code)
        lignes = [f"S/N {m['numero_serie']}" if m["numero_serie"] else "S/N non renseigné", f"Lot {m['lot_code']}"]
        if m["modele"]:
            lignes.append(_court(m["modele"]))
        return Etiquette(code, "MAC", lignes)
    if trouve["type"] == "lot":
        l = services.lot_par_code(conn, code)
        return Etiquette(code, "PALETTE", [_court(l["fournisseur"]), f"Reçu le {services.date_fr(l['date_reception'])}"])
    return None


def etiquette_test() -> Etiquette:
    return Etiquette("P-000125", "Écran", ["MAC-045 • LOT-001", "Testé OK", "Étiquette de test"])


# --------------------------------------------------------------------------
# Mise en page commune (en points d'impression)
# --------------------------------------------------------------------------

def _modules_code128_zpl(texte: str) -> int:
    # Sans indication de sous-ensemble, l'imprimante code en Code 128 B :
    # départ + 1 symbole par caractère + contrôle (11 modules chacun) + arrêt (13).
    return 11 * (len(texte) + 2) + 13


@dataclass
class _Plan:
    largeur: int
    hauteur: int
    marge: int
    qr: tuple[int, int, int] | None = None              # x, y, taille d'un module
    barres: tuple[int, int, int, int] | None = None      # x, y, largeur module, hauteur
    code: tuple[int, int, int, int] | None = None        # x, y, hauteur police, largeur zone
    lignes: list[tuple[int, int, int, int, str]] = field(default_factory=list)  # x, y, h, largeur, texte
    titre: tuple[int, int, int, int, str] | None = None


def _hauteur_pour_largeur(texte: str, largeur: int, maxi: int) -> int:
    # Police 0 des Zebra : un caractère fait environ 0,6 × sa hauteur.
    return max(12, min(maxi, int(largeur / (max(1, len(texte)) * 0.62))))


def _couper(texte: str, largeur: int, hauteur: int) -> str:
    n = max(3, int(largeur / (hauteur * 0.55)))
    return texte if len(texte) <= n else texte[:n].rstrip()


def planifier(e: Etiquette, f: Format) -> _Plan:
    ppm = f.points_par_mm
    L, H = round(f.largeur_mm * ppm), round(f.hauteur_mm * ppm)
    m = max(6, round(1.5 * ppm))
    plan = _Plan(L, H, m)
    module_min = max(1, math.ceil(0.25 * ppm))  # barres d'au moins 0,25 mm

    mode = f.code
    if mode == "code128":
        modules = _modules_code128_zpl(e.code)
        mw = (L - 2 * m) // (modules + 20)
        if mw >= 1:
            mw = min(mw, 4)
            bh = int(H * 0.42)
            x = (L - modules * mw) // 2
            plan.barres = (x, m, mw, bh)
            y = m + bh + max(4, int(H * 0.03))
            hc = _hauteur_pour_largeur(e.code, L - 2 * m, int(H * 0.18))
            plan.code = (m, y, hc, L - 2 * m)
            y += hc + 4
            hl = max(14, int(H * 0.1))
            texte = " • ".join([e.titre] + e.lignes[:1])
            if y + hl <= H - m // 2:
                plan.lignes.append((m, y, hl, L - 2 * m, _couper(texte, L - 2 * m, hl)))
            return plan
        mode = "qr"  # trop étroit pour un code-barres : on revient au QR

    # QR à gauche, texte à droite. Le QR garde au moins 2 modules de blanc
    # autour de lui (zone de silence) pour être lu facilement.
    cote_max = min(H - 2 * m, int(L * 0.40))
    taille = max(1, min(10, cote_max // MODULES_QR))
    cote = taille * MODULES_QR
    qx = max(m, 2 * taille)
    qy = max(0, (H - cote) // 2)
    plan.qr = (qx, qy, taille)
    x = qx + cote + max(6, round(1.5 * ppm))
    lz = L - x - m
    y = m
    hc = _hauteur_pour_largeur(e.code, lz, int(H * 0.22))
    plan.code = (x, y, hc, lz)
    y += hc + max(3, int(H * 0.03))
    ht = max(14, int(H * 0.13))
    plan.titre = (x, y, ht, lz, _couper(e.titre.upper(), lz, ht))
    y += ht + max(2, int(H * 0.02))

    reste = H - m // 2 - y
    if mode == "qr_code128":
        modules = _modules_code128_zpl(e.code)
        mw = lz // (modules + 10)
        bh = int(H * 0.22)
        if mw >= module_min and reste >= bh + 4:
            plan.barres = (x, H - m // 2 - bh, min(mw, 4), bh)
            reste -= bh + 4

    hl = max(14, int(H * 0.1))
    for ligne in e.lignes:
        if reste < hl:
            break
        plan.lignes.append((x, y, hl, lz, _couper(ligne, lz, hl)))
        y += hl + 3
        reste -= hl + 3
    return plan


# --------------------------------------------------------------------------
# ZPL
# --------------------------------------------------------------------------

def _zpl_texte(texte: str) -> str:
    # ^ et ~ sont des caractères de commande en ZPL.
    return texte.replace("^", " ").replace("~", " ").replace("\\", "/")


def zpl_une(e: Etiquette, f: Format) -> str:
    p = planifier(e, f)
    z = ["^XA", "^CI28", f"^PW{p.largeur}", f"^LL{p.hauteur}", f"^LH{f.decalage_x},{f.decalage_y}"]
    if p.qr:
        x, y, taille = p.qr
        # ^BQ ajoute une marge interne d'environ 10 points en haut : on compense.
        z.append(f"^FO{x},{max(0, y - 10)}^BQN,2,{taille}^FDMA,{_zpl_texte(e.code)}^FS")
    if p.barres:
        x, y, mw, bh = p.barres
        z.append(f"^FO{x},{y}^BY{mw},3,{bh}^BCN,{bh},N,N,N^FD{_zpl_texte(e.code)}^FS")
    if p.code:
        x, y, h, lz = p.code
        alignement = "C" if p.barres and not p.qr else "L"
        z.append(f"^FO{x},{y}^A0N,{h},{h}^FB{lz},1,0,{alignement},0^FD{_zpl_texte(e.code)}^FS")
    if p.titre:
        x, y, h, lz, t = p.titre
        z.append(f"^FO{x},{y}^A0N,{h},{h}^FB{lz},1,0,L,0^FD{_zpl_texte(t)}^FS")
    for x, y, h, lz, t in p.lignes:
        alignement = "C" if p.barres and not p.qr else "L"
        z.append(f"^FO{x},{y}^A0N,{h},{int(h * 0.9)}^FB{lz},1,0,{alignement},0^FD{_zpl_texte(t)}^FS")
    z.append("^PQ1")
    z.append("^XZ")
    return "\n".join(z)


def zpl(etiquettes: list[Etiquette], f: Format) -> str:
    return "\n".join(zpl_une(e, f) for e in etiquettes) + "\n"


# --------------------------------------------------------------------------
# HTML / SVG (aperçu et impression par le navigateur)
# --------------------------------------------------------------------------

def svg_qr(code: str) -> str:
    return segno.make(code, error="m", micro=False).svg_inline(border=0, omitsize=True)


def svg_code128(code: str) -> str:
    modules = barcode.get("code128", code).build()[0]
    rects, x, n = [], 0, len(modules)
    while x < n:
        if modules[x] == "1":
            debut = x
            while x < n and modules[x] == "1":
                x += 1
            rects.append(f'<rect x="{debut}" y="0" width="{x - debut}" height="1"/>')
        else:
            x += 1
    return (
        f'<svg viewBox="0 0 {n} 1" preserveAspectRatio="none" shape-rendering="crispEdges">'
        + "".join(rects) + "</svg>"
    )


def plan_mm(e: Etiquette, f: Format) -> dict:
    """La même mise en page que le ZPL, convertie en millimètres pour le CSS."""
    p = planifier(e, f)
    mm = lambda v: round(v / f.points_par_mm, 2)  # noqa: E731
    sortie = {"largeur": f.largeur_mm, "hauteur": f.hauteur_mm, "code": e.code}
    if p.qr:
        x, y, taille = p.qr
        sortie["qr"] = {"x": mm(x), "y": mm(y), "cote": mm(taille * MODULES_QR), "svg": svg_qr(e.code)}
    if p.barres:
        x, y, mw, bh = p.barres
        largeur = _modules_code128_zpl(e.code) * mw
        sortie["barres"] = {"x": mm(x), "y": mm(y), "largeur": mm(largeur), "hauteur": mm(bh), "svg": svg_code128(e.code)}
    centre = bool(p.barres and not p.qr)
    textes = []
    if p.code:
        x, y, h, lz = p.code
        textes.append({"x": mm(x), "y": mm(y), "h": mm(h), "l": mm(lz), "t": e.code, "gras": True, "centre": centre})
    if p.titre:
        x, y, h, lz, t = p.titre
        textes.append({"x": mm(x), "y": mm(y), "h": mm(h), "l": mm(lz), "t": t, "gras": True, "centre": False})
    for x, y, h, lz, t in p.lignes:
        textes.append({"x": mm(x), "y": mm(y), "h": mm(h), "l": mm(lz), "t": t, "gras": False, "centre": centre})
    sortie["textes"] = textes
    return sortie
