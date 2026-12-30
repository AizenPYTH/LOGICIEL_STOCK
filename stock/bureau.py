"""Le logiciel dans sa propre fenêtre Windows (pas dans un navigateur).

Le serveur tourne en arrière-plan : c'est lui que le téléphone Zebra contacte.
Le PC l'affiche dans une vraie fenêtre d'application, dessinée par Microsoft Edge
WebView2 (déjà présent sur Windows 10 et 11), comme EBAY MANAGER le fait avec
Electron. Fermer la fenêtre arrête le logiciel.

Connexion eBay : comme EBAY MANAGER, une petite fenêtre eBay s'ouvre ; dès qu'eBay
renvoie vers l'adresse de retour (celle qui contient « code= »), la navigation est
interceptée et le code est récupéré : rien à copier-coller.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

journal = logging.getLogger("stock.bureau")

TITRE = "SNOWOLF"
FOND = "#0a0b0d"
HOTES_EBAY = ("ebay.com", "ebay.fr", "ebay.de", "ebay.co.uk", "ebay.it", "ebay.es", "ebay.be", "ebaystatic.com")
DUREE_CONNEXION_EBAY = 15 * 60

TEXTES = {
    "global.quitConfirmation": "Fermer SNOWOLF ?\n\nLe téléphone Zebra ne pourra plus se connecter "
                               "et la synchronisation eBay s'arrête jusqu'à la prochaine ouverture.",
    "global.ok": "OK",
    "global.quit": "Fermer",
    "global.cancel": "Annuler",
    "global.saveFile": "Enregistrer le fichier",
    "windows.fileFilter.allFiles": "Tous les fichiers",
    "windows.fileFilter.otherFiles": "Autres types de fichiers",
}


class FenetreImpossible(Exception):
    """La fenêtre ne peut pas s'ouvrir sur ce PC (le logiciel passe alors par le navigateur)."""


# --------------------------------------------------------------------------
# Journal et messages (l'exe n'a pas de console)
# --------------------------------------------------------------------------

def preparer_journal(dossier: Path) -> Path:
    """Sans console, print() et les erreurs vont dans donnees/journal.txt."""
    fichier = Path(dossier) / "journal.txt"
    if sys.stdout is None or sys.stderr is None:
        try:
            if fichier.exists() and fichier.stat().st_size > 5 * 1024 * 1024:
                fichier.replace(fichier.with_name("journal.ancien.txt"))
            flux = open(fichier, "a", encoding="utf-8", buffering=1)  # noqa: SIM115 - ouvert jusqu'à la fin
        except OSError:
            flux = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        sys.stdout = sys.stdout or flux
        sys.stderr = sys.stderr or flux
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s",
                        stream=sys.stderr, force=True)
    return fichier


def message(texte: str, erreur: bool = False, question: bool = False) -> bool:
    """Boîte de message Windows (ou la console ailleurs). Renvoie True si l'utilisateur a cliqué OK."""
    if sys.platform != "win32":
        print(texte, file=sys.stderr)
        return True
    icone = 0x10 if erreur else 0x40
    boutons = 0x01 if question else 0x00  # OK/Annuler ou OK
    return ctypes.windll.user32.MessageBoxW(None, texte, TITRE, icone | boutons | 0x10000) == 1


# --------------------------------------------------------------------------
# Serveur et instance unique
# --------------------------------------------------------------------------

def deja_ouvert(adresse: str) -> bool:
    """Vrai si c'est SNOWOLF qui répond déjà sur ce port (et pas un autre programme)."""
    try:
        with urllib.request.urlopen(adresse + "/api/logiciel", timeout=3) as r:
            return json.loads(r.read().decode("utf-8")).get("logiciel") == "Stock Mac"
    except (OSError, ValueError):
        return False


def mettre_au_premier_plan(titre: str = TITRE) -> bool:
    """Si la fenêtre du logiciel est déjà ouverte, on la ramène devant au lieu d'en ouvrir une autre."""
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW(None, titre)
    if not hwnd:
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.SetForegroundWindow(hwnd)
    return True


