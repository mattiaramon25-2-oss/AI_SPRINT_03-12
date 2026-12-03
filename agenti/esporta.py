"""Uscite del passo 3, con testi fissi scritti dal codice (nessun modello).

- novità della riunione per la Direzione: con il REPARTO, mai i nomi (anche quelli scritti nei titoli);
- email di stato alla Direzione; verbale agli assenti; testo per WhatsApp; piano CSV per Excel.
Queste funzioni preparano soltanto: scrive e invia solo l'approvazione.
"""
from __future__ import annotations

import re
import unicodedata

from agenti import archivio
from agenti.formati import a_video, contiene_parola
from agenti.stato import BozzaEmail, Persona, Progetto, Readiness, Rischio, Task, Verbale

ETICHETTE = {"PRONTO": "Pronto", "A_RISCHIO": "A rischio", "NON_PRONTO": "Non pronto"}
STATI = {"aperto": "Aperto", "in_corso": "In corso", "completato": "Completato", "bloccato": "Bloccato"}
_STATI_NOVITA = {"completato": "completato", "in_corso": "in corso", "bloccato": "bloccato",
                 "aperto": "riaperto"}
RUOLO_DIREZIONE = "direzione"
SENZA_RESPONSABILE = "responsabile da definire"
DA_ASSEGNARE = "Da assegnare"
NOME_NASCOSTO = "…"
COLONNE_PIANO = ["Compito", "Responsabile", "Scadenza", "Stato", "Critico"]


def etichetta(semaforo: Readiness | None) -> str:
    """"Pronto", "A rischio", "Non pronto" (mai il codice interno del livello)."""
    if semaforo is None:
        return "Non calcolato"
    return ETICHETTE.get(semaforo.livello, semaforo.livello)


def _reparto(rubrica: list[Persona], pid: str | None) -> str:
    if archivio.persona(rubrica, pid) is None:
        return SENZA_RESPONSABILE
    return archivio.reparto_di(pid, rubrica).strip() or "reparto non indicato"


def _nome(p: Persona | None) -> str:
    return p.nome_completo if p else ""


def _email(rubrica: list[Persona], pid: str | None) -> str | None:
    p = archivio.persona(rubrica, pid)
    return (p.email.strip() or None) if p else None


def _senza_nomi(testo: str, rubrica: list[Persona]) -> str:
    """Ogni nome e cognome della rubrica (parola intera, maiuscole ignorate) diventa "…"."""
    parole = {w for p in rubrica for w in (p.nome.strip(), p.cognome.strip()) if len(w) > 1}
    for w in sorted(parole, key=len, reverse=True):
        testo = re.sub(rf"(?<!\w){re.escape(w)}(?!\w)", NOME_NASCOSTO, testo, flags=re.IGNORECASE)
    return testo


# ── novità della riunione (per la Direzione) ───────────────────────────
def _novita_compito(t: Task, vecchio: Task | None, rubrica: list[Persona]) -> str | None:
    reparto = _reparto(rubrica, t.assegnatario_id)
    titolo = _senza_nomi(t.titolo, rubrica)
    if vecchio is None:
        riga = f"Nuovo compito: «{titolo}» — {reparto}"
        if t.da_confermare:
            riga += ", da confermare"
        if t.scadenza:
            riga += f", scadenza {a_video(t.scadenza)}"
        if t.critico:
            riga += " (critico)"
        return riga

    parti = []
    if t.stato != vecchio.stato:
        parti.append(_STATI_NOVITA.get(t.stato, t.stato.replace("_", " ")))
    if t.assegnatario_id != vecchio.assegnatario_id:
        if archivio.persona(rubrica, vecchio.assegnatario_id) is None:
            parti.append(f"assegnato a {reparto}")
        else:
            parti.append(f"passato da {_reparto(rubrica, vecchio.assegnatario_id)} a {reparto}")
        if t.da_confermare:
            parti.append("da confermare")
    elif t.da_confermare != vecchio.da_confermare:
        parti.append("da confermare" if t.da_confermare else "preso in carico")
    if t.scadenza != vecchio.scadenza:
        parti.append(f"scadenza {a_video(t.scadenza)}" if t.scadenza else "scadenza tolta")
    if t.critico and not vecchio.critico:
        parti.append("ora è critico")
    if not parti:
        return None
    return f"Compito aggiornato: «{titolo}» — {reparto}: {'; '.join(parti)}"


