"""Pages du logiciel (PC) et API du scanner (téléphone Zebra).

Ce module : outils communs, tableau de bord, recherche, étiquettes et file d'impression,
paramètres, page et API du téléphone Zebra. Les pages de l'atelier sont dans web_atelier,
celles d'eBay dans web_ebay (même blueprint).
"""

from __future__ import annotations

import io
import itertools
import re
import sqlite3
import tempfile
import threading
import zipfile
from collections import deque
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from flask import (
    Blueprint, Response, abort, current_app, flash, g, jsonify, make_response, redirect,
    render_template, request, send_file, url_for,
)

from . import apple, atelier, db, etiquettes, impression, maj, produits, reseau, services, zebra
from .ebay import annonces as ebay_annonces
from .ebay import compte as ebay_compte
from .ebay import poste as ebay_poste
from .ebay import synchro as ebay_synchro
from .ebay import produits_ebay
from .icones import icone
from .services import ErreurMetier

bp = Blueprint("stock", __name__)
bp.add_app_template_global(icone, "icone")  # global : utilisable aussi dans les macros importées


# --------------------------------------------------------------------------
# Outils communs
# --------------------------------------------------------------------------

def conn() -> sqlite3.Connection:
    if "conn" not in g:
        g.conn = db.connecter(current_app.config["CHEMIN_DB"])
    return g.conn


# Pages sensibles ouvertes seulement depuis le PC lui-même (pas depuis un autre appareil du réseau).
CHEMINS_PC_SEUL = ("/parametres/ebay", "/ebay/connexion", "/ebay/code", "/ebay/reprendre", "/ebay/deconnexion",
                   "/sauvegarde", "/parametres/sauvegardes", "/ebay/sauvegarde",
                   "/mise-a-jour")
CHEMINS_TELEPHONE = {"/scan", "/api/statut", "/api/scan", "/api/bac/deplacer", "/api/imprimer", "/api/piece/action",
                     "/studio", "/api/studio/identifier", "/api/studio/declencheur"}


@bp.before_app_request
def _reseau_local():
    """Comme EBAY MANAGER : uniquement le PC et les appareils du réseau local (Zebra)."""
    if not zebra.adresse_locale(request.remote_addr):
        return Response("Réseau local uniquement.", status=403, mimetype="text/plain; charset=utf-8")
    if any(request.path.startswith(c) for c in CHEMINS_PC_SEUL) and not zebra.est_ce_pc(request.remote_addr):
        # Un téléphone ou un autre appareil du Wi-Fi ne voit jamais les clés eBay, les sauvegardes ni la mise à jour.
        return Response("Réservé au PC du logiciel.", status=403, mimetype="text/plain; charset=utf-8")
    if request.path in CHEMINS_TELEPHONE or (request.method == "POST" and request.path.endswith("/photos")):
        zebra.noter_contact(request.remote_addr, request.headers.get("User-Agent", ""))
    return None


@bp.before_app_request
def _meme_origine():
    """Refuse les envois venant d'un autre site (protection simple contre le CSRF)."""
    if request.method == "POST":
        origine = request.headers.get("Origin") or request.headers.get("Referer")
        if origine and urlparse(origine).netloc != request.host:
            abort(403)


@bp.teardown_app_request
def _fermer(_exc):
    c = g.pop("conn", None)
    if c is not None:
        c.close()


def operateur() -> str | None:
    return (request.cookies.get("operateur") or "").strip() or None


def retour_sur(defaut: str) -> str:
    """Adresse de retour fournie par un formulaire, limitée au logiciel lui-même."""
    cible = request.form.get("retour") or request.args.get("retour") or ""
    if cible.startswith("/") and not cible.startswith("//") and not urlparse(cible).netloc:
        return cible
    return defaut


def ecrire(action, message_ok=None):
    """Exécute une écriture ; valide si tout va bien, annule et affiche l'erreur sinon."""
    c = conn()
    try:
        resultat = action(c)
        c.commit()
        if message_ok:
            flash(message_ok if isinstance(message_ok, str) else message_ok(resultat), "ok")
        impression.reveiller()
        return resultat, None
    except (ErreurMetier, apple.ErreurApple, impression.ErreurImpression) as exc:
        c.rollback()
        flash(str(exc), "erreur")
        return None, str(exc)


def url_fiche(trouve: dict) -> str:
    return {
        "piece": lambda c: url_for("stock.piece", code=c),
        "produit": lambda c: url_for("stock.produit", code=c),
        "bac": lambda c: url_for("stock.bac", code=c),
        "mac": lambda c: url_for("stock.mac", code=c),
        "lot": lambda c: url_for("stock.lot", code=c),
    }[trouve["type"]](trouve["code"])


MODES_IMPRIMANTE = {"dymo": "DYMO", "navigateur": "navigateur", "zebra_reseau": "Zebra réseau", "zebra_windows": "Zebra USB"}


def etat_systeme() -> dict:
    c = conn()
    params = services.parametres(c)
    mode = impression.mode_reel(params)
    e = impression.etat_imprimante()
    file = impression.compteurs(c)
    if mode == "dymo":
        if e["pret"] is None:
            classe, texte = "attente", "vérification…"
        elif e["pret"]:
            classe, texte = "ok", "DYMO prête"
        else:
            classe, texte = "attente", "DYMO absente"
    elif mode == "navigateur" and impression.sans_dymo(params):
        classe, texte = "ok", "feuille A4"
    elif mode == "navigateur":
        classe, texte = "attente", "par le navigateur"
    else:
        classe, texte = ("ok" if e["pret"] is not False else "attente"), MODES_IMPRIMANTE.get(mode, mode)
    if file["erreur"]:
        classe, texte = "erreur", f"{file['erreur']} en erreur"
    elif file["en_attente"]:
        texte = f"{file['en_attente']} en attente"
    ebay = ebay_compte.etat(c)
    synchro = ebay_synchro.etat(c)
    ebay = {**ebay, "classe": "ok" if ebay["connecte"] else ("attente" if ebay["configure"] else "")}
    if ebay["connecte"] and synchro["erreur"]:
        ebay.update(classe="attente", texte="erreur de synchro")
    elif ebay["connecte"] and synchro["en_cours"]:
        ebay.update(texte="synchronisation…")
    if current_app.config.get("DEMO"):
        ebay.update(classe="", texte="désactivé (démo)")
    return {
        "ebay": ebay,
        "synchro": synchro,
        "imprimante": {"classe": classe, "texte": texte, "message": e.get("message")},
        "zebra": zebra.etat(),
    }


def mode_bureau() -> bool:
    """Vrai dans la fenêtre du logiciel (exe), faux dans un navigateur ou sur le Zebra."""
    return request.args.get("fenetre") == "bureau" or request.cookies.get("fenetre") == "bureau"


@bp.after_app_request
def _cookie_bureau(reponse):
    if request.args.get("fenetre") == "bureau" and request.cookies.get("fenetre") != "bureau":
        reponse.set_cookie("fenetre", "bureau", max_age=10 * 365 * 86400, samesite="Lax", httponly=True)
    return reponse


# Mode démonstration : ce qui toucherait au vrai compte eBay est refusé avant même d'arriver à la page.
ACTIONS_EBAY_INTERDITES_EN_DEMO = {
    "stock.ebay_connexion", "stock.ebay_code", "stock.ebay_reprendre", "stock.ebay_synchroniser",
    "stock.ebay_actualiser", "stock.ebay_emplacement", "stock.ebay_exporter_connexion", "stock.ebay_importer_connexion",
}


