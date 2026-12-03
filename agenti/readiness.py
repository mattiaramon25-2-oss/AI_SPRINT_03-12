"""Semaforo dell'evento (codice, nessun modello): regole fisse della ricetta §6.6.

Nei motivi il reparto (ruolo) di chi se ne occupa, mai il nome: ogni nome e cognome
della rubrica diventa "…". Date nei motivi in gg-mm-aaaa. `ricalcola` rifà il semaforo dalla
proposta corretta al passo ② (righe salvate + modifiche), conservando la nota.
"""
from __future__ import annotations

import re

from agenti.formati import a_video, da_iso
from agenti.stato import DomandaAperta, Persona, Progetto, Proposta, Readiness, Rischio, Task

GIORNI_CRITICI = 14     # a meno di 14 giorni dall'evento un critico senza responsabile è rosso
GIORNI_IMMINENTE = 3    # un task "aperto" che scade entro 3 giorni è arancione

_ETICHETTE = {"PRONTO": "Pronto", "A_RISCHIO": "A rischio", "NON_PRONTO": "Non pronto"}
_SIMBOLI = {"PRONTO": "🟢", "A_RISCHIO": "🟠", "NON_PRONTO": "🔴"}


def etichetta(livello: str) -> str:
    return _ETICHETTE.get(livello, livello)


def simbolo(livello: str) -> str:
    return _SIMBOLI.get(livello, "")


# ── aiuti ──────────────────────────────────────────────────────────────
_APOSTROFI = "'’‘ʼ`"
_UN_APOSTROFO = rf"[{_APOSTROFI}]\s*"
_PARTE_MINIMA = 3   # di un nome composto ("Anna Maria") si nasconde anche ogni parola di 3+ lettere


def _schema(pezzo: str) -> re.Pattern:
    """Il nome come parole intere; l'apostrofo vale in tutte le sue forme (D'Amico = D’Amico)."""
    parole = [_UN_APOSTROFO.join(map(re.escape, re.split(f"[{_APOSTROFI}]", p))) for p in pezzo.split()]
    return re.compile(r"(?<!\w)" + r"\s+".join(parole) + r"(?!\w)", re.IGNORECASE)


def _schemi_nomi(rubrica: list[Persona]) -> list[re.Pattern]:
    """Prima nome+cognome insieme (un solo "…"), poi nomi e cognomi da soli, poi le parole dei nomi
    composti; i più lunghi prima."""
    pezzi: set[str] = set()
    for p in rubrica:
        nome, cognome = (p.nome or "").strip(), (p.cognome or "").strip()
        if nome and cognome:
            pezzi.add(f"{nome} {cognome}")
            pezzi.add(f"{cognome} {nome}")
        for x in (nome, cognome):
            if x:
                pezzi.add(x)
                pezzi.update(w for w in x.split() if len(w) >= _PARTE_MINIMA)
    ordinati = sorted(pezzi, key=len, reverse=True)
    return [_schema(x) for x in ordinati]


def _senza_nomi(testo: str, schemi: list[re.Pattern]) -> str:
    testo = (testo or "").strip()
    for schema in schemi:
        testo = schema.sub("…", testo)
    return re.sub(r"…(?:\s+…)+", "…", testo)    # "Maria D'Amico" → un solo "…"


def _giorni(n: int) -> str:
    if n <= 0:
        return "nel giorno dell'evento o dopo"
    return "a 1 giorno dall'evento" if n == 1 else f"a {n} giorni dall'evento"


