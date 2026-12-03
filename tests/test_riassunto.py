"""Riassunto: verbale composto in codice, righe per la sintesi, sintesi con modello finto."""
from __future__ import annotations

import re

import pytest

from agenti import llm
from agenti.riassunto import (MAX_FRASI, base_sintesi, componi_verbale, novita_per_sintesi,
                              scrivi_sintesi, togli_frasi_stato)
from agenti.stato import (AggiornamentoTask, Analisi, Decisione, DomandaAperta, Modifiche,
                          Rischio, RischioRisolto, Task, Verbale)
from tests.conftest import DATA_RIUNIONE


def _scenario():
    """Task e rischi già con le modifiche applicate, più le modifiche della riunione."""
    task = [
        Task(id="T001", titolo="Preparare la presentazione", assegnatario_id="P02",
             scadenza="2026-12-14", riunione_origine=DATA_RIUNIONE),
        Task(id="T002", titolo="Ordinare i campioni", assegnatario_id="P03",
             scadenza="2026-12-11", da_confermare=True, riunione_origine="2026-11-26"),
        Task(id="T003", titolo="Prenotare l'hotel", riunione_origine=DATA_RIUNIONE),
        Task(id="T004", titolo="Compito di un'altra riunione", assegnatario_id="P01",
             scadenza="2026-12-15", riunione_origine="2026-11-26"),
        Task(id="T005", titolo="Spedire il materiale", assegnatario_id="P03",
             scadenza="2026-12-01", stato="completato", riunione_origine="2026-11-26"),
        Task(id="T006", titolo="Allestire lo stand", assegnatario_id="P05",
             scadenza="2026-12-16", riunione_origine="2026-11-26"),
    ]
    rischi = [
        Rischio(id="R001", descrizione="Il furgone potrebbe non bastare", impatto="alto",
                riunione_origine=DATA_RIUNIONE),
        Rischio(id="R002", descrizione="Ritardo della tipografia", impatto="medio",
                stato="risolto", riunione_origine="2026-11-26"),
        Rischio(id="R003", descrizione="Rischio vecchio ancora aperto", impatto="medio",
                riunione_origine="2026-11-26"),
    ]
    modifiche = Modifiche(
        task_nuovi=[task[0], task[2]],
        task_citati=["T002"],
        aggiornamenti=[AggiornamentoTask(id="T005", stato="completato")],
        riassegnati={"T006": "P05"},
        rischi_nuovi=[rischi[0]],
        rischi_risolti=[RischioRisolto(id="R002")],
    )
    analisi = Analisi(
        decisioni=[Decisione(testo="Si usa un solo stand")],
        domande_aperte=[DomandaAperta(domanda="Chi porta i cavi?", responsabile_id="P04"),
                        DomandaAperta(domanda="Serve un secondo furgone?")],
    )
    return task, rischi, analisi, modifiche


# ── verbale ────────────────────────────────────────────────────────────
def test_verbale_composto_in_codice(rubrica):
    task, rischi, analisi, modifiche = _scenario()
    v = componi_verbale(task, rischi, analisi, ["P01", "P02"], rubrica, modifiche)
    assert v.partecipanti == ["Luca Moretti", "Giulia Ferri"]
    assert v.decisioni == ["Si usa un solo stand"]
    assert "Giulia Ferri: Preparare la presentazione (entro 14-12-2026)" in v.task
    assert "Marco Bianchi: Ordinare i campioni (entro 11-12-2026) (da confermare)" in v.task
    assert "Da assegnare: Prenotare l'hotel" in v.task
    assert any(r.startswith("Stefano Greco: Allestire lo stand") for r in v.task)  # riassegnato
    assert any("Spedire il materiale" in r for r in v.task)                        # aggiornato
    assert not any("altra riunione" in r for r in v.task)
    assert any("Il furgone potrebbe non bastare" in r for r in v.rischi)
    assert any("Ritardo della tipografia" in r and "isolto" in r for r in v.rischi)
    assert not any("vecchio" in r for r in v.rischi)
    assert v.domande_aperte[0].startswith("Chi porta i cavi?")
    assert "Elena Rinaldi" in v.domande_aperte[0]
    assert v.domande_aperte[1] == "Serve un secondo furgone?"
    assert v.sintesi == ""
    # nessun codice interno nel verbale
    tutto = " ".join(v.partecipanti + v.task + v.rischi + v.domande_aperte)
    assert not re.search(r"\b(P0\d|T00\d|R00\d)\b", tutto)
    assert "non_identificato" not in tutto


