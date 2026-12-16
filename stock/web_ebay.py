"""Pages eBay (connexion du compte, annonces) et photos des pièces."""

from __future__ import annotations

from pathlib import Path

from flask import abort, current_app, flash, jsonify, redirect, render_template, request, send_from_directory, url_for

from . import services
from .ebay import annonces, api, compte
from .ebay.client import ErreurEbay
from .services import ErreurMetier
from .web import bp, conn, ecrire, operateur

TAILLE_MAX_PHOTO = 15 * 1024 * 1024


def dossier_photos() -> Path:
    dossier = Path(current_app.config["DOSSIER_DONNEES"]) / "photos"
    dossier.mkdir(parents=True, exist_ok=True)
    return dossier


def _piece_ou_404(code):
    p = services.piece_par_code(conn(), code.upper())
    if not p:
        abort(404)
    return p


# --------------------------------------------------------------------------
# Photos
# --------------------------------------------------------------------------

@bp.route("/pieces/<code>/photos", methods=["POST"])
def piece_photos(code):
    """Ajout de photos (PC ou téléphone Zebra). Réduites en JPEG par le navigateur avant l'envoi."""
    p = _piece_ou_404(code)
    fichiers = [f for f in request.files.getlist("photos") if f and f.filename]
    enregistrees, refusees = 0, 0
    c = conn()
    for i, fichier in enumerate(fichiers, 1):
        contenu = fichier.read(TAILLE_MAX_PHOTO + 1)
        if len(contenu) > TAILLE_MAX_PHOTO or not contenu.startswith(b"\xff\xd8\xff"):
            refusees += 1
            continue
        nom = annonces.nom_fichier_photo(p["code"], i)
        (dossier_photos() / nom).write_bytes(contenu)
        annonces.ajouter_photo(c, operateur(), p, nom)
        enregistrees += 1
    if enregistrees:
        services.journaliser(c, operateur(), p["code"], "Photos ajoutées", f"{enregistrees} photo(s)")
    c.commit()
    total = len(annonces.photos(c, p["id"]))
    message = f"{enregistrees} photo(s) ajoutée(s) à {p['code']} — {total} au total."
    if refusees:
        message += f" {refusees} fichier(s) refusé(s) : seules les photos JPEG de moins de 15 Mo sont acceptées."
    if request.accept_mimetypes.best == "application/json" or request.headers.get("X-Requested-With"):
        return jsonify({"ok": enregistrees > 0, "message": message, "total": total}), (200 if enregistrees else 400)
    flash(message, "ok" if enregistrees else "erreur")
    return redirect(request.referrer or url_for("stock.piece", code=p["code"]))


@bp.route("/photos/<int:photo_id>")
def photo(photo_id):
    ph = conn().execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
    if not ph:
        abort(404)
    return send_from_directory(dossier_photos(), ph["fichier"], mimetype="image/jpeg", max_age=3600)


@bp.route("/photos/<int:photo_id>/supprimer", methods=["POST"])
def photo_supprimer(photo_id):
    c = conn()
    ph = c.execute("SELECT ph.*, p.code FROM photos ph JOIN pieces p ON p.id = ph.piece_id WHERE ph.id = ?",
                   (photo_id,)).fetchone()
    if not ph:
        abort(404)
    c.execute("DELETE FROM photos WHERE id = ?", (photo_id,))
    services.journaliser(c, operateur(), ph["code"], "Photo retirée")
    c.commit()
    try:
        (dossier_photos() / ph["fichier"]).unlink(missing_ok=True)
    except OSError:
        # Windows : fichier encore ouvert (affichage en cours, antivirus...). La photo est déjà
        # retirée de la fiche ; le fichier orphelin est sans conséquence.
        pass
    flash("Photo retirée.", "ok")
    return redirect(request.referrer or url_for("stock.piece", code=ph["code"]))


# --------------------------------------------------------------------------
# Paramètres → eBay
# --------------------------------------------------------------------------

