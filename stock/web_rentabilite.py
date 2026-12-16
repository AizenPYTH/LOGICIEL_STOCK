"""Rentabilité : tableau par palette, fournisseur, modèle et mois ; frais d'une palette ; réglages du calcul."""

from __future__ import annotations

from flask import abort, redirect, render_template, request, url_for

from . import rentabilite as rentab
from . import services
from .web import bp, conn, ecrire, operateur

VUES = {"palettes": "Par palette", "fournisseurs": "Par fournisseur", "modeles": "Par modèle de Mac", "mois": "Par mois"}


@bp.route("/rentabilite", methods=["GET", "POST"])
def rentabilite():
    if request.method == "POST":
        f = request.form
        ecrire(lambda c: rentab.enregistrer_reglages(c, operateur(), f.get("methode", "aucune"), f.get("taux_ebay"),
                                                          f.get("fixe_ebay"), f.get("envoi")),
               "Réglages du calcul enregistrés.")
        return redirect(url_for("stock.rentabilite", vue=request.args.get("vue", "palettes")))
    vue = request.args.get("vue", "palettes")
    if vue not in VUES:
        vue = "palettes"
    calc = rentab.Calcul(conn())
    lignes = {"palettes": calc.palettes, "fournisseurs": calc.fournisseurs, "modeles": calc.modeles,
              "mois": calc.mois}[vue]()
    return render_template("rentabilite.html", vue=vue, vues=VUES, lignes=lignes, total=calc.total(), calc=calc,
                           methodes=rentab.METHODES, non_reliees=calc.non_reliees())


@bp.route("/lots/<code>/frais", methods=["POST"])
def lot_frais(code):
    c = conn()
    lot = services.lot_par_code(c, code.upper())
    if not lot:
        abort(404)
    f = request.form
    if f.get("supprimer"):
        ecrire(lambda cx: rentab.supprimer_frais(cx, operateur(), lot, int(f["supprimer"])), "Frais supprimé.")
    else:
        ecrire(lambda cx: rentab.ajouter_frais(cx, operateur(), lot, f.get("type", "autre"), f.get("libelle"),
                                                    f.get("montant"), f.get("date")), "Frais ajouté.")
    return redirect(url_for("stock.lot", code=lot["code"]) + "#rentabilite")
