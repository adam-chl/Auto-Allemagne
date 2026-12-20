"""Annonce normalisée et extraction des champs depuis un texte libre (DE / NL / BE / FR)."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field, asdict


@dataclass
class Listing:
    source: str                 # mobile.de, autoscout24.de, leboncoin…
    pays: str                   # DE, NL, BE, FR
    titre: str
    url: str = ""
    prix: int | None = None
    km: int | None = None
    annee: int | None = None
    kw: int | None = None
    carburant: str | None = None  # essence | diesel | hybride | electrique
    boite: str | None = None
    texte: str = ""
    vendeur: str | None = None    # pro | particulier
    recu_le: str = ""
    photo: str = ""               # vignette de l'annonce (tirée de l'email d'alerte)

    @property
    def cle(self) -> str:
        """Identifiant stable pour ne pas traiter deux fois la même annonce."""
        m = re.search(r"(?:id=|/)(\d{6,})", self.url or "")
        base = f"{self.source}:{m.group(1)}" if m else f"{self.source}:{self.titre}:{self.prix}:{self.km}"
        return hashlib.sha1(base.lower().encode()).hexdigest()[:16]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["cle"] = self.cle
        return d


_NBSP = "\u00a0\u202f"


def _num(s: str) -> int:
    return int(re.sub(r"[^\d]", "", s))


def extraire_prix(texte: str) -> int | None:
    t = texte.translate({ord(c): " " for c in _NBSP})
    candidats = []
    for m in re.finditer(r"(?:€\s*(\d{1,3}(?:[.,\s]\d{3})+|\d{3,6})(?:[.,]-|,00)?)|(?:(\d{1,3}(?:[.,\s]\d{3})+|\d{3,6})(?:[.,]-|,00)?\s*(?:€|eur\b|euro))", t, re.I):
        v = _num(m.group(1) or m.group(2))
        if 300 <= v <= 200000:
            candidats.append(v)
    return candidats[0] if candidats else None


def extraire_km(texte: str) -> int | None:
    t = texte.translate({ord(c): " " for c in _NBSP})
    m = re.search(r"(\d{1,3}(?:[.,\s]\d{3})+|\d{4,6})\s*km\b", t, re.I)
    if m:
        v = _num(m.group(1))
        if v < 1_000_000:
            return v
    return None


def extraire_annee(texte: str) -> int | None:
    # "EZ 03/2016", "Erstzulassung: 03/2016", "03/2016", "2016"
    m = re.search(r"\b(?:0?[1-9]|1[0-2])\s*/\s*((?:19|20)\d{2})\b", texte)
    if m:
        return int(m.group(1))
    for m in re.finditer(r"\b((?:19|20)\d{2})\b", texte):
        y = int(m.group(1))
        if 1995 <= y <= 2027:
            return y
    return None


def extraire_kw(texte: str) -> int | None:
    m = re.search(r"(\d{2,3})\s*kw\b", texte, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d{2,3})\s*(?:ps|ch|cv|pk|hp)\b", texte, re.I)
    if m:
        return round(int(m.group(1)) * 0.7355)
    return None


_CARBURANTS = [
    ("hybride", r"hybrid|hybride"),
    ("electrique", r"elektro|electric|électrique|elektrisch"),
    ("diesel", r"diesel|\btdi\b|\bdci\b|\bcdi\b|\b11[468]d\b|\b120d\b|\ba ?\d{3} ?d\b|\bhdi\b|\bblue ?hdi\b"),
    ("essence", r"benzin|petrol|essence|\btsi\b|\btfsi\b|\btce\b|\bmpi\b|\b11[468]i\b|\b120i\b|\bgti\b"),
]


def extraire_carburant(texte: str) -> str | None:
    t = texte.lower()
    for nom, motif in _CARBURANTS:
        if re.search(motif, t):
            return nom
    return None


def extraire_boite(texte: str) -> str | None:
    t = texte.lower()
    if re.search(r"(?<!klima)automatik|\bdsg\b|steptronic|\bedc\b|7g-dct|automaat|boîte auto|automatique", t):
        return "auto"
    if re.search(r"schaltgetriebe|manuell|handgeschakeld|manuelle|bvm", t):
        return "manuelle"
    return None


def completer(l: Listing) -> Listing:
    """Remplit les champs manquants à partir du titre et du texte."""
    tout = f"{l.titre}\n{l.texte}"
    l.prix = l.prix or extraire_prix(tout)
    l.km = l.km or extraire_km(tout)
    l.annee = l.annee or extraire_annee(tout)
    l.kw = l.kw or extraire_kw(tout)
    l.carburant = l.carburant or extraire_carburant(tout)
    l.boite = l.boite or extraire_boite(tout)
    if l.vendeur is None:
        if re.search(r"händler|dealer|autohaus|garage|professionnel|\bpro\b|gmbh|b\.v\.|bvba", tout, re.I):
            l.vendeur = "pro"
        elif re.search(r"privat|particulier|particulieren", tout, re.I):
            l.vendeur = "particulier"
    return l
