"""Approvazione: l'unico punto che scrive i CSV e il verbale e invia le email, dopo il clic di una persona.

anteprima() mostra le email esatte che partirebbero e un'impronta; approva() la richiede.
Ordine di approva (ricetta §6.9): controlli → rilettura dal disco → nuovi id (anche l'azione dei
rischi) → modifiche → citazioni svuotate → CSV e verbale tutto o niente → solo dopo, le email scelte.
"""
from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from agenti import (archivio, contenuti, esporta, formati, posta, project_manager, readiness,
                    revisione, riassunto, solleciti)
from agenti.stato import (BozzaEmail, ClienteVip, Modifiche, Persona, Progetto, Proposta, Readiness,
                          Rischio, Task, Verbale)

TIPI_EMAIL_TASK = ("task", "invito")   # email dei compiti: finiscono tra le "email partite"

_lucchetto = threading.Lock()          # una sola approvazione alla volta: niente doppio invio


class ApprovazioneErrore(Exception):
    """Errore in parole chiare; `codice` è 409 (conflitto: sistemare e riprovare) o 400."""

    def __init__(self, messaggio: str, codice: int = 400):
        super().__init__(messaggio)
        self.codice = codice


@dataclass
class _Preparato:
    """Tutto ciò che serve ad anteprima e approvazione, calcolato in un colpo solo dal disco:
    l'anteprima mostra esattamente il piano, il semaforo e il verbale che verranno salvati."""
    proposta: Proposta              # con la nota scelta
    rubrica: list[Persona]
    progetto: Progetto
    modifiche: Modifiche            # effettive e già rinumerate dopo le righe su disco
    mappa: dict[str, str]           # id del task nella proposta → id definitivo
    task: list[Task]                # piano completo dopo le modifiche
    rischi: list[Rischio]
    semaforo: Readiness
    verbale: Verbale
    presenti: list[str]
    email: list[dict]
    avvisi: list[str]
    impronta: str


# ── controlli ──────────────────────────────────────────────────────────
def _leggi(funzione, cosa: str):
    """Una lettura dal disco. Un file mancante, rovinato o aperto in Excel diventa una frase
    chiara (409): chi chiama riceve solo ApprovazioneErrore. Gli altri guasti restano visibili."""
    try:
        return funzione()
    except archivio.FileBloccato as e:
        raise ApprovazioneErrore(str(e), 409) from e
    except archivio.ErroreArchivio as e:
        raise ApprovazioneErrore(str(e), 409) from e
    except (ValueError, OSError) as e:      # JSON rotto, righe non valide, CSV non UTF-8
        raise ApprovazioneErrore(f"Non riesco a leggere {cosa}: il file è rovinato o salvato in un "
                                 "altro formato (serve CSV UTF-8 o JSON). Controllalo e riprova.",
                                 409) from e


def _controlli(proposta: Proposta, approvatore_id: str) -> list[Persona]:
    if not archivio.id_riunione_valido(proposta.id_riunione):
        raise ApprovazioneErrore("La riunione non ha un identificativo valido.", 400)
    if not formati.e_iso(proposta.data):
        raise ApprovazioneErrore("La data della riunione non è valida: correggila e riprova.", 400)
    if archivio.esiste_verbale(proposta.id_riunione):
        raise ApprovazioneErrore("Questa riunione è già approvata: non si può approvare di nuovo.", 409)
    non_decise = [a.titolo for a in proposta.modifiche.accantonati if a.decisione == ""]
    if non_decise:
        elenco = ", ".join(f"«{t}»" for t in non_decise)
        raise ApprovazioneErrore(f"Decidi prima che cosa fare di {elenco}.", 409)
    rubrica = _leggi(archivio.leggi_rubrica, "la rubrica")
    if archivio.persona(rubrica, approvatore_id) is None:
        raise ApprovazioneErrore("Scegli chi approva tra le persone della rubrica.", 400)
    return rubrica


