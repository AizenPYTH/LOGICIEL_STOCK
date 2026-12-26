"""Paramètres → Sauvegardes & fiabilité ; journal des erreurs ; protection contre les doubles envois."""

from __future__ import annotations

import hashlib
import logging
import threading
import time
import uuid
from collections import deque
from pathlib import Path

from flask import abort, current_app, flash, g, redirect, render_template, request, send_file, url_for
from werkzeug.exceptions import HTTPException

from . import sauvegardes, services
from .web import bp, conn, ecrire, operateur

journal = logging.getLogger("stock.web")


def _donnees() -> Path:
    return Path(current_app.config["DOSSIER_DONNEES"])


# --------------------------------------------------------------------------
# Journal de lenteur : chaque page qui met plus d'une demi-seconde est notée (pour corriger les vraies lenteurs)
# --------------------------------------------------------------------------

SEUIL_LENTEUR = 0.5
_lenteurs: deque = deque(maxlen=300)


@bp.before_app_request
def _chrono_debut():
    g.chrono = time.perf_counter()


@bp.after_app_request
def _chrono_fin(reponse):
    debut = getattr(g, "chrono", None)
    if debut is None or request.path.startswith(("/static/", "/photos/", "/bibliotheque/")):
        return reponse
    duree = time.perf_counter() - debut
    if duree >= SEUIL_LENTEUR:
        ligne = f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {duree:5.2f} s  {request.method} {request.path}"
        _lenteurs.appendleft(ligne)
        try:
            fichier = _donnees() / "lenteurs.log"
            with open(fichier, "a", encoding="utf-8") as f:
                f.write(ligne + "\n")
            if fichier.stat().st_size > 400_000:   # garde la fin seulement
                fichier.write_text("\n".join(fichier.read_text(encoding="utf-8").splitlines()[-1500:]) + "\n", encoding="utf-8")
        except OSError:
            pass
    return reponse


def lire_lenteurs(donnees: Path, n: int = 200) -> list[str]:
    try:
        return list(reversed((donnees / "lenteurs.log").read_text(encoding="utf-8").splitlines()[-n:]))
    except OSError:
        return list(_lenteurs)[:n]


def resume_lenteurs(lignes: list[str]) -> list[dict]:
    """Pages les plus lentes : nombre de fois, temps moyen et maximum."""
    import re
    par_page: dict[str, list[float]] = {}
    for l in lignes:
        m = re.search(r"([\d.]+) s  \w+ (\S+)", l)
        if m:
            chemin = re.sub(r"/[A-Z]{1,4}-\d+|/\d+", "/…", m.group(2))
            par_page.setdefault(chemin, []).append(float(m.group(1)))
    return sorted(({"page": k, "fois": len(v), "moyenne": sum(v) / len(v), "max": max(v)} for k, v in par_page.items()),
                  key=lambda x: (-x["fois"] * x["moyenne"]))[:15]


# --------------------------------------------------------------------------
# Double clic, double validation : un même envoi répété en moins de 4 s est ignoré
# --------------------------------------------------------------------------

DELAI_DOUBLON = 4.0
_envois: dict[str, float] = {}
_verrou_envois = threading.Lock()


# Actions qui n'écrivent rien (aperçu, recalcul, ouverture d'un panneau) : jamais bloquées.
ACTIONS_APERCU = ("actualiser", "apercu", "ouvrir:", "fermer:", "annuler:", "grouper", "verifier")


def _empreinte_envoi() -> str | None:
    if request.method != "POST" or request.path.startswith("/api/") or request.path.endswith("/photos"):
        return None
    if (request.form.get("action") or "").startswith(ACTIONS_APERCU):
        return None
    if request.headers.get("X-Requested-With") or not (request.content_type or "").startswith(
            ("application/x-www-form-urlencoded", "multipart/form-data")):
        return None
    h = hashlib.sha256(f"{request.remote_addr}|{request.path}|{request.query_string.decode()}".encode())
    for cle in sorted(request.form):
        for v in request.form.getlist(cle):
            h.update(f"|{cle}={v}".encode())
    for cle in sorted(request.files):
        for f in request.files.getlist(cle):
            h.update(f"|{cle}:{f.filename}:{f.content_length or f.mimetype}".encode())
    return h.hexdigest()


