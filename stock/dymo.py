"""DYMO LabelWriter 450 Twin Turbo, 550 (et autres LabelWriter) : impression silencieuse sous Windows.

Méthode : le pilote Windows officiel de la DYMO, appelé directement (GDI), comme le fait
DYMO Label Software lui-même. Aucune boîte de dialogue, aucun SDK supplémentaire :
- les SDK récents de DYMO (Connect, Web Service) visent surtout les LabelWriter 550 ;
  le pilote Windows, lui, est celui de la 450 Twin Turbo et sait choisir le rouleau ;
- le rouleau (gauche / droit) est la « source de papier » du pilote ;
- le format d'étiquette (11354, 99012…) est le « format de papier » du pilote ;
- l'image est dessinée à la taille exacte de la page annoncée par le pilote, à sa résolution.

Avant chaque envoi, l'état de l'imprimante est vérifié (débranchée, hors ligne, plus
d'étiquettes, en pause) : dans ce cas rien n'est envoyé et la file attend.
"""

from __future__ import annotations

import re
import sys
import time

# Codes Windows (winspool.h, wingdi.h)
_DC_PAPERS, _DC_BINS, _DC_BINNAMES, _DC_PAPERNAMES = 2, 6, 12, 16
_DM_ORIENTATION, _DM_PAPERSIZE, _DM_DEFAULTSOURCE = 0x1, 0x2, 0x200
_DM_PAPERLENGTH, _DM_PAPERWIDTH, _DMPAPER_USER = 0x4, 0x8, 256
_HORZRES, _VERTRES, _LOGPIXELSX, _LOGPIXELSY = 8, 10, 88, 90

_STATUTS_BLOQUANTS = {
    0x1: "en pause",
    0x2: "en erreur",
    0x4: "en cours de suppression",
    0x8: "bourrage d'étiquettes",
    0x10: "plus d'étiquettes",
    0x40: "problème d'étiquettes",
    0x80: "hors ligne",
    0x1000: "non disponible",
    0x100000: "intervention nécessaire",
    0x400000: "capot ouvert",
}
_ATTRIBUT_HORS_LIGNE = 0x400       # PRINTER_ATTRIBUTE_WORK_OFFLINE (USB débranché, « utiliser hors connexion »)
_JOB_BLOQUE = 0x2 | 0x20 | 0x40 | 0x200 | 0x400  # erreur, hors ligne, plus de papier, bloqué, intervention
_JOB_CONTROL_DELETE = 5

_MOTS_ROULEAU = {
    "gauche": ("left", "gauche", "links", "izquierd", "sinistr", "roll 1", "rouleau 1"),
    "droit": ("right", "droit", "rechts", "derech", "destr", "roll 2", "rouleau 2"),
}
# Sources « automatiques » du pilote Twin Turbo (passent d'un rouleau à l'autre) : jamais choisies.
_MOTS_AUTO = ("auto", "both", "deux", "les 2", "beide", "ambos", "entramb", "entrambi", "continu", "any", "select")


journal_dymo = __import__("logging").getLogger("stock.dymo")


class ErreurDymo(Exception):
    pass


def disponible() -> bool:
    return sys.platform == "win32"


def _win32():
    try:
        import win32print  # type: ignore
        return win32print
    except ImportError as exc:
        raise ErreurDymo("Module d'impression Windows absent.") from exc


def est_makeid(nom: str, pilote: str = "") -> bool:
    """Étiqueteuse MakeID (D50…) : une étiquette par page, au format de la cassette réglé dans son pilote."""
    import re
    brut = f"{nom} {pilote}".lower()
    texte = brut.replace(" ", "").replace("-", "")
    # Le pilote de la D50 peut s'appeler « D50 », « D50 Printer » ou porter le numéro de série (« D5025K… »).
    return "makeid" in texte or "wewin" in texte or bool(re.search(r"(?<![a-z0-9])z?d50", brut))


def est_dymo(nom: str, pilote: str = "") -> bool:
    """Étiqueteuse prise en charge par l'impression directe : DYMO LabelWriter, ou MakeID."""
    texte = f"{nom} {pilote}".lower()
    return "dymo" in texte or "labelwriter" in texte or est_makeid(nom, pilote)


