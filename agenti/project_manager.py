"""Project Manager: dall'analisi della riunione alle modifiche proposte per task e rischi.

proponi() non scrive nulla: prepara le modifiche, mette da parte le voci dubbie spiegando perché
e restituisce avvisi in parole chiare. applica_modifiche() è una funzione pura (nessun file):
la usa l'approvazione dopo il clic di una persona.
"""
from __future__ import annotations

import re
from typing import Callable, Optional

from pydantic import ValidationError

from agenti import llm
from agenti.archivio import persona, prossimo_id
from agenti.formati import (calendario_giorni, citazione_in_testo, da_iso, da_video, frasi,
                            parole, per_esteso, pulisci_scadenza, somiglianza)
from agenti.stato import (NON_IDENTIFICATO, Accantonato, AggiornamentiPM, AggiornamentoTask,
                          Analisi, Modifiche, Persona, Rischio, RischioEstratto, RischioRisolto,
                          Task, TaskEstratto, Trascrizione)

SOGLIA_DOPPIONE = 0.7
LUNGHEZZA_MIN = 5

# Parole che non dicono di che cosa si parla (non legate a nessun compito della demo).
PAROLE_VUOTE = {
    "della", "delle", "dello", "degli", "dalla", "dalle", "dallo", "dagli", "nella", "nelle",
    "nello", "negli", "sulla", "sulle", "sullo", "sugli", "alla", "alle", "allo", "agli",
    "entro", "prima", "dopo", "sempre", "ancora", "anche", "tutti", "tutte", "tutto", "tutta",
    "questo", "questa", "quello", "quella", "nostro", "nostra", "perche", "quando", "molto",
    "fiera", "evento", "arriva", "arrivano", "essere", "fare", "fatto", "stato",
}
PAROLE_GENERICHE = PAROLE_VUOTE | {
    "gestire", "verificare", "controllare", "seguire", "situazione", "sentire", "informazioni",
    "informazione", "capire", "chiedere", "parlare", "aggiornare", "aggiornamento", "occuparsi",
    "questione", "sistemare", "pensare", "vedere", "valutare",
}
_CHIUSURA = re.compile(r"^(superat|risolt|trovat|arrivat|confermat)\w*$")
_SUPERATO = re.compile(r"^(superat|risolt)\w*$")
# Una di queste parole nella frase basta a non chiudere il rischio da soli (nel dubbio resta aperto).
NEGAZIONI = {"non", "nessuno", "nessuna", "mai", "niente", "nulla", "neanche", "nemmeno", "neppure",
             "mica"}
PAROLE_MIN_STESSA_FRASE = 3   # una frase contenuta in un'altra conta solo se ha almeno 3 parole
SOGLIA_STESSA_FRASE = 0.9

Chiedi = Callable[..., object]


# ── utilità di testo ────────────────────────────────────────────────────
def _testo_trascrizione(trascrizione: Optional[Trascrizione]) -> str:
    if trascrizione is None:
        return ""
    pezzi = [trascrizione.testo_completo] + [s.testo for s in trascrizione.segmenti]
    return " ".join(p for p in pezzi if p)


def _citazione_presente(citazione: str, testo: str) -> bool:
    """Stessa regola del validatore: uguale o tratto simile ≥ 0,8 (testi normalizzati)."""
    return citazione_in_testo(citazione, testo)


def _stessa_frase(a: str, b: str) -> bool:
    """Le due citazioni sono la stessa frase: uguali (testo normalizzato), quasi uguali, oppure
    una è un pezzo di parole intere dell'altra lungo almeno PAROLE_MIN_STESSA_FRASE parole.
    "Ok" non è la stessa frase di "chiamo il trasportatore per i bookshop"."""
    pa, pb = parole(a), parole(b)
    if not pa or not pb:
        return False
    if pa == pb or somiglianza(a, b) >= SOGLIA_STESSA_FRASE:
        return True
    corta, lunga = (pa, pb) if len(pa) <= len(pb) else (pb, pa)
    if len(corta) < PAROLE_MIN_STESSA_FRASE:
        return False
    n = len(corta)
    return any(lunga[i:i + n] == corta for i in range(len(lunga) - n + 1))


def _parole_forti(testo: str, escluse: set[str]) -> set[str]:
    return {p for p in parole(testo) if len(p) >= LUNGHEZZA_MIN and p not in escluse}


