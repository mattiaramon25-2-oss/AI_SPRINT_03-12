"""Solleciti ai fornitori: testo fisso, nessun modello.

Un sollecito per ogni rischio nuovo alto o medio che cita il nome del fornitore (anche solo la
prima parola) o ciò che fornisce (anche al singolare). Massimo uno per fornitore.
Mittente fisso: il referente del fornitore. Si preparano anche se non ci sono task email.
La funzione prepara bozze: non invia nulla.
"""
from __future__ import annotations

from agenti import archivio
from agenti.formati import a_video, parole
from agenti.stato import BozzaEmail, Fornitore, Persona, Progetto, Rischio

IMPATTI = {"alto", "medio"}
_VOCALI = "aeiou"


def _radice(parola: str) -> str:
    """Toglie la vocale finale alle parole di almeno 5 lettere: campione/campioni → campion."""
    if len(parola) >= 5 and parola[-1] in _VOCALI:
        return parola[:-1]
    return parola


def _contiene_sequenza(testo: list[str], cercate: list[str]) -> bool:
    n = len(cercate)
    return n > 0 and any(testo[i:i + n] == cercate for i in range(len(testo) - n + 1))


def cita_fornitore(testo: str, fornitore: Fornitore) -> bool:
    """Il testo nomina il fornitore (nome intero o prima parola di almeno 3 lettere)
    oppure ciò che fornisce (parole intere, singolare o plurale)."""
    radici = [_radice(p) for p in parole(testo)]
    nome = parole(fornitore.nome)
    if _contiene_sequenza(radici, [_radice(p) for p in nome]):
        return True
    if nome and len(nome[0]) >= 3 and _radice(nome[0]) in radici:
        return True
    return _contiene_sequenza(radici, [_radice(p) for p in parole(fornitore.fornisce)])


def _firma(referente: Persona | None, progetto: Progetto) -> str:
    if referente is None:
        return f"l'organizzazione di {progetto.nome_evento}"
    firma = referente.nome_completo
    ruolo = referente.ruolo.strip()
    return f"{firma} — {ruolo}" if ruolo else firma


def testo_sollecito(fornitore: Fornitore, rischio: Rischio, progetto: Progetto,
                    referente: Persona | None) -> str:
    """Il testo fisso della ricetta (date gg-mm-aaaa, rischio senza punto finale)."""
    luogo = progetto.luogo.strip()
    dove = f" a {luogo}" if luogo else ""
    argomento = rischio.descrizione.strip().rstrip(".").strip()
    return (f"Gentile {fornitore.nome.strip()}, in vista di {progetto.nome_evento} del "
            f"{a_video(progetto.data_evento)}{dove}, vi chiediamo un aggiornamento su: "
            f"{argomento}. Ci serve una conferma scritta dei tempi, oppure un'alternativa, "
            f"il prima possibile. Grazie, {_firma(referente, progetto)}")


def _da_sollecitare(rischio: Rischio) -> bool:
    return (rischio.impatto.strip().lower() in IMPATTI
            and rischio.stato.strip().lower() != "risolto")


def solleciti(rischi_nuovi: list[Rischio], fornitori: list[Fornitore], rubrica: list[Persona],
              progetto: Progetto) -> list[BozzaEmail]:
    """Bozze dei solleciti, al massimo una per fornitore (vale il primo rischio che lo cita)."""
    bozze: list[BozzaEmail] = []
    candidati = [r for r in rischi_nuovi if _da_sollecitare(r)]
    for fornitore in fornitori:
        rischio = next((r for r in candidati if cita_fornitore(r.descrizione, fornitore)), None)
        if rischio is None:
            continue
        referente = archivio.persona(rubrica, fornitore.referente_id)
        email = fornitore.email.strip()
        bozze.append(BozzaEmail(
            rif_id=rischio.id,
            tipo="sollecito",
            destinatari=[email] if email else [],
            oggetto=f"Richiesta di aggiornamento — {progetto.nome_evento}",
            corpo=testo_sollecito(fornitore, rischio, progetto, referente),
            mittente=(referente.email.strip() or None) if referente is not None else None,
        ))
    return bozze


prepara = solleciti   # nome della prima proposta
