"""Lavoro in sottofondo (un'analisi alla volta) e paracadute (risultati salvati per la demo)."""
from __future__ import annotations

import logging
import re
import threading

import pytest

from agenti import audio, lavoro, llm, paracadute, pipeline
from agenti.stato import Proposta

DATA = "2026-11-20"
ATTESA = 20


@pytest.fixture(autouse=True)
def lavoro_pulito():
    lavoro.scarta()
    lavoro.attendi(ATTESA)
    lavoro.scarta()
    yield
    lavoro.scarta()
    lavoro.attendi(ATTESA)
    lavoro.scarta()


def _esegui_finto(ritorni: dict[str, threading.Event] | None = None):
    """Finto pipeline.esegui: con ora='blocca' aspetta l'evento prima di restituire."""
    via = threading.Event()

    def esegui(parti, data, ora="", *, avanzamento=None, chiedi=None, trascrittore=None):
        if avanzamento:
            avanzamento("Analisi")
        if ora == "blocca":
            via.wait(ATTESA)
        return Proposta(id_riunione=f"R-{ora or 'subito'}", data=data, ora=ora)

    return esegui, via


# ── lavoro ─────────────────────────────────────────────────────────────
def test_stato_iniziale_fermo():
    assert lavoro.stato() == {"stato": "fermo", "passo": "", "errore": ""}
    assert lavoro.proposta() is None


def test_arriva_a_pronta_con_nodi_finti(dati, monkeypatch):
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    lavoro.avvia(None, DATA)
    assert lavoro.attendi(ATTESA)
    s = lavoro.stato()
    assert s["stato"] == "pronta", s
    assert s["errore"] == ""
    p = lavoro.proposta()
    assert p is not None and p.id_riunione == "R20261120" and p.semaforo is not None


def test_seconda_analisi_rifiutata_in_corso_e_pronta(dati, monkeypatch):
    esegui, via = _esegui_finto()
    monkeypatch.setattr(pipeline, "esegui", esegui)
    lavoro.avvia(None, DATA, "blocca")
    assert lavoro.stato()["stato"] == "in_corso"
    with pytest.raises(lavoro.LavoroOccupato, match="in corso"):
        lavoro.avvia(None, DATA)
    via.set()
    assert lavoro.attendi(ATTESA)
    assert lavoro.stato()["stato"] == "pronta"
    with pytest.raises(lavoro.LavoroOccupato, match="scarta"):
        lavoro.avvia(None, DATA)


def test_avanzamento_mostra_il_passo(dati, monkeypatch):
    esegui, via = _esegui_finto()
    monkeypatch.setattr(pipeline, "esegui", esegui)
    lavoro.avvia(None, DATA, "blocca")
    for _ in range(200):
        if lavoro.stato()["passo"] == "Analisi":
            break
        threading.Event().wait(0.01)
    assert lavoro.stato()["passo"] == "Analisi"
    via.set()
    assert lavoro.attendi(ATTESA)


def test_scarta_libera(dati, monkeypatch):
    esegui, _ = _esegui_finto()
    monkeypatch.setattr(pipeline, "esegui", esegui)
    lavoro.avvia(None, DATA)
    assert lavoro.attendi(ATTESA)
    assert lavoro.stato()["stato"] == "pronta"
    lavoro.scarta()
    assert lavoro.stato()["stato"] == "fermo"
    assert lavoro.proposta() is None
    lavoro.avvia(None, DATA)
    assert lavoro.attendi(ATTESA)
    assert lavoro.stato()["stato"] == "pronta"


