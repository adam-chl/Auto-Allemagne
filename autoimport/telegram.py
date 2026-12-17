"""Envoi des alertes sur Telegram (bot créé avec @BotFather)."""
from __future__ import annotations

import html
import os

import requests

DRAPEAUX = {"DE": "🇩🇪", "NL": "🇳🇱", "BE": "🇧🇪", "FR": "🇫🇷"}


def _e(s) -> str:
    return html.escape(str(s))


def formater(d: dict) -> str:
    km = f"{d['km']:,}".replace(",", " ") if d.get("km") else "?"
    lignes = [
        f"{DRAPEAUX.get(d['pays'], '')} <b>{_e(d['modele'])} · {_e(d['moteur'])}</b>",
        " · ".join(x for x in [str(d.get('annee') or '?'), f"{km} km", _e(d.get('boite') or ''), _e(d.get('vendeur') or '')] if x),
        "",
        f"💶 Prix : <b>{d['prix']:,} €</b>".replace(",", " "),
        f"🇫🇷 Revente estimée : {d['revente']:,} € <i>({_e(d['methode_prix'])})</i>".replace(",", " "),
        f"🧾 Frais : {d['frais_total']:,} €".replace(",", " "),
        f"✅ <b>Marge nette : {d['marge']:,} €</b> · note {d['note']}/10".replace(",", " "),
    ]
    if d.get("options"):
        lignes.append("⚙️ " + _e(", ".join(d["options"])))
    if d.get("positifs"):
        lignes.append("👍 " + _e(", ".join(d["positifs"])))
    if d.get("verdict_moteur") == "prudence" and d.get("note_moteur"):
        lignes.append("⚠️ " + _e(d["note_moteur"]))
    elif d.get("note_moteur"):
        lignes.append("🔧 " + _e(d["note_moteur"]))
    detail = " · ".join(f"{_e(k)} {v}" for k, v in d["frais"].items())
    lignes += ["", f"<i>{detail}</i>"]
    if d.get("url"):
        lignes.append(f'🔗 <a href="{_e(d["url"])}">Voir l\'annonce ({_e(d["source"])})</a>')
    return "\n".join(lignes)


def envoyer(texte: str, token: str | None = None, chat_id: str | None = None) -> bool:
    token = token or os.environ.get("TELEGRAM_TOKEN")
    chat_id = chat_id or os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("[telegram] TELEGRAM_TOKEN ou TELEGRAM_CHAT_ID manquant, message non envoyé")
        return False
    r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=20, json={
        "chat_id": chat_id, "text": texte, "parse_mode": "HTML", "disable_web_page_preview": False,
    })
    if not r.ok:
        print(f"[telegram] erreur {r.status_code}: {r.text[:200]}")
    return r.ok
