"""Factures fournisseurs en PDF : un tableau avec une ligne par Mac (ou par groupe de Mac identiques).

Exemple type : facture pro forma Foxway (colonnes « Product Name », « Appearance »,
« Functionality », « CPU », « RAM », « Drive », « Battery status », « Keyboard »,
« Color », « PC Fault Descriptions », « Units », « Price », « Total »).

Ce qui est lu est seulement ce que la facture écrit :
- le modèle Apple est retrouvé dans la base Apple à partir du nom (« MacBook Pro
  (13" 2016, 2 TBT3) » -> A1708, 2016) ; s'il reste un doute, la ligne le dit ;
- le grade écrit par le fournisseur (« Grade D », « No Power », « Working »…) est gardé
  TEL QUEL sur chaque Mac (« grade fournisseur ») et affiché partout ;
- le grade A/B/C/HS du Mac (proposé pour ses pièces au démontage) n'est repris que du
  grade d'ASPECT (Appearance) : un état de fonctionnement n'est pas un grade d'aspect ;
- le prix d'achat de chaque Mac est le prix unitaire de sa ligne (rien n'est réparti) ;
- les frais (transport…) et les totaux servent au contrôle et à la palette.
"""

from __future__ import annotations

import io
import json
import re
import sqlite3

from . import apple

# En-têtes reconnues (anglais ou français), comparées après apple.normaliser.
ENTETES = {
    "produit": ["product name", "product", "description", "item", "article", "designation", "model", "modele", "produit"],
    "aspect": ["appearance", "cosmetic", "cosmetic grade", "aspect", "grade esthetique", "etat esthetique"],
    "fonction": ["functionality", "functional", "functional grade", "fonctionnement", "fonctionnalite"],
    "grade": ["grade"],
    "cpu": ["cpu laptops", "cpu", "processor", "processeur"],
    "ram": ["ram", "memory", "memoire"],
    "disque": ["drive", "storage", "hdd", "stockage", "disque"],
    "batterie": ["battery status", "battery", "batterie", "etat batterie"],
    "clavier": ["keyboard", "clavier", "layout"],
    "couleur": ["color", "colour", "couleur"],
    "defaut": ["pc fault descriptions", "fault descriptions", "fault description", "faults", "fault", "defaut",
               "defauts", "remarks", "comment", "comments"],
    "defaut2": ["pc additional fault", "additional fault", "additional faults", "autre defaut"],
    "ecran": ["lcd graphics array", "lcd", "display", "ecran"],
    "gpu": ["gpu laptops", "gpu", "graphics"],
    "serie": ["serial", "serial number", "sn", "s n", "imei", "numero de serie", "n serie"],
    "quantite": ["units", "unit", "qty", "quantity", "quantite", "qte", "pcs", "nombre"],
    "prix": ["price", "unit price", "prix", "prix unitaire", "pu", "price eur"],
    "total": ["total", "amount", "montant", "line total"],
}

# Claviers : codes fournisseurs -> disposition (liste produits.CLAVIERS).
CLAVIERS = {
    "USA": "QWERTY (US)", "US": "QWERTY (US)", "INT": "QWERTY (International)",
    "UK": "QWERTY (UK)", "GBR": "QWERTY (UK)", "ENG": "QWERTY (UK)",
    "DEU": "QWERTZ (DE/CH)", "GER": "QWERTZ (DE/CH)", "DE": "QWERTZ (DE/CH)", "CHE": "QWERTZ (DE/CH)",
    "SUI": "QWERTZ (DE/CH)", "SWISS": "QWERTZ (DE/CH)",
    "FRA": "AZERTY (FR)", "FR": "AZERTY (FR)", "BEL": "AZERTY (FR)",
    "ITA": "QWERTY (IT)", "IT": "QWERTY (IT)", "ESP": "QWERTY (ES)", "ES": "QWERTY (ES)", "SPA": "QWERTY (ES)",
    "SCA": "QWERTY (Scandinave)", "SWE/FIN": "QWERTY (Scandinave)", "SWE": "QWERTY (Scandinave)",
    "FIN": "QWERTY (Scandinave)", "NOR": "QWERTY (Scandinave)", "DNK": "QWERTY (Scandinave)",
    "DAN": "QWERTY (Scandinave)", "NORDIC": "QWERTY (Scandinave)",
    "ARABIC": "Arabe", "ARA": "Arabe",
}

