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
from agenti.stato import (Accantonato, AggiornamentoTask, BozzaEmail, ClienteVip, Fornitore,
                          Modifiche, Persona, Proposta, Readiness, Rischio, Task, Verbale,
                          NON_IDENTIFICATO)

ANNO_MINIMO = 2020
CAMPI_TASK = ("titolo", "assegnatario_id", "scadenza", "critico", "tipo", "descrizione")
TIPI_TASK = ("email", "attivita")
STATI_AGGIORNAMENTO = ("in_corso", "completato", "bloccato")
DECISIONI = ("", "togli", "tieni")
TIPI_DESTINATARI = ("task", "invito")   # email di cui una persona sceglie i destinatari
SOLO_COMPITI = ("Si possono cambiare solo i destinatari delle email dei compiti e degli inviti: "
                "solleciti, stato dell'evento e verbale vanno a chi li riceve sempre.")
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


def indirizzi(rubrica: Optional[list[Persona]] = None, clienti: Optional[list[ClienteVip]] = None,
              fornitori: Optional[list[Fornitore]] = None) -> list[dict]:
    """Gli indirizzi a cui può andare un'email dei compiti: rubrica, clienti VIP e fornitori,
    ognuno con un nome leggibile (mai codici interni): [{"email", "nome", "tipo":
    "persona"|"cliente"|"fornitore"}]. Senza indirizzo non c'è; un indirizzo ripetuto vale una
    volta (prima la rubrica). Elenchi non passati: letti al momento dall'archivio."""
    rubrica = archivio.leggi_rubrica() if rubrica is None else rubrica
    clienti = archivio.leggi_clienti_vip() if clienti is None else clienti
    fornitori = archivio.leggi_fornitori() if fornitori is None else fornitori
    voci: list[dict] = []
    visti: set[str] = set()

    def aggiungi(email: str, nome: str, tipo: str) -> None:
        email = (email or "").strip()
        if not email or email.lower() in visti:
            return
        visti.add(email.lower())
        voci.append({"email": email, "nome": nome.strip() or email, "tipo": tipo})

    for persona in rubrica:
        aggiungi(persona.email, persona.nome_completo, "persona")
    for c in clienti:
        nome, azienda = f"{c.nome} {c.cognome}".strip(), c.azienda.strip()
        aggiungi(c.email, f"{nome} ({azienda})" if nome and azienda else nome or azienda, "cliente")
    for f in fornitori:
        aggiungi(f.email, f.nome, "fornitore")
    return voci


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
            frase = validatore.frase_della_voce(a)
            if frase:
                frasi.append(frase)
    return " ".join(frasi)


def citati(modifiche: Modifiche) -> set[str]:
    """Task citati, aggiornati, confermati o toccati a mano in questa riunione (gli stessi del
    verbale). Lo usano il ricalcolo del semaforo (readiness.ricalcola) e l'approvazione."""
    ids = set(modifiche.task_citati)
    ids.update(a.id for a in modifiche.aggiornamenti)
    ids.update(modifiche.confermati)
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
    # un solo ricalcolo del semaforo per pipeline, passo ② e approvazione
    p.semaforo = readiness.ricalcola(p, task_salvati, rischi_salvati, rubrica, progetto, nota)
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
SINTESI_NON_RISCRITTA = "Sintesi non riscritta:"
FRASE_DA_PARTE = validatore.FRASE_DA_PARTE
# righe di "Da controllare" che parlano della sintesi di prima: con una sintesi nuova non valgono più
_RIGHE_SINTESI = (SINTESI_NON_RISCRITTA, "La sintesi non è stata scritta:", FRASE_DA_PARTE)


def riscrivi_sintesi(proposta: Proposta, *, chiedi: Optional[Callable] = None) -> Proposta:
    """Nuova sintesi dal modello con le stesse regole della pipeline: frasi sullo stato e oltre
    i limiti (3 frasi, 60 parole) messe da parte in codice, poi validatore.controlla_sintesi.
    Le frasi tolte diventano voci "frase" da decidere; "Da controllare" si aggiorna."""
    p = ricalcola(proposta)
    task_salvati, rischi_salvati, mod, _, _, rubrica, progetto = _stato_corrente(p)
    base = _base_sintesi(p.verbale, task_salvati, rischi_salvati, mod, rubrica)
    messe: list[dict] = []
    try:
        grezza = riassunto.scrivi_sintesi(base, chiedi=chiedi or llm.chiedi, messe_da_parte=messe,
                                          nome_evento=progetto.nome_evento)
    except llm.LLMErrore as errore:
        p.da_verificare = [d for d in p.da_verificare if not d.startswith(SINTESI_NON_RISCRITTA)]
        p.da_verificare.append(f"{SINTESI_NON_RISCRITTA} {errore}")
        return p
    riferimento = p.verbale.model_copy(update={"sintesi": ""})
    pulita, tolte = validatore.controlla_sintesi(grezza, riferimento, rubrica,
                                                 nome_evento=progetto.nome_evento)
    nuove = [(str(m.get("frase", "")), str(m.get("motivo", ""))) for m in messe]
    nuove += [(f, validatore.motivo_frase(f, riferimento, rubrica, nome_evento=progetto.nome_evento))
              for f in tolte]
    p.modifiche.accantonati, righe = validatore.voci_frase(p.modifiche.accantonati, pulita, nuove)
    p.da_verificare = [d for d in p.da_verificare if not d.startswith(_RIGHE_SINTESI)] + righe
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


