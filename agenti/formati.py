"""Date e testo: una sola funzione per ogni direzione.

File: AAAA-MM-GG · a video ed email: gg-mm-aaaa · al modello: per esteso ("14 dicembre 2026").
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta
from difflib import SequenceMatcher
from functools import lru_cache

MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio",
        "agosto", "settembre", "ottobre", "novembre", "dicembre"]
GIORNI = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
VUOTI = {"", "null", "none", "nessuna", "nessuno", "n/a", "na", "-", "nan"}


def da_iso(testo: str | None) -> date | None:
    """AAAA-MM-GG → date; qualsiasi altro valore → None (mai eccezioni)."""
    if not testo or not isinstance(testo, str):
        return None
    testo = testo.strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", testo):
        return None
    try:
        return date.fromisoformat(testo)
    except ValueError:
        return None


def a_iso(giorno: date) -> str:
    return giorno.isoformat()


def a_video(testo: str | None) -> str:
    """AAAA-MM-GG → gg-mm-aaaa. Una data non valida si mostra così com'è."""
    giorno = da_iso(testo)
    if giorno is None:
        return (testo or "").strip()
    return giorno.strftime("%d-%m-%Y")


def da_video(testo: str | None) -> str | None:
    """gg-mm-aaaa (o gg/mm/aaaa) → AAAA-MM-GG; altrimenti None."""
    if not testo:
        return None
    m = re.fullmatch(r"\s*(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\s*", testo)
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
    except ValueError:
        return None


def per_esteso(testo: str | date | None, con_giorno: bool = False) -> str:
    """AAAA-MM-GG → "14 dicembre 2026" (con_giorno: "lunedì 14 dicembre 2026")."""
    giorno = testo if isinstance(testo, date) else da_iso(testo)
    if giorno is None:
        return (testo or "") if isinstance(testo, str) else ""
    base = f"{giorno.day} {MESI[giorno.month - 1]} {giorno.year}"
    return f"{GIORNI[giorno.weekday()]} {base}" if con_giorno else base


def pulisci_scadenza(valore: str | None) -> str | None:
    """"null", "none", "nessuna", "n/a", vuoto → None; il resto ripulito dagli spazi."""
    if valore is None:
        return None
    testo = str(valore).strip()
    if testo.lower() in VUOTI:
        return None
    return testo


def calendario_giorni(dal: str | date, giorni: int = 45) -> str:
    """Righe "giovedì 3 dicembre 2026 = 2026-12-03" per tradurre "venerdì 27" in una data."""
    inizio = dal if isinstance(dal, date) else da_iso(dal)
    if inizio is None:
        return ""
    righe = []
    for i in range(-7, giorni):
        g = inizio + timedelta(days=i)
        righe.append(f"{per_esteso(g, con_giorno=True)} = {g.isoformat()}")
    return "\n".join(righe)


def normalizza(testo: str | None) -> str:
    """Minuscole, senza accenti né punteggiatura, spazi singoli."""
    if not testo:
        return ""
    t = unicodedata.normalize("NFKD", testo)
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.lower()
    t = re.sub(r"[^\w\s]", " ", t)
    t = t.replace("_", " ")
    return re.sub(r"\s+", " ", t).strip()


def somiglianza(a: str | None, b: str | None) -> float:
    return SequenceMatcher(None, normalizza(a), normalizza(b)).ratio()


def contiene_parola(testo: str | None, parola: str | None) -> bool:
    """La parola (o frase) compare come parola intera, ignorando maiuscole e accenti."""
    p = normalizza(parola)
    if not p:
        return False
    return re.search(rf"(?<!\w){re.escape(p)}(?!\w)", normalizza(testo)) is not None


def parole(testo: str | None) -> list[str]:
    return normalizza(testo).split()


MESI_BREVI = ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"]
_FINE_FRASE = re.compile(r"(?<=[.!?])\s+")
_MESE_BREVE_FINALE = re.compile(rf"\b\d{{1,2}}\s+(?:{'|'.join(MESI_BREVI)}|sett)\.$", re.IGNORECASE)


def frasi(testo: str | None) -> list[str]:
    """Frasi di una riga di testo (fine frase: . ! ?). Un mese abbreviato con il punto
    ("12 dic. 2026") non chiude la frase."""
    pezzi = [f.strip() for f in _FINE_FRASE.split((testo or "").strip()) if f.strip()]
    risultato: list[str] = []
    for pezzo in pezzi:
        if risultato and _MESE_BREVE_FINALE.search(risultato[-1]):
            risultato[-1] = f"{risultato[-1]} {pezzo}"
        else:
            risultato.append(pezzo)
    return risultato


# ── versioni "severe" (sollevano ValueError) e funzioni aggiuntive ─────
def _come_data(valore: str | date | None) -> date | None:
    if isinstance(valore, date):
        return valore
    return da_iso(valore)


def leggi_iso(valore: str | date | None) -> date | None:
    """Come da_iso, ma accetta anche un oggetto date. Mai eccezioni."""
    return _come_data(valore)


def e_iso(valore: str | date | None) -> bool:
    """True se è una data valida (AAAA-MM-GG o date)."""
    return _come_data(valore) is not None


def iso_a_ita(valore: str | date) -> str:
    """AAAA-MM-GG (o date) → gg-mm-aaaa. Data non valida → ValueError."""
    giorno = _come_data(valore)
    if giorno is None:
        raise ValueError(f"Data non valida: {valore!r} (serve AAAA-MM-GG)")
    return giorno.strftime("%d-%m-%Y")


def ita_a_iso(valore: str) -> str:
    """gg-mm-aaaa (anche gg/mm/aaaa) → AAAA-MM-GG. Data non valida → ValueError."""
    risultato = da_video(valore)
    if risultato is None:
        raise ValueError(f"Data non valida: {valore!r} (serve gg-mm-aaaa)")
    return risultato


