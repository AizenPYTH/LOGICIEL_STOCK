"""Mise à jour du logiciel en un clic.

À chaque version vérifiée, la fabrication sur GitHub publie l'exe (avec son empreinte SHA-256)
comme « version » du dépôt public. L'exe sait de quelle fabrication il vient (fichier
build.json ajouté au moment de la fabrication). Il regarde au démarrage, puis toutes les
6 heures, s'il existe une version plus récente de son canal (sa branche).

Installer :
  1. sauvegarde de la base (« Avant mise à jour ») ;
  2. téléchargement du nouvel exe à côté de l'actuel, contrôle de son empreinte ;
  3. un petit script PowerShell attend la fermeture du logiciel, met le nouvel exe à la place,
     le lance, et remet l'ancien si le nouveau ne démarre pas dans les 2 minutes.
Les données (dossier « donnees ») ne sont jamais touchées. Sans build.json (logiciel lancé
depuis le code source, tests), rien n'est vérifié ni installé.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from .config import dossier_ressources

journal = logging.getLogger("stock.maj")

DEPOT_PAR_DEFAUT = "AizenPYTH/LOGICIEL_STOCK"
NOM_EXE = "LogicielStock.exe"
INTERVALLE_VERIFICATION = 6 * 3600
DELAI_DEMARRAGE = 120  # secondes laissées au nouvel exe pour répondre avant de remettre l'ancien
TAILLE_MINI = 5 * 1024 * 1024
VARIABLE_MARQUEUR = "STOCKMAC_MAJ_OK"

_verrou = threading.Lock()
ETAT: dict = {
    "verifie_le": None,      # horodatage de la dernière vérification réussie
    "erreur": None,          # dernière erreur de vérification (réseau…)
    "disponible": None,      # {build, tag, titre, notes, date, url_exe, url_sha256, taille}
    "installation": None,    # {etape, fait, total, erreur}
    "message": None,         # résultat de la dernière installation, affiché une fois
}


# --------------------------------------------------------------------------
# Version locale
# --------------------------------------------------------------------------

def version_locale() -> dict:
    """{build, canal, commit, date, depot} de l'exe ; build None hors exe fabriqué par GitHub."""
    try:
        d = json.loads((dossier_ressources() / "data" / "build.json").read_text(encoding="utf-8-sig"))
        return {"build": int(d["build"]), "canal": str(d["canal"]), "commit": d.get("commit"),
                "date": d.get("date"), "depot": d.get("depot") or DEPOT_PAR_DEFAUT}
    except (OSError, ValueError, KeyError, TypeError):
        return {"build": None, "canal": None, "commit": None, "date": None, "depot": DEPOT_PAR_DEFAUT}


def actif() -> bool:
    """Mises à jour possibles : exe fabriqué par GitHub, sous Windows."""
    return version_locale()["build"] is not None and getattr(sys, "frozen", False) and sys.platform == "win32"


# --------------------------------------------------------------------------
# Vérification (GitHub, dépôt public : aucune connexion nécessaire)
# --------------------------------------------------------------------------

def _get(url: str, timeout: float = 10):
    req = urllib.request.Request(url, headers={"User-Agent": "StockMac-mise-a-jour",
                                               "Accept": "application/vnd.github+json"})
    from .tls import contexte
    return urllib.request.urlopen(req, timeout=timeout, context=contexte())  # noqa: S310 - adresse https fixe


def _numero(tag: str, canal: str) -> int | None:
    m = re.fullmatch(re.escape(canal) + r"-build-(\d+)", tag or "")
    return int(m.group(1)) if m else None


