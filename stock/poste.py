"""Plusieurs PC sur le même réseau : un PC principal garde la base, les autres sont des « postes connectés ».

Un poste connecté affiche en direct les pages du PC principal (une seule base : aucun conflit, rien à
fusionner). Seuls les réglages d'imprimante de CE PC, sa file d'impression et sa mise à jour restent
locaux. Une étiquette demandée depuis le poste connecté est imprimée sur SES imprimantes : le PC
principal la garde de côté (colonne « poste ») et le poste vient la chercher toutes les secondes.
La base locale du poste connecté n'est jamais modifiée ni effacée : elle est seulement mise de côté.
"""
from __future__ import annotations

import http.client
import json
import logging
import re
import socket
import threading
import time
from pathlib import Path

journal = logging.getLogger("stock.poste")

FICHIER = "poste.json"
ENTETE = "X-Stock-Poste"
# Pages servies par ce PC lui-même (ses imprimantes, sa file, sa mise à jour, ce réglage).
LOCAUX = {"stock.parametres", "stock.test_impression", "stock.impressions", "stock.etiquette_bande_image",
          "stock.poste_connecte", "stock.mise_a_jour", "stock.mise_a_jour_verifier", "stock.mise_a_jour_installer"}
RE_ADRESSE = re.compile(r"^[A-Za-z0-9.\-]{1,100}(:\d{2,5})?$")
ENTETES_IGNORES = {"host", "connection", "keep-alive", "proxy-connection", "transfer-encoding", "upgrade",
                   "content-length", "accept-encoding", "te", "trailer"}


def lire(dossier: Path) -> dict:
    try:
        d = json.loads((Path(dossier) / FICHIER).read_text(encoding="utf-8"))
        return {"principal": str(d.get("principal") or "").strip(), "nom": str(d.get("nom") or "").strip()}
    except (OSError, ValueError):
        return {"principal": "", "nom": ""}


def normaliser(adresse: str, port_defaut: int) -> str:
    a = (adresse or "").strip().lower()
    a = re.sub(r"^https?://", "", a).split("/")[0]
    if not a:
        return ""
    if not RE_ADRESSE.match(a):
        raise ValueError("Adresse invalide : tapez l'adresse du PC principal, par ex. 192.168.1.20")
    return a if ":" in a else f"{a}:{port_defaut}"


def ecrire(dossier: Path, principal: str, nom: str) -> None:
    nom = re.sub(r"[^\w .\-]", "", nom or "", flags=re.UNICODE).strip()[:30] or socket.gethostname()[:30]
    (Path(dossier) / FICHIER).write_text(json.dumps({"principal": principal, "nom": nom}, ensure_ascii=False),
                                         encoding="utf-8")


def _hote_port(principal: str) -> tuple[str, int]:
    hote, _, port = principal.partition(":")
    return hote, int(port or 8765)


def tester(principal: str, delai: float = 3.0) -> dict:
    """Le PC principal répond-il ? Renvoie sa version et son nom."""
    try:
        hote, port = _hote_port(principal)
        c = http.client.HTTPConnection(hote, port, timeout=delai)
        c.request("GET", "/api/logiciel")
        r = c.getresponse()
        corps = r.read()
        c.close()
        if r.status != 200:
            return {"ok": False, "message": f"Le PC principal répond mal (code {r.status})."}
        d = json.loads(corps or b"{}")
        return {"ok": True, "version": d.get("version"), "message": "PC principal joignable."}
    except (OSError, ValueError) as exc:
        return {"ok": False, "message": f"PC principal injoignable ({principal}) : {exc}"}


# ---------------------------------------------------------------------------
# Relais des pages (poste connecté → PC principal)
# ---------------------------------------------------------------------------

def installer(app, principal: str, nom: str) -> None:
    from flask import request

    app.config["POSTE_PRINCIPAL"] = principal
    app.config["POSTE_NOM"] = nom
    app.config["SESSION_COOKIE_NAME"] = "session_poste"   # le cookie de session du principal passe tel quel
    hote, port = _hote_port(principal)

    def relayer():
        if request.endpoint in LOCAUX:
            return None
        return _relayer(request, hote, port, nom)

    app.before_request_funcs.setdefault(None, []).insert(0, relayer)


def _relayer(request, hote: str, port: int, nom: str):
    from flask import Response, render_template_string
    entetes = {k: v for k, v in request.headers.items() if k.lower() not in ENTETES_IGNORES}
    netloc = f"{hote}:{port}"
    for cle in ("Origin", "Referer"):
        if cle in entetes:
            entetes[cle] = re.sub(r"^https?://[^/]+", f"http://{netloc}", entetes[cle])
    entetes["Host"] = netloc
    entetes[ENTETE] = nom
    corps = request.get_data()
    chemin = request.full_path if request.query_string else request.path
    try:
        c = http.client.HTTPConnection(hote, port, timeout=120)
        c.request(request.method, chemin, body=corps or None, headers=entetes)
        r = c.getresponse()
        donnees = r.read()
        c.close()
    except OSError as exc:
        if request.path.startswith("/api/"):
            return Response(json.dumps({"ok": False, "message": "PC principal injoignable."}), status=503,
                            mimetype="application/json")
        return Response(render_template_string(PAGE_INJOIGNABLE, principal=netloc, erreur=str(exc)), status=503)
    sortie = Response(donnees, status=r.status)
    sortie.headers.clear()
    for k, v in r.getheaders():
        kl = k.lower()
        if kl in ENTETES_IGNORES:
            continue
        if kl == "location":
            v = re.sub(r"^https?://[^/]+", "", v) or "/"
        if kl == "set-cookie":
            v = re.sub(r";\s*Domain=[^;]+", "", v, flags=re.I)
        sortie.headers.add(k, v)
    return sortie