def _voce_tenuta(p: Proposta, tipo: str, rid: str) -> Optional[Accantonato]:
    """Voce messa da parte e tenuta con "Aggiungi lo stesso" (task o rischio) con questo id:
    entra nel piano come una riga nuova, quindi si corregge come le altre."""
    if not rid:
        return None
    return next((a for a in p.modifiche.accantonati
                 if a.tipo == tipo and a.decisione == "tieni" and a.riga
                 and str(a.riga.get("id", "")) == rid), None)


def _modifica_riga_tenuta(voce: Accantonato, modifica: Callable[[Task], None]) -> None:
    try:
        t = Task.model_validate(voce.riga)
    except ValidationError:
        raise CorrezioneErrore("Questo compito messo da parte non si può modificare.") from None
    modifica(t)
    voce.riga = t.model_dump()


def _id_occupati(p: Proposta, tipo: str, salvati: set[str], esclusa: Optional[Accantonato] = None
                 ) -> set[str]:
    """Id già usati da righe salvate, righe nuove e righe delle voci messe da parte (anche non
    decise): una voce tenuta o un compito aggiunto a mano non li riprendono."""
    nuovi = p.modifiche.task_nuovi if tipo == "task" else p.modifiche.rischi_nuovi
    usati = set(salvati) | {x.id for x in nuovi}
    usati |= {str(a.riga.get("id", "")) for a in p.modifiche.accantonati
              if a.tipo == tipo and a.riga and a is not esclusa}
    usati.discard("")
    return usati


def _id_stabile(p: Proposta, voce: Accantonato, salvati: set[str]) -> None:
    """Al "tieni" la riga riceve un id libero, che non cambia più (le correzioni lo usano)."""
    usati = _id_occupati(p, voce.tipo, salvati, esclusa=voce)
    attuale = str(voce.riga.get("id", "") or "")
    if not attuale or attuale in usati:
        voce.riga["id"] = archivio.prossimo_id("T" if voce.tipo == "task" else "R", usati)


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
    tenuta = _voce_tenuta(p, "task", tid)
    if tenuta is not None:
        _modifica_riga_tenuta(tenuta, lambda t: _assegna(p, t, pid, rubrica))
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
    tenuta = _voce_tenuta(p, "task", tid)
    if tenuta is not None:
        _modifica_riga_tenuta(tenuta, lambda t: setattr(t, "scadenza", data))
        return
    if tid not in salvati:
        raise CorrezioneErrore("Il compito non c'è più.")
    if data:
        p.modifiche.scadenze[tid] = data
    else:
        p.modifiche.scadenze.pop(tid, None)


def _chiavi_della_bozza(b: BozzaEmail) -> set[str]:
    """La chiave di una bozza e la stessa nel formato di prima (senza "tipo:")."""
    return {chiave_email(b.rif_id, b.destinatari, b.tipo), chiave_email(b.rif_id, b.destinatari)}


def _tipo_della_chiave(chiave: str) -> str:
    testa = chiave.partition("|")[0]
    return testa.split(":", 1)[0] if ":" in testa else ""


