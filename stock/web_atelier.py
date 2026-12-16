"""Pages de l'atelier : réception des palettes, fournisseurs et lots, MacBook, diagnostic,
démontage (un Mac ou en masse), produits récupérés, pièces, bacs et base de données Apple."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from flask import (abort, current_app, flash, jsonify, redirect, render_template, request, send_from_directory, url_for)
from werkzeug.utils import secure_filename

from . import apple, atelier, photos, produits, reception, services
from .services import ErreurMetier
from .web import _imprimer, bp, conn, ecrire, operateur, retour_sur


def _ou_404(valeur):
    if not valeur:
        abort(404)
    return valeur


def _dossier_photos() -> Path:
    dossier = Path(current_app.config["DOSSIER_DONNEES"]) / "photos"
    dossier.mkdir(parents=True, exist_ok=True)
    return dossier


def recevoir_photos(prefixe: str, journal_objet: str | None = None, **cible):
    """Enregistre les photos envoyées (déjà réduites en JPEG par le navigateur) pour la cible donnée."""
    fichiers = [f for f in request.files.getlist("photos") if f and f.filename]
    c = conn()
    enregistrees, refusees = 0, 0
    for i, fichier in enumerate(fichiers, 1):
        contenu = fichier.read(photos.TAILLE_MAX + 1)
        if not photos.jpeg_valide(contenu):
            refusees += 1
            continue
        nom = photos.nom_fichier(prefixe, i)
        (_dossier_photos() / nom).write_bytes(contenu)
        photos.ajouter(c, nom, legende=request.form.get("legende") or None, **cible)
        enregistrees += 1
    if enregistrees and journal_objet:
        services.journaliser(c, operateur(), journal_objet, "Photos ajoutées", f"{enregistrees} photo(s)")
    c.commit()
    message = f"{enregistrees} photo(s) ajoutée(s)."
    if refusees:
        message += f" {refusees} fichier(s) refusé(s) : photos JPEG de moins de 15 Mo seulement."
    if request.accept_mimetypes.best == "application/json" or request.headers.get("X-Requested-With"):
        return jsonify({"ok": enregistrees > 0, "message": message}), (200 if enregistrees else 400)
    flash(message, "ok" if enregistrees else "erreur")
    return redirect(retour_sur(request.referrer or url_for("stock.accueil")))


# --------------------------------------------------------------------------
# Réception des palettes et imports
# --------------------------------------------------------------------------

def _enregistrer_fichiers(lot, fichiers):
    dossier = Path(current_app.config["DOSSIER_DOCUMENTS"])
    dossier.mkdir(parents=True, exist_ok=True)
    for fichier in fichiers:
        if not fichier or not fichier.filename:
            continue
        nom = f"{lot['code']}_{datetime.now():%Y%m%d%H%M%S%f}_{secure_filename(fichier.filename) or 'document'}"
        fichier.save(dossier / nom)
        ecrire(lambda c, n=nom, o=fichier.filename: services.ajouter_document(c, operateur(), lot, o, n),
               f"Document « {fichier.filename} » joint au lot.")


def _lire_source(c) -> tuple[list[dict], str]:
    """Lignes lues dans le texte collé et/ou le fichier envoyé (liste fournisseur, facture…)."""
    lignes, sources = [], []
    texte = request.form.get("texte", "")
    if texte.strip():
        lignes += reception.lire_texte(c, texte)
        sources.append("saisie")
    fichier = request.files.get("liste")
    if fichier and fichier.filename:
        lignes += reception.lire_fichier(c, fichier.filename, fichier.read(20 * 1024 * 1024))
        sources.append(fichier.filename)
    return lignes, " + ".join(sources)


@bp.route("/reception", methods=["GET", "POST"], endpoint="reception")
def reception_page():
    c = conn()
    if request.method == "POST":
        f = request.form
        lot_code = f.get("lot", "").strip().upper()
        try:
            lignes, source = _lire_source(c)
        except ErreurMetier as exc:
            flash(str(exc), "erreur")
            return redirect(url_for("stock.reception", lot=lot_code or None))
        if lot_code:
            lot = services.lot_par_code(c, lot_code)
            if not lot:
                flash("Lot introuvable.", "erreur")
                return redirect(url_for("stock.reception"))
        else:
            code, erreur = ecrire(lambda c: services.creer_lot(
                c, operateur(), f.get("fournisseur"), f.get("date_reception"), f.get("quantite"), f.get("reference"),
                f.get("notes"), f.get("prix_achat")), lambda code: f"Palette {code} enregistrée.")
            if erreur:
                return redirect(url_for("stock.reception"))
            lot = services.lot_par_code(c, code)
            _enregistrer_fichiers(lot, request.files.getlist("documents"))
        if not lignes:
            if not lot_code:
                flash("Ajoutez maintenant les Mac de la palette : collez la liste ou importez le fichier du fournisseur.", "attention")
            else:
                flash("Rien à importer : collez une liste ou choisissez un fichier.", "erreur")
            return redirect(url_for("stock.lot", code=lot["code"]))
        import_id, erreur = ecrire(lambda c: reception.creer_import(c, lot, source, lignes))
        if erreur:
            return redirect(url_for("stock.lot", code=lot["code"]))
        return redirect(url_for("stock.import_apercu", import_id=import_id))
    lot_choisi = services.lot_par_code(c, request.args.get("lot", "").upper()) if request.args.get("lot") else None
    return render_template(
        "reception.html", lot_choisi=lot_choisi, aujourdhui=datetime.now().strftime("%Y-%m-%d"),
        fournisseurs=services.fournisseurs(c),
        lots_recents=services.lots(c)[:8],
        imports=c.execute("SELECT i.*, l.code AS lot_code, l.fournisseur FROM imports i JOIN lots l ON l.id = i.lot_id"
                          " WHERE i.statut = 'a_valider' ORDER BY i.id DESC").fetchall(),
        references=apple.references(c),
    )



def _lignes_du_formulaire(lignes: list[dict]) -> list[dict]:
    """Corrections faites dans le tableau d'aperçu (référence, couleur, quantité, n° de série, année, ignorer)."""
    f = request.form
    for i, x in enumerate(lignes):
        if f"reference_{i}" not in f:
            continue
        x["reference"] = (f.get(f"reference_{i}") or "").strip().upper().replace(" ", "") or None
        x["couleur"] = f.get(f"couleur_{i}") or None
        x["numero_serie"] = (f.get(f"serie_{i}") or "").strip().upper() or None
        annee = (f.get(f"annee_{i}") or "").strip()
        x["annee"] = int(annee) if annee.isdigit() else None
        quantite = (f.get(f"quantite_{i}") or "").strip()
        x["quantite"] = int(quantite) if quantite.isdigit() else 0
        x["ignoree"] = f.get(f"ignorer_{i}") == "1"
        modele_id = f.get(f"modele_{i}") or ""
        x["modele_id"] = int(modele_id) if modele_id.isdigit() else None
    if f.get("ajout"):
        x = reception.lire_ligne(conn(), f.get("ajout"), len(lignes) + 1)
        if x:
            lignes.append(x)
    return lignes


