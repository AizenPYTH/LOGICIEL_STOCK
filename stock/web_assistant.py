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
    ecrire(lambda c: assistant.enregistrer_reglages(c, operateur(), cle, f.get("budget"), f.get("mode")), "Réglages de l'assistant enregistrés.")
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


def _touches_dictee_windows() -> bool:
    """Ouvre la dictée vocale de Windows (Windows + H) dans la case où se trouve le curseur."""
    import sys
    if sys.platform != "win32":
        return False
    import ctypes
    import time
    user32 = ctypes.windll.user32
    time.sleep(0.25)   # la case vient de recevoir le curseur
    vk_win, vk_h, relacher = 0x5B, 0x48, 0x0002
    user32.keybd_event(vk_win, 0, 0, 0)
    user32.keybd_event(vk_h, 0, 0, 0)
    time.sleep(0.05)
    user32.keybd_event(vk_h, 0, relacher, 0)
    user32.keybd_event(vk_win, 0, relacher, 0)
    return True


@bp.route("/assistant/api/dictee", methods=["POST"])
def assistant_dictee():
    # Seulement sur le PC lui-même (la fenêtre du logiciel) : un téléphone ou un autre PC dicte avec son propre micro.
    if request.remote_addr not in ("127.0.0.1", "::1") or current_app.config.get("TESTING"):
        return jsonify({"ok": True, "windows": False})
    try:
        return jsonify({"ok": True, "windows": _touches_dictee_windows()})
    except Exception as exc:  # noqa: BLE001
        return jsonify({"ok": False, "windows": False, "erreur": str(exc)})


@bp.route("/controle/voix", methods=["POST"])
def controle_voix():
    """Contrôle à la voix : ce que l'opérateur a dit → formulaire rempli + phrase à dire dans son casque."""
    from . import controle_voix as cv
    d = request.get_json(silent=True) or {}
    return _repondre(lambda: cv.comprendre(Path(current_app.config["CHEMIN_DB"]), d.get("piece") or "",
                                           d.get("texte") or "", d.get("etat") or {}))
