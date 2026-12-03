"""Trascrittore: Whisper locale (faster-whisper) -> segmenti numerati con inizio, fine e testo.

L'audio resta sul PC e in memoria. Chi parla non si riconosce dalla voce: lo si deduce dopo, dalle parole.
Con RIUNIONE_NODI_FINTI=1 restituisce la trascrizione di prova senza caricare Whisper.
Gli errori di Whisper non si nascondono: arrivano così come sono a chi chiama.
"""
from __future__ import annotations

import json
import threading
from typing import Any

import numpy as np

from agenti import config
from agenti.audio import FREQUENZA
from agenti.stato import Persona, Segmento, Trascrizione

PAROLE_CHIAVE = ("fiera", "campioni", "fornitore", "hotel", "video", "VIP")
FIXTURE = "trascrizione_riunione1.json"

_cache: dict[str, Any] = {}
_blocco = threading.Lock()


def _modello_whisper() -> Any:
    """WhisperModel caricato una volta sola per percorso (cpu, int8), anche con più thread."""
    percorso = config.modello_whisper()
    with _blocco:
        if percorso not in _cache:
            from faster_whisper import WhisperModel  # import pesante: solo quando serve davvero

            _cache[percorso] = WhisperModel(percorso, device="cpu", compute_type="int8")
        return _cache[percorso]


def _nomi(rubrica: list[Persona]) -> list[str]:
    return [f"{p.nome} {p.cognome}".strip() for p in rubrica if f"{p.nome}{p.cognome}".strip()]


def suggerimento_iniziale(rubrica: list[Persona]) -> str:
    """Testo iniziale per Whisper: parole chiave del lavoro e nomi e cognomi della rubrica."""
    testo = "Riunione di lavoro in italiano. Argomenti: " + ", ".join(PAROLE_CHIAVE) + "."
    nomi = _nomi(rubrica)
    if nomi:
        testo += " Partecipanti: " + ", ".join(nomi) + "."
    return testo


def parole_suggerite(rubrica: list[Persona]) -> str:
    """Parole da favorire in tutta la registrazione (hotwords): parole chiave, nomi e cognomi, senza doppioni."""
    viste: set[str] = set()
    parole: list[str] = []
    for parola in [*PAROLE_CHIAVE, *(x for p in rubrica for x in (p.nome, p.cognome))]:
        parola = (parola or "").strip()
        if parola and parola.lower() not in viste:
            viste.add(parola.lower())
            parole.append(parola)
    return " ".join(parole)


def _trascrizione_finta() -> Trascrizione:
    percorso = config.cartella_fixtures() / FIXTURE
    return Trascrizione.model_validate(json.loads(percorso.read_text(encoding="utf-8")))


def trascrivi(audio: np.ndarray, rubrica: list[Persona], *, modello: Any = None) -> Trascrizione:
    """Audio 16 kHz mono (float32, da audio.converti) -> Trascrizione con segmenti numerati da 1.

    `modello` serve ai test (un oggetto con .transcribe); senza, si usa Whisper in cache."""
    if config.nodi_finti():
        return _trascrizione_finta()
    durata = round(len(audio) / FREQUENZA, 2)
    if len(audio) == 0:
        return Trascrizione(segmenti=[], testo_completo="", durata_s=durata)
    if modello is None:
        modello = _modello_whisper()
    segmenti_whisper, _info = modello.transcribe(
        audio,
        language="it",
        task="transcribe",
        initial_prompt=suggerimento_iniziale(rubrica),
        hotwords=parole_suggerite(rubrica),
        beam_size=5,
    )
    segmenti: list[Segmento] = []
    for s in segmenti_whisper:  # generatore: la trascrizione vera avviene qui
        testo = " ".join(str(s.text).split())
        if not testo:
            continue
        segmenti.append(Segmento(
            n=len(segmenti) + 1,
            inizio=round(float(s.start), 2),
            fine=round(float(s.end), 2),
            testo=testo,
        ))
    return Trascrizione(
        segmenti=segmenti,
        testo_completo=" ".join(s.testo for s in segmenti),
        durata_s=durata,
    )