def choisir(versions: list[dict], canal: str, build: int) -> dict | None:
    """La version la plus récente du canal, si elle est plus récente que la nôtre et complète."""
    meilleure = None
    for v in versions:
        if v.get("draft"):
            continue
        n = _numero(v.get("tag_name", ""), canal)
        if n is None or n <= build:
            continue
        fichiers = {a.get("name"): a for a in v.get("assets") or []}
        exe, empreinte = fichiers.get(NOM_EXE), fichiers.get(NOM_EXE + ".sha256")
        if not exe or not empreinte:
            continue
        if meilleure is None or n > meilleure["build"]:
            meilleure = {"build": n, "tag": v["tag_name"], "titre": v.get("name") or v["tag_name"],
                         "notes": (v.get("body") or "").strip(), "date": v.get("published_at"),
                         "url_exe": exe["browser_download_url"], "url_sha256": empreinte["browser_download_url"],
                         "taille": exe.get("size") or 0}
    return meilleure


def verifier(force: bool = False) -> dict:
    """Interroge GitHub (au plus toutes les 6 h sauf force) ; ne lève jamais d'erreur."""
    loc = version_locale()
    if loc["build"] is None:
        return etat_public()
    with _verrou:
        recent = bool(ETAT["verifie_le"]) and time.time() - ETAT["verifie_le"] < INTERVALLE_VERIFICATION
    if recent and not force:
        return etat_public()
    try:
        with _get(f"https://api.github.com/repos/{loc['depot']}/releases?per_page=50") as r:
            versions = json.loads(r.read().decode("utf-8"))
        dispo = choisir(versions, loc["canal"], loc["build"])
        with _verrou:
            ETAT.update(verifie_le=time.time(), erreur=None, disponible=dispo)
        if dispo:
            journal.info("Mise à jour disponible : %s", dispo["tag"])
    except Exception as exc:  # noqa: BLE001 - pas de réseau, GitHub indisponible… : on réessaiera
        with _verrou:
            ETAT["erreur"] = f"Vérification impossible ({exc.__class__.__name__}) : pas d'Internet ?"
        journal.warning("Vérification des mises à jour impossible : %s", exc)
    return etat_public()


def demarrer_verifications() -> threading.Thread | None:
    """Au démarrage de l'exe, puis toutes les 6 heures, en arrière-plan."""
    if version_locale()["build"] is None:
        return None

    def boucle():
        time.sleep(5)
        while True:
            verifier(force=True)
            time.sleep(INTERVALLE_VERIFICATION)

    t = threading.Thread(target=boucle, daemon=True, name="mises-a-jour")
    t.start()
    return t


def etat_public() -> dict:
    loc = version_locale()
    with _verrou:
        e = {k: (dict(v) if isinstance(v, dict) else v) for k, v in ETAT.items()}
    e["locale"] = loc
    e["actif"] = actif()
    e["verifie_texte"] = datetime.fromtimestamp(e["verifie_le"]).strftime("%d/%m à %H:%M") if e["verifie_le"] else None
    return e


def message_a_afficher() -> dict | None:
    """Résultat de la dernière installation, rendu une seule fois (bandeau de la première page)."""
    with _verrou:
        m, ETAT["message"] = ETAT["message"], None
    return m


# --------------------------------------------------------------------------
# Installation
# --------------------------------------------------------------------------

def _dossier_travail(donnees: Path) -> Path:
    d = Path(donnees) / "mise-a-jour"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _exe_actuel() -> Path:
    return Path(sys.executable).resolve()


def _avancer(**kw) -> None:
    with _verrou:
        ETAT["installation"] = {**(ETAT["installation"] or {}), **kw}


def _telecharger(url: str, chemin: Path, total: int) -> str:
    """Télécharge en suivant l'avancement ; renvoie l'empreinte SHA-256 du fichier."""
    h = hashlib.sha256()
    fait = 0
    with _get(url, timeout=60) as r, open(chemin, "wb") as f:
        while True:
            bloc = r.read(256 * 1024)
            if not bloc:
                break
            f.write(bloc)
            h.update(bloc)
            fait += len(bloc)
            _avancer(fait=fait, total=total)
    return h.hexdigest()


