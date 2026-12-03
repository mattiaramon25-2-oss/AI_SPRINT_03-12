"""Analista: il modello è sempre finto. Date fisse."""
from __future__ import annotations

import json

import pytest

from agenti import analista, config, llm
from agenti.stato import NON_IDENTIFICATO, Analisi, Persona, Segmento, Trascrizione
from tests.conftest import DATA_RIUNIONE

RUBRICA = [
    Persona(id="P01", nome="Luca", cognome="Moretti", ruolo="Project manager", email="luca@esempio.it"),
    Persona(id="P02", nome="Giulia", cognome="Ferri", ruolo="Marketing", email="giulia@esempio.it"),
    Persona(id="P03", nome="Marco", cognome="Bianchi", ruolo="Logistica", email="marco@esempio.it"),
]

TR = Trascrizione(segmenti=[
    Segmento(n=1, inizio=0, fine=5, testo="Buongiorno, sono Luca. Io prenoto l'hotel entro il 10 dicembre."),
    Segmento(n=2, inizio=5, fine=10, testo="Sono Giulia. Invio l'email di invito ai clienti."),
], testo_completo="", durata_s=10)

BUONA = {
    "task": [{"titolo": "Prenotare l'hotel", "assegnatario_id": "P01", "scadenza": "2026-12-10",
              "tipo": "attivita", "citazione": "Io prenoto l'hotel"}],
    "interlocutori": [{"segmento": 1, "persona_id": "P01"}, {"segmento": 2, "persona_id": "P02"}],
}
CITAZIONE_INVENTATA = {
    "task": [{"titolo": "Ordinare i gadget", "assegnatario_id": "P01", "scadenza": "2026-11-01",
              "citazione": "ordino mille penne colorate"}],
    "interlocutori": [{"segmento": 1, "persona_id": "P01"}, {"segmento": 2, "persona_id": "P02"}],
}


def test_messaggio_al_modello(modello_finto):
    finto = modello_finto(BUONA)
    analista.analizza(TR, RUBRICA, DATA_RIUNIONE, chiedi=finto)
    assert len(finto.richieste) == 1
    sistema, utente, schema = finto.richieste[0]
    assert schema is Analisi
    assert sistema == llm.leggi_prompt("analista")
    assert "P02" in utente and "Giulia" in utente and "Ferri" in utente and "Marketing" in utente
    assert "esempio.it" not in utente          # solo i dati necessari
    assert "3 dicembre 2026" in utente
    assert "giovedì 3 dicembre 2026 = 2026-12-03" in utente
    assert "venerdì 4 dicembre 2026 = 2026-12-04" in utente
    assert "1" in utente and "Io prenoto l'hotel entro il 10 dicembre." in utente


def test_risposta_valida_una_sola_chiamata(modello_finto):
    finto = modello_finto(BUONA)
    analisi, da_controllare = analista.analizza(TR, RUBRICA, DATA_RIUNIONE, chiedi=finto)
    assert len(finto.richieste) == 1
    assert da_controllare == []
    assert analisi.task[0].assegnatario_id == "P01"
    assert analisi.task[0].scadenza == "2026-12-10"


def test_secondo_tentativo_con_gli_errori(modello_finto):
    finto = modello_finto(CITAZIONE_INVENTATA, BUONA)
    analisi, da_controllare = analista.analizza(TR, RUBRICA, DATA_RIUNIONE, chiedi=finto)
    assert len(finto.richieste) == 2
    _, utente2, _ = finto.richieste[1]
    assert "La tua risposta precedente aveva questi errori" in utente2
    assert "Task «Ordinare i gadget»: la frase citata non si trova nella registrazione" in utente2
    assert "{errori}" not in utente2
    assert analisi.task[0].titolo == "Prenotare l'hotel"
    assert da_controllare == []


def test_errori_dopo_due_tentativi_vanno_da_controllare(modello_finto):
    finto = modello_finto(CITAZIONE_INVENTATA, CITAZIONE_INVENTATA)
    analisi, da_controllare = analista.analizza(TR, RUBRICA, DATA_RIUNIONE, chiedi=finto)
    assert len(finto.richieste) == 2
    assert analisi.task[0].scadenza is None          # buco "Quale giorno?"
    assert analisi.task[0].assegnatario_id == NON_IDENTIFICATO
    assert da_controllare == ["Task «Ordinare i gadget»: la frase citata non si trova nella registrazione"]