def test_analisi_scartata_non_scrive_nella_successiva(dati, monkeypatch):
    esegui, via = _esegui_finto()
    monkeypatch.setattr(pipeline, "esegui", esegui)
    lavoro.avvia(None, DATA, "blocca")          # la vecchia resta ferma
    lavoro.scarta()
    assert lavoro.stato()["stato"] == "fermo"
    lavoro.avvia(None, DATA, "nuova")           # la nuova finisce subito
    for _ in range(500):
        if lavoro.stato()["stato"] == "pronta":
            break
        threading.Event().wait(0.01)
    assert lavoro.proposta().id_riunione == "R-nuova"
    via.set()                                   # la vecchia finisce adesso
    assert lavoro.attendi(ATTESA)
    assert lavoro.stato()["stato"] == "pronta"
    assert lavoro.proposta().id_riunione == "R-nuova"


@pytest.mark.parametrize("errore, atteso", [
    (llm.LLMErrore("Il modello non risponde: riprova tra qualche minuto."), "Il modello non risponde"),
    (audio.AudioErrore("Il file nota.m4a non si legge."), "nota.m4a non si legge"),
    (pipeline.PipelineErrore("Indica la data della riunione."), "data della riunione"),
])
def test_errori_leggibili(dati, monkeypatch, errore, atteso):
    def esegui(*a, **k):
        raise errore
    monkeypatch.setattr(pipeline, "esegui", esegui)
    lavoro.avvia(None, DATA)
    assert lavoro.attendi(ATTESA)
    s = lavoro.stato()
    assert s["stato"] == "errore"
    assert atteso in s["errore"]
    assert lavoro.proposta() is None


def test_errore_imprevisto_non_fa_cadere_il_thread(dati, monkeypatch):
    def esegui(*a, avanzamento=None, **k):
        avanzamento("Riassunto")
        raise RuntimeError("KeyError interno 0x1234")
    monkeypatch.setattr(pipeline, "esegui", esegui)
    lavoro.avvia(None, DATA)
    assert lavoro.attendi(ATTESA)
    s = lavoro.stato()
    assert s["stato"] == "errore"
    assert "Riassunto" in s["errore"] and "Traceback" not in s["errore"]
    # dopo un errore si può ripartire
    esegui_ok, _ = _esegui_finto()
    monkeypatch.setattr(pipeline, "esegui", esegui_ok)
    lavoro.avvia(None, DATA)
    assert lavoro.attendi(ATTESA)
    assert lavoro.stato() == {"stato": "pronta", "passo": "Analisi", "errore": ""}


@pytest.mark.parametrize("passo, cita_audio", [
    ("", False), ("Analisi", False), ("Riassunto", False), ("Conversione dell'audio", True),
])
def test_errore_imprevisto_indica_l_audio_solo_alla_conversione(passo, cita_audio):
    """§10.3: la frase non manda a controllare l'audio quando il guasto è altrove."""
    frase = lavoro.messaggio_errore(OverflowError("date value out of range"), passo)
    assert ("file audio" in frase) is cita_audio
    assert cita_audio or "dati del progetto" in frase
    assert "OverflowError" not in frase and "out of range" not in frase


def test_errore_imprevisto_conserva_la_causa_per_chi_sviluppa(dati, monkeypatch, caplog):
    """Il tipo e il punto dell'errore restano per chi sviluppa (log e diagnosi), senza il testo
    dell'eccezione, che potrebbe contenere frasi della riunione; la pagina non li vede."""
    def esegui(*a, avanzamento=None, **k):
        avanzamento("Analisi")
        return {}["frase della riunione"]
    monkeypatch.setattr(pipeline, "esegui", esegui)
    with caplog.at_level(logging.ERROR, logger="agenti.lavoro"):
        lavoro.avvia(None, DATA)
        assert lavoro.attendi(ATTESA)
    s = lavoro.stato()
    assert s["stato"] == "errore" and "KeyError" not in s["errore"]
    causa = lavoro.diagnosi()
    assert "KeyError" in causa and "test_lavoro.py" in causa
    assert "frase della riunione" not in causa
    assert "KeyError" in caplog.text and "Analisi" in caplog.text
    assert "frase della riunione" not in caplog.text
    lavoro.scarta()
    assert lavoro.diagnosi() == ""


