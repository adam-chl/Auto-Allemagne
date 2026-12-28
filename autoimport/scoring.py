"""Évalue une annonce étrangère : filtres, marge, note sur 10."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .catalog import Catalogue, Analyse
from .fees import calculer_frais, Frais
from .listing import Listing
from .pricing import BasePrixFR, estimer, Estimation


@dataclass
class Evaluation:
    listing: Listing
    retenue: bool
    raisons_rejet: list[str] = field(default_factory=list)
    modele: str = ""
    modele_id: str = ""
    moteur: str = ""
    moteur_id: str = ""
    verdict_moteur: str = ""
    note_moteur: str = ""
    estimation: Estimation | None = None
    revente: int = 0
    frais: Frais | None = None
    marge: int = 0
    note: float = 0.0
    analyse: Analyse | None = None
    finition: str | None = None
    revente_niveau: str = ""
    revente_textes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        l = self.listing.to_dict()
        return {
            **l,
            "retenue": self.retenue, "raisons_rejet": self.raisons_rejet,
            "modele": self.modele, "moteur": self.moteur, "verdict_moteur": self.verdict_moteur,
            "note_moteur": self.note_moteur,
            "prix_fr_estime": self.estimation.prix if self.estimation else None,
            "methode_prix": self.estimation.methode if self.estimation else None,
            "revente": self.revente,
            "frais": self.frais.lignes if self.frais else {}, "frais_total": self.frais.total if self.frais else 0,
            "marge": self.marge, "note": self.note,
            "options": self.analyse.options if self.analyse else [],
            "positifs": self.analyse.positifs if self.analyse else [],
            "drapeaux": self.analyse.drapeaux if self.analyse else [],
            "finition": self.finition, "revente_niveau": self.revente_niveau, "revente_textes": self.revente_textes,
        }


def evaluer(l: Listing, cat: Catalogue, cfg: dict, base: BasePrixFR, tolerer_drapeaux: bool = False,
            **opts_prix) -> Evaluation:
    """tolerer_drapeaux : l'annonce suspecte (dégâts, réservée aux pros…) est quand même chiffrée ;
    les drapeaux restent dans ev.analyse.drapeaux pour l'afficher à part sur le site."""
    ev = Evaluation(l, retenue=False)
    crit = cfg["criteres"]
    ident = cat.identifier(l)
    if ident is None:
        ev.raisons_rejet.append("modèle non surveillé")
        return ev
    ev.modele, ev.modele_id = ident.modele["nom"], ident.modele_id
    if ident.moteur is None:
        ev.raisons_rejet.append(ident.raison)
        return ev
    mot = ident.moteur
    ev.moteur, ev.moteur_id, ev.verdict_moteur = mot["nom"], mot["id"], mot["verdict"]
    ev.note_moteur = mot.get("note", "")
    ev.analyse = cat.analyser_texte(l)
    ev.finition = cat.finition(ident.modele, l)
    ev.revente_niveau, ev.revente_textes = cat.revente(ident.modele, l)
    if ident.modele.get("pays") and l.pays not in ident.modele["pays"]:
        ev.raisons_rejet.append("modèle suivi seulement en " + ", ".join(ident.modele["pays"]))
    exclu = cat.carrosserie_exclue(l)
    if exclu:
        ev.raisons_rejet.append(f"carrosserie ou usage exclu : {exclu}")

    if mot["verdict"] == "eviter":
        ev.raisons_rejet.append(f"moteur à éviter : {mot.get('note', mot['nom'])}")
    if mot["verdict"] == "prudence" and not crit.get("garder_prudence", True):
        ev.raisons_rejet.append("moteur à surveiller")
    if l.prix is None:
        ev.raisons_rejet.append("prix inconnu")
    if l.annee is None:
        ev.raisons_rejet.append("année inconnue")
    if l.km is None:
        ev.raisons_rejet.append("kilométrage inconnu")
    elif l.km > crit["km_max"]:
        ev.raisons_rejet.append(f"{l.km:,} km > {crit['km_max']:,}".replace(",", " "))
    plafond = min(crit["prix_max_achat"], ident.modele.get("prix_max_achat", crit["prix_max_achat"]))
    if l.prix and l.prix > plafond:
        ev.raisons_rejet.append(f"prix {l.prix} € > plafond {plafond} €")
    if ev.analyse.drapeaux and not tolerer_drapeaux:
        ev.raisons_rejet.append("drapeau rouge : " + ", ".join(ev.analyse.drapeaux))
    if ev.raisons_rejet:
        return ev

    est = estimer_leboncoin(cat, ident, l) or estimer(cat.cfg, base, ident.modele_id, ident.modele, mot, l.annee,
                                                            l.km, variante=cat.variante_utilitaire(l), **opts_prix)
    if est is None:
        ev.raisons_rejet.append("pas assez de prix France comparables")
        return ev
    ev.estimation = est
    decote_lenteur = cat.cfg["revente"][ev.revente_niveau]["decote"]
    fragile = 0.10 if est.comparables < 6 else 0   # peu d'annonces françaises : prudence
    ev.revente = int(round(est.prix * (1 - cfg["revente"]["decote_negociation"] - decote_lenteur - fragile), -1))
    if re.search(r"sans\s+clim|pas\s+de\s+clim|ohne\s+klima|geen\s+airco", f"{l.titre} {l.texte or ''}", re.I):
        ev.revente -= 500   # une voiture sans clim se revend nettement moins bien en France
    ev.frais = calculer_frais(cfg, l.pays, mot, l.annee, l.texte)
    # Utilitaires à courroie (tous sauf Vito, à chaîne) : courroie à prévoir sans preuve de remplacement.
    if (ident.modele.get("utilitaire") and ident.modele_id != "vito" and (l.km or 0) >= 90000
            and not PREUVE_COURROIE.search(f"{l.titre} {l.texte or ''}")):
        ev.frais.lignes["Courroie de distribution à prévoir"] = COUT_COURROIE
    ev.marge = int(ev.revente - l.prix - ev.frais.total)
    if ev.marge < crit["marge_min"]:
        ev.raisons_rejet.append(f"marge {ev.marge} € < {crit['marge_min']} €")
    ev.note = round(max(0, min(10, noter(ev) + cat.cfg["revente"][ev.revente_niveau]["bonus_note"])), 1)
    ev.retenue = not ev.raisons_rejet
    return ev


