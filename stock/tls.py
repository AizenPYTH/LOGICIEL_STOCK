"""Connexions HTTPS fiables sur tous les PC.

Python lit les certificats racines déjà présents dans Windows. Sur un PC récent ou peu utilisé,
Windows n'a pas encore téléchargé certaines racines (il le fait à la demande, pour le navigateur) :
la connexion échoue alors avec « certificate verify failed ». On ajoute donc la liste de
certificats livrée avec le logiciel (certifi) à celle de Windows.
"""

from __future__ import annotations

import ssl


def contexte() -> ssl.SSLContext:
    ctx = ssl.create_default_context()           # racines de Windows (antivirus, proxy d'entreprise compris)
    try:
        import certifi
        ctx.load_verify_locations(certifi.where())   # + racines publiques livrées avec le logiciel
    except Exception:  # noqa: BLE001 - certifi absent : on garde celles de Windows
        pass
    return ctx


def message(exc: BaseException) -> str:
    """Erreur lisible ; pour un problème de certificat, la cause la plus fréquente."""
    texte = str(exc)
    if "CERTIFICATE_VERIFY_FAILED" in texte or "certificate verify failed" in texte:
        return ("connexion sécurisée refusée (certificat). Vérifiez la date et l'heure de Windows "
                "(clic droit sur l'horloge → Ajuster la date et l'heure → Régler automatiquement), "
                "puis réessayez. Si un antivirus analyse les connexions HTTPS, autorisez Stock Mac.")
    return texte
