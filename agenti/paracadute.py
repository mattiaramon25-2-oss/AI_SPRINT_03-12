"""Paracadute per la demo: "Salva risultati" e "Carica risultati salvati".

I file stanno in <dati>/demo_cache/ come JSON. Contengono anche la trascrizione: si salva solo
perché lo sceglie l'utente. Nel nome non c'è una data AAAA-MM-GG, così la pulizia dei file più
vecchi di 7 giorni guarda il giorno del salvataggio (data di modifica del file).
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from pydantic import ValidationError

from agenti import archivio, config, formati
from agenti.stato import Proposta

VERSIONE = 1
_NOME_VALIDO = re.compile(r"^[A-Za-z0-9_-]+\.json$")


class ParacaduteErrore(Exception):
    """Errore del paracadute in parole chiare."""


def _cartella() -> Path:
    return config.cartella_dati() / "demo_cache"


def _nome_file(proposta: Proposta) -> str:
    base = proposta.id_riunione if archivio.id_riunione_valido(proposta.id_riunione) else "proposta"
    return f"{base}.json"


def salva(proposta: Proposta) -> Path:
    """Scrive la proposta (atomicamente) e restituisce il percorso del file."""
    destinazione = _cartella() / _nome_file(proposta)
    contenuto = {
        "versione": VERSIONE,
        "salvato_il": datetime.now().isoformat(timespec="microseconds"),
        "proposta": proposta.model_dump(mode="json"),
    }
    archivio.scrivi_testo_atomico(destinazione, json.dumps(contenuto, ensure_ascii=False, indent=2))
    return destinazione


def _leggi(percorso: Path) -> dict:
    try:
        dati = json.loads(percorso.read_text(encoding="utf-8"))
    except (OSError, ValueError) as errore:
        raise ParacaduteErrore(f"Il file salvato {percorso.name} non si legge.") from errore
    if not isinstance(dati, dict) or not isinstance(dati.get("proposta"), dict):
        raise ParacaduteErrore(f"Il file salvato {percorso.name} non si legge: formato sconosciuto.")
    return dati


def _ordinati() -> list[tuple[Path, dict]]:
    """File leggibili, dal più recente al più vecchio."""
    cartella = _cartella()
    if not cartella.is_dir():
        return []
    voci = []
    for p in cartella.glob("*.json"):
        try:
            dati = _leggi(p)
        except ParacaduteErrore:
            continue
        voci.append((str(dati.get("salvato_il", "")), p.stat().st_mtime_ns, p, dati))
    voci.sort(key=lambda v: (v[0], v[1]), reverse=True)
    return [(p, dati) for _, _, p, dati in voci]


def elenco() -> list[dict]:
    """Risultati salvati, dal più recente: nome del file, id della riunione, data gg-mm-aaaa."""
    risultato = []
    for p, dati in _ordinati():
        proposta = dati["proposta"]
        risultato.append({
            "nome": p.name,
            "id_riunione": str(proposta.get("id_riunione", "")),
            "data": formati.a_video(str(proposta.get("data", ""))),
        })
    return risultato


def carica(nome: Optional[str] = None) -> Proposta:
    """Ricarica una proposta salvata (l'ultima se `nome` è None)."""
    if nome is None:
        voci = _ordinati()
        if not voci:
            raise ParacaduteErrore("Nessun risultato salvato da caricare.")
        percorso, dati = voci[0]
    else:
        if not _NOME_VALIDO.fullmatch(nome or ""):
            raise ParacaduteErrore("Nome del risultato salvato non valido.")
        percorso = _cartella() / nome
        if not percorso.is_file():
            raise ParacaduteErrore(f"Nessun risultato salvato con il nome {nome}.")
        dati = _leggi(percorso)
    try:
        return Proposta.model_validate(dati["proposta"])
    except ValidationError as errore:
        raise ParacaduteErrore(f"Il file salvato {percorso.name} non si legge: "
                               "è di una versione diversa del programma.") from errore
