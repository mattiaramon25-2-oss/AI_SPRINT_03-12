"""Invio email solo verso Mailpit locale; con Mailpit spento un file .eml in outbox/.

Nessuna email vera: un host diverso da 127.0.0.1 / localhost viene rifiutato.
Host, porta e cartella outbox si leggono a ogni invio (config), mai all'import.
Questo modulo invia soltanto: che cosa inviare lo decide l'approvazione, dopo il clic di una persona.
"""
from __future__ import annotations

import os
import smtplib
import tempfile
import uuid
from datetime import datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

from agenti import config

HOST_AMMESSI = {"127.0.0.1", "localhost"}
TIMEOUT_S = 5.0

# Un invio: (mittente, destinatari, oggetto, corpo)
Invio = tuple[str, list[str], str, str]


class PostaErrore(Exception):
    """Invio non riuscito o non permesso (messaggio in italiano chiaro)."""


class _MailpitSpento(Exception):
    """Interno: nessun server di posta in ascolto."""


def _una_riga(testo: str | None) -> str:
    return " ".join((testo or "").split())


def _host_locale() -> tuple[str, int]:
    host = (config.smtp_host() or "").strip()
    if host.lower() not in HOST_AMMESSI:
        raise PostaErrore(
            f"Invio bloccato: il server di posta deve essere locale (Mailpit su 127.0.0.1), "
            f"non \"{host}\". Nessuna email vera viene inviata.")
    return host, config.smtp_port()


def _prepara(mittente: str, destinatari: list[str], oggetto: str, corpo: str) -> EmailMessage:
    elenco = [d.strip() for d in (destinatari or []) if d and d.strip()]
    if not elenco:
        raise PostaErrore("Email non inviata: manca il destinatario.")
    mittente = (mittente or "").strip()
    if not mittente:
        raise PostaErrore("Email non inviata: manca il mittente.")
    try:
        msg = EmailMessage()
        msg["From"] = mittente
        msg["To"] = ", ".join(elenco)
        msg["Subject"] = _una_riga(oggetto)
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid(domain="localhost")
        msg.set_content(corpo or "", charset="utf-8")
    except (ValueError, TypeError) as e:
        raise PostaErrore(f"Email non inviata: indirizzo o testo non valido ({e}).") from e
    return msg


def _salva_eml(msg: EmailMessage) -> Path:
    cartella = config.cartella_outbox()
    cartella.mkdir(parents=True, exist_ok=True)
    nome = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}_{uuid.uuid4().hex[:8]}.eml"
    destinazione = cartella / nome
    fd, tmp = tempfile.mkstemp(prefix=".tmp_", suffix=".eml", dir=cartella)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(msg.as_bytes())
        os.replace(tmp, destinazione)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    return destinazione


def _a_mailpit(msg: EmailMessage, host: str, porta: int) -> None:
    """Invia a Mailpit; _MailpitSpento se non risponde, PostaErrore se rifiuta il messaggio."""
    try:
        with smtplib.SMTP(host, porta, timeout=TIMEOUT_S) as smtp:
            smtp.send_message(msg)
    except smtplib.SMTPConnectError as e:
        # sulla porta risponde qualcosa che non è un server di posta utilizzabile
        raise _MailpitSpento() from e
    except smtplib.SMTPException as e:
        raise PostaErrore(f"Il server di posta locale ha rifiutato l'email: {e}") from e
    except OSError as e:
        # connessione rifiutata, timeout, rete locale assente
        raise _MailpitSpento() from e


def _in_outbox(msg: EmailMessage) -> str:
    try:
        _salva_eml(msg)
    except OSError as e:
        raise PostaErrore(
            f"Mailpit è spento e non riesco a salvare l'email nella cartella outbox: {e}") from e
    return "outbox"


def invia(mittente: str, destinatari: list[str], oggetto: str, corpo: str) -> str:
    """Invia a Mailpit e restituisce "mailpit"; con Mailpit spento salva un .eml e restituisce "outbox".

    Solleva PostaErrore se l'host non è locale, se mancano mittente o destinatari,
    o se il server SMTP acceso rifiuta il messaggio.
    """
    host, porta = _host_locale()
    msg = _prepara(mittente, destinatari, oggetto, corpo)
    try:
        _a_mailpit(msg, host, porta)
        return "mailpit"
    except _MailpitSpento:
        return _in_outbox(msg)


def invia_tutte(invii: list[Invio]) -> dict:
    """Invia più email; un invio fallito non ferma gli altri e si conta.

    Se Mailpit risulta spento al primo tentativo, le email successive vanno subito in outbox
    (niente attese ripetute). Restituisce {"mailpit": n, "outbox": n, "falliti": [frasi],
    "esiti": ["mailpit" | "outbox" | "errore", ...]} nello stesso ordine degli invii.
    """
    esito: dict = {"mailpit": 0, "outbox": 0, "falliti": [], "esiti": []}
    mailpit_spento = False
    for mittente, destinatari, oggetto, corpo in invii:
        try:
            host, porta = _host_locale()
            msg = _prepara(mittente, destinatari, oggetto, corpo)
            dove = "outbox"
            if not mailpit_spento:
                try:
                    _a_mailpit(msg, host, porta)
                    dove = "mailpit"
                except _MailpitSpento:
                    mailpit_spento = True
            if dove == "outbox":
                _in_outbox(msg)
        except PostaErrore as e:
            titolo = _una_riga(oggetto) or "senza oggetto"
            esito["falliti"].append(f"\"{titolo}\": {e}")
            esito["esiti"].append("errore")
            continue
        esito[dove] += 1
        esito["esiti"].append(dove)
    return esito