def test_alias_occupato():
    """INTERFACCE.md chiama l'eccezione «Occupato»: valgono entrambi i nomi."""
    assert lavoro.Occupato is lavoro.LavoroOccupato


def test_errore_di_whisper_non_nascosto(dati, monkeypatch):
    """Un guasto di Whisper (per esempio il modello non scaricato) si dice con il suo testo."""
    def esegui(*a, avanzamento=None, **k):
        avanzamento("Trascrizione")
        raise RuntimeError("Unable to open file 'model.bin' in model 'models/whisper-small'")
    monkeypatch.setattr(pipeline, "esegui", esegui)
    lavoro.avvia(None, DATA)
    assert lavoro.attendi(ATTESA)
    s = lavoro.stato()
    assert s["stato"] == "errore"
    assert "Whisper" in s["errore"] and "model.bin" in s["errore"]
    assert "WHISPER_MODEL" in s["errore"] and "Traceback" not in s["errore"]


def test_imposta_proposta(dati, monkeypatch):
    p = Proposta(id_riunione="R20261120", data=DATA)
    lavoro.imposta_proposta(p)
    assert lavoro.stato()["stato"] == "pronta"
    assert lavoro.proposta().id_riunione == "R20261120"
    # revisione della proposta pronta: si può
    lavoro.imposta_proposta(p.model_copy(update={"da_verificare": ["ok"]}))
    assert lavoro.proposta().da_verificare == ["ok"]
    # "Carica risultati salvati" con una proposta pronta: rifiutato
    with pytest.raises(lavoro.LavoroOccupato):
        lavoro.imposta_proposta(p, nuova=True)
    lavoro.scarta()
    esegui, via = _esegui_finto()
    monkeypatch.setattr(pipeline, "esegui", esegui)
    lavoro.avvia(None, DATA, "blocca")
    with pytest.raises(lavoro.LavoroOccupato):
        lavoro.imposta_proposta(p)
    assert lavoro.occupato()
    via.set()
    assert lavoro.attendi(ATTESA)


# ── paracadute ─────────────────────────────────────────────────────────
def test_paracadute_salva_e_ricarica(dati, monkeypatch):
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    p = pipeline.esegui(None, DATA)
    percorso = paracadute.salva(p)
    assert percorso.parent == dati / "demo_cache"
    assert percorso.suffix == ".json"
    # nel nome nessuna data AAAA-MM-GG: la pulizia dei 7 giorni guarda la data del salvataggio
    assert not re.search(r"\d{4}-\d{2}-\d{2}", percorso.name)
    ricaricata = paracadute.carica()
    assert ricaricata == p
    assert ricaricata.trascrizione is not None
    assert paracadute.carica(percorso.name) == p
    assert [v["nome"] for v in paracadute.elenco()] == [percorso.name]


def test_paracadute_ultimo_salvato(dati):
    a = Proposta(id_riunione="R20261120", data=DATA)
    b = Proposta(id_riunione="R20261127", data="2026-11-27")
    paracadute.salva(a)
    paracadute.salva(b)
    assert paracadute.carica().id_riunione == "R20261127"
    assert [v["id_riunione"] for v in paracadute.elenco()] == ["R20261127", "R20261120"]
    assert paracadute.elenco()[0]["data"] == "27-11-2026"


def test_paracadute_errori_leggibili(dati):
    with pytest.raises(paracadute.ParacaduteErrore, match="Nessun risultato"):
        paracadute.carica()
    assert paracadute.elenco() == []
    with pytest.raises(paracadute.ParacaduteErrore):
        paracadute.carica("../task.csv")
    (dati / "demo_cache").mkdir(exist_ok=True)
    (dati / "demo_cache" / "rotto.json").write_text("non json", encoding="utf-8")
    with pytest.raises(paracadute.ParacaduteErrore, match="non si legge"):
        paracadute.carica("rotto.json")
