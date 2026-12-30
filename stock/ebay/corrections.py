"""Corriger des annonces eBay déjà en ligne (toutes, pas seulement celles du logiciel), avec retour en arrière.

Ce qui peut changer : titre, prix, quantité disponible, caractéristiques, description de l'état, description.
Rien n'est terminé ni supprimé. Avant chaque correction, l'annonce est relue chez eBay et son état d'avant est
gardé dans DOSSIER_DONNEES/corrections_ebay/<opération>.json : « annuler » remet exactement les anciennes valeurs.

- Titre, caractéristiques, descriptions : ReviseFixedPriceItem (les caractéristiques sont renvoyées en entier,
  eBay remplaçant toute la liste).
- Prix et quantité disponible : ReviseInventoryStatus (quantité = ce qui reste à vendre).
"""
from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime
from pathlib import Path

from ..services import ErreurMetier, maintenant
from . import compte
from .client import ErreurEbay
from .trading import _appel, _cdata, _x

MAX_ANNONCES = 50
CHAMPS = ("titre", "prix", "quantite", "caracteristiques", "etat_description", "description")


def dossier(donnees: Path) -> Path:
    d = Path(donnees) / "corrections_ebay"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _numero(v) -> str:
    n = str(v or "").strip()
    if not re.fullmatch(r"\d{9,15}", n):
        raise ErreurMetier(f"N° d'annonce eBay invalide : {v!r}")
    return n


def valider(modifications: list[dict]) -> list[dict]:
    """Contrôle et normalise la demande (sans rien envoyer)."""
    if not modifications:
        raise ErreurMetier("Aucune annonce à corriger.")
    if len(modifications) > MAX_ANNONCES:
        raise ErreurMetier(f"{MAX_ANNONCES} annonces au plus par correction : découpez la demande.")
    propres, vus = [], set()
    for m in modifications:
        n = _numero(m.get("item_id"))
        if n in vus:
            raise ErreurMetier(f"L'annonce {n} est demandée deux fois.")
        vus.add(n)
        p = {"item_id": n}
        if m.get("titre") not in (None, ""):
            t = " ".join(str(m["titre"]).split())
            if len(t) > 80:
                raise ErreurMetier(f"Titre trop long pour {n} ({len(t)} caractères, 80 au plus).")
            p["titre"] = t
        if m.get("prix") not in (None, ""):
            try:
                prix = round(float(str(m["prix"]).replace(",", ".")), 2)
            except ValueError as exc:
                raise ErreurMetier(f"Prix illisible pour {n}.") from exc
            if not 0.5 <= prix <= 20000:
                raise ErreurMetier(f"Prix hors limites pour {n} : {prix}")
            p["prix"] = f"{prix:.2f}"
        if m.get("quantite") not in (None, ""):
            try:
                q = int(m["quantite"])
            except (TypeError, ValueError) as exc:
                raise ErreurMetier(f"Quantité illisible pour {n}.") from exc
            if not 1 <= q <= 9999:
                raise ErreurMetier(f"Quantité pour {n} : entre 1 et 9999 (pour arrêter une annonce, faites-le sur eBay).")
            p["quantite"] = q
        if m.get("caracteristiques"):
            car = {}
            for nom, val in dict(m["caracteristiques"]).items():
                nom = str(nom).strip()
                if not nom:
                    continue
                if val in (None, "", []):
                    car[nom] = None                                    # à retirer
                else:
                    vals = val if isinstance(val, list) else [val]
                    car[nom] = [str(x).strip()[:65] for x in vals if str(x).strip()][:30]
            if car:
                p["caracteristiques"] = car
        if m.get("etat_description") is not None and str(m["etat_description"]).strip() != "":
            p["etat_description"] = str(m["etat_description"]).strip()[:1000]
        if m.get("description") not in (None, ""):
            p["description"] = str(m["description"])
        if len(p) == 1:
            raise ErreurMetier(f"Rien à changer pour l'annonce {n}.")
        propres.append(p)
    return propres