@bp.route("/reception/import/<int:import_id>", methods=["GET", "POST"])
def import_apercu(import_id):
    c = conn()
    imp, lignes = reception.lire_import(c, import_id)
    _ou_404(imp)
    lot = c.execute("SELECT * FROM lots WHERE id = ?", (imp["lot_id"],)).fetchone()
    if request.method == "POST":
        action = request.form.get("action", "verifier")
        if action == "annuler":
            ecrire(lambda c: reception.annuler_import(c, import_id), "Import abandonné : aucun Mac créé.")
            return redirect(url_for("stock.lot", code=lot["code"]))
        lignes = _lignes_du_formulaire(lignes)
        if action == "valider":
            codes, erreur = ecrire(lambda c: reception.valider_import(c, operateur(), lot, import_id, lignes),
                                   lambda codes: f"{len(codes)} Mac créés dans {lot['code']}. Étape suivante : le diagnostic.")
            if not erreur:
                if request.form.get("imprimer") == "1" and codes:
                    return _imprimer(codes, url_for("stock.lot", code=lot["code"]))
                return redirect(url_for("stock.lot", code=lot["code"]))
            ecrire(lambda c: reception.mettre_a_jour_import(c, import_id, lignes))
        else:
            ecrire(lambda c: reception.mettre_a_jour_import(c, import_id, lignes), "Lignes vérifiées à nouveau.")
        return redirect(url_for("stock.import_apercu", import_id=import_id))
    return render_template(
        "import.html", imp=imp, lot=lot, lignes=lignes, resume=reception.resume(lignes),
        modeles=apple.modeles_par_reference(c), toutes_couleurs=[r["couleur"] for r in apple.toutes_couleurs(c)],
    )


# --------------------------------------------------------------------------
# Fournisseurs et lots
# --------------------------------------------------------------------------

@bp.route("/lots")
def lots():
    c = conn()
    return render_template("lots.html", lots=services.lots(c), fournisseurs=services.fournisseurs(c))


@bp.route("/fournisseurs/<int:fid>", methods=["GET", "POST"])
def fournisseur(fid):
    c = conn()
    fo = _ou_404(services.fournisseur(c, fid))
    if request.method == "POST":
        f = request.form
        ecrire(lambda c: services.modifier_fournisseur(c, operateur(), fid, f.get("nom"), f.get("contact"),
                                                       f.get("telephone"), f.get("email"), f.get("notes")),
               "Fournisseur enregistré.")
        return redirect(url_for("stock.fournisseur", fid=fid))
    lots_ = [lot for lot in services.lots(c) if lot["fournisseur_id"] == fid]
    bilan = c.execute(
        "SELECT COUNT(*) AS pieces, SUM(CASE WHEN p.statut = 'vendue' THEN 1 ELSE 0 END) AS vendues,"
        " SUM(CASE WHEN p.statut = 'en_stock' THEN 1 ELSE 0 END) AS en_stock"
        " FROM pieces p JOIN macs m ON m.id = p.mac_id JOIN lots l ON l.id = m.lot_id"
        " WHERE l.fournisseur_id = ? AND p.statut != 'rebut'", (fid,)).fetchone()
    ventes = c.execute(
        "SELECT SUM(CAST(v.montant AS REAL)) FROM ebay_ventes v JOIN pieces p ON p.id = v.piece_id JOIN macs m ON m.id = p.mac_id"
        " JOIN lots l ON l.id = m.lot_id WHERE l.fournisseur_id = ? AND v.annulee = 0", (fid,)).fetchone()[0]
    return render_template("fournisseur.html", f=fo, lots=lots_, bilan=bilan, ventes=ventes,
                           achats=sum(x["prix_achat"] or 0 for x in lots_))


@bp.route("/lots/<code>", methods=["GET", "POST"])
def lot(code):
    c = conn()
    lot_ = _ou_404(services.lot_par_code(c, code.upper()))
    if request.method == "POST":
        f = request.form
        ecrire(lambda c: services.modifier_lot(c, operateur(), lot_, f.get("fournisseur"), f.get("date_reception"),
                                               f.get("quantite"), f.get("reference"), f.get("notes"), f.get("prix_achat")),
               "Lot enregistré.")
        return redirect(url_for("stock.lot", code=lot_["code"]))
    macs = c.execute(
        "SELECT m.*, (SELECT COUNT(*) FROM pieces p WHERE p.mac_id = m.id AND p.statut != 'rebut') AS nb_pieces,"
        " (SELECT COUNT(*) FROM diagnostics d WHERE d.mac_id = m.id AND d.etat = 'defectueux') AS nb_defauts"
        " FROM macs m WHERE m.lot_id = ? ORDER BY m.id", (lot_["id"],)).fetchall()
    par_reference = c.execute(
        "SELECT COALESCE(reference, 'Sans référence') AS reference, couleur, COUNT(*) AS n FROM macs WHERE lot_id = ?"
        " GROUP BY reference, couleur ORDER BY n DESC", (lot_["id"],)).fetchall()
    detail = next((x for x in services.lots(c) if x["id"] == lot_["id"]), None)
    return render_template(
        "lot.html", lot=lot_, detail=detail, macs=macs, par_reference=par_reference,
        documents=c.execute("SELECT * FROM documents WHERE lot_id = ? ORDER BY id", (lot_["id"],)).fetchall(),
        imports=c.execute("SELECT * FROM imports WHERE lot_id = ? ORDER BY id DESC", (lot_["id"],)).fetchall(),
        historique=services.historique(c, lot_["code"], 50), fournisseurs=services.fournisseurs(c),
    )


