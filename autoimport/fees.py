"""Frais d'import d'une voiture d'occasion achetée par un particulier qui va la chercher lui-même.

Malus CO2 des occasions importées (en vigueur depuis le 1er janvier 2026) : on prend le barème
de l'année de 1re immatriculation à l'étranger, puis on applique la décote d'ancienneté
(service-public.fr, fiche F35947). Rien avant 2015. Les barèmes 2015-2020 ci-dessous sont
reconstitués à partir de points publiés (L'argus, Caroom) et interpolés : ce sont des estimations.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

# Décote selon l'âge en mois : (âge max en mois, décote)
_DECOTE = [(3, .03), (6, .06), (9, .09), (12, .12), (18, .16), (24, .20), (36, .28), (48, .33),
           (60, .38), (72, .43), (84, .48), (96, .53), (108, .58), (120, .64), (132, .70),
           (144, .76), (156, .82), (168, .88), (180, .94)]

# Points (g/km NEDC -> €) des barèmes historiques, interpolés linéairement entre deux points.
_BAREMES = {
    2015: [(130, 0), (131, 150), (136, 250), (141, 500), (146, 900), (151, 1600), (156, 2200), (176, 3000), (181, 3600), (186, 4000), (191, 6500), (201, 8000)],
    2016: [(130, 0), (131, 150), (136, 250), (141, 500), (146, 900), (151, 1600), (156, 2200), (176, 3000), (181, 3600), (186, 4000), (191, 6500), (201, 10000)],
    2017: [(126, 0), (127, 50), (130, 73), (135, 210), (140, 473), (150, 1373), (160, 2773), (170, 4673), (180, 7073), (190, 9973), (191, 10000)],
    2018: [(119, 0), (120, 50), (133, 173), (134, 540), (140, 1000), (150, 2100), (160, 3500), (170, 5200), (184, 10000)],
    2019: [(116, 0), (117, 35), (120, 50), (140, 690), (160, 3113), (170, 4890), (180, 7340), (191, 10500)],
}


def _interp(points, co2):
    if co2 < points[0][0]:
        return 0
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 <= co2 < x1:
            return y0 if co2 == x0 or y0 == 0 else y0 + (y1 - y0) * (co2 - x0) / (x1 - x0)
    return points[-1][1]


def malus_import(co2: int | None, annee: int, mois: int = 6, aujourd_hui: date | None = None) -> int:
    if not co2 or annee < 2015:
        return 0
    aujourd_hui = aujourd_hui or date.today()
    age = (aujourd_hui.year - annee) * 12 + (aujourd_hui.month - mois)
    decote = next((d for a, d in _DECOTE if age <= a), 1.0)
    if decote >= 1.0:
        return 0
    # À partir de 2020 (WLTP) : on reprend 2019 décalé d'environ +20 g (approximation).
    bareme = _BAREMES.get(annee) or [(x + 20, y) for x, y in _BAREMES[2019]]
    return round(_interp(bareme, co2) * (1 - decote))


@dataclass
class Frais:
    lignes: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.lignes.values())


def prix_cheval(a: dict, annee: int, jour: date | None = None) -> float:
    """Prix du CV en Île-de-France à la date d'immatriculation (aujourd'hui), divisé par deux après 10 ans.
    L'âge n'est connu qu'à l'année près : demi-tarif seulement si les 10 ans sont sûrs (11 ans d'écart d'année)."""
    jour = jour or date.today()
    prix = a["prix_cheval_fiscal"]
    for debut, p in sorted((a.get("prix_cheval_fiscal_a_partir_de") or {}).items()):
        if jour.isoformat() >= str(debut):
            prix = p
    if jour.year - annee >= 11:
        prix *= a.get("reduction_plus_de_10_ans", 1)
    return prix


def calculer_frais(cfg: dict, pays: str, moteur: dict, annee: int, texte: str = "") -> Frais:
    f = cfg["frais"]
    p = f["par_pays"].get(pays, f["par_pays"]["DE"])
    a = cfg["acheteur"]
    fr = Frais()
    fr.lignes["Trajet aller"] = p["trajet_aller"]
    fr.lignes["Plaques transit + assurance"] = p["plaques_transit_assurance"]
    fr.lignes["Carburant + péages retour"] = round(p["distance_retour_km"] * f["carburant_peages_par_km"])
    fr.lignes["COC"] = 0 if "coc" in texte.lower() else f["coc"]
    cv = moteur.get("cv", 6)
    fr.lignes[f"Carte grise ({cv} CV)"] = round(cv * prix_cheval(a, annee) + a["taxes_fixes_carte_grise"])
    if date.today().year - annee >= 4:
        fr.lignes["Contrôle technique"] = f["controle_technique"]
    malus = malus_import(moteur.get("co2"), annee)
    if malus:
        fr.lignes["Malus import (estim.)"] = malus
    fr.lignes["Préparation"] = f["preparation"]
    fr.lignes["Imprévus"] = f["imprevus"]
    return fr