@bp.before_app_request
def _garde_demo():
    if not current_app.config.get("DEMO"):
        return None
    interdit = request.endpoint in ACTIONS_EBAY_INTERDITES_EN_DEMO or (
        request.endpoint == "stock.parametres_ebay" and request.method == "POST")
    if not interdit:
        return None
    from . import MESSAGE_EBAY_DEMO
    flash(MESSAGE_EBAY_DEMO, "attention")
    return redirect(url_for("stock.parametres_ebay"))


@bp.route("/demo/reinitialiser", methods=["POST"])
def demo_reinitialiser():
    if not current_app.config.get("DEMO"):
        abort(404)
    from . import demo
    dossier = Path(current_app.config["DOSSIER_DONNEES"]) / "photos"
    ecrire(lambda c: demo.reinitialiser(c, dossier),
           "Démonstration remise à zéro : le jeu de données fictif d'origine est revenu.")
    return redirect(url_for("stock.accueil"))


@bp.route("/demo/ouvrir", methods=["POST"])
def demo_ouvrir():
    """Ouvre la démonstration dans une deuxième fenêtre (autre processus, autre dossier, autre port)."""
    if current_app.config.get("DEMO"):
        return redirect(url_for("stock.accueil"))
    if request.remote_addr not in ("127.0.0.1", "::1"):
        flash("La démonstration s'ouvre depuis le PC du logiciel.", "erreur")
    elif current_app.config.get("TESTING"):
        flash("Démonstration non lancée pendant les tests automatiques.", "info")
    else:
        import subprocess
        import sys
        if getattr(sys, "frozen", False):
            commande = [sys.executable, "--demo"]
        else:
            commande = [sys.executable, str(Path(__file__).resolve().parent.parent / "lancer.py"), "--demo"]
        subprocess.Popen(commande, close_fds=True)  # notre propre programme, avec --demo
        flash("La démonstration s'ouvre dans une deuxième fenêtre (bandeau orange « MODE DÉMONSTRATION »).", "ok")
    return redirect(url_for("stock.parametres_donnees") + "#demonstration")


@bp.app_context_processor
def _contexte():
    stats = services.statistiques(conn())
    poste = services.parametres(conn())
    return {
        # Poste sans compte eBay / sans téléphone Zebra (logiciel partagé) : ces parties sont masquées.
        "poste_ebay": poste.get("poste_ebay", "1") != "0",
        "poste_zebra": poste.get("poste_zebra", "1") != "0",
        "operateur": operateur(),
        "RESULTATS": services.RESULTATS,
        "ETATS": atelier.ETATS,
        "DECISIONS": atelier.DECISIONS,
        "STATUTS_MAC": services.STATUTS_MAC,
        "STATUTS_PIECE": services.STATUTS_PIECE,
        "STATUTS_ANNONCE": ebay_annonces.STATUTS_ANNONCE,
        "STATUTS_IMPRESSION": impression.STATUTS,
        "GRADES": produits.GRADES,
        "GRADES_ECRAN": produits.GRADES_ECRAN,
        "GRADES_TOUS": produits.GRADES_TOUS,
        "ETATS_TECHNIQUES": atelier.ETATS_TECHNIQUES,
        "DISPOSITIONS": impression.DISPOSITIONS,
        "ORIGINES": produits.ORIGINES,
        "decrire_661": apple.decrire_661,
        "version": current_app.config["VERSION"],
        "nav": stats,
        "etat": etat_systeme(),
        "bureau": mode_bureau(),
        "mode_demo": bool(current_app.config.get("DEMO")),
        "maj": maj.etat_public(),
        "maj_message": maj.message_a_afficher(),
    }


JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre"]


def date_longue(d: datetime) -> str:
    return f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]} {d.year}"


@bp.app_template_filter("palette")
def _palette(code):
    """LOT-001 → le nom donné à la palette (« Foxway décembre »), sinon le code."""
    if not code:
        return code
    if "noms_palettes" not in g:
        try:
            g.noms_palettes = {r["code"]: r["nom"] for r in conn().execute("SELECT code, nom FROM lots WHERE nom IS NOT NULL")}
        except Exception:  # noqa: BLE001
            g.noms_palettes = {}
    return g.noms_palettes.get(str(code), code)


@bp.app_template_filter("date_fr")
def _date_fr(valeur):
    if not valeur:
        return ""
    try:
        if len(valeur) == 10:
            return datetime.strptime(valeur, "%Y-%m-%d").strftime("%d/%m/%Y")
        return datetime.strptime(valeur, "%Y-%m-%d %H:%M:%S").strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return valeur


@bp.app_template_filter("euros")
def _euros(valeur):
    if valeur in (None, ""):
        return ""
    try:
        return f"{float(valeur):,.2f} €".replace(",", " ").replace(".", ",")
    except (TypeError, ValueError):
        return str(valeur)


@bp.app_template_filter("pourcent")
def _pourcent(valeur, total):
    try:
        return max(0, min(100, round(100 * (valeur or 0) / total))) if total else 0
    except (TypeError, ZeroDivisionError):
        return 0


# --------------------------------------------------------------------------
# Tableau de bord, opérateur, recherche
# --------------------------------------------------------------------------

@bp.route("/")
def accueil():
    c = conn()
    port = current_app.config["PORT"]
    adresses = [f"http://{ip}:{port}/scan" for ip in reseau.adresses_locales()]
    lots_en_cours = [lot for lot in services.lots(c) if (lot["nb_a_diagnostiquer"] or 0) + (lot["nb_a_demonter"] or 0) > 0][:5]
    par_categorie = c.execute(
        "SELECT c.nom, COUNT(*) AS n FROM pieces p JOIN categories c ON c.id = p.categorie_id"
        " WHERE p.statut = 'en_stock' GROUP BY c.id ORDER BY n DESC LIMIT 8").fetchall()
    return render_template(
        "accueil.html",
        stats=services.statistiques(c),
        lots_en_cours=lots_en_cours,
        par_categorie=par_categorie,
        recents=services.historique(c, limite=12),
        adresses=adresses,
        qr_adresse=etiquettes.svg_qr(adresses[0]) if adresses else None,
        aujourdhui=date_longue(datetime.now()).capitalize(),
        dernieres_ventes=c.execute(
            "SELECT v.*, p.code AS piece_code FROM ebay_ventes v LEFT JOIN pieces p ON p.id = v.piece_id"
            " WHERE v.annulee = 0 ORDER BY v.vendue_le DESC LIMIT 5").fetchall(),
        a_preparer=c.execute("SELECT COUNT(*) FROM pieces WHERE statut = 'reservee'").fetchone()[0],
    )


@bp.route("/operateur", methods=["POST"])
def choisir_operateur():
    nom = (request.form.get("operateur") or "").strip()[:40]
    reponse = make_response(redirect(retour_sur(url_for("stock.accueil"))))
    if nom:
        reponse.set_cookie("operateur", nom, max_age=3600 * 24 * 365, samesite="Lax")
    else:
        reponse.delete_cookie("operateur")
    return reponse


@bp.route("/aller")
def aller():
    code = request.args.get("code", "")
    trouve = services.resoudre(conn(), code)
    if trouve:
        return redirect(url_fiche(trouve))
    if apple.reference_connue(conn(), code.strip().upper()):
        return redirect(url_for("stock.macs", reference=code.strip().upper()))
    if re.fullmatch(r"820-\d{4,5}(-[A-Z0-9]+)?", code.strip().upper()):  # numéro de carte mère
        modeles = apple.rechercher(conn(), code.strip())
        if len(modeles) == 1:
            return redirect(url_for("stock.apple_modele", modele_id=modeles[0]["id"]))
    return redirect(url_for("stock.recherche", q=code.strip()))


