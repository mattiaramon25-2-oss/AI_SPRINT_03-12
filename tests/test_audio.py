"""Conversione audio: formati da telefono -> 16 kHz mono in memoria, limiti di durata."""
from __future__ import annotations

import io
import wave

import av
import numpy as np
import pytest

from agenti import audio, config

FREQ = 16000


def _wav(secondi: float, frequenza: int = FREQ, canali: int = 1, silenzio: bool = False) -> bytes:
    """WAV PCM 16 bit sintetico (veloce anche per durate lunghe)."""
    n = int(secondi * frequenza)
    if silenzio:
        campioni = np.zeros(n * canali, dtype=np.int16)
    else:
        t = np.arange(n, dtype=np.float32) / frequenza
        onda = (np.sin(2 * np.pi * 440 * t) * 8000).astype(np.int16)
        campioni = np.repeat(onda, canali)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(canali)
        w.setsampwidth(2)
        w.setframerate(frequenza)
        w.writeframes(campioni.tobytes())
    return buf.getvalue()


def _codifica(formato: str, codec: str, frequenza: int, layout: str = "mono", secondi: float = 2.0) -> bytes:
    """Audio compresso sintetico in memoria con av (sinusoide)."""
    try:
        av.codec.Codec(codec, "w")
    except Exception:  # codec assente in questa build di av
        pytest.skip(f"Codificatore {codec} non disponibile in av: caso non verificabile qui.")
    canali = 2 if layout == "stereo" else 1
    n = int(secondi * frequenza)
    t = np.arange(n, dtype=np.float32) / frequenza
    onda = (np.sin(2 * np.pi * 440 * t) * 8000).astype(np.int16)
    intreccio = np.repeat(onda, canali).reshape(1, -1)
    buf = io.BytesIO()
    uscita = av.open(buf, mode="w", format=formato)
    flusso = uscita.add_stream(codec, rate=frequenza, layout=layout)
    cornice = av.AudioFrame.from_ndarray(intreccio, format="s16", layout=layout)
    cornice.sample_rate = frequenza
    for pacchetto in flusso.encode(cornice):
        uscita.mux(pacchetto)
    for pacchetto in flusso.encode(None):
        uscita.mux(pacchetto)
    uscita.close()
    return buf.getvalue()


# ── formati da telefono ────────────────────────────────────────────────
FORMATI = [
    ("mp3", "mp3", "libmp3lame", 44100, "stereo"),
    ("m4a", "ipod", "aac", 44100, "stereo"),
    ("aac", "adts", "aac", 22050, "mono"),
    ("ogg", "ogg", "libvorbis", 44100, "stereo"),
    ("opus", "ogg", "libopus", 48000, "mono"),
    ("amr", "amr", "libopencore_amrnb", 8000, "mono"),
    ("3gp", "3gp", "libopencore_amrnb", 8000, "mono"),
    ("webm", "webm", "libopus", 48000, "stereo"),
]


@pytest.mark.parametrize("estensione,formato,codec,frequenza,layout", FORMATI, ids=[f[0] for f in FORMATI])
def test_formati_da_telefono_diventano_16khz_mono(estensione, formato, codec, frequenza, layout):
    dati = _codifica(formato, codec, frequenza, layout, secondi=2.0)
    risultato = audio.converti(dati, f"nota.{estensione}")
    assert isinstance(risultato, np.ndarray)
    assert risultato.dtype == np.float32
    assert risultato.ndim == 1
    assert audio.durata_s(risultato) == pytest.approx(2.0, abs=0.15)
    assert np.abs(risultato).max() > 0.05  # c'è davvero il suono


def test_wav_stereo_44khz_diventa_mono_16khz():
    risultato = audio.converti(_wav(3.0, frequenza=44100, canali=2), "registrazione.wav")
    assert risultato.dtype == np.float32 and risultato.ndim == 1
    assert len(risultato) == pytest.approx(3 * FREQ, abs=200)


def test_mp3_diventa_wav_16khz_mono():
    risultato = audio.converti(_codifica("mp3", "libmp3lame", 44100, "stereo", 1.5), "voce.mp3")
    wav = audio.a_wav(risultato)
    with wave.open(io.BytesIO(wav), "rb") as w:
        assert w.getframerate() == 16000
        assert w.getnchannels() == 1
        assert w.getsampwidth() == 2
        assert w.getnframes() == len(risultato)