_FAMILLES = [("macbook pro", "MacBook Pro"), ("macbook air", "MacBook Air"), ("macbook", "MacBook")]
_MOTS_NOMBRES = {"two": 2, "deux": 2, "four": 4, "quatre": 4}
_RE_POUCES = re.compile(r"(?<![\d.,])(1[1-7](?:[.,]\d)?)\s*(?:\"|''|”|″|-?\s*inch(?:es)?\b|pouces?\b|in\b)", re.I)
_RE_ANNEE = re.compile(r"(?<!\d)(20[0-3]\d)(?!\d)")
_RE_PORTS = re.compile(r"\b(\d|two|four|deux|quatre)\s*(?:x\s*)?(?:tbt\s*3|tb\s*3|thunderbolt)", re.I)
_RE_PUCE = re.compile(r"\b(M[1-5])(?:\s*(Pro|Max|Ultra))?\b")
_RE_REFERENCE = re.compile(r"(?<![A-Z0-9])A\s?(\d{4})(?![0-9])", re.I)
_RE_NOMBRE = re.compile(r"-?\d[\d\s.,]*")


def _cellule(x) -> str:
    """Texte d'une case sur une ligne (« Core i5-\n6360U » -> « Core i5-6360U »)."""
    return " ".join(re.sub(r"(?<=[A-Za-z0-9])-\s*\n\s*", "-", str(x or "")).split())


def montant(texte) -> float | None:
    """« 5 205,00 », « 1.234,50 », « 45.05 », « 44,50 € » -> nombre."""
    t = str(texte or "").replace("\u00a0", " ").replace("€", "").replace("EUR", "").strip()
    m = _RE_NOMBRE.search(t)
    if not m:
        return None
    brut = m.group(0).replace(" ", "")
    if "," in brut and "." in brut:
        brut = brut.replace(".", "").replace(",", ".") if brut.rfind(",") > brut.rfind(".") else brut.replace(",", "")
    elif "," in brut:
        entier, _, dec = brut.rpartition(",")
        brut = f"{entier.replace(',', '')}.{dec}" if len(dec) <= 2 else brut.replace(",", "")
    try:
        return round(float(brut), 2)
    except ValueError:
        return None


def _colonnes(entete: list) -> dict[str, int]:
    colonnes: dict[str, int] = {}
    noms = [apple.normaliser(_cellule(c)) for c in entete]
    for champ, mots in ENTETES.items():          # d'abord les correspondances exactes
        for i, nom in enumerate(noms):
            if nom and nom in mots and i not in colonnes.values() and champ not in colonnes:
                colonnes[champ] = i
    for champ, mots in ENTETES.items():          # puis « commence par » (« Battery status » …)
        if champ in colonnes:
            continue
        for i, nom in enumerate(noms):
            if nom and i not in colonnes.values() and any(nom.startswith(m + " ") for m in mots if len(m) > 2):
                colonnes[champ] = i
                break
    return colonnes


def _est_entete(ligne: list) -> dict[str, int] | None:
    c = _colonnes(ligne)
    return c if "produit" in c and ("quantite" in c or "prix" in c) else None


# --------------------------------------------------------------------------
# Lecture du PDF
# --------------------------------------------------------------------------

def tableaux_pdf(contenu: bytes) -> tuple[str, list[list[list[str]]]] | None:
    """(texte, tableaux page par page) ; None si pdfplumber n'est pas disponible."""
    try:
        import pdfplumber
    except ImportError:
        return None
    textes, tableaux = [], []
    with pdfplumber.open(io.BytesIO(contenu)) as pdf:
        for page in pdf.pages:
            textes.append(page.extract_text() or "")
            # Une ligne coupée par le saut de page n'a pas de trait en bas (ou en haut) :
            # on ajoute ces traits aux bords des colonnes pour ne perdre aucune ligne.
            verticales = [r for r in list(page.rects) + list(page.lines)
                          if abs(r["x1"] - r["x0"]) < 2 and r["bottom"] - r["top"] > 5]
            reglages = {"explicit_horizontal_lines": [min(r["top"] for r in verticales),
                                                      max(r["bottom"] for r in verticales)]} if verticales else {}
            try:
                trouves = page.extract_tables(reglages)
            except Exception:   # noqa: BLE001 — mise en page inattendue : lecture standard
                trouves = page.extract_tables()
            for t in trouves:
                tableaux.append([[("" if c is None else str(c)) for c in ligne] for ligne in t])
    return "\n".join(textes), tableaux


