"""Pages du logiciel (PC) et API du scanner (téléphone Zebra)."""

from __future__ import annotations

import io
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from flask import (
    Blueprint, Response, abort, current_app, flash, g, jsonify, make_response, redirect,
    render_template, request, send_file, send_from_directory, url_for,
)
from werkzeug.utils import secure_filename

from . import db, etiquettes, impression, reseau, services, zebra
from .ebay import annonces as ebay_annonces
from .ebay import compte as ebay_compte
from .ebay import synchro as ebay_synchro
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


CHEMINS_TELEPHONE = {"/scan", "/api/statut", "/api/scan", "/api/bac/deplacer", "/api/imprimer"}


@bp.before_app_request
def _reseau_local():
    """Comme EBAY MANAGER : uniquement le PC et les appareils du réseau local (Zebra)."""
    if not zebra.adresse_locale(request.remote_addr):
        return Response("Réseau local uniquement.", status=403, mimetype="text/plain; charset=utf-8")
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
        return resultat, None
    except ErreurMetier as exc:
        c.rollback()
        flash(str(exc), "erreur")
        return None, str(exc)


def url_fiche(trouve: dict) -> str:
    return {
        "piece": lambda c: url_for("stock.piece", code=c),
        "bac": lambda c: url_for("stock.bac", code=c),
        "mac": lambda c: url_for("stock.mac", code=c),
        "lot": lambda c: url_for("stock.lot", code=c),
    }[trouve["type"]](trouve["code"])


MODES_IMPRIMANTE = {"navigateur": "navigateur", "zebra_reseau": "Zebra réseau", "zebra_windows": "Zebra USB"}


def etat_systeme() -> dict:
    params = services.parametres(conn())
    mode = params.get("imprimante_mode", "navigateur")
    pret = mode == "navigateur" or (mode == "zebra_reseau" and params.get("imprimante_ip")) or (
        mode == "zebra_windows" and params.get("imprimante_windows"))
    ebay = ebay_compte.etat(conn())
    synchro = ebay_synchro.etat(conn())
    ebay = {**ebay, "classe": "ok" if ebay["connecte"] else ("attente" if ebay["configure"] else "")}
    if ebay["connecte"] and synchro["erreur"]:
        ebay.update(classe="attente", texte="erreur de synchro")
    elif ebay["connecte"] and synchro["en_cours"]:
        ebay.update(texte="synchronisation…")
    return {
        "ebay": ebay,
        "synchro": synchro,
        "imprimante": {"classe": "ok" if pret else "attente", "texte": MODES_IMPRIMANTE.get(mode, mode)},
        "zebra": zebra.etat(),
    }


def mode_bureau() -> bool:
    """Vrai dans la fenêtre du logiciel (exe), faux dans un navigateur ou sur le Zebra.

    La fenêtre s'ouvre sur « /?fenetre=bureau » ; un cookie garde l'information ensuite.
    """
    return request.args.get("fenetre") == "bureau" or request.cookies.get("fenetre") == "bureau"


@bp.after_app_request
def _cookie_bureau(reponse):
    if request.args.get("fenetre") == "bureau" and request.cookies.get("fenetre") != "bureau":
        reponse.set_cookie("fenetre", "bureau", max_age=10 * 365 * 86400, samesite="Lax", httponly=True)
    return reponse


@bp.app_context_processor
def _contexte():
    stats = services.statistiques(conn())
    return {
        "operateur": operateur(),
        "RESULTATS": services.RESULTATS,
        "STATUTS_MAC": services.STATUTS_MAC,
        "STATUTS_PIECE": services.STATUTS_PIECE,
        "STATUTS_ANNONCE": ebay_annonces.STATUTS_ANNONCE,
        "version": current_app.config["VERSION"],
        "nav": stats,
        "etat": etat_systeme(),
        "bureau": mode_bureau(),
    }


JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre"]