def novita_riunione(task_prima: list[Task], rischi_prima: list[Rischio], task_dopo: list[Task],
                    rischi_dopo: list[Rischio], rubrica: list[Persona]) -> list[str]:
    """Che cosa è cambiato nel piano: compiti nuovi/aggiornati/assegnati, rischi nuovi/risolti.

    Righe scritte dal codice con il reparto, mai nomi né codici interni.
    """
    righe: list[str] = []
    prima_t = {t.id: t for t in task_prima}
    for t in task_dopo:
        riga = _novita_compito(t, prima_t.get(t.id), rubrica)
        if riga:
            righe.append(riga)

    prima_r = {r.id: r for r in rischi_prima}
    for r in rischi_dopo:
        vecchio = prima_r.get(r.id)
        descrizione = _senza_nomi(r.descrizione, rubrica)
        if vecchio is None and r.stato != "risolto":
            righe.append(f"Nuovo rischio (impatto {r.impatto}): {descrizione}")
        elif r.stato == "risolto" and (vecchio is None or vecchio.stato != "risolto"):
            righe.append(f"Rischio risolto: {descrizione}")
    return righe


# ── email di stato alla Direzione ──────────────────────────────────────
def _elenco(titolo: str, voci: list[str], vuoto: str) -> list[str]:
    if not voci:
        return [f"{titolo}: {vuoto}"]
    return [f"{titolo}:"] + [f"- {v}" for v in voci]


def email_stato(semaforo: Readiness, novita: list[str], progetto: Progetto, rubrica: list[Persona],
                approvatore_id: str, data_riunione: str) -> BozzaEmail | None:
    """Bozza alle persone con ruolo Direzione, da chi approva; None se nessuno ha quel ruolo.

    Contiene semaforo, novità della riunione, motivi e nota. Mittente None se chi approva non è
    in rubrica (lo sceglie allora l'approvazione).
    """
    direzione = [p.email.strip() for p in rubrica
                 if contiene_parola(p.ruolo, RUOLO_DIREZIONE) and p.email.strip()]
    if not direzione:
        return None
    data = a_video(data_riunione)
    righe = ["Buongiorno,", "",
             f"ecco lo stato dell'evento {progetto.nome_evento} dopo la riunione del {data}.", "",
             f"Stato dell'evento: {etichetta(semaforo)}", ""]
    righe += _elenco("Novità della riunione", novita, "Nessuna novità rispetto al piano.")
    righe.append("")
    righe += _elenco("Motivi", list(semaforo.motivi), "nessun motivo segnalato.")
    if semaforo.nota.strip():
        righe += ["", f"Nota: {semaforo.nota.strip()}"]
    firma = _nome(archivio.persona(rubrica, approvatore_id))
    righe += ["", "Cordiali saluti,"] + ([firma] if firma else [])
    return BozzaEmail(
        rif_id=data_riunione, tipo="stato", destinatari=direzione,
        oggetto=f"Stato dell'evento {progetto.nome_evento}: {etichetta(semaforo)} — riunione del {data}",
        corpo="\n".join(righe), mittente=_email(rubrica, approvatore_id))


# ── verbale agli assenti ───────────────────────────────────────────────
def _corpo_verbale(verbale: Verbale, semaforo: Readiness | None) -> list[str]:
    righe = [f"Stato dell'evento: {etichetta(semaforo)}"]
    if semaforo is not None and semaforo.nota.strip():
        righe.append(f"Nota: {semaforo.nota.strip()}")
    righe += ["", "Sintesi:", verbale.sintesi.strip() or "nessuna sintesi.", ""]
    righe += _elenco("Partecipanti", verbale.partecipanti, "non indicati.") + [""]
    righe += _elenco("Decisioni", verbale.decisioni, "nessuna.") + [""]
    righe += _elenco("Compiti", verbale.task, "nessuno.") + [""]
    righe += _elenco("Rischi", verbale.rischi, "nessuno.") + [""]
    righe += _elenco("Domande aperte", verbale.domande_aperte, "nessuna.")
    return righe


