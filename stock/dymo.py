"""DYMO LabelWriter 450 Twin Turbo (et autres LabelWriter) : impression silencieuse sous Windows.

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

import sys

# Codes Windows (winspool.h, wingdi.h)
_DC_PAPERS, _DC_BINS, _DC_BINNAMES, _DC_PAPERNAMES = 2, 6, 12, 16
_DM_ORIENTATION, _DM_PAPERSIZE, _DM_DEFAULTSOURCE = 0x1, 0x2, 0x200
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


def est_dymo(nom: str, pilote: str = "") -> bool:
    texte = f"{nom} {pilote}".lower()
    return "dymo" in texte or "labelwriter" in texte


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
    dymos.sort(key=lambda p: ("twin" not in f"{p['nom']} {p['pilote']}".lower(), p["nom"]))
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
    if not rouleau or not codes:
        return None
    mots = _MOTS_ROULEAU.get(rouleau, ())
    for nom, code in zip(noms, codes):
        if any(m in nom.lower() for m in mots):
            return code
    return None


def imprimer(nom: str, pages: list, rouleau: str | None = None, format_papier: str | None = None,
             titre: str = "Etiquettes Stock Mac") -> dict:
    """Envoie des étiquettes, une par page, dans un seul travail Windows.

    pages : fonctions dessiner(largeur_px, hauteur_px, dpi) -> image PIL, appelées une fois la taille
    réelle de l'étiquette connue (lue dans le pilote). Renvoie {travail, rouleau, format, taille_mm}.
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
    if devmode is not None:
        try:
            noms_bacs = list(win32print.DeviceCapabilities(nom, port, _DC_BINNAMES, devmode))
            codes_bacs = list(win32print.DeviceCapabilities(nom, port, _DC_BINS, devmode))
        except Exception:
            noms_bacs, codes_bacs = [], []
        bac = _choisir_bac(noms_bacs, codes_bacs, rouleau)
        if rouleau and bac is None and len(codes_bacs) >= 2:
            bac = codes_bacs[0] if rouleau == "gauche" else codes_bacs[1]
        if bac is not None:
            devmode.DefaultSource = bac
            devmode.Fields |= _DM_DEFAULTSOURCE
            rouleau_utilise = noms_bacs[codes_bacs.index(bac)] if bac in codes_bacs else str(bac)
        if format_papier:
            try:
                noms_papiers = list(win32print.DeviceCapabilities(nom, port, _DC_PAPERNAMES, devmode))
                codes_papiers = list(win32print.DeviceCapabilities(nom, port, _DC_PAPERS, devmode))
            except Exception:
                noms_papiers, codes_papiers = [], []
            if format_papier in noms_papiers:
                devmode.PaperSize = codes_papiers[noms_papiers.index(format_papier)]
                devmode.Fields |= _DM_PAPERSIZE
                format_utilise = format_papier
            else:
                raise ErreurDymo(f"Format « {format_papier} » inconnu du pilote {nom} : choisissez-le à nouveau dans Paramètres.")

    hdc = win32gui.CreateDC("WINSPOOL", nom, devmode)
    dc = win32ui.CreateDCFromHandle(hdc)
    try:
        largeur, hauteur = dc.GetDeviceCaps(_HORZRES), dc.GetDeviceCaps(_VERTRES)
        dpi_x, dpi_y = dc.GetDeviceCaps(_LOGPIXELSX) or 300, dc.GetDeviceCaps(_LOGPIXELSY) or 300
        if largeur < 50 or hauteur < 50:
            raise ErreurDymo("Le pilote annonce une étiquette trop petite : vérifiez le format choisi.")
        travail = dc.StartDoc(titre)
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
                dc.StartPage()
                ImageWin.Dib(img).draw(dc.GetHandleOutput(), (0, 0, largeur, hauteur))
                dc.EndPage()
            dc.EndDoc()
        except Exception:
            try:
                dc.AbortDoc()
            except Exception:
                pass
            raise
    finally:
        dc.DeleteDC()
    return {"travail": travail, "rouleau": rouleau_utilise, "format": format_utilise,
            "taille_mm": (round(largeur / dpi_x * 25.4, 1), round(hauteur / dpi_y * 25.4, 1))}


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
