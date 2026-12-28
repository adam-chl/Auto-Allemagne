"""Outils du relevé du marché fait par Claude deux fois par jour (voir RELEVE.md).

    python -m autoimport.releve urls            # les recherches AutoScout24 à ouvrir
    python -m autoimport.releve assembler DIR   # DIR/*.txt -> data/etude/etranger.csv
    python -m autoimport.releve a_verifier      # annonces rentables pas encore relues une par une
    python -m autoimport.releve urls_france     # les recherches du marché français (AutoScout24.fr)
    python -m autoimport.releve assembler_france DIR   # DIR/*.txt -> data/etude/france.csv
"""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
ETUDE = RACINE / "data" / "etude"
PHOTO = "https://prod.pictures.autoscout24.net/listing-images/{}.jpg/250x188.webp"
BASE = "https://www.autoscout24.fr/lst/{}?atype=C&cy=D%2CNL%2CB&kmto=170000&sort=price&desc=0"
BASE_FR = "https://www.autoscout24.fr/lst/{}?atype=C&cy=F&kmto=190000"
VOITURE = "body=1%2C6&"   # compactes et berlines : pas de break
BENL = "https://www.autoscout24.fr/lst/{}?atype=C&cy=B%2CNL&kmto=170000&sort=price&desc=0&body=1%2C6&"
# Clio 4 et Polo 5 en Belgique et aux Pays-Bas : noyées dans la recherche commune aux trois pays
CLIO_POLO_BENL = [BENL.format("renault/clio") + "fregfrom=2013&fregto=2019&pricefrom=2500&priceto=8000",
                  BENL.format("renault/clio") + "fregfrom=2013&fregto=2019&pricefrom=2500&priceto=8000&page=2",
                  BENL.format("volkswagen/polo") + "fregfrom=2010&fregto=2017&pricefrom=2500&priceto=8000",
                  BENL.format("volkswagen/polo") + "fregfrom=2010&fregto=2017&pricefrom=2500&priceto=8000&page=2"]
CLIO3_BE = "https://www.autoscout24.fr/lst/renault/clio?atype=C&cy=B&kmto=170000&sort=price&desc=0"