def test_presenti_fuori_rubrica_ignorati(rubrica):
    v = componi_verbale([], [], Analisi(), ["P01", "P99", "P01"], rubrica, Modifiche())
    assert v.partecipanti == ["Luca Moretti"]


def test_data_non_valida_mostrata_com_e(rubrica):
    t = Task(id="T001", titolo="Chiamare il fornitore", assegnatario_id="P03", scadenza="venerdì")
    v = componi_verbale([t], [], Analisi(), [], rubrica, Modifiche(task_nuovi=[t]))
    assert v.task == ["Marco Bianchi: Chiamare il fornitore (entro venerdì)"]


def test_task_nuovo_non_ancora_in_tabella_entra_lo_stesso(rubrica):
    nuovo = Task(id="T009", titolo="Stampare i badge", assegnatario_id="P02", scadenza="2026-12-12")
    v = componi_verbale([], [], Analisi(), [], rubrica, Modifiche(task_nuovi=[nuovo]))
    assert v.task == ["Giulia Ferri: Stampare i badge (entro 12-12-2026)"]


def test_scadenza_messa_a_mano_e_confermati_nel_verbale(rubrica):
    task = [Task(id="T001", titolo="Prenotare l'hotel", assegnatario_id="P01", scadenza="2026-12-15"),
            Task(id="T002", titolo="Catalogo nuovo", assegnatario_id="P05")]
    v = componi_verbale(task, [], Analisi(), [], rubrica,
                        Modifiche(scadenze={"T001": "2026-12-15"}, confermati=["T002"]))
    assert v.task == ["Luca Moretti: Prenotare l'hotel (entro 15-12-2026)", "Stefano Greco: Catalogo nuovo"]


# ── novità e righe per il modello ──────────────────────────────────────
def test_novita_per_sintesi_senza_nomi(rubrica):
    task_prima = [Task(id="T005", titolo="Spedire il materiale", assegnatario_id="P03",
                       stato="in_corso"),
                  Task(id="T007", titolo="Stampare i badge", assegnatario_id="P02"),
                  Task(id="T008", titolo="Catalogo nuovo")]
    rischi_prima = [Rischio(id="R002", descrizione="Ritardo della tipografia", impatto="medio")]
    modifiche = Modifiche(
        aggiornamenti=[AggiornamentoTask(id="T005", stato="completato"),
                       AggiornamentoTask(id="T005", stato="completato"),
                       AggiornamentoTask(id="T007", stato="in_corso", scadenza="2026-12-12")],
        riassegnati={"T008": "P05"},
        rischi_risolti=[RischioRisolto(id="R002"), RischioRisolto(id="R999")],
    )
    novita = novita_per_sintesi(task_prima, rischi_prima, modifiche, rubrica)
    assert sum("Spedire il materiale" in n for n in novita) == 1     # una per id
    assert any("completato" in n.lower() and "Spedire il materiale" in n for n in novita)
    assert any("Stampare i badge" in n and "12 dicembre 2026" in n for n in novita)
    assert any("Catalogo nuovo" in n and "Vendite" in n for n in novita)   # reparto, mai il nome
    assert any("Ritardo della tipografia" in n and "risolto" in n.lower() for n in novita)
    testo = " ".join(novita)
    for p in rubrica:
        assert p.nome not in testo and p.cognome not in testo
    assert "R999" not in testo


def test_base_sintesi_novita_prima_e_da_confermare_per_esteso(rubrica):
    task, rischi, analisi, modifiche = _scenario()
    v = componi_verbale(task, rischi, analisi, ["P01", "P02"], rubrica, modifiche)
    novita = ["Compito completato: Spedire il materiale", "Rischio risolto: Ritardo della tipografia"]
    righe = base_sintesi(v, novita)
    assert righe[0].endswith("Spedire il materiale")
    assert righe[1].endswith("Ritardo della tipografia")
    testo = "\n".join(righe)
    assert ("Ordinare i campioni (entro 11 dicembre 2026): assegnato a Marco Bianchi, "
            "che deve ancora confermare di occuparsene") in testo
    assert "(da confermare)" not in testo
    assert not re.search(r"\d{2}-\d{2}-\d{4}", testo)     # al modello solo date per esteso
    assert "14 dicembre 2026" in testo
    assert "Si usa un solo stand" in testo
    assert "Chi porta i cavi?" in testo
    assert "stato dell'evento" not in testo.lower()


