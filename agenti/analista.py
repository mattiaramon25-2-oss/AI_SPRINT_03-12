"""Analista (modello di linguaggio): task, rischi, decisioni, domande aperte e chi parla.

Al modello vanno solo i dati necessari: rubrica (id, nome, cognome, ruolo), calendario dei giorni,
segmenti numerati. Risposta con schema Analisi, poi il validatore in codice; con errori un secondo
tentativo con il prompt di retry; i dubbi rimasti diventano frasi "Da controllare".
Gli errori del modello (llm.LLMErrore) arrivano alla pipeline come frase leggibile.
"""
from __future__ import annotations

from agenti import archivio, config, formati, llm
from agenti.stato import Analisi, Persona, Trascrizione
from agenti.validatore import chiudi_dubbi, con_segmenti, valida

GIORNI_MINIMI = 45   # giorni del calendario dopo la riunione, anche se l'evento è più vicino
GIORNI_MASSIMI = 366  # mai più di un anno: una data dell'evento sbagliata non gonfia il messaggio


def _data_evento_salvata() -> str | None:
    """Data dell'evento corrente, se c'è; senza evento il calendario usa i giorni minimi."""
    try:
        return archivio.leggi_progetto().data_evento
    except (archivio.ErroreArchivio, OSError, ValueError):
        return None


def _giorni_calendario(data_riunione: str, data_evento: str | None) -> int:
    """Dalla riunione fino all'evento compreso (almeno GIORNI_MINIMI, al massimo GIORNI_MASSIMI)."""
    inizio, fine = formati.da_iso(data_riunione), formati.da_iso(data_evento)
    if inizio is None or fine is None:
        return GIORNI_MINIMI
    return min(GIORNI_MASSIMI, max(GIORNI_MINIMI, (fine - inizio).days + 1))


def _avviso_evento_lontano(data_riunione: str, data_evento: str | None) -> list[str]:
    inizio, fine = formati.da_iso(data_riunione), formati.da_iso(data_evento)
    if inizio is None or fine is None or (fine - inizio).days + 1 <= GIORNI_MASSIMI:
        return []
    return [f"La data dell'evento ({formati.a_video(data_evento)}) è a più di un anno dalla riunione: "
            f"controlla che sia giusta. Le date dei compiti oltre un anno vanno scritte a mano."]


def messaggio_utente(trascrizione: Trascrizione, rubrica: list[Persona], data_riunione: str,
                     data_evento: str | None = None) -> str:
    persone = "\n".join(f"- {p.id}: {p.nome} {p.cognome}, {p.ruolo or 'ruolo non indicato'}"
                        for p in rubrica)
    giorni = _giorni_calendario(data_riunione, data_evento)
    if trascrizione.segmenti:
        segmenti = "\n".join(f"[{s.n}] {s.testo.strip()}" for s in trascrizione.segmenti)
    else:
        segmenti = f"[1] {trascrizione.testo_completo.strip()}"
    return (
        f"Data della riunione: {formati.per_esteso(data_riunione, con_giorno=True)}.\n\n"
        f"Rubrica del team (usa solo questi id):\n{persone}\n\n"
        f"Calendario (giorno = data AAAA-MM-GG):\n{formati.calendario_giorni(data_riunione, giorni)}\n\n"
        f"Trascrizione divisa in segmenti numerati:\n{segmenti}\n"
    )


def _messaggio_retry(utente: str, precedente: Analisi, errori: list[str]) -> str:
    elenco = "\n".join(f"- {e}" for e in errori)
    retry = llm.leggi_prompt("analista_retry").replace("{errori}", elenco)
    return f"{utente}\nLa tua risposta precedente:\n{precedente.model_dump_json()}\n\n{retry}"


def _analisi_finta() -> Analisi:
    percorso = config.cartella_fixtures() / "analisi_riunione1.json"
    return Analisi.model_validate_json(percorso.read_text(encoding="utf-8"))


def analizza(trascrizione: Trascrizione, rubrica: list[Persona], data_riunione: str, *,
             invitati: list[str] | None = None, data_evento: str | None = None,
             chiedi=None) -> tuple[Analisi, list[str]]:
    """Restituisce l'analisi validata e le frasi "Da controllare" (in parole chiare).

    invitati: id delle persone invitate (servono per gli omonimi).
    data_evento: fin dove arriva il calendario; se manca si legge l'evento salvato.
    """
    trascrizione = con_segmenti(trascrizione)   # solo testo: un segmento [1], come lo vede il modello
    if config.nodi_finti():
        analisi, _ = valida(_analisi_finta(), trascrizione, rubrica, data_riunione, invitati)
        return chiudi_dubbi(analisi, trascrizione, rubrica, data_riunione)

    chiedi = chiedi or llm.chiedi
    sistema = llm.leggi_prompt("analista")      # file mancante: LLMErrore, frase leggibile
    if data_evento is None:
        data_evento = _data_evento_salvata()
    utente = messaggio_utente(trascrizione, rubrica, data_riunione, data_evento)
    avvisi = _avviso_evento_lontano(data_riunione, data_evento)

    grezza = chiedi(sistema, utente, Analisi)  # LLMErrore qui: la pipeline lo mostra
    analisi, errori = valida(grezza, trascrizione, rubrica, data_riunione, invitati)
    if errori:
        try:
            seconda = chiedi(sistema, _messaggio_retry(utente, grezza, errori), Analisi)
        except llm.LLMErrore:
            seconda = None  # si tiene il primo tentativo: i dubbi vanno "Da controllare"
        if seconda is not None:
            analisi, errori = valida(seconda, trascrizione, rubrica, data_riunione, invitati)
    analisi, frasi = chiudi_dubbi(analisi, trascrizione, rubrica, data_riunione)
    return analisi, avvisi + frasi
