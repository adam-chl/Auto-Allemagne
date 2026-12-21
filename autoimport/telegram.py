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
        f"{DRAPEAUX.get(d['pays'], '')} <b>{_e(d['modele'])} · {_e(d['moteur'])}</b>"
        + (f" · {_e(d['finition'])}" if d.get("finition") else ""),
        " · ".join(x for x in [str(d.get('annee') or '?'), f"{km} km", _e(d.get('boite') or ''), _e(d.get('vendeur') or '')] if x),
        "",
        f"💶 Prix : <b>{d['prix']:,} €</b>".replace(",", " "),
        f"🇫🇷 Revente estimée : {d['revente']:,} € <i>({_e(d['methode_prix'])})</i>".replace(",", " "),
        f"🧾 Frais : {d['frais_total']:,} €".replace(",", " "),
        f"✅ <b>Marge nette : {d['marge']:,} €</b> · note {d['note']}/10".replace(",", " "),
    ]
    if d.get("revente_niveau"):
        lignes.append({"facile": "🟢", "correcte": "🟡", "lente": "🔴"}[d["revente_niveau"]] + " Revente " + _e(d["revente_niveau"]))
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


def formater_analyse(d: dict) -> str:
    """Réponse à une annonce envoyée à la main : le détail complet, même si elle est rejetée."""
    if d.get("retenue"):
        return "🔎 <b>Annonce analysée : rentable</b>\n\n" + formater(d)
    lignes = ["🔎 <b>Annonce analysée : pas retenue</b>"]
    if d.get("modele"):
        lignes.append(f"{_e(d['modele'])} · {_e(d.get('moteur') or 'moteur non reconnu')}")
    lu = [f"prix {d['prix']} €" if d.get("prix") else "prix ?",
          f"{d['annee']}" if d.get("annee") else "année ?",
          f"{d['km']} km" if d.get("km") else "km ?",
          f"{d['kw']} kW" if d.get("kw") else "puissance ?",
          d.get("carburant") or "carburant ?"]
    lignes.append("Lu : " + " · ".join(lu))
    lignes.append("❌ " + _e(" ; ".join(d.get("raisons_rejet") or [])))
    if d.get("frais_total"):
        lignes.append(f"Revente estimée {d['revente']} € · frais {d['frais_total']} € · marge {d['marge']} €")
    if any(x.endswith("?") for x in lu):
        lignes.append("\n<i>Astuce : colle le texte complet de l'annonce (titre, prix, année, km, puissance, carburant).</i>")
    return "\n".join(lignes)


def lire_messages(offset: int, token: str | None = None, chat_id: str | None = None) -> tuple[list[str], int]:
    """Messages texte envoyés au bot par Adam depuis le dernier passage. Renvoie (textes, nouvel offset)."""
    token = token or os.environ.get("TELEGRAM_TOKEN")
    chat_id = str(chat_id or os.environ.get("TELEGRAM_CHAT_ID") or "")
    if not token or not chat_id:
        return [], offset
    r = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=20,
                     params={"offset": offset + 1 if offset else None, "timeout": 0})
    if not r.ok:
        print(f"[telegram] getUpdates {r.status_code}: {r.text[:200]}")
        return [], offset
    textes = []
    for u in r.json().get("result", []):
        offset = max(offset, u["update_id"])
        m = u.get("message") or {}
        if str((m.get("chat") or {}).get("id")) != chat_id:
            continue  # on ignore toute autre personne qui écrirait au bot
        t = m.get("text") or m.get("caption") or ""
        if t and not t.startswith("/"):
            textes.append(t)
    return textes, offset


def nom_bot(token: str | None = None) -> str:
    """Nom public du bot (@…), pour que le site ouvre la bonne conversation."""
    token = token or os.environ.get("TELEGRAM_TOKEN")
    if not token:
        return ""
    try:
        r = requests.get(f"https://api.telegram.org/bot{token}/getMe", timeout=20)
        return r.json().get("result", {}).get("username", "") if r.ok else ""
    except requests.RequestException:
        return ""