@bp.route("/lots/<code>/documents", methods=["POST"])
def lot_documents(code):
    lot_ = _ou_404(services.lot_par_code(conn(), code.upper()))
    _enregistrer_fichiers(lot_, request.files.getlist("documents"))
    return redirect(url_for("stock.lot", code=lot_["code"]))


@bp.route("/documents/<int:doc_id>")
def document(doc_id):
    d = _ou_404(conn().execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone())
    return send_from_directory(current_app.config["DOSSIER_DOCUMENTS"], d["fichier"], download_name=d["nom_origine"])


# --------------------------------------------------------------------------
# MacBook
# --------------------------------------------------------------------------

SQL_MACS = (
    "SELECT m.*, l.code AS lot_code, l.fournisseur, p.nom AS processeur_nom, p.frequence_ghz,"
    " (SELECT COUNT(*) FROM pieces x WHERE x.mac_id = m.id AND x.statut != 'rebut') AS nb_pieces,"
    " (SELECT COUNT(*) FROM pieces x WHERE x.mac_id = m.id AND x.statut = 'en_stock') AS nb_vente,"
    " (SELECT COUNT(*) FROM diagnostics d WHERE d.mac_id = m.id AND d.etat = 'defectueux') AS nb_defauts,"
    " (SELECT GROUP_CONCAT(pt.nom, ', ') FROM diagnostics d JOIN points_diagnostic pt ON pt.id = d.point_id"
    "  WHERE d.mac_id = m.id AND d.etat = 'defectueux') AS defauts"
    " FROM macs m JOIN lots l ON l.id = m.lot_id LEFT JOIN apple_processeurs p ON p.id = m.processeur_id"
)


@bp.route("/macs")
def macs():
    c = conn()
    filtre = {k: request.args.get(k, "").strip() for k in ("q", "reference", "statut", "lot", "couleur")}
    conditions, valeurs = [], []
    if filtre["q"]:
        conditions.append("(m.code LIKE ? OR m.numero_serie LIKE ? OR m.modele LIKE ? OR m.notes LIKE ?)")
        valeurs += [f"%{filtre['q']}%"] * 4
    if filtre["reference"]:
        conditions.append("m.reference = ?")
        valeurs.append(filtre["reference"].upper())
    if filtre["statut"] in services.STATUTS_MAC:
        conditions.append("m.statut = ?")
        valeurs.append(filtre["statut"])
    if filtre["lot"]:
        conditions.append("l.code = ?")
        valeurs.append(filtre["lot"].upper())
    if filtre["couleur"]:
        conditions.append("m.couleur = ?")
        valeurs.append(filtre["couleur"])
    sql = SQL_MACS + (" WHERE " + " AND ".join(conditions) if conditions else "") + " ORDER BY m.id DESC LIMIT 1000"
    return render_template(
        "macs.html", macs=c.execute(sql, valeurs).fetchall(), filtre=filtre,
        references=c.execute("SELECT reference, COUNT(*) AS n FROM macs WHERE reference IS NOT NULL GROUP BY reference"
                             " ORDER BY n DESC").fetchall(),
        lots=services.lots(c), gabarits=atelier.gabarits(c),
        compte_statuts={r[0]: r[1] for r in c.execute("SELECT statut, COUNT(*) FROM macs GROUP BY statut")},
    )


def _mac_ou_404(code):
    return _ou_404(services.mac_par_code(conn(), code.upper()))


def _infos_mac() -> dict:
    """Champs d'identification présents dans le formulaire (modèle, couleur, configuration…)."""
    cles = ("reference", "modele_id", "couleur", "processeur_id", "ram_go", "ssd_go", "clavier", "numero_serie",
            "cycles_batterie", "notes")
    return {k: request.form.get(k) for k in cles if k in request.form}


def _contexte_mac(c, m) -> dict:
    return {
        "modeles": apple.modeles_par_reference(c),
        "references": apple.references(c),
        "modele": apple.modele(c, m["modele_id"]),
        "processeur": apple.processeur(c, m["processeur_id"]),
        "claviers": produits.CLAVIERS,
    }


@bp.route("/macs/<code>", methods=["GET", "POST"])
def mac(code):
    c = conn()
    m = _mac_ou_404(code)
    if request.method == "POST":
        ecrire(lambda c: atelier.mettre_a_jour_mac(c, operateur(), m, _infos_mac()), "Fiche du Mac enregistrée.")
        return redirect(url_for("stock.mac", code=m["code"]))
    pieces = c.execute(services.SQL_PIECE + " WHERE p.mac_id = ? AND p.statut != 'rebut' ORDER BY c.ordre, p.id",
                       (m["id"],)).fetchall()
    return render_template(
        "mac.html", mac=m, points=atelier.points_du_mac(c, m), pieces=pieces,
        photos_mac=photos.du_mac(c, m["id"]), historique=services.historique(c, m["code"], 50), **_contexte_mac(c, m),
    )


@bp.route("/macs/<code>/statut", methods=["POST"])
def mac_statut(code):
    m = _mac_ou_404(code)
    ecrire(lambda c: services.changer_statut_mac(c, operateur(), m, request.form.get("statut")), "Statut modifié.")
    return redirect(url_for("stock.mac", code=m["code"]))


@bp.route("/macs/<code>/photos", methods=["POST"])
def mac_photos(code):
    m = _mac_ou_404(code)
    point = request.args.get("point", "")
    return recevoir_photos(m["code"], m["code"], mac_id=m["id"], point_id=int(point) if point.isdigit() else None)


@bp.route("/api/apple/<reference>")
def api_apple_reference(reference):
    """Modèles possibles d'une référence, avec leurs couleurs et processeurs (listes dépendantes)."""
    reference = reference.strip().upper()
    return jsonify({"reference": reference, "modeles": apple.modeles_par_reference(conn()).get(reference, []),
                    "couleurs": apple.couleurs_de(conn(), reference)})


# --------------------------------------------------------------------------
# Diagnostic
# --------------------------------------------------------------------------

def _file_macs(statut):
    return conn().execute(SQL_MACS + " WHERE m.statut = ? ORDER BY l.id, m.id", (statut,)).fetchall()


@bp.route("/diagnostic")
def diagnostic_liste():
    return render_template("file_macs.html", etape="diagnostic", macs=_file_macs("a_diagnostiquer"),
                           faits=conn().execute(SQL_MACS + " WHERE m.diagnostic_le IS NOT NULL ORDER BY m.diagnostic_le DESC"
                                                " LIMIT 12").fetchall())


