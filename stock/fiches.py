"""Fiches commerciales : titre et description d'annonce par type de pièce, écrits sans code.

Un modèle de fiche est un texte simple avec des champs entre accolades :

    # {titre}
    Compatible : {modele}.
    ## Spécifications techniques
    - Processeur : {processeur}
    - Mémoire intégrée : {ram}

Règles, pour ne jamais rien inventer :
- chaque champ vient des données enregistrées (base Apple, fiche du Mac, grade, origine) ;
- une ligne de description dont un champ est inconnu est retirée en entier (pas de
  « Processeur : » vide, pas de valeur supposée) ;
- dans un titre, un champ inconnu disparaît simplement ;
- la mémoire et le stockage d'une carte mère ne sont donnés que s'ils sont soudés
  (sinon ils ne sont pas vendus avec la carte) ; ceux d'un écran ou d'une batterie, jamais.

Mise en forme de la description : « # » titre, « ## » intertitre, « - » élément de liste,
ligne vide = nouveau paragraphe. Le texte est échappé : aucun code HTML n'est nécessaire.
"""

from __future__ import annotations

import html
import json
import re

from . import apple, produits, services

CHAMP = re.compile(r"\{([a-z_]+)\}")

# Nom du champ -> explication (affichée dans l'éditeur de fiches)
CHAMPS = {
    "titre": "Titre de l'annonce (dans la description)",
    "titre_auto": "Titre construit automatiquement (comme en version 1.0)",
    "original": "« ORIGINAL » seulement si l'origine Apple est prouvée, sinon rien",
    "type": "Nom de la pièce pour les titres (ex. Écran LCD Complet)",
    "piece": "Nom de la pièce (ex. Écran complet)",
    "famille": "Gamme (ex. MacBook Pro)",
    "pouces": "Taille d'écran (ex. 13\")",
    "reference": "Référence du Mac (ex. A1708)",
    "annee": "Année du modèle",
    "modele": "Modèle compatible complet (ex. Apple MacBook Pro 13\" A1708 2017)",
    "couleur": "Couleur (français)",
    "couleur_en": "Couleur (anglais, pour les titres)",
    "processeur": "Processeur complet (fréquence seulement si Apple la publie)",
    "processeur_court": "Processeur court pour les titres (ex. i5 2.3GHz)",
    "ram": "Mémoire soudée de la carte mère (ou capacité d'une barrette)",
    "ssd": "Stockage soudé de la carte mère (ou capacité d'un SSD)",
    "clavier": "Disposition du clavier (ex. AZERTY français)",
    "contenu": "Composants restés dans l'ensemble (top case…)",
    "grade": "Grade (A, B, C, HS)",
    "grade_titre": "« Grade A »… ou « HS Pour Pièces »",
    "grade_texte": "Texte du grade (Paramètres → eBay)",
    "etat": "État eBay",
    "origine": "Origine (Original Apple, compatible, inconnue…)",
    "phrase_origine": "« Pièce d'origine Apple, démontée… » ou « Pièce démontée… »",
    "caracteristiques": "Liste des caractéristiques enregistrées",
    "photos": "Phrase sur les photos (pièce exacte ou photo représentative)",
    "pied": "Pied de description (Paramètres → eBay)",
    "code": "Code du produit (PR-…)",
}

_DESCRIPTION_COMMUNE = """# {titre}
{phrase_origine}
Compatible : {modele}. Vérifiez la référence (A1xxx) gravée sous votre Mac.
## Caractéristiques
{caracteristiques}
## État
{grade_texte}
{photos}

{pied}"""