SCRIPT = r"""
param([string]$Parametres)
$ErrorActionPreference = 'Stop'
$p = Get-Content -Raw -Encoding UTF8 -LiteralPath $Parametres | ConvertFrom-Json
function Note($t) { Add-Content -LiteralPath $p.journal -Encoding UTF8 -Value ("{0:yyyy-MM-dd HH:mm:ss}  {1}" -f (Get-Date), $t) }
function Resultat($ok, $texte) {
  @{ ok = $ok; texte = $texte; build = $p.build; date = (Get-Date).ToString('s') } | ConvertTo-Json | Set-Content -LiteralPath $p.resultat -Encoding UTF8
}
function Lancer($exe, $marqueur) {
  if ($marqueur) { $env:STOCKMAC_MAJ_OK = $marqueur } else { Remove-Item Env:STOCKMAC_MAJ_OK -ErrorAction SilentlyContinue }
  if ($p.arguments.Count -gt 0) { Start-Process -FilePath $exe -ArgumentList $p.arguments -WorkingDirectory $p.dossier }
  else { Start-Process -FilePath $exe -WorkingDirectory $p.dossier }
}
$lance = $false
try {
  Note "Mise à jour vers la version $($p.build) : attente de la fermeture du logiciel"
  foreach ($id in $p.pids) { Wait-Process -Id $id -Timeout 60 -ErrorAction SilentlyContinue }
  Start-Sleep -Seconds 1
  if (Test-Path -LiteralPath $p.ancien) { Remove-Item -LiteralPath $p.ancien -Force }
  $deplace = $false
  for ($i = 0; $i -lt 30 -and -not $deplace; $i++) {
    try { Move-Item -LiteralPath $p.exe -Destination $p.ancien -Force; $deplace = $true } catch { Start-Sleep -Seconds 1 }
  }
  if (-not $deplace) { throw "le logiciel est encore ouvert (fermez aussi la démonstration)" }
  Move-Item -LiteralPath $p.nouveau -Destination $p.exe -Force
  if (Test-Path -LiteralPath $p.marqueur) { Remove-Item -LiteralPath $p.marqueur -Force }
  Note "Nouvelle version en place : démarrage"
  Lancer $p.exe $p.marqueur
  $lance = $true
  for ($i = 0; $i -lt $p.delai -and -not (Test-Path -LiteralPath $p.marqueur); $i++) { Start-Sleep -Seconds 1 }
  if (Test-Path -LiteralPath $p.marqueur) {
    Remove-Item -LiteralPath $p.marqueur -Force
    Resultat $true "Mise à jour installée : version $($p.build)."
    Note "Nouvelle version démarrée"
    exit 0
  }
  throw "la nouvelle version n'a pas démarré"
} catch {
  Note "Échec : $($_.Exception.Message) — retour à l'ancienne version"
  if ($lance) {  # seulement la nouvelle version qui ne répond pas, jamais un autre logiciel ouvert
    Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $p.exe } | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
  }
  if (Test-Path -LiteralPath $p.ancien) {
    if (Test-Path -LiteralPath $p.exe) { Move-Item -LiteralPath $p.exe -Destination $p.echec -Force -ErrorAction SilentlyContinue }
    Move-Item -LiteralPath $p.ancien -Destination $p.exe -Force
  }
  Resultat $false ("La mise à jour n'a pas pu s'installer : " + $_.Exception.Message + ". L'ancienne version a été remise, rien n'est perdu.")
  Lancer $p.exe $null
  exit 1
}
"""


