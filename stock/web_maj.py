"""Pages de la mise à jour du logiciel (même blueprint que le reste)."""

from flask import current_app, flash, jsonify, redirect, render_template, url_for

from . import db, maj
from .web import bp, operateur


@bp.route("/mise-a-jour")
def mise_a_jour():
    return render_template("mise_a_jour.html", m=maj.etat_public())


@bp.route("/mise-a-jour/verifier", methods=["POST"])
def mise_a_jour_verifier():
    e = maj.verifier(force=True)
    if not e["locale"]["build"]:
        flash("Version de développement : pas de mise à jour automatique.", "info")
    elif e["erreur"]:
        flash(e["erreur"], "erreur")
    elif e["disponible"]:
        flash(f"Nouvelle version disponible : {e['disponible']['build']}.", "ok")
    else:
        flash("Vous avez déjà la dernière version.", "ok")
    return redirect(url_for("stock.mise_a_jour"))


@bp.route("/mise-a-jour/installer", methods=["POST"])
def mise_a_jour_installer():
    chemin = current_app.config["CHEMIN_DB"]
    if not maj.lancer_installation(lambda: db.connecter(chemin), current_app.config["DOSSIER_DONNEES"], operateur()):
        flash("Une installation est déjà en cours.", "info")
    return redirect(url_for("stock.mise_a_jour"))


@bp.route("/api/mise-a-jour")
def api_mise_a_jour():
    e = maj.etat_public()
    return jsonify({"installation": e["installation"], "disponible": bool(e["disponible"])})
