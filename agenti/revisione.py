"""Passo ②: una persona corregge la proposta, una casella alla volta.

Ogni correzione restituisce una nuova Proposta (l'originale non cambia) con semaforo e verbale
ricalcolati dalla tabella corretta: task e rischi salvati + modifiche corrette. Niente si scrive
su disco e niente si invia: lo fa solo l'approvazione.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Callable, Optional

from pydantic import ValidationError

from agenti import archivio, llm, project_manager, readiness, riassunto, validatore
from agenti.formati import da_iso
from agenti.stato import (Accantonato, AggiornamentoTask, Modifiche, Persona, Proposta, Readiness,
                          Rischio, Task, Verbale, NON_IDENTIFICATO)

ANNO_MINIMO = 2020
CAMPI_TASK = ("titolo", "assegnatario_id", "scadenza", "critico", "tipo", "descrizione")
TIPI_TASK = ("email", "attivita")
STATI_AGGIORNAMENTO = ("in_corso", "completato", "bloccato")
DECISIONI = ("", "togli", "tieni")
AVVISO_SINTESI = ("Compiti o rischi sono cambiati dopo la sintesi: premi «Riscrivi la sintesi» "
                  "per aggiornarla.")
_DATA = re.compile(r"\d{4}-\d{2}-\d{2}")


class CorrezioneErrore(ValueError):
    """Correzione non valida: il messaggio è una frase chiara, senza codici interni."""


# ── piccoli aiuti ──────────────────────────────────────────────────────
def chiave_email(rif_id: str, destinatari: list[str], tipo: str = "") -> str:
    """Le email si riconoscono per compito + destinatari, mai per posizione. Il tipo distingue
    le email della riunione con lo stesso riferimento (stato e verbale alla Direzione)."""
    elenco = sorted(d.strip().lower() for d in destinatari if d and d.strip())
    prefisso = f"{tipo}:" if tipo else ""
    return f"{prefisso}{rif_id}|{','.join(elenco)}"


def data_valida(valore) -> str:
    """"" oppure AAAA-MM-GG dal 2020 in poi; altrimenti CorrezioneErrore."""
    testo = str(valore or "").strip()
    if not testo:
        return ""
    errore = CorrezioneErrore(f"Data non valida: scrivi il giorno come AAAA-MM-GG, "
                              f"dal {ANNO_MINIMO} in poi.")
    if not _DATA.fullmatch(testo):
        raise errore
    try:
        giorno = date.fromisoformat(testo)
    except ValueError:
        raise errore from None
    if giorno.year < ANNO_MINIMO:
        raise errore
    return giorno.isoformat()


def _vero_falso(valore) -> bool:
    if isinstance(valore, bool):
        return valore
    testo = str(valore or "").strip().lower()
    if testo in {"sì", "si", "true", "1"}:
        return True
    if testo in {"no", "false", "0", ""}:
        return False
    raise CorrezioneErrore("Il valore di «critico» deve essere sì o no.")


def _testo(azione: dict, chiave: str) -> str:
    valore = azione.get(chiave)
    return "" if valore is None else str(valore).strip()


def _persona_valida(pid: str, rubrica: list[Persona]) -> str:
    if archivio.persona(rubrica, pid) is None:
        raise CorrezioneErrore("La persona scelta non è nella rubrica.")
    return pid


def _prossimo_accantonato(accantonati: list[Accantonato]) -> str:
    numeri = [int(a.id[1:]) for a in accantonati if a.id[1:].isdigit()]
    return f"A{max(numeri, default=0) + 1}"


def modifiche_effettive(proposta: Proposta, task_salvati: list[Task],
                        rischi_salvati: list[Rischio]) -> Modifiche:
    """Le modifiche come entreranno nel piano: le voci messe da parte con "Aggiungi lo stesso"
    diventano task o rischi nuovi; quelle non decise o tolte non contano."""
    mod = proposta.modifiche.model_copy(deep=True)
    id_task = {t.id for t in task_salvati} | {t.id for t in mod.task_nuovi}
    id_rischi = {r.id for r in rischi_salvati} | {r.id for r in mod.rischi_nuovi}
    for a in mod.accantonati:
        if a.decisione != "tieni" or not a.riga:
            continue
        try:
            if a.tipo == "task":
                t = Task.model_validate(a.riga)
                if not t.id or t.id in id_task:
                    t.id = archivio.prossimo_id("T", id_task)
                id_task.add(t.id)
                mod.task_nuovi.append(t)
            elif a.tipo == "rischio":
                r = Rischio.model_validate(a.riga)
                if not r.id or r.id in id_rischi:
                    r.id = archivio.prossimo_id("R", id_rischi)
                id_rischi.add(r.id)
                mod.rischi_nuovi.append(r)
        except ValidationError:
            continue
    mod.accantonati = []
    return mod


def presenti_effettivi(proposta: Proposta) -> list[str]:
    presenti = list(dict.fromkeys(proposta.presenti))
    for a in proposta.modifiche.accantonati:
        pid = str(a.riga.get("persona_id", "")) if a.riga else ""
        if a.tipo == "presenza" and a.decisione == "tieni" and pid and pid not in presenti:
            presenti.append(pid)
    return presenti


def sintesi_finale(proposta: Proposta) -> str:
    """La sintesi più le frasi messe da parte che una persona ha deciso di tenere."""
    frasi = [proposta.verbale.sintesi.strip()] if proposta.verbale.sintesi.strip() else []
    for a in proposta.modifiche.accantonati:
        if a.tipo == "frase" and a.decisione == "tieni":
            frase = str(a.riga.get("frase", "") if a.riga else "").strip() or a.titolo.strip()
            if frase:
                frasi.append(frase)
    return " ".join(frasi)


def citati(modifiche: Modifiche) -> set[str]:
    """Task citati, aggiornati o toccati a mano in questa riunione."""
    ids = set(modifiche.task_citati)
    ids.update(a.id for a in modifiche.aggiornamenti)
    ids.update(modifiche.riassegnati)
    ids.update(modifiche.scadenze)
    ids.update(t.id for t in modifiche.task_nuovi)
    return ids


def _stato_corrente(proposta: Proposta):
    """Task e rischi salvati, modifiche effettive, tabella corretta, rubrica ed evento."""
    task_salvati = archivio.leggi_task()
    rischi_salvati = archivio.leggi_rischi()
    rubrica = archivio.leggi_rubrica()
    progetto = archivio.leggi_progetto()
    mod = modifiche_effettive(proposta, task_salvati, rischi_salvati)
    task, rischi = project_manager.applica_modifiche(task_salvati, rischi_salvati, mod, proposta.data)
    return task_salvati, rischi_salvati, mod, task, rischi, rubrica, progetto


def _base_sintesi(verbale: Verbale, task_salvati, rischi_salvati, mod, rubrica) -> list[str]:
    novita = riassunto.novita_per_sintesi(task_salvati, rischi_salvati, mod, rubrica)
    return riassunto.base_sintesi(verbale, novita)


# ── ricalcolo ──────────────────────────────────────────────────────────
def ricalcola(proposta: Proposta) -> Proposta:
    """Semaforo e verbale dalla proposta corretta; la nota e la sintesi restano."""
    p = proposta.model_copy(deep=True)
    task_salvati, rischi_salvati, mod, task, rischi, rubrica, progetto = _stato_corrente(p)
    nota = p.semaforo.nota if p.semaforo is not None else ""
    p.semaforo = readiness.calcola_semaforo(task, rischi, p.analisi.domande_aperte, rubrica,
                                            progetto, p.data, citati(mod), nota)
    verbale = riassunto.componi_verbale(task, rischi, p.analisi, presenti_effettivi(p), rubrica, mod)
    verbale.sintesi = p.verbale.sintesi
    p.verbale = verbale
    base = _base_sintesi(verbale, task_salvati, rischi_salvati, mod, rubrica)
    superata = bool(p.verbale.sintesi.strip()) and base != p.base_sintesi
    p.da_verificare = [d for d in p.da_verificare if d != AVVISO_SINTESI]
    if superata:
        p.da_verificare.append(AVVISO_SINTESI)
    return p


def sintesi_superata(proposta: Proposta) -> bool:
    """Vero se compiti o rischi sono cambiati dopo che la sintesi è stata scritta."""
    if not proposta.verbale.sintesi.strip():
        return False
    task_salvati, rischi_salvati, mod, task, rischi, rubrica, _ = _stato_corrente(proposta)
    verbale = riassunto.componi_verbale(task, rischi, proposta.analisi, presenti_effettivi(proposta),
                                        rubrica, mod)
    return _base_sintesi(verbale, task_salvati, rischi_salvati, mod, rubrica) != proposta.base_sintesi


def buchi(proposta: Proposta) -> list[dict]:
    """Caselle da riempire: "Chi?" per i compiti senza responsabile, "Quale giorno?" senza data."""
    task_salvati, _, mod, task, _, rubrica, _ = _stato_corrente(proposta)
    di_questa = citati(mod)
    risultato = []
    for t in task:
        if t.id not in di_questa or t.stato == "completato":
            continue
        if archivio.persona(rubrica, t.assegnatario_id) is None:
            risultato.append({"id": t.id, "campo": "assegnatario_id", "domanda": "Chi?",
                              "titolo": t.titolo})
        if not t.scadenza.strip() or da_iso(t.scadenza) is None:
            risultato.append({"id": t.id, "campo": "scadenza", "domanda": "Quale giorno?",
                              "titolo": t.titolo})
    return risultato


# ── sintesi (una chiamata al modello, solo se premuto) ─────────────────
def riscrivi_sintesi(proposta: Proposta, *, chiedi: Optional[Callable] = None) -> Proposta:
    p = ricalcola(proposta)
    task_salvati, rischi_salvati, mod, _, _, rubrica, _ = _stato_corrente(p)
    base = _base_sintesi(p.verbale, task_salvati, rischi_salvati, mod, rubrica)
    try:
        grezza = riassunto.scrivi_sintesi(base, chiedi=chiedi or llm.chiedi)
    except llm.LLMErrore as errore:
        p.da_verificare.append(f"Sintesi non riscritta: {errore}")
        return p
    pulita, tolte = validatore.controlla_sintesi(grezza, p.verbale, rubrica)
    p.modifiche.accantonati = [a for a in p.modifiche.accantonati if a.tipo != "frase"]
    for frase in tolte:
        motivo = (validatore.motivo_frase(frase, p.verbale, rubrica)
                  or "La frase non corrisponde ai dati del verbale.")
        p.modifiche.accantonati.append(Accantonato(
            id=_prossimo_accantonato(p.modifiche.accantonati), tipo="frase", titolo=frase,
            motivo=motivo, riga={"frase": frase}))
    p.verbale.sintesi = pulita
    p.base_sintesi = base
    return ricalcola(p)


# ── correzioni ─────────────────────────────────────────────────────────
def _impegno_a_voce(p: Proposta, t: Task, pid: str) -> bool:
    """Vero se dall'analisi risulta che la persona ha preso a voce proprio questo compito."""
    for e in p.analisi.task:
        stesso = (t.citazione.strip() and e.citazione.strip() == t.citazione.strip()) \
            or e.titolo.strip().lower() == t.titolo.strip().lower()
        if stesso and e.assegnatario_id == pid:
            return True
    return False