def etiqueteuse_simple(nom: str | None) -> bool:
    """MakeID (nom de l'imprimante ou de son pilote, même renommée dans Windows)."""
    return bool(nom) and (est_makeid(nom) or est_makeid(_pilote(nom)))


def imprimantes() -> list[dict]:
    """Imprimantes installées sous Windows, DYMO en premier."""
    if not disponible():
        return []
    win32print = _win32()
    drapeaux = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
    resultat = []
    for p in win32print.EnumPrinters(drapeaux, None, 2):
        resultat.append({"nom": p["pPrinterName"], "pilote": p.get("pDriverName") or "", "port": p.get("pPortName") or "",
                         "dymo": est_dymo(p["pPrinterName"], p.get("pDriverName") or "")})
    resultat.sort(key=lambda x: (not x["dymo"], x["nom"].lower()))
    return resultat


def trouver(nom_choisi: str | None) -> str | None:
    """L'imprimante choisie dans Paramètres, sinon la première DYMO trouvée (450 Twin Turbo en priorité)."""
    liste = imprimantes()
    if nom_choisi and any(p["nom"] == nom_choisi for p in liste):
        return nom_choisi
    dymos = [p for p in liste if p["dymo"]]
    dymos.sort(key=lambda p: ("twin" not in f"{p['nom']} {p['pilote']}".lower(), est_makeid(p["nom"], p["pilote"]),
                              p["nom"]))
    return dymos[0]["nom"] if dymos else None


def etat(nom: str) -> dict:
    """{pret, message, travaux} — vérifié juste avant chaque envoi."""
    if not disponible():
        return {"pret": False, "message": "L'impression DYMO fonctionne sous Windows (logiciel lancé depuis l'exe).",
                "travaux": 0}
    win32print = _win32()
    try:
        h = win32print.OpenPrinter(nom)
    except Exception:
        return {"pret": False, "message": f"Imprimante « {nom} » introuvable dans Windows.", "travaux": 0}
    try:
        info = win32print.GetPrinter(h, 2)
        problemes = [texte for bit, texte in _STATUTS_BLOQUANTS.items() if info["Status"] & bit]
        if info["Attributes"] & _ATTRIBUT_HORS_LIGNE:
            problemes.append("hors ligne ou débranchée")
        bloques = 0
        try:
            for job in win32print.EnumJobs(h, 0, 99, 1):
                if job["Status"] & _JOB_BLOQUE:
                    bloques += 1
        except Exception:
            pass
        if bloques:
            problemes.append(f"{bloques} impression(s) bloquée(s) dans la file Windows")
        if problemes:
            return {"pret": False, "message": f"{nom} : " + ", ".join(problemes) + ".", "travaux": info["cJobs"]}
        return {"pret": True, "message": f"{nom} prête.", "travaux": info["cJobs"]}
    finally:
        win32print.ClosePrinter(h)


def _infos(nom: str):
    win32print = _win32()
    h = win32print.OpenPrinter(nom)
    try:
        info = win32print.GetPrinter(h, 2)
    finally:
        win32print.ClosePrinter(h)
    return info["pPortName"], info["pDevMode"]


def _pilote(nom: str) -> str:
    try:
        win32print = _win32()
        h = win32print.OpenPrinter(nom)
        try:
            return win32print.GetPrinter(h, 2).get("pDriverName") or ""
        finally:
            win32print.ClosePrinter(h)
    except Exception:  # noqa: BLE001
        return ""


def rouleaux(nom: str) -> list[str]:
    """Sources de papier annoncées par le pilote (Twin Turbo : rouleau gauche, droit…)."""
    if not disponible():
        return []
    win32print = _win32()
    port, devmode = _infos(nom)
    try:
        return list(win32print.DeviceCapabilities(nom, port, _DC_BINNAMES, devmode))
    except Exception:
        return []


def formats(nom: str) -> list[str]:
    """Formats d'étiquettes connus du pilote DYMO (11354 Multi-Purpose, 99012 Large Address…)."""
    if not disponible():
        return []
    win32print = _win32()
    port, devmode = _infos(nom)
    try:
        return [n for n in win32print.DeviceCapabilities(nom, port, _DC_PAPERNAMES, devmode) if n]
    except Exception:
        return []


