"""Étude ponctuelle des annonces en ligne (DE / NL / BE et France).

Entrée : deux relevés CSV faits à la main sur les pages de recherche publiques (data/etude/) :
  etranger.csv : titre;prix;mm/aaaa;km;kW;carburant;boîte;ville;pays;vendeur
  france.csv   : titre;prix;mm/aaaa;km;kW;carburant;boîte;ville;vendeur

Sortie : docs/etude.json, affiché dans l'onglet « Étude du marché » du site.

    python -m autoimport.etude
"""
from __future__ import annotations

import csv
import json
import statistics
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import yaml

from .catalog import Catalogue
from .fees import Frais
from .listing import Listing, completer
from .pricing import BasePrixFR
from .scoring import evaluer

RACINE = Path(__file__).resolve().parent.parent
ETUDE = RACINE / "data" / "etude"

# Les annonces AutoScout24.fr sont surtout des pros : un particulier revend en moyenne ~8 % moins cher.
COEF_PRO_VERS_PARTICULIER = 0.92
SEUIL_PRIX_SUSPECT = 0.55        # prix < 55 % du prix France estimé : on signale
SEUIL_BONNE_AFFAIRE_FR = 0.85    # annonce française < 85 % de son prix de marché
# Étude : uniquement des prix de marché réels (aucune estimation de départ), années ±3, 3 annonces minimum.
OPTS_PRIX = {"fenetre": 3, "min_comp": 3, "sans_depart": True}

SLUGS = {
    "polo5": "volkswagen/polo", "golf6": "volkswagen/golf", "golf7": "volkswagen/golf",
    "clio4": "renault/clio", "classe_a": "mercedes-benz/a-klasse", "serie1": "bmw/1er-reihe",
    "audi_a3": "audi/a3", "leon3": "seat/leon", "octavia3": "skoda/octavia",
    "yaris3_hybride": "toyota/yaris", "auris_hybride": "toyota/auris",
}
CODES_PAYS = {"DE": "D", "NL": "NL", "BE": "B", "FR": "F"}
NOMS_PAYS = {"allemagne": "DE", "pays-bas": "NL", "belgique": "BE"}

CONSEILS_PAYS = {
    "DE": "En Allemagne : demande le carnet (Scheckheft), la date du prochain contrôle (HU/TÜV) et le "
          "Fahrzeugbrief (Zulassungsbescheinigung Teil II). Les plaques export se font au Zulassungsstelle.",
    "BE": "En Belgique : exige le Car-Pass, qui garantit l'historique du kilométrage, et le certificat de "
          "contrôle technique « pour vente ». Plaque transit (plaque rouge) en ligne via la DIV.",
    "NL": "Aux Pays-Bas : vérifie le statut NAP, qui certifie le kilométrage, et la date de l'APK (contrôle "
          "technique). Le vendeur doit faire l'export via le RDW, avec plaques export.",
}

POINTS_MOTEUR = {
    "1.6-tdi": "Courroie de distribution à refaire vers 210 000 km ou 10 ans : demande la facture si la voiture en approche.",
    "2.0-tdi": "Vérifie l'entretien du FAP et de la vanne EGR, et la facture de distribution (210 000 km).",
    "1.4-tdi": "3 cylindres TDI à courroie : vérifie la facture de distribution.",
    "1.5-dci": "Faire tester les injecteurs. Courroie de distribution tous les 120 000 km ou 5 ans.",
    "0.9-tce": "Moteur à chaîne, sain. Un ralenti avec vibrations est normal sur ce 3 cylindres.",
    "1.2-16v": "Moteur simple et robuste, distribution par courroie tous les 120 000 km.",
    "a180d": "Moteur Renault 1.5 dCi : faire contrôler injecteurs et bougies de préchauffage.",
    "a200d": "Moteur 1.8/2.1 CDI : surveiller FAP, EGR et injecteurs, et la boîte 7G-DCT si automatique.",
    "a180": "Essence M270 : vérifier thermostat et circuit de refroidissement.",
    "a200": "Essence M270 : vérifier thermostat et circuit de refroidissement.",
    "b38-116i": "3 cylindres B38 : sain. Vérifier la fuite d'huile au carter et le support moteur.",
    "b38-118i": "3 cylindres B38 : sain. Vérifier la fuite d'huile au carter et le support moteur.",
    "b37-116d": "Diesel B37 : vérifier le rappel injecteurs et l'entretien du FAP.",
    "b47-118d": "Diesel B47 : vérifier le rappel injecteurs et l'entretien du FAP.",
    "hybride-100": "Hybride Toyota : très fiable. Vérifier l'historique d'entretien et l'état de la batterie hybride (diagnostic Toyota).",
    "hybride-136": "Hybride Toyota : très fiable. Vérifier l'historique d'entretien et l'état de la batterie hybride (diagnostic Toyota).",
}