PAGE_INJOIGNABLE = """<!DOCTYPE html><html lang="fr"><meta charset="utf-8"><title>PC principal injoignable</title>
<body style="font-family:system-ui;max-width:640px;margin:60px auto;padding:0 20px;color:#101828">
<h1 style="font-size:22px">Le PC principal ne répond pas</h1>
<p>Ce PC est un <strong>poste connecté</strong> : il affiche les données du PC principal ({{ principal }}).</p>
<ol><li>Vérifiez que le PC principal est <strong>allumé</strong> et que <strong>Stock Mac y est ouvert</strong>.</li>
<li>Vérifiez que les deux PC sont sur le <strong>même réseau</strong> (même box / Wi-Fi).</li></ol>
<p><a href="/" style="font-weight:600">Réessayer</a> · <a href="/poste">Changer de mode (travailler seul sur ce PC)</a></p>
<p style="color:#667085;font-size:13px">Détail : {{ erreur }}</p></body></html>"""


# ---------------------------------------------------------------------------
# Impressions demandées depuis un poste connecté
# ---------------------------------------------------------------------------

ETIQUETTES_DISTANTES: dict[str, object] = {}   # code → Etiquette reçue du PC principal (côté poste connecté)


def poste_de_la_requete() -> str | None:
    """Côté PC principal : nom du poste connecté qui a fait la demande (None = ce PC, un téléphone…)."""
    try:
        from flask import has_request_context, request
        if has_request_context():
            nom = (request.headers.get(ENTETE) or "").strip()
            return nom[:30] or None
    except Exception:  # noqa: BLE001
        pass
    return None


def a_transmettre(conn, nom: str, limite: int = 50) -> list[dict]:
    """Côté PC principal : étiquettes en attente pour ce poste, avec leur texte. Marquées « transmise »."""
    from dataclasses import asdict

    from . import etiquettes
    lignes = conn.execute("SELECT * FROM impressions WHERE statut = 'en_attente' AND poste = ? ORDER BY id LIMIT ?",
                          (nom, limite)).fetchall()
    sortie = []
    for ligne in lignes:
        e = etiquettes.etiquette_pour(conn, ligne["code"])
        if e is None:
            conn.execute("UPDATE impressions SET statut = 'erreur', erreur = ? WHERE id = ?",
                         (f"{ligne['code']} introuvable dans la base.", ligne["id"]))
            continue
        conn.execute("UPDATE impressions SET statut = 'imprimee', imprimante = ?, imprime_le = datetime('now','localtime')"
                     " WHERE id = ?", (f"poste {nom}", ligne["id"]))
        sortie.append({"id": ligne["id"], "code": ligne["code"], "origine": ligne["origine"],
                       "operateur": ligne["operateur"], "etiquette": asdict(e)})
    conn.commit()
    return sortie


def demarrer_agent(chemin_db, principal: str, nom: str) -> threading.Thread:
    """Côté poste connecté : va chercher ses étiquettes chez le PC principal et les imprime ici."""
    t = threading.Thread(target=_boucle_agent, args=(chemin_db, principal, nom), daemon=True, name="poste-agent")
    t.start()
    return t


def recuperer_une_fois(conn, principal: str, nom: str) -> int:
    from urllib.parse import quote

    from . import etiquettes, impression
    hote, port = _hote_port(principal)
    c = http.client.HTTPConnection(hote, port, timeout=8)
    c.request("GET", "/api/poste/impressions?poste=" + quote(nom), headers={ENTETE: nom})
    r = c.getresponse()
    corps = r.read()
    c.close()
    if r.status != 200:
        return 0
    travaux = json.loads(corps or b"{}").get("travaux", [])
    n = 0
    for t in travaux:
        d = t["etiquette"]
        ETIQUETTES_DISTANTES[t["code"].upper()] = etiquettes.Etiquette(
            code=d["code"], titre=d["titre"], lignes=list(d.get("lignes") or []), bac=bool(d.get("bac")))
        n += impression.mettre_en_file(conn, [t["code"]], origine="manuel", operateur=t.get("operateur"))
    if n:
        conn.commit()
    return n


def _boucle_agent(chemin_db, principal: str, nom: str) -> None:
    from . import db
    while True:
        try:
            conn = db.connecter(chemin_db)
            try:
                recuperer_une_fois(conn, principal, nom)
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001 — principal éteint : on réessaie
            journal.debug("Poste connecté : %s", exc)
        time.sleep(1.2)
