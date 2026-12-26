"""Estimation du prix de revente en France.

Deux sources :
1. le prix de départ de data/models.yaml (estimation manuelle, ajustée au kilométrage) ;
2. la base data/prix_fr.csv, alimentée par les alertes leboncoin / La Centrale / AutoScout24.fr.
Dès qu'il y a au moins MIN_COMPARABLES annonces françaises comparables (même modèle et moteur,
année ±1, récentes), leur médiane ramenée au même kilométrage remplace progressivement le prix de départ.
"""
from __future__ import annotations

import csv
import statistics
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

MIN_COMPARABLES = 5
FENETRE_JOURS = 120
CHAMPS = ["date", "modele", "moteur", "annee", "km", "prix", "source", "url", "variante"]


@dataclass
class Estimation:
    prix: int
    methode: str          # "départ" | "marché (n annonces)" | "mixte"
    comparables: int


def ajuster_km(prix: float, km: int | None, km_ref: int, decote_10k: float, bonus_max: float) -> float:
    if km is None:
        return prix
    delta = (km_ref - km) / 10000 * decote_10k
    delta = min(delta, bonus_max)
    return prix * (1 + delta)


class BasePrixFR:
    def __init__(self, chemin: Path):
        self.chemin = chemin
        self.lignes: list[dict] = []
        if chemin.exists():
            with open(chemin, encoding="utf-8") as f:
                self.lignes = list(csv.DictReader(f))

    def ajouter(self, modele: str, moteur: str, annee: int, km: int | None, prix: int, source: str, url: str,
                variante: str = ""):
        cle = (modele, moteur, str(annee), str(km), str(prix))
        if any((l["modele"], l["moteur"], l["annee"], l["km"], l["prix"]) == cle for l in self.lignes):
            return
        self.lignes.append(dict(date=date.today().isoformat(), modele=modele, moteur=moteur, annee=annee,
                                km=km if km is not None else "", prix=prix, source=source, url=url,
                                variante=variante))

    def sauver(self):
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        with open(self.chemin, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=CHAMPS)
            w.writeheader()
            w.writerows(self.lignes)

    def comparables(self, modele: str, moteur: str, annee: int, fenetre: int = 1, variante: str = "") -> list[dict]:
        """Même modèle, moteur, année ±fenetre. Pour un utilitaire, même variante (fourgon / passagers) :
        un Kangoo 5 places se vend bien plus cher qu'un Kangoo fourgon."""
        limite = (date.today() - timedelta(days=FENETRE_JOURS)).isoformat()
        return [l for l in self.lignes
                if l["modele"] == modele and l["moteur"] == moteur and l["date"] >= limite
                and abs(int(l["annee"]) - annee) <= fenetre and l["km"]
                and (not variante or (l.get("variante") or variante) == variante)]


def estimer(cat_cfg: dict, base: BasePrixFR, modele_id: str, modele: dict, moteur: dict,
            annee: int, km: int | None, fenetre: int = 1, min_comp: int = MIN_COMPARABLES,
            sans_depart: bool = False, variante: str = "") -> Estimation | None:
    km_ref = cat_cfg["km_reference"]
    # Utilitaires : décote plus lente (régression sur ~150 Kangoo fourgons diesel FR + étranger, déc. 2026).
    regle = cat_cfg.get("decote_utilitaires", {}) if modele.get("utilitaire") else {}
    d10 = regle.get("par_10000km", cat_cfg["decote_par_10000km"])
    par_an = regle.get("par_an", cat_cfg.get("decote_par_an", 0.07))
    bmax = cat_cfg["bonus_km_max"]

    seed = None
    if annee in modele["prix_fr"]:
        seed = ajuster_km(modele["prix_fr"][annee] + moteur.get("delta_prix", 0), km, km_ref, d10, bmax)

    comps = base.comparables(modele_id, moteur["id"], annee, fenetre, variante)
    marche = None
    if comps:
        # ramène chaque annonce à l'année et au km de la voiture évaluée
        valeurs = []
        for c in comps:
            p = float(c["prix"])
            # neutralise le km de l'annonce française, puis applique celui de la voiture évaluée
            p_ref = p / (1 + min((km_ref - int(c["km"])) / 10000 * d10, bmax))
            p_ref *= 1 + par_an * (annee - int(c["annee"]))  # écart d'année (7 % voitures, 4 % utilitaires)
            valeurs.append(ajuster_km(p_ref, km, km_ref, d10, bmax))
        marche = statistics.median(valeurs)

    n = len(comps)
    if marche is not None and n >= min_comp:
        return Estimation(int(round(marche, -1)), f"marché ({n} annonces FR)", n)
    if sans_depart:
        return None
    if marche is not None and seed is not None:
        poids = n / MIN_COMPARABLES
        return Estimation(int(round(seed * (1 - poids) + marche * poids, -1)), f"mixte ({n} annonces FR)", n)
    if seed is not None:
        return Estimation(int(round(seed, -1)), "estimation de départ", 0)
    return None