def _choisir_bac(noms: list[str], codes: list[int], rouleau: str | None) -> int | None:
    """Source de papier du rouleau demandé, reconnue à son nom ; jamais une source automatique
    (« Auto », « Both rolls »…) ni celle de l'autre rouleau."""
    if not rouleau or not codes:
        return None
    mots = _MOTS_ROULEAU.get(rouleau, ())
    autres = [m for r, liste in _MOTS_ROULEAU.items() if r != rouleau for m in liste]
    for nom, code in zip(noms, codes):
        n = (nom or "").lower()
        if any(m in n for m in _MOTS_AUTO) or any(m in n for m in autres):
            continue
        if any(m in n for m in mots):
            return code
    return None


def deux_rouleaux(nom: str, noms_bacs: list[str]) -> bool:
    """450 Twin Turbo : deux rouleaux (le nom, ou une source « gauche » et une « droite » dans le pilote).
    Les LabelWriter à un seul rouleau (550, 450, 450 Turbo…) n'ont pas de rouleau à choisir."""
    if "twin" in (nom or "").lower():
        return True
    textes = [(n or "").lower() for n in noms_bacs]
    return all(any(m in t for t in textes for m in mots) for mots in _MOTS_ROULEAU.values())


def source_papier(nom: str, noms_bacs: list[str], codes_bacs: list[int], rouleau: str | None,
                  strict: bool) -> int | None:
    """Source de papier à imposer au pilote (None = garder celle du pilote).

    450 Twin Turbo : le rouleau demandé, reconnu à son nom (strict : sinon rien n'est imprimé).
    Un seul rouleau (LabelWriter 550, 450, 450 Turbo) : rien à choisir, aucune erreur de rouleau.
    """
    if not rouleau or not deux_rouleaux(nom, noms_bacs):
        return None
    bac = _choisir_bac(noms_bacs, codes_bacs, rouleau)
    if strict and bac is None:
        raise ErreurDymo(f"Rouleau {rouleau} introuvable dans le pilote de {nom} (sources : "
                         f"{', '.join(noms_bacs) or 'aucune'}). Rien n'a été imprimé.")
    if bac is None and len(codes_bacs) >= 2:
        bac = codes_bacs[0] if rouleau == "gauche" else codes_bacs[1]
    return bac


def choisir_format(noms: list[str], voulu: str | None, indice: str | None = None) -> str | None:
    """Format de papier du pilote : celui choisi dans Paramètres, sinon (indice « 11353 ») le format DYMO
    dont le nom contient ce numéro. None = garder le format réglé dans le pilote."""
    if voulu:
        return voulu if voulu in noms else None
    if indice:
        return next((n for n in noms if indice in (n or "")), None)
    return None


def papier_makeid(noms: list[str], longueur_mm: float) -> str | None:
    """Format du pilote MakeID (« D50:  20 mm »…) : le plus court qui contient l'étiquette."""
    tailles = []
    for n in noms:
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*mm", n or "")
        if m and re.search(r"(?i)d50|makeid|wewin", n):
            tailles.append((float(m.group(1).replace(",", ".")), n))
    assez = sorted(t for t in tailles if t[0] >= longueur_mm - 0.5)
    return assez[0][1] if assez else None


