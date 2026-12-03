"""Pipeline degli agenti: dalla registrazione (o da una trascrizione pronta) alla Proposta.

Funzioni in sequenza, niente grafo:
conversione dell'audio -> trascrittore -> analista (validatore, secondo tentativo con gli errori,
dubbi chiusi: lo fa `analista.analizza`) -> project manager -> bozze delle email e solleciti ->
semaforo (lo stesso calcolo del ricalcolo al passo ②) -> verbale e sintesi -> controllo della
sintesi -> Proposta.

La pipeline NON scrive file e NON invia email: legge soltanto rubrica, evento, task, rischi,
anagrafiche e verbali. Scrive e invia solo l'approvazione, dopo il clic di una persona.
La data della riunione è obbligatoria (mai "oggi").
"""
from __future__ import annotations

import time
from datetime import date, datetime
from typing import Callable, Optional, Union

import numpy as np

from agenti import (analista, archivio, audio, config, contenuti, formati, llm, project_manager,
                    readiness, riassunto, solleciti, validatore)
from agenti import trascrittore as modulo_trascrittore
from agenti.stato import Accantonato, Interlocutore, Modifiche, Persona, Proposta, Trascrizione

PASSI = (
    "Conversione dell'audio",
    "Trascrizione",
    "Analisi",
    "Project Manager",
    "Bozze e semaforo",
    "Riassunto",
    "Controllo della sintesi",
)

# Voci del verbale salvato (data/riunioni/<id>.json) con gli id dei task le cui email sono partite.
# INTERFACCE.md dice "email_task_inviate"; l'approvazione oggi scrive "email_partite": valgono tutte e due.
CHIAVE_EMAIL_PARTITE = "email_partite"
CHIAVI_EMAIL_PARTITE = ("email_task_inviate", CHIAVE_EMAIL_PARTITE)

Ingresso = Union[Trascrizione, np.ndarray, bytes, list, tuple, None]


class PipelineErrore(ValueError):
    """Errore della pipeline in parole chiare, da mostrare così com'è."""


# ── aiuti ──────────────────────────────────────────────────────────────
def _data_iso(data_riunione: Union[str, date, None]) -> str:
    """La data della riunione come "AAAA-MM-GG"; accetta anche un oggetto date."""
    if isinstance(data_riunione, datetime):
        return data_riunione.date().isoformat()
    if isinstance(data_riunione, date):
        return data_riunione.isoformat()
    testo = data_riunione.strip() if isinstance(data_riunione, str) else ""
    if not testo or formati.da_iso(testo) is None:
        raise PipelineErrore("Indica la data della riunione (giorno, mese e anno) prima di "
                             "avviare l'analisi.")
    return testo


def nuovo_id_riunione(data_riunione: str, ora: str = "") -> str:
    """'R' + data senza trattini + cifre dell'ora; unico rispetto ai verbali già salvati."""
    base = "R" + data_riunione.replace("-", "") + "".join(c for c in (ora or "") if c.isdigit())
    candidato, n = base, 2
    while archivio.esiste_verbale(candidato):
        candidato = f"{base}-{n}"
        n += 1
    return candidato


def _email_gia_partite() -> set[str]:
    """Id dei task le cui email sono già partite, letti dai verbali approvati (sola lettura).
    Un verbale illeggibile si salta: al massimo si prepara una bozza in più, che una persona vede."""
    partite: set[str] = set()
    for id_riunione in archivio.elenco_riunioni():
        try:
            verbale = archivio.leggi_verbale(id_riunione) or {}
        except (OSError, ValueError):
            continue
        if not isinstance(verbale, dict):
            continue
        for chiave in CHIAVI_EMAIL_PARTITE:
            valori = verbale.get(chiave)
            if isinstance(valori, list):
                partite.update(str(v) for v in valori)
    return partite


def _presenti(interlocutori: list[Interlocutore], rubrica: list[Persona],
              confermati: Optional[list[str]] = None) -> list[str]:
    """Persone della rubrica riconosciute dalle parole (non dalla voce), in ordine di comparsa,
    poi chi ha confermato l'invito. Senza doppioni; chi è fuori rubrica non entra.
    È solo il punto di partenza: l'elenco lo corregge una persona."""
    ids = {p.id for p in rubrica}
    presenti: list[str] = []
    for pid in [i.persona_id for i in interlocutori] + list(confermati or []):
        if pid in ids and pid not in presenti:
            presenti.append(pid)
    return presenti


def _trascrizione_vuota(t: Trascrizione) -> bool:
    return not any(s.testo.strip() for s in t.segmenti) and not t.testo_completo.strip()


