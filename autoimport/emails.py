"""Lecture des emails d'alerte (mobile.de, AutoScout24, leboncoin, La Centrale, Marktplaats…)
et découpage en annonces.

Les formats d'email changent sans prévenir, donc le découpage est générique : on cherche dans le
HTML les plus petits blocs qui contiennent à la fois un lien, un prix et un kilométrage.
"""
from __future__ import annotations

import email
import imaplib
import re
from email.header import decode_header, make_header
from email.message import Message
from email.utils import parseaddr

from bs4 import BeautifulSoup

from .listing import Listing, completer, extraire_prix, extraire_km

SOURCES = [
    # (motif sur l'expéditeur ou le contenu, nom, pays)
    (r"mobile\.de", "mobile.de", "DE"),
    (r"autoscout24\.de", "autoscout24.de", "DE"),
    (r"autoscout24\.nl", "autoscout24.nl", "NL"),
    (r"autoscout24\.be", "autoscout24.be", "BE"),
    (r"autoscout24\.fr", "autoscout24.fr", "FR"),
    (r"autoscout24\.(com|eu|at|it|es|lu)", "autoscout24", "DE"),
    (r"marktplaats\.nl", "marktplaats.nl", "NL"),
    (r"2dehands\.be|2ememain\.be", "2dehands.be", "BE"),
    (r"gaspedaal\.nl", "gaspedaal.nl", "NL"),
    (r"autotrack\.nl", "autotrack.nl", "NL"),
    (r"leboncoin\.fr", "leboncoin", "FR"),
    (r"lacentrale\.fr", "lacentrale", "FR"),
    (r"paruvendu\.fr", "paruvendu", "FR"),
]

_LIEN_IGNORE = re.compile(r"unsubscribe|abmelden|desinscri|désinscri|afmelden|privacy|datenschutz|impressum|"
                          r"settings|einstellungen|preferences|mailto:|app\.apple|play\.google|facebook|instagram|"
                          r"twitter|youtube|tiktok|help|hilfe|aide", re.I)

# Indice de pays dans le texte d'une annonce (code postal), prioritaire sur le domaine.
_PAYS_TEXTE = [(r"\b(?:D|DE)[-\s]\d{5}\b", "DE"), (r"\bNL[-\s]?\d{4}\s?[A-Z]{2}\b", "NL"), (r"\b(?:B|BE)[-\s]\d{4}\b", "BE")]


def detecter_source(expediteur: str, contenu: str) -> tuple[str, str] | None:
    for motif, nom, pays in SOURCES:
        if re.search(motif, expediteur, re.I):
            return nom, pays
    for motif, nom, pays in SOURCES:
        if re.search(motif, contenu[:20000], re.I):
            return nom, pays
    return None


def _texte(el) -> str:
    return re.sub(r"[ \t]+", " ", el.get_text("\n", strip=True))


_IMG_IGNORE = re.compile(r"logo|icon|pixel|spacer|track|badge|banner|avatar|\.gif|app-?store|google-?play|facebook|instagram|twitter|youtube", re.I)


def _photo(bloc) -> str:
    """Première vraie photo du bloc (pas un logo ni un pixel de suivi)."""
    for img in bloc.find_all("img", src=True):
        src = img["src"]
        if not src.startswith("https://") or _IMG_IGNORE.search(src):
            continue
        try:
            if int(img.get("width", 999)) < 80 or int(img.get("height", 999)) < 60:
                continue
        except ValueError:
            pass
        return src
    return ""


