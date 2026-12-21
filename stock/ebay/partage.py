"""Connexion eBay pour un collègue : un fichier protégé par mot de passe.

Sur le poste connecté : « Exporter pour un collègue » crée un fichier qui contient les identifiants
de l'application eBay (Client ID, Client Secret, RuName), le jeton de connexion du compte et les
réglages d'annonce du compte (politiques, emplacement d'expédition). Il est chiffré (AES-GCM,
clé tirée du mot de passe par scrypt) : sans le mot de passe, il est illisible.

Chez le collègue : « Importer une connexion » + le mot de passe → le logiciel est connecté au compte,
sans clés à copier ni page de connexion eBay. Rien n'est envoyé sur internet par ce mécanisme :
c'est la personne qui transmet le fichier (et le mot de passe, par un autre moyen).
"""

from __future__ import annotations

import base64
import json
import os
from datetime import datetime

from ..services import ErreurMetier
from . import compte

EN_TETE = b"STOCKMAC-CONNEXION-EBAY-1\n"
NOM_FICHIER = "connexion-ebay.stockmac"
MOT_DE_PASSE_MIN = 8
TAILLE_MAX = 256 * 1024
# Ce qui part dans le fichier : le compte et ses réglages d'annonce. Jamais le préfixe du poste,
# ni les dates de synchronisation, ni le jeton d'accès (il est recréé chez le collègue).
TRANSMIS = (
    "ebay_client_id", "ebay_client_secret", "ebay_runame", "ebay_environnement",
    "ebay_jeton_refresh", "ebay_refresh_expire", "ebay_utilisateur",
    "ebay_politique_livraison", "ebay_politique_paiement", "ebay_politique_retour", "ebay_emplacement",
    "ebay_politiques_cache", "ebay_emplacements_cache",
    "ebay_tva", "ebay_etat_ok", "ebay_etat_defectueux", "ebay_etat_non_teste", "ebay_pied_description",
    "ebay_gabarit", "ebay_boutique_nom", "ebay_boutique_slogan", "ebay_boutique_logo", "ebay_boutique_accroche", "ebay_texte_livraison", "ebay_texte_retours",
)


def _cle(mot_de_passe: str, sel: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt(salt=sel, length=32, n=2 ** 15, r=8, p=1).derive(mot_de_passe.encode("utf-8"))


def exporter(conn, mot_de_passe: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    r = compte.reglages(conn)
    if not compte.connecte(r):
        raise ErreurMetier("Connectez d'abord le compte eBay sur ce poste : il n'y a rien à transmettre.")
    if len(mot_de_passe or "") < MOT_DE_PASSE_MIN:
        raise ErreurMetier(f"Choisissez un mot de passe d'au moins {MOT_DE_PASSE_MIN} caractères.")
    contenu = json.dumps({"format": 1, "cree_le": datetime.now().strftime("%Y-%m-%d %H:%M"),
                          "reglages": {k: r.get(k, "") for k in TRANSMIS}}, ensure_ascii=False).encode("utf-8")
    sel, nonce = os.urandom(16), os.urandom(12)
    chiffre = AESGCM(_cle(mot_de_passe, sel)).encrypt(nonce, contenu, EN_TETE)
    return EN_TETE + base64.b64encode(sel + nonce + chiffre) + b"\n"


def importer(conn, contenu: bytes, mot_de_passe: str) -> str:
    """Enregistre la connexion reçue (secrets rechiffrés pour CE poste). Renvoie le pseudo du compte."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not contenu or len(contenu) > TAILLE_MAX or not contenu.startswith(EN_TETE):
        raise ErreurMetier("Ce fichier n'est pas une connexion eBay exportée par Stock Mac.")
    try:
        brut = base64.b64decode(contenu[len(EN_TETE):].strip(), validate=True)
    except ValueError as exc:
        raise ErreurMetier("Fichier de connexion abîmé : demandez-en un nouveau.") from exc
    sel, nonce, chiffre = brut[:16], brut[16:28], brut[28:]
    try:
        donnees = json.loads(AESGCM(_cle(mot_de_passe or "", sel)).decrypt(nonce, chiffre, EN_TETE))
    except (InvalidTag, ValueError) as exc:
        raise ErreurMetier("Mot de passe incorrect (ou fichier abîmé).") from exc
    valeurs = {k: v for k, v in (donnees.get("reglages") or {}).items() if k in TRANSMIS}
    if not compte.configure(valeurs) or not valeurs.get("ebay_jeton_refresh"):
        raise ErreurMetier("Ce fichier ne contient pas de connexion eBay complète : demandez-en un nouveau.")
    valeurs.update(ebay_jeton_acces="", ebay_jeton_expire="0")  # recréé au premier appel à eBay
    compte.enregistrer(conn, valeurs)
    if not compte.connecte(compte.reglages(conn)):
        raise ErreurMetier("La connexion de ce fichier a expiré : demandez-en un nouveau, exporté depuis un poste connecté.")
    return valeurs.get("ebay_utilisateur") or ""


def verifier_exe(rapport: str) -> int:
    """Contrôle de fabrication (lancer.py --verifier-chiffrement) : chiffrer puis relire, depuis l'exe."""
    from pathlib import Path
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    resultat = {"ok": False, "erreur": None}
    try:
        sel, nonce = os.urandom(16), os.urandom(12)
        chiffre = AESGCM(_cle("controle-exe", sel)).encrypt(nonce, b"connexion", EN_TETE)
        resultat["ok"] = AESGCM(_cle("controle-exe", sel)).decrypt(nonce, chiffre, EN_TETE) == b"connexion"
    except Exception as exc:  # noqa: BLE001
        resultat["erreur"] = f"{type(exc).__name__}: {exc}"
    Path(rapport).write_text(json.dumps(resultat), encoding="utf-8")
    return 0 if resultat["ok"] else 1