@bp.route("/recherche")
def recherche():
    q = request.args.get("q", "").strip()
    resultats = services.rechercher(conn(), q) if q else None
    if resultats is not None:
        p661 = resultats.get("p661")
        resultats["modeles"] = ([m for ref in p661["references"] for m in apple.rechercher(conn(), ref)][:20]
                                if p661 and p661["references"] else apple.rechercher(conn(), q)[:20])
    return render_template("recherche.html", q=q, resultats=resultats)


@bp.route("/historique")
def historique():
    objet = request.args.get("objet", "").strip().upper() or None
    return render_template("historique.html", lignes=services.historique(conn(), objet, limite=500), objet=objet)


# --------------------------------------------------------------------------
# Étiquettes et file d'impression
# --------------------------------------------------------------------------

def _codes_demandes() -> list[str]:
    codes = []
    for valeur in request.values.getlist("codes"):
        for code in valeur.replace(",", " ").split():
            if code and code.strip().upper() not in codes:
                codes.append(code.strip().upper())
    return codes


def _imprimer(codes: list[str], retour: str, origine: str = "manuel", meme_rouleau: bool = False):
    """Bouton « Imprimer » : mise en file (DYMO / Zebra), ou page d'impression en mode navigateur."""
    if not codes:
        flash("Aucune étiquette sélectionnée.", "erreur")
        return redirect(retour)
    params = services.parametres(conn())
    from .poste import poste_de_la_requete
    if impression.mode_reel(params) == "navigateur" and not poste_de_la_requete():   # un poste connecté imprime chez lui
        return redirect(url_for("stock.etiquettes_apercu", codes=",".join(codes), imprimer=1, retour=retour))
    # meme_rouleau : bac imprimé avec ses pièces (réception) → même rouleau que les pièces, jamais un rouleau vide
    rouleau = impression.rouleau_pour(params, "P-") if meme_rouleau else None
    n, _ = ecrire(lambda c: impression.mettre_en_file(c, codes, origine=origine, operateur=operateur(), rouleau=rouleau))
    if n:
        flash(f"{n} étiquette(s) envoyée(s) à l'imprimante." if n > 1 else f"Étiquette {codes[0]} envoyée à l'imprimante.", "ok")
    elif n == 0:
        flash("Ces étiquettes sont déjà dans la file d'impression.", "attention")
    return redirect(retour)


@bp.route("/etiquettes/imprimer", methods=["POST"])
def etiquettes_imprimer():
    origine = "reimpression" if request.form.get("reimpression") else "manuel"
    return _imprimer(_codes_demandes(), retour_sur(url_for("stock.accueil")), origine)


@bp.route("/etiquettes/apercu")
def etiquettes_apercu():
    """Mode navigateur (secours) : page d'étiquettes avec la fenêtre d'impression."""
    params = services.parametres(conn())
    f = etiquettes.Format.depuis_parametres(params)
    codes = _codes_demandes()
    # Imprimante ordinaire : toutes les étiquettes sur une feuille A4 (à découper), au lieu d'une par page.
    feuille = request.args.get("feuille") or params.get("impression_feuille") or (
        "a4" if impression.sans_dymo(params) else "etiquette")
    if request.args.get("test"):
        # Test sur feuille A4 : deux QR différents, reconnus au scan (« étiquette de test lue »).
        etiqs = [etiquettes.etiquette_test(c) for c in etiquettes.CODES_TEST_PAIRE] if feuille == "a4" \
            else [etiquettes.etiquette_test()]
    else:
        etiqs = [e for e in (etiquettes.etiquette_pour(conn(), c) for c in codes) if e]
    autre = request.args.to_dict(flat=False)
    autre.update(feuille=["etiquette" if feuille == "a4" else "a4"], imprimer=["0"])
    return render_template(
        "etiquettes.html", plans=[etiquettes.plan_mm(e, f) for e in etiqs], format=f,
        a4=feuille == "a4", url_autre_feuille=url_for("stock.etiquettes_apercu", **autre),
        imprimer=request.args.get("imprimer") == "1", retour=retour_sur(url_for("stock.accueil")),
        ids_file=request.args.get("file", ""),
    )


@bp.route("/etiquettes/image/<code>.png")
def etiquette_image(code):
    """Aperçu exact de l'étiquette DYMO (même dessin que l'impression)."""
    params = services.parametres(conn())
    rouleau = request.args.get("rouleau") or impression.rouleau_pour(params, code)
    r = impression.reglages_rouleau(params, rouleau if rouleau in impression.ROULEAUX else "gauche")
    e = etiquettes.etiquette_pour(conn(), code)
    if e is None:
        abort(404)
    from . import dymo
    if (params.get("imprimante_mode") or "dymo") == "dymo" and dymo.disponible() and \
            dymo.etiqueteuse_simple(dymo.trouver(params.get("dymo_imprimante"))):
        return Response(etiquettes.png_bande(e, params.get("makeid_bande")), mimetype="image/png",
                        headers={"Cache-Control": "no-store"})
    mode = request.args.get("mode") if request.args.get("mode") in impression.CODES else r["code"]
    contenu = etiquettes.png(e, r["largeur_mm"], r["hauteur_mm"], mode, r["nom"])
    return Response(contenu, mimetype="image/png", headers={"Cache-Control": "no-store"})


@bp.route("/etiquettes/bande/<code>.png")
def etiquette_bande_image(code):
    """Aperçu d'une étiquette sur bande MakeID D50 (26 ou 50 mm), à la taille réelle à 300 dpi."""
    format_bande = request.args.get("format") or services.parametres(conn()).get("makeid_bande")
    e = etiquettes.etiquette_pour(conn(), code)
    if e is None:
        abort(404)
    return Response(etiquettes.png_bande(e, format_bande), mimetype="image/png", headers={"Cache-Control": "no-store"})


@bp.route("/etiquettes/rangee.png")
def etiquette_rangee_image():
    """Aperçu exact d'une rangée DYMO 11353 (deux étiquettes côte à côte, bords en gris)."""
    params = services.parametres(conn())
    r = impression.reglages_rouleau(params, "gauche")
    codes = [x for x in request.args.get("codes", "").split(",") if x][:2] or impression.codes_test_paire(conn())
    etiqs = [etiquettes.etiquette_pour(conn(), x) for x in codes]
    if any(e is None for e in etiqs):
        abort(404)
    contenu = etiquettes.png_rangee(impression.pages_en_rangees(etiqs, 2)[0], impression.rangee(r | {"par_rangee": 2}))
    return Response(contenu, mimetype="image/png", headers={"Cache-Control": "no-store"})


@bp.route("/etiquettes/zpl")
def etiquettes_zpl():
    params = services.parametres(conn())
    codes = _codes_demandes()
    etiqs = [etiquettes.etiquette_test()] if request.args.get("test") else [
        e for e in (etiquettes.etiquette_pour(conn(), c) for c in codes) if e
    ]
    texte = etiquettes.zpl(etiqs, etiquettes.Format.depuis_parametres(params))
    return Response(texte, mimetype="text/plain; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=etiquettes.zpl"})


