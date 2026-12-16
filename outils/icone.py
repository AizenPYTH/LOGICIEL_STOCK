"""Fabrique l'icône du logiciel (stock/static/logiciel.ico) : le carré ambre « SM » du menu.

Usage : python outils/icone.py [police JetBrains Mono Bold .ttf]
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

TAILLES = [16, 20, 24, 32, 40, 48, 64, 128, 256]
HAUT, BAS = (232, 173, 46), (185, 125, 5)   # #e8ad2e -> #b97d05, comme .carre-marque
ENCRE = (18, 13, 2)


def dessiner(police: str, cote: int = 1024) -> Image.Image:
    degrade = Image.new("RGB", (cote, cote))
    pixels = degrade.load()
    for y in range(cote):
        for x in range(cote):
            t = (x + y) / (2 * cote - 2)  # diagonale à 135°
            pixels[x, y] = tuple(round(a + (b - a) * t) for a, b in zip(HAUT, BAS))
    masque = Image.new("L", (cote, cote), 0)
    marge = round(cote * 0.04)
    ImageDraw.Draw(masque).rounded_rectangle((marge, marge, cote - marge, cote - marge), radius=round(cote * 0.2), fill=255)
    image = Image.new("RGBA", (cote, cote), (0, 0, 0, 0))
    image.paste(degrade, (0, 0), masque)
    dessin = ImageDraw.Draw(image)
    texte = ImageFont.truetype(police, round(cote * 0.43))
    dessin.text((cote / 2, cote / 2 + cote * 0.01), "SM", font=texte, fill=ENCRE, anchor="mm")
    return image


def main() -> None:
    police = sys.argv[1] if len(sys.argv) > 1 else "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Bold.ttf"
    grande = dessiner(police)
    sortie = Path(__file__).resolve().parent.parent / "stock" / "static" / "logiciel.ico"
    grande.resize((256, 256), Image.LANCZOS).save(sortie, sizes=[(t, t) for t in TAILLES])
    grande.resize((180, 180), Image.LANCZOS).save(sortie.with_name("logiciel.png"))
    print(sortie)


if __name__ == "__main__":
    main()