def email_assenti(verbale: Verbale, semaforo: Readiness, presenti: list[str], rubrica: list[Persona],
                  approvatore_id: str, progetto: Progetto, data_riunione: str) -> list[BozzaEmail]:
    """Una bozza per ogni persona della rubrica che non è tra i presenti (esclusa chi approva).

    `presenti` è l'elenco corretto da una persona al passo 2. Senza elenco il verbale va a tutti:
    "voce non riconosciuta" non vuol dire "assente". Persone senza email: nessuna bozza.
    """
    presenti_set = set(presenti or [])
    mittente = _email(rubrica, approvatore_id)
    firma = _nome(archivio.persona(rubrica, approvatore_id))
    data = a_video(data_riunione)
    bozze = []
    for p in rubrica:
        if p.id in presenti_set or p.id == approvatore_id or not p.email.strip():
            continue
        righe = [f"Ciao {p.nome},", "",
                 f"non eri alla riunione del {data} sull'evento {progetto.nome_evento}: ecco il verbale.", ""]
        righe += _corpo_verbale(verbale, semaforo)
        righe += ["", "A presto,"] + ([firma] if firma else [])
        bozze.append(BozzaEmail(
            rif_id=data_riunione, tipo="verbale", destinatari=[p.email.strip()],
            oggetto=f"Verbale della riunione del {data} — {progetto.nome_evento}",
            corpo="\n".join(righe), mittente=mittente))
    return bozze


# ── WhatsApp: testo semplice ───────────────────────────────────────────
_INVISIBILI = "‍︎️"   # unione di emoji e selettori di variante


def _senza_markdown(testo: str) -> str:
    """Toglie asterischi, cancelletti, barre verticali ed emoji (anche composte); spazi in ordine."""
    out = []
    for c in testo or "":
        if c in "*#|" or c in _INVISIBILI:
            continue
        categoria = unicodedata.category(c)
        if categoria == "Me":  # segni che racchiudono (tasti numerati delle emoji)
            continue
        if ord(c) >= 0x2190 and categoria in {"So", "Sk", "Cs", "Co"}:
            continue
        out.append(c)
    return re.sub(r"[ \t]+", " ", "".join(out)).strip()


def whatsapp(verbale: Verbale, semaforo: Readiness, progetto: Progetto, data_riunione: str) -> str:
    """Testo semplice: "{evento} — riunione del {data}", "Stato dell'evento: {etichetta}",
    sintesi, compiti, rischi, domande aperte. Senza * # | ed emoji."""
    righe = [f"{progetto.nome_evento} — riunione del {a_video(data_riunione)}",
             f"Stato dell'evento: {etichetta(semaforo)}", "",
             "Sintesi:", verbale.sintesi or "nessuna sintesi.", ""]
    righe += _elenco("Compiti", verbale.task, "nessuno.") + [""]
    righe += _elenco("Rischi", verbale.rischi, "nessuno.") + [""]
    righe += _elenco("Domande aperte", verbale.domande_aperte, "nessuna.")
    pulite = [_senza_markdown(r) for r in righe]
    return "\n".join(pulite).strip() + "\n"


# ── piano per Excel ────────────────────────────────────────────────────
def _cella(testo: str) -> str:
    """Una cella che inizia con = + - @ Excel la leggerebbe come formula: la si rende testo."""
    testo = (testo or "").strip()
    return "'" + testo if testo[:1] in ("=", "+", "-", "@", "\t", "\r") else testo


def piano_csv(task: list[Task], rubrica: list[Persona]) -> bytes:
    """CSV per Excel (; e utf-8-sig): Compito;Responsabile;Scadenza;Stato;Critico.

    Responsabile = nome e cognome (o "Da assegnare"); scadenza gg-mm-aaaa (una data non valida
    resta com'è); stato in parole; critico "sì" o vuoto.
    """
    righe = []
    for t in task:
        p = archivio.persona(rubrica, t.assegnatario_id)
        righe.append({
            "Compito": _cella(t.titolo),
            "Responsabile": _cella(_nome(p)) if p else DA_ASSEGNARE,
            "Scadenza": _cella(a_video(t.scadenza)) if t.scadenza else "",
            "Stato": STATI.get(t.stato, t.stato),
            "Critico": archivio.SI if t.critico else "",
        })
    return archivio.csv_testo(COLONNE_PIANO, righe).encode("utf-8-sig")
