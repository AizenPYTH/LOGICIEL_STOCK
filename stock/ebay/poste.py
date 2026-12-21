"""Plusieurs postes Stock Mac sur le même compte eBay (un collègue, avec son propre stock).

Chaque logiciel numérote ses produits de la même façon (PR-00001, P-000001…). Sans précaution,
le PR-00001 d'un collègue remplacerait sur eBay l'annonce PR-00001 du poste principal (même SKU).

Le poste d'un collègue reçoit donc un préfixe (Paramètres → Ce poste), par exemple « B » : ses
SKU deviennent B-PR-00001. Le poste principal garde ses SKU sans préfixe : rien ne change pour lui.
Chaque poste ne relit que ses annonces et ses ventes ; celles de l'autre sont ignorées.
"""

from __future__ import annotations

import re

PARAMETRE = "poste_prefixe_sku"
FORMAT = re.compile(r"^[A-Z0-9]{1,6}$")
# SKU publié par un autre poste Stock Mac (préfixe + code de produit ou de pièce).
SKU_AUTRE_POSTE = re.compile(r"^([A-Z0-9]{1,6})-(PR-\d{4,}|P-\d{4,})$")


def prefixe(conn) -> str:
    ligne = conn.execute("SELECT valeur FROM parametres WHERE cle = ?", (PARAMETRE,)).fetchone()
    valeur = (ligne["valeur"] or "").strip().upper() if ligne else ""
    return valeur if FORMAT.match(valeur) else ""


def sku(conn, code: str) -> str:
    """SKU envoyé à eBay pour un code de ce logiciel."""
    p = prefixe(conn)
    return f"{p}-{code}" if p else code


def code_du_sku(conn, valeur: str | None) -> str | None:
    """Le code de ce logiciel contenu dans un SKU eBay (None si le SKU est celui d'un autre poste)."""
    s = (valeur or "").strip().upper()
    if not s:
        return None
    p = prefixe(conn)
    if p:
        return s[len(p) + 1:] if s.startswith(p + "-") else None
    return None if SKU_AUTRE_POSTE.match(s) else s


def etranger(conn, valeur: str | None, item_id: str | None = None) -> bool:
    """Annonce ou vente d'un AUTRE poste (à ignorer ici). Le poste principal ne voit comme étrangères
    que les annonces au SKU préfixé d'un autre Stock Mac : ses autres annonces (EBAY MANAGER…) restent."""
    if item_id and conn.execute("SELECT 1 FROM annonces WHERE annonce_id = ?", (str(item_id),)).fetchone():
        return False  # publiée par ce logiciel
    if valeur and valeur.strip() and conn.execute("SELECT 1 FROM annonces WHERE UPPER(sku) = UPPER(?) OR UPPER(sku_ebay) = UPPER(?)",
                                                  (valeur.strip(), valeur.strip())).fetchone():
        return False  # SKU personnalisé choisi sur ce poste
    s = (valeur or "").strip().upper()
    if prefixe(conn):
        return not s.startswith(prefixe(conn) + "-")
    return bool(SKU_AUTRE_POSTE.match(s))


def peut_changer(conn) -> bool:
    """Le préfixe ne change plus une fois une annonce publiée depuis ce poste (ses SKU sont chez eBay)."""
    return not conn.execute("SELECT 1 FROM annonces WHERE annonce_id IS NOT NULL LIMIT 1").fetchone()
