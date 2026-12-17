"""Lecture d'un QR code ou d'un code-barres sur une photo (téléphone ordinaire, sans Zebra).

Le téléphone prend la photo avec son appareil photo (champ « fichier » du navigateur : pas besoin
de HTTPS ni d'application), la page l'envoie au logiciel qui lit le code ici avec zxing-cpp
(QR code, Code 128, DataMatrix…). Le code lu suit ensuite exactement le même chemin qu'un scan
du Zebra.
"""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

TAILLE_MAX = 15 * 1024 * 1024


class LectureImpossible(Exception):
    pass


def disponible() -> bool:
    try:
        import zxingcpp  # noqa: F401
        return True
    except ImportError:
        return False


def lire(contenu: bytes) -> list[str]:
    """Codes lus sur l'image, dans l'ordre, sans doublon (liste vide si aucun)."""
    try:
        import zxingcpp
    except ImportError as exc:
        raise LectureImpossible("Lecture par l'appareil photo indisponible sur ce PC (module zxing-cpp absent).") from exc
    from PIL import Image, ImageOps
    if not contenu or len(contenu) > TAILLE_MAX:
        raise LectureImpossible("Photo vide ou trop lourde.")
    try:
        image = ImageOps.exif_transpose(Image.open(BytesIO(contenu)))
        image = image.convert("L")
    except Exception as exc:  # noqa: BLE001 — fichier qui n'est pas une image
        raise LectureImpossible("Ce fichier n'est pas une photo lisible.") from exc
    codes: list[str] = []
    # Photo telle quelle, puis contraste renforcé, puis réduite (un QR très grand ou flou se lit mieux ainsi).
    essais = [image, ImageOps.autocontrast(image, cutoff=2)]
    if max(image.size) > 1400:
        reduite = image.copy()
        reduite.thumbnail((1200, 1200))
        essais.append(reduite)
    for essai in essais:
        for r in zxingcpp.read_barcodes(essai):
            texte = (r.text or "").strip()
            if r.valid and texte and texte not in codes:
                codes.append(texte)
        if codes:
            break
    return codes


def verifier_exe(image: str, rapport: str) -> int:
    """Contrôle de fabrication (lancer.py --verifier-qr) : lecture d'une photo d'étiquette depuis l'exe."""
    resultat = {"ok": False, "codes": [], "erreur": None}
    try:
        resultat["codes"] = lire(Path(image).read_bytes())
        resultat["ok"] = bool(resultat["codes"])
    except Exception as exc:  # noqa: BLE001
        resultat["erreur"] = f"{type(exc).__name__}: {exc}"
    Path(rapport).write_text(json.dumps(resultat, ensure_ascii=False), encoding="utf-8")
    return 0 if resultat["ok"] else 1
