"""Assistant IA (Claude) intégré au logiciel : on lui écrit en français, il répond et agit.

- Les lectures (questions, analyses, recherche) se font tout de suite, sur une copie en lecture seule de la base.
- Toute action qui modifie le stock ou eBay attend un clic « OK » de l'utilisateur dans la page ; le texte
  de la demande de confirmation est écrit par le logiciel d'après l'action réelle, pas par l'IA.
- La clé Anthropic est rangée chiffrée dans les paramètres ; elle n'est jamais lisible par l'assistant.
- Une limite de dépense par jour bloque les demandes au-delà.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable

from . import db, services
from .services import ErreurMetier

MODELE = "claude-opus-5-6"                  # mode « précis » (par défaut)
MODELE_ECONOME = "claude-sonnet-5-6"        # mode « économique » : seulement si l'utilisateur le choisit
BETAS = ["server-side-fallback-2026-07-01"]
MAX_TOURS = 14                      # appels à Claude pour une seule demande
MAX_LIGNES = 200
# Prix publics du modèle, en dollars par million de jetons (estimation affichée à l'utilisateur).
PRIX = {"entree": 4.0, "sortie": 20.0, "cache_ecriture": 5.0, "cache_lecture": 0.40}
PRIX_ECONOME = {"entree": 2.0, "sortie": 10.0, "cache_ecriture": 2.5, "cache_lecture": 0.20}
CONTEXTE_LONG = 60_000              # jetons relus à chaque étape : au-delà, on conseille une nouvelle discussion
BUDGET_DEFAUT = 3.0                 # dollars par jour

# Tables jamais lisibles par l'assistant (jetons eBay, clés, réglages privés).
TABLES_INTERDITES = {"parametres", "ebay_memoire"}


class ErreurAssistant(Exception):
    pass


# --------------------------------------------------------------------------
# Réglages : clé chiffrée, budget, consommation du jour
# --------------------------------------------------------------------------

def _param(conn, cle, defaut=""):
    r = conn.execute("SELECT valeur FROM parametres WHERE cle = ?", (cle,)).fetchone()
    return r["valeur"] if r and r["valeur"] is not None else defaut


def cle_api(conn) -> str:
    from .ebay import coffre
    return coffre.dechiffrer(_param(conn, "assistant_cle"))


def reglages(conn) -> dict:
    try:
        budget = float(_param(conn, "assistant_budget_jour", str(BUDGET_DEFAUT)) or BUDGET_DEFAUT)
    except ValueError:
        budget = BUDGET_DEFAUT
    cle = cle_api(conn)
    mode = _param(conn, "assistant_mode", "precis")
    return {"cle_presente": bool(cle), "cle_fin": cle[-4:] if cle else "", "budget": budget,
            "depense": depense_du_jour(conn), "mode": "econome" if mode == "econome" else "precis"}


def enregistrer_reglages(conn, operateur, cle: str | None, budget, mode: str | None = None) -> None:
    from .ebay import coffre
    if mode in ("precis", "econome"):
        services.enregistrer_parametres(conn, {"assistant_mode": mode})
    if cle is not None:
        cle = cle.strip()
        if cle and not cle.startswith("sk-ant-"):
            raise ErreurMetier("Cette clé ne ressemble pas à une clé Anthropic (elle commence par « sk-ant- »).")
        services.enregistrer_parametres(conn, {"assistant_cle": coffre.chiffrer(cle) if cle else ""})
    if budget not in (None, ""):
        try:
            b = float(str(budget).replace(",", "."))
        except ValueError as exc:
            raise ErreurMetier("Limite par jour : un nombre, par exemple 3.") from exc
        if b < 0 or b > 500:
            raise ErreurMetier("Limite par jour : entre 0 et 500 $.")
        services.enregistrer_parametres(conn, {"assistant_budget_jour": f"{b:g}"})
    services.journaliser(conn, operateur, "ASSISTANT", "Réglages de l'assistant",
                         "clé changée" if cle is not None else "limite changée")


def depense_du_jour(conn) -> float:
    r = conn.execute("SELECT cout FROM assistant_usage WHERE jour = ?", (date.today().isoformat(),)).fetchone()
    return float(r["cout"]) if r else 0.0


def _cout(usage, prix: dict | None = None) -> float:
    prix = prix or PRIX
    g = lambda n: float(getattr(usage, n, 0) or 0)  # noqa: E731
    return (g("input_tokens") * prix["entree"] + g("output_tokens") * prix["sortie"]
            + g("cache_creation_input_tokens") * prix["cache_ecriture"]
            + g("cache_read_input_tokens") * prix["cache_lecture"]) / 1_000_000


def _contexte(usage) -> int:
    g = lambda n: int(getattr(usage, n, 0) or 0)  # noqa: E731
    return g("input_tokens") + g("cache_creation_input_tokens") + g("cache_read_input_tokens")


def _noter_cout(chemin_db, cout: float) -> None:
    c = db.connecter(chemin_db)
    try:
        c.execute("INSERT INTO assistant_usage (jour, cout, demandes) VALUES (?, ?, 1)"
                  " ON CONFLICT(jour) DO UPDATE SET cout = cout + excluded.cout, demandes = demandes + 1",
                  (date.today().isoformat(), cout))
        c.commit()
    finally:
        c.close()


# --------------------------------------------------------------------------
# Contexte d'exécution (une connexion par action)
# --------------------------------------------------------------------------

@dataclass
class Contexte:
    chemin_db: Path
    dossier_donnees: Path
    operateur: str | None
    demo: bool = False
    test: bool = False

    @property
    def dossier_photos(self) -> Path:
        d = Path(self.dossier_donnees) / "photos"
        d.mkdir(parents=True, exist_ok=True)
        return d


def _ecrire(ctx: Contexte, action: Callable):
    c = db.connecter(ctx.chemin_db)
    try:
        r = action(c)
        c.commit()
        return r
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()
        try:
            from . import impression
            impression.reveiller()
        except Exception:  # noqa: BLE001
            pass


def _lire(ctx: Contexte, action: Callable):
    c = db.connecter(ctx.chemin_db)
    try:
        return action(c)
    finally:
        c.close()


# --------------------------------------------------------------------------
# Outils de lecture
# --------------------------------------------------------------------------

def _autoriser(action, arg1, arg2, _nom_base, _declencheur):
    if action == sqlite3.SQLITE_READ:
        return sqlite3.SQLITE_DENY if (arg1 or "").lower() in TABLES_INTERDITES else sqlite3.SQLITE_OK
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION, getattr(sqlite3, "SQLITE_RECURSIVE", 33)):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def lire_base(ctx: Contexte, sql: str) -> dict:
    sql = (sql or "").strip().rstrip(";")
    if not sql:
        raise ErreurMetier("Requête vide.")
    c = sqlite3.connect(f"file:{Path(ctx.chemin_db).as_posix()}?mode=ro", uri=True)
    try:
        c.set_authorizer(_autoriser)
        try:
            cur = c.execute(sql)
        except sqlite3.DatabaseError as exc:
            raise ErreurMetier(f"Requête refusée ou invalide : {exc}") from exc
        colonnes = [d[0] for d in cur.description or []]
        lignes = cur.fetchmany(MAX_LIGNES + 1)
    finally:
        c.close()
    def court(v):
        if isinstance(v, str):
            return v[:200]
        if isinstance(v, float):
            return round(v, 2)
        return v
    return {"colonnes": colonnes, "lignes": [[court(v) for v in l] for l in lignes[:MAX_LIGNES]],
            "tronque": len(lignes) > MAX_LIGNES}


def _lignes(rows, champs, n=25):
    out = []
    for r in list(rows or [])[:n]:
        k = r.keys() if hasattr(r, "keys") else []
        out.append({x: r[x] for x in champs if x in k})
    return out


def rechercher(ctx: Contexte, texte: str) -> dict:
    def faire(c):
        r = services.rechercher(c, texte or "")
        return {
            "palettes": _lignes(r.get("lots"), ("code", "nom", "fournisseur", "date_reception")),
            "macs": _lignes(r.get("macs"), ("code", "reference", "couleur", "numero_serie", "statut", "lot_code")),
            "pieces": _lignes(r.get("pieces"), ("code", "categorie", "reference", "grade", "statut", "bac_code",
                                                "lot_code")),
            "produits": _lignes(r.get("produits"), ("code", "libelle", "prix", "dispo")),
        }
    return _lire(ctx, faire)


SQL_DORT = """
WITH ventes AS (
  SELECT p.groupe_id, COUNT(*) AS n, MAX(p.sortie_le) AS derniere
  FROM pieces p WHERE p.statut = 'vendue' AND p.groupe_id IS NOT NULL
    AND p.sortie_le >= datetime('now', ?) GROUP BY p.groupe_id),
