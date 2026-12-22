"""Outils du relevé du marché fait par Claude deux fois par jour (voir RELEVE.md).

    python -m autoimport.releve urls            # les recherches AutoScout24 à ouvrir
    python -m autoimport.releve assembler DIR   # DIR/*.txt -> data/etude/etranger.csv
    python -m autoimport.releve a_verifier      # annonces rentables pas encore relues une par une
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
BASE = "https://www.autoscout24.fr/lst/{}?atype=C&cy=D%2CNL%2CB&kmto=170000&body=1%2C6&sort=price&desc=0"

# (chemin, filtres en plus, nombre de pages)
RECHERCHES = [
    ("bmw/1er-(alle)", "fregfrom=2015&pricefrom=3500&priceto=10000", 4),
    ("volkswagen/golf", "fregfrom=2013&pricefrom=4500&priceto=10000", 3),
    ("volkswagen/polo", "fregfrom=2012&pricefrom=3000&priceto=8000", 2),
    ("volkswagen/polo", "fregfrom=2014&pricefrom=4500&priceto=8000&fuel=D", 1),
    ("renault/clio", "fregfrom=2013&pricefrom=2500&priceto=8000", 1),
    ("renault/clio", "fregfrom=2013&pricefrom=3500&priceto=8000&fuel=D", 1),
    ("mercedes-benz/a-180", "fregfrom=2013&pricefrom=5500&priceto=10000", 1),
    ("audi/a3", "fregfrom=2013&pricefrom=4500&priceto=10000", 1),
    ("seat/leon", "fregfrom=2013&pricefrom=4000&priceto=10000", 1),
    ("skoda/octavia", "fregfrom=2013&pricefrom=4000&priceto=10000", 1),
    ("toyota/yaris", "fregfrom=2014&pricefrom=6000&priceto=10000&fuel=2", 1),
    ("toyota/auris", "fregfrom=2013&pricefrom=6000&priceto=10000&fuel=2", 1),
]

CONSIGNE_LISTE = ('Output one line per listing, semicolon-separated, no header, no code fence, no other text: '
                  'title;price digits;MM/YYYY;km digits;kW digits;fuel;gearbox (auto/manuelle/?);city;country (D/NL/B);'
                  'pro/particulier;IMG where IMG is only the part of the first image URL between "listing-images/" and ".jpg"')
CONSIGNE_ANNONCE = ("One line: DAMAGED=yes/no (vehicle marked damaged/endommagé/accidenté/non roulant, or description mentions "
                    "defect, engine/gearbox/timing chain/clutch problem, warning lights, emergency mode, export/trade only); "
                    "short evidence quote.")


def urls() -> list[str]:
    out = []
    for chemin, filtres, pages in RECHERCHES:
        for p in range(1, pages + 1):
            out.append(BASE.format(chemin) + "&" + filtres + (f"&page={p}" if p > 1 else ""))
    return out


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
    from datetime import datetime
    from zoneinfo import ZoneInfo
    mois = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()
    n = datetime.now(ZoneInfo("Europe/Paris"))
    (ETUDE / "releve.json").write_text(json.dumps({"etranger": f"{n.day} {mois[n.month - 1]} {n.year} à {n.hour} h"},
                                                  ensure_ascii=False), encoding="utf-8")
    return len(lignes)


def a_verifier() -> list[str]:
    verifs = {l.split(";")[0] for l in (ETUDE / "verif_annonces.csv").read_text(encoding="utf-8").splitlines()
              if l and not l.startswith("#")}
    e = json.loads((RACINE / "docs" / "etude.json").read_text(encoding="utf-8"))
    return [d["url"] for d in e["importables"] if d.get("lien_direct") and not d.get("abimee") and d.get("id") not in verifs]


def villes_manquantes() -> list[str]:
    connues = json.loads((ETUDE / "villes.json").read_text(encoding="utf-8"))
    with open(ETUDE / "etranger.csv", encoding="utf-8") as f:
        return sorted({r[7] for r in csv.reader(f, delimiter=";") if len(r) > 7 and r[7] not in connues})


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "urls":
        print("\n".join(urls()))
    elif cmd == "assembler":
        print(assembler(Path(sys.argv[2])), "annonces")
        print("villes sans coordonnées :", villes_manquantes())
    elif cmd == "a_verifier":
        print("\n".join(a_verifier()))
    else:
        print(__doc__)
