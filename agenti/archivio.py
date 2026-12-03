"""Archivio su CSV (`;`, utf-8-sig) e JSON, con scrittura atomica.

La cartella dati si legge a ogni chiamata (config.cartella_dati()), mai all'import.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Iterable

from agenti import config
from agenti.stato import (COLONNE_CLIENTI, COLONNE_FORNITORI, COLONNE_RISCHI, COLONNE_RUBRICA,
                          COLONNE_TASK, ClienteVip, Fornitore, Persona, Progetto, Rischio, Task)

SI = "sì"
MESSAGGIO_BLOCCATO = "Chiudi il file in Excel e riprova"


class FileBloccato(Exception):
    """Il file è aperto in un altro programma (di solito Excel)."""

    def __init__(self, percorso: Path | str):
        self.percorso = Path(percorso)
        self.file = self.percorso.name
        super().__init__(f"{MESSAGGIO_BLOCCATO}: {self.percorso.name}")


class ErroreArchivio(ValueError):
    """Dato non valido (messaggio in italiano chiaro)."""


def percorso(nome: str) -> Path:
    return config.cartella_dati() / nome


# ── scrittura atomica ──────────────────────────────────────────────────
def scrivi_testo_atomico(destinazione: Path, testo: str, encoding: str = "utf-8") -> None:
    destinazione = Path(destinazione)
    destinazione.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp_", dir=destinazione.parent)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as f:
            f.write(testo)
        try:
            os.replace(tmp, destinazione)
        except PermissionError as e:
            raise FileBloccato(destinazione) from e
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def verifica_scrivibile(destinazione: Path) -> None:
    """Solleva FileBloccato se il file esiste ed è aperto in modo esclusivo (Excel)."""
    destinazione = Path(destinazione)
    if not destinazione.exists():
        return
    try:
        with open(destinazione, "r+b"):
            pass
    except PermissionError as e:
        raise FileBloccato(destinazione) from e


# ── CSV generici ───────────────────────────────────────────────────────
def leggi_csv(nome: str, colonne: list[str]) -> list[dict]:
    """Righe come dizionari; colonne mancanti (CSV vecchi) = stringa vuota."""
    p = percorso(nome)
    if not p.exists():
        return []
    try:
        with open(p, encoding="utf-8-sig", newline="") as f:
            testo = f.read()
    except PermissionError as e:
        raise FileBloccato(p) from e
    lettore = csv.DictReader(io.StringIO(testo), delimiter=";")
    righe = []
    for riga in lettore:
        righe.append({c: (riga.get(c) or "").strip() for c in colonne})
    return [r for r in righe if any(r.values())]


def csv_testo(colonne: list[str], righe: Iterable[dict]) -> str:
    buf = io.StringIO()
    scrittore = csv.DictWriter(buf, fieldnames=colonne, delimiter=";", extrasaction="ignore",
                               lineterminator="\r\n")
    scrittore.writeheader()
    for r in righe:
        scrittore.writerow({c: ("" if r.get(c) is None else r.get(c)) for c in colonne})
    return buf.getvalue()


def scrivi_csv(nome: str, colonne: list[str], righe: Iterable[dict]) -> None:
    scrivi_testo_atomico(percorso(nome), csv_testo(colonne, righe), encoding="utf-8-sig")


# ── task e rischi ──────────────────────────────────────────────────────
def _bool(valore: str) -> bool:
    return (valore or "").strip().lower() in {"sì", "si", "true", "1", "x", "yes"}


def task_da_riga(r: dict) -> Task:
    dati = dict(r)
    dati["critico"] = _bool(r.get("critico", ""))
    dati["da_confermare"] = _bool(r.get("da_confermare", ""))
    dati["assegnatario_id"] = r.get("assegnatario_id") or "non_identificato"
    dati["stato"] = r.get("stato") or "aperto"
    dati["tipo"] = r.get("tipo") or "attivita"
    return Task(**dati)


def task_a_riga(t: Task) -> dict:
    r = t.model_dump()
    r["critico"] = SI if t.critico else ""
    r["da_confermare"] = SI if t.da_confermare else ""
    return r


def leggi_task() -> list[Task]:
    return [task_da_riga(r) for r in leggi_csv("task.csv", COLONNE_TASK) if r.get("id")]


def salva_task(task: list[Task]) -> None:
    scrivi_csv("task.csv", COLONNE_TASK, [task_a_riga(t) for t in task])


def leggi_rischi() -> list[Rischio]:
    righe = leggi_csv("rischi.csv", COLONNE_RISCHI)
    out = []
    for r in righe:
        if not r.get("id"):
            continue
        r["impatto"] = r.get("impatto") or "medio"
        r["stato"] = r.get("stato") or "aperto"
        out.append(Rischio(**r))
    return out


def salva_rischi(rischi: list[Rischio]) -> None:
    scrivi_csv("rischi.csv", COLONNE_RISCHI, [r.model_dump() for r in rischi])


def prossimo_id(prefisso: str, esistenti: Iterable[str], cifre: int = 3) -> str:
    massimo = 0
    for i in esistenti:
        if i and i.startswith(prefisso) and i[len(prefisso):].isdigit():
            massimo = max(massimo, int(i[len(prefisso):]))
    return f"{prefisso}{massimo + 1:0{cifre}d}"


# ── anagrafiche ────────────────────────────────────────────────────────
def leggi_rubrica() -> list[Persona]:
    return [Persona(**r) for r in leggi_csv("rubrica.csv", COLONNE_RUBRICA) if r.get("id")]


def salva_rubrica(persone: list[Persona]) -> None:
    scrivi_csv("rubrica.csv", COLONNE_RUBRICA, [p.model_dump() for p in persone])


def leggi_fornitori() -> list[Fornitore]:
    return [Fornitore(**r) for r in leggi_csv("fornitori.csv", COLONNE_FORNITORI) if r.get("id")]


def leggi_clienti_vip() -> list[ClienteVip]:
    return [ClienteVip(**r) for r in leggi_csv("clienti_vip.csv", COLONNE_CLIENTI) if r.get("id")]


def persona(rubrica: list[Persona], pid: str | None) -> Persona | None:
    for p in rubrica:
        if p.id == pid:
            return p
    return None


# ── evento ─────────────────────────────────────────────────────────────
def leggi_progetto() -> Progetto:
    p = percorso("progetto.json")
    if not p.exists():
        raise ErroreArchivio("Manca l'evento: imposta nome, luogo e data.")
    return Progetto(**json.loads(p.read_text(encoding="utf-8")))


def salva_progetto(progetto: Progetto) -> None:
    from agenti.formati import da_iso
    if not progetto.nome_evento.strip():
        raise ErroreArchivio("Il nome dell'evento non può essere vuoto.")
    if da_iso(progetto.data_evento) is None:
        raise ErroreArchivio("La data dell'evento deve essere una data valida.")
    scrivi_testo_atomico(percorso("progetto.json"),
                         json.dumps(progetto.model_dump(), ensure_ascii=False))


# ── verbali (data/riunioni/*.json) ─────────────────────────────────────
def cartella_riunioni() -> Path:
    return config.cartella_dati() / "riunioni"


_ID_VALIDO = re.compile(r"^[A-Za-z0-9_-]+$")


def id_riunione_valido(id_riunione: str) -> bool:
    """Solo lettere, cifre, '-' e '_' (niente percorsi come ../)."""
    return bool(id_riunione) and _ID_VALIDO.fullmatch(id_riunione) is not None


def salva_verbale(id_riunione: str, contenuto: dict) -> Path:
    if not id_riunione_valido(id_riunione):
        raise ErroreArchivio("Identificativo della riunione non valido.")
    destinazione = cartella_riunioni() / f"{id_riunione}.json"
    scrivi_testo_atomico(destinazione, json.dumps(contenuto, ensure_ascii=False, indent=2))
    return destinazione


def leggi_verbale(id_riunione: str) -> dict | None:
    if not id_riunione_valido(id_riunione):
        return None
    p = cartella_riunioni() / f"{id_riunione}.json"
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def elenco_riunioni() -> list[str]:
    cartella = cartella_riunioni()
    if not cartella.exists():
        return []
    return sorted(p.stem for p in cartella.glob("*.json"))


def esiste_verbale(id_riunione: str) -> bool:
    if not id_riunione_valido(id_riunione):
        return False
    return (cartella_riunioni() / f"{id_riunione}.json").exists()


# ── persone e reparti ──────────────────────────────────────────────────
def _rubrica(rubrica: list[Persona] | None) -> list[Persona]:
    return leggi_rubrica() if rubrica is None else rubrica


def reparto_di(persona_id: str | None, rubrica: list[Persona] | None = None) -> str:
    """Il reparto (ruolo in rubrica) della persona; "" se non c'è. Da usare nei motivi al posto del nome."""
    p = persona(_rubrica(rubrica), persona_id)
    return p.ruolo if p else ""


