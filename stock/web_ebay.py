"""Pages eBay (connexion du compte, annonces) et photos des pièces."""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

from flask import Response, abort, current_app, flash, jsonify, redirect, render_template, request, send_from_directory, url_for

from . import photos as photos_mod
from . import produits, services
from .ebay import annonces, api, compte, ebay_manager, poste, produits_ebay, synchro
from .ebay.client import ErreurEbay
from .services import ErreurMetier
from . import atelier as atelier_mod
from .web import bp, conn, ecrire, operateur, retour_sur

TAILLE_MAX_PHOTO = photos_mod.TAILLE_MAX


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
    enregistrees, refusees, captures = 0, 0, 0
    c = conn()
    for i, fichier in enumerate(fichiers, 1):
        contenu = fichier.read(TAILLE_MAX_PHOTO + 1)
        if len(contenu) > TAILLE_MAX_PHOTO or not contenu.startswith(b"\xff\xd8\xff"):
            refusees += 1
            continue
        captures += photos_mod.ressemble_capture(contenu)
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
    if captures:
        message += (f" Attention : {captures} photo(s) {photos_mod.ALERTE_CAPTURE} (format très allongé)."
                    " Vérifiez que c'est la bonne photo avant de publier.")
    if request.accept_mimetypes.best == "application/json" or request.headers.get("X-Requested-With"):
        return jsonify({"ok": enregistrees > 0, "message": message, "total": total, "captures": captures}), (200 if enregistrees else 400)
    flash(message, ("attention" if captures else "ok") if enregistrees else "erreur")
    return redirect(request.referrer or url_for("stock.piece", code=p["code"]))


@bp.route("/photos/<int:photo_id>")
def photo(photo_id):
    ph = conn().execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
    if not ph:
        abort(404)
    if request.args.get("mini"):
        mini = miniature(dossier_photos(), ph["fichier"])
        if mini:
            return send_from_directory(mini.parent, mini.name, mimetype="image/jpeg", max_age=86400)
    return send_from_directory(dossier_photos(), ph["fichier"], mimetype="image/jpeg", max_age=3600)


def miniature(dossier: Path, fichier: str, cote: int = 480) -> Path | None:
    """Petite version de la photo pour les listes (gardée sur le PC) : les pages s'affichent tout de suite."""
    source = Path(dossier) / fichier
    try:
        etat = source.stat()
    except OSError:
        return None
    cible = Path(dossier) / "_mini" / f"{source.stem}_{int(etat.st_mtime)}_{cote}.jpg"
    if cible.is_file():
        return cible
    try:
        from PIL import Image, ImageOps
        with Image.open(source) as img:
            img = ImageOps.exif_transpose(img)
            img.thumbnail((cote, cote))
            cible.parent.mkdir(parents=True, exist_ok=True)
            img.convert("RGB").save(cible, "JPEG", quality=82, optimize=True)
        return cible
    except Exception:  # noqa: BLE001 — photo illisible : l'originale est servie
        return None


@bp.route("/photos/<int:photo_id>/tourner", methods=["POST"])
def photo_tourner(photo_id):
    """Quart de tour vers la droite (photo prise à l'envers ou de travers)."""
    c = conn()
    try:
        ancien = photos_mod.tourner(c, photo_id, dossier_photos())
    except OSError:
        abort(404)
    if ancien is None:
        abort(404)
    c.commit()
    try:
        Path(ancien).unlink(missing_ok=True)
    except OSError:
        pass        # Windows : fichier encore ouvert ; l'ancien fichier orphelin est sans conséquence
    if request.headers.get("X-Requested-With"):
        return jsonify({"ok": True})
    return redirect(retour_sur(request.referrer or url_for("stock.accueil")))


@bp.route("/photos/<int:photo_id>/supprimer", methods=["POST"])
def photo_supprimer(photo_id):
    """Retire une photo (pièce, produit, diagnostic ou photothèque)."""
    c = conn()
    ph, fichier = photos_mod.supprimer(c, photo_id)
    if not ph:
        abort(404)
    objet = None
    if ph["piece_id"]:
        objet = c.execute("SELECT code FROM pieces WHERE id = ?", (ph["piece_id"],)).fetchone()
    elif ph["produit_id"]:
        objet = c.execute("SELECT code FROM produits WHERE id = ?", (ph["produit_id"],)).fetchone()
    elif ph["mac_id"]:
        objet = c.execute("SELECT code FROM macs WHERE id = ?", (ph["mac_id"],)).fetchone()
    services.journaliser(c, operateur(), objet["code"] if objet else "PHOTOTHEQUE", "Photo retirée")
    c.commit()
    if fichier:
        try:
            (dossier_photos() / fichier).unlink(missing_ok=True)
        except OSError:
            # Windows : fichier encore ouvert (affichage en cours, antivirus...). La photo est déjà
            # retirée de la fiche ; le fichier orphelin est sans conséquence.
            pass
    if request.headers.get("X-Requested-With"):
        return jsonify({"ok": True, "message": "Photo retirée."})
    flash("Photo retirée.", "ok")
    return redirect(request.referrer or url_for("stock.accueil"))


# --------------------------------------------------------------------------
# Paramètres → eBay
# --------------------------------------------------------------------------

@bp.route("/parametres/ebay", methods=["GET", "POST"])
def parametres_ebay():
    if request.method == "POST":
        f = request.form
        valeurs = {k: f.get(k) for k in (
            "ebay_client_id", "ebay_runame", "ebay_environnement", "ebay_politique_livraison", "ebay_politique_livraison_ecrans",
            "ebay_politique_paiement", "ebay_politique_retour", "ebay_emplacement", "ebay_tva", "ebay_etat_ok",
            "ebay_etat_defectueux", "ebay_etat_non_teste", "ebay_pied_description",
            "ebay_gabarit", "ebay_boutique_nom", "ebay_boutique_slogan", "ebay_boutique_logo", "ebay_boutique_accroche", "ebay_texte_livraison", "ebay_texte_retours") if k in f}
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
        ebay_manager_dispo=ebay_manager.disponible(), synchro=synchro.etat(conn()),
    )


@bp.route("/ebay/connexion")
def ebay_connexion():
    try:
        return redirect(compte.url_consentement(conn()))
    except ErreurEbay as exc:
        flash(str(exc), "erreur")
        return redirect(url_for("stock.parametres_ebay"))


def lancer_synchro(annonces_aussi: bool = True, complet: bool = False) -> bool:
    """Synchronisation eBay en arrière-plan (pas pendant les tests automatiques)."""
    if current_app.config.get("TESTING"):
        return False
    return synchro.lancer_en_arriere_plan(current_app.config["CHEMIN_DB"], annonces=annonces_aussi, complet=complet)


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
    flash(f"Compte eBay connecté{' : ' + pseudo if pseudo else ''}. Vos annonces et ventes arrivent.", "ok")
    try:
        compte.actualiser(c)
        c.commit()
    except ErreurEbay as exc:
        c.rollback()
        flash(f"Connexion réussie, mais lecture des politiques impossible : {exc}", "erreur")
    lancer_synchro()
    return redirect(url_for("stock.parametres_ebay"))


