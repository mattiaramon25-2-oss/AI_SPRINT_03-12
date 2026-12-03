"""Riservatezza all'avvio: una volta per sessione, via le citazioni e i salvataggi più vecchi di 7 giorni.

- task.csv e rischi.csv: si svuota la citazione delle righe con `aggiornato_il` più vecchio di 7 giorni;
- data/demo_cache/: si cancellano i salvataggi più vecchi di 7 giorni (data nel nome, altrimenti
  la data dell'ultima modifica del file) e le sottocartelle rimaste vuote.
Un CSV aperto in Excel o che non si legge (per esempio risalvato da Excel non in UTF-8) non è
un errore: la pulizia lo dice in una frase e riprova alla volta dopo; l'avvio non si ferma.
Nessuna ricerca e nessuna statistica per persona: qui si cancella soltanto.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path

from agenti import archivio, config
from agenti.formati import da_iso

GIORNI_MASSIMI = 7
_DATA_NEL_NOME = re.compile(r"(\d{4}-\d{2}-\d{2})")

_fatta = False


class _Illeggibile(Exception):
    """Interno: il CSV non si legge (non UTF-8, righe non valide)."""


def reset_sessione() -> None:
    """Fa ripartire la pulizia alla prossima chiamata (per i test e per una nuova sessione)."""
    global _fatta
    _fatta = False


def _vecchio(giorno: date | None, oggi: date) -> bool:
    return giorno is not None and (oggi - giorno).days > GIORNI_MASSIMI


def _svuota(righe: list, oggi: date) -> int:
    n = 0
    for r in righe:
        if r.citazione and _vecchio(da_iso(r.aggiornato_il), oggi):
            r.citazione = ""
            n += 1
    return n


def _pulisci_csv(nome: str, oggi: date) -> int:
    # funzioni dell'archivio cercate al momento (così si possono sostituire nei test)
    if nome == "task.csv":
        leggi, salva = archivio.leggi_task, archivio.salva_task
    else:
        leggi, salva = archivio.leggi_rischi, archivio.salva_rischi
    try:
        righe = leggi()
    except archivio.FileBloccato:
        raise
    except (ValueError, OSError) as e:   # per esempio risalvato da Excel non in UTF-8
        raise _Illeggibile(nome) from e
    n = _svuota(righe, oggi)
    if n:
        archivio.verifica_scrivibile(archivio.percorso(nome))
        salva(righe)
    return n


def _giorno_file(percorso: Path) -> date | None:
    m = _DATA_NEL_NOME.search(percorso.name)
    if m:
        giorno = da_iso(m.group(1))
        if giorno is not None:
            return giorno
    try:
        return datetime.fromtimestamp(percorso.stat().st_mtime).date()
    except OSError:
        return None


def _pulisci_cache(oggi: date) -> tuple[int, list[str]]:
    cartella = config.cartella_demo_cache()
    if not cartella.is_dir():
        return 0, []
    cancellati, falliti = 0, []
    for f in sorted(cartella.rglob("*")):
        if not f.is_file() or not _vecchio(_giorno_file(f), oggi):
            continue
        try:
            f.unlink()
            cancellati += 1
        except OSError:
            falliti.append(f.name)
    # sottocartelle rimaste vuote, dalla più profonda (la cartella demo_cache resta)
    for d in sorted((d for d in cartella.rglob("*") if d.is_dir()),
                    key=lambda d: len(d.parts), reverse=True):
        try:
            d.rmdir()
        except OSError:
            pass  # non vuota o in uso: resta
    return cancellati, falliti


def pulisci(oggi: str) -> dict:
    """oggi: AAAA-MM-GG. Restituisce che cosa è stato fatto; mai eccezioni per un CSV bloccato
    o che non si legge.

    Chiavi: eseguita (bool), citazioni_svuotate, file_cancellati, bloccati (CSV aperti in Excel),
    illeggibili (CSV che non si leggono), non_cancellati (nomi dei file), messaggio (frase per
    le persone).
    """
    global _fatta
    esito = {"eseguita": False, "citazioni_svuotate": 0, "file_cancellati": 0, "bloccati": [],
             "illeggibili": [], "non_cancellati": [], "messaggio": ""}
    if _fatta:
        esito["messaggio"] = "Pulizia già fatta in questa sessione."
        return esito

    giorno = da_iso(oggi)
    if giorno is None:
        esito["messaggio"] = (f"Pulizia non fatta: la data \"{oggi}\" non è valida "
                              "(serve anno-mese-giorno). Riprova alla prossima sessione.")
        return esito

    for nome in ("task.csv", "rischi.csv"):
        try:
            esito["citazioni_svuotate"] += _pulisci_csv(nome, giorno)
        except archivio.FileBloccato:
            esito["bloccati"].append(nome)
        except _Illeggibile:
            esito["illeggibili"].append(nome)

    esito["file_cancellati"], esito["non_cancellati"] = _pulisci_cache(giorno)

    if esito["bloccati"] or esito["illeggibili"]:
        frasi = []
        if esito["bloccati"]:
            frasi.append(f"{archivio.MESSAGGIO_BLOCCATO}: {', '.join(esito['bloccati'])}.")
        if esito["illeggibili"]:
            frasi.append(f"Non riesco a leggere {', '.join(esito['illeggibili'])}: salvalo da "
                         "Excel come «CSV UTF-8 (delimitato da virgole)».")
        esito["messaggio"] = " ".join(frasi + ["La pulizia delle citazioni vecchie riproverà la "
                                               "prossima volta."])
    else:
        _fatta = True
        esito["eseguita"] = True
        esito["messaggio"] = (f"Pulizia fatta: {esito['citazioni_svuotate']} citazioni vecchie svuotate, "
                              f"{esito['file_cancellati']} salvataggi vecchi cancellati.")
    if esito["non_cancellati"]:
        esito["messaggio"] += f" Non riesco a cancellare: {', '.join(esito['non_cancellati'])}."
    return esito