def demarrer_serveur(app, port: int) -> threading.Thread:
    """Le serveur (PC + téléphone Zebra) tourne en arrière-plan tant que le logiciel est ouvert."""
    from waitress import serve

    from .reseau import port_occupe

    t = threading.Thread(target=serve, args=(app,), daemon=True, name="serveur",
                         kwargs={"host": "0.0.0.0", "port": port, "threads": 8, "ident": "LogicielStock"})
    t.start()
    for _ in range(100):
        if port_occupe(port):
            break
        time.sleep(0.1)
    # Studio photo : même adresse en HTTPS sur le port suivant (caméra en direct du téléphone)
    from . import https_local
    https_local.demarrer(app, port + 1, Path(app.config["DOSSIER_DONNEES"]))
    return t


def demarrer_services(chemin_db, demo: bool = False) -> threading.Thread | None:
    """Au démarrage : file d'impression des étiquettes, reprise des réglages d'EBAY MANAGER si besoin,
    puis synchronisation eBay automatique. Démonstration : seulement la file d'impression
    (étiquettes marquées « DÉMO ») ; ni sauvegardes, ni EBAY MANAGER, ni eBay."""
    from . import db, impression, poste, sauvegardes
    impression.demarrer(chemin_db)
    if demo:
        return None
    reglage = poste.lire(Path(chemin_db).parent)
    if reglage["principal"]:
        # Poste connecté : eBay et sauvegardes tournent sur le PC principal ; ici, seulement ses étiquettes.
        import socket
        return poste.demarrer_agent(chemin_db, reglage["principal"], reglage["nom"] or socket.gethostname()[:30])
    sauvegardes.demarrer(Path(chemin_db), Path(chemin_db).parent)
    from . import bibliotheque
    bibliotheque.precharger_en_arriere_plan(chemin_db, Path(chemin_db).parent / "photos")
    from .ebay import ebay_manager, synchro
    from .ebay.client import ErreurEbay

    def lancer():
        conn = db.connecter(chemin_db)
        try:
            if ebay_manager.importer_si_besoin(conn):
                conn.commit()
                journal.info("Réglages eBay repris d'EBAY MANAGER.")
                try:
                    pseudo = ebay_manager.verifier_connexion(conn)
                    conn.commit()
                    journal.info("Compte eBay connecté : %s", pseudo or "?")
                except ErreurEbay as exc:
                    conn.rollback()
                    journal.warning("Connexion eBay reprise mais non vérifiée : %s", exc)
        except Exception:  # noqa: BLE001 - le logiciel doit s'ouvrir quoi qu'il arrive
            journal.exception("Reprise des réglages d'EBAY MANAGER")
        finally:
            conn.close()
        synchro.demarrer(chemin_db)
        from .ebay import archive
        archive.demarrer(chemin_db, Path(chemin_db).parent)

    t = threading.Thread(target=lancer, daemon=True, name="demarrage-ebay")
    t.start()
    return t


# --------------------------------------------------------------------------
# Connexion eBay sans copier-coller (comme EBAY MANAGER)
# --------------------------------------------------------------------------

def _hote_ebay(hote: str) -> bool:
    hote = (hote or "").lower()
    return any(hote == h or hote.endswith("." + h) for h in HOTES_EBAY)


def _parametres(url: str) -> tuple[urllib.parse.SplitResult | None, dict]:
    try:
        u = urllib.parse.urlsplit(url)
    except ValueError:
        return None, {}
    params = dict(urllib.parse.parse_qsl(u.fragment))
    params.update(urllib.parse.parse_qsl(u.query))
    return u, params


def adresse_de_retour_ebay(url: str) -> str | None:
    """Port de extractCallback d'EBAY MANAGER : l'adresse de retour d'eBay qui porte le code, sinon None."""
    u, params = _parametres(str(url or ""))
    if not u or not params.get("code"):
        return None
    if _hote_ebay(u.hostname or ""):
        if "/oauth2/authorize" in u.path:
            return None
        # Sur les pages eBay, seule la page « autorisation réussie » compte.
        if params.get("isAuthSuccessful", "").lower() != "true" and "expires_in" not in params:
            return None
    return str(url)


