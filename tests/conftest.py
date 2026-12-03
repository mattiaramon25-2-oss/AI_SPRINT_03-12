"""Base comune dei test: cartella dati temporanea, evento fisso, nessuna chiamata cloud.

Regole: date fisse (mai "oggi"); ogni test lavora in una cartella dati temporanea, anche se
non chiede la fixture `dati`; il modello cloud è SEMPRE finto.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from agenti import llm

CARTELLA_PROGETTO = Path(__file__).resolve().parent.parent
CARTELLA_FIXTURES = CARTELLA_PROGETTO / "fixtures"

DATA_RIUNIONE = "2026-12-03"   # giovedì, copione 8
DATA_RIUNIONE_9 = "2026-12-10"
DATA_EVENTO = "2026-12-18"

RUBRICA = (
    "id;nome;cognome;ruolo;email\n"
    "P01;Luca;Moretti;Project manager;luca.moretti@esempio.it\n"
    "P02;Giulia;Ferri;Marketing;giulia.ferri@esempio.it\n"
    "P03;Marco;Bianchi;Logistica;marco.bianchi@esempio.it\n"
    "P04;Elena;Rinaldi;Direzione;elena.rinaldi@esempio.it\n"
    "P05;Stefano;Greco;Vendite;stefano.greco@esempio.it\n"
)
FORNITORI = "id;nome;fornisce;email;referente_id\nF01;Campionaria Srl;campioni;campionaria@esempio.it;P03\n"
CLIENTI = (
    "id;nome;cognome;azienda;email\n"
    "C01;Anna;Rossi;Alfa Srl;a.rossi@cliente-alfa.it\n"
    "C02;Marco;Verdi;Beta SpA;m.verdi@beta-spa.it\n"
    "C03;Sara;Neri;Gamma Group;s.neri@gamma.com\n"
    "C04;Paolo;Gialli;Delta Ind.;p.gialli@delta-ind.it\n"
)
PROGETTO = {"nome_evento": "Fiera di Milano", "data_evento": DATA_EVENTO, "luogo": "Milano"}
TASK_VUOTI = (
    "id;titolo;descrizione;assegnatario_id;scadenza;stato;tipo;citazione;riunione_origine;"
    "aggiornato_il;approvato_da;critico;da_confermare\n"
)
RISCHI_VUOTI = "id;descrizione;impatto;stato;citazione;riunione_origine;aggiornato_il;azione_id\n"


@pytest.fixture(autouse=True)
def nessun_cloud(monkeypatch, tmp_path):
    """Nei test il modello è sempre finto: una chiamata vera fa fallire il test.
    Anche senza la fixture `dati`, cartella dati e outbox sono temporanee (mai i dati veri)."""
    def vietato(*args, **kwargs):
        raise AssertionError("Chiamata al modello cloud in un test: usa un modello finto.")
    monkeypatch.setattr(llm, "_client_anthropic", vietato)
    monkeypatch.setattr(llm, "_client_openai", vietato)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("LLM", "anthropic")
    monkeypatch.delenv("RIUNIONE_NODI_FINTI", raising=False)
    vuota = tmp_path / "dati_vuoti"
    vuota.mkdir(exist_ok=True)
    monkeypatch.setenv("RIUNIONE_DATI", str(vuota))
    monkeypatch.setenv("RIUNIONE_OUTBOX", str(tmp_path / "outbox_vuota"))


@pytest.fixture
def dati(tmp_path, monkeypatch):
    """Cartella dati temporanea con rubrica (5 persone), fornitori, clienti VIP, evento fisso
    (Fiera di Milano, 2026-12-18, Milano), task.csv e rischi.csv vuoti con intestazione."""
    cartella = tmp_path / "data"
    cartella.mkdir()
    (cartella / "rubrica.csv").write_text(RUBRICA, encoding="utf-8-sig")
    (cartella / "fornitori.csv").write_text(FORNITORI, encoding="utf-8-sig")
    (cartella / "clienti_vip.csv").write_text(CLIENTI, encoding="utf-8-sig")
    (cartella / "task.csv").write_text(TASK_VUOTI, encoding="utf-8-sig")
    (cartella / "rischi.csv").write_text(RISCHI_VUOTI, encoding="utf-8-sig")
    (cartella / "progetto.json").write_text(json.dumps(PROGETTO), encoding="utf-8")
    outbox = tmp_path / "outbox"
    outbox.mkdir()
    monkeypatch.setenv("RIUNIONE_DATI", str(cartella))
    monkeypatch.setenv("RIUNIONE_OUTBOX", str(outbox))
    # Mailpit finto spento di default: nessuna email esce davvero dai test
    monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("SMTP_PORT", "1")
    return cartella


@pytest.fixture
def rubrica(dati):
    """La rubrica di prova (list[Persona]) letta dalla cartella temporanea."""
    from agenti import archivio
    return archivio.leggi_rubrica()


@pytest.fixture
def evento():
    """L'evento fisso dei test (stato.Progetto, alias stato.Evento)."""
    from agenti.stato import Progetto
    return Progetto(**PROGETTO)


@pytest.fixture
def trascrizione_esempio():
    """Trascrizione della riunione 1 (fixtures/trascrizione_riunione1.json)."""
    from agenti.stato import Trascrizione
    testo = (CARTELLA_FIXTURES / "trascrizione_riunione1.json").read_text(encoding="utf-8")
    return Trascrizione.model_validate_json(testo)


@pytest.fixture
def analisi_esempio():
    """Analisi della riunione 1 (fixtures/analisi_riunione1.json)."""
    from agenti.stato import Analisi
    testo = (CARTELLA_FIXTURES / "analisi_riunione1.json").read_text(encoding="utf-8")
    return Analisi.model_validate_json(testo)


class ModelloFinto:
    """Sostituto di llm.chiedi: restituisce in ordine le risposte preparate e registra le richieste.
    Una risposta può essere un oggetto Pydantic, un dict (validato con lo schema) o un'eccezione."""

    def __init__(self, *risposte):
        self.risposte = list(risposte)
        self.richieste: list[tuple[str, str, type]] = []

    def __call__(self, sistema, utente, schema, *args, **kwargs):
        self.richieste.append((sistema, utente, schema))
        if not self.risposte:
            raise AssertionError("Il modello finto non ha altre risposte preparate.")
        r = self.risposte.pop(0)
        if isinstance(r, Exception):
            raise r
        if isinstance(r, dict):
            return schema.model_validate(r)
        return r


@pytest.fixture
def modello_finto():
    """La classe ModelloFinto: `finto = modello_finto(r1, r2)` e poi `chiedi=finto`."""
    return ModelloFinto


@pytest.fixture
def llm_finto(monkeypatch):
    """Sostituisce agenti.llm.chiedi con un ModelloFinto vuoto (aggiungi le risposte con
    `llm_finto.risposte.append(...)`). Vale per il codice che risolve `llm.chiedi` al momento
    della chiamata (per esempio `chiedi = chiedi or llm.chiedi`)."""
    finto = ModelloFinto()
    monkeypatch.setattr(llm, "chiedi", finto)
    return finto