@bp.route("/impressions", methods=["GET", "POST"])
def impressions():
    c = conn()
    if request.method == "POST":
        action = request.form.get("action")
        ident = request.form.get("id", "")
        if action == "relancer" and ident.isdigit():
            ecrire(lambda c: impression.relancer(c, int(ident)), "Étiquette remise dans la file.")
        elif action == "annuler" and ident.isdigit():
            ecrire(lambda c: impression.annuler(c, int(ident)), "Étiquette retirée de la file.")
        elif action == "relancer_erreurs":
            ecrire(lambda c: impression.relancer_erreurs(c), lambda n: f"{n} étiquette(s) remise(s) dans la file.")
        elif action == "traiter":
            try:
                bilan = impression.traiter_file(c)
                c.commit()
            except Exception as exc:  # noqa: BLE001 — la cause s'affiche au lieu d'une page d'erreur
                c.rollback()
                bilan = {"imprimees": 0, "envoyees": 0, "message": f"Envoi impossible : {exc}"}
            if bilan["imprimees"] or bilan["envoyees"]:
                flash(f"{bilan['imprimees'] + bilan['envoyees']} étiquette(s) envoyée(s).", "ok")
            elif bilan.get("message"):
                flash(bilan["message"], "attention")
        elif action == "navigateur":
            lignes = impression.liste(c, "en_attente", 500)
            if lignes:
                return redirect(url_for("stock.etiquettes_apercu", codes=",".join(r["code"] for r in lignes), imprimer=1,
                                        file=",".join(str(r["id"]) for r in lignes), retour=url_for("stock.impressions")))
        elif action == "confirmer_navigateur":
            ids = [int(i) for i in request.form.get("ids", "").split(",") if i.isdigit()]
            ecrire(lambda c: impression.marquer_imprimees(c, ids, "navigateur"), f"{len(ids)} étiquette(s) notée(s) imprimée(s).")
        return redirect(url_for("stock.impressions", vue=request.args.get("vue", "")))
    vue = request.args.get("vue") or "actives"
    params = services.parametres(c)
    return render_template(
        "impressions.html", lignes=impression.liste(c, None if vue == "toutes" else vue, 300), vue=vue,
        compteurs=impression.compteurs(c), etat_imp=impression.verifier_imprimante(params),
        mode=impression.mode_reel(params),
    )


# --------------------------------------------------------------------------
# Paramètres et sauvegarde
# --------------------------------------------------------------------------

CLES_IMPRESSION = [
    "imprimante_mode", "imprimante_ip", "imprimante_port", "imprimante_windows", "etiquette_largeur_mm",
    "etiquette_hauteur_mm", "etiquette_dpi", "etiquette_code", "etiquette_decalage_x", "etiquette_decalage_y",
    "dymo_imprimante", "dymo_rouleau_pieces",
    "dymo_gauche_format", "dymo_gauche_largeur_mm", "dymo_gauche_hauteur_mm", "dymo_gauche_code",
    "dymo_droit_format", "dymo_droit_largeur_mm", "dymo_droit_hauteur_mm", "dymo_droit_code",
    "dymo_rouleaux", "dymo_gauche_par_rangee", "dymo_gauche_espace_mm", "dymo_gauche_decalage_x_mm",
    "dymo_gauche_decalage_y_mm", "dymo_gauche_disposition", "makeid_bande", "makeid_bac_longueur",
]
REGLAGES_11353 = {"dymo_rouleaux": "gauche", "dymo_gauche_par_rangee": "2", "dymo_gauche_largeur_mm": "13",
                  "dymo_gauche_hauteur_mm": "25", "dymo_gauche_espace_mm": "0", "dymo_gauche_disposition": "auto"}
CASES_IMPRESSION = ["impression_auto", "impression_integrees", "impression_nom"]


def _enregistrer_reglages_impression(message=None):
    valeurs = {k: request.form.get(k) for k in CLES_IMPRESSION if k in request.form}
    valeurs.update({k: "1" if request.form.get(k) == "1" else "0" for k in CASES_IMPRESSION})
    if valeurs.get("dymo_rouleau_pieces") in impression.ROULEAUX:
        valeurs["dymo_rouleau_autres"] = "droit" if valeurs["dymo_rouleau_pieces"] == "gauche" else "gauche"
    if request.form.get("modele_etiquette") == "11353":  # bouton « DYMO 11353 » : réglages exacts du rouleau
        valeurs.update(REGLAGES_11353)
    return ecrire(lambda c: services.enregistrer_parametres(c, valeurs), message)


@bp.route("/parametres", methods=["GET", "POST"])
def parametres():
    c = conn()
    if request.method == "POST":
        if request.form.get("action") == "poste":
            valeurs = {k: "1" if request.form.get(k) == "1" else "0" for k in ("poste_ebay", "poste_zebra")}
            p = services.parametres(c)
            sans_imprimante = p.get("imprimante_mode") == "navigateur" and p.get("impression_auto") == "0"
            if request.form.get("poste_imprimante") != "1":
                # Pas d'imprimante d'étiquettes : rien ne part tout seul ; « Imprimer » ouvre la fenêtre d'impression
                # de Windows avec les étiquettes sur une feuille A4 (n'importe quelle imprimante, ou PDF).
                valeurs.update(imprimante_mode="navigateur", impression_auto="0", impression_feuille="a4")
            elif sans_imprimante:
                valeurs.update(imprimante_mode="dymo", impression_auto="1", impression_feuille="etiquette")
            prefixe = (request.form.get("poste_prefixe_sku") or "").strip().upper()
            if prefixe != ebay_poste.prefixe(c):
                if prefixe and not ebay_poste.FORMAT.match(prefixe):
                    flash("Préfixe eBay refusé : 1 à 6 lettres ou chiffres, par exemple B.", "erreur")
                    return redirect(url_for("stock.parametres"))
                if not ebay_poste.peut_changer(c):
                    flash("Le préfixe eBay ne peut plus changer : des annonces ont déjà été publiées depuis ce poste avec"
                          " l'ancien.", "erreur")
                    return redirect(url_for("stock.parametres"))
                valeurs[ebay_poste.PARAMETRE] = prefixe
            ecrire(lambda c: services.enregistrer_parametres(c, valeurs), "Réglages de ce poste enregistrés.")
            return redirect(url_for("stock.parametres"))
        _enregistrer_reglages_impression("Réglages d'impression enregistrés.")
        return redirect(url_for("stock.parametres"))
    from . import dymo
    p = services.parametres(c)
    nom_dymo = dymo.trouver(p.get("dymo_imprimante")) if dymo.disponible() else None
    makeid = dymo.etiqueteuse_simple(nom_dymo)
    return render_template(
        "parametres.html", p=p, imprimantes=impression.imprimantes_windows(),
        prefixe_sku=ebay_poste.prefixe(c), prefixe_modifiable=ebay_poste.peut_changer(c),
        dymos=[x for x in dymo.imprimantes() if x["dymo"]] if dymo.disponible() else [],
        nom_dymo=nom_dymo, formats=dymo.formats(nom_dymo) if nom_dymo else [],
        sources=dymo.rouleaux(nom_dymo) if nom_dymo else [],
        etat_imp=impression.verifier_imprimante(p), windows=dymo.disponible(),
        makeid=makeid, bandes=etiquettes.BANDES,
        longueur_makeid=etiquettes.longueur_bande_mm(etiquettes.etiquette_test(), p.get("makeid_bande")) if makeid else None,
    )


