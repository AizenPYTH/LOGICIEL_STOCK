"""Impression des étiquettes : file d'attente persistante et envoi automatique.

Modes (Paramètres > Impression) :
  * dymo          : DYMO LabelWriter (450 Twin Turbo…) par son pilote Windows, sans fenêtre.
                    Rouleau gauche / droit au choix selon le type d'étiquette.
  * zebra_reseau  : envoi direct du ZPL à une imprimante Zebra en réseau (port 9100).
  * zebra_windows : envoi direct du ZPL à une imprimante Zebra installée sous Windows (USB).
  * navigateur    : page d'étiquettes + fenêtre d'impression (secours, toutes marques).

Chaque étiquette à imprimer est une ligne de la table « impressions » :
en_attente -> envoyee (dans la file Windows) -> imprimee, ou erreur après 3 essais.
Si l'imprimante est débranchée ou hors ligne, rien n'est envoyé : les étiquettes
attendent et partent d'elles-mêmes quand elle revient. Une pièce validée n'est
jamais mise deux fois en file automatiquement (doublons impossibles).
"""

from __future__ import annotations

import logging
import socket
import sys
import threading
import time
from datetime import datetime

journal = logging.getLogger("stock.impression")

ESSAIS_MAX = 3
LOT_MAX = 20            # étiquettes par travail Windows
ROULEAUX = {"gauche": "Rouleau gauche", "droit": "Rouleau droit"}
DISPOSITIONS = {"auto": "Automatique (d'après le pilote)", "horizontale": "Côte à côte dans la page",
                "verticale": "L'une au-dessus de l'autre dans la page"}
FORMAT_11353 = "11353"  # DYMO Multi-Purpose 13 × 25 mm, deux étiquettes par rangée
CODES = {"qr": "QR code", "code128": "Code-barres", "qr_code128": "QR code + code-barres"}
STATUTS = {"en_attente": "En attente", "envoyee": "Envoyée", "imprimee": "Imprimée", "erreur": "Erreur",
           "annulee": "Annulée"}


class ErreurImpression(Exception):
    pass


def _maintenant() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# --------------------------------------------------------------------------
# Envois ZPL (Zebra) — inchangés
# --------------------------------------------------------------------------

def envoyer_reseau(ip: str, port: int, donnees: bytes, delai: float = 6.0) -> None:
    if not ip:
        raise ErreurImpression("Adresse IP de l'imprimante non renseignée (Paramètres).")
    try:
        with socket.create_connection((ip, int(port or 9100)), timeout=delai) as s:
            s.sendall(donnees)
    except OSError as exc:
        raise ErreurImpression(f"Imprimante injoignable à {ip}:{port} ({exc}). Vérifiez qu'elle est allumée et sur le même réseau.") from exc


def imprimantes_windows() -> list[str]:
    if sys.platform != "win32":
        return []
    try:
        import win32print  # type: ignore
    except ImportError:
        return []
    drapeaux = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
    return sorted(p[2] for p in win32print.EnumPrinters(drapeaux))


def envoyer_windows(nom: str, donnees: bytes) -> None:
    if sys.platform != "win32":
        raise ErreurImpression("L'impression directe vers une imprimante Windows ne fonctionne que sous Windows.")
    if not nom:
        raise ErreurImpression("Choisissez l'imprimante Windows dans Paramètres.")
    try:
        import win32print  # type: ignore
    except ImportError as exc:
        raise ErreurImpression("Module d'impression Windows absent.") from exc
    try:
        h = win32print.OpenPrinter(nom)
        try:
            win32print.StartDocPrinter(h, 1, ("Etiquettes stock", None, "RAW"))
            try:
                win32print.StartPagePrinter(h)
                win32print.WritePrinter(h, donnees)
                win32print.EndPagePrinter(h)
            finally:
                win32print.EndDocPrinter(h)
        finally:
            win32print.ClosePrinter(h)
    except Exception as exc:  # pywintypes.error
        raise ErreurImpression(f"Échec de l'envoi à « {nom} » : {exc}") from exc