def test_base_sintesi_toglie_lo_stato_dell_evento():
    righe = base_sintesi(Verbale(decisioni=["Si usa un solo stand"]),
                         ["Stato dell'evento: A rischio", "Semaforo: NON_PRONTO",
                          "Compito completato: Spedire il materiale"])
    testo = "\n".join(righe).lower()
    assert "stato dell'evento" not in testo
    assert "semaforo" not in testo and "non_pronto" not in testo
    assert "spedire il materiale" in testo


# ── frasi sullo stato dell'evento ──────────────────────────────────────
@pytest.mark.parametrize("frase", [
    "L'evento è a rischio.",
    "La fiera non è ancora pronta.",
    "Il semaforo resta arancione.",
    "Lo stato dell'evento è buono.",
    "Siamo pronti per l'evento.",
])
def test_frasi_sullo_stato_messe_da_parte(frase):
    testo, tolte = togli_frasi_stato(f"Il materiale è stato spedito. {frase}",
                                     nome_evento="Fiera di Milano")
    assert testo == "Il materiale è stato spedito."
    assert tolte == [frase]


@pytest.mark.parametrize("frase", [
    "Il video sarà pronto entro il 16-12-2026.",
    "I campioni sono a rischio di ritardo.",
    "Giulia prepara la presentazione.",
])
def test_frasi_sui_compiti_restano(frase):
    testo, tolte = togli_frasi_stato(frase, nome_evento="Fiera di Milano")
    assert testo == frase and tolte == []


# ── sintesi ────────────────────────────────────────────────────────────
def test_scrivi_sintesi_con_modello_finto(rubrica, modello_finto):
    task, rischi, analisi, modifiche = _scenario()
    v = componi_verbale(task, rischi, analisi, ["P01"], rubrica, modifiche)
    righe = base_sintesi(v, ["Compito completato: Spedire il materiale"])
    finto = modello_finto({"sintesi": "  Il materiale è stato spedito. Si usa un solo stand.  "})
    testo = scrivi_sintesi(righe, chiedi=finto)
    assert testo == "Il materiale è stato spedito. Si usa un solo stand."
    sistema, utente, schema = finto.richieste[0]
    assert schema.__name__ == "RispostaSintesi"
    assert "3 frasi" in sistema
    for riga in righe:
        assert riga in utente
    basso = utente.lower()
    assert "stato dell'evento" not in basso and "pronto" not in basso and "semaforo" not in basso


def test_scrivi_sintesi_mette_da_parte_stato_e_frasi_in_piu(modello_finto):
    finto = modello_finto({"sintesi": "Il materiale è stato spedito. L'evento è a rischio. "
                                      "Si usa un solo stand. Il furgone potrebbe non bastare. "
                                      "Restano domande aperte."})
    messe_da_parte: list[dict] = []
    testo = scrivi_sintesi(["Decisione: Si usa un solo stand"], chiedi=finto,
                           messe_da_parte=messe_da_parte, nome_evento="Fiera di Milano")
    assert testo == ("Il materiale è stato spedito. Si usa un solo stand. "
                     "Il furgone potrebbe non bastare.")
    assert [m["frase"] for m in messe_da_parte] == ["L'evento è a rischio.",
                                                     "Restano domande aperte."]
    assert all(m["motivo"] for m in messe_da_parte)
    assert "stato dell'evento" in messe_da_parte[0]["motivo"]
    assert f"{MAX_FRASI} frasi" in messe_da_parte[1]["motivo"]


def test_scrivi_sintesi_senza_raccolta_non_toglie_nulla(modello_finto):
    # senza `messe_da_parte` nessuna frase sparisce in silenzio: la mette da parte
    # validatore.controlla_sintesi, collegato dalla pipeline
    finto = modello_finto({"sintesi": "Il materiale è stato spedito.\nL'evento è a rischio."})
    testo = scrivi_sintesi(["Decisione: Si usa un solo stand"], chiedi=finto)
    assert testo == "Il materiale è stato spedito. L'evento è a rischio."