def _lignes_articles(tableaux) -> tuple[list[str], dict[str, int], list[list[str]], int | None]:
    """Repère le tableau des articles (même s'il continue sur plusieurs pages) et recolle
    les lignes coupées par un saut de page."""
    entete, colonnes, lignes, total_unites = [], {}, [], None
    largeur = 0
    for tableau in tableaux:
        debut = 0
        if not colonnes:
            for i, ligne in enumerate(tableau[:3]):
                c = _est_entete(ligne)
                if c:
                    entete, colonnes, largeur, debut = ligne, c, len(ligne), i + 1
                    break
            if not colonnes:
                continue
        elif tableau and _est_entete(tableau[0]):
            debut = 1                               # en-tête répété sur chaque page
        elif not tableau or len(tableau[0]) != largeur:
            continue                                # autre tableau (services, totaux…)
        for ligne in tableau[debut:]:
            ligne = (list(ligne) + [""] * largeur)[:largeur]
            val = lambda champ, ligne=ligne: _cellule(ligne[colonnes[champ]]) if champ in colonnes else ""  # noqa: E731
            if not any(_cellule(x) for x in ligne):
                continue
            chiffres = [val(k) for k in ("quantite", "prix", "total")]
            if not val("produit") and val("quantite") and not val("prix"):
                total_unites = int(montant(val("quantite")) or 0) or None   # ligne de total « 111 »
                continue
            if not any(chiffres) and lignes:
                # Suite d'une ligne coupée par le saut de page : on recolle chaque cellule.
                precedente = lignes[-1]
                for i, x in enumerate(ligne):
                    if _cellule(x):
                        precedente[i] = (precedente[i] + "\n" + str(x)).strip()
                continue
            lignes.append(ligne)
    return entete, colonnes, lignes, total_unites


def _entete_facture(texte: str) -> dict:
    infos: dict = {}
    m = re.search(r"(?:pro\s*forma\s+)?invoice(?:\s+(?:no|nr|number|n°))?\s*:?\s*([A-Z0-9][A-Z0-9-]{3,})", texte, re.I) \
        or re.search(r"facture(?:\s+pro\s*forma)?\s*(?:n°|no|num[ée]ro)?\s*:?\s*([A-Z0-9][A-Z0-9-]{3,})", texte, re.I)
    if m:
        infos["numero"] = m.group(1)
    infos["pro_forma"] = bool(re.search(r"pro\s*forma", texte, re.I))
    m = re.search(r"(?:invoice|facture)[^\n]{0,30}?date\s*:?\s*(\d{1,2})[./-](\d{1,2})[./-](20\d\d)", texte, re.I) \
        or re.search(r"\bdate\s*:?\s*(\d{1,2})[./-](\d{1,2})[./-](20\d\d)", texte, re.I)
    if m:
        infos["date"] = f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    m = re.search(r"beneficiary\s*:?\s*([^\n]+)", texte, re.I) \
        or re.search(r"powered by\s+([^\n]+)", texte, re.I) \
        or re.search(r"(?:supplier|vendor|seller|fournisseur)\s*:\s*([^\n]+)", texte, re.I)
    if m:
        infos["fournisseur"] = _cellule(m.group(1))[:80]
    elif re.search(r"\bfoxway\b", texte, re.I):
        infos["fournisseur"] = "Foxway"
    m = re.search(r"\bcurrency\b\s*:?\s*([A-Z]{3})\b", texte)
    infos["devise"] = m.group(1) if m else ("EUR" if "€" in texte or "EUR" in texte else None)
    for cle, motif in (("total_net", r"net total\s*:?\s*([\d\s.,]+)"), ("tva", r"vat[^\n]{0,12}?%\s*:?\s*([\d\s.,]+)"),
                       ("total", r"(?:gross total|total ttc|grand total)\s*:?\s*([\d\s.,]+)")):
        m = re.search(motif, texte, re.I)
        if m:
            infos[cle] = montant(m.group(1).split("\n")[0])
    return infos