def envoyer_zpl(params: dict, texte_zpl: str) -> None:
    donnees = texte_zpl.encode("utf-8")
    mode = params.get("imprimante_mode")
    if mode == "zebra_reseau":
        envoyer_reseau(params.get("imprimante_ip", "").strip(), int(params.get("imprimante_port") or 9100), donnees)
    elif mode == "zebra_windows":
        envoyer_windows(params.get("imprimante_windows", ""), donnees)
    else:
        raise ErreurImpression("Le mode d'impression actuel n'utilise pas le ZPL.")


# --------------------------------------------------------------------------
# Réglages
# --------------------------------------------------------------------------

def gauche_seul(params: dict) -> bool:
    """Rouleau gauche uniquement (réglage par défaut) : jamais le rouleau droit, même s'il reste des étiquettes."""
    return (params.get("dymo_rouleaux") or "gauche") != "deux"


def rouleau_pour(params: dict, code: str) -> str:
    """Rouleau de la DYMO : le gauche seul, ou (réglage « deux rouleaux ») pièces sur l'un, le reste sur l'autre."""
    if gauche_seul(params):
        return "gauche"
    pieces = params.get("dymo_rouleau_pieces") or "gauche"
    autres = params.get("dymo_rouleau_autres") or ("droit" if pieces == "gauche" else "gauche")
    return pieces if code.upper().startswith("P-") else autres


def reglages_rouleau(params: dict, rouleau: str) -> dict:
    def nombre(cle, defaut):
        try:
            return max(10.0, float(str(params.get(cle) or defaut).replace(",", ".")))
        except ValueError:
            return defaut
    def mesure(cle, defaut=0.0):
        try:
            return float(str(params.get(cle) or defaut).replace(",", "."))
        except ValueError:
            return defaut
    par_rangee = 2 if str(params.get(f"dymo_{rouleau}_par_rangee") or "1") == "2" else 1
    disposition = params.get(f"dymo_{rouleau}_disposition") or "auto"
    return {
        "format": params.get(f"dymo_{rouleau}_format") or "",
        "largeur_mm": nombre(f"dymo_{rouleau}_largeur_mm", 57) if par_rangee == 1 else max(5.0, mesure(f"dymo_{rouleau}_largeur_mm", 13)),
        "hauteur_mm": nombre(f"dymo_{rouleau}_hauteur_mm", 32),
        "code": params.get(f"dymo_{rouleau}_code") if params.get(f"dymo_{rouleau}_code") in CODES else "qr",
        "nom": params.get("impression_nom", "1") == "1",
        "par_rangee": par_rangee,
        "espace_mm": max(0.0, mesure(f"dymo_{rouleau}_espace_mm")),
        "decalage_x_mm": mesure(f"dymo_{rouleau}_decalage_x_mm"),
        "decalage_y_mm": mesure(f"dymo_{rouleau}_decalage_y_mm"),
        "disposition": disposition if disposition in DISPOSITIONS else "auto",
    }


def rangee(reglages: dict):
    """Géométrie de la rangée (étiquettes 2 par 2) d'après les réglages d'un rouleau."""
    from .etiquettes import Rangee
    return Rangee(par_rangee=reglages["par_rangee"], largeur_mm=reglages["largeur_mm"], hauteur_mm=reglages["hauteur_mm"],
                  espace_mm=reglages["espace_mm"], decalage_x_mm=reglages["decalage_x_mm"],
                  decalage_y_mm=reglages["decalage_y_mm"], disposition=reglages["disposition"])


def params_pour(params: dict, nom: str | None) -> dict:
    """Réglages appliqués à l'imprimante utilisée : une MakeID (D50…) imprime une étiquette par page, au
    format de la cassette réglé dans son pilote (pas de rangée de deux, pas de rouleau, pas de format DYMO)."""
    from . import dymo
    if nom and "dymo" in nom.lower() and "twin" not in nom.lower() and params.get("dymo_rouleaux") == "deux":
        # DYMO à un seul rouleau (LabelWriter 550, 450…) : tout part sur ce rouleau, rien n'attend un rouleau absent
        params = {**params, "dymo_rouleaux": "gauche"}
    if not nom or not dymo.etiqueteuse_simple(nom):
        return params
    return {**params, "dymo_rouleaux": "gauche", "dymo_gauche_par_rangee": "1", "dymo_droit_par_rangee": "1",
            "dymo_gauche_format": "", "dymo_droit_format": "", "_makeid": "1"}