@bp.route("/ouvrir-mac")
def ouvrir_mac():
    """Ouvre le Mac scanné (MAC-xxx ou n° de série) à l'étape demandée."""
    etape = request.args.get("etape", "diagnostic")
    saisie = request.args.get("code", "").strip()
    trouve = services.resoudre(conn(), saisie)
    if trouve and trouve["type"] == "mac":
        return redirect(url_for("stock.mac_diagnostic" if etape == "diagnostic" else "stock.mac_demontage", code=trouve["code"]))
    flash(f"{trouve['code']} n'est pas un Mac." if trouve else
          f"Aucun Mac ne correspond à « {saisie} ». Enregistrez-le depuis la réception de sa palette.", "erreur")
    return redirect(url_for("stock.diagnostic_liste" if etape == "diagnostic" else "stock.demontage_liste"))


def _suivant(statut: str, m) -> str | None:
    """Prochain Mac à traiter : d'abord dans la même palette."""
    ligne = conn().execute(
        "SELECT code FROM macs WHERE statut = ? AND id != ? ORDER BY (lot_id = ?) DESC, id LIMIT 1",
        (statut, m["id"], m["lot_id"])).fetchone()
    return ligne["code"] if ligne else None


@bp.route("/macs/<code>/diagnostic", methods=["GET", "POST"])
def mac_diagnostic(code):
    c = conn()
    m = _mac_ou_404(code)
    points = atelier.points_du_mac(c, m)
    if request.method == "POST":
        etats = {pt["id"]: (request.form.get(f"etat_{pt['id']}", "non_teste"), request.form.get(f"commentaire_{pt['id']}"))
                 for pt in points if f"etat_{pt['id']}" in request.form}
        _, erreur = ecrire(lambda cx: atelier.enregistrer_diagnostic(cx, operateur(), m, etats, _infos_mac(),
                                                                       request.form.get("global") or None),
                           f"Diagnostic de {m['code']} enregistré.")
        if not erreur:
            suite = request.form.get("suite")
            if suite == "suivant":
                suivant = _suivant("a_diagnostiquer", m)
                return redirect(url_for("stock.mac_diagnostic", code=suivant) if suivant else url_for("stock.diagnostic_liste"))
            if suite == "demonter":
                return redirect(url_for("stock.mac_demontage", code=m["code"]))
            return redirect(url_for("stock.mac", code=m["code"]))
        return redirect(url_for("stock.mac_diagnostic", code=m["code"]))
    photos_par_point: dict = {}
    for ph in photos.du_mac(c, m["id"]):
        photos_par_point.setdefault(ph["point_id"], []).append(ph)
    return render_template("diagnostic.html", mac=m, points=points, photos_par_point=photos_par_point,
                           suivant=_suivant("a_diagnostiquer", m), **_contexte_mac(c, m))


# --------------------------------------------------------------------------
# Démontage d'un Mac
# --------------------------------------------------------------------------

@bp.route("/demontage")
def demontage_liste():
    c = conn()
    a_demonter = _file_macs("diagnostique")
    groupes: dict = {}
    for m in a_demonter:
        cle = (m["reference"] or "?", m["modele_id"], m["processeur_id"], m["ram_go"], m["ssd_go"])
        groupes.setdefault(cle, []).append(m)
    return render_template(
        "file_macs.html", etape="demontage", macs=a_demonter,
        configurations=sorted(groupes.values(), key=len, reverse=True),
        a_diagnostiquer=_file_macs("a_diagnostiquer"), gabarits=atelier.gabarits(c),
        faits=c.execute(SQL_MACS + " WHERE m.statut = 'demonte' ORDER BY m.demonte_le DESC LIMIT 12").fetchall(),
    )


def _decisions_du_formulaire(plan) -> dict:
    f = request.form
    decisions = {}
    for ligne in plan:
        i = ligne["id"]
        if f"decision_{i}" not in f:
            continue
        decisions[i] = {
            "decision": f.get(f"decision_{i}"), "grade": f.get(f"grade_{i}") or None,
            "origine": f.get(f"origine_{i}") or "inconnue", "quantite": f.get(f"quantite_{i}") or 1,
            "note": f.get(f"note_{i}"), "dommage": f.get(f"dommage_{i}") == "1",
            "dommage_note": f.get(f"dommage_note_{i}"),
        }
    return decisions


@bp.route("/macs/<code>/demontage", methods=["GET", "POST"])
def mac_demontage(code):
    c = conn()
    m = _mac_ou_404(code)
    plan = atelier.plan_demontage(c, m)
    if request.method == "POST":
        decisions = _decisions_du_formulaire(plan)
        resultat, erreur = ecrire(
            lambda cx: atelier.appliquer_demontage(cx, operateur(), m, decisions, request.form.get("preuve_origine")),
            lambda r: f"{m['code']} démonté : {len(r['crees'])} pièce(s) créée(s), dont {r['a_vendre']} à vendre"
                      + (" — étiquettes envoyées à l'imprimante." if r["crees"] else "."))
        if erreur:
            return render_template("demontage.html", mac=m, plan=_plan_avec_formulaire(plan, decisions),
                                   preuve=request.form.get("preuve_origine", ""), **_contexte_demontage(c, m))
        if request.form.get("nom_gabarit"):
            ecrire(lambda cx: atelier.enregistrer_gabarit(cx, request.form.get("nom_gabarit"), m),
                   f"Gabarit « {request.form.get('nom_gabarit')} » enregistré.")
        suite = request.form.get("suite")
        if suite == "masse":
            return redirect(url_for("stock.demontage_masse", source=m["code"], portee=request.form.get("portee", "modele")))
        if suite == "suivant":
            suivant = _suivant("diagnostique", m)
            return redirect(url_for("stock.mac_demontage", code=suivant) if suivant else url_for("stock.demontage_liste"))
        return redirect(url_for("stock.mac", code=m["code"]))
    return render_template("demontage.html", mac=m, plan=plan, preuve="", **_contexte_demontage(c, m))


def _plan_avec_formulaire(plan, decisions):
    """Après une erreur, on réaffiche les choix saisis au lieu de ceux enregistrés."""
    for ligne in plan:
        d = decisions.get(ligne["id"])
        if d:
            ligne.update(decision=d["decision"], grade=d["grade"], origine=d["origine"], quantite=d["quantite"], note=d["note"])
    return plan


