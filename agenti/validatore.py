"""Validatore dell'analisi: solo codice, nessun modello.

Ordine (ricetta §6.4): 1. interlocutori · 2. scadenze vuote · 3. impegno a voce · 4. controlli.
Dopo il secondo tentativo dell'analista: chiudi_dubbi (scadenza non valida tolta, il resto "Da controllare").
Il codice non scarta: corregge ciò che è certo e spiega in parole chiare il resto.
Nessuna regola per un nome o un compito particolare: solo rubrica e testo.
"""
from __future__ import annotations

import re
from datetime import date
from functools import lru_cache

from agenti import formati, riassunto
from agenti.stato import (NON_IDENTIFICATO, Accantonato, Analisi, Interlocutore, Persona, Segmento,
                          Trascrizione, Verbale)

SOGLIA_CITAZIONE = formati.SOGLIA_CITAZIONE
IMPERSONALI = ("bisogna", "qualcuno", "si deve", "eh si", "andrebbe", "sarebbe da")
PRESENTAZIONE = (("sono",), ("mi", "chiamo"))
# "sono X" è una presentazione solo in testa a una frase o a un inciso, oppure dopo un saluto o "io":
# "gli assenti sono Marco ed Elena" non fa parlare Marco.
PRIMA_DI_SONO = {"io", "ciao", "buongiorno", "buonasera", "salve", "qui", "allora", "ecco", "si",
                 "eh", "ehm", "ok", "okay", "bene", "dunque", "quindi", "invece", "comunque", "tutti"}
_PUNTEGGIATURA = re.compile(r"[.,;:!?…()\[\]\"«»“”—–]|(?:^|\s)-(?:\s|$)")


def con_segmenti(trascrizione: Trascrizione) -> Trascrizione:
    """Una trascrizione senza segmenti ma con testo diventa un solo segmento n=1: l'analista
    lo manda al modello come [1] e il validatore lo controlla allo stesso modo."""
    if trascrizione.segmenti or not (trascrizione.testo_completo or "").strip():
        return trascrizione
    unico = Segmento(n=1, inizio=0.0, fine=float(trascrizione.durata_s or 0.0),
                     testo=trascrizione.testo_completo)
    return trascrizione.model_copy(update={"segmenti": [unico]})


# ── testo e citazioni ─────────────────────────────────────────────────
_norm = lru_cache(maxsize=8192)(formati.normalizza)


def _trova_norm(c: str, t: str) -> float:
    """Somiglianza migliore (>= soglia) di c con un pezzo di t; 0 se sotto la soglia.
    La stessa funzione usata dal project manager (formati.citazione_in_testo)."""
    return formati.somiglianza_citazione_norm(c, t, SOGLIA_CITAZIONE)


def _trova(citazione: str | None, testo: str | None) -> float:
    return _trova_norm(_norm(citazione or ""), _norm(testo or ""))


def _gruppi_citazione(citazione: str, trascrizione: Trascrizione) -> list[list[int]]:
    """Posizioni dei segmenti dove si trova la citazione: uno solo o due consecutivi
    (Whisper può spezzare una frase su due segmenti)."""
    seg = trascrizione.segmenti
    c = _norm(citazione or "")
    if not c:
        return []
    testi = [_norm(s.testo) for s in seg]
    esatti = [[i] for i, t in enumerate(testi) if f" {c} " in f" {t} "]
    esatti += [[i, i + 1] for i in range(len(testi) - 1)
               if f" {c} " in f" {testi[i]} {testi[i + 1]} " and [i] not in esatti and [i + 1] not in esatti]
    if esatti:
        return esatti
    punteggi = [_trova_norm(c, t) for t in testi]
    gruppi = [[i] for i, p in enumerate(punteggi) if p >= SOGLIA_CITAZIONE]
    for i in range(len(testi) - 1):
        p = _trova_norm(c, f"{testi[i]} {testi[i + 1]}")
        if p >= SOGLIA_CITAZIONE and p > max(punteggi[i], punteggi[i + 1]):
            gruppi.append([i, i + 1])
    return gruppi


