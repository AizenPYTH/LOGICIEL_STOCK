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
    bac: bool = False              # étiquette d'un bac : plus longue sur la MakeID (nom en gros)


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
    from .poste import ETIQUETTES_DISTANTES
    distante = ETIQUETTES_DISTANTES.get((code or "").upper())
    if distante is not None:   # poste connecté : étiquette préparée par le PC principal (données à jour)
        return distante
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
        etat = ("HS pour pièces" if p["grade"] == "HS" else
                f"Grade {p['grade']} pour pièces" if p["grade"] in ("N", "E", "X") else
                f"Grade {p['grade']}" if p["grade"] else "")
        if p["origine"] == "apple":
            etat += " · ORIGINAL"
        if p["dommage"]:
            etat += " · défaut"
        if p["statut"] == "integree" and p["parent_code_piece"]:
            etat += f" · dans {p['parent_code_piece']}"
        if etat.strip(" ·"):
            lignes.append(etat.strip(" ·"))
        lignes.append(f"{p['mac_code']} · {p['lot_code']}")
        if "numero" in p.keys() and p["numero"] and p["bac_code"]:
            # Pièce numérotée dans un carton : « R-01 17 » en gros, c'est aussi son SKU eBay.
            return Etiquette(code, f"{p['bac_code']} {p['numero']}", [f"{p['categorie']} · " + lignes[0]] + lignes[1:-1])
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
        return Etiquette(code, b["categorie"] or "Toutes pièces", lignes, bac=True)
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
        nom = lot["nom"] if "nom" in lot.keys() else None
        return Etiquette(code, _court(nom, 30) if nom else "PALETTE",
                         [_court(lot["fournisseur"]), f"Reçu le {services.date_fr(lot['date_reception'])}"])
    return None


CODES_TEST_PAIRE = ("TEST-A", "TEST-B")


def etiquette_test(code: str = "TEST") -> Etiquette:
    if code in CODES_TEST_PAIRE:
        # Test de la rangée de deux : deux QR différents, chacun avec son propre identifiant.
        zone = "gauche" if code == "TEST-A" else "droite"
        return Etiquette(code, f"Test {zone}", [f"Étiquette {zone} de la rangée"])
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


# --------------------------------------------------------------------------
# Petites étiquettes en rangée (DYMO 11353 : 13 × 25 mm, deux côte à côte)
# --------------------------------------------------------------------------

@dataclass
class Rangee:
    """Géométrie physique d'une rangée d'étiquettes sur le rouleau (en mm).

    disposition : « auto » (d'après la page du pilote), « horizontale » (zones côte à côte
    sur la largeur de la page) ou « verticale » (l'une au-dessus de l'autre sur la page).
    """
    par_rangee: int = 2
    largeur_mm: float = 13.0      # une étiquette, sur la largeur du rouleau
    hauteur_mm: float = 25.0      # une étiquette, dans le sens du défilement
    espace_mm: float = 0.0        # entre les deux étiquettes d'une rangée
    decalage_x_mm: float = 0.0
    decalage_y_mm: float = 0.0
    disposition: str = "auto"

    @property
    def largeur_totale_mm(self) -> float:
        return self.par_rangee * self.largeur_mm + (self.par_rangee - 1) * self.espace_mm