def _frais(tableaux, texte: str) -> list[dict]:
    """Lignes de services (transport…) : tableau « Service | Price »."""
    frais = []
    for tableau in tableaux:
        if not tableau or len(tableau[0]) > 4:
            continue
        noms = [apple.normaliser(_cellule(c)) for c in tableau[0]]
        if not noms or noms[0] not in ("service", "services", "frais", "shipping"):
            continue
        for ligne in tableau[1:]:
            libelle, valeur = _cellule(ligne[0]), montant(ligne[-1])
            if libelle and valeur:
                frais.append({"libelle": libelle, "montant": valeur,
                              "type": "transport" if re.search(r"ship|transport|freight|livraison|delivery", libelle, re.I)
                              else "autre"})
    return frais


# --------------------------------------------------------------------------
# Modèle Apple d'après le nom écrit sur la facture
# --------------------------------------------------------------------------

def modele_depuis_nom(conn, nom: str) -> dict:
    """« Apple MacBook Pro (13" 2016, 2 TBT3) » -> {reference: A1708, annee: 2016, modele_id: …}.

    Ne choisit que si la base Apple ne laisse aucun doute ; sinon renvoie les références possibles.
    """
    texte = _cellule(nom)
    ref = _RE_REFERENCE.search(texte)
    if ref:
        return {"reference": f"A{ref.group(1)}", "annee": None, "modele_id": None, "possibles": []}
    p661 = apple.piece_661(texte)  # numéro de pièce Apple 661-… : la (ou les) référence(s) qu'il désigne
    if p661 and p661["references"]:
        seule = apple.reference_depuis_661(texte)
        return {"reference": seule, "annee": None, "modele_id": None, "possibles": [] if seule else p661["references"]}
    bas = texte.lower()
    famille = next((f for cle, f in _FAMILLES if cle in bas), None)
    if not famille:
        return {"reference": None, "annee": None, "modele_id": None, "possibles": []}
    p = _RE_POUCES.search(texte)
    pouces = float(p.group(1).replace(",", ".")) if p else None
    a = _RE_ANNEE.search(texte)
    annee = int(a.group(1)) if a else None
    ports = _RE_PORTS.search(texte)
    nb_ports = None
    if ports:
        mot = ports.group(1).lower()
        nb_ports = int(mot) if mot.isdigit() else _MOTS_NOMBRES.get(mot)
    puce = _RE_PUCE.search(texte)
    periode = "début" if re.search(r"\bearly\b|\bdébut\b", bas) else (
        "mi-" if re.search(r"\bmid\b|\bmi-", bas) else ("fin" if re.search(r"\blate\b|\bfin\b", bas) else None))

    candidats = []
    for m in conn.execute("SELECT * FROM apple_modeles"):
        fam = m["famille"] or ""
        if famille == "MacBook Pro" and not fam.startswith("MacBook Pro"):
            continue
        if famille != "MacBook Pro" and fam != famille:
            continue
        if pouces and m["pouces"] and abs(float(m["pouces"]) - pouces) > 0.8:
            continue
        if annee and m["annee"] != annee:
            continue
        candidats.append(m)

    def filtrer(liste, garder):
        reste = [m for m in liste if garder(m)]
        return reste or liste
    if nb_ports:
        mot = {2: "deux", 4: "quatre"}.get(nb_ports)
        candidats = filtrer(candidats, lambda m: mot is not None and mot in (m["periode"] or ""))
    if puce:
        candidats = filtrer(candidats, lambda m: puce.group(1) in (m["periode"] or "") + (m["nom_apple"] or ""))
    elif any("M" in (m["periode"] or "")[:2] for m in candidats):
        candidats = filtrer(candidats, lambda m: not re.match(r"M\d", m["periode"] or ""))
    if periode:
        candidats = filtrer(candidats, lambda m: (m["periode"] or "").startswith(periode))
    references = sorted({m["reference"] for m in candidats})
    if len(references) != 1:
        return {"reference": None, "annee": annee, "modele_id": None, "possibles": references}
    return {"reference": references[0], "annee": annee,
            "modele_id": candidats[0]["id"] if len(candidats) == 1 else None, "possibles": references}


def _processeur(conn, modele_id, cpu: str) -> int | None:
    """Processeur de la base Apple, seulement s'il est le seul de sa gamme (i5, i7…) pour ce modèle."""
    if not modele_id or not cpu:
        return None
    gamme = re.search(r"\b(i[3579]|m[357]|core\s*m)\b", cpu.lower().replace("-", " "))
    if not gamme:
        return None
    g = gamme.group(1).replace(" ", "")
    possibles = [p for p in conn.execute("SELECT id, nom FROM apple_processeurs WHERE modele_id = ?", (modele_id,))
                 if re.search(rf"\b{'core m' if g == 'corem' else g}\b", p["nom"].lower())]
    return possibles[0]["id"] if len(possibles) == 1 else None


