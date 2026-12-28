"""Automatismes de vente : prix suggéré d'après vos ventes, baisses de prix proposées pour les invendus,
bilan du matin. Rien ne change sur eBay sans un clic : les baisses sont seulement proposées.

Le prix d'achat n'est jamais réparti au hasard entre les pièces : le plancher est un prix minimum
réglé par vous (Paramètres → Ventes) et un pourcentage du prix de départ de l'annonce.
"""
from __future__ import annotations

import statistics
import threading
import time

from .services import maintenant

DEFAUTS = {"prix_minimum": "10", "baisse_jours": "30", "baisse_pct": "5", "plancher_pct": "70"}


def reglages(conn) -> dict:
    from .services import parametres
    p = parametres(conn)

    def nombre(cle):
        try:
            return float(str(p.get(cle) or DEFAUTS[cle]).replace(",", "."))
        except ValueError:
            return float(DEFAUTS[cle])
    return {cle: nombre(cle) for cle in DEFAUTS}


def _ventes_semblables(conn, pr, avec_couleur: bool) -> list:
    sql = ("SELECT CAST(v.montant AS REAL) / MAX(v.quantite, 1) AS prix,"
           " julianday(v.vendue_le) - julianday(COALESCE(p.controle_le, p.cree_le)) AS jours"
           " FROM ebay_ventes v JOIN pieces p ON p.id = v.piece_id JOIN groupes g ON g.id = p.groupe_id"
           " WHERE v.annulee = 0 AND CAST(v.montant AS REAL) > 0 AND g.categorie_id = ?"
           " AND COALESCE(g.reference, '') = COALESCE(?, '') AND COALESCE(g.grade, '') = COALESCE(?, '')")
    args = [pr["categorie_id"], pr["reference"], pr["grade"]]
    if avec_couleur:
        sql += " AND COALESCE(g.couleur, '') = COALESCE(?, '')"
        args.append(pr["couleur"])
    return conn.execute(sql + " ORDER BY v.vendue_le DESC LIMIT 12", args).fetchall()


def prix_suggere(conn, pr, reg: dict | None = None) -> dict | None:
    """{prix, n, moyenne, jours, source} : médiane de vos dernières ventes du même modèle, couleur et grade
    (sinon sans la couleur), jamais sous le prix minimum. None si rien de comparable."""
    reg = reg or reglages(conn)
    for avec_couleur, source in ((True, "même modèle, couleur et grade"), (False, "même modèle et grade")):
        ventes = _ventes_semblables(conn, pr, avec_couleur)
        if ventes:
            prix = [v["prix"] for v in ventes]
            jours = [v["jours"] for v in ventes if v["jours"] is not None and v["jours"] >= 0]
            mediane = statistics.median(prix)
            return {"prix": round(max(mediane, reg["prix_minimum"]), 2), "n": len(prix),
                    "moyenne": round(sum(prix) / len(prix), 2),
                    "jours": round(statistics.median(jours)) if jours else None, "source": source}
    return None


# ---------------------------------------------------------------------------
# Baisses de prix des invendus
# ---------------------------------------------------------------------------

def _prix_depart(conn, produit_id: int, actuel: float) -> float:
    ligne = conn.execute("SELECT prix FROM prix_historique WHERE produit_id = ? ORDER BY id LIMIT 1",
                         (produit_id,)).fetchone()
    return float(ligne["prix"]) if ligne else actuel


def baisses_proposees(conn, reg: dict | None = None) -> list[dict]:
    """Annonces en ligne sans vente depuis N jours (ni baisse) : nouveau prix proposé, jamais sous le plancher."""
    reg = reg or reglages(conn)
    lignes = conn.execute(
        "SELECT pr.id, pr.code, g.libelle, g.grade, a.prix, a.titre, a.publie_le,"
        " (SELECT MAX(le) FROM prix_historique h WHERE h.produit_id = pr.id AND h.raison = 'baisse') AS derniere_baisse,"
        " (SELECT MAX(v.vendue_le) FROM ebay_ventes v JOIN pieces p ON p.id = v.piece_id"
        "   WHERE p.groupe_id = g.id AND v.annulee = 0) AS derniere_vente,"
        " (SELECT COUNT(*) FROM pieces p WHERE p.groupe_id = g.id AND p.statut = 'en_stock') AS disponibles"
        " FROM annonces a JOIN produits pr ON pr.id = a.produit_id JOIN groupes g ON g.id = pr.groupe_id"
        " WHERE a.statut = 'publiee' AND a.annonce_id IS NOT NULL").fetchall()
    maintenant_jd = time.time() / 86400 + 2440587.5
    sortie = []
    for x in lignes:
        if not x["disponibles"]:
            continue
        try:
            prix = float(str(x["prix"]).replace(",", "."))
        except (TypeError, ValueError):
            continue
        reperes = [d for d in (x["publie_le"], x["derniere_baisse"], x["derniere_vente"]) if d]
        if not reperes:
            continue
        depuis = conn.execute("SELECT julianday(?)", (max(reperes),)).fetchone()[0]
        if depuis is None:
            continue
        jours = maintenant_jd - depuis
        if jours < reg["baisse_jours"]:
            continue
        plancher = round(max(reg["prix_minimum"], _prix_depart(conn, x["id"], prix) * reg["plancher_pct"] / 100), 2)
        nouveau = round(max(plancher, prix * (1 - reg["baisse_pct"] / 100)), 2)
        if nouveau >= prix - 0.009:
            continue   # déjà au plancher
        sortie.append({"code": x["code"], "titre": x["titre"] or x["libelle"], "grade": x["grade"], "prix": prix,
                       "nouveau": nouveau, "plancher": plancher, "jours": int(jours), "disponibles": x["disponibles"]})
    return sorted(sortie, key=lambda d: -d["jours"])


