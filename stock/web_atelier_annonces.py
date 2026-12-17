"""Atelier d'annonces eBay : fiches commerciales par type de pièce, aperçu d'annonce.

La page de relecture (/ebay/revue) est dans web_ebay.py ; elle utilise les modifications groupées
et le contrôle de produits_ebay. Aucune de ces pages ne publie : seule l'action « Publier » de la
relecture (ou de la fiche d'un produit) appelle eBay.
"""

from __future__ import annotations

from flask import abort, redirect, render_template, request, url_for

from . import fiches, produits
from . import photos as photos_mod
from .ebay import compte, produits_ebay
from .web import bp, conn, ecrire, operateur
from .web_ebay import dossier_photos


def _produit_ou_404(code):
    pr = produits.produit_par_code(conn(), code.upper())
    if not pr:
        abort(404)
    return pr


@bp.route("/ebay/fiches")
def ebay_fiches():
    c = conn()
    types = c.execute(
        "SELECT c.code, c.nom, c.parent_code, (SELECT COUNT(*) FROM produits pr JOIN groupes g ON g.id = pr.groupe_id"
        " WHERE g.categorie_id = c.id) AS nb_produits, f.maj_le, f.maj_par"
        " FROM categories c LEFT JOIN fiches f ON f.categorie_code = c.code WHERE c.actif = 1 ORDER BY c.ordre").fetchall()
    return render_template("ebay_fiches.html", types=types, livrees=fiches.FICHES_LIVREES)


@bp.route("/ebay/fiches/<code>", methods=["GET", "POST"])
def ebay_fiche(code):
    c = conn()
    categorie = c.execute("SELECT * FROM categories WHERE code = ?", (code.upper(),)).fetchone()
    if not categorie:
        abort(404)
    code = categorie["code"]
    f = request.form
    if request.method == "POST":
        action = f.get("action", "enregistrer")
        if action == "reinitialiser":
            ecrire(lambda cx: fiches.reinitialiser(cx, operateur(), code), "Fiche livrée remise en place.")
            return redirect(url_for("stock.ebay_fiche", code=code))
        if action == "enregistrer":
            _, erreur = ecrire(lambda cx: fiches.enregistrer(cx, operateur(), code, f.get("titre", ""), f.get("description", "")),
                               "Fiche enregistrée. Les nouveaux brouillons l'utilisent ; « Appliquer aux brouillons » met à jour ceux qui existent.")
            if not erreur:
                return redirect(url_for("stock.ebay_fiche", code=code, exemple=f.get("exemple", "")))
        if action == "appliquer":
            codes = [r["code"] for r in c.execute(
                "SELECT pr.code FROM produits pr JOIN groupes g ON g.id = pr.groupe_id JOIN annonces a ON a.produit_id = pr.id"
                " WHERE g.categorie_id = ? AND a.statut IN ('brouillon', 'erreur')", (categorie["id"],))]
            ecrire(lambda cx: produits_ebay.modifier_en_groupe(cx, operateur(), codes, "regenerer", {"quoi": "tout"}),
                   lambda r: f"{len(r['faits'])} brouillon(s) « {categorie['nom']} » mis à jour avec la fiche"
                             + (f" ({len(r['refus'])} refusé(s))." if r["refus"] else "."))
            return redirect(url_for("stock.ebay_fiche", code=code))
    actuelle = fiches.fiche(c, code)
    titre = f.get("titre", actuelle["titre"]) if request.method == "POST" else actuelle["titre"]
    description = f.get("description", actuelle["description"]) if request.method == "POST" else actuelle["description"]
    exemples = c.execute(produits.SQL_PRODUIT + " WHERE g.categorie_id = ? ORDER BY pr.id DESC LIMIT 30",
                         (categorie["id"],)).fetchall()
    choisi = next((x for x in exemples if x["code"] == request.values.get("exemple")), exemples[0] if exemples else None)
    apercu = None
    if choisi:
        _, provenance = photos_mod.pour_produit(c, choisi)
        v = fiches.valeurs(c, choisi, provenance_photos=provenance)
        titre_rendu, absents = fiches.rendre_titre(titre, v)
        v["titre"] = titre_rendu
        html_desc, retirees = fiches.rendre_description(c, description, v, choisi)
        apercu = {"titre": titre_rendu, "description": html_desc, "absents": absents, "retirees": retirees,
                  "valeurs": v}
    brouillons = c.execute("SELECT COUNT(*) FROM annonces a JOIN produits pr ON pr.id = a.produit_id"
                           " JOIN groupes g ON g.id = pr.groupe_id WHERE g.categorie_id = ? AND a.statut IN"
                           " ('brouillon', 'erreur')", (categorie["id"],)).fetchone()[0]
    return render_template("ebay_fiche.html", categorie=categorie, actuelle=actuelle, titre=titre, description=description,
                           champs=fiches.CHAMPS, exemples=exemples, choisi=choisi, apercu=apercu, brouillons=brouillons,
                           inconnus=fiches.champs_inconnus(titre) + fiches.champs_inconnus(description))


@bp.route("/ebay/apercu/<code>")
def ebay_apercu(code):
    """Aperçu de l'annonce telle qu'elle partira sur eBay (rien n'est envoyé)."""
    c = conn()
    pr = _produit_ou_404(code)
    a = produits_ebay.brouillon(c, pr)
    liste, provenance = photos_mod.pour_produit(c, pr)
    ligne = {"pr": pr, "a": a, "nb_photos": len(liste), "captures": photos_mod.captures(liste, dossier_photos())}
    produits_ebay.controle(c, [ligne])
    etats = {enum: lib for enum, _id, lib in compte.ETATS}
    return render_template("ebay_apercu.html", pr=pr, a=a, photos=liste, provenance=provenance, controle=ligne,
                           etat_texte=etats.get(a.get("etat"), a.get("etat") or "—"),
                           caracteristiques=sorted((a.get("aspects") or {}).items()))