# ── calcolo ────────────────────────────────────────────────────────────
def calcola_semaforo(task: list[Task], rischi: list[Rischio], domande: list[DomandaAperta],
                     rubrica: list[Persona], progetto: Progetto, oggi: str,
                     citati: set[str] | None = None, nota: str = "") -> Readiness:
    """Semaforo dai task, rischi e domande. `oggi` è la data della riunione (AAAA-MM-GG);
    `citati` sono gli id dei task citati o aggiornati in questa riunione."""
    citati = set(citati or ())
    persone = {p.id: p for p in rubrica}
    schemi = _schemi_nomi(rubrica)
    giorno = da_iso(oggi)
    evento = da_iso(progetto.data_evento)
    giorni_evento = (evento - giorno).days if (giorno and evento) else None

    def reparto(pid: str) -> str:
        p = persone.get(pid)
        return f" ({p.ruolo.strip()})" if p and (p.ruolo or "").strip() else ""

    rossi: list[str] = []
    arancioni: list[str] = []

    # ── task (completati esclusi) ──
    for t in task:
        if t.stato == "completato":
            continue
        titolo = _senza_nomi(t.titolo, schemi)
        assegnato = t.assegnatario_id in persone
        chi = reparto(t.assegnatario_id) if assegnato else ""
        nome = f"{titolo}{chi}"
        scadenza = da_iso(t.scadenza)

        rossi_task: list[str] = []
        if t.critico and scadenza and giorno and scadenza < giorno:
            rossi_task.append(f"Task critico scaduto il {a_video(t.scadenza)}: {nome}")
        if t.critico and not assegnato and giorni_evento is not None and giorni_evento < GIORNI_CRITICI:
            rossi_task.append(f"Task critico senza responsabile {_giorni(giorni_evento)}: {nome}")
        if rossi_task:          # un motivo critico non si ripete tra gli arancioni
            rossi.extend(rossi_task)
            continue

        if not assegnato:
            arancioni.append(f"Task senza responsabile e senza data: {nome}" if not scadenza
                             else f"Task senza responsabile: {nome}")
        elif t.da_confermare:
            arancioni.append(f"Task da confermare e senza data: {nome}" if not scadenza
                             else f"Task da confermare: {nome}")
        elif not scadenza:
            arancioni.append(f"Task senza data: {nome}")

        if not scadenza:
            continue
        if giorno and scadenza < giorno and t.id not in citati:
            arancioni.append(f"Promessa scaduta senza notizie: {nome}, scadeva il {a_video(t.scadenza)}")
        if evento and scadenza > evento:
            arancioni.append(f"Task che scade dopo l'evento, il {a_video(t.scadenza)}: {nome}")
        if (t.stato == "aperto" and giorno and 0 <= (scadenza - giorno).days <= GIORNI_IMMINENTE):
            arancioni.append(f"Task non ancora iniziato che scade il {a_video(t.scadenza)}: {nome}")

    # ── rischi (risolti esclusi) ──
    per_id = {t.id: t for t in task}
    for r in rischi:
        if (r.stato or "").strip().lower() == "risolto":
            continue
        impatto = (r.impatto or "").strip().lower()
        descrizione = _senza_nomi(r.descrizione, schemi)
        azione = per_id.get((r.azione_id or "").strip())
        con_azione = bool(azione and azione.stato != "completato" and azione.assegnatario_id in persone)
        if impatto == "alto" and not con_azione:
            rossi.append(f"Rischio alto senza un'azione con responsabile: {descrizione}")
        elif impatto in ("alto", "medio") and con_azione:
            arancioni.append(f"Rischio {impatto} aperto, azione in corso: "
                             f"{descrizione}{reparto(azione.assegnatario_id)}")
        elif impatto == "medio":
            arancioni.append(f"Rischio medio senza azione: {descrizione}")

    # ── domande aperte ──
    for d in domande:
        if (d.responsabile_id or "") not in persone:
            arancioni.append(f"Domanda senza responsabile: {_senza_nomi(d.domanda, schemi)}")

    motivi = list(dict.fromkeys(rossi + arancioni))
    livello = "NON_PRONTO" if rossi else "A_RISCHIO" if arancioni else "PRONTO"
    return Readiness(livello=livello, motivi=motivi, nota=nota)


# ── ricalcolo al passo ② ───────────────────────────────────────────────
def ricalcola(proposta: Proposta, task_salvati: list[Task] | None = None,
              rischi_salvati: list[Rischio] | None = None, rubrica: list[Persona] | None = None,
              progetto: Progetto | None = None, nota: str | None = None) -> Readiness:
    """Semaforo dalla proposta corretta: righe salvate + modifiche corrette, con `oggi` = data
    della riunione. Conserva la nota del semaforo precedente (salvo `nota` passata).
    Le voci messe da parte contano solo con "Aggiungi lo stesso". Non scrive niente.
    Gli argomenti lasciati a None si leggono dall'archivio al momento della chiamata.

    È l'unico ricalcolo: lo usano la pipeline e revisione.ricalcola, con le stesse modifiche
    effettive e gli stessi task "citati" (revisione.citati) dell'approvazione."""
    from agenti import archivio, revisione            # letti al momento dell'uso
    from agenti.project_manager import applica_modifiche

    salvati = archivio.leggi_task() if task_salvati is None else list(task_salvati)
    rischi = archivio.leggi_rischi() if rischi_salvati is None else list(rischi_salvati)
    rubrica = archivio.leggi_rubrica() if rubrica is None else rubrica
    progetto = archivio.leggi_progetto() if progetto is None else progetto
    if nota is None:
        nota = proposta.semaforo.nota if proposta.semaforo else ""

    m = revisione.modifiche_effettive(proposta, salvati, rischi)
    task_dopo, rischi_dopo = applica_modifiche(salvati, rischi, m, proposta.data)
    # "citati" = task di cui si è parlato o che si sono toccati in questa riunione
    # (niente "promessa senza notizie"): la stessa regola dell'approvazione
    return calcola_semaforo(task_dopo, rischi_dopo, list(proposta.analisi.domande_aperte),
                            rubrica, progetto, proposta.data, citati=revisione.citati(m), nota=nota)
