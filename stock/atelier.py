"""Atelier : diagnostic détaillé, démontage par ensembles, gabarits et démontage en masse.

Le diagnostic est fait une fois, Mac allumé. Ses résultats sont repris au démontage :
une pièce défectueuse au diagnostic n'est jamais retenue d'office, ni à la main par
défaut, ni par un gabarit appliqué en masse.
"""

from __future__ import annotations

import json
import re
import sqlite3

from . import apple, db, produits
from .services import (ErreurMetier, _entier, _prix, _texte, journaliser, maintenant, parametres, prochain_numero)

ETATS = {"ok": "Fonctionnel", "defectueux": "Défectueux", "non_teste": "Non testé", "test_impossible": "Test impossible",
         "absent": "Absent"}
# Les quatre états proposés au diagnostic (« Absent » n'est plus proposé : gardé tel quel sur les anciens diagnostics)
ETATS_DIAGNOSTIC = ("ok", "defectueux", "non_teste", "test_impossible")

# Démontage, trois axes séparés pour chaque pièce
ETATS_TECHNIQUES = {"fonctionnel": "Fonctionnel", "defectueux": "Défectueux", "non_teste": "Non testé",
                    "test_impossible": "Test impossible"}
DIAG_VERS_TECHNIQUE = {"ok": "fonctionnel", "defectueux": "defectueux", "non_teste": "non_teste",
                       "test_impossible": "test_impossible", "absent": "non_teste"}
GRADES_ESTHETIQUES = ("A", "B", "C")
RECUPERATIONS = {"recuperee": "Récupérée", "ensemble": "Dans l'ensemble", "non_recuperable": "Non récupérable",
                 "absente": "Absente"}

FAMILLES = [
    ("ecran", "Écran"),
    ("top_case", "Top case (clavier, trackpad, rétroéclairage)"),
    ("alimentation", "Batterie et alimentation"),
    ("carte_mere", "Carte mère"),
    ("connectivite", "Connectivité"),
    ("audio", "Audio et refroidissement"),
]

# Panne constatée -> contrôles complémentaires conseillés. Rien n'est jamais déclaré défectueux d'office.
CONTROLES_LIES = {
    "ECRAN": "Avant de conclure : vérifier la nappe écran et la carte mère (rétroéclairage) — un écran externe aide à trancher.",
    "WEBCAM": "Vérifier la nappe écran : la caméra passe par elle.",
    "CLAVIER": "Vérifier la nappe du clavier et le rétroéclairage.",
    "TRACKPAD": "Vérifier la nappe du trackpad et la batterie (une batterie gonflée bloque le clic).",
    "RETROECLAIRAGE": "Vérifier la nappe de rétroéclairage et le capteur de luminosité.",
    "TOUCH_BAR": "Vérifier la nappe de la Touch Bar et le Touch ID.",
    "TOUCH_ID": "Vérifier la nappe Touch ID ; sur ces modèles, Touch ID est lié à la carte mère.",
    "BATTERIE": "Vérifier la charge (autre chargeur, connecteur de charge) et la nappe batterie.",
    "CHARGE": "Tester un autre chargeur et un autre port ; vérifier la carte I/O et la batterie.",
    "CARTE_MERE": "Ne rien conclure sur les autres pièces : testez-les sur un autre Mac ou notez « Test impossible ».",
    "STOCKAGE": "Vérifier la nappe SSD ; sur les modèles à SSD soudé, la carte mère est concernée.",
    "WIFI": "Vérifier les antennes Wi-Fi (dans l'écran) et la carte Wi-Fi.",
    "PORTS": "Vérifier la carte I/O / ports et sa nappe.",
    "CONNECTEURS": "Repérer la nappe en cause avant de déclarer une pièce défectueuse.",
    "HAUT_PARLEURS": "Vérifier la nappe audio et la sortie casque.",
    "MICRO": "Vérifier la nappe du micro.",
    "VENTILATEUR": "Contrôler la température de la carte mère et le dissipateur (pâte thermique).",
}

DECISIONS = {
    "vente": "Vendre séparément",
    "ensemble": "Reste dans l'ensemble",
    "interne": "Garder (usage interne)",
    "inutilisable": "Inutilisable",
    "non_recupere": "Non récupérée",
    "absent": "Absente",
}
# Décisions qui créent une pièce physique (avec son QR code) et statut de départ
CREE_PIECE = {"vente": "en_stock", "ensemble": "integree", "interne": "interne"}

# Petites pièces non retenues d'office quand leur ensemble n'est pas gardé entier
# Pièces jamais vendues seules (relevé des annonces eBay du vendeur, déc. 2026 : aucune annonce de coque,
# charnières, caméra, antennes, micro, dissipateur, dalle seule, Touch Bar ou barrette de RAM).
# Au démontage : non récupérées d'office et repliées sous « Autres pièces » ; dans un ensemble gardé
# (écran, top case, carte mère) elles restent « dans l'ensemble », comme avant.
RAREMENT_VENDUES = frozenset({"DAL", "CAM", "NAPE", "CHA", "ANT", "TB", "NAPT", "NAPB", "MIC", "RAM", "DISS",
                              "COQ", "ALI", "AUT", "NAP"})
FAIBLE_VALEUR = {"DISS", "NAPE", "NAPT", "NAPB", "MIC", "ANT", "NAP", "AUT", "ALI", "CHA"} | RAREMENT_VENDUES

# Points de diagnostic qui n'existent pas sur tous les modèles
_POINTS_SI = {"TOUCH_BAR": "touch_bar", "TOUCH_ID": "touch_id", "VENTILATEUR": "ventilateur"}

_GRAVITE = {"defectueux": 3, "absent": 2, "test_impossible": 1.5, "ok": 1, "non_teste": 0}


# --------------------------------------------------------------------------
# Fiche du Mac (modèle exact, couleur, configuration)
# --------------------------------------------------------------------------

def mettre_a_jour_mac(conn, operateur, mac, infos: dict) -> None:
    """Modèle, couleur et configuration du Mac, contrôlés par la base Apple."""
    reference = (_texte(infos.get("reference")) or mac["reference"] or "").upper() or None
    if reference and apple.piece_661(reference):  # numéro de pièce 661-… saisi à la place de la référence
        p661 = apple.piece_661(reference)
        reference = apple.reference_depuis_661(reference)
        if not reference:
            raise ErreurMetier(apple.decrire_661(p661) + " Indiquez la référence gravée sous le Mac (A1466…).")
    if reference and not re.fullmatch(r"A\d{4}", reference):
        raise ErreurMetier("La référence est le numéro gravé sous le Mac, de la forme A1466.")
    modele_id = _entier(infos.get("modele_id"), "Modèle incorrect.") if "modele_id" in infos else mac["modele_id"]
    modele = apple.modele(conn, modele_id)
    if modele and reference and modele["reference"] != reference:
        modele, modele_id = None, None
    if modele is None and reference:
        possibles = apple.modeles(conn, reference=reference)
        annee = re.search(r"(?<!\d)(20[0-3]\d)(?!\d)", mac["modele"] or "")
        if len(possibles) > 1 and annee:  # année déjà notée sur la fiche (ancienne version, saisie libre)
            possibles = [m for m in possibles if m["annee"] == int(annee.group(1))] or possibles
        if len(possibles) == 1:
            modele, modele_id = possibles[0], possibles[0]["id"]
    couleur = _texte(infos.get("couleur")) if "couleur" in infos else mac["couleur"]
    if couleur:
        couleur = apple.trouver_couleur(conn, couleur) or couleur
        valides = apple.couleurs_de(conn, reference, modele_id) if reference else []
        if valides and couleur not in valides:
            raise ErreurMetier(f"La couleur « {couleur} » n'existe pas pour {reference}"
                               f"{' (' + (modele['periode'] or '') + ')' if modele else ''} : {', '.join(valides)}.")
    processeur_id = _entier(infos.get("processeur_id"), "Processeur incorrect.") if "processeur_id" in infos else mac["processeur_id"]
    if processeur_id:
        p = apple.processeur(conn, processeur_id)
        if not p or p["modele_id"] != modele_id:
            processeur_id = None
    ram = _entier(infos.get("ram_go"), "La RAM doit être un nombre (Go).") if "ram_go" in infos else mac["ram_go"]
    ssd = _entier(infos.get("ssd_go"), "Le SSD doit être un nombre (Go).") if "ssd_go" in infos else mac["ssd_go"]
    clavier = _texte(infos.get("clavier")) if "clavier" in infos else mac["clavier"]
    numero = (_texte(infos.get("numero_serie")) or "").upper() if "numero_serie" in infos else mac["numero_serie"]
    numero = numero or None
    if numero and numero != mac["numero_serie"]:
        doublon = conn.execute("SELECT code FROM macs WHERE numero_serie = ? AND id != ?", (numero, mac["id"])).fetchone()
        if doublon:
            raise ErreurMetier(f"Le numéro de série {numero} est déjà celui de {doublon['code']}.")
    cycles = _entier(infos.get("cycles_batterie"), "Cycles de batterie : un nombre.") if "cycles_batterie" in infos \
        else mac["cycles_batterie"]
    notes = _texte(infos.get("notes")) if "notes" in infos else mac["notes"]
    # Prix d'achat de ce Mac, seulement s'il est connu (facture détaillée) : sert à la méthode « prix Mac par Mac ».
    prix = _prix(infos.get("prix_achat")) if "prix_achat" in infos else mac["prix_achat"]
    # Grade du Mac (fournisseur ou constat) : proposé par défaut pour ses pièces au démontage.
    grade = (_texte(infos.get("grade")) or "").upper() or None if "grade" in infos else mac["grade"]
    if grade and grade not in produits.GRADES_TOUS:
        raise ErreurMetier("Grade du Mac : A, B, C ou HS.")
    conn.execute(
        "UPDATE macs SET reference = ?, modele_id = ?, modele = ?, couleur = ?, processeur_id = ?, ram_go = ?, ssd_go = ?,"
        " clavier = ?, numero_serie = ?, cycles_batterie = ?, notes = ?, prix_achat = ?, grade = ? WHERE id = ?",
        (reference, modele_id, apple.libelle_modele(modele) if modele else _description_libre(mac["modele"], reference), couleur,
         processeur_id, ram, ssd, clavier, numero, cycles, notes, prix, grade, mac["id"]))
    _rafraichir_pieces(conn, mac["id"])


def _description_libre(ancienne: str | None, reference: str | None) -> str | None:
    """Modèle pas encore identifié : on garde la description saisie, sauf si elle cite une autre référence."""
    autre = re.search(r"A\d{4}", ancienne or "")
    if ancienne and (not autre or autre.group(0) == reference):
        return ancienne
    return reference or ancienne