def nome_completo(persona_id: str | None, rubrica: list[Persona] | None = None) -> str:
    """"Nome Cognome" della persona; "" se non è in rubrica (mai l'id a video)."""
    p = persona(_rubrica(rubrica), persona_id)
    return p.nome_completo if p else ""


# ── id progressivi ─────────────────────────────────────────────────────
def prossimo_id_task(task: Iterable[Task]) -> str:
    """Primo id libero dopo il più alto: T001, T002, …"""
    return prossimo_id("T", [t.id for t in task])


def prossimo_id_rischio(rischi: Iterable[Rischio]) -> str:
    """Primo id libero dopo il più alto: R001, R002, …"""
    return prossimo_id("R", [r.id for r in rischi])


# ── controlli prima di scrivere e scrittura "tutto o niente" ───────────
def verifica_scrivibili(*nomi: str) -> None:
    """Solleva FileBloccato (ArchivioBloccato) per il primo file della cartella dati aperto in Excel.
    Da chiamare prima di qualsiasi invio."""
    for nome in nomi:
        verifica_scrivibile(percorso(nome))


def _leggi_byte(p: Path) -> bytes | None:
    if not p.exists():
        return None
    try:
        with open(p, "rb") as f:
            return f.read()
    except PermissionError as e:
        raise FileBloccato(p) from e


