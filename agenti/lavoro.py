"""Analisi in sottofondo: un solo lavoro alla volta, in un thread; la proposta resta in memoria.

Stati: fermo, in_corso, pronta, errore. Con in_corso o pronta una nuova analisi (o il caricamento
dei risultati salvati) è rifiutata con LavoroOccupato (l'interfaccia risponde 409).
Ogni avvio ha un numero di generazione: un'analisi scartata non scrive in quella successiva.
Gli errori diventano una frase leggibile nello stato "errore": il thread non cade mai.
Per chi sviluppa, di un errore imprevisto restano il tipo e il punto in cui è nato (log del
logger "agenti.lavoro" e diagnosi()), mai il suo testo, che potrebbe contenere frasi della riunione.
"""
from __future__ import annotations

import logging
import threading
import traceback
from pathlib import Path
from typing import Callable, Optional

from agenti import archivio, audio, llm, pipeline
from agenti.stato import Proposta

FERMO, IN_CORSO, PRONTA, ERRORE = "fermo", "in_corso", "pronta", "errore"

MSG_IN_CORSO = ("C'è già un'analisi in corso: aspetta che finisca oppure scartala prima di "
                "avviarne un'altra.")
MSG_PRONTA = ("C'è già una proposta da rivedere: approvala o scartala prima di avviare una nuova "
              "analisi o di caricare risultati salvati.")


class LavoroOccupato(Exception):
    """Un'analisi è già in corso o una proposta aspetta la revisione."""


Occupato = LavoroOccupato   # nome usato in INTERFACCE.md: valgono entrambi

_log = logging.getLogger(__name__)

_lock = threading.Lock()
_stato = FERMO
_passo = ""
_errore = ""
_proposta: Optional[Proposta] = None
_generazione = 0
_diagnosi = ""
_thread: list[threading.Thread] = []


def _rifiuta_se_occupato(anche_pronta: bool = True) -> None:
    if _stato == IN_CORSO:
        raise LavoroOccupato(MSG_IN_CORSO)
    if anche_pronta and _stato == PRONTA:
        raise LavoroOccupato(MSG_PRONTA)


def _leggibile(errore: Exception) -> bool:
    """Errori che hanno già una frase in parole chiare per l'utente."""
    return isinstance(errore, (llm.LLMErrore, audio.AudioErrore, pipeline.PipelineErrore,
                               archivio.FileBloccato)) and bool(str(errore).strip())


def causa(errore: BaseException) -> str:
    """Per chi sviluppa: tipo dell'eccezione e dove è nata (file:riga, funzione), più l'ultimo
    punto nel codice del progetto se è altrove. Senza il testo dell'eccezione."""
    righe = traceback.extract_tb(errore.__traceback__)

    def dove(f: traceback.FrameSummary) -> str:
        return f"{Path(f.filename).name}:{f.lineno} ({f.name})"

    testo = type(errore).__name__
    if righe:
        testo += f" in {dove(righe[-1])}"
        nostri = [f for f in righe if Path(f.filename).parent.name in ("agenti", "web", "tests")]
        if nostri and nostri[-1] is not righe[-1]:
            testo += f", da {dove(nostri[-1])}"
    return testo


def messaggio_errore(errore: Exception, passo: str = "") -> str:
    """Frase in italiano per l'utente (niente traccia dello stack, niente dati interni)."""
    if _leggibile(errore):
        return str(errore).strip()
    if passo == pipeline.PASSI[1]:
        # gli errori di Whisper non si nascondono: il loro testo serve a capire che cosa manca
        dettaglio = " ".join(str(errore).split())[:300] or type(errore).__name__
        return (f"La trascrizione con Whisper non è riuscita: {dettaglio}. Controlla che il "
                "modello Whisper sia scaricato nella cartella indicata da WHISPER_MODEL nel "
                "file .env e riprova.")
    dove = f" durante il passo «{passo}»" if passo else ""
    if passo == pipeline.PASSI[0]:
        controlla = "controlla il file audio (prova a esportarlo in m4a o mp3)"
    else:
        controlla = "controlla i dati del progetto (evento, rubrica, compiti e rischi)"
    return (f"L'analisi si è fermata per un errore imprevisto{dove}. Riprova; se succede di "
            f"nuovo, {controlla}.")