def pages_en_rangees(etiqs: list, par_rangee: int) -> list[list]:
    """Remplit les rangées dans l'ordre de la file : [a, b], [c, d]… ; s'il en reste une seule,
    la place d'à côté reste vide (None) — jamais un identifiant inventé ou recopié."""
    pages = []
    for debut in range(0, len(etiqs), par_rangee):
        page = list(etiqs[debut:debut + par_rangee])
        pages.append(page + [None] * (par_rangee - len(page)))
    return pages


# --------------------------------------------------------------------------
# File d'attente
# --------------------------------------------------------------------------

def mettre_en_file(conn, codes: list[str], origine: str = "auto", operateur=None, rouleau: str | None = None) -> int:
    """Ajoute des étiquettes à imprimer. Renvoie le nombre réellement ajouté.

    - jamais deux fois le même code en attente (double clic, double validation) ;
    - une impression automatique n'est pas refaite si le code a déjà été imprimé
      (la réimpression passe par le bouton « Réimprimer »).
    """
    from .poste import poste_de_la_requete
    from .services import parametres
    params = parametres(conn)
    poste = poste_de_la_requete()   # demandé depuis un poste connecté : imprimé sur SES imprimantes
    ajoutes = 0
    for code in codes:
        code = (code or "").strip().upper()
        if not code:
            continue
        if origine == "auto" and conn.execute(
                "SELECT 1 FROM impressions WHERE code = ? AND statut IN ('envoyee', 'imprimee')", (code,)).fetchone():
            continue
        r = "gauche" if gauche_seul(params) else (rouleau if rouleau in ROULEAUX else rouleau_pour(params, code))
        curseur = conn.execute(
            "INSERT OR IGNORE INTO impressions (code, rouleau, statut, origine, operateur, cree_le, poste)"
            " VALUES (?, ?, 'en_attente', ?, ?, ?, ?)", (code, r, origine, operateur, _maintenant(), poste))
        ajoutes += curseur.rowcount
    if ajoutes:
        reveiller()
    return ajoutes


def reimprimer(conn, code: str, operateur=None) -> int:
    return mettre_en_file(conn, [code], origine="reimpression", operateur=operateur)


def imprimer_test(conn, rouleau: str, operateur=None) -> int:
    from .services import parametres
    if rouleau not in ROULEAUX:
        raise ErreurImpression("Rouleau inconnu.")
    params = parametres(conn)
    if (params.get("imprimante_mode") or "dymo") == "dymo" and ENVOYEUR is None:
        from . import dymo
        params = params_pour(params, dymo.trouver(params.get("dymo_imprimante")) if dymo.disponible() else None)
    if rouleau == "droit" and gauche_seul(params):
        raise ErreurImpression("Le rouleau droit n'est pas utilisé (réglage « rouleau gauche uniquement »).")
    if reglages_rouleau(params, rouleau)["par_rangee"] == 2:
        return imprimer_test_paire(conn, operateur)
    return mettre_en_file(conn, [f"TEST-{rouleau.upper()}"], origine="test", operateur=operateur, rouleau=rouleau)


def codes_test_paire(conn) -> list[str]:
    """Deux identifiants différents pour le test de la rangée : les deux dernières pièces créées
    (en les scannant, le Zebra doit ouvrir chacune sa propre fiche), sinon TEST-A et TEST-B."""
    from .etiquettes import CODES_TEST_PAIRE
    pieces = [r[0] for r in conn.execute("SELECT code FROM pieces WHERE statut != 'rebut' ORDER BY id DESC LIMIT 2")]
    return list(reversed(pieces)) if len(pieces) == 2 else list(CODES_TEST_PAIRE)