def _rimetti(p: Path, contenuto: bytes | None) -> None:
    """Rimette un file com'era (o lo toglie se prima non c'era). Al meglio delle possibilità."""
    try:
        if contenuto is None:
            if p.exists():
                p.unlink()
            return
        fd, tmp = tempfile.mkstemp(prefix=".tmp_", dir=p.parent)
        with os.fdopen(fd, "wb") as f:
            f.write(contenuto)
        try:
            os.replace(tmp, p)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
    except OSError:
        pass


def salva_tutto(task: list[Task], rischi: list[Rischio], id_riunione: str, verbale: dict) -> None:
    """Scrive task.csv, rischi.csv e il verbale insieme: tutto o niente.
    Se un passo fallisce (per esempio FileBloccato) rimette i file di prima e rilancia l'errore,
    così si può riprovare senza doppioni. Va chiamata prima di qualsiasi invio."""
    if not id_riunione_valido(id_riunione):
        raise ErroreArchivio("Identificativo della riunione non valido.")
    file_task = percorso("task.csv")
    file_rischi = percorso("rischi.csv")
    file_verbale = cartella_riunioni() / f"{id_riunione}.json"
    prima = {p: _leggi_byte(p) for p in (file_task, file_rischi, file_verbale)}
    verifica_scrivibili("task.csv", "rischi.csv")
    try:
        salva_task(task)
        salva_rischi(rischi)
        salva_verbale(id_riunione, verbale)
    except BaseException:
        for p, contenuto in prima.items():
            _rimetti(p, contenuto)
        raise


# ── nomi alternativi (stessa funzione; valgono entrambi) ───────────────
ArchivioBloccato = FileBloccato
EventoNonValido = ErroreArchivio
scrivi_task = salva_task
scrivi_rischi = salva_rischi
scrivi_progetto = salva_progetto
elenco_verbali = elenco_riunioni
