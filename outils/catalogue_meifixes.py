"""Construit stock/data/bibliotheque_pieces.json depuis le catalogue public de Meifixes (boutique Shopify).

    python outils/catalogue_meifixes.py [dossier_des_pages_json]

Sans argument, lit https://meifixes.com/products.json page par page (le catalogue public que la boutique
autorise à parcourir). Seul du TEXTE est écrit dans le dépôt (noms, numéros, références, adresses) ;
les images sont téléchargées plus tard sur le PC par « Importer le catalogue », jamais publiées ici.

Compatibilité « vérifiée » = références A… écrites par Meifixes dans le TITRE du produit (et les années
qu'il indique). Les références vues seulement dans les mots-clés ou le texte restent « non vérifiées ».
Droits : les conditions de Meifixes interdisent la reproduction sans accord écrit -> usage commercial « non ».
"""

from __future__ import annotations

import html
import json
import re
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

SORTIE = Path(__file__).resolve().parents[1] / "stock" / "data" / "bibliotheque_pieces.json"
SOURCE = "Meifixes (meifixes.com)"
LICENCE = "Tous droits réservés — CGU Meifixes : reproduction interdite sans accord écrit"

RE_REF = re.compile(r"\bA(1[0-9]{3}|2[0-9]{3}|3[0-9]{3})\b", re.I)
RE_NUMERO = re.compile(r"\b((?:661|923|821|820|922|076|604|607|613|630)-\d{4,5}(?:-[A-Z])?)\b", re.I)
RE_ANNEE = re.compile(r"\b(?:early|mid|late)?\s*(20[0-2][0-9])\b", re.I)

# (motif sur « type | titre », code de catégorie Stock Mac) — le premier qui correspond l'emporte.
REGLES = [
    (r"screw|adhesive|keycap|key cap|\bic\b|gasket|bracket|glass panel|sticker|tool|power adapter|"
     r"adapter with cable|laptop adapter|power supply|charger|rubber feet|\bfoot\b|cover only|thermal paste|"
     r"usb-?c to usb-?c|magsafe (power )?cable", None),
    (r"top ?case", "TC"),
    (r"bottom ?case|lower case", "COQ"),
    (r"full lcd assembly|display assembly|lcd assembly|full assembly|complete (lcd|screen|display)", "ECR"),
    (r"trackpad (flex )?cable|trackpad flex|touchpad cable", "NAPT"),
    (r"board (flex )?cable|board flex", "NAP"),
    (r"battery (flex |indicator )?(connector )?cable|battery flex", "NAPB"),
    (r"(lcd|lvds|edp|display|screen).{0,20}(cable|flex)", "NAPE"),
    (r"touch ?id", "TID"),
    (r"touch ?bar", "TB"),
    (r"\bfan\b", "VEN"),
    (r"heat ?sink", "DISS"),
    (r"keyboard", "CLA"),
    (r"trackpad|touchpad", "TRK"),
    (r"dc[ -]?in|dc jack|charging port", "DCIN"),
    (r"i/?o board|usb board|audio board|sd board|hdmi", "IO"),
    (r"magsafe|usb-?c (port|board)", "DCIN"),
    (r"speaker|subwoofer", "HP"),
    (r"microphone|\bmic\b", "MIC"),
    (r"battery", "BAT"),
    (r"logic ?board|motherboard|main ?board", "CM"),
    (r"wi-?fi|airport|bluetooth|network card", "AIR"),
    (r"antenna", "ANT"),
    (r"camera|webcam", "CAM"),
    (r"hinge", "CHA"),
    (r"\bssd\b|solid state", "SSD"),
    (r"lcd screen|lcd panel|led screen|panel only", "DAL"),
    (r"cable|flex", "NAP"),
]
# « W/ Touch Bar », « Without Touch ID »… décrivent le Mac, pas la pièce
RE_DESCRIPTEUR = re.compile(r"\b(w/o?|with(out)?)\s+touch\s*(bar|id)(\s*(and|&)\s*touch\s*(bar|id))?", re.I)


def texte(h: str | None) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h or ""))).strip()


def categorie(produit: dict) -> str | None:
    cle = RE_DESCRIPTEUR.sub(" ", f"{produit.get('product_type') or ''} | {produit.get('title') or ''}").lower()
    for motif, code in REGLES:
        if re.search(motif, cle):
            return code
    return None