def lire_csv(nom: str, etranger: bool) -> list[Listing]:
    annonces = []
    with open(ETUDE / nom, encoding="utf-8") as f:
        for row in csv.reader(f, delimiter=";"):
            if len(row) < 9 or not row[1].strip().isdigit():
                continue
            titre, prix, mmaa, km, kw, carbu, boite, ville = [x.strip() for x in row[:8]]
            pays = row[8].strip() if etranger else "FR"
            pays = NOMS_PAYS.get(pays.lower(), pays.upper())
            vendeur = (row[9] if etranger else row[8]).strip().lower()
            try:
                annee = int(mmaa.split("/")[-1])
            except ValueError:
                continue
            c = {"diesel": "diesel", "essence": "essence", "gasoline": "essence", "hybride": "hybride"}.get(carbu.lower())
            if c is None and ("electric" in carbu.lower() or "électrique" in carbu.lower()):
                c = "hybride"
            l = Listing(source="autoscout24", pays=pays, titre=titre, prix=int(prix),
                        km=int(km) if km.isdigit() else None, annee=annee,
                        kw=int(kw) if kw.isdigit() else None, carburant=c,
                        boite=None if boite == "?" else ("auto" if boite.startswith("auto") else boite),
                        vendeur=vendeur if vendeur in ("pro", "particulier") else None,
                        texte=f"{titre} · {ville}", recu_le=mmaa)
            l.ville = ville
            annonces.append(completer(l))
    return annonces


def lien_recherche(modele_id: str, l: Listing) -> str:
    q = {"atype": "C", "cy": CODES_PAYS.get(l.pays, "D"), "fregfrom": l.annee, "fregto": l.annee,
         "pricefrom": l.prix, "priceto": l.prix}
    if l.km:
        q.update(kmfrom=max(l.km - 500, 0), kmto=l.km + 500)
    return f"https://www.autoscout24.com/lst/{SLUGS.get(modele_id, '')}?{urlencode(q)}"


def frais_france(cfg: dict, moteur: dict) -> Frais:
    a, f = cfg["acheteur"], cfg["frais"]
    fr = Frais()
    cv = moteur.get("cv", 6)
    fr.lignes[f"Carte grise ({cv} CV)"] = round(cv * a["prix_cheval_fiscal"] + a["taxes_fixes_carte_grise"])
    fr.lignes["Déplacement"] = 60
    fr.lignes["Préparation"] = f["preparation"]
    fr.lignes["Imprévus"] = f["imprevus"]
    return fr


def analyse_texte(ev, l: Listing, med_etr: float | None) -> list[str]:
    """Commentaire de l'annonce, point par point."""
    out = []
    age = max(date.today().year - l.annee, 1)
    km_an = l.km / age if l.km else None
    if km_an:
        niveau = "faible" if km_an < 12000 else "normal" if km_an < 20000 else "élevé"
        out.append(f"Kilométrage {niveau} : {round(km_an / 1000)} 000 km par an en moyenne.")
    if ev.verdict_moteur == "ok":
        out.append(f"Moteur {ev.moteur} : réputé fiable.")
    elif ev.verdict_moteur == "prudence":
        out.append(f"Moteur {ev.moteur} : à surveiller ({ev.note_moteur}).")
    if ev.moteur_id in POINTS_MOTEUR:
        out.append(POINTS_MOTEUR[ev.moteur_id])
    if l.boite == "auto":
        out.append("Boîte automatique : bonus à la revente en France, mais demande la preuve des vidanges de boîte.")
    if med_etr:
        ecart = (l.prix - med_etr) / med_etr
        if ecart < -0.15:
            out.append(f"Prix {round(-ecart * 100)} % sous la médiane des annonces étrangères comparables : bonne affaire, "
                       "mais vérifie bien l'état réel.")
        elif ecart > 0.10:
            out.append(f"Prix {round(ecart * 100)} % au-dessus des annonces étrangères comparables : il y a de la marge de négociation.")
        else:
            out.append("Prix dans la moyenne des annonces étrangères comparables.")
    if l.vendeur == "particulier":
        out.append("Vendeur particulier : négociation plus facile (souvent 5 à 10 %), mais pas de garantie.")
    elif l.vendeur == "pro":
        out.append("Vendeur pro : demande si une garantie est incluse et si le COC est fourni.")
    if ev.analyse and ev.analyse.options:
        out.append("Équipements repérés : " + ", ".join(ev.analyse.options) + ".")
    if l.pays in CONSEILS_PAYS:
        out.append(CONSEILS_PAYS[l.pays])
    return out