# (chemin, filtres en plus, nombre de pages)
RECHERCHES = [
    ("bmw/1er-(alle)", VOITURE + "fregfrom=2015&pricefrom=3500&priceto=10000", 4),
    ("volkswagen/golf", VOITURE + "fregfrom=2013&pricefrom=4500&priceto=10000", 3),
    ("volkswagen/polo", VOITURE + "fregfrom=2012&pricefrom=3000&priceto=8000", 2),
    ("volkswagen/polo", VOITURE + "fregfrom=2014&pricefrom=4500&priceto=8000&fuel=D", 1),
    ("renault/clio", VOITURE + "fregfrom=2013&pricefrom=2500&priceto=8000", 1),
    ("renault/clio", VOITURE + "fregfrom=2013&pricefrom=3500&priceto=8000&fuel=D", 1),
    # Clio 5 et Mégane 4 (ajoutées le 28/12 à la demande d'Adam)
    ("renault/clio", VOITURE + "fregfrom=2019&pricefrom=5500&priceto=10000", 2),
    ("renault/megane", VOITURE + "fregfrom=2016&pricefrom=4500&priceto=10000", 2),
    ("mercedes-benz/a-180", VOITURE + "fregfrom=2013&pricefrom=5500&priceto=10000", 1),
    ("audi/a3", VOITURE + "fregfrom=2013&pricefrom=4500&priceto=10000", 1),
    # retiré du suivi le 27/12 :     ("seat/leon", VOITURE + "fregfrom=2013&pricefrom=4000&priceto=10000", 1),
    ("skoda/octavia", VOITURE + "fregfrom=2013&pricefrom=4000&priceto=10000", 1),
    ("toyota/yaris", VOITURE + "fregfrom=2014&pricefrom=6000&priceto=10000&fuel=2", 1),
    ("toyota/auris", VOITURE + "fregfrom=2013&pricefrom=6000&priceto=10000&fuel=2", 1),
    # ajoutés le 26/12 : Audi A1 et 208 partout, Clio 3 en Belgique seulement (voir CLIO3_BE), utilitaires
    ("audi/a1", VOITURE + "fregfrom=2011&pricefrom=4000&priceto=10000", 2),
    ("peugeot/208", VOITURE + "fregfrom=2013&pricefrom=3000&priceto=8000", 2),
    # utilitaires : tranches de prix pour ne pas s'arrêter aux moins chers (Kangoo : plus de 380 annonces)
    # Kangoo : tranches étroites, sinon le relevé s'arrête avant la fin (56 annonces manquées le 28/12)
    ("renault/kangoo", "fregfrom=2010&pricefrom=2000&priceto=4000", 3),
    ("renault/kangoo", "fregfrom=2010&pricefrom=4000&priceto=5500", 3),
    ("renault/kangoo", "fregfrom=2010&pricefrom=5500&priceto=7000", 3),
    ("renault/kangoo", "fregfrom=2010&pricefrom=7000&priceto=10000", 3),
    ("citroen/berlingo", "fregfrom=2011&pricefrom=3500&priceto=6000", 1),
    ("citroen/berlingo", "fregfrom=2011&pricefrom=6000&priceto=10000", 1),
    ("peugeot/partner", "fregfrom=2011&pricefrom=3500&priceto=6000", 1),
    ("peugeot/partner", "fregfrom=2011&pricefrom=6000&priceto=10000", 1),
    # retiré du suivi le 27/12 :     ("volkswagen/caddy", "fregfrom=2011&pricefrom=4000&priceto=6500", 2),
    # retiré du suivi le 27/12 :     ("volkswagen/caddy", "fregfrom=2011&pricefrom=6500&priceto=10000", 2),
    ("mercedes-benz/citan", "fregfrom=2013&pricefrom=4000&priceto=10000", 2),
    ("mercedes-benz/vito", "fregfrom=2010&pricefrom=4500&priceto=7500", 2),
    ("mercedes-benz/vito", "fregfrom=2010&pricefrom=7500&priceto=10000", 2),
    ("renault/trafic", "fregfrom=2010&pricefrom=4500&priceto=7500", 1),
    ("renault/trafic", "fregfrom=2010&pricefrom=7500&priceto=10000", 1),
    ("opel/vivaro", "fregfrom=2010&fregto=2019&pricefrom=4500&priceto=10000", 2),
]
RECHERCHES_URL = [CLIO3_BE + "&" + VOITURE + "fregfrom=2009&fregto=2013&pricefrom=1500&priceto=5000"] + CLIO_POLO_BENL

