"""Conversione audio: qualsiasi formato da telefono o microfono -> 16 kHz mono, tutto in memoria.

Formati previsti: m4a, mp3, wav, aac, ogg, opus, amr, 3gp, webm. Niente file su disco.
Si catturano solo gli errori di decodifica di av: un altro guasto resta visibile com'è.
"""
from __future__ import annotations

import io
import wave

import av
import numpy as np

from agenti import config

FREQUENZA = 16000
TOLLERANZA_S = 1.0  # margine per il riempimento dei codec: 15:00 esatti restano accettati
FORMATI = ("m4a", "mp3", "wav", "aac", "ogg", "opus", "amr", "3gp", "webm")
_CONSIGLIO = "esportalo in m4a o mp3 e riprova"


class AudioErrore(Exception):
    """Audio vuoto, illeggibile o troppo lungo: il messaggio si mostra così com'è."""


def _etichetta(nome: str) -> str:
    return f"«{nome}»" if nome else "L'audio"


def _limite_a_parole() -> str:
    """Il limite letto al momento della chiamata, in parole: "15 minuti", "1 minuto", "90 secondi"."""
    limite = int(config.DURATA_MAX_S)
    if limite % 60:
        return f"{limite} secondi"
    minuti = limite // 60
    return "1 minuto" if minuti == 1 else f"{minuti} minuti"


def controlla_durata(secondi: float, nome: str = "", *, totale: bool = False) -> None:
    """Solleva AudioErrore se `secondi` supera il limite (config.DURATA_MAX_S, più una piccola tolleranza).

    Con totale=True il messaggio parla delle parti messe insieme (il limite vale sul totale)."""
    if secondi <= config.DURATA_MAX_S + TOLLERANZA_S:
        return
    if totale:
        raise AudioErrore(
            f"Le parti insieme durano più di {_limite_a_parole()}, il limite sul totale: "
            "togli una parte o accorciale."
        )
    raise AudioErrore(
        f"{_etichetta(nome)} dura più di {_limite_a_parole()}, il limite massimo: "
        "accorcialo o dividilo in parti più brevi."
    )


def _decodifica(dati: bytes, nome: str, limite_s: float) -> np.ndarray:
    """Decodifica e ricampiona; si ferma appena supera `limite_s` (+ tolleranza)."""
    if not dati:
        raise AudioErrore(f"{_etichetta(nome)}: il file è vuoto. {_CONSIGLIO.capitalize()}.")
    massimo = int((limite_s + TOLLERANZA_S) * FREQUENZA)
    pezzi: list[np.ndarray] = []
    totale = 0
    try:
        # metadati (titolo, autore…) non servono: scritti non in UTF-8, come fanno molti
        # registratori di Windows, farebbero fallire l'apertura di un file riproducibile
        with av.open(io.BytesIO(dati), mode="r", metadata_errors="ignore") as contenitore:
            if not contenitore.streams.audio:
                raise AudioErrore(f"{_etichetta(nome)}: il file non contiene audio. {_CONSIGLIO.capitalize()}.")
            ricampionatore = av.AudioResampler(format="flt", layout="mono", rate=FREQUENZA)
            for cornice in contenitore.decode(audio=0):
                for uscita in ricampionatore.resample(cornice):
                    pezzo = uscita.to_ndarray().reshape(-1)
                    pezzi.append(pezzo)
                    totale += len(pezzo)
                if totale > massimo:
                    break
            if totale <= massimo:
                for uscita in ricampionatore.resample(None):
                    pezzo = uscita.to_ndarray().reshape(-1)
                    pezzi.append(pezzo)
                    totale += len(pezzo)
    except av.error.FFmpegError as errore:
        raise AudioErrore(
            f"{_etichetta(nome)}: non riesco a leggere questo audio. {_CONSIGLIO.capitalize()}."
        ) from errore
    if totale == 0:
        raise AudioErrore(f"{_etichetta(nome)}: non contiene suono leggibile. {_CONSIGLIO.capitalize()}.")
    return np.concatenate(pezzi).astype(np.float32, copy=False)


def converti(dati: bytes, nome: str = "") -> np.ndarray:
    """Un file audio (bytes) -> campioni float32, 16 kHz, mono. Rifiuta oltre il limite di durata."""
    risultato = _decodifica(dati, nome, config.DURATA_MAX_S)
    controlla_durata(durata_s(risultato), nome)
    return risultato


def converti_parti(parti: list[tuple[bytes, str]]) -> np.ndarray:
    """Più parti (bytes, nome) -> un solo audio unito, nell'ordine dato. Limite sul totale."""
    if not parti:
        raise AudioErrore(f"Nessun audio ricevuto: carica almeno un file ({_CONSIGLIO}).")
    pezzi: list[np.ndarray] = []
    totale_s = 0.0
    for dati, nome in parti:
        pezzo = converti(dati, nome)  # rifiuta già una parte oltre il limite, con il suo nome
        totale_s += durata_s(pezzo)
        controlla_durata(totale_s, totale=True)
        pezzi.append(pezzo)
    return np.concatenate(pezzi).astype(np.float32, copy=False)


def a_wav(audio: np.ndarray) -> bytes:
    """Campioni float32 16 kHz mono -> WAV PCM 16 bit in memoria (per il riascolto)."""
    campioni = np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0)
    interi = np.round(campioni * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(FREQUENZA)
        w.writeframes(interi.tobytes())
    return buf.getvalue()


def durata_s(audio: np.ndarray) -> float:
    """Durata in secondi di campioni a 16 kHz."""
    return len(audio) / FREQUENZA