def data_estesa(valore: str | date, con_giorno: bool = False) -> str:
    """AAAA-MM-GG (o date) → "10 dicembre 2026" (con_giorno: "giovedì 10 dicembre 2026").
    Data non valida → ValueError. Per mostrare senza errori usa per_esteso."""
    giorno = _come_data(valore)
    if giorno is None:
        raise ValueError(f"Data non valida: {valore!r} (serve AAAA-MM-GG)")
    return per_esteso(giorno, con_giorno=con_giorno)


def mostra_data(valore: str | date | None) -> str:
    """Per lo schermo e le email: gg-mm-aaaa; vuoto → ""; non valida → com'è. Mai eccezioni."""
    if isinstance(valore, date):
        return valore.strftime("%d-%m-%Y")
    if valore is None:
        return ""
    return a_video(str(valore))


def normalizza_scadenza(valore: str | date | None) -> str | None:
    """"null", "none", "nessuna", "n/a", vuoto → None; data ISO valida → "AAAA-MM-GG";
    altro → il testo grezzo (ripulito dagli spazi), che giudicherà il validatore."""
    if isinstance(valore, date):
        return valore.isoformat()
    testo = pulisci_scadenza(valore)
    if testo is None:
        return None
    giorno = da_iso(testo)
    return giorno.isoformat() if giorno else testo


def normalizza_testo(testo: str | None) -> str:
    """Stessa cosa di normalizza: minuscole, senza accenti né punteggiatura, spazi singoli."""
    return normalizza(testo)


SOGLIA_CITAZIONE = 0.8


def _lettere_comuni(a: str, b: str) -> int:
    """Lettere in comune contando le ripetizioni (come quick_ratio di SequenceMatcher)."""
    conta: dict[str, int] = {}
    for c in b:
        conta[c] = conta.get(c, 0) + 1
    comuni = 0
    for c in a:
        if conta.get(c, 0) > 0:
            conta[c] -= 1
            comuni += 1
    return comuni


@lru_cache(maxsize=8192)
def somiglianza_citazione_norm(c: str, t: str, soglia: float = SOGLIA_CITAZIONE) -> float:
    """Somiglianza migliore (≥ soglia) della citazione c con un tratto di parole intere di t,
    su testi già normalizzati; 0 se sotto la soglia. Uguale a parole intere → 1.

    Si decide sempre con SequenceMatcher.ratio(); prima si saltano solo i tratti che di sicuro
    non arrivano alla soglia (real_quick_ratio e quick_ratio sono limiti superiori di ratio)."""
    if not c or not t:
        return 0.0
    if f" {c} " in f" {t} ":
        return 1.0
    # limite superiore per tutto il testo: con m lettere in comune nessun tratto supera 2m/(m+|c|)
    m = _lettere_comuni(c, t)
    if 2 * m < soglia * (m + len(c)):
        return 0.0
    lung, tw = len(c.split()), t.split()
    conta_c: dict[str, int] = {}
    for ch in c:
        conta_c[ch] = conta_c.get(ch, 0) + 1
    sm = SequenceMatcher(None, autojunk=False)
    sm.set_seq2(c)
    migliore = 0.0
    for dim in range(max(1, lung - 2), lung + 3):
        # quick_ratio di ogni tratto calcolato scorrendo: si toglie la parola a sinistra e si
        # aggiunge quella a destra (lettere in comune con c, contando le ripetizioni)
        conta_f: dict[str, int] = {}
        comuni = 0

        def cambia(pezzo: str, verso: int) -> None:
            nonlocal comuni
            for ch in pezzo:
                prima = conta_f.get(ch, 0)
                conta_f[ch] = prima + verso
                if verso > 0 and prima < conta_c.get(ch, 0):
                    comuni += 1
                elif verso < 0 and prima <= conta_c.get(ch, 0):
                    comuni -= 1

        primo = " ".join(tw[:dim])
        cambia(primo, 1)
        lunghezza = len(primo)
        for i in range(max(1, len(tw) - dim + 1)):
            if i:
                cambia(tw[i - 1] + " ", -1)
                cambia(" " + tw[i + dim - 1], 1)
                lunghezza += len(tw[i + dim - 1]) - len(tw[i - 1])
            limite = max(migliore, soglia)
            totale = lunghezza + len(c)
            if 2 * min(lunghezza, len(c)) < limite * totale or 2 * comuni < limite * totale:
                continue        # real_quick_ratio o quick_ratio sotto il limite: ratio lo è di sicuro
            sm.set_seq1(" ".join(tw[i:i + dim]))
            migliore = max(migliore, sm.ratio())
    return migliore if migliore >= soglia else 0.0


def somiglianza_citazione(citazione: str | None, testo: str | None,
                          soglia: float = SOGLIA_CITAZIONE) -> float:
    """Come somiglianza_citazione_norm, normalizzando prima citazione e testo."""
    return somiglianza_citazione_norm(normalizza(citazione), normalizza(testo), soglia)


def citazione_in_testo(citazione: str | None, testo: str | None,
                       soglia: float = SOGLIA_CITAZIONE) -> bool:
    """La citazione si trova nel testo (normalizzati): uguale a parole intere, oppure un tratto
    di parole intere con somiglianza ≥ soglia (tollera piccoli errori di trascrizione).
    È la stessa regola del validatore e del project manager."""
    return somiglianza_citazione(citazione, testo, soglia) >= soglia


def vero(valore) -> bool:
    """"sì", "si", "true", "1", "x", "yes" (o True) → True; il resto → False."""
    if isinstance(valore, bool):
        return valore
    return str(valore or "").strip().lower() in {"sì", "si", "true", "1", "x", "yes"}