def _contexte_demontage(c, m) -> dict:
    return {
        "modele": apple.modele(c, m["modele_id"]),
        "points": atelier.points_du_mac(c, m),
        "cibles": {p: len(atelier.macs_cibles(c, m, p)) for p in ("modele", "config", "lot")},
        "gabarits": atelier.gabarits(c, m["reference"]),
        "suivant": _suivant("diagnostique", m),
    }


@bp.route("/macs/<code>/gabarit", methods=["POST"])
def mac_gabarit(code):
    """Applique un gabarit enregistré au formulaire de démontage de ce Mac (sans valider)."""
    c = conn()
    m = _mac_ou_404(code)
    g = _ou_404(c.execute("SELECT * FROM gabarits WHERE id = ?", (request.form.get("gabarit", "0"),)).fetchone())
    modele_d = json.loads(g["decisions"])
    plan = atelier.plan_demontage(c, m)
    prises: dict = {}
    for ligne in plan:
        d = modele_d.get(ligne["code"])
        if d and not ligne["verrouillee"]:
            decision = d["decision"]
            if ligne["etat"] == "defectueux" and decision in atelier.CREE_PIECE:
                decision = "non_recupere"
            elif ligne["etat"] == "absent" and decision in atelier.CREE_PIECE:
                decision = "absent"
            if decision == "ensemble" and prises.get(ligne["parent"] or "") not in ("vente", "interne"):
                decision = "non_recupere" if ligne["code"] in atelier.FAIBLE_VALEUR else "vente"
            ligne.update(decision=decision, grade=d.get("grade") or ligne["grade"],
                         origine="inconnue" if d.get("origine") == "apple" else (d.get("origine") or "inconnue"))
        prises[ligne["code"]] = ligne["decision"]
    flash(f"Gabarit « {g['nom']} » appliqué au formulaire : vérifiez puis validez. Les pièces défectueuses au "
          "diagnostic restent non récupérées.", "ok")
    return render_template("demontage.html", mac=m, plan=plan, preuve="", **_contexte_demontage(c, m))


@bp.route("/pieces/<code>/detacher", methods=["POST"])
def piece_detacher(code):
    p = _ou_404(services.piece_par_code(conn(), code.upper()))
    ecrire(lambda c: atelier.detacher(c, operateur(), p), f"{p['code']} séparée de son ensemble : elle se vend seule.")
    return redirect(retour_sur(url_for("stock.piece", code=p["code"])))


# --------------------------------------------------------------------------
# Démontage en masse
# --------------------------------------------------------------------------

def _apercu_masse(c, macs, modele_decisions) -> list[dict]:
    """Ce qui se passera sur chaque Mac : exceptions dues au diagnostic, avant de valider."""
    lignes = []
    for m in macs:
        etats = atelier.etat_des_pieces(c, m["id"])
        exceptions = []
        for code, d in modele_decisions.items():
            e = etats.get(code)
            if e and d.get("decision") in atelier.CREE_PIECE and e["etat"] in ("defectueux", "absent"):
                exceptions.append(f"{_nom_categorie(c, code)} {atelier.ETATS[e['etat']].lower()}")
        lignes.append({"mac": m, "exceptions": exceptions, "diagnostique": m["diagnostic_le"] is not None})
    return lignes


def _nom_categorie(c, code):
    r = c.execute("SELECT nom FROM categories WHERE code = ?", (code,)).fetchone()
    return r["nom"] if r else code


@bp.route("/demontage/masse", methods=["GET", "POST"])
def demontage_masse():
    c = conn()
    source = services.mac_par_code(c, (request.values.get("source") or "").upper()) if request.values.get("source") else None
    gabarit = None
    if request.values.get("gabarit", "").isdigit():
        gabarit = c.execute("SELECT * FROM gabarits WHERE id = ?", (int(request.values["gabarit"]),)).fetchone()
    if source:
        modele_decisions = atelier.decisions_du_mac(c, source["id"])
        if not modele_decisions:
            flash(f"{source['code']} n'est pas encore démonté : démontez-le d'abord, il servira de modèle.", "erreur")
            return redirect(url_for("stock.mac_demontage", code=source["code"]))
    elif gabarit:
        modele_decisions = json.loads(gabarit["decisions"])
    else:
        flash("Choisissez un Mac déjà démonté ou un gabarit comme modèle.", "erreur")
        return redirect(url_for("stock.demontage_liste"))

    portee = request.values.get("portee", "modele")
    brut = ",".join(request.values.getlist("macs") + (request.args.getlist("codes") if request.method == "GET" else []))
    selection = list(dict.fromkeys(x.strip().upper() for x in brut.split(",") if x.strip()))
    if selection:
        marques = ",".join("?" * len(selection))
        candidats = c.execute(SQL_MACS + f" WHERE m.code IN ({marques}) ORDER BY m.id", selection).fetchall()
        portee = "selection"
    elif source:
        ids = [m["id"] for m in atelier.macs_cibles(c, source, portee)]
        candidats = c.execute(SQL_MACS + f" WHERE m.id IN ({','.join('?' * len(ids))}) ORDER BY m.id", ids).fetchall() if ids else []
    else:
        ref = gabarit["reference"]
        candidats = c.execute(SQL_MACS + " WHERE m.statut IN ('a_diagnostiquer', 'diagnostique')"
                              + (" AND m.reference = ?" if ref else "") + " ORDER BY m.id", (ref,) if ref else ()).fetchall()

    # Décisions du modèle, modifiables avant d'appliquer
    categories = {r["code"]: r for r in c.execute("SELECT * FROM categories")}
    if request.method == "POST":
        f = request.form
        for code in list(modele_decisions):
            if f.get(f"decision_{code}"):
                modele_decisions[code] = {"decision": f.get(f"decision_{code}"), "grade": f.get(f"grade_{code}") or None,
                                          "origine": f.get(f"origine_{code}") or "inconnue",
                                          "quantite": modele_decisions[code].get("quantite") or 1}
        if f.get("action") == "appliquer":
            choisis = set(f.getlist("cible"))
            cibles = [m for m in candidats if m["code"] in choisis]
            if not cibles:
                flash("Cochez au moins un Mac.", "erreur")
            else:
                resultats, erreur = ecrire(lambda cx: atelier.appliquer_en_masse(
                    cx, operateur(), modele_decisions, cibles, f.get("preuve_origine"), f.get("origine_confirmee") == "1"))
                if not erreur:
                    if f.get("nom_gabarit"):
                        ecrire(lambda cx: cx.execute(
                            "INSERT INTO gabarits (nom, reference, decisions, mac_source, cree_le, maj_le) VALUES (?, ?, ?, ?, ?, ?)",
                            (f.get("nom_gabarit").strip(), source["reference"] if source else gabarit["reference"],
                             json.dumps({k: {**v, "origine": "inconnue" if v.get("origine") == "apple" else v.get("origine")}
                                         for k, v in modele_decisions.items()}),
                             source["code"] if source else None, services.maintenant(), services.maintenant())),
                               "Gabarit enregistré.")
                    crees = sum(len(r["crees"]) for r in resultats)
                    flash(f"{sum(1 for r in resultats if r['ok'])} Mac démonté(s), {crees} pièce(s) créée(s)"
                          + (" — étiquettes envoyées à l'imprimante." if crees else "."), "ok")
                    return render_template("demontage_resultat.html", resultats=resultats, source=source, gabarit=gabarit)
    ordre = sorted(modele_decisions, key=lambda k: categories[k]["ordre"] if k in categories else 999)
    return render_template(
        "demontage_masse.html", source=source, gabarit=gabarit, portee=portee, selection=",".join(selection),
        lignes=[{"code": k, "categorie": categories.get(k), **modele_decisions[k]} for k in ordre if k in categories],
        apercu=_apercu_masse(c, candidats, modele_decisions),
        cibles_compte={p: len(atelier.macs_cibles(c, source, p)) for p in ("modele", "config", "lot")} if source else {},
    )