def decouper_html(html: str, source: str, pays: str) -> list[Listing]:
    soup = BeautifulSoup(html, "html.parser")
    for s in soup(["style", "script", "head"]):
        s.decompose()

    blocs = []
    for a in soup.find_all("a", href=True):
        if _LIEN_IGNORE.search(a["href"]):
            continue
        el = a
        for _ in range(8):
            el = el.parent
            if el is None or el.name in ("body", "html", "[document]"):
                el = None
                break
            t = _texte(el)
            if len(t) > 1500:
                el = None
                break
            if extraire_prix(t) and extraire_km(t):
                break
        else:
            el = None
        if el is not None and el not in blocs:
            blocs.append(el)

    # garder les blocs les plus petits (un bloc qui en contient un autre est un conteneur)
    finaux = [b for b in blocs if not any(o is not b and o in b.descendants for o in blocs)]

    annonces = []
    vus = set()
    for b in finaux:
        liens = [a for a in b.find_all("a", href=True) if not _LIEN_IGNORE.search(a["href"])]
        if b.name == "a":
            liens.insert(0, b)
        textes = [a.get_text(" ", strip=True) for a in liens]
        titre = max(textes, key=len) if textes and max(textes, key=len) else _texte(b).split("\n")[0]
        t = _texte(b)
        p = pays
        for motif, code in _PAYS_TEXTE:
            if re.search(motif, t):
                p = code
                break
        l = completer(Listing(source=source, pays=p, titre=titre[:200], url=liens[0]["href"] if liens else "", texte=t,
                                photo=_photo(b)))
        if l.cle in vus:
            continue
        vus.add(l.cle)
        annonces.append(l)
    return annonces


def decouper_texte(texte: str, source: str, pays: str) -> list[Listing]:
    """Repli pour les emails sans HTML : un bloc par URL."""
    morceaux = re.split(r"(?=https?://\S+)", texte)
    annonces = []
    for i, m in enumerate(morceaux[1:], 1):
        url = m.split()[0]
        if _LIEN_IGNORE.search(url):
            continue
        contexte = morceaux[i - 1][-400:] + "\n" + m[:400]
        if extraire_prix(contexte) and extraire_km(contexte):
            lignes = [x for x in morceaux[i - 1].strip().split("\n") if x.strip()]
            titre = lignes[-4] if len(lignes) >= 4 else (lignes[0] if lignes else url)
            annonces.append(completer(Listing(source=source, pays=pays, titre=titre.strip()[:200], url=url, texte=contexte)))
    return annonces


def corps(msg: Message) -> tuple[str, str]:
    html, txt = "", ""
    for part in msg.walk():
        ct = part.get_content_type()
        if part.get_content_maintype() == "multipart":
            continue
        try:
            data = part.get_payload(decode=True)
            if data is None:
                continue
            s = data.decode(part.get_content_charset() or "utf-8", errors="replace")
        except Exception:
            continue
        if ct == "text/html":
            html += s
        elif ct == "text/plain":
            txt += s
    return html, txt


def annonces_depuis_message(msg: Message, date_recu: str = "") -> tuple[str | None, list[Listing]]:
    expediteur = parseaddr(msg.get("From", ""))[1]
    sujet = str(make_header(decode_header(msg.get("Subject", ""))))
    html, txt = corps(msg)
    src = detecter_source(expediteur + " " + sujet, html or txt)
    if not src:
        return None, []
    source, pays = src
    annonces = decouper_html(html, source, pays) if html else []
    if not annonces and txt:
        annonces = decouper_texte(txt, source, pays)
    for a in annonces:
        a.recu_le = date_recu
    return source, annonces


def lire_boite(hote: str, utilisateur: str, mot_de_passe: str, dossier: str = "INBOX", max_messages: int = 200):
    """Renvoie les messages non lus (et les marque comme lus)."""
    with imaplib.IMAP4_SSL(hote) as M:
        M.login(utilisateur, mot_de_passe)
        M.select(dossier)
        typ, data = M.search(None, "UNSEEN")
        ids = data[0].split()[:max_messages]
        for i in ids:
            typ, d = M.fetch(i, "(RFC822)")
            if typ != "OK" or not d or not isinstance(d[0], tuple):
                continue
            msg = email.message_from_bytes(d[0][1])
            yield msg
            M.store(i, "+FLAGS", "\\Seen")