def _go(texte: str) -> int | None:
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(TB|To|GB|Go)\b", texte or "", re.I)
    if not m:
        return None
    valeur = float(m.group(1).replace(",", "."))
    return int(valeur * 1024) if m.group(2).lower() in ("tb", "to") else int(valeur)


def _texte_utile(v: str) -> str:
    return "" if apple.normaliser(v) in ("", "not tested", "untested", "n a", "na", "none", "unboxed") else v


# --------------------------------------------------------------------------
# Lecture complète
# --------------------------------------------------------------------------

def lire(conn, contenu: bytes) -> dict | None:
    """Facture PDF -> {fournisseur, numero, date, devise, lignes, frais, totaux, controles}.

    None si le PDF n'a pas de tableau d'articles reconnu (on revient alors à la lecture
    ligne par ligne du texte).
    """
    lu = tableaux_pdf(contenu)
    if not lu:
        return None
    texte, tableaux = lu
    entete, colonnes, brutes, total_unites = _lignes_articles(tableaux)
    if not colonnes or not brutes:
        return None
    infos = _entete_facture(texte)
    lignes = []
    for n, brute in enumerate(brutes, start=1):
        v = {champ: _cellule(brute[i]) for champ, i in colonnes.items() if i < len(brute)}
        produit = re.sub(r"^apple\s+", "", v.get("produit", ""), flags=re.I)
        if not produit:
            continue
        quantite = int(montant(v.get("quantite")) or 0) if v.get("quantite") else 1
        prix = montant(v.get("prix"))
        total = montant(v.get("total"))
        modele = modele_depuis_nom(conn, produit)
        couleur = apple.trouver_couleur(conn, v.get("couleur")) if v.get("couleur") else None
        aspect = v.get("aspect") or ""
        fonction = v.get("fonction") or ""
        from .reception import lire_grade
        grade = lire_grade(aspect) if aspect else None
        if grade == "HS":
            grade = None                         # un aspect « D » ne dit pas que le Mac est hors service
        if not aspect and v.get("grade"):
            grade = lire_grade(v["grade"])
        if aspect and fonction:
            grade_fournisseur = f"{fonction} · aspect {aspect}"
        else:
            grade_fournisseur = fonction or aspect or v.get("grade") or None
        clavier_code = (v.get("clavier") or "").upper().replace(" ", "")
        disque = v.get("disque") or ""
        details = [
            ("Aspect", aspect), ("Fonctionnement", fonction), ("Processeur", _texte_utile(v.get("cpu", ""))),
            ("RAM", _texte_utile(v.get("ram", ""))), ("Disque", disque), ("Batterie", v.get("batterie", "")),
            ("Clavier", v.get("clavier", "")), ("Écran", v.get("ecran", "")),
            ("Défaut", v.get("defaut", "")), ("Autre défaut", v.get("defaut2", "")),
        ]
        details = [(k, x) for k, x in details if x]
        resume_texte = " · ".join(x for x in [
            produit, aspect and f"aspect {aspect}", fonction, _texte_utile(v.get("cpu", "")),
            _texte_utile(v.get("ram", "")), disque, v.get("couleur"), v.get("defaut"), v.get("defaut2"),
            f"{quantite} × {prix:.2f}".replace(".", ",") if prix is not None else None] if x)
        ligne = {
            "n": n, "source": resume_texte[:240], "quantite": quantite, "reference": modele["reference"],
            "couleur": couleur, "couleur_lue": couleur, "couleur_brute": None if couleur else (v.get("couleur") or None),
            "annee": modele["annee"], "modele_id": modele["modele_id"], "numero_serie": None, "grade": grade,
            "grade_brut": None, "grade_fournisseur": grade_fournisseur, "ignoree": False,
            # Données de facture (gardées sur chaque Mac créé)
            "produit_facture": produit, "references_possibles": modele["possibles"],
            "prix_unitaire": prix, "total_ligne": total,
            "ram_go": _go(v.get("ram", "")), "ssd_go": None if re.search(r"missing|destroy|absent|manquant|not tested|untested",
                                                                        disque, re.I) else _go(disque),
            "clavier": CLAVIERS.get(clavier_code) or (CLAVIERS.get(clavier_code.split("/")[0]) if clavier_code else None),
            "processeur_texte": _texte_utile(v.get("cpu", "")),
            "details_facture": details,
        }
        if v.get("serie"):
            ligne["numero_serie"] = v["serie"].upper().replace(" ", "")
        lignes.append(ligne)
    if not lignes:
        return None
    # Rangées par modèle puis couleur (pas dans l'ordre de la facture) : les Mac créés se suivent
    # par modèle et couleur. Le n° de ligne de la facture (« n ») reste affiché.
    lignes.sort(key=cle_modele_couleur)
    frais = _frais(tableaux, texte)
    facture = {**infos, "frais": frais, "total_unites": total_unites,
               "unites": sum(x["quantite"] for x in lignes),
               "total_articles": round(sum((x["prix_unitaire"] or 0) * x["quantite"] for x in lignes), 2),
               "colonnes": sorted(colonnes)}
    facture["controles"] = controler(facture, lignes)
    return {"facture": facture, "lignes": lignes}