@bp.route("/gabarits/<int:gid>/supprimer", methods=["POST"])
def gabarit_supprimer(gid):
    ecrire(lambda c: atelier.supprimer_gabarit(c, gid), "Gabarit supprimé.")
    return redirect(retour_sur(url_for("stock.demontage_liste")))


# --------------------------------------------------------------------------
# Produits récupérés (groupes de pièces identiques)
# --------------------------------------------------------------------------

@bp.route("/produits", endpoint="produits")
def produits_page():
    c = conn()
    filtre = {k: request.args.get(k, "").strip() for k in ("q", "categorie", "reference", "grade", "annonce")}
    tout = request.args.get("tout") == "1"
    liste = produits.lister(c, filtre["q"], filtre["categorie"], filtre["reference"], filtre["grade"], not tout,
                            filtre["annonce"])
    return render_template(
        "produits.html", produits=liste, filtre=filtre, tout=tout,
        categories=c.execute("SELECT DISTINCT c.code, c.nom, c.ordre FROM categories c JOIN groupes g ON g.categorie_id = c.id"
                             " ORDER BY c.ordre").fetchall(),
        references=c.execute("SELECT DISTINCT reference FROM groupes WHERE reference IS NOT NULL ORDER BY reference").fetchall(),
        stats=services.statistiques(c),
    )



@bp.route("/produits/<code>", methods=["GET", "POST"])
def produit(code):
    c = conn()
    pr = _ou_404(produits.produit_par_code(c, code))
    if request.method == "POST":
        action = request.form.get("action")
        if action == "notes":
            ecrire(lambda cx: cx.execute("UPDATE produits SET prix = ?, notes = ?, maj_le = ? WHERE id = ?",
                                         ((request.form.get("prix") or "").strip().replace(",", ".") or None,
                                          (request.form.get("notes") or "").strip() or None, services.maintenant(), pr["id"])),
                   "Produit enregistré.")
        elif action == "photos_piece":
            p = services.piece_par_code(c, request.form.get("piece", "").upper())
            if p and p["groupe_id"] == pr["groupe_id"]:
                ecrire(lambda cx: photos.appliquer_au_produit(cx, p["id"], pr["id"]),
                       lambda n: f"{n} photo(s) de {p['code']} appliquée(s) à tout le produit.")
        elif action == "photothèque":
            def copier(cx):
                n = 0
                for ph in photos.de_produit(cx, pr["id"]):
                    photos.ajouter(cx, ph["fichier"], lib_categorie_id=pr["categorie_id"], lib_reference=pr["reference"],
                                   lib_couleur=pr["couleur"], lib_grade=pr["grade"])
                    n += 1
                return n
            ecrire(copier, lambda n: f"{n} photo(s) ajoutée(s) à la photothèque : elles serviront aux futurs produits identiques.")
        return redirect(url_for("stock.produit", code=pr["code"]))
    liste_photos, provenance = photos.pour_produit(c, pr)
    params = services.parametres(c)
    return render_template(
        "produit.html", pr=pr, pieces=produits.pieces_du_groupe(c, pr["groupe_id"], ("en_stock", "reservee", "interne")),
        vendues=produits.pieces_du_groupe(c, pr["groupe_id"], ("vendue",)),
        caracteristiques=produits.caracteristiques(c, pr), photos_produit=photos.de_produit(c, pr["id"]),
        photos_annonce=liste_photos, provenance=provenance,
        titre=produits.titre_ebay(c, pr, params.get("titre_couleur_langue", "en")),
        condition=produits.condition_ebay(c, pr["grade"]),
        historique=c.execute("SELECT h.* FROM historique h JOIN pieces p ON p.code = h.objet WHERE p.groupe_id = ?"
                             " ORDER BY h.id DESC LIMIT 30", (pr["groupe_id"],)).fetchall(),
    )


@bp.route("/produits/<code>/photos", methods=["POST"])
def produit_photos(code):
    pr = _ou_404(produits.produit_par_code(conn(), code))
    return recevoir_photos(pr["code"], None, produit_id=pr["id"])