# Modèles livrés. Ils n'utilisent que des champs connus ; l'utilisateur peut les modifier.
FICHES_LIVREES: dict[str, dict] = {
    "*": {"titre": "{titre_auto}", "description": _DESCRIPTION_COMMUNE},
    "ECR": {"titre": "{titre_auto}", "description": """# {titre}
{phrase_origine}
Compatible : {modele}. Vérifiez la référence (A1xxx) gravée sous votre Mac.
## Écran
- Taille : {pouces}
- Couleur du capot : {couleur}
- Référence du Mac : {reference}
- Année du modèle : {annee}
## État
{grade_texte}
{photos}

{pied}"""},
    "CM": {"titre": "{titre_auto}", "description": """# {titre}
{phrase_origine}
Compatible : {modele}. Vérifiez la référence (A1xxx) gravée sous votre Mac.
## Spécifications techniques
- Processeur : {processeur}
- Mémoire soudée sur la carte : {ram}
- Stockage soudé sur la carte : {ssd}
- Référence du Mac : {reference}
- Année du modèle : {annee}
## État
{grade_texte}
{photos}

{pied}"""},
    "TC": {"titre": "{titre_auto}", "description": """# {titre}
{phrase_origine}
Compatible : {modele}. Vérifiez la référence (A1xxx) gravée sous votre Mac.
## Top case
- Clavier : {clavier}
- Couleur : {couleur}
- Composants inclus : {contenu}
- Référence du Mac : {reference}
## État
{grade_texte}
{photos}

{pied}"""},
    "CLA": {"titre": "{titre_auto}", "description": """# {titre}
{phrase_origine}
Compatible : {modele}. Vérifiez la référence (A1xxx) gravée sous votre Mac.
## Clavier
- Disposition : {clavier}
- Référence du Mac : {reference}
## État
{grade_texte}
{photos}

{pied}"""},
    "BAT": {"titre": "{titre_auto}", "description": """# {titre}
{phrase_origine}
Compatible : {modele}. Vérifiez la référence (A1xxx) gravée sous votre Mac.
## Batterie
- Référence du Mac : {reference}
- Année du modèle : {annee}
## État
{grade_texte}
{photos}

{pied}"""},
}


def _attrs(pr) -> dict:
    try:
        return json.loads(pr["attributs"] or "{}")
    except (TypeError, ValueError):
        return {}


def fiche(conn, categorie_code: str) -> dict:
    """Modèle en vigueur pour ce type de pièce : celui de l'utilisateur, sinon celui livré."""
    ligne = conn.execute("SELECT * FROM fiches WHERE categorie_code = ?", (categorie_code,)).fetchone()
    livree = FICHES_LIVREES.get(categorie_code) or FICHES_LIVREES["*"]
    if ligne:
        return {"titre": ligne["titre"] or livree["titre"], "description": ligne["description"] or livree["description"],
                "personnalisee": True, "maj_le": ligne["maj_le"], "maj_par": ligne["maj_par"], "livree": livree}
    return {**livree, "personnalisee": False, "maj_le": None, "maj_par": None, "livree": livree}


def champs_inconnus(texte: str) -> list[str]:
    return sorted({m for m in CHAMP.findall(texte or "") if m not in CHAMPS})


def enregistrer(conn, operateur, categorie_code: str, titre: str, description: str) -> None:
    if not conn.execute("SELECT 1 FROM categories WHERE code = ?", (categorie_code,)).fetchone() and categorie_code != "*":
        raise services.ErreurMetier("Type de pièce inconnu.")
    inconnus = champs_inconnus(titre) + champs_inconnus(description)
    if inconnus:
        raise services.ErreurMetier("Champ(s) inconnu(s) : " + ", ".join("{" + x + "}" for x in inconnus)
                                    + ". Utilisez uniquement les champs de la liste.")
    if not (titre or "").strip() or not (description or "").strip():
        raise services.ErreurMetier("Le titre et la description ne peuvent pas être vides.")
    conn.execute(
        "INSERT INTO fiches (categorie_code, titre, description, maj_le, maj_par) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT(categorie_code) DO UPDATE SET titre = excluded.titre, description = excluded.description,"
        " maj_le = excluded.maj_le, maj_par = excluded.maj_par",
        (categorie_code, titre.strip(), description.strip(), services.maintenant(), operateur))
    services.journaliser(conn, operateur, f"FICHE {categorie_code}", "Fiche commerciale modifiée")


