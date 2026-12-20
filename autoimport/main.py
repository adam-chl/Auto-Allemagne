"""Un passage : lit les nouveaux emails d'alerte, évalue les annonces, envoie les bonnes sur Telegram,
met à jour la base de prix France et le site.

    python -m autoimport.main                 # lit la boîte mail (variables IMAP_*)
    python -m autoimport.main --eml a.eml …   # teste sur des emails enregistrés, sans rien envoyer
"""
from __future__ import annotations

import argparse
import email
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import yaml

from . import telegram
from .catalog import Catalogue
from .emails import annonces_depuis_message, lire_boite
from .listing import Listing
from .pricing import BasePrixFR
from .scoring import evaluer

RACINE = Path(__file__).resolve().parent.parent
DATA = RACINE / "data"
SITE = RACINE / "docs"
MAX_ANNONCES_SITE = 3000


def charger_json(p: Path, defaut):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else defaut


def traiter(messages, cfg: dict, envoyer: bool = True) -> dict:
    cat = Catalogue()
    base = BasePrixFR(DATA / "prix_fr.csv")
    vus: list[str] = charger_json(DATA / "vus.json", [])
    vus_set = set(vus)
    retenues: list[dict] = charger_json(DATA / "annonces.json", [])
    stats = {"emails": 0, "annonces": 0, "fr_ajoutees": 0, "evaluees": 0, "retenues": 0, "rejets": {}}
    nouvelles = []

    for msg in messages:
        stats["emails"] += 1
        recu = datetime.now(timezone.utc).isoformat(timespec="minutes")
        source, annonces = annonces_depuis_message(msg, recu)
        stats["annonces"] += len(annonces)
        for l in annonces:
            if l.cle in vus_set:
                continue
            vus_set.add(l.cle)
            vus.append(l.cle)
            if l.pays == "FR":
                if alimenter_base(l, cat, base):
                    stats["fr_ajoutees"] += 1
                continue
            ev = evaluer(l, cat, cfg, base)
            stats["evaluees"] += 1
            if ev.retenue:
                nouvelles.append(ev.to_dict())
            else:
                r = ev.raisons_rejet[0].split(" :")[0] if ev.raisons_rejet else "?"
                stats["rejets"][r] = stats["rejets"].get(r, 0) + 1

    nouvelles.sort(key=lambda d: (-d["note"], -d["marge"]))
    stats["retenues"] = len(nouvelles)
    if envoyer and cfg["alertes"].get("telegram"):
        for d in nouvelles[: cfg["alertes"]["max_par_passage"]]:
            telegram.envoyer(telegram.formater(d))

    retenues = (nouvelles + retenues)[:MAX_ANNONCES_SITE]
    (DATA / "annonces.json").write_text(json.dumps(retenues, ensure_ascii=False, indent=1), encoding="utf-8")
    (DATA / "vus.json").write_text(json.dumps(vus[-50000:]), encoding="utf-8")
    base.sauver()
    publier_site(retenues, base)
    return stats


def alimenter_base(l: Listing, cat: Catalogue, base: BasePrixFR) -> bool:
    ident = cat.identifier(l)
    if not ident or not ident.moteur or not (l.prix and l.annee and l.km):
        return False
    if cat.analyser_texte(l).drapeaux:
        return False
    base.ajouter(ident.modele_id, ident.moteur["id"], l.annee, l.km, l.prix, l.source, l.url)
    return True


def publier_site(retenues: list[dict], base: BasePrixFR):
    SITE.mkdir(exist_ok=True)
    meta = {"maj": datetime.now(timezone.utc).isoformat(timespec="minutes"), "prix_fr": len(base.lignes)}
    (SITE / "annonces.json").write_text(json.dumps({"meta": meta, "annonces": retenues}, ensure_ascii=False),
                                        encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--eml", nargs="*", help="fichiers .eml à traiter (mode test, rien n'est envoyé)")
    ap.add_argument("--envoyer", action="store_true", help="avec --eml, envoie quand même sur Telegram")
    args = ap.parse_args()
    cfg = yaml.safe_load((RACINE / "config.yaml").read_text(encoding="utf-8"))
    if args.eml:
        msgs = [email.message_from_bytes(Path(p).read_bytes()) for p in args.eml]
        stats = traiter(msgs, cfg, envoyer=args.envoyer)
    else:
        if not os.environ.get("IMAP_USER") or not os.environ.get("IMAP_PASSWORD"):
            print("IMAP_USER / IMAP_PASSWORD non configurés : rien à lire pour l'instant (voir README).")
            return
        msgs = lire_boite(os.environ.get("IMAP_HOST", "imap.gmail.com"), os.environ["IMAP_USER"],
                          os.environ["IMAP_PASSWORD"])
        stats = traiter(msgs, cfg)
    print(json.dumps(stats, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