def _aspects_apres(avant: dict, changements: dict) -> dict:
    apres = {k: list(v) for k, v in (avant or {}).items()}
    for nom, vals in changements.items():
        cle = next((k for k in apres if k.lower() == nom.lower()), nom)
        if vals is None:
            apres.pop(cle, None)
        else:
            apres[cle] = vals
    return apres


def _specifics(aspects: dict) -> str:
    return "<ItemSpecifics>" + "".join(
        f"<NameValueList><Name>{_x(n)}</Name>" + "".join(f"<Value>{_x(v)}</Value>" for v in vals) + "</NameValueList>"
        for n, vals in aspects.items() if vals) + "</ItemSpecifics>"


def _envoyer(env: str, jeton: str, n: str, champs: dict, aspects: dict | None) -> None:
    item = ""
    if "titre" in champs:
        item += f"<Title>{_x(champs['titre'])}</Title>"
    if aspects is not None:
        item += _specifics(aspects)
    if "etat_description" in champs:
        item += f"<ConditionDescription>{_x(champs['etat_description'])}</ConditionDescription>"
    if "description" in champs:
        item += f"<Description>{_cdata(champs['description'])}</Description>"
    if item:
        _appel(env, jeton, "ReviseFixedPriceItem", f"<Item><ItemID>{_x(n)}</ItemID>{item}</Item>")
    statut = ""
    if "prix" in champs:
        statut += f"<StartPrice>{_x(champs['prix'])}</StartPrice>"
    if "quantite" in champs:
        statut += f"<Quantity>{int(champs['quantite'])}</Quantity>"
    if statut:
        _appel(env, jeton, "ReviseInventoryStatus",
               f"<InventoryStatus><ItemID>{_x(n)}</ItemID>{statut}</InventoryStatus>")


def _local(conn, n: str, champs: dict) -> None:
    sets, vals = [], []
    for champ, col in (("titre", "titre"), ("prix", "prix")):
        if champ in champs:
            sets.append(f"{col} = ?")
            vals.append(champs[champ])
    if "quantite" in champs:
        sets.append("quantite = quantite_vendue + ?")
        vals.append(int(champs["quantite"]))
    if sets:
        conn.execute(f"UPDATE ebay_annonces SET {', '.join(sets)}, maj_le = ? WHERE item_id = ?",
                     (*vals, maintenant(), n))
        conn.commit()


def _ecrire(chemin: Path, op: dict) -> None:
    tmp = chemin.with_suffix(".tmp")
    tmp.write_text(json.dumps(op, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, chemin)


def corriger(conn, donnees: Path, modifications: list[dict], operateur: str | None = None) -> dict:
    from .archive import _get_item
    demandes = valider(modifications)
    r = compte.reglages(conn)
    if not compte.connecte(r):
        raise ErreurMetier("Compte eBay non connecté : Paramètres → eBay.")
    env = r["ebay_environnement"]
    op = {"id": datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4], "le": maintenant(),
          "operateur": operateur or "", "annulee": None, "annonces": []}
    chemin = dossier(donnees) / f"{op['id']}.json"
    for d in demandes:
        n = d["item_id"]
        ligne = {"item_id": n, "avant": {}, "apres": {}, "ok": False, "message": ""}
        op["annonces"].append(ligne)
        try:
            actuelle, _brut = _get_item(conn, n)
            if actuelle.get("statut_source") and actuelle["statut_source"] != "Active":
                raise ErreurEbay("annonce plus en ligne")
            champs = {k: v for k, v in d.items() if k in CHAMPS and k != "caracteristiques"}
            aspects = _aspects_apres(actuelle.get("aspects"), d["caracteristiques"]) if "caracteristiques" in d else None
            ligne["titre"] = actuelle.get("titre")
            for k in champs:
                ligne["avant"][k] = {"titre": actuelle.get("titre"), "prix": actuelle.get("prix"),
                                     "quantite": actuelle.get("quantite"), "etat_description": actuelle.get("etat_description"),
                                     "description": actuelle.get("description")}[k]
                ligne["apres"][k] = champs[k]
            if aspects is not None:
                ligne["avant"]["caracteristiques"] = actuelle.get("aspects") or {}
                ligne["apres"]["caracteristiques"] = aspects
            _ecrire(chemin, op)                                  # l'état d'avant est gardé AVANT d'envoyer
            _envoyer(env, compte.jeton_utilisateur(conn), n, champs, aspects)
            _local(conn, n, champs)
            ligne["ok"] = True
        except (ErreurEbay, ErreurMetier) as exc:
            ligne["message"] = str(exc)[:400]
        _ecrire(chemin, op)
    return op