def reinitialiser(conn, operateur, categorie_code: str) -> None:
    conn.execute("DELETE FROM fiches WHERE categorie_code = ?", (categorie_code,))
    services.journaliser(conn, operateur, f"FICHE {categorie_code}", "Fiche commerciale remise d'origine")


# --------------------------------------------------------------------------
# Valeurs des champs : uniquement des données enregistrées
# --------------------------------------------------------------------------

def valeurs(conn, pr, titre: str | None = None, provenance_photos: str = "") -> dict[str, str]:
    """{champ: valeur} pour ce produit ; « » quand l'information n'est pas connue."""
    a = _attrs(pr)
    p = services.parametres(conn)
    code = pr["categorie_code"]
    categorie = conn.execute("SELECT * FROM categories WHERE id = ?", (pr["categorie_id"],)).fetchone()
    utiles = produits._attributs_utiles(categorie, a) if categorie else []
    pouces = f'{a["pouces"]:g}"'.replace(".", ",") if a.get("pouces") else ""
    ram = ssd = ""
    if code == "RAM" or (code == "CM" and "ram" in utiles and a.get("ram_soudee")):
        ram = f"{a['ram']} Go" if a.get("ram") else ""
    if code == "SSD" or (code == "CM" and "ssd" in utiles and a.get("ssd_soude")):
        ssd = f"{a['ssd']} Go" if a.get("ssd") else ""
    contenu = ""
    if code == "TC" and "contenu" in a:
        contenu = ", ".join(produits.noms_contenu(conn, a.get("contenu") or [])) or "aucun (top case nu)"
    from .ebay import produits_ebay
    from .ebay.compte import reglages
    titre_auto = produits.titre_ebay(conn, pr, p.get("titre_couleur_langue", "en"))
    grade = pr["grade"] or ""
    v = {
        "titre": titre or titre_auto,
        "titre_auto": titre_auto,
        "original": "ORIGINAL" if pr["origine"] == "apple" else "",
        "type": pr["nom_titre"] or pr["categorie"] or "",
        "piece": pr["categorie"] or "",
        "famille": a.get("famille") or "",
        "pouces": pouces,
        "reference": pr["reference"] or "",
        "annee": str(a["annee"]) if a.get("annee") else "",
        "modele": produits_ebay.modele_compatible(pr),
        "couleur": pr["couleur"] or "",  # seulement si la couleur distingue ce type de pièce
        "couleur_en": apple.couleur_en(conn, pr["couleur"], "en") or "",
        "processeur": (a.get("processeur_nom") or "") if code == "CM" else "",
        "processeur_court": (a.get("processeur") or "") if code == "CM" else "",
        "ram": ram,
        "ssd": ssd,
        "clavier": (a.get("clavier") or "") if code in ("CLA", "TC") else "",
        "contenu": contenu,
        "grade": grade,
        "grade_titre": "HS Pour Pièces" if grade == "HS" else (
            f"Grade {grade}" if grade and code in produits.GRADE_AFFICHE else ""),
        "grade_texte": produits_ebay.texte_grade(conn, grade) if grade == "HS" or code in produits.GRADE_AFFICHE
        else "Pièce d'occasion d'origine, testée fonctionnelle.",
        "etat": produits.condition_ebay(conn, grade),
        "origine": produits.ORIGINES.get(pr["origine"] or "inconnue", ""),
        "phrase_origine": ("Pièce d'origine Apple, démontée dans notre atelier." if pr["origine"] == "apple"
                           else "Pièce démontée dans notre atelier."),
        "caracteristiques": "",  # liste construite à part
        "photos": "",
        "pied": reglages(conn).get("ebay_pied_description", "") or "",
        "code": pr["code"],
    }
    if code in produits.ANNEES_DANS_TITRE and not a.get("annee") and pr["reference"]:
        # Pièce reçue seule : toutes les années de sa référence, et les autres MacBook qui prennent le même
        # écran d'après les numéros 661 (A1932 -> A2179). Jamais une compatibilité devinée.
        def _nom(ref):
            ms = apple.modeles(conn, reference=ref)
            ans = ", ".join(str(x) for x in apple.annees_reference(conn, ref))
            debut = " ".join(str(x) for x in [ms[0]["famille"] if ms else None,
                                              f'{ms[0]["pouces"]:g}"'.replace(".", ",") if ms and ms[0]["pouces"] else None,
                                              ref] if x)
            return f"{debut} ({ans})" if ans else debut
        compatibles = [_nom(pr["reference"])]
        if code == "ECR":
            compatibles += [_nom(r) for r in apple.references_meme_ecran(pr["reference"])]
        v["modele"] = "Apple " + " et ".join(compatibles)
        v["annee"] = ", ".join(str(x) for x in apple.annees_reference(conn, pr["reference"]))
    if str(pr["cle"]).startswith("UNIQUE|"):
        # Pièce avec un défaut noté (contrôle à la chaîne ou fiche) : il est écrit dans l'annonce, jamais caché.
        unique = conn.execute("SELECT dommage_note, defauts FROM pieces WHERE groupe_id = ? AND dommage = 1"
                              " ORDER BY id LIMIT 1", (pr["groupe_id"],)).fetchone()
        if unique and unique["dommage_note"]:
            note = unique["dommage_note"].rstrip(". ")
            v["grade_texte"] = (v["grade_texte"] + " " if v["grade_texte"] else "") + f"Défaut constaté : {note}. Voir photos."
            from .atelier import defauts_controle
            mots = [defauts_controle(code)[d][2] for d in (unique["defauts"] or "").split(",")
                    if d in defauts_controle(code)]
            if mots and v["titre_auto"] and "HS" not in v["titre_auto"] and code != "ECR":   # écran : déjà dans titre_ecran
                # Le défaut principal dans le titre (80 caractères max) : « Apple » est retiré s'il faut de la place.
                base = v["titre_auto"]
                essais = [f"{base} {' '.join(mots[:2])}", f"{base} {mots[0]}"]
                if base.startswith("Apple "):
                    essais += [f"{base[6:]} {' '.join(mots[:2])}", f"{base[6:]} {mots[0]}"]
                titre_long = next((t for t in essais if len(t) <= 80), None)
                if titre_long:
                    v["titre_auto"] = titre_long
                    v["titre"] = titre or titre_long
    if code == "ECR" and grade in ("A", "B", "C"):
        # Écran testé : il fonctionne parfaitement ; le grade ne parle que de l'aspect.
        v["phrase_origine"] = (("Écran complet d'origine Apple (dalle, capot, charnières et nappe), testé et contrôlé"
                                " dans notre atelier." if pr["origine"] == "apple"
                                else "Écran complet, testé et contrôlé dans notre atelier.")
                               + " La solution idéale pour remplacer un écran cassé, fissuré, rayé ou qui n'affiche plus :"
                               " l'écran se remplace en bloc, sans démonter la dalle.")
        esthetique = {
            "A": "Grade A : très bel état esthétique, traces d'usage très légères ou invisibles.",
            "B": "Grade B : bon état esthétique, légères traces d'usage visibles (micro-rayures, petites marques).",
            "C": "Grade C : marques d'usage visibles (rayures, chocs ou taches), visibles sur les photos."
                 " Idéal pour réparer à petit prix.",
        }[grade]
        v["grade_texte"] = (
            "✔ FONCTIONNE PARFAITEMENT : écran testé sur un MacBook avant la mise en vente. Il s'allume,"
            " l'image s'affiche normalement, le rétroéclairage et la nappe fonctionnent."
            f" Le grade ({grade}) concerne uniquement l'aspect esthétique, pas le fonctionnement. "
            + esthetique + (" " + v["grade_texte"].split("Défaut constaté :", 1)[1].join(["Défaut constaté :", ""])
                            if "Défaut constaté :" in v["grade_texte"] else ""))
    if provenance_photos == "piece" or (provenance_photos and str(pr["cle"]).startswith("UNIQUE|")):
        v["photos"] = "Les photos montrent la pièce exacte que vous recevrez."
    elif provenance_photos:
        v["photos"] = "Photos représentatives : vous recevrez une pièce de même référence, même couleur et même grade."
    return {k: (str(x).strip() if x is not None else "") for k, x in v.items()}