def _citazione_presente(citazione: str, trascrizione: Trascrizione) -> bool:
    if trascrizione.segmenti:
        return bool(_gruppi_citazione(citazione, trascrizione))
    return _trova(citazione, trascrizione.testo_completo) >= SOGLIA_CITAZIONE


# ── persone nel testo (con omonimi) ───────────────────────────────────
def _parole_originali(testo: str) -> list[tuple[str, str]]:
    """(parola com'è scritta, parola normalizzata)."""
    return _parole_e_inizi(testo)[0]


def _parole_e_inizi(testo: str) -> tuple[list[tuple[str, str]], list[bool]]:
    """Parole (com'è scritta, normalizzata) e, per ognuna, se apre una frase o un inciso
    (prima parola del testo o subito dopo un segno di punteggiatura)."""
    parole: list[tuple[str, str]] = []
    inizi: list[bool] = []
    fine = 0
    testo = testo or ""
    for m in re.finditer(r"\w+", testo):
        n = formati.normalizza(m.group())
        if not n:
            continue
        inizi.append(not parole or bool(_PUNTEGGIATURA.search(testo[fine:m.start()])))
        parole.append((m.group(), n))
        fine = m.end()
    return parole, inizi


def _presentazione_qui(norm: list[str], inizi: list[bool], i: int, formula: tuple[str, ...]) -> bool:
    if not _combacia(norm, i, list(formula)):
        return False
    if formula != ("sono",):
        return True
    return inizi[i] or (i > 0 and norm[i - 1] in PRIMA_DI_SONO)


def _combacia(norm: list[str], i: int, parole: list[str]) -> bool:
    return bool(parole) and norm[i:i + len(parole)] == parole


def _risolvi(parole: list[tuple[str, str]], i: int, rubrica: list[Persona],
             invitati: list[str] | None, dopo_presentazione: bool = False
             ) -> tuple[list[str], bool, int]:
    """Persona nominata alla posizione i: (candidati, certo, parole usate).

    Nome condiviso da più persone → non certo, salvo cognome detto o un solo invitato con quel nome.
    Il cognome da solo conta se scritto con la maiuscola o subito dopo "sono".
    """
    norm = [n for _, n in parole]
    for p in rubrica:
        cog = formati.parole(p.cognome)
        if _combacia(norm, i, cog) and (dopo_presentazione or parole[i][0][:1].isupper()):
            stessi = [q.id for q in rubrica if formati.parole(q.cognome) == cog]
            return stessi, len(stessi) == 1, len(cog)
    candidati = [p for p in rubrica if _combacia(norm, i, formati.parole(p.nome))]
    if not candidati:
        return [], False, 0
    usate = len(formati.parole(candidati[0].nome))
    for p in candidati:
        cog = formati.parole(p.cognome)
        if _combacia(norm, i + usate, cog):
            return [p.id], True, usate + len(cog)
    ids = [p.id for p in candidati]
    if len(ids) == 1:
        return ids, True, usate
    if invitati:
        invitati_qui = [pid for pid in ids if pid in invitati]
        if len(invitati_qui) == 1:
            return invitati_qui, True, usate
    return ids, False, usate


def _persone_nel_testo(testo: str, rubrica: list[Persona], invitati: list[str] | None
                       ) -> tuple[list[str | None], list[tuple[list[str], bool]]]:
    """Presentazioni ("sono X": id o None se ambiguo) e persone chiamate o nominate."""
    parole, inizi = _parole_e_inizi(testo)
    norm = [n for _, n in parole]
    presentazioni: list[str | None] = []
    nominati: list[tuple[list[str], bool]] = []
    i = 0
    while i < len(parole):
        salto = 0
        for formula in PRESENTAZIONE:
            if _presentazione_qui(norm, inizi, i, formula):
                ids, certo, usate = _risolvi(parole, i + len(formula), rubrica, invitati, True)
                if usate:
                    presentazioni.append(ids[0] if certo else None)
                    salto = len(formula) + usate
                break
        if salto:
            i += salto
            continue
        ids, certo, usate = _risolvi(parole, i, rubrica, invitati)
        if usate:
            nominati.append((ids, certo))
            i += usate
        else:
            i += 1
    return presentazioni, nominati