_ETUDE = Path(__file__).resolve().parent.parent / "data" / "etude"
LBC_KANGOO = yaml.safe_load((_ETUDE / "leboncoin_kangoo.yaml").read_text(encoding="utf-8")) \
    if (_ETUDE / "leboncoin_kangoo.yaml").exists() else None
LBC_CLIO_POLO = yaml.safe_load((_ETUDE / "leboncoin_clio4_polo5.yaml").read_text(encoding="utf-8")) \
    if (_ETUDE / "leboncoin_clio4_polo5.yaml").exists() else None
LBC_AUTRES = yaml.safe_load((_ETUDE / "leboncoin_autres_modeles.yaml").read_text(encoding="utf-8")) \
    if (_ETUDE / "leboncoin_autres_modeles.yaml").exists() else None
LBC_MEGANE_CLIO5 = yaml.safe_load((_ETUDE / "leboncoin_megane4_clio5.yaml").read_text(encoding="utf-8")) \
    if (_ETUDE / "leboncoin_megane4_clio5.yaml").exists() else None
_SPORTIVES = re.compile(r"\b(gti|gtd|rs|r\.?s\.?\s*line|gt\s*line|wrc|tce\s*120|s1|s3|m1\d\di|m1\d\dd|golf\s*r)\b", re.I)


def _groupe_autres(ident, l: Listing, var: str) -> str | None:
    m, c = ident.modele_id, l.carburant
    if m in ("trafic", "vivaro"):   # formule commune : mêmes fourgons (Vivaro B = Trafic 3)
        return "trafic_vivaro_2014_et_avant" if l.annee <= 2014 else "trafic_vivaro_2015_et_apres"
    if m == "vito":
        return "vito_2014_et_avant" if l.annee <= 2014 else "vito_2015_et_apres"
    if m in ("berlingo2", "partner2"):
        return "berlingo_partner_utilitaire" if var == "fourgon" else None
    if m in ("golf7", "audi_a3", "serie1", "audi_a1"):
        return {"golf7": "golf7", "audi_a3": "a3", "serie1": "serie1", "audi_a1": "a1"}[m] + "_" + c
    if m == "classe_a":
        return "classe_a_" + c
    if m == "megane4":   # hors GT, RS et plus de 200 ch
        return None if (l.kw or 0) > 147 or re.search(r"\bgt\b|\brs\b|trophy", l.titre, re.I) else "megane4_" + c
    if m == "clio5":   # essence 65-100 ch ; diesel 2020-2021 seulement ; ni hybride ni 130 ch
        if c == "essence":
            return "clio5_essence" if (l.kw or 0) <= 74 else None
        return "clio5_diesel" if l.annee in (2020, 2021) else None
    if m == "p208":
        return "208_diesel" if c == "diesel" else "208_essence_moins_de_100ch" if (l.kw or 0) < 74 else None
    return None