def imprimer(nom: str, pages: list, rouleau: str | None = None, format_papier: str | None = None,
             titre: str = "Etiquettes Stock Mac", fichier_sortie: str | None = None, strict: bool = False,
             format_auto: str | None = None, taille_mm: tuple[float, float] | None = None,
             longueur_makeid: float | None = None) -> dict:
    """Envoie des étiquettes (une page = une étiquette, ou une rangée de deux) dans un seul travail Windows.

    pages : fonctions dessiner(largeur_px, hauteur_px, dpi) -> image PIL, appelées une fois la taille
    réelle de la page connue (lue dans le pilote). Renvoie {travail, rouleau, format, taille_mm}.
    strict : le rouleau demandé doit être trouvé par son nom dans le pilote, sinon rien n'est imprimé
    (pas de choix au hasard, jamais l'autre rouleau ni la source automatique).
    format_auto : numéro de format DYMO (ex. « 11353 ») choisi si aucun format n'est réglé.
    taille_mm : (largeur, longueur) d'une page sur mesure (bande continue MakeID : 26 mm × longueur du contenu) ;
    si le pilote refuse la taille sur mesure, sa propre taille de page est gardée et le dessin s'y adapte.
    """
    if not disponible():
        raise ErreurDymo("L'impression DYMO fonctionne sous Windows.")
    win32print = _win32()
    try:
        import win32gui  # type: ignore
        import win32ui  # type: ignore
        from PIL import ImageWin
    except ImportError as exc:
        raise ErreurDymo(f"Module Windows manquant : {exc}") from exc

    port, devmode = _infos(nom)
    rouleau_utilise, format_utilise = None, None
    modele = f"{nom} {_pilote(nom)}"  # le pilote de la Twin Turbo garde son nom même si l'imprimante est renommée
    if devmode is not None:
        try:
            noms_bacs = list(win32print.DeviceCapabilities(nom, port, _DC_BINNAMES, devmode))
            codes_bacs = list(win32print.DeviceCapabilities(nom, port, _DC_BINS, devmode))
        except Exception:
            noms_bacs, codes_bacs = [], []
        bac = source_papier(modele, noms_bacs, codes_bacs, rouleau, strict)
        if bac is not None:
            devmode.DefaultSource = bac
            devmode.Fields |= _DM_DEFAULTSOURCE
            rouleau_utilise = noms_bacs[codes_bacs.index(bac)] if bac in codes_bacs else str(bac)
        if format_papier or format_auto:
            try:
                noms_papiers = list(win32print.DeviceCapabilities(nom, port, _DC_PAPERNAMES, devmode))
                codes_papiers = list(win32print.DeviceCapabilities(nom, port, _DC_PAPERS, devmode))
            except Exception:
                noms_papiers, codes_papiers = [], []
            choisi = choisir_format(noms_papiers, format_papier, format_auto)
            if choisi:
                devmode.PaperSize = codes_papiers[noms_papiers.index(choisi)]
                devmode.Fields |= _DM_PAPERSIZE
                format_utilise = choisi
            elif format_papier:
                raise ErreurDymo(f"Format « {format_papier} » inconnu du pilote {nom} : choisissez-le à nouveau dans Paramètres.")
        if longueur_makeid:
            # MakeID D50 : un format du pilote lui-même (« D50:  20 mm »), comme la page de test de Windows.
            # La taille sur mesure laissait les travaux bloqués dans la file.
            try:
                noms_papiers = list(win32print.DeviceCapabilities(nom, port, _DC_PAPERNAMES, devmode))
                codes_papiers = list(win32print.DeviceCapabilities(nom, port, _DC_PAPERS, devmode))
            except Exception:
                noms_papiers, codes_papiers = [], []
            choisi = papier_makeid(noms_papiers, longueur_makeid)
            if choisi:
                devmode.PaperSize = codes_papiers[noms_papiers.index(choisi)]
                devmode.Fields |= _DM_PAPERSIZE
                format_utilise = choisi
        elif taille_mm:
            try:
                devmode.PaperSize = _DMPAPER_USER
                devmode.PaperWidth = round(taille_mm[0] * 10)     # dixièmes de millimètre
                devmode.PaperLength = round(taille_mm[1] * 10)
                devmode.Fields |= _DM_PAPERSIZE | _DM_PAPERWIDTH | _DM_PAPERLENGTH
                format_utilise = f"{taille_mm[0]:g} × {taille_mm[1]:g} mm"
            except Exception:  # noqa: BLE001 — pilote sans taille sur mesure : on garde sa page
                journal_dymo.info("Taille sur mesure refusée par le pilote %s", nom)
    elif strict and rouleau and deux_rouleaux(modele, []):
        raise ErreurDymo(f"Réglages du pilote de {nom} illisibles : rouleau {rouleau} impossible à garantir, rien n'a été imprimé.")

    hdc = win32gui.CreateDC("WINSPOOL", nom, devmode)
    dc = win32ui.CreateDCFromHandle(hdc)
    try:
        largeur, hauteur = dc.GetDeviceCaps(_HORZRES), dc.GetDeviceCaps(_VERTRES)
        dpi_x, dpi_y = dc.GetDeviceCaps(_LOGPIXELSX) or 300, dc.GetDeviceCaps(_LOGPIXELSY) or 300
        if largeur < 50 or hauteur < 50:
            raise ErreurDymo("Le pilote annonce une étiquette trop petite : vérifiez le format choisi.")
        # Titre unique : permet de retrouver le travail dans la file Windows si besoin.
        titre = f"{titre} · {int(time.time() * 1000) % 100_000_000}"
        if longueur_makeid:  # le service MakeID n'aime pas les accents ni les tirets longs dans le nom du travail
            import unicodedata
            titre = unicodedata.normalize("NFKD", titre).encode("ascii", "ignore").decode() or "Stock Mac"
        # win32print.StartDoc renvoie le numéro du travail Windows (suivi, reprise si la DYMO
        # est débranchée) ; win32ui.StartDoc ne le renvoie pas : seulement en dernier recours.
        try:
            travail = win32print.StartDoc(hdc, (titre, fichier_sortie, None, 0))
            methode = "win32print"
        except (AttributeError, TypeError):
            travail = dc.StartDoc(titre, fichier_sortie) if fichier_sortie else dc.StartDoc(titre)
            methode = "win32ui"
        debut_page = (lambda: win32print.StartPage(hdc)) if methode == "win32print" else dc.StartPage
        fin_page = (lambda: win32print.EndPage(hdc)) if methode == "win32print" else dc.EndPage
        try:
            for dessiner in pages:
                # Dessin à résolution carrée puis mise à l'échelle exacte (pilotes 300 × 600 dpi).
                h_carre = round(hauteur * dpi_x / dpi_y)
                img = dessiner(largeur, h_carre, dpi_x)
                if img.size != (largeur, h_carre):
                    img = img.rotate(90, expand=True) if img.size == (h_carre, largeur) else img
                img = img.convert("L")
                if img.size != (largeur, hauteur):
                    from PIL import Image
                    img = img.resize((largeur, hauteur), Image.NEAREST)
                debut_page()
                ImageWin.Dib(img).draw(dc.GetHandleOutput(), (0, 0, largeur, hauteur))
                fin_page()
            if methode == "win32print":
                win32print.EndDoc(hdc)
            else:
                dc.EndDoc()
        except Exception:
            try:
                win32print.AbortDoc(hdc) if methode == "win32print" else dc.AbortDoc()
            except Exception:
                pass
            raise
    finally:
        dc.DeleteDC()
    if not travail:
        travail = _travail_nomme(nom, titre)
    return {"travail": travail or None, "rouleau": rouleau_utilise, "format": format_utilise, "methode": methode,
            "taille_mm": (round(largeur / dpi_x * 25.4, 1), round(hauteur / dpi_y * 25.4, 1))}