def preparer_script(donnees: Path, nouveau: Path, build: int, exe: Path | None = None,
                    pids: list[int] | None = None, arguments: list[str] | None = None) -> tuple[Path, Path]:
    """Écrit le script de remplacement et ses paramètres ; renvoie (script, paramètres)."""
    exe = exe or _exe_actuel()
    travail = _dossier_travail(donnees)
    params = {
        "build": build,
        "exe": str(exe),
        "nouveau": str(nouveau),
        "ancien": str(travail / "version-precedente.exe"),
        "echec": str(travail / "version-refusee.exe"),
        "dossier": str(exe.parent),
        "marqueur": str(travail / "demarrage-ok.txt"),
        "resultat": str(travail / "resultat.json"),
        "journal": str(travail / "journal.txt"),
        "pids": pids if pids is not None else _pids_du_logiciel(exe),
        "arguments": arguments if arguments is not None else _arguments_relance(),
        "delai": DELAI_DEMARRAGE,
    }
    chemin_params = travail / "parametres.json"
    chemin_params.write_text(json.dumps(params, ensure_ascii=False, indent=1), encoding="utf-8")
    chemin_script = travail / "installer.ps1"
    chemin_script.write_text(SCRIPT.strip() + "\n", encoding="utf-8-sig")  # BOM : accents lus par PowerShell 5
    return chemin_script, chemin_params


def _pids_du_logiciel(exe: Path) -> list[int]:
    """Ce processus et, pour l'exe « onefile », le processus lanceur qui le contient."""
    pids = [os.getpid()]
    try:
        parent = os.getppid()
        sortie = subprocess.run(["tasklist", "/FI", f"PID eq {parent}", "/FO", "CSV", "/NH"], capture_output=True,
                                text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        if exe.name.lower() in sortie.lower():
            pids.append(parent)
    except (OSError, subprocess.SubprocessError):
        pass
    return pids


def _arguments_relance() -> list[str]:
    """Mêmes options qu'au lancement (ex. --demo), sans les options de contrôle de fabrication."""
    garder, args = [], sys.argv[1:]
    i = 0
    while i < len(args):
        a = args[i]
        if a.startswith("--verifier"):
            i += 3 if a in ("--verifier-facture", "--verifier-qr") else 2
            continue
        garder.append(a)
        i += 1
    return garder


def _lancer_script(script: Path, params: Path) -> None:
    drapeaux = 0
    for nom in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_NO_WINDOW"):
        drapeaux |= getattr(subprocess, nom, 0)
    commande = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                "-File", str(script), "-Parametres", str(params)]
    try:  # hors de la « tâche » Windows du lanceur, pour survivre à la fermeture du logiciel
        subprocess.Popen(commande, creationflags=drapeaux | 0x01000000, close_fds=True)  # CREATE_BREAKAWAY_FROM_JOB
    except OSError:
        subprocess.Popen(commande, creationflags=drapeaux, close_fds=True)


def _quitter() -> None:
    logging.shutdown()
    os._exit(0)


def installer(conn_fabrique, donnees: Path, operateur: str | None = None, quitter=_quitter) -> None:
    """Télécharge, vérifie et installe la version disponible (à lancer dans un fil à part)."""
    from . import sauvegardes

    dispo = etat_public()["disponible"]
    try:
        if not actif():
            raise RuntimeError("la mise à jour automatique ne marche que dans le logiciel Windows (exe)")
        if not dispo:
            raise RuntimeError("aucune nouvelle version")
        exe = _exe_actuel()
        if not os.access(exe.parent, os.W_OK):
            raise RuntimeError(f"le dossier du logiciel ({exe.parent}) est protégé en écriture : "
                               "déplacez le logiciel (avec son dossier « donnees ») dans un dossier à vous")
        _avancer(etape="Sauvegarde de vos données…", fait=0, total=dispo["taille"], erreur=None)
        conn = conn_fabrique()
        try:
            sauvegardes.creer(conn, Path(donnees), "avant-maj", operateur, f"avant la version {dispo['build']}")
        finally:
            conn.close()
        _avancer(etape="Téléchargement de la nouvelle version…")
        with _get(dispo["url_sha256"], timeout=30) as r:
            attendue = r.read().decode("ascii", "replace").split()[0].strip().lower()
        # Le téléchargement s'appelle « LogicielStock.nouveau.exe » : jamais « ….nouveau.nouveau.exe » si le logiciel
        # a lui-même été lancé depuis un fichier « .nouveau » (nom qui s'allongeait à chaque mise à jour).
        base = re.sub(r"(\.nouveau)+$", "", exe.stem, flags=re.I)
        nouveau = exe.with_name(f"{base}.nouveau.exe")
        try:
            nouveau.unlink(missing_ok=True)
        except OSError:
            # Fichier d'un essai précédent encore bloqué (antivirus, quarantaine) : on en prend un autre nom.
            nouveau = exe.with_name(f"{base}.nouveau-{datetime.now():%Y%m%d%H%M%S}.exe")
        empreinte = _telecharger(dispo["url_exe"], nouveau, dispo["taille"])
        if empreinte != attendue or nouveau.stat().st_size < TAILLE_MINI or nouveau.read_bytes()[:2] != b"MZ":
            nouveau.unlink(missing_ok=True)
            raise RuntimeError("le fichier téléchargé est incomplet ou abîmé (empreinte différente) : réessayez")
        _avancer(etape="Installation : le logiciel va se fermer puis se rouvrir tout seul…")
        script, params = preparer_script(donnees, nouveau, dispo["build"], exe)
        journal.info("Installation de la version %s", dispo["build"])
        _lancer_script(script, params)
        time.sleep(2)  # la page a le temps d'afficher « redémarrage »
        quitter()
    except Exception as exc:  # noqa: BLE001 - l'erreur s'affiche sur la page
        journal.exception("Mise à jour impossible")
        from .tls import message
        _avancer(etape=None, erreur=message(exc))


