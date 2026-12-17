"""Réception des palettes : lecture des listes fournisseurs et création des fiches Mac.

Sources acceptées : saisie directe (« 15 × A1707 Silver »), CSV, Excel (.xlsx),
PDF (factures, bons de livraison avec texte) et listes de numéros de série.

Rien n'est créé sans validation : l'analyse produit des lignes contrôlées par la
base Apple (référence inconnue, couleur qui n'existe pas pour ce modèle, numéro de
série en double…) que l'utilisateur corrige puis valide.
"""

from __future__ import annotations

import csv
import io
import json
import re

from . import apple
from .services import ErreurMetier, creer_mac, journaliser, maintenant

QUANTITE_MAX = 500

_ENTETES = {
    "reference": ["reference", "ref", "modele", "model", "model number", "numero de modele", "a number", "type"],
    "quantite": ["qte", "qty", "quantite", "quantity", "nombre", "nb", "pcs", "units", "unites", "qt"],
    "couleur": ["couleur", "color", "colour", "coloris"],
    "numero_serie": ["serie", "serial", "sn", "s n", "n serie", "numero de serie", "serial number", "no serie", "imei"],
    "annee": ["annee", "year", "millesime"],
    "grade": ["grade", "grading"],
}
# Colonnes lues seulement si le tableau n'a pas de colonne « Grade » (ex. « État : B »).
_ENTETES_SECOURS = {"grade": ["etat", "condition", "classe"]}

# Grade d'un Mac donné par le fournisseur (ou noté à la réception) : A, B, C ou HS.
GRADES_MAC = ("A", "B", "C", "HS")
_RE_GRADE = re.compile(r"\bgrade\s*:?\s*(A\s?[+-]?|B\s?[+-]?|C\s?[+-]?|D|E|HS)(?![A-Za-z0-9])", re.I)
_RE_HS = re.compile(r"(?<![A-Za-z0-9])(?:HS|H\.S\.?|pour pi[eè]ces|for parts)(?![A-Za-z0-9])", re.I)
_HS = {"HS", "H S", "HORS SERVICE", "D", "E", "POUR PIECES", "FOR PARTS", "PARTS", "PARTS ONLY", "BROKEN", "DEFECTUEUX", "NON FONCTIONNEL"}


def lire_grade(texte) -> str | None:
    """« Grade B », « b+ », « A- », « HS », « pour pièces », « D » -> A, B, C ou HS ; None si non reconnu."""
    brut = apple.normaliser(str(texte or "")).upper().replace("GRADE", "").strip(" :.-")
    if not brut:
        return None
    if brut in _HS:
        return "HS"
    lettre = re.fullmatch(r"([ABC])\s?[+-]?", brut) or re.fullmatch(r"([ABC])\s?(?:PLUS|MOINS)", brut)
    return lettre.group(1) if lettre else None

_RE_REFERENCE = re.compile(r"(?<![A-Z0-9])A\s?(\d{4})(?![0-9])", re.I)
_RE_SERIE = re.compile(r"(?<![A-Z0-9])[A-Z0-9]{10,12}(?![A-Z0-9])")
_RE_ANNEE = re.compile(r"(?<!\d)(20[0-3]\d)(?!\d)")
_RE_TAILLE = re.compile(r"(?<![\d.,])1[1-7](?:[.,]\d)?\s*(?:\"|''|”|pouces?\b|po\b|inch(?:es)?\b|in\b)", re.I)  # 13", 15 pouces
_RE_QTE = [
    re.compile(r"(?<![A-Za-z0-9.,])(\d{1,4})\s*[x×*](?![a-wyz])", re.I),                   # 15 × A1707, 15x
    re.compile(r"(?<![A-Za-z0-9])[x×*]\s*(\d{1,4})(?![\d])", re.I),                        # A1707 x 15
    re.compile(r"\b(?:q(?:te|té|ty|t)|quantit[eé]|quantity|nb|nombre)\.?\s*:?\s*(\d{1,4})\b", re.I),  # Qté 25
    re.compile(r"^\s*(\d{1,3})(?=\s|$)"),                                                # 25 A1466 …, 2 A1466
    re.compile(r"\b(\d{1,3})\s*(?:pcs|pc|pièces|pieces|unités|unites|units|u)\b", re.I),   # 25 pcs
]


def _serie_plausible(token: str, reference: str | None) -> bool:
    chiffres = sum(c.isdigit() for c in token)
    lettres = sum(c.isalpha() for c in token)
    if chiffres < 2 or lettres < 2:
        return False
    if reference and token == reference:
        return False
    return not token.startswith(("MACBOOK", "SILVER", "SPACE"))