def _rafraichir_pieces(conn, mac_id: int) -> None:
    """Le Mac a été précisé (couleur, configuration…) : ses pièces en stock suivent."""
    mac = conn.execute("SELECT * FROM macs WHERE id = ?", (mac_id,)).fetchone()
    attrs = produits.attributs_mac(conn, mac)
    for p in conn.execute("SELECT * FROM pieces WHERE mac_id = ? AND statut IN ('en_stock', 'integree', 'interne')",
                          (mac_id,)).fetchall():
        anciens = produits.lire_attributs(p)
        nouveaux = attrs | ({"contenu": anciens["contenu"]} if "contenu" in anciens else {})
        if nouveaux != anciens:
            conn.execute("UPDATE pieces SET attributs = ? WHERE id = ?", (json.dumps(nouveaux, ensure_ascii=False), p["id"]))
            produits.regrouper(conn, p["id"])


# --------------------------------------------------------------------------
# Diagnostic
# --------------------------------------------------------------------------

def points_du_mac(conn, mac) -> list[dict]:
    """Points à tester pour ce Mac (sans Touch Bar si le modèle n'en a pas…) avec l'état enregistré."""
    modele = apple.modele(conn, mac["modele_id"])
    enregistres = {r["point_id"]: r for r in conn.execute("SELECT * FROM diagnostics WHERE mac_id = ?", (mac["id"],))}
    nb_photos = {r[0]: r[1] for r in conn.execute(
        "SELECT point_id, COUNT(*) FROM photos WHERE mac_id = ? GROUP BY point_id", (mac["id"],))}
    resultat = []
    for pt in conn.execute("SELECT * FROM points_diagnostic WHERE actif = 1 ORDER BY ordre"):
        drapeau = _POINTS_SI.get(pt["code"])
        if drapeau and modele is not None and not modele[drapeau] and pt["id"] not in enregistres:
            continue
        r = enregistres.get(pt["id"])
        resultat.append({"id": pt["id"], "code": pt["code"], "nom": pt["nom"], "pieces": pt["pieces"],
                         "famille": (pt["famille"] if "famille" in pt.keys() else None) or "connectivite",
                         "etat": r["etat"] if r else "non_teste", "commentaire": r["commentaire"] if r else "",
                         "photos": nb_photos.get(pt["id"], 0), "controle": CONTROLES_LIES.get(pt["code"])})
    rang = {f: i for i, (f, _) in enumerate(FAMILLES)}
    resultat.sort(key=lambda x: rang.get(x["famille"], len(rang)))  # tri stable : l'ordre dans la famille reste
    return resultat


def points_par_famille(points: list[dict]) -> list[dict]:
    """[{code, nom, points}] dans l'ordre des familles (écran, top case…), familles vides omises."""
    return [{"code": f, "nom": nom, "points": [p for p in points if p["famille"] == f]}
            for f, nom in FAMILLES if any(p["famille"] == f for p in points)]


def alertes_diagnostic(points: list[dict]) -> list[dict]:
    """Contrôles complémentaires conseillés pour chaque point défectueux (aucun état n'est modifié)."""
    return [{"point": p["nom"], "texte": p["controle"]} for p in points if p["etat"] == "defectueux" and p["controle"]]


def enregistrer_diagnostic(conn, operateur, mac, etats: dict, infos: dict | None = None, global_force=None,
                           repercutes: list | None = None) -> str:
    """etats : {point_id: (etat, commentaire)}. Renvoie le résultat global (ok, defectueux, non_teste).

    Sur un Mac déjà démonté, les pièces suivent le diagnostic corrigé (liste des changements dans repercutes)."""
    if infos:
        mettre_a_jour_mac(conn, operateur, mac, infos)
    avant = etat_des_pieces(conn, mac["id"])
    for point_id, (etat, commentaire) in etats.items():
        if etat not in ETATS:
            raise ErreurMetier("État de diagnostic inconnu.")
        conn.execute(
            "INSERT INTO diagnostics (mac_id, point_id, etat, commentaire, maj_le, maj_par) VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(mac_id, point_id) DO UPDATE SET etat = excluded.etat, commentaire = excluded.commentaire,"
            " maj_le = excluded.maj_le, maj_par = excluded.maj_par",
            (mac["id"], int(point_id), etat, _texte(commentaire), maintenant(), operateur))
    valeurs = [r[0] for r in conn.execute("SELECT etat FROM diagnostics WHERE mac_id = ?", (mac["id"],))]
    if global_force in ("ok", "defectueux", "non_teste"):
        global_ = global_force
    elif "defectueux" in valeurs:
        global_ = "defectueux"
    elif "ok" in valeurs:
        global_ = "ok"
    else:
        global_ = "non_teste"
    statut = "diagnostique" if mac["statut"] == "a_diagnostiquer" else mac["statut"]
    conn.execute("UPDATE macs SET diagnostic = ?, diagnostic_le = ?, diagnostic_par = ?, statut = ? WHERE id = ?",
                 (global_, maintenant(), operateur, statut, mac["id"]))
    defauts = [nom for (nom,) in conn.execute(
        "SELECT p.nom FROM diagnostics d JOIN points_diagnostic p ON p.id = d.point_id"
        " WHERE d.mac_id = ? AND d.etat = 'defectueux' ORDER BY p.ordre", (mac["id"],))]
    journaliser(conn, operateur, mac["code"], "Diagnostic enregistré",
                "Tout est fonctionnel" if global_ == "ok" and not defauts else
                ("Défauts : " + ", ".join(defauts) if defauts else "Non testé"))
    if conn.execute("SELECT 1 FROM pieces WHERE mac_id = ? LIMIT 1", (mac["id"],)).fetchone():
        changes = repercuter_diagnostic(conn, operateur, mac, avant)
        if repercutes is not None:
            repercutes.extend(changes)
    return global_


def etat_des_pieces(conn, mac_id: int) -> dict[str, dict]:
    """{code de pièce: {etat, point, commentaire}} déduit du diagnostic (le pire état l'emporte)."""
    resultat: dict[str, dict] = {}
    for r in conn.execute(
            "SELECT d.etat, d.commentaire, p.nom, p.pieces FROM diagnostics d JOIN points_diagnostic p ON p.id = d.point_id"
            " WHERE d.mac_id = ?", (mac_id,)):
        for code in (r["pieces"] or "").split(","):
            code = code.strip()
            if not code:
                continue
            actuel = resultat.get(code)
            if actuel is None or _GRAVITE[r["etat"]] > _GRAVITE[actuel["etat"]]:
                resultat[code] = {"etat": r["etat"], "point": r["nom"], "commentaire": r["commentaire"]}
    return resultat


# --------------------------------------------------------------------------
# Démontage
# --------------------------------------------------------------------------

def decision_par_defaut(categorie, etat: str, decision_parent: str | None) -> str:
    if etat == "defectueux":
        return "non_recupere"
    if etat == "absent":
        return "absent"
    code = categorie["code"]
    if categorie["parent_code"]:
        if decision_parent in ("vente", "interne"):
            return "ensemble"
        return "non_recupere" if code in FAIBLE_VALEUR else "vente"
    if code in FAIBLE_VALEUR:
        return "non_recupere"
    return "vente"


def recuperation_de(decision: str) -> str:
    """Décision enregistrée -> récupération affichée (récupérée, dans l'ensemble, non récupérable, absente)."""
    if decision in ("vente", "interne"):
        return "recuperee"
    if decision == "ensemble":
        return "ensemble"
    if decision == "absent":
        return "absente"
    return "non_recuperable"


def decision_de(recuperation: str, ancienne: str | None = None) -> str:
    """Récupération choisie -> décision enregistrée. Une pièce déjà « gardée (usage interne) » le reste."""
    if recuperation == "recuperee":
        return "interne" if ancienne == "interne" else "vente"
    if recuperation == "ensemble":
        return "ensemble"
    if recuperation == "absente":
        return "absent"
    if recuperation == "non_recuperable":
        return "inutilisable" if ancienne == "inutilisable" else "non_recupere"
    raise ErreurMetier("Récupération inconnue.")


def grade_commercial(etat_technique: str | None, grade_esthetique: str | None, grade_defaut: str) -> str:
    """Grade utilisé pour les produits et eBay : HS pour une pièce défectueuse (état distinct, jamais un grade D),
    sinon le grade esthétique A, B ou C."""
    if etat_technique == "defectueux":
        return "HS"
    return grade_esthetique if grade_esthetique in GRADES_ESTHETIQUES else grade_defaut


def _categories_du_mac(conn, mac) -> list[sqlite3.Row]:
    """Nomenclature du modèle + catégories où le Mac a déjà des pièces, dans l'ordre de l'arbre."""
    applicables = apple.pieces_applicables(conn, apple.modele(conn, mac["modele_id"]))
    codes = {c["code"] for c in applicables}
    autres = conn.execute(
        "SELECT DISTINCT c.* FROM categories c JOIN pieces p ON p.categorie_id = c.id WHERE p.mac_id = ?"
        " UNION SELECT DISTINCT c.* FROM categories c JOIN demontages d ON d.categorie_id = c.id WHERE d.mac_id = ?",
        (mac["id"], mac["id"])).fetchall()
    toutes = applicables + [c for c in autres if c["code"] not in codes]
    parents = [c for c in toutes if not c["parent_code"]]
    parents.sort(key=lambda c: c["ordre"])
    arbre = []
    for p in parents:
        arbre.append(p)
        arbre += sorted([c for c in toutes if c["parent_code"] == p["code"]], key=lambda c: c["ordre"])
    orphelins = [c for c in toutes if c["parent_code"] and c not in arbre]
    return arbre + orphelins


def grade_par_defaut(conn, mac) -> str:
    """Grade proposé pour les pièces d'un Mac : son propre grade (A, B ou C, donné à la réception ou sur sa fiche),
    sinon le réglage général. Un Mac noté HS ne rend pas toutes ses pièces HS : le diagnostic décide pièce par pièce."""
    propre = mac["grade"] if "grade" in mac.keys() else None
    if propre in ("A", "B", "C"):
        return propre
    return parametres(conn).get("grade_par_defaut") or "B"


def original_par_defaut(conn) -> bool:
    """Réglage : les pièces démontées sont « Original Apple » par défaut (oui sauf si désactivé)."""
    return parametres(conn).get("pieces_original_par_defaut", "1") != "0"


def preuve_par_defaut(mac) -> str:
    """Preuve écrite quand l'origine Apple vient du réglage par défaut (pièce démontée du Mac lui-même)."""
    return f"Pièce démontée d'un MacBook Apple ({mac['code']}) — Original Apple par défaut"