def _travail_nomme(nom: str, titre: str) -> int | None:
    """Numéro d'un travail d'après son titre (s'il est encore dans la file Windows)."""
    win32print = _win32()
    try:
        h = win32print.OpenPrinter(nom)
    except Exception:
        return None
    try:
        for job in win32print.EnumJobs(h, 0, 999, 1):
            if job.get("pDocument") == titre:
                return job["JobId"]
    except Exception:
        return None
    finally:
        win32print.ClosePrinter(h)
    return None


def suivre(nom: str, travaux: list[int]) -> dict[int, dict]:
    """État des travaux envoyés : absent de la file = imprimé ; bloqué = à reprendre."""
    if not disponible() or not travaux:
        return {}
    win32print = _win32()
    resultat = {t: {"etat": "imprime", "pages": None} for t in travaux}
    try:
        h = win32print.OpenPrinter(nom)
    except Exception:
        return {t: {"etat": "inconnu", "pages": None} for t in travaux}
    try:
        for job in win32print.EnumJobs(h, 0, 999, 1):
            if job["JobId"] in resultat:
                bloque = bool(job["Status"] & _JOB_BLOQUE)
                resultat[job["JobId"]] = {"etat": "bloque" if bloque else "en_cours", "pages": job.get("PagesPrinted") or 0,
                                          "message": job.get("pStatus") or ""}
    finally:
        win32print.ClosePrinter(h)
    return resultat