def main():
    cfg = yaml.safe_load((RACINE / "config.yaml").read_text(encoding="utf-8"))
    cat = Catalogue()
    etr = lire_csv("etranger.csv", True)
    fra = lire_csv("france.csv", False)

    # 1. Base de prix France (prix ramenés à une vente entre particuliers).
    base = BasePrixFR(Path("/dev/null"))
    base.lignes = []
    fr_ident = []
    for l in fra:
        ident = cat.identifier(l)
        if not ident or not ident.moteur or not l.km or cat.analyser_texte(l).drapeaux:
            continue
        prix_part = round(l.prix * (COEF_PRO_VERS_PARTICULIER if l.vendeur == "pro" else 1))
        base.ajouter(ident.modele_id, ident.moteur["id"], l.annee, l.km, prix_part, "autoscout24.fr", l.titre)
        fr_ident.append((l, ident, prix_part))

    # 2. Médianes étrangères par modèle / moteur / année (pour juger le prix dans son propre marché).
    groupes: dict[tuple, list[int]] = {}
    evals = []
    for l in etr:
        ev = evaluer(l, cat, cfg, base, **OPTS_PRIX)
        evals.append(ev)
        if ev.moteur_id and not (ev.analyse and ev.analyse.drapeaux):
            groupes.setdefault((ev.modele_id, ev.moteur_id, l.annee), []).append(l.prix)

    def med_etr(ev, l):
        vals = [p for (m, mo, a), ps in groupes.items() if m == ev.modele_id and mo == ev.moteur_id and abs(a - l.annee) <= 1 for p in ps]
        return statistics.median(vals) if len(vals) >= 3 else None

    importables, rejets = [], {}
    for ev in evals:
        l = ev.listing
        d = ev.to_dict()
        d["ville"] = getattr(l, "ville", "")
        d["url"] = lien_recherche(ev.modele_id, l) if ev.modele_id else ""
        d["source"] = "AutoScout24"
        if ev.retenue:
            m = med_etr(ev, l)
            d["analyse"] = analyse_texte(ev, l, m)
            d["mediane_etranger"] = round(m) if m else None
            if ev.estimation and l.prix < SEUIL_PRIX_SUSPECT * ev.estimation.prix:
                d["alerte"] = "Prix anormalement bas pour ce modèle : vérifie qu'il ne s'agit pas d'un véhicule accidenté, d'une arnaque ou d'une vente export."
                d["note"] = round(d["note"] - 2, 1)
            importables.append(d)
        else:
            r = ev.raisons_rejet[0].split(" :")[0].split(" <")[0] if ev.raisons_rejet else "?"
            r = "marge insuffisante" if r.startswith("marge") else r
            r = "kilométrage trop élevé" if " km > " in r else r
            r = "pas assez de prix France" if r.startswith("pas assez") else r
            r = "prix au-dessus du plafond" if r.startswith("prix ") and "plafond" in r else r
            rejets[r] = rejets.get(r, 0) + 1
    importables.sort(key=lambda d: (bool(d.get("alerte")), -d["marge"]))

    # 3. Bonnes affaires en France (achat et revente en France).
    bonnes_fr = []
    for l, ident, prix_part in fr_ident:
        # estimation sans l'annonce elle-même
        autres = BasePrixFR(Path("/dev/null"))
        autres.lignes = [x for x in base.lignes if x["url"] != l.titre or x["prix"] != prix_part]
        from .pricing import estimer
        est = estimer(cat.cfg, autres, ident.modele_id, ident.modele, ident.moteur, l.annee, l.km, **OPTS_PRIX)
        if not est or est.comparables < 3 or ident.moteur["verdict"] == "eviter" or l.km > cfg["criteres"]["km_max"]:
            continue
        if l.prix > SEUIL_BONNE_AFFAIRE_FR * est.prix:
            continue
        revente = round(est.prix * (1 - cfg["revente"]["decote_negociation"]), -1)
        frais = frais_france(cfg, ident.moteur)
        marge = int(revente - l.prix - frais.total)
        if marge < cfg["criteres"]["marge_min"]:
            continue
        ev = evaluer(Listing(source="x", pays="DE", titre=l.titre, prix=l.prix, km=l.km, annee=l.annee, kw=l.kw,
                             carburant=l.carburant, texte=l.texte), cat, cfg, base)
        d = l.to_dict()
        d.update(modele=ident.modele["nom"], moteur=ident.moteur["nom"], verdict_moteur=ident.moteur["verdict"],
                 note_moteur=ident.moteur.get("note", ""), prix_fr_estime=est.prix, methode_prix=est.methode,
                 revente=revente, frais=frais.lignes, frais_total=frais.total, marge=marge,
                 ville=getattr(l, "ville", ""), source="AutoScout24 France", url=lien_recherche(ident.modele_id, l),
                 options=ev.analyse.options if ev.analyse else [], positifs=[], drapeaux=[],
                 ecart_marche=round((1 - l.prix / est.prix) * 100))
        d["analyse"] = [f"Affichée {d['ecart_marche']} % sous le prix de marché estimé ({est.prix} €).",
                        "Achat et revente en France : pas de frais d'import, seulement la carte grise et la préparation.",
                        "Un prix bas en France cache souvent un défaut : demande le contrôle technique de moins de 6 mois "
                        "et l'historique d'entretien avant de te déplacer."]
        if ident.moteur["id"] in POINTS_MOTEUR:
            d["analyse"].insert(1, POINTS_MOTEUR[ident.moteur["id"]])
        d["note"] = round(min(marge / 2500, 1) * 6 + (2 if ident.moteur["verdict"] == "ok" else 1) + max(0, 1 - l.km / 200000) * 2, 1)
        bonnes_fr.append(d)
    bonnes_fr.sort(key=lambda d: -d["marge"])

    # 4. Tableau de marché par modèle / moteur.
    marche = []
    for mid, m in cat.modeles.items():
        for mot in m["moteurs"]:
            if mot["verdict"] == "eviter":
                continue
            fr_p = [(int(x["annee"]), int(x["prix"]), int(x["km"])) for x in base.lignes if x["modele"] == mid and x["moteur"] == mot["id"]]
            et_p = [(l.annee, l.prix, l.km) for ev in evals if ev.modele_id == mid and ev.moteur_id == mot["id"]
                    and not (ev.analyse and ev.analyse.drapeaux) for l in [ev.listing]]
            if len(fr_p) < 3 or len(et_p) < 3:
                continue
            # écart à l'identique : prix de chaque annonce étrangère / son prix France estimé (même année, même km)
            ratios = [ev.listing.prix / ev.estimation.prix for ev in evals
                      if ev.modele_id == mid and ev.moteur_id == mot["id"] and ev.estimation
                      and not (ev.analyse and ev.analyse.drapeaux)
                      and ev.listing.prix >= SEUIL_PRIX_SUSPECT * ev.estimation.prix]
            if len(ratios) < 3:
                continue
            mf, me = statistics.median(p for _, p, _ in fr_p), statistics.median(p for _, p, _ in et_p)
            af, ae = statistics.median(a for a, _, _ in fr_p), statistics.median(a for a, _, _ in et_p)
            kf, ke = statistics.median(k for *_, k in fr_p), statistics.median(k for *_, k in et_p)
            marche.append({"modele": m["nom"], "moteur": mot["nom"], "n_fr": len(fr_p), "n_etr": len(et_p),
                           "prix_fr": round(mf, -1), "annee_fr": af, "km_fr": round(kf, -3),
                           "prix_etr": round(me, -1), "annee_etr": ae, "km_etr": round(ke, -3),
                           "ecart": round((1 - statistics.median(ratios)) * 100), "n_ratio": len(ratios)})
    marche.sort(key=lambda x: -x["ecart"])

    out = {
        "date": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "methode": [
            f"{len(etr)} annonces relevées en Allemagne, Belgique et Pays-Bas, et {len(fra)} en France, sur les pages "
            "de recherche publiques d'AutoScout24, le 20 décembre 2026.",
            "Filtres : modèles et moteurs fiables de la liste, moins de 170 000 km, prix d'achat sous 10 000 € "
            "(8 000 € pour Polo et Clio), aucune mention suspecte (accident, moteur HS, export, utilitaire…).",
            "Prix de revente France : médiane d'au moins 3 annonces françaises comparables (même moteur, année ±3), ajustée "
            "à l'année et au kilométrage. Les prix des pros sont réduits de 8 % pour estimer une vente entre "
            "particuliers, puis 5 % de négociation sont retirés.",
            "Écart du tableau : pour chaque annonce étrangère, son prix comparé au prix France estimé pour la même "
            "année et le même kilométrage (médiane). C'est la décote réelle à l'achat à l'étranger.",
            "Marge = prix de revente − prix d'achat − frais d'import complets (≈ 1 000 à 1 150 €).",
            "Les recherches étrangères étaient triées du moins cher au plus cher : l'écart du tableau est donc "
            "plutôt optimiste. Une annonce à moins de 55 % de son prix France est signalée comme suspecte.",
            "Les annonces partent vite : vérifie qu'elles sont toujours en ligne via le lien.",
        ],
        "rejets": dict(sorted(rejets.items(), key=lambda x: -x[1])),
        "marche": marche,
        "importables": importables,
        "bonnes_affaires_fr": bonnes_fr,
    }
    (RACINE / "docs" / "etude.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(importables)} annonces importables, {len(bonnes_fr)} bonnes affaires FR, {len(marche)} lignes de marché")
    print("rejets :", out["rejets"])


if __name__ == "__main__":
    main()