# --------------------------------------------------------------------------
# Rendu
# --------------------------------------------------------------------------

def rendre_titre(modele: str, v: dict) -> tuple[str, list[str]]:
    """Titre : champs inconnus retirés, espaces resserrés, 80 caractères au plus (coupé à un mot)."""
    absents = [m for m in CHAMP.findall(modele) if not v.get(m)]
    titre = CHAMP.sub(lambda m: v.get(m.group(1), ""), modele)
    titre = re.sub(r"\s+", " ", titre).strip(" -–·,")
    avertissements = []
    if len(titre) > 80:
        for jetable in ("Apple ", "MacBook "):
            if len(titre) > 80 and jetable in titre and v.get("famille") != jetable.strip():
                titre = titre.replace(jetable, "", 1)
        if len(titre) > 80:
            titre = titre[:80].rsplit(" ", 1)[0]
        avertissements.append("titre raccourci à 80 caractères")
    return titre, absents + avertissements


def rendre_description(conn, modele: str, v: dict, pr) -> tuple[str, list[str]]:
    """Description HTML. Une ligne dont un champ est inconnu est retirée en entier."""
    def e(x):
        return html.escape(x, quote=False)
    retirees = []
    blocs: list[str] = []
    liste: list[str] = []
    paragraphe: list[str] = []

    def fermer_liste():
        if liste:
            blocs.append("<ul>" + "".join(liste) + "</ul>")
            liste.clear()

    def fermer_paragraphe():
        if paragraphe:
            blocs.append("<p>" + "<br>".join(paragraphe) + "</p>")
            paragraphe.clear()

    for brute in (modele or "").splitlines():
        ligne = brute.rstrip()
        champs = CHAMP.findall(ligne)
        if ligne.strip() == "{caracteristiques}":
            fermer_paragraphe()
            fermer_liste()
            items = [f"<li><b>{e(n)} :</b> {e(val)}</li>" for n, val in produits.caracteristiques(conn, pr)]
            if items:
                blocs.append("<ul>" + "".join(items) + "</ul>")
            continue
        manquants = [c for c in champs if not v.get(c)]
        if manquants:
            retirees.append(ligne.strip())
            continue
        # Le gabarit est échappé d'abord (les accolades ne le sont pas), puis chaque valeur échappée est insérée.
        texte = CHAMP.sub(lambda m: e(v.get(m.group(1), "")), e(ligne))
        if not ligne.strip():
            fermer_paragraphe()
            fermer_liste()
        elif ligne.startswith("## "):
            fermer_paragraphe()
            fermer_liste()
            blocs.append(f'<h3 style="font-size:16px;margin:18px 0 6px">{texte[3:]}</h3>')
        elif ligne.startswith("# "):
            fermer_paragraphe()
            fermer_liste()
            blocs.append(f'<h2 style="font-size:18px;margin:0 0 10px">{texte[2:]}</h2>')
        elif ligne.startswith("- "):
            fermer_paragraphe()
            liste.append(f"<li>{texte[2:]}</li>")
        else:
            fermer_liste()
            paragraphe.append(texte)
    fermer_paragraphe()
    fermer_liste()
    from .ebay.compte import reglages
    r = reglages(conn)
    if r.get("ebay_gabarit", "boutique") != "simple":
        return rendre_boutique(conn, modele, v, pr, r), retirees
    corps = "\n".join(blocs)
    return ('<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.5;color:#222">\n'
            + corps + "\n</div>"), retirees