def annuler(conn, donnees: Path, operation: str) -> dict:
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{4}", operation or ""):
        raise ErreurMetier("Correction introuvable.")
    chemin = dossier(donnees) / f"{operation}.json"
    if not chemin.is_file():
        raise ErreurMetier("Correction introuvable.")
    op = json.loads(chemin.read_text(encoding="utf-8"))
    if op.get("annulee"):
        raise ErreurMetier(f"Cette correction a déjà été annulée le {op['annulee']}.")
    r = compte.reglages(conn)
    env = r["ebay_environnement"]
    resultats = []
    for ligne in op["annonces"]:
        if not ligne.get("ok"):
            continue
        avant = dict(ligne["avant"])
        aspects = avant.pop("caracteristiques", None)
        champs = {k: v for k, v in avant.items() if v not in (None, "")}
        try:
            _envoyer(env, compte.jeton_utilisateur(conn), ligne["item_id"], champs, aspects)
            _local(conn, ligne["item_id"], champs)
            resultats.append({"item_id": ligne["item_id"], "ok": True})
        except ErreurEbay as exc:
            resultats.append({"item_id": ligne["item_id"], "ok": False, "message": str(exc)[:300]})
    op["annulee"] = maintenant()
    op["annulation"] = resultats
    _ecrire(chemin, op)
    return {"operation": operation, "remises": sum(1 for x in resultats if x["ok"]),
            "erreurs": [x for x in resultats if not x["ok"]]}


def lister(donnees: Path, limite: int = 30) -> list[dict]:
    ops = []
    for p in sorted(dossier(donnees).glob("*.json"), reverse=True)[:limite]:
        try:
            ops.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return ops


def resume_demande(conn, modifications: list[dict]) -> str:
    """Texte de la carte « À confirmer » : chaque annonce, avant → après (d'après la dernière lecture d'eBay)."""
    demandes = valider(modifications)
    lignes = [f"Corriger {len(demandes)} annonce(s) eBay (sauvegardées avant, annulables) :"]
    for d in demandes[:25]:
        a = conn.execute("SELECT titre, prix, quantite, quantite_vendue FROM ebay_annonces WHERE item_id = ?",
                         (d["item_id"],)).fetchone()
        lignes.append(f"• {d['item_id']} {('« ' + a['titre'][:60] + ' »') if a else ''}")
        if "titre" in d:
            lignes.append(f"   titre → « {d['titre']} »")
        if "prix" in d:
            lignes.append(f"   prix : {(a['prix'] if a else '?')} € → {d['prix']} €")
        if "quantite" in d:
            dispo = (a["quantite"] - a["quantite_vendue"]) if a else "?"
            lignes.append(f"   quantité disponible : {dispo} → {d['quantite']}")
        for nom, vals in (d.get("caracteristiques") or {}).items():
            lignes.append(f"   {nom} → {'(retirée)' if vals is None else ', '.join(vals)}")
        if "etat_description" in d:
            lignes.append(f"   description de l'état → « {d['etat_description'][:80]} »")
        if "description" in d:
            lignes.append("   description remplacée")
    if len(demandes) > 25:
        lignes.append(f"… et {len(demandes) - 25} autre(s).")
    return "\n".join(lignes)