def lancer_installation(conn_fabrique, donnees: Path, operateur: str | None = None) -> bool:
    """Démarre l'installation en arrière-plan ; faux si une installation est déjà en cours."""
    with _verrou:
        en_cours = ETAT["installation"] and ETAT["installation"].get("etape") and not ETAT["installation"].get("erreur")
        if en_cours:
            return False
        ETAT["installation"] = {"etape": "Préparation…", "fait": 0, "total": 0, "erreur": None}
    threading.Thread(target=installer, args=(conn_fabrique, donnees, operateur), daemon=True,
                     name="installation-maj").start()
    return True


# --------------------------------------------------------------------------
# Au démarrage de la nouvelle version
# --------------------------------------------------------------------------

def signaler_demarrage(adresse: str, donnees: Path | None = None) -> None:
    """Nouvelle version lancée par le script : dès que le serveur répond, on le lui dit."""
    marqueur = os.environ.pop(VARIABLE_MARQUEUR, None)
    if not marqueur:
        return
    with _verrou:  # affiché dès la première page de la nouvelle version
        ETAT["message"] = {"ok": True, "texte": f"Mise à jour installée : version {version_locale()['build']}."}

    def attendre():
        from .bureau import deja_ouvert
        for _ in range(90):
            if deja_ouvert(adresse):
                Path(marqueur).write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
                break
            time.sleep(1)
        # Le script écrit alors « réussi » : déjà affiché ci-dessus, on ne le remontre pas au prochain lancement.
        chemin = Path(donnees) / "mise-a-jour" / "resultat.json" if donnees else None
        for _ in range(30):
            if chemin and chemin.exists():
                try:
                    if json.loads(chemin.read_text(encoding="utf-8-sig")).get("ok"):
                        chemin.unlink()
                    return
                except (OSError, ValueError):
                    pass
            time.sleep(1)

    threading.Thread(target=attendre, daemon=True, name="maj-demarrage").start()


def lire_resultat(donnees: Path) -> dict | None:
    """Résultat laissé par le script (succès ou retour à l'ancienne version) : affiché une fois."""
    chemin = Path(donnees) / "mise-a-jour" / "resultat.json"
    try:
        r = json.loads(chemin.read_text(encoding="utf-8-sig"))
        chemin.unlink()
    except (OSError, ValueError):
        return None
    with _verrou:
        ETAT["message"] = {"ok": bool(r.get("ok")), "texte": r.get("texte") or ""}
    return ETAT["message"]