def _task_nuovo(p: Proposta, tid: str) -> Optional[Task]:
    return next((t for t in p.modifiche.task_nuovi if t.id == tid), None)


def _assegna(p: Proposta, t: Task, valore: str, rubrica: list[Persona]) -> None:
    if valore in ("", NON_IDENTIFICATO):
        t.assegnatario_id = NON_IDENTIFICATO
        t.da_confermare = False
        return
    t.assegnatario_id = _persona_valida(valore, rubrica)
    t.da_confermare = not _impegno_a_voce(p, t, valore)   # lo decide il server, mai la pagina


def _modifica_campo(p: Proposta, t: Task, campo: str, valore, rubrica: list[Persona]) -> None:
    if campo == "titolo":
        titolo = str(valore or "").strip()
        if not titolo:
            raise CorrezioneErrore("Il titolo del compito non può essere vuoto.")
        t.titolo = titolo
    elif campo == "assegnatario_id":
        _assegna(p, t, str(valore or "").strip(), rubrica)
    elif campo == "scadenza":
        t.scadenza = data_valida(valore)
    elif campo == "critico":
        t.critico = _vero_falso(valore)
    elif campo == "tipo":
        tipo = str(valore or "").strip()
        if tipo not in TIPI_TASK:
            raise CorrezioneErrore("Il tipo del compito deve essere email o attività.")
        t.tipo = tipo
    elif campo == "descrizione":
        t.descrizione = str(valore or "").strip()
    else:
        raise CorrezioneErrore("Questo campo del compito non si può modificare.")


