"""Étude ponctuelle des annonces en ligne (DE / NL / BE et France).

Entrée : deux relevés CSV faits à la main sur les pages de recherche publiques (data/etude/) :
  etranger.csv : titre;prix;mm/aaaa;km;kW;carburant;boîte;ville;pays;vendeur
  france.csv   : titre;prix;mm/aaaa;km;kW;carburant;boîte;ville;vendeur

Sortie : docs/etude.json, affiché dans l'onglet « Étude du marché » du site.

    python -m autoimport.etude
"""
from __future__ import annotations

import csv
import re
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
# Utilitaire : l'acheteur est souvent un artisan qui récupère la TVA chez un pro (prix TTC / 1,2),
# donc un particulier qui revend doit s'aligner à peu près sur le prix HT des pros.
COEF_PRO_UTILITAIRE = 0.85
SEUIL_PRIX_SUSPECT = 0.55        # prix < 55 % du prix France estimé : on signale
SEUIL_BONNE_AFFAIRE_FR = 0.85    # annonce française < 85 % de son prix de marché
# Étude : uniquement des prix de marché réels (aucune estimation de départ), années ±3, 3 annonces minimum.
OPTS_PRIX = {"fenetre": 3, "min_comp": 3, "sans_depart": True}

SLUGS = {
    "polo5": "volkswagen/polo", "golf6": "volkswagen/golf", "golf7": "volkswagen/golf",
    "clio4": "renault/clio", "classe_a": "mercedes-benz", "serie1": "bmw/1er-(alle)",
    "audi_a3": "audi/a3", "leon3": "seat/leon", "octavia3": "skoda/octavia",
    "yaris3_hybride": "toyota/yaris", "auris_hybride": "toyota/auris",
    "clio3": "renault/clio", "audi_a1": "audi/a1", "p208": "peugeot/208", "kangoo2": "renault/kangoo",
    "berlingo2": "citroen/berlingo", "partner2": "peugeot/partner", "caddy": "volkswagen/caddy",
    "citan": "mercedes-benz/citan", "vito": "mercedes-benz/vito", "trafic": "renault/trafic", "vivaro": "opel/vivaro",
    "clio5": "renault/clio", "megane4": "renault/megane",
}
CODES_PAYS = {"DE": "D", "NL": "NL", "BE": "B", "FR": "F"}
NOMS_PAYS = {"allemagne": "DE", "pays-bas": "NL", "belgique": "BE", "d": "DE", "b": "BE", "nl": "NL"}

CONSEILS_PAYS = {
    "DE": "En Allemagne : demande le carnet (Scheckheft), la date du prochain contrôle (HU/TÜV) et le "
          "Fahrzeugbrief (Zulassungsbescheinigung Teil II). Les plaques export se font au Zulassungsstelle.",
    "BE": "En Belgique : exige le Car-Pass, qui garantit l'historique du kilométrage, et le certificat de "
          "contrôle technique « pour vente ». Plaque transit (plaque rouge) : au guichet de la DIV à Bruxelles, sur rendez-vous et avec les papiers originaux, ou par une agence bruxelloise. Environ 75 € de plaque, plus l'assurance transit (environ 175 €, estimation à faire confirmer par un devis).",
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
    "208-1.2-82": "1.2 PureTech atmosphérique : courroie de distribution dans l'huile. Exige la facture de remplacement (ou un contrôle de la courroie) avant d'acheter.",
    "208-bluehdi": "1.6 BlueHDi : sain. Vérifier l'AdBlue (à partir de 2016) et le FAP.",
    "bp-bluehdi": "1.6 BlueHDi : sain. Vérifier l'AdBlue (à partir de 2016) et le FAP.",
    "bp-1.6-hdi": "1.6 HDi : faire contrôler turbo, injecteurs (joints) et FAP (additif Eolys).",
    "kg-1.5-dci": "1.5 dCi : faire tester les injecteurs. Courroie de distribution tous les 120 000 km ou 5 ans.",
    "ct-cdi": "1.5 dCi Renault : faire tester les injecteurs. Courroie de distribution tous les 120 000 km.",
    "c3-1.5-dci": "1.5 dCi : faire tester les injecteurs et écouter le moteur à chaud (coussinets).",
    "vt-639-om651": "2.1 CDI : vérifier que le rappel injecteurs Delphi a été fait et écouter la chaîne à froid.",
    "vt-447-om651": "2.1 CDI : vérifier l'entretien et l'état de l'embrayage sur un utilitaire chargé.",
    "tf-2.0-dci": "2.0 dCi : chaîne de distribution, robuste. Vérifier embrayage et volant moteur.",
    "tf-1.6-dci": "1.6 dCi : courroie de distribution, vérifier embrayage et volant moteur.",
    "cd-1.6-tdi": "Courroie de distribution à refaire vers 210 000 km ou 10 ans : demande la facture si le Caddy en approche.",
    "cd-2.0-tdi": "2.0 TDI : vérifier FAP, vanne EGR et facture de distribution.",
    "hybride-100": "Hybride Toyota : très fiable. Vérifier l'historique d'entretien et l'état de la batterie hybride (diagnostic Toyota).",
    "hybride-136": "Hybride Toyota : très fiable. Vérifier l'historique d'entretien et l'état de la batterie hybride (diagnostic Toyota).",
}