@bp.route("/parametres/test-impression", methods=["POST"])
def test_impression():
    rouleau = request.form.get("rouleau", "gauche")
    if "imprimante_mode" in request.form:  # bouton de test du formulaire : on enregistre d'abord les réglages affichés
        _enregistrer_reglages_impression()
    params = services.parametres(conn())
    if impression.mode_reel(params) == "navigateur":
        return redirect(url_for("stock.etiquettes_apercu", test=1, imprimer=1, retour=url_for("stock.parametres")))
    ecrire(lambda c: impression.imprimer_test(c, rouleau, operateur()),
           f"Étiquette de test envoyée ({impression.ROULEAUX.get(rouleau, rouleau).lower()}).")
    return redirect(url_for("stock.parametres"))


@bp.route("/parametres/donnees", methods=["GET", "POST"])
def parametres_donnees():
    c = conn()
    if request.method == "POST":
        if "nouveau_code" in request.form:
            if not request.form["nouveau_code"].strip():
                flash("Indiquez le code du nouveau type de pièce (ex. : LEC).", "erreur")
                return redirect(url_for("stock.parametres_donnees"))
            ecrire(lambda c: services.ajouter_categorie(c, request.form["nouveau_code"], request.form.get("nouveau_nom")),
                   "Type de pièce ajouté.")
        elif request.form.get("action") == "grades":
            valeurs = {k: request.form.get(k) for k in request.form if k.startswith("ebay_etat_grade_") or k in (
                "grade_par_defaut", "titre_couleur_langue")}
            valeurs["pieces_original_par_defaut"] = "1" if request.form.get("pieces_original_par_defaut") == "1" else "0"
            ecrire(lambda c: services.enregistrer_parametres(c, valeurs), "Réglages enregistrés.")
        elif request.form.get("action") == "tout_original":
            from . import sauvegardes
            try:
                sauvegardes.creer(c, Path(current_app.config["DOSSIER_DONNEES"]), "manuelle", operateur(),
                                  "avant : toutes les pièces en Original Apple")
            except Exception as e:  # noqa: BLE001 — sans copie de sécurité, on ne touche à rien
                flash(f"Copie de sécurité impossible : rien n'a été modifié ({e}).", "erreur")
                return redirect(url_for("stock.parametres_donnees"))
            r, _ = ecrire(lambda c: atelier.passer_tout_en_original(c, operateur()),
                          lambda r: f"{r['modifiees']} pièce(s) passée(s) en Original Apple"
                                    + (f" ; {len(r['ignorees'])} laissée(s) : " + " ".join(r["ignorees"][:5]) if r["ignorees"] else "."))
        elif request.form.get("action") == "nomenclature":
            # Seul le tableau de la nomenclature décoche des types : un autre formulaire envoyé sans ses
            # cases (ex. « Nouveau type » vide) ne doit jamais tout désactiver.
            def tout(c):
                for cat in services.categories(c, actives_seulement=False):
                    services.modifier_categorie(c, cat["id"], request.form.get(f"nom_{cat['id']}", cat["nom"]),
                                                request.form.get(f"actif_{cat['id']}") == "1")
                    titre = request.form.get(f"titre_{cat['id']}")
                    if titre is not None:
                        c.execute("UPDATE categories SET nom_titre = ? WHERE id = ?", (titre.strip() or None, cat["id"]))
            ecrire(tout, "Nomenclature enregistrée.")
        return redirect(url_for("stock.parametres_donnees"))
    return render_template(
        "parametres_donnees.html", categories=services.categories(c, actives_seulement=False),
        dossier=current_app.config["DOSSIER_DONNEES"], p=services.parametres(c),
        nb_non_originales=len(atelier.pieces_non_originales(c)),
    )


def adresses_zebra() -> list[str]:
    port = current_app.config["PORT"]
    return [f"http://{ip}:{port}/scan" for ip in reseau.adresses_locales()]


@bp.route("/parametres/zebra")
def parametres_zebra():
    adresses = adresses_zebra()
    return render_template(
        "parametres_zebra.html", adresses=adresses, port=current_app.config["PORT"],
        qr_adresse=etiquettes.svg_qr(adresses[0]) if adresses else None,
    )


@bp.route("/sauvegarde")
def sauvegarde():
    """Archive ZIP : copie cohérente de la base + documents joints + photos."""
    donnees = Path(current_app.config["DOSSIER_DONNEES"])
    tampon = io.BytesIO()
    with tempfile.TemporaryDirectory() as tmp:
        copie = Path(tmp) / "stock.db"
        destination = sqlite3.connect(copie)
        conn().backup(destination)
        destination.close()
        with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(copie, "stock.db")
            for dossier in ("documents", "photos"):
                for fichier in (donnees / dossier).glob("*"):
                    if fichier.is_file():
                        z.write(fichier, f"{dossier}/{fichier.name}")
    tampon.seek(0)
    return send_file(tampon, mimetype="application/zip", as_attachment=True,
                     download_name=f"sauvegarde_stock_{datetime.now():%Y-%m-%d_%H%M}.zip")


# --------------------------------------------------------------------------
# Page scanner (téléphone Zebra) et son API
# --------------------------------------------------------------------------

@bp.route("/scan")
def scan():
    agent = (request.headers.get("User-Agent") or "").lower()
    telephone = any(m in agent for m in ("android", "iphone", "mobile"))
    return render_template("scan.html", emplacements=services.emplacements_connus(conn()), sur_pc=not telephone)


# Derniers codes scannés par le téléphone Zebra : la page « Recherche produit » du PC les affiche aussitôt.
_DERNIERS_SCANS: deque = deque(maxlen=30)
_VERROU_SCANS = threading.Lock()
_NUMERO_SCAN = itertools.count(1)


def noter_scan(code: str, trouve: bool) -> None:
    with _VERROU_SCANS:
        _DERNIERS_SCANS.append({"id": next(_NUMERO_SCAN), "code": code, "trouve": trouve,
                                "heure": datetime.now().strftime("%H:%M:%S")})


def _page_carte(code: str) -> str:
    """Fiche d'un code scanné (ou tapé) pour la page Recherche produit du PC."""
    trouve = services.resoudre(conn(), code) if code else None
    from . import suppression
    supprime = None if trouve else suppression.trace_suppression(conn(), code)
    return render_template("_carte_recherche.html", carte=_carte(trouve) if trouve else None, saisie=code,
                           supprime=supprime)


@bp.route("/recherche-produit")
def recherche_produit():
    """Je scanne avec le Zebra (ou la douchette, ou je tape le code) : la pièce s'affiche ici."""
    code = request.args.get("code", "").strip()
    with _VERROU_SCANS:
        dernier = _DERNIERS_SCANS[-1]["id"] if _DERNIERS_SCANS else 0
        recents = list(reversed(_DERNIERS_SCANS))[:8]
    return render_template("recherche_produit.html", saisie=code, carte_html=_page_carte(code) if code else "",
                           dernier=dernier, recents=recents)


@bp.route("/api/recherche-produit")
def api_recherche_produit():
    """Interrogée chaque seconde par la page Recherche produit : nouveau scan du Zebra ?"""
    apres = request.args.get("apres", "0")
    apres = int(apres) if apres.isdigit() else 0
    with _VERROU_SCANS:
        nouveaux = [x for x in _DERNIERS_SCANS if x["id"] > apres]
    if not nouveaux:
        return jsonify({"nouveau": False, "dernier": apres})
    x = nouveaux[-1]
    return jsonify({"nouveau": True, "dernier": x["id"], "code": x["code"], "heure": x["heure"],
                    "html": _page_carte(x["code"])})


