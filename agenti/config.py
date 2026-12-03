"""Configurazione letta al momento dell'uso (mai all'import): i test cambiano le cartelle."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE = Path(__file__).resolve().parent.parent
DURATA_MAX_S = 15 * 60  # 15 minuti, sul totale delle parti


def _carica() -> None:
    # override=False: le variabili già presenti (per esempio nei test) vincono sul .env
    load_dotenv(BASE / ".env", override=False)


def _env(nome: str, predefinito: str = "") -> str:
    _carica()
    return os.environ.get(nome, predefinito).strip()


def _cartella(variabile: str, predefinita: Path) -> Path:
    valore = _env(variabile)
    percorso = Path(valore) if valore else predefinita
    if not percorso.is_absolute():
        percorso = BASE / percorso
    return percorso


def cartella_dati() -> Path:
    return _cartella("RIUNIONE_DATI", BASE / "data")


def cartella_outbox() -> Path:
    return _cartella("RIUNIONE_OUTBOX", BASE / "outbox")


def cartella_prompt() -> Path:
    return BASE / "agenti" / "prompt"


def cartella_fixtures() -> Path:
    return BASE / "fixtures"


def leggi_prompt(nome: str) -> str:
    return (cartella_prompt() / f"{nome}.md").read_text(encoding="utf-8")


def nodi_finti() -> bool:
    return _env("RIUNIONE_NODI_FINTI") == "1"


# ── modello di linguaggio ──────────────────────────────────────────────
def llm_motore() -> str:
    return (_env("LLM", "anthropic") or "anthropic").lower()


def anthropic_chiave() -> str:
    return _env("ANTHROPIC_API_KEY")


def anthropic_indirizzo() -> str:
    """Indirizzo ufficiale. ANTHROPIC_BASE_URL di altri programmi NON vale: la chiave non va dirottata."""
    return _env("LLM_ANTHROPIC_URL") or "https://api.anthropic.com"


def openai_indirizzo() -> str:
    """Indirizzo ufficiale. OPENAI_BASE_URL di altri programmi NON vale."""
    return _env("LLM_OPENAI_URL") or "https://api.openai.com/v1"


def anthropic_modello() -> str:
    return _env("ANTHROPIC_MODEL", "claude-opus-5-5") or "claude-opus-5-5"


def llm_effort() -> str:
    valore = (_env("LLM_EFFORT", "low") or "low").lower()
    return valore if valore in {"low", "medium", "high", "xhigh", "max"} else "low"


def openai_chiave() -> str:
    return _env("OPENAI_API_KEY")


def openai_modello() -> str:
    return _env("OPENAI_MODEL")


def llm_timeout() -> float:
    try:
        return float(_env("LLM_TIMEOUT", "120") or 120)
    except ValueError:
        return 120.0


# ── trascrizione ───────────────────────────────────────────────────────
def whisper_modello() -> str:
    valore = _env("WHISPER_MODEL", "models/whisper-small") or "models/whisper-small"
    percorso = Path(valore)
    if not percorso.is_absolute() and (BASE / percorso).exists():
        return str(BASE / percorso)
    return valore


# ── email (solo Mailpit locale) ────────────────────────────────────────
def smtp_host() -> str:
    return _env("SMTP_HOST", "127.0.0.1") or "127.0.0.1"


def smtp_port() -> int:
    try:
        return int(_env("SMTP_PORT", "1025") or 1025)
    except ValueError:
        return 1025


# ── altre cartelle (sempre sotto la cartella dati letta al momento) ─────
def cartella_riunioni() -> Path:
    """Verbali approvati: <dati>/riunioni/<id>.json."""
    return cartella_dati() / "riunioni"


def cartella_demo_cache() -> Path:
    """Risultati salvati con "Salva risultati": <dati>/demo_cache/."""
    return cartella_dati() / "demo_cache"


# ── nomi alternativi (stessa funzione; valgono entrambi) ───────────────
carica_env = _carica
DURATA_MAX_SECONDI = DURATA_MAX_S
motore_llm = llm_motore
modello_anthropic = anthropic_modello
effort = llm_effort
modello_openai = openai_modello
timeout_llm = llm_timeout
modello_whisper = whisper_modello