def _dice_chiuso(testo: str) -> bool:
    """La frase dice che il problema è superato (superato, risolto, trovato, arrivato,
    confermato) e non contiene negazioni: "Il fornitore non ci ha ancora confermato" e
    "Non credo che sia arrivato" non chiudono niente. Nel dubbio il rischio resta aperto."""
    lista = parole(testo)
    return not (NEGAZIONI & set(lista)) and any(_CHIUSURA.match(p) for p in lista)


def _passaggi(citazione: str, testo: str) -> list[str]:
    """Le frasi vere della riunione dove si trova la citazione (una, o due di seguito);
    se non si ritrovano così, tutto il testo."""
    frasi_testo = frasi(testo)
    singole = [f for f in frasi_testo if citazione_in_testo(citazione, f)]
    if singole:
        return singole
    coppie = [f"{a} {b}" for a, b in zip(frasi_testo, frasi_testo[1:])
              if citazione_in_testo(citazione, f"{a} {b}")]
    return coppie or [testo]


def _chiusura_detta(citazione: str, testo: str) -> bool:
    """Il rischio si chiude solo se lo dicono la citazione E la frase vera della riunione:
    la tolleranza di 0,8 non deve far passare una citazione a cui il modello ha tolto il "non"."""
    return _dice_chiuso(citazione) and any(_dice_chiuso(p) for p in _passaggi(citazione, testo))


def _dice_superato_senza_non(citazione: str) -> bool:
    lista = parole(citazione)
    return "non" not in lista and any(_SUPERATO.match(p) for p in lista)


def _scadenza_valida(valore: Optional[str], data_riunione: str) -> Optional[str]:
    """Solo una data AAAA-MM-GG non precedente alla riunione; altrimenti None."""
    testo = pulisci_scadenza(valore)
    giorno = da_iso(testo)
    riunione = da_iso(data_riunione)
    if giorno is None:
        return None
    if riunione is not None and giorno < riunione:
        return None
    return giorno.isoformat()


def _chi(rubrica: list[Persona], pid: str) -> str:
    """Al modello solo id, nome e ruolo (nessun altro dato della rubrica)."""
    p = persona(rubrica, pid)
    if p is None:
        return "nessuno" if pid in ("", NON_IDENTIFICATO) else pid
    return f"{p.id} ({p.nome}, {p.ruolo})"


def _aperto_t(t: Task) -> bool:
    return t.stato != "completato"


def _aperto_r(r: Rischio) -> bool:
    return r.stato != "risolto"


# ── chiamata al modello ─────────────────────────────────────────────────
def _messaggio_utente(task_aperti: list[Task], rischi_aperti: list[Rischio],
                      rubrica: list[Persona], trascrizione: Optional[Trascrizione],
                      data_riunione: str) -> str:
    righe = [f"Data della riunione: {per_esteso(data_riunione, con_giorno=True)}.", "",
             "Task APERTI:"]
    if task_aperti:
        for t in task_aperti:
            scad = per_esteso(t.scadenza) if t.scadenza else "nessuna"
            righe.append(f"- {t.id} | {t.titolo} | assegnato a {_chi(rubrica, t.assegnatario_id)}"
                         f" | stato {t.stato} | scadenza {scad}")
    else:
        righe.append("- nessuno")
    righe += ["", "Rischi APERTI:"]
    if rischi_aperti:
        for r in rischi_aperti:
            righe.append(f"- {r.id} | {r.descrizione} | impatto {r.impatto}")
    else:
        righe.append("- nessuno")
    righe += ["", "Calendario (per scrivere le scadenze come AAAA-MM-GG):",
              calendario_giorni(data_riunione), "", "Trascrizione della nuova riunione:"]
    if trascrizione is not None and trascrizione.segmenti:
        righe += [f"[{s.n}] {s.testo}" for s in trascrizione.segmenti]
    else:
        righe.append(_testo_trascrizione(trascrizione))
    return "\n".join(righe)