@bp.before_app_request
def _double_envoi():
    if current_app.testing and not current_app.config.get("ANTI_DOUBLON"):
        return None
    empreinte = _empreinte_envoi()
    if not empreinte:
        return None
    maintenant = time.monotonic()
    with _verrou_envois:
        for k in [k for k, t in _envois.items() if maintenant - t > DELAI_DOUBLON]:
            del _envois[k]
        if empreinte in _envois:
            doublon = True
        else:
            _envois[empreinte] = maintenant
            doublon = False
    if doublon:
        flash("Action déjà prise en compte : le deuxième envoi (double clic) a été ignoré.", "info")
        cible = request.referrer or request.path
        return redirect(cible if cible.startswith(("/", request.host_url)) else request.path)
    return None


# --------------------------------------------------------------------------
# Erreurs inattendues : notées dans le journal, page claire
# --------------------------------------------------------------------------

_dernieres_erreurs: deque = deque(maxlen=50)


@bp.app_errorhandler(Exception)
def _erreur_inattendue(exc):
    if isinstance(exc, HTTPException):
        return exc
    if current_app.testing and not current_app.config.get("PAGE_ERREUR"):
        raise exc
    reference = uuid.uuid4().hex[:8].upper()
    journal.exception("Erreur %s sur %s %s", reference, request.method, request.path)
    _dernieres_erreurs.appendleft({"reference": reference, "quand": services.maintenant(), "page": request.path,
                                   "message": f"{type(exc).__name__}: {exc}"[:300]})
    try:
        c = conn()
        c.rollback()
    except Exception:  # noqa: BLE001
        pass
    if request.path.startswith("/api/"):
        from flask import jsonify
        return jsonify({"ok": False, "message": f"Erreur inattendue (réf. {reference}) : rien n'a été enregistré.",
                        "reference": reference}), 500
    try:
        return render_template("erreur.html", reference=reference), 500
    except Exception:  # noqa: BLE001 — la base elle-même ne répond plus : page autonome, sans menu
        journal.exception("Page d'erreur impossible à afficher (réf. %s)", reference)
        return PAGE_SECOURS.replace("{reference}", reference), 500


PAGE_SECOURS = """<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>Erreur inattendue</title>
<style>body{font-family:Segoe UI,system-ui,sans-serif;background:#f6f7f9;color:#1d2433;display:grid;place-items:center;
min-height:100vh;margin:0}.c{background:#fff;border:1px solid #e3e6eb;border-radius:14px;padding:32px 36px;max-width:560px;
box-shadow:0 8px 30px rgba(20,30,50,.08)}h1{font-size:20px;margin:0 0 10px}p{color:#5b6475;line-height:1.5}
a{display:inline-block;margin-top:14px;padding:9px 16px;border-radius:9px;background:#2563eb;color:#fff;text-decoration:none}
</style></head><body><div class="c"><h1>Une erreur inattendue est survenue</h1>
<p>Rien n'a été enregistré pour cette action : vos données sont intactes. L'erreur est notée dans le fichier
<b>erreurs.log</b> du dossier des données (référence {reference}).</p>
<p>Si le problème continue, ouvrez Paramètres → Sauvegardes &amp; fiabilité → « Vérifier la base ».</p>
<a href="/">Revenir à l'accueil</a></div></body></html>"""


def lire_journal(donnees: Path, lignes: int = 120) -> list[str]:
    fichier = donnees / "erreurs.log"
    if not fichier.exists():
        return []
    with open(fichier, encoding="utf-8", errors="replace") as f:
        contenu = f.readlines()
    return [x.rstrip("\n") for x in contenu[-lignes:]][::-1]


# --------------------------------------------------------------------------
# Page des sauvegardes
# --------------------------------------------------------------------------

CLES_REGLAGES = ["sauvegarde_auto", "sauvegarde_intervalle_heures", "sauvegarde_conserver", "sauvegarde_copie_dossier"]