FORMATS = {
    # fichier: (colonnes, pays fixe, source)
    "etranger.csv": (["titre", "prix", "date", "km", "kw", "carbu", "boite", "ville", "pays", "vendeur", "photo"], None, "AutoScout24"),
    "france.csv": (["titre", "prix", "date", "km", "kw", "carbu", "boite", "ville", "vendeur"], "FR", "AutoScout24.fr"),
    "france_lacentrale.csv": (["titre", "prix", "date", "km", "carbu", "boite", "ville", "vendeur", "url"], "FR", "La Centrale"),
    "etranger_local.csv": (["titre", "prix", "date", "km", "carbu", "boite", "ville", "pays", "vendeur", "url"], None, None),
    # Annonces mobile.de ouvertes par Adam dans son navigateur (jamais lues automatiquement)
    "etranger_mobilede.csv": (["titre", "prix", "date", "km", "kw", "carbu", "places", "ville", "pays", "vendeur", "url", "photo",
                               "note"], None, "mobile.de"),
}

KW_PAR_DEFAUT = [  # quand l'annonce ne donne pas la puissance
    (r"\b116\s?i\b", 80), (r"\b118\s?i\b", 100), (r"\b116\s?d\b", 85), (r"\b118\s?d\b", 110),
    (r"\b1\.2\s?tsi\b", 77), (r"\b1\.0\s?tsi\b", 81), (r"\b1\.4\s?tsi\b", 92), (r"\b1\.6\s?tdi\b", 81),
    (r"\b1\.4\s?tdi\b", 66), (r"\b1\.5\s?dci\b", 66), (r"\b0\.9\s?tce\b", 66), (r"\ba\s?180\s?(d|cdi)\b", 80),
    (r"\ba\s?180\b", 90), (r"\ba\s?200\b", 115),
]


def _kw_depuis_titre(titre: str) -> int | None:
    """« 1.5 DCI 90 BUSINESS » -> 90 ch ; « 1.5 116I 109 LOUNGE » -> 109 ch."""
    t = titre.lower()
    m = re.search(r"(\d{2,3})\s*(?:pk|ps|ch|cv|hp)\b", t)
    if m:
        return round(int(m.group(1)) * 0.7355)
    m = re.search(r"(\d{2,3})\s?kw\b", t)
    if m:
        return int(m.group(1))
    if re.search(r"\b\d\.\d\b", t):  # titre « cylindrée … puissance » façon La Centrale
        nums = [int(x) for x in re.findall(r"(?<![\d.])(\d{2,3})(?![\d.])", t)]
        nums = [n for n in nums if 60 <= n <= 250 and n not in (114, 116, 118, 120, 125, 160, 180, 200, 220, 250)
                or (n in (116, 160, 180, 200) and nums.count(n) == 1 and nums and nums[-1] == n)]
        if nums:
            return round(nums[-1] * 0.7355)
    for motif, kw in KW_PAR_DEFAUT:
        if re.search(motif, t):
            return kw
    return None


def _charger_breaks() -> set[tuple[str, str, int]]:
    """Annonces repérées comme breaks via le filtre carrosserie d'AutoScout24 (le titre ne le dit pas toujours)."""
    chemin = ETUDE / "breaks_as24.csv"
    if not chemin.exists():
        return set()
    out = set()
    for ligne in chemin.read_text(encoding="utf-8").splitlines():
        if ligne.strip() and not ligne.startswith("#"):
            mot, ville, prix = ligne.split(";")
            out.add((mot.lower(), ville.strip(), int(prix)))
    return out