def lire_ligne(conn, texte: str, n: int) -> dict | None:
    """« 15 × A1707 Silver » -> {quantite: 15, reference: A1707, couleur: Argent…}."""
    source = " ".join((texte or "").split())
    if not source:
        return None
    reste = source
    m = _RE_REFERENCE.search(source)
    reference = f"A{m.group(1)}" if m else None
    if m:
        reste = reste.replace(m.group(0), " ")
    series = [t for t in _RE_SERIE.findall(source.upper()) if _serie_plausible(t, reference)]
    for s in series:
        reste = re.sub(re.escape(s), " ", reste, flags=re.I)
    reste = _RE_TAILLE.sub(" ", reste)  # « 13 pouces » est une taille d'écran, pas une quantité
    quantite = None
    for motif in _RE_QTE:
        q = motif.search(reste)
        if q:
            quantite = int(q.group(1))
            reste = reste[:q.start()] + " " + reste[q.end():]
            break
    a = _RE_ANNEE.search(reste)
    annee = int(a.group(1)) if a and 2008 <= int(a.group(1)) <= 2035 else None
    if a and annee:
        reste = reste.replace(a.group(0), " ")
    g = _RE_GRADE.search(reste) or _RE_HS.search(reste)
    grade = lire_grade(g.group(1) if g and g.re is _RE_GRADE else (g.group(0) if g else None))
    if g:
        reste = reste[:g.start()] + " " + reste[g.end():]
    couleur = apple.trouver_couleur(conn, reste)
    return {"n": n, "source": source[:200], "quantite": quantite if quantite is not None else 1,
            "reference": reference, "couleur": couleur, "couleur_lue": couleur, "annee": annee, "modele_id": None,
            "numero_serie": series[0] if series else None, "grade": grade, "ignoree": False}


def _normaliser_entete(cellule) -> str:
    return apple.normaliser(str(cellule or ""))


def _colonnes(entete: list) -> dict[str, int]:
    colonnes: dict[str, int] = {}
    for i, cellule in enumerate(entete):
        nom = _normaliser_entete(cellule)
        if not nom:
            continue
        for champ, mots in _ENTETES.items():
            if champ in colonnes:
                continue
            if nom in mots or any(nom.startswith(m + " ") or nom.endswith(" " + m) for m in mots if len(m) > 2):
                colonnes[champ] = i
                break
    for champ, mots in _ENTETES_SECOURS.items():
        if champ not in colonnes:
            for i, cellule in enumerate(entete):
                if _normaliser_entete(cellule) in mots and i not in colonnes.values():
                    colonnes[champ] = i
                    break
    return colonnes


def lire_tableau(conn, lignes: list[list]) -> list[dict]:
    """Tableau (CSV, Excel) : avec en-têtes reconnues, chaque colonne est lue à part ; sinon ligne par ligne."""
    lignes = [[("" if c is None else str(c).strip()) for c in ligne] for ligne in lignes]
    lignes = [ligne for ligne in lignes if any(ligne)]
    colonnes, debut = {}, 0
    for i, ligne in enumerate(lignes[:15]):
        c = _colonnes(ligne)
        if "reference" in c or "numero_serie" in c:
            colonnes, debut = c, i + 1
            break
    resultat = []
    for i, ligne in enumerate(lignes[debut:], start=debut + 1):
        if not colonnes:
            lu = lire_ligne(conn, " ".join(ligne), i)
            if lu:
                resultat.append(lu)
            continue
        valeur = lambda champ: ligne[colonnes[champ]] if champ in colonnes and colonnes[champ] < len(ligne) else ""  # noqa: E731
        lu = lire_ligne(conn, " ".join(ligne), i)
        if lu is None:
            continue
        ref = _RE_REFERENCE.search(valeur("reference"))
        if ref:
            lu["reference"] = f"A{ref.group(1)}"
        qte = re.search(r"\d+", valeur("quantite").replace(" ", ""))
        if "quantite" in colonnes:
            lu["quantite"] = int(qte.group(0)) if qte else 1
        if valeur("couleur"):
            lu["couleur"] = apple.trouver_couleur(conn, valeur("couleur"))
            lu["couleur_brute"] = valeur("couleur") if not lu["couleur"] else None
            lu["couleur_lue"] = lu["couleur"]
        if "grade" in colonnes:
            lu["grade"] = lire_grade(valeur("grade"))
            lu["grade_brut"] = valeur("grade") if valeur("grade") and not lu["grade"] else None
        if "numero_serie" in colonnes:
            serie = valeur("numero_serie").upper().replace(" ", "")
            lu["numero_serie"] = serie or None
            if serie:
                lu["quantite"] = 1
        if valeur("annee"):
            an = _RE_ANNEE.search(valeur("annee"))
            lu["annee"] = int(an.group(1)) if an else None
        resultat.append(lu)
    return resultat