APPLE = Path(__file__).resolve().parents[1] / "stock" / "data" / "apple_macbook.json"
REFS_MAC = {m["ref"] for m in json.loads(APPLE.read_text(encoding="utf-8"))["modeles"]}
# Numéros de modèle de MacBook absents de la base du logiciel (anciens modèles) — jamais un n° de batterie
REFS_MAC |= {"A1150", "A1151", "A1181", "A1211", "A1212", "A1226", "A1229", "A1237", "A1260", "A1261", "A1278",
             "A1280", "A1286", "A1297", "A1304", "A1342", "A1369", "A1370", "A1398", "A1425", "A1465", "A1466",
             "A1502", "A1534", "A1706", "A1707", "A1708", "A1932", "A1989", "A1990", "A2141", "A2159", "A2179",
             "A2251", "A2289", "A2337", "A2338", "A2442", "A2485", "A2681", "A2779", "A2780", "A2918", "A2941",
             "A2991", "A2992", "A3113", "A3114"}


def references(t: str) -> list[str]:
    """Références de MacBook connues de la base Apple (A1281, A2669… sont des numéros de batterie, pas des Mac)."""
    return sorted({"A" + m.group(1) for m in RE_REF.finditer(t or "")} & REFS_MAC)


def image_boutique(src: str) -> str:
    """Même image servie par l'adresse de la boutique, réduite à 800 px."""
    url = re.sub(r"^https://cdn\.shopify\.com/s/files/\d+/\d+/\d+/\d+/", "https://meifixes.com/cdn/shop/", src)
    return url + ("&" if "?" in url else "?") + "width=800"


def entrees(produits: list[dict]) -> list[dict]:
    resultat = []
    for p in produits:
        titre = (p.get("title") or "").strip()
        if not re.search(r"macbook", titre + " " + (p.get("product_type") or ""), re.I):
            continue
        code = categorie(p)
        if not code or not p.get("images"):
            continue
        verifiees = references(titre)
        if not verifiees:
            continue  # aucune référence écrite par la source : impossible de relier la photo à un Mac
        corps = texte(p.get("body_html"))
        autres = sorted(set(references(" ".join(p.get("tags") or []) + " " + corps)) - set(verifiees))
        numeros = sorted({m.group(1).upper() for m in RE_NUMERO.finditer(titre + " " + corps)})
        annees = sorted({int(m.group(1)) for m in RE_ANNEE.finditer(titre)})
        resultat.append({
            "categorie_code": code,
            "nom": titre[:200],
            "numero_661": ", ".join(numeros) or None,
            "references_verifiees": verifiees,
            "references_non_verifiees": autres,
            "annees": annees,
            "source_nom": SOURCE,
            "source_url": f"https://meifixes.com/products/{p['handle']}",
            "image_url": image_boutique(p["images"][0]["src"]),
            "licence": LICENCE,
            "usage_commercial": "non",
        })
    return resultat


def lire_pages(dossier: Path | None) -> list[dict]:
    produits: list[dict] = []
    if dossier:
        for f in sorted(dossier.glob("p*.json"), key=lambda x: int(re.sub(r"\D", "", x.stem) or 0)):
            produits += json.loads(f.read_text(encoding="utf-8"))["products"]
        return produits
    for page in range(1, 50):
        req = urllib.request.Request(f"https://meifixes.com/products.json?limit=250&page={page}",
                                     headers={"User-Agent": "StockMac/1.1 (catalogue de reference)"})
        with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
            lot = json.loads(r.read())["products"]
        if not lot:
            break
        produits += lot
        time.sleep(1)
    return produits


def main() -> None:
    dossier = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    produits = lire_pages(dossier)
    liste = entrees(produits)
    SORTIE.write_text(json.dumps({
        "source": SOURCE + " — catalogue public de la boutique",
        "date": date.today().isoformat(),
        "droits": "Images de Meifixes : tous droits réservés (leurs CGU interdisent la reproduction sans accord écrit)."
                  " Usage interne d'identification seulement, jamais dans une annonce. Demandez leur accord écrit avant"
                  " toute autre utilisation.",
        "produits_lus": len(produits),
        "pieces": liste,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(produits)} produits lus, {len(liste)} photos de référence retenues -> {SORTIE}")


if __name__ == "__main__":
    main()