def pour_produit(conn, pr, provenance_photos: str = "", titre: str | None = None) -> dict:
    """Titre et description d'après la fiche du type de pièce, avec ce qui a été laissé de côté."""
    f = fiche(conn, pr["categorie_code"])
    v = valeurs(conn, pr, provenance_photos=provenance_photos)
    titre_calcule, absents_titre = rendre_titre(f["titre"], v)
    v["titre"] = titre or titre_calcule
    description, retirees = rendre_description(conn, f["description"], v, pr)
    return {"titre": titre_calcule, "description": description, "absents_titre": absents_titre,
            "lignes_retirees": retirees, "fiche_personnalisee": f["personnalisee"]}


# --------------------------------------------------------------------------
# Mise en page « boutique » (modèle SNOWOLF) : en-tête, titre, sections, tableau
# --------------------------------------------------------------------------

_P = 'style="margin:0 0 10px;font-size:14px;line-height:1.65;color:#1c2430"'
_NOTE = 'style="margin:0 0 10px;font-size:13px;line-height:1.6;color:#5a6a7c"'


def _section(ancre: str, titre: str, corps: str) -> str:
    return (f'<div id="{ancre}" style="margin:0 0 26px">'
            f'<h2 style="margin:0 0 12px;padding:0 0 6px;font-size:14px;font-weight:bold;text-transform:uppercase;'
            f'letter-spacing:.14em;color:#244b70;border-bottom:2px solid #244b70">{titre}</h2>{corps}</div>')


