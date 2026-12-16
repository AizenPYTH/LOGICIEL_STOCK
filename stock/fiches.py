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
        "grade_titre": "HS Pour Pièces" if grade == "HS" else (f"Grade {grade}" if grade else ""),
        "grade_texte": produits_ebay.texte_grade(conn, grade),
        "etat": produits.condition_ebay(conn, grade),
        "origine": produits.ORIGINES.get(pr["origine"] or "inconnue", ""),
        "phrase_origine": ("Pièce d'origine Apple, démontée dans notre atelier." if pr["origine"] == "apple"
                           else "Pièce démontée dans notre atelier."),
        "caracteristiques": "",  # liste construite à part
        "photos": "",
        "pied": reglages(conn).get("ebay_pied_description", "") or "",
        "code": pr["code"],
    }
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
