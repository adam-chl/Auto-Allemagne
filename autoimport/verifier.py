"""Vérifie la configuration : connexion Gmail (IMAP) et envoi d'un message de test sur Telegram."""
from __future__ import annotations

import imaplib
import os
import sys

from . import telegram


def main() -> int:
    ok = True
    user, pwd = os.environ.get("IMAP_USER"), os.environ.get("IMAP_PASSWORD")
    if not user or not pwd:
        print("❌ Gmail : secret IMAP_USER ou IMAP_PASSWORD manquant")
        ok = False
        nb = "?"
    else:
        try:
            with imaplib.IMAP4_SSL(os.environ.get("IMAP_HOST", "imap.gmail.com")) as M:
                M.login(user, pwd)
                M.select("INBOX", readonly=True)
                nb = len(M.search(None, "UNSEEN")[1][0].split())
            print(f"✅ Gmail : connexion réussie, {nb} email(s) non lu(s)")
        except Exception as e:
            print(f"❌ Gmail : connexion refusée ({e}). Vérifie l'adresse et le mot de passe d'application.")
            ok = False
            nb = "?"
    if telegram.envoyer("✅ <b>Test réussi</b> : le bot d'alertes import auto est bien branché.\n"
                        f"Gmail : {'connecté' if ok else 'problème de connexion'} · {nb} email(s) non lu(s)."):
        print("✅ Telegram : message de test envoyé")
    else:
        print("❌ Telegram : envoi impossible (vérifie TELEGRAM_TOKEN et TELEGRAM_CHAT_ID, et écris d'abord /start au bot)")
        ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
