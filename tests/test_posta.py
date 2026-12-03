"""Posta: solo verso Mailpit locale; con Mailpit spento un file .eml in outbox."""
from __future__ import annotations

from email import message_from_bytes
from email.policy import default as politica_default

import pytest

from agenti import posta




@pytest.fixture
def cartella(dati):
    """Cartella dati temporanea del conftest (Mailpit finto spento: 127.0.0.1:1)."""
    return dati


class FintoSMTP:
    """Sostituto di smtplib.SMTP: registra connessioni e messaggi, non apre reti."""
    istanze: list["FintoSMTP"] = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.timeout = host, port, timeout
        self.messaggi = []
        FintoSMTP.istanze.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def send_message(self, msg):
        self.messaggi.append(msg)


@pytest.fixture
def finto_smtp(monkeypatch):
    FintoSMTP.istanze = []
    monkeypatch.setattr(posta.smtplib, "SMTP", FintoSMTP)
    return FintoSMTP


def test_mailpit_spento_salva_eml_leggibile(cartella):
    # la fixture di ambiente punta a 127.0.0.1:1, dove non ascolta nessuno
    esito = posta.invia("luca.moretti@esempio.it", ["giulia.ferri@esempio.it"],
                        "Verbale — riunione del 03-12-2026", "Il verbale è pronto, perché l'hai chiesto.")
    assert esito == "outbox"
    file = list((cartella.parent / "outbox").glob("*.eml"))
    assert len(file) == 1
    msg = message_from_bytes(file[0].read_bytes(), policy=politica_default)
    assert msg["Subject"] == "Verbale — riunione del 03-12-2026"
    assert msg["From"] == "luca.moretti@esempio.it"
    assert msg["To"] == "giulia.ferri@esempio.it"
    assert "perché l'hai chiesto" in msg.get_content()


def test_connessione_rifiutata_finta_va_in_outbox(cartella, monkeypatch):
    def rifiuta(*a, **k):
        raise ConnectionRefusedError("rifiutata")
    monkeypatch.setattr(posta.smtplib, "SMTP", rifiuta)
    assert posta.invia("a@esempio.it", ["b@esempio.it"], "Oggetto", "Corpo") == "outbox"
    assert len(list((cartella.parent / "outbox").glob("*.eml"))) == 1


def test_timeout_va_in_outbox(cartella, monkeypatch):
    def lento(*a, **k):
        raise TimeoutError("timeout")
    monkeypatch.setattr(posta.smtplib, "SMTP", lento)
    assert posta.invia("a@esempio.it", ["b@esempio.it"], "Oggetto", "Corpo") == "outbox"


def test_mailpit_acceso_invia(cartella, monkeypatch, finto_smtp):
    monkeypatch.setenv("SMTP_PORT", "1025")
    esito = posta.invia("luca.moretti@esempio.it",
                        ["giulia.ferri@esempio.it", "marco.bianchi@esempio.it"],
                        "Stato dell'evento", "Corpo con àccenti")
    assert esito == "mailpit"
    assert len(finto_smtp.istanze) == 1
    conn = finto_smtp.istanze[0]
    assert (conn.host, conn.port) == ("127.0.0.1", 1025)
    assert conn.timeout is not None and conn.timeout <= 10
    msg = conn.messaggi[0]
    assert "giulia.ferri@esempio.it" in msg["To"] and "marco.bianchi@esempio.it" in msg["To"]
    assert "àccenti" in msg.get_content()
    assert list((cartella.parent / "outbox").glob("*.eml")) == []


def test_localhost_ammesso(cartella, monkeypatch, finto_smtp):
    monkeypatch.setenv("SMTP_HOST", "localhost")
    monkeypatch.setenv("SMTP_PORT", "1025")
    assert posta.invia("a@esempio.it", ["b@esempio.it"], "O", "C") == "mailpit"