def plan_demontage(conn, mac) -> list[dict]:
    """Toutes les pièces récupérables du modèle avec la décision proposée (ou déjà prise)."""
    etats = etat_des_pieces(conn, mac["id"])
    deja = {r["categorie_id"]: r for r in conn.execute("SELECT * FROM demontages WHERE mac_id = ?", (mac["id"],))}
    pieces: dict[int, list] = {}
    for p in conn.execute("SELECT p.*, pr.code AS produit_code, par.statut AS parent_statut FROM pieces p"
                          " LEFT JOIN produits pr ON pr.groupe_id = p.groupe_id LEFT JOIN pieces par ON par.id = p.parent_id"
                          " WHERE p.mac_id = ? AND p.statut != 'rebut' ORDER BY p.id", (mac["id"],)):
        pieces.setdefault(p["categorie_id"], []).append(p)
    grade_defaut = grade_par_defaut(conn, mac)
    origine_defaut = "apple" if original_par_defaut(conn) else None
    plan, decisions = [], {}
    for c in _categories_du_mac(conn, mac):
        info = etats.get(c["code"]) or (etats.get(c["parent_code"]) if c["parent_code"] and c["code"] in ("DAL", "NAPE") else None)
        etat = info["etat"] if info else "non_teste"
        r = deja.get(c["id"])
        if r:
            decision, grade, origine, quantite, note = r["decision"], r["grade"], r["origine"], r["quantite"], r["note"]
            technique = r["etat_technique"] if "etat_technique" in r.keys() and r["etat_technique"] else (
                "defectueux" if grade == "HS" or decision == "inutilisable" else DIAG_VERS_TECHNIQUE.get(etat, "non_teste"))
            esthetique = (r["grade_esthetique"] if "grade_esthetique" in r.keys() else None) or (
                grade if grade in GRADES_ESTHETIQUES else grade_defaut)
        else:
            decision = decision_par_defaut(c, etat, decisions.get(c["parent_code"]))
            grade = "HS" if etat == "defectueux" else grade_defaut
            origine, quantite, note = origine_defaut, 1, None
            technique, esthetique = DIAG_VERS_TECHNIQUE.get(etat, "non_teste"), grade_defaut
        decisions[c["code"]] = decision
        existantes = pieces.get(c["id"], [])
        plan.append({
            "categorie": c, "id": c["id"], "code": c["code"], "nom": c["nom"], "parent": c["parent_code"],
            "role": c["role"], "etat": etat, "point": info["point"] if info else None,
            "commentaire": info["commentaire"] if info else None,
            "decision": decision, "grade": grade, "origine": origine, "quantite": quantite or 1, "note": note,
            "etat_technique": technique, "grade_esthetique": esthetique if esthetique in GRADES_ESTHETIQUES else "B",
            "recuperation": recuperation_de(decision),
            "pieces": existantes, "enregistre": r is not None,
            "verrouillee": any(p["statut"] in ("reservee", "vendue")
                               or (p["statut"] == "integree" and p["parent_statut"] in ("reservee", "vendue")) for p in existantes),
            "faible": c["code"] in FAIBLE_VALEUR,
        })
        # Repliée d'office seulement si rien ne la distingue : jamais vendue seule, rien de créé, pas de défaut.
        plan[-1]["secondaire"] = (c["code"] in RAREMENT_VENDUES and decision in ("ensemble", "non_recupere")
                                  and not existantes and etat not in ("defectueux", "absent"))
    return plan


def pieces_non_originales(conn) -> list:
    return conn.execute("SELECT p.*, m.code AS mac_code FROM pieces p JOIN macs m ON m.id = p.mac_id"
                        " WHERE COALESCE(p.origine, 'inconnue') != 'apple' AND p.statut NOT IN ('vendue', 'rebut')"
                        " ORDER BY p.id").fetchall()


def passer_tout_en_original(conn, operateur) -> dict:
    """Toutes les pièces existantes en « Original Apple » (démontées d'un MacBook Apple).

    Une pièce vendue, réservée ou comptée dans une annonce eBay en ligne n'est pas touchée (l'annonce
    changerait sous l'acheteur) : elle est listée pour être traitée à la main.
    """
    from .suppression import _bloquants_pieces
    modifiees, ignorees = 0, []
    for p in pieces_non_originales(conn):
        bloque = _bloquants_pieces(conn, [p])
        if bloque:
            ignorees.append(bloque[0])
            continue
        modifier_piece(conn, operateur, p, origine="apple",
                       preuve=f"Pièce démontée d'un MacBook Apple ({p['mac_code']})")
        modifiees += 1
    journaliser(conn, operateur, "PIÈCES", "Pièces passées en Original Apple",
                f"{modifiees} pièce(s)" + (f", {len(ignorees)} laissée(s) (vente ou annonce en cours)" if ignorees else ""))
    return {"modifiees": modifiees, "ignorees": ignorees}


def ordre_affichage(plan: list[dict]) -> list[dict]:
    """Ordre de la page de démontage : du dessous du Mac vers l'écran (sens du démontage),
    chaque ensemble suivi de ses composants ; les pièces non récupérées d'office à la fin."""
    blocs, courant = [], None
    for ligne in plan:
        if ligne["parent"] and courant and any(x["code"] == ligne["parent"] for x in courant):
            courant.append(ligne)
        else:
            courant = [ligne]
            blocs.append(courant)
    blocs.reverse()
    blocs.sort(key=lambda b: b[0]["decision"] not in CREE_PIECE)
    return [ligne for b in blocs for ligne in b]


def appliquer_demontage(conn, operateur, mac, decisions: dict, preuve_origine: str | None = None,
                        imprimer: bool = True, quantite_max: int = 20) -> dict:
    """Enregistre le démontage d'un Mac et crée (ou met à jour) ses pièces.

    decisions : {categorie_id: {decision, grade, origine, quantite, note, dommage, dommage_note}}.
    « Original Apple » n'est accepté qu'avec une preuve écrite (preuve_origine).
    Peut être relancé : les pièces existantes sont mises à jour, jamais dupliquées.
    """
    categories = {c["id"]: c for c in conn.execute("SELECT * FROM categories")}
    par_code = {c["code"]: c for c in categories.values()}
    decisions = {int(k): v for k, v in decisions.items()}
    if not _texte(preuve_origine) and original_par_defaut(conn):
        preuve_origine = preuve_par_defaut(mac)
    for cid, d in decisions.items():
        if cid not in categories:
            raise ErreurMetier("Type de pièce inconnu.")
        if d.get("decision") not in DECISIONS:
            raise ErreurMetier(f"{categories[cid]['nom']} : choisissez ce que devient la pièce.")
        if d.get("grade") and d["grade"] not in produits.GRADES:
            raise ErreurMetier("Grade inconnu.")
        if d.get("etat_technique") and d["etat_technique"] not in ETATS_TECHNIQUES:
            raise ErreurMetier(f"{categories[cid]['nom']} : état technique inconnu.")
        if d.get("grade_esthetique") and d["grade_esthetique"] not in GRADES_ESTHETIQUES:
            raise ErreurMetier(f"{categories[cid]['nom']} : le grade esthétique est A, B ou C.")
        if (d.get("origine") or "inconnue") not in produits.ORIGINES:
            raise ErreurMetier("Origine inconnue.")
        if d.get("origine") == "apple" and not _texte(preuve_origine):
            raise ErreurMetier(f"{categories[cid]['nom']} : « Original Apple » demande une preuve "
                               "(ex. Mac jamais ouvert, vis et étiquettes d'origine). Indiquez-la ou choisissez une autre origine.")
        if d["decision"] == "ensemble":
            parent = par_code.get(categories[cid]["parent_code"] or "")
            if not parent or decisions.get(parent["id"], {}).get("decision") not in ("vente", "interne"):
                raise ErreurMetier(f"{categories[cid]['nom']} ne peut rester dans un ensemble qui n'est pas gardé entier.")
    preuve = None
    if _texte(preuve_origine):
        preuve = f"{_texte(preuve_origine)} — constaté par {operateur or 'opérateur'} le {maintenant()[:10]} ({mac['code']})"

    attrs_mac = produits.attributs_mac(conn, mac)
    grade_defaut = grade_par_defaut(conn, mac)
    ordre = sorted(decisions, key=lambda cid: (1 if categories[cid]["parent_code"] else 0, categories[cid]["ordre"]))
    pieces_parent: dict[str, int] = {}
    crees, retirees, touchees = [], [], []
    for cid in ordre:
        c, d = categories[cid], decisions[cid]
        decision = d["decision"]
        technique = d.get("etat_technique")
        esthetique = d.get("grade_esthetique")
        if technique:  # nouvel écran : le grade suit l'état technique (HS si défectueuse) et le grade esthétique
            grade = grade_commercial(technique, esthetique, d.get("grade") or grade_defaut)
        else:          # anciens parcours (fiche du Mac, série, gabarits) : grade donné, état déduit
            grade = d.get("grade") or grade_defaut
            technique = "defectueux" if grade == "HS" or decision == "inutilisable" else DIAG_VERS_TECHNIQUE.get(
                _etat_test(conn, mac["id"], c), "non_teste")
            esthetique = esthetique or (grade if grade in GRADES_ESTHETIQUES else None)
        if decision == "absent":
            esthetique = None  # une pièce absente n'a pas de grade
        origine = d.get("origine") or "inconnue"
        quantite = max(1, min(_entier(d.get("quantite"), "La quantité doit être un nombre.") or 1, quantite_max))
        conn.execute(
            "INSERT INTO demontages (mac_id, categorie_id, decision, grade, origine, quantite, note, maj_le, maj_par,"
            " etat_technique, grade_esthetique)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(mac_id, categorie_id) DO UPDATE SET decision = excluded.decision,"
            " grade = excluded.grade, origine = excluded.origine, quantite = excluded.quantite, note = excluded.note,"
            " maj_le = excluded.maj_le, maj_par = excluded.maj_par, etat_technique = excluded.etat_technique,"
            " grade_esthetique = excluded.grade_esthetique",
            (mac["id"], cid, decision, grade, origine, quantite, _texte(d.get("note")), maintenant(), operateur,
             technique, esthetique))
        existantes = conn.execute("SELECT * FROM pieces WHERE mac_id = ? AND categorie_id = ? AND statut != 'rebut'"
                                  " ORDER BY id", (mac["id"], cid)).fetchall()
        cible = quantite if decision in CREE_PIECE else 0
        statut = CREE_PIECE.get(decision)
        parent_id = pieces_parent.get(c["parent_code"]) if decision == "ensemble" else None
        for i, p in enumerate(existantes):
            verrou = p["statut"] in ("reservee", "vendue")
            ensemble_parti = None
            if p["parent_id"] and p["statut"] == "integree":
                par = conn.execute("SELECT code, statut FROM pieces WHERE id = ?", (p["parent_id"],)).fetchone()
                if par and par["statut"] in ("reservee", "vendue"):
                    ensemble_parti = par["code"]
            if ensemble_parti:
                # Partie (ou réservée) avec son ensemble : elle n'en sort plus, et rien ne change sur sa fiche.
                if i >= cible or decision != "ensemble":
                    raise ErreurMetier(f"{p['code']} est dans l'ensemble {ensemble_parti}, déjà vendu ou réservé :"
                                       " elle ne peut plus en sortir.")
                touchees.append(p["id"])
                continue
            if i >= cible:
                if verrou:
                    raise ErreurMetier(f"{p['code']} est {'vendue' if p['statut'] == 'vendue' else 'réservée pour une vente'} :"
                                       f" impossible de la retirer du démontage de {mac['code']}.")
                conn.execute("UPDATE pieces SET statut = 'rebut', bac_id = NULL, parent_id = NULL, groupe_id = NULL,"
                             " sortie_le = ? WHERE id = ?", (maintenant(), p["id"]))
                journaliser(conn, operateur, p["code"], "Retirée", f"Démontage de {mac['code']} modifié : {DECISIONS[decision]}")
                retirees.append(p["code"])
                continue
            if verrou:
                # Vendue ou réservée : la fiche ne bouge plus (grade, origine, produit), quoi qu'on refasse sur le Mac.
                if p["parent_id"] and decision != "ensemble":
                    raise ErreurMetier(f"{p['code']} est partie avec son ensemble : elle ne peut plus en sortir.")
                if not p["parent_id"] and statut != "en_stock":
                    raise ErreurMetier(f"{p['code']} est déjà vendue ou réservée : elle doit rester « à vendre ».")
                touchees.append(p["id"])
                if i == 0 and not c["parent_code"]:
                    pieces_parent[c["code"]] = p["id"]  # ses composants restent dedans
                continue
            nouveau_statut = statut
            preuve_piece = preuve if origine == "apple" else None
            if origine == "apple" and not preuve_piece:
                preuve_piece = p["preuve_origine"]
            attrs = attrs_mac | ({"contenu": produits.lire_attributs(p).get("contenu")} if c["role"] == "ensemble" else {})
            conn.execute(
                "UPDATE pieces SET statut = ?, grade = ?, origine = ?, preuve_origine = ?, parent_id = ?, attributs = ?,"
                " dommage = ?, dommage_note = ?, bac_id = CASE WHEN ? IN ('integree') THEN NULL ELSE bac_id END,"
                " etat_technique = ?, grade_esthetique = ? WHERE id = ?",
                (nouveau_statut, grade, origine, preuve_piece, parent_id, json.dumps(attrs, ensure_ascii=False),
                 1 if d.get("dommage") else p["dommage"], _texte(d.get("dommage_note")) or p["dommage_note"],
                 nouveau_statut, technique, esthetique, p["id"]))
            if (p["statut"], p["grade"], p["origine"], p["parent_id"]) != (nouveau_statut, grade, origine, parent_id):
                journaliser(conn, operateur, p["code"], "Fiche mise à jour",
                            f"{DECISIONS[decision]} — {produits.GRADES_TOUS[grade]} — {produits.ORIGINES[origine]}")
            touchees.append(p["id"])
            if i == 0 and not c["parent_code"]:
                pieces_parent[c["code"]] = p["id"]
        for i in range(len(existantes), cible):
            code = f"P-{prochain_numero(conn, 'PIECE'):06d}"
            attrs = attrs_mac | ({"contenu": []} if c["role"] == "ensemble" else {})
            pid = conn.execute(
                "INSERT INTO pieces (code, mac_id, categorie_id, description, test_avant_demontage, dommage, dommage_note,"
                " statut, grade, origine, preuve_origine, parent_id, attributs, cree_le, cree_par, etat_technique,"
                " grade_esthetique) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (code, mac["id"], cid, _texte(d.get("description")), _etat_test(conn, mac["id"], c),
                 1 if d.get("dommage") else 0, _texte(d.get("dommage_note")), statut, grade, origine,
                 preuve if origine == "apple" else None, parent_id, json.dumps(attrs, ensure_ascii=False),
                 maintenant(), operateur, technique, esthetique)).lastrowid
            parent_txt = ""
            if parent_id:
                parent_txt = " — dans " + conn.execute("SELECT code FROM pieces WHERE id = ?", (parent_id,)).fetchone()[0]
            journaliser(conn, operateur, code, "Pièce créée",
                        f"{c['nom']} démontée de {mac['code']} (lot {mac['lot_code']}) — {produits.GRADES_TOUS[grade]}"
                        f" — {produits.ORIGINES[origine]}{parent_txt}")
            crees.append({"code": code, "statut": statut})
            touchees.append(pid)
            if i == 0 and not c["parent_code"]:
                pieces_parent[c["code"]] = pid

    _mettre_a_jour_contenus(conn, mac["id"])
    for pid in touchees:
        produits.regrouper(conn, pid)
    from .services import ranger_automatiquement
    ranger_automatiquement(conn, operateur, touchees)
    conn.execute("UPDATE macs SET statut = CASE WHEN statut IN ('a_diagnostiquer', 'diagnostique') THEN 'demonte' ELSE statut END,"
                 " demonte_le = COALESCE(demonte_le, ?), demonte_par = COALESCE(demonte_par, ?) WHERE id = ?",
                 (maintenant(), operateur, mac["id"]))
    nb_vente = sum(1 for p in crees if p["statut"] == "en_stock")
    journaliser(conn, operateur, mac["code"], "Démontage",
                f"{len(crees)} pièce(s) créée(s) dont {nb_vente} à vendre" + (f", {len(retirees)} retirée(s)" if retirees else ""))
    if imprimer:
        _imprimer_nouvelles(conn, operateur, crees)
    return {"crees": [p["code"] for p in crees], "retirees": retirees, "a_vendre": nb_vente}