BREAKS = _charger_breaks()
_RELEVES = json.loads((ETUDE / "releve.json").read_text(encoding="utf-8")) if (ETUDE / "releve.json").exists() else {}
RELEVE_ETRANGER = _RELEVES.get("etranger", "21 décembre 2026")
RELEVE_FRANCE = _RELEVES.get("france", "20 décembre 2026")


def _charger_photos() -> dict[tuple[str, int], str]:
    """Vignette AutoScout24 de chaque annonce retenue, repérée par (ville, prix)."""
    chemin = ETUDE / "photos.csv"
    if not chemin.exists():
        return {}
    out = {}
    for ligne in chemin.read_text(encoding="utf-8").splitlines():
        if ligne.strip() and not ligne.startswith("#"):
            ville, prix, url = ligne.split(";", 2)
            out[(ville.strip(), int(prix))] = url.strip()
    return out


PHOTOS = _charger_photos()


VERSIONS: dict[str, list[str]] = {}
EN_LIGNE: dict[str, str] = {}   # [EN_LIGNE=AAAA-MM-JJ] : date de mise en ligne lue sur l'annonce
DOUTES: set[str] = set()   # [A_CONFIRMER] : annonce douteuse, rangée en fin de liste avec une alerte
MOTS_VERSION = {"FOURGON": "fourgon", "PASSAGERS": "5 places", "MAXI": "maxi", "COURROIE": "courroie changée", "BAS": "estimation basse",
                "KANGOO2": "kangoo 2 vu sur les photos", "FORMULE_FOURGON": "prix estimé avec la formule fourgon",
                "SANS_CLIM": "sans clim"}


def _charger_verifs() -> tuple[dict[str, tuple[str, str]], dict[str, int]]:
    """Annonces relues une par une : id AutoScout24 -> (ok | note | ko, raison), et le prix TTC relu
    quand l'annonce affiche un prix hors TVA (jeton « [TTC=12345] » dans la raison)."""
    chemin = ETUDE / "verif_annonces.csv"
    out, ttc = {}, {}
    global VERSIONS
    if chemin.exists():
        for ligne in chemin.read_text(encoding="utf-8").splitlines():
            if ligne.strip() and not ligne.startswith("#"):
                i, verdict, raison = (ligne.split(";", 2) + [""])[:3]
                m_el = re.search(r"\[EN_LIGNE=(\d{4}-\d{2}-\d{2})\]", raison)
                if m_el:
                    EN_LIGNE[i.strip()] = m_el.group(1)
                m = re.search(r"\[TTC=(\d+)\]", raison)
                if m:
                    ttc[i.strip()] = int(m.group(1))
                # Version vue sur les photos : [FOURGON], [PASSAGERS], [MAXI]
                if "[A_CONFIRMER]" in raison:
                    DOUTES.add(i.strip())
                v = re.findall(r"\[(FOURGON|PASSAGERS|MAXI|COURROIE|BAS|KANGOO2|FORMULE_FOURGON|SANS_CLIM)\]", raison)
                if v:
                    VERSIONS[i.strip()] = v
                raison = re.sub(r"\s*\[(TTC=\d+|EN_LIGNE=[\d-]+|FOURGON|PASSAGERS|MAXI|COURROIE|A_CONFIRMER|BAS|KANGOO2|FORMULE_FOURGON|SANS_CLIM)\]", "", raison).strip()
                out[i.strip()] = (verdict.strip(), raison)
    return out, ttc


VERIFS, PRIX_TTC = _charger_verifs()
# Dates de mise en ligne AutoScout24 (champ createdTimestampWithOffset de la page) : id;AAAA-MM-JJ;modèle;ville
_DATES = ETUDE / "dates_en_ligne.csv"
if _DATES.exists():
    for _l in _DATES.read_text(encoding="utf-8").splitlines():
        _c = _l.split(";")
        if len(_c) >= 2 and re.match(r"\d{4}-\d{2}-\d{2}", _c[1].strip()):
            EN_LIGNE.setdefault(_c[0].strip(), _c[1].strip()[:10])