# ── 1. interlocutori ──────────────────────────────────────────────────
def correggi_interlocutori(analisi: Analisi, trascrizione: Trascrizione, rubrica: list[Persona],
                           invitati: list[str] | None = None) -> Analisi:
    trascrizione = con_segmenti(trascrizione)
    a = analisi.model_copy(deep=True)
    dal_modello: dict[int, Interlocutore] = {}
    altri = []
    numeri = {s.n for s in trascrizione.segmenti}
    for it in a.interlocutori:
        if it.segmento in numeri:
            dal_modello.setdefault(it.segmento, it)
        else:
            altri.append(it)  # segmento inesistente: lo segnalano i controlli
    corretti = []
    for s in trascrizione.segmenti:
        presentazioni, nominati = _persone_nel_testo(s.testo, rubrica, invitati)
        it = dal_modello.get(s.n)
        if it is None:
            it = Interlocutore(segmento=s.n, persona_id=NON_IDENTIFICATO, motivo="non indicato")
        distinte = list(dict.fromkeys(presentazioni))
        if len(distinte) == 1:
            pid = distinte[0]
            if pid is None:
                it.persona_id, it.motivo = NON_IDENTIFICATO, "nome condiviso"
            elif pid != it.persona_id:
                it.persona_id, it.motivo = pid, "si presenta"
        elif distinte:
            # più persone si presentano nello stesso segmento (pezzi di due interventi):
            # resta la persona indicata dal modello se è una di loro, altrimenti non si sa
            if it.persona_id == NON_IDENTIFICATO or it.persona_id not in distinte:
                it.persona_id, it.motivo = NON_IDENTIFICATO, "più persone si presentano"
        elif it.persona_id != NON_IDENTIFICATO and any(it.persona_id in ids for ids, _ in nominati):
            it.persona_id, it.motivo = NON_IDENTIFICATO, "chiamato per nome"
        corretti.append(it)
    a.interlocutori = corretti + altri
    return a


# ── 2. scadenze e valori vuoti ────────────────────────────────────────
def _pulisci(analisi: Analisi) -> Analisi:
    a = analisi.model_copy(deep=True)
    for t in a.task:
        t.scadenza = formati.pulisci_scadenza(t.scadenza)
        if formati.pulisci_scadenza(t.assegnatario_id) is None:
            t.assegnatario_id = NON_IDENTIFICATO
        else:
            t.assegnatario_id = t.assegnatario_id.strip()
    for d in a.domande_aperte:
        d.responsabile_id = formati.pulisci_scadenza(d.responsabile_id)
    for it in a.interlocutori:
        pid = formati.pulisci_scadenza(it.persona_id)
        it.persona_id = pid.strip() if pid else NON_IDENTIFICATO
    return a


# ── 3. impegno a voce ─────────────────────────────────────────────────
def _impersonale(citazione: str) -> bool:
    return any(formati.contiene_parola(citazione, p) for p in IMPERSONALI)


def applica_impegno(analisi: Analisi, trascrizione: Trascrizione, rubrica: list[Persona],
                    invitati: list[str] | None = None) -> Analisi:
    trascrizione = con_segmenti(trascrizione)
    a = analisi.model_copy(deep=True)
    seg = trascrizione.segmenti
    chi_parla = {}
    for it in a.interlocutori:
        chi_parla.setdefault(it.segmento, it.persona_id)
    for t in a.task:
        pid = t.assegnatario_id
        if pid == NON_IDENTIFICATO:
            continue
        if _impersonale(t.citazione):
            t.assegnatario_id = NON_IDENTIFICATO
            continue
        confermato = False
        for gruppo in _gruppi_citazione(t.citazione, trascrizione):
            if any(chi_parla.get(seg[i].n) == pid for i in gruppo):
                confermato = True
                break
            posizioni = ([gruppo[0] - 1] if gruppo[0] > 0 else []) + gruppo
            testo = " ".join(seg[i].testo for i in posizioni)
            _, nominati = _persone_nel_testo(testo, rubrica, invitati)
            if any(certo and pid in ids for ids, certo in nominati):
                confermato = True
                break
            # anche "sono X" nomina X, ma solo dentro i segmenti della citazione
            presentati, _ = _persone_nel_testo(" ".join(seg[i].testo for i in gruppo), rubrica, invitati)
            if pid in presentati:
                confermato = True
                break
        if not confermato:
            t.assegnatario_id = NON_IDENTIFICATO
    return a