def _etat_test(conn, mac_id, categorie) -> str:
    etat = etat_des_pieces(conn, mac_id).get(categorie["code"], {}).get("etat", "non_teste")
    return etat if etat in ("ok", "defectueux", "non_teste", "test_impossible") else "non_teste"


def _mettre_a_jour_contenus(conn, mac_id: int) -> None:
    """Un ensemble (top case…) note les composants restés dedans : il change de produit si on en retire un."""
    for parent in conn.execute("SELECT p.* FROM pieces p JOIN categories c ON c.id = p.categorie_id"
                               " WHERE p.mac_id = ? AND c.role = 'ensemble' AND p.statut != 'rebut'", (mac_id,)).fetchall():
        # Seuls les composants qui comptent pour l'acheteur distinguent deux ensembles (pas les petites nappes)
        contenu = sorted(r[0] for r in conn.execute(
            "SELECT c.code FROM pieces p JOIN categories c ON c.id = p.categorie_id WHERE p.parent_id = ?"
            " AND p.statut = 'integree'", (parent["id"],)) if r[0] not in FAIBLE_VALEUR)
        attrs = produits.lire_attributs(parent)
        if attrs.get("contenu") != contenu:
            attrs["contenu"] = contenu
            conn.execute("UPDATE pieces SET attributs = ? WHERE id = ?", (json.dumps(attrs, ensure_ascii=False), parent["id"]))
            produits.regrouper(conn, parent["id"])


def _imprimer_nouvelles(conn, operateur, crees: list[dict]) -> None:
    p = parametres(conn)
    if p.get("impression_auto", "1") != "1":
        return
    codes = [x["code"] for x in crees if x["statut"] != "integree" or p.get("impression_integrees") == "1"]
    if codes:
        from . import impression
        impression.mettre_en_file(conn, codes, origine="auto", operateur=operateur)


def detacher(conn, operateur, piece) -> None:
    """Sortir un composant de son ensemble pour le vendre seul (ex. clavier d'un top case)."""
    if piece["statut"] != "integree" or not piece["parent_id"]:
        raise ErreurMetier(f"{piece['code']} n'est pas dans un ensemble.")
    parent = conn.execute("SELECT * FROM pieces WHERE id = ?", (piece["parent_id"],)).fetchone()
    if parent["statut"] in ("reservee", "vendue"):
        raise ErreurMetier(f"L'ensemble {parent['code']} est vendu ou réservé : son contenu ne peut plus être séparé.")
    conn.execute("UPDATE pieces SET statut = 'en_stock', parent_id = NULL WHERE id = ?", (piece["id"],))
    conn.execute("UPDATE demontages SET decision = 'vente', maj_le = ?, maj_par = ? WHERE mac_id = ? AND categorie_id = ?",
                 (maintenant(), operateur, piece["mac_id"], piece["categorie_id"]))
    journaliser(conn, operateur, piece["code"], "Séparée de son ensemble", f"Sortie de {parent['code']} pour être vendue seule")
    journaliser(conn, operateur, parent["code"], "Composant retiré", f"{piece['code']} vendue séparément")
    _mettre_a_jour_contenus(conn, piece["mac_id"])
    produits.regrouper(conn, piece["id"])
    _imprimer_nouvelles(conn, operateur, [{"code": piece["code"], "statut": "en_stock"}])


# --------------------------------------------------------------------------
# Gabarits et démontage en masse
# --------------------------------------------------------------------------

def decisions_du_mac(conn, mac_id: int) -> dict[str, dict]:
    """Décisions d'un Mac démonté, par code de pièce (pour les recopier sur d'autres Mac)."""
    return {r["code"]: {"decision": r["decision"], "grade": r["grade"], "origine": r["origine"], "quantite": r["quantite"]}
            for r in conn.execute("SELECT d.*, c.code FROM demontages d JOIN categories c ON c.id = d.categorie_id"
                                  " WHERE d.mac_id = ?", (mac_id,))}


def enregistrer_gabarit(conn, nom: str, mac) -> int:
    nom = _texte(nom)
    if not nom:
        raise ErreurMetier("Donnez un nom au gabarit (ex. « A1466 complet grade B »).")
    decisions = decisions_du_mac(conn, mac["id"])
    if not decisions:
        raise ErreurMetier(f"{mac['code']} n'a pas encore été démonté : rien à enregistrer.")
    for d in decisions.values():
        if d.get("origine") == "apple" and not original_par_defaut(conn):
            d["origine"] = "inconnue"  # l'origine se constate Mac par Mac, elle ne se recopie pas
    return conn.execute("INSERT INTO gabarits (nom, reference, decisions, mac_source, cree_le, maj_le) VALUES (?, ?, ?, ?, ?, ?)",
                        (nom, mac["reference"], json.dumps(decisions), mac["code"], maintenant(), maintenant())).lastrowid


def gabarits(conn, reference: str | None = None) -> list[sqlite3.Row]:
    if reference:
        return conn.execute("SELECT * FROM gabarits WHERE reference = ? OR reference IS NULL ORDER BY maj_le DESC",
                            (reference,)).fetchall()
    return conn.execute("SELECT * FROM gabarits ORDER BY maj_le DESC").fetchall()


def supprimer_gabarit(conn, gabarit_id: int) -> None:
    conn.execute("DELETE FROM gabarits WHERE id = ?", (gabarit_id,))


def macs_cibles(conn, mac, portee: str) -> list[sqlite3.Row]:
    """Mac pas encore démontés : même modèle, même configuration exacte, ou même palette."""
    base = ("SELECT m.*, l.code AS lot_code FROM macs m JOIN lots l ON l.id = m.lot_id"
            " WHERE m.id != ? AND m.statut IN ('a_diagnostiquer', 'diagnostique')")
    if portee == "config":
        return conn.execute(base + " AND m.reference IS ? AND m.modele_id IS ? AND m.processeur_id IS ? AND m.ram_go IS ?"
                            " AND m.ssd_go IS ? ORDER BY m.id",
                            (mac["id"], mac["reference"], mac["modele_id"], mac["processeur_id"], mac["ram_go"],
                             mac["ssd_go"])).fetchall()
    if portee == "lot":
        return conn.execute(base + " AND m.lot_id = ? ORDER BY m.id", (mac["id"], mac["lot_id"])).fetchall()
    if not mac["reference"]:
        return []
    return conn.execute(base + " AND m.reference = ? ORDER BY m.id", (mac["id"], mac["reference"])).fetchall()