def lire_fichier(conn, nom: str, contenu: bytes) -> list[dict]:
    extension = (nom.rsplit(".", 1)[-1] if "." in nom else "").lower()
    if extension in ("xlsx", "xlsm"):
        try:
            import openpyxl
        except ImportError:
            raise ErreurMetier("Lecture Excel indisponible (module openpyxl absent).") from None
        try:
            classeur = openpyxl.load_workbook(io.BytesIO(contenu), read_only=True, data_only=True)
        except Exception:
            raise ErreurMetier(f"{nom} : fichier Excel illisible.") from None
        lignes = []
        for feuille in classeur.worksheets:
            lignes += [list(r) for r in feuille.iter_rows(values_only=True)]
        return lire_tableau(conn, lignes)
    if extension == "xls":
        raise ErreurMetier(f"{nom} : ancien format Excel (.xls). Enregistrez-le en .xlsx ou .csv depuis Excel.")
    if extension == "pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            raise ErreurMetier("Lecture PDF indisponible (module pypdf absent).") from None
        try:
            lecteur = PdfReader(io.BytesIO(contenu))
            texte = "\n".join((page.extract_text() or "") for page in lecteur.pages)
        except Exception:
            raise ErreurMetier(f"{nom} : PDF illisible.") from None
        if not texte.strip():
            raise ErreurMetier(f"{nom} : ce PDF ne contient pas de texte (document scanné). Saisissez la liste à la main.")
        return lire_texte(conn, texte)
    texte = None
    for encodage in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            texte = contenu.decode(encodage)
            break
        except UnicodeDecodeError:
            continue
    if texte is None:
        raise ErreurMetier(f"{nom} : format non reconnu.")
    if extension in ("csv", "tsv") or (texte.count(";") + texte.count("\t") + texte.count(",") > texte.count("\n")):
        try:
            dialecte = csv.Sniffer().sniff(texte[:4000], delimiters=";,\t")
            lignes = list(csv.reader(io.StringIO(texte), dialecte))
            if lignes and max(len(r) for r in lignes) > 1:
                return lire_tableau(conn, lignes)
        except csv.Error:
            pass
    return lire_texte(conn, texte)


def lire_texte(conn, texte: str) -> list[dict]:
    resultat = []
    for i, brut in enumerate((texte or "").splitlines(), start=1):
        lu = lire_ligne(conn, brut, i)
        if lu:
            resultat.append(lu)
    return resultat


# --------------------------------------------------------------------------
# Contrôle des lignes
# --------------------------------------------------------------------------