def _riassegna(p: Proposta, tid: str, pid: str, rubrica: list[Persona], salvati: dict[str, Task]):
    nuovo = _task_nuovo(p, tid)
    if nuovo is not None:
        _assegna(p, nuovo, pid, rubrica)
        return
    t = salvati.get(tid)
    if t is None:
        raise CorrezioneErrore("Il compito da riassegnare non c'è più.")
    if pid in ("", NON_IDENTIFICATO):
        raise CorrezioneErrore("Scegli la persona a cui riassegnare il compito.")
    _persona_valida(pid, rubrica)
    if pid == t.assegnatario_id:
        p.modifiche.riassegnati.pop(tid, None)
    else:
        p.modifiche.riassegnati[tid] = pid


def _scadenza(p: Proposta, tid: str, valore, salvati: dict[str, Task]) -> None:
    data = data_valida(valore)
    nuovo = _task_nuovo(p, tid)
    if nuovo is not None:
        nuovo.scadenza = data
        return
    if tid not in salvati:
        raise CorrezioneErrore("Il compito non c'è più.")
    if data:
        p.modifiche.scadenze[tid] = data
    else:
        p.modifiche.scadenze.pop(tid, None)


def correggi(proposta: Proposta, azione: dict) -> Proposta:
    """Applica UNA correzione e ricalcola. Azione storta → CorrezioneErrore (frase chiara)."""
    if not isinstance(azione, dict):
        raise CorrezioneErrore("Correzione non valida.")
    p = proposta.model_copy(deep=True)
    rubrica = archivio.leggi_rubrica()
    salvati = {t.id: t for t in archivio.leggi_task()}
    tipo = _testo(azione, "azione")
    tid = _testo(azione, "id")
    mod = p.modifiche

    if tipo == "modifica_task":
        campo = _testo(azione, "campo")
        if campo not in CAMPI_TASK:
            raise CorrezioneErrore("Questo campo del compito non si può modificare.")
        nuovo = _task_nuovo(p, tid)
        if nuovo is not None:
            _modifica_campo(p, nuovo, campo, azione.get("valore"), rubrica)
        elif tid in salvati and campo == "assegnatario_id":
            _riassegna(p, tid, _testo(azione, "valore"), rubrica, salvati)
        elif tid in salvati and campo == "scadenza":
            _scadenza(p, tid, azione.get("valore"), salvati)
        elif tid in salvati:
            raise CorrezioneErrore("Di un compito già nel piano si cambiano solo responsabile, "
                                   "scadenza e stato.")
        else:
            raise CorrezioneErrore("Il compito da modificare non c'è più.")

    elif tipo == "aggiungi_task":
        titolo = _testo(azione, "titolo")
        if not titolo:
            raise CorrezioneErrore("Scrivi il titolo del compito.")
        nuovo_id = archivio.prossimo_id("T", list(salvati) + [t.id for t in mod.task_nuovi])
        t = Task(id=nuovo_id, titolo=titolo, riunione_origine=p.id_riunione)
        for campo in ("assegnatario_id", "scadenza", "critico", "tipo", "descrizione"):
            if campo in azione and azione[campo] is not None:
                _modifica_campo(p, t, campo, azione[campo], rubrica)
        mod.task_nuovi.append(t)

    elif tipo == "togli_task":
        if _task_nuovo(p, tid) is None:
            raise CorrezioneErrore("Il compito da togliere non c'è più.")
        mod.task_nuovi = [t for t in mod.task_nuovi if t.id != tid]
        p.bozze = [b for b in p.bozze if b.rif_id != tid]           # porta via la sua email
        for r in mod.rischi_nuovi:                                  # e non è più un'azione
            if r.azione_id == tid:
                r.azione_id = ""

    elif tipo == "riassegna":
        _riassegna(p, tid, _testo(azione, "persona_id"), rubrica, salvati)

    elif tipo == "scadenza":
        _scadenza(p, tid, azione.get("valore"), salvati)

    elif tipo == "stato_aggiornamento":
        stato = _testo(azione, "stato")
        if stato not in STATI_AGGIORNAMENTO:
            raise CorrezioneErrore("Lo stato deve essere in corso, completato o bloccato.")
        esistenti = [a for a in mod.aggiornamenti if a.id == tid]
        if esistenti:
            for a in esistenti:
                a.stato = stato
        elif tid in salvati:
            mod.aggiornamenti.append(AggiornamentoTask(id=tid, stato=stato))
        else:
            raise CorrezioneErrore("Il compito da aggiornare non c'è più.")

    elif tipo == "togli_aggiornamento":
        if not any(a.id == tid for a in mod.aggiornamenti):
            raise CorrezioneErrore("Questo aggiornamento non c'è più.")
        mod.aggiornamenti = [a for a in mod.aggiornamenti if a.id != tid]

    elif tipo == "togli_rischio":
        if any(r.id == tid for r in mod.rischi_nuovi):
            mod.rischi_nuovi = [r for r in mod.rischi_nuovi if r.id != tid]
            p.bozze = [b for b in p.bozze if not (b.tipo == "sollecito" and b.rif_id == tid)]
        elif any(r.id == tid for r in mod.rischi_risolti):
            mod.rischi_risolti = [r for r in mod.rischi_risolti if r.id != tid]
        else:
            raise CorrezioneErrore("Il rischio da togliere non c'è più.")

    elif tipo == "azione_rischio":
        rischio = next((r for r in mod.rischi_nuovi if r.id == tid), None)
        if rischio is None:
            raise CorrezioneErrore("Si può scegliere l'azione solo per i rischi nuovi di questa riunione.")
        task_id = _testo(azione, "task_id")
        if task_id and task_id not in salvati and _task_nuovo(p, task_id) is None:
            raise CorrezioneErrore("Il compito scelto come azione non c'è più.")
        rischio.azione_id = task_id

    elif tipo == "decidi":
        voce = next((a for a in mod.accantonati if a.id == tid), None)
        if voce is None:
            raise CorrezioneErrore("Questa voce messa da parte non c'è più.")
        decisione = _testo(azione, "decisione")
        if decisione not in DECISIONI:
            raise CorrezioneErrore("Scegli «Giusto, non aggiungere» oppure «Aggiungi lo stesso».")
        voce.decisione = decisione

    elif tipo == "presenza":
        pid = _persona_valida(_testo(azione, "persona_id"), rubrica)
        presente = azione.get("presente")
        if not isinstance(presente, bool):
            raise CorrezioneErrore("Indica se la persona era presente oppure no.")
        p.presenti = [x for x in p.presenti if x != pid]
        if presente:
            p.presenti.append(pid)

    elif tipo == "nota":
        nota = _testo(azione, "testo")
        if p.semaforo is None:
            p.semaforo = Readiness(livello="PRONTO", nota=nota)
        else:
            p.semaforo.nota = nota

    elif tipo in ("togli_email", "rimetti_email"):
        chiave = _testo(azione, "chiave")
        if not chiave or "|" not in chiave:
            raise CorrezioneErrore("Email non riconosciuta.")
        p.email_tolte = [c for c in p.email_tolte if c != chiave]
        if tipo == "togli_email":
            p.email_tolte.append(chiave)

    else:
        raise CorrezioneErrore("Correzione non riconosciuta.")

    return ricalcola(p)