def test_errore_del_modello_si_propaga_leggibile(modello_finto):
    finto = modello_finto(llm.LLMErrore("Il modello non ha risposto in tempo: riprova."))
    with pytest.raises(llm.LLMErrore, match="non ha risposto in tempo"):
        analista.analizza(TR, RUBRICA, DATA_RIUNIONE, chiedi=finto)


def test_errore_al_secondo_tentativo_tiene_il_primo(modello_finto):
    finto = modello_finto(CITAZIONE_INVENTATA, llm.LLMErrore("Errore del modello cloud: riprova."))
    analisi, da_controllare = analista.analizza(TR, RUBRICA, DATA_RIUNIONE, chiedi=finto)
    assert analisi.task[0].titolo == "Ordinare i gadget"
    assert da_controllare


def test_omonimi_con_invitati(modello_finto):
    rubrica = RUBRICA + [Persona(id="P06", nome="Marco", cognome="Verdi", ruolo="Acquisti")]
    tr = Trascrizione(segmenti=[Segmento(n=1, inizio=0, fine=5,
                                         testo="Sono Marco. Io prenoto l'hotel entro il 10 dicembre.")])
    risposta = {"task": [{"titolo": "Hotel", "assegnatario_id": "P03", "scadenza": "2026-12-10",
                          "citazione": "Io prenoto l'hotel"}],
                "interlocutori": [{"segmento": 1, "persona_id": "P03"}]}
    a1, _ = analista.analizza(tr, rubrica, DATA_RIUNIONE, chiedi=modello_finto(risposta))
    assert a1.interlocutori[0].persona_id == NON_IDENTIFICATO
    a2, _ = analista.analizza(tr, rubrica, DATA_RIUNIONE, invitati=["P01", "P03"],
                              chiedi=modello_finto(risposta))
    assert a2.interlocutori[0].persona_id == "P03"


def test_nodi_finti_usano_la_fixture(monkeypatch):
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")

    def vietato(*a, **k):
        raise AssertionError("con i nodi finti il modello non si chiama")

    tr = Trascrizione.model_validate(json.loads(
        (config.cartella_fixtures() / "trascrizione_riunione1.json").read_text(encoding="utf-8")))
    analisi, da_controllare = analista.analizza(tr, RUBRICA, "2026-11-20", chiedi=vietato)
    assert [t.assegnatario_id for t in analisi.task] == ["P02", "P03", "P01"]
    assert da_controllare == []


def test_interlocutori_per_ultimi_nello_schema():
    # l'ordine dei campi è l'ordine di generazione: con gli interlocutori per primi si perdono task
    assert list(Analisi.model_fields)[-1] == "interlocutori"
    assert list(Analisi.model_fields)[0] == "task"


def test_calendario_fino_all_evento(modello_finto):
    finto = modello_finto(BUONA)
    analista.analizza(TR, RUBRICA, DATA_RIUNIONE, data_evento="2027-03-01", chiedi=finto)
    _, utente, _ = finto.richieste[0]
    assert "lunedì 1 marzo 2027 = 2027-03-01" in utente


def test_calendario_letto_dall_evento_salvato(dati, modello_finto):
    # l'evento della fixture è il 18-12-2026: dentro i giorni del calendario
    finto = modello_finto(BUONA)
    analista.analizza(TR, RUBRICA, DATA_RIUNIONE, chiedi=finto)
    _, utente, _ = finto.richieste[0]
    assert "venerdì 18 dicembre 2026 = 2026-12-18" in utente
    assert "Fiera di Milano" not in utente      # al modello solo i dati necessari


def test_senza_evento_salvato_calendario_comunque(modello_finto):
    finto = modello_finto(BUONA)
    analista.analizza(TR, RUBRICA, DATA_RIUNIONE, chiedi=finto)
    _, utente, _ = finto.richieste[0]
    assert "venerdì 15 gennaio 2027 = 2027-01-15" in utente