def _con_nota(proposta: Proposta, nota: Optional[str]) -> Proposta:
    """La nota per la Direzione: quella passata, altrimenti quella già nella proposta."""
    if nota is None:
        return proposta
    if not isinstance(nota, str):   # per esempio le chiavi passate al posto della nota
        raise ApprovazioneErrore("La nota per la Direzione deve essere un testo: "
                                 "aggiorna la pagina e riprova.", 400)
    p = proposta.model_copy(deep=True)
    testo = str(nota).strip()
    if p.semaforo is None:
        p.semaforo = Readiness(livello="PRONTO", nota=testo)   # il livello lo ricalcola revisione
    else:
        p.semaforo.nota = testo
    return p


# ── email esatte dell'anteprima ────────────────────────────────────────
# Chiave di un'email: revisione.chiave_email(rif_id, destinatari, tipo) = "tipo:rif_id|dest1,dest2"
# (indirizzi in minuscolo, in ordine). "origine" è la chiave della bozza del passo ② da cui viene
# (per gli inviti: la bozza del compito, con tutti i clienti): togliere quella toglie gli inviti.
def _email_di(rubrica: list[Persona], pid: Optional[str]) -> str:
    p = archivio.persona(rubrica, pid)
    return p.email.strip() if p else ""


def _per_email(rubrica: list[Persona], indirizzo: Optional[str]) -> Optional[Persona]:
    indirizzo = (indirizzo or "").strip().lower()
    return next((x for x in rubrica if indirizzo and x.email.strip().lower() == indirizzo), None)


def _firma(persona: Persona) -> str:
    ruolo = persona.ruolo.strip()
    return f"{persona.nome_completo} — {ruolo}" if ruolo else persona.nome_completo


def _chiave(b: BozzaEmail) -> str:
    return revisione.chiave_email(b.rif_id, b.destinatari, b.tipo)


def _senza_tipo(chiave: str) -> str:
    """La stessa chiave senza "tipo:" (il formato scritto in precedenza: rif_id|destinatari)."""
    testa, sep, coda = chiave.partition("|")
    return testa.split(":", 1)[-1] + sep + coda


def _voce(b: BozzaEmail, mittente: str, fisso: bool, origine: str) -> dict:
    return {"chiave": _chiave(b), "origine": origine, "tipo": b.tipo,
            "rif_id": b.rif_id, "mittente": mittente, "destinatari": list(b.destinatari),
            "oggetto": b.oggetto, "corpo": b.corpo, "fisso": fisso}


def _nomi(e: dict) -> set[str]:
    """Le chiavi con cui un'email si può togliere: la sua, quella della bozza da cui viene,
    e le stesse senza tipo."""
    return {e["chiave"], e["origine"], _senza_tipo(e["chiave"]), _senza_tipo(e["origine"])}


def _problema(e: dict) -> str:
    """Perché un'email non può partire ("" se può)."""
    if not any(d.strip() for d in e["destinatari"]):
        return "manca il destinatario"
    if not e["mittente"].strip():
        return "manca il mittente: aggiungi il suo indirizzo email nella rubrica"
    return ""


def _task_della_bozza(b: BozzaEmail, mappa: dict[str, str], per_id: dict[str, Task]) -> Optional[Task]:
    """Il task della bozza com'è nella tabella finale, dopo le modifiche del passo ②.
    Un id nuovo segue la rinumerazione (vince sul task salvato con lo stesso id)."""
    return per_id.get(mappa.get(b.rif_id, b.rif_id))


def _mittente_compito(b: BozzaEmail, t: Optional[Task], rubrica: list[Persona],
                      approvatore: str) -> str:
    """Le bozze dei compiti non hanno un mittente fisso: parte chi ha il task adesso,
    altrimenti chi approva. Solo se il task non c'è più resta il mittente della bozza."""
    if t is not None:
        return _email_di(rubrica, t.assegnatario_id) or approvatore
    return (b.mittente or "").strip() or approvatore


def _mittente_e_fisso(b: BozzaEmail, t: Optional[Task], rubrica: list[Persona],
                      approvatore: str) -> tuple[str, bool]:
    """(mittente, fisso). Solleciti, stato e verbale: il mittente fisso, se c'è, altrimenti chi
    approva. Email dei compiti e inviti: mai fisso (vedi _mittente_compito)."""
    if b.tipo in TIPI_EMAIL_TASK:
        return _mittente_compito(b, t, rubrica, approvatore), False
    fisso = (b.mittente or "").strip()
    return (fisso, True) if fisso else (approvatore, False)