def avvia(parti_audio: Optional[list[tuple[bytes, str]]], data_riunione: str, ora: str = "", *,
          chiedi: Optional[Callable] = None, trascrittore: Optional[Callable] = None) -> int:
    """Avvia l'analisi in un thread e restituisce il numero di generazione."""
    global _stato, _passo, _errore, _proposta, _generazione, _diagnosi
    with _lock:
        _rifiuta_se_occupato()
        _generazione += 1
        generazione = _generazione
        _stato, _passo, _errore, _proposta, _diagnosi = IN_CORSO, "", "", None, ""
        t = threading.Thread(target=_lavora, name=f"analisi-{generazione}", daemon=True,
                             args=(generazione, parti_audio, data_riunione, ora, chiedi,
                                   trascrittore))
        _thread[:] = [x for x in _thread if x.is_alive()] + [t]
    t.start()
    return generazione


def _lavora(generazione: int, parti_audio, data_riunione: str, ora: str,
            chiedi: Optional[Callable], trascrittore: Optional[Callable]) -> None:
    global _stato, _passo, _errore, _proposta, _diagnosi
    ultimo_passo = [""]

    def avanzamento(nome: str) -> None:
        global _passo
        ultimo_passo[0] = nome
        with _lock:
            if generazione == _generazione:
                _passo = nome

    try:
        risultato = pipeline.esegui(parti_audio, data_riunione, ora, avanzamento=avanzamento,
                                    chiedi=chiedi, trascrittore=trascrittore)
    except Exception as errore:  # noqa: BLE001 — il thread non deve mai cadere
        frase = messaggio_errore(errore, ultimo_passo[0])
        perche = causa(errore)
        if not _leggibile(errore):   # il vero errore non sparisce: tipo e punto, senza il testo
            _log.error("Analisi fermata per un errore imprevisto al passo «%s»: %s",
                       ultimo_passo[0] or "prima dei passi", perche)
        with _lock:
            if generazione == _generazione:
                _stato, _errore, _proposta, _diagnosi = ERRORE, frase, None, perche
        return
    with _lock:
        if generazione == _generazione:  # un'analisi scartata non scrive nella successiva
            _stato, _errore, _proposta = PRONTA, "", risultato


def stato() -> dict:
    with _lock:
        return {"stato": _stato, "passo": _passo, "errore": _errore}


def diagnosi() -> str:
    """Tipo e punto dell'ultimo errore, per chi sviluppa (non per la pagina); "" se nessuno."""
    with _lock:
        return _diagnosi


def occupato() -> bool:
    """Vero con un'analisi in corso (per esempio: niente reset dei dati in quel momento)."""
    with _lock:
        return _stato == IN_CORSO


def proposta() -> Optional[Proposta]:
    with _lock:
        return _proposta


def imposta_proposta(p: Proposta, *, nuova: bool = False) -> None:
    """Sostituisce la proposta (revisione) o ne carica una salvata (`nuova=True`, paracadute).
    Rifiutata con un'analisi in corso; con `nuova=True` anche con una proposta pronta."""
    global _stato, _passo, _errore, _proposta, _generazione, _diagnosi
    with _lock:
        _rifiuta_se_occupato(anche_pronta=nuova)
        if nuova or _stato != PRONTA:
            _generazione += 1
            _passo = ""
        _stato, _errore, _proposta, _diagnosi = PRONTA, "", p, ""


def scarta() -> None:
    """Torna a fermo; un'analisi ancora in corso continua, ma il suo risultato si perde."""
    global _stato, _passo, _errore, _proposta, _generazione, _diagnosi
    with _lock:
        _generazione += 1
        _stato, _passo, _errore, _proposta, _diagnosi = FERMO, "", "", None, ""


def attendi(timeout: Optional[float] = None) -> bool:
    """Aspetta la fine dei thread avviati (test e chiusura). Vero se sono tutti finiti."""
    with _lock:
        threads = list(_thread)
    for t in threads:
        t.join(timeout)
    return not any(t.is_alive() for t in threads)