def date_longue(d: datetime) -> str:
    return f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]} {d.year}"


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


# --------------------------------------------------------------------------
# Accueil, opérateur, recherche
# --------------------------------------------------------------------------

@bp.route("/")
def accueil():
    port = current_app.config["PORT"]
    adresses = [f"http://{ip}:{port}/scan" for ip in reseau.adresses_locales()]
    return render_template(
        "accueil.html",
        stats=services.statistiques(conn()),
        recents=services.historique(conn(), limite=10),
        adresses=adresses,
        qr_adresse=etiquettes.svg_qr(adresses[0]) if adresses else None,
        aujourdhui=date_longue(datetime.now()).capitalize(),
        dernieres_ventes=conn().execute(
            "SELECT v.*, p.code AS piece_code FROM ebay_ventes v LEFT JOIN pieces p ON p.id = v.piece_id"
            " WHERE v.annulee = 0 ORDER BY v.vendue_le DESC LIMIT 4").fetchall(),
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
    return redirect(url_for("stock.recherche", q=code.strip()))


@bp.route("/recherche")
def recherche():
    q = request.args.get("q", "").strip()
    resultats = services.rechercher(conn(), q) if q else None
    return render_template("recherche.html", q=q, resultats=resultats)


@bp.route("/historique")
def historique():
    objet = request.args.get("objet", "").strip().upper() or None
    return render_template("historique.html", lignes=services.historique(conn(), objet, limite=500), objet=objet)


# --------------------------------------------------------------------------
# 1. Réception : lots
# --------------------------------------------------------------------------

@bp.route("/lots", methods=["GET", "POST"])
def lots():
    if request.method == "POST":
        f = request.form
        code, erreur = ecrire(
            lambda c: services.creer_lot(
                c, operateur(), f.get("fournisseur"), f.get("date_reception"),
                f.get("quantite"), f.get("reference"), f.get("notes"),
            ),
            lambda code: f"Lot {code} créé.",
        )
        if not erreur:
            numeros = services.lire_numeros_serie(f.get("numeros_serie", ""))
            if numeros:
                _ajouter_macs(code, numeros, f.get("modele"))
            _enregistrer_fichiers(code, request.files.getlist("documents"))
            return redirect(url_for("stock.lot", code=code))
    lignes = conn().execute(
        "SELECT l.*, COUNT(m.id) AS nb_macs,"
        " SUM(CASE WHEN m.statut = 'a_diagnostiquer' THEN 1 ELSE 0 END) AS nb_a_diag"
        " FROM lots l LEFT JOIN macs m ON m.lot_id = l.id GROUP BY l.id ORDER BY l.id DESC"
    ).fetchall()
    return render_template("lots.html", lots=lignes, aujourdhui=datetime.now().strftime("%Y-%m-%d"))


def _ajouter_macs(code_lot, numeros, modele=None):
    lot = services.lot_par_code(conn(), code_lot)
    resultat, _ = ecrire(lambda c: services.ajouter_macs(c, operateur(), lot, numeros, modele))
    if resultat:
        crees, ignores = resultat
        if crees:
            flash(f"{len(crees)} Mac ajouté(s) au lot {code_lot}.", "ok")
        if ignores:
            flash(f"Déjà enregistrés, ignorés : {', '.join(ignores)}", "erreur")


def _enregistrer_fichiers(code_lot, fichiers):
    lot = services.lot_par_code(conn(), code_lot)
    dossier = Path(current_app.config["DOSSIER_DOCUMENTS"])
    for fichier in fichiers:
        if not fichier or not fichier.filename:
            continue
        nom = f"{code_lot}_{datetime.now():%Y%m%d%H%M%S%f}_{secure_filename(fichier.filename) or 'document'}"
        fichier.save(dossier / nom)
        ecrire(lambda c, n=nom, o=fichier.filename: services.ajouter_document(c, operateur(), lot, o, n),
               f"Document « {fichier.filename} » joint.")


@bp.route("/lots/<code>")
def lot(code):
    l = services.lot_par_code(conn(), code)
    if not l:
        abort(404)
    macs = conn().execute(
        "SELECT m.*, (SELECT COUNT(*) FROM pieces p WHERE p.mac_id = m.id) AS nb_pieces"
        " FROM macs m WHERE m.lot_id = ? ORDER BY m.id",
        (l["id"],),
    ).fetchall()
    documents = conn().execute("SELECT * FROM documents WHERE lot_id = ? ORDER BY id", (l["id"],)).fetchall()
    return render_template(
        "lot.html", lot=l, macs=macs, documents=documents, historique=services.historique(conn(), code, 50)
    )


@bp.route("/lots/<code>/macs", methods=["POST"])
def lot_ajouter_macs(code):
    if not services.lot_par_code(conn(), code):
        abort(404)
    numeros = services.lire_numeros_serie(request.form.get("numeros_serie", ""))
    sans_numero = request.form.get("sans_numero", "").strip()
    if numeros:
        _ajouter_macs(code, numeros, request.form.get("modele"))
    if sans_numero.isdigit() and int(sans_numero) > 0:
        lot_ = services.lot_par_code(conn(), code)
        n = min(int(sans_numero), 500)
        ecrire(lambda c: [services.creer_mac(c, operateur(), lot_, None, request.form.get("modele")) for _ in range(n)],
               f"{n} Mac sans numéro de série ajouté(s).")
    if not numeros and not sans_numero:
        flash("Collez au moins un numéro de série ou indiquez un nombre de Mac.", "erreur")
    return redirect(url_for("stock.lot", code=code))


@bp.route("/lots/<code>/documents", methods=["POST"])
def lot_documents(code):
    if not services.lot_par_code(conn(), code):
        abort(404)
    _enregistrer_fichiers(code, request.files.getlist("documents"))
    return redirect(url_for("stock.lot", code=code))


@bp.route("/documents/<int:doc_id>")
def document(doc_id):
    d = conn().execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    if not d:
        abort(404)
    return send_from_directory(current_app.config["DOSSIER_DOCUMENTS"], d["fichier"], download_name=d["nom_origine"])


# --------------------------------------------------------------------------
# 2. Diagnostic  /  3. Démontage
# --------------------------------------------------------------------------

def _file_macs(statut):
    return conn().execute(
        "SELECT m.*, l.code AS lot_code, l.fournisseur FROM macs m JOIN lots l ON l.id = m.lot_id"
        " WHERE m.statut = ? ORDER BY m.id",
        (statut,),
    ).fetchall()


@bp.route("/diagnostic")
def diagnostic_liste():
    return render_template("file_macs.html", etape="diagnostic", macs=_file_macs("a_diagnostiquer"))


@bp.route("/demontage")
def demontage_liste():
    return render_template("file_macs.html", etape="demontage", macs=_file_macs("diagnostique"))


@bp.route("/ouvrir-mac")
def ouvrir_mac():
    """Ouvre le Mac scanné (code MAC-xxx ou n° de série) à l'étape demandée."""
    etape = request.args.get("etape", "diagnostic")
    saisie = request.args.get("code", "").strip()
    trouve = services.resoudre(conn(), saisie)
    if trouve and trouve["type"] == "mac":
        cible = "stock.mac_diagnostic" if etape == "diagnostic" else "stock.mac_demontage"
        return redirect(url_for(cible, code=trouve["code"]))
    if trouve:
        flash(f"{trouve['code']} n'est pas un Mac.", "erreur")
    else:
        flash(f"Aucun Mac ne correspond à « {saisie} ». Ajoutez-le depuis la fiche de son lot (Réception).", "erreur")
    return redirect(url_for("stock.diagnostic_liste" if etape == "diagnostic" else "stock.demontage_liste"))


@bp.route("/macs/<code>")
def mac(code):
    m = services.mac_par_code(conn(), code)
    if not m:
        abort(404)
    tests = conn().execute(
        "SELECT t.*, c.nom FROM tests t JOIN categories c ON c.id = t.categorie_id WHERE t.mac_id = ? ORDER BY c.ordre",
        (m["id"],),
    ).fetchall()
    pieces = conn().execute(services.SQL_PIECE + " WHERE p.mac_id = ? ORDER BY p.id", (m["id"],)).fetchall()
    return render_template(
        "mac.html", mac=m, tests=tests, pieces=pieces, historique=services.historique(conn(), code, 50)
    )


@bp.route("/macs/<code>/diagnostic", methods=["GET", "POST"])
def mac_diagnostic(code):
    m = services.mac_par_code(conn(), code)
    if not m:
        abort(404)
    cats = services.categories(conn())
    if request.method == "POST":
        resultats = {
            c["id"]: (request.form.get(f"test_{c['id']}", "non_teste"), request.form.get(f"commentaire_{c['id']}"))
            for c in cats
        }
        _, erreur = ecrire(
            lambda cx: services.enregistrer_diagnostic(
                cx, operateur(), m, resultats, request.form.get("modele"),
                request.form.get("numero_serie"), request.form.get("notes"),
                request.form.get("global") or None,
            ),
            f"Diagnostic de {code} enregistré.",
        )
        if not erreur:
            if request.form.get("suite") == "suivant":
                suivant = conn().execute(
                    "SELECT code FROM macs WHERE statut = 'a_diagnostiquer' ORDER BY id LIMIT 1"
                ).fetchone()
                if suivant:
                    return redirect(url_for("stock.mac_diagnostic", code=suivant["code"]))
                return redirect(url_for("stock.diagnostic_liste"))
            return redirect(url_for("stock.mac", code=code))
    return render_template("diagnostic.html", mac=m, categories=cats, tests=services.tests_du_mac(conn(), m["id"]))


@bp.route("/macs/<code>/demontage", methods=["GET", "POST"])
def mac_demontage(code):
    m = services.mac_par_code(conn(), code)
    if not m:
        abort(404)
    cats = services.categories(conn())
    if request.method == "POST":
        choix = [
            {
                "categorie_id": c["id"],
                "quantite": request.form.get(f"quantite_{c['id']}", "1"),
                "description": request.form.get(f"description_{c['id']}"),
                "dommage": request.form.get(f"dommage_{c['id']}") == "1",
                "dommage_note": request.form.get(f"dommage_note_{c['id']}"),
            }
            for c in cats
            if request.form.get(f"garder_{c['id']}") == "1"
        ]
        codes, erreur = ecrire(
            lambda cx: services.demonter(cx, operateur(), m, choix),
            lambda codes: f"{len(codes)} pièce(s) créée(s) : collez les étiquettes AVANT de mélanger les pièces.",
        )
        if not erreur:
            if request.form.get("imprimer") == "1":
                return _imprimer(codes, url_for("stock.mac", code=code))
            return redirect(url_for("stock.mac", code=code))
    return render_template(
        "demontage.html", mac=m, categories=cats, tests=services.tests_du_mac(conn(), m["id"]),
        deja=conn().execute("SELECT COUNT(*) FROM pieces WHERE mac_id = ?", (m["id"],)).fetchone()[0],
    )


@bp.route("/macs/<code>/statut", methods=["POST"])
def mac_statut(code):
    m = services.mac_par_code(conn(), code)
    if not m:
        abort(404)
    ecrire(lambda c: services.changer_statut_mac(c, operateur(), m, request.form.get("statut")), "Statut modifié.")
    return redirect(url_for("stock.mac", code=code))


# --------------------------------------------------------------------------
# Pièces
# --------------------------------------------------------------------------

@bp.route("/pieces")
def pieces():
    filtre = {
        "q": request.args.get("q", "").strip(),
        "categorie": request.args.get("categorie", ""),
        "etat": request.args.get("etat", "en_stock"),
        "bac": request.args.get("bac", "").strip().upper(),
    }
    conditions, valeurs = [], []
    if filtre["q"]:
        conditions.append("(p.code LIKE ? OR p.description LIKE ? OR m.modele LIKE ? OR m.code LIKE ? OR l.code LIKE ?)")
        valeurs += [f"%{filtre['q']}%"] * 5
    if filtre["categorie"].isdigit():
        conditions.append("p.categorie_id = ?")
        valeurs.append(int(filtre["categorie"]))
    if filtre["etat"] == "a_ranger":
        conditions.append("p.statut = 'en_stock' AND p.bac_id IS NULL")
    elif filtre["etat"] in services.STATUTS_PIECE:
        conditions.append("p.statut = ?")
        valeurs.append(filtre["etat"])
    if filtre["bac"]:
        conditions.append("b.code = ?")
        valeurs.append(filtre["bac"])
    sql = services.SQL_PIECE + (" WHERE " + " AND ".join(conditions) if conditions else "") + " ORDER BY p.id DESC LIMIT 1000"
    return render_template(
        "pieces.html", pieces=conn().execute(sql, valeurs).fetchall(), filtre=filtre,
        categories=services.categories(conn(), actives_seulement=False),
    )


@bp.route("/pieces/<code>", methods=["GET", "POST"])
def piece(code):
    p = services.piece_par_code(conn(), code)
    if not p:
        abort(404)
    if request.method == "POST":
        ecrire(
            lambda c: services.modifier_piece(
                c, operateur(), p, request.form.get("description"),
                request.form.get("dommage") == "1", request.form.get("dommage_note"),
            ),
            "Fiche enregistrée.",
        )
        return redirect(url_for("stock.piece", code=code))
    return render_template(
        "piece.html", piece=p, trace=services.trace_piece(p),
        historique=services.historique(conn(), code, 50),
        photos=ebay_annonces.photos(conn(), p["id"]),
        annonce=ebay_annonces.annonce_de(conn(), p["id"]),
        vente=conn().execute("SELECT * FROM ebay_ventes WHERE piece_id = ? ORDER BY vendue_le DESC LIMIT 1",
                             (p["id"],)).fetchone(),
        bacs=conn().execute(
            "SELECT * FROM bacs WHERE categorie_id IS NULL OR categorie_id = ? ORDER BY code", (p["categorie_id"],)
        ).fetchall(),
    )


@bp.route("/pieces/<code>/ranger", methods=["POST"])
def piece_ranger(code):
    bac_code = request.form.get("bac", "").strip().upper()
    ecrire(lambda c: services.ranger(c, operateur(), code, bac_code), f"{code} rangée dans {bac_code}.")
    return redirect(url_for("stock.piece", code=code))


@bp.route("/pieces/<code>/sortie", methods=["POST"])
def piece_sortie(code):
    statut = request.form.get("statut", "vendue")
    ecrire(
        lambda c: services.sortir_piece(c, operateur(), code, statut, request.form.get("note")),
        f"{code} : {services.STATUTS_PIECE.get(statut, '')}.",
    )
    return redirect(url_for("stock.piece", code=code))


@bp.route("/pieces/<code>/remettre", methods=["POST"])
def piece_remettre(code):
    ecrire(lambda c: services.remettre_en_stock(c, operateur(), code), f"{code} remise en stock.")
    return redirect(url_for("stock.piece", code=code))


# --------------------------------------------------------------------------
# Bacs
# --------------------------------------------------------------------------

@bp.route("/bacs", methods=["GET", "POST"])
def bacs():
    if request.method == "POST":
        cat = request.form.get("categorie_id", "")
        nombre = request.form.get("nombre", "1")
        n = max(1, min(int(nombre) if nombre.isdigit() else 1, 50))
        codes, erreur = ecrire(
            lambda c: [
                services.creer_bac(c, operateur(), int(cat) if cat.isdigit() else None, request.form.get("emplacement"))
                for _ in range(n)
            ],
            lambda codes: f"Bac(s) créé(s) : {', '.join(codes)}.",
        )
        if not erreur and request.form.get("imprimer") == "1":
            return _imprimer(codes, url_for("stock.bacs"))
        return redirect(url_for("stock.bacs"))
    lignes = conn().execute(
        "SELECT b.*, c.nom AS categorie,"
        " (SELECT COUNT(*) FROM pieces p WHERE p.bac_id = b.id AND p.statut = 'en_stock') AS nb_pieces"
        " FROM bacs b LEFT JOIN categories c ON c.id = b.categorie_id ORDER BY c.ordre, b.code"
    ).fetchall()
    return render_template(
        "bacs.html", bacs=lignes, categories=services.categories(conn()),
        emplacements=services.emplacements_connus(conn()),
    )


@bp.route("/bacs/<code>")
def bac(code):
    b = services.bac_par_code(conn(), code)
    if not b:
        abort(404)
    pieces_ = conn().execute(
        services.SQL_PIECE + " WHERE p.bac_id = ? AND p.statut = 'en_stock' ORDER BY p.id", (b["id"],)
    ).fetchall()
    return render_template(
        "bac.html", bac=b, pieces=pieces_, emplacements=services.emplacements_connus(conn()),
        historique=services.historique(conn(), code, 50),
    )


@bp.route("/bacs/<code>/deplacer", methods=["POST"])
def bac_deplacer(code):
    ecrire(
        lambda c: services.deplacer_bac(c, operateur(), code, request.form.get("emplacement")),
        lambda n: f"Bac {code} déplacé : {n} pièce(s) suivent automatiquement.",
    )
    return redirect(url_for("stock.bac", code=code))


# --------------------------------------------------------------------------
# Étiquettes
# --------------------------------------------------------------------------

def _codes_demandes() -> list[str]:
    brut = request.values.getlist("codes")
    codes = []
    for valeur in brut:
        for code in valeur.replace(",", " ").split():
            if code and code not in codes:
                codes.append(code.strip().upper())
    return codes


def _imprimer(codes: list[str], retour: str):
    if not codes:
        flash("Aucune étiquette sélectionnée.", "erreur")
        return redirect(retour)
    params = services.parametres(conn())
    if params.get("imprimante_mode", "navigateur") == "navigateur":
        return redirect(url_for("stock.etiquettes_apercu", codes=",".join(codes), imprimer=1, retour=retour))
    etiqs = [e for e in (etiquettes.etiquette_pour(conn(), c) for c in codes) if e]
    try:
        impression.envoyer_zpl(params, etiquettes.zpl(etiqs, etiquettes.Format.depuis_parametres(params)))
        flash(f"{len(etiqs)} étiquette(s) envoyée(s) à l'imprimante.", "ok")
    except impression.ErreurImpression as exc:
        flash(str(exc), "erreur")
    return redirect(retour)


@bp.route("/etiquettes/imprimer", methods=["POST"])
def etiquettes_imprimer():
    return _imprimer(_codes_demandes(), retour_sur(url_for("stock.accueil")))


@bp.route("/etiquettes/apercu")
def etiquettes_apercu():
    params = services.parametres(conn())
    f = etiquettes.Format.depuis_parametres(params)
    codes = _codes_demandes()
    etiqs = [etiquettes.etiquette_test()] if request.args.get("test") else [
        e for e in (etiquettes.etiquette_pour(conn(), c) for c in codes) if e
    ]
    return render_template(
        "etiquettes.html", plans=[etiquettes.plan_mm(e, f) for e in etiqs], format=f,
        imprimer=request.args.get("imprimer") == "1", retour=retour_sur(url_for("stock.accueil")),
    )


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


# --------------------------------------------------------------------------
# Paramètres et sauvegarde
# --------------------------------------------------------------------------

@bp.route("/parametres", methods=["GET", "POST"])
def parametres():
    if request.method == "POST":
        cles = [k for k in db.PARAMETRES_PAR_DEFAUT if k in request.form]
        ecrire(lambda c: services.enregistrer_parametres(c, {k: request.form.get(k) for k in cles}),
               "Paramètres enregistrés.")
        return redirect(url_for("stock.parametres"))
    return render_template(
        "parametres.html", p=services.parametres(conn()), imprimantes=impression.imprimantes_windows(),
    )


@bp.route("/parametres/donnees")
def parametres_donnees():
    return render_template(
        "parametres_donnees.html", categories=services.categories(conn(), actives_seulement=False),
        dossier=current_app.config["DOSSIER_DONNEES"],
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


@bp.route("/parametres/test-impression", methods=["POST"])
def test_impression():
    params = services.parametres(conn())
    if params.get("imprimante_mode", "navigateur") == "navigateur":
        return redirect(url_for("stock.etiquettes_apercu", test=1, imprimer=1, retour=url_for("stock.parametres")))
    try:
        impression.envoyer_zpl(params, etiquettes.zpl([etiquettes.etiquette_test()], etiquettes.Format.depuis_parametres(params)))
        flash("Étiquette de test envoyée.", "ok")
    except impression.ErreurImpression as exc:
        flash(str(exc), "erreur")
    return redirect(url_for("stock.parametres"))


@bp.route("/parametres/categories", methods=["POST"])
def parametres_categories():
    if request.form.get("nouveau_code"):
        ecrire(lambda c: services.ajouter_categorie(c, request.form["nouveau_code"], request.form.get("nouveau_nom")),
               "Catégorie ajoutée.")
    else:
        def tout(c):
            for cat in services.categories(c, actives_seulement=False):
                services.modifier_categorie(
                    c, cat["id"], request.form.get(f"nom_{cat['id']}", cat["nom"]),
                    request.form.get(f"actif_{cat['id']}") == "1",
                )
        ecrire(tout, "Catégories enregistrées.")
    return redirect(url_for("stock.parametres_donnees") + "#categories")


@bp.route("/sauvegarde")
def sauvegarde():
    """Archive ZIP : copie cohérente de la base + documents joints."""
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
    return render_template("scan.html", emplacements=services.emplacements_connus(conn()))


def _carte(trouve: dict) -> dict:
    """Résumé d'un objet scanné pour l'écran du téléphone."""
    c = conn()
    code = trouve["code"]
    carte = {"type": trouve["type"], "code": code, "url": url_fiche(trouve), "lignes": []}
    if trouve["type"] == "piece":
        p = services.piece_par_code(c, code)
        carte["titre"] = p["categorie"]
        carte["trace"] = services.trace_piece(p)
        carte["statut"] = p["statut"]
        carte["photos"] = p["nb_photos"]
        carte["url_photos"] = url_for("stock.piece_photos", code=code)
        carte["annonce"] = ebay_annonces.STATUTS_ANNONCE.get(p["annonce_statut"]) if p["annonce_statut"] else None
        carte["lignes"] = [
            f"Bac : {p['bac_code']} — {p['emplacement'] or 'emplacement non défini'}" if p["bac_code"]
            else ("À ranger (dans aucun bac)" if p["statut"] == "en_stock" else services.STATUTS_PIECE[p["statut"]]),
        ]
    elif trouve["type"] == "bac":
        b = services.bac_par_code(c, code)
        carte["titre"] = f"Bac {b['categorie'] or 'toutes catégories'}"
        carte["emplacement"] = b["emplacement"]
        carte["lignes"] = [f"Emplacement : {b['emplacement'] or 'non défini'}", f"{b['nb_pieces']} pièce(s) en stock"]
    elif trouve["type"] == "mac":
        m = services.mac_par_code(c, code)
        nb = c.execute("SELECT COUNT(*) FROM pieces WHERE mac_id = ?", (m["id"],)).fetchone()[0]
        carte["titre"] = m["modele"] or "Mac"
        carte["lignes"] = [
            f"N° série : {m['numero_serie'] or '?'}", f"Lot : {m['lot_code']} ({m['fournisseur']})",
            f"{services.STATUTS_MAC[m['statut']]} — diagnostic : {services.RESULTATS.get(m['diagnostic'], '—')}",
            f"{nb} pièce(s) récupérée(s)",
        ]
    elif trouve["type"] == "lot":
        l = services.lot_par_code(c, code)
        nb = c.execute("SELECT COUNT(*) FROM macs WHERE lot_id = ?", (l["id"],)).fetchone()[0]
        carte["titre"] = f"Palette — {l['fournisseur']}"
        carte["lignes"] = [f"Reçue le {l['date_reception']}", f"{nb} Mac enregistré(s)"]
    if trouve.get("corrige_clavier"):
        carte["avertissement"] = "Lecteur réglé en clavier QWERTY : code corrigé automatiquement."
    return carte


def _api_erreur(message, statut=400):
    return jsonify({"ok": False, "message": message}), statut


@bp.route("/api/scan", methods=["POST"])
def api_scan():
    donnees = request.get_json(silent=True) or {}
    saisie = str(donnees.get("code", "")).strip()
    mode = donnees.get("mode", "rechercher")
    if not saisie:
        return _api_erreur("Code vide.")
    trouve = services.resoudre(conn(), saisie)
    if not trouve:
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


@bp.route("/api/bac/deplacer", methods=["POST"])
def api_bac_deplacer():
    donnees = request.get_json(silent=True) or {}
    c = conn()
    try:
        n = services.deplacer_bac(c, operateur(), str(donnees.get("bac", "")).upper(), donnees.get("emplacement"))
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
    if params.get("imprimante_mode", "navigateur") == "navigateur":
        return jsonify({"ok": True, "url": url_for("stock.etiquettes_apercu", codes=",".join(codes), imprimer=1)})
    etiqs = [e for e in (etiquettes.etiquette_pour(conn(), c) for c in codes) if e]
    if not etiqs:
        return _api_erreur("Rien à imprimer.")
    try:
        impression.envoyer_zpl(params, etiquettes.zpl(etiqs, etiquettes.Format.depuis_parametres(params)))
    except impression.ErreurImpression as exc:
        return _api_erreur(str(exc), 502)
    return jsonify({"ok": True, "message": f"{len(etiqs)} étiquette(s) imprimée(s)"})


@bp.route("/api/statut")
def api_statut():
    """Signal du téléphone toutes les 5 s (« Connecté au PC »), comme /api/zebra/status d'EBAY MANAGER."""
    return jsonify({"ok": True, "logiciel": "Stock Mac", "version": current_app.config["VERSION"],
                    "heure": datetime.now().strftime("%H:%M:%S")})


@bp.route("/api/logiciel")
def api_logiciel():
    """Permet à un deuxième lancement de reconnaître le logiciel déjà ouvert."""
    return jsonify({"logiciel": "Stock Mac", "version": current_app.config["VERSION"]})


@bp.route("/api/etat")
def api_etat():
    """États affichés en bas du menu du PC (eBay, imprimante, Zebra), rafraîchis toutes les 10 s,
    et nouvelles ventes eBay à signaler."""
    return jsonify({**etat_systeme(), "nouvelles_ventes": ebay_synchro.nouvelles_ventes(conn())})


@bp.app_errorhandler(404)
def _introuvable(_e):
    if request.path.startswith("/api/"):
        return _api_erreur("Introuvable.", 404)
    return render_template("introuvable.html"), 404


from . import web_ebay  # noqa: E402,F401  (routes eBay et photos, même blueprint)