def test_a_wav_si_rilegge_uguale():
    originale = audio.converti(_wav(1.0), "a.wav")
    riletto = audio.converti(audio.a_wav(originale), "b.wav")
    assert len(riletto) == len(originale)
    assert np.allclose(riletto, originale, atol=1e-3)


def test_durata_in_secondi():
    assert audio.durata_s(np.zeros(16000 * 5, dtype=np.float32)) == pytest.approx(5.0)


# ── file vuoti o illeggibili ───────────────────────────────────────────
def test_file_vuoto_rifiutato_con_messaggio_chiaro():
    with pytest.raises(audio.AudioErrore, match="m4a o mp3"):
        audio.converti(b"", "vuoto.m4a")


def test_file_illeggibile_rifiutato_con_messaggio_chiaro():
    with pytest.raises(audio.AudioErrore, match="m4a o mp3"):
        audio.converti(b"questo non e un audio" * 50, "finto.mp3")


def test_errore_non_di_decodifica_non_viene_nascosto(monkeypatch):
    def guasto(*args, **kwargs):
        raise RuntimeError("guasto interno diverso dalla decodifica")
    monkeypatch.setattr(audio.av, "open", guasto)
    with pytest.raises(RuntimeError, match="guasto interno"):
        audio.converti(_wav(1.0), "a.wav")


# ── limiti di durata ───────────────────────────────────────────────────
def test_limite_e_15_minuti():
    assert config.DURATA_MAX_S == 15 * 60


def test_audio_di_16_minuti_rifiutato():
    with pytest.raises(audio.AudioErrore, match="15 minuti"):
        audio.converti(_wav(16 * 60, silenzio=True), "lunga.wav")


def test_audio_di_15_minuti_accettato():
    risultato = audio.converti(_wav(15 * 60, silenzio=True), "giusta.wav")
    assert audio.durata_s(risultato) == pytest.approx(15 * 60, abs=0.5)


def test_parti_unite_in_ordine():
    unito = audio.converti_parti([(_wav(2.0), "uno.wav"), (_wav(3.0), "due.wav")])
    assert unito.dtype == np.float32 and unito.ndim == 1
    assert audio.durata_s(unito) == pytest.approx(5.0, abs=0.05)


def test_due_parti_da_8_minuti_rifiutate():
    parti = [(_wav(8 * 60, silenzio=True), "prima.wav"), (_wav(8 * 60, silenzio=True), "seconda.wav")]
    with pytest.raises(audio.AudioErrore, match="15 minuti"):
        audio.converti_parti(parti)


def test_una_parte_oltre_il_limite_rifiutata_con_il_suo_nome():
    parti = [(_wav(1.0), "breve.wav"), (_wav(16 * 60, silenzio=True), "lunghissima.wav")]
    with pytest.raises(audio.AudioErrore, match="lunghissima.wav"):
        audio.converti_parti(parti)


def test_parte_illeggibile_indicata_per_nome():
    with pytest.raises(audio.AudioErrore, match="rotta.mp3"):
        audio.converti_parti([(_wav(1.0), "buona.wav"), (b"spazzatura" * 30, "rotta.mp3")])


def test_nessuna_parte_rifiutata():
    with pytest.raises(audio.AudioErrore):
        audio.converti_parti([])


# ── audio veri della demo (file sintetici nel progetto) ────────────────
def _audio_vero(nome: str) -> bytes:
    from pathlib import Path
    percorso = Path(__file__).resolve().parent.parent / "audio" / nome
    if not percorso.exists():
        pytest.skip(f"Audio di prova {nome} assente.")
    return percorso.read_bytes()


@pytest.mark.parametrize("nome,durata", [("riunione_test.mp3", 54.67), ("riunione_test.m4a", 54.71)])
def test_audio_vero_mp3_e_m4a_diventa_16khz_mono(nome, durata):
    risultato = audio.converti(_audio_vero(nome), nome)
    assert risultato.dtype == np.float32 and risultato.ndim == 1
    assert audio.durata_s(risultato) == pytest.approx(durata, abs=0.3)
    assert np.abs(risultato).max() > 0.05
    assert np.abs(risultato).max() <= 1.5  # float normalizzato, non interi a 16 bit