def imprimer_test_paire(conn, operateur=None) -> int:
    """Une rangée de test sur le rouleau gauche : deux QR différents, un par étiquette."""
    codes = codes_test_paire(conn)
    for code in codes:  # un test redemandé repart même si ces étiquettes attendent déjà
        conn.execute("DELETE FROM impressions WHERE code = ? AND statut = 'en_attente'", (code,))
    return mettre_en_file(conn, codes, origine="test", operateur=operateur, rouleau="gauche")


def relancer(conn, impression_id: int) -> None:
    conn.execute("UPDATE impressions SET statut = 'en_attente', tentatives = 0, erreur = NULL"
                 " WHERE id = ? AND statut IN ('erreur', 'annulee')"
                 " AND NOT EXISTS (SELECT 1 FROM impressions i2 WHERE i2.code = impressions.code AND i2.statut = 'en_attente')",
                 (impression_id,))
    reveiller()


def relancer_erreurs(conn) -> int:
    n = 0
    for r in conn.execute("SELECT id FROM impressions WHERE statut = 'erreur' ORDER BY id").fetchall():
        relancer(conn, r["id"])
        n += 1
    return n


def annuler(conn, impression_id: int) -> None:
    conn.execute("UPDATE impressions SET statut = 'annulee' WHERE id = ? AND statut IN ('en_attente', 'erreur')",
                 (impression_id,))


def marquer_imprimees(conn, ids: list[int], imprimante: str) -> None:
    """Mode navigateur : l'utilisateur confirme que la page d'étiquettes est sortie."""
    for i in ids:
        conn.execute("UPDATE impressions SET statut = 'imprimee', imprime_le = ?, imprimante = ? WHERE id = ?"
                     " AND statut IN ('en_attente', 'erreur')", (_maintenant(), imprimante, i))


def liste(conn, statut: str | None = None, limite: int = 200):
    sql = "SELECT * FROM impressions"
    args: list = []
    if statut == "actives":
        sql += " WHERE statut IN ('en_attente', 'envoyee', 'erreur')"
    elif statut:
        sql += " WHERE statut = ?"
        args.append(statut)
    return conn.execute(sql + " ORDER BY id DESC LIMIT ?", (*args, limite)).fetchall()


def compteurs(conn) -> dict:
    lignes = dict(conn.execute("SELECT statut, COUNT(*) FROM impressions GROUP BY statut").fetchall())
    return {s: lignes.get(s, 0) for s in STATUTS}


def deja_imprime(conn, code: str) -> bool:
    return bool(conn.execute("SELECT 1 FROM impressions WHERE code = ? AND statut = 'imprimee'", (code,)).fetchone())


# --------------------------------------------------------------------------
# Envoi à l'imprimante
# --------------------------------------------------------------------------

_etat_lock = threading.Lock()
_etat: dict = {"pret": None, "message": "Pas encore vérifiée.", "imprimante": None, "verifie_le": None}


def etat_imprimante() -> dict:
    with _etat_lock:
        return dict(_etat)


def _noter_etat(**valeurs) -> None:
    with _etat_lock:
        _etat.update(valeurs, verifie_le=_maintenant())


_cache_sans_dymo = {"cle": None, "valeur": False, "le": 0.0}
DETECTION_SANS_DYMO = True  # coupée par les tests (le PC de test Windows n'a pas de DYMO)


def sans_dymo(params: dict) -> bool:
    """Réglé sur DYMO (réglage d'origine) mais aucune DYMO installée sur ce PC Windows : poste d'un collègue
    avec une imprimante ordinaire. « Imprimer » passe alors par la fenêtre d'impression de Windows, étiquettes
    sur une feuille A4. Une DYMO installée mais débranchée n'est pas concernée (les étiquettes l'attendent)."""
    if not DETECTION_SANS_DYMO or (params.get("imprimante_mode") or "dymo") != "dymo" or ENVOYEUR is not None:
        return False
    from . import dymo
    if not dymo.disponible():
        return False
    cle = params.get("dymo_imprimante") or ""
    instant = time.monotonic()
    if _cache_sans_dymo["cle"] != cle or instant - _cache_sans_dymo["le"] > 20:
        try:
            valeur = dymo.trouver(cle or None) is None
        except Exception:  # noqa: BLE001 — liste des imprimantes illisible : on garde le réglage
            valeur = False
        _cache_sans_dymo.update(cle=cle, valeur=valeur, le=instant)
    return bool(_cache_sans_dymo["valeur"])