def _destinatari_email(p: Proposta, chiave: str, destinatari) -> None:
    """Una persona sceglie i destinatari di una bozza (email di un compito o invito) tra gli
    indirizzi di rubrica, clienti VIP e fornitori. Lista vuota ammessa: l'email non partirà.
    La chiave dell'email cambia (contiene i destinatari): se era tolta, resta tolta."""
    if not chiave or "|" not in chiave:
        raise CorrezioneErrore("Email non riconosciuta.")
    posizione = next((i for i, b in enumerate(p.bozze) if chiave in _chiavi_della_bozza(b)), None)
    tipo = p.bozze[posizione].tipo if posizione is not None else _tipo_della_chiave(chiave)
    if tipo and tipo not in TIPI_DESTINATARI:
        raise CorrezioneErrore(SOLO_COMPITI)
    if posizione is None:
        raise CorrezioneErrore("Questa email non c'è più: aggiorna la pagina e riprova.")
    if not isinstance(destinatari, list) or any(not isinstance(d, str) for d in destinatari):
        raise CorrezioneErrore("Scegli i destinatari dall'elenco degli indirizzi.")
    ammessi = {v["email"].lower(): v["email"] for v in indirizzi()}
    scelti: list[str] = []
    for indirizzo in (d.strip() for d in destinatari):
        if not indirizzo:
            continue
        if indirizzo.lower() not in ammessi:
            raise CorrezioneErrore(f"L'indirizzo «{indirizzo}» non è nella rubrica, tra i clienti VIP "
                                   "o tra i fornitori: scegli un indirizzo dall'elenco.")
        if ammessi[indirizzo.lower()] not in scelti:
            scelti.append(ammessi[indirizzo.lower()])
    bozza = p.bozze[posizione]
    vecchie = _chiavi_della_bozza(bozza)
    nuova = bozza.model_copy(update={"destinatari": scelti, "destinatari_scelti": True})
    p.bozze[posizione] = nuova
    if any(c in vecchie for c in p.email_tolte):
        chiave_nuova = chiave_email(nuova.rif_id, nuova.destinatari, nuova.tipo)
        p.email_tolte = [c for c in p.email_tolte if c not in vecchie and c != chiave_nuova]
        p.email_tolte.append(chiave_nuova)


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
        tenuta = _voce_tenuta(p, "task", tid) if nuovo is None else None
        if nuovo is not None:
            _modifica_campo(p, nuovo, campo, azione.get("valore"), rubrica)
        elif tenuta is not None:
            _modifica_riga_tenuta(tenuta, lambda t: _modifica_campo(p, t, campo, azione.get("valore"),
                                                                    rubrica))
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
        nuovo_id = archivio.prossimo_id("T", _id_occupati(p, "task", set(salvati)))
        t = Task(id=nuovo_id, titolo=titolo, riunione_origine=p.id_riunione)
        for campo in ("assegnatario_id", "scadenza", "critico", "tipo", "descrizione"):
            if campo in azione and azione[campo] is not None:
                _modifica_campo(p, t, campo, azione[campo], rubrica)
        mod.task_nuovi.append(t)

    elif tipo == "togli_task":
        tenuta = _voce_tenuta(p, "task", tid)
        if _task_nuovo(p, tid) is not None:
            mod.task_nuovi = [t for t in mod.task_nuovi if t.id != tid]
        elif tenuta is not None:
            tenuta.decisione = "togli"                              # come «Giusto, non aggiungere»
        else:
            raise CorrezioneErrore("Il compito da togliere non c'è più.")
        p.bozze = [b for b in p.bozze if b.rif_id != tid]           # porta via la sua email
        for r in mod.rischi_nuovi:                                  # e non è più un'azione
            if r.azione_id == tid:
                r.azione_id = ""
        for a in mod.accantonati:
            if a.tipo == "rischio" and a.riga and a.riga.get("azione_id") == tid:
                a.riga["azione_id"] = ""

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
        tenuto = _voce_tenuta(p, "rischio", tid)
        if any(r.id == tid for r in mod.rischi_nuovi):
            mod.rischi_nuovi = [r for r in mod.rischi_nuovi if r.id != tid]
            p.bozze = [b for b in p.bozze if not (b.tipo == "sollecito" and b.rif_id == tid)]
        elif tenuto is not None:
            tenuto.decisione = "togli"                              # come «Giusto, non aggiungere»
            p.bozze = [b for b in p.bozze if not (b.tipo == "sollecito" and b.rif_id == tid)]
        elif any(r.id == tid for r in mod.rischi_risolti):
            mod.rischi_risolti = [r for r in mod.rischi_risolti if r.id != tid]
        else:
            raise CorrezioneErrore("Il rischio da togliere non c'è più.")

    elif tipo == "azione_rischio":
        rischio = next((r for r in mod.rischi_nuovi if r.id == tid), None)
        tenuto = _voce_tenuta(p, "rischio", tid) if rischio is None else None
        if rischio is None and tenuto is None:
            raise CorrezioneErrore("Si può scegliere l'azione solo per i rischi nuovi di questa riunione.")
        task_id = _testo(azione, "task_id")
        if (task_id and task_id not in salvati and _task_nuovo(p, task_id) is None
                and _voce_tenuta(p, "task", task_id) is None):
            raise CorrezioneErrore("Il compito scelto come azione non c'è più.")
        if rischio is not None:
            rischio.azione_id = task_id
        else:
            tenuto.riga["azione_id"] = task_id

    elif tipo == "decidi":
        voce = next((a for a in mod.accantonati if a.id == tid), None)
        if voce is None:
            raise CorrezioneErrore("Questa voce messa da parte non c'è più.")
        decisione = _testo(azione, "decisione")
        if decisione not in DECISIONI:
            raise CorrezioneErrore("Scegli «Giusto, non aggiungere» oppure «Aggiungi lo stesso».")
        voce.decisione = decisione
        if decisione == "tieni" and voce.tipo in ("task", "rischio") and voce.riga:
            salvati_qui = set(salvati) if voce.tipo == "task" else {r.id for r in archivio.leggi_rischi()}
            _id_stabile(p, voce, salvati_qui)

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

    elif tipo == "destinatari_email":
        _destinatari_email(p, _testo(azione, "chiave"), azione.get("destinatari"))

    else:
        raise CorrezioneErrore("Correzione non riconosciuta.")

    return ricalcola(p)