def decisions_masse(conn, mac, modele_decisions: dict[str, dict], perso: dict | None = None,
                    preuve_origine: str | None = None, origine_confirmee: bool = False):
    """Décisions d'un Mac en démontage en série : le modèle, puis les choix propres à ce Mac (perso),
    puis les garde-fous du diagnostic, qui ont toujours le dernier mot.

    Renvoie (plan, {categorie_id: décision}, [(pièce, explication)]).
    """
    perso = perso or {}
    exceptions = []
    decisions = {}
    plan = plan_demontage(conn, mac)
    original = original_par_defaut(conn)
    codes_plan = {ligne["code"] for ligne in plan}
    par_code = {c["code"]: c["nom"] for c in conn.execute("SELECT code, nom FROM categories")}
    for code in modele_decisions:
        if code not in codes_plan and modele_decisions[code].get("decision") in CREE_PIECE:
            exceptions.append((par_code.get(code, code), "n'existe pas sur ce modèle : ignorée"))
    prises: dict[str, str] = {}
    for ligne in plan:
        modele_d = modele_decisions.get(ligne["code"])
        if modele_d is None:
            d = {"decision": decision_par_defaut(ligne["categorie"], ligne["etat"], prises.get(ligne["parent"] or "")),
                 "grade": ligne["grade"], "origine": "apple" if original else "inconnue", "quantite": 1}
        else:
            d = dict(modele_d)
            # « Grade de chaque Mac » : un Mac qui a son propre grade (A, B, C) le garde ; sinon celui du modèle.
            if d.pop("grade_du_mac", False) and mac["grade"] in ("A", "B", "C") and d.get("grade") != "HS":
                d["grade"] = mac["grade"]
        propre = perso.get(ligne["code"]) or {}
        if propre.get("decision") in DECISIONS:
            d["decision"] = propre["decision"]
        if propre.get("grade") in produits.GRADES:
            d["grade"] = propre["grade"]
        if ligne["etat"] == "defectueux" and d["decision"] in CREE_PIECE:
            exceptions.append((ligne["nom"], f"défectueux au diagnostic ({ligne['point']}) : non récupéré"
                               + (" — pour le garder malgré tout, ouvrez le démontage de ce Mac" if propre else "")))
            d["decision"] = "non_recupere"
        elif ligne["etat"] == "absent" and d["decision"] in CREE_PIECE:
            exceptions.append((ligne["nom"], "absent au diagnostic"))
            d["decision"] = "absent"
        if d.get("origine") == "apple" and not (origine_confirmee and _texte(preuve_origine)) and not original:
            d["origine"] = "inconnue"
        if d["decision"] == "ensemble" and prises.get(ligne["parent"] or "") not in ("vente", "interne"):
            d["decision"] = "non_recupere" if ligne["code"] in FAIBLE_VALEUR else "vente"
            exceptions.append((ligne["nom"], "son ensemble n'est pas gardé entier : vendue séparément"
                               if d["decision"] == "vente" else "son ensemble n'est pas gardé entier"))
        if ligne["verrouillee"]:
            d["decision"] = ligne["decision"]  # pièce déjà vendue ou réservée : on ne touche pas
        prises[ligne["code"]] = d["decision"]
        decisions[ligne["id"]] = d
    return plan, decisions, exceptions


def appliquer_en_masse(conn, operateur, modele_decisions: dict[str, dict], macs: list, preuve_origine: str | None = None,
                       origine_confirmee: bool = False, perso: dict | None = None, imprimer: bool = True) -> list[dict]:
    """Applique les mêmes décisions à plusieurs Mac, en respectant le diagnostic de chacun.

    - pièce défectueuse au diagnostic -> non récupérée (signalée comme exception) ;
    - pièce absente -> absente ; pièce inexistante sur ce modèle -> ignorée ;
    - perso : {code du Mac: {code de pièce: {decision, grade}}} — exceptions voulues par l'utilisateur ;
    - « Original Apple » seulement si l'utilisateur confirme avoir vérifié chaque Mac (preuve écrite).
    Chaque Mac est traité à part : une erreur sur l'un n'empêche pas les autres.
    Un Mac déjà démonté est mis à jour, jamais démonté une deuxième fois (aucune pièce en double).
    """
    resultats = []
    from .services import mac_par_code
    perso = perso or {}
    for m in macs:
        mac = mac_par_code(conn, m["code"])
        deja = conn.execute("SELECT COUNT(*) FROM pieces WHERE mac_id = ? AND statut != 'rebut'", (mac["id"],)).fetchone()[0]
        _, decisions, exceptions = decisions_masse(conn, mac, modele_decisions, perso.get(mac["code"]),
                                                   preuve_origine, origine_confirmee)
        try:
            with db.point_de_reprise(conn, "masse"):
                r = appliquer_demontage(conn, operateur, mac, decisions,
                                        preuve_origine=preuve_origine if origine_confirmee else None, imprimer=imprimer)
            resultats.append({"mac": mac["code"], "ok": True, "crees": r["crees"], "a_vendre": r["a_vendre"],
                              "retirees": r["retirees"], "exceptions": exceptions, "deja": deja})
        except ErreurMetier as e:
            resultats.append({"mac": mac["code"], "ok": False, "erreur": str(e), "crees": [], "a_vendre": 0,
                              "retirees": [], "exceptions": exceptions, "deja": deja})
    ok = [r for r in resultats if r["ok"]]
    if ok:
        journaliser(conn, operateur, ok[0]["mac"], "Démontage en masse",
                    f"{len(ok)} Mac, {sum(len(r['crees']) for r in ok)} pièce(s) créée(s)")
    return resultats


_FAMILLES_EXCEPTIONS = [
    ("défectueux au diagnostic", "danger", "Non récupéré, défectueux au diagnostic"),
    ("absent au diagnostic", "attention", "Absent au diagnostic"),
    ("vendue séparément", "info", "Vendu séparément (son ensemble n'est pas gardé entier)"),
    ("son ensemble n'est pas gardé entier", "gris", "Non récupéré (son ensemble n'est pas gardé entier)"),
    ("n'existe pas sur ce modèle", "gris", "N'existe pas sur ce modèle"),
]


def resumer_exceptions(exceptions: list[tuple[str, str]]) -> list[dict]:
    """Exceptions d'un Mac regroupées par raison, pour un écran de contrôle lisible :
    « Non récupéré, défectueux au diagnostic : Écran complet, Dalle LCD »."""
    groupes: dict[str, dict] = {}
    for nom, texte in exceptions:
        for motif, classe, titre in _FAMILLES_EXCEPTIONS:
            if motif in texte:
                break
        else:
            classe, titre = "gris", texte
        g = groupes.setdefault(titre, {"classe": classe, "titre": titre, "pieces": [], "details": []})
        g["pieces"].append(nom)
        g["details"].append(f"{nom} : {texte}")
    ordre = {c: i for i, c in enumerate(["danger", "attention", "info", "gris"])}
    return sorted(groupes.values(), key=lambda g: ordre.get(g["classe"], 9))


def _details_crees(conn, codes: list[str], produits_avant: set[int]) -> list[dict]:
    if not codes:
        return []
    lignes = conn.execute(
        "SELECT p.code, p.statut, p.grade, c.nom AS categorie, c.code AS categorie_code, c.ordre, pr.id AS produit_id,"
        " pr.code AS produit_code, g.libelle FROM pieces p JOIN categories c ON c.id = p.categorie_id"
        " LEFT JOIN produits pr ON pr.groupe_id = p.groupe_id LEFT JOIN groupes g ON g.id = p.groupe_id"
        f" WHERE p.code IN ({','.join('?' * len(codes))}) ORDER BY c.ordre, p.id", codes).fetchall()
    return [{"code": r["code"], "statut": r["statut"], "grade": r["grade"], "categorie": r["categorie"],
             "categorie_code": r["categorie_code"], "libelle": r["libelle"],
             "produit": r["produit_code"] if r["produit_id"] in produits_avant else None,
             "produit_nouveau": r["produit_id"] is not None and r["produit_id"] not in produits_avant} for r in lignes]


def simuler_en_masse(conn, operateur, modele_decisions: dict[str, dict], macs: list, perso: dict | None = None,
                     preuve_origine: str | None = None, origine_confirmee: bool = False) -> dict:
    """Écran de contrôle : fait réellement le démontage en série… puis l'annule entièrement.

    Ce qui est affiché avant de valider est donc exactement ce que la validation produira
    (mêmes règles, même code), sans rien écrire : ni pièce, ni numéro, ni étiquette.
    """
    produits_avant = {r[0] for r in conn.execute("SELECT id FROM produits")}
    with db.simulation(conn):
        resultats = appliquer_en_masse(conn, operateur, modele_decisions, macs, preuve_origine, origine_confirmee,
                                       perso=perso, imprimer=False)
        for r in resultats:
            r["details"] = _details_crees(conn, r["crees"], produits_avant)
        nouveaux_produits = {d["libelle"] for r in resultats for d in r["details"] if d["produit_nouveau"]}
        existants = {d["produit"] for r in resultats for d in r["details"] if d["produit"]}
    par_piece: dict[str, dict] = {}
    for r in resultats:
        for d in r["details"]:
            x = par_piece.setdefault(d["categorie_code"], {"nom": d["categorie"], "vente": 0, "ensemble": 0, "interne": 0})
            x[{"en_stock": "vente", "integree": "ensemble", "interne": "interne"}.get(d["statut"], "vente")] += 1
    ok = [r for r in resultats if r["ok"]]
    return {
        "resultats": resultats,
        "macs": len(ok),
        "erreurs": len(resultats) - len(ok),
        "pieces": sum(len(r["crees"]) for r in ok),
        "a_vendre": sum(r["a_vendre"] for r in ok),
        "exceptions": sum(len(r["exceptions"]) for r in resultats),
        "nouveaux_produits": len(nouveaux_produits),
        "produits_existants": len(existants),
        "par_piece": par_piece,
        "empreinte": empreinte_resultats(resultats),
    }


def empreinte_resultats(resultats: list[dict]) -> str:
    """Résumé de ce qui sera créé, Mac par Mac (types de pièces), pour vérifier que rien n'a changé
    entre l'écran de contrôle et la validation (autre poste, diagnostic modifié…)."""
    import hashlib
    morceaux = []
    for r in sorted(resultats, key=lambda x: x["mac"]):
        types = sorted(f"{d['categorie_code']}:{d['statut']}:{d['grade']}" for d in r.get("details", []))
        morceaux.append(f"{r['mac']}|{r['ok']}|{len(r['crees'])}|{len(r.get('retirees', []))}|{','.join(types)}")
    return hashlib.sha256("\n".join(morceaux).encode()).hexdigest()[:16]


