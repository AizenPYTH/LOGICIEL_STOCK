"""Page « Assistant IA » : discussion avec Claude, branchée sur les fonctions du logiciel."""
from __future__ import annotations

from pathlib import Path

from flask import current_app, flash, jsonify, redirect, render_template, request, url_for

from . import assistant
from .web import bp, conn, ecrire, operateur


def _ctx() -> assistant.Contexte:
    cfg = current_app.config
    return assistant.Contexte(Path(cfg["CHEMIN_DB"]), Path(cfg["DOSSIER_DONNEES"]), operateur(),
                              demo=bool(cfg.get("DEMO")), test=bool(cfg.get("TESTING")))


@bp.route("/assistant")
def assistant_page():
    return render_template("assistant.html", reg=assistant.reglages(conn()))


@bp.route("/assistant/reglages", methods=["POST"])
def assistant_reglages():
    f = request.form
    cle = f.get("cle") if (f.get("cle") or "").strip() or f.get("effacer_cle") else None
    if f.get("effacer_cle"):
        cle = ""
    ecrire(lambda c: assistant.enregistrer_reglages(c, operateur(), cle, f.get("budget")), "Réglages de l'assistant enregistrés.")
    return redirect(url_for("stock.assistant_page"))


def _repondre(action):
    try:
        return jsonify({"ok": True, **action()})
    except (assistant.ErreurAssistant, assistant.ErreurMetier) as exc:
        return jsonify({"ok": False, "erreur": str(exc)}), 200
    except Exception as exc:  # noqa: BLE001
        current_app.logger.exception("Assistant")
        return jsonify({"ok": False, "erreur": f"Erreur inattendue : {exc}"}), 200


@bp.route("/assistant/api/nouvelle", methods=["POST"])
def assistant_nouvelle():
    return jsonify({"ok": True, "conversation": assistant.nouvelle_conversation(),
                    "depense": assistant.depense_du_jour(conn())})


@bp.route("/assistant/api/message", methods=["POST"])
def assistant_message():
    d = request.get_json(silent=True) or {}
    return _repondre(lambda: {**assistant.envoyer(d.get("conversation"), d.get("texte"), _ctx()),
                              "depense": assistant.depense_du_jour_chemin(current_app.config["CHEMIN_DB"])})


@bp.route("/assistant/api/confirmer", methods=["POST"])
def assistant_confirmer():
    d = request.get_json(silent=True) or {}
    return _repondre(lambda: {**assistant.confirmer(d.get("conversation"), bool(d.get("ok")), _ctx()),
                              "depense": assistant.depense_du_jour_chemin(current_app.config["CHEMIN_DB"])})