# ── 4. controlli ──────────────────────────────────────────────────────
def _problemi(analisi: Analisi, trascrizione: Trascrizione, rubrica: list[Persona],
              data_riunione: str) -> list[tuple[str, int, str]]:
    """(tipo, indice, frase in parole chiare). Tipi: scadenza, persona, citazione, task, segmento."""
    trascrizione = con_segmenti(trascrizione)
    ids = {p.id for p in rubrica}
    giorno_riunione = formati.da_iso(data_riunione)
    numeri = {s.n for s in trascrizione.segmenti}
    problemi: list[tuple[str, int, str]] = []
    if not analisi.task:
        problemi.append(("task", -1, "Non è stato trovato nessun compito nella registrazione"))
    for i, t in enumerate(analisi.task):
        nome = f"Task «{t.titolo}»"
        if t.assegnatario_id != NON_IDENTIFICATO and t.assegnatario_id not in ids:
            problemi.append(("persona", i, f"{nome}: la persona indicata non è nella rubrica"))
        scad = formati.pulisci_scadenza(t.scadenza)
        if scad is not None:
            giorno = formati.da_iso(scad)
            if giorno is None:
                problemi.append(("scadenza", i, f"{nome}: la scadenza «{scad}» non è una data valida "
                                                f"(serve anno-mese-giorno, per esempio 2026-12-14)"))
            elif giorno_riunione and giorno < giorno_riunione:
                problemi.append(("scadenza", i, f"{nome}: la scadenza {formati.a_video(scad)} è prima "
                                                f"della riunione ({formati.a_video(data_riunione)})"))
        if not formati.normalizza(t.citazione):
            problemi.append(("citazione", i, f"{nome}: manca la frase citata dalla registrazione"))
        elif not _citazione_presente(t.citazione, trascrizione):
            problemi.append(("citazione", i, f"{nome}: la frase citata non si trova nella registrazione"))
    voci = ([("Rischio", r.descrizione, r.citazione) for r in analisi.rischi]
            + [("Decisione", d.testo, d.citazione) for d in analisi.decisioni]
            + [("Domanda aperta", d.domanda, d.citazione) for d in analisi.domande_aperte])
    for tipo, titolo, citazione in voci:
        if formati.normalizza(citazione) and not _citazione_presente(citazione, trascrizione):
            problemi.append(("citazione", -1,
                             f"{tipo} «{titolo}»: la frase citata non si trova nella registrazione"))
    for d in analisi.domande_aperte:
        r = formati.pulisci_scadenza(d.responsabile_id)
        if r is not None and r != NON_IDENTIFICATO and r not in ids:
            problemi.append(("persona", -1,
                             f"Domanda aperta «{d.domanda}»: la persona indicata non è nella rubrica"))
    for it in analisi.interlocutori:
        if it.segmento not in numeri:
            problemi.append(("segmento", -1,
                             f"Chi parla: il segmento {it.segmento} non esiste nella registrazione"))
        elif it.persona_id != NON_IDENTIFICATO and it.persona_id not in ids:
            problemi.append(("persona", -1,
                             f"Chi parla nel segmento {it.segmento}: la persona indicata non è nella rubrica"))
    return problemi


def controlla(analisi: Analisi, trascrizione: Trascrizione, rubrica: list[Persona],
              data_riunione: str) -> list[str]:
    return [frase for _, _, frase in _problemi(analisi, trascrizione, rubrica, data_riunione)]