def _segnale(ingresso: Ingresso) -> np.ndarray:
    """L'audio come segnale in memoria (16 kHz mono), qualunque sia la forma ricevuta."""
    if isinstance(ingresso, np.ndarray):
        return ingresso
    if isinstance(ingresso, (bytes, bytearray)):
        return audio.converti(bytes(ingresso))
    if isinstance(ingresso, (list, tuple)) and ingresso:
        return audio.converti_parti(list(ingresso))
    if config.nodi_finti():
        return np.zeros(0, dtype=np.float32)
    raise PipelineErrore("Carica almeno un file audio della riunione.")


def _metti_da_parte(modifiche: Modifiche, da_verificare: list[str], frase: str,
                    motivo: str) -> None:
    """Una frase della sintesi non entra: diventa una voce da decidere, con il motivo."""
    motivo = (motivo or "non si ritrova nei dati della riunione").strip().rstrip(".")
    modifiche.accantonati.append(Accantonato(
        id=f"A{len(modifiche.accantonati) + 1}", tipo="frase", titolo=frase,
        motivo=f"Frase della sintesi messa da parte: {motivo}. Decidi tu se tenerla."))
    da_verificare.append(f"Frase della sintesi messa da parte: «{frase}» ({motivo}).")


# ── pipeline ───────────────────────────────────────────────────────────
def analizza_riunione(audio_o_trascrizione: Ingresso, data_riunione: Union[str, date],
                      ora: str = "", id_riunione: str = "",
                      rubrica: Optional[list[Persona]] = None, *,
                      invitati: Optional[list[str]] = None,
                      presenti: Optional[list[str]] = None,
                      calendario_id: Optional[str] = None,
                      avanzamento: Optional[Callable[[str], None]] = None,
                      chiedi: Optional[Callable] = None,
                      trascrittore: Optional[Callable] = None) -> Proposta:
    """Restituisce la Proposta da rivedere, solo in memoria.

    audio_o_trascrizione: una Trascrizione già pronta (niente Whisper), un segnale numpy, i byte
      di un file, un elenco di parti (bytes, nome) oppure None (solo con i nodi finti).
    id_riunione vuoto: si calcola da data e ora. rubrica None: si legge quella salvata.
    invitati: id delle persone invitate (servono per gli omonimi).
    presenti: id di chi ha confermato l'invito; si aggiungono alle persone riconosciute.
    trascrittore(segnale, rubrica) -> Trascrizione sostituisce Whisper; chiedi sostituisce il modello.

    Errori che risalgono, tutti in parole chiare: PipelineErrore (data, audio mancante, nessuna
    parola, evento mancante), audio.AudioErrore, llm.LLMErrore dell'analisi. Gli errori del modello
    nel project manager, nelle bozze e nella sintesi non fermano la proposta: vanno "Da controllare".
    """
    data = _data_iso(data_riunione)
    ora = (ora or "").strip()
    tempi: dict[str, float] = {}
    da_verificare: list[str] = []
    inizio = [0.0]

    def passo(nome: str) -> None:
        inizio[0] = time.perf_counter()
        if avanzamento is not None:
            avanzamento(nome)

    def fine(nome: str) -> None:
        tempi[nome] = round(time.perf_counter() - inizio[0], 3)

    # dati letti all'inizio (sola lettura)
    if rubrica is None:
        rubrica = archivio.leggi_rubrica()
    try:
        progetto = archivio.leggi_progetto()
    except archivio.ErroreArchivio as errore:
        raise PipelineErrore(f"Prima di analizzare una riunione serve l'evento. {errore}") from errore
    id_riunione = (id_riunione or "").strip() or nuovo_id_riunione(data, ora)

    # 1. conversione dell'audio (in memoria); con una trascrizione pronta non serve
    passo(PASSI[0])
    pronta = audio_o_trascrizione if isinstance(audio_o_trascrizione, Trascrizione) else None
    segnale = None if pronta is not None else _segnale(audio_o_trascrizione)
    fine(PASSI[0])

    # 2. trascrizione (Whisper locale, o la fixture con i nodi finti)
    passo(PASSI[1])
    if pronta is not None:
        trascrizione = pronta
    else:
        trascrivi = trascrittore or modulo_trascrittore.trascrivi
        trascrizione = trascrivi(segnale, rubrica)
    if _trascrizione_vuota(trascrizione):
        raise PipelineErrore("Nella registrazione non si sente nessuna parola: controlla il "
                             "file audio e riprova.")
    fine(PASSI[1])

    # 3. analisi: modello, validatore, secondo tentativo con gli errori, dubbi chiusi
    passo(PASSI[2])
    try:
        analisi, dubbi = analista.analizza(trascrizione, rubrica, data, invitati=invitati,
                                           data_evento=progetto.data_evento, chiedi=chiedi)
    except llm.LLMErrore as errore:
        raise llm.LLMErrore(f"L'analisi della riunione non è riuscita. {errore}") from errore
    da_verificare.extend(dubbi)
    fine(PASSI[2])

    # 4. project manager (task e rischi letti dall'archivio, nessuna scrittura)
    passo(PASSI[3])
    task_prima = archivio.leggi_task()
    rischi_prima = archivio.leggi_rischi()
    modifiche, analisi, avvisi_pm = project_manager.proponi(
        analisi, trascrizione, task_prima, rischi_prima, rubrica, data, id_riunione, chiedi=chiedi)
    da_verificare.extend(avvisi_pm)
    fine(PASSI[3])

    # 5. bozze (email dei task + solleciti) e semaforo
    passo(PASSI[4])
    da_scrivere = contenuti.task_da_scrivere(modifiche, task_prima, _email_gia_partite())
    bozze, avvisi_bozze = contenuti.bozze_task(da_scrivere, progetto, rubrica,
                                               archivio.leggi_clienti_vip(), chiedi=chiedi)
    da_verificare.extend(avvisi_bozze)
    bozze.extend(solleciti.solleciti(modifiche.rischi_nuovi, archivio.leggi_fornitori(),
                                     rubrica, progetto))
    proposta = Proposta(id_riunione=id_riunione, data=data, ora=ora, trascrizione=trascrizione,
                        analisi=analisi, modifiche=modifiche, bozze=bozze,
                        calendario_id=calendario_id)
    # stesso calcolo del passo ②: le voci messe da parte non decise non contano
    semaforo = readiness.ricalcola(proposta, task_prima, rischi_prima, rubrica, progetto, nota="")
    fine(PASSI[4])

    # 6. riassunto: verbale in codice, sintesi dal modello (senza lo stato dell'evento)
    passo(PASSI[5])
    task_dopo, rischi_dopo = project_manager.applica_modifiche(task_prima, rischi_prima,
                                                               modifiche, data)
    gia_presenti = _presenti(analisi.interlocutori, rubrica, presenti)
    verbale = riassunto.componi_verbale(task_dopo, rischi_dopo, analisi, gia_presenti, rubrica,
                                        modifiche)
    novita = riassunto.novita_per_sintesi(task_prima, rischi_prima, modifiche, rubrica)
    righe = riassunto.base_sintesi(verbale, novita)
    messe: list[dict] = []
    try:
        sintesi = riassunto.scrivi_sintesi(righe, chiedi=chiedi, messe_da_parte=messe,
                                           nome_evento=progetto.nome_evento)
    except llm.LLMErrore as errore:
        sintesi = ""
        da_verificare.append(f"La sintesi non è stata scritta: {errore} Scrivila a mano se serve.")
    fine(PASSI[5])

    # 7. controllo della sintesi: le frasi non controllabili si mettono da parte, con il motivo
    passo(PASSI[6])
    for voce in messe:
        _metti_da_parte(modifiche, da_verificare, voce.get("frase", ""), voce.get("motivo", ""))
    sintesi_ok, tolte = validatore.controlla_sintesi(sintesi, verbale, rubrica)
    riferimento = verbale.model_copy(update={"sintesi": ""})
    for frase in tolte:
        _metti_da_parte(modifiche, da_verificare, frase,
                        validatore.motivo_frase(frase, riferimento, rubrica))
    verbale.sintesi = sintesi_ok
    fine(PASSI[6])

    return proposta.model_copy(update={
        "modifiche": modifiche, "semaforo": semaforo, "verbale": verbale,
        "da_verificare": da_verificare, "tempi": tempi, "presenti": gia_presenti,
        "base_sintesi": righe})


def esegui(audio_in: Ingresso = None, data_riunione: Union[str, date, None] = None,
           ora: str = "", *, trascrizione: Optional[Trascrizione] = None,
           presenti: Optional[list[str]] = None, invitati: Optional[list[str]] = None,
           calendario_id: Optional[str] = None, id_riunione: str = "",
           avanzamento: Optional[Callable[[str], None]] = None,
           chiedi: Optional[Callable] = None,
           trascrittore: Optional[Callable] = None) -> Proposta:
    """Come analizza_riunione, con la firma usata dall'analisi in sottofondo (`lavoro`):
    audio_in = parti (bytes, nome), segnale numpy o None; `trascrizione` pronta ha la precedenza."""
    ingresso = trascrizione if trascrizione is not None else audio_in
    return analizza_riunione(ingresso, data_riunione, ora, id_riunione, invitati=invitati,
                             presenti=presenti, calendario_id=calendario_id,
                             avanzamento=avanzamento, chiedi=chiedi, trascrittore=trascrittore)