def _con_mittente(b: BozzaEmail, mittente: str, rubrica: list[Persona],
                  avvisi: list[str]) -> BozzaEmail:
    """La bozza con il mittente di adesso. Se cambia chi la manda, la firma in fondo al testo
    segue; se il nome di prima resta altrove nel testo, un avviso."""
    nuova = b.model_copy(update={"mittente": mittente or None})
    prima, ora = _per_email(rubrica, b.mittente), _per_email(rubrica, mittente)
    if prima is None or ora is None or prima.id == ora.id:
        return nuova
    corpo = b.corpo.rstrip()
    if corpo.endswith(_firma(prima)):
        corpo = corpo[: -len(_firma(prima))] + _firma(ora)
    if prima.nome_completo in corpo:
        avvisi.append(f"L'email «{b.oggetto}» ora parte da {ora.nome_completo}, ma il testo "
                      f"nomina ancora {prima.nome_completo}: rileggilo prima di inviarlo.")
    nuova.corpo = corpo
    return nuova


def _per_i_clienti(b: BozzaEmail, t: Optional[Task], indirizzi_clienti: set[str]) -> bool:
    """Una bozza di compito è per i clienti VIP se è indirizzata a loro o se il compito parla di
    clienti (contenuti.parla_di_clienti); il segnaposto da solo non basta."""
    if any(d.strip().lower() in indirizzi_clienti for d in b.destinatari):
        return True
    return t is not None and contenuti.parla_di_clienti(t)


def _ai_destinatari_scelti(b: BozzaEmail, clienti: list[ClienteVip], mittente: str, origine: str,
                           fisso: bool) -> list[dict]:
    """Destinatari scelti da una persona al passo ②: valgono così come sono. Ai clienti VIP tra
    loro un invito ciascuno (nome al posto del segnaposto); agli altri indirizzi una sola email,
    senza segnaposto. Nessun destinatario: l'email resta e non può partire."""
    per_indirizzo = {c.email.strip().lower(): c for c in clienti if c.email.strip()}
    scelti = [per_indirizzo[d.strip().lower()] for d in b.destinatari
              if d.strip().lower() in per_indirizzo]
    altri = [d for d in b.destinatari if d.strip() and d.strip().lower() not in per_indirizzo]
    email = [_voce(i, mittente, fisso, origine) for i in contenuti.inviti_personalizzati(b, scelti)]
    if altri or not scelti:
        resto = b.model_copy(update={"destinatari": altri,
                                     "oggetto": contenuti.oggetto_senza_segnaposto(b.oggetto),
                                     "corpo": contenuti.senza_segnaposto(b.corpo)})
        email.append(_voce(resto, mittente, fisso, origine))
    return email


def _email_dei_compiti(p: Proposta, mod: Modifiche, mappa: dict[str, str], task: list[Task],
                       rubrica: list[Persona], progetto: Progetto, approvatore: str,
                       avvisi: list[str]) -> list[dict]:
    """Email dei compiti con il mittente di adesso (inviti VIP: una per cliente; destinatari
    scelti al passo ②: quelli e basta) e solleciti rifatti dai rischi corretti, ognuna con la
    chiave della bozza da cui viene."""
    clienti = _leggi(archivio.leggi_clienti_vip, "i clienti VIP")
    indirizzi_clienti = {c.email.strip().lower() for c in clienti if c.email.strip()}
    per_id = {t.id: t for t in task}
    email: list[dict] = []
    for b in p.bozze:
        if b.tipo == "sollecito":
            continue
        origine = _chiave(b)
        t = _task_della_bozza(b, mappa, per_id)
        mittente, fisso = _mittente_e_fisso(b, t, rubrica, approvatore)
        b = _con_mittente(b, mittente, rubrica, avvisi)
        if b.tipo in TIPI_EMAIL_TASK and b.destinatari_scelti:
            email += _ai_destinatari_scelti(b, clienti, mittente, origine, fisso)
        elif b.tipo == "task" and _per_i_clienti(b, t, indirizzi_clienti):
            inviti = contenuti.inviti_personalizzati(b, clienti)
            if not inviti:
                avvisi.append(f"L'email «{b.oggetto}» è per i clienti VIP, ma nessun cliente ha "
                              "un indirizzo email: non partirà.")
            email += [_voce(i, mittente, fisso, origine) for i in inviti]
        else:
            email.append(_voce(b, mittente, fisso, origine))
    fornitori = _leggi(archivio.leggi_fornitori, "i fornitori")
    for s in solleciti.solleciti(mod.rischi_nuovi, fornitori, rubrica, progetto):
        email.append(_voce(s, *_mittente_e_fisso(s, None, rubrica, approvatore), origine=_chiave(s)))
    return email