def test_mp3_e_m4a_veri_hanno_la_stessa_durata():
    mp3 = audio.converti(_audio_vero("riunione_test.mp3"), "a.mp3")
    m4a = audio.converti(_audio_vero("riunione_test.m4a"), "a.m4a")
    assert audio.durata_s(mp3) == pytest.approx(audio.durata_s(m4a), abs=0.3)


def test_audio_vero_tagliato_a_meta_resta_leggibile_o_rifiutato_con_messaggio():
    dati = _audio_vero("riunione_test.mp3")
    try:
        risultato = audio.converti(dati[: len(dati) // 2], "troncato.mp3")
    except audio.AudioErrore as errore:
        assert "m4a o mp3" in str(errore)
    else:
        assert 10 < audio.durata_s(risultato) < 54


def test_contenitore_senza_audio_rifiutato():
    """Un contenitore valido ma con solo dati non audio (qui: un flusso video vuoto) va rifiutato."""
    buf = io.BytesIO()
    try:
        uscita = av.open(buf, mode="w", format="matroska")
        uscita.add_stream("mpeg4", rate=1)
        uscita.close()
    except av.error.FFmpegError:
        pytest.skip("Impossibile creare un contenitore senza audio con questa build di av.")
    with pytest.raises(audio.AudioErrore, match="m4a o mp3"):
        audio.converti(buf.getvalue(), "solo_video.mkv")


# ── controllo della durata, separato dalla decodifica ──────────────────
def test_controlla_durata_accetta_15_minuti_esatti():
    audio.controlla_durata(15 * 60, "giusta.m4a")  # nessun errore


def test_controlla_durata_rifiuta_oltre_15_minuti_con_il_nome():
    with pytest.raises(audio.AudioErrore, match=r"lunga\.m4a.*15 minuti"):
        audio.controlla_durata(15 * 60 + 5, "lunga.m4a")


def test_controlla_durata_sul_totale_delle_parti():
    with pytest.raises(audio.AudioErrore, match="insieme.*15 minuti"):
        audio.controlla_durata(16 * 60, totale=True)
    audio.controlla_durata(14 * 60, totale=True)


def test_controlla_durata_legge_il_limite_al_momento_della_chiamata(monkeypatch):
    monkeypatch.setattr(config, "DURATA_MAX_S", 60)
    with pytest.raises(audio.AudioErrore, match="1 minut"):
        audio.controlla_durata(90, "breve.mp3")


def test_messaggi_senza_codici_tecnici():
    try:
        audio.converti(b"\x00\x01garbage" * 100, "nota.amr")
    except audio.AudioErrore as errore:
        testo = str(errore)
    assert "Errno" not in testo and "Invalid data" not in testo
    assert "nota.amr" in testo


def _wav_con_titolo(titolo: bytes, secondi: float = 1.0) -> bytes:
    """WAV valido con un blocco LIST/INFO 'INAM' (titolo) scritto così com'è, come fanno molti
    registratori di Windows (per esempio in cp1252)."""
    base = _wav(secondi)
    fmt_e_dati = base[12:]                                # dopo "RIFF<dim>WAVE"
    valore = titolo + b"\x00"
    if len(valore) % 2:
        valore += b"\x00"
    inam = b"INAM" + len(valore).to_bytes(4, "little") + valore
    lista = b"LIST" + (4 + len(inam)).to_bytes(4, "little") + b"INFO" + inam
    # fmt prima, poi LIST, poi data (ordine dei registratori)
    dim_fmt = int.from_bytes(fmt_e_dati[4:8], "little")
    fmt, dati = fmt_e_dati[:8 + dim_fmt], fmt_e_dati[8 + dim_fmt:]
    corpo = b"WAVE" + fmt + lista + dati
    return b"RIFF" + len(corpo).to_bytes(4, "little") + corpo


def test_wav_con_metadati_non_utf8_si_converte():
    """§6.1: un WAV riproducibile con il titolo in cp1252 («Riunione è qui») si converte;
    i metadati non servono alla conversione."""
    risultato = audio.converti(_wav_con_titolo("Riunione è qui".encode("cp1252")), "r.wav")
    assert risultato.dtype == np.float32
    assert abs(audio.durata_s(risultato) - 1.0) < 0.05


def test_wav_con_metadati_utf8_si_converte_uguale():
    risultato = audio.converti(_wav_con_titolo("Riunione è qui".encode("utf-8")), "r.wav")
    assert abs(audio.durata_s(risultato) - 1.0) < 0.05