def noter_prix(conn, produit_id: int, prix: float, raison: str) -> None:
    conn.execute("INSERT INTO prix_historique (produit_id, prix, raison, le) VALUES (?, ?, ?, ?)",
                 (produit_id, prix, raison, maintenant()))


def appliquer_baisses(conn, operateur, codes: list[str]) -> list[str]:
    """Nouveaux prix enregistrés dans les annonces (la mise à jour eBay suit, lancée par la page)."""
    from . import produits
    from .services import journaliser
    proposees = {b["code"]: b for b in baisses_proposees(conn)}
    faits = []
    for code in codes:
        b = proposees.get(code)
        pr = produits.produit_par_code(conn, code) if b else None
        if not pr:
            continue
        if not conn.execute("SELECT 1 FROM prix_historique WHERE produit_id = ?", (pr["id"],)).fetchone():
            noter_prix(conn, pr["id"], b["prix"], "depart")
        conn.execute("UPDATE annonces SET prix = ?, maj_le = ? WHERE produit_id = ?",
                     (f"{b['nouveau']:.2f}", maintenant(), pr["id"]))
        noter_prix(conn, pr["id"], b["nouveau"], "baisse")
        journaliser(conn, operateur, code, "Baisse de prix",
                    f"{b['prix']:.2f} € → {b['nouveau']:.2f} € ({b['jours']} jours sans vente)".replace(".", ","))
        faits.append(code)
    return faits


# ---------------------------------------------------------------------------
# Prêt à publier et bilan du matin
# ---------------------------------------------------------------------------

def pret_a_publier(conn, dossier_photos) -> tuple[list, list]:
    from . import atelier, photos, produits, qualite_photos
    from .ebay import produits_ebay
    reg = reglages(conn)
    lignes = conn.execute(produits.SQL_PRODUIT + " WHERE (a.id IS NULL OR a.statut IN ('brouillon', 'erreur'))"
                          " AND (SELECT COUNT(*) FROM pieces p WHERE p.groupe_id = g.id AND p.statut = 'en_stock') > 0"
                          " ORDER BY g.libelle, pr.id LIMIT 400").fetchall()
    prets, incomplets = [], []
    for pr in lignes:
        liste, _ = photos.pour_produit(conn, pr)
        reference = None
        if not liste:
            # Petite pièce sans photo à vous : la photo de référence autorisée (meifixes…) sera posée à « Préparer »
            from . import bibliotheque
            try:
                reference = bibliotheque.photo_pour_annonce(conn, pr)
            except Exception:  # noqa: BLE001
                reference = None
        try:
            a = produits_ebay.brouillon(conn, pr)
            manque = produits_ebay.problemes(a, pr, len(liste) or (1 if reference else 0))
        except Exception as exc:  # noqa: BLE001 — un produit mal rempli ne bloque pas toute la page
            a, manque = {"titre": "", "prix": ""}, [f"à vérifier ({exc})"]
        n = atelier.non_controlees(conn, pr["groupe_id"])
        if n:
            manque.insert(0, f"{n} pièce(s) à contrôler")
        ligne = {"pr": pr, "titre": a.get("titre") or pr["libelle"], "prix": a.get("prix"), "photos": len(liste),
                 "vignette": liste[0]["id"] if liste else None, "manque": manque, "dispo": pr["disponibles"],
                 "alertes_photos": qualite_photos.alertes(liste, dossier_photos) if dossier_photos else [],
                 "suggestion": prix_suggere(conn, pr, reg),
                 "photo_reference": reference["source_nom"] if reference else None}
        (incomplets if manque else prets).append(ligne)
    return prets, incomplets


_BILAN: dict = {}
_VERROU = threading.Lock()


def bilan_du_matin(conn, dossier_photos, chemin_db: str = "") -> dict:
    """Résumé pour l'accueil (gardé 2 minutes : la page reste rapide)."""
    with _VERROU:
        b = _BILAN.get(chemin_db)
        if b and time.time() - b["_t"] < 120:
            return b
    prets, incomplets = pret_a_publier(conn, dossier_photos)
    b = {
        "prets": len(prets), "pieces_pretes": sum(x["dispo"] for x in prets),
        "sans_photo": sum(1 for x in incomplets if "photo" in x["manque"]),
        "incomplets": len(incomplets),
        "photos_douteuses": sum(1 for x in prets if x["alertes_photos"]),
        "baisses": len(baisses_proposees(conn)),
        "a_expedier": conn.execute(
            "SELECT COUNT(*) FROM ebay_ventes WHERE statut_envoi = 'a_expedier' AND annulee = 0"
            " AND COALESCE(statut_paiement, 'PAID') IN ('PAID', 'PARTIALLY_REFUNDED')"
            " AND vendue_le >= datetime('now', 'localtime', '-21 days')").fetchone()[0],
        "_t": time.time(),
    }
    with _VERROU:
        _BILAN[chemin_db] = b
    return b


def oublier_bilan() -> None:
    with _VERROU:
        _BILAN.clear()
