"""Viste per l'interfaccia: traducono Proposta, Task, Rischio e verbali in dati da mostrare.

Nomi e reparti al posto degli id; date gg-mm-aaaa. Gli id restano solo come chiavi (campi
"id", "assegnatario_id", "azione_id", "chiave"): mai nei testi da mostrare.
Qui non si corregge, non si scrive e non si invia: lo fanno revisione e approvazione.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from pydantic import ValidationError

from agenti import approvazione, archivio, esporta, formati, readiness, revisione
from agenti.stato import (BozzaEmail, Persona, Progetto, Proposta, Readiness, Rischio, Task,
                          Verbale)

DA_ASSEGNARE = "Da assegnare"
STATI = {"aperto": "Aperto", "in_corso": "In corso", "completato": "Completato",
         "bloccato": "Bloccato"}
IMPATTI = {"alto": "Alto", "medio": "Medio", "basso": "Basso"}


# ── piccoli aiuti ──────────────────────────────────────────────────────
def nome(rubrica: list[Persona], pid: Optional[str]) -> str:
    p = archivio.persona(rubrica, pid)
    return p.nome_completo if p else ""


def responsabile(rubrica: list[Persona], pid: Optional[str]) -> str:
    return nome(rubrica, pid) or DA_ASSEGNARE


def reparto(rubrica: list[Persona], pid: Optional[str]) -> str:
    p = archivio.persona(rubrica, pid)
    return (p.ruolo or "").strip() if p else ""


def stato_testo(stato: str) -> str:
    return STATI.get(stato or "", stato or "")


def semaforo(r: Optional[Readiness]) -> dict:
    if r is None:
        return {"livello": "", "etichetta": "", "motivi": [], "nota": ""}
    return {"livello": r.livello, "etichetta": readiness.etichetta(r.livello),
            "motivi": list(r.motivi), "nota": r.nota}


def persone(rubrica: list[Persona]) -> list[dict]:
    return [{"id": p.id, "nome": p.nome_completo, "reparto": (p.ruolo or "").strip()}
            for p in rubrica]


def rubrica_vista(rubrica: list[Persona]) -> list[dict]:
    return [{"id": p.id, "nome": p.nome, "cognome": p.cognome, "ruolo": p.ruolo,
             "email": p.email} for p in rubrica]


# ── stato generale ─────────────────────────────────────────────────────
def evento(oggi: str) -> dict:
    """Evento corrente; se manca o non è valido, campi vuoti e una frase in "errore"."""
    try:
        progetto = archivio.leggi_progetto()
    except (archivio.ErroreArchivio, OSError, ValueError) as errore:
        return {"nome": "", "luogo": "", "data": "", "data_iso": "", "giorni_mancanti": None,
                "errore": str(errore) or "Evento non impostato."}
    giorno, giorno_evento = formati.da_iso(oggi), formati.da_iso(progetto.data_evento)
    mancanti = (giorno_evento - giorno).days if (giorno and giorno_evento) else None
    return {"nome": progetto.nome_evento, "luogo": progetto.luogo,
            "data": formati.a_video(progetto.data_evento), "data_iso": progetto.data_evento,
            "giorni_mancanti": mancanti}


# ── panoramica (piano salvato) ─────────────────────────────────────────
def _azione(task_per_id: dict[str, Task], azione_id: str) -> str:
    t = task_per_id.get(azione_id or "")
    return t.titolo if t else ""


def panoramica(oggi: str) -> dict:
    """Semaforo sul piano salvato (oggi = data passata), compiti e rischi aperti."""
    task = archivio.leggi_task()
    rischi = archivio.leggi_rischi()
    rubrica = archivio.leggi_rubrica()
    try:
        progetto = archivio.leggi_progetto()
        sem = semaforo(readiness.calcola_semaforo(task, rischi, [], rubrica, progetto, oggi))
    except (archivio.ErroreArchivio, OSError, ValueError):
        sem = {"livello": "", "etichetta": "", "motivi": [],
               "nota": "Imposta l'evento per vedere il semaforo."}
    per_id = {t.id: t for t in task}
    compiti = [{
        "id": t.id, "titolo": t.titolo,
        "responsabile": responsabile(rubrica, t.assegnatario_id),
        "reparto": reparto(rubrica, t.assegnatario_id),
        "scadenza": formati.a_video(t.scadenza) if t.scadenza else "",
        "scadenza_iso": t.scadenza if formati.e_iso(t.scadenza) else "",
        "stato": t.stato, "stato_testo": stato_testo(t.stato),
        "critico": bool(t.critico), "da_confermare": bool(t.da_confermare),
    } for t in task]
    lista_rischi = [{
        "id": r.id, "descrizione": r.descrizione, "impatto": r.impatto,
        "impatto_testo": IMPATTI.get(r.impatto, r.impatto),
        "azione": _azione(per_id, r.azione_id), "stato": r.stato,
    } for r in rischi if r.stato != "risolto"]
    return {"semaforo": sem, "compiti": compiti, "rischi": lista_rischi}


# ── proposta (passo ②) ─────────────────────────────────────────────────
CHI_APPROVA = "Chi approva"


def _anagrafica(funzione) -> list:
    """Clienti VIP o fornitori; se il file manca o non si legge, nessun indirizzo (la pagina resta)."""
    try:
        return list(funzione())
    except (archivio.ErroreArchivio, OSError, ValueError):
        return []


def _mittente_bozza(p: Proposta, b: BozzaEmail) -> str:
    """Il mittente che userà l'approvazione (stessa regola, approvazione.mittente_bozza): fisso per
    solleciti, stato e verbale; per le email dei compiti chi ha il compito adesso, dopo le
    correzioni del passo ②. "" = partirà da chi approva (non ancora scelto al passo ②)."""
    try:
        return (approvazione.mittente_bozza(p, b) or "").strip()
    except approvazione.ApprovazioneErrore:   # file illeggibile: la pagina resta, senza mittente
        return ""


def _righe_tenute(mod, tipo: str) -> list:
    """Righe delle voci messe da parte e tenute («Aggiungi lo stesso»): hanno un id stabile e si
    correggono come le righe nuove (revisione le riconosce dall'id della riga)."""
    modello = Task if tipo == "task" else Rischio
    righe = []
    for a in mod.accantonati:
        if a.tipo != tipo or a.decisione != "tieni" or not a.riga or not str(a.riga.get("id", "")):
            continue
        try:
            righe.append(modello.model_validate(a.riga))
        except ValidationError:
            continue
    return righe


def _sintesi_superata(p: Proposta) -> bool:
    try:
        return revisione.sintesi_superata(p)
    except Exception:  # noqa: BLE001 — una vista non deve mai far cadere la pagina
        return revisione.AVVISO_SINTESI in p.da_verificare


def _buchi(p: Proposta) -> list[dict]:
    try:
        voci = revisione.buchi(p)
    except Exception:  # noqa: BLE001
        return []
    return [{"id": b.get("id", ""), "campo": b.get("campo", ""), "domanda": b.get("domanda", ""),
             "titolo": b.get("titolo", "")} for b in voci]


def proposta(p: Proposta) -> dict:
    """Vista completa della proposta per il passo ② (nomi al posto degli id)."""
    rubrica = archivio.leggi_rubrica()
    salvati = archivio.leggi_task()
    rischi_salvati = archivio.leggi_rischi()
    mod = p.modifiche
    tenuti_task = _righe_tenute(mod, "task")
    tenuti_rischi = _righe_tenute(mod, "rischio")
    id_task_tenuti = {t.id for t in tenuti_task}
    id_rischi_tenuti = {r.id for r in tenuti_rischi}
    nuovi = [*mod.task_nuovi, *tenuti_task]
    per_id: dict[str, Task] = {t.id: t for t in salvati}
    per_id.update({t.id: t for t in nuovi})
    nuovi_id = {t.id for t in nuovi}

    compiti_nuovi = [{
        "id": t.id, "titolo": t.titolo, "descrizione": t.descrizione,
        "assegnatario_id": t.assegnatario_id,
        "responsabile": responsabile(rubrica, t.assegnatario_id),
        "reparto": reparto(rubrica, t.assegnatario_id),
        "scadenza_iso": t.scadenza if formati.e_iso(t.scadenza) else "",
        "scadenza": formati.a_video(t.scadenza) if t.scadenza else "",
        "critico": bool(t.critico), "tipo": t.tipo, "da_confermare": bool(t.da_confermare),
        "tenuto": t.id in id_task_tenuti,
    } for t in nuovi]

    aggiornamenti = {a.id: a.stato for a in mod.aggiornamenti}
    citati_id = list(dict.fromkeys([*mod.task_citati, *aggiornamenti, *mod.riassegnati,
                                    *mod.scadenze]))
    compiti_citati = []
    for tid in citati_id:
        t = per_id.get(tid)
        if t is None or tid in nuovi_id:
            continue
        chi = mod.riassegnati.get(tid, t.assegnatario_id)
        scadenza = mod.scadenze.get(tid, t.scadenza)
        nuovo_stato = aggiornamenti.get(tid, "")
        compiti_citati.append({
            "id": tid, "titolo": t.titolo, "assegnatario_id": chi,
            "responsabile": responsabile(rubrica, chi), "reparto": reparto(rubrica, chi),
            "scadenza_iso": scadenza if formati.e_iso(scadenza) else "",
            "scadenza": formati.a_video(scadenza) if scadenza else "",
            "stato": t.stato, "stato_testo": stato_testo(t.stato),
            "aggiornamento": nuovo_stato, "aggiornamento_testo": stato_testo(nuovo_stato),
        })

    aperti_senza = [{
        "id": t.id, "titolo": t.titolo,
        "scadenza_iso": mod.scadenze.get(t.id, t.scadenza) if formati.e_iso(
            mod.scadenze.get(t.id, t.scadenza)) else "",
        "scadenza": formati.a_video(mod.scadenze.get(t.id, t.scadenza)),
        "assegnatario_id": mod.riassegnati.get(t.id, ""),
        "responsabile": nome(rubrica, mod.riassegnati.get(t.id, "")),
        "reparto": reparto(rubrica, mod.riassegnati.get(t.id, "")),
        # scelto a mano al passo ②: la persona deve ancora confermare (lo decide il server)
        "da_confermare": bool(nome(rubrica, mod.riassegnati.get(t.id, ""))),
    } for t in salvati
        if t.stato != "completato" and archivio.persona(rubrica, t.assegnatario_id) is None]

    rischi_nuovi = [{
        "id": r.id, "descrizione": r.descrizione, "impatto": r.impatto,
        "impatto_testo": IMPATTI.get(r.impatto, r.impatto),
        "azione_id": r.azione_id, "azione": _azione(per_id, r.azione_id),
        "tenuto": r.id in id_rischi_tenuti,
    } for r in [*mod.rischi_nuovi, *tenuti_rischi]]
    rischi_per_id: dict[str, Rischio] = {r.id: r for r in rischi_salvati}
    rischi_risolti = [{"id": r.id, "descrizione": rischi_per_id[r.id].descrizione
                       if r.id in rischi_per_id else ""} for r in mod.rischi_risolti]

    accantonati = [{"id": a.id, "tipo": a.tipo, "titolo": a.titolo, "motivo": a.motivo,
                    "decisione": a.decisione, "persona_id": str(a.riga.get("persona_id", ""))
                    if a.tipo == "presenza" and a.riga else ""}
                   for a in mod.accantonati]

    try:
        presenti_id = set(revisione.presenti_effettivi(p))
    except Exception:  # noqa: BLE001
        presenti_id = set(p.presenti)
    presenti = [{"id": x.id, "nome": x.nome_completo, "reparto": (x.ruolo or "").strip(),
                 "presente": x.id in presenti_id} for x in rubrica]

    # gli stessi indirizzi che revisione accetta per l'azione destinatari_email
    rubrica_indirizzi = revisione.indirizzi(rubrica, _anagrafica(archivio.leggi_clienti_vip),
                                            _anagrafica(archivio.leggi_fornitori))
    nomi_indirizzi = {i["email"].lower(): i["nome"] for i in rubrica_indirizzi}

    def nome_di(indirizzo: str) -> str:
        return nomi_indirizzi.get(indirizzo.strip().lower(), indirizzo.strip())

    tolte = set(p.email_tolte)
    email = []
    for b in p.bozze:
        chiave = revisione.chiave_email(b.rif_id, b.destinatari, b.tipo)
        da = _mittente_bozza(p, b)
        destinatari = [d.strip() for d in b.destinatari if d and d.strip()]
        email.append({"chiave": chiave, "tipo": b.tipo,
                      "da": da, "da_nome": nome_di(da) if da else CHI_APPROVA,
                      "a": destinatari,
                      "destinatari": [{"email": d, "nome": nome_di(d)} for d in destinatari],
                      "destinatari_modificabili": b.tipo in revisione.TIPI_DESTINATARI,
                      "manca_destinatario": not destinatari,
                      "oggetto": b.oggetto, "corpo": b.corpo,
                      "tolta": chiave in tolte})

    return {
        "id_riunione": p.id_riunione,
        "data": formati.a_video(p.data), "data_iso": p.data, "ora": p.ora,
        "semaforo": semaforo(p.semaforo),
        "compiti_nuovi": compiti_nuovi,
        "compiti_citati": compiti_citati,
        "aperti_senza_responsabile": aperti_senza,
        "rischi_nuovi": rischi_nuovi,
        "rischi_risolti": rischi_risolti,
        "accantonati": accantonati,
        "da_decidere": sum(1 for a in mod.accantonati if a.decisione == ""),
        "buchi": _buchi(p),
        "da_verificare": list(p.da_verificare),
        "presenti": presenti,
        "sintesi": p.verbale.sintesi,
        "sintesi_superata": _sintesi_superata(p),
        "verbale": p.verbale.model_dump(mode="json"),
        "nota": p.semaforo.nota if p.semaforo is not None else "",
        "email": email,
        "persone": persone(rubrica),
        "indirizzi": rubrica_indirizzi,
    }


# ── anteprima e approvazione ───────────────────────────────────────────
def anteprima(risultato: dict) -> dict:
    email = [{"chiave": e.get("chiave", ""), "tipo": e.get("tipo", ""),
              "da": e.get("mittente", ""), "a": list(e.get("destinatari", [])),
              "oggetto": e.get("oggetto", ""), "corpo": e.get("corpo", ""),
              "scelta": bool(e.get("scelta"))} for e in risultato.get("email", [])]
    return {"email": email, "impronta": risultato.get("impronta", ""),
            "avvisi": list(risultato.get("avvisi", []))}


def esito_approvazione(risultato: dict, id_riunione: str) -> dict:
    return {"messaggio": risultato.get("messaggio", ""),
            "inviate": risultato.get("inviate", 0), "in_outbox": risultato.get("in_outbox", 0),
            "fallite": risultato.get("fallite", 0), "avvisi": list(risultato.get("avvisi", [])),
            "whatsapp": risultato.get("whatsapp", ""), "id_riunione": id_riunione}


# ── storico delle riunioni ─────────────────────────────────────────────
def _readiness(dati) -> Optional[Readiness]:
    if not isinstance(dati, dict):
        return None
    try:
        return Readiness.model_validate(dati)
    except Exception:  # noqa: BLE001
        return None


def riunioni() -> list[dict]:
    rubrica = archivio.leggi_rubrica()
    elenco = []
    for rid in archivio.elenco_riunioni():
        try:
            v = archivio.leggi_verbale(rid) or {}
        except (OSError, ValueError):
            continue
        sem = _readiness(v.get("semaforo"))
        elenco.append({"id": rid, "data": formati.a_video(str(v.get("data", ""))),
                       "data_iso": str(v.get("data", "")), "ora": str(v.get("ora", "")),
                       "semaforo": readiness.etichetta(sem.livello) if sem else "",
                       "approvato_da": nome(rubrica, v.get("approvato_da"))})
    elenco.sort(key=lambda r: (r["data_iso"], r["ora"]), reverse=True)
    return elenco


def riunione(rid: str) -> Optional[dict]:
    v = archivio.leggi_verbale(rid)
    if v is None:
        return None
    rubrica = archivio.leggi_rubrica()
    sem = _readiness(v.get("semaforo"))
    try:
        verbale = Verbale.model_validate(v.get("verbale") or {})
    except Exception:  # noqa: BLE001
        verbale = Verbale()
    data = str(v.get("data", ""))
    try:
        progetto: Optional[Progetto] = archivio.leggi_progetto()
    except (archivio.ErroreArchivio, OSError, ValueError):
        progetto = None
    testo = ""
    if progetto is not None and sem is not None:
        try:
            testo = esporta.whatsapp(verbale, sem, progetto, data)
        except Exception:  # noqa: BLE001
            testo = ""
    return {"id": rid, "data": formati.a_video(data), "data_iso": data,
            "ora": str(v.get("ora", "")), "semaforo": semaforo(sem),
            "verbale": verbale.model_dump(mode="json"), "whatsapp": testo,
            "approvato_da": nome(rubrica, v.get("approvato_da"))}


def oggi() -> str:
    """Data reale del server (solo per panoramica e stato, mai nelle regole)."""
    return date.today().isoformat()