def zones_rangee(r: Rangee, largeur_px: int, hauteur_px: int, dpi: int) -> list[tuple[int, int, int, int]]:
    """Rectangles (x, y, largeur, hauteur) en pixels de chaque étiquette dans la page du pilote.

    Dimensions physiques exactes (jamais étirées) ; la rangée est centrée dans la page, puis décalée
    du réglage d'étalonnage. Les zones ne se chevauchent jamais.
    """
    mm = dpi / 25.4
    page_l, page_h = largeur_px / mm, hauteur_px / mm
    sens = r.disposition
    if sens not in ("horizontale", "verticale"):
        ecart_h = abs(page_l - r.largeur_totale_mm) + abs(page_h - r.hauteur_mm)
        ecart_v = abs(page_h - r.largeur_totale_mm) + abs(page_l - r.hauteur_mm)
        sens = "horizontale" if ecart_h <= ecart_v else "verticale"
    # Bords calculés en millimètres puis arrondis chacun au pixel : la somme des zones ne dépasse jamais la page
    long_page = page_l if sens == "horizontale" else page_h
    trav_page = page_h if sens == "horizontale" else page_l
    debut_mm = (long_page - r.largeur_totale_mm) / 2 + (r.decalage_x_mm if sens == "horizontale" else r.decalage_y_mm)
    haut_mm = (trav_page - r.hauteur_mm) / 2 + (r.decalage_y_mm if sens == "horizontale" else r.decalage_x_mm)
    limite_long = largeur_px if sens == "horizontale" else hauteur_px
    limite_trav = hauteur_px if sens == "horizontale" else largeur_px
    a0, a1 = max(0, round(haut_mm * mm)), min(limite_trav, round((haut_mm + r.hauteur_mm) * mm))
    zones = []
    for i in range(r.par_rangee):
        g = debut_mm + i * (r.largeur_mm + r.espace_mm)
        b0, b1 = max(0, round(g * mm)), min(limite_long, round((g + r.largeur_mm) * mm))
        if sens == "horizontale":
            zones.append((b0, a0, max(0, b1 - b0), max(0, a1 - a0)))
        else:  # étiquette couchée dans la page : largeur et hauteur échangées
            zones.append((a0, b0, max(0, a1 - a0), max(0, b1 - b0)))
    return zones


def _lignes_courtes(e: Etiquette, avec_nom: bool) -> list[str]:
    """Texte d'une petite étiquette : le nom, puis « A1466 · Grade A » et le Mac d'origine (ce qui tient)."""
    import re
    if not avec_nom:
        return [MARQUE_DEMO] if e.titre.startswith(MARQUE_DEMO) else []
    texte = " ".join(e.lignes)
    reference = re.search(r"\bA\d{4}\b", texte)
    grade = re.search(r"\bGrade [ABC]\b|\bHS\b", texte)
    mac = re.search(r"\bMAC-\d+\b", texte)
    note = grade.group(0).replace("Grade ", "Gr.") if grade else None
    resume = " ".join(x for x in (reference.group(0) if reference else None, note) if x)
    lignes = [e.titre] + ([resume] if resume else []) + ([mac.group(0)] if mac else [])
    return lignes if len(lignes) > 1 else [e.titre] + list(e.lignes)


def _couper_lignes(d, texte: str, police, largeur: int, maxi: int) -> list[str]:
    """Coupe un texte en au plus « maxi » lignes qui tiennent dans la largeur (mots entiers si possible)."""
    mots, lignes, courante = texte.split(), [], ""
    for mot in mots:
        essai = f"{courante} {mot}".strip()
        if d.textlength(essai, font=police) <= largeur:
            courante = essai
            continue
        if courante:
            lignes.append(courante)
        courante = mot
        if len(lignes) == maxi:
            break
    if courante and len(lignes) < maxi:
        lignes.append(courante)
    if len(lignes) == maxi and " ".join(lignes) != " ".join(mots):
        lignes[-1] = _couper_px(d, lignes[-1] + " …", police, largeur)
    return [_couper_px(d, x, police, largeur) for x in lignes]


# Petite étiquette : jamais de texte plus petit que 2 mm (environ 6 points) ; ce qui ne tient pas est
# abrégé ou laissé de côté (le QR renvoie à la fiche complète dans Stock Mac).
TEXTE_MINI_MM = 2.0
MARGE_PETITE_MM = 0.7
_ABREVIATIONS = {
    "carte wi-fi / bluetooth": "Carte Wi-Fi BT", "carte i/o / ports": "Carte I/O", "nappes / câbles": "Nappes",
    "connecteur de charge": "Conn. charge", "caméra facetime": "Caméra", "coque inférieure": "Coque inf.",
    "antennes wi-fi": "Antennes", "mémoire ram": "RAM", "haut-parleurs": "Haut-parl.",
}
_MOTS_ABREGES = {
    "complet": "compl.", "complète": "compl.", "inférieure": "inf.", "inférieur": "inf.", "supérieure": "sup.",
    "supérieur": "sup.", "connecteur": "conn.", "bluetooth": "BT", "haut-parleurs": "HP", "haut-parleur": "HP",
    "ventilateur": "ventilo", "dissipateur": "dissip.", "microphone": "micro", "charnières": "charn.",
    "antennes": "antenne",
}