MAINTENANT = datetime.now(timezone.utc).isoformat(timespec="minutes")
_ECARTEES_FICHIER = Path(__file__).resolve().parent.parent / "data" / "ecartees.json"
ECARTEES = {e["id"] for e in json.loads(_ECARTEES_FICHIER.read_text(encoding="utf-8"))} if _ECARTEES_FICHIER.exists() else set()
_PREMIERE_VUE_FICHIER = Path(__file__).resolve().parent.parent / "data" / "etude" / "premiere_vue.json"
PREMIERE_VUE: dict[str, str] = json.loads(_PREMIERE_VUE_FICHIER.read_text(encoding="utf-8")) if _PREMIERE_VUE_FICHIER.exists() else {}
_ID_AS24 = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})")


_PRO = re.compile(r"pro\b|pros\b|export|marchand|particulier|händler|handel|gewerbe|privat|wiederverk", re.I)
_DEGAT = re.compile(r"endommag|accident|grêle|hagel|défaut|defekt|voyant|lampe|leuchte|moteur|chaîne|steuerkette|huile|öl|"
                    r"fume|raucht|frein|tôle|carrosserie|pare-chocs|choc|rayure|griffe|calculateur|démarre|dégradé|notlauf|"
                    r"transmission|bimasse|zweimassen|fehlercode|codes|unrund|schade|schaden|lève-vitres|wastegate|"
                    r"motopropulseur|témoin|kupplung|getriebe|geräusch|unfall|dégât|abîm", re.I)


def types_probleme(probleme: str) -> list[str]:
    """« pro » (vente réservée aux pros / export) et/ou « endommagee » (dégât ou défaut)."""
    if not probleme:
        return []
    t = []
    if _PRO.search(probleme):
        t.append("pro")
    if _DEGAT.search(probleme.replace("réservée aux pros", "")) or not t:
        t.append("endommagee")
    return t


def verif(url: str, photo: str):
    for x in (url or "", photo or ""):
        m = _ID_AS24.search(x)
        if m and m.group(1) in VERIFS:
            return VERIFS[m.group(1)]
    return None
VILLES = json.loads((ETUDE / "villes.json").read_text(encoding="utf-8")) if (ETUDE / "villes.json").exists() else {}
DEPART = (48.926, 2.445)  # Drancy


def trajet_depuis_drancy(ville: str, pays: str = "") -> dict | None:
    """Estimation rapide : distance à vol d'oiseau x 1,25 pour la route, 90 km/h de moyenne, pauses comprises.
    Une ville homonyme dans un autre pays (Essen en Belgique) est rangée sous « Essen|BE »."""
    from math import asin, cos, radians, sin, sqrt
    c = VILLES.get(f"{ville}|{pays}") or VILLES.get(ville)
    if not c:
        return None
    la1, lo1, la2, lo2 = map(radians, (*DEPART, *c))
    vol = 2 * 6371 * asin(sqrt(sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin((lo2 - lo1) / 2) ** 2))
    km = round(vol * 1.25, -1)
    heures = km / 90 + (0.5 if km > 400 else 0)
    return {"km": int(km), "heures": round(heures, 1), "texte": f"≈ {int(heures)} h {round(heures % 1 * 60):02d} ({int(km)} km)"}


