"""Contrôle à la voix : Wolfy comprend ce qu'on dit pendant le contrôle d'un écran ou d'un top case
(« grade A, petite tache en haut à gauche, coque parfaite, suivant ») et remplit le formulaire.

Modèle léger (Haiku) : quelques centimes pour une série. La réponse est un JSON imposé (grade, défauts…).
Rien n'est enregistré ici : la page remplit le formulaire et l'envoie comme un clic sur « Enregistrer et suivant ».
"""
from __future__ import annotations

import json

from . import assistant, atelier, db, produits
from .services import ErreurMetier

MODELE = "claude-haiku-5-5"
PRIX = {"entree": 0.10, "sortie": 0.50, "cache_ecriture": 0.125, "cache_lecture": 0.01}   # $ par million de tokens

CONSIGNES = """Tu es Wolfy, l'assistant de SNOWOLF (vendeur de pièces MacBook d'occasion sur eBay).
L'opérateur contrôle des pièces à la chaîne et te parle (dictée vocale, donc fautes de transcription possibles).
Tu COMPRENDS ce qu'il dit (tu ne recopies pas) et tu remplis le contrôle de la pièce affichée.

Règles :
- grade : A, B ou C (esthétique, la pièce fonctionne). Pour les écrans seulement, grades spéciaux :
  D = fonctionne mais bas de l'écran cassé (là où il y a écrit MacBook) ; N = nappe (dysfonctionne quand on la bouge) ;
  E = eau dans l'écran ; X = écran noir. « HS / ne marche pas » sans précision → etat "defectueux".
- defauts : uniquement les codes de la liste fournie. Ce qui ne rentre dans aucun code va dans "autre",
  en français propre et court, comme on l'écrirait dans une annonce (« tache en haut à gauche »).
  « coque parfaite », « rien à signaler » : aucun défaut sur ce point.
- Garde ce qui est déjà rempli (état actuel fourni) sauf si l'opérateur le change (« non, c'est un B »).
- incoherence : remplis-la si ce qui est dit ne va pas ensemble ou manque, par exemple : grade A avec écran fissuré
  ou grande tache, « HS » avec un grade A, grade C sans aucun défaut, grade D sur un top case, ou « suivant » sans grade.
  Une petite tache en grade A est discutable : signale-la comme question. Sinon laisse vide.
- suivant : vrai si l'opérateur dit « suivant », « au suivant », « valide », « enregistre »…
- annuler : vrai s'il veut revenir au précédent (« annule », « reviens au précédent »).
- reponse : une phrase TRÈS courte, dite à voix haute dans son casque : ce que tu as compris
  (« B, tache en haut à gauche. ») ou la question si incohérence (« Grade A avec une fissure, tu confirmes ? »).
  Si la phrase n'a rien à voir avec le contrôle, reponse brève et rien d'autre ne change."""


def _schema(codes: list[str]) -> dict:
    return {
        "type": "object",
        "properties": {
            "grade": {"type": "string", "enum": ["", "A", "B", "C", "D", "N", "E", "X"]},
            "etat": {"type": "string", "enum": ["fonctionnel", "defectueux"]},
            "defauts": {"type": "array", "items": {"type": "string", "enum": codes or ["aucun"]}},
            "autre": {"type": "string"},
            "incoherence": {"type": "string"},
            "suivant": {"type": "boolean"},
            "annuler": {"type": "boolean"},
            "reponse": {"type": "string"},
        },
        "required": ["grade", "etat", "defauts", "autre", "incoherence", "suivant", "annuler", "reponse"],
        "additionalProperties": False,
    }


def _cout(usage) -> float:
    g = lambda n: float(getattr(usage, n, 0) or 0)  # noqa: E731
    return (g("input_tokens") * PRIX["entree"] + g("output_tokens") * PRIX["sortie"]
            + g("cache_creation_input_tokens") * PRIX["cache_ecriture"]
            + g("cache_read_input_tokens") * PRIX["cache_lecture"]) / 1_000_000