def _tableau(lignes: list[tuple[str, str]]) -> str:
    def e(x):
        return html.escape(str(x), quote=False)
    corps = "".join(
        f'<tr style="background:{"#f3f6f9" if i % 2 == 0 else "#ffffff"}">'
        f'<td style="width:40%;padding:12px 15px;border:1px solid #e5e9ed;font-size:13px;font-weight:bold;color:#244b70">{e(n)}</td>'
        f'<td style="padding:12px 15px;border:1px solid #e5e9ed;font-size:14px;color:#1c2430">{e(val)}</td></tr>'
        for i, (n, val) in enumerate(lignes))
    return f'<table style="width:100%;border-collapse:collapse;margin:0 0 6px" cellpadding="0" cellspacing="0">{corps}</table>'


def ecrans_identiques(pr) -> list[str]:
    """Autres références qui montent le même écran (numéros Apple 661-… communs), couleur comprise."""
    if pr["categorie_code"] != "ECR" or not pr["reference"]:
        return []
    autres: set[str] = set()
    for n in apple.table_661().values():
        refs = n.get("references") or []
        if pr["reference"] in refs and n.get("piece") == "ECR" and (
                not n.get("couleur") or not pr["couleur"] or n["couleur"] == pr["couleur"]):
            autres.update(x for x in refs if x != pr["reference"])
    return sorted(autres)


