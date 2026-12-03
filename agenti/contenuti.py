"""Contenuti: bozze delle email dei task (scritte dal modello) e inviti personalizzati.

Bozze solo per i task email nuovi o già aperti e citati di nuovo, se la loro email non è ancora
partita; al massimo 2 per riunione, massimo 120 parole, segnaposto [Nome cliente], firma del
mittente. Un errore del modello salta la bozza, la riunione prosegue.
La pipeline non invia nulla: prepara bozze che una persona sceglie all'approvazione.
"""
from __future__ import annotations

import re
from typing import Callable, Iterable

from agenti import archivio, config, llm
from agenti.formati import a_video, normalizza, per_esteso
from agenti.stato import BozzaEmail, ClienteVip, Modifiche, Persona, Progetto, RispostaEmail, Task

MAX_BOZZE = 2
MAX_PAROLE = 120
SEGNAPOSTO = "[Nome cliente]"
_PAROLE_CLIENTI = re.compile(r"\b(?:client[ei]|vip|invit\w*)\b")


# ── quali task ricevono una bozza ──────────────────────────────────────
def email_task_inviate() -> set[str]:
    """Id dei task la cui email è già partita (voce "email_task_inviate" dei verbali salvati)."""
    inviate: set[str] = set()
    for id_riunione in archivio.elenco_riunioni():
        verbale = archivio.leggi_verbale(id_riunione) or {}
        inviate.update(str(i) for i in verbale.get("email_task_inviate") or [])
    return inviate


def task_da_scrivere(modifiche: Modifiche, task_esistenti: list[Task],
                     gia_inviate: Iterable[str] | None = None) -> list[Task]:
    """Task email nuovi, poi task email già aperti citati di nuovo in questa riunione,
    esclusi quelli completati (anche in questa riunione) e quelli con l'email già partita."""
    gia_inviate = set(gia_inviate or ())
    completati_ora = {a.id for a in modifiche.aggiornamenti if a.stato == "completato"}
    per_id = {t.id: t for t in task_esistenti}
    scelti: list[Task] = []
    visti: set[str] = set()
    candidati = list(modifiche.task_nuovi) + [per_id[i] for i in modifiche.task_citati if i in per_id]
    for t in candidati:
        if t.id in visti:
            continue
        visti.add(t.id)
        if (t.tipo == "email" and t.stato != "completato" and t.id not in completati_ora
                and t.id not in gia_inviate):
            scelti.append(t)
    return scelti


# ── bozze ──────────────────────────────────────────────────────────────
def parla_di_clienti(task: Task) -> bool:
    """Il task riguarda i clienti VIP (clienti, VIP, invito/inviti…)?"""
    return _PAROLE_CLIENTI.search(normalizza(f"{task.titolo} {task.descrizione}")) is not None


def _firma(persona: Persona | None, progetto: Progetto) -> str:
    if persona is None:
        return f"L'organizzazione di {progetto.nome_evento}"
    ruolo = persona.ruolo.strip()
    return f"{persona.nome_completo} — {ruolo}" if ruolo else persona.nome_completo


def _richiesta(task: Task, progetto: Progetto, firma: str, per_clienti: bool) -> str:
    """Al modello solo ciò che serve: niente id, niente indirizzi email, date per esteso."""
    righe = [f"Task: {task.titolo.strip()}"]
    if task.descrizione.strip():
        righe.append(f"Descrizione: {task.descrizione.strip()}")
    if task.scadenza.strip():
        righe.append(f"Scadenza del task: {per_esteso(task.scadenza)}")
    righe.append(f"Evento: {progetto.nome_evento}")
    righe.append(f"Data dell'evento: {per_esteso(progetto.data_evento)}")
    if progetto.luogo.strip():
        righe.append(f"Luogo: {progetto.luogo.strip()}")
    righe.append(f"Mittente (firma): {firma}")
    if per_clienti:
        righe.append(f"Destinatari: clienti VIP; usa {SEGNAPOSTO} per il nome del destinatario.")
    righe.append(f"Massimo {MAX_PAROLE} parole.")
    return "\n".join(righe)