def _impronta(proposta: Proposta, email: list[dict], approvatore_id: str) -> str:
    """Codice su proposta (con la nota), email esatte con i mittenti e approvatore.
    La scelta delle email non conta: si può mandare un sottoinsieme di ciò che si è visto."""
    dati = {"proposta": proposta.model_dump(mode="json"), "email": email,
            "approvatore": approvatore_id}
    testo = json.dumps(dati, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(testo.encode("utf-8")).hexdigest()


def _avvisi_email(email: list[dict], email_tolte: list[str]) -> list[str]:
    """Prima della conferma: le email che non possono partire e le chiavi tolte che non
    corrispondono più a nessuna email."""
    avvisi = [f"L'email «{e['oggetto']}» non può partire: {_problema(e)}. Non è tra quelle scelte."
              for e in email if _problema(e)]
    conosciute = set().union(*(_nomi(e) for e in email)) if email else set()
    orfane = [c for c in dict.fromkeys(email_tolte) if c not in conosciute]
    if len(orfane) == 1:
        avvisi.append("Un'email tolta al passo ② non corrisponde più a nessuna email "
                      "dell'anteprima: controlla che le email scelte siano quelle giuste.")
    elif orfane:
        avvisi.append(f"{len(orfane)} email tolte al passo ② non corrispondono più a nessuna email "
                      "dell'anteprima: controlla che le email scelte siano quelle giuste.")
    return avvisi


def _id_citati(mod: Modifiche, proposta: Proposta) -> set[str]:
    """Id di task salvati a cui la proposta si riferisce (correzioni, citazioni, bozze): non si
    danno ai task nuovi, anche se nel frattempo la riga è stata tolta dal CSV."""
    nuovi = {t.id for t in mod.task_nuovi}
    citati = (set(mod.riassegnati) | set(mod.scadenze) | set(mod.confermati) | set(mod.task_citati)
              | {a.id for a in mod.aggiornamenti}
              | {b.rif_id for b in proposta.bozze if b.tipo in TIPI_EMAIL_TASK})
    return {i for i in citati if i and i not in nuovi}


def _tabella_finale(p: Proposta, task_salvati: list[Task], rischi_salvati: list[Rischio],
                    approvatore_id: str = ""):
    """(modifiche con gli id della proposta, modifiche rinumerate, mappa degli id, task, rischi):
    il piano come verrà salvato, con le correzioni del passo ②."""
    # id della proposta: servono per riconoscere le email (chiavi stabili) e i loro task
    mod_proposta = revisione.modifiche_effettive(p, task_salvati, rischi_salvati)
    mod = mod_proposta.model_copy(deep=True)
    mappa = _rinumera(mod, task_salvati, rischi_salvati, _id_citati(mod_proposta, p))
    task, rischi = project_manager.applica_modifiche(task_salvati, rischi_salvati, mod, p.data,
                                                     approvato_da=approvatore_id)
    return mod_proposta, mod, mappa, task, rischi


def _prepara(proposta: Proposta, approvatore_id: str, nota: Optional[str]) -> _Preparato:
    """Rilegge task e rischi dal disco, rinumera, applica e prepara semaforo, verbale ed email."""
    rubrica = _controlli(proposta, approvatore_id)
    p = _con_nota(proposta, nota)
    progetto = _leggi(archivio.leggi_progetto, "l'evento")
    task_salvati = _leggi(archivio.leggi_task, "i compiti (task.csv)")
    rischi_salvati = _leggi(archivio.leggi_rischi, "i rischi (rischi.csv)")
    mod_proposta, mod, mappa, task, rischi = _tabella_finale(p, task_salvati, rischi_salvati,
                                                             approvatore_id)
    nota_finale = p.semaforo.nota.strip() if p.semaforo is not None else ""
    semaforo = readiness.calcola_semaforo(task, rischi, p.analisi.domande_aperte, rubrica, progetto,
                                          p.data, revisione.citati(mod), nota_finale)
    presenti = revisione.presenti_effettivi(p)
    verbale = riassunto.componi_verbale(task, rischi, p.analisi, presenti, rubrica, mod)
    verbale.sintesi = revisione.sintesi_finale(p)

    approvatore = _email_di(rubrica, approvatore_id)
    avvisi: list[str] = []
    # mittenti dalla tabella finale (dopo le modifiche del passo ②), non dalle righe salvate
    email = _email_dei_compiti(p, mod_proposta, mappa, task, rubrica, progetto, approvatore, avvisi)
    novita = esporta.novita_riunione(task_salvati, rischi_salvati, task, rischi, rubrica)
    stato = esporta.email_stato(semaforo, novita, progetto, rubrica, approvatore_id, p.data)
    uscite = ([stato] if stato is not None else []) + esporta.email_assenti(
        verbale, semaforo, presenti, rubrica, approvatore_id, progetto, p.data)
    for b in uscite:
        email.append(_voce(b, *_mittente_e_fisso(b, None, rubrica, approvatore), origine=_chiave(b)))
    avvisi += _avvisi_email(email, p.email_tolte)

    return _Preparato(p, rubrica, progetto, mod, mappa, task, rischi, semaforo, verbale, presenti,
                      email, avvisi, _impronta(p, email, approvatore_id))


def mittente_bozza(proposta: Proposta, bozza: BozzaEmail, approvatore_id: Optional[str] = None) -> str:
    """Il mittente con cui l'approvazione manderà questa bozza (la stessa regola dell'anteprima),
    per mostrarlo al passo ② senza rifare la regola. Solleciti, stato e verbale: il mittente
    fisso, altrimenti chi approva. Email dei compiti e inviti: chi ha il task adesso (tabella
    dopo le correzioni del passo ②), altrimenti chi approva; se il task non c'è più, il mittente
    della bozza. Chi approva non ancora scelto (None) o fuori rubrica: "" al suo posto.
    Non scrive e non invia; file illeggibili → ApprovazioneErrore (409)."""
    rubrica = _leggi(archivio.leggi_rubrica, "la rubrica")
    approvatore = _email_di(rubrica, approvatore_id) if approvatore_id else ""
    t = None
    if bozza.tipo in TIPI_EMAIL_TASK:
        task_salvati = _leggi(archivio.leggi_task, "i compiti (task.csv)")
        rischi_salvati = _leggi(archivio.leggi_rischi, "i rischi (rischi.csv)")
        _, _, mappa, task, _ = _tabella_finale(proposta, task_salvati, rischi_salvati)
        t = _task_della_bozza(bozza, mappa, {x.id: x for x in task})
    return _mittente_e_fisso(bozza, t, rubrica, approvatore)[0]


def _scelte(email: list[dict], email_tolte: list[str], selezione: Optional[list[str]]) -> set[str]:
    """Chiavi da inviare: la selezione data, altrimenti tutte quelle che possono partire tranne
    quelle tolte al passo ② (con la loro chiave o con quella della bozza da cui vengono)."""
    chiavi = {e["chiave"] for e in email}
    if selezione is None:
        tolte = set(email_tolte)
        return {e["chiave"] for e in email if not _problema(e) and not (_nomi(e) & tolte)}
    if not isinstance(selezione, (list, tuple, set)) or any(not isinstance(c, str) for c in selezione):
        raise ApprovazioneErrore("Scelta delle email non valida: aggiorna la pagina e riprova.", 400)
    if any(c not in chiavi for c in selezione):
        raise ApprovazioneErrore("Una delle email scelte non è nell'anteprima: "
                                 "aggiorna la pagina e riprova.", 400)
    for e in email:
        if e["chiave"] in selezione and _problema(e):
            raise ApprovazioneErrore(f"L'email «{e['oggetto']}» non può partire ({_problema(e)}): "
                                     "togli la spunta e riprova.", 400)
    return set(selezione)


def anteprima(proposta: Proposta, approvatore_id: str, nota: Optional[str] = None,
              selezione: Optional[list[str]] = None) -> dict:
    """Le email esatte che partirebbero e l'impronta da rimandare con la conferma.
    Non scrive e non invia. {"email": [...], "impronta": str, "avvisi": [frasi]}."""
    prep = _prepara(proposta, approvatore_id, nota)
    scelte = _scelte(prep.email, proposta.email_tolte, selezione)
    email = [dict(e, scelta=e["chiave"] in scelte) for e in prep.email]
    return {"email": email, "impronta": prep.impronta, "avvisi": prep.avvisi}


# ── approvazione ───────────────────────────────────────────────────────
def _rinumera(mod: Modifiche, task_disco: list[Task], rischi_disco: list[Rischio],
              riservati: set[str] | frozenset[str] = frozenset()) -> dict[str, str]:
    """Nuovi id dopo quelli su disco e dopo quelli `riservati` (citati dalla proposta, anche se la
    riga è stata tolta dal CSV), per i task e per i rischi; anche l'azione dei rischi nuovi
    (svuotata se punta a un task che non c'è più) e le correzioni a mano dei task nuovi."""
    disco = {t.id for t in task_disco}
    usati = disco | set(riservati)
    mappa: dict[str, str] = {}
    for t in mod.task_nuovi:
        nuovo = archivio.prossimo_id("T", usati)
        mappa[t.id] = nuovo
        t.id = nuovo
        usati.add(nuovo)

    def segui(tid: str) -> str:
        return mappa[tid] if tid in mappa and tid not in disco else tid

    mod.riassegnati = {segui(k): v for k, v in mod.riassegnati.items()}
    mod.scadenze = {segui(k): v for k, v in mod.scadenze.items()}
    mod.confermati = [segui(k) for k in mod.confermati]
    mod.task_citati = [segui(k) for k in mod.task_citati]

    id_rischi = {r.id for r in rischi_disco}
    for r in mod.rischi_nuovi:
        r.id = archivio.prossimo_id("R", id_rischi)
        id_rischi.add(r.id)
        if r.azione_id in mappa:
            r.azione_id = mappa[r.azione_id]
        elif r.azione_id not in disco:
            r.azione_id = ""
    return mappa


def _modifiche_senza_citazioni(mod: Modifiche) -> dict:
    copia = mod.model_copy(deep=True)
    for gruppo in (copia.task_nuovi, copia.aggiornamenti, copia.rischi_nuovi, copia.rischi_risolti):
        for voce in gruppo:
            voce.citazione = ""
    return copia.model_dump(mode="json")


def _accantonati_senza_citazioni(proposta: Proposta) -> list[dict]:
    voci = []
    for a in proposta.modifiche.accantonati:
        d = a.model_dump(mode="json")
        d["riga"] = {k: v for k, v in (d.get("riga") or {}).items() if k != "citazione"}
        voci.append(d)
    return voci


def _quante(n: int, una: str, tante: str) -> str:
    return f"1 email {una}" if n == 1 else f"{n} email {tante}"


def _messaggio(inviate: int, in_outbox: int, fallite: int) -> str:
    parti = []
    if inviate:
        parti.append(_quante(inviate, "inviata", "inviate") + " a Mailpit")
    if in_outbox:
        parti.append(_quante(in_outbox, "salvata", "salvate")
                     + " nella cartella outbox perché Mailpit è spento")
    if fallite:
        parti.append(_quante(fallite, "non è partita", "non sono partite"))
    email = ("; ".join(parti) + ".") if parti else "Nessuna email inviata."
    return f"Piano approvato e salvato. {email[0].upper()}{email[1:]}"


def approva(proposta: Proposta, approvatore_id: str, nota: Optional[str] = None,
            impronta: str = "", selezione: Optional[list[str]] = None) -> dict:
    """Salva il piano e il verbale (tutto o niente), poi invia solo le email scelte.

    Rifiuta (409) se la riunione è già approvata, se ci sono voci messe da parte non decise o se
    l'impronta non è quella dell'anteprima. `selezione` None = tutte le email non tolte.
    """
    with _lucchetto:
        prep = _prepara(proposta, approvatore_id, nota)
        if not impronta or impronta != prep.impronta:
            raise ApprovazioneErrore("Le email o la proposta sono cambiate dopo l'anteprima: "
                                     "riguardale e conferma di nuovo.", 409)
        da_inviare = _scelte(prep.email, proposta.email_tolte, selezione)
        # 1-3. _prepara ha appena riletto task e rischi dal disco, rinumerato gli id nuovi
        # (anche l'azione dei rischi) e applicato le modifiche: è la stessa tabella dell'anteprima
        p, rubrica, progetto = prep.proposta, prep.rubrica, prep.progetto
        mod, mappa, task, rischi = prep.modifiche, prep.mappa, prep.task, prep.rischi
        semaforo, verbale, presenti = prep.semaforo, prep.verbale, prep.presenti
        # 4. tutte le citazioni svuotate
        for riga in (*task, *rischi):
            riga.citazione = ""
        contenuto = {
            "id_riunione": p.id_riunione, "data": p.data, "ora": p.ora,
            "calendario_id": p.calendario_id,
            "semaforo": semaforo.model_dump(mode="json"),
            "verbale": verbale.model_dump(mode="json"),
            "modifiche": _modifiche_senza_citazioni(mod),
            "accantonati": _accantonati_senza_citazioni(p),
            "presenti": presenti,
            "approvato_da": approvatore_id,
            "approvato_il": datetime.now().isoformat(timespec="seconds"),
            contenuti.CHIAVE_EMAIL_PARTITE: [],     # l'unica voce scritta (la legge contenuti)
        }

        # 5. CSV e verbale: tutto o niente, prima di qualsiasi invio
        try:
            archivio.verifica_scrivibili("task.csv", "rischi.csv")
            archivio.salva_tutto(task, rischi, p.id_riunione, contenuto)
        except archivio.FileBloccato as e:
            raise ApprovazioneErrore(f"{str(e).rstrip('.')}. Nessuna email è partita.", 409) from e
        except (OSError, archivio.ErroreArchivio) as e:
            raise ApprovazioneErrore("Salvataggio non riuscito: i dati sono rimasti come prima e "
                                     "nessuna email è partita. Riprova.", 409) from e

        # 6. solo le email scelte; un invio fallito non ferma gli altri e si conta
        scelte = [e for e in prep.email if e["chiave"] in da_inviare]
        esito_posta = posta.invia_tutte([(e["mittente"], e["destinatari"], e["oggetto"], e["corpo"])
                                         for e in scelte])
        avvisi = list(prep.avvisi)
        avvisi += [f"Email non partita: {frase}" for frase in esito_posta["falliti"]]
        partite: list[str] = []
        for e, dove in zip(scelte, esito_posta["esiti"]):
            if dove != "errore" and e["tipo"] in TIPI_EMAIL_TASK:
                rif = mappa.get(e["rif_id"], e["rif_id"])
                if rif not in partite:
                    partite.append(rif)

        # 7. il verbale ricorda i task con l'email partita
        if partite:
            contenuto[contenuti.CHIAVE_EMAIL_PARTITE] = list(partite)
            try:
                archivio.salva_verbale(p.id_riunione, contenuto)
            except (OSError, archivio.FileBloccato, archivio.ErroreArchivio):
                avvisi.append("Il verbale non ricorda quali email dei compiti sono partite: "
                              "il resto è salvato.")

        inviate, in_outbox = esito_posta["mailpit"], esito_posta["outbox"]
        fallite = len(esito_posta["falliti"])
        return {"messaggio": _messaggio(inviate, in_outbox, fallite),
                "inviate": inviate, "in_outbox": in_outbox, "fallite": fallite, "avvisi": avvisi,
                "id_nuovi": mappa, "verbale": contenuto, "semaforo": semaforo,
                "piano_csv": esporta.piano_csv(task, rubrica),
                "whatsapp": esporta.whatsapp(verbale, semaforo, progetto, p.data)}