def _chiedi_aggiornamenti(task_aperti, rischi_aperti, rubrica, trascrizione, data_riunione,
                          chiedi: Optional[Chiedi], avvisi: list[str]) -> AggiornamentiPM:
    funzione = chiedi or llm.chiedi  # risolta al momento della chiamata
    try:
        risposta = funzione(llm.leggi_prompt("project_manager"),   # file mancante: LLMErrore
                            _messaggio_utente(task_aperti, rischi_aperti, rubrica, trascrizione,
                                              data_riunione),
                            AggiornamentiPM)
        if not isinstance(risposta, AggiornamentiPM):
            risposta = AggiornamentiPM.model_validate(risposta)
        return risposta
    except llm.LLMErrore as e:
        avvisi.append(f"Il controllo dei task e dei rischi aperti non è riuscito ({e}). "
                      "Nessun aggiornamento proposto: controlla a mano lo stato dei compiti.")
    except (ValidationError, TypeError, ValueError):
        avvisi.append("Il modello ha risposto in un formato non valido sui task aperti. "
                      "Nessun aggiornamento proposto: controlla a mano lo stato dei compiti.")
    return AggiornamentiPM()


def _filtra_aggiornamenti(risposta: AggiornamentiPM, task_aperti: list[Task],
                          rischi_aperti: list[Rischio], testo: str, data_riunione: str,
                          avvisi: list[str]) -> tuple[list[AggiornamentoTask], list[RischioRisolto]]:
    """Tiene solo id aperti e citazioni presenti; un aggiornamento per id (vale l'ultimo).
    Gli avvisi parlano di titoli e descrizioni, mai di codici interni."""
    titoli = {t.id: t.titolo for t in task_aperti}
    descrizioni = {r.id: r.descrizione for r in rischi_aperti}

    aggiornamenti: dict[str, AggiornamentoTask] = {}
    for a in risposta.aggiornamenti:
        if a.id not in titoli:
            avvisi.append("Il modello ha proposto di aggiornare un compito che non è tra quelli "
                          "aperti: proposta ignorata.")
            continue
        if not _citazione_presente(a.citazione, testo):
            avvisi.append(f"Compito «{titoli[a.id]}»: l'aggiornamento proposto non cita una frase "
                          "della riunione, quindi non è stato applicato. Controlla a mano.")
            continue
        a = a.model_copy()
        if a.scadenza is not None:
            valida = _scadenza_valida(a.scadenza, data_riunione)
            if valida is None and pulisci_scadenza(a.scadenza) is not None:
                avvisi.append(f"Compito «{titoli[a.id]}»: la nuova scadenza proposta non è una "
                              "data valida dal giorno della riunione in poi, resta quella attuale.")
            a.scadenza = valida
        aggiornamenti.pop(a.id, None)  # il modello ripete lo stesso id: vale l'ultimo
        aggiornamenti[a.id] = a

    risolti: dict[str, RischioRisolto] = {}
    for r in risposta.rischi_risolti:
        if r.id not in descrizioni:
            avvisi.append("Il modello ha proposto di chiudere un rischio che non è tra quelli "
                          "aperti: proposta ignorata.")
            continue
        if not _citazione_presente(r.citazione, testo):
            avvisi.append(f"Rischio «{descrizioni[r.id]}»: la chiusura proposta non cita una frase "
                          "della riunione, quindi il rischio resta aperto.")
            continue
        if not _chiusura_detta(r.citazione, testo):
            avvisi.append(f"Rischio «{descrizioni[r.id]}»: resta aperto perché la frase citata non "
                          "dice che il problema è superato. Se è risolto, chiudilo a mano.")
            continue
        risolti.pop(r.id, None)
        risolti[r.id] = r.model_copy()
    return list(aggiornamenti.values()), list(risolti.values())


# ── task nuovi ──────────────────────────────────────────────────────────
def _doppione(estratto: TaskEstratto, esistenti: list[Task]) -> Optional[Task]:
    """Task della stessa persona con titolo simile (≥ 0,7). Per i doppioni si passano solo i task
    aperti; con i completati serve a mettere da parte (mai a far sparire) un lavoro forse da rifare."""
    if estratto.assegnatario_id in ("", NON_IDENTIFICATO):
        return None
    for t in esistenti:
        if (t.assegnatario_id == estratto.assegnatario_id
                and somiglianza(estratto.titolo, t.titolo) >= SOGLIA_DOPPIONE):
            return t
    return None