def mode_reel(params: dict) -> str:
    """Le mode d'impression réellement utilisé (« navigateur » si aucune DYMO n'est installée)."""
    return "navigateur" if sans_dymo(params) else (params.get("imprimante_mode") or "dymo")


def verifier_imprimante(params: dict) -> dict:
    """État de l'imprimante selon le mode (vérifié avant chaque envoi)."""
    if sans_dymo(params):
        noms = [n for n in imprimantes_windows() if "dymo" not in n.lower()]
        return {"pret": True, "imprimante": None,
                "message": "Pas de DYMO sur ce PC : « Imprimer » ouvre la fenêtre d'impression de Windows, étiquettes"
                           " sur une feuille A4 (imprimantes détectées : " + (", ".join(noms[:4]) or "aucune") + ")."}
    mode = params.get("imprimante_mode") or "dymo"
    if mode == "dymo":
        from . import dymo
        if not dymo.disponible():
            r = {"pret": False, "imprimante": None,
                 "message": "Impression DYMO : fonctionne depuis le logiciel Windows (exe)."}
        else:
            nom = dymo.trouver(params.get("dymo_imprimante"))
            if not nom:
                r = {"pret": False, "imprimante": None,
                     "message": "Aucune DYMO ni MakeID trouvée : branchez-la en USB et installez son pilote Windows"
                                " (DYMO Connect, ou le pilote MakeID)."}
            else:
                e = dymo.etat(nom)
                r = {"pret": e["pret"], "imprimante": nom, "message": e["message"]}
    elif mode == "zebra_reseau":
        ip = params.get("imprimante_ip", "").strip()
        r = {"pret": bool(ip), "imprimante": ip, "message": f"Zebra réseau {ip}" if ip else "Adresse IP non renseignée."}
    elif mode == "zebra_windows":
        nom = params.get("imprimante_windows", "")
        r = {"pret": bool(nom), "imprimante": nom, "message": nom or "Imprimante Windows non choisie."}
    else:
        r = {"pret": False, "imprimante": None,
             "message": "Mode navigateur : les étiquettes en attente s'impriment depuis la page Impression."}
    _noter_etat(**r)
    return r


def _etiquettes(conn, lignes):
    from . import etiquettes
    resultat = []
    for ligne in lignes:
        e = etiquettes.etiquette_pour(conn, ligne["code"])
        resultat.append((ligne, e))
    return resultat


def pages_dymo(params, rouleau, etiqs: list) -> list:
    """Pages envoyées au pilote : une étiquette par page, ou une rangée de deux par page (11353)."""
    from . import etiquettes
    reglages = reglages_rouleau(params, rouleau)
    if reglages["par_rangee"] == 2:
        r = rangee(reglages)
        # Le nom de la pièce est toujours imprimé : sur 7 étiquettes d'un même Mac, on sait laquelle va où.
        return [lambda L, H, dpi, page=page: etiquettes.image_rangee(page, r, L, H, dpi, True)
                for page in pages_en_rangees(etiqs, 2)]
    if params.get("_makeid"):  # MakeID D50 : bande continue 26 mm, une étiquette par page (et par travail)
        fb = params.get("makeid_bande")
        lb = etiquettes.longueur_bac_mm(params.get("makeid_bac_longueur"))
        return [lambda L, H, dpi, e=e: etiquettes.image_makeid_page(e, L, H, dpi, fb, lb) for e in etiqs]
    return [lambda L, H, dpi, e=e: etiquettes.image(e, L, H, dpi, reglages["code"], reglages["nom"]) for e in etiqs]