def test_calendario_arriva_all_evento_salvato_lontano(dati, modello_finto):
    from agenti import archivio
    from agenti.stato import Progetto
    archivio.salva_progetto(Progetto(nome_evento="Fiera di prova", data_evento="2027-04-01", luogo="Torino"))
    finto = modello_finto(BUONA)
    analista.analizza(TR, RUBRICA, DATA_RIUNIONE, chiedi=finto)
    _, utente, _ = finto.richieste[0]
    assert "giovedì 1 aprile 2027 = 2027-04-01" in utente
    assert "Fiera di prova" not in utente and "Torino" not in utente


def test_prompt_mantiene_le_tredici_regole():
    testo = llm.leggi_prompt("analista")
    for n in range(1, 14):
        assert f"\n{n}. " in testo, n
    assert "non_identificato" in testo


def test_prompt_senza_compiti_della_demo():
    """Nessuna regola scritta per un compito della demo: la regola 13 è generale, senza elenco."""
    from agenti import formati
    testo = llm.leggi_prompt("analista")
    for parola in ("catalogo", "campioni", "hotel", "video", "stand", "materiali", "brochure"):
        assert not formati.contiene_parola(testo, parola), parola
    regola_13 = next(r for r in testo.splitlines() if r.startswith("13. "))
    assert "(" not in regola_13 and "inviti" not in regola_13
    assert "non può svolgersi" in regola_13 and "indispensabile" in regola_13


# ── correzioni dopo la verifica ────────────────────────────────────────
def test_citazione_al_plurale_una_sola_chiamata(modello_finto):
    rubrica = RUBRICA + [Persona(id="P05", nome="Stefano", cognome="Greco", ruolo="Vendite")]
    tr = Trascrizione(segmenti=[Segmento(n=1, inizio=0, fine=5,
                                         testo="Sono Stefano. Chiamo i fornitori lunedì.")])
    risposta = {"task": [{"titolo": "Chiamare il fornitore", "assegnatario_id": "P05",
                          "citazione": "Chiamo il fornitore lunedì"}],
                "interlocutori": [{"segmento": 1, "persona_id": "P05"}]}
    finto = modello_finto(risposta)
    analisi, da_controllare = analista.analizza(tr, rubrica, DATA_RIUNIONE, chiedi=finto)
    assert len(finto.richieste) == 1
    assert analisi.task[0].assegnatario_id == "P05"
    assert da_controllare == []


def test_calendario_con_un_limite_e_avviso(modello_finto):
    finto = modello_finto(BUONA)
    _, da_controllare = analista.analizza(TR, RUBRICA, DATA_RIUNIONE, data_evento="2062-12-18",
                                          chiedi=finto)
    _, utente, _ = finto.richieste[0]
    righe = [r for r in utente.splitlines() if " = 20" in r]
    assert len(righe) <= analista.GIORNI_MASSIMI + 7
    assert len(utente) < 30000
    assert any("18-12-2062" in d and "controlla" in d for d in da_controllare)


def test_calendario_evento_vicino_senza_avviso(modello_finto):
    _, da_controllare = analista.analizza(TR, RUBRICA, DATA_RIUNIONE, data_evento="2027-03-01",
                                          chiedi=modello_finto(BUONA))
    assert da_controllare == []


def test_trascrizione_senza_segmenti_una_sola_chiamata(modello_finto):
    tr = Trascrizione(segmenti=[], testo_completo="Buongiorno, sono Luca. Io prenoto l'hotel per il team.")
    risposta = {"task": [{"titolo": "Prenotare l'hotel", "assegnatario_id": "P01",
                          "citazione": "Io prenoto l'hotel"}],
                "interlocutori": [{"segmento": 1, "persona_id": "P01"}]}
    finto = modello_finto(risposta)
    analisi, da_controllare = analista.analizza(tr, RUBRICA, DATA_RIUNIONE, chiedi=finto)
    assert len(finto.richieste) == 1
    assert "[1] Buongiorno, sono Luca." in finto.richieste[0][1]
    assert [(i.segmento, i.persona_id) for i in analisi.interlocutori] == [(1, "P01")]
    assert analisi.task[0].assegnatario_id == "P01"
    assert da_controllare == []


def test_prompt_mancante_errore_leggibile(modello_finto, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "cartella_prompt", lambda: tmp_path / "nessun_prompt")
    with pytest.raises(llm.LLMErrore, match="analista.md"):
        analista.analizza(TR, RUBRICA, DATA_RIUNIONE, chiedi=modello_finto(BUONA))