def _compito_doppio(estratto: TaskEstratto, task_aperti: list[Task]) -> Optional[Task]:
    """Task senza impegno il cui argomento è tutto nel titolo di un compito aperto."""
    if estratto.assegnatario_id not in ("", NON_IDENTIFICATO):
        return None
    argomento = _parole_forti(estratto.titolo, PAROLE_GENERICHE)
    if not argomento:
        return None
    for t in task_aperti:
        if argomento <= set(parole(t.titolo)):
            return t
    return None


def _riga_task(estratto: TaskEstratto, id_task: str, id_riunione: str,
               data_riunione: str) -> Task:
    scadenza = da_iso(pulisci_scadenza(estratto.scadenza))
    return Task(
        id=id_task, titolo=estratto.titolo, descrizione=estratto.descrizione,
        assegnatario_id=estratto.assegnatario_id or NON_IDENTIFICATO,
        scadenza=scadenza.isoformat() if scadenza else "",
        stato="aperto", tipo=estratto.tipo, citazione=estratto.citazione,
        riunione_origine=id_riunione, aggiornato_il=data_riunione, approvato_da="",
        critico=bool(estratto.critico), da_confermare=False,
    )


def _azione_proposta(descrizione: str, task_nuovi: list[Task]) -> str:
    parole_rischio = _parole_forti(descrizione, PAROLE_VUOTE)
    for t in task_nuovi:
        if parole_rischio & _parole_forti(t.titolo, PAROLE_VUOTE):
            return t.id
    return ""


def _rischio_gia_risolto(estratto: RischioEstratto, risolti: list[RischioRisolto],
                         rischi: dict[str, Rischio]) -> Optional[Rischio]:
    for rr in risolti:
        if not _stessa_frase(estratto.citazione, rr.citazione):
            continue
        chiuso = rischi.get(rr.id)
        if chiuso is None:
            continue
        if _dice_superato_senza_non(estratto.citazione):   # la SUA frase, non quella del chiuso
            return chiuso
        mie = _parole_forti(estratto.descrizione, PAROLE_VUOTE)
        if mie and mie <= set(parole(chiuso.descrizione)):
            return chiuso
    return None