def rendre_boutique(conn, modele: str, v: dict, pr, r: dict) -> str:
    """Même fiche, présentée comme les annonces de la boutique : « # » titre, « ## » section,
    « - Nom : valeur » ligne du tableau. La compatibilité, la livraison et les retours sont ajoutés."""
    def e(x):
        return html.escape(str(x), quote=False)
    titre = v.get("titre", "")
    sections: list[list] = []          # [titre, [(type, contenu)]]
    compat: list[str] = []
    intro: list[str] = []
    for brute in (modele or "").splitlines():
        ligne = brute.rstrip()
        if not ligne.strip() or ligne.strip() == "{pied}":
            continue
        if ligne.strip() == "{caracteristiques}":
            if not sections:
                sections.append(["Caractéristiques", []])
            sections[-1][1] += [("ligne", (n, val)) for n, val in produits.caracteristiques(conn, pr)]
            continue
        if [c for c in CHAMP.findall(ligne) if not v.get(c)]:
            continue  # information inconnue : la ligne entière est retirée
        texte = CHAMP.sub(lambda m: v.get(m.group(1), ""), ligne)
        if ligne.startswith("# "):
            titre = texte[2:].strip() or titre
        elif ligne.startswith("## "):
            sections.append([texte[3:].strip(), []])
        elif texte.startswith("Compatible"):
            compat.append(texte)
        elif ligne.startswith("- "):
            nom, sep, valeur = texte[2:].partition(" : ")
            if not sections:
                sections.append(["Caractéristiques", []])
            sections[-1][1].append(("ligne", (nom.strip(), valeur.strip())) if sep else ("texte", texte[2:]))
        else:
            if not sections:
                intro.append(texte)        # avant le premier intertitre : phrase d'accroche sous le titre
            else:
                sections[-1][1].append(("texte", texte))
    nom = r.get("ebay_boutique_nom") or ""
    logo = (r.get("ebay_boutique_logo") or "").strip()
    morceaux = ['<div style="max-width:700px;margin:0 auto;border:1px solid #e5e9ed;background:#ffffff;'
                'font-family:Arial,Helvetica,sans-serif;color:#1c2430">']
    if nom or logo:
        morceaux.append('<div style="text-align:center;padding:22px 20px 16px;border-bottom:1px solid #e5e9ed">'
                        + (f'<img src="{html.escape(logo)}" alt="{e(nom)}" style="height:64px;width:auto;display:block;margin:0 auto 8px">'
                           if logo.startswith("https://") else "")
                        + (f'<div style="font-size:22px;font-weight:bold;letter-spacing:.2em;color:#0b2a4a">{e(nom)}</div>' if nom else "")
                        + (f'<div style="margin-top:4px;font-size:11px;letter-spacing:.28em;color:#5a6a7c">{e(r.get("ebay_boutique_slogan") or "")}</div>'
                           if r.get("ebay_boutique_slogan") else "") + "</div>")
    morceaux.append('<div style="padding:26px 28px 8px">')
    morceaux.append(f'<h1 style="margin:0 0 8px;text-align:center;font-size:24px;line-height:1.3;font-weight:bold;color:#0b2a4a">{e(titre)}</h1>')
    if r.get("ebay_boutique_accroche"):
        morceaux.append(f'<p style="margin:0 0 22px;text-align:center;font-size:12px;color:#8b95a5">{e(r["ebay_boutique_accroche"])}</p>')
    for t in intro:
        morceaux.append(f'<p style="margin:0 0 22px;text-align:center;font-size:14px;line-height:1.65;color:#1c2430">{e(t)}</p>')
    # La première section à tableau est « Caractéristiques », avec le type de pièce et le grade en tête.
    premiere = next((s for s in sections if any(t == "ligne" for t, _ in s[1])), None)
    if premiere is None:
        premiere = ["Caractéristiques", []]
        sections.insert(0, premiere)
    else:
        sections.remove(premiere)
        sections.insert(0, premiere)
        premiere[0] = "Caractéristiques"
    en_tete = [("Pièce", v["type"])] if v.get("type") else []
    if v.get("grade_titre"):
        en_tete.append(("Grade", v["grade_titre"]))
    noms = {n for t, (n, *_r) in [(t, x if t == "ligne" else ("",)) for t, x in premiere[1]] if t == "ligne"}
    premiere[1][:0] = [("ligne", x) for x in en_tete if x[0] not in noms]
    etat_vu = False
    for i, (nom_section, elements) in enumerate(sections):
        lignes = [x for t, x in elements if t == "ligne"]
        textes = [x for t, x in elements if t == "texte"]
        est_etat = nom_section.lower().startswith("état")
        if est_etat:
            etat_vu = True
            if v.get("grade_titre") and "—" not in nom_section:
                nom_section = f"{nom_section} — {v['grade_titre']}"
        if i == 0 and pr["origine"] == "apple" and lignes:
            lignes.append(("Authenticité", "Pièce d'origine Apple"))
        corps = "".join(f"<p {_P}>{e(t)}</p>" for t in textes if not (est_etat and t == v.get("photos")))
        if lignes:
            corps = _tableau(lignes) + corps if i == 0 else corps + _tableau(lignes)
        if est_etat and v.get("photos"):
            corps += f"<p {_NOTE}>{e(v['photos'])}</p>"
        if corps:
            morceaux.append(_section(f"section-{i + 1}", e(nom_section), corps))
        if i == 0:
            morceaux.append(_compatibilite(pr, v, compat))
    if not sections:
        morceaux.append(_compatibilite(pr, v, compat))
    if not etat_vu and (v.get("grade_texte") or v.get("photos")):
        corps = "".join(f"<p {_P}>{e(t)}</p>" for t in (v.get("grade_texte"), ) if t)
        corps += f"<p {_NOTE}>{e(v['photos'])}</p>" if v.get("photos") else ""
        morceaux.append(_section("etat", "État" + (f" — {e(v['grade_titre'])}" if v.get("grade_titre") else ""), corps))
    livraison = [r.get("ebay_texte_livraison") or ""]
    if pr["categorie_code"] == "ECR":
        livraison.append("Écran envoyé en colis rigide, calé et protégé : Colissimo suivi 5 €, Chronopost express 13 €,"
                         " Colissimo international 15 €.")
    if (r.get("ebay_tva") or "").strip():
        livraison.append(f"Vendeur professionnel : facture avec TVA ({r['ebay_tva'].strip()} %) fournie sur demande.")
    if any(livraison):
        morceaux.append(_section("livraison", "Livraison", "".join(f"<p {_P}>{e(t)}</p>" for t in livraison if t)))
    if r.get("ebay_texte_retours"):
        texte_ret = r["ebay_texte_retours"]
        jours = _jours_retour(r)
        if jours and jours != 30:      # le texte suit la vraie politique de retour choisie (14 jours…)
            texte_ret = texte_ret.replace("30 jours", f"{jours} jours")
        titre_ret = f"Retours — {jours} jours" if jours else ("Retours — 30 jours" if "30 jours" in texte_ret else "Retours")
        morceaux.append(_section("retours", titre_ret, f"<p {_P}>{e(texte_ret)}</p>"))
    if v.get("pied"):
        morceaux.append(f"<p {_NOTE}>{e(v['pied'])}</p>")
    morceaux.append("</div>")
    if nom:
        morceaux.append('<div style="padding:14px 20px;border-top:1px solid #e5e9ed;text-align:center;font-size:11px;'
                        f'font-weight:bold;letter-spacing:.22em;color:#244b70">{e(nom)}</div>')
    morceaux.append("</div>")
    return "\n".join(m for m in morceaux if m)