@bp.route("/photos/phototheque", methods=["GET", "POST"])
def phototheque():
    c = conn()
    f = request.values
    cible = {
        "lib_categorie_id": int(f["categorie_id"]) if f.get("categorie_id", "").isdigit() else None,
        "lib_reference": (f.get("reference") or "").strip().upper() or None,
        "lib_couleur": f.get("couleur") or None, "lib_grade": f.get("grade") or None,
    }
    if request.method == "POST":
        if not cible["lib_categorie_id"]:
            return jsonify({"ok": False, "message": "Choisissez le type de pièce."}), 400
        return recevoir_photos("LIB", None, **cible)
    jeux = c.execute(
        "SELECT ph.lib_categorie_id, c.nom AS categorie, ph.lib_reference, ph.lib_couleur, ph.lib_grade, COUNT(*) AS n,"
        " MIN(ph.id) AS premiere FROM photos ph JOIN categories c ON c.id = ph.lib_categorie_id"
        " GROUP BY ph.lib_categorie_id, ph.lib_reference, ph.lib_couleur, ph.lib_grade ORDER BY c.ordre, ph.lib_reference").fetchall()
    return render_template(
        "phototheque.html", jeux=jeux, cible=cible,
        photos_cible=photos.bibliotheque(c, cible["lib_categorie_id"], cible["lib_reference"], cible["lib_couleur"],
                                         cible["lib_grade"]) if cible["lib_categorie_id"] else [],
        categories=services.categories(c), references=apple.references(c),
        couleurs=[r["couleur"] for r in apple.toutes_couleurs(c)],
    )


# --------------------------------------------------------------------------
# Pièces physiques
# --------------------------------------------------------------------------

@bp.route("/pieces")
def pieces():
    c = conn()
    filtre = {
        "q": request.args.get("q", "").strip(), "categorie": request.args.get("categorie", ""),
        "etat": request.args.get("etat", "en_stock"), "bac": request.args.get("bac", "").strip().upper(),
        "grade": request.args.get("grade", ""),
    }
    conditions, valeurs = [], []
    if filtre["q"]:
        conditions.append("(p.code LIKE ? OR p.description LIKE ? OR m.modele LIKE ? OR m.code LIKE ? OR l.code LIKE ?"
                          " OR g.libelle LIKE ? OR m.reference LIKE ?)")
        valeurs += [f"%{filtre['q']}%"] * 7
    if filtre["categorie"].isdigit():
        conditions.append("p.categorie_id = ?")
        valeurs.append(int(filtre["categorie"]))
    if filtre["etat"] == "a_ranger":
        conditions.append("p.statut IN ('en_stock', 'interne') AND p.bac_id IS NULL")
    elif filtre["etat"] in services.STATUTS_PIECE:
        conditions.append("p.statut = ?")
        valeurs.append(filtre["etat"])
    if filtre["bac"]:
        conditions.append("b.code = ?")
        valeurs.append(filtre["bac"])
    if filtre["grade"] in produits.GRADES:
        conditions.append("p.grade = ?")
        valeurs.append(filtre["grade"])
    sql = services.SQL_PIECE + (" WHERE " + " AND ".join(conditions) if conditions else "") + " ORDER BY p.id DESC LIMIT 1000"
    return render_template(
        "pieces.html", pieces=c.execute(sql, valeurs).fetchall(), filtre=filtre,
        categories=services.categories(c, actives_seulement=False),
        compte_statuts={r[0]: r[1] for r in c.execute("SELECT statut, COUNT(*) FROM pieces GROUP BY statut")},
    )


@bp.route("/pieces/<code>", methods=["GET", "POST"])
def piece(code):
    c = conn()
    p = _ou_404(services.piece_par_code(c, code.upper()))
    if request.method == "POST":
        f = request.form
        ecrire(lambda cx: atelier.modifier_piece(cx, operateur(), p, f.get("grade"), f.get("origine"), f.get("preuve"),
                                                 f.get("dommage") == "1", f.get("dommage_note"), f.get("description")),
               "Fiche enregistrée.")
        return redirect(url_for("stock.piece", code=p["code"]))
    from .ebay import annonces as ebay_annonces
    from .web import _diagnostic_piece
    return render_template(
        "piece.html", piece=p, trace=services.trace_piece(p), attrs=produits.lire_attributs(p),
        historique=services.historique(c, p["code"], 50), photos_piece=photos.de_piece(c, p["id"]),
        diagnostic=_diagnostic_piece(c, p), composants=services.composants(c, p["id"]),
        produit=produits.produit_de_piece(c, p),
        a_completer=produits.a_completer(c.execute("SELECT * FROM categories WHERE id = ?", (p["categorie_id"],)).fetchone(),
                                         p, produits.lire_attributs(p)) if p["statut"] == "en_stock" else [],
        vente=c.execute("SELECT * FROM ebay_ventes WHERE piece_id = ? ORDER BY vendue_le DESC LIMIT 1", (p["id"],)).fetchone(),
        annonce=ebay_annonces.annonce_de(c, p["id"]),
        bacs=c.execute("SELECT * FROM bacs WHERE categorie_id IS NULL OR categorie_id = ? ORDER BY code",
                       (p["categorie_id"],)).fetchall(),
        impressions=c.execute("SELECT * FROM impressions WHERE code = ? ORDER BY id DESC LIMIT 5", (p["code"],)).fetchall(),
    )


@bp.route("/pieces/<code>/ranger", methods=["POST"])
def piece_ranger(code):
    bac_code = request.form.get("bac", "").strip().upper()
    ecrire(lambda c: services.ranger(c, operateur(), code.upper(), bac_code), f"{code.upper()} rangée dans {bac_code}.")
    return redirect(retour_sur(url_for("stock.piece", code=code.upper())))


@bp.route("/pieces/<code>/sortie", methods=["POST"])
def piece_sortie(code):
    statut = request.form.get("statut", "vendue")
    ecrire(lambda c: services.sortir_piece(c, operateur(), code.upper(), statut, request.form.get("note")),
           f"{code.upper()} : {services.STATUTS_PIECE.get(statut, '')}.")
    return redirect(url_for("stock.piece", code=code.upper()))


@bp.route("/pieces/<code>/remettre", methods=["POST"])
def piece_remettre(code):
    ecrire(lambda c: services.remettre_en_stock(c, operateur(), code.upper()), f"{code.upper()} remise en stock.")
    return redirect(url_for("stock.piece", code=code.upper()))


# --------------------------------------------------------------------------
# Stock et rangement (bacs)
# --------------------------------------------------------------------------