def cle_modele_couleur(x: dict) -> tuple:
    """Ordre de rangement : référence Apple (A1708… toutes années ensemble), couleur, puis ligne de la facture.
    Sans référence : par nom de produit, après les autres."""
    ref = x.get("reference")
    nom = "" if ref else re.sub(r"\s+", " ", (x.get("produit_facture") or "").lower())
    return (ref is None, ref or "", nom, x.get("couleur") or x.get("couleur_brute") or "~", x.get("n") or 0)


def groupes_modele_couleur(lignes: list[dict], noms: dict | None = None) -> dict:
    """Nombre de Mac par (référence, couleur) pour les intertitres de l'aperçu."""
    from collections import Counter
    n = Counter()
    for x in lignes:
        if not x.get("ignoree"):
            n[titre_groupe(x, noms)] += int(x.get("quantite") or 0)
    return dict(n)


def titre_groupe(x: dict, noms: dict | None = None) -> str:
    """« MacBook Pro 13" A1708 — Argent » : toutes les années d'une même référence ensemble."""
    ref = x.get("reference")
    modele = (noms or {}).get(ref, ref) if ref else (x.get("produit_facture") or x.get("modele_libelle")
                                                      or "Modèle à préciser")
    couleur = x.get("couleur") or x.get("couleur_brute") or "couleur à préciser"
    return f"{modele} — {couleur}"


def controler(facture: dict, lignes: list[dict]) -> list[dict]:
    """Contrôles de cohérence : nombre de Mac, total des lignes, total de la facture."""
    ctrl = []
    unites = sum(int(x.get("quantite") or 0) for x in lignes)
    if facture.get("total_unites"):
        ok = facture["total_unites"] == unites
        ctrl.append({"ok": ok, "texte": f"{unites} Mac lus" + (" = " if ok else " ≠ ")
                     + f"{facture['total_unites']} annoncés par la facture"})
    faux = [x["n"] for x in lignes if x.get("prix_unitaire") is not None and x.get("total_ligne") is not None
            and abs(x["prix_unitaire"] * x["quantite"] - x["total_ligne"]) > 0.011]
    if faux:
        ctrl.append({"ok": False, "texte": "Quantité × prix ≠ total sur la/les ligne(s) " + ", ".join(map(str, faux[:10]))})
    sans_prix = [x["n"] for x in lignes if x.get("prix_unitaire") is None]
    if sans_prix:
        ctrl.append({"ok": False, "texte": f"{len(sans_prix)} ligne(s) sans prix unitaire"})
    if facture.get("total_net") is not None:
        attendu = round(facture["total_articles"] + sum(f["montant"] for f in facture.get("frais", [])), 2)
        ok = abs(attendu - facture["total_net"]) <= 0.02
        ctrl.append({"ok": ok, "texte": f"Articles {facture['total_articles']:.2f} + frais "
                     f"{sum(f['montant'] for f in facture.get('frais', [])):.2f} = {attendu:.2f}"
                     + (" = " if ok else " ≠ ") + f"total de la facture {facture['total_net']:.2f}"})
    return ctrl