# ── funzione pubblica: proposta ─────────────────────────────────────────
def proponi(analisi: Analisi, trascrizione: Optional[Trascrizione], task_esistenti: list[Task],
            rischi_esistenti: list[Rischio], rubrica: list[Persona], data_riunione: str,
            id_riunione: str, *, chiedi: Optional[Chiedi] = None
            ) -> tuple[Modifiche, Analisi, list[str]]:
    """Prepara le modifiche (nessuna scrittura). Restituisce modifiche, analisi ripulita, avvisi."""
    avvisi: list[str] = []
    modifiche = Modifiche()
    analisi_out = analisi.model_copy(deep=True)
    testo = _testo_trascrizione(trascrizione)

    task_aperti = [t for t in task_esistenti if _aperto_t(t)]
    rischi_aperti = [r for r in rischi_esistenti if _aperto_r(r)]

    # 1. aggiornamenti dei task e rischi aperti (solo se ce ne sono)
    if task_aperti or rischi_aperti:
        risposta = _chiedi_aggiornamenti(task_aperti, rischi_aperti, rubrica, trascrizione,
                                         data_riunione, chiedi, avvisi)
        modifiche.aggiornamenti, modifiche.rischi_risolti = _filtra_aggiornamenti(
            risposta, task_aperti, rischi_aperti, testo, data_riunione, avvisi)

    titoli_aperti = {t.id: t.titolo for t in task_aperti}
    descrizioni_aperte = {r.id: r.descrizione for r in rischi_aperti}
    citazioni_usate = [(a.citazione, f"aggiorna il compito «{titoli_aperti[a.id]}»", a.id)
                       for a in modifiche.aggiornamenti]
    citazioni_usate += [(r.citazione, f"chiude il rischio «{descrizioni_aperte[r.id]}»", r.id)
                        for r in modifiche.rischi_risolti]
    id_usati = [t.id for t in task_esistenti]
    accantonati: list[Accantonato] = []

    def prossimo_accantonato() -> str:
        return f"A{len(accantonati) + 1}"

    def metti_da_parte(estratto: TaskEstratto, motivo: str, esistente: str) -> None:
        riga = _riga_task(estratto, "", id_riunione, data_riunione)
        accantonati.append(Accantonato(id=prossimo_accantonato(), tipo="task", titolo=estratto.titolo,
                                       motivo=motivo, compito_esistente=esistente,
                                       riga=riga.model_dump()))

    task_completati = [t for t in task_esistenti if not _aperto_t(t)]

    # 2. task nuovi, doppioni, compiti doppi
    for estratto in analisi_out.task:
        uso = next(((cosa, rif) for c, cosa, rif in citazioni_usate
                    if estratto.citazione and _stessa_frase(estratto.citazione, c)), None)
        if uso is not None:
            # la frase è già usata per aggiornare un task o chiudere un rischio: decide una persona
            cosa, rif = uso
            metti_da_parte(estratto, f"La stessa frase {cosa}: forse non è un lavoro nuovo. "
                                     "Decidi tu se aggiungerlo.", rif)
            avvisi.append(f"Compito «{estratto.titolo}» messo da parte: la stessa frase {cosa}. "
                          "Decidi tu se aggiungerlo come lavoro nuovo.")
            continue
        doppio = _doppione(estratto, task_aperti)
        if doppio is not None:
            if doppio.id not in modifiche.task_citati:
                modifiche.task_citati.append(doppio.id)
            if doppio.da_confermare and doppio.id not in modifiche.confermati:
                modifiche.confermati.append(doppio.id)
            continue
        fatto = _doppione(estratto, task_completati)
        if fatto is not None:
            # simile a un compito già completato: forse è lo stesso, forse è da rifare
            metti_da_parte(estratto, f"Somiglia al compito «{fatto.titolo}», già completato: forse "
                                     "è lo stesso lavoro, forse va rifatto. Decidi tu se aggiungerlo.",
                           fatto.id)
            continue
        aperto = _compito_doppio(estratto, task_aperti)
        if aperto is not None:
            metti_da_parte(estratto, f"Nessuno l'ha preso in carico e l'argomento è già nel compito "
                                     f"aperto «{aperto.titolo}»: forse è lo stesso lavoro. "
                                     "Decidi tu se aggiungerlo.", aperto.id)
            continue
        nuovo_id = prossimo_id("T", id_usati)
        id_usati.append(nuovo_id)
        modifiche.task_nuovi.append(_riga_task(estratto, nuovo_id, id_riunione, data_riunione))

    # id delle righe messe da parte: dopo i task nuovi, così "tieni" non crea doppioni di id
    for a in accantonati:
        a.riga["id"] = prossimo_id("T", id_usati)
        id_usati.append(a.riga["id"])

    # 3. rischi nuovi e rischi già risolti
    per_id_rischi = {r.id: r for r in rischi_esistenti}
    id_rischi = [r.id for r in rischi_esistenti]
    rischi_tenuti: list[RischioEstratto] = []
    rischi_da_parte: list[Accantonato] = []
    for estratto in analisi_out.rischi:
        riga = Rischio(
            id="", descrizione=estratto.descrizione, impatto=estratto.impatto,
            stato="aperto", citazione=estratto.citazione, riunione_origine=id_riunione,
            aggiornato_il=data_riunione,
            azione_id=_azione_proposta(estratto.descrizione, modifiche.task_nuovi))
        chiuso = _rischio_gia_risolto(estratto, modifiche.rischi_risolti, per_id_rischi)
        if chiuso is not None:
            voce = Accantonato(
                id=prossimo_accantonato(), tipo="rischio", titolo=estratto.descrizione,
                motivo=(f"La stessa frase chiude il rischio «{chiuso.descrizione}»: "
                        "sembra un problema già superato, non un rischio nuovo. "
                        "Decidi tu se aggiungerlo."),
                compito_esistente=chiuso.id, riga=riga.model_dump())
            accantonati.append(voce)
            rischi_da_parte.append(voce)
            continue
        riga.id = prossimo_id("R", id_rischi)
        id_rischi.append(riga.id)
        rischi_tenuti.append(estratto)
        modifiche.rischi_nuovi.append(riga)
    for voce in rischi_da_parte:  # id dopo i rischi nuovi, come per i task
        voce.riga["id"] = prossimo_id("R", id_rischi)
        id_rischi.append(voce.riga["id"])
    analisi_out.rischi = rischi_tenuti  # un rischio già risolto non entra in verbale e sintesi

    modifiche.accantonati = accantonati
    return modifiche, analisi_out, avvisi