def differences_de_configuration(macs: list, reference=None) -> dict[str, list[str]]:
    """{code du Mac: [différences]} par rapport au Mac modèle, ou à la configuration la plus fréquente.

    Une couleur, un processeur ou une capacité différente donne d'autres produits : c'est signalé,
    jamais corrigé en silence.
    """
    champs = [("reference", "Référence"), ("modele", "Modèle"), ("processeur_nom", "Processeur"), ("ram_go", "Mémoire"),
              ("ssd_go", "Stockage"), ("couleur", "Couleur")]

    def valeur(m, k):
        try:
            return m[k]
        except (IndexError, KeyError):
            return None
    if reference is None:
        if not macs:
            return {}
        from collections import Counter
        reference = {k: Counter(valeur(m, k) for m in macs).most_common(1)[0][0] for k, _ in champs}
    else:
        reference = {k: valeur(reference, k) for k, _ in champs}
    unite = {"ram_go": " Go", "ssd_go": " Go"}
    sortie = {}
    for m in macs:
        diff = []
        for k, nom in champs:
            v, r = valeur(m, k), reference.get(k)
            if v != r:
                texte_v = f"{v}{unite.get(k, '')}" if v not in (None, "") else "non renseigné"
                texte_r = f"{r}{unite.get(k, '')}" if r not in (None, "") else "non renseigné"
                diff.append(f"{nom} : {texte_v} (modèle : {texte_r})")
        sortie[m["code"]] = diff
    return sortie


def modifier_piece_sur_macs(conn, operateur, macs: list, code_categorie: str, decision: str | None = None,
                            grade: str | None = None, imprimer: bool = True) -> list[dict]:
    """Change le sort d'un même type de pièce sur plusieurs Mac déjà démontés (ex. toutes les batteries -> grade C).

    Reprend le démontage enregistré de chaque Mac et ne change que cette pièce : les pièces existantes sont
    mises à jour (jamais recréées), une pièce vendue ou réservée bloque le Mac concerné, une pièce
    défectueuse au diagnostic n'est jamais remise en vente par ce biais.
    """
    categorie = conn.execute("SELECT * FROM categories WHERE code = ?", (code_categorie,)).fetchone()
    if not categorie:
        raise ErreurMetier("Type de pièce inconnu.")
    if decision and decision not in DECISIONS:
        raise ErreurMetier("Choix inconnu.")
    if grade and grade not in produits.GRADES_TOUS:
        raise ErreurMetier("Grade inconnu.")
    if not decision and not grade:
        raise ErreurMetier("Choisissez le nouveau sort de la pièce ou son nouveau grade.")
    from .services import mac_par_code
    resultats = []
    for m in macs:
        mac = mac_par_code(conn, m["code"])
        enregistrees = {r["categorie_id"]: r for r in conn.execute("SELECT * FROM demontages WHERE mac_id = ?", (mac["id"],))}
        if not enregistrees:
            resultats.append({"mac": mac["code"], "ok": False, "erreur": "pas encore démonté", "crees": [], "retirees": [],
                              "avant": None, "apres": None})
            continue
        plan = plan_demontage(conn, mac)
        ligne = next((x for x in plan if x["code"] == code_categorie), None)
        if ligne is None:
            resultats.append({"mac": mac["code"], "ok": False, "erreur": f"pas de {categorie['nom'].lower()} sur ce modèle",
                              "crees": [], "retirees": [], "avant": None, "apres": None})
            continue
        if ligne["verrouillee"]:
            bloquees = ", ".join(p["code"] for p in ligne["pieces"]) or categorie["nom"]
            resultats.append({"mac": mac["code"], "ok": False, "crees": [], "retirees": [], "avant": None, "apres": None,
                              "erreur": f"{bloquees} déjà vendue ou réservée : on n'y touche plus"})
            continue
        decisions = {x["id"]: {"decision": x["decision"], "grade": x["grade"], "origine": x["origine"] or "inconnue",
                               "quantite": x["quantite"], "note": x["note"]} for x in plan}
        cible = decisions[ligne["id"]]
        avant = f"{DECISIONS[cible['decision']]} · {cible['grade'] or '—'}"
        if decision:
            cible["decision"] = decision
        if grade:
            cible["grade"] = grade
        if ligne["etat"] == "defectueux" and cible["decision"] == "vente" and cible["grade"] != "HS":
            resultats.append({"mac": mac["code"], "ok": False, "crees": [], "retirees": [], "avant": avant, "apres": None,
                              "erreur": f"défectueux au diagnostic ({ligne['point']}) : à modifier sur la fiche du Mac"})
            continue
        # Les composants d'un ensemble qui n'est plus gardé entier deviennent des pièces séparées (ou non récupérées).
        garde = {x["code"]: decisions[x["id"]]["decision"] for x in plan}
        for x in plan:
            dx = decisions[x["id"]]
            if dx["decision"] == "ensemble" and garde.get(x["parent"] or "") not in ("vente", "interne"):
                dx["decision"] = "non_recupere" if x["code"] in FAIBLE_VALEUR or x["etat"] == "defectueux" else "vente"
                garde[x["code"]] = dx["decision"]
        apres = f"{DECISIONS[cible['decision']]} · {cible['grade'] or '—'}"
        try:
            with db.point_de_reprise(conn, "piece_masse"):
                r = appliquer_demontage(conn, operateur, mac, decisions, imprimer=imprimer)
            resultats.append({"mac": mac["code"], "ok": True, "crees": r["crees"], "retirees": r["retirees"],
                              "avant": avant, "apres": apres, "pieces": [p["code"] for p in ligne["pieces"]]})
        except ErreurMetier as e:
            resultats.append({"mac": mac["code"], "ok": False, "erreur": str(e), "crees": [], "retirees": [],
                              "avant": avant, "apres": apres})
    ok = [r for r in resultats if r["ok"]]
    if ok:
        journaliser(conn, operateur, categorie["nom"], "Modification groupée",
                    f"{len(ok)} Mac : " + (DECISIONS[decision] if decision else "") + (f" grade {grade}" if grade else ""))
    return resultats


def simuler(conn, fonction, *args, **kwargs):
    """Exécute une opération d'écriture puis l'annule : pour montrer le résultat avant de valider."""
    with db.simulation(conn):
        return fonction(conn, *args, **kwargs)


def modifier_piece(conn, operateur, piece, grade=None, origine=None, preuve=None, dommage=None, dommage_note=None,
                   description=None, etat_technique=None) -> None:
    """Grade, fonctionnement (état technique), origine (avec preuve), dommage d'une pièce : elle change de groupe si besoin.

    Utilisable à tout moment après le diagnostic ou le démontage : une pièce notée OK puis trouvée défectueuse
    passe HS (et l'inverse), son produit et son démontage suivent."""
    if etat_technique and etat_technique not in ETATS_TECHNIQUES:
        raise ErreurMetier("État de fonctionnement inconnu.")
    grade = grade or piece["grade"]
    if grade and grade not in produits.GRADES_TOUS:
        raise ErreurMetier("Grade inconnu.")
    ancien_technique = piece["etat_technique"] if "etat_technique" in piece.keys() else None
    esthetique = piece["grade_esthetique"] if "grade_esthetique" in piece.keys() else None
    if grade in GRADES_ESTHETIQUES:
        esthetique = grade
    technique = etat_technique or ancien_technique
    if not etat_technique:
        if produits.pour_pieces(grade):
            technique = "defectueux"
        elif (grade in GRADES_ESTHETIQUES or grade == "D") and ancien_technique == "defectueux":
            technique = "fonctionnel"  # remise en grade A/B/C/D : elle marche
    if technique == "defectueux":
        grade = grade if grade in ("N", "E", "X") else "HS"   # défaut d'écran précis gardé (nappe, eau, noir)
    elif produits.pour_pieces(grade):
        grade = esthetique if esthetique in GRADES_ESTHETIQUES else "B"
    origine = origine or piece["origine"] or "inconnue"
    if origine not in produits.ORIGINES:
        raise ErreurMetier("Origine inconnue.")
    preuve_finale = piece["preuve_origine"]
    if origine == "apple":
        if _texte(preuve):
            preuve_finale = f"{_texte(preuve)} — constaté par {operateur or 'opérateur'} le {maintenant()[:10]}"
        if not preuve_finale:
            raise ErreurMetier("« Original Apple » demande une preuve (ex. numéro Apple sur la pièce, Mac jamais ouvert).")
    else:
        preuve_finale = None
    if piece["statut"] in ("vendue",):
        raise ErreurMetier(f"{piece['code']} est vendue : sa fiche n'est plus modifiable.")
    dommage = piece["dommage"] if dommage is None else (1 if dommage else 0)
    conn.execute("UPDATE pieces SET grade = ?, origine = ?, preuve_origine = ?, dommage = ?, dommage_note = ?,"
                 " description = COALESCE(?, description), etat_technique = ?, grade_esthetique = ? WHERE id = ?",
                 (grade, origine, preuve_finale, dommage, _texte(dommage_note) if dommage else None, _texte(description),
                  technique, esthetique, piece["id"]))
    changements = []
    if technique != ancien_technique and technique:
        changements.append(f"fonctionnement : {ETATS_TECHNIQUES[technique].lower()}")
    if grade != piece["grade"]:
        changements.append(f"grade {piece['grade'] or '?'} → {grade}")
    if origine != (piece["origine"] or "inconnue"):
        changements.append(f"origine : {produits.ORIGINES[origine]}")
    if dommage != piece["dommage"]:
        changements.append("défaut signalé" if dommage else "défaut levé")
    journaliser(conn, operateur, piece["code"], "Fiche modifiée", ", ".join(changements) or None)
    if piece["mac_id"]:
        # Le démontage du Mac garde la même information : le rouvrir ne remet pas l'ancien état.
        seule = conn.execute("SELECT COUNT(*) FROM pieces WHERE mac_id = ? AND categorie_id = ? AND statut != 'rebut'",
                             (piece["mac_id"], piece["categorie_id"])).fetchone()[0] == 1
        if seule:
            conn.execute("UPDATE demontages SET grade = ?, etat_technique = ?, grade_esthetique = ?, origine = ?"
                         " WHERE mac_id = ? AND categorie_id = ?",
                         (grade, technique, esthetique, origine, piece["mac_id"], piece["categorie_id"]))
    produits.regrouper(conn, piece["id"])


