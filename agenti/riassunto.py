"""Riassunto: verbale composto in codice + sintesi del modello (max 3 frasi, 60 parole).

Il modello non riceve mai lo stato dell'evento: lo scrive solo il codice, aggiornato.
Una frase della sintesi che parla dello stato si mette da parte in codice, mai in silenzio:
`scrivi_sintesi(..., messe_da_parte=lista)` o `togli_frasi_stato` restituiscono le frasi tolte.
Il controllo di date e nomi lo fa `validatore.controlla_sintesi`, collegato dalla pipeline.
"""
from __future__ import annotations

import re
from typing import Callable

from agenti import archivio, config, llm
from agenti.formati import a_video, contiene_parola, da_video, frasi, normalizza, parole, per_esteso
from agenti.stato import (NON_IDENTIFICATO, Analisi, Modifiche, Persona, Rischio, RispostaSintesi,
                          Task, Verbale)

MAX_FRASI = 3
MAX_PAROLE = 60
DA_CONFERMARE = " (da confermare)"
DA_ASSEGNARE = "Da assegnare"
MOTIVO_STATO = "parla dello stato dell'evento, che scrive solo il codice"

_DATA_VIDEO = re.compile(r"\b(\d{2}-\d{2}-\d{4})\b")
# Righe da non passare mai al modello (stato dell'evento o semaforo).
_RIGA_STATO = re.compile(r"stato dell.evento|semaforo|\bnon_pronto\b|\ba_rischio\b", re.IGNORECASE)
# Frasi (testo normalizzato) che parlano dello stato in ogni caso.
_FRASE_STATO = re.compile(r"\b(?:semaforo|non pronto|stato complessivo|stato generale|tutto pronto"
                          r"|tutto (?:e|sara|sembra) pronto)\b")
# "stato / situazione di <evento>": l'evento è "evento", "progetto", "fiera" o una parola del suo nome.
_DI = r"(?:dell |della |dello |del |dei |degli |di )?"
_PAROLE_EVENTO = ["evento", "eventi", "progetto", "fiera"]
# Frasi che lo fanno se nominano anche l'evento o se il soggetto è "noi" ("Siamo quasi pronti").
_GIUDIZIO = re.compile(r"\b(?:pront[oaie]|a rischio|in linea con i tempi|in ritardo|critic[oaie]"
                       r"|arancione|verde|rosso)\b")
_NOI = re.compile(r"\b(?:siamo|saremo)\b")


# ── verbale ────────────────────────────────────────────────────────────
def _nome(rubrica: list[Persona], pid: str | None) -> str | None:
    if not pid or pid == NON_IDENTIFICATO:
        return None
    p = archivio.persona(rubrica, pid)
    return p.nome_completo if p else None


def riga_task(t: Task, rubrica: list[Persona]) -> str:
    """"Nome Cognome: titolo (entro gg-mm-aaaa)" più "(da confermare)" se serve.
    Una data non valida si mostra così com'è."""
    chi = _nome(rubrica, t.assegnatario_id)
    riga = f"{chi or DA_ASSEGNARE}: {t.titolo.strip()}"
    if t.scadenza.strip():
        riga += f" (entro {a_video(t.scadenza.strip())})"
    if t.stato == "completato":
        riga += " (completato)"
    if t.da_confermare and chi:
        riga += DA_CONFERMARE
    return riga