def _envoyer_dymo(conn, params, nom, rouleau, lot):
    from . import dymo
    reglages = reglages_rouleau(params, rouleau)
    pages = pages_dymo(params, rouleau, [e for _, e in lot])
    titre = f"Stock Mac — {lot[0][1].code}" + (f" (+{len(lot) - 1})" if len(lot) > 1 else "")
    format_auto = FORMAT_11353 if reglages["par_rangee"] == 2 else None
    if params.get("_makeid"):
        # Une étiquette par travail : longueur de découpe sur mesure, et la D50 coupe à la fin de chaque travail.
        from .etiquettes import longueur_bac_mm, longueur_bande_mm
        fb = params.get("makeid_bande")
        lb = longueur_bac_mm(params.get("makeid_bac_longueur"))
        longueur = max(lb if e.bac else longueur_bande_mm(e, fb) for _, e in lot)
        return dymo.imprimer(nom, pages, rouleau=None, titre=titre, longueur_makeid=longueur)
    return dymo.imprimer(nom, pages, rouleau=rouleau, format_papier=reglages["format"] or None, titre=titre,
                         strict=gauche_seul(params), format_auto=format_auto)


def _envoyer_zebra(conn, params, lot):
    from . import etiquettes
    f = etiquettes.Format.depuis_parametres(params)
    envoyer_zpl(params, etiquettes.zpl([e for _, e in lot], f))


# Fonction d'envoi remplaçable (tests) : (conn, params, imprimante, rouleau, lot) -> {"travail": n|None}
ENVOYEUR = None


def traiter_file(conn) -> dict:
    """Une passe : suit les travaux envoyés, puis envoie les étiquettes en attente si l'imprimante est prête."""
    from .services import parametres
    params = parametres(conn)
    mode = mode_reel(params)
    bilan = {"imprimees": 0, "envoyees": 0, "erreurs": 0, "message": None}
    if mode == "dymo":
        try:
            _suivre_travaux(conn, params)
        except Exception as exc:  # noqa: BLE001 — un suivi impossible (imprimante supprimée…) ne bloque pas les envois
            journal.warning("Suivi des travaux Windows impossible : %s", exc)
            conn.rollback()
    attente = conn.execute("SELECT * FROM impressions WHERE statut = 'en_attente' AND poste IS NULL"
                           " ORDER BY id LIMIT 200").fetchall()
    if not attente:
        return bilan
    if mode == "navigateur" and ENVOYEUR is None:
        bilan["message"] = "Mode navigateur."
        return bilan
    e = verifier_imprimante(params) if ENVOYEUR is None else {"pret": True, "imprimante": "essai"}
    if not e["pret"]:
        bilan["message"] = e["message"]
        return bilan
    if mode == "dymo" and ENVOYEUR is None:
        params = params_pour(params, e["imprimante"])
    par_rouleau: dict[str, list] = {}
    for ligne in attente:
        # Rouleau gauche uniquement : même une étiquette mise en file pour le droit (avant ce réglage) part à gauche
        r = "gauche" if gauche_seul(params) else (ligne["rouleau"] or rouleau_pour(params, ligne["code"]))
        par_rouleau.setdefault(r, []).append(ligne)
    for rouleau, lignes in par_rouleau.items():
        taille_lot = 1 if params.get("_makeid") else LOT_MAX
        for debut in range(0, len(lignes), taille_lot):
            lot = _etiquettes(conn, lignes[debut:debut + taille_lot])
            inconnues = [ligne for ligne, et in lot if et is None]
            for ligne in inconnues:
                conn.execute("UPDATE impressions SET statut = 'erreur', erreur = ? WHERE id = ?",
                             (f"{ligne['code']} introuvable dans la base.", ligne["id"]))
                bilan["erreurs"] += 1
            lot = [(ligne, et) for ligne, et in lot if et is not None]
            if not lot:
                continue
            ids = [ligne["id"] for ligne, _ in lot]
            marques = ",".join("?" * len(ids))
            try:
                if ENVOYEUR is not None:
                    r = ENVOYEUR(conn, params, e["imprimante"], rouleau, lot) or {}
                elif mode == "dymo":
                    r = _envoyer_dymo(conn, params, e["imprimante"], rouleau, lot)
                else:
                    _envoyer_zebra(conn, params, lot)
                    r = {}
            except Exception as exc:  # noqa: BLE001 - toute erreur d'impression est gardée dans la file
                journal.warning("Impression impossible : %s", exc)
                conn.execute(f"UPDATE impressions SET tentatives = tentatives + 1, erreur = ?,"
                             f" statut = CASE WHEN tentatives + 1 >= {ESSAIS_MAX} THEN 'erreur' ELSE 'en_attente' END"
                             f" WHERE id IN ({marques})", (str(exc)[:300], *ids))
                conn.commit()
                bilan["erreurs"] += len(ids)
                bilan["message"] = str(exc)
                _noter_etat(pret=False, message=f"Échec d'impression : {exc}")
                return bilan
            travail = r.get("travail")
            if travail and mode == "dymo" and ENVOYEUR is None:
                conn.execute(f"UPDATE impressions SET statut = 'envoyee', tentatives = tentatives + 1, erreur = NULL,"
                             f" imprimante = ?, travail_windows = ?, imprime_le = ? WHERE id IN ({marques})",
                             (e["imprimante"], travail, _maintenant(), *ids))
                bilan["envoyees"] += len(ids)
            else:
                conn.execute(f"UPDATE impressions SET statut = 'imprimee', tentatives = tentatives + 1, erreur = NULL,"
                             f" imprimante = ?, travail_windows = ?, imprime_le = ? WHERE id IN ({marques})",
                             (e["imprimante"], travail, _maintenant(), *ids))
                bilan["imprimees"] += len(ids)
            conn.commit()
    return bilan