def verifier(conn, lignes: list[dict]) -> list[dict]:
    """Ajoute erreurs (bloquantes), avertissements et informations à chaque ligne."""
    series_vues: dict[str, int] = {}
    for ligne in lignes:
        ligne["erreurs"], ligne["avertissements"], ligne["infos"] = [], [], []
        ligne["couleurs_possibles"], ligne["modeles_possibles"] = [], []
        if ligne.get("ignoree"):
            continue
        ref = (ligne.get("reference") or "").upper() or None
        ligne["reference"] = ref
        serie = (ligne.get("numero_serie") or "").upper().replace(" ", "") or None
        ligne["numero_serie"] = serie
        if not ref and not serie:
            ligne["ignoree"] = True
            ligne["infos"].append("Ni référence (A1466…) ni numéro de série : ligne ignorée.")
            continue
        try:
            quantite = int(ligne.get("quantite") or 1)
        except (TypeError, ValueError):
            quantite = 0
        ligne["quantite"] = quantite
        if quantite < 1:
            ligne["erreurs"].append("Quantité incorrecte.")
        elif quantite > QUANTITE_MAX:
            ligne["erreurs"].append(f"Quantité de {quantite} : vérifiez (maximum {QUANTITE_MAX} par ligne).")
        elif quantite > 150:
            ligne["avertissements"].append(f"{quantite} Mac sur une seule ligne : vérifiez la quantité.")
        if serie:
            if quantite > 1:
                ligne["erreurs"].append("Un numéro de série correspond à un seul Mac : quantité 1.")
            if serie in series_vues:
                ligne["erreurs"].append(f"Numéro de série {serie} en double dans la liste (ligne {series_vues[serie]}).")
            else:
                series_vues[serie] = ligne["n"]
            deja = conn.execute("SELECT code FROM macs WHERE numero_serie = ?", (serie,)).fetchone()
            if deja:
                ligne["erreurs"].append(f"Numéro de série {serie} déjà enregistré ({deja['code']}).")
        if ligne.get("grade") not in GRADES_MAC:
            ligne["grade"] = None
            if ligne.get("grade_brut"):
                ligne["avertissements"].append(f"Grade « {ligne['grade_brut']} » non reconnu : laissé vide (A, B, C ou HS).")
        plusieurs = quantite > 1
        par_mac = "Mac par Mac (palette → Identifier les Mac, ou au diagnostic)"
        if not ref:
            ligne["avertissements"].append("Référence non indiquée : à préciser au diagnostic.")
            continue
        modeles = apple.modeles(conn, reference=ref)
        if not modeles:
            ligne["reference_absente"] = ref
            ligne["erreurs"].append(f"Référence {ref} inconnue de la base Apple. Corrigez-la, ou ajoutez ce modèle"
                                    " dans « Base de données Apple ».")
            continue
        ligne["modeles_possibles"] = [{"id": m["id"], "libelle": f"{m['periode'] or m['annee']}", "annee": m["annee"]}
                                      for m in modeles]
        couleurs = apple.couleurs_de(conn, ref)
        if ligne.get("annee"):
            de_lannee = [m for m in modeles if m["annee"] == int(ligne["annee"])]
            if not de_lannee:
                annees = sorted({m["annee"] for m in modeles if m["annee"]})
                ligne["erreurs"].append(f"{ref} n'existe pas en {ligne['annee']} (années connues : "
                                        f"{', '.join(map(str, annees))}).")
            else:
                modeles = de_lannee
        deduits = modeles  # années possibles d'après la liste seule (sans le choix fait dans l'aperçu)
        if ligne.get("modele_id"):
            choisi = [m for m in modeles if m["id"] == int(ligne["modele_id"])]
            modeles = choisi or modeles
        if len(modeles) == 1:
            couleurs = apple.couleurs_de(conn, ref, modeles[0]["id"])
        ligne["couleurs_possibles"] = couleurs
        couleur = ligne.get("couleur")
        if couleur and couleur not in couleurs:
            ligne["erreurs"].append(f"La couleur « {couleur} » n'existe pas pour {ref} : {', '.join(couleurs) or 'aucune connue'}.")
        elif not couleur and ligne.get("couleur_brute"):
            ligne["erreurs"].append(f"Couleur « {ligne['couleur_brute']} » non reconnue : choisissez-la dans la liste.")
        elif not couleur:
            if len(couleurs) == 1:
                ligne["couleur"] = couleurs[0]
                ligne["infos"].append(f"Couleur : {couleurs[0]} pour {'les ' + str(quantite) + ' Mac' if plusieurs else 'ce Mac'}"
                                      f" (seule couleur qui existe pour {ref}).")
            else:
                ligne["avertissements"].append(f"Couleur non indiquée : à préciser {par_mac}." if plusieurs
                                               else "Couleur non indiquée : à préciser (palette → Identifier les Mac,"
                                                    " ou au diagnostic).")
        elif plusieurs and len(couleurs) > 1:
            if couleur == ligne.get("couleur_lue"):
                ligne["infos"].append(f"{couleur} pour les {quantite} Mac : couleur indiquée par la liste du fournisseur.")
            else:
                ligne["avertissements"].append(
                    f"{couleur} sera donnée aux {quantite} Mac de cette ligne. Couleurs mélangées dans la palette : "
                    f"choisissez « À préciser » et donnez la couleur {par_mac}.")
        if couleur and len(modeles) > 1:
            avec = [m for m in modeles if couleur in apple.couleurs_de(conn, ref, m["id"])]
            modeles = avec or modeles
        if len(modeles) == 1:
            ligne["modele_id"] = modeles[0]["id"]
            ligne["modele_libelle"] = apple.libelle_modele(modeles[0])
            if plusieurs and len(deduits) > 1 and modeles[0] in deduits and not (couleur and len(
                    [m for m in deduits if couleur in apple.couleurs_de(conn, ref, m["id"])]) == 1):
                ligne["avertissements"].append(
                    f"{modeles[0]['periode'] or modeles[0]['annee']} sera donnée aux {quantite} Mac de cette ligne. "
                    f"Années mélangées : choisissez « À préciser » et donnez l'année {par_mac}.")
        else:
            ligne["modele_id"] = None
            annees = ", ".join(str(m["periode"] or m["annee"]) for m in modeles)
            ligne["avertissements"].append(f"Année à préciser {par_mac} ({annees})." if plusieurs
                                           else f"Année à préciser au diagnostic ({annees}).")
    return lignes