def componi_verbale(task: list[Task], rischi: list[Rischio], analisi: Analisi,
                    presenti: list[str], rubrica: list[Persona], modifiche: Modifiche) -> Verbale:
    """Verbale dalla tabella corretta (task e rischi con le modifiche già applicate).
    Entrano i task nuovi e quelli toccati in questa riunione, i rischi nuovi e quelli risolti."""
    partecipanti: list[str] = []
    for pid in presenti:
        n = _nome(rubrica, pid)
        if n and n not in partecipanti:
            partecipanti.append(n)

    di_questa = {t.id for t in modifiche.task_nuovi}
    di_questa.update(modifiche.task_citati)
    di_questa.update(a.id for a in modifiche.aggiornamenti)
    di_questa.update(modifiche.riassegnati)
    di_questa.update(modifiche.scadenze)
    di_questa.update(modifiche.confermati)
    righe_task = [riga_task(t, rubrica) for t in task if t.id in di_questa]
    in_tabella = {t.id for t in task}
    righe_task += [riga_task(t, rubrica) for t in modifiche.task_nuovi if t.id not in in_tabella]

    per_id = {r.id: r for r in rischi}
    righe_rischi: list[str] = []
    for nuovo in modifiche.rischi_nuovi:
        r = per_id.get(nuovo.id, nuovo)
        if r.stato != "risolto":
            righe_rischi.append(f"{r.descrizione.strip()} (impatto {r.impatto})")
    visti: set[str] = set()
    for risolto in modifiche.rischi_risolti:
        r = per_id.get(risolto.id)
        if r is not None and risolto.id not in visti:
            visti.add(risolto.id)
            righe_rischi.append(f"Risolto: {r.descrizione.strip()}")

    domande = []
    for d in analisi.domande_aperte:
        chi = _nome(rubrica, d.responsabile_id)
        domande.append(f"{d.domanda.strip()} (risponde {chi})" if chi else d.domanda.strip())

    return Verbale(partecipanti=partecipanti, decisioni=[d.testo.strip() for d in analisi.decisioni],
                   task=righe_task, rischi=righe_rischi, domande_aperte=domande)


# ── righe per il modello ───────────────────────────────────────────────
def _date_per_esteso(testo: str) -> str:
    """gg-mm-aaaa → "14 dicembre 2026": il modello leggerebbe 10-12 come 12 ottobre."""
    def sostituisci(m: re.Match) -> str:
        iso = da_video(m.group(1))
        return per_esteso(iso) if iso else m.group(1)
    return _DATA_VIDEO.sub(sostituisci, testo)


def _task_per_modello(riga: str) -> str:
    """"(da confermare)" per esteso, altrimenti il modello scrive che il compito è confermato."""
    if riga.endswith(DA_CONFERMARE) and ": " in riga:
        chi, cosa = riga[: -len(DA_CONFERMARE)].split(": ", 1)
        return f"{cosa}: assegnato a {chi}, che deve ancora confermare di occuparsene"
    return riga


def base_sintesi(verbale: Verbale, novita: list[str]) -> list[str]:
    """Righe per il modello: novità prima, "da confermare" per esteso, date per esteso,
    mai lo stato dell'evento."""
    righe = [f"Novità: {n}" for n in novita]
    righe += [f"Decisione: {d}" for d in verbale.decisioni]
    righe += [f"Compito: {_task_per_modello(t)}" for t in verbale.task]
    for r in verbale.rischi:
        if r.startswith("Risolto: "):
            righe.append(f"Rischio risolto: {r[len('Risolto: '):]}")
        else:
            righe.append(f"Rischio: {r}")
    righe += [f"Domanda aperta: {d}" for d in verbale.domande_aperte]
    return [_date_per_esteso(r) for r in righe if r.strip() and not _RIGA_STATO.search(r)]


def novita_per_sintesi(task_prima: list[Task], rischi_prima: list[Rischio],
                       modifiche: Modifiche, rubrica: list[Persona]) -> list[str]:
    """Compiti aggiornati o riassegnati e rischi risolti, uno per id. Reparto, mai il nome."""
    task_per_id = {t.id: t for t in task_prima}
    rischi_per_id = {r.id: r for r in rischi_prima}
    novita: list[str] = []
    visti: set[str] = set()
    for agg in modifiche.aggiornamenti:
        t = task_per_id.get(agg.id)
        if t is None or agg.id in visti:
            continue
        visti.add(agg.id)
        etichetta = {"completato": "completato", "bloccato": "bloccato"}.get(agg.stato, "in corso")
        riga = f"Compito {etichetta}: {t.titolo.strip()}"
        if agg.scadenza and agg.scadenza != t.scadenza and agg.stato != "completato":
            riga += f", nuova scadenza {per_esteso(agg.scadenza)}"
        novita.append(riga)
    for tid, pid in modifiche.riassegnati.items():
        t = task_per_id.get(tid)
        if t is None or tid in visti:
            continue
        visti.add(tid)
        reparto = archivio.reparto_di(pid, rubrica)
        novita.append(f"Compito riassegnato: {t.titolo.strip()}"
                      + (f" (reparto {reparto})" if reparto else ""))
    risolti: set[str] = set()
    for rr in modifiche.rischi_risolti:
        r = rischi_per_id.get(rr.id)
        if r is None or rr.id in risolti:
            continue
        risolti.add(rr.id)
        novita.append(f"Rischio risolto: {r.descrizione.strip()}")
    return novita