def repercuter_diagnostic(conn, operateur, mac, avant: dict) -> list[str]:
    """Diagnostic corrigé après le démontage : les pièces déjà sorties du Mac prennent le nouvel état
    (OK → défectueux = HS, défectueux → OK = grade esthétique). Les pièces vendues ou réservées ne bougent pas.
    Renvoie les messages « P-… : défectueuse »."""
    apres = etat_des_pieces(conn, mac["id"])
    messages = []
    for code_cat in set(avant) | set(apres):
        e_avant = (avant.get(code_cat) or {}).get("etat")
        e_apres = (apres.get(code_cat) or {}).get("etat")
        if e_avant == e_apres or e_apres is None:
            continue
        technique = DIAG_VERS_TECHNIQUE.get(e_apres)
        if not technique:
            continue
        for p in conn.execute(
                "SELECT p.* FROM pieces p JOIN categories c ON c.id = p.categorie_id WHERE p.mac_id = ? AND c.code = ?"
                " AND p.statut NOT IN ('vendue', 'reservee', 'rebut')", (mac["id"], code_cat)).fetchall():
            if p["etat_technique"] == technique:
                continue
            modifier_piece(conn, operateur, p, etat_technique=technique)
            messages.append(f"{p['code']} : {ETATS_TECHNIQUES[technique].lower()}")
    return messages


# --------------------------------------------------------------------------
# Pièce achetée seule (sans palette ni facture)
# --------------------------------------------------------------------------

FOURNISSEUR_UNITE = "Achat à l'unité"


def lire_reference_saisie(texte: str | None) -> tuple[str | None, dict | None]:
    """Référence tapée ou scannée : A1706 telle quelle, ou numéro Apple 661-… converti en A-référence.

    Renvoie (référence, fiche 661 ou None). Un 661 ambigu ou inconnu est refusé avec son explication."""
    brut = (_texte(texte) or "").upper()
    if not brut:
        return None, None
    p661 = apple.piece_661(brut)
    if p661:
        ref = apple.reference_depuis_661(brut)
        if not ref:
            raise ErreurMetier(apple.decrire_661(p661) + " Indiquez la référence A… exacte.")
        return ref, p661
    trouve = re.search(r"\bA\d{4}\b", brut)
    return (trouve.group(0) if trouve else brut), None


def _valider_ligne_pieces(conn, categorie_id, reference, quantite, etat_technique, grade_esthetique, origine,
                          preuve_origine, couleur, quantite_max=20) -> dict:
    categorie = conn.execute("SELECT * FROM categories WHERE id = ?", (_entier(categorie_id, "Type de pièce inconnu."),)
                             ).fetchone()
    if not categorie:
        raise ErreurMetier("Choisissez le type de pièce.")
    reference, p661 = lire_reference_saisie(reference)
    if "reference" in (categorie["attributs"] or "reference").split(",") and not reference:
        raise ErreurMetier("Indiquez le modèle du téléphone (ex. iPhone 13)." if categorie["code"] == "TEL" else
                           "Indiquez la référence du Mac (A1706…) ou le numéro Apple 661-… de la pièce.")
    if reference and re.fullmatch(r"A\d{4}", reference) and not apple.reference_connue(conn, reference):
        raise ErreurMetier(f"{reference} n'est pas dans la base Apple : vérifiez la référence gravée sous le Mac.")
    if etat_technique not in ETATS_TECHNIQUES:
        raise ErreurMetier("Choisissez l'état technique de la pièce.")
    if etat_technique != "defectueux" and grade_esthetique not in GRADES_ESTHETIQUES and not (
            not grade_esthetique and etat_technique in ("non_teste", "test_impossible")):
        raise ErreurMetier("Le grade esthétique est A, B ou C (ou « À tester » pour une pièce pas encore testée).")
    origine = origine or "inconnue"
    if origine not in produits.ORIGINES:
        raise ErreurMetier("Origine inconnue.")
    if origine == "apple" and not _texte(preuve_origine):
        # Pas de réglage « original par défaut » ici : la pièce n'est pas démontée d'un de nos Mac.
        raise ErreurMetier("« Original Apple » demande une preuve (ex. numéro 661 gravé, étiquette Apple)."
                           " Indiquez-la ou choisissez une autre origine.")
    quantite = max(1, min(_entier(quantite, "La quantité doit être un nombre.") or 1, quantite_max))
    couleur = apple.trouver_couleur(conn, couleur) or _texte(couleur) if _texte(couleur) else None
    if not couleur and p661 and p661.get("couleur"):
        couleur = p661["couleur"]
    if not couleur and reference and re.fullmatch(r"A\d{4}", reference):
        seules = apple.couleurs_de(conn, reference)
        if len(seules) == 1:   # une seule couleur existe pour ce modèle (A1502 : Argent) : remplie d'office
            couleur = seules[0]
    return {"categorie": categorie, "reference": reference, "p661": p661, "quantite": quantite, "couleur": couleur,
            "origine": origine}


def _pieces_sur_support(conn, operateur, lot_id, v: dict, etat_technique, grade_esthetique, preuve_origine, note,
                        imprimer: bool, notes_support: str) -> dict:
    """Crée le Mac « support » caché (statut piece_seule) et ses pièces, comme un démontage."""
    reference, categorie = v["reference"], v["categorie"]
    modeles = apple.modeles(conn, reference=reference) if reference and re.fullmatch(r"A\d{4}", reference) else []
    mac_code = f"UNI-{prochain_numero(conn, 'UNI'):04d}"
    conn.execute(
        "INSERT INTO macs (code, lot_id, modele, reference, couleur, modele_id, statut, notes, cree_le)"
        " VALUES (?, ?, ?, ?, ?, ?, 'piece_seule', ?, ?)",
        (mac_code, lot_id, reference, reference, v["couleur"], modeles[0]["id"] if len(modeles) == 1 else None,
         notes_support, maintenant()))
    from .services import mac_par_code
    mac = mac_par_code(conn, mac_code)
    resultat = appliquer_demontage(conn, operateur, mac, {categorie["id"]: {
        "decision": "vente", "quantite": v["quantite"], "etat_technique": etat_technique,
        "grade_esthetique": grade_esthetique if etat_technique != "defectueux" else None,
        "origine": v["origine"], "note": _texte(note)}},
        preuve_origine=_texte(preuve_origine) if v["origine"] == "apple" else None, imprimer=imprimer,
        quantite_max=max(20, v["quantite"]))   # palette de pièces : jusqu'à 500 par ligne, jamais tronqué
    conn.execute("UPDATE macs SET statut = 'piece_seule' WHERE id = ?", (mac["id"],))
    if not grade_esthetique and etat_technique != "defectueux":
        # « À tester » : pas de grade tant que la page Contrôle n'est pas passée. Ces pièces forment leur propre
        # produit (grade « ? »), jamais mélangé à une annonce de pièces déjà contrôlées.
        conn.execute("UPDATE pieces SET grade = NULL, grade_esthetique = NULL WHERE mac_id = ?", (mac["id"],))
        conn.execute("UPDATE demontages SET grade = NULL, grade_esthetique = NULL WHERE mac_id = ?", (mac["id"],))
        for r in conn.execute("SELECT id FROM pieces WHERE mac_id = ?", (mac["id"],)).fetchall():
            produits.regrouper(conn, r["id"])
    return {"mac": mac_code, "pieces": resultat["crees"]}


def receptionner_pieces(conn, operateur, lot, lignes: list[dict], imprimer: bool = True) -> list[str]:
    """Palette (ou lot) qui contient des pièces ou des téléphones, pas des MacBook : écrans, top cases,
    iPhone… Chaque ligne = un type, une référence, une couleur, un état, une quantité. Le prix d'achat
    reste celui de la palette (jamais réparti arbitrairement entre les pièces)."""
    if not lignes:
        raise ErreurMetier("Ajoutez au moins une ligne (type de pièce et quantité).")
    crees = []
    for n, x in enumerate(lignes, 1):
        if x.get("origine") == "apple" and not _texte(x.get("preuve_origine")):
            # Choisi par l'opérateur sur la ligne de la palette : la trace dit qui l'a déclaré, et où.
            x = {**x, "preuve_origine": f"Déclarée Original Apple à la réception de {lot['code']} par {operateur}"}
        try:
            v = _valider_ligne_pieces(conn, x.get("categorie_id"), x.get("reference"), x.get("quantite"),
                                      x.get("etat_technique") or "fonctionnel", x.get("grade", "B"),
                                      x.get("origine") or "inconnue", x.get("preuve_origine"), x.get("couleur"),
                                      quantite_max=500)
        except ErreurMetier as exc:
            raise ErreurMetier(f"Ligne {n} : {exc}") from exc
        r = _pieces_sur_support(conn, operateur, lot["id"], v, x.get("etat_technique") or "fonctionnel",
                                x.get("grade", "B"), x.get("preuve_origine"), x.get("note"), imprimer,
                                f"Support de pièces reçues dans la palette {lot['code']} (pas un vrai Mac)")
        bac = (x.get("bac") or "").strip()
        if bac:
            # Bac choisi dès la réception : chaque pièce y reçoit son numéro (« R-05 1 ») avant l'impression.
            for code in r["pieces"]:
                numeroter(conn, operateur, conn.execute("SELECT * FROM pieces WHERE code = ?", (code,)).fetchone(), bac)
        crees += r["pieces"]
        journaliser(conn, operateur, lot["code"], "Pièces reçues",
                    f"{v['quantite']} × {v['categorie']['nom']}" + (f" {v['reference']}" if v["reference"] else "")
                    + (f" {v['couleur']}" if v["couleur"] else ""))
    return crees


def ajouter_piece_seule(conn, operateur, categorie_id, reference=None, quantite=1, etat_technique="fonctionnel",
                        grade_esthetique="B", origine="inconnue", preuve_origine=None, couleur=None,
                        provenance=None, date_achat=None, prix_achat=None, note=None, imprimer: bool = True) -> dict:
    """Ajoute une pièce (ou quelques pièces identiques) qui ne vient d'aucune palette ni facture.

    L'achat est enregistré comme un « lot » de type « unite » (prix exact payé, jamais réparti) porté par
    un Mac « support » caché (statut piece_seule) : la pièce suit ensuite le même chemin que les autres
    (produit, rangement, étiquette, annonce eBay, traçabilité)."""
    v = _valider_ligne_pieces(conn, categorie_id, reference, quantite, etat_technique, grade_esthetique, origine,
                              preuve_origine, couleur, quantite_max=20)
    categorie, reference, p661, quantite, couleur, origine = (v["categorie"], v["reference"], v["p661"], v["quantite"],
                                                             v["couleur"], v["origine"])
    from .services import fournisseur_id
    fid = fournisseur_id(conn, _texte(provenance) or FOURNISSEUR_UNITE)
    fournisseur = conn.execute("SELECT nom FROM fournisseurs WHERE id = ?", (fid,)).fetchone()[0]
    prix = _prix(prix_achat)
    lot_code = f"LOT-{prochain_numero(conn, 'LOT'):03d}"
    lot_id = conn.execute(
        "INSERT INTO lots (code, fournisseur, fournisseur_id, date_reception, quantite_annoncee, reference, notes,"
        " prix_achat, devise, cree_le, cree_par, type) VALUES (?, ?, ?, ?, NULL, ?, ?, ?, 'EUR', ?, ?, 'unite')",
        (lot_code, fournisseur, fid, _texte(date_achat) or maintenant()[:10], f"Pièce seule — {categorie['nom']}",
         _texte(note), prix, maintenant(), operateur)).lastrowid
    journaliser(conn, operateur, lot_code, "Pièce achetée seule",
                f"{quantite} × {categorie['nom']}" + (f" {reference}" if reference else "")
                + f" — {fournisseur}" + (f" — {prix:.2f} € payés" if prix else " — prix non renseigné")
                + (f" — lue depuis {apple.decrire_661(p661)}" if p661 else ""))
    r = _pieces_sur_support(conn, operateur, lot_id, v, etat_technique, grade_esthetique, preuve_origine, note, imprimer,
                            "Support d'une pièce achetée seule (pas un vrai Mac)")
    return {"lot": lot_code, "mac": r["mac"], "pieces": r["pieces"], "reference": reference, "p661": p661}