def abreger(texte: str) -> str:
    """Nom de pièce abrégé (« Connecteur de charge » → « Conn. charge ») pour les petites étiquettes."""
    t = " ".join((texte or "").split())
    if t.lower() in _ABREVIATIONS:
        return _ABREVIATIONS[t.lower()]

    def court(mot):
        a = _MOTS_ABREGES.get(mot.lower(), mot)
        return a[:1].upper() + a[1:] if mot[:1].isupper() else a
    mots = [m for m in t.split() if m.lower() not in ("de", "du", "des", "la", "le", "/")]
    return " ".join(court(m) for m in mots) or t


def _nom_court(d, texte: str, tailles: list[int], largeur: int, maxi: int):
    """Le nom en au plus « maxi » lignes et sa police : entier s'il tient (taille normale, puis un peu plus
    petite mais jamais sous 2 mm), sinon abrégé, sinon coupé avec « … »."""
    for essai in (texte, abreger(texte)):
        for taille in tailles:
            police = _police("DejaVuSans-Bold.ttf", taille)
            lignes = _couper_lignes(d, essai, police, largeur, maxi)
            if " ".join(lignes) == " ".join(essai.split()) and not any(x.endswith("…") for x in lignes):
                return lignes, police
    police = _police("DejaVuSans-Bold.ttf", tailles[-1])
    return _couper_lignes(d, abreger(texte), police, largeur, maxi), police