# ── controllo in codice della sintesi ──────────────────────────────────
def _frasi(testo: str) -> list[str]:
    return frasi(" ".join((testo or "").split()))


def parla_dello_stato(frase: str, nome_evento: str = "") -> bool:
    """La frase giudica lo stato dell'evento (pronto, a rischio, critico, semaforo…)?
    "Pronto" o "a rischio" detto di un compito ("le brochure sono pronte") non lo è."""
    norm = normalizza(frase)
    if _FRASE_STATO.search(norm):
        return True
    evento = _PAROLE_EVENTO + [p for p in parole(nome_evento) if len(p) >= 4]
    nomi = "|".join(re.escape(p) for p in evento)
    if re.search(rf"\b(?:stato|situazione) {_DI}(?:{nomi})\b", norm):
        return True
    if not _GIUDIZIO.search(norm):
        return False
    return bool(_NOI.search(norm)) or any(contiene_parola(norm, p) for p in evento)


def togli_frasi_stato(testo: str, nome_evento: str = "") -> tuple[str, list[str]]:
    """(testo senza le frasi sullo stato dell'evento, frasi tolte): lo stato lo scrive il codice."""
    tenute, tolte = [], []
    for frase in _frasi(testo):
        (tolte if parla_dello_stato(frase, nome_evento) else tenute).append(frase)
    return " ".join(tenute), tolte


def _sintesi_fissa(righe: list[str]) -> str:
    """Sintesi senza modello (nodi finti): conteggi e prima novità."""
    conta = {"Decisione": 0, "Compito": 0, "Rischio": 0}
    for r in righe:
        for chiave in conta:
            if r.startswith(f"{chiave}:"):
                conta[chiave] += 1
    frasi = [f"La riunione ha prodotto {conta['Decisione']} decisioni, {conta['Compito']} compiti "
             f"e {conta['Rischio']} rischi aperti"]
    novita = [r[len("Novità: "):] for r in righe if r.startswith("Novità: ")]
    if novita:
        prima = re.sub(r"[.!?]", "", novita[0])
        frasi.insert(0, " ".join(prima.split()[:25]))
    return ". ".join(frasi) + "."


def scrivi_sintesi(righe: list[str], *, chiedi: Callable | None = None,
                   messe_da_parte: list[dict] | None = None, nome_evento: str = "") -> str:
    """Sintesi del modello (massimo 3 frasi e 60 parole). LLMErrore si propaga: decide chi chiama.

    Con `messe_da_parte` (una lista) le frasi sullo stato dell'evento e quelle oltre i limiti
    (3 frasi, 60 parole, anche se la frase è una sola) non entrano nella sintesi e si aggiungono
    alla lista come {"frase", "motivo"}: decide una persona. La pipeline e
    `revisione.riscrivi_sintesi` la passano sempre, poi applicano `validatore.controlla_sintesi`.
    Senza `messe_da_parte` restituisce il testo del modello (spazi ripuliti) senza togliere nulla
    e senza questi controlli: nessuna frase sparisce in silenzio, ma chi chiama deve controllarla.
    """
    if not righe:
        return ""
    if config.nodi_finti():
        testo = _sintesi_fissa(righe)
    else:
        chiedi = chiedi or llm.chiedi
        utente = "Dati della riunione già estratti:\n" + "\n".join(f"- {r}" for r in righe)
        # file del prompt mancante: LLMErrore con una frase leggibile, come gli errori del modello
        testo = chiedi(llm.leggi_prompt("riassunto"), utente, RispostaSintesi).sintesi
    if messe_da_parte is None:
        return " ".join(testo.split())

    da_parte: list[dict] = []
    tenute: list[str] = []
    for frase in _frasi(testo):
        if parla_dello_stato(frase, nome_evento):
            da_parte.append({"frase": frase, "motivo": MOTIVO_STATO})
        elif len(tenute) >= MAX_FRASI:
            da_parte.append({"frase": frase, "motivo": f"la sintesi ha al massimo {MAX_FRASI} frasi"})
        else:
            tenute.append(frase)
    while tenute and len(" ".join(tenute).split()) > MAX_PAROLE:   # anche una frase sola
        da_parte.append({"frase": tenute.pop(),
                         "motivo": f"la sintesi ha al massimo {MAX_PAROLE} parole"})
    messe_da_parte.extend(da_parte)
    return " ".join(tenute)
