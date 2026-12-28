"""Pages de l'atelier : réception des palettes, fournisseurs et lots, MacBook, diagnostic,
démontage (un Mac ou en masse), produits récupérés, pièces, bacs et base de données Apple."""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path

from flask import (Response, abort, current_app, flash, jsonify, redirect, render_template, request, send_from_directory, session, url_for)
from werkzeug.utils import secure_filename

from . import (apple, atelier, bibliotheque, factures, impression, parcours, photos, produits, reception, services,
               suppression)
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
    enregistrees, refusees, captures = 0, 0, 0
    ids = []
    for i, fichier in enumerate(fichiers, 1):
        contenu = fichier.read(photos.TAILLE_MAX + 1)
        if not photos.jpeg_valide(contenu):
            refusees += 1
            continue
        captures += photos.ressemble_capture(contenu)
        nom = photos.nom_fichier(prefixe, i)
        (_dossier_photos() / nom).write_bytes(contenu)
        ids.append(photos.ajouter(c, nom, legende=request.form.get("legende") or None, **cible))
        enregistrees += 1
    if enregistrees and journal_objet:
        services.journaliser(c, operateur(), journal_objet, "Photos ajoutées", f"{enregistrees} photo(s)")
    c.commit()
    message = f"{enregistrees} photo(s) ajoutée(s)."
    if refusees:
        message += f" {refusees} fichier(s) refusé(s) : photos JPEG de moins de 15 Mo seulement."
    if captures:
        message += (f" Attention : {captures} photo(s) {photos.ALERTE_CAPTURE} (format très allongé)."
                    " Vérifiez que c'est la bonne photo avant de publier.")
    if request.accept_mimetypes.best == "application/json" or request.headers.get("X-Requested-With"):
        return jsonify({"ok": enregistrees > 0, "message": message, "captures": captures,
                        "photos": [{"id": i, "url": url_for("stock.photo", photo_id=i),
                                    "supprimer": url_for("stock.photo_supprimer", photo_id=i)} for i in ids]}), \
            (200 if enregistrees else 400)
    flash(message, ("attention" if captures else "ok") if enregistrees else "erreur")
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


def _lire_source(c) -> tuple[list[dict], str, dict | None, tuple[str, bytes] | None]:
    """Lignes lues dans le texte collé et/ou le fichier envoyé (liste fournisseur, facture…).

    Renvoie aussi la facture reconnue (PDF en tableau) et le fichier lui-même, pour le joindre à la palette.
    """
    lignes, sources, facture, piece_jointe = [], [], None, None
    texte = request.form.get("texte", "")
    if texte.strip():
        lignes += reception.lire_texte(c, texte)
        sources.append("saisie")
    fichier = request.files.get("liste")
    if fichier and fichier.filename:
        contenu = fichier.read(20 * 1024 * 1024)
        lues, facture = reception.lire_fichier_complet(c, fichier.filename, contenu)
        lignes += lues
        sources.append(fichier.filename)
        if facture:
            piece_jointe = (fichier.filename, contenu)
        if not [x for x in lues if x.get("reference") or x.get("numero_serie") or x.get("produit_facture")]:
            raise ErreurMetier(f"Aucun Mac trouvé dans « {fichier.filename} » : ni modèle, ni référence (A1708…),"
                               " ni numéro de série. Vérifiez que c'est bien la facture ou la liste des Mac.")
    elif not lignes:
        # Facture mise par erreur dans « Autres documents » : on la lit quand même.
        for doc in request.files.getlist("documents"):
            if not doc or not doc.filename or doc.filename.rsplit(".", 1)[-1].lower() not in (
                    "pdf", "xlsx", "xlsm", "csv", "tsv", "txt"):
                continue
            contenu = doc.read(20 * 1024 * 1024)
            doc.stream.seek(0)          # le document est aussi rangé tel quel avec la palette
            try:
                lues, fa = reception.lire_fichier_complet(c, doc.filename, contenu)
            except ErreurMetier:
                continue
            if [x for x in lues if x.get("reference") or x.get("numero_serie") or x.get("produit_facture")]:
                lignes, facture = lues, fa
                sources.append(doc.filename)
                break
    return lignes, " + ".join(sources), facture, piece_jointe


def _joindre_facture(lot, piece_jointe) -> None:
    """La facture PDF lue est gardée dans les documents de la palette (une seule fois)."""
    if not piece_jointe:
        return
    nom_origine, contenu = piece_jointe
    deja = conn().execute("SELECT 1 FROM documents WHERE lot_id = ? AND nom_origine = ?",
                          (lot["id"], nom_origine)).fetchone()
    if deja:
        return
    dossier = Path(current_app.config["DOSSIER_DOCUMENTS"])
    dossier.mkdir(parents=True, exist_ok=True)
    nom = f"{lot['code']}_{datetime.now():%Y%m%d%H%M%S%f}_{secure_filename(nom_origine) or 'facture.pdf'}"
    (dossier / nom).write_bytes(contenu)
    ecrire(lambda c: services.ajouter_document(c, operateur(), lot, nom_origine, nom))


@bp.route("/reception", methods=["GET", "POST"], endpoint="reception")
def reception_page():
    c = conn()
    if request.method == "POST":
        f = request.form
        lot_code = f.get("lot", "").strip().upper()
        try:
            lignes, source, facture, piece_jointe = _lire_source(c)
        except ErreurMetier as exc:
            flash(str(exc), "erreur")
            return redirect(url_for("stock.reception", lot=lot_code or None))
        if lot_code:
            lot = services.lot_par_code(c, lot_code)
            if not lot:
                flash("Lot introuvable.", "erreur")
                return redirect(url_for("stock.reception"))
        else:
            fa = facture or {}
            fournisseur = (f.get("fournisseur") or "").strip() or fa.get("fournisseur")
            if not fournisseur:
                if lignes or (f.get("texte") or "").strip():
                    # Ne jamais perdre ce qui a été tapé : la page revient remplie, le fournisseur en rouge.
                    flash("Indiquez le fournisseur de la palette (votre liste est gardée).", "erreur")
                    return _page_reception(c, valeurs=f, manque_fournisseur=True)
                flash("Rien à analyser : choisissez la facture (ou la liste) dans « Facture ou liste du fournisseur »,"
                      " ou collez la liste, puis cliquez sur « Analyser la liste ».", "erreur")
                return redirect(url_for("stock.reception"))
            code, erreur = ecrire(lambda c: services.creer_lot(
                c, operateur(), fournisseur, f.get("date_reception"), f.get("quantite"),
                f.get("reference") or fa.get("numero"), f.get("notes"), f.get("prix_achat"), nom_lot=f.get("nom_palette")),
                lambda code: f"Palette {code} enregistrée.")
            if erreur:
                return redirect(url_for("stock.reception"))
            lot = services.lot_par_code(c, code)
            _enregistrer_fichiers(lot, request.files.getlist("documents"))
        _joindre_facture(lot, piece_jointe)
        pieces_reconnues = f.get("contenu") != "pieces" and _ressemble_a_des_pieces(lignes)
        if f.get("contenu") == "pieces" or pieces_reconnues:
            if pieces_reconnues:
                flash("Cette liste contient des écrans, top cases ou téléphones, pas des MacBook : elle est rangée"
                      " en pièces (« Des MacBook » était coché).", "attention")
            if not lignes:
                return redirect(url_for("stock.lot_pieces", code=lot["code"]))
            # Liste d'écrans, top cases, téléphones : elle remplit le tableau des pièces (rien n'est créé
            # avant « Enregistrer »). Jamais l'import des MacBook, qui demanderait l'année et les ports.
            flash("Liste lue : vérifiez le type, la référence, la couleur et la quantité de chaque ligne,"
                  " puis cliquez sur « Ajouter à la palette » (en bas du tableau).", "attention")
            return render_template("lot_pieces.html", lot=lot, lignes=_lignes_pieces_depuis_liste(c, lignes),
                                   **_contexte_lot_pieces(c))
        if not lignes:
            if not lot_code:
                flash("Ajoutez maintenant les Mac de la palette : collez la liste ou importez le fichier du fournisseur.", "attention")
            else:
                flash("Rien à importer : collez une liste ou choisissez un fichier.", "erreur")
            return redirect(url_for("stock.lot", code=lot["code"]))
        import_id, erreur = ecrire(lambda c: reception.creer_import(c, lot, source, lignes, facture))
        if erreur:
            return redirect(url_for("stock.lot", code=lot["code"]))
        return redirect(url_for("stock.import_apercu", import_id=import_id))
    return _page_reception(c)