@bp.route("/parametres/sauvegardes", methods=["GET", "POST"])
def parametres_sauvegardes():
    c = conn()
    donnees = _donnees()
    controles = None
    if request.method == "POST":
        action = request.form.get("action")
        if action == "creer":
            def faire(cx):
                info = sauvegardes.creer(cx, donnees, "manuelle", operateur(), (request.form.get("note") or "").strip() or None)
                services.journaliser(cx, operateur(), "BASE", "Sauvegarde manuelle", info["nom"])
                return info
            ecrire(faire, lambda i: f"Sauvegarde {i['nom']} créée." + (f" {i['copie_externe']}." if i.get("copie_externe") else ""))
        elif action == "reglages":
            valeurs = {k: (request.form.get(k) or "").strip() for k in CLES_REGLAGES if k != "sauvegarde_auto"}
            valeurs["sauvegarde_auto"] = "1" if request.form.get("sauvegarde_auto") == "1" else "0"
            dossier_copie = valeurs.get("sauvegarde_copie_dossier")
            if dossier_copie and not Path(dossier_copie).is_dir():
                flash(f"Dossier « {dossier_copie} » introuvable : branchez la clé ou vérifiez le chemin.", "erreur")
                return redirect(url_for("stock.parametres_sauvegardes"))
            ecrire(lambda cx: (services.enregistrer_parametres(cx, valeurs),
                               services.journaliser(cx, operateur(), "BASE", "Réglages de sauvegarde modifiés",
                                                    ", ".join(f"{k}={v}" for k, v in valeurs.items()))),
                   "Réglages de sauvegarde enregistrés.")
        elif action == "verifier":
            controles = sauvegardes.verifier_base(c, donnees)
        elif action == "reparer":
            ecrire(lambda cx: _reparer(cx, request.form.get("quoi", ""), donnees), lambda m: m)
            controles = sauvegardes.verifier_base(c, donnees)
        elif action == "onedrive":
            cible = sauvegardes.dossier_onedrive()
            if not cible:
                flash("OneDrive introuvable sur ce PC. Ouvrez OneDrive (icône nuage près de l'horloge) et connectez-vous, "
                      "ou tapez un autre dossier dans « Copier aussi chaque sauvegarde ».", "erreur")
            else:
                cible.mkdir(parents=True, exist_ok=True)

                def brancher(cx):
                    services.enregistrer_parametres(cx, {"sauvegarde_copie_dossier": str(cible), "sauvegarde_auto": "1"})
                    cx.commit()          # la copie de la base (backup) attend que les écritures en cours soient validées
                    info = sauvegardes.creer(cx, donnees, "manuelle", operateur(), "première sauvegarde OneDrive")
                    services.journaliser(cx, operateur(), "BASE", "Sauvegarde OneDrive activée", str(cible))
                    return info
                ecrire(brancher, lambda i: f"Sauvegarde OneDrive activée : chaque sauvegarde (et chaque photo) est copiée "
                                           f"dans {cible}. Première sauvegarde faite.")
        elif action == "transfert_creer":
            def preparer(cx):
                info = sauvegardes.creer(cx, donnees, "transfert", operateur(), "pour un autre PC")
                services.journaliser(cx, operateur(), "BASE", "Transfert vers un autre PC préparé", info["nom"])
                return info
            info, _err = ecrire(preparer, None)
            if info:
                sauvegardes.ouvrir_transfert(info["nom"])
        elif action == "transfert_fermer":
            sauvegardes._transferts.clear()
        elif action == "transfert_recevoir":
            try:
                info = sauvegardes.recevoir(donnees, request.form.get("adresse", ""), request.form.get("code", ""),
                                            current_app.config["PORT"])
                flash(f"Stock de l'autre PC reçu et vérifié ({info['comptes'].get('pieces', 0)} pièces). "
                      "Dernière étape : tapez RESTAURER en bas, puis cliquez « Restaurer cette sauvegarde ».", "ok")
                return redirect(url_for("stock.sauvegarde_restaurer", nom=info["nom"]))
            except sauvegardes.ErreurSauvegarde as exc:
                flash(str(exc), "erreur")
        elif action == "importer":
            f = request.files.get("archive")
            if not f or not f.filename:
                flash("Choisissez une archive .zip.", "erreur")
            else:
                try:
                    info = sauvegardes.importer(donnees, f.filename, f.read())
                    flash(f"Archive vérifiée et ajoutée : {info['nom']}. Vous pouvez maintenant la restaurer.", "ok")
                except sauvegardes.ErreurSauvegarde as exc:
                    flash(str(exc), "erreur")
        if controles is None:
            return redirect(url_for("stock.parametres_sauvegardes"))
    liste = sauvegardes.lister(donnees)
    return render_template(
        "parametres_sauvegardes.html", sauvegardes=liste, p=services.parametres(c), dossier=donnees,
        derniere=liste[0] if liste else None, derniere_auto=sauvegardes.derniere_auto(donnees),
        controles=controles, journal_erreurs=lire_journal(donnees),
        lenteurs=lire_lenteurs(donnees), resume_lenteurs=resume_lenteurs(lire_lenteurs(donnees, 1500)), erreurs_recentes=list(_dernieres_erreurs),
        evenements=c.execute("SELECT * FROM historique WHERE objet = 'BASE' ORDER BY id DESC LIMIT 15").fetchall(),
        types=sauvegardes.TYPES, transfert=sauvegardes.transfert_ouvert(), onedrive=sauvegardes.dossier_onedrive(),
        adresses_pc=[f"{ip}" + ("" if current_app.config["PORT"] == _port_defaut() else f":{current_app.config['PORT']}")
                     for ip in _ips()],
    )


