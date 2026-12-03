"""Trascrittore: Whisper finto iniettato, modalità nodi finti; il vero Whisper non si carica mai."""
from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest

from agenti import config, trascrittore
from agenti.stato import Persona, Trascrizione

RUBRICA = [
    Persona(id="P01", nome="Luca", cognome="Moretti", ruolo="Project manager"),
    Persona(id="P02", nome="Giulia", cognome="Ferri", ruolo="Marketing"),
    Persona(id="P05", nome="Stefano", cognome="Greco", ruolo="Vendite"),
]


class WhisperFinto:
    def __init__(self, segmenti):
        self.segmenti = segmenti
        self.chiamate: list[tuple[object, dict]] = []

    def transcribe(self, audio, **opzioni):
        self.chiamate.append((audio, opzioni))
        finti = (SimpleNamespace(start=s, end=e, text=t) for s, e, t in self.segmenti)
        return finti, SimpleNamespace(language="it", duration=len(audio) / 16000)


@pytest.fixture(autouse=True)
def cache_vuota():
    trascrittore._cache.clear()
    yield
    trascrittore._cache.clear()


@pytest.fixture
def whisper_vietato(monkeypatch):
    def vietato():
        raise AssertionError("Il vero Whisper non va caricato in questo test.")
    monkeypatch.setattr(trascrittore, "_modello_whisper", vietato)


def _audio(secondi: float) -> np.ndarray:
    return np.zeros(int(secondi * 16000), dtype=np.float32)


def test_segmenti_numerati_da_1_con_tempi_e_testo_ripulito(whisper_vietato):
    finto = WhisperFinto([
        (0.0, 4.2, "  Buongiorno a tutti,   facciamo il punto. "),
        (4.2, 4.5, "   "),
        (4.5, 9.87, " Preparo la lista\n dei clienti. "),
    ])
    risultato = trascrittore.trascrivi(_audio(10.0), RUBRICA, modello=finto)
    assert isinstance(risultato, Trascrizione)
    assert [s.n for s in risultato.segmenti] == [1, 2]
    assert risultato.segmenti[0].testo == "Buongiorno a tutti, facciamo il punto."
    assert risultato.segmenti[1].testo == "Preparo la lista dei clienti."
    assert risultato.segmenti[1].inizio == pytest.approx(4.5)
    assert risultato.segmenti[1].fine == pytest.approx(9.87)
    assert risultato.testo_completo == "Buongiorno a tutti, facciamo il punto. Preparo la lista dei clienti."
    assert risultato.durata_s == pytest.approx(10.0)


def test_italiano_e_parole_chiave_con_nomi_della_rubrica(whisper_vietato):
    finto = WhisperFinto([(0.0, 1.0, "Ciao.")])
    audio = _audio(1.0)
    trascrittore.trascrivi(audio, RUBRICA, modello=finto)
    ricevuto, opzioni = finto.chiamate[0]
    assert ricevuto is audio
    assert opzioni["language"] == "it"
    suggerimento = opzioni["initial_prompt"]
    for parola in ("fiera", "campioni", "fornitore", "hotel", "video", "VIP"):
        assert parola in suggerimento
    for persona in RUBRICA:
        assert f"{persona.nome} {persona.cognome}" in suggerimento


def test_suggerimento_iniziale_senza_rubrica():
    testo = trascrittore.suggerimento_iniziale([])
    assert "fiera" in testo and "VIP" in testo


def test_nessun_segmento_trascrizione_vuota(whisper_vietato):
    risultato = trascrittore.trascrivi(_audio(3.0), RUBRICA, modello=WhisperFinto([]))
    assert risultato.segmenti == []
    assert risultato.testo_completo == ""
    assert risultato.durata_s == pytest.approx(3.0)


def test_nodi_finti_restituisce_la_fixture_senza_whisper(monkeypatch, whisper_vietato):
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    attesa = Trascrizione.model_validate(
        json.loads((config.cartella_fixtures() / "trascrizione_riunione1.json").read_text(encoding="utf-8"))
    )
    risultato = trascrittore.trascrivi(_audio(1.0), RUBRICA)
    assert risultato == attesa
    assert risultato.segmenti[0].n == 1


def test_modello_caricato_una_volta_su_cpu_int8(monkeypatch, tmp_path):
    import faster_whisper

    creati: list[tuple[str, dict]] = []

    class ModelloFinto:
        def __init__(self, percorso, **opzioni):
            creati.append((percorso, opzioni))

    monkeypatch.setattr(faster_whisper, "WhisperModel", ModelloFinto)
    monkeypatch.setenv("WHISPER_MODEL", str(tmp_path / "whisper-finto"))
    primo = trascrittore._modello_whisper()
    secondo = trascrittore._modello_whisper()
    assert primo is secondo
    assert len(creati) == 1
    percorso, opzioni = creati[0]
    assert percorso == str(tmp_path / "whisper-finto")
    assert opzioni["device"] == "cpu"
    assert opzioni["compute_type"] == "int8"