@bp.route("/ebay/reprendre", methods=["POST"])
def ebay_reprendre():
    """Reprend Client ID, Client Secret, RuName, connexion et politiques d'EBAY MANAGER."""
    c = conn()
    try:
        repris = ebay_manager.importer(c)
        c.commit()
    except ErreurEbay as exc:
        c.rollback()
        flash(str(exc), "erreur")
        return redirect(url_for("stock.parametres_ebay"))
    if not repris["jeton"]:
        flash("Identifiants repris d'EBAY MANAGER. Cliquez maintenant sur « Connecter mon compte eBay ».", "ok")
        return redirect(url_for("stock.parametres_ebay"))
    try:
        pseudo = ebay_manager.verifier_connexion(c)
        c.commit()
    except ErreurEbay as exc:
        c.rollback()
        flash(f"Identifiants repris d'EBAY MANAGER, mais la connexion n'a pas pu être vérifiée : {exc} "
              "Cliquez sur « Connecter mon compte eBay » si le problème continue.", "info")
        return redirect(url_for("stock.parametres_ebay"))
    flash(f"Réglages repris d'EBAY MANAGER : compte eBay connecté{' (' + pseudo + ')' if pseudo else ''}, "
          "aucune saisie nécessaire. Vos annonces et ventes arrivent.", "ok")
    lancer_synchro()
    return redirect(url_for("stock.parametres_ebay"))


@bp.route("/ebay/synchroniser", methods=["POST"])
def ebay_synchroniser():
    if not compte.connecte(compte.reglages(conn())):
        flash("Connectez d'abord le compte eBay (Paramètres → eBay).", "erreur")
    elif current_app.config.get("TESTING"):
        resultat = synchro.synchroniser(current_app.config["CHEMIN_DB"], complet=request.form.get("complet") == "1")
        flash("Synchronisation terminée." if resultat["ok"] else resultat["message"],
              "ok" if resultat["ok"] else "erreur")
    elif lancer_synchro(annonces_aussi=request.form.get("annonces", "1") == "1", complet=request.form.get("complet") == "1"):
        flash("Synchronisation avec eBay lancée : la page se mettra à jour toute seule.", "info")
    else:
        flash("Une synchronisation est déjà en cours.", "info")
    return redirect(retour_sur(url_for("stock.ebay_annonces", onglet="sur_ebay")))


@bp.route("/ebay/connexion/exporter", methods=["POST"])
def ebay_exporter_connexion():
    """Fichier de connexion protégé par mot de passe, pour le poste d'un collègue (même compte eBay)."""
    from .ebay import partage
    f = request.form
    if f.get("mot_de_passe", "") != f.get("confirmation", ""):
        flash("Les deux mots de passe ne sont pas identiques.", "erreur")
        return redirect(url_for("stock.parametres_ebay"))
    try:
        contenu = partage.exporter(conn(), f.get("mot_de_passe", ""))
    except ErreurMetier as exc:
        flash(str(exc), "erreur")
        return redirect(url_for("stock.parametres_ebay"))
    services.journaliser(conn(), operateur(), "EBAY", "Connexion eBay exportée pour un collègue", partage.NOM_FICHIER)
    conn().commit()
    return Response(contenu, mimetype="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{partage.NOM_FICHIER}"'})


@bp.route("/ebay/connexion/importer", methods=["POST"])
def ebay_importer_connexion():
    from .ebay import partage
    fichier = request.files.get("fichier")
    contenu = fichier.read(partage.TAILLE_MAX + 1) if fichier else b""
    pseudo, erreur = ecrire(lambda c: partage.importer(c, contenu, request.form.get("mot_de_passe", "")))
    if not erreur:
        flash(f"Compte eBay connecté{(' : ' + pseudo) if pseudo else ''}. Pensez au préfixe eBay de ce poste"
              " (Paramètres → Ce poste) avant la première annonce.", "ok")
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
    "a_vendre": ("1. Sans annonce", "a.id IS NULL AND (SELECT COUNT(*) FROM pieces p WHERE p.groupe_id = g.id"
                                    " AND p.statut = 'en_stock') > 0"),
    "brouillons": ("2. Préparées, pas encore sur eBay", "a.statut IN ('brouillon', 'erreur')"),
    "en_ligne": ("3. En ligne sur eBay", "a.statut = 'publiee'"),
    "terminees": ("Vendues / retirées", "a.statut IN ('terminee', 'vendue')"),
}
# Pages de consultation, gardées mais rangées en bas de la page (liens discrets).
AUTRES_ONGLETS = {"sur_ebay": "Tout le compte eBay", "pieces": "Anciennes annonces par pièce"}
PAR_PAGE = 100


def _choix_filtres(args) -> dict:
    """Filtres de l'onglet « Tout le compte eBay », lus dans l'adresse de la page."""
    from datetime import datetime, timedelta

    def nombre(cle):
        try:
            return float((args.get(cle) or "").replace(",", ".")) if args.get(cle) else None
        except ValueError:
            return None
    choix = {k: (args.get(k) or "").strip() for k in ("marque", "appareil", "type", "qualite", "grade", "stock",
                                                     "ventes", "tri", "anciennete")}
    choix["prix_min"], choix["prix_max"] = nombre("prix_min"), nombre("prix_max")
    if choix["anciennete"].isdigit():
        choix["avant_le"] = (datetime.now() - timedelta(days=int(choix["anciennete"]))).strftime("%Y-%m-%d %H:%M:%S")
    return choix


def _annonces_sur_ebay(c, q: str, filtre: str, page: int, choix: dict | None = None):
    from .ebay import classement
    conditions, params = ["e.statut = 'en_ligne'"], []
    if q:
        for mot in q.split()[:8]:          # chaque mot doit être présent, dans n'importe quel ordre
            conditions.append("(e.titre LIKE ? OR e.sku LIKE ? OR e.item_id LIKE ? OR p.code LIKE ?)")
            params += [f"%{mot}%"] * 4
    if filtre == "reliees":
        conditions.append("(e.piece_id IS NOT NULL OR e.produit_id IS NOT NULL)")
    elif filtre == "non_reliees":
        conditions.append("e.piece_id IS NULL AND e.produit_id IS NULL")
    where = " WHERE " + " AND ".join(conditions)
    base = (" FROM ebay_annonces e LEFT JOIN pieces p ON p.id = e.piece_id LEFT JOIN bacs b ON b.id = p.bac_id"
            " LEFT JOIN produits pr ON pr.id = e.produit_id")
    toutes = c.execute(
        "SELECT e.*, p.code AS piece_code, p.statut AS piece_statut, b.code AS bac_code, b.emplacement,"
        " pr.code AS produit_code" + base + where, params).fetchall()
    gardees, compteurs = classement.filtrer(toutes, choix or {})
    total = len(gardees)
    return gardees[(page - 1) * PAR_PAGE: page * PAR_PAGE], total, compteurs


SQL_ANCIENNES = (" FROM annonces a JOIN pieces p ON p.id = a.piece_id JOIN categories c ON c.id = p.categorie_id"
                 " JOIN macs m ON m.id = p.mac_id")