def _diagnostic_piece(c, p) -> list[dict]:
    """Résultats du diagnostic du Mac d'origine qui concernent cette pièce."""
    codes = {p["categorie_code"], p["categorie_parent"] or ""}
    lignes = []
    for r in c.execute("SELECT d.etat, d.commentaire, pt.nom, pt.pieces FROM diagnostics d"
                       " JOIN points_diagnostic pt ON pt.id = d.point_id WHERE d.mac_id = ? ORDER BY pt.ordre", (p["mac_id"],)):
        if codes & set((r["pieces"] or "").split(",")):
            lignes.append({"point": r["nom"], "etat": r["etat"], "texte": atelier.ETATS.get(r["etat"], r["etat"]),
                           "commentaire": r["commentaire"]})
    return lignes


def _carte(trouve: dict) -> dict:
    """Fiche d'un objet scanné pour l'écran du téléphone : tout vient de la base, le code ne contient que l'identifiant."""
    c = conn()
    code = trouve["code"]
    carte = {"type": trouve["type"], "code": code, "url": url_fiche(trouve), "lignes": [], "infos": []}
    if trouve["type"] == "piece":
        p = services.piece_par_code(c, code)
        attrs = produits.lire_attributs(p)
        carte["titre"] = p["groupe_libelle"] or p["categorie"]
        carte["nom"] = p["categorie"]
        carte["statut"] = p["statut"]
        carte["statut_texte"] = services.STATUTS_PIECE.get(p["statut"], p["statut"])
        carte["grade"] = p["grade"]
        carte["original"] = p["origine"] == "apple"
        carte["photos"] = p["nb_photos"]
        carte["url_photos"] = url_for("stock.piece_photos", code=code)
        carte["trace"] = services.trace_piece(p)
        carte["emplacement"] = {"bac": p["bac_code"], "lieu": p["emplacement"], "zone": p["zone"]}
        carte["annonce"] = ebay_annonces.STATUTS_ANNONCE.get(p["annonce_statut"]) if p["annonce_statut"] else None
        modele = " ".join(str(x) for x in [attrs.get("famille"), f'{attrs["pouces"]:g}"' if attrs.get("pouces") else None,
                                           attrs.get("reference"), f"({attrs['periode']})" if attrs.get("periode") else None] if x)
        config = " · ".join(str(x) for x in [attrs.get("processeur_nom") if p["categorie_code"] == "CM" else None,
                                             f"RAM {attrs['ram']} Go" if attrs.get("ram") and p["categorie_code"] in ("CM", "RAM") else None,
                                             f"SSD {attrs['ssd']} Go" if attrs.get("ssd") and p["categorie_code"] in ("CM", "SSD") else None,
                                             attrs.get("clavier") if p["categorie_code"] in ("CLA", "TC") else None] if x)
        carte["infos"] = [
            ("Modèle compatible", modele or "non renseigné"),
            ("Configuration", config or "—"),
            ("Couleur", attrs.get("couleur") or "non précisée"),
            ("Grade", produits.GRADES.get(p["grade"], "non renseigné")),
            ("Authenticité", produits.ORIGINES.get(p["origine"] or "inconnue")),
            ("Fournisseur", p["fournisseur"]),
            ("Palette", p["lot_code"]),
            ("Mac d'origine", f"{p['mac_code']}" + (f" — S/N {p['numero_serie']}" if p["numero_serie"] else "")),
            ("Produit", f"{p['produit_code']}" if p["produit_code"] else "—"),
        ]
        if p["parent_code_piece"]:
            carte["infos"].append(("Dans l'ensemble", p["parent_code_piece"]))
        mac_ = c.execute("SELECT * FROM macs WHERE id = ?", (p["mac_id"],)).fetchone()
        _facture_carte(c, carte, mac_["lot_id"], mac_, p)
        if p["dommage"]:
            carte["infos"].append(("Défaut", p["dommage_note"] or "signalé"))
        carte["diagnostic"] = _diagnostic_piece(c, p)
        carte["historique"] = [{"quand": h["horodatage"], "action": h["action"], "details": h["details"] or ""}
                               for h in services.historique(c, code, 12)]
        vente = c.execute("SELECT v.commande_id, v.titre, v.acheteur FROM ventes_pieces vp JOIN ebay_ventes v"
                          " ON v.commande_id = vp.commande_id AND v.ligne_id = vp.ligne_id WHERE vp.piece_id = ?"
                          " AND vp.statut = 'reservee'", (p["id"],)).fetchone()
        if vente:
            carte["commande"] = {"id": vente["commande_id"], "acheteur": vente["acheteur"]}
        propose = services.bac_propose(c, p) if not p["bac_code"] and p["statut"] in ("en_stock", "interne", "reservee") else None
        carte["lignes"] = [
            f"Bac {p['bac_code']} — {p['emplacement'] or 'emplacement non défini'}" + (f" (zone {p['zone']})" if p["zone"] else "")
            if p["bac_code"] else (
                (f"À ranger dans le bac {propose['code']} — {propose['emplacement'] or 'emplacement non défini'}" if propose
                 else "À ranger (dans aucun bac)") if p["statut"] in ("en_stock", "interne", "reservee")
                else services.STATUTS_PIECE[p["statut"]]),
        ]
        if p["groupe_libelle"]:
            carte["infos"].insert(0, ("Libellé", p["groupe_libelle"]))
    elif trouve["type"] == "produit":
        pr = produits.produit_par_code(c, code)
        carte["titre"] = pr["libelle"]
        carte["lignes"] = [f"{pr['disponibles']} disponible(s), {pr['reservees']} réservée(s)"]
        bacs = c.execute("SELECT b.code, b.emplacement, COUNT(*) AS n FROM pieces p JOIN bacs b ON b.id = p.bac_id"
                         " WHERE p.groupe_id = ? AND p.statut = 'en_stock' GROUP BY b.id", (pr["groupe_id"],)).fetchall()
        carte["lignes"] += [f"{b['n']} dans {b['code']} — {b['emplacement'] or '?'}" for b in bacs]
    elif trouve["type"] == "bac":
        b = services.bac_par_code(c, code)
        carte["titre"] = f"Bac {b['categorie'] or 'toutes pièces'}"
        carte["emplacement"] = b["emplacement"]
        dedans = c.execute(services.SQL_PIECE + f" WHERE p.bac_id = ? AND p.statut IN {services.STATUTS_DANS_BAC}"
                           " ORDER BY p.numero IS NULL, p.numero, p.id", (b["id"],)).fetchall()
        carte["lignes"] = [f"Emplacement : {b['emplacement'] or 'non défini'}" + (f" — zone {b['zone']}" if b["zone"] else ""),
                           f"{len(dedans)} pièce(s) dans le bac"]
        for p in dedans:   # toutes les pièces du bac (en stock, réservées, usage interne)
            morceaux = [f"{b['code']} {p['numero']}" if p["numero"] else None, p["code"], p["categorie"],
                        p["mac_reference"] or p["modele"], p["mac_couleur"], f"Grade {p['grade']}" if p["grade"] else None,
                        None if p["statut"] == "en_stock" else services.STATUTS_PIECE.get(p["statut"], p["statut"])]
            carte["lignes"].append(" · ".join(x for x in morceaux if x))
    elif trouve["type"] == "mac":
        m = services.mac_par_code(c, code)
        nb = c.execute("SELECT COUNT(*) FROM pieces WHERE mac_id = ? AND statut != 'rebut'", (m["id"],)).fetchone()[0]
        carte["titre"] = m["modele"] or m["reference"] or "MacBook"
        carte["lignes"] = [
            f"N° série : {m['numero_serie'] or '?'}" + (f" — {m['couleur']}" if m["couleur"] else ""),
            f"Lot : {m['lot_code']} ({m['fournisseur']})",
            f"{services.STATUTS_MAC[m['statut']]} — diagnostic : {services.RESULTATS.get(m['diagnostic'], '—')}",
            f"{nb} pièce(s) récupérée(s)",
        ]
        if m["grade"]:
            carte["grade"] = m["grade"]
        if m["grade_fournisseur"]:
            carte["lignes"].insert(2, f"Grade fournisseur : {m['grade_fournisseur']}")
        _facture_carte(c, carte, m["lot_id"], m)
    elif trouve["type"] == "lot":
        lot = services.lot_par_code(c, code)
        nb = c.execute("SELECT COUNT(*) FROM macs WHERE lot_id = ?", (lot["id"],)).fetchone()[0]
        carte["titre"] = f"Palette — {lot['fournisseur']}"
        carte["lignes"] = [f"Reçue le {services.date_fr(lot['date_reception'])}", f"{nb} Mac enregistré(s)"]
        _facture_carte(c, carte, lot["id"])
    if trouve.get("corrige_clavier"):
        carte["avertissement"] = "Lecteur réglé en clavier QWERTY : code corrigé automatiquement."
    return carte