def supprimer_travail(nom: str, travail: int) -> None:
    """Retire de la file Windows un travail bloqué (il sera renvoyé par la file du logiciel)."""
    if not disponible():
        return
    win32print = _win32()
    for acces in (None, {"DesiredAccess": win32print.PRINTER_ALL_ACCESS}):
        try:
            h = win32print.OpenPrinter(nom, acces) if acces else win32print.OpenPrinter(nom)
        except Exception:
            continue
        try:
            win32print.SetJob(h, travail, 0, None, _JOB_CONTROL_DELETE)
            return
        except Exception:
            continue
        finally:
            win32print.ClosePrinter(h)



def controle_direct() -> dict:
    """Contrôle de fabrication de l'exe : impression réelle par le pilote Windows, sans aucune fenêtre.

    Imprime deux étiquettes de test (QR, QR + code-barres) avec exactement le même code que pour la
    DYMO, vers « Microsoft Print to PDF » (présente sur tout Windows) dans un fichier, et suit le
    travail dans la file Windows jusqu'à sa sortie.
    """
    from pathlib import Path
    import tempfile

    from . import etiquettes
    resultat: dict = {"ok": False}
    try:
        liste = imprimantes()
        resultat["imprimantes"] = [p["nom"] for p in liste]
        cible = next((p["nom"] for p in liste if "pdf" in p["nom"].lower() and "microsoft" in p["nom"].lower()), None)
        resultat["imprimante"] = cible
        if not cible:
            raise ErreurDymo("Imprimante « Microsoft Print to PDF » absente.")
        resultat["etat"] = etat(cible)
        sortie = str(Path(tempfile.mkdtemp(prefix="stockmac-")) / "controle.pdf")
        e = etiquettes.etiquette_test("TEST-GAUCHE")
        pages = [lambda L, H, dpi, m=m: etiquettes.image(e, L, H, dpi, m, True) for m in ("qr", "qr_code128")]
        # Rangée DYMO 11353 (deux étiquettes 13 × 25 mm, deux QR différents) par le même chemin GDI
        paire = [etiquettes.etiquette_test(c) for c in etiquettes.CODES_TEST_PAIRE]
        pages.append(lambda L, H, dpi: etiquettes.image_rangee(paire, etiquettes.Rangee(), L, H, dpi))
        r = imprimer(cible, pages, rouleau="gauche", titre="Contrôle Stock Mac", fichier_sortie=sortie)
        resultat.update(r)
        taille, suivi = 0, {}
        for _ in range(60):  # le spouleur Windows écrit le fichier après la fin du travail
            taille = Path(sortie).stat().st_size if Path(sortie).exists() else 0
            suivi = suivre(cible, [r["travail"]]).get(r["travail"], {}) if r.get("travail") else {}
            if taille > 1000 and suivi.get("etat") == "imprime":
                break
            time.sleep(1)
        resultat["suivi_du_travail"] = suivi
        resultat["octets"] = taille
        resultat["ok"] = (bool(r.get("travail")) and suivi.get("etat") == "imprime" and taille > 1000
                          and Path(sortie).read_bytes()[:5] == b"%PDF-")
        # MakeID D50 : même chemin avec une page sur mesure (bande 26 mm × longueur du contenu), sans rouleau
        sortie_bande = str(Path(sortie).with_name("bande.pdf"))
        longueur = etiquettes.longueur_bande_mm(e, "26")
        rb = imprimer(cible, [lambda L, H, dpi: etiquettes.image_bande_page(e, L, H, dpi, "26")], rouleau=None,
                      titre="Contrôle bande MakeID", fichier_sortie=sortie_bande, taille_mm=(26.0, longueur))
        for _ in range(60):
            if Path(sortie_bande).exists() and Path(sortie_bande).stat().st_size > 1000:
                break
            time.sleep(1)
        resultat["bande_makeid"] = {**rb, "octets": Path(sortie_bande).stat().st_size if Path(sortie_bande).exists() else 0}
        resultat["ok"] = resultat["ok"] and resultat["bande_makeid"]["octets"] > 1000
    except Exception as exc:  # noqa: BLE001
        resultat["erreur"] = repr(exc)
    return resultat
