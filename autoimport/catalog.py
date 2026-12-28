"""Reconnaissance du modèle et du moteur, verdict de fiabilité, options et signaux."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .listing import Listing

DATA = Path(__file__).resolve().parent.parent / "data"

_MARQUES = {
    "volkswagen": r"\b(vw|volkswagen)\b",
    "renault": r"\brenault\b",
    "opel": r"\bopel\b",
    "mercedes": r"\b(mercedes|benz|mb)\b",
    "bmw": r"\bbmw\b",
    "audi": r"\baudi\b",
    "seat": r"\b(seat|cupra)\b",
    "skoda": r"\b(skoda|škoda)\b",
    "toyota": r"\btoyota\b",
    "peugeot": r"\bpeugeot\b",
    "citroen": r"\bcitro[eë]n\b",
}


@dataclass
class Identification:
    modele_id: str
    modele: dict
    moteur: dict | None
    raison: str = ""


@dataclass
class Analyse:
    options: list[str] = field(default_factory=list)
    positifs: list[str] = field(default_factory=list)
    drapeaux: list[str] = field(default_factory=list)


class Catalogue:
    def __init__(self, chemin: Path | None = None):
        with open(chemin or DATA / "models.yaml", encoding="utf-8") as f:
            self.cfg = yaml.safe_load(f)
        self.modeles: dict = self.cfg["modeles"]

    # ---------- modèle ----------
    def identifier_modele(self, l: Listing) -> tuple[str, dict] | None:
        t = f"{l.titre} {l.texte[:300]}".lower()
        candidats = []
        for mid, m in self.modeles.items():
            marque = m.get("marque")
            if m.get("actif", True) is False:
                continue
            if marque and not re.search(_MARQUES.get(marque, marque), t) and not m.get("marque_implicite"):
                continue
            if not re.search(m["motif"], t, re.I):
                continue
            if m.get("exclure_motif") and re.search(m["exclure_motif"], t, re.I):
                continue
            candidats.append((mid, m))
        if not candidats:
            return None
        if len(candidats) == 1:
            return candidats[0]
        # Génération écrite dans le titre (« Clio III ») : elle tranche.
        for mid, m in candidats:
            if m.get("gen_motif") and re.search(m["gen_motif"], t, re.I):
                return mid, m
        # Golf 6 / Golf 7 : génération explicite dans le titre, sinon l'année tranche.
        for mid, m in candidats:
            gen = "(6|vi)" if mid.endswith("6") else "(7|vii)"
            if re.search(rf"\bgolf\s*{gen}\b", t):
                return mid, m
        if l.annee:
            # bornes de chevauchement : 2012-2013 -> on préfère la génération la plus récente si ≥ 2013 ;
            # l'année de lancement d'une génération appartient plutôt à la précédente.
            dans = [(mid, m) for mid, m in candidats if m["annees"][0] <= l.annee <= self._fin(m, l)
                    and not (mid == "golf6" and l.annee >= 2013)]
            if len(dans) > 1:
                dans = [x for x in dans if x[1]["annees"][0] != l.annee] or dans
            if dans:
                return dans[0]
        return None

    @staticmethod
    def _fin(m: dict, l: Listing) -> int:
        """Dernière année admise. « prolongation » (models.yaml) l'allonge quand la relecture des photos
        a confirmé l'ancienne génération (jeton de verif_annonces.csv, ex. [KANGOO2])."""
        p = m.get("prolongation")
        if p and re.search(p["motif"], f"{l.titre} {l.texte or ''}", re.I):
            return max(m["annees"][1], p["jusqua"])
        return m["annees"][1]

    # ---------- moteur ----------
    def identifier(self, l: Listing) -> Identification | None:
        r = self.identifier_modele(l)
        if not r:
            return None
        mid, m = r
        if l.annee and not (m["annees"][0] <= l.annee <= self._fin(m, l)):
            return Identification(mid, m, None, f"année {l.annee} hors génération")
        moteur = self.identifier_moteur(m, l)
        if moteur is None:
            return Identification(mid, m, None, "moteur non reconnu")
        return Identification(mid, m, moteur)

    @staticmethod
    def identifier_moteur(m: dict, l: Listing) -> dict | None:
        if not l.kw or not l.carburant:
            return None
        trouves = []
        for mot in m["moteurs"]:
            if mot["carburant"] != l.carburant:
                continue
            if not any(abs(k - l.kw) <= 3 for k in mot["kw"]):
                continue
            a0, a1 = mot["annees"]
            if a1 == m["annees"][1]:
                a1 = Catalogue._fin(m, l)
            if l.annee and not (a0 <= l.annee <= a1):
                continue
            if mot.get("titre_requis") and not re.search(mot["titre_requis"], l.titre, re.I):
                continue
            if mot.get("exclure_titre") and re.search(mot["exclure_titre"], l.titre, re.I):
                continue
            trouves.append(mot)
        if not trouves:
            return None
        if len(trouves) > 1:
            # La cylindrée écrite dans le titre (« 1.0 TSI », « 1,2 TSI ») départage les moteurs de même puissance.
            cyl = re.findall(r"\b(\d)[.,](\d)\b", l.titre)
            if cyl:
                memes = [mo for mo in trouves if any(f"{a}.{b}" in mo["nom"] for a, b in cyl)]
                if memes:
                    trouves = memes
        # Quand deux moteurs correspondent (année charnière), on garde le plus prudent.
        ordre = {"eviter": 0, "prudence": 1, "ok": 2}
        return sorted(trouves, key=lambda x: ordre[x["verdict"]])[0]

    # ---------- texte ----------
    def est_utilitaire(self, l: Listing) -> bool:
        r = self.identifier_modele(l)
        return bool(r and r[1].get("utilitaire"))

    # Version passagers (ludospace, combi, Tourer) : se revend bien plus cher qu'un fourgon 2-3 places,
    # donc on ne compare jamais l'un à l'autre.
    _PASSAGERS = re.compile(
        r"\b(combi|kombi|ludospace|tourer|mixto|marco\s*polo|[5-9]\s*-?\s*(places?|pl|sitzer|zitplaatsen|plaatsen)\b|"
        r"[5-9]\s*-?\s*t[üu]rer|passagers|privil[eè]ge|expression|intens|zen|be\s*bop|helly|"
        r"authentique|ambiance|family|familial|minibus|bus|shuttle|multispace)\b", re.I)
    _FOURGON = re.compile(
        r"\b(rapid|express|fourgon|fg|vu|bestel\w*|kastenwagen|kasten|lkw|utilitaire|[23]\s*-?\s*(places?|pl|sitzer|zitplaatsen)|"
        r"cabine|grand\s*volume|pro\+?|business|ht|tva\s*r[ée]cup\w*|ex\.?\s*btw|excl\.?\s*btw|netto|zzgl|"
        r"compact|maxi|extra|sortimo|trennwand|gewerbe)\b", re.I)

    def variante_utilitaire(self, l: Listing) -> str:
        """'passagers' ou 'fourgon' pour un utilitaire, '' sinon. Dans le doute : fourgon (prix le plus bas, donc prudent)."""
        if not self.est_utilitaire(l):
            return ""
        t = f"{l.titre} {l.texte or ''}"
        # « Limited », « Confort », « Trend »… existent aussi en fourgon en Belgique et aux Pays-Bas : pas une preuve.
        if self._PASSAGERS.search(t) and not re.search(r"\b(rapid|express|fourgon|kastenwagen|bestel\w*|lkw)\b", t, re.I):
            return "passagers"
        return "fourgon"

    def analyser_texte(self, l: Listing) -> Analyse:
        t = f"{l.titre}\n{l.texte}".lower()
        a = Analyse()
        ignores = set(self.cfg.get("drapeaux_ignores_utilitaires", [])) if self.est_utilitaire(l) else set()
        for nom, motif in self.cfg["options"].items():
            if re.search(motif, t):
                a.options.append(nom)
        for nom, motif in self.cfg["signes_positifs"].items():
            if re.search(motif, t):
                a.positifs.append(nom)
        for motif in self.cfg["drapeaux_rouges"]:
            if motif in ignores:
                continue
            if re.search(rf"\b{motif}", t):
                # "kein Unfall", "unfallfrei", "geen schade" ne sont pas des drapeaux rouges
                if re.search(rf"(kein|keine|ohne|geen|sans|pas d.)\s*{motif}|{motif}frei|{motif}vrij", t):
                    continue
                # « Steuerkette neu », « chaîne remplacée » : pièce déjà changée, c'est plutôt un bon point
                if re.search(rf"{motif}[\w/ -]{{0,12}}?(neu|erneuert|gewechselt|getauscht|nouvelle|neuve|remplac)", t):
                    continue
                a.drapeaux.append(motif)
        return a

    def carrosserie_exclue(self, l: Listing) -> str | None:
        cle = "carrosseries_exclues_utilitaires" if self.est_utilitaire(l) else "carrosseries_exclues"
        m = re.search(self.cfg.get(cle, r"(?!)"), f"{l.titre} {l.texte[:200]}".lower())
        return m.group(0) if m else None

    def finition(self, modele: dict, l: Listing) -> str | None:
        table = self.cfg.get("finitions", {}).get(modele.get("marque"), {})
        t = l.titre.lower()
        for cle in sorted(table, key=len, reverse=True):
            if re.search(rf"(?<![\w-]){re.escape(cle)}(?![\w-])", t):
                return table[cle]
        return None

    def revente(self, modele: dict, l: Listing) -> tuple[str, list[str]]:
        niveaux = ["lente", "correcte", "facile"]
        i = niveaux.index(modele.get("revente", "correcte"))
        textes = []
        t = f"{l.titre} {l.boite or ''}".lower()
        for aj in self.cfg.get("revente_ajustements", []):
            if re.search(aj["motif"], t):
                i = max(0, min(2, i + aj["effet"]))
                textes.append(aj["texte"])
        niveau = niveaux[i]
        return niveau, [self.cfg["revente"][niveau]["texte"]] + textes

    def prix_fr_seed(self, modele: dict, moteur: dict, annee: int) -> int | None:
        table = modele["prix_fr"]
        if annee not in table:
            return None
        return table[annee] + moteur.get("delta_prix", 0)