# Marché français : tri par défaut d'AutoScout24 (mélange de prix), pour avoir un vrai prix moyen et pas
# seulement les moins chères. (chemin, filtres, pages)
RECHERCHES_FR = [
    ("volkswagen/polo", VOITURE + "fregfrom=2010&fregto=2017&pricefrom=3000&priceto=14000", 2),
    ("renault/clio", VOITURE + "fregfrom=2012&fregto=2019&pricefrom=3000&priceto=14000", 2),
    ("renault/clio", VOITURE + "fregfrom=2019&fregto=2022&pricefrom=7000&priceto=17000", 2),
    ("renault/megane", VOITURE + "fregfrom=2016&fregto=2021&pricefrom=6000&priceto=18000", 2),
    ("renault/clio", VOITURE + "fregfrom=2009&fregto=2013&pricefrom=1500&priceto=8000", 1),
    ("volkswagen/golf", VOITURE + "fregfrom=2009&fregto=2013&pricefrom=3000&priceto=12000", 1),
    ("volkswagen/golf", VOITURE + "fregfrom=2013&fregto=2020&pricefrom=5000&priceto=20000", 3),
    ("mercedes-benz/a-klasse-(alle)", VOITURE + "fregfrom=2013&fregto=2018&pricefrom=6000&priceto=20000", 2),
    ("bmw/1er-(alle)", VOITURE + "fregfrom=2015&fregto=2019&pricefrom=6000&priceto=22000", 2),
    ("audi/a3", VOITURE + "fregfrom=2013&fregto=2020&pricefrom=6000&priceto=22000", 2),
    # retiré du suivi le 27/12 :     ("seat/leon", VOITURE + "fregfrom=2013&fregto=2020&pricefrom=5000&priceto=18000", 1),
    ("skoda/octavia", VOITURE + "fregfrom=2013&fregto=2020&pricefrom=5000&priceto=18000", 1),
    ("toyota/yaris", VOITURE + "fregfrom=2013&fregto=2020&pricefrom=6000&priceto=18000&fuel=2", 1),
    ("toyota/auris", VOITURE + "fregfrom=2013&fregto=2019&pricefrom=6000&priceto=18000&fuel=2", 1),
    ("audi/a1", VOITURE + "fregfrom=2011&fregto=2018&pricefrom=5000&priceto=18000", 2),
    ("peugeot/208", VOITURE + "fregfrom=2013&fregto=2019&pricefrom=3500&priceto=14000", 2),
    ("renault/kangoo", "fregfrom=2011&fregto=2021&pricefrom=3500&priceto=9000", 3),
    ("renault/kangoo", "fregfrom=2011&fregto=2021&pricefrom=9000&priceto=16000", 2),
    ("citroen/berlingo", "fregfrom=2011&fregto=2018&pricefrom=3500&priceto=16000", 1),
    ("peugeot/partner", "fregfrom=2011&fregto=2018&pricefrom=3500&priceto=16000", 1),
    # retiré du suivi le 27/12 :     ("volkswagen/caddy", "fregfrom=2011&fregto=2020&pricefrom=4000&priceto=18000", 1),
    ("mercedes-benz/citan", "fregfrom=2013&fregto=2021&pricefrom=4000&priceto=16000", 1),
    ("mercedes-benz/vito", "fregfrom=2010&fregto=2020&pricefrom=5000&priceto=13000", 1),
    ("mercedes-benz/vito", "fregfrom=2010&fregto=2020&pricefrom=13000&priceto=22000", 2),
    ("renault/trafic", "fregfrom=2010&fregto=2020&pricefrom=5000&priceto=22000", 1),
    ("opel/vivaro", "fregfrom=2010&fregto=2019&pricefrom=5000&priceto=20000", 1),
]
CONSIGNE_FRANCE = ('Output one line per listing, semicolon-separated, no header, no code fence, no other text: '
                   'title;price digits;MM/YYYY;km digits;kW digits;fuel;gearbox (auto/manuelle/?);city;pro/particulier')

CONSIGNE_LISTE = ('Output one line per listing, semicolon-separated, no header, no code fence, no other text: '
                  'title;price digits;MM/YYYY;km digits;kW digits;fuel;gearbox (auto/manuelle/?);city;country (D/NL/B);'
                  'pro/particulier;IMG where IMG is only the part of the first image URL between "listing-images/" and ".jpg"')
CONSIGNE_ANNONCE = ("One line: DAMAGED=yes/no (vehicle marked damaged/endommagé/accidenté/non roulant, or description mentions "
                    "defect, engine/gearbox/timing chain/clutch problem, warning lights, emergency mode, export/trade only); "
                    "short evidence quote. Then SELLER=dealer name. Then VAT=incl/excl: excl if the displayed price is net of VAT (netto, zzgl. MwSt., "
                    "excl. BTW, HTVA, hors TVA), and then the price including VAT. Then ONLINE=date the ad was published (YYYY-MM-DD) if the page shows it, else ONLINE=?.")


def urls(recherches=RECHERCHES, base=BASE, en_plus=RECHERCHES_URL) -> list[str]:
    out = []
    for chemin, filtres, pages in recherches:
        for p in range(1, pages + 1):
            out.append(base.format(chemin) + "&" + filtres + (f"&page={p}" if p > 1 else ""))
    return out + list(en_plus)


def noter_date(cle: str) -> None:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    mois = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()
    n = datetime.now(ZoneInfo("Europe/Paris"))
    f = ETUDE / "releve.json"
    d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    d[cle] = f"{n.day} {mois[n.month - 1]} {n.year} à {n.hour} h"
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