def _page_reception(c, valeurs=None, manque_fournisseur=False):
    lot_choisi = services.lot_par_code(c, request.args.get("lot", "").upper()) if request.args.get("lot") else None
    return render_template(
        "reception.html", lot_choisi=lot_choisi, valeurs=valeurs or {}, manque_fournisseur=manque_fournisseur, aujourdhui=datetime.now().strftime("%Y-%m-%d"),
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
        if f"grade_{i}" in f:
            x["grade"] = f.get(f"grade_{i}") or None
            x["grade_brut"] = None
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


@bp.route("/lots/<code>/pieces", methods=["GET", "POST"])
def lot_pieces(code):
    """Palette de pièces ou de téléphones (écrans, top cases, iPhone…) : saisie ligne par ligne."""
    c = conn()
    lot_ = _ou_404(services.lot_par_code(c, code.upper()))
    if request.method == "POST":
        f = request.form
        lignes = []
        for i in range(int(f.get("nb_lignes", "0") or 0)):
            if not (f.get(f"categorie_{i}") or "").strip():
                continue
            lignes.append({"categorie_id": f.get(f"categorie_{i}"), "reference": f.get(f"reference_{i}"),
                           "couleur": f.get(f"couleur_{i}"), "quantite": f.get(f"quantite_{i}") or "1",
                           "etat_technique": f.get(f"etat_{i}") or "fonctionnel", "grade": f.get(f"grade_{i}", "B"),
                           "origine": f.get(f"origine_{i}") or "inconnue", "note": f.get(f"note_{i}"),
                           "bac": f.get(f"bac_{i}")})
        bacs_avant = {r[0] for r in c.execute("SELECT code FROM bacs")}
        crees, erreur = ecrire(lambda cx: atelier.receptionner_pieces(cx, operateur(), lot_, lignes, imprimer=False),
                               lambda crees: f"{len(crees)} pièce(s) ajoutée(s) à la palette {lot_['code']}.")
        if erreur:
            return render_template("lot_pieces.html", lot=lot_, lignes=lignes, **_contexte_lot_pieces(c))
        nouveaux_bacs = sorted({r[0] for r in c.execute("SELECT code FROM bacs")} - bacs_avant)
        suite = url_for("stock.lot", code=lot_["code"])
        if nouveaux_bacs:   # nouveau bac : on demande tout de suite son emplacement, son contenu et sa capacité
            suite = url_for("stock.bacs_nouveaux", codes=",".join(nouveaux_bacs), retour=suite)
        if f.get("imprimer") == "1" and crees:
            return _imprimer(nouveaux_bacs + crees, suite, meme_rouleau=True)
        return redirect(suite)
    return render_template("lot_pieces.html", lot=lot_, lignes=[], **_contexte_lot_pieces(c))


RE_PIECES_LISTE = re.compile(r"[ée]cran|\blcd\b|display|dalle|top\s*case|\btc\b|iphone|661[-\s]?\d{5}", re.I)


def _ressemble_a_des_pieces(lignes: list[dict]) -> bool:
    """Toutes les lignes lues parlent de pièces (écran, LCD, top case, 661…, iPhone) : ce n'est pas une liste
    de MacBook, même si « Des MacBook » est resté coché. Une facture de Mac n'en contient pas."""
    textes = [x.get("source") or "" for x in lignes if (x.get("source") or "").strip()]
    return bool(textes) and all(RE_PIECES_LISTE.search(t) for t in textes)


def _lignes_pieces_depuis_liste(c, lignes: list[dict]) -> list[dict]:
    """Lignes d'une liste collée ou d'un fichier (« 9 x A1932 gris », « 3 top case A2338 », « 5 x iPhone 13 »)
    → lignes du tableau des pièces. Le type est deviné d'après le texte (écran par défaut), à vérifier."""
    ids = {r["code"]: r["id"] for r in services.categories(c, actives_seulement=False)}
    resultat = []
    for x in lignes:
        texte = (x.get("source") or "").lower()
        reference = x.get("reference") or ""
        if "iphone" in texte:
            code = "TEL"
            m = re.search(r"iphone\s*([0-9]{1,2}\s*(?:pro max|pro|plus|mini|max)?|se\s*\d*|x[rs]?\s*(?:max)?)", texte)
            reference = ("iPhone " + m.group(1).strip().title().replace("Se", "SE")) if m else "iPhone"
        elif re.search(r"top\s*case|\btc\b|clavier", texte):
            code = "TC"
        else:
            code = "ECR"
        p661 = apple.piece_661(x.get("source") or "") if (not reference or reference.startswith("661")) else None
        if p661 and p661.get("references"):
            # Un 661 commun à plusieurs MacBook (A1932 / A2179) : la première référence, à vérifier.
            reference = p661["references"][0]
        elif not reference:
            numeros = apple.numeros_661(x.get("source") or "")
            reference = numeros[0] if numeros else ""
        if not reference and code != "TEL":
            continue                    # en-tête, ligne « TOTAL », ligne vide
        resultat.append({"categorie_id": ids.get(code), "reference": reference,
                         "couleur": x.get("couleur") or "", "quantite": x.get("quantite") or 1,
                         "etat_technique": "non_teste", "grade": "", "origine": "apple"})
    return resultat


def _contexte_lot_pieces(c) -> dict:
    cats = services.categories(c)
    ordre = {"ECR": 0, "TC": 1, "TEL": 2}
    return {"categories": sorted(cats, key=lambda x: (ordre.get(x["code"], 9), x["ordre"])),
            "references": apple.references(c), "ETATS_TECHNIQUES": atelier.ETATS_TECHNIQUES,
            "ORIGINES": produits.ORIGINES,
            "bacs": [r[0] for r in c.execute("SELECT code FROM bacs ORDER BY code")]}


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
    facture = reception.facture_de(imp)
    noms = apple.noms_references(c)
    if facture:
        facture["controles"] = factures.controler(facture, [x for x in lignes if not x.get("ignoree")])
    return render_template(
        "import.html", imp=imp, lot=lot, lignes=lignes, resume=reception.resume(lignes), facture=facture,
        groupes=factures.groupes_modele_couleur(lignes, noms) if facture else None,
        titre_groupe=lambda x: factures.titre_groupe(x, noms),
        # Affichage rangé par référence + couleur ; « i » reste la position enregistrée (noms des champs).
        lignes_rangees=sorted(enumerate(lignes), key=lambda t: factures.cle_modele_couleur(t[1])) if facture
        else list(enumerate(lignes)),
        modeles=apple.modeles_par_reference(c), toutes_couleurs=[r["couleur"] for r in apple.toutes_couleurs(c)],
    )


# --------------------------------------------------------------------------
# Fournisseurs et lots
# --------------------------------------------------------------------------

def _normaliser_recherche(texte: str) -> str:
    import unicodedata
    texte = unicodedata.normalize("NFKD", texte or "").encode("ascii", "ignore").decode().lower()
    for signe in ('"', "''", "”", "“", "pouces", "pouce", ","):
        texte = texte.replace(signe, " ")
    return texte


def chercher_macs(c, q: str, lot_id: int | None = None, limite: int = 60) -> list:
    """Recherche rapide d'un MacBook par modèle (« Pro 13 », A1706, 2017, couleur, grade, n° de série, palette…).
    Tous les mots doivent correspondre ; le nom du modèle vient aussi de la base Apple quand le Mac n'a que sa référence."""
    refs_661 = [r.lower() for r in (apple.piece_661(q) or {}).get("references", [])]
    mots = _normaliser_recherche(apple.RE_661.sub(" ", q or "")).split()
    if not mots and not refs_661:
        return []
    noms = apple.noms_references(c)
    sql = SQL_MACS + (" WHERE m.lot_id = ?" if lot_id else "") + " ORDER BY m.reference IS NULL, m.reference, m.couleur, m.id"
    resultats = []
    for m in c.execute(sql, (lot_id,) if lot_id else ()):
        texte = _normaliser_recherche(" ".join(str(x) for x in (
            "macbook", m["code"], m["numero_serie"], m["modele"], m["reference"], noms.get(m["reference"] or ""),
            m["couleur"], m["grade"] and f"grade {m['grade']}", m["lot_code"], m["processeur_nom"],
            services.STATUTS_MAC.get(m["statut"])) if x))
        if m["statut"] == "piece_seule":
            continue
        if all(mot in texte for mot in mots) and (not refs_661 or any(r in texte.split() for r in refs_661)):
            resultats.append(m)
            if len(resultats) >= limite:
                break
    return resultats


@bp.route("/lots")
def lots():
    c = conn()
    q = request.args.get("q", "").strip()
    return render_template("lots.html", lots=services.lots(c), fournisseurs=services.fournisseurs(c),
                           q=q, resultats_macs=chercher_macs(c, q) if q else None)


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
    # Ventes et marge : même calcul que la page Rentabilité (ventes à quantité comprises).
    from . import rentabilite
    calc = rentabilite.Calcul(c)
    rentab = rentabilite.fusionner([calc.bilan_lot(x["id"]) for x in lots_])
    return render_template("fournisseur.html", f=fo, lots=lots_, bilan=bilan, ventes=rentab.ventes, rentab=rentab,
                           achats=sum(x["prix_achat"] or 0 for x in lots_))


@bp.route("/lots/<code>", methods=["GET", "POST"])
def lot(code):
    c = conn()
    lot_ = _ou_404(services.lot_par_code(c, code.upper()))
    if request.method == "POST":
        f = request.form
        ecrire(lambda c: services.modifier_lot(c, operateur(), lot_, f.get("fournisseur"), f.get("date_reception"),
                                               f.get("quantite"), f.get("reference"), f.get("notes"), f.get("prix_achat"),
                                               nom_lot=f.get("nom_palette") if "nom_palette" in f else False),
               "Lot enregistré.")
        return redirect(url_for("stock.lot", code=lot_["code"]))
    macs = c.execute(
        "SELECT m.*, (SELECT COUNT(*) FROM pieces p WHERE p.mac_id = m.id AND p.statut != 'rebut') AS nb_pieces,"
        " (SELECT COUNT(*) FROM diagnostics d WHERE d.mac_id = m.id AND d.etat = 'defectueux') AS nb_defauts"
        " FROM macs m WHERE m.lot_id = ? AND m.statut != 'piece_seule'"
        " ORDER BY m.reference IS NULL, m.reference, m.couleur IS NULL, m.couleur, m.id",
        (lot_["id"],)).fetchall()
    noms = apple.noms_references(c)
    groupe_mac = lambda m: _groupe_mac(m, noms)  # noqa: E731
    groupes_macs = {}
    for m in macs:
        cle = groupe_mac(m)
        groupes_macs[cle] = groupes_macs.get(cle, 0) + 1
    par_reference = c.execute(
        "SELECT COALESCE(reference, 'Sans référence') AS reference, couleur, COUNT(*) AS n FROM macs WHERE lot_id = ?"
        " AND statut != 'piece_seule' GROUP BY reference, couleur ORDER BY n DESC", (lot_["id"],)).fetchall()
    pieces_achetees = c.execute(
        "SELECT p.code, p.statut, p.grade, c.nom AS categorie, m.reference FROM pieces p JOIN macs m ON m.id = p.mac_id"
        " JOIN categories c ON c.id = p.categorie_id WHERE m.lot_id = ? AND m.statut = 'piece_seule'"
        " AND p.statut != 'rebut' ORDER BY p.id", (lot_["id"],)).fetchall()
    detail = next((x for x in services.lots(c) if x["id"] == lot_["id"]), None)
    from . import rentabilite
    return render_template(
        "lot.html", lot=lot_, detail=detail, macs=macs, par_reference=par_reference, groupes_macs=groupes_macs,
        pieces_achetees=pieces_achetees, STATUTS_PIECE=services.STATUTS_PIECE,
        groupe_mac=groupe_mac, parcours=parcours.palette(c, lot_),
        bilan_suppression=suppression.bilan_lot(c, lot_),
        bilan=rentabilite.Calcul(c).bilan_lot(lot_["id"]), frais=rentabilite.frais_du_lot(c, lot_["id"]),
        TYPES_FRAIS=rentabilite.TYPES_FRAIS,
        documents=c.execute("SELECT * FROM documents WHERE lot_id = ? ORDER BY id", (lot_["id"],)).fetchall(),
        imports=c.execute("SELECT * FROM imports WHERE lot_id = ? ORDER BY id DESC", (lot_["id"],)).fetchall(),
        historique=services.historique(c, lot_["code"], 50), fournisseurs=services.fournisseurs(c),
        q=request.args.get("q", "").strip(),
        resultats_macs=chercher_macs(c, request.args["q"], lot_["id"]) if request.args.get("q", "").strip() else None,
    )


@bp.route("/lots/<code>/documents", methods=["POST"])
def lot_documents(code):
    lot_ = _ou_404(services.lot_par_code(conn(), code.upper()))
    _enregistrer_fichiers(lot_, request.files.getlist("documents"))
    return redirect(url_for("stock.lot", code=lot_["code"]))


def _groupe_mac(m, noms: dict | None = None) -> str:
    """Intertitre des listes de Mac : référence — couleur, toutes années ensemble (« MacBook Pro 13" A1708 — Argent »)."""
    ref = m["reference"]
    modele = (noms or {}).get(ref, ref) if ref else (m["modele"] or "Modèle à identifier")
    return f"{modele} — {m['couleur'] or 'couleur non précisée'}"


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
    filtre = {k: request.args.get(k, "").strip() for k in ("q", "reference", "statut", "lot", "couleur", "grade")}
    conditions, valeurs = [], []
    if filtre["q"]:
        conditions.append("(m.code LIKE ? OR m.numero_serie LIKE ? OR m.modele LIKE ? OR m.notes LIKE ?"
                          " OR m.reference LIKE ? OR m.couleur LIKE ?)")
        valeurs += [f"%{filtre['q']}%"] * 6
    if filtre["reference"]:
        conditions.append("m.reference = ?")
        valeurs.append(filtre["reference"].upper())
    if filtre["statut"] in services.STATUTS_MAC:
        conditions.append("m.statut = ?")
        valeurs.append(filtre["statut"])
    else:  # les supports de pièces achetées seules ne sont pas des MacBook
        conditions.append("m.statut != 'piece_seule'")
    if filtre["lot"]:
        conditions.append("l.code = ?")
        valeurs.append(filtre["lot"].upper())
    if filtre["couleur"]:
        conditions.append("m.couleur = ?")
        valeurs.append(filtre["couleur"])
    if filtre["grade"] in reception.GRADES_MAC:
        conditions.append("m.grade = ?")
        valeurs.append(filtre["grade"])
    elif filtre["grade"] == "aucun":
        conditions.append("m.grade IS NULL")
    sql = SQL_MACS + (" WHERE " + " AND ".join(conditions) if conditions else "") \
        + " ORDER BY m.reference IS NULL, m.reference, m.couleur IS NULL, m.couleur, m.id DESC LIMIT 1000"
    liste = c.execute(sql, valeurs).fetchall()
    noms = apple.noms_references(c)
    groupe_mac = lambda m: _groupe_mac(m, noms)  # noqa: E731
    quantites = {}
    for m in liste:
        g = quantites.setdefault(groupe_mac(m), {"n": 0, "reference": m["reference"], "couleur": m["couleur"]})
        g["n"] += 1
    return render_template(
        "macs.html", macs=liste, filtre=filtre, groupe_mac=groupe_mac, quantites=quantites,
        references=c.execute("SELECT reference, COUNT(*) AS n FROM macs WHERE reference IS NOT NULL GROUP BY reference"
                             " ORDER BY n DESC").fetchall(),
        lots=services.lots(c), gabarits=atelier.gabarits(c),
        compte_statuts={r[0]: r[1] for r in c.execute("SELECT statut, COUNT(*) FROM macs GROUP BY statut")},
    )


_CHAMPS_IDENTIFICATION = ("modele_id", "couleur", "grade", "numero_serie")


@bp.route("/lots/<code>/identifier", methods=["GET", "POST"])
def lot_identifier(code):
    """Une ligne par Mac de la palette : année (modèle), couleur, grade et n° de série, Mac par Mac.
    Pour « 15x A1707 » : les couleurs ne sont jamais devinées, on les note ici en regardant chaque Mac."""
    c = conn()
    lot_ = _ou_404(services.lot_par_code(c, code.upper()))
    macs = c.execute("SELECT * FROM macs WHERE lot_id = ? ORDER BY id", (lot_["id"],)).fetchall()
    if request.method == "POST":
        f = request.form

        def enregistrer(cx):
            changes = 0
            for m in macs:
                infos = {}
                for champ in _CHAMPS_IDENTIFICATION:
                    cle = f"{champ}_{m['id']}"
                    if cle not in f:
                        continue
                    valeur = f.get(cle, "").strip()
                    actuel = "" if m[champ] is None else str(m[champ])
                    if valeur != actuel:
                        infos[champ] = valeur
                if infos:
                    try:
                        atelier.mettre_a_jour_mac(cx, operateur(), services.mac_par_code(cx, m["code"]), infos)
                    except ErreurMetier as exc:
                        raise ErreurMetier(f"{m['code']} : {exc}") from None
                    services.journaliser(cx, operateur(), m["code"], "Identification",
                                         ", ".join(f"{k} → {v or 'vide'}" for k, v in infos.items()))
                    changes += 1
            return changes

        _, erreur = ecrire(enregistrer, lambda n: f"{n} Mac mis à jour." if n else "Aucun changement.")
        if not erreur:
            return redirect(url_for("stock.lot_identifier", code=lot_["code"]))
    return render_template("identifier_macs.html", lot=lot_, macs=macs, modeles=apple.modeles_par_reference(c),
                           couleurs={r: apple.couleurs_de(c, r) for r in {m["reference"] for m in macs if m["reference"]}},
                           saisi=request.form if request.method == "POST" else None)


def _mac_ou_404(code):
    return _ou_404(services.mac_par_code(conn(), code.upper()))


def _infos_mac() -> dict:
    """Champs d'identification présents dans le formulaire (modèle, couleur, configuration…)."""
    cles = ("reference", "modele_id", "couleur", "processeur_id", "ram_go", "ssd_go", "clavier", "numero_serie",
            "cycles_batterie", "notes", "prix_achat", "grade")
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
    plan_vente = atelier.plan_demontage(c, m) if m["statut"] in ("a_diagnostiquer", "diagnostique", "demonte") else []
    return render_template(
        "mac.html", mac=m, points=atelier.points_du_mac(c, m), pieces=pieces, plan_vente=plan_vente,
        parcours=parcours.mac(c, m),
        bilan_suppression=suppression.bilan_mac(c, m),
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
        infos = _infos_mac()
        if request.form.get("grade_final") in reception.GRADES_MAC:   # grade choisi en fin de diagnostic
            infos["grade"] = request.form["grade_final"]
        repercutes: list = []
        _, erreur = ecrire(lambda cx: atelier.enregistrer_diagnostic(cx, operateur(), m, etats, infos,
                                                                       request.form.get("global") or None, repercutes),
                           lambda r: f"Diagnostic de {m['code']} enregistré."
                                     + (" Pièces déjà démontées mises à jour : " + ", ".join(repercutes) + "."
                                        if repercutes else ""))
        if not erreur:
            suite = request.form.get("suite")
            if suite == "suivant":
                suivant = _suivant("a_diagnostiquer", m)
                return redirect(url_for("stock.mac_diagnostic", code=suivant, precedent=m["code"]) if suivant
                                else url_for("stock.diagnostic_liste"))
            if suite == "demonter":
                return redirect(url_for("stock.mac_demontage", code=m["code"]))
            return redirect(url_for("stock.mac", code=m["code"]))
        return redirect(url_for("stock.mac_diagnostic", code=m["code"]))
    photos_par_point: dict = {}
    for ph in photos.du_mac(c, m["id"]):
        photos_par_point.setdefault(ph["point_id"], []).append(ph)
    return render_template("diagnostic.html", mac=m, points=points, photos_par_point=photos_par_point,
                           points_par_famille=atelier.points_par_famille, alertes_diagnostic=atelier.alertes_diagnostic,
                           ETATS_DIAGNOSTIC=atelier.ETATS_DIAGNOSTIC,
                           suivant=_suivant("a_diagnostiquer", m), GRADES_MAC=reception.GRADES_MAC,
                           precedent=(request.args.get("precedent") or "").upper() or None, **_contexte_mac(c, m))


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
    # Pour chaque configuration, un Mac identique déjà démonté peut servir de modèle tout de suite.
    modeles = {}
    for cle in groupes:
        ref, modele_id, proc, ram, ssd = cle
        r = c.execute("SELECT m.code FROM macs m WHERE m.reference IS ? AND m.modele_id IS ? AND m.processeur_id IS ?"
                      " AND m.ram_go IS ? AND m.ssd_go IS ? AND EXISTS (SELECT 1 FROM demontages d WHERE d.mac_id = m.id)"
                      " ORDER BY m.demonte_le DESC LIMIT 1", (None if ref == "?" else ref, modele_id, proc, ram, ssd)).fetchone()
        if r:
            modeles[cle] = r["code"]
    configurations = sorted(groupes.items(), key=lambda kv: len(kv[1]), reverse=True)
    return render_template(
        "file_macs.html", etape="demontage", macs=a_demonter,
        configurations=[{"macs": v, "modele": modeles.get(k)} for k, v in configurations],
        a_diagnostiquer=_file_macs("a_diagnostiquer"), gabarits=atelier.gabarits(c),
        faits=c.execute(SQL_MACS + " WHERE m.statut = 'demonte' ORDER BY m.demonte_le DESC LIMIT 12").fetchall(),
    )


def _decisions_du_formulaire(plan) -> dict:
    """Écran Démontage : récupération + état technique + grade esthétique (ou anciens champs « decision_* »)."""
    f = request.form
    decisions = {}
    for ligne in plan:
        i = ligne["id"]
        if f"recuperation_{i}" in f:
            recuperation = f.get(f"recuperation_{i}")
            if recuperation not in atelier.RECUPERATIONS:
                raise services.ErreurMetier(f"{ligne['nom']} : choisissez la récupération.")
            absente = recuperation == "absente"
            decisions[i] = {
                "decision": atelier.decision_de(recuperation, ligne["decision"]),
                "etat_technique": f.get(f"etat_{i}") or ligne["etat_technique"],
                "grade_esthetique": None if absente else (f.get(f"grade_esthetique_{i}") or ligne["grade_esthetique"]),
                "origine": f.get(f"origine_{i}") or "inconnue", "quantite": f.get(f"quantite_{i}") or 1,
                "note": f.get(f"note_{i}"), "dommage": f.get(f"dommage_{i}") == "1",
                "dommage_note": f.get(f"dommage_note_{i}"),
            }
            continue
        if f"decision_{i}" not in f:
            continue
        decisions[i] = {
            "decision": f.get(f"decision_{i}"), "grade": f.get(f"grade_{i}") or None,
            "origine": f.get(f"origine_{i}") or "inconnue", "quantite": f.get(f"quantite_{i}") or 1,
            "note": f.get(f"note_{i}"), "dommage": f.get(f"dommage_{i}") == "1",
            "dommage_note": f.get(f"dommage_note_{i}"),
        }
    return decisions


def _recapitulatif(plan, decisions) -> dict:
    """Écran de vérification : ce que le technicien a saisi, regroupé (récupérées, ensemble, non récupérées, absentes)."""
    groupes = {"recuperee": [], "ensemble": [], "non_recuperable": [], "absente": []}
    a_tester = []
    for ligne in atelier.ordre_affichage(plan):
        d = decisions.get(ligne["id"])
        if not d:
            continue
        recuperation = atelier.recuperation_de(d["decision"])
        technique = d.get("etat_technique") or ligne["etat_technique"]
        esthetique = d.get("grade_esthetique") if "grade_esthetique" in d else ligne["grade_esthetique"]
        groupes[recuperation].append({
            "nom": ligne["nom"], "enfant": ligne["parent"] is not None, "etat_technique": technique,
            "grade_esthetique": esthetique, "hs": technique == "defectueux" and recuperation in ("recuperee", "ensemble"),
            "quantite": int(d.get("quantite") or 1), "pieces": ligne["pieces"],
        })
        if recuperation == "recuperee" and technique in ("non_teste", "test_impossible"):
            a_tester.append(ligne["nom"])
    return {"groupes": groupes, "a_tester": a_tester}


@bp.route("/macs/<code>/demontage", methods=["GET", "POST"])
def mac_demontage(code):
    """Démontage : saisie -> « Vérifier » (récapitulatif, rien n'est écrit) -> Valider, Modifier ou Annuler."""
    c = conn()
    m = _mac_ou_404(code)
    plan = atelier.plan_demontage(c, m)
    if request.method == "POST":
        etape = request.form.get("etape") or "valider"
        if etape == "annuler":
            flash(f"Démontage de {m['code']} annulé : rien n'a été enregistré.", "info")
            return redirect(url_for("stock.mac", code=m["code"]))
        try:
            decisions = _decisions_du_formulaire(plan)
        except services.ErreurMetier as exc:
            flash(str(exc), "erreur")
            return redirect(url_for("stock.mac_demontage", code=m["code"]))
        preuve = request.form.get("preuve_origine", "")
        if etape == "modifier":
            return render_template("demontage.html", mac=m, plan=_plan_avec_formulaire(plan, decisions),
                                   preuve=preuve, **_contexte_demontage(c, m))
        if etape == "verifier":
            try:
                simule = atelier.simuler(c, atelier.appliquer_demontage, operateur(), m, decisions, preuve, imprimer=False)
            except services.ErreurMetier as exc:
                flash(str(exc), "erreur")
                return render_template("demontage.html", mac=m, plan=_plan_avec_formulaire(plan, decisions),
                                       preuve=preuve, **_contexte_demontage(c, m))
            champs = [(k, v) for k, valeurs in request.form.lists() for v in valeurs if k not in ("etape", "suite")]
            return render_template("demontage_verification.html", mac=m, recap=_recapitulatif(plan, decisions),
                                   simule=simule, champs=champs, **_contexte_demontage(c, m))
        suite = {"valider_suivant": "suivant", "valider_masse": "masse"}.get(etape) or request.form.get("suite")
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
        if suite == "masse":
            return redirect(url_for("stock.demontage_masse", source=m["code"], portee=request.form.get("portee", "modele")))
        if suite == "suivant":
            suivant = _suivant("diagnostique", m)
            return redirect(url_for("stock.mac_demontage", code=suivant) if suivant else url_for("stock.demontage_liste"))
        return redirect(url_for("stock.mac", code=m["code"]))
    return render_template("demontage.html", mac=m, plan=plan, preuve="", **_contexte_demontage(c, m))


_GARDEES_SI_DECOCHEE = ("interne", "inutilisable", "absent", "non_recupere")


def _decisions_vente(plan) -> tuple[dict, str | None]:
    """Cases « je vends » de la fiche du Mac → décisions de démontage.

    Cochée : vendue ; un composant (clavier, batterie…) reste dans son ensemble coché (top case…),
    sauf « vendre à part ».
    Décochée : non récupérée (on garde « interne », « inutilisable », « absente » déjà choisis).
    Une pièce vendue ou réservée ne bouge pas.
    """
    f = request.form
    coches = {int(x) for x in f.getlist("vendre") if x.isdigit()}
    a_part = {int(x) for x in f.getlist("a_part") if x.isdigit()}
    par_code = {l["code"]: l for l in plan}
    decisions = {}
    for l in plan:
        i = l["id"]
        base = {"grade": f.get(f"grade_{i}") or l["grade"], "origine": l["origine"] or "inconnue",
                "quantite": l["quantite"] or 1, "note": l["note"]}
        if l["verrouillee"]:
            decision = l["decision"]
        elif i in coches:
            parent = par_code.get(l["parent"] or "")
            # Composant laissé dans son ensemble (clavier dans le top case…) si l'ensemble est vendu aussi
            dans_ensemble = (parent is not None and i not in a_part
                             and (parent["id"] in coches or (parent["verrouillee"] and l["decision"] == "ensemble")))
            decision = "ensemble" if dans_ensemble else "vente"
        else:
            decision = l["decision"] if l["decision"] in _GARDEES_SI_DECOCHEE else "non_recupere"
        decisions[i] = base | {"decision": decision}
    preuve = next((p["preuve_origine"] for l in plan for p in l["pieces"] if p["preuve_origine"]), None)
    return decisions, preuve


@bp.route("/macs/<code>/vendre", methods=["POST"])
def mac_vendre(code):
    """Parcours simple : je coche ce que je vends → pièces créées, toutes les étiquettes, brouillons d'annonces."""
    c = conn()
    m = _mac_ou_404(code)
    plan = atelier.plan_demontage(c, m)
    decisions, preuve = _decisions_vente(plan)
    vendues = [i for i, d in decisions.items() if d["decision"] == "vente"]
    if not vendues:
        flash("Cochez au moins une pièce à vendre.", "erreur")
        return redirect(url_for("stock.mac", code=m["code"]))
    from .ebay import produits_ebay

    def vendre(cx):
        atelier.appliquer_demontage(cx, operateur(), m, decisions, preuve, imprimer=False)
        marques = ",".join("?" * len(vendues))
        pieces = cx.execute(
            "SELECT p.code, p.statut, pr.code AS produit FROM pieces p LEFT JOIN produits pr ON pr.groupe_id = p.groupe_id"
            f" WHERE p.mac_id = ? AND p.statut IN ('en_stock', 'reservee') AND p.categorie_id IN ({marques}) ORDER BY p.id",
            (m["id"], *vendues)).fetchall()
        produits_codes = list(dict.fromkeys(p["produit"] for p in pieces if p["produit"]))
        prep = produits_ebay.preparer(cx, operateur(), produits_codes) if produits_codes else \
            {"crees": [], "existants": [], "ignores": []}
        etiquettes = [p["code"] for p in pieces if p["statut"] == "en_stock"]
        # Toutes les étiquettes d'un coup ; celles déjà imprimées ne ressortent pas (« Réimprimer » plus bas)
        envoyees = 0 if navigateur else impression.mettre_en_file(cx, etiquettes, origine="auto", operateur=operateur())
        return {"etiquettes": etiquettes, "envoyees": envoyees,
                "a_completer": [p["code"] for p in pieces if not p["produit"]],
                "produits": prep["crees"] + prep["existants"], "ignores": prep["ignores"]}

    navigateur = impression.mode_reel(services.parametres(c)) == "navigateur"
    r, erreur = ecrire(vendre)
    if erreur:
        return redirect(url_for("stock.mac", code=m["code"]))
    suite = url_for("stock.ebay_revue", codes=",".join(r["produits"])) if r["produits"] else url_for("stock.mac", code=m["code"])
    message = f"{m['code']} : {len(r['etiquettes'])} pièce(s) à vendre, {len(r['produits'])} annonce(s) dans l'atelier"
    if not navigateur:
        message += (f", {r['envoyees']} étiquette(s) envoyée(s) à l'imprimante." if r["envoyees"] else
                    " — étiquettes déjà imprimées (bouton « Réimprimer » sur la fiche du Mac).")
    if r["a_completer"]:
        message += (f" {len(r['a_completer'])} pièce(s) sans annonce : la fiche du Mac est incomplète"
                    " (couleur, configuration…). Complétez-la puis recliquez sur « Vendre ».")
    flash(message, "attention" if r["a_completer"] else "ok")
    for x in r["ignores"]:
        flash(x, "attention")
    if navigateur and r["etiquettes"]:
        return redirect(url_for("stock.etiquettes_apercu", codes=",".join(r["etiquettes"]), imprimer=1, retour=suite))
    return redirect(suite)


def _plan_avec_formulaire(plan, decisions):
    """Après une erreur, on réaffiche les choix saisis au lieu de ceux enregistrés."""
    for ligne in plan:
        d = decisions.get(ligne["id"])
        if d:
            ligne.update(decision=d["decision"], grade=d.get("grade") or ligne["grade"], origine=d["origine"],
                         quantite=d["quantite"], note=d["note"], recuperation=atelier.recuperation_de(d["decision"]))
            if d.get("etat_technique"):
                ligne["etat_technique"] = d["etat_technique"]
            if d.get("grade_esthetique"):
                ligne["grade_esthetique"] = d["grade_esthetique"]
    return plan


def _contexte_demontage(c, m) -> dict:
    return {
        "modele": apple.modele(c, m["modele_id"]),
        "points": atelier.points_du_mac(c, m),
        "cibles": {p: len(atelier.macs_cibles(c, m, p)) for p in ("modele", "config", "lot")},
        "gabarits": atelier.gabarits(c, m["reference"]),
        "suivant": _suivant("diagnostique", m),
        "ordre_affichage": atelier.ordre_affichage,
        "preuve_defaut": atelier.preuve_par_defaut(m) if atelier.original_par_defaut(c) else "",
        "ETATS_TECHNIQUES": atelier.ETATS_TECHNIQUES, "RECUPERATIONS": atelier.RECUPERATIONS,
        "photos_reference": _photos_reference_demontage(c, m),
    }


def _biblio_a_jour(c) -> None:
    """Le catalogue fourni avec le logiciel entre dans la bibliothèque (une fois par nouvelle version)."""
    if bibliotheque.synchroniser(c):
        c.commit()


def _photos_reference_demontage(c, m) -> dict:
    """Photo de référence par type de pièce pour ce Mac ; écran et top case seulement sans photo personnelle."""
    _biblio_a_jour(c)
    modele = apple.modele(c, m["modele_id"])
    resultat = bibliotheque.pour_mac(c, m["reference"], modele["annee"] if modele else None)
    for code in bibliotheque.PRIORITE_PERSONNELLE:
        if code in resultat and c.execute(
                "SELECT 1 FROM photos ph JOIN categories ca ON ca.id = ph.lib_categorie_id WHERE ca.code = ?"
                " AND ph.lib_reference = ?", (code, m["reference"])).fetchone():
            del resultat[code]
    return resultat


@bp.route("/bibliotheque", methods=["GET", "POST"])
def bibliotheque_page():
    """Photos de référence des pièces : source, licence, compatibilité vérifiée."""
    c = conn()
    if request.method == "POST":
        f = request.form
        if f.get("action") == "autoriser":
            ecrire(lambda cx: bibliotheque.autoriser_source(cx, f.get("source_nom", ""), f.get("preuve", "")),
                   lambda n: f"{n} photo(s) passée(s) en usage commercial autorisé.")
        elif f.get("action") == "importer":
            resultat, erreur = ecrire(lambda cx: bibliotheque.importer(cx, _dossier_photos()), None)
            if resultat:
                flash(f"{resultat['ajoutees']} photo(s) ajoutée(s), {resultat['deja']} déjà présente(s)"
                      + (f", {len(resultat['erreurs'])} non récupérée(s)." if resultat["erreurs"] else "."),
                      "ok" if resultat["ajoutees"] or not resultat["erreurs"] else "attention")
                for message in resultat["erreurs"][:8]:
                    flash(message, "erreur")
        else:
            fichier = request.files.get("photo")
            ecrire(lambda cx: bibliotheque.ajouter_fichier(
                cx, _dossier_photos(), f.get("categorie_code"), f.get("nom"), fichier.read() if fichier else b"",
                f.get("references"), f.get("numero_661") or None), "Photo de référence ajoutée.")
        return redirect(url_for("stock.bibliotheque_page", type=request.args.get("type", "")))
    _biblio_a_jour(c)
    filtre = {"type": request.args.get("type", ""), "reference": (request.args.get("reference") or "").strip().upper(),
              "q": (request.args.get("q") or "").strip()}
    photos_ref = []
    if filtre["type"] or filtre["reference"]:
        sql, args = "SELECT * FROM bibliotheque_photos WHERE 1 = 1", []
        if filtre["type"]:
            sql += " AND categorie_code = ?"
            args.append(filtre["type"])
        if filtre["reference"]:
            sql += " AND (',' || references_verifiees || ',') LIKE ?"
            args.append(f"%,{filtre['reference']},%")
        photos_ref = c.execute(sql + " ORDER BY categorie_code, nom LIMIT 600", args).fetchall()
    catalogue = bibliotheque.lire_catalogue()
    return render_template(
        "bibliotheque.html", photos_ref=photos_ref, modeles=bibliotheque.modeles(c),
        filtre=filtre, bilan=bibliotheque.bilan(c), categories=services.categories(c), USAGES=bibliotheque.USAGES,
        noms_categories={x["code"]: x["nom"] for x in services.categories(c, actives_seulement=False)},
        catalogue=catalogue, a_importer=c.execute("SELECT COUNT(*) FROM bibliotheque_photos WHERE fichier IS NULL").fetchone()[0],
        sources=[r[0] for r in c.execute("SELECT DISTINCT source_nom FROM bibliotheque_photos ORDER BY 1")])


@bp.route("/bibliotheque/modele/<reference>")
def bibliotheque_modele(reference):
    """Un modèle (A1706, iPhone 13…) : tous ses composants, chacun avec sa photo."""
    c = conn()
    _biblio_a_jour(c)
    reference = reference.upper()
    groupes = bibliotheque.pour_modele(c, reference)
    if not groupes:
        abort(404)
    nom = bibliotheque.nom_modele(reference) if reference.startswith("IPHONE") else apple.noms_references(c).get(reference, reference)
    return render_template("bibliotheque_modele.html", reference=reference, nom=nom, groupes=groupes,
                           USAGES=bibliotheque.USAGES)


@bp.route("/bibliotheque/<int:photo_id>/image")
def bibliotheque_image(photo_id):
    c = conn()
    ligne = c.execute("SELECT * FROM bibliotheque_photos WHERE id = ?", (photo_id,)).fetchone()
    if not ligne:
        abort(404)
    fichier = bibliotheque.fichier_local(c, _dossier_photos(), ligne)   # téléchargée la 1re fois, gardée sur le PC
    if not fichier:
        # Pas encore téléchargée (hors ligne) : une vignette neutre plutôt qu'une image cassée.
        vignette = ('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200" viewBox="0 0 200 200">'
                    '<rect width="200" height="200" fill="#eef0f3"/><text x="100" y="96" font-family="sans-serif" '
                    'font-size="13" fill="#667085" text-anchor="middle">Photo pas encore</text><text x="100" y="114" '
                    'font-family="sans-serif" font-size="13" fill="#667085" text-anchor="middle">téléchargée</text></svg>')
        return Response(vignette, mimetype="image/svg+xml", headers={"Cache-Control": "no-store"})
    if fichier != ligne["fichier"]:
        c.commit()
    return send_from_directory(_dossier_photos() / bibliotheque.SOUS_DOSSIER, fichier, max_age=86400)


@bp.route("/macs/<code>/gabarit", methods=["POST"])
def mac_gabarit(code):
    """Applique un gabarit enregistré au formulaire de démontage de ce Mac (sans valider)."""
    c = conn()
    m = _mac_ou_404(code)
    g = _ou_404(c.execute("SELECT * FROM gabarits WHERE id = ?", (request.form.get("gabarit", "0"),)).fetchone())
    # Mêmes règles que le démontage en série : le diagnostic de ce Mac a le dernier mot.
    plan, decisions, _ = atelier.decisions_masse(c, m, json.loads(g["decisions"]))
    for ligne in plan:
        d = decisions[ligne["id"]]
        ligne.update(decision=d["decision"], grade=d.get("grade") or ligne["grade"], origine=d.get("origine") or "inconnue")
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

def _nom_categorie(c, code):
    r = c.execute("SELECT nom FROM categories WHERE code = ?", (code,)).fetchone()
    return r["nom"] if r else code


def _lire_perso(f, candidats_codes: set[str]) -> dict:
    """Choix propres à certains Mac : gardés dans un champ caché, modifiés dans les Mac ouverts."""
    try:
        perso = json.loads(f.get("perso") or "{}")
    except ValueError:
        perso = {}
    perso = {m: {k: v for k, v in d.items() if isinstance(v, dict)} for m, d in perso.items()
             if m in candidats_codes and isinstance(d, dict)}
    for mac in f.getlist("ouvert"):
        if mac not in candidats_codes:
            continue
        propres = {}
        prefixe = f"p_{mac}_"
        for cle in f:
            if cle.startswith(prefixe):
                code = cle[len(prefixe):]
                d, g = f.get(cle), f.get(f"pg_{mac}_{code}")
                if d or g:
                    propres[code] = {k: v for k, v in (("decision", d), ("grade", g)) if v}
        if propres:
            perso[mac] = propres
        else:
            perso.pop(mac, None)
    return perso


def _lignes_perso(c, mac, modele_decisions, perso_mac) -> list[dict]:
    plan, decisions, _ = atelier.decisions_masse(c, mac, modele_decisions, perso_mac)
    return [{"code": l["code"], "nom": l["nom"], "parent": l["parent"], "etat": l["etat"], "point": l["point"],
             "decision": decisions[l["id"]]["decision"], "grade": decisions[l["id"]].get("grade"),
             "verrouillee": l["verrouillee"], "perso": (perso_mac or {}).get(l["code"], {})} for l in plan]


@bp.route("/demontage/masse", methods=["GET", "POST"])
def demontage_masse():
    c = conn()
    source = services.mac_par_code(c, (request.values.get("source") or "").upper()) if request.values.get("source") else None
    gabarit = None
    if request.values.get("gabarit", "").isdigit():
        gabarit = c.execute("SELECT * FROM gabarits WHERE id = ?", (int(request.values["gabarit"]),)).fetchone()
    if request.values.get("source") and not source:
        flash(f"{request.values.get('source').upper()} : Mac introuvable.", "erreur")
        return redirect(url_for("stock.demontage_liste"))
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
    if source:
        candidats = [m for m in candidats if m["code"] != source["code"]]
    codes_candidats = {m["code"] for m in candidats}

    categories = {r["code"]: r for r in c.execute("SELECT * FROM categories")}
    f = request.form
    perso: dict = {}
    ouverts: list[str] = []
    if request.method == "POST":
        # Choix du modèle, modifiables avant d'appliquer
        for code in list(modele_decisions):
            if f.get(f"decision_{code}"):
                modele_decisions[code] = {"decision": f.get(f"decision_{code}"), "grade": f.get(f"grade_{code}") or None,
                                          "origine": f.get(f"origine_{code}") or "inconnue",
                                          "quantite": modele_decisions[code].get("quantite") or 1}
        perso = _lire_perso(f, codes_candidats)
        ouverts = [m for m in f.getlist("ouvert") if m in codes_candidats]
        choisis = set(f.getlist("cible"))
    else:
        # Par défaut : les Mac diagnostiqués et pas encore démontés. Les autres se cochent à la main.
        choisis = {m["code"] for m in candidats if m["diagnostic_le"] and not m["nb_pieces"]}
    action = f.get("action", "")
    if action.startswith("ouvrir:") and action[7:] in codes_candidats and action[7:] not in ouverts:
        ouverts.append(action[7:])
    elif action.startswith("fermer:"):
        ouverts = [m for m in ouverts if m != action[7:]]
    elif action.startswith("annuler:"):
        perso.pop(action[8:], None)
        ouverts = [m for m in ouverts if m != action[8:]]
    elif action == "grouper":
        piece, d, g = f.get("groupe_piece"), f.get("groupe_decision"), f.get("groupe_grade")
        coches = [m for m in candidats if m["code"] in choisis]
        if not piece or not (d or g):
            flash("Choisissez la pièce et ce qu'elle devient (ou son grade).", "erreur")
        elif not coches:
            flash("Cochez les Mac concernés.", "erreur")
        else:
            for m in coches:
                perso.setdefault(m["code"], {})[piece] = {k: v for k, v in (("decision", d), ("grade", g)) if v}
            flash(f"{_nom_categorie(c, piece)} : choix appliqué à {len(coches)} Mac. Vérifiez l'aperçu puis validez.", "ok")

    # « Grade de chaque Mac » : chaque Mac noté A, B ou C donne son grade à ses pièces (coché d'office
    # dès qu'un Mac de la liste a un grade) ; jamais enregistré dans un gabarit.
    grade_du_mac = (f.get("grade_du_mac") == "1") if request.method == "POST" \
        else any((m["grade"] or "") in ("A", "B", "C") for m in candidats)
    decisions_appliquees = {k: {**v, "grade_du_mac": True} for k, v in modele_decisions.items()} if grade_du_mac \
        else modele_decisions

    cibles = [m for m in candidats if m["code"] in choisis]
    preuve, confirmee = f.get("preuve_origine"), f.get("origine_confirmee") == "1"
    if action == "appliquer":
        if not cibles:
            flash("Cochez au moins un Mac.", "erreur")
        else:
            attendu = f.get("empreinte", "")

            def valider(cx):
                resultats = atelier.appliquer_en_masse(cx, operateur(), decisions_appliquees, cibles, preuve, confirmee,
                                                       perso=perso, imprimer=False)
                for r in resultats:
                    r["details"] = atelier._details_crees(cx, r["crees"], set())
                if atelier.empreinte_resultats(resultats) != attendu:
                    raise services.ErreurMetier(
                        "Quelque chose a changé depuis l'écran de contrôle (diagnostic, autre poste, choix modifié) : "
                        "rien n'a été fait. Vérifiez le nouvel aperçu ci-dessous puis validez de nouveau.")
                atelier._imprimer_nouvelles(cx, operateur(), [{"code": d["code"], "statut": d["statut"]}
                                                               for r in resultats for d in r["details"]])
                if f.get("nom_gabarit", "").strip():
                    cx.execute("INSERT INTO gabarits (nom, reference, decisions, mac_source, cree_le, maj_le)"
                               " VALUES (?, ?, ?, ?, ?, ?)",
                               (f.get("nom_gabarit").strip(), source["reference"] if source else gabarit["reference"],
                                json.dumps({k: {**v, "origine": "inconnue" if v.get("origine") == "apple" else v.get("origine")}
                                            for k, v in modele_decisions.items()}),
                                source["code"] if source else None, services.maintenant(), services.maintenant()))
                if gabarit and f.get("maj_gabarit") == "1":
                    cx.execute("UPDATE gabarits SET decisions = ?, maj_le = ? WHERE id = ?",
                               (json.dumps({k: {**v, "origine": "inconnue" if v.get("origine") == "apple" else v.get("origine")}
                                            for k, v in modele_decisions.items()}), services.maintenant(), gabarit["id"]))
                return resultats
            resultats, erreur = ecrire(valider)
            if not erreur:
                crees = sum(len(r["crees"]) for r in resultats)
                flash(f"{sum(1 for r in resultats if r['ok'])} Mac démonté(s), {crees} pièce(s) créée(s)"
                      + (" — étiquettes envoyées à l'imprimante." if crees else "."), "ok")
                return render_template("demontage_resultat.html", resultats=resultats, source=source, gabarit=gabarit,
                                       resumer_exceptions=atelier.resumer_exceptions)

    simulation = atelier.simuler_en_masse(c, operateur(), decisions_appliquees, cibles, perso, preuve, confirmee) if cibles else None
    par_mac = {r["mac"]: r for r in simulation["resultats"]} if simulation else {}
    differences = atelier.differences_de_configuration(candidats, source)
    ordre = sorted(modele_decisions, key=lambda k: categories[k]["ordre"] if k in categories else 999)
    pieces_groupees = [categories[k] for k in ordre if k in categories]
    return render_template(
        "demontage_masse.html", source=source, gabarit=gabarit, portee=portee, selection=",".join(selection),
        lignes=[{"code": k, "categorie": categories.get(k), **modele_decisions[k],
                 "secondaire": k in atelier.RAREMENT_VENDUES
                 and modele_decisions[k].get("decision") in ("ensemble", "non_recupere")}
                for k in ordre if k in categories],
        candidats=candidats, choisis=choisis, simulation=simulation, par_mac=par_mac, differences=differences,
        perso=perso, perso_json=json.dumps(perso, ensure_ascii=False), ouverts=ouverts,
        editeurs={m["code"]: _lignes_perso(c, m, modele_decisions, perso.get(m["code"])) for m in candidats
                  if m["code"] in ouverts},
        pieces_groupees=pieces_groupees, preuve=preuve or "", confirmee=confirmee, grade_du_mac=grade_du_mac,
        nb_avec_grade=sum(1 for m in candidats if (m["grade"] or "") in ("A", "B", "C")),
        resumer_exceptions=atelier.resumer_exceptions,
        nb_differents=sum(1 for m in cibles if differences.get(m["code"])),
        nb_non_diag=sum(1 for m in cibles if not m["diagnostic_le"]),
        cibles_compte={p: len(atelier.macs_cibles(c, source, p)) for p in ("modele", "config", "lot")} if source else {},
    )


# --------------------------------------------------------------------------
# Modification groupée d'une pièce sur des Mac déjà démontés
# --------------------------------------------------------------------------

@bp.route("/demontage/modifier-piece", methods=["GET", "POST"])
def demontage_modifier_piece():
    c = conn()
    v = request.values
    filtre = {"lot": v.get("lot", ""), "reference": (v.get("reference") or "").strip().upper()}
    sql = SQL_MACS + " WHERE EXISTS (SELECT 1 FROM demontages d WHERE d.mac_id = m.id) AND m.statut != 'piece_seule'"
    args: list = []
    codes_demandes = [x.strip().upper() for x in ",".join(v.getlist("codes")).split(",") if x.strip()]
    if filtre["lot"]:
        sql += " AND l.code = ?"
        args.append(filtre["lot"])
    if filtre["reference"]:
        sql += " AND m.reference = ?"
        args.append(filtre["reference"])
    if codes_demandes and not (filtre["lot"] or filtre["reference"]) and request.method == "GET":
        sql += f" AND m.code IN ({','.join('?' * len(codes_demandes))})"
        args += codes_demandes
    macs = c.execute(sql + " ORDER BY m.id DESC LIMIT 400", args).fetchall()
    choisis = set(v.getlist("cible")) if request.method == "POST" else set(codes_demandes or [m["code"] for m in macs])
    cibles = [m for m in macs if m["code"] in choisis]
    piece, decision, grade = v.get("piece", ""), v.get("decision", ""), v.get("grade", "")
    types = c.execute("SELECT DISTINCT c.* FROM categories c JOIN demontages d ON d.categorie_id = c.id"
                      " JOIN macs m ON m.id = d.mac_id ORDER BY c.ordre").fetchall()
    apercu = None
    if request.method == "POST" and v.get("action") in ("apercu", "valider"):
        if not cibles:
            flash("Cochez au moins un Mac.", "erreur")
        elif not piece or not (decision or grade):
            flash("Choisissez la pièce et ce qu'elle devient (ou son nouveau grade).", "erreur")
        elif v.get("action") == "valider":
            resultats, erreur = ecrire(lambda cx: atelier.modifier_piece_sur_macs(
                cx, operateur(), cibles, piece, decision or None, grade or None),
                lambda r: f"{_nom_categorie(c, piece)} modifiée sur {sum(1 for x in r if x['ok'])} Mac"
                          + (f" — {sum(1 for x in r if not x['ok'])} Mac non modifié(s), voir le détail." if any(not x['ok'] for x in r) else "."))
            if not erreur:
                return render_template("demontage_modifier_piece.html", macs=macs, choisis=choisis, types=types,
                                       piece=piece, decision=decision, grade=grade, filtre=filtre, apercu=resultats,
                                       fait=True, lots=services.lots(c))
        else:
            try:
                apercu = atelier.simuler(c, atelier.modifier_piece_sur_macs, operateur(), cibles, piece,
                                         decision or None, grade or None, imprimer=False)
            except services.ErreurMetier as e:
                flash(str(e), "erreur")
    return render_template("demontage_modifier_piece.html", macs=macs, choisis=choisis, types=types, piece=piece,
                           decision=decision, grade=grade, filtre=filtre, apercu=apercu, fait=False, lots=services.lots(c))


@bp.route("/gabarits/<int:gid>/supprimer", methods=["POST"])
def gabarit_supprimer(gid):
    ecrire(lambda c: atelier.supprimer_gabarit(c, gid), "Gabarit supprimé.")
    return redirect(retour_sur(url_for("stock.demontage_liste")))


# --------------------------------------------------------------------------
# Produits récupérés (groupes de pièces identiques)
# --------------------------------------------------------------------------

CLES_FILTRE_PRODUITS = ("q", "categorie", "reference", "grade", "annonce", "tout")


def _filtre_produits() -> dict:
    """Filtre de la page Pièces : celui de l'adresse, sinon le dernier utilisé (gardé pour revenir à la liste
    et pour « Suivant » sur la fiche d'un produit)."""
    if request.args.get("reset"):
        session.pop("filtre_produits", None)
        return {k: "" for k in CLES_FILTRE_PRODUITS}
    if any(k in request.args for k in CLES_FILTRE_PRODUITS):
        f = {k: request.args.get(k, "").strip() for k in CLES_FILTRE_PRODUITS}
        session["filtre_produits"] = f
        return f
    return {k: "" for k in CLES_FILTRE_PRODUITS} | dict(session.get("filtre_produits") or {})


def _lister_filtre(c, f: dict):
    return produits.lister(c, f.get("q", ""), f.get("categorie", ""), f.get("reference", ""), f.get("grade", ""),
                           f.get("tout") != "1", f.get("annonce", ""))


def _voisins_filtre(c, pr):
    """Précédent / Suivant dans la liste filtrée de la page Pièces (même ordre qu'à l'écran)."""
    f = session.get("filtre_produits")
    if f and any(f.get(k) for k in CLES_FILTRE_PRODUITS):
        codes = [r["code"] for r in _lister_filtre(c, f)]
        if pr["code"] in codes:
            if len(codes) < 2:
                return None
            i = codes.index(pr["code"])
            return {"precedente": codes[i - 1] if i > 0 else None,
                    "suivante": codes[i + 1] if i + 1 < len(codes) else None, "rang": i + 1, "total": len(codes),
                    "filtre": True}
    return produits.voisins(c, pr)


@bp.route("/produits", endpoint="produits")
def produits_page():
    c = conn()
    f = _filtre_produits()
    filtre = {k: f.get(k, "") for k in ("q", "categorie", "reference", "grade", "annonce")}
    tout = f.get("tout") == "1"
    p661 = apple.piece_661(filtre["q"])
    if p661 and p661["references"]:  # 661-… cherché : les écrans des références qu'il désigne
        filtre["categorie"] = p661["piece"]
        liste = [x for ref in p661["references"] for x in produits.lister(
            c, "", filtre["categorie"], ref, filtre["grade"], not tout, filtre["annonce"])]
        flash(apple.decrire_661(p661), "info")
    else:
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
            ecrire(lambda cx: photos.verser_a_la_phototheque(cx, pr),
                   lambda n: f"{n} photo(s) ajoutée(s) à la photothèque : elles serviront aux produits strictement identiques"
                             " (mêmes caractéristiques, même grade, même origine).")
        elif action == "reprendre":
            f = request.form
            ecrire(lambda cx: photos.reprendre(cx, pr, f.get("source", ""), f.get("source_id", ""), bool(f.get("confirme"))),
                   lambda n: f"{n} photo(s) reprise(s) pour {pr['code']}." if n else "Ces photos sont déjà sur le produit.")
        return redirect(url_for("stock.produit", code=pr["code"]))
    liste_photos, provenance = photos.pour_produit(c, pr)
    params = services.parametres(c)
    photos_produit = photos.de_produit(c, pr["id"])
    return render_template(
        "produit.html", pr=pr, voisines=_voisins_filtre(c, pr), sku_annonce=_sku_annonce(c, pr), douteuses=photos.captures([*photos_produit, *liste_photos], _dossier_photos()), pieces=produits.pieces_du_groupe(c, pr["groupe_id"], ("en_stock", "reservee", "interne")),
        vendues=produits.pieces_du_groupe(c, pr["groupe_id"], ("vendue",)),
        caracteristiques=produits.caracteristiques(c, pr), photos_produit=photos_produit,
        photos_annonce=liste_photos, provenance=provenance,
        propositions=photos.propositions(c, pr) if not liste_photos or provenance != "produit" else [],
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
        "lib_cle": f.get("cle") or None,
    }
    if request.method == "POST":
        if not cible["lib_categorie_id"]:
            return jsonify({"ok": False, "message": "Choisissez le type de pièce."}), 400
        return recevoir_photos("LIB", None, **cible)
    jeux = c.execute(
        "SELECT ph.lib_categorie_id, c.nom AS categorie, ph.lib_reference, ph.lib_couleur, ph.lib_grade, ph.lib_cle,"
        " COUNT(*) AS n, MIN(ph.id) AS premiere, (SELECT g.libelle FROM groupes g WHERE g.cle = ph.lib_cle) AS libelle"
        " FROM photos ph JOIN categories c ON c.id = ph.lib_categorie_id"
        " GROUP BY ph.lib_categorie_id, ph.lib_reference, ph.lib_couleur, ph.lib_grade, ph.lib_cle"
        " ORDER BY c.ordre, ph.lib_reference").fetchall()
    return render_template(
        "phototheque.html", jeux=jeux, cible=cible,
        photos_cible=photos.bibliotheque(c, cible["lib_categorie_id"], cible["lib_reference"], cible["lib_couleur"],
                                         cible["lib_grade"], cible["lib_cle"]) if cible["lib_categorie_id"] else [],
        libelle_cible=c.execute("SELECT libelle FROM groupes WHERE cle = ?", (cible["lib_cle"],)).fetchone()
        if cible["lib_cle"] else None,
        categories=services.categories(c), references=apple.references(c),
        couleurs=[r["couleur"] for r in apple.toutes_couleurs(c)],
    )


@bp.route("/photos/manquantes", methods=["GET", "POST"])
def photos_manquantes():
    """Produits à vendre sans photo utilisable, avec les photos strictement identiques qu'on peut reprendre."""
    c = conn()
    if request.method == "POST":
        def tout_reprendre(cx):
            faits = 0
            for x in photos.manquantes(cx):
                if x["identique"]:
                    photos.reprendre(cx, x["pr"], x["identique"]["source"], x["identique"]["id"])
                    faits += 1
            return faits
        ecrire(tout_reprendre, lambda n: f"Photos identiques reprises pour {n} produit(s).")
        return redirect(url_for("stock.photos_manquantes"))
    lignes = photos.manquantes(c)
    return render_template("photos_manquantes.html", lignes=lignes,
                           avec_identique=sum(1 for x in lignes if x["identique"]),
                           defauts=sum(1 for x in lignes if x["unique"]))


# --------------------------------------------------------------------------
# Pièces physiques
# --------------------------------------------------------------------------

def _sku_annonce(c, pr) -> dict:
    from .ebay import produits_ebay
    return {"sku": produits_ebay.sku_de(c, pr), "prix_conseille": produits_ebay.prix_conseille(pr)}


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


@bp.route("/pieces/ajouter", methods=["GET", "POST"])
def piece_ajouter():
    """Pièce achetée seule : ni palette ni facture (eBay, Leboncoin, particulier…)."""
    c = conn()
    f = request.form
    if request.method == "POST":
        resultat, erreur = ecrire(
            lambda cx: atelier.ajouter_piece_seule(
                cx, operateur(), f.get("categorie_id"), f.get("reference"), f.get("quantite") or 1,
                f.get("etat_technique") or "fonctionnel", f.get("grade_esthetique"), f.get("origine") or "inconnue",
                f.get("preuve"), f.get("couleur"), f.get("provenance"), f.get("date_achat"), f.get("prix_achat"),
                f.get("note"), imprimer=f.get("imprimer") == "1"),
            lambda r: f"{len(r['pieces'])} pièce(s) ajoutée(s) : {', '.join(r['pieces'])}"
                      + (f" — {r['reference']} lue depuis le numéro Apple {r['p661']['numero']}" if r.get("p661") else ""))
        if not erreur:
            return redirect(url_for("stock.piece", code=resultat["pieces"][0]))
    # Un numéro Apple 661-… passé dans l'adresse (depuis la recherche) choisit l'écran et la référence.
    saisie = (f.get("reference") or request.args.get("reference") or "").strip()
    p661 = apple.piece_661(saisie)
    categorie_defaut = f.get("categorie_id") or request.args.get("categorie", "")
    if p661 and p661["piece"] and not categorie_defaut:
        trouve = c.execute("SELECT id FROM categories WHERE code = ?", (p661["piece"],)).fetchone()
        categorie_defaut = str(trouve["id"]) if trouve else ""
    return render_template(
        "piece_ajouter.html", categories=services.categories(c), references=apple.references(c),
        couleurs=apple.toutes_couleurs(c), fournisseurs=services.fournisseurs(c), valeurs=f, saisie=saisie,
        categorie_defaut=categorie_defaut, p661=p661, ETATS_TECHNIQUES=atelier.ETATS_TECHNIQUES,
        aujourd_hui=date.today().isoformat(),
        imprimer_defaut=services.parametres(c).get("impression_auto", "1") == "1")


@bp.route("/pieces/<code>", methods=["GET", "POST"])
def piece(code):
    c = conn()
    p = _ou_404(services.piece_par_code(c, code.upper()))
    if request.method == "POST":
        f = request.form
        if f.get("rapide"):  # depuis la page produit : seulement fonctionnement et grade
            ecrire(lambda cx: atelier.modifier_piece(cx, operateur(), p, f.get("grade") or None,
                                                     etat_technique=f.get("etat_technique") or None),
                   f"{p['code']} modifiée.")
        else:
            ecrire(lambda cx: atelier.modifier_piece(cx, operateur(), p, f.get("grade"), f.get("origine"), f.get("preuve"),
                                                     f.get("dommage") == "1", f.get("dommage_note"), f.get("description"),
                                                     etat_technique=f.get("etat_technique") or None),
                   "Fiche enregistrée.")
        return redirect(retour_sur(url_for("stock.piece", code=p["code"])))
    from .ebay import annonces as ebay_annonces
    from .web import _diagnostic_piece
    photos_piece = photos.de_piece(c, p["id"])
    return render_template(
        "piece.html", piece=p, trace=services.trace_piece(p), attrs=produits.lire_attributs(p),
        voisines=atelier.voisines(c, p),
        photos_reference=(_biblio_a_jour(c), bibliotheque.pour_piece(c, p))[1], USAGES_BIBLIO=bibliotheque.USAGES,
        bilan_suppression=suppression.bilan_piece(c, p),
        historique=services.historique(c, p["code"], 50), photos_piece=photos_piece,
        douteuses=photos.captures(photos_piece, _dossier_photos()),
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
    if request.method == "POST" and request.form.get("action") == "ranger_choisi":
        ecrire(lambda cx: services.ranger_dans_bac_choisi(cx, operateur(), request.form.getlist("pieces"),
                                                          request.form.get("bac", "")),
               lambda r: f"{len(r['rangees'])} pièce(s) rangée(s) dans {r['bac']}" + (" (bac créé)" if r["cree"] else "")
                         + (f" ; {len(r['numerotees'])} numérotée(s), nouvelle étiquette avec le numéro envoyée à l'imprimante."
                            if r["numerotees"] else "."))
        return redirect(url_for("stock.rangement") if request.form.get("retour") == "rangement" else url_for("stock.bacs"))
    if request.method == "POST":
        cat = request.form.get("categorie_id", "")
        nombre = request.form.get("nombre", "1")
        n = max(1, min(int(nombre) if nombre.isdigit() else 1, 50))
        codes, erreur = ecrire(
            lambda cx: [services.creer_bac(cx, operateur(), int(cat) if cat.isdigit() else None,
                                           request.form.get("emplacement"), None, request.form.get("zone"),
                                           request.form.get("capacite"),
                                           nom=(request.form.get("nom") or "") if n == 1 else "")
                        for _ in range(n)],
            lambda codes: f"Bac(s) créé(s) : {', '.join(codes)}.")
        retour = url_for("stock.rangement") if request.form.get("retour") == "rangement" else url_for("stock.bacs")
        if not erreur and request.form.get("imprimer") == "1":
            return _imprimer(codes, retour)
        return redirect(retour)
    lignes = c.execute(
        "SELECT b.*, c.nom AS categorie,"
        " (SELECT COUNT(*) FROM pieces p WHERE p.bac_id = b.id AND p.statut IN ('en_stock', 'interne', 'reservee')) AS nb_pieces"
        " FROM bacs b LEFT JOIN categories c ON c.id = b.categorie_id ORDER BY b.zone, b.emplacement, c.ordre, b.code").fetchall()
    a_ranger = c.execute(services.SQL_PIECE + " WHERE p.statut IN ('en_stock', 'interne') AND p.bac_id IS NULL"
                         " ORDER BY p.id DESC LIMIT 200").fetchall()
    conseils = {p["code"]: services.bac_propose(c, p) for p in a_ranger[:40]}
    return render_template(
        "bacs.html", bacs=lignes, categories=services.categories(c), a_ranger=a_ranger, conseils=conseils,
        emplacements=services.emplacements_connus(c),
        zones=[r[0] for r in c.execute("SELECT DISTINCT zone FROM bacs WHERE zone IS NOT NULL AND zone != '' ORDER BY zone")],
    )


@bp.route("/rangement", methods=["GET", "POST"])
def rangement():
    """Étape Rangement : 1) scanner la pièce ou le produit, 2) scanner le bac, 3) enregistrer l'emplacement."""
    c = conn()
    article, bac_ = request.form.get("article", "").strip(), request.form.get("bac", "").strip()
    if request.method == "POST":
        r, erreur = ecrire(
            lambda cx: services.ranger_article(cx, operateur(), article, bac_),
            lambda r: (f"{r['article']['code']} rangé dans {r['bac']}"
                       + (f" — {r['emplacement']}" if r["emplacement"] else "")
                       + (f" ({len(r['rangees'])} pièce(s))" if r["article"]["type"] == "produit" else "")
                       + (" : déjà à cet emplacement." if not r["rangees"] else ".")))
        if not erreur:
            return redirect(url_for("stock.rangement"))
    derniers = c.execute("SELECT * FROM historique WHERE action = 'Rangée' ORDER BY id DESC LIMIT 8").fetchall()
    a_ranger = c.execute(services.SQL_PIECE + " WHERE p.statut IN ('en_stock', 'interne') AND p.bac_id IS NULL"
                         " ORDER BY p.id DESC LIMIT 200").fetchall()
    tous_bacs = c.execute(
        "SELECT b.*, c.nom AS categorie,"
        " (SELECT COUNT(*) FROM pieces p WHERE p.bac_id = b.id AND p.statut IN ('en_stock', 'interne', 'reservee')) AS nb_pieces"
        " FROM bacs b LEFT JOIN categories c ON c.id = b.categorie_id ORDER BY b.code").fetchall()
    return render_template("rangement.html", a_ranger=a_ranger, bacs=tous_bacs,
                           conseils={p["code"]: services.bac_propose(c, p) for p in a_ranger[:40]},
                           article=article if request.method == "POST" else "",
                           bac=bac_ if request.method == "POST" else "", derniers=derniers,
                           categories=services.categories(c), emplacements=services.emplacements_connus(c),
                           nb_bacs=c.execute("SELECT COUNT(*) FROM bacs").fetchone()[0])


@bp.route("/api/rangement/verifier", methods=["POST"])
def api_rangement_verifier():
    """Vérifie un scan du rangement sans rien écrire : l'article seul, ou l'article + le bac (compatibilité comprise)."""
    donnees = request.get_json(silent=True) or {}
    c = conn()
    try:
        article = services.article_a_ranger(c, str(donnees.get("article") or ""))
        if "bac" not in donnees:
            ou = ", ".join(article["bacs_actuels"]) or "aucun bac"
            texte = article["code"] + (f" — {len(article['pieces'])} pièce(s)" if article["type"] == "produit" else "")
            return jsonify({"ok": True, "code": article["code"], "message": f"{texte} · {article['nom']} · actuellement : {ou}"})
        r = atelier.simuler(c, services.ranger_article, operateur(), article["code"], str(donnees.get("bac") or ""))
    except ErreurMetier as exc:
        return jsonify({"ok": False, "message": str(exc)})
    deja = not r["rangees"]
    return jsonify({"ok": True, "code": r["bac"], "deja": deja,
                    "message": f"{r['bac']} — {r['emplacement'] or 'emplacement non défini'}"
                               + (" (déjà rangé ici)" if deja else "")})


@bp.route("/bacs/<code>")
def bac(code):
    c = conn()
    b = _ou_404(services.bac_par_code(c, code.upper()))
    pieces_ = c.execute(services.SQL_PIECE + " WHERE p.bac_id = ? AND p.statut IN ('en_stock', 'interne', 'reservee')"
                        " ORDER BY p.id", (b["id"],)).fetchall()
    return render_template(
        "bac.html", bac=b, pieces=pieces_, emplacements=services.emplacements_connus(c), reste=services.places_libres(c, b),
        historique=services.historique(c, b["code"], 50),
    )


@bp.route("/bacs/nouveaux", methods=["GET", "POST"])
def bacs_nouveaux():
    """Bacs créés pendant une réception : emplacement, type de pièce et nombre maximum de pièces."""
    c = conn()
    codes = [x for x in (request.values.get("codes") or "").upper().split(",") if x]
    retour = request.values.get("retour") or url_for("stock.bacs")
    if not retour.startswith("/"):
        retour = url_for("stock.bacs")
    bacs_ = [b for b in (services.bac_par_code(c, x) for x in codes) if b]
    if request.method == "POST":
        def enregistrer(cx):
            for b in bacs_:
                k = b["code"]
                cat = request.form.get(f"categorie_{k}") or ""
                cap = (request.form.get(f"capacite_{k}") or "").strip()
                cx.execute("UPDATE bacs SET emplacement = ?, zone = ?, categorie_id = ?, capacite = ? WHERE id = ?",
                           ((request.form.get(f"emplacement_{k}") or "").strip() or None,
                            (request.form.get(f"zone_{k}") or "").strip() or None,
                            int(cat) if cat.isdigit() else None, int(cap) if cap.isdigit() and int(cap) > 0 else None,
                            b["id"]))
                services.journaliser(cx, operateur(), k, "Bac complété", "Emplacement, contenu et capacité")
        ecrire(enregistrer, "Bacs enregistrés.")
        return redirect(retour)
    if not bacs_:
        return redirect(retour)
    return render_template("bacs_nouveaux.html", bacs=bacs_, retour=retour, codes=",".join(b["code"] for b in bacs_),
                           categories=c.execute("SELECT * FROM categories WHERE actif = 1 ORDER BY ordre").fetchall(),
                           emplacements=services.emplacements_connus(c))


@bp.route("/bacs/<code>/supprimer", methods=["POST"])
def bac_supprimer(code):
    _, erreur = ecrire(lambda c: services.supprimer_bac(c, operateur(), code.upper()), f"Bac {code.upper()} supprimé.")
    return redirect(url_for("stock.bac", code=code.upper()) if erreur else url_for("stock.bacs"))


@bp.route("/bacs/<code>/capacite", methods=["POST"])
def bac_capacite(code):
    ecrire(lambda c: services.changer_capacite(c, operateur(), code.upper(), request.form.get("capacite")),
           lambda cap: f"Bac {code.upper()} : capacité {cap} pièce(s)." if cap else f"Bac {code.upper()} : sans limite.")
    return redirect(url_for("stock.bac", code=code.upper()))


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
            _, erreur = ecrire(lambda cx: apple.charger_reference(cx, forcer=True))
            if not erreur:
                flash("Référence Apple rechargée : les fiches que vous avez modifiées sont conservées.", "ok")
        elif f.get("action") == "constat":
            _constat(f)
        return redirect(retour_sur(url_for("stock.apple")))
    famille = request.args.get("famille", "")
    etat = request.args.get("etat", "")
    q = request.args.get("q", "").strip()
    index = apple.index_recherche(c)
    tous = apple.modeles(c)
    fiabilite = {m["id"]: apple.bilan(apple.provenance(c, m)) for m in tous}
    stock_par_ref = {r[0]: r[1] for r in c.execute("SELECT reference, COUNT(*) FROM macs WHERE reference IS NOT NULL"
                                                   " GROUP BY reference")}
    filtres = {
        "a_confirmer": lambda m: fiabilite[m["id"]]["possible"] > 0,
        "manquantes": lambda m: fiabilite[m["id"]]["inconnu"] > 0,
        "verifies": lambda m: fiabilite[m["id"]]["possible"] == 0 and fiabilite[m["id"]]["inconnu"] == 0,
        "modifies": lambda m: bool(m["modifie"]),
        "en_stock": lambda m: m["reference"] in stock_par_ref,
    }
    lignes = apple.rechercher(c, q, index) if q else tous
    lignes = [m for m in lignes if (not famille or m["famille"] == famille) and (etat not in filtres or filtres[etat](m))]
    totaux = {s: sum(x[s] for x in fiabilite.values()) for s in apple.STATUTS}
    cartes = c.execute("SELECT COUNT(*) AS n, COUNT(numero) AS renseignees,"
                       " SUM(numero_statut = 'verifie') AS verifiees FROM apple_cartes_meres").fetchone()
    return render_template(
        "apple.html", modeles=lignes, nb_modeles=len(tous), famille=famille, filtre_etat=etat, q=q, familles=apple.FAMILLES,
        couleurs={m["id"]: apple.couleurs_de(c, m["reference"], m["id"]) for m in lignes},
        nb_processeurs={r[0]: r[1] for r in c.execute("SELECT modele_id, COUNT(*) FROM apple_processeurs GROUP BY modele_id")},
        toutes_couleurs=apple.toutes_couleurs(c), stock_par_ref=stock_par_ref, fiabilite=fiabilite, totaux=totaux,
        cartes=cartes, index=index, ecarts=apple.ecarts(c), absentes=apple.references_absentes(c),
        version_reference=c.execute("SELECT valeur FROM parametres WHERE cle = 'apple_reference_version'").fetchone(),
    )


def _constat(f) -> None:
    """Ajoute aux options d'un modèle une mémoire / un stockage constaté sur un Mac (avec confirmation)."""
    ecrire(lambda cx: apple.ajouter_constat(cx, operateur(), int(f.get("modele_id") or 0), f.get("champ", ""),
                                            f.get("valeur"), f.get("mac", "")),
           f"{f.get('valeur')} Go ajouté aux options (constaté sur {f.get('mac', '')}) : information « possible ».")


_CHAMPS_FICHE = ("reference", "famille", "pouces", "annee", "periode", "identifiant", "nom_apple", "ecran", "ram_options",
                 "ssd_options", "ram_soudee", "ssd_soude", "touch_bar", "touch_id", "wifi_carte", "ventilateur", "notes")


@bp.route("/apple/modeles/<int:modele_id>", methods=["GET", "POST"])
@bp.route("/apple/modeles/nouveau", methods=["GET", "POST"], defaults={"modele_id": None})
def apple_modele(modele_id):
    c = conn()
    m = _ou_404(apple.modele(c, modele_id)) if modele_id else None
    if request.method == "POST":
        f = request.form
        action = f.get("action")
        if action == "carte":
            ecrire(lambda cx: apple.enregistrer_numero_carte(cx, int(f.get("carte_id", "0")), f.get("numero"), f.get("note"),
                                                             f.get("lu") == "1", f.get("source")),
                   "Carte mère enregistrée.")
            return redirect(url_for("stock.apple_modele", modele_id=modele_id))
        if action == "qualifier":
            ecrire(lambda cx: apple.qualifier(cx, operateur(), modele_id, f.getlist("champs"), f.get("statut", ""),
                                              f.get("source_type", ""), f.get("source"), f.get("confiance") or None,
                                              f.get("date")),
                   lambda n: f"{n} information(s) mise(s) à jour : {apple.STATUTS.get(f.get('statut'), '').lower()}.")
            return redirect(url_for("stock.apple_modele", modele_id=modele_id) + "#fiabilite")
        if action == "constat":
            _constat(f)
            return redirect(url_for("stock.apple_modele", modele_id=modele_id))
        donnees = {k: f.get(k) for k in f}
        donnees["couleurs"] = f.getlist("couleurs")
        nouvel_id, erreur = ecrire(lambda cx: apple.enregistrer_modele(cx, donnees, modele_id, operateur()),
                                   "Fiche modèle enregistrée.")
        if not erreur:
            return redirect(url_for("stock.apple_modele", modele_id=nouvel_id))
        return redirect(url_for("stock.apple_modele", modele_id=modele_id) if modele_id
                        else url_for("stock.apple_modele", reference=f.get("reference", "")))
    # Nouveau modèle : pré-rempli depuis une référence vue en stock, ou en copie d'un modèle voisin.
    modele_source = apple.modele(c, request.args.get("depuis", type=int)) if not m and request.args.get("depuis") else None
    base = m or modele_source
    prerempli = {k: base[k] for k in _CHAMPS_FICHE} if base else {}
    if not m:
        prerempli["reference"] = (request.args.get("reference") or prerempli.get("reference") or "").upper()
        if modele_source:  # l'année et la période sont à saisir : c'est ce qui distingue le nouveau modèle
            prerempli.update(annee=None, periode=None, identifiant=None, nom_apple=None)
    procs = apple.processeurs(c, base["id"]) if base else []
    valeurs = apple.valeurs_champs(c, m) if m else {}
    return render_template(
        "apple_modele.html", m=m, f=prerempli, modele_source=modele_source, familles=apple.FAMILLES,
        toutes_couleurs=apple.toutes_couleurs(c),
        couleurs=apple.couleurs_de(c, base["reference"], base["id"]) if base else [],
        processeurs=procs, cartes=apple.cartes_meres(c, modele_id) if m else [],
        texte_processeurs="\n".join(f"{p['nom']} | {p['frequence_ghz'] or ''} | {p['coeurs'] or ''}".rstrip(" |")
                                    for p in procs),
        pieces=apple.pieces_applicables(c, m) if m else [],
        macs=c.execute("SELECT COUNT(*) FROM macs WHERE modele_id = ?", (modele_id,)).fetchone()[0] if m else 0,
        provenance=apple.provenance(c, m, valeurs) if m else [], STATUTS_APPLE=apple.STATUTS,
        TYPES_SOURCE=apple.TYPES_SOURCE, TYPES_CHOISIS=apple.TYPES_CHOISIS, CONFIANCES=apple.CONFIANCES,
        ecarts=apple.ecarts(c, modele_id) if m else [], aujourdhui=date.today().isoformat(),
        historique=c.execute("SELECT * FROM historique WHERE objet = ? AND action = 'Base Apple' ORDER BY id DESC LIMIT 30",
                             (m["reference"],)).fetchall() if m else [],
        nom_processeur=apple.nom_processeur, options=apple.options,
    )


# --------------------------------------------------------------------------
# Suppression (Mac, palette, pièce) : garde-fous dans suppression.py, sauvegarde avant
# --------------------------------------------------------------------------

def _dossier_donnees() -> Path:
    return Path(current_app.config["DOSSIER_DONNEES"])


@bp.route("/macs/<code>/supprimer", methods=["POST"])
def mac_supprimer(code):
    m = _mac_ou_404(code)
    lot_ = conn().execute("SELECT code FROM lots WHERE id = ?", (m["lot_id"],)).fetchone()
    b, erreur = ecrire(lambda c: suppression.supprimer_mac(c, operateur(), m, _dossier_donnees()),
                       lambda b: f"{m['code']} supprimé" + (f" avec ses {b['pieces']} pièce(s)" if b["pieces"] else "")
                       + ". Une sauvegarde a été faite juste avant.")
    if erreur:
        return redirect(url_for("stock.mac", code=m["code"]))
    return redirect(url_for("stock.lot", code=lot_["code"]) if lot_ else url_for("stock.macs"))


@bp.route("/lots/<code>/supprimer-macs", methods=["POST"])
def lot_supprimer_macs(code):
    c = conn()
    lot_ = _ou_404(services.lot_par_code(c, code.upper()))
    codes = [x.strip().upper() for x in request.form.getlist("codes") if x.strip()]
    macs_ = [m for m in (c.execute("SELECT * FROM macs WHERE code = ? AND lot_id = ?", (x, lot_["id"])).fetchone()
                         for x in codes) if m]
    ecrire(lambda cx: suppression.supprimer_macs(cx, operateur(), macs_, _dossier_donnees()),
           lambda faits: f"{len(faits)} Mac supprimé(s). Une sauvegarde a été faite juste avant.")
    return redirect(url_for("stock.lot", code=lot_["code"]))


@bp.route("/lots/<code>/supprimer", methods=["POST"])
def lot_supprimer(code):
    lot_ = _ou_404(services.lot_par_code(conn(), code.upper()))
    _, erreur = ecrire(lambda c: suppression.supprimer_lot(c, operateur(), lot_, _dossier_donnees()),
                       lambda b: f"Palette {lot_['code']} supprimée ({b['macs']} Mac, {b['pieces']} pièce(s)). "
                                 "Une sauvegarde a été faite juste avant.")
    if erreur:
        return redirect(url_for("stock.lot", code=lot_["code"]))
    return redirect(url_for("stock.lots"))


@bp.route("/lots/supprimer", methods=["POST"])
def lots_supprimer():
    """Palettes cochées dans la liste : supprimées d'un coup (une sauvegarde juste avant)."""
    c = conn()
    lots_ = [x for x in (services.lot_par_code(c, code.upper()) for code in request.form.getlist("lots") if code) if x]
    if not lots_:
        flash("Cochez les palettes à supprimer.", "erreur")
        return redirect(url_for("stock.lots"))
    r, erreur = ecrire(lambda cx: suppression.supprimer_lots(cx, operateur(), lots_, _dossier_donnees()))
    if not erreur:
        if r["faits"]:
            flash(f"{len(r['faits'])} palette(s) supprimée(s). Une sauvegarde a été faite juste avant.", "ok")
        for m in r["refus"][:10]:
            flash(m, "erreur")
    return redirect(url_for("stock.lots"))


@bp.route("/bacs/supprimer", methods=["POST"])
def bacs_supprimer():
    """Bacs cochés (Rangement → Mes bacs) : supprimés d'un coup, sauf ceux qui contiennent des pièces."""
    codes = [x for x in request.form.getlist("bacs") if x]
    if not codes:
        flash("Cochez les bacs à supprimer.", "erreur")
        return redirect(retour_sur(url_for("stock.rangement")))

    def faire(cx):
        faits, refus = [], []
        for code in codes:
            try:
                cx.execute("SAVEPOINT bac")
                services.supprimer_bac(cx, operateur(), code)
                cx.execute("RELEASE bac")
                faits.append(code)
            except ErreurMetier as exc:
                cx.execute("ROLLBACK TO bac")
                cx.execute("RELEASE bac")
                refus.append(str(exc))
        return faits, refus
    r, erreur = ecrire(faire)
    if not erreur:
        faits, refus = r
        if faits:
            flash(f"{len(faits)} bac(s) supprimé(s).", "ok")
        for m in refus[:10]:
            flash(m, "erreur")
    return redirect(retour_sur(url_for("stock.rangement")))


@bp.route("/pieces/<code>/supprimer", methods=["POST"])
def piece_supprimer(code):
    c = conn()
    p = _ou_404(services.piece_par_code(c, code.upper()))
    mac_ = c.execute("SELECT code FROM macs WHERE id = ?", (p["mac_id"],)).fetchone()
    _, erreur = ecrire(lambda cx: suppression.supprimer_piece(cx, operateur(), p, _dossier_donnees()),
                       f"{p['code']} supprimée. Une sauvegarde a été faite juste avant.")
    if erreur:
        return redirect(url_for("stock.piece", code=p["code"]))
    return redirect(url_for("stock.mac", code=mac_["code"]) if mac_ else url_for("stock.accueil"))


# --------------------------------------------------------------------------
# Contrôle à la chaîne (écrans, top cases reçus seuls) : grade, défauts, photos, suivant
# --------------------------------------------------------------------------

TYPES_CONTROLE = ("ECR", "TC")


def _contexte_controle(c, type_code, lot_code):
    lot = services.lot_par_code(c, lot_code) if lot_code else None
    return lot, atelier.a_controler(c, type_code, lot["id"] if lot else None)


@bp.route("/controle", methods=["GET", "POST"])
def controle():
    c = conn()
    v = request.values
    type_code = v.get("type", "ECR").upper()
    if type_code not in TYPES_CONTROLE:
        type_code = "ECR"
    lot_code = (v.get("lot") or "").strip().upper()
    carton = (v.get("carton") or "").strip().upper().replace(" ", "-")
    filtre = {"type": type_code, "lot": lot_code or None, "carton": carton or None}
    if request.method == "POST":
        p = _ou_404(services.piece_par_code(c, (v.get("piece") or "").upper()))
        # Bac et carton, c'est la même chose : un écran déjà rangé dans un bac y reçoit son numéro.
        bac_piece = v.get("bac_piece") or (p["bac_code"] if p["bac_id"] and not p["numero"] else "")
        bac_choisi = (v.get("bac_ecran") or "").strip().upper().replace(" ", "-") or bac_piece or carton
        _, erreur = ecrire(lambda cx: atelier.controler_piece(
            cx, operateur(), p, v.get("etat_technique") or "fonctionnel", v.get("grade"), v.getlist("defaut"),
            v.get("autre"), carton=bac_choisi or None),
            lambda place: f"{p['code']} contrôlée" + (f" → {place} (écrit sur l'étiquette, SKU « {place} »)." if place else "."))
        if erreur:
            return redirect(url_for("stock.controle", code=p["code"], **filtre))
        return redirect(url_for("stock.controle", precedent=p["code"], **filtre))
    lot, restants = _contexte_controle(c, type_code, lot_code)
    courant = None
    code = (v.get("code") or "").strip().upper()
    if code:
        courant = services.piece_par_code(c, code)
        if courant is None:
            flash(f"Aucune pièce {code}.", "erreur")
    elif v.get("apres"):
        # « Passer » : l'écran suivant dans l'ordre de la liste (modèle, couleur), en revenant au début à la fin.
        codes = [r["code"] for r in restants]
        i = codes.index(v["apres"].upper()) + 1 if v["apres"].upper() in codes else 0
        suivants = restants[i:] + restants[:i]
        courant = next((r for r in suivants if r["code"] != v["apres"].upper()), None) or (restants or [None])[0]
    else:
        courant = restants[0] if restants else None
    if courant is not None and "categorie_code" not in courant.keys():
        courant = c.execute("SELECT p.*, c.code AS categorie_code, c.nom AS categorie_nom FROM pieces p"
                            " JOIN categories c ON c.id = p.categorie_id WHERE p.id = ?", (courant["id"],)).fetchone()
    faits = c.execute(
        "SELECT p.code, p.grade, p.dommage_note, p.etat_technique, p.controle_le FROM pieces p"
        " JOIN categories c ON c.id = p.categorie_id WHERE p.controle_le IS NOT NULL AND c.code = ?"
        " ORDER BY p.controle_le DESC, p.id DESC LIMIT 12", (type_code,)).fetchall()
    from .ebay import annonces as ebay_annonces
    return render_template(
        "controle.html", courant=courant, restants=restants, faits=faits, filtre=filtre, lot=lot,
        infos={r["code"]: produits.lire_attributs(r) for r in restants[:15]},
        attrs=produits.lire_attributs(courant) if courant else {},
        photos_piece=photos.de_piece(c, courant["id"]) if courant else [],
        defauts=atelier.defauts_controle(courant["categorie_code"] if courant else type_code),
        coches=set((courant["defauts"] or "").split(",")) if courant and courant["defauts"] else set(),
        carton=carton, prochain=atelier.prochain_numero_carton(c, carton),
        bac_courant=(c.execute("SELECT code FROM bacs WHERE id = ?", (courant["bac_id"],)).fetchone()["code"]
                     if courant and courant["bac_id"] and not courant["numero"] else None),
        place_actuelle=(c.execute("SELECT code FROM bacs WHERE id = ?", (courant["bac_id"],)).fetchone()["code"]
                        + f" {courant['numero']}") if courant and courant["numero"] and courant["bac_id"] else None,
        precedent=(v.get("precedent") or "").upper() or None,
        types=[(t, c.execute("SELECT nom FROM categories WHERE code = ?", (t,)).fetchone()) for t in TYPES_CONTROLE],
        compte_photos=len(ebay_annonces.photos(c, courant["id"])) if courant else 0,
        lots=c.execute("SELECT DISTINCT l.code FROM lots l JOIN macs m ON m.lot_id = l.id WHERE m.statut = 'piece_seule'"
                       " ORDER BY l.id DESC LIMIT 30").fetchall(),
    )


@bp.route("/controle/numeroter", methods=["POST"])
def controle_numeroter():
    """Numéroter d'avance N écrans dans un carton (R-01 1 à R-01 21), puis imprimer leurs étiquettes."""
    c = conn()
    f = request.form
    type_code = f.get("type", "ECR").upper()
    lot_code = (f.get("lot") or "").strip().upper()
    carton = (f.get("carton") or "").strip().upper().replace(" ", "-")
    try:
        nombre = int(f.get("nombre") or 0)
    except ValueError:
        nombre = 0
    _, restants = _contexte_controle(c, type_code if type_code in TYPES_CONTROLE else "ECR", lot_code)
    ecrire(lambda cx: atelier.numeroter_a_l_avance(cx, operateur(), restants, carton, nombre),
           lambda faites: f"{len(faites)} écran(s) numéroté(s) : {faites[0]} à {faites[-1]}."
                          " Imprimez maintenant leurs étiquettes.")
    return redirect(url_for("stock.controle", type=type_code, lot=lot_code or None, carton=carton or None))


@bp.route("/controle/<code>/photos")
def controle_photos(code):
    """Galerie de la pièce, relue toutes les quelques secondes : les photos prises au téléphone apparaissent seules."""
    c = conn()
    p = _ou_404(services.piece_par_code(c, code.upper()))
    return render_template("_controle_photos.html", piece=p, photos_piece=photos.de_piece(c, p["id"]))