def refus_ebay(url: str) -> bool:
    _, params = _parametres(str(url or ""))
    return params.get("isAuthSuccessful", "").lower() == "false"


def fenetre_connexion_ebay(adresse_connexion: str, duree: int = DUREE_CONNEXION_EBAY) -> dict:
    """Ouvre eBay dans une fenêtre, attend l'autorisation et renvoie {ok, adresse} ou {ok: False, message}."""
    import webview

    fini = threading.Event()
    resultat: dict = {}

    def terminer(**valeurs):
        if not fini.is_set():
            resultat.update(valeurs)
            fini.set()

    def examiner(adresse) -> bool:
        adresse = str(adresse or "")
        if refus_ebay(adresse):
            terminer(ok=False, message="Autorisation refusée sur eBay : rien n'a été connecté.")
            return True
        retour = adresse_de_retour_ebay(adresse)
        if retour:
            terminer(ok=True, adresse=retour)
            return True
        return False

    fenetre = webview.create_window(
        "Connexion eBay — SNOWOLF", adresse_connexion, width=560, height=800, min_size=(420, 560),
        background_color="#FFFFFF", text_select=True,
    )

    def navigation(_sender, args):
        try:
            if examiner(args.Uri):
                args.Cancel = True  # la page de retour ne s'affiche même pas : le code reste neuf
        except Exception:  # noqa: BLE001
            journal.exception("Lecture de la navigation eBay")

    try:
        fenetre.native.webview.NavigationStarting += navigation
    except Exception:  # noqa: BLE001 - on se rabat sur la lecture de l'adresse affichée
        journal.warning("Interception de la navigation eBay impossible : lecture de l'adresse à la place.")
    fenetre.events.closed += lambda: terminer(ok=False, message="")

    def surveiller():
        while not fini.wait(0.5):
            try:
                examiner(fenetre.get_current_url())
            except Exception:  # noqa: BLE001
                pass

    threading.Thread(target=surveiller, daemon=True, name="connexion-ebay").start()
    if not fini.wait(duree):
        terminer(ok=False, message="La fenêtre eBay est restée ouverte trop longtemps : recommencez.")
    try:
        fenetre.destroy()
    except Exception:  # noqa: BLE001 - déjà fermée par l'utilisateur
        pass
    return resultat


class Pont:
    """Fonctions que les pages appellent dans la fenêtre (window.pywebview.api.…)."""

    def __init__(self, adresse: str, dossier: Path):
        self._adresse = adresse
        self._dossier = Path(dossier)
        self._connexion = threading.Lock()

    def connecter_ebay(self):
        if not self._connexion.acquire(blocking=False):
            return {"ok": False, "message": "La fenêtre de connexion eBay est déjà ouverte."}
        try:
            return fenetre_connexion_ebay(self._adresse + "/ebay/connexion")
        finally:
            self._connexion.release()

    def ouvrir_dossier_donnees(self):
        if sys.platform == "win32":
            os.startfile(self._dossier)  # noqa: S606 - dossier des données du logiciel
        return {"ok": True}


# --------------------------------------------------------------------------
# Fenêtre principale
# --------------------------------------------------------------------------

def _taille(webview) -> tuple[int, int, bool]:
    """1440 × 900 si l'écran le permet ; sur un petit écran, la fenêtre s'ouvre en plein écran."""
    try:
        ecran = webview.screens[0]
        largeur, hauteur = ecran.width, ecran.height
    except Exception:  # noqa: BLE001
        return 1440, 900, False
    if largeur < 1500 or hauteur < 960:
        return min(1440, largeur), min(900, hauteur), True
    return 1440, 900, False


# Texte de l'accueil cherché par les contrôles de l'exe (ici et dans la fabrication sur GitHub).
MARQUEUR_ACCUEIL = "De la palette à l'annonce eBay"