def image_petite(e: Etiquette, largeur_px: int, hauteur_px: int, dpi: int = 300, avec_nom: bool = True):
    """Petite étiquette (DYMO 11353 : 13 × 25 mm, LabelWriter 450 Twin Turbo ou 550).

    Debout : QR en haut sur toute la largeur, identifiant en gros dessous, puis le nom (abrégé si besoin),
    puis « A1466 Gr.A » et le Mac d'origine s'il reste la place. Couchée : QR à gauche, textes à droite.
    Aucun texte sous 2 mm, rien dans la marge de 0,7 mm ni hors de l'étiquette.
    """
    from PIL import Image, ImageDraw

    img = Image.new("1", (largeur_px, hauteur_px), 1)
    d = ImageDraw.Draw(img)
    mm = dpi / 25.4
    m = max(3, round(MARGE_PETITE_MM * mm))     # marge intérieure (zone de silence du QR comprise)
    mini = round(TEXTE_MINI_MM * mm)
    gros = "JetBrainsMono-ExtraBold.ttf"
    lignes = _lignes_courtes(e, avec_nom)
    debout = hauteur_px >= largeur_px
    if debout:
        cote = min(largeur_px - 2 * m, int(hauteur_px * 0.5))
        reel = _dessiner_qr(d, e.code, (largeur_px - cote) // 2, m, cote)
        x, y, larg, ancre = largeur_px // 2, m + (cote + reel) // 2 + max(2, round(0.4 * mm)), largeur_px - 2 * m, "ma"
        taille_id = round(3.0 * mm)
    else:
        cote = hauteur_px - 2 * m
        reel = _dessiner_qr(d, e.code, m, m, cote)
        x = m + reel + max(2, round(0.8 * mm))
        y, larg, ancre = m, largeur_px - x - m, "la"
        taille_id = round(2.8 * mm)
        if larg < round(4 * mm):
            return img
    bas = hauteur_px - m

    def ecrire(texte, police):
        nonlocal y
        d.text((x, y), texte, font=police, fill=0, anchor=ancre)
        y += round(police.size * 1.15)

    ecrire(e.code, _ajuster(d, e.code, gros, taille_id, larg, mini=mini))
    for i, texte in enumerate(lignes):
        taille = round((2.2 if i == 0 else 2.0) * mm)
        place = (bas - y) // round(taille * 1.15) if y + taille <= bas else 0
        if not place:
            break
        if i == 0:
            morceaux, police = _nom_court(d, texte, [taille, mini], larg, min(2, place))
        else:  # le reste : entier ou rien
            police = _police("DejaVuSans.ttf", taille)
            morceaux = [texte] if d.textlength(texte, font=police) <= larg else []
        for morceau in morceaux:
            ecrire(morceau, police)
    return img


# --------------------------------------------------------------------------
# Bande continue MakeID D50 : cartouches ZD26-8 (26 mm) et ZD50-8 (50 mm), non prédécoupées
# --------------------------------------------------------------------------

# Tailles en mm. Le QR est à gauche sur la hauteur utile ; les textes à droite ; la longueur suit le contenu.
BANDES = {
    "26": {"nom": "ZD26-8 — bande 26 mm", "largeur": 26.0, "marge": 2.5, "qr": 21.0, "texte_maxi": 30.0,
           "id": (4.2, 3.2), "nom_piece": (3.2, 2.8), "lignes_nom": 1, "infos": False},
    "50": {"nom": "ZD50-8 — bande 50 mm", "largeur": 50.0, "marge": 3.0, "qr": 34.0, "texte_maxi": 46.0,
           "id": (6.5, 4.5), "nom_piece": (5.0, 4.0), "lignes_nom": 2, "infos": True},
    # Cassette d'étiquettes prédécoupées : 26 mm de large, 20 mm de long, longueur fixe.
    "26x20": {"nom": "Étiquettes prédécoupées 26 × 20 mm", "largeur": 26.0, "fixe": 20.0, "marge": 2.5, "qr": 21.0,
              "texte_maxi": 30.0, "id": (4.2, 3.2), "nom_piece": (3.2, 2.8), "lignes_nom": 1, "infos": False},
}
BANDE_PAR_DEFAUT = "26"
BANDE_DEBUT_MM = 2.0           # avant le QR, entre le QR et le texte, après le texte
BANDE_LARGEUR_MM = BANDES["26"]["largeur"]


def bande(code: str | None) -> dict:
    return BANDES.get(str(code or ""), BANDES[BANDE_PAR_DEFAUT])


def _infos_bande(e: Etiquette) -> list[str]:
    """Bande de 50 mm : le modèle du Mac, puis le grade (seulement s'ils existent)."""
    import re
    if not e.lignes:
        return []
    texte = " ".join(e.lignes)
    grade = re.search(r"\bGrade [ABC]\b|\bHS pour pièces\b", texte)
    modele = e.lignes[0] if not (grade and e.lignes[0].startswith(grade.group(0))) else None
    return [x for x in (modele, grade.group(0) if grade else None) if x]


def _modele_court(d, texte: str, police, largeur: int) -> str:
    """« MacBook Pro 13" A1708 (2016) » s'il tient, sinon « MBP 13" A1708 » : la référence A reste lisible."""
    import re
    essais = [texte, re.sub(r"\s*\(.*?\)", "", texte)]
    essais.append(essais[-1].replace("MacBook Pro", "MBP").replace("MacBook Air", "MBA").replace("MacBook", "MB"))
    for t in essais:
        if d.textlength(t, font=police) <= largeur:
            return t
    return _couper_px(d, essais[-1], police, largeur)


def _plan_bande(e: Etiquette, dpi: int, fmt: dict):
    from PIL import Image, ImageDraw
    mm = dpi / 25.4
    d = ImageDraw.Draw(Image.new("1", (4, 4)))
    haut = round(fmt["largeur"] * mm)
    marge, ecart = round(fmt["marge"] * mm), round(BANDE_DEBUT_MM * mm)
    cote = min(haut - 2 * marge, round(fmt["qr"] * mm))
    maxi = round(fmt["texte_maxi"] * mm)
    lignes = _lignes_courtes(e, True)
    blocs = [(e.code, _ajuster(d, e.code, "JetBrainsMono-ExtraBold.ttf", round(fmt["id"][0] * mm), maxi,
                               mini=round(fmt["id"][1] * mm)))]
    if lignes and lignes[0]:
        morceaux, police = _nom_court(d, lignes[0], [round(t * mm) for t in fmt["nom_piece"]], maxi, fmt["lignes_nom"])
        blocs += [(m, police) for m in morceaux]
    if fmt["infos"]:
        police = _police("DejaVuSans.ttf", round(fmt["nom_piece"][1] * mm))
        blocs += [(_modele_court(d, t, police, maxi), police) for t in _infos_bande(e)]
    pas = [round(p.size * 1.2) for _, p in blocs]
    while sum(pas) > cote and len(blocs) > 1:   # jamais de texte rogné : la dernière ligne saute
        blocs.pop(), pas.pop()
    largeur_txt = max(int(d.textlength(t, font=p)) + 1 for t, p in blocs)
    longueur = ecart + cote + ecart + largeur_txt + ecart
    return {"haut": haut, "marge": (haut - cote) // 2, "ecart": ecart, "cote": cote, "blocs": blocs, "pas": pas,
            "longueur": longueur}


def longueur_bande_mm(e: Etiquette, format_bande: str | None = None) -> float:
    """Longueur de découpe juste suffisante pour le contenu (plus 1 mm, au demi-millimètre supérieur)."""
    fmt = bande(format_bande)
    if fmt.get("fixe"):
        return fmt["fixe"]
    plan = _plan_bande(e, 300, fmt)
    return math.ceil(plan["longueur"] / (300 / 25.4) * 2 + 2) / 2


def image_bande(e: Etiquette, dpi: int = 300, longueur_px: int | None = None, format_bande: str | None = None):
    """Étiquette couchée (longueur × largeur de bande) : QR à gauche, identifiant et textes à droite."""
    from PIL import Image, ImageDraw
    fmt = bande(format_bande)
    if fmt.get("fixe"):   # étiquette prédécoupée : QR en haut, identifiant et nom dessous (comme la DYMO 11353)
        mm = dpi / 25.4
        etiq = image_petite(e, round(fmt["fixe"] * mm), round(fmt["largeur"] * mm), dpi)
        if longueur_px and longueur_px > etiq.width:
            fond = Image.new("1", (longueur_px, etiq.height), 1)
            fond.paste(etiq, (0, 0))
            return fond
        return etiq
    plan = _plan_bande(e, dpi, fmt)
    img = Image.new("1", (max(plan["longueur"], longueur_px or 0), plan["haut"]), 1)
    d = ImageDraw.Draw(img)
    reel = _dessiner_qr(d, e.code, plan["ecart"], plan["marge"], plan["cote"])
    x = plan["ecart"] + (plan["cote"] + reel) // 2 + plan["ecart"]
    y = plan["marge"] + (plan["cote"] - sum(plan["pas"])) // 2
    for (texte, police), pas in zip(plan["blocs"], plan["pas"]):
        d.text((x, y), texte, font=police, fill=0)
        y += pas
    return img


def image_bande_page(e: Etiquette, largeur_px: int, hauteur_px: int, dpi: int = 300, format_bande: str | None = None):
    """L'étiquette posée dans la page du pilote (largeur de bande × longueur demandée) : tournée si la page
    est debout, au début de la page. Si le pilote a gardé une page trop petite : mise en page de secours."""
    from PIL import Image
    debout = hauteur_px > largeur_px
    long_page, trav_page = (hauteur_px, largeur_px) if debout else (largeur_px, hauteur_px)
    essai = image_bande(e, dpi, format_bande=format_bande)
    if essai.width > long_page or essai.height > trav_page + round(dpi / 25.4):
        return image_seule(e, largeur_px, hauteur_px, dpi)
    img = image_bande(e, dpi, long_page, format_bande).crop((0, 0, long_page, min(essai.height, trav_page)))
    if debout:
        img = img.rotate(90, expand=True)
    page = Image.new("1", (largeur_px, hauteur_px), 1)
    page.paste(img, ((largeur_px - img.width) // 2, 0) if debout else (0, (hauteur_px - img.height) // 2))
    return page


BAC_LONGUEURS_MM = (40, 60, 80)


def longueur_bac_mm(valeur) -> int:
    try:
        v = int(float(str(valeur or "").replace(",", ".")))
    except ValueError:
        v = 60
    return v if v in BAC_LONGUEURS_MM else 60


def image_bac_bande(e: Etiquette, longueur_mm: float, dpi: int = 300):
    """Étiquette de bac sur bande 26 mm : QR à gauche, nom du bac en très gros, type de pièce dessous."""
    from PIL import Image, ImageDraw
    mm = dpi / 25.4
    L, H = round(longueur_mm * mm), round(BANDE_LARGEUR_MM * mm)
    img = Image.new("1", (L, H), 1)
    d = ImageDraw.Draw(img)
    marge = round(2 * mm)
    cote = H - 2 * marge
    _dessiner_qr(d, e.code, marge, marge, cote)
    x = marge * 2 + cote
    largeur = L - x - marge
    gros = _ajuster(d, e.code, "JetBrainsMono-ExtraBold.ttf", round(H * 0.62), largeur, 10)
    boite = d.textbbox((0, 0), e.code, font=gros)
    haut_code = boite[3] - boite[1]
    petit = _ajuster(d, e.titre or "", "DejaVuSans-Bold.ttf", round(H * 0.17), largeur, 8)
    haut_titre = round(H * 0.2) if e.titre else 0
    y = max(0, (H - haut_code - haut_titre) // 2)
    d.text((x, y - boite[1]), e.code, font=gros, fill=0)
    if e.titre:
        d.text((x, y + haut_code + round(H * 0.05)), _couper_px(d, e.titre, petit, largeur), font=petit, fill=0)
    return img


def image_makeid_page(e: Etiquette, largeur_px: int, hauteur_px: int, dpi: int = 300, format_bande: str | None = None,
                      longueur_bac: float | None = None):
    """Page d'un format du pilote MakeID (largeur de la tête 48 mm × longueur) : l'étiquette (largeur de
    bande en travers, longueur dans le sens de sortie) centrée en travers, au début de la page."""
    from PIL import Image
    if e.bac and longueur_bac:
        etiq = image_bac_bande(e, longueur_bac, dpi).rotate(90, expand=True)
    else:
        etiq = image_bande(e, dpi, format_bande=format_bande).rotate(90, expand=True)
    if etiq.width > largeur_px or etiq.height > hauteur_px + round(dpi / 25.4):
        return image_bande_page(e, largeur_px, hauteur_px, dpi, format_bande)
    page = Image.new("1", (largeur_px, hauteur_px), 1)
    page.paste(etiq.crop((0, 0, etiq.width, min(etiq.height, hauteur_px))), ((largeur_px - etiq.width) // 2, 0))
    return page


def png_bande(e: Etiquette, format_bande: str | None = None, dpi: int = 300) -> bytes:
    """Aperçu à la taille réelle (aussi utilisable dans MakeID Connect : image PNG à 300 dpi)."""
    sortie = io.BytesIO()
    image_bande(e, dpi, format_bande=format_bande).save(sortie, format="PNG", dpi=(dpi, dpi))
    return sortie.getvalue()


def image_seule(e: Etiquette, largeur_px: int, hauteur_px: int, dpi: int = 300):
    """Une étiquette qui remplit la page du pilote (MakeID D50…) : mise en page des petites étiquettes
    jusqu'à 30 mm de petit côté, sinon la mise en page normale (QR + textes)."""
    if min(largeur_px, hauteur_px) / (dpi / 25.4) <= 30:
        return image_petite(e, largeur_px, hauteur_px, dpi, True)
    return image(e, largeur_px, hauteur_px, dpi, "qr", True)


def image_rangee(etiqs: list, r: Rangee, largeur_px: int, hauteur_px: int, dpi: int = 300,
                 avec_nom: bool = True, contours: bool = False):
    """Une page du pilote = une rangée : chaque étiquette dans sa zone, une zone vide reste blanche.

    etiqs : au plus r.par_rangee étiquettes, dans l'ordre gauche → droite ; None = zone laissée vide
    (dernière rangée d'un nombre impair : aucun identifiant n'est inventé ni recopié).
    contours : traits des bords des zones (aperçu à l'écran seulement, jamais imprimés).
    """
    from PIL import Image, ImageDraw

    if len(etiqs) > r.par_rangee:
        raise ValueError("Plus d'étiquettes que de places dans la rangée.")
    codes = [e.code for e in etiqs if e is not None]
    if len(codes) != len(set(codes)):
        raise ValueError("Le même identifiant ne doit jamais être imprimé deux fois sur une rangée.")
    page = Image.new("1", (largeur_px, hauteur_px), 1)
    for e, (x, y, zl, zh) in zip(etiqs, zones_rangee(r, largeur_px, hauteur_px, dpi)):
        if e is None:
            continue
        petite = image_petite(e, zl, zh, dpi, avec_nom)
        page.paste(petite, (x, y))
    if contours:
        page = page.convert("L")
        d = ImageDraw.Draw(page)
        for x, y, zl, zh in zones_rangee(r, largeur_px, hauteur_px, dpi):
            d.rectangle([x, y, x + zl - 1, y + zh - 1], outline=170)
    return page


def png_rangee(etiqs: list, r: Rangee, avec_nom: bool = True, dpi: int = 300) -> bytes:
    """Aperçu d'une rangée à sa taille physique exacte (bords des zones en gris)."""
    mm = dpi / 25.4
    img = image_rangee(etiqs, r, round(r.largeur_totale_mm * mm), round(r.hauteur_mm * mm), dpi, avec_nom,
                       contours=True)
    sortie = io.BytesIO()
    img.save(sortie, format="PNG", dpi=(dpi, dpi))
    return sortie.getvalue()