def _formule_autres(ident, l: Listing, var: str) -> tuple[float, dict] | None:
    g = _groupe_autres(ident, l, var)
    src = LBC_MEGANE_CLIO5 if g and g.startswith(("megane4", "clio5")) else LBC_AUTRES
    c = src.get(g) if src and g else None
    if c is not None:
        c.setdefault("_date", src["date"])
    if not c:
        return None
    ch = (l.kw or 0) * 1.36
    # Classe A : leboncoin surévalue (packs AMG), La Centrale ~11 % plus bas : on prend le quartile bas.
    # Classe A, Golf 7, A3, Série 1 : on prend le quartile bas. La formule ne voit ni la finition ni les options,
    # et ces modèles sont très offerts sur leboncoin : les prix affichés surestiment la revente d'une finition de base
    # (comparaison avec les analyses détaillées du 28/12 : Golf Trendline, 116i, A3 de base).
    x = (c.get("quartile_bas", 0) if g.startswith(("classe_a", "golf7", "a3_", "serie1")) else 0) + c["b0"] + c["b1"] * (l.annee - c["an0"]) + c["b2"] * (l.km / 1000 - c["km0"])
    for nom, b in (c.get("bonus") or {}).items():
        if nom == "auto" and l.boite == "auto":
            x += b
        elif nom == "places_5_et_plus" and var == "passagers":
            x += b
        elif (mm := re.match(r"ch_(\d+)_et_plus", nom)) and ch >= int(mm.group(1)) - 1:
            x += b
    return x, c


def estimer_leboncoin(cat: Catalogue, ident, l: Listing) -> Estimation | None:
    """Formules tirées des annonces leboncoin de particuliers, relevées dans le navigateur d'Adam (plus fiables que la
    médiane AutoScout24.fr). Prix de particulier : pas de coefficient pro.
    Kangoo diesel (fourgon / 5 places), Clio 4 et Polo 5 (diesel / essence, hors GTI, RS et 1.2 TCe 120)."""
    if not l.km or not l.annee or l.carburant not in ("diesel", "essence"):
        return None
    t = f"{l.titre} {l.texte or ''}"
    fort = 1 if (l.kw or 0) >= 62 else 0
    if ident.modele_id == "kangoo2" and LBC_KANGOO and l.carburant == "diesel":
        var = "fourgon" if "formule fourgon" in t else (cat.variante_utilitaire(l) or "fourgon")   # [FORMULE_FOURGON]
        c, date = LBC_KANGOO[var], LBC_KANGOO["date"]
        maxi = 1 if re.search(r"\bmaxi\b|\blang\b|\blong\b|\bl2\b", t, re.I) else 0
        x = c["b0"] + c["b1"] * (l.annee - 2016) + c["b2"] * (l.km / 1000 - 120) + c["b3"] * maxi + c["b4"] * fort
    elif ident.modele_id in ("clio4", "polo5") and LBC_CLIO_POLO:
        if _SPORTIVES.search(l.titre) or (l.kw or 0) > 81 and ident.modele_id == "clio4" and l.carburant == "essence":
            return None
        c, date = LBC_CLIO_POLO[f"{ident.modele_id}_{l.carburant}"], LBC_CLIO_POLO["date"]
        auto = 1 if l.boite == "auto" else 0
        x = c["b0"] + c["b1"] * (l.annee - 2014) + c["b2"] * (l.km / 1000 - 120) + c["b3"] * fort + c["b4"] * auto
    elif LBC_AUTRES and not _SPORTIVES.search(l.titre) and (r := _formule_autres(ident, l, cat.variante_utilitaire(l))):
        (x, c) = r
        date = c.get("_date", LBC_AUTRES["date"])
    else:
        return None
    if "estimation basse" in t:   # jeton [BAS] : bas de la fourchette (−0,11 ≈ quartile bas des autres formules)
        x += c.get("quartile_bas", -0.11)
    return Estimation(int(round(math.exp(x), -1)), f"formule leboncoin ({c['n']} annonces de particuliers, {date})", c["n"])


COUT_COURROIE = 650   # kit + pompe à eau, Kangoo/Berlingo/Caddy/Trafic : 560 à 820 € en garage
PREUVE_COURROIE = re.compile(r"(zahnriemen|distribution|courroie|distri|distributieriem|riem|timing\s*belt)\w*\s*"
                             r"(neu|neuve|chang|remplac|faite?|gewechselt|erneuert|vervangen|nieuw|ok)", re.I)


def noter(ev: Evaluation) -> float:
    """Note sur 10 : marge (5 pts), kilométrage (2), options et historique (2), moteur (1)."""
    l = ev.listing
    s = min(ev.marge / 2500, 1) * 5
    if l.km is not None:
        s += max(0, 1 - l.km / 200000) * 2
    a = ev.analyse
    s += min(len(a.options) * 0.3, 1.2) + min(len(a.positifs) * 0.4, 0.8)
    s += 1 if ev.verdict_moteur == "ok" else 0.3
    return round(min(s, 10), 1)