def _verifier(fenetre, fichier: str) -> None:
    """Contrôle automatique (fabrication de l'exe) : la fenêtre s'ouvre, la page et le pont sont là."""
    rapport: dict = {"ok": False}
    try:
        rapport["chargee"] = fenetre.events.loaded.wait(90)
        pont = False
        for _ in range(60):
            pont = bool(fenetre.evaluate_js(
                "!!(window.pywebview && window.pywebview.api && window.pywebview.api.connecter_ebay)"))
            if pont:
                break
            time.sleep(0.5)
        rapport.update(
            pont=pont,
            titre=fenetre.evaluate_js("document.title"),
            adresse=str(fenetre.get_current_url()),
            mode_bureau=bool(fenetre.evaluate_js("document.body.hasAttribute('data-bureau')")),
            accueil=bool(fenetre.evaluate_js(f"document.body.innerText.indexOf({json.dumps(MARQUEUR_ACCUEIL)}) >= 0")),
        )
        rapport["ok"] = bool(rapport["chargee"] and pont and rapport["mode_bureau"] and rapport["accueil"])
    except Exception as exc:  # noqa: BLE001
        rapport["erreur"] = repr(exc)
    Path(fichier).write_text(json.dumps(rapport, ensure_ascii=False, indent=2), encoding="utf-8")
    fenetre.destroy()


def _autoriser_camera(fenetre) -> None:
    """Studio photo sur le PC : la caméra de bureau USB est autorisée pour les pages du logiciel (sans question)."""
    fait = {"ok": False}

    def sur_le_fil_de_la_fenetre():
        # WebView2 ne se touche que depuis le fil de la fenêtre (sinon blocage possible de la fenêtre).
        if fait["ok"]:
            return
        fait["ok"] = True
        try:
            from Microsoft.Web.WebView2.Core import CoreWebView2PermissionKind, CoreWebView2PermissionState

            def demande(_s, args):
                if args.PermissionKind in (CoreWebView2PermissionKind.Camera, CoreWebView2PermissionKind.Microphone) and (
                        args.Uri.startswith("http://127.0.0.1") or args.Uri.startswith("http://localhost")):
                    args.State = CoreWebView2PermissionState.Allow
            fenetre.native.webview.CoreWebView2.PermissionRequested += demande
        except Exception:  # noqa: BLE001 — sinon, Windows pose simplement la question « Autoriser la caméra ? »
            journal.warning("Autorisation automatique de la caméra impossible : Windows demandera.")

    def brancher():
        if fait["ok"]:
            return
        try:
            from System import Action
            fenetre.native.BeginInvoke(Action(sur_le_fil_de_la_fenetre))   # sans attendre : jamais de blocage
        except Exception:  # noqa: BLE001
            journal.warning("Autorisation automatique de la caméra impossible : Windows demandera.")
    fenetre.events.loaded += brancher


def ouvrir_fenetre(adresse: str, dossier: Path, verifier: str | None = None, titre: str = TITRE) -> None:
    """Ouvre la fenêtre et rend la main quand elle est fermée. FenetreImpossible si WebView2 manque."""
    if sys.platform != "win32":
        raise FenetreImpossible("La fenêtre du logiciel n'existe que sous Windows.")
    try:
        import webview
        from webview.platforms import winforms
    except Exception as exc:  # noqa: BLE001 - .NET ou pywebview absents
        raise FenetreImpossible(f"composants de la fenêtre absents ({exc})") from exc
    if winforms.renderer != "edgechromium":
        raise FenetreImpossible("Microsoft Edge WebView2 n'est pas installé sur ce PC.")

    webview.settings["ALLOW_DOWNLOADS"] = True                 # sauvegardes ZIP, exports
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True  # « Voir sur eBay » → navigateur habituel
    largeur, hauteur, agrandie = _taille(webview)
    fenetre = webview.create_window(
        titre, adresse + "/?fenetre=bureau", js_api=Pont(adresse, dossier),
        width=largeur, height=hauteur, min_size=(1024, 640), maximized=agrandie,
        background_color=FOND, confirm_close=not verifier, text_select=True, zoomable=True,
    )
    _autoriser_camera(fenetre)
    stockage = Path(os.environ.get("LOCALAPPDATA") or dossier) / "LogicielStock" / "fenetre"
    stockage.mkdir(parents=True, exist_ok=True)
    webview.start(
        _verifier if verifier else None, (fenetre, verifier) if verifier else None,
        localization=TEXTES, gui="edgechromium", private_mode=False, storage_path=str(stockage),
    )