@bp.route("/parametres/ebay", methods=["GET", "POST"])
def parametres_ebay():
    if request.method == "POST":
        f = request.form
        valeurs = {k: f.get(k) for k in (
            "ebay_client_id", "ebay_runame", "ebay_environnement", "ebay_politique_livraison",
            "ebay_politique_paiement", "ebay_politique_retour", "ebay_emplacement", "ebay_tva", "ebay_etat_ok",
            "ebay_etat_defectueux", "ebay_etat_non_teste", "ebay_pied_description") if k in f}
        if f.get("ebay_client_secret"):
            valeurs["ebay_client_secret"] = f["ebay_client_secret"]
        avant = compte.reglages(conn())
        changement_compte = any(
            k in valeurs and (valeurs[k] or "").strip() != avant.get(k, "")
            for k in ("ebay_client_id", "ebay_environnement")
        )
        if changement_compte and avant.get("ebay_jeton_refresh"):
            compte.deconnecter(conn())
            flash("Identifiants ou environnement modifiés : reconnectez le compte eBay.", "info")
        ecrire(lambda c: compte.enregistrer(c, valeurs), "Réglages eBay enregistrés.")
        return redirect(url_for("stock.parametres_ebay"))
    r = compte.reglages(conn())
    return render_template(
        "parametres_ebay.html", r=r, etat_ebay=compte.etat(conn()), ETATS=compte.ETATS,
        politiques=compte.json_cache(r, "ebay_politiques_cache", {}),
        emplacements=compte.json_cache(r, "ebay_emplacements_cache", []),
        secret_enregistre=bool(r.get("ebay_client_secret")),
    )


@bp.route("/ebay/connexion")
def ebay_connexion():
    try:
        return redirect(compte.url_consentement(conn()))
    except ErreurEbay as exc:
        flash(str(exc), "erreur")
        return redirect(url_for("stock.parametres_ebay"))


@bp.route("/ebay/code", methods=["POST"])
def ebay_code():
    c = conn()
    try:
        pseudo = compte.connecter_avec_code(c, request.form.get("adresse", ""))
        c.commit()
    except ErreurEbay as exc:
        c.rollback()
        flash(str(exc), "erreur")
        return redirect(url_for("stock.parametres_ebay"))
    flash(f"Compte eBay connecté{' : ' + pseudo if pseudo else ''}.", "ok")
    try:
        compte.actualiser(c)
        c.commit()
    except ErreurEbay as exc:
        c.rollback()
        flash(f"Connexion réussie, mais lecture des politiques impossible : {exc}", "erreur")
    return redirect(url_for("stock.parametres_ebay"))


@bp.route("/ebay/deconnexion", methods=["POST"])
def ebay_deconnexion():
    ecrire(compte.deconnecter, "Compte eBay déconnecté de ce logiciel.")
    return redirect(url_for("stock.parametres_ebay"))


@bp.route("/ebay/actualiser", methods=["POST"])
def ebay_actualiser():
    c = conn()
    try:
        resultat = compte.actualiser(c)
        c.commit()
        n = sum(len(v) for v in resultat["politiques"].values())
        flash(f"{n} politique(s) et {len(resultat['emplacements'])} emplacement(s) lus chez eBay.", "ok")
    except ErreurEbay as exc:
        c.rollback()
        flash(str(exc), "erreur")
    return redirect(url_for("stock.parametres_ebay"))


@bp.route("/ebay/emplacement", methods=["POST"])
def ebay_emplacement():
    c, f = conn(), request.form
    try:
        cle = compte.creer_emplacement(c, f.get("cle", ""), f.get("nom", ""), f.get("adresse", ""),
                                       f.get("code_postal", ""), f.get("ville", ""), f.get("pays", "FR"))
        compte.actualiser(c)
        c.commit()
        flash(f"Emplacement « {cle} » créé chez eBay.", "ok")
    except ErreurEbay as exc:
        c.rollback()
        flash(str(exc), "erreur")
    return redirect(url_for("stock.parametres_ebay"))