def _compatibilite(pr, v: dict, compat: list[str]) -> str:
    def e(x):
        return html.escape(str(x), quote=False)
    textes = list(compat)
    if not textes and v.get("modele"):
        textes.append(f"Compatible : {v['modele']}.")
    autres = ecrans_identiques(pr)
    if autres:
        textes.append("Écran identique, également compatible avec : " + ", ".join(autres) + ".")
    if not textes:
        return ""
    corps = "".join(f"<p {_P}>{e(t)}</p>" for t in textes)
    corps += f"<p {_NOTE}>Vérifiez la référence et le modèle exact de votre appareil avant commande.</p>"
    return _section("compatibilite", "Compatibilité", corps)


def _jours_retour(r) -> int | None:
    """Nombre de jours de la politique de retour choisie, lu dans son nom eBay (« 14 jours », « 30 days »)."""
    import json
    import re
    try:
        cache = json.loads(r.get("ebay_politiques_cache") or "{}")
    except ValueError:
        return None
    choisie = str(r.get("ebay_politique_retour") or "")
    for p in cache.get("retour") or []:
        if str(p.get("id")) == choisie:
            m = re.search(r"(\d+)\s*(?:jours|days)", p.get("nom") or "", re.I)
            return int(m.group(1)) if m else None
    return None