def _suivre_travaux(conn, params) -> None:
    """Étiquettes envoyées à Windows : imprimées si le travail a quitté la file ;
    si l'imprimante a été débranchée entre-temps, le travail bloqué est retiré et
    les étiquettes non sorties repassent en attente (pas de doublon, pas de perte)."""
    from . import dymo
    envoyees = conn.execute("SELECT * FROM impressions WHERE statut = 'envoyee' ORDER BY id").fetchall()
    if not envoyees or not dymo.disponible():
        return
    par_travail: dict[tuple, list] = {}
    for ligne in envoyees:
        par_travail.setdefault((ligne["imprimante"], ligne["travail_windows"]), []).append(ligne)
    for (nom, travail), lignes in par_travail.items():
        if not travail or not nom:
            continue
        suivi = dymo.suivre(nom, [travail]).get(travail, {"etat": "inconnu"})
        ids = [x["id"] for x in lignes]
        if suivi["etat"] == "imprime":
            conn.execute(f"UPDATE impressions SET statut = 'imprimee' WHERE id IN ({','.join('?' * len(ids))})", ids)
        elif suivi["etat"] == "bloque":
            # Une page = une rangée : en 2 par 2, chaque page sortie compte pour deux étiquettes
            par_page = reglages_rouleau(params_pour(params, nom), lignes[0]["rouleau"] or "gauche")["par_rangee"]
            sorties = min(len(ids), (suivi.get("pages") or 0) * par_page)
            try:
                dymo.supprimer_travail(nom, travail)
            except Exception:  # noqa: BLE001
                journal.exception("Suppression du travail Windows %s", travail)
            for i, x in enumerate(lignes):
                if i < sorties:
                    conn.execute("UPDATE impressions SET statut = 'imprimee' WHERE id = ?", (x["id"],))
                else:
                    conn.execute("UPDATE impressions SET statut = 'en_attente', travail_windows = NULL, erreur = ?"
                                 " WHERE id = ? AND NOT EXISTS (SELECT 1 FROM impressions i2 WHERE i2.code = ?"
                                 " AND i2.statut = 'en_attente')",
                                 (f"Imprimante interrompue ({suivi.get('message') or 'hors ligne'}) : renvoi automatique",
                                  x["id"], x["code"]))
            _noter_etat(pret=False, message=f"{nom} : impression interrompue, les étiquettes repartiront dès qu'elle sera prête.")
    conn.commit()


# --------------------------------------------------------------------------
# Tâche de fond
# --------------------------------------------------------------------------

_evenement = threading.Event()
_fil: threading.Thread | None = None


def reveiller() -> None:
    _evenement.set()