def lire_csv(nom: str, etranger: bool) -> list[Listing]:
    chemin = ETUDE / nom
    if not chemin.exists():
        return []
    cols, pays_fixe, source = FORMATS[nom]
    annonces = []
    with open(chemin, encoding="utf-8") as f:
        for row in csv.reader(f, delimiter=";"):
            if len(row) < len(cols) - 1:
                continue
            d = {c: (row[i].strip() if i < len(row) else "") for i, c in enumerate(cols)}
            if not d["prix"].isdigit():
                continue
            try:
                annee = int(d["date"].split("/")[-1])
            except ValueError:
                continue
            pays = pays_fixe or NOMS_PAYS.get(d["pays"].lower(), d["pays"].upper())
            carbu = d["carbu"].lower()
            c = ("hybride" if re.search(r"hybr|electric|électrique", carbu) else
                 "diesel" if "diesel" in carbu else "essence" if re.search(r"essence|gasoline|benzin", carbu) else None)
            titre = d["titre"]
            if re.match(r"golf|polo", titre, re.I):
                titre = "Volkswagen " + titre
            kw = int(d["kw"]) if d.get("kw", "").isdigit() else _kw_depuis_titre(titre)
            b = d.get("boite", "").lower()
            boite = "auto" if b.startswith(("auto", "automaat")) else "manuelle" if b.startswith(("manu", "hand")) else None
            vendeur = d["vendeur"].lower()
            vendeur = "pro" if vendeur.startswith("pro") else "particulier" if vendeur.startswith("part") else None
            src = source or ("Marktplaats" if "marktplaats" in d.get("url", "") else "2dehands" if "2dehands" in d.get("url", "") else "local")
            l = Listing(source=src, pays=pays, titre=titre, prix=int(d["prix"]),
                        km=int(d["km"]) if d["km"].isdigit() else None, annee=annee, kw=kw, carburant=c,
                        boite=boite, vendeur=vendeur, texte=" · ".join(x for x in (titre, d["ville"], d.get("note", "")) if x), url=d.get("url", ""))
            l.ville = d["ville"]
            l.photo = d.get("photo", "")
            l.note_releve = re.sub(r"\s*\[(KANGOO2|A_CONFIRMER|LOIN_OK|FOURGON|PASSAGERS|MAXI|COURROIE)\]", "", d.get("note", "")).strip()
            if not l.url:
                l.url = lien_annonce_as24(titre, l.photo)
            if any(mot in titre.lower() and v == d["ville"] and p == l.prix for mot, v, p in BREAKS):
                l.texte += " · break (filtre carrosserie AutoScout24)"
            annonces.append(completer(l))
    return annonces


def annonces_des_alertes() -> list[Listing]:
    """Annonces étrangères reçues par les alertes email des 14 derniers jours (voir main.py)."""
    chemin = ETUDE / "alertes_recentes.json"
    if not chemin.exists():
        return []
    champs = set(Listing.__dataclass_fields__)
    out = []
    for r in json.loads(chemin.read_text(encoding="utf-8")):
        l = Listing(**{k: v for k, v in r.items() if k in champs})
        l.ville = ""
        out.append(l)
    return out


def lien_annonce_as24(titre: str, photo: str) -> str:
    """Lien direct : l'identifiant de l'annonce AutoScout24 est le début du nom de sa photo."""
    m = re.search(r"listing-images/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})_", photo or "")
    if not m:
        return ""
    slug = "-".join(re.findall(r"[a-z0-9]+", titre.lower())[:6]) or "voiture"
    return f"https://www.autoscout24.fr/offres/{slug}-{m.group(1)}"


def lien_recherche(modele_id: str, l: Listing) -> str:
    """Secours quand on n'a pas l'annonce : recherche AutoScout24 au même prix et à la même année."""
    q = {"atype": "C", "cy": CODES_PAYS.get(l.pays, "D"), "fregfrom": l.annee, "fregto": l.annee,
         "pricefrom": max(l.prix - 100, 0), "priceto": l.prix + 100, "sort": "price"}
    return f"https://www.autoscout24.fr/lst/{SLUGS.get(modele_id, '')}?{urlencode(q)}"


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
    if ev.estimation and ev.estimation.comparables < 6:
        out.append(f"Prix France fragile : seulement {ev.estimation.comparables} annonces françaises comparables, "
                   "revente comptée 10 % plus bas par prudence. Vérifie sur leboncoin avant d'acheter.")
    if ev.frais and "Courroie de distribution à prévoir" in ev.frais.lignes:
        out.append("Courroie de distribution : pas de preuve de remplacement dans l'annonce, 650 € comptés dans les frais. "
                   "Demande la facture : si elle a été faite, la marge remonte d'autant.")
    if l.pays in CONSEILS_PAYS:
        out.append(CONSEILS_PAYS[l.pays])
    return out