def test_senza_modello_iniettato_usa_quello_in_cache(monkeypatch):
    finto = WhisperFinto([(0.0, 2.0, "Prova.")])
    monkeypatch.setattr(trascrittore, "_modello_whisper", lambda: finto)
    risultato = trascrittore.trascrivi(_audio(2.0), RUBRICA)
    assert risultato.segmenti[0].testo == "Prova."
    assert len(finto.chiamate) == 1


def test_parole_suggerite_passate_anche_come_hotwords(whisper_vietato):
    finto = WhisperFinto([(0.0, 1.0, "Ciao.")])
    trascrittore.trascrivi(_audio(1.0), RUBRICA, modello=finto)
    _ricevuto, opzioni = finto.chiamate[0]
    parole = opzioni["hotwords"]
    for parola in ("fiera", "campioni", "fornitore", "hotel", "video", "VIP"):
        assert parola in parole
    for persona in RUBRICA:
        assert persona.nome in parole and persona.cognome in parole


def test_parole_suggerite_senza_doppioni_e_senza_vuoti():
    rubrica = RUBRICA + [Persona(id="P09", nome="Luca", cognome="", ruolo="Ospite")]
    parole = trascrittore.parole_suggerite(rubrica).split()
    assert parole.count("Luca") == 1
    assert "" not in parole


def test_italiano_su_cpu_senza_traduzione(whisper_vietato):
    finto = WhisperFinto([(0.0, 1.0, "Ciao.")])
    trascrittore.trascrivi(_audio(1.0), RUBRICA, modello=finto)
    _ricevuto, opzioni = finto.chiamate[0]
    assert opzioni.get("task", "transcribe") == "transcribe"


def test_audio_vuoto_non_chiama_whisper(whisper_vietato):
    class Vietato:
        def transcribe(self, *a, **k):
            raise AssertionError("Whisper non va chiamato con un audio vuoto.")
    risultato = trascrittore.trascrivi(np.zeros(0, dtype=np.float32), RUBRICA, modello=Vietato())
    assert risultato.segmenti == [] and risultato.testo_completo == "" and risultato.durata_s == 0


def test_errore_di_whisper_non_viene_nascosto(whisper_vietato):
    class Rotto:
        def transcribe(self, *a, **k):
            raise RuntimeError("guasto del modello")
    with pytest.raises(RuntimeError, match="guasto del modello"):
        trascrittore.trascrivi(_audio(1.0), RUBRICA, modello=Rotto())


def test_tempi_non_decrescenti_e_fine_dopo_inizio(whisper_vietato):
    finto = WhisperFinto([(0.0, 2.004, "Uno."), (2.004, 5.5, "Due.")])
    risultato = trascrittore.trascrivi(_audio(6.0), RUBRICA, modello=finto)
    assert risultato.segmenti[0].fine == pytest.approx(2.0)
    assert all(s.fine >= s.inizio for s in risultato.segmenti)


# ── Whisper vero: lento, si lancia a mano con RIUNIONE_TEST_LENTI=1 ────
@pytest.mark.skipif(
    __import__("os").environ.get("RIUNIONE_TEST_LENTI") != "1",
    reason="Whisper vero: lento, si lancia con RIUNIONE_TEST_LENTI=1",
)
def test_whisper_vero_trascrive_la_riunione_9(rubrica):
    from pathlib import Path

    from agenti import audio, formati

    percorso = Path(__file__).resolve().parent.parent / "audio" / "riunione_test_9.mp3"
    if not percorso.exists():
        pytest.skip("Audio della riunione 9 assente.")
    campioni = audio.converti(percorso.read_bytes(), percorso.name)
    risultato = trascrittore.trascrivi(campioni, rubrica)
    assert [s.n for s in risultato.segmenti] == list(range(1, len(risultato.segmenti) + 1))
    assert len(risultato.segmenti) >= 3
    assert all(s.fine >= s.inizio for s in risultato.segmenti)
    assert all(b.inizio >= a.inizio for a, b in zip(risultato.segmenti, risultato.segmenti[1:]))
    assert risultato.durata_s == pytest.approx(36.2, abs=0.5)
    testo = formati.normalizza(risultato.testo_completo)
    for parola in ("fornitore", "campioni", "video", "giulia", "marco"):
        assert parola in testo, f"manca «{parola}» in: {risultato.testo_completo}"