def _facture_carte(c, carte: dict, lot_id: int, mac=None, piece=None) -> None:
    """Traçabilité de la facture sur la carte de recherche (et lien vers le PDF de la facture)."""
    from . import factures
    t = factures.tracabilite(c, lot_id, mac, piece)
    carte["facture"] = t["lignes"]
    if t["document_id"]:
        carte["facture_url"] = url_for("stock.document", doc_id=t["document_id"])
        carte["facture_nom"] = t["document_nom"]


def _api_erreur(message, statut=400):
    return jsonify({"ok": False, "message": message}), statut


@bp.route("/api/scan/photo", methods=["POST"])
def api_scan_photo():
    """Téléphone ordinaire : photo de l'étiquette → code(s) lu(s). Le scan lui-même passe ensuite par /api/scan."""
    from . import lecture_codes
    fichier = request.files.get("photo")
    if not fichier:
        return _api_erreur("Aucune photo reçue.")
    try:
        codes = lecture_codes.lire(fichier.read(lecture_codes.TAILLE_MAX + 1))
    except lecture_codes.LectureImpossible as exc:
        return _api_erreur(str(exc))
    if not codes:
        return _api_erreur("Aucun code lu sur la photo : approchez le téléphone à 10–15 cm de l'étiquette, bien à plat,"
                           " avec de la lumière, et attendez que l'image soit nette.")
    return jsonify({"ok": True, "codes": codes[:6]})


@bp.route("/studio")
def studio():
    """Studio photo : téléphone posé sur un support. La photo de l'étiquette reconnaît la pièce (sans Zebra),
    les photos suivantes sont rangées sur cette pièce."""
    return render_template("studio.html")


_DECLENCHEUR = {"n": 0}


@bp.route("/api/studio/declencheur", methods=["GET", "POST"])
def api_studio_declencheur():
    """Espace sur le PC → le téléphone du Studio prend la photo (il lit ce compteur toutes les 0,6 s)."""
    if request.method == "POST":
        with _VERROU_SCANS:
            _DECLENCHEUR["n"] += 1
    return jsonify({"ok": True, "n": _DECLENCHEUR["n"]})


@bp.route("/api/studio/identifier", methods=["POST"])
def api_studio_identifier():
    """Photo prise au Studio : y a-t-il une étiquette de pièce dessus ? → la pièce (sinon : rien, la photo est gardée)."""
    from . import lecture_codes
    fichier = request.files.get("photo")
    if not fichier:
        return _api_erreur("Aucune photo reçue.")
    try:
        codes = lecture_codes.lire(fichier.read(lecture_codes.TAILLE_MAX + 1))
    except lecture_codes.LectureImpossible as exc:
        return _api_erreur(str(exc))
    c = conn()
    for brut in codes:
        trouve = services.resoudre(c, brut)
        if trouve and trouve["type"] == "piece":
            p = services.piece_par_code(c, trouve["code"])
            from .ebay import annonces
            nom = " · ".join(x for x in (p["categorie"], p["mac_reference"] or p["modele"], p["mac_couleur"],
                                          f"Grade {p['grade']}" if p["grade"] else None) if x)
            noter_scan(trouve["code"], True)   # la page Recherche / Contrôle du PC suit
            return jsonify({"ok": True, "piece": {"code": p["code"], "nom": nom, "photos": len(annonces.photos(c, p["id"])),
                                                  "url_photos": url_for("stock.piece_photos", code=p["code"])}})
    return jsonify({"ok": True, "piece": None})


@bp.route("/api/scan", methods=["POST"])
def api_scan():
    donnees = request.get_json(silent=True) or {}
    saisie = str(donnees.get("code", "")).strip()
    mode = donnees.get("mode", "rechercher")
    if not saisie:
        return _api_erreur("Code vide.")
    trouve = services.resoudre(conn(), saisie)
    noter_scan(trouve["code"] if trouve else saisie, bool(trouve))
    if not trouve:
        from . import suppression
        supprime = suppression.trace_suppression(conn(), saisie)
        if supprime:
            return _api_erreur(f"{saisie.upper()} a été supprimé le {supprime['horodatage'][:10]}"
                               + (f" par {supprime['operateur']}" if supprime["operateur"] else "") + ".", 404)
        p661 = apple.piece_661(saisie)
        if p661:  # numéro de pièce Apple 661-… : on dit à quel Mac il correspond
            return jsonify({"ok": True, "action": "info", "carte": None, "message": apple.decrire_661(p661)})
        if saisie.upper() in etiquettes.CODES_TEST_PAIRE + ("P-000245", "TEST"):
            return jsonify({"ok": True, "action": "test", "carte": None,
                            "message": f"Étiquette de test {saisie.upper()} bien lue : l'impression et le scan fonctionnent."})
        return _api_erreur(f"Code inconnu : {saisie}", 404)
    carte = _carte(trouve)

    if mode == "ranger":
        if trouve["type"] == "bac":
            return jsonify({"ok": True, "action": "bac_actif", "message": f"Bac actif : {trouve['code']}", "carte": carte})
        if trouve["type"] != "piece":
            return _api_erreur(f"{trouve['code']} n'est ni une pièce ni un bac.")
        bac_actif = str(donnees.get("bac") or "").strip().upper()
        if not bac_actif:
            return _api_erreur("Scannez d'abord le BAC, puis les pièces.")
        c = conn()
        try:
            r = services.ranger(c, operateur(), trouve["code"], bac_actif)
            c.commit()
        except ErreurMetier as exc:
            c.rollback()
            return _api_erreur(str(exc))
        message = f"{r['piece']} déjà dans {r['bac']}" if r["deja"] else f"{r['piece']} → {r['bac']}"
        return jsonify({"ok": True, "action": "rangee", "message": message, "carte": _carte(trouve)})

    if mode == "deplacer":
        if trouve["type"] != "bac":
            return _api_erreur(f"{trouve['code']} n'est pas un bac. Scannez l'étiquette du bac.")
        return jsonify({"ok": True, "action": "bac_a_deplacer", "message": f"Bac {trouve['code']} : choisissez le nouvel emplacement", "carte": carte})

    if mode == "commande":
        if trouve["type"] != "piece":
            return _api_erreur(f"{trouve['code']} n'est pas une pièce.")
        c = conn()
        try:
            r = produits_ebay.preparer_piece(c, operateur(), trouve["code"])
            c.commit()
        except ErreurMetier as exc:
            c.rollback()
            return _api_erreur(str(exc))
        return jsonify({"ok": True, "action": "preparee", "message": r["message"], "carte": _carte(trouve)})

    if mode == "sortie":
        if trouve["type"] != "piece":
            return _api_erreur(f"{trouve['code']} n'est pas une pièce.")
        c = conn()
        try:
            services.sortir_piece(c, operateur(), trouve["code"], "vendue")
            c.commit()
        except ErreurMetier as exc:
            c.rollback()
            return _api_erreur(str(exc))
        return jsonify({"ok": True, "action": "sortie", "message": f"{trouve['code']} sortie du stock (vendue)", "carte": _carte(trouve)})

    return jsonify({"ok": True, "action": "fiche", "message": f"{trouve['code']} trouvé", "carte": carte})