@bp.route("/ebay")
def ebay_annonces():
    onglet = request.args.get("onglet", "a_vendre")
    if onglet == "erreurs":
        onglet = "brouillons"
    if onglet not in ONGLETS and onglet not in AUTRES_ONGLETS:
        onglet = "a_vendre"
    c = conn()
    base_produits = " FROM produits pr JOIN groupes g ON g.id = pr.groupe_id LEFT JOIN annonces a ON a.produit_id = pr.id"
    comptes = {k: c.execute("SELECT COUNT(*)" + base_produits + " WHERE " + cond).fetchone()[0]
               for k, (_, cond) in ONGLETS.items() if cond}
    comptes["sur_ebay"] = c.execute("SELECT COUNT(*) FROM ebay_annonces WHERE statut = 'en_ligne'").fetchone()[0]
    comptes["pieces"] = c.execute("SELECT COUNT(*)" + SQL_ANCIENNES).fetchone()[0]
    r = compte.reglages(c)
    comptes["sans_stock"] = c.execute("SELECT COUNT(*)" + base_produits + " WHERE a.statut IN ('brouillon', 'erreur')"
                                      " AND a.annonce_id IS NULL AND NOT EXISTS (SELECT 1 FROM pieces p"
                                      " WHERE p.groupe_id = g.id AND p.statut = 'en_stock')").fetchone()[0]
    contexte = dict(onglet=onglet, onglets=ONGLETS, autres_onglets=AUTRES_ONGLETS, comptes=comptes, etat_ebay=compte.etat(c),
                    env=r["ebay_environnement"], url_annonce=annonces.url_annonce, synchro=synchro.etat(c),
                    a_corriger=len(produits_ebay.quantites_a_corriger(c)), publication=produits_ebay.etat_publication())
    if onglet == "sur_ebay":
        q, filtre = request.args.get("q", "").strip(), request.args.get("filtre", "")
        page = max(1, request.args.get("page", 1, type=int))
        from .ebay import classement
        choix = _choix_filtres(request.args)
        lignes, total, compteurs = _annonces_sur_ebay(c, q, filtre, page, choix)
        parametres = {k: v for k, v in request.args.items() if k not in ("page",) and v}
        return render_template("ebay_annonces.html", lignes=lignes, total=total, q=q, filtre=filtre, page=page,
                               pages=max(1, -(-total // PAR_PAGE)), choix=choix, compteurs=compteurs,
                               tris=classement.TRIS, parametres=parametres, **contexte)
    if onglet == "pieces":
        lignes = c.execute(
            "SELECT p.code, p.description, p.test_avant_demontage, p.statut, c.nom AS categorie, m.modele,"
            " a.titre, a.prix, a.statut AS annonce_statut, a.annonce_id, a.erreur, a.maj_le,"
            " (SELECT id FROM photos ph WHERE ph.piece_id = p.id ORDER BY ordre, id LIMIT 1) AS photo_id"
            + SQL_ANCIENNES + " ORDER BY a.maj_le DESC LIMIT 500").fetchall()
        return render_template("ebay_annonces.html", lignes=lignes, **contexte)
    ordre = (" ORDER BY g.libelle, pr.id" if onglet in ("a_vendre", "brouillons")
             else " ORDER BY COALESCE(a.maj_le, pr.maj_le) DESC")
    lignes = c.execute(produits.SQL_PRODUIT + " WHERE " + ONGLETS[onglet][1] + ordre + " LIMIT 500").fetchall()
    vignettes = {}
    for pr in lignes:
        liste, _ = photos_mod.pour_produit(c, pr)
        vignettes[pr["code"]] = liste[0]["id"] if liste else None
    return render_template("ebay_annonces.html", lignes=lignes, vignettes=vignettes, **contexte)


def _voisins_filtre(c, pr):
    from .web_atelier import _voisins_filtre as voisins
    return voisins(c, pr)


@bp.route("/ebay/brouillons/supprimer", methods=["POST"])
def ebay_brouillons_supprimer():
    """Supprime des annonces préparées jamais envoyées sur eBay (essais) : le produit et ses pièces restent."""
    codes = [x.strip().upper() for x in request.form.getlist("produits") if x.strip()]
    sans_stock = bool(request.form.get("sans_stock"))

    def supprimer(cx):
        cond = "a.statut IN ('brouillon', 'erreur') AND a.annonce_id IS NULL"
        if sans_stock:
            ids = [r[0] for r in cx.execute(
                "SELECT a.id FROM annonces a JOIN produits pr ON pr.id = a.produit_id WHERE " + cond +
                " AND NOT EXISTS (SELECT 1 FROM pieces p WHERE p.groupe_id = pr.groupe_id AND p.statut = 'en_stock')")]
        else:
            ids = [r[0] for r in cx.execute(
                "SELECT a.id FROM annonces a JOIN produits pr ON pr.id = a.produit_id WHERE " + cond +
                " AND pr.code IN (%s)" % ",".join("?" * len(codes)), codes)] if codes else []
        for i in ids:
            cx.execute("DELETE FROM annonces WHERE id = ?", (i,))
        return len(ids)
    if not codes and not sans_stock:
        flash("Cochez les annonces à supprimer.", "erreur")
    else:
        ecrire(supprimer, lambda n: f"{n} annonce(s) préparée(s) supprimée(s). Les produits et les pièces sont conservés.")
    return redirect(url_for("stock.ebay_annonces", onglet="brouillons"))


@bp.route("/ebay/preparer", methods=["POST"])
def ebay_preparer():
    """Produits cochés → brouillons d'annonces complets, à relire avant publication."""
    codes = [x.strip().upper() for x in request.form.getlist("produits") if x.strip()]
    if not codes:
        flash("Cochez au moins un produit.", "erreur")
        return redirect(request.referrer or url_for("stock.produits"))
    resultat, erreur = ecrire(lambda c: produits_ebay.preparer(c, operateur(), codes, dossier_photos()), None)
    if erreur:
        return redirect(request.referrer or url_for("stock.produits"))
    morceaux = []
    if resultat["crees"]:
        morceaux.append(f"{len(resultat['crees'])} annonce(s) préparée(s)")
    if resultat["existants"]:
        morceaux.append(f"{len(resultat['existants'])} déjà préparée(s)")
    flash(" · ".join(morceaux) + " : relisez puis publiez." if morceaux else "Aucune annonce préparée.",
          "ok" if morceaux else "info")
    for x in resultat["ignores"][:10]:
        flash(x, "info")
    c = conn()
    for code in resultat["crees"][:20]:
        pr = produits.produit_par_code(c, code)
        for message in (services.conseils_rangement_produit(c, pr) if pr else [])[:5]:
            flash(message, "info")
    return redirect(url_for("stock.ebay_revue", codes=",".join(resultat["crees"] + resultat["existants"])))


def _lire_revue(f, codes):
    """Champs modifiés en ligne dans la revue : titre_PR-…, prix_PR-…, etat_PR-…, categorie_PR-…"""
    lignes = {}
    for code in codes:
        if f"titre_{code}" in f:
            lignes[code] = {"titre": f.get(f"titre_{code}", ""), "prix": f.get(f"prix_{code}", ""),
                            "etat": f.get(f"etat_{code}", ""), "categorie_id": f.get(f"categorie_{code}", "")}
            if f"sku_{code}" in f:
                lignes[code]["sku"] = f.get(f"sku_{code}", "")
    return lignes


def _enregistrer_revue(c, lignes: dict) -> int:
    n = 0
    for code, champs in lignes.items():
        pr = produits.produit_par_code(c, code)
        if not pr:
            continue
        a = produits_ebay.brouillon(c, pr)
        donnees = {**a, **champs}
        if donnees["categorie_id"] != a["categorie_id"]:
            donnees["categorie_nom"] = ""
            donnees["aspects"] = produits_ebay.aspects_initiaux(pr, {})
        produits_ebay.enregistrer(c, operateur(), pr, donnees)
        n += 1
    return n


@bp.route("/pret-a-publier")
def pret_a_publier():
    """Pièces en stock pas encore en ligne : prêtes (tout est rempli) ou ce qui leur manque. Rien n'est publié ici :
    la sélection s'ouvre dans l'atelier d'annonces, où la publication demande toujours un clic."""
    from . import automatismes
    c = conn()
    prets, incomplets = automatismes.pret_a_publier(c, dossier_photos())
    return render_template("pret_a_publier.html", prets=prets, incomplets=incomplets,
                           nb_baisses=len(automatismes.baisses_proposees(c)))


@bp.route("/api/bilan-matin")
def api_bilan_matin():
    from . import automatismes
    b = automatismes.bilan_du_matin(conn(), dossier_photos(), str(current_app.config["CHEMIN_DB"]))
    return jsonify({k: v for k, v in b.items() if not k.startswith("_")})


@bp.route("/pret-a-publier/prix-suggeres", methods=["POST"])
def appliquer_prix_suggeres():
    """« Utiliser le prix suggéré » : enregistre le prix dans le produit (rien ne part sur eBay)."""
    from . import automatismes
    codes = [x for x in request.form.getlist("produits") if x]

    def faire(cx):
        n = 0
        for code in codes:
            pr = produits.produit_par_code(cx, code)
            s = automatismes.prix_suggere(cx, pr) if pr else None
            if s:
                cx.execute("UPDATE produits SET prix = ? WHERE id = ?", (f"{s['prix']:.2f}", pr["id"]))
                cx.execute("UPDATE annonces SET prix = ? WHERE produit_id = ? AND statut IN ('brouillon', 'erreur')",
                           (f"{s['prix']:.2f}", pr["id"]))
                n += 1
        return n
    ecrire(faire, lambda n: f"Prix suggéré appliqué à {n} produit(s)." if n else "Aucun prix suggéré pour ces produits.")
    automatismes.oublier_bilan()
    return redirect(url_for("stock.pret_a_publier"))


@bp.route("/baisses-prix", methods=["GET", "POST"])
def baisses_prix():
    """Invendus : baisses de prix proposées (règle réglable), appliquées seulement sur clic."""
    from . import automatismes
    c = conn()
    if request.method == "POST":
        f = request.form
        if f.get("action") == "reglages":
            valeurs = {}
            for cle in automatismes.DEFAUTS:
                v = (f.get(cle) or "").replace(",", ".").strip()
                try:
                    if float(v) < 0:
                        raise ValueError
                except ValueError:
                    flash("Réglage refusé : des nombres positifs uniquement.", "erreur")
                    return redirect(url_for("stock.baisses_prix"))
                valeurs[cle] = v
            ecrire(lambda cx: services.enregistrer_parametres(cx, valeurs), "Règle de baisse enregistrée.")
            automatismes.oublier_bilan()
            return redirect(url_for("stock.baisses_prix"))
        codes = [x for x in f.getlist("baisser") if x]
        if not codes:
            flash("Cochez les annonces à baisser.", "erreur")
            return redirect(url_for("stock.baisses_prix"))
        if current_app.config.get("DEMO"):
            from . import MESSAGE_EBAY_DEMO
            flash(MESSAGE_EBAY_DEMO, "attention")
            return redirect(url_for("stock.baisses_prix"))
        faits, erreur = ecrire(lambda cx: automatismes.appliquer_baisses(cx, operateur(), codes))
        automatismes.oublier_bilan()
        if erreur or not faits:
            return redirect(url_for("stock.baisses_prix"))
        # Mise à jour des annonces en ligne (même chemin que « Publier » : l'annonce existante est modifiée)
        if current_app.config.get("TESTING"):
            flash(f"{len(faits)} prix baissé(s) dans le logiciel.", "ok")
        elif not compte.connecte(compte.reglages(c)):
            flash(f"{len(faits)} prix baissé(s) dans le logiciel. Connectez eBay pour les envoyer.", "attention")
        elif produits_ebay.lancer_publication(current_app.config["CHEMIN_DB"], faits, operateur(), dossier_photos()):
            flash(f"{len(faits)} prix baissé(s) : mise à jour des annonces eBay lancée.", "ok")
        else:
            flash(f"{len(faits)} prix baissé(s) dans le logiciel. Une publication est déjà en cours : relancez"
                  " « Publier » dans l'atelier d'annonces ensuite.", "attention")
        return redirect(url_for("stock.baisses_prix"))
    return render_template("baisses_prix.html", baisses=automatismes.baisses_proposees(c),
                           reg=automatismes.reglages(c), publication=produits_ebay.etat_publication())


@bp.route("/ebay/revue", methods=["GET", "POST"])
def ebay_revue():
    """Relecture de 50 à 100 brouillons sur une page, puis publication groupée."""
    c = conn()
    if request.method == "POST":
        f = request.form
        action = f.get("action", "enregistrer")
        affiches = [x for x in f.getlist("lignes") if x]
        coches = [x for x in f.getlist("publier") if x]
        auto = bool(request.headers.get("X-Requested-With")) and action == "enregistrer"
        _, erreur = ecrire(lambda cx: _enregistrer_revue(cx, _lire_revue(f, affiches)),
                           "Modifications enregistrées." if action == "enregistrer" and not auto else None)
        if auto:      # enregistrement automatique pendant la saisie (prix, titre, SKU)
            return ("", 400) if erreur else ("", 204)
        retour = url_for("stock.ebay_revue", codes=request.args.get("codes", ""))
        if erreur:
            return redirect(retour)
        if action == "groupe":
            choix = f.get("groupe_action", "")
            params = {k[len("g_"):]: v for k, v in f.items() if k.startswith("g_")}
            if not coches:
                flash("Cochez les annonces à modifier.", "erreur")
            elif choix not in produits_ebay.ACTIONS_GROUPEES:
                flash("Choisissez la modification à appliquer.", "erreur")
            else:
                resultat, _ = ecrire(lambda cx: produits_ebay.modifier_en_groupe(cx, operateur(), coches, choix, params))
                if resultat:
                    flash(f"{produits_ebay.ACTIONS_GROUPEES[choix]} : {len(resultat['faits'])} annonce(s) modifiée(s)"
                          + (f", {len(resultat['refus'])} refusée(s)." if resultat["refus"] else "."),
                          "ok" if resultat["faits"] else "attention")
                    for message in resultat["refus"][:8]:
                        flash(message, "erreur")
            return redirect(retour + ("&" if "?" in retour else "?") + "coches=" + ",".join(coches))
        if action == "retirer":
            a_retirer = [x for x in f.getlist("retirer") if x]
            if not a_retirer:
                flash("Cochez les annonces en ligne à retirer.", "erreur")
            elif current_app.config.get("DEMO"):
                from . import MESSAGE_EBAY_DEMO
                flash(MESSAGE_EBAY_DEMO, "attention")
            else:
                faits, refus = [], []
                for code in a_retirer[:produits_ebay.MAX_LOT]:
                    pr = produits.produit_par_code(c, code)
                    try:
                        if not pr:
                            raise ErreurMetier(f"{code} : produit introuvable.")
                        produits_ebay.retirer(c, operateur(), pr)
                        c.commit()
                        faits.append(code)
                    except (ErreurEbay, ErreurMetier) as exc:
                        c.rollback()
                        refus.append(f"{code} : {exc}")
                if faits:
                    flash(f"{len(faits)} annonce(s) retirée(s) d'eBay. Elles restent ici en brouillon pour être republiées.", "ok")
                for message in refus[:10]:
                    flash(message, "erreur")
            return redirect(retour)
        if action == "supprimer":
            def supprimer(cx):
                n = 0
                for code in coches:
                    pr = produits.produit_par_code(cx, code)
                    if pr:
                        # Un essai interrompu garde une « offre » eBay jamais publiée (offre_id) : on la supprime aussi,
                        # elle n'est visible par personne. Seule une annonce réellement en ligne (annonce_id) est protégée.
                        n += cx.execute("DELETE FROM annonces WHERE produit_id = ? AND statut IN ('brouillon', 'erreur')"
                                        " AND annonce_id IS NULL", (pr["id"],)).rowcount
                return n
            if not coches:
                flash("Cochez d'abord les annonces à supprimer (case à gauche de chaque annonce).", "erreur")
                return redirect(retour)
            ecrire(supprimer, lambda n: f"{n} annonce(s) supprimée(s). Les produits et les pièces sont conservés."
                   if n else "Rien supprimé : ces annonces sont déjà en ligne sur eBay (à retirer depuis eBay).")
        elif action == "publier":
            if not coches:
                flash("Cochez les annonces à publier.", "erreur")
            elif current_app.config.get("DEMO"):
                from . import MESSAGE_EBAY_DEMO
                flash(MESSAGE_EBAY_DEMO + " Vos modifications sont enregistrées.", "attention")
            elif not compte.connecte(compte.reglages(c)):
                flash("Connectez d'abord le compte eBay (Paramètres → eBay).", "erreur")
            elif current_app.config.get("TESTING"):
                etat = produits_ebay.publier_en_masse(current_app.config["CHEMIN_DB"], coches, operateur(), dossier_photos())
                flash(f"{len(etat['reussies'])} annonce(s) publiée(s), {len(etat['echecs'])} erreur(s).",
                      "ok" if not etat["echecs"] else "erreur")
            elif produits_ebay.lancer_publication(current_app.config["CHEMIN_DB"], coches, operateur(), dossier_photos()):
                flash(f"Publication de {len(coches)} annonce(s) lancée : suivez l'avancement ci-dessous.", "info")
            else:
                flash("Une publication est déjà en cours.", "info")
        return redirect(retour)
    filtre = [x.strip().upper() for x in request.args.get("codes", "").split(",") if x.strip()]
    sql = produits.SQL_PRODUIT + " WHERE a.statut IN ('brouillon', 'erreur', 'terminee')"
    args: list = []
    if filtre:
        sql += f" AND pr.code IN ({','.join('?' * len(filtre))})"
        args += filtre
    lignes = c.execute(sql + " ORDER BY c.ordre, g.reference, g.libelle LIMIT ?", args + [produits_ebay.MAX_LOT]).fetchall()
    # Annonces déjà préparées sans photo : photo de référence autorisée posée automatiquement (sauf écran, clavier).
    from . import bibliotheque
    if any(bibliotheque.poser_sur_produit(c, pr, dossier_photos()) for pr in lignes):
        c.commit()
    revue = []
    for pr in lignes:
        a = produits_ebay.brouillon(c, pr)
        liste, provenance = photos_mod.pour_produit(c, pr)
        revue.append({"pr": pr, "a": a, "photo": liste[0]["id"] if liste else None, "nb_photos": len(liste),
                      "photos": [ph["id"] for ph in liste[:6]], "sku_auto": poste.sku(c, pr["code"]),
                      "provenance": provenance, "captures": photos_mod.captures(liste, dossier_photos())})
    produits_ebay.controle(c, revue)
    # Groupes pour cocher d'un clic : type de pièce, référence du Mac, grade, prêtes / à corriger.
    groupes: dict = {}
    for x in revue:
        pr = x["pr"]
        for cle, nom in ((f"type-{pr['categorie_code']}", pr["categorie"]), (f"ref-{pr['reference'] or 'aucune'}",
                         pr["reference"] or "sans référence"), (f"grade-{pr['grade'] or 'aucun'}", f"Grade {pr['grade'] or '?'}")):
            g = groupes.setdefault(cle, {"cle": cle, "nom": nom, "n": 0, "famille": cle.split("-")[0]})
            g["n"] += 1
    r = compte.reglages(c)
    publication = produits_ebay.etat_publication()
    coches = set(x for x in request.args.get("coches", "").split(",") if x)
    en_ligne = []
    for pr in c.execute(produits.SQL_PRODUIT + " WHERE a.statut = 'publiee' AND a.annonce_id IS NOT NULL"
                        " ORDER BY a.publie_le DESC LIMIT ?", (produits_ebay.MAX_LOT,)).fetchall():
        a = produits_ebay.brouillon(c, pr)
        liste, _ = photos_mod.pour_produit(c, pr)
        en_ligne.append({"pr": pr, "a": a, "photo": liste[0]["id"] if liste else None,
                         "sku": produits_ebay.sku_de(c, pr)})
    return render_template("ebay_revue.html", revue=revue, filtre=filtre, en_ligne=en_ligne, ETATS=compte.ETATS, etat_ebay=compte.etat(c),
                           manque=annonces.reglages_manquants(r), publication=publication,
                           env=r["ebay_environnement"], url_annonce=annonces.url_annonce,
                           groupes=sorted(groupes.values(), key=lambda g: (g["famille"], -g["n"])), coches=coches,
                           actions=produits_ebay.ACTIONS_GROUPEES,
                           pretes=sum(1 for x in revue if not x["problemes"]))


@bp.route("/api/ebay/publication")
def api_ebay_publication():
    return jsonify(produits_ebay.etat_publication())


@bp.route("/ebay/quantites", methods=["POST"])
def ebay_quantites():
    c = conn()
    try:
        r = produits_ebay.corriger_quantites(c, operateur())
        c.commit()
        flash(f"{r['maj']} quantité(s) mise(s) à jour sur eBay.", "ok" if not r["erreurs"] else "info")
        for e in r["erreurs"][:10]:
            flash(e, "erreur")
    except (ErreurEbay, ErreurMetier) as exc:
        c.rollback()
        flash(str(exc), "erreur")
    return redirect(retour_sur(url_for("stock.ebay_annonces", onglet="en_ligne")))


def _produit_ou_404(code):
    pr = produits.produit_par_code(conn(), code)
    if not pr:
        abort(404)
    return pr


@bp.route("/produits/<code>/ebay", methods=["GET", "POST"])
def produit_ebay(code):
    pr = _produit_ou_404(code)
    c = conn()
    if request.method == "POST":
        action = request.form.get("action", "enregistrer")
        if action in ("retirer", "quantite"):
            try:
                if action == "retirer":
                    produits_ebay.retirer(c, operateur(), pr)
                    message = "Annonce retirée d'eBay."
                else:
                    res = produits_ebay.corriger_quantites(c, operateur())
                    message = f"Quantité envoyée à eBay ({res['maj']} annonce(s) mise(s) à jour)."
                    for e in res["erreurs"]:
                        flash(e, "erreur")
                c.commit()
                flash(message, "ok")
            except (ErreurEbay, ErreurMetier) as exc:
                c.rollback()
                flash(str(exc), "erreur")
            return redirect(url_for("stock.produit_ebay", code=pr["code"]))
        f = request.form
        donnees = {
            "titre": f.get("titre"), "description": f.get("description"), "prix": f.get("prix"),
            "etat": f.get("etat"), "categorie_id": f.get("categorie_id"), "categorie_nom": f.get("categorie_nom"),
            "aspects": annonces.lire_aspects_formulaire(f.getlist("aspect_nom"), f.getlist("aspect_valeur")),
        }
        if "sku" in f:
            donnees["sku"] = f.get("sku")
        _, erreur = ecrire(lambda cx: produits_ebay.enregistrer(cx, operateur(), pr, donnees),
                           None if action == "publier" else "Annonce enregistrée.")
        if not erreur and action == "publier":
            try:
                resultat = produits_ebay.publier(c, operateur(), produits.produit_par_code(c, pr["code"]), dossier_photos())
                c.commit()
                flash(("Annonce mise à jour sur eBay" if resultat["deja"] else "Produit en vente sur eBay")
                      + f" — n° {resultat['annonce_id']}.", "ok")
            except (ErreurEbay, ErreurMetier) as exc:
                c.rollback()
                flash(str(exc), "erreur")
        return redirect(url_for("stock.produit_ebay", code=pr["code"]))
    r = compte.reglages(c)
    a = produits_ebay.brouillon(c, pr)
    liste, provenance = photos_mod.pour_produit(c, pr)
    return render_template(
        "produit_ebay.html", produit=pr, voisines=_voisins_filtre(c, pr), a=a, r=r, etat_ebay=compte.etat(c), ETATS=compte.ETATS,
        sku_auto=poste.sku(c, pr["code"]),
        LIBELLE_ETAT=compte.LIBELLE_ETAT, photos=liste, provenance=provenance,
        captures=photos_mod.captures(liste, dossier_photos()),
        prix_memoire=produits_ebay.prix_deja_utilise(c, pr), problemes=produits_ebay.problemes(a, pr, len(liste)),
        manque=annonces.reglages_manquants(r), caracteristiques=produits.caracteristiques(c, pr),
        url_ebay=annonces.url_annonce(a["annonce_id"], r["ebay_environnement"]) if a.get("annonce_id") else None,
    )


@bp.route("/ebay/annonces/<item_id>/relier", methods=["POST"])
def ebay_annonce_relier(item_id):
    ecrire(lambda c: synchro.relier_annonce(c, operateur(), item_id, request.form.get("code", "")),
           f"Annonce {item_id} reliée à la pièce {request.form.get('code', '').strip().upper()}.")
    return redirect(retour_sur(url_for("stock.ebay_annonces", onglet="sur_ebay")))


# --------------------------------------------------------------------------
# Ventes
# --------------------------------------------------------------------------

ONGLETS_VENTES = {
    # À expédier : payée, pas envoyée, pas annulée ni remboursée, et récente (eBay impose l'envoi sous quelques jours).
    "a_expedier": ("À expédier", "v.statut_envoi = 'a_expedier' AND v.annulee = 0"
                                 " AND COALESCE(v.statut_paiement, 'PAID') IN ('PAID', 'PARTIALLY_REFUNDED')"
                                 " AND v.vendue_le >= datetime('now', 'localtime', '-21 days')"),
    "a_verifier": ("À vérifier", "(v.piece_id IS NULL AND v.produit_id IS NULL AND v.annulee = 0 AND v.statut_envoi = 'a_expedier'"
                                 " AND v.vendue_le >= datetime('now', 'localtime', '-21 days'))"
                                 " OR (v.annulee = 1 AND v.sortie_auto = 1 AND p.statut = 'vendue')"),
    "toutes": ("Toutes", "1 = 1"),
}


@bp.route("/ventes")
def ventes():
    onglet = request.args.get("onglet", "a_expedier")
    if onglet not in ONGLETS_VENTES:
        onglet = "a_expedier"
    c = conn()
    base = (" FROM ebay_ventes v LEFT JOIN pieces p ON p.id = v.piece_id LEFT JOIN ebay_annonces e ON e.item_id = v.item_id"
            " LEFT JOIN produits pr ON pr.id = v.produit_id")
    comptes = {k: c.execute("SELECT COUNT(*)" + base + " WHERE " + cond).fetchone()[0]
               for k, (_, cond) in ONGLETS_VENTES.items()}
    lignes = c.execute(
        "SELECT v.*, p.code AS piece_code, p.statut AS piece_statut, e.photo, e.url, pr.code AS produit_code,"
        " (SELECT id FROM photos ph WHERE ph.piece_id = v.piece_id ORDER BY ordre, id LIMIT 1) AS photo_id"
        + base + " WHERE " + ONGLETS_VENTES[onglet][1] + " ORDER BY v.vendue_le DESC LIMIT 500"
    ).fetchall()
    reservations = {(v["commande_id"], v["ligne_id"]): produits_ebay.pieces_de_vente(c, v["commande_id"], v["ligne_id"])
                    for v in lignes if v["produit_id"]}
    synchro.marquer_vues(c)
    c.commit()
    r = compte.reglages(c)
    from . import envoi
    return render_template("ventes.html", onglet=onglet, onglets=ONGLETS_VENTES, comptes=comptes, lignes=lignes,
                           reservations=reservations, controlees=envoi.ventes_controlees(c),
                           etat_ebay=compte.etat(c), synchro=synchro.etat(c), env=r["ebay_environnement"])


@bp.route("/ventes/<commande_id>/<ligne_id>/relier", methods=["POST"])
def vente_relier(commande_id, ligne_id):
    code = request.form.get("code", "").strip().upper()
    ecrire(lambda c: synchro.relier_vente(c, operateur(), commande_id, ligne_id, code),
           f"Vente reliée à {code} : la pièce est sortie du stock.")
    return redirect(retour_sur(url_for("stock.ventes")))


@bp.route("/ventes/<commande_id>/<ligne_id>/controle", methods=["GET", "POST"])
def vente_controle(commande_id, ligne_id):
    """Contrôle d'envoi : je scanne la pièce en faisant le colis, le logiciel dit OK ou NON (et le garde)."""
    from . import envoi
    c = conn()
    v = envoi.vente(c, commande_id, ligne_id)
    if not v:
        abort(404)
    resultat = None
    if request.method == "POST":
        resultat, _ = ecrire(lambda cx: envoi.controler(cx, operateur(), commande_id, ligne_id, request.form.get("code", "")))
        v = envoi.vente(c, commande_id, ligne_id)
    return render_template("vente_controle.html", v=v, attendu=envoi.attendu(c, v), resultat=resultat,
                           controles=envoi.controles(c, commande_id, ligne_id))


@bp.route("/ventes/<commande_id>/<ligne_id>/remettre", methods=["POST"])
def vente_remettre(commande_id, ligne_id):
    ecrire(lambda c: synchro.remettre_apres_annulation(c, operateur(), commande_id, ligne_id),
           lambda code: f"{code} remise en stock : rangez-la dans un bac.")
    return redirect(retour_sur(url_for("stock.ventes", onglet="a_verifier")))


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
        "piece_ebay.html", piece=p, voisines=atelier_mod.voisines(c, p), a=a, r=r, etat_ebay=compte.etat(c), ETATS=compte.ETATS,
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
    pr = _produit_ou_404(request.args["produit"]) if request.args.get("produit") else None
    p = pr or _piece_ou_404(request.args.get("piece", ""))
    categorie = request.args.get("categorie", "").strip()
    deja = produits_ebay.brouillon(c, pr) if pr else annonces.brouillon(c, p)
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
    if pr:
        remplis = produits_ebay.remplir_aspects(definitions, pr, deja_aspects, memo_aspects)
    else:
        remplis = annonces.remplir_aspects(definitions, p, deja_aspects, memo_aspects)
    return jsonify({
        "ok": ok, "message": message, "aspects": remplis,
        "etats": [compte.ETAT_PAR_ID[i] for i in etats if i in compte.ETAT_PAR_ID],
    })


# --------------------------------------------------------------------------
# Copier des annonces par leurs liens vers le compte connecté
# --------------------------------------------------------------------------

def _dossier_donnees() -> Path:
    return Path(current_app.config["DOSSIER_DONNEES"])


@bp.route("/ebay/copier", methods=["GET", "POST"])
def ebay_copier():
    try:
        return _ebay_copier()
    except ErreurEbay as exc:
        conn().rollback()
        flash(str(exc), "erreur")
        return redirect(url_for("stock.ebay_copier"))


def _ebay_copier():
    from .ebay import copie
    dossier = _dossier_donnees()
    if request.method == "POST":
        action = request.form.get("action", "")
        c = conn()
        r = compte.reglages(c)
        if action == "lire":
            destination = request.form.get("destination")
            destination = destination if destination in ("autre", "fichier") else "principal"
            if destination == "autre":
                pret, nom = compte.destination_connectee(r), r.get("ebay_dest_utilisateur") or ""
            elif destination == "fichier":
                pret, nom = compte.connecte(r) or compte.destination_connectee(r), "fichier pour un autre compte"
            else:
                pret, nom = compte.connecte(r), r.get("ebay_utilisateur") or ""
            if copie.en_cours():
                flash("Un travail est déjà en cours : attendez qu'il se termine.", "erreur")
            elif not pret:
                flash("Connectez d'abord le compte eBay qui doit recevoir les annonces"
                      + (" (bloc « Autre compte » ci-dessous)." if destination == "autre" else " (Paramètres → eBay)."),
                      "erreur")
            elif not copie.lancer_lecture(current_app.config["CHEMIN_DB"], dossier, request.form.get("liens", ""),
                                          destination, nom):
                flash("Collez au moins un lien eBay ou un numéro d'annonce.", "erreur")
        elif action in ("enregistrer", "verifier", "publier"):
            copie.appliquer_formulaire(dossier, request.form)
            if action != "enregistrer":
                if not copie.lancer_envoi(current_app.config["CHEMIN_DB"], dossier, action == "verifier", operateur()):
                    flash("Impossible de lancer : un travail est déjà en cours.", "erreur")
            else:
                flash("Modifications enregistrées.", "ok")
        elif action == "arreter":
            copie.arreter()
            copie.attendre(20)
        elif action == "retirer_faites":
            n = copie.retirer_faites(dossier)
            flash(f"{n} annonce(s) déjà copiée(s) retirée(s) du lot." if n else "Rien à retirer.", "ok")
        elif action == "oublier_historique":
            copie.oublier_historique(dossier)
            flash("Mémoire des annonces déjà copiées effacée.", "ok")
        elif action == "exporter":
            if not copie.lancer_export(dossier, request.form):
                flash("Impossible de lancer : un travail est déjà en cours.", "erreur")
        elif action == "oublier":
            if not copie.oublier(dossier):
                flash("Attendez la fin du travail en cours.", "erreur")
        elif action == "lien_destination":
            try:
                session_lien = compte.url_consentement(c)
                return redirect(url_for("stock.ebay_copier", lien=session_lien) + "#autre-compte")
            except ErreurEbay as exc:
                flash(str(exc), "erreur")
        elif action == "connecter_destination":
            def connecter(cx):
                pseudo = compte.connecter_destination(cx, request.form.get("adresse", ""))
                try:
                    compte.actualiser_destination(cx)
                except ErreurEbay:
                    pass
                return pseudo
            ecrire(connecter, lambda pseudo: f"Autre compte connecté : {pseudo or 'OK'}.")
        elif action == "actualiser_destination":
            ecrire(lambda cx: compte.actualiser_destination(cx), "Conditions de vente de l'autre compte relues.")
        elif action == "adresse_destination":
            ecrire(lambda cx: compte.enregistrer(cx, {"ebay_dest_code_postal": request.form.get("code_postal", ""),
                                                      "ebay_dest_ville": request.form.get("ville", "")}),
                   "Lieu d'expédition enregistré.")
        elif action == "deconnecter_destination":
            ecrire(lambda cx: compte.deconnecter_destination(cx), "Autre compte déconnecté de ce logiciel.")
        return redirect(url_for("stock.ebay_copier"))
    c = conn()
    r = compte.reglages(c)
    lot = copie.lire_lot(dossier)
    if lot and lot.get("etat") in ("lecture", "verification", "publication", "export") and not copie.en_cours():
        lot["etat"] = "pret"          # logiciel redémarré pendant un travail : on reprend la main
        copie.ecrire_lot(dossier, lot)
    if lot and lot.get("etat") == "export" and not copie.en_cours():
        lot["etat"] = "pret"
        copie.ecrire_lot(dossier, lot)
    destination = (lot or {}).get("destination") or "principal"
    choix = (lot or {}).get("politiques") or {}
    if destination == "autre":
        politiques_choisies = {k: choix.get(k) or "" for k in ("livraison", "retour", "paiement")}
    else:
        politiques_choisies = {k: choix.get(k) or r[f"ebay_politique_{k}"] for k in ("livraison", "retour", "paiement")}
    lien = request.args.get("lien", "")
    if not lien.startswith(("https://auth.ebay.com/", "https://auth.sandbox.ebay.com/")):
        lien = ""
    return render_template(
        "ebay_copier.html", lot=lot, resume=copie.resume(lot), etat_ebay=compte.etat(c),
        politiques=copie.politiques_disponibles(c, destination), choix=politiques_choisies,
        raison=copie.raison_bloquante, destination=destination,
        compte_nom=(lot or {}).get("compte_nom") or r.get("ebay_utilisateur") or "",
        principal=r.get("ebay_utilisateur") or "", principal_connecte=compte.connecte(r),
        autre=r.get("ebay_dest_utilisateur") or "", autre_connecte=compte.destination_connectee(r),
        autre_cp=r.get("ebay_dest_code_postal") or "", autre_ville=r.get("ebay_dest_ville") or "",
        autre_politiques=compte.json_cache(r, "ebay_dest_politiques_cache", {}), lien_connexion=lien,
        nb_historique=len(copie.historique(dossier)))


@bp.route("/ebay/copier/fichier/<nom>")
def ebay_copier_fichier(nom):
    from .ebay import copie
    if not re.fullmatch(r"snowolf-annonces-[0-9-]+\.zip", nom):
        abort(404)
    return send_from_directory(copie.dossier_exports(_dossier_donnees()), nom, as_attachment=True)


@bp.route("/ebay/corrections", methods=["GET", "POST"])
def ebay_corrections():
    """Corrections d'annonces faites par Wolfy : avant → après, et retour en arrière."""
    from .ebay import corrections
    if request.method == "POST":
        try:
            r = corrections.annuler(conn(), _dossier_donnees(), request.form.get("operation", ""))
            flash(f"{r['remises']} annonce(s) remises comme avant."
                  + (f" {len(r['erreurs'])} erreur(s) : " + " ; ".join(e['item_id'] + " " + e.get('message', '')
                                                                    for e in r['erreurs']) if r['erreurs'] else ""),
                  "ok" if not r["erreurs"] else "erreur")
        except ErreurMetier as exc:
            flash(str(exc), "erreur")
        return redirect(url_for("stock.ebay_corrections"))
    return render_template("ebay_corrections.html", operations=corrections.lister(_dossier_donnees()))


@bp.route("/ebay/sauvegarde", methods=["GET", "POST"])
def ebay_sauvegarde():
    """Sauvegarde complète des annonces eBay sur le PC (lecture seule chez eBay)."""
    from .ebay import archive
    donnees = _dossier_donnees()
    if request.method == "POST":
        action = request.form.get("action", "")
        r = archive.racine(donnees)
        if action in ("lancer", "complet"):
            if not compte.connecte(compte.reglages(conn())):
                flash("Connectez d'abord votre compte eBay (Paramètres → eBay).", "erreur")
            elif not archive.lancer(current_app.config["CHEMIN_DB"], donnees, complet=action == "complet"):
                flash("Une sauvegarde est déjà en cours.", "erreur")
        elif action == "exporter":
            if not archive.lire_index(r):
                flash("Rien à mettre dans le fichier : faites d'abord une sauvegarde.", "erreur")
            elif not archive.lancer_export(donnees):
                flash("Un travail est déjà en cours : attendez qu'il se termine.", "erreur")
        elif action == "arreter":
            archive.arreter()
        elif action == "reglages":
            archive.enregistrer_reglages(r, request.form)
            flash("Réglages enregistrés.", "ok")
        elif action == "ouvrir":
            try:
                os.startfile(str(r))  # noqa: S606 - dossier de la sauvegarde, sur ce PC
            except (AttributeError, OSError):
                flash(f"Dossier de la sauvegarde : {r}", "info")
        elif action == "remettre":
            from .ebay import copie
            numeros = [n for n in request.form.getlist("numeros") if n.isdigit()]
            if copie.en_cours():
                flash("La copie d'annonces est occupée : attendez qu'elle se termine.", "erreur")
            elif not numeros:
                flash("Cochez les annonces à remettre en ligne.", "erreur")
            else:
                n = archive.preparer_remise_en_ligne(conn(), donnees, numeros)
                flash(f"{n} annonce(s) prêtes dans « Copier des annonces » : vérifiez, puis « Vérifier » et « Publier ».",
                      "ok")
                return redirect(url_for("stock.ebay_copier"))
        return redirect(url_for("stock.ebay_sauvegarde", q=request.args.get("q", ""), filtre=request.args.get("filtre", "")))
    q, filtre = request.args.get("q", "").strip(), request.args.get("filtre", "")
    return render_template("ebay_sauvegarde.html", s=archive.resume(donnees, q, filtre), q=q, filtre=filtre,
                           connecte=compte.connecte(compte.reglages(conn())))


@bp.route("/ebay/sauvegarde/annonce/<item_id>")
def ebay_sauvegarde_annonce(item_id):
    from .ebay import archive
    a = archive.lire_annonce(archive.racine(_dossier_donnees()), item_id)
    if a is None:
        abort(404)
    entree = archive.lire_index(archive.racine(_dossier_donnees())).get(item_id, {})
    return render_template("ebay_sauvegarde_annonce.html", a=a, e=entree)


@bp.route("/ebay/sauvegarde/photo/<item_id>/<nom>")
def ebay_sauvegarde_photo(item_id, nom):
    from .ebay import archive
    if not re.fullmatch(r"\d{2}\.(jpg|png|webp|gif)", nom):
        abort(404)
    try:
        d = archive.dossier_annonce(archive.racine(_dossier_donnees()), item_id) / "photos"
    except ValueError:
        abort(404)
    return send_from_directory(d, nom, max_age=86400)


@bp.route("/ebay/sauvegarde/description/<item_id>")
def ebay_sauvegarde_description(item_id):
    from .ebay import archive
    try:
        d = archive.dossier_annonce(archive.racine(_dossier_donnees()), item_id)
    except ValueError:
        abort(404)
    if not (d / "description.html").is_file():
        abort(404)
    rep = send_from_directory(d, "description.html")
    rep.headers["Content-Security-Policy"] = "default-src 'none'; img-src * data:; style-src 'unsafe-inline'"
    return rep


@bp.route("/ebay/sauvegarde/fichier/<nom>")
def ebay_sauvegarde_fichier(nom):
    from .ebay import archive
    chemin = archive.chemin_export(_dossier_donnees(), nom)
    if chemin is None:
        abort(404)
    return send_from_directory(chemin.parent, chemin.name, as_attachment=True)


@bp.route("/ebay/sauvegarde/inventaire.csv")
def ebay_sauvegarde_inventaire():
    from .ebay import archive
    return Response(archive.inventaire_csv(archive.racine(_dossier_donnees())).encode("utf-8"),
                    mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=annonces-ebay-{datetime.now():%Y%m%d}.csv"})


@bp.route("/ebay/concurrence")
def ebay_concurrence():
    from .ebay import classement, concurrence
    c = conn()
    q, annonce = request.args.get("q", "").strip(), request.args.get("annonce", "").strip()
    analyse = request.args.get("analyse") == "1"
    resultat = bilan = erreur = None
    try:
        if annonce:
            resultat = concurrence.comparer_annonce(c, annonce, q or None)
        elif q:
            prix = request.args.get("prix", "").replace(",", ".").strip()
            resultat = concurrence.comparer(c, q, float(prix) if prix else None)
        elif analyse:
            bilan = concurrence.analyser(c, request.args.get("marque", ""), request.args.get("type", ""),
                                         request.args.get("appareil", ""), request.args.get("mots", ""),
                                         int(request.args.get("maximum") or 20))
    except (ErreurEbay, ValueError) as exc:
        erreur = str(exc)
    return render_template("ebay_concurrence.html", resultat=resultat, bilan=bilan, erreur=erreur, q=q,
                           annonce=annonce, args=request.args, connecte=compte.connecte(compte.reglages(c)),
                           marques=[m[0] for m in classement.MARQUES], types=[t[0] for t in classement.TYPES],
                           fiable=concurrence.fiable)