# --------------------------------------------------------------------------
# Annonces
# --------------------------------------------------------------------------

ONGLETS = {
    "a_vendre": ("À mettre en vente", "p.statut = 'en_stock' AND a.id IS NULL"),
    "brouillons": ("Brouillons", "a.statut = 'brouillon'"),
    "erreurs": ("Erreurs", "a.statut = 'erreur'"),
    "en_ligne": ("En ligne", "a.statut = 'publiee'"),
    "retirees": ("Retirées", "a.statut = 'terminee'"),
}


@bp.route("/ebay")
def ebay_annonces():
    onglet = request.args.get("onglet", "a_vendre")
    if onglet not in ONGLETS:
        onglet = "a_vendre"
    c = conn()
    base = (" FROM pieces p JOIN categories c ON c.id = p.categorie_id JOIN macs m ON m.id = p.mac_id"
            " LEFT JOIN annonces a ON a.piece_id = p.id")
    comptes = {k: c.execute("SELECT COUNT(*)" + base + " WHERE " + cond).fetchone()[0] for k, (_, cond) in ONGLETS.items()}
    lignes = c.execute(
        "SELECT p.code, p.description, p.test_avant_demontage, p.statut, c.nom AS categorie, m.modele,"
        " a.titre, a.prix, a.statut AS annonce_statut, a.annonce_id, a.erreur, a.maj_le,"
        " (SELECT COUNT(*) FROM photos ph WHERE ph.piece_id = p.id) AS nb_photos,"
        " (SELECT id FROM photos ph WHERE ph.piece_id = p.id ORDER BY ordre, id LIMIT 1) AS photo_id"
        + base + " WHERE " + ONGLETS[onglet][1] + " ORDER BY COALESCE(a.maj_le, p.cree_le) DESC LIMIT 500"
    ).fetchall()
    r = compte.reglages(c)
    return render_template(
        "ebay_annonces.html", onglet=onglet, onglets=ONGLETS, comptes=comptes, lignes=lignes,
        etat_ebay=compte.etat(c), env=r["ebay_environnement"], url_annonce=annonces.url_annonce,
    )


@bp.route("/ebay/publier-lot", methods=["POST"])
def ebay_publier_lot():
    codes = [x.strip().upper() for x in request.form.getlist("codes") if x.strip()][:50]
    c = conn()
    reussies, echecs = [], []
    for code in codes:
        p = services.piece_par_code(c, code)
        if not p:
            continue
        try:
            annonces.publier(c, operateur(), p, dossier_photos())
            c.commit()
            reussies.append(code)
        except (ErreurEbay, ErreurMetier) as exc:
            c.rollback()
            echecs.append(f"{code} : {exc}")
    if reussies:
        flash(f"{len(reussies)} annonce(s) publiée(s) : {', '.join(reussies)}.", "ok")
    for e in echecs[:10]:
        flash(e, "erreur")
    if not codes:
        flash("Cochez au moins une annonce.", "erreur")
    return redirect(url_for("stock.ebay_annonces", onglet=request.form.get("onglet", "brouillons")))