def _port_defaut():
    from .config import PORT_PAR_DEFAUT
    return PORT_PAR_DEFAUT


def _ips():
    from . import reseau
    return reseau.adresses_locales()


@bp.route("/transfert/<code>")
def transfert_telecharger(code):
    """L'autre PC du réseau récupère l'archive avec le code à 6 chiffres affiché sur ce PC."""
    try:
        chemin = sauvegardes.archive_du_code(_donnees(), code)
    except sauvegardes.ErreurSauvegarde:
        abort(404)
    return send_file(chemin, mimetype="application/zip", as_attachment=True, download_name=chemin.name)


def _reparer(cx, quoi, donnees):
    message = sauvegardes.reparer(cx, quoi, donnees)
    services.journaliser(cx, operateur(), "BASE", "Réparation", message)
    return message


@bp.route("/parametres/sauvegardes/<nom>/telecharger")
def sauvegarde_telecharger(nom):
    try:
        chemin = sauvegardes.trouver(_donnees(), nom)
    except sauvegardes.ErreurSauvegarde:
        abort(404)
    return send_file(chemin, mimetype="application/zip", as_attachment=True, download_name=chemin.name)


@bp.route("/parametres/sauvegardes/<nom>/verifier", methods=["POST"])
def sauvegarde_verifier(nom):
    try:
        v = sauvegardes.verifier_archive(sauvegardes.trouver(_donnees(), nom))
        flash(f"{nom} : " + " ".join(v["messages"]), "ok" if v["ok"] else "erreur")
    except sauvegardes.ErreurSauvegarde as exc:
        flash(str(exc), "erreur")
    return redirect(url_for("stock.parametres_sauvegardes"))


@bp.route("/parametres/sauvegardes/<nom>/restaurer", methods=["GET", "POST"])
def sauvegarde_restaurer(nom):
    donnees = _donnees()
    try:
        chemin = sauvegardes.trouver(donnees, nom)
    except sauvegardes.ErreurSauvegarde:
        abort(404)
    if request.method == "POST":
        if (request.form.get("confirmation") or "").strip().upper() != "RESTAURER":
            flash("Tapez RESTAURER pour confirmer.", "erreur")
            return redirect(url_for("stock.sauvegarde_restaurer", nom=nom))
        try:
            r = sauvegardes.restaurer(conn(), donnees, nom, operateur())
            flash(f"Sauvegarde {nom} restaurée. L'état précédent est gardé dans {r['avant']['nom']}"
                  + (f" ; {r['photos_restaurees']} photo(s) récupérée(s)." if r["photos_restaurees"] else "."), "ok")
        except sauvegardes.ErreurSauvegarde as exc:
            flash(str(exc), "erreur")
        return redirect(url_for("stock.parametres_sauvegardes"))
    actuel = sauvegardes._comptes(conn())
    return render_template("sauvegarde_restaurer.html", s=sauvegardes._decrire(chemin),
                           verification=sauvegardes.verifier_archive(chemin), actuel=actuel)


@bp.route("/parametres/sauvegardes/<nom>/supprimer", methods=["POST"])
def sauvegarde_supprimer(nom):
    try:
        sauvegardes.supprimer(_donnees(), nom)
        ecrire(lambda cx: services.journaliser(cx, operateur(), "BASE", "Sauvegarde supprimée", nom),
               f"Sauvegarde {nom} supprimée.")
    except sauvegardes.ErreurSauvegarde as exc:
        flash(str(exc), "erreur")
    return redirect(url_for("stock.parametres_sauvegardes"))