toutes AS (
  SELECT p.groupe_id, MAX(p.sortie_le) AS derniere FROM pieces p
  WHERE p.statut = 'vendue' AND p.groupe_id IS NOT NULL GROUP BY p.groupe_id),
stock AS (
  SELECT p.groupe_id, COUNT(*) AS n FROM pieces p WHERE p.statut = 'en_stock' AND p.groupe_id IS NOT NULL
  GROUP BY p.groupe_id),
en_ligne AS (
  SELECT pr.groupe_id, COUNT(*) AS n FROM annonces a JOIN produits pr ON pr.id = a.produit_id
  WHERE a.statut = 'publiee' GROUP BY pr.groupe_id)
SELECT c.code AS type, c.nom AS categorie, COALESCE(g.reference, '?') AS reference, {cle_extra}
       SUM(COALESCE(s.n, 0)) AS en_stock, SUM(COALESCE(v.n, 0)) AS vendues_periode,
       MAX(t.derniere) AS derniere_vente, SUM(COALESCE(l.n, 0)) AS annonces_en_ligne
FROM groupes g JOIN categories c ON c.id = g.categorie_id
LEFT JOIN stock s ON s.groupe_id = g.id LEFT JOIN ventes v ON v.groupe_id = g.id
LEFT JOIN toutes t ON t.groupe_id = g.id LEFT JOIN en_ligne l ON l.groupe_id = g.id
WHERE 1 = 1 {filtre}
GROUP BY {groupe}
HAVING en_stock > 0
ORDER BY (vendues_periode * 1.0 / en_stock) ASC, en_stock DESC
LIMIT 80
"""


def stock_qui_dort(ctx: Contexte, type_piece: str | None = None, jours: int = 90, par: str = "piece") -> dict:
    jours = max(7, min(int(jours or 90), 730))
    args: list = [f"-{jours} days"]
    filtre = ""
    if type_piece:
        filtre = "AND (c.code = ? OR c.nom LIKE ?)"
        args += [type_piece.upper(), f"%{type_piece}%"]
    if par == "modele":
        sql = SQL_DORT.format(cle_extra="", filtre=filtre, groupe="COALESCE(g.reference, '?')")
        sql = sql.replace("c.code AS type, c.nom AS categorie, ", "'tout' AS type, 'toutes pièces' AS categorie, ")
    else:
        sql = SQL_DORT.format(cle_extra="", filtre=filtre, groupe="c.code, COALESCE(g.reference, '?')")

    def faire(c):
        rows = c.execute(sql, args).fetchall()
        return {"periode_jours": jours, "regroupement": par,
                "lignes": [dict(r) for r in rows],
                "explication": "Trié du plus dormant (peu vendu par rapport au stock) au moins dormant."}
    return _lire(ctx, faire)


def bilan_du_jour(ctx: Contexte) -> dict:
    from . import automatismes

    def faire(c):
        b = dict(automatismes.bilan_du_matin(c, ctx.dossier_photos, str(ctx.chemin_db)))
        b.pop("_t", None)
        b["stats"] = {k: v for k, v in services.statistiques(c).items() if isinstance(v, (int, float, str))}
        return b
    return _lire(ctx, faire)


def pret_a_publier(ctx: Contexte) -> dict:
    from . import automatismes

    def faire(c):
        prets, incomplets = automatismes.pret_a_publier(c, ctx.dossier_photos)
        def prendre(x):
            s = x.get("suggestion")
            return {"produit": x["pr"]["code"], "titre": x.get("titre"), "dispo": x.get("dispo"),
                    "prix": x.get("prix"), "prix_suggere": s.get("prix") if isinstance(s, dict) else None,
                    "photos": x.get("photos"), "photo_reference": x.get("photo_reference"), "manque": x.get("manque")}
        return {"prets": [prendre(x) for x in prets[:60]], "incomplets": [prendre(x) for x in incomplets[:60]]}
    return _lire(ctx, faire)


def etat_publication(ctx: Contexte) -> dict:
    from .ebay import produits_ebay
    e = dict(produits_ebay.etat_publication())
    return {k: v for k, v in e.items() if k in ("actif", "total", "faits", "reussies", "echecs", "en_cours")}


# --------------------------------------------------------------------------
# Outils qui modifient (toujours après « OK »)
# --------------------------------------------------------------------------

def _categorie(c, texte: str):
    t = (texte or "").strip()
    if not t:
        raise ErreurMetier("Type de pièce manquant.")
    cats = services.categories(c, actives_seulement=False)
    for r in cats:
        if r["code"].upper() == t.upper() or r["nom"].lower() == t.lower():
            return r
    for r in cats:
        if t.lower() in r["nom"].lower():
            return r
    raise ErreurMetier(f"Type de pièce inconnu : « {t} ». Types : " + ", ".join(f"{r['code']} ({r['nom']})" for r in cats))


def _lignes_palette(c, lignes: list[dict]) -> list[dict]:
    if not lignes:
        raise ErreurMetier("Aucune ligne de pièces.")
    out = []
    for x in lignes:
        cat = _categorie(c, x.get("type"))
        out.append({"categorie_id": cat["id"], "_cat": cat["nom"], "reference": (x.get("reference") or "").strip(),
                    "couleur": (x.get("couleur") or "").strip(), "quantite": int(x.get("quantite") or 1),
                    "grade": (x.get("grade") or "").strip().upper(),
                    "etat_technique": x.get("etat_technique") or "non_teste",
                    "origine": x.get("origine") or "inconnue", "bac": (x.get("bac") or "").strip()})
    return out


def _resume_palette(c, e: dict) -> str:
    lignes = _lignes_palette(c, e.get("lignes") or [])
    nom = (e.get("nom_palette") or "").strip()
    t = f"Créer la palette {('« ' + nom + ' » ') if nom else ''}du fournisseur {e.get('fournisseur') or '?'}"
    if e.get("prix_achat"):
        t += f", payée {e['prix_achat']} €"
    t += " avec :\n" + "\n".join(
        f"• {x['quantite']} × {x['_cat']} {x['reference']} {x['couleur']}".rstrip()
        + (f" — grade {x['grade']}" if x["grade"] else "") + (f" — bac {x['bac']}" if x["bac"] else "")
        for x in lignes)
    return t


def creer_palette(ctx: Contexte, e: dict) -> dict:
    from . import atelier
    if not (e.get("fournisseur") or "").strip():
        raise ErreurMetier("Le fournisseur de la palette est obligatoire.")

    def faire(c):
        lignes = _lignes_palette(c, e.get("lignes") or [])
        code = services.creer_lot(c, ctx.operateur, e["fournisseur"].strip(), e.get("date_reception"), None,
                                  e.get("reference"), "Créée par l'assistant", e.get("prix_achat"),
                                  nom_lot=e.get("nom_palette"))
        lot = services.lot_par_code(c, code)
        crees = atelier.receptionner_pieces(c, ctx.operateur, lot, [{k: v for k, v in x.items() if k != "_cat"}
                                                                     for x in lignes], imprimer=False)
        return {"palette": code, "pieces_creees": len(crees), "lien": f"/lots/{code}",
                "a_faire": "Les étiquettes ne sont pas imprimées : bouton « Imprimer » sur la page de la palette."}
    return _ecrire(ctx, faire)


def _pieces(c, codes):
    codes = [str(x).strip().upper() for x in (codes or []) if str(x).strip()]
    if not codes:
        raise ErreurMetier("Aucune pièce indiquée.")
    trouvees = services.pieces_par_codes(c, codes)
    manquent = sorted(set(codes) - {p["code"] for p in trouvees})
    if manquent:
        raise ErreurMetier("Pièce(s) introuvable(s) : " + ", ".join(manquent[:20]))
    return trouvees


def _resume_modifier(c, e):
    ps = _pieces(c, e.get("pieces"))
    changes = []
    if e.get("grade"):
        changes.append(f"grade {e['grade'].upper()}")
    if e.get("etat_technique"):
        changes.append(f"état « {e['etat_technique']} »")
    return (f"Modifier {len(ps)} pièce(s) : " + ", ".join(changes) + "\n• "
            + "\n• ".join(f"{p['code']} ({p['categorie']} {p['mac_reference'] or ''}, grade actuel {p['grade'] or '—'})"
                          for p in ps[:30]) + (f"\n… et {len(ps) - 30} autre(s)" if len(ps) > 30 else ""))


def modifier_pieces(ctx: Contexte, e: dict) -> dict:
    from . import atelier
    if not e.get("grade") and not e.get("etat_technique"):
        raise ErreurMetier("Rien à changer : indiquez un grade ou un état.")

    def faire(c):
        ps = _pieces(c, e.get("pieces"))
        for p in ps:
            atelier.modifier_piece(c, ctx.operateur, p, grade=(e.get("grade") or "").upper() or None,
                                   etat_technique=e.get("etat_technique") or None)
        return {"modifiees": [p["code"] for p in ps]}
    return _ecrire(ctx, faire)


def _resume_ranger(c, e):
    ps = _pieces(c, e.get("pieces"))
    bac = (e.get("bac") or "").strip().upper()
    existe = services.bac_par_code(c, bac)
    return (f"Ranger {len(ps)} pièce(s) dans le bac {bac}" + ("" if existe else " (nouveau bac, créé maintenant)")
            + " :\n• " + "\n• ".join(p["code"] for p in ps[:30]))


def ranger(ctx: Contexte, e: dict) -> dict:
    def faire(c):
        ps = _pieces(c, e.get("pieces"))
        r = services.ranger_dans_bac_choisi(c, ctx.operateur, [p["code"] for p in ps], (e.get("bac") or "").strip())
        return {k: v for k, v in (r or {}).items() if isinstance(v, (str, int, float, list))}
    return _ecrire(ctx, faire)


def _resume_bac(c, e):
    cat = _categorie(c, e.get("type")) if e.get("type") else None
    t = f"Créer un bac {(e.get('nom') or '').strip() or '(nom automatique)'}"
    t += f" pour {cat['nom']}" if cat else " (toutes pièces)"
    if e.get("emplacement"):
        t += f", emplacement {e['emplacement']}"
    if e.get("capacite"):
        t += f", {e['capacite']} pièces max"
    return t


def creer_bac(ctx: Contexte, e: dict) -> dict:
    def faire(c):
        cat = _categorie(c, e.get("type")) if e.get("type") else None
        code = services.creer_bac(c, ctx.operateur, cat["id"] if cat else None, e.get("emplacement"), None, None,
                                  e.get("capacite"), nom=(e.get("nom") or "").strip() or None)
        return {"bac": code, "lien": f"/bacs/{code}"}
    return _ecrire(ctx, faire)


def _produits(c, codes):
    from . import produits
    out = []
    for code in codes or []:
        pr = produits.produit_par_code(c, str(code).strip().upper())
        if not pr:
            raise ErreurMetier(f"Produit introuvable : {code}")
        out.append(pr)
    if not out:
        raise ErreurMetier("Aucun produit indiqué.")
    return out


def _en_ligne(c, pr) -> bool:
    return bool(c.execute("SELECT 1 FROM annonces WHERE produit_id = ? AND statut = 'publiee'", (pr["id"],)).fetchone())


def _lire_prix(v) -> float:
    try:
        p = round(float(str(v).replace(",", ".")), 2)
    except (TypeError, ValueError) as exc:
        raise ErreurMetier(f"Prix invalide : {v}") from exc
    if p <= 0 or p > 20000:
        raise ErreurMetier(f"Prix hors limites : {v}")
    return p


def _resume_prix(c, e):
    lignes = e.get("prix") or []
    prs = _produits(c, [x.get("produit") for x in lignes])
    t = "Changer le prix de :\n"
    for pr, x in zip(prs, lignes):
        t += (f"• {pr['code']} {pr['libelle'] or ''} : {pr['prix'] or '—'} € → {_lire_prix(x.get('prix')):.2f} €"
              + (" (annonce en ligne : mise à jour sur eBay)" if _en_ligne(c, pr) else "") + "\n")
    return t.rstrip()


def changer_prix(ctx: Contexte, e: dict) -> dict:
    from . import automatismes
    lignes = e.get("prix") or []

    def faire(c):
        prs = _produits(c, [x.get("produit") for x in lignes])
        a_publier = []
        for pr, x in zip(prs, lignes):
            p = _lire_prix(x.get("prix"))
            c.execute("UPDATE produits SET prix = ? WHERE id = ?", (f"{p:.2f}", pr["id"]))
            c.execute("UPDATE annonces SET prix = ? WHERE produit_id = ?", (f"{p:.2f}", pr["id"]))
            automatismes.noter_prix(c, pr["id"], p, "assistant")
            services.journaliser(c, ctx.operateur, pr["code"], "Prix changé (assistant)", f"{p:.2f} €")
            if _en_ligne(c, pr):
                a_publier.append(pr["code"])
        return a_publier
    a_publier = _ecrire(ctx, faire)
    automatismes.oublier_bilan()
    return {"prix_changes": len(lignes), **_relancer_ebay(ctx, a_publier)}


def _relancer_ebay(ctx: Contexte, codes: list[str]) -> dict:
    if not codes:
        return {}
    if ctx.demo:
        return {"ebay": "Version de démonstration : rien n'est envoyé à eBay."}
    if ctx.test:
        return {"ebay": f"(test) {len(codes)} annonce(s) à mettre à jour sur eBay, rien envoyé."}
    from .ebay import produits_ebay
    if produits_ebay.lancer_publication(ctx.chemin_db, codes, ctx.operateur, ctx.dossier_photos):
        return {"ebay": f"Mise à jour de {len(codes)} annonce(s) eBay lancée (suivi : page Annonces eBay)."}
    return {"ebay": "Une publication eBay est déjà en cours : réessayez dans un moment."}


def _resume_publier(c, e):
    prs = _produits(c, e.get("produits"))
    return (f"Préparer et mettre en ligne sur eBay {len(prs)} annonce(s) :\n• "
            + "\n• ".join(f"{pr['code']} {pr['libelle'] or ''} — {pr['prix'] or 'sans prix'} €" for pr in prs[:30]))


def publier_annonces(ctx: Contexte, e: dict) -> dict:
    from .ebay import compte, produits_ebay
    if ctx.demo:
        raise ErreurMetier("Version de démonstration : la publication eBay est désactivée.")

    def faire(c):
        prs = _produits(c, e.get("produits"))
        if not compte.connecte(compte.reglages(c)):
            raise ErreurMetier("Le compte eBay n'est pas connecté (Paramètres → eBay).")
        r = produits_ebay.preparer(c, ctx.operateur, [pr["code"] for pr in prs], ctx.dossier_photos)
        return [pr["code"] for pr in prs], r
    codes, r = _ecrire(ctx, faire)
    res = {"preparation": {k: v for k, v in (r or {}).items() if isinstance(v, (str, int, list))}}
    if ctx.test:
        res["ebay"] = f"(test) {len(codes)} annonce(s) prêtes, rien envoyé à eBay."
        return res
    res.update(_relancer_ebay(ctx, codes))
    return res


def _resume_baisses(c, e):
    prs = _produits(c, e.get("produits"))
    return "Appliquer la baisse de prix prévue (page Invendus) à :\n• " + "\n• ".join(
        f"{pr['code']} {pr['libelle'] or ''} ({pr['prix'] or '—'} €)" for pr in prs[:30])


def appliquer_baisses(ctx: Contexte, e: dict) -> dict:
    from . import automatismes
    if ctx.demo:
        raise ErreurMetier("Version de démonstration : les baisses de prix sont désactivées.")
    faits = _ecrire(ctx, lambda c: automatismes.appliquer_baisses(c, ctx.operateur,
                                                                  [pr["code"] for pr in _produits(c, e.get("produits"))]))
    automatismes.oublier_bilan()
    return {"baisses": faits, **_relancer_ebay(ctx, list(faits or []))}


# --------------------------------------------------------------------------
# Description des outils pour Claude
# --------------------------------------------------------------------------

# --------------------------------------------------------------------------
# Concurrence eBay (lecture seule, annonces publiques)
# --------------------------------------------------------------------------

def _court(a: dict) -> dict:
    return {k: a.get(k) for k in ("vendeur", "total", "prix", "port", "vendus", "note", "pourcent", "pays", "titre", "url")}


def concurrence(ctx: Contexte, recherche: str | None = None, annonce: str | None = None,
                mon_prix: float | None = None) -> dict:
    from .ebay import concurrence as conc
    from .ebay.client import ErreurEbay
    c = db.connecter(ctx.chemin_db)
    try:
        if annonce:
            r = conc.comparer_annonce(c, str(annonce).strip(), recherche or None)
        else:
            r = conc.comparer(c, recherche or "", mon_prix)
    except ErreurEbay as exc:
        raise ErreurMetier(str(exc)) from exc
    finally:
        c.close()
    return {
        "recherche": r["mots"], "lu_le": r["lu_le"], "annonces_concurrentes": r["nombre"], "moi": r["moi"],
        "mon_prix_livre": r["mon_prix"], "ma_place": r["place"], "prix_median": r["mediane"],
        "moins_cher": _court(r["moins_cher"]) if r["moins_cher"] else None,
        "moins_chers_que_moi": [_court(a) for a in r["moins_chers_que_moi"][:10]],
        "plus_vendus": [_court(a) for a in r["plus_vendus"]],
        "prix_conseille": r["conseil"],
        "page": "/ebay/concurrence?" + (f"annonce={annonce}" if annonce else f"q={r['mots']}"),
        "note": "Annonces en ligne uniquement. « vendus » = exemplaires déjà vendus par cette annonce (eBay ne le donne "
                "pas toujours). Prix livrés (prix + port le moins cher).",
    }


def analyse_concurrence(ctx: Contexte, marque: str = "", type_piece: str = "", appareil: str = "",
                        mots: str = "", maximum: int = 20) -> dict:
    from .ebay import concurrence as conc
    from .ebay.client import ErreurEbay
    c = db.connecter(ctx.chemin_db)
    try:
        r = conc.analyser(c, marque, type_piece, appareil, mots, maximum)
    except ErreurEbay as exc:
        raise ErreurMetier(str(exc)) from exc
    finally:
        c.close()
    r["trop_chers"] = r["trop_chers"][:25]
    return r


def corriger_annonces(ctx: Contexte, e: dict) -> dict:
    from .ebay import corrections
    if ctx.demo:
        return {"ebay": "Version de démonstration : rien n'est envoyé à eBay."}
    c = db.connecter(ctx.chemin_db)
    try:
        op = corrections.corriger(c, ctx.dossier_donnees, e.get("annonces") or [], ctx.operateur)
    finally:
        c.close()
    return {"operation": op["id"], "reussies": sum(1 for x in op["annonces"] if x["ok"]),
            "tableau": [{"item_id": x["item_id"], "avant": {k: (v if k != "description" else "(ancienne description)")
                                                             for k, v in x["avant"].items()},
                         "apres": {k: (v if k != "description" else "(nouvelle description)") for k, v in x["apres"].items()},
                         "ok": x["ok"], "erreur": x["message"]} for x in op["annonces"]],
            "annuler": f"Pour revenir en arrière : outil annuler_correction avec l'opération {op['id']} "
                       "(ou page Annonces eBay → Corrections)."}


def _resume_corriger(c, e):
    from .ebay import corrections
    return corrections.resume_demande(c, e.get("annonces") or [])


def annuler_correction(ctx: Contexte, e: dict) -> dict:
    from .ebay import corrections
    c = db.connecter(ctx.chemin_db)
    try:
        return corrections.annuler(c, ctx.dossier_donnees, str(e.get("operation") or ""))
    finally:
        c.close()


def _resume_annuler(c, e):
    return (f"Remettre les annonces eBay comme avant la correction {e.get('operation')} "
            "(anciens titres, prix, quantités, caractéristiques).")


@dataclass
class Outil:
    nom: str
    description: str
    schema: dict
    executer: Callable
    resume: Callable | None = None      # présent = demande un « OK » avant d'agir


def _obj(props: dict, requis: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": requis, "additionalProperties": False}


_S = {"type": "string"}
_LISTE_CODES = {"type": "array", "items": _S}

OUTILS: dict[str, Outil] = {o.nom: o for o in [
    Outil("lire_base",
          "Exécute une requête SQL SELECT (SQLite) en lecture seule sur la base du logiciel et renvoie au plus "
          f"{MAX_LIGNES} lignes. Pour toute question chiffrée (stock, ventes, palettes, prix, "
          "annonces). Le schéma est dans les instructions. Les tables parametres et ebay_memoire sont interdites.",
          _obj({"sql": _S}, ["sql"]), lambda ctx, e: lire_base(ctx, e.get("sql"))),
    Outil("rechercher", "Recherche comme la barre du logiciel : code (P-…, M-…, LOT-…), référence A1708, n° de série, nom de palette.",
          _obj({"texte": _S}, ["texte"]), lambda ctx, e: rechercher(ctx, e.get("texte"))),
    Outil("stock_qui_dort",
          "Ce qui ne se vend pas : stock en_stock comparé aux ventes sur la période, du plus dormant au moins dormant. "
          "par='piece' (type + référence, ex. trackpad A1708) ou par='modele' (toutes pièces d'une référence de MacBook).",
          _obj({"type_piece": {"type": "string", "description": "Code (TRK, VEN, ECR…) ou nom ; vide = tous"},
                "jours": {"type": "integer"}, "par": {"type": "string", "enum": ["piece", "modele"]}}, []),
          lambda ctx, e: stock_qui_dort(ctx, e.get("type_piece"), e.get("jours") or 90, e.get("par") or "piece")),
    Outil("bilan_du_jour", "Bilan du jour : annonces prêtes, sans photo, baisses de prix proposées, commandes à expédier, chiffres du stock.",
          _obj({}, []), lambda ctx, e: bilan_du_jour(ctx)),
    Outil("pret_a_publier", "Produits prêts à publier sur eBay et ceux à qui il manque quelque chose (photo, prix…).",
          _obj({}, []), lambda ctx, e: pret_a_publier(ctx)),
    Outil("etat_publication", "Avancement de la publication eBay en cours (réussites, erreurs).",
          _obj({}, []), lambda ctx, e: etat_publication(ctx)),
    Outil("concurrence",
          "Compare une pièce avec les autres vendeurs eBay (annonces en ligne) : qui est moins cher (prix livré), qui en a "
          "vendu le plus, ma place, prix médian et prix conseillé. Donne soit annonce (n° d'une de MES annonces), soit "
          "recherche (mots : marque, modèle, pièce, ex. « écran Redmi Note 10 »). Lecture seule.",
          _obj({"recherche": _S, "annonce": {"type": "string", "description": "n° d'annonce eBay à moi"},
                "mon_prix": {"type": "number", "description": "mon prix livré si recherche libre"}}, []),
          lambda ctx, e: concurrence(ctx, e.get("recherche"), e.get("annonce"), e.get("mon_prix"))),
    Outil("analyse_concurrence",
          "Passe en revue plusieurs de MES annonces en ligne (filtres : marque, type_piece comme Écran/Batterie/Caméra, "
          "appareil comme Téléphone/MacBook, mots du titre) et dit où je suis trop cher face aux autres vendeurs, "
          "avec le moins cher et un prix conseillé. maximum ≤ 40 annonces par analyse. Lecture seule.",
          _obj({"marque": _S, "type_piece": _S, "appareil": _S, "mots": _S, "maximum": {"type": "integer"}}, []),
          lambda ctx, e: analyse_concurrence(ctx, e.get("marque") or "", e.get("type_piece") or "",
                                             e.get("appareil") or "", e.get("mots") or "", e.get("maximum") or 20)),
    Outil("creer_palette",
          "Crée une palette (lot) de PIÈCES (écrans, top cases, téléphones, petites pièces) avec ses lignes. "
          "Pas pour des MacBook entiers (le faire dans Réception). Demande un OK à l'utilisateur.",
          _obj({"fournisseur": _S, "nom_palette": _S, "date_reception": {"type": "string", "description": "AAAA-MM-JJ"},
                "prix_achat": {"type": "number"}, "reference": {"type": "string", "description": "n° de facture"},
                "lignes": {"type": "array", "items": _obj({
                    "type": {"type": "string", "description": "code catégorie (ECR, TC, TRK, VEN, TEL…) ou nom"},
                    "reference": {"type": "string", "description": "référence Apple, ex. A1708 (ou modèle d'iPhone)"},
                    "couleur": _S, "quantite": {"type": "integer"},
                    "grade": {"type": "string", "description": "A, B, C, D, N, E, X, HS ; vide si inconnu"},
                    "etat_technique": {"type": "string", "enum": ["non_teste", "fonctionnel", "defectueux"]},
                    "bac": {"type": "string", "description": "bac où ranger, facultatif"}}, ["type", "quantite"])}},
               ["fournisseur", "lignes"]),
          creer_palette, _resume_palette),
    Outil("modifier_pieces", "Change le grade et/ou l'état technique de pièces (codes P-…). Demande un OK.",
          _obj({"pieces": _LISTE_CODES, "grade": _S,
                "etat_technique": {"type": "string", "enum": ["non_teste", "fonctionnel", "defectueux"]}}, ["pieces"]),
          modifier_pieces, _resume_modifier),
    Outil("ranger", "Range des pièces (codes P-…) dans un bac (créé s'il n'existe pas). Demande un OK.",
          _obj({"pieces": _LISTE_CODES, "bac": _S}, ["pieces", "bac"]), ranger, _resume_ranger),
    Outil("creer_bac", "Crée un bac de rangement. Demande un OK.",
          _obj({"nom": _S, "type": {"type": "string", "description": "type de pièces du bac, vide = toutes"},
                "emplacement": _S, "capacite": {"type": "integer"}}, []), creer_bac, _resume_bac),
    Outil("changer_prix", "Change le prix de produits (codes PR-… ou code produit). Met à jour l'annonce eBay si elle est en ligne. Demande un OK.",
          _obj({"prix": {"type": "array", "items": _obj({"produit": _S, "prix": {"type": "number"}}, ["produit", "prix"])}},
               ["prix"]), changer_prix, _resume_prix),
    Outil("publier_annonces", "Prépare puis met en ligne sur eBay les annonces de ces produits. Demande un OK.",
          _obj({"produits": _LISTE_CODES}, ["produits"]), publier_annonces, _resume_publier),
    Outil("corriger_annonces",
          "Corrige des annonces eBay EN LIGNE du compte (n'importe lesquelles, même non reliées à un produit) : titre "
          "(80 car. max), prix, quantité disponible (1 ou plus), caractéristiques (nom → valeur ou liste ; null pour en "
          "retirer une ; les autres sont gardées), description de l'état, description complète (HTML). Ne termine ni ne "
          "supprime rien. 50 annonces max par appel. Trouve d'abord les n° et les valeurs actuelles dans ebay_annonces "
          "(lire_base). Ne mets que les champs à changer. Demande un OK ; l'état d'avant est sauvegardé.",
          _obj({"annonces": {"type": "array", "items": {
              "type": "object", "additionalProperties": False, "required": ["item_id"],
              "properties": {"item_id": _S, "titre": _S, "prix": {"type": "number"}, "quantite": {"type": "integer"},
                             "caracteristiques": {"type": "object", "additionalProperties": {
                                 "anyOf": [_S, {"type": "array", "items": _S}, {"type": "null"}]}},
                             "etat_description": _S, "description": _S}}}}, ["annonces"]),
          corriger_annonces, _resume_corriger),
    Outil("annuler_correction", "Annule une correction d'annonces faite avant (n° d'opération) : remet les anciennes valeurs. Demande un OK.",
          _obj({"operation": _S}, ["operation"]), annuler_correction, _resume_annuler),
    Outil("appliquer_baisses", "Applique la baisse de prix automatique proposée (invendus) à ces produits. Demande un OK.",
          _obj({"produits": _LISTE_CODES}, ["produits"]), appliquer_baisses, _resume_baisses),
]}


def definitions_outils() -> list[dict]:
    return [{"name": o.nom, "description": o.description, "input_schema": o.schema} for o in OUTILS.values()]


def schema_base(chemin_db) -> str:
    c = db.connecter(chemin_db)
    try:
        rows = c.execute("SELECT name, sql FROM sqlite_master WHERE type IN ('table', 'view') AND sql IS NOT NULL"
                         " AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
        cats = ", ".join(f"{r['code']}={r['nom']}" for r in c.execute("SELECT code, nom FROM categories ORDER BY ordre"))
    finally:
        c.close()
    return "\n".join(r["sql"] for r in rows if r["name"] not in TABLES_INTERDITES) + f"\n-- Catégories : {cats}"


NOM = "Wolfy"

CONSIGNES = """Tu t'appelles Wolfy. Tu es l'assistant intégré à « SNOWOLF », le logiciel de gestion de stock d'un vendeur de pièces \
détachées de MacBook (et de téléphones) sur eBay (boutique snowolf_store). Tu parles français, simplement, en phrases \
courtes : l'utilisateur va vite et n'aime pas les longs textes.