def valida(analisi: Analisi, trascrizione: Trascrizione, rubrica: list[Persona], data_riunione: str,
           invitati: list[str] | None = None) -> tuple[Analisi, list[str]]:
    a = correggi_interlocutori(analisi, trascrizione, rubrica, invitati)
    a = _pulisci(a)
    a = applica_impegno(a, trascrizione, rubrica, invitati)
    return a, controlla(a, trascrizione, rubrica, data_riunione)


# ── 5. dopo il secondo tentativo ──────────────────────────────────────
def chiudi_dubbi(analisi: Analisi, trascrizione: Trascrizione, rubrica: list[Persona],
                 data_riunione: str) -> tuple[Analisi, list[str]]:
    """Scadenza non valida → tolta (buco "Quale giorno?"); il resto in "Da controllare"."""
    trascrizione = con_segmenti(trascrizione)
    a = _pulisci(analisi)
    problemi = _problemi(a, trascrizione, rubrica, data_riunione)
    ids = {p.id for p in rubrica}
    numeri = {s.n for s in trascrizione.segmenti}
    frasi = []
    for tipo, indice, frase in problemi:
        if tipo == "scadenza":
            a.task[indice].scadenza = None
            continue
        if tipo == "segmento":
            continue  # segmento che non esiste: l'interlocutore si toglie qui sotto, non c'è nulla da decidere
        if tipo == "persona" and indice >= 0:
            a.task[indice].assegnatario_id = NON_IDENTIFICATO
            frase += ": scegli il responsabile"
        frasi.append(frase)
    for d in a.domande_aperte:
        if d.responsabile_id is not None and d.responsabile_id != NON_IDENTIFICATO and d.responsabile_id not in ids:
            d.responsabile_id = None
    a.interlocutori = [it for it in a.interlocutori if it.segmento in numeri]
    for it in a.interlocutori:
        if it.persona_id != NON_IDENTIFICATO and it.persona_id not in ids:
            it.persona_id = NON_IDENTIFICATO
    return a, frasi


# ── 6. controllo della sintesi ────────────────────────────────────────
# Mese per esteso ("dicembre") o abbreviato ("dic", "dic.", "sett."): mai dentro un'altra parola.
_MESE = (rf"(?:{'|'.join(formati.MESI)}"
         rf"|(?:sett|{'|'.join(formati.MESI_BREVI)})\b\.?)")
_RE_DATA = re.compile(
    r"\b(?P<iy>\d{4})-(?P<im>\d{1,2})-(?P<id>\d{1,2})\b"
    r"|\b(?P<nd>\d{1,2})[/.-](?P<nm>\d{1,2})[/.-](?P<ny>\d{4})\b"
    rf"|\b(?P<ed>\d{{1,2}})(?:°|º)?\s+(?P<em>{_MESE})(?:\s*,)?\s+(?:del\s+)?(?P<ey>\d{{4}})\b",
    re.IGNORECASE)
# Giorno e mese con l'anno di due cifre ("5/12/27", "5 dicembre '27"): non si sa quale anno.
_RE_ANNO_CORTO = re.compile(
    r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2}\b"
    rf"|\b\d{{1,2}}(?:°|º)?\s+{_MESE}(?:\s*,)?\s+(?:del\s+|['’])\d{{2}}\b",
    re.IGNORECASE)
_RE_GIORNO_MESE = re.compile(rf"\b(\d{{1,2}})(?:°|º)?\s+({_MESE})|\b(\d{{1,2}})[/.-](\d{{1,2}})\b",
                             re.IGNORECASE)
_RE_SOLO_ANNO = re.compile(
    r"\b(?:entro(?:\s+il)?|nel|per\s+il|durante\s+il|fino\s+al|a\s+partire\s+dal|dal"
    r"|(?:entro\s+)?(?:la\s+)?(?:fine|inizio|meta)(?:\s+del)?"
    r"|(?:al|all|alla)\s+(?:fine|inizio|meta)(?:\s+del)?)\s+\d{4}\b",
    re.IGNORECASE)


def _numero_mese(testo: str) -> int:
    """"dicembre", "dic", "dic.", "sett." → 12, 12, 12, 9."""
    return formati.MESI_BREVI.index(testo.lower().rstrip(".")[:3]) + 1


