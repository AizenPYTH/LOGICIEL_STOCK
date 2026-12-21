"""Catalogue des pièces iPhone (texte seulement) d'après les pages « Parts » publiques d'iFixit.

    python outils/catalogue_ifixit_iphone.py            # lit ifixit.com (API catégories + pages Parts)
    python outils/catalogue_ifixit_iphone.py DOSSIER    # pages déjà enregistrées (DOSSIER/<modèle>.html)

Compatibilité : un composant n'est rattaché qu'au modèle dont iFixit le range sous la page « Parts »
(compatibilité donnée par la source). Les images ne sont PAS copiées dans le dépôt : seules leurs
adresses le sont, Stock Mac les télécharge sur le PC pour un usage interne (identification).
"""

from __future__ import annotations

import html
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

SORTIE = Path(__file__).resolve().parent.parent / "stock" / "data" / "bibliotheque_iphone.json"
SOURCE = "iFixit (ifixit.com)"
LICENCE = "© iFixit — photos de la boutique, tous droits réservés"
AGENT = "StockMac/1.1 (catalogue de reference)"

# Ordre important : la première règle qui correspond l'emporte.
REGLES = [
    (r"adhesive|protector|grip glass|ihold|tool|kit only|charging cable|power adapter|usb-c to|lightning to|"
     r"mesh|gasket|screw|sticker|bracket set|cable bracket|foam|pads?$|test cable|case$|wallet|magsafe charger", None),
    (r"battery", "BAT"),
    (r"home button|touch id|face id|taptic|vibrator", "AUT"),
    (r"screen|display|lcd|digitizer|oled", "ECR"),
    (r"camera", "CAM"),
    (r"loudspeaker|earpiece|speaker", "HP"),
    (r"lightning connector|usb-c port|charging port|dock connector", "DCIN"),
    (r"antenna", "ANT"),
    (r"logic board|motherboard", "CM"),
    (r"microphone", "MIC"),
    (r"cable|flex|sensor|connector", "NAP"),
    (r"rear glass|back glass|rear case|rear housing|chassis|frame|button|sim card tray|sim tray|midframe", "COQ"),
]


def categorie(titre: str) -> str | None:
    t = titre.lower()
    for motif, code in REGLES:
        if re.search(motif, t):
            return code
    return None


def lire(url: str) -> bytes:
    requete = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(requete, timeout=60) as r:  # noqa: S310
        return r.read()


def modeles() -> list[str]:
    d = json.loads(lire("https://www.ifixit.com/api/2.0/categories/iPhone"))
    return [m for m in d.get("children") or [] if m.startswith("iPhone") and "Accessor" not in m]


def cartes(page: str) -> list[dict]:
    """Produits de la page Parts : titre, image, lien."""
    resultat = []
    for bloc in re.findall(r'data-sentry-component="ProductCard"(.*?)</a>', page, re.S):
        alt = re.search(r'<img alt="([^"]*)"', bloc)
        src = re.search(r'src="(https://cart-products\.cdn\.ifixit\.com/[^"]*)"', bloc)
        if alt and src:
            resultat.append({"titre": html.unescape(alt.group(1)).strip(), "image": html.unescape(src.group(1))})
    liens = list(dict.fromkeys(re.findall(r'href="(/products/[^"#?]*)"', page)))
    for c, lien in zip(resultat, liens):
        c["lien"] = "https://www.ifixit.com" + lien
    return resultat


def entrees_modele(modele: str, page: str) -> list[dict]:
    sorties = []
    for c in cartes(page):
        code = categorie(c["titre"])
        if not code or "lien" not in c:
            continue
        # « iPhone 13/13 mini Rear Camera » : iFixit la range sous les deux modèles, on garde celui de la page.
        sorties.append({
            "categorie_code": code, "nom": c["titre"], "numero_661": None,
            "references_verifiees": [modele.upper()], "references_non_verifiees": [], "annees": [],
            "appareil": "iPhone", "modele": modele,
            "source_nom": SOURCE, "source_url": c["lien"], "image_url": c["image"],
            "licence": LICENCE, "usage_commercial": "non",
        })
    return sorties


def main() -> None:
    dossier = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    pieces: list[dict] = []
    liste = sorted(p.stem for p in dossier.glob("*.html")) if dossier else modeles()
    for modele in liste:
        if dossier:
            page = (dossier / f"{modele}.html").read_text(encoding="utf-8")
        else:
            url = "https://www.ifixit.com/Parts/" + urllib.parse.quote(modele.replace(" ", "_"))
            try:
                page = lire(url).decode("utf-8", "replace")
            except Exception as exc:  # noqa: BLE001
                print(f"{modele} : {exc}", file=sys.stderr)
                continue
        e = entrees_modele(modele, page)
        print(f"{modele} : {len(e)}", file=sys.stderr)
        for x in e:   # même pièce rangée par iFixit sous plusieurs modèles : une fiche, tous les modèles
            deja = next((p for p in pieces if p["source_url"] == x["source_url"] and p["image_url"] == x["image_url"]), None)
            if deja:
                deja["references_verifiees"] = sorted(set(deja["references_verifiees"]) | set(x["references_verifiees"]))
            else:
                pieces.append(x)
    SORTIE.write_text(json.dumps({
        "source": "iFixit (ifixit.com) — pages « Parts » publiques, une par modèle d'iPhone",
        "date": date.today().isoformat(),
        "droits": "Images d'iFixit : tous droits réservés. Usage interne d'identification seulement, jamais dans une annonce.",
        "pieces": pieces}, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"{len(pieces)} pièces → {SORTIE}", file=sys.stderr)


if __name__ == "__main__":
    main()