def main():
    cfg = yaml.safe_load((RACINE / "config.yaml").read_text(encoding="utf-8"))
    cat = Catalogue()
    etr = lire_csv("etranger.csv", True) + lire_csv("etranger_local.csv", True) + lire_csv("etranger_mobilede.csv", True)
    n_releve = len(etr)
    etr += annonces_des_alertes()
    fra = lire_csv("france.csv", False) + lire_csv("france_lacentrale.csv", False)

    # 1. Base de prix France (prix ramenés à une vente entre particuliers).
    base = BasePrixFR(Path("/dev/null"))
    base.lignes = []
    fr_ident = []
    for l in fra:
        ident = cat.identifier(l)
        if not ident or not ident.moteur or not l.km or cat.analyser_texte(l).drapeaux or cat.carrosserie_exclue(l):
            continue
        coef_pro = COEF_PRO_UTILITAIRE if ident.modele.get("utilitaire") else COEF_PRO_VERS_PARTICULIER
        prix_part = round(l.prix * (coef_pro if l.vendeur == "pro" else 1))
        base.ajouter(ident.modele_id, ident.moteur["id"], l.annee, l.km, prix_part, "autoscout24.fr", l.titre,
                     cat.variante_utilitaire(l))
        fr_ident.append((l, ident, prix_part))

    # Prix France reçus par les alertes email (leboncoin, La Centrale…), comme dans les alertes Telegram.
    base_alertes = BasePrixFR(RACINE / "data" / "prix_fr.csv")
    base.lignes += base_alertes.lignes
    n_fr_alertes = len(base_alertes.lignes)

    # Prix affiché hors TVA (fréquent sur les utilitaires vendus par des pros) : on prend le prix TTC relu sur l'annonce.
    for l in etr:
        m_id = _ID_AS24.search(f"{l.url} {l.photo or ''}")
        for v in VERSIONS.get(m_id.group(1) if m_id else "", []):
            l.texte = f"{l.texte} · version vue sur les photos : {MOTS_VERSION[v]}"
        ttc = PRIX_TTC.get(m_id.group(1)) if m_id else None
        if ttc and ttc > (l.prix or 0):
            l.texte = f"{l.texte} Prix affiché {l.prix} € hors TVA, soit {ttc} € TTC.".strip()
            l.prix = ttc

    # 2. Médianes étrangères par modèle / moteur / année (pour juger le prix dans son propre marché).
    groupes: dict[tuple, list[int]] = {}
    evals = []
    for l in etr:
        ev = evaluer(l, cat, cfg, base, tolerer_drapeaux=True, **OPTS_PRIX)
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
        d["trajet"] = trajet_depuis_drancy(d["ville"], l.pays)
        d["photo"] = l.photo or PHOTOS.get((d["ville"], l.prix))
        if not l.url and d["photo"]:
            l.url = lien_annonce_as24(l.titre, d["photo"])
        if l.url:
            d["url"] = l.url
        else:
            d["url"] = lien_recherche(ev.modele_id, l) if ev.modele_id else ""
        d["lien_direct"] = bool(l.url)
        m_id = _ID_AS24.search(f"{l.url} {d['photo'] or ''}")
        d["id"] = m_id.group(1) if m_id else l.cle
        m_mde = re.search(r"mobile\.de/.*[?&]id=(\d+)", l.url or "")
        if d["id"] in ECARTEES or l.cle in ECARTEES or (m_mde and f"mobile.de:{m_mde.group(1)}" in ECARTEES):
            continue
        if "[A_CONFIRMER]" in (l.texte or ""):   # jeton posé dans la note d'un relevé mobile.de
            DOUTES.add(d["id"])
        d["premiere_vue"] = PREMIERE_VUE.setdefault(d["id"], MAINTENANT)
        v = verif(l.url, d["photo"])
        # Abîmée ou réservée aux pros : gardée, mais rangée à part (case à cocher sur le site).
        probleme = v[1] if v and v[0] == "ko" else (
            "mention suspecte dans l'annonce : « " + " », « ".join(dict.fromkeys(
                re.sub(r"\(\?.*\)|[?\\]", "", x).strip() for x in ev.analyse.drapeaux)) + " »"
            # mobile.de : la note est déjà une relecture humaine (texte et photos) ; les annonces à refuser
            # vont dans mobilede_ecartees, donc ses mots (« huile », « voyants »…) ne cachent pas l'annonce.
            if ev.analyse and ev.analyse.drapeaux and l.source != "mobile.de" else "")
        d["abimee"] = bool(probleme)
        d["types_probleme"] = types_probleme(probleme)
        if ev.retenue:
            m = med_etr(ev, l)
            d["analyse"] = analyse_texte(ev, l, m)
            if getattr(l, "note_releve", ""):
                d["analyse"].insert(0, "Relevé mobile.de : " + l.note_releve)
            if cat.modeles[ev.modele_id].get("utilitaire"):
                d["utilitaire"] = True
                var = cat.variante_utilitaire(l)
                d["analyse"].insert(0, "Version 5 places (combi / ludospace) : comparée seulement aux versions passagers en France."
                                    if var == "passagers" else
                                    "Version fourgon (2-3 places) : comparée seulement aux fourgons en France.")
                if ev.estimation and ev.estimation.methode.startswith("formule leboncoin"):
                    d["analyse"].append("Prix de revente : formule tirée des annonces de particuliers sur leboncoin (année, "
                                        "kilométrage, version, puissance), moins 5 % de négociation."
                                        + (" Attention : les fourgons jaunes ex-La Poste s'y vendent beaucoup moins cher (4 450 à "
                                           "6 500 € en 2018-2020)." if ev.modele_id == "kangoo2" else ""))
                else:
                    d["analyse"].append("Utilitaire : tes acheteurs seront souvent des artisans, qui comparent avec le prix HT des "
                                        "garages. La revente est calculée sur cette base (prix pro France moins 15 %).")
                if l.vendeur == "pro" and "TTC" not in (l.texte or ""):
                    d["analyse"].append("Vendu par un pro : vérifie que le prix affiché est bien TTC. Beaucoup de pros "
                                        "allemands et néerlandais affichent les utilitaires hors TVA (+19 % ou +21 %).")
            if v and v[0] == "note":
                d["analyse"].insert(0, f"⚠️ Lu dans l'annonce : {v[1]}.")
                d["note"] = round(d["note"] - 0.5, 1)
            elif v and v[0] == "ok":
                d["analyse"].insert(0, "✅ Annonce relue : aucun défaut ni dégât signalé par le vendeur.")
            d["verifiee"] = bool(v)
            if probleme:
                libelle = " et ".join({"pro": "🏢 réservée aux pros / export", "endommagee": "🔧 endommagée"}[t]
                                      for t in d["types_probleme"])
                d["analyse"].insert(0, f"{libelle[0:2]}{libelle[2:3].upper()}{libelle[3:]} : {probleme}. Marge calculée "
                                       "comme si elle était saine : compte les réparations en plus, ou vérifie qu'un "
                                       "particulier peut l'acheter.")
                d["note"] = round(max(0, d["note"] - 3), 1)
            d["mediane_etranger"] = round(m) if m else None
            if ev.estimation and l.prix < SEUIL_PRIX_SUSPECT * ev.estimation.prix:
                d["alerte"] = "Prix anormalement bas pour ce modèle : vérifie qu'il ne s'agit pas d'un véhicule accidenté, d'une arnaque ou d'une vente export."
                d["note"] = round(d["note"] - 2, 1)
            tri = cfg.get("tri", {})
            h = (d.get("trajet") or {}).get("heures")
            # Adam (28/12) : une annonce en ligne depuis plus d'un mois est en général vendue. Date de mise en ligne
            # lue sur l'annonce ([EN_LIGNE=…]) ; à défaut, première fois vue par nos relevés (borne basse).
            m_el = re.search(r"\[EN_LIGNE=(\d{4}-\d{2}-\d{2})\]", l.texte or "")
            en_ligne = EN_LIGNE.get(d["id"]) or (m_el.group(1) if m_el else None) or d["premiere_vue"][:10]
            d["en_ligne_depuis"] = en_ligne
            age = (datetime.now(timezone.utc).date() - datetime.fromisoformat(en_ligne[:10]).date()).days
            if age > tri.get("age_max_jours", 9999):
                rejets["en ligne depuis plus d'un mois (sans doute vendue)"] = rejets.get("en ligne depuis plus d'un mois (sans doute vendue)", 0) + 1
            elif ev.modele_id in tri.get("modeles_retires", []):
                rejets["modèle retiré du suivi"] = rejets.get("modèle retiré du suivi", 0) + 1
            elif probleme and not tri.get("garder_pro_endommagees", True):
                rejets["abîmée, vendue ou réservée aux pros"] = rejets.get("abîmée, vendue ou réservée aux pros", 0) + 1
            elif (re.search(r"\b(3|drei)\s*-?\s*(portes|p|t[üu]r\w*|trg|deurs|drs|d)\b", f"{l.titre} {l.texte or ''}", re.I)
                  and d["marge"] < tri.get("marge_min_3_portes", 0)):
                rejets["3 portes"] = rejets.get("3 portes", 0) + 1
            elif (h and h > tri.get("trajet_max_heures", 99) and d["marge"] < tri.get("marge_exception_trajet", 0)
                  and "[LOIN_OK]" not in (l.texte or "")):   # [LOIN_OK] : vraie affaire gardée malgré la distance
                rejets[f"plus de {tri['trajet_max_heures']} h de route"] = rejets.get(f"plus de {tri['trajet_max_heures']} h de route", 0) + 1
            else:
                if d["id"] in DOUTES:
                    d["alerte"] = "Annonce douteuse : prix ou kilométrage à confirmer par téléphone avant tout déplacement."
                importables.append(d)
        else:
            r = ev.raisons_rejet[0].split(" :")[0].split(" <")[0] if ev.raisons_rejet else "?"
            r = "abîmée ou réservée aux pros (relue sur l'annonce)" if r.startswith("vérifiée") else r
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
        est = estimer(cat.cfg, autres, ident.modele_id, ident.modele, ident.moteur, l.annee, l.km,
                      variante=cat.variante_utilitaire(l), **OPTS_PRIX)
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
                 ville=getattr(l, "ville", ""), trajet=trajet_depuis_drancy(getattr(l, "ville", "")),
                 photo=l.photo or PHOTOS.get((getattr(l, "ville", ""), l.prix)), source=l.source, url=l.url or lien_recherche(ident.modele_id, l),
                 finition=cat.finition(ident.modele, l), revente_niveau=cat.revente(ident.modele, l)[0],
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

    _PREMIERE_VUE_FICHIER.write_text(json.dumps(PREMIERE_VUE, indent=0), encoding="utf-8")
    out = {
        "date": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "methode": [
            f"{n_releve} annonces relevées sur AutoScout24 en Allemagne, Belgique et Pays-Bas le {RELEVE_ETRANGER} "
            f"(compactes et berlines, plus les utilitaires légers), et {len(fra)} en France (AutoScout24.fr, La Centrale), "
            f"relevé France du {RELEVE_FRANCE}.",
            "Relevé refait par Claude tous les jours vers 12 h et 18 h : nouvelles recherches AutoScout24, puis chaque nouvelle "
            "annonce rentable est relue une par une (dégâts, voyants, vente réservée aux pros, prix hors TVA). "
            "Le marché français est relevé à nouveau chaque lundi matin.",
            "Modèles suivis : Polo 5, Clio 4 et 5 (et Clio 3 en Belgique seulement), Mégane 4, Golf 6 et 7, Classe A, Série 1, "
            "Audi A1 et A3, Peugeot 208, Octavia 3, Yaris et Auris hybrides, et les utilitaires Kangoo, Berlingo, Partner, "
            "Citan, Vito, Renault Trafic et Opel Vivaro (onglet Utilitaires).",
            "Utilitaires : l'acheteur est souvent un artisan qui récupère la TVA chez un garage, donc le prix de revente est "
            "calculé sur le prix des pros en France moins 15 % (au lieu de 8 % pour une voiture). Pas de malus sur un utilitaire.",
            "mobile.de et leboncoin interdisent la lecture automatique de leurs pages : ils arrivent dans l'étude "
            "seulement par tes alertes email. Marktplaats et 2dehands, relevés le 20 décembre, n'avaient aucune annonce rentable.",
            "Filtres : modèles et moteurs fiables de la liste, moins de 170 000 km, prix d'achat sous 10 000 € "
            "(8 000 € pour Polo et Clio), aucune mention suspecte (accident, moteur HS, export…). Breaks (Variant, Estate, Grandtour, SW, Combi, ST), "
            "Golf Plus et Sportsvan, et versions société sont exclus. Comme le titre ne dit pas toujours "
            "qu'il s'agit d'un break, chaque recherche a aussi été refaite avec le filtre carrosserie « break » d'AutoScout24 "
            "pour écarter ces annonces une par une. Les breaks sont aussi retirés des prix France de comparaison.",
            "Trajet : estimation rapide depuis Drancy (distance à vol d'oiseau × 1,25, 90 km/h de moyenne, pause comprise "
            "au-delà de 400 km). Compte environ 30 min de plus aux heures de pointe.",
            "Revente : chaque modèle est noté facile, correcte ou lente selon la demande en France. Pour une revente "
            "correcte ou lente, 3 % ou 7 % de plus sont retirés du prix de revente, car un modèle qui se vend mal se "
            "vend sous le prix affiché dans les annonces.",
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