@bp.route("/bacs", methods=["GET", "POST"])
def bacs():
    c = conn()
    if request.method == "POST":
        cat = request.form.get("categorie_id", "")
        nombre = request.form.get("nombre", "1")
        n = max(1, min(int(nombre) if nombre.isdigit() else 1, 50))
        codes, erreur = ecrire(
            lambda cx: [services.creer_bac(cx, operateur(), int(cat) if cat.isdigit() else None,
                                           request.form.get("emplacement"), None, request.form.get("zone"))
                        for _ in range(n)],
            lambda codes: f"Bac(s) créé(s) : {', '.join(codes)}.")
        if not erreur and request.form.get("imprimer") == "1":
            return _imprimer(codes, url_for("stock.bacs"))
        return redirect(url_for("stock.bacs"))
    lignes = c.execute(
        "SELECT b.*, c.nom AS categorie,"
        " (SELECT COUNT(*) FROM pieces p WHERE p.bac_id = b.id AND p.statut IN ('en_stock', 'interne', 'reservee')) AS nb_pieces"
        " FROM bacs b LEFT JOIN categories c ON c.id = b.categorie_id ORDER BY b.zone, b.emplacement, c.ordre, b.code").fetchall()
    a_ranger = c.execute(services.SQL_PIECE + " WHERE p.statut IN ('en_stock', 'interne') AND p.bac_id IS NULL"
                         " ORDER BY p.id DESC LIMIT 200").fetchall()
    return render_template(
        "bacs.html", bacs=lignes, categories=services.categories(c), a_ranger=a_ranger,
        emplacements=services.emplacements_connus(c),
        zones=[r[0] for r in c.execute("SELECT DISTINCT zone FROM bacs WHERE zone IS NOT NULL AND zone != '' ORDER BY zone")],
    )


@bp.route("/bacs/<code>")
def bac(code):
    c = conn()
    b = _ou_404(services.bac_par_code(c, code.upper()))
    pieces_ = c.execute(services.SQL_PIECE + " WHERE p.bac_id = ? AND p.statut IN ('en_stock', 'interne', 'reservee')"
                        " ORDER BY p.id", (b["id"],)).fetchall()
    return render_template(
        "bac.html", bac=b, pieces=pieces_, emplacements=services.emplacements_connus(c),
        historique=services.historique(c, b["code"], 50),
    )


@bp.route("/bacs/<code>/deplacer", methods=["POST"])
def bac_deplacer(code):
    ecrire(lambda c: services.deplacer_bac(c, operateur(), code.upper(), request.form.get("emplacement"),
                                           request.form.get("zone")),
           lambda n: f"Bac {code.upper()} déplacé : {n} pièce(s) suivent automatiquement.")
    return redirect(url_for("stock.bac", code=code.upper()))


# --------------------------------------------------------------------------
# Base de données Apple (modifiable sans toucher au code)
# --------------------------------------------------------------------------

@bp.route("/apple", methods=["GET", "POST"], endpoint="apple")
def apple_page():
    c = conn()
    if request.method == "POST":
        f = request.form
        if f.get("action") == "couleur":
            ecrire(lambda cx: apple.ajouter_couleur(cx, f.get("couleur"), f.get("anglais"), f.get("alias", "")),
                   "Couleur enregistrée.")
        elif f.get("action") == "recharger":
            n, _ = ecrire(lambda cx: apple.charger_reference(cx, forcer=True))
            flash("Référence Apple rechargée : les fiches que vous avez modifiées sont conservées.", "ok")
        return redirect(url_for("stock.apple"))
    famille = request.args.get("famille", "")
    q = request.args.get("q", "").strip().upper()
    lignes = apple.modeles(c, famille=famille or None)
    if q:
        lignes = [m for m in lignes if q in (m["reference"] or "") or q in (m["nom_apple"] or "").upper()
                  or q in str(m["annee"] or "")]
    stock_par_ref = {r[0]: r[1] for r in c.execute("SELECT reference, COUNT(*) FROM macs WHERE reference IS NOT NULL"
                                                   " GROUP BY reference")}
    return render_template(
        "apple.html", modeles=lignes, famille=famille, q=q, familles=apple.FAMILLES,
        couleurs={m["id"]: apple.couleurs_de(c, m["reference"], m["id"]) for m in lignes},
        nb_processeurs={r[0]: r[1] for r in c.execute("SELECT modele_id, COUNT(*) FROM apple_processeurs GROUP BY modele_id")},
        toutes_couleurs=apple.toutes_couleurs(c), stock_par_ref=stock_par_ref,
        version=c.execute("SELECT valeur FROM parametres WHERE cle = 'apple_reference_version'").fetchone(),
    )



@bp.route("/apple/modeles/<int:modele_id>", methods=["GET", "POST"])
@bp.route("/apple/modeles/nouveau", methods=["GET", "POST"], defaults={"modele_id": None})
def apple_modele(modele_id):
    c = conn()
    m = _ou_404(apple.modele(c, modele_id)) if modele_id else None
    if request.method == "POST":
        f = request.form
        if f.get("action") == "carte":
            ecrire(lambda cx: apple.enregistrer_numero_carte(cx, int(f.get("carte_id", "0")), f.get("numero"), f.get("note")),
                   "Carte mère enregistrée.")
            return redirect(url_for("stock.apple_modele", modele_id=modele_id))
        donnees = {k: f.get(k) for k in f}
        donnees["couleurs"] = f.getlist("couleurs")
        nouvel_id, erreur = ecrire(lambda cx: apple.enregistrer_modele(cx, donnees, modele_id), "Fiche modèle enregistrée.")
        if not erreur:
            return redirect(url_for("stock.apple_modele", modele_id=nouvel_id))
        return redirect(url_for("stock.apple_modele", modele_id=modele_id) if modele_id else url_for("stock.apple"))
    procs = apple.processeurs(c, modele_id) if m else []
    return render_template(
        "apple_modele.html", m=m, familles=apple.FAMILLES, toutes_couleurs=apple.toutes_couleurs(c),
        couleurs=apple.couleurs_de(c, m["reference"], m["id"]) if m else [],
        processeurs=procs, cartes=apple.cartes_meres(c, modele_id) if m else [],
        texte_processeurs="\n".join(f"{p['nom']} | {p['frequence_ghz'] or ''} | {p['coeurs'] or ''}".rstrip(" |")
                                    for p in procs),
        pieces=apple.pieces_applicables(c, m) if m else [],
        macs=c.execute("SELECT COUNT(*) FROM macs WHERE modele_id = ?", (modele_id,)).fetchone()[0] if m else 0,
        nom_processeur=apple.nom_processeur, options=apple.options,
    )