def comprendre(chemin_db, code_piece: str, texte: str, etat: dict) -> dict:
    """Ce que l'opérateur vient de dire → contrôle rempli (grade, défauts, note) + phrase à lui dire."""
    texte = (texte or "").strip()[:1000]
    if not texte:
        raise ErreurMetier("Je n'ai rien entendu.")
    c = db.connecter(chemin_db)
    try:
        cle = assistant.cle_api(c)
        reg = assistant.reglages(c)
        p = c.execute("SELECT p.*, c.code AS categorie_code, c.nom AS categorie_nom FROM pieces p"
                      " JOIN categories c ON c.id = p.categorie_id WHERE p.code = ?", (code_piece.upper(),)).fetchone()
    finally:
        c.close()
    if not cle:
        raise ErreurMetier("Wolfy n'est pas branché : ajoutez la clé Anthropic dans la page Wolfy.")
    if p is None:
        raise ErreurMetier(f"Aucune pièce {code_piece}.")
    if reg["budget"] and assistant.depense_du_jour_chemin(chemin_db) >= reg["budget"]:
        raise ErreurMetier(f"Limite du jour de Wolfy atteinte ({reg['budget']:g} $). Changez-la dans la page Wolfy.")
    liste = atelier.defauts_controle(p["categorie_code"])
    attrs = produits.lire_attributs(p)
    piece = (f"Pièce affichée : {p['code']}, {p['categorie_nom']} {attrs.get('reference') or ''} "
             f"{attrs.get('couleur') or ''} (catégorie {p['categorie_code']}).\n"
             "Codes de défauts possibles : " + "; ".join(f"{k} = {v[0]}" for k, v in liste.items()) + "\n"
             "État actuel du formulaire : " + json.dumps(etat or {}, ensure_ascii=False) + "\n"
             f"L'opérateur dit : « {texte} »")
    import anthropic
    client = assistant._client(cle)
    try:
        rep = client.messages.create(
            model=MODELE, max_tokens=2000, output_config={"effort": "low", "format": {
                "type": "json_schema", "schema": _schema(list(liste))}},
            system=[{"type": "text", "text": CONSIGNES, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": piece}])
    except anthropic.AuthenticationError as exc:
        raise ErreurMetier("Clé Anthropic refusée : vérifiez-la dans la page Wolfy.") from exc
    except anthropic.APIConnectionError as exc:
        raise ErreurMetier("Pas de connexion à internet pour Wolfy.") from exc
    except anthropic.APIStatusError as exc:
        raise ErreurMetier(f"Wolfy indisponible ({exc.status_code}) : réessayez.") from exc
    assistant._noter_cout(chemin_db, _cout(rep.usage))
    if rep.stop_reason != "end_turn":
        raise ErreurMetier("Je n'ai pas compris, répète s'il te plaît.")
    try:
        r = json.loads("".join(b.text for b in rep.content if b.type == "text"))
    except (ValueError, AttributeError) as exc:
        raise ErreurMetier("Je n'ai pas compris, répète s'il te plaît.") from exc
    grade = r.get("grade") or ""
    if grade in produits.GRADES_ECRAN and p["categorie_code"] != "ECR":
        grade, r["incoherence"] = "", r.get("incoherence") or f"Le grade {grade} n'existe que pour les écrans."
    defauts = [d for d in r.get("defauts") or [] if d in liste]
    etat_tech = "defectueux" if r.get("etat") == "defectueux" and grade not in produits.GRADES_ECRAN else "fonctionnel"
    incoherence = (r.get("incoherence") or "").strip()
    if r.get("suivant") and not grade and etat_tech != "defectueux" and not incoherence:
        incoherence = "Il me manque le grade : A, B ou C ?"
    return {"grade": grade, "etat_technique": etat_tech, "defauts": defauts, "autre": (r.get("autre") or "").strip()[:200],
            "incoherence": incoherence, "suivant": bool(r.get("suivant")) and not incoherence,
            "annuler": bool(r.get("annuler")), "reponse": (incoherence or r.get("reponse") or "").strip()[:300]}
