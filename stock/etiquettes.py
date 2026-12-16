"""Contenu et mise en page des étiquettes.

Deux sorties pour la même étiquette :
  * ZPL : langage des imprimantes Zebra (et des modèles compatibles ZPL).
    L'imprimante dessine elle-même le QR code et le code-barres.
  * HTML/SVG : aperçu à l'écran et impression par le navigateur, pour
    n'importe quelle imprimante d'étiquettes installée sous Windows.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field

import barcode
import segno

from . import services

MODULES_QR = 21  # nos codes (≤ 12 caractères) tiennent dans un QR version 1
MARQUE_DEMO = "DÉMO"  # en tête de toute étiquette de la base de démonstration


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


def _ligne_modele(attrs: dict, avec_annee: bool = True) -> str:
    morceaux = [attrs.get("famille"), f'{attrs["pouces"]:g}"' if attrs.get("pouces") else None, attrs.get("reference")]
    if avec_annee and attrs.get("annee"):
        morceaux.append(str(attrs["annee"]))
    return " ".join(str(m) for m in morceaux if m)


def etiquette_pour(conn, code: str) -> Etiquette | None:
    """Le code imprimé ne contient que l'identifiant ; le texte autour aide à la lecture humaine.
    Base de démonstration : « DÉMO » en tête de chaque étiquette, pour ne jamais la confondre avec le vrai stock."""
    e = _etiquette_pour(conn, code)
    if e is not None:
        from . import demo
        if demo.est_demo(conn):
            e.titre = f"{MARQUE_DEMO} · {e.titre}"
    return e


def _etiquette_pour(conn, code: str) -> Etiquette | None:
    if code.upper().startswith("TEST"):
        return etiquette_test(code.upper())
    trouve = services.resoudre(conn, code)
    if not trouve:
        return None
    code = trouve["code"]
    if trouve["type"] == "piece":
        from . import produits
        p = services.piece_par_code(conn, code)
        attrs = produits.lire_attributs(p)
        lignes = []
        modele = _ligne_modele(attrs, avec_annee=p["categorie_code"] in ("CM", "SSD", "RAM")) or (p["modele"] or "")
        if modele:
            lignes.append(_court(modele, 44))
        details = []
        if p["categorie_code"] == "CM":
            details += [attrs.get("processeur"), f"{attrs['ram']} Go" if attrs.get("ram") and attrs.get("ram_soudee") else None,
                        f"{attrs['ssd']} Go" if attrs.get("ssd") and attrs.get("ssd_soude") else None]
        elif p["categorie_code"] == "SSD" and attrs.get("ssd"):
            details.append(f"{attrs['ssd']} Go")
        elif p["categorie_code"] == "RAM" and attrs.get("ram"):
            details.append(f"{attrs['ram']} Go")
        if attrs.get("couleur") and p["categorie_code"] in ("ECR", "TC", "COQ", "TRK", "CHA"):
            details.append(attrs["couleur"])
        if attrs.get("clavier") and p["categorie_code"] in ("CLA", "TC"):
            details.append(attrs["clavier"].split(" ")[0])
        if details:
            lignes.append(_court(" · ".join(d for d in details if d), 44))
        etat = f"Grade {p['grade']}" if p["grade"] and p["grade"] != "HS" else ("HS pour pièces" if p["grade"] == "HS" else "")
        if p["origine"] == "apple":
            etat += " · ORIGINAL"
        if p["dommage"]:
            etat += " · défaut"
        if p["statut"] == "integree" and p["parent_code_piece"]:
            etat += f" · dans {p['parent_code_piece']}"
        if etat.strip(" ·"):
            lignes.append(etat.strip(" ·"))
        lignes.append(f"{p['mac_code']} · {p['lot_code']}")
        return Etiquette(code, p["categorie"], lignes)
    if trouve["type"] == "produit":
        from . import produits
        pr = produits.produit_par_code(conn, code)
        return Etiquette(code, pr["categorie"], [_court(pr["libelle"], 60)])
    if trouve["type"] == "bac":
        b = services.bac_par_code(conn, code)
        lignes = ["Bac de rangement"]
        if b["emplacement"]:
            lignes.append(_court(b["emplacement"]) + (f" · zone {b['zone']}" if b["zone"] else ""))
        return Etiquette(code, b["categorie"] or "Toutes pièces", lignes)
    if trouve["type"] == "mac":
        m = services.mac_par_code(conn, code)
        lignes = [_court(m["modele"] or m["reference"] or "Modèle à préciser", 44)]
        if m["couleur"]:
            lignes.append(m["couleur"])
        lignes.append(f"S/N {m['numero_serie']}" if m["numero_serie"] else "S/N non renseigné")
        lignes.append(f"Lot {m['lot_code']}")
        return Etiquette(code, "MacBook", lignes)
    if trouve["type"] == "lot":
        lot = services.lot_par_code(conn, code)
        return Etiquette(code, "PALETTE", [_court(lot["fournisseur"]), f"Reçu le {services.date_fr(lot['date_reception'])}"])
    return None


def etiquette_test(code: str = "TEST") -> Etiquette:
    rouleau = {"TEST-GAUCHE": "Rouleau gauche", "TEST-DROIT": "Rouleau droit"}.get(code, "Étiquette de test")
    return Etiquette("P-000245", "Écran complet", ["MacBook Air 13\" A1466", "Argent · Grade A", f"TEST — {rouleau}"])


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


# --------------------------------------------------------------------------
# Image (imprimantes à pilote Windows : DYMO LabelWriter…)
# --------------------------------------------------------------------------

def _police(nom: str, taille: int):
    from PIL import ImageFont
    from .config import dossier_ressources
    for chemin in (dossier_ressources() / "static" / "polices" / nom,):
        try:
            return ImageFont.truetype(str(chemin), max(6, taille))
        except OSError:
            pass
    for secours in ("arialbd.ttf" if "Bold" in nom else "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(secours, max(6, taille))
        except OSError:
            continue
    return ImageFont.load_default()


def _ajuster(draw, texte: str, police_nom: str, taille: int, largeur: int, mini: int = 8):
    """Plus grande police (≤ taille, ≥ mini) pour que le texte tienne dans la largeur."""
    while taille > mini:
        police = _police(police_nom, taille)
        if draw.textlength(texte, font=police) <= largeur:
            return police
        taille -= 2
    return _police(police_nom, mini)


def _couper_px(draw, texte: str, police, largeur: int) -> str:
    if draw.textlength(texte, font=police) <= largeur:
        return texte
    while texte and draw.textlength(texte + "…", font=police) > largeur:
        texte = texte[:-1]
    return texte.rstrip() + "…"


def _dessiner_qr(draw, code: str, x: int, y: int, cote: int) -> int:
    """QR à modules entiers (net, sans flou) ; renvoie le côté réellement dessiné."""
    qr = segno.make(code, error="m", micro=False)
    matrice = [list(r) for r in qr.matrix]
    n = len(matrice)
    module = max(1, cote // n)
    reel = module * n
    x += (cote - reel) // 2
    y += (cote - reel) // 2
    for i, rang in enumerate(matrice):
        for j, v in enumerate(rang):
            if v:
                draw.rectangle([x + j * module, y + i * module, x + (j + 1) * module - 1, y + (i + 1) * module - 1], fill=0)
    return reel


def _dessiner_code128(draw, code: str, x: int, y: int, largeur: int, hauteur: int, module_min: int) -> bool:
    modules = barcode.get("code128", code).build()[0]
    n = len(modules)
    module = largeur // (n + 12)
    if module < module_min:
        return False
    x += (largeur - module * n) // 2
    for i, v in enumerate(modules):
        if v == "1":
            draw.rectangle([x + i * module, y, x + (i + 1) * module - 1, y + hauteur - 1], fill=0)
    return True


def image(e: Etiquette, largeur_px: int, hauteur_px: int, dpi: int = 300, mode: str = "qr", avec_nom: bool = True):
    """Étiquette en noir et blanc pur, à la taille exacte de la page de l'imprimante.

    Mode qr : QR à gauche, identifiant en clair dessous, nom de la pièce à droite.
    Mode code128 : code-barres sur toute la largeur, identifiant dessous.
    Mode qr_code128 : QR + identifiant à gauche, nom et code-barres à droite.
    """
    from PIL import Image, ImageDraw

    paysage = largeur_px >= hauteur_px
    L, H = (largeur_px, hauteur_px) if paysage else (hauteur_px, largeur_px)
    img = Image.new("1", (L, H), 1)
    d = ImageDraw.Draw(img)
    mm = dpi / 25.4
    m = max(4, round(1.2 * mm))
    module_min = max(2, round(0.25 * mm))  # barres d'au moins 0,25 mm pour le lecteur du Zebra
    gros = "JetBrainsMono-ExtraBold.ttf"
    lignes = [e.titre] + list(e.lignes) if avec_nom else []
    if not avec_nom and e.titre.startswith(MARQUE_DEMO):
        lignes = [MARQUE_DEMO]  # même sans le nom de la pièce, une étiquette de démonstration le dit

    if mode == "code128":
        y = m
        if lignes:
            police = _ajuster(d, lignes[0], "DejaVuSans-Bold.ttf", int(H * 0.13), L - 2 * m)
            d.text((L // 2, y), _couper_px(d, lignes[0], police, L - 2 * m), font=police, fill=0, anchor="ma")
            y += int(H * 0.15)
        h_id = int(H * 0.17)
        reste_bas = int(H * 0.12) if len(lignes) > 1 else 0
        h_barres = H - y - h_id - reste_bas - 2 * m
        if not _dessiner_code128(d, e.code, m, y, L - 2 * m, max(10, h_barres), module_min):
            mode = "qr"
            img = Image.new("1", (L, H), 1)
            d = ImageDraw.Draw(img)
        else:
            y += h_barres + m // 2
            police = _ajuster(d, e.code, gros, h_id, L - 2 * m)
            d.text((L // 2, y), e.code, font=police, fill=0, anchor="ma")
            y += h_id
            if len(lignes) > 1:
                police = _ajuster(d, lignes[1], "DejaVuSans.ttf", int(H * 0.1), L - 2 * m)
                d.text((L // 2, y), _couper_px(d, lignes[1], police, L - 2 * m), font=police, fill=0, anchor="ma")
            return img if paysage else img.rotate(90, expand=True)

    # QR + identifiant en clair dessous
    h_id = max(int(H * 0.15), round(2.6 * mm))
    cote = H - 2 * m - h_id
    seul = not lignes
    colonne = min(cote, int(L * 0.36)) if not seul else L - 2 * m
    cote = min(cote, colonne)
    x_qr = m + (colonne - cote) // 2 if not seul else (L - cote) // 2
    y_qr = max(m, (H - cote - h_id - max(2, m // 3)) // 2)  # bloc QR + identifiant centré en hauteur
    reel = _dessiner_qr(d, e.code, x_qr, y_qr, cote)
    police = _ajuster(d, e.code, gros, h_id, (colonne if not seul else L - 2 * m))
    centre_x = (m + colonne // 2) if not seul else L // 2
    d.text((centre_x, y_qr + (cote + reel) // 2 + max(2, m // 3)), e.code, font=police, fill=0, anchor="ma")
    if seul:
        return img if paysage else img.rotate(90, expand=True)

    x = m + colonne + round(1.5 * mm)
    largeur = L - x - m
    y = m
    bas = H - m
    if mode == "qr_code128":
        h_barres = int(H * 0.26)
        if _dessiner_code128(d, e.code, x, bas - h_barres, largeur, h_barres, module_min):
            bas -= h_barres + m // 2
    tailles = [int(H * 0.13)] + [int(H * 0.095)] * (len(lignes) - 1)
    for i, (texte, taille) in enumerate(zip(lignes, tailles)):
        nom_police = "DejaVuSans-Bold.ttf" if i == 0 else "DejaVuSans.ttf"
        if y + taille > bas:
            break
        police = _ajuster(d, texte, nom_police, taille, largeur, mini=max(8, int(taille * 0.72)))
        d.text((x, y), _couper_px(d, texte, police, largeur), font=police, fill=0)
        y += int(taille * 1.25)
    return img if paysage else img.rotate(90, expand=True)


def png(e: Etiquette, largeur_mm: float, hauteur_mm: float, mode: str, avec_nom: bool = True, dpi: int = 300) -> bytes:
    """Aperçu : exactement l'image envoyée à l'imprimante."""
    img = image(e, round(largeur_mm / 25.4 * dpi), round(hauteur_mm / 25.4 * dpi), dpi, mode, avec_nom)
    sortie = io.BytesIO()
    img.save(sortie, format="PNG", dpi=(dpi, dpi))
    return sortie.getvalue()