@bp.route("/api/piece/action", methods=["POST"])
def api_piece_action():
    """Actions sur la fiche scannée : réimprimer l'étiquette, remettre en stock."""
    donnees = request.get_json(silent=True) or {}
    code = str(donnees.get("code", "")).strip().upper()
    action = donnees.get("action")
    c = conn()
    p = services.piece_par_code(c, code)
    if not p:
        return _api_erreur("Pièce introuvable.", 404)
    try:
        if action == "reimprimer":
            n = impression.reimprimer(c, code, operateur())
            message = f"Étiquette {code} envoyée à l'imprimante." if n else "Déjà dans la file d'impression."
        elif action == "remettre":
            services.remettre_en_stock(c, operateur(), code)
            message = f"{code} remise en stock : à ranger."
        else:
            return _api_erreur("Action inconnue.")
        c.commit()
    except (ErreurMetier, impression.ErreurImpression) as exc:
        c.rollback()
        return _api_erreur(str(exc))
    return jsonify({"ok": True, "message": message, "carte": _carte({"type": "piece", "code": code})})


@bp.route("/api/bac/deplacer", methods=["POST"])
def api_bac_deplacer():
    donnees = request.get_json(silent=True) or {}
    c = conn()
    try:
        n = services.deplacer_bac(c, operateur(), str(donnees.get("bac", "")).upper(), donnees.get("emplacement"),
                                  donnees.get("zone"))
        c.commit()
    except ErreurMetier as exc:
        c.rollback()
        return _api_erreur(str(exc))
    code = str(donnees.get("bac", "")).upper()
    return jsonify({
        "ok": True, "message": f"{code} déplacé vers {donnees.get('emplacement')} ({n} pièce(s) suivent)",
        "carte": _carte({"type": "bac", "code": code}),
    })


@bp.route("/api/imprimer", methods=["POST"])
def api_imprimer():
    donnees = request.get_json(silent=True) or {}
    codes = [str(c).strip().upper() for c in donnees.get("codes", []) if str(c).strip()]
    params = services.parametres(conn())
    if impression.mode_reel(params) == "navigateur":
        return jsonify({"ok": True, "url": url_for("stock.etiquettes_apercu", codes=",".join(codes), imprimer=1)})
    c = conn()
    n = impression.mettre_en_file(c, codes, origine="manuel", operateur=operateur())
    c.commit()
    return jsonify({"ok": True, "message": f"{n} étiquette(s) envoyée(s) à l'imprimante" if n else "Déjà dans la file"})


@bp.route("/api/statut")
def api_statut():
    """Signal du téléphone toutes les 5 s (« Connecté au PC »), comme /api/zebra/status d'EBAY MANAGER."""
    return jsonify({"ok": True, "logiciel": "Stock Mac", "version": current_app.config["VERSION"],
                    "heure": datetime.now().strftime("%H:%M:%S")})


@bp.route("/api/poste/impressions")
def api_poste_impressions():
    """PC principal → poste connecté : les étiquettes que ce poste a demandées, à imprimer chez lui."""
    from . import poste
    nom = (request.args.get("poste") or "").strip()[:30]
    if not nom:
        return jsonify({"travaux": []})
    c = conn()
    return jsonify({"travaux": poste.a_transmettre(c, nom)})


@bp.route("/poste", methods=["GET", "POST"])
def poste_connecte():
    """Ce PC : principal (il garde la base) ou poste connecté au PC principal du réseau."""
    from . import poste
    from .reseau import adresses_locales
    dossier = Path(current_app.config["DOSSIER_DONNEES"])
    if request.method == "POST":
        if request.remote_addr not in ("127.0.0.1", "::1") and not current_app.config.get("TESTING"):
            abort(403)
        f = request.form
        if f.get("mode") == "connecte":
            try:
                principal = poste.normaliser(f.get("principal", ""), current_app.config["PORT"])
            except ValueError as exc:
                flash(str(exc), "erreur")
                return redirect(url_for("stock.poste_connecte"))
            if not principal:
                flash("Tapez l'adresse du PC principal.", "erreur")
                return redirect(url_for("stock.poste_connecte"))
            essai = poste.tester(principal)
            if not essai["ok"] and not f.get("forcer"):
                flash(essai["message"] + " Rien n'est changé : vérifiez l'adresse, que le PC principal est allumé"
                      " et que SNOWOLF y est ouvert.", "erreur")
                return redirect(url_for("stock.poste_connecte"))
            poste.ecrire(dossier, principal, f.get("nom", ""))
            flash(f"Ce PC devient un poste connecté à {principal}. Fermez puis rouvrez SNOWOLF pour basculer."
                  " Vos données locales sont conservées (mises de côté).", "ok")
        else:
            poste.ecrire(dossier, "", f.get("nom", ""))
            flash("Ce PC travaille seul (ou en PC principal). Fermez puis rouvrez SNOWOLF pour basculer.", "ok")
        return redirect(url_for("stock.poste_connecte"))
    reglage = poste.lire(dossier)
    return render_template("poste.html", reglage=reglage, actif=current_app.config.get("POSTE_PRINCIPAL"),
                           adresses=adresses_locales(), port=current_app.config["PORT"],
                           nom_pc=__import__("socket").gethostname())


@bp.route("/api/logiciel")
def api_logiciel():
    """Permet à un deuxième lancement de reconnaître le logiciel déjà ouvert."""
    return jsonify({"logiciel": "Stock Mac", "version": current_app.config["VERSION"],
                    "demo": bool(current_app.config.get("DEMO"))})


@bp.route("/api/etat")
def api_etat():
    """États affichés en bas du menu du PC (étiquettes, Zebra, eBay), rafraîchis toutes les 10 s.
    Les ventes ne s'affichent plus en alerte : le compteur du menu « Ventes eBay » suffit."""
    return jsonify(etat_systeme())


@bp.app_errorhandler(404)
def _introuvable(_e):
    if request.path.startswith("/api/"):
        return _api_erreur("Introuvable.", 404)
    return render_template("introuvable.html"), 404


from . import web_atelier  # noqa: E402,F401  (réception, MacBook, diagnostic, démontage, stock, base Apple)
from . import web_ebay  # noqa: E402,F401  (eBay et photos, même blueprint)
from . import web_fiabilite  # noqa: E402,F401  (sauvegardes, journal des erreurs, doubles envois)
from . import web_atelier_annonces  # noqa: E402,F401  (fiches commerciales, aperçu d'annonce)
from . import web_rentabilite  # noqa: E402,F401  (rentabilité des palettes)
from . import web_assistant  # noqa: E402,F401  (assistant IA)
from . import web_maj  # noqa: E402,F401  (mise à jour du logiciel en un clic)