def _data_da_match(m: re.Match) -> date | None:
    try:
        if m.group("iy"):
            return date(int(m.group("iy")), int(m.group("im")), int(m.group("id")))
        if m.group("ny"):
            return date(int(m.group("ny")), int(m.group("nm")), int(m.group("nd")))
        return date(int(m.group("ey")), _numero_mese(m.group("em")), int(m.group("ed")))
    except (ValueError, TypeError):
        return None


def _giorni_mesi(testo: str) -> set[tuple[int, int]]:
    """Giorno e mese senza anno: "12 ottobre", "12 ott.", "12/10", "12-10", "12.10".
    Con le cifre conta solo un giorno e un mese possibili (non "9.30" o "10-20")."""
    coppie = set()
    for m in _RE_GIORNO_MESE.finditer(testo):
        if m.group(1):
            coppie.add((int(m.group(1)), _numero_mese(m.group(2))))
        elif 1 <= int(m.group(3)) <= 31 and 1 <= int(m.group(4)) <= 12:
            coppie.add((int(m.group(3)), int(m.group(4))))
    return coppie


class _Riferimenti:
    def __init__(self, verbale: Verbale):
        righe = (verbale.partecipanti + verbale.decisioni + verbale.task + verbale.rischi
                 + verbale.domande_aperte)
        self.testo = "\n".join(righe)
        self.date = {d for d in (_data_da_match(m) for m in _RE_DATA.finditer(self.testo)) if d}
        self.giorni_mesi = {(d.day, d.month) for d in self.date} | _giorni_mesi(_RE_DATA.sub(" ", self.testo))


def _esamina(frase: str, rif: _Riferimenti, rubrica: list[Persona],
             nome_evento: str = "") -> tuple[str, str]:
    """(frase con le date riscritte gg-mm-aaaa, motivo per metterla da parte o "")."""
    motivi: list[str] = []

    def riscrivi(m: re.Match) -> str:
        giorno = _data_da_match(m)
        if giorno is None or giorno not in rif.date:
            motivi.append("contiene una data che non è nel verbale")
            return m.group(0)
        return giorno.strftime("%d-%m-%Y")

    riscritta = _RE_DATA.sub(riscrivi, frase)
    resto = _RE_DATA.sub(" ", frase)
    if not motivi and _RE_ANNO_CORTO.search(resto):
        motivi.append("contiene una data con l'anno di due cifre")
    resto = _RE_ANNO_CORTO.sub(" ", resto)
    if not motivi and any(c not in rif.giorni_mesi for c in _giorni_mesi(resto)):
        motivi.append("contiene un giorno senza anno che non è nel verbale")
    if not motivi and _RE_SOLO_ANNO.search(formati.normalizza(resto)):
        motivi.append("indica solo l'anno")
    if not motivi and _nomina_assente(frase, rif.testo, rubrica):
        motivi.append("nomina una persona che non compare nel verbale")
    if not motivi and riassunto.parla_dello_stato(frase, nome_evento):
        # stessa regola del riassunto: "le brochure sono pronte" parla di un compito e resta
        motivi.append("parla dello stato dell'evento, che decide il semaforo")
    return riscritta, (motivi[0] if motivi else "")


def _nomina_assente(frase: str, riferimento: str, rubrica: list[Persona]) -> bool:
    """Un nome o cognome della rubrica, scritto con la maiuscola, che nel verbale non compare.
    Scritto minuscolo è una parola comune ("un menù greco"), non una persona."""
    parole = _parole_originali(frase)
    norm = [n for _, n in parole]
    for p in rubrica:
        for parte in (p.nome, p.cognome):
            cercate = formati.parole(parte)
            if not cercate or formati.contiene_parola(riferimento, parte):
                continue
            if any(_combacia(norm, i, cercate) and parole[i][0][:1].isupper() for i in range(len(norm))):
                return True
    return False


def _frasi(testo: str) -> list[list[str]]:
    return [formati.frasi(riga) for riga in (testo or "").splitlines() if riga.strip()]