@bp.route("/pieces/<code>/ebay", methods=["GET", "POST"])
def piece_ebay(code):
    p = _piece_ou_404(code)
    c = conn()
    if request.method == "POST":
        action = request.form.get("action", "enregistrer")
        if action == "retirer":
            try:
                annonces.retirer(c, operateur(), p)
                c.commit()
                flash("Annonce retirée d'eBay.", "ok")
            except (ErreurEbay, ErreurMetier) as exc:
                c.rollback()
                flash(str(exc), "erreur")
            return redirect(url_for("stock.piece_ebay", code=p["code"]))
        f = request.form
        donnees = {
            "titre": f.get("titre"), "description": f.get("description"), "prix": f.get("prix"),
            "etat": f.get("etat"), "categorie_id": f.get("categorie_id"), "categorie_nom": f.get("categorie_nom"),
            "aspects": annonces.lire_aspects_formulaire(f.getlist("aspect_nom"), f.getlist("aspect_valeur")),
        }
        _, erreur = ecrire(lambda cx: annonces.enregistrer(cx, operateur(), p, donnees),
                           None if action == "publier" else "Brouillon enregistré.")
        if not erreur and action == "publier":
            try:
                resultat = annonces.publier(c, operateur(), p, dossier_photos())
                c.commit()
                flash(("Annonce mise à jour sur eBay" if resultat["deja"] else "Pièce en vente sur eBay")
                      + f" — n° {resultat['annonce_id']}.", "ok")
            except (ErreurEbay, ErreurMetier) as exc:
                c.rollback()
                flash(str(exc), "erreur")
        return redirect(url_for("stock.piece_ebay", code=p["code"]))
    r = compte.reglages(c)
    a = annonces.brouillon(c, p)
    return render_template(
        "piece_ebay.html", piece=p, a=a, r=r, etat_ebay=compte.etat(c), ETATS=compte.ETATS,
        LIBELLE_ETAT=compte.LIBELLE_ETAT, photos=annonces.photos(c, p["id"]),
        prix_memoire=annonces.prix_deja_utilise(c, p),
        manque=annonces.reglages_manquants(r),
        url_ebay=annonces.url_annonce(a["annonce_id"], r["ebay_environnement"]) if a.get("annonce_id") else None,
    )


# --------------------------------------------------------------------------
# API utilisées par l'éditeur d'annonce
# --------------------------------------------------------------------------

@bp.route("/api/ebay/categories")
def api_ebay_categories():
    c = conn()
    r = compte.reglages(c)
    try:
        return jsonify({"ok": True, "categories": api.suggestions(
            r["ebay_environnement"], compte.jeton_application(c), request.args.get("q", ""))})
    except ErreurEbay as exc:
        return jsonify({"ok": False, "message": str(exc), "categories": []}), 502


# Caractéristiques connues sans eBay (si le compte n'est pas encore configuré).
ASPECTS_DE_BASE = [
    {"nom": "Marque", "obligatoire": True}, {"nom": "Type", "obligatoire": True},
    {"nom": "Marque compatible", "obligatoire": True}, {"nom": "Gamme de produits compatible"},
    {"nom": "Modèle compatible"},
]


@bp.route("/api/ebay/aspects")
def api_ebay_aspects():
    c = conn()
    p = _piece_ou_404(request.args.get("piece", ""))
    categorie = request.args.get("categorie", "").strip()
    deja = annonces.brouillon(c, p)
    deja_aspects = deja["aspects"] if categorie == (deja.get("categorie_id") or "") else {}
    memo = annonces.memoire(c, p["categorie_id"])
    memo_aspects = memo.get("aspects", {}) if memo.get("categorie_ebay_id") == categorie else {}
    r = compte.reglages(c)
    try:
        if not categorie.isdigit():
            raise ErreurEbay("Choisissez une catégorie eBay.")
        app_jeton = compte.jeton_application(c)
        definitions = api.aspects(r["ebay_environnement"], app_jeton, categorie)
        etats = api.etats_autorises(r["ebay_environnement"], app_jeton, categorie)
        ok, message = True, ""
    except ErreurEbay as exc:
        definitions = [{"obligatoire": False, "recommande": True, "liste_fermee": False, "multiple": False,
                        "valeurs": [], **d} for d in ASPECTS_DE_BASE]
        etats, ok, message = [], False, str(exc)
    connus = {d["nom"] for d in definitions}
    for nom in deja_aspects:  # caractéristiques saisies à la main, hors liste eBay
        if nom not in connus:
            definitions.append({"nom": nom, "obligatoire": False, "recommande": True, "liste_fermee": False,
                                "multiple": False, "valeurs": []})
    remplis = annonces.remplir_aspects(definitions, p, deja_aspects, memo_aspects)
    return jsonify({
        "ok": ok, "message": message, "aspects": remplis,
        "etats": [compte.ETAT_PAR_ID[i] for i in etats if i in compte.ETAT_PAR_ID],
    })