def test_scrivi_sintesi_senza_righe_non_chiama_il_modello(modello_finto):
    finto = modello_finto()
    assert scrivi_sintesi([], chiedi=finto) == ""
    assert finto.richieste == []


def test_scrivi_sintesi_errore_del_modello_si_propaga(modello_finto):
    finto = modello_finto(llm.LLMErrore("Il modello si è rifiutato di rispondere."))
    with pytest.raises(llm.LLMErrore):
        scrivi_sintesi(["Decisione: Si usa un solo stand"], chiedi=finto)


def test_scrivi_sintesi_usa_llm_chiedi_al_momento(llm_finto):
    llm_finto.risposte.append({"sintesi": "Si usa un solo stand."})
    assert scrivi_sintesi(["Decisione: Si usa un solo stand"]) == "Si usa un solo stand."


def test_scrivi_sintesi_nodi_finti_senza_modello(modello_finto, monkeypatch):
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    finto = modello_finto()
    righe = ["Novità: Compito completato: Spedire il materiale",
             "Decisione: Si usa un solo stand",
             "Compito: Giulia Ferri: Preparare la presentazione (entro 14 dicembre 2026)",
             "Rischio: Il furgone potrebbe non bastare (impatto alto)"]
    testo = scrivi_sintesi(righe, chiedi=finto)
    assert finto.richieste == []
    assert testo
    assert len(testo.split()) <= 60
    assert len([f for f in re.split(r"[.!?]+", testo) if f.strip()]) <= MAX_FRASI
    assert togli_frasi_stato(testo)[1] == []          # la sintesi finta non parla dello stato


# ── correzioni dopo la verifica ────────────────────────────────────────
@pytest.mark.parametrize("frase", [
    "Lo stato della fiera è critico.",
    "Lo stato della Fiera di Milano resta arancione.",
    "La situazione dell'evento è critica.",
    "L'evento è in ritardo sulla tabella di marcia.",
    "Siamo quasi pronti.",
    "È tutto pronto.",
])
def test_altre_frasi_sullo_stato_messe_da_parte(frase):
    from agenti.riassunto import parla_dello_stato
    assert parla_dello_stato(frase, nome_evento="Fiera di Milano")
    testo, tolte = togli_frasi_stato(f"Il materiale è stato spedito. {frase}",
                                     nome_evento="Fiera di Milano")
    assert testo == "Il materiale è stato spedito." and tolte == [frase]


@pytest.mark.parametrize("frase", [
    "Le brochure sono pronte per Giulia.",
    "Il fornitore è in ritardo con i campioni.",
    "Tutti i badge sono stampati.",
])
def test_altre_frasi_sui_compiti_restano(frase):
    from agenti.riassunto import parla_dello_stato
    assert not parla_dello_stato(frase, nome_evento="Fiera di Milano")


def test_una_sola_frase_oltre_le_60_parole_messa_da_parte(modello_finto):
    lunga = "Giulia " + " ".join(["prepara"] * 70) + " gli inviti."
    finto = modello_finto({"sintesi": lunga})
    messe: list[dict] = []
    testo = scrivi_sintesi(["Decisione: Si usa un solo stand"], chiedi=finto, messe_da_parte=messe,
                           nome_evento="Fiera di Milano")
    assert testo == ""
    assert [m["frase"] for m in messe] == [lunga]
    assert "60 parole" in messe[0]["motivo"]


def test_frase_con_mese_abbreviato_non_si_spezza(modello_finto):
    sintesi = "Il catalogo arriva il 12 dic. 2026. Si usa un solo stand. Restano domande aperte."
    finto = modello_finto({"sintesi": sintesi})
    messe: list[dict] = []
    testo = scrivi_sintesi(["Decisione: Si usa un solo stand"], chiedi=finto, messe_da_parte=messe)
    assert testo == sintesi and messe == []          # tre frasi, non quattro


def test_prompt_mancante_errore_leggibile(modello_finto, monkeypatch, tmp_path):
    from agenti import config
    monkeypatch.setattr(config, "cartella_prompt", lambda: tmp_path / "nessun_prompt")
    with pytest.raises(llm.LLMErrore, match="riassunto.md"):
        scrivi_sintesi(["Decisione: Si usa un solo stand"], chiedi=modello_finto({"sintesi": "x"}))