def demarrer(chemin_db) -> threading.Thread:
    """Imprime en continu tant que le logiciel est ouvert (≈ 1 s après chaque validation)."""
    global _fil
    if _fil and _fil.is_alive():
        return _fil

    def boucle():
        from . import db
        while True:
            _evenement.wait(timeout=8)
            _evenement.clear()
            time.sleep(0.4)  # laisse la validation se terminer (transaction)
            try:
                conn = db.connecter(chemin_db)
                try:
                    bilan = traiter_file(conn)
                    if bilan.get("message") and bilan["envoyees"] == 0 and bilan["imprimees"] == 0:
                        time.sleep(2)  # imprimante absente : on réessaie sans saturer
                finally:
                    conn.close()
            except Exception as exc:  # noqa: BLE001 - la boucle ne doit jamais s'arrêter
                journal.exception("File d'impression")
                _noter_etat(pret=False, message=f"File d'impression : {exc}")

    _fil = threading.Thread(target=boucle, daemon=True, name="impression-etiquettes")
    _fil.start()
    return _fil


# --------------------------------------------------------------------------
# Contrôle de fabrication de l'exe (lancer.py --verifier-impression)
# --------------------------------------------------------------------------

def controle_file(nom_imprimante: str) -> dict:
    """La file d'impression complète, en mode DYMO, sur une base neuve et temporaire :
    vérification de l'imprimante, envoi par le pilote, suivi du travail Windows, statut « imprimée »."""
    import tempfile
    from pathlib import Path

    from . import create_app, db
    from .services import enregistrer_parametres
    resultat: dict = {"ok": False, "imprimante": nom_imprimante, "passes": []}
    dossier = Path(tempfile.mkdtemp(prefix="stockmac-file-"))
    conn = db.connecter(create_app(dossier).config["CHEMIN_DB"])
    try:
        # L'imprimante de contrôle (PDF) n'a pas de rouleau gauche : réglage « deux rouleaux » (choix non strict),
        # rangée de deux (11353) à gauche, une étiquette par page à droite — les deux chemins du pilote.
        enregistrer_parametres(conn, {"imprimante_mode": "dymo", "dymo_imprimante": nom_imprimante,
                                      "dymo_rouleaux": "deux", "dymo_gauche_par_rangee": "2", "dymo_droit_par_rangee": "1"})
        imprimer_test(conn, "gauche")
        imprimer_test(conn, "droit")
        conn.commit()
        for _ in range(60):
            bilan = traiter_file(conn)
            lignes = [dict(x) for x in conn.execute(
                "SELECT code, rouleau, statut, travail_windows, imprimante, erreur FROM impressions ORDER BY id")]
            etat_passe = {"bilan": bilan, "statuts": [x["statut"] for x in lignes]}
            if not resultat["passes"] or resultat["passes"][-1] != etat_passe:
                resultat["passes"].append(etat_passe)
            resultat["lignes"] = lignes
            if all(x["statut"] in ("imprimee", "erreur") for x in lignes):
                break
            time.sleep(1)
        lignes = resultat.get("lignes", [])
        resultat["ok"] = bool(lignes) and all(x["statut"] == "imprimee" and x["travail_windows"] for x in lignes) \
            and any(p["statuts"] and set(p["statuts"]) == {"envoyee"} for p in resultat["passes"])
    except Exception as exc:  # noqa: BLE001
        resultat["erreur"] = repr(exc)
    finally:
        conn.close()
    return resultat


def verifier_exe(rapport: str) -> int:
    """Impression réelle depuis l'exe : directe (Microsoft Print to PDF), puis par la file en mode DYMO
    si une imprimante DYMO est installée (sur le serveur de fabrication : une DYMO « d'essai » qui écrit
    dans un fichier, puisqu'il n'y a pas de vraie DYMO branchée)."""
    import json
    from pathlib import Path

    from . import dymo
    resultat = {"direct": dymo.controle_direct()}
    nom = dymo.trouver(None)
    resultat["file"] = controle_file(nom) if nom else {"ok": False, "erreur": "Aucune imprimante DYMO installée."}
    resultat["ok"] = resultat["direct"]["ok"] and resultat["file"]["ok"]
    Path(rapport).write_text(json.dumps(resultat, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return 0 if resultat["ok"] else 1