def resume(lignes: list[dict]) -> dict:
    actives = [x for x in lignes if not x.get("ignoree")]
    par_reference: dict[str, int] = {}
    for x in actives:
        cle = " ".join(v for v in [x.get("reference") or "Sans référence", x.get("couleur")] if v)
        par_reference[cle] = par_reference.get(cle, 0) + max(0, int(x.get("quantite") or 0))
    return {
        "macs": sum(max(0, int(x.get("quantite") or 0)) for x in actives),
        "lignes": len(actives),
        "ignorees": len(lignes) - len(actives),
        "erreurs": sum(len(x.get("erreurs", [])) for x in actives),
        "avertissements": sum(len(x.get("avertissements", [])) for x in actives),
        "par_reference": sorted(par_reference.items(), key=lambda kv: -kv[1]),
    }


# --------------------------------------------------------------------------
# Imports enregistrés (en attente de validation)
# --------------------------------------------------------------------------

def creer_import(conn, lot, source: str, lignes: list[dict]) -> int:
    lignes = verifier(conn, lignes)
    if not lignes:
        raise ErreurMetier("Aucune ligne lue : vérifiez le texte ou le fichier.")
    return conn.execute("INSERT INTO imports (lot_id, source, lignes, cree_le) VALUES (?, ?, ?, ?)",
                        (lot["id"], source, json.dumps(lignes, ensure_ascii=False), maintenant())).lastrowid


def lire_import(conn, import_id: int):
    ligne = conn.execute("SELECT * FROM imports WHERE id = ?", (import_id,)).fetchone()
    if not ligne:
        return None, []
    return ligne, json.loads(ligne["lignes"])


def mettre_a_jour_import(conn, import_id: int, lignes: list[dict]) -> list[dict]:
    lignes = verifier(conn, lignes)
    conn.execute("UPDATE imports SET lignes = ? WHERE id = ?", (json.dumps(lignes, ensure_ascii=False), import_id))
    return lignes


def valider_import(conn, operateur, lot, import_id: int, lignes: list[dict]) -> list[str]:
    """Crée les fiches Mac. Refuse tant qu'il reste une erreur."""
    imp = conn.execute("SELECT * FROM imports WHERE id = ? AND lot_id = ?", (import_id, lot["id"])).fetchone()
    if not imp:
        raise ErreurMetier("Import introuvable.")
    if imp["statut"] != "a_valider":
        raise ErreurMetier("Cet import a déjà été validé.")
    lignes = mettre_a_jour_import(conn, import_id, lignes)
    r = resume(lignes)
    if r["erreurs"]:
        raise ErreurMetier(f"Il reste {r['erreurs']} erreur(s) à corriger avant de créer les Mac.")
    if not r["macs"]:
        raise ErreurMetier("Aucun Mac à créer.")
    codes = []
    for x in lignes:
        if x.get("ignoree"):
            continue
        for _ in range(int(x["quantite"])):
            codes.append(creer_mac(conn, operateur, lot, x.get("numero_serie"), None, x.get("reference"),
                                   x.get("couleur"), x.get("modele_id"), x.get("grade")))
        if x.get("modele_id"):
            modele = apple.modele(conn, x["modele_id"])
            conn.execute(f"UPDATE macs SET modele = ? WHERE code IN ({','.join('?' * len(codes[-int(x['quantite']):]))})",
                         (apple.libelle_modele(modele), *codes[-int(x["quantite"]):]))
    conn.execute("UPDATE imports SET statut = 'valide', valide_le = ? WHERE id = ?", (maintenant(), import_id))
    if not lot["quantite_annoncee"]:
        conn.execute("UPDATE lots SET quantite_annoncee = (SELECT COUNT(*) FROM macs WHERE lot_id = ?) WHERE id = ?",
                     (lot["id"], lot["id"]))
    journaliser(conn, operateur, lot["code"], "Import validé",
                f"{len(codes)} Mac créés ({imp['source']}) : " + ", ".join(f"{n} × {k}" for k, n in r["par_reference"][:6]))
    return codes


def annuler_import(conn, import_id: int) -> None:
    conn.execute("UPDATE imports SET statut = 'annule' WHERE id = ? AND statut = 'a_valider'", (import_id,))