def _testo_fisso(task: Task, progetto: Progetto, firma: str) -> RispostaEmail:
    """Bozza senza modello (nodi finti)."""
    luogo = progetto.luogo.strip()
    dove = f" a {luogo}" if luogo else ""
    titolo = task.titolo.strip()
    cosa = titolo[:1].lower() + titolo[1:]
    corpo = (f"Gentile {SEGNAPOSTO},\n\n"
             f"le scriviamo per {cosa}, in vista di {progetto.nome_evento} del "
             f"{a_video(progetto.data_evento)}{dove}.\n\n"
             f"Restiamo a disposizione per qualsiasi informazione.\n\n"
             f"Cordiali saluti,\n{firma}")
    return RispostaEmail(oggetto=f"{titolo} — {progetto.nome_evento}", corpo=corpo)


def _completa(corpo: str, firma: str, nome_firma: str, per_clienti: bool) -> str:
    """Segnaposto e firma garantiti in codice, se il modello li ha dimenticati."""
    corpo = corpo.strip()
    if per_clienti and SEGNAPOSTO not in corpo:
        corpo = f"Gentile {SEGNAPOSTO},\n\n{corpo}"
    if nome_firma not in corpo:
        corpo = f"{corpo}\n\n{firma}"
    return corpo


def bozze_task(task_email: list[Task], progetto: Progetto, rubrica: list[Persona],
               clienti: list[ClienteVip], *, chiedi: Callable | None = None,
               ) -> tuple[list[BozzaEmail], list[str]]:
    """Una bozza per task (al massimo 2). Restituisce (bozze, avvisi in parole chiare)."""
    bozze: list[BozzaEmail] = []
    avvisi: list[str] = []
    if not task_email:
        return bozze, avvisi
    chiedi = chiedi or llm.chiedi
    finti = config.nodi_finti()
    for task in task_email[:MAX_BOZZE]:
        persona = archivio.persona(rubrica, task.assegnatario_id)
        firma = _firma(persona, progetto)
        nome_firma = persona.nome_completo if persona else firma
        per_clienti = parla_di_clienti(task)
        if finti:
            risposta = _testo_fisso(task, progetto, firma)
        else:
            try:
                risposta = chiedi(config.leggi_prompt("contenuti"),
                                  _richiesta(task, progetto, firma, per_clienti), RispostaEmail)
            except llm.LLMErrore as errore:
                avvisi.append(f"Bozza per «{task.titolo}» non preparata: {errore}")
                continue
        corpo = _completa(risposta.corpo, firma, nome_firma, per_clienti)
        if len(corpo.split()) > MAX_PAROLE:
            avvisi.append(f"La bozza per «{task.titolo}» supera {MAX_PAROLE} parole: "
                          f"accorciala prima di inviarla.")
        bozze.append(BozzaEmail(
            rif_id=task.id,
            tipo="task",
            destinatari=[c.email.strip() for c in clienti if c.email.strip()] if per_clienti else [],
            oggetto=risposta.oggetto.strip() or task.titolo.strip(),
            corpo=corpo,
            mittente=(persona.email.strip() or None) if persona else None,
        ))
    for task in task_email[MAX_BOZZE:]:
        avvisi.append(f"Bozza per «{task.titolo}» non preparata: al massimo {MAX_BOZZE} "
                      f"email per riunione, scrivila a mano se serve.")
    return bozze, avvisi


# ── inviti all'approvazione ────────────────────────────────────────────
def inviti_personalizzati(bozza: BozzaEmail, clienti: list[ClienteVip]) -> list[BozzaEmail]:
    """Un'email per cliente VIP con un indirizzo, con nome e cognome al posto del segnaposto.
    La bozza di partenza non cambia."""
    inviti = []
    for c in clienti:
        email = c.email.strip()
        if not email:
            continue
        nome = f"{c.nome} {c.cognome}".strip()
        inviti.append(BozzaEmail(
            rif_id=bozza.rif_id,
            tipo="invito",
            destinatari=[email],
            oggetto=bozza.oggetto.replace(SEGNAPOSTO, nome),
            corpo=bozza.corpo.replace(SEGNAPOSTO, nome),
            mittente=bozza.mittente,
        ))
    return inviti