def assembler_france(dossier: Path) -> int:
    lignes, vus = [], set()
    for f in sorted(dossier.glob("*.txt")):
        for ligne in f.read_text(encoding="utf-8").splitlines():
            c = [x.strip() for x in ligne.split(";")]
            if len(c) < 9 or not c[1].isdigit() or not 1000 <= int(c[1]) <= 60000:
                continue
            c[0] = c[0].replace("|", " ")
            c[5] = "Hybride" if re.search(r"lectri|hybr", c[5], re.I) else c[5]
            c[8] = c[8].lower()
            cle = (c[0], c[1], c[3], c[7])
            if cle in vus:
                continue
            vus.add(cle)
            lignes.append(";".join(c[:9]))
    (ETUDE / "france.csv").write_text("\n".join(lignes) + "\n", encoding="utf-8")
    noter_date("france")
    return len(lignes)


def assembler(dossier: Path) -> int:
    lignes, vus = [], set()
    for f in sorted(dossier.glob("*.txt")):
        for ligne in f.read_text(encoding="utf-8").splitlines():
            c = [x.strip() for x in ligne.split(";")]
            if len(c) < 11 or not c[1].isdigit():
                continue
            c[0] = c[0].replace("|", " ")
            c[5] = "Hybride" if re.search(r"lectri|hybr", c[5], re.I) else c[5]
            c[7] = re.sub(r",\s*(Stadt|Freie.*|Landeshauptstadt|GKSt|Universitätsstadt|St)$", "", c[7]).strip()
            c[8] = {"DE": "D", "BE": "B"}.get(c[8].upper(), c[8].upper())
            c[9] = c[9].lower()
            img = c[10]
            c[10] = PHOTO.format(img) if re.match(r"[0-9a-f]{8}-", img) else ""
            cle = img[:36] if c[10] else (c[0], c[1], c[7])
            if cle in vus:
                continue
            vus.add(cle)
            lignes.append(";".join(c[:11]))
    (ETUDE / "etranger.csv").write_text("\n".join(lignes) + "\n", encoding="utf-8")
    noter_date("etranger")
    return len(lignes)


def a_verifier() -> list[str]:
    verifs = {l.split(";")[0] for l in (ETUDE / "verif_annonces.csv").read_text(encoding="utf-8").splitlines()
              if l and not l.startswith("#")}
    e = json.loads((RACINE / "docs" / "etude.json").read_text(encoding="utf-8"))
    return [d["url"] for d in e["importables"] if d.get("lien_direct") and not d.get("abimee") and d.get("id") not in verifs]


CADRES = {"D": (47.2, 55.1, 5.8, 15.1), "NL": (50.7, 53.6, 3.3, 7.3), "B": (49.4, 51.6, 2.5, 6.5)}
PAYS_LONG = {"D": "DE", "NL": "NL", "B": "BE"}


def villes_manquantes() -> list[str]:
    """Villes sans coordonnées, ou dont les coordonnées tombent hors du pays de l'annonce (homonyme dans un
    autre pays) : il faut alors ajouter « Ville|BE » (ou |DE, |NL) dans villes.json."""
    connues = json.loads((ETUDE / "villes.json").read_text(encoding="utf-8"))
    out = set()
    with open(ETUDE / "etranger.csv", encoding="utf-8") as f:
        for r in csv.reader(f, delimiter=";"):
            if len(r) <= 8:
                continue
            c = connues.get(f"{r[7]}|{PAYS_LONG.get(r[8], r[8])}") or connues.get(r[7])
            a, b, g, d = CADRES.get(r[8], (-90, 90, -180, 180))
            if not c:
                out.add(r[7])
            elif not (a <= c[0] <= b and g <= c[1] <= d):
                out.add(f"{r[7]}|{PAYS_LONG.get(r[8], r[8])} (coordonnées hors du pays)")
    return sorted(out)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "urls":
        print("\n".join(urls()))
    elif cmd == "assembler":
        print(assembler(Path(sys.argv[2])), "annonces")
        print("villes sans coordonnées :", villes_manquantes())
    elif cmd == "urls_france":
        print("\n".join(urls(RECHERCHES_FR, BASE_FR, [])))
    elif cmd == "assembler_france":
        print(assembler_france(Path(sys.argv[2])), "annonces France")
    elif cmd == "a_verifier":
        print("\n".join(a_verifier()))
    else:
        print(__doc__)