def notes_mac(facture: dict | None, ligne: dict) -> str:
    """Texte gardé dans les notes du Mac : ce que dit la facture, sans interprétation."""
    tete = "Facture"
    if facture:
        tete += f" {facture.get('fournisseur') or ''}".rstrip()
        if facture.get("numero"):
            tete += f" n° {facture['numero']}"
    morceaux = [f"{tete} : {ligne.get('produit_facture') or ''}".strip()]
    morceaux += [f"{k} : {x}" for k, x in ligne.get("details_facture") or []]
    if ligne.get("prix_unitaire") is not None:
        morceaux.append(f"Prix : {ligne['prix_unitaire']:.2f} €".replace(".", ","))
    return " · ".join(morceaux)


def verifier_exe(chemin_pdf: str, chemin_rapport: str) -> int:
    """Contrôle de fabrication : l'exe lit une facture PDF (base temporaire, rien n'est gardé)."""
    import json
    import tempfile
    from pathlib import Path

    from . import db
    rapport: dict = {"ok": False}
    try:
        with tempfile.TemporaryDirectory() as dossier:
            chemin = str(Path(dossier) / "controle.db")
            db.initialiser(chemin)
            conn = db.connecter(chemin)
            try:
                lu = lire(conn, Path(chemin_pdf).read_bytes())
            finally:
                conn.close()
        if lu:
            rapport.update(numero=lu["facture"].get("numero"), unites=lu["facture"]["unites"],
                           references=[x["reference"] for x in lu["lignes"]],
                           controles=lu["facture"]["controles"])
            rapport["ok"] = bool(lu["lignes"]) and all(c["ok"] for c in lu["facture"]["controles"])
        else:
            rapport["erreur"] = "aucun tableau de facture reconnu"
    except Exception as exc:   # noqa: BLE001 — le rapport dit ce qui manque dans l'exe
        rapport["erreur"] = f"{type(exc).__name__}: {exc}"
    Path(chemin_rapport).write_text(json.dumps(rapport, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if rapport["ok"] else 1


def tracabilite(conn: sqlite3.Connection, lot_id: int, mac=None, piece=None) -> dict:
    """D'où vient l'objet, d'après la facture : fournisseur, n° et date de facture, réception, prix payé.

    Tout vient de la base (palette, import validé, fiche du Mac) ; rien n'est déduit.
    """
    from . import services
    lot = conn.execute("SELECT * FROM lots WHERE id = ?", (lot_id,)).fetchone()
    if not lot:
        return {"lignes": [], "document_id": None}
    facture = None
    for imp in conn.execute("SELECT facture FROM imports WHERE lot_id = ? AND facture IS NOT NULL"
                            " ORDER BY (statut = 'valide') DESC, id DESC", (lot_id,)):
        try:
            facture = json.loads(imp["facture"])
            break
        except (TypeError, ValueError):
            continue
    numero = lot["facture"] or (facture or {}).get("numero")
    lignes = [("Fournisseur", lot["fournisseur"])]
    if numero:
        lignes.append(("Facture", f"n° {numero}" + (" (pro forma)" if (facture or {}).get("pro_forma") else "")))
    if facture and facture.get("date"):
        lignes.append(("Date de facture", services.date_fr(facture["date"])))
    lignes.append(("Palette", f"{lot['code']} — reçue le {services.date_fr(lot['date_reception'])}"))
    if mac is not None:
        produit = (mac["notes"] or "").split(" · ")[0]
        if produit.startswith("Facture") and " : " in produit:
            lignes.append(("Ligne de facture", produit.split(" : ", 1)[1]))
        if mac["grade_fournisseur"]:
            lignes.append(("Grade fournisseur", mac["grade_fournisseur"]))
        if mac["prix_achat"] is not None:
            lignes.append(("Prix payé pour le Mac", f"{mac['prix_achat']:.2f} €".replace(".", ",")))
        if mac["demonte_le"]:
            lignes.append(("Démonté le", services.date_fr(mac["demonte_le"])))
    if piece is not None and piece["cree_le"]:
        lignes.append(("Pièce créée le", services.date_fr(piece["cree_le"]) + (f" par {piece['cree_par']}" if piece["cree_par"] else "")))
    docs = conn.execute("SELECT id, nom_origine FROM documents WHERE lot_id = ? ORDER BY id", (lot_id,)).fetchall()
    doc = next((d for d in docs if numero and str(numero) in d["nom_origine"]), None) \
        or next((d for d in docs if d["nom_origine"].lower().endswith(".pdf")), None)
    return {"lignes": lignes, "document_id": doc["id"] if doc else None, "document_nom": doc["nom_origine"] if doc else None}