Organisation : PALETTE (lot, code LOT-…) → MAC (M-…) → PIÈCE (P-…, une pièce physique) → PRODUIT (regroupement de \
pièces identiques : même type, référence, couleur, grade, origine ; c'est lui qui a un prix et une annonce eBay) → \
ANNONCE eBay. Statuts de pièce : en_stock, reservee, vendue, integree, rebut… Grades : A, B, C, D, N, E, X, HS.

Économie (chaque étape coûte, sans rien perdre en précision) :
- Fais calculer la base : COUNT, SUM, AVG, GROUP BY, ORDER BY … LIMIT plutôt que de lire des listes entières ; ne \
sélectionne que les colonnes utiles. Regroupe plusieurs chiffres dans une seule requête quand c'est possible.
- Ne relance pas une requête ou une comparaison dont tu as déjà le résultat dans la discussion.
- Arrête de chercher dès que tu as de quoi répondre juste ; pour une très grosse analyse, donne d'abord l'essentiel \
puis propose d'aller plus loin.

Règles :
- Pour toute question chiffrée, lis les vraies données (outils). N'invente jamais un chiffre, un code ou une vente.
- Les outils qui modifient (palette, grade, rangement, bac, prix, publication, baisses) demandent un « OK » à \
l'utilisateur : appelle-les directement quand la demande est claire, le logiciel affiche la confirmation. S'il manque \
une information indispensable (fournisseur d'une palette, prix…), demande-la d'abord en une phrase.
- Si l'utilisateur refuse une action, ne la relance pas.
- Concurrence : outils concurrence / analyse_concurrence (annonces eBay publiques en ligne). Ne dis jamais combien un \
concurrent a vendu le mois dernier : eBay ne le donne pas. Pour changer un prix : changer_prix si l'annonce vient d'un produit du logiciel, sinon corriger_annonces (OK requis). Pour corriger des annonces eBay (titre, prix, quantité, caractéristiques, descriptions), utilise corriger_annonces : lis d'abord les n° et valeurs actuelles dans ebay_annonces, puis montre le tableau avant/après renvoyé, avec le n° d'opération pour annuler.
- Ne répartis jamais un prix d'achat entre les pièces. Ne partage pas de photos entre produits différents.
- Les dates sont en texte ISO (datetime('now') en SQL). Montants en euros.
- Donne des liens vers les pages du logiciel en Markdown, par exemple [LOT-012](/lots/LOT-012), [P-00123](/pieces/P-00123), \
[produit](/produits/CODE), [bac R-01](/bacs/R-01), [Prêt à publier](/pret-a-publier), [Invendus](/baisses-prix).
- Pour un tableau, utilise un tableau Markdown court (15 lignes au plus, dis s'il y en a plus).
- Tu n'as pas accès à internet ni aux clés ; tu ne vois que ce logiciel.

Schéma de la base (SQLite) :
"""


# --------------------------------------------------------------------------
# Conversations
# --------------------------------------------------------------------------

_CONV: dict[str, dict] = {}
_VERROU = threading.Lock()
_CLIENT_FABRIQUE: Callable | None = None     # remplacé par les tests


def _client(cle: str):
    if _CLIENT_FABRIQUE:
        return _CLIENT_FABRIQUE(cle)
    import anthropic
    try:
        import certifi
        from anthropic import DefaultHttpxClient
        return anthropic.Anthropic(api_key=cle, max_retries=2, timeout=180,
                                   http_client=DefaultHttpxClient(verify=certifi.where()))
    except Exception:  # noqa: BLE001
        return anthropic.Anthropic(api_key=cle, max_retries=2, timeout=180)


def nouvelle_conversation() -> str:
    cid = uuid.uuid4().hex[:16]
    with _VERROU:
        for k in [k for k, v in _CONV.items() if time.time() - v["vu"] > 6 * 3600]:
            _CONV.pop(k, None)
        _CONV[cid] = {"messages": [], "file": [], "resultats": [], "attente": None, "vu": time.time(),
                      "verrou": threading.Lock()}
    return cid


def _conv(cid: str) -> dict:
    with _VERROU:
        v = _CONV.get(cid or "")
    if not v:
        raise ErreurAssistant("Conversation expirée : la page va repartir de zéro.")
    v["vu"] = time.time()
    return v


def _bloc_dict(b) -> dict:
    return b.model_dump(mode="json", exclude_none=True) if hasattr(b, "model_dump") else dict(b)


def _texte_de(content) -> str:
    return "\n\n".join(b["text"] for b in content if b.get("type") == "text" and b.get("text")).strip()


def _resultat(bloc_id: str, contenu, erreur: bool = False) -> dict:
    texte = contenu if isinstance(contenu, str) else json.dumps(contenu, ensure_ascii=False, default=str,
                                                                separators=(",", ":"))
    r = {"type": "tool_result", "tool_use_id": bloc_id, "content": texte[:60000]}
    if erreur:
        r["is_error"] = True
    return r


def _executer(ctx: Contexte, nom: str, entree: dict):
    o = OUTILS.get(nom)
    if not o:
        return f"Outil inconnu : {nom}", True
    try:
        return o.executer(ctx, entree or {}), False
    except ErreurMetier as exc:
        return str(exc), True
    except Exception as exc:  # noqa: BLE001 - l'assistant reçoit l'erreur et l'explique
        return f"Erreur : {exc}", True


def _avancer_file(conv: dict, ctx: Contexte, evenements: list) -> bool:
    """Exécute les appels d'outils en attente. False = une confirmation est demandée à l'utilisateur."""
    while conv["file"]:
        b = conv["file"][0]
        o = OUTILS.get(b["name"])
        if o and o.resume:
            try:
                resume = _lire(ctx, lambda c: o.resume(c, b.get("input") or {}))
            except ErreurMetier as exc:
                conv["resultats"].append(_resultat(b["id"], f"Impossible : {exc}", True))
                conv["file"].pop(0)
                continue
            conv["attente"] = {"id": b["id"], "outil": b["name"], "resume": resume}
            return False
        res, err = _executer(ctx, b["name"], b.get("input") or {})
        evenements.append({"type": "outil", "outil": b["name"], "erreur": err})
        conv["resultats"].append(_resultat(b["id"], res, err))
        conv["file"].pop(0)
    if conv["resultats"]:
        conv["messages"].append({"role": "user", "content": conv["resultats"]})
        conv["resultats"] = []
    return True


def _tourner(conv: dict, ctx: Contexte, evenements: list) -> None:
    c = db.connecter(ctx.chemin_db)
    try:
        cle = cle_api(c)
        reg = reglages(c)
    finally:
        c.close()
    if not cle:
        raise ErreurAssistant("Ajoutez d'abord la clé Anthropic (bouton « Réglages » en haut de la page).")
    client = _client(cle)
    systeme = [{"type": "text", "text": CONSIGNES + schema_base(ctx.chemin_db), "cache_control": {"type": "ephemeral"}}]
    econome = reg.get("mode") == "econome"
    modele, prix = (MODELE_ECONOME, PRIX_ECONOME) if econome else (MODELE, PRIX)
    for _ in range(MAX_TOURS):
        if reg["budget"] and depense_du_jour_chemin(ctx.chemin_db) >= reg["budget"]:
            raise ErreurAssistant(f"Limite du jour atteinte ({reg['budget']:g} $). Changez-la dans « Réglages » si besoin.")
        import anthropic
        try:
            rep = client.beta.messages.create(
                model=modele, max_tokens=16000, betas=BETAS, fallbacks="default",
                output_config={"effort": "medium"}, system=systeme, tools=definitions_outils(),
                messages=conv["messages"], cache_control={"type": "ephemeral"})
        except anthropic.AuthenticationError as exc:
            raise ErreurAssistant("Clé Anthropic refusée : vérifiez-la dans « Réglages ».") from exc
        except anthropic.PermissionDeniedError as exc:
            raise ErreurAssistant("Accès refusé par Anthropic (crédit épuisé ou clé sans droit).") from exc
        except anthropic.RateLimitError as exc:
            raise ErreurAssistant("Trop de demandes en même temps : réessayez dans une minute.") from exc
        except anthropic.BadRequestError as exc:
            raise ErreurAssistant(f"Demande refusée par Anthropic : {getattr(exc, 'message', exc)}") from exc
        except anthropic.APIStatusError as exc:
            raise ErreurAssistant(f"Service Anthropic indisponible ({exc.status_code}) : réessayez.") from exc
        except anthropic.APIConnectionError as exc:
            raise ErreurAssistant("Pas de connexion à Anthropic : vérifiez internet.") from exc
        _noter_cout(ctx.chemin_db, _cout(rep.usage, prix))
        conv["contexte"] = _contexte(rep.usage)
        contenu = [_bloc_dict(b) for b in rep.content]
        raison = rep.stop_reason
        if raison == "pause_turn":
            conv["messages"].append({"role": "assistant", "content": contenu})
            continue
        if raison == "tool_use":
            conv["messages"].append({"role": "assistant", "content": contenu})
            texte = _texte_de(contenu)
            if texte:
                evenements.append({"type": "texte", "texte": texte})
            conv["file"] = [b for b in contenu if b.get("type") == "tool_use"]
            if not _avancer_file(conv, ctx, evenements):
                return
            continue
        if raison in ("end_turn", "stop_sequence", "max_tokens"):
            conv["messages"].append({"role": "assistant", "content": contenu})
            texte = _texte_de(contenu) or "(pas de réponse)"
            evenements.append({"type": "texte", "texte": texte + ("\n\n_(réponse coupée)_" if raison == "max_tokens" else "")})
            if conv.get("contexte", 0) > CONTEXTE_LONG:
                evenements.append({"type": "conseil", "texte": "Cette discussion devient longue : chaque nouvelle question "
                                   "relit tout ce qui précède et coûte plus cher. Si vous changez de sujet, cliquez "
                                   "« Nouvelle discussion »."})
            return
        # refusal, schema_enforcement_failed… : rien n'est exécuté ; on garde la conversation utilisable.
        conv["messages"].append({"role": "assistant", "content": [{"type": "text", "text": "(demande non traitée)"}]})
        evenements.append({"type": "texte", "texte": "Je ne peux pas traiter cette demande. Reformulez-la autrement."})
        return
    evenements.append({"type": "texte", "texte": "J'ai fait beaucoup d'étapes : dites-moi si je continue."})


def depense_du_jour_chemin(chemin_db) -> float:
    c = db.connecter(chemin_db)
    try:
        return depense_du_jour(c)
    finally:
        c.close()


def envoyer(cid: str, texte: str, ctx: Contexte) -> dict:
    conv = _conv(cid)
    texte = (texte or "").strip()
    if not texte:
        raise ErreurAssistant("Écrivez votre demande.")
    with conv["verrou"]:
        if conv["attente"]:
            # Nouveau message pendant une confirmation : l'action est considérée comme refusée.
            _refuser(conv, "L'utilisateur a écrit autre chose au lieu de confirmer : action non faite.")
            _avancer_file(conv, ctx, [])
        conv["messages"].append({"role": "user", "content": texte[:8000]})
        evenements: list = []
        try:
            _tourner(conv, ctx, evenements)
        except ErreurAssistant:
            # Le message n'a pas abouti : on le retire pour que la conversation reste valide.
            while conv["messages"] and conv["messages"][-1]["role"] == "user" and isinstance(conv["messages"][-1]["content"], str):
                conv["messages"].pop()
            raise
        return {"evenements": evenements, "attente": _attente_publique(conv)}


def _refuser(conv: dict, raison: str) -> None:
    a = conv["attente"]
    conv["resultats"].append(_resultat(a["id"], raison, True))
    conv["file"].pop(0)
    conv["attente"] = None


def confirmer(cid: str, accepte: bool, ctx: Contexte) -> dict:
    conv = _conv(cid)
    with conv["verrou"]:
        a = conv["attente"]
        if not a:
            raise ErreurAssistant("Rien à confirmer.")
        evenements: list = []
        if accepte:
            b = conv["file"][0]
            res, err = _executer(ctx, b["name"], b.get("input") or {})
            evenements.append({"type": "action", "outil": b["name"], "erreur": err,
                               "texte": (str(res) if err else "Fait.")})
            conv["resultats"].append(_resultat(b["id"], res, err))
            conv["file"].pop(0)
            conv["attente"] = None
            _journal(ctx, b["name"], a["resume"], err)
        else:
            _refuser(conv, "L'utilisateur a refusé : action non faite. Ne la relance pas.")
            evenements.append({"type": "action", "outil": a["outil"], "erreur": False, "texte": "Annulé."})
        if _avancer_file(conv, ctx, evenements):
            _tourner(conv, ctx, evenements)
        return {"evenements": evenements, "attente": _attente_publique(conv)}


def _journal(ctx: Contexte, outil: str, resume: str, erreur: bool) -> None:
    try:
        _ecrire(ctx, lambda c: services.journaliser(c, ctx.operateur, "ASSISTANT",
                                                    "Action de l'assistant" + (" (échec)" if erreur else ""),
                                                    f"{outil} — {resume[:500]}"))
    except Exception:  # noqa: BLE001
        pass


def _attente_publique(conv: dict) -> dict | None:
    a = conv["attente"]
    return {"outil": a["outil"], "resume": a["resume"]} if a else None