# --------------------------------------------------------------------------
# Contrôle à la chaîne : écrans (ou top cases) reçus seuls, testés un par un
# --------------------------------------------------------------------------

# code -> (bouton, phrase de l'annonce, mot du titre). Les défauts cochés rendent la pièce unique :
# annonce à elle seule, avec ses propres photos, jamais mélangée aux pièces parfaites.
DEFAUTS_CONTROLE = {
    "ECR": {
        "tache_petite": ("Petite tache jaunâtre", "petite tache jaunâtre visible sur fond blanc", "Petite Tache"),
        "tache_grande": ("Grande tache jaunâtre", "grande tache jaunâtre visible sur fond blanc", "Grande Tache"),
        "pixel": ("Pixel mort", "pixel(s) mort(s) visible(s)", "Pixel Mort"),
        "rayure_dalle": ("Rayures sur la dalle", "rayures sur la dalle", "Rayures"),
        "coque": ("Coque / capot abîmé", "coque (capot arrière) marquée", "Coque Marquée"),
        "charniere": ("Charnière abîmée", "charnière abîmée ou dure", "Charnière"),
    },
    "*": {
        "coque": ("Coque abîmée", "coque marquée", "Coque Marquée"),
        "rayure": ("Rayures", "rayures visibles", "Rayures"),
        "touche": ("Touche abîmée", "touche abîmée ou manquante", "Touche"),
    },
}


def defauts_controle(code_categorie: str) -> dict:
    return DEFAUTS_CONTROLE.get(code_categorie) or DEFAUTS_CONTROLE["*"]


def texte_defauts(code_categorie: str, defauts: list[str], autre: str | None = None) -> str:
    liste = defauts_controle(code_categorie)
    morceaux = [liste[d][1] for d in defauts if d in liste]
    if _texte(autre):
        morceaux.append(_texte(autre))
    texte = ", ".join(morceaux)
    return texte[:1].upper() + texte[1:] if texte else ""


def a_controler(conn, code_categorie: str = "ECR", lot_id: int | None = None) -> list:
    """Pièces reçues seules (palettes de pièces, achats à l'unité) pas encore contrôlées, rangées par modèle puis
    couleur (les A1932 gris à la suite, puis les A1932 argent…), dans l'ordre d'arrivée à l'intérieur."""
    sql = ("SELECT p.*, c.code AS categorie_code, c.nom AS categorie_nom, l.code AS lot_code,"
           " (SELECT b.code || ' ' || p.numero FROM bacs b WHERE b.id = p.bac_id AND p.numero IS NOT NULL) AS bac_code_num FROM pieces p"
           " JOIN categories c ON c.id = p.categorie_id JOIN macs m ON m.id = p.mac_id JOIN lots l ON l.id = m.lot_id"
           " WHERE c.code = ? AND m.statut = 'piece_seule' AND p.statut = 'en_stock' AND p.controle_le IS NULL")
    args: list = [code_categorie]
    if lot_id:
        sql += " AND l.id = ?"
        args.append(lot_id)
    return conn.execute(sql + " ORDER BY COALESCE(json_extract(p.attributs, '$.reference'), ''),"
                        " COALESCE(json_extract(p.attributs, '$.couleur'), ''), p.id", args).fetchall()


def controler_piece(conn, operateur, piece, etat_technique: str, grade: str | None, defauts: list[str],
                    autre: str | None = None, carton: str | None = None) -> str | None:
    """Résultat du test d'une pièce : fonctionnement, grade, défauts (texte de l'annonce). Elle change de produit
    si besoin : parfaite → avec ses semblables (même modèle, couleur, grade) ; défaut → son propre produit."""
    if piece["statut"] in ("vendue", "reservee"):
        raise ErreurMetier(f"{piece['code']} est {'vendue' if piece['statut'] == 'vendue' else 'réservée'} : plus de contrôle possible.")
    code_cat = conn.execute("SELECT code FROM categories WHERE id = ?", (piece["categorie_id"],)).fetchone()["code"]
    if code_cat == "ECR" and grade in produits.GRADES_ECRAN:
        etat_technique = "fonctionnel" if grade == "D" else "defectueux"   # D marche ; N, E, X pour pièces
    elif etat_technique != "defectueux" and grade not in GRADES_ESTHETIQUES:
        raise ErreurMetier("Choisissez le grade : A, B ou C.")
    connus = [d for d in defauts if d in defauts_controle(code_cat)]
    note = texte_defauts(code_cat, connus, autre)
    place = None
    if piece["numero"] and piece["bac_id"]:      # numérotée d'avance ou déjà contrôlée : elle garde son numéro
        b = conn.execute("SELECT code FROM bacs WHERE id = ?", (piece["bac_id"],)).fetchone()
        place = f"{b['code']} {piece['numero']}" if b else None
    elif (carton or "").strip():
        place = numeroter(conn, operateur, piece, carton)
    special = code_cat == "ECR" and grade in produits.GRADES_ECRAN
    modifier_piece(conn, operateur, piece, grade if (grade in GRADES_ESTHETIQUES or special) else None,
                   dommage=bool(note), dommage_note=note or None, etat_technique=etat_technique)
    conn.execute("UPDATE pieces SET controle_le = ?, controle_par = ?, defauts = ? WHERE id = ?",
                 (maintenant(), operateur, ",".join(connus) or None, piece["id"]))
    journaliser(conn, operateur, piece["code"], "Contrôlée",
                f"{ETATS_TECHNIQUES.get(etat_technique, etat_technique)}"
                + (f", grade {grade}" if (grade in GRADES_ESTHETIQUES and etat_technique != "defectueux") or special else "")
                + (f" — {note}" if note else " — parfaite"))
    produits.regrouper(conn, piece["id"])
    return place


def non_controlees(conn, groupe_id) -> int:
    """Écrans et top cases reçus seuls, encore en stock, pas encore passés par la page Contrôle : tant qu'il y
    en a dans un produit, il ne peut pas être mis en annonce (une annonce déjà en ligne n'est pas bloquée)."""
    if not groupe_id:
        return 0
    return conn.execute(
        "SELECT COUNT(*) FROM pieces p JOIN categories c ON c.id = p.categorie_id JOIN macs m ON m.id = p.mac_id"
        " WHERE p.groupe_id = ? AND c.code IN ('ECR', 'TC') AND m.statut = 'piece_seule'"
        " AND p.statut = 'en_stock' AND p.controle_le IS NULL", (groupe_id,)).fetchone()[0]


RE_CARTON = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,19}$")


def numeroter(conn, operateur, piece, carton: str) -> str:
    """Range la pièce dans le carton (créé s'il n'existe pas) avec le numéro suivant : « R-01 17 ».
    Une pièce déjà numérotée dans ce carton garde son numéro ; un numéro n'est jamais réutilisé."""
    code = (carton or "").strip().upper().replace(" ", "-")
    if not RE_CARTON.match(code):
        raise ErreurMetier("Nom du bac : lettres, chiffres et tirets, 20 caractères au plus (ex. R-01).")
    from .services import bac_par_code
    bac = bac_par_code(conn, code)
    if not bac:
        conn.execute("INSERT INTO bacs (code, notes, cree_le) VALUES (?, ?, ?)",
                     (code, "Bac numéroté (une annonce par pièce)", maintenant()))
        journaliser(conn, operateur, code, "Bac créé", "Bac numéroté, depuis la page Contrôle")
        bac = bac_par_code(conn, code)
    if piece["numero"] and piece["bac_id"] == bac["id"]:
        return f"{code} {piece['numero']}"
    numero = conn.execute("SELECT COALESCE(MAX(numero), 0) + 1 FROM pieces WHERE bac_id = ?", (bac["id"],)).fetchone()[0]
    conn.execute("UPDATE pieces SET bac_id = ?, numero = ? WHERE id = ?", (bac["id"], numero, piece["id"]))
    journaliser(conn, operateur, piece["code"], "Numérotée", f"{code} {numero}")
    return f"{code} {numero}"


def prochain_numero_carton(conn, carton: str | None) -> int | None:
    code = (carton or "").strip().upper()
    if not code:
        return None
    r = conn.execute("SELECT COALESCE(MAX(p.numero), 0) + 1 FROM pieces p JOIN bacs b ON b.id = p.bac_id"
                     " WHERE b.code = ?", (code,)).fetchone()
    return r[0] if r else 1


def numeroter_a_l_avance(conn, operateur, pieces, carton: str, nombre: int) -> list[str]:
    """Numérote d'avance les premières pièces pas encore numérotées (dans l'ordre de la liste) : « R-01 1 »…
    pour imprimer et coller les étiquettes avant le test. Le contrôle garde ensuite ce numéro."""
    faites = []
    for p in [x for x in pieces if not x["numero"]][:max(0, nombre)]:
        faites.append(numeroter(conn, operateur, p, carton))
    if not faites:
        raise ErreurMetier("Aucun écran à numéroter : ils ont déjà tous un numéro.")
    return faites


def voisines(conn, piece) -> dict | None:
    """Pièces du même type reçues ensemble (même palette ou même Mac), dans l'ordre de la page Contrôle
    (modèle, couleur, arrivée) : pour passer de l'une à l'autre sans revenir en arrière."""
    mac = conn.execute("SELECT id, lot_id, statut FROM macs WHERE id = ?", (piece["mac_id"],)).fetchone()
    if mac is None:
        return None
    if mac["statut"] == "piece_seule":   # pièces reçues seules : toute la palette (un support par ligne reçue)
        filtre, args = "m.lot_id = ? AND m.statut = 'piece_seule'", [mac["lot_id"]]
    else:
        filtre, args = "m.id = ?", [mac["id"]]
    codes = [r["code"] for r in conn.execute(
        "SELECT p.code FROM pieces p JOIN macs m ON m.id = p.mac_id WHERE " + filtre + " AND p.categorie_id = ?"
        " ORDER BY COALESCE(json_extract(p.attributs, '$.reference'), ''), COALESCE(json_extract(p.attributs, '$.couleur'), ''), p.id",
        (*args, piece["categorie_id"]))]
    if len(codes) < 2 or piece["code"] not in codes:
        return None
    i = codes.index(piece["code"])
    return {"precedente": codes[i - 1] if i > 0 else None, "suivante": codes[i + 1] if i + 1 < len(codes) else None,
            "rang": i + 1, "total": len(codes)}