def test_host_esterno_rifiutato(cartella, monkeypatch, finto_smtp):
    monkeypatch.setenv("SMTP_HOST", "smtp.esempio.com")
    monkeypatch.setenv("SMTP_PORT", "25")
    with pytest.raises(posta.PostaErrore):
        posta.invia("a@esempio.it", ["b@esempio.it"], "O", "C")
    assert finto_smtp.istanze == []
    assert list((cartella.parent / "outbox").glob("*.eml")) == []


def test_errore_del_server_acceso_e_un_errore_leggibile(cartella, monkeypatch):
    import smtplib

    class ServerCheRifiuta(FintoSMTP):
        def send_message(self, msg):
            raise smtplib.SMTPRecipientsRefused({"b@esempio.it": (550, b"no")})

    monkeypatch.setattr(posta.smtplib, "SMTP", ServerCheRifiuta)
    monkeypatch.setenv("SMTP_PORT", "1025")
    with pytest.raises(posta.PostaErrore):
        posta.invia("a@esempio.it", ["b@esempio.it"], "O", "C")


def test_senza_destinatari_errore(cartella, finto_smtp):
    with pytest.raises(posta.PostaErrore):
        posta.invia("a@esempio.it", ["", "  "], "O", "C")


def test_oggetto_con_a_capo_non_rompe(cartella, monkeypatch, finto_smtp):
    monkeypatch.setenv("SMTP_PORT", "1025")
    posta.invia("a@esempio.it", ["b@esempio.it"], "Riga uno\nRiga due", "C")
    assert "\n" not in finto_smtp.istanze[0].messaggi[0]["Subject"]


# ── più email: un invio fallito non ferma gli altri ───────────────────
def test_invia_tutte_un_errore_non_ferma_gli_altri(cartella, monkeypatch):
    import smtplib

    class ServerSchizzinoso(FintoSMTP):
        def send_message(self, msg):
            if "rifiuta" in msg["To"]:
                raise smtplib.SMTPRecipientsRefused({msg["To"]: (550, b"no")})
            super().send_message(msg)

    ServerSchizzinoso.istanze = []
    monkeypatch.setattr(posta.smtplib, "SMTP", ServerSchizzinoso)
    monkeypatch.setenv("SMTP_PORT", "1025")
    esito = posta.invia_tutte([
        ("a@esempio.it", ["b@esempio.it"], "Uno", "C"),
        ("a@esempio.it", ["rifiuta@esempio.it"], "Due", "C"),
        ("a@esempio.it", [], "Tre", "C"),
        ("a@esempio.it", ["d@esempio.it"], "Quattro", "C"),
    ])
    assert esito["mailpit"] == 2 and esito["outbox"] == 0
    assert len(esito["falliti"]) == 2
    assert esito["esiti"] == ["mailpit", "errore", "errore", "mailpit"]
    assert all("Due" in f or "Tre" in f for f in esito["falliti"])


def test_invia_tutte_con_mailpit_spento_prova_una_volta_sola(cartella, monkeypatch):
    tentativi = []

    def rifiuta(*a, **k):
        tentativi.append(a)
        raise ConnectionRefusedError("rifiutata")

    monkeypatch.setattr(posta.smtplib, "SMTP", rifiuta)
    esito = posta.invia_tutte([("a@esempio.it", [f"p{i}@esempio.it"], f"O{i}", "C") for i in range(3)])
    assert esito["outbox"] == 3 and esito["falliti"] == []
    assert len(tentativi) == 1
    assert len(list((cartella.parent / "outbox").glob("*.eml"))) == 3


def test_invia_tutte_elenco_vuoto(cartella):
    assert posta.invia_tutte([]) == {"mailpit": 0, "outbox": 0, "falliti": [], "esiti": []}


def test_eml_con_nomi_diversi_anche_nello_stesso_secondo(cartella, monkeypatch):
    def rifiuta(*a, **k):
        raise ConnectionRefusedError("rifiutata")
    monkeypatch.setattr(posta.smtplib, "SMTP", rifiuta)
    for i in range(5):
        assert posta.invia("a@esempio.it", ["b@esempio.it"], f"O{i}", "C") == "outbox"
    assert len(list((cartella.parent / "outbox").glob("*.eml"))) == 5