def frasi_della_sintesi(sintesi: str) -> list[str]:
    """Le frasi della sintesi, divise come le controlla controlla_sintesi."""
    return [f for riga in _frasi(sintesi) for f in riga]


def controlla_sintesi(sintesi: str, verbale: Verbale, rubrica: list[Persona],
                      nome_evento: str = "") -> tuple[str, list[str]]:
    """Tiene le frasi controllabili (date riscritte gg-mm-aaaa) e mette da parte le altre.
    nome_evento: le frasi sullo stato che lo nominano si riconoscono anche così."""
    rif = _Riferimenti(verbale)
    righe_tenute, scartate = [], []
    for riga in _frasi(sintesi):
        tenute = []
        for frase in riga:
            riscritta, motivo = _esamina(frase, rif, rubrica, nome_evento)
            if motivo:
                scartate.append(frase)
            else:
                tenute.append(riscritta)
        if tenute:
            righe_tenute.append(" ".join(tenute))
    return "\n".join(righe_tenute), scartate


def motivo_frase(frase: str, verbale: Verbale, rubrica: list[Persona], nome_evento: str = "") -> str:
    """Perché una frase della sintesi va messa da parte ("" se va bene)."""
    return _esamina(frase, _Riferimenti(verbale), rubrica, nome_evento)[1]


# ── frasi della sintesi messe da parte: voci da decidere ───────────────
FRASE_DA_PARTE = "Frase della sintesi messa da parte:"
MOTIVO_FRASE = "non si ritrova nei dati della riunione"


def frase_della_voce(voce: Accantonato) -> str:
    """Il testo della frase di una voce «frase» (nella riga, altrimenti il titolo)."""
    return str(voce.riga.get("frase", "") if voce.riga else "").strip() or voce.titolo.strip()


def _numero(voce: Accantonato) -> int:
    return int(voce.id[1:]) if voce.id[1:].isdigit() else 0


def voci_frase(accantonati: list[Accantonato], sintesi: str, nuove: list[tuple[str, str]]
               ) -> tuple[list[Accantonato], list[str]]:
    """Le voci «frase» per le frasi messe da parte (frase, motivo): le usano la pipeline e
    revisione.riscrivi_sintesi, con le stesse regole. Restituisce (tutte le voci messe da parte:
    prima le altre, poi le frasi in ordine di id; righe per "Da controllare").

    Il codice non scarta: ogni frase diventa una voce da decidere, con il motivo. Un id non torna
    mai su una frase diversa: la stessa frase tiene la sua voce, una frase nuova prende un numero
    dopo tutti quelli usati. Le frasi già tenute da una persona restano (mai tolte in silenzio),
    salvo che `sintesi` le contenga; le altre voci «frase» di prima non valgono più."""
    vecchie = [a for a in accantonati if a.tipo == "frase"]
    per_frase = {frase_della_voce(a): a for a in vecchie}
    numero = max((_numero(a) for a in accantonati), default=0)
    voci: list[Accantonato] = []
    righe: list[str] = []
    for frase, motivo in nuove:
        frase = (frase or "").strip()
        if not frase or any(frase_della_voce(x) == frase for x in voci):
            continue
        motivo = (motivo or "").strip().rstrip(".").strip() or MOTIVO_FRASE
        testo_motivo = f"{FRASE_DA_PARTE} {motivo}. Decidi tu se tenerla."
        voce = per_frase.pop(frase, None)
        if voce is not None:
            voce = voce.model_copy(update={"motivo": testo_motivo})
        else:
            numero += 1
            voce = Accantonato(id=f"A{numero}", tipo="frase", titolo=frase, motivo=testo_motivo,
                               riga={"frase": frase})
        voci.append(voce)
        if voce.decisione == "":
            righe.append(f"{FRASE_DA_PARTE} «{frase}» ({motivo}).")
    nella_sintesi = set(frasi_della_sintesi(sintesi))
    voci += [a for a in per_frase.values()
             if a.decisione == "tieni" and frase_della_voce(a) not in nella_sintesi]
    altre = [a for a in accantonati if a.tipo != "frase"]
    return altre + sorted(voci, key=_numero), righe