# ── funzione pubblica: applicazione (pura) ──────────────────────────────
def _data_a_mano(valore: str) -> Optional[str]:
    testo = pulisci_scadenza(valore)
    giorno = da_iso(testo)
    if giorno is not None:
        return giorno.isoformat()
    return da_video(testo) if testo else None


def applica_modifiche(task: list[Task], rischi: list[Rischio], modifiche: Modifiche,
                      data_riunione: str, approvato_da: str = ""
                      ) -> tuple[list[Task], list[Rischio]]:
    """Restituisce le nuove liste di task e rischi; gli originali non cambiano."""
    task = [t.model_copy(deep=True) for t in task]
    rischi = [r.model_copy(deep=True) for r in rischi]
    per_id = {t.id: t for t in task}
    rischi_per_id = {r.id: r for r in rischi}
    riunione = da_iso(data_riunione)

    def tocca(t) -> None:
        t.aggiornato_il = data_riunione

    # aggiornamenti dei task esistenti
    for a in modifiche.aggiornamenti:
        t = per_id.get(a.id)
        if t is None:
            continue
        t.stato = a.stato
        if a.stato != "completato":
            giorno = da_iso(pulisci_scadenza(a.scadenza))
            if giorno is not None and (riunione is None or giorno >= riunione):
                t.scadenza = giorno.isoformat()
        tocca(t)

    # rischi risolti
    for rr in modifiche.rischi_risolti:
        r = rischi_per_id.get(rr.id)
        if r is None:
            continue
        r.stato = "risolto"
        tocca(r)

    rinominati: dict[str, str] = {}

    def aggiungi_task(nuovo: Task) -> None:
        nuovo = nuovo.model_copy(deep=True)
        if not nuovo.id or nuovo.id in per_id:
            vecchio = nuovo.id
            nuovo.id = prossimo_id("T", per_id.keys())
            if vecchio:
                rinominati[vecchio] = nuovo.id
        if approvato_da:
            nuovo.approvato_da = approvato_da
        tocca(nuovo)
        task.append(nuovo)
        per_id[nuovo.id] = nuovo

    def aggiungi_rischio(nuovo: Rischio) -> None:
        nuovo = nuovo.model_copy(deep=True)
        if not nuovo.id or nuovo.id in rischi_per_id:
            nuovo.id = prossimo_id("R", rischi_per_id.keys())
        if nuovo.azione_id in rinominati:
            nuovo.azione_id = rinominati[nuovo.azione_id]
        tocca(nuovo)
        rischi.append(nuovo)
        rischi_per_id[nuovo.id] = nuovo

    for t in modifiche.task_nuovi:
        aggiungi_task(t)
    for r in modifiche.rischi_nuovi:
        aggiungi_rischio(r)

    # voci messe da parte: entrano solo con "Aggiungi lo stesso"
    for a in modifiche.accantonati:
        if a.decisione != "tieni" or not a.riga:
            continue
        try:
            if a.tipo == "task":
                aggiungi_task(Task.model_validate(a.riga))
            elif a.tipo == "rischio":
                aggiungi_rischio(Rischio.model_validate(a.riga))
        except ValidationError:
            continue

    def trova(tid: str) -> Optional[Task]:
        # un id preso nel frattempo: la correzione segue il task nuovo rinumerato
        return per_id.get(rinominati.get(tid, tid))

    # confermati a voce
    for tid in modifiche.confermati:
        t = trova(tid)
        if t is None:
            continue
        t.da_confermare = False
        tocca(t)

    # riassegnati: nuova persona, da confermare a voce (vince su una conferma della persona di prima)
    for tid, pid in modifiche.riassegnati.items():
        t = trova(tid)
        if t is None or not pid or pid == t.assegnatario_id:
            continue
        t.assegnatario_id = pid
        t.da_confermare = True
        tocca(t)

    # scadenze messe a mano (AAAA-MM-GG o gg-mm-aaaa); un valore non valido non cambia nulla
    for tid, valore in modifiche.scadenze.items():
        t = trova(tid)
        data = _data_a_mano(valore) if t is not None else None
        if t is None or data is None:
            continue
        t.scadenza = data
        tocca(t)

    return task, rischi
