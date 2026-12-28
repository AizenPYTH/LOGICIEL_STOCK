"""Qualité des photos : floue ou trop sombre (alerte avant publication), meilleure photo en premier,
luminosité corrigée sur la copie envoyée à eBay (le fichier d'origine n'est jamais modifié)."""
from __future__ import annotations

import io
import threading
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter, ImageOps, ImageStat

SEUIL_FLOUE = 50.0      # variance du laplacien (image ramenée à 1024 px) : nette ≈ 300 à 700, floue < 50
SEUIL_SOMBRE = 55.0     # luminosité moyenne sur 255
_LAPLACIEN = ImageFilter.Kernel((3, 3), [0, 1, 0, 1, -4, 1, 0, 1, 0], scale=1, offset=128)
_CACHE: dict[tuple, dict] = {}
_VERROU = threading.Lock()


def analyser(chemin: Path) -> dict | None:
    """{luminosite, nettete, floue, sombre, score} ; None si le fichier est illisible. Mis en cache."""
    try:
        st = chemin.stat()
    except OSError:
        return None
    cle = (str(chemin), st.st_mtime, st.st_size)
    with _VERROU:
        if cle in _CACHE:
            return _CACHE[cle]
    try:
        with Image.open(chemin) as im:
            im.draft("L", (1024, 1024))
            g = ImageOps.exif_transpose(im).convert("L")
            g.thumbnail((1024, 1024))
            lum = ImageStat.Stat(g).mean[0]
            net = ImageStat.Stat(g.filter(_LAPLACIEN)).var[0]
    except Exception:  # noqa: BLE001 — photo abîmée : pas d'alerte inventée
        return None
    r = {"luminosite": round(lum, 1), "nettete": round(net, 1), "floue": net < SEUIL_FLOUE, "sombre": lum < SEUIL_SOMBRE}
    # Meilleure photo : nette et bien exposée (luminosité proche de 150)
    r["score"] = min(net, 800) / 800 - abs(lum - 150) / 300
    with _VERROU:
        if len(_CACHE) > 5000:
            _CACHE.clear()
        _CACHE[cle] = r
    return r


def alertes(liste, dossier: Path, maximum: int = 6) -> list[str]:
    """Alertes lisibles pour les premières photos d'une annonce : « photo 2 floue ? », « photo 1 sombre ? »."""
    sortie = []
    for i, ph in enumerate(list(liste)[:maximum], start=1):
        a = analyser(Path(dossier) / ph["fichier"])
        if not a:
            continue
        if a["floue"]:
            sortie.append(f"photo {i} floue ?")
        if a["sombre"]:
            sortie.append(f"photo {i} sombre ?")
    return sortie


def ordre_pour_ebay(liste, dossier: Path) -> list:
    """Si la 1re photo est floue ou sombre, la meilleure des autres passe devant. Sinon l'ordre est gardé."""
    liste = list(liste)
    if len(liste) < 2:
        return liste
    premiere = analyser(Path(dossier) / liste[0]["fichier"])
    if not premiere or not (premiere["floue"] or premiere["sombre"]):
        return liste
    notes = [(analyser(Path(dossier) / ph["fichier"]), i) for i, ph in enumerate(liste[:12])]
    bonnes = [(a["score"], i) for a, i in notes if a and not a["floue"] and not a["sombre"]]
    if not bonnes:
        return liste
    _, meilleure = max(bonnes)
    return [liste[meilleure]] + [ph for i, ph in enumerate(liste) if i != meilleure]


def corrigee(contenu: bytes) -> bytes:
    """Copie pour eBay : contraste et luminosité légèrement corrigés (photo terne ou sombre). Jamais de recadrage."""
    try:
        with Image.open(io.BytesIO(contenu)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            lum = ImageStat.Stat(im.convert("L")).mean[0]
            im = ImageOps.autocontrast(im, cutoff=0.5, preserve_tone=True)
            if lum < 110:
                im = ImageEnhance.Brightness(im).enhance(min(1.35, 125 / max(lum, 1)))
            sortie = io.BytesIO()
            im.save(sortie, "JPEG", quality=92, optimize=True)
            return sortie.getvalue()
    except Exception:  # noqa: BLE001 — en cas de doute : la photo telle quelle
        return contenu
