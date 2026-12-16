"""Rentabilité des palettes : achats, frais, ventes, frais eBay, marge réalisée et marge estimée.

Principes (voir le guide) :
- Un montant est soit CONNU (saisi par vous ou donné par eBay), soit ESTIMÉ (calculé d'après un réglage
  ou un prix affiché). Chaque total indique sa part estimée ; rien d'estimé n'est présenté comme connu.
- Le prix d'achat d'une palette n'est jamais réparti entre ses pièces. La marge d'une palette se calcule
  sur la palette entière : ventes de ses pièces - achat - frais du lot - frais eBay - envois.
- Pour un résultat par modèle de Mac, il faut répartir le coût de la palette entre ses Mac : la méthode
  est choisie dans les réglages (aucune par défaut, et le résultat par modèle est alors sans marge).
  Toute répartition est une estimation et affichée comme telle.
- Une donnée manquante reste manquante : palette sans prix d'achat = marge inconnue (pas zéro),
  pièce en stock sans prix = non valorisée, frais eBay inconnus sans taux réglé = non estimés.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, fields

from . import services
from .services import ErreurMetier, journaliser, maintenant

METHODES = {
    "aucune": "Aucune répartition : marge calculée seulement par palette entière",
    "par_mac": "Part égale : coût de la palette divisé par son nombre de Mac",
    "valeur_vente": "Au prorata de ce que rapporte chaque Mac (ventes + stock au prix affiché)",
    "prix_mac": "Prix d'achat saisi Mac par Mac (frais du lot en part égale)",
}

TYPES_FRAIS = {
    "transport": "Transport / livraison", "douane": "Douane / taxes", "reparation": "Réparation / fournitures",
    "emballage": "Emballage", "main_oeuvre": "Main-d'œuvre", "autre": "Autre",
}


# --------------------------------------------------------------------------
# Réglages et frais du lot
# --------------------------------------------------------------------------

def _nombre(texte, nom: str, maxi: float | None = None) -> float | None:
    brut = str(texte or "").replace(",", ".").replace("%", "").replace("€", "").replace(" ", "").strip()
    if not brut:
        return None
    try:
        v = float(brut)
    except ValueError:
        raise ErreurMetier(f"{nom} : un nombre (ex. 12,5).") from None
    if v < 0 or (maxi is not None and v > maxi):
        raise ErreurMetier(f"{nom} : entre 0 et {maxi:g}." if maxi else f"{nom} : un nombre positif.")
    return v


def reglages(conn) -> dict:
    p = services.parametres(conn)

    def lire(cle):
        try:
            return _nombre(p.get(cle), cle)
        except ErreurMetier:
            return None
    methode = p.get("rentab_methode") or "aucune"
    return {"methode": methode if methode in METHODES else "aucune", "taux_ebay": lire("rentab_taux_ebay"),
            "fixe_ebay": lire("rentab_fixe_ebay"), "envoi": lire("rentab_envoi")}


def enregistrer_reglages(conn, operateur, methode: str, taux_ebay, fixe_ebay, envoi) -> None:
    if methode not in METHODES:
        raise ErreurMetier("Méthode de valorisation inconnue.")
    valeurs = {"rentab_methode": methode,
               "rentab_taux_ebay": _nombre(taux_ebay, "Taux des frais eBay (%)", 50),
               "rentab_fixe_ebay": _nombre(fixe_ebay, "Frais fixes eBay par vente (€)", 100),
               "rentab_envoi": _nombre(envoi, "Coût d'envoi par vente (€)", 500)}
    services.enregistrer_parametres(conn, {k: ("" if v is None else f"{v:g}" if isinstance(v, float) else v)
                                           for k, v in valeurs.items()})
    journaliser(conn, operateur, "RENTABILITÉ", "Réglages du calcul modifiés",
                f"méthode : {METHODES[methode]}")


def frais_du_lot(conn, lot_id: int) -> list:
    return conn.execute("SELECT * FROM frais_lots WHERE lot_id = ? ORDER BY COALESCE(date, cree_le), id",
                        (lot_id,)).fetchall()


def ajouter_frais(conn, operateur, lot, type_frais: str, libelle: str, montant, date=None) -> None:
    if type_frais not in TYPES_FRAIS:
        raise ErreurMetier("Type de frais inconnu.")
    m = _nombre(montant, "Montant (€)")
    if not m:
        raise ErreurMetier("Indiquez le montant payé (supérieur à 0).")
    libelle = (libelle or "").strip() or TYPES_FRAIS[type_frais]
    conn.execute("INSERT INTO frais_lots (lot_id, type, libelle, montant, date, cree_le, cree_par)"
                 " VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (lot["id"], type_frais, libelle[:120], round(m, 2), (date or "").strip() or lot["date_reception"],
                  maintenant(), operateur))
    journaliser(conn, operateur, lot["code"], "Frais ajouté", f"{libelle} — {m:.2f} €".replace(".", ","))


def supprimer_frais(conn, operateur, lot, frais_id: int) -> None:
    ligne = conn.execute("SELECT * FROM frais_lots WHERE id = ? AND lot_id = ?", (frais_id, lot["id"])).fetchone()
    if not ligne:
        raise ErreurMetier("Frais introuvable.")
    conn.execute("DELETE FROM frais_lots WHERE id = ?", (frais_id,))
    journaliser(conn, operateur, lot["code"], "Frais supprimé",
                f"{ligne['libelle']} — {ligne['montant']:.2f} €".replace(".", ","))


def taux_constate(conn) -> dict:
    """Taux réel des frais eBay sur les ventes dont eBay a donné les frais (pour information et estimation)."""
    r = conn.execute("SELECT COUNT(*), SUM(frais_ebay), SUM(CAST(montant AS REAL)) FROM ebay_ventes"
                     " WHERE annulee = 0 AND frais_ebay IS NOT NULL AND CAST(montant AS REAL) > 0").fetchone()
    return {"n": r[0] or 0, "taux": round(100 * r[1] / r[2], 2) if r[0] and r[2] else None}


# --------------------------------------------------------------------------
# Bilan : montants connus et estimés séparés
# --------------------------------------------------------------------------

@dataclass
class Bilan:
    nb_macs: int = 0
    achat: float = 0.0                 # connu : prix d'achat saisi
    frais_lot: float = 0.0             # connu : frais annexes saisis
    cout_estime: float = 0.0           # estimé : part de coût attribuée par la méthode de valorisation
    sans_cout: int = 0                 # palettes (ou Mac) dont le prix d'achat manque
    ventes: float = 0.0                # connu : montants des ventes eBay
    nb_vendues: int = 0
    vendues_sans_montant: int = 0      # sorties « vendue » sans vente eBay enregistrée
    macs_vendus_entiers: int = 0
    frais_ebay_reels: float = 0.0      # connu : donné par eBay
    frais_ebay_estimes: float = 0.0    # estimé : taux réglé ou constaté
    frais_ebay_inconnus: int = 0       # ventes sans frais connus ni taux pour les estimer
    envoi_estime: float = 0.0          # estimé : coût d'envoi réglé par vente
    nb_stock: int = 0
    stock_valeur: float = 0.0          # estimé : pièces en stock au prix affiché
    stock_sans_prix: int = 0
    frais_stock_estimes: float = 0.0
    envoi_stock_estime: float = 0.0
    nb_rebut: int = 0
    # Agrégats (fournisseur, total) : marges additionnées des seules palettes dont la marge est connue.
    marge_somme: float | None = field(default=None, repr=False)
    finale_somme: float | None = field(default=None, repr=False)
    exclues: int = 0

    @property
    def cout_connu(self) -> float:
        return self.achat + self.frais_lot

    @property
    def frais_ebay(self) -> float:
        return self.frais_ebay_reels + self.frais_ebay_estimes

    @property
    def marge_realisee(self) -> float | None:
        if self.marge_somme is not None or self.exclues:
            return self.marge_somme
        if self.sans_cout:
            return None
        return round(self.ventes - self.cout_connu - self.cout_estime - self.frais_ebay - self.envoi_estime, 2)

    @property
    def part_estimee(self) -> float:
        """Part estimée contenue dans la marge réalisée (frais eBay estimés, envois, coût réparti)."""
        return round(self.cout_estime + self.frais_ebay_estimes + self.envoi_estime, 2)

    @property
    def marge_finale(self) -> float | None:
        if self.finale_somme is not None or self.exclues:
            return self.finale_somme
        m = self.marge_realisee
        if m is None:
            return None
        return round(m + self.stock_valeur - self.frais_stock_estimes - self.envoi_stock_estime, 2)

    @property
    def reste_a_couvrir(self) -> float | None:
        m = self.marge_realisee
        return None if m is None else round(max(0.0, -m), 2)

    @property
    def rendement(self) -> float | None:
        """Marge réalisée / coût, en % (None si inconnu)."""
        m, cout = self.marge_realisee, self.cout_connu + self.cout_estime
        return None if m is None or not cout else round(100 * m / cout, 1)

    @property
    def avancement_ventes(self) -> float | None:
        """Part de la valeur (ventes + stock au prix affiché) déjà vendue, en %."""
        total = self.ventes + self.stock_valeur
        return round(100 * self.ventes / total, 1) if total else None


_SOMMABLES = [f.name for f in fields(Bilan) if f.name not in ("marge_somme", "finale_somme", "exclues")]


def fusionner(bilans: list[Bilan]) -> Bilan:
    """Total de plusieurs palettes : les marges inconnues ne comptent pas pour zéro, elles sont exclues."""
    t = Bilan()
    for b in bilans:
        for nom in _SOMMABLES:
            setattr(t, nom, getattr(t, nom) + getattr(b, nom))
    connues = [b for b in bilans if b.marge_realisee is not None]
    t.exclues = len(bilans) - len(connues) + sum(b.exclues for b in connues)
    t.marge_somme = round(sum(b.marge_realisee for b in connues), 2) if connues else None
    t.finale_somme = round(sum(b.marge_finale for b in connues), 2) if connues else None
    return t


# --------------------------------------------------------------------------
# Calcul
# --------------------------------------------------------------------------

def _f(x) -> float | None:
    try:
        return float(x) if x not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _ventes_par_piece(conn) -> tuple[dict[int, list[dict]], list[dict]]:
    """{piece_id: [part de ligne de vente]} et les parts de ventes reliées à aucune pièce."""
    lignes = conn.execute(
        "SELECT v.commande_id, v.ligne_id, v.montant, v.quantite, v.frais_ebay, v.vendue_le, v.piece_id,"
        " (SELECT GROUP_CONCAT(vp.piece_id) FROM ventes_pieces vp WHERE vp.commande_id = v.commande_id"
        "  AND vp.ligne_id = v.ligne_id) AS pieces FROM ebay_ventes v WHERE v.annulee = 0").fetchall()
    par_piece: dict[int, list[dict]] = defaultdict(list)
    orphelines = []
    for v in lignes:
        quantite = max(1, int(v["quantite"] or 1))
        ids = [int(x) for x in v["pieces"].split(",")] if v["pieces"] else ([v["piece_id"]] if v["piece_id"] else [])
        montant, frais = _f(v["montant"]), _f(v["frais_ebay"])
        part = {"montant": montant / quantite if montant is not None else None,
                "frais": frais / quantite if frais is not None else None,
                "fraction": 1 / quantite, "unites": 1, "mois": (v["vendue_le"] or "")[:7]}
        for pid in ids[:quantite]:
            par_piece[pid].append(part)
        reste = quantite - min(len(ids), quantite)
        if reste:
            orphelines.append({**part, "montant": part["montant"] * reste if montant is not None else None,
                               "frais": part["frais"] * reste if frais is not None else None,
                               "fraction": reste / quantite, "unites": reste})
    return par_piece, orphelines


class Calcul:
    """Un calcul complet, fait une fois par page (quelques milliers de pièces : immédiat)."""

    def __init__(self, conn):
        self.conn = conn
        self.reglages = reglages(conn)
        self.constate = taux_constate(conn)
        r = self.reglages
        if r["taux_ebay"] is not None:
            self.taux, self.fixe, self.source_taux = r["taux_ebay"], r["fixe_ebay"] or 0.0, "réglé"
        elif self.constate["taux"] is not None:
            self.taux, self.fixe, self.source_taux = self.constate["taux"], 0.0, "constaté"
        else:
            self.taux, self.fixe, self.source_taux = None, 0.0, None
        self.envoi = r["envoi"] or 0.0
        self.par_piece, self.orphelines = _ventes_par_piece(conn)
        self.lots = {l["id"]: l for l in conn.execute(
            "SELECT l.*, COALESCE(f.nom, l.fournisseur) AS fournisseur_nom FROM lots l"
            " LEFT JOIN fournisseurs f ON f.id = l.fournisseur_id ORDER BY l.id DESC")}
        self.frais = defaultdict(float)
        for r_ in conn.execute("SELECT lot_id, SUM(montant) FROM frais_lots GROUP BY lot_id"):
            self.frais[r_[0]] = r_[1] or 0.0
        self.macs = {m["id"]: m for m in conn.execute(
            "SELECT m.id, m.lot_id, m.statut, m.prix_achat, COALESCE(m.reference, am.reference, 'Sans référence') AS reference,"
            " am.famille, am.pouces FROM macs m LEFT JOIN apple_modeles am ON am.id = m.modele_id")}
        self.pieces = conn.execute(
            "SELECT p.id, p.statut, p.mac_id, pr.prix AS prix_produit FROM pieces p"
            " LEFT JOIN produits pr ON pr.groupe_id = p.groupe_id").fetchall()
        # Bilan « pièces » par Mac (ventes, frais, stock), sans les coûts.
        self.par_mac: dict[int, Bilan] = defaultdict(Bilan)
        for p in self.pieces:
            self._ajouter_piece(self.par_mac[p["mac_id"]], p)

    # -- frais estimés -------------------------------------------------------
    def frais_estimes(self, montant: float, fraction: float) -> float | None:
        if self.taux is None:
            return None
        return montant * self.taux / 100 + self.fixe * fraction

    def _ajouter_piece(self, b: Bilan, p) -> None:
        ventes = self.par_piece.get(p["id"])
        if ventes:
            b.nb_vendues += 1
            for v in ventes:
                if v["montant"] is None:
                    b.vendues_sans_montant += 1
                    continue
                b.ventes += v["montant"]
                if v["frais"] is not None:
                    b.frais_ebay_reels += v["frais"]
                else:
                    est = self.frais_estimes(v["montant"], v["fraction"])
                    if est is None:
                        b.frais_ebay_inconnus += 1
                    else:
                        b.frais_ebay_estimes += est
                b.envoi_estime += self.envoi * v["fraction"]
        elif p["statut"] == "vendue":
            b.vendues_sans_montant += 1
        elif p["statut"] == "en_stock":
            b.nb_stock += 1
            prix = _f(p["prix_produit"])
            if prix:
                b.stock_valeur += prix
                b.frais_stock_estimes += self.frais_estimes(prix, 1) or 0.0
                b.envoi_stock_estime += self.envoi
            else:
                b.stock_sans_prix += 1
        elif p["statut"] == "rebut":
            b.nb_rebut += 1

    # -- palettes ------------------------------------------------------------
    def bilan_lot(self, lot_id: int) -> Bilan:
        lot = self.lots[lot_id]
        b = Bilan()
        macs = [m for m in self.macs.values() if m["lot_id"] == lot_id]
        for m in macs:
            pm = self.par_mac.get(m["id"])
            if pm:
                for nom in _SOMMABLES:
                    setattr(b, nom, getattr(b, nom) + getattr(pm, nom))
            if m["statut"] == "vendu_entier":
                b.macs_vendus_entiers += 1
        b.nb_macs = len(macs)
        b.frais_lot = round(self.frais.get(lot_id, 0.0), 2)
        if lot["prix_achat"] is None:
            b.sans_cout = 1
        else:
            b.achat = float(lot["prix_achat"])
        return _arrondir(b)

    def palettes(self) -> list[dict]:
        return [{"lot": lot, "bilan": self.bilan_lot(lid)} for lid, lot in self.lots.items()]

    def fournisseurs(self) -> list[dict]:
        groupes: dict = defaultdict(list)
        for x in self.palettes():
            groupes[(x["lot"]["fournisseur_id"], x["lot"]["fournisseur_nom"])].append(x["bilan"])
        lignes = [{"id": fid, "nom": nom, "nb_lots": len(bs), "bilan": fusionner(bs)} for (fid, nom), bs in groupes.items()]
        return sorted(lignes, key=lambda x: -(x["bilan"].ventes + x["bilan"].cout_connu))

    def total(self) -> Bilan:
        return fusionner([x["bilan"] for x in self.palettes()])

    # -- répartition par Mac (méthode de valorisation) -------------------------
    def couts_par_mac(self) -> dict[int, tuple[float, float] | None]:
        """{mac_id: (part connue, part estimée)} selon la méthode ; None = coût inconnu ; {} si aucune méthode."""
        methode = self.reglages["methode"]
        if methode == "aucune":
            return {}
        couts: dict[int, tuple[float, float] | None] = {}
        par_lot: dict[int, list] = defaultdict(list)
        for m in self.macs.values():
            par_lot[m["lot_id"]].append(m)
        for lot_id, macs in par_lot.items():
            lot = self.lots.get(lot_id)
            if not lot:
                continue
            frais, achat = self.frais.get(lot_id, 0.0), lot["prix_achat"]
            n = len(macs)
            if methode == "prix_mac":
                for m in macs:
                    couts[m["id"]] = (float(m["prix_achat"]), frais / n) if m["prix_achat"] is not None else None
                continue
            if achat is None:
                for m in macs:
                    couts[m["id"]] = None
                continue
            total = float(achat) + frais
            if methode == "par_mac":
                for m in macs:
                    couts[m["id"]] = (0.0, total / n)
            else:  # valeur_vente
                valeurs = {m["id"]: (self.par_mac[m["id"]].ventes + self.par_mac[m["id"]].stock_valeur
                                     if m["id"] in self.par_mac else 0.0) for m in macs}
                somme = sum(valeurs.values())
                for m in macs:
                    couts[m["id"]] = (0.0, total * valeurs[m["id"]] / somme) if somme else None
        return couts

    def modeles(self) -> list[dict]:
        couts = self.couts_par_mac()
        avec_methode = self.reglages["methode"] != "aucune"
        groupes: dict[str, dict] = {}
        for m in self.macs.values():
            g = groupes.setdefault(m["reference"], {"reference": m["reference"], "famille": m["famille"],
                                                    "pouces": m["pouces"], "bilan": Bilan()})
            b = g["bilan"]
            b.nb_macs += 1
            pm = self.par_mac.get(m["id"])
            if pm:
                for nom in _SOMMABLES:
                    if nom != "nb_macs":
                        setattr(b, nom, getattr(b, nom) + getattr(pm, nom))
            if m["statut"] == "vendu_entier":
                b.macs_vendus_entiers += 1
            if avec_methode:
                c = couts.get(m["id"])
                if c is None:
                    b.sans_cout += 1
                else:
                    b.achat += c[0]
                    b.cout_estime += c[1]
            else:
                b.sans_cout += 1
        for g in groupes.values():
            _arrondir(g["bilan"])
        return sorted(groupes.values(), key=lambda g: -(g["bilan"].ventes + g["bilan"].stock_valeur))

    # -- périodes (trésorerie par mois) -----------------------------------------
    def mois(self, limite: int = 24) -> list[dict]:
        t: dict[str, dict] = defaultdict(lambda: {"achats": 0.0, "lots_sans_prix": 0, "frais_lots": 0.0, "ventes": 0.0,
                                                   "nb_ventes": 0, "frais_reels": 0.0, "frais_estimes": 0.0,
                                                   "frais_inconnus": 0, "envoi": 0.0, "non_reliees": 0.0})
        for lot in self.lots.values():
            m = t[(lot["date_reception"] or "")[:7]]
            if lot["prix_achat"] is None:
                m["lots_sans_prix"] += 1
            else:
                m["achats"] += float(lot["prix_achat"])
        for f in self.conn.execute("SELECT f.montant, COALESCE(f.date, l.date_reception) AS d FROM frais_lots f"
                                   " JOIN lots l ON l.id = f.lot_id"):
            t[(f["d"] or "")[:7]]["frais_lots"] += f["montant"]
        parts = [(v, False) for vs in self.par_piece.values() for v in vs] + [(v, True) for v in self.orphelines]
        for v, orpheline in parts:
            if v["montant"] is None:
                continue
            m = t[v["mois"]]
            m["ventes"] += v["montant"]
            m["nb_ventes"] += v["unites"]
            if orpheline:
                m["non_reliees"] += v["montant"]
            if v["frais"] is not None:
                m["frais_reels"] += v["frais"]
            else:
                est = self.frais_estimes(v["montant"], v["fraction"])
                if est is None:
                    m["frais_inconnus"] += 1
                else:
                    m["frais_estimes"] += est
            m["envoi"] += self.envoi * v["fraction"]
        lignes = []
        for cle in sorted((k for k in t if k), reverse=True)[:limite]:
            m = {k: (round(x, 2) if isinstance(x, float) else x) for k, x in t[cle].items()}
            m["mois"] = cle
            m["resultat"] = round(m["ventes"] - m["achats"] - m["frais_lots"] - m["frais_reels"] - m["frais_estimes"]
                                  - m["envoi"], 2)
            m["part_estimee"] = round(m["frais_estimes"] + m["envoi"], 2)
            lignes.append(m)
        return lignes

    def non_reliees(self) -> dict:
        montants = [v["montant"] for v in self.orphelines if v["montant"] is not None]
        return {"n": len(self.orphelines), "montant": round(sum(montants), 2)}


def _arrondir(b: Bilan) -> Bilan:
    for nom in _SOMMABLES:
        v = getattr(b, nom)
        if isinstance(v, float):
            setattr(b, nom, round(v, 2))
    return b
