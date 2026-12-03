"""Passo ②: correzioni una alla volta, ricalcolo del semaforo e del verbale, buchi, sintesi."""
from __future__ import annotations

import pytest

from agenti import archivio, llm
from agenti.stato import (Accantonato, AggiornamentoTask, Analisi, BozzaEmail, Decisione, Modifiche,
                          Proposta, Rischio, Task, TaskEstratto)
from tests.conftest import DATA_RIUNIONE

CLIENTI_EMAIL = ["a.rossi@cliente-alfa.it", "m.verdi@beta-spa.it", "s.neri@gamma.com",
                 "p.gialli@delta-ind.it"]


def proposta_base(**modifiche_extra) -> Proposta:
    """Proposta scritta a mano: due task nuovi, un rischio nuovo con azione, una bozza invito."""
    t1 = Task(id="T001", titolo="Inviti ai clienti VIP", assegnatario_id="P02", scadenza="2026-12-10",
              tipo="email", citazione="mando io gli inviti ai clienti", riunione_origine="r8")
    t2 = Task(id="T002", titolo="Prenotare hotel", citazione="bisogna prenotare l'hotel",
              riunione_origine="r8")
    r1 = Rischio(id="R001", descrizione="I campioni arrivano in ritardo", impatto="alto",
                 citazione="i campioni sono in ritardo", riunione_origine="r8", azione_id="T002")
    analisi = Analisi(
        task=[TaskEstratto(titolo=t1.titolo, assegnatario_id="P02", scadenza="2026-12-10",
                           tipo="email", citazione=t1.citazione),
              TaskEstratto(titolo=t2.titolo, citazione=t2.citazione)],
        decisioni=[Decisione(testo="Stand grande confermato", citazione="stand grande")])
    modifiche = Modifiche(task_nuovi=[t1, t2], rischi_nuovi=[r1], **modifiche_extra)
    bozza = BozzaEmail(rif_id="T001", tipo="task", destinatari=list(CLIENTI_EMAIL),
                       oggetto="Invito — Fiera di Milano",
                       corpo="Gentile [Nome cliente],\nvi aspettiamo in fiera.\nGiulia Ferri — Marketing",
                       mittente="giulia.ferri@esempio.it")
    return Proposta(id_riunione="r8", data=DATA_RIUNIONE, ora="10:00", analisi=analisi,
                    modifiche=modifiche, bozze=[bozza], presenti=["P01", "P02", "P03"])


@pytest.fixture
def proposta(dati):
    from agenti import revisione
    return revisione.ricalcola(proposta_base())


def nuovo(p: Proposta, tid: str) -> Task:
    return next(t for t in p.modifiche.task_nuovi if t.id == tid)


def test_ricalcola_semaforo_e_verbale(proposta):
    assert proposta.semaforo is not None
    # rischio alto con azione su un task senza responsabile → rosso
    assert proposta.semaforo.livello == "NON_PRONTO"
    assert any("Giulia Ferri: Inviti ai clienti VIP" in r for r in proposta.verbale.task)
    assert proposta.verbale.partecipanti == ["Luca Moretti", "Giulia Ferri", "Marco Bianchi"]


def test_togli_task_porta_via_email_e_azione(proposta):
    from agenti import revisione
    p = revisione.correggi(proposta, {"azione": "togli_task", "id": "T002"})
    assert [t.id for t in p.modifiche.task_nuovi] == ["T001"]
    assert p.modifiche.rischi_nuovi[0].azione_id == ""
    p = revisione.correggi(p, {"azione": "togli_task", "id": "T001"})
    assert p.bozze == []
    assert proposta.modifiche.task_nuovi[1].id == "T002"   # l'originale non cambia


def test_assegnazione_a_mano_da_confermare(proposta):
    from agenti import revisione
    p = revisione.correggi(proposta, {"azione": "modifica_task", "id": "T002",
                                      "campo": "assegnatario_id", "valore": "P03"})
    assert nuovo(p, "T002").assegnatario_id == "P03"
    assert nuovo(p, "T002").da_confermare is True
    # rimesso a chi l'aveva preso a voce: niente "da confermare"
    p = revisione.correggi(p, {"azione": "modifica_task", "id": "T001",
                               "campo": "assegnatario_id", "valore": "P05"})
    assert nuovo(p, "T001").da_confermare is True
    p = revisione.correggi(p, {"azione": "modifica_task", "id": "T001",
                               "campo": "assegnatario_id", "valore": "P02"})
    assert nuovo(p, "T001").da_confermare is False
    # tolto il responsabile: nessuno da confermare
    p = revisione.correggi(p, {"azione": "modifica_task", "id": "T002",
                               "campo": "assegnatario_id", "valore": ""})
    assert nuovo(p, "T002").assegnatario_id == "non_identificato"
    assert nuovo(p, "T002").da_confermare is False


def test_aggiungi_task_titolo_obbligatorio_e_da_confermare(proposta):
    from agenti import revisione
    with pytest.raises(revisione.CorrezioneErrore, match="titolo"):
        revisione.correggi(proposta, {"azione": "aggiungi_task", "titolo": "   "})
    p = revisione.correggi(proposta, {"azione": "aggiungi_task", "titolo": "Catalogo nuovo",
                                      "assegnatario_id": "P05", "critico": True})
    aggiunto = p.modifiche.task_nuovi[-1]
    assert aggiunto.id == "T003" and aggiunto.critico is True
    assert aggiunto.da_confermare is True and aggiunto.citazione == ""
    assert any("Task da confermare e senza data: Catalogo nuovo (Vendite)" in m
               for m in p.semaforo.motivi)


def test_ricalcolo_dopo_riga_eliminata_conserva_nota(proposta):
    from agenti import revisione
    p = revisione.correggi(proposta, {"azione": "nota", "testo": "Hotel da chiudere entro venerdì"})
    assert p.semaforo.livello == "NON_PRONTO"
    p = revisione.correggi(p, {"azione": "togli_rischio", "id": "R001"})
    assert p.semaforo.livello == "A_RISCHIO"
    assert p.semaforo.nota == "Hotel da chiudere entro venerdì"
    assert p.verbale.rischi == []


def test_date_rifiutate_e_accettate(proposta):
    from agenti import revisione
    for storta in ("0002-12-12", "0020-12-12", "12-12-2026", "domani", "2026-13-01"):
        with pytest.raises(revisione.CorrezioneErrore, match="AAAA-MM-GG"):
            revisione.correggi(proposta, {"azione": "modifica_task", "id": "T002",
                                          "campo": "scadenza", "valore": storta})
    p = revisione.correggi(proposta, {"azione": "modifica_task", "id": "T002",
                                      "campo": "scadenza", "valore": "2026-12-12"})
    assert nuovo(p, "T002").scadenza == "2026-12-12"
    p = revisione.correggi(p, {"azione": "scadenza", "id": "T002", "valore": ""})
    assert nuovo(p, "T002").scadenza == ""


def test_azioni_storte(proposta):
    from agenti import revisione
    storte = [
        {"azione": "vola"},
        {},
        {"azione": "togli_task", "id": "T999"},
        {"azione": "modifica_task", "id": "T001", "campo": "stato", "valore": "x"},
        {"azione": "modifica_task", "id": "T001", "campo": "assegnatario_id", "valore": "P99"},
        {"azione": "modifica_task", "id": "T001", "campo": "titolo", "valore": ""},
        {"azione": "modifica_task", "id": "T001", "campo": "tipo", "valore": "fax"},
        {"azione": "modifica_task", "id": "T001", "campo": "critico", "valore": "forse"},
        {"azione": "presenza", "persona_id": "P99", "presente": True},
        {"azione": "decidi", "id": "A9", "decisione": "tieni"},
        {"azione": "togli_rischio", "id": "R999"},
        {"azione": "azione_rischio", "id": "R001", "task_id": "T999"},
    ]
    for azione in storte:
        with pytest.raises(revisione.CorrezioneErrore) as e:
            revisione.correggi(proposta, azione)
        assert str(e.value).strip()
        assert "P99" not in str(e.value) and "T999" not in str(e.value)


def test_riassegna_e_scadenza_di_task_esistente(dati):
    from agenti import revisione
    archivio.salva_task([Task(id="T010", titolo="Stampare brochure", assegnatario_id="P02",
                              scadenza="2026-12-08")])
    p = revisione.ricalcola(proposta_base())
    p = revisione.correggi(p, {"azione": "riassegna", "id": "T010", "persona_id": "P03"})
    assert p.modifiche.riassegnati == {"T010": "P03"}
    assert any("Task da confermare: Stampare brochure (Logistica)" in m for m in p.semaforo.motivi)
    p = revisione.correggi(p, {"azione": "scadenza", "id": "T010", "valore": "2026-12-15"})
    assert p.modifiche.scadenze == {"T010": "2026-12-15"}
    with pytest.raises(revisione.CorrezioneErrore):
        revisione.correggi(p, {"azione": "scadenza", "id": "T010", "valore": "0002-01-01"})


def test_stato_e_togli_aggiornamento(dati):
    from agenti import revisione
    archivio.salva_task([Task(id="T010", titolo="Stampare brochure", assegnatario_id="P02",
                              scadenza="2026-12-08")])
    base = proposta_base(aggiornamenti=[AggiornamentoTask(id="T010", stato="in_corso", citazione="x")])
    p = revisione.ricalcola(base)
    p = revisione.correggi(p, {"azione": "stato_aggiornamento", "id": "T010", "stato": "completato"})
    assert [(a.id, a.stato) for a in p.modifiche.aggiornamenti] == [("T010", "completato")]
    p = revisione.correggi(p, {"azione": "togli_aggiornamento", "id": "T010"})
    assert p.modifiche.aggiornamenti == []
    with pytest.raises(revisione.CorrezioneErrore):
        revisione.correggi(p, {"azione": "stato_aggiornamento", "id": "T010", "stato": "finito"})


def test_azione_rischio(proposta):
    from agenti import revisione
    p = revisione.correggi(proposta, {"azione": "azione_rischio", "id": "R001", "task_id": "T001"})
    assert p.modifiche.rischi_nuovi[0].azione_id == "T001"
    assert p.semaforo.livello == "A_RISCHIO"


def test_decidi_togli_tieni_ripensarci(dati):
    from agenti import revisione
    voce = Accantonato(id="A1", tipo="task", titolo="Gestire catalogo",
                       motivo="Sembra lo stesso lavoro di un compito già aperto",
                       riga=Task(id="T003", titolo="Gestire catalogo", critico=True,
                                 citazione="qualcuno gestisce il catalogo").model_dump())
    p = revisione.ricalcola(proposta_base(accantonati=[voce]))
    assert not any("Gestire catalogo" in m for m in p.semaforo.motivi)   # non conta finché non decisa
    p = revisione.correggi(p, {"azione": "decidi", "id": "A1", "decisione": "tieni"})
    assert p.modifiche.accantonati[0].decisione == "tieni"
    assert any("Gestire catalogo" in m for m in p.semaforo.motivi)
    assert any("Gestire catalogo" in r for r in p.verbale.task)
    p = revisione.correggi(p, {"azione": "decidi", "id": "A1", "decisione": ""})
    assert p.modifiche.accantonati[0].decisione == ""
    assert not any("Gestire catalogo" in m for m in p.semaforo.motivi)
    p = revisione.correggi(p, {"azione": "decidi", "id": "A1", "decisione": "togli"})
    assert p.modifiche.accantonati[0].decisione == "togli"
    assert not any("Gestire catalogo" in r for r in p.verbale.task)
    with pytest.raises(revisione.CorrezioneErrore):
        revisione.correggi(p, {"azione": "decidi", "id": "A1", "decisione": "boh"})


def test_presenza(proposta):
    from agenti import revisione
    p = revisione.correggi(proposta, {"azione": "presenza", "persona_id": "P04", "presente": True})
    assert "P04" in p.presenti and "Elena Rinaldi" in p.verbale.partecipanti
    p = revisione.correggi(p, {"azione": "presenza", "persona_id": "P02", "presente": False})
    assert "P02" not in p.presenti
    p = revisione.correggi(p, {"azione": "presenza", "persona_id": "P04", "presente": True})
    assert p.presenti.count("P04") == 1


def test_togli_e_rimetti_email(proposta):
    from agenti import revisione
    chiave = revisione.chiave_email("T001", ["a.rossi@cliente-alfa.it"])
    p = revisione.correggi(proposta, {"azione": "togli_email", "chiave": chiave})
    assert chiave in p.email_tolte
    p = revisione.correggi(p, {"azione": "togli_email", "chiave": chiave})
    assert p.email_tolte.count(chiave) == 1
    p = revisione.correggi(p, {"azione": "rimetti_email", "chiave": chiave})
    assert chiave not in p.email_tolte
    with pytest.raises(revisione.CorrezioneErrore):
        revisione.correggi(p, {"azione": "togli_email", "chiave": ""})


def test_buchi(proposta):
    from agenti import revisione
    buchi = revisione.buchi(proposta)
    assert {"id": "T002", "campo": "assegnatario_id", "domanda": "Chi?",
            "titolo": "Prenotare hotel"} in buchi
    assert {"id": "T002", "campo": "scadenza", "domanda": "Quale giorno?",
            "titolo": "Prenotare hotel"} in buchi
    assert not any(b["id"] == "T001" for b in buchi)


def test_sintesi_superata_dopo_correzione(proposta, modello_finto):
    from agenti import revisione
    finto = modello_finto({"sintesi": "Gli inviti ai clienti partono. Il semaforo è rosso."})
    p = revisione.riscrivi_sintesi(proposta, chiedi=finto)
    assert len(finto.richieste) == 1
    assert p.verbale.sintesi == "Gli inviti ai clienti partono."
    frasi = [a for a in p.modifiche.accantonati if a.tipo == "frase"]
    assert len(frasi) == 1 and "semaforo" in frasi[0].titolo.lower() and frasi[0].motivo
    assert revisione.sintesi_superata(p) is False
    p = revisione.correggi(p, {"azione": "togli_task", "id": "T002"})
    assert revisione.sintesi_superata(p) is True
    assert any("Riscrivi la sintesi" in d for d in p.da_verificare)
    assert p.verbale.sintesi == "Gli inviti ai clienti partono."   # la sintesi resta


def test_riscrivi_sintesi_errore_modello_senza_crash(proposta, modello_finto):
    from agenti import revisione
    finto = modello_finto(llm.LLMErrore("Il modello non risponde."))
    p = revisione.riscrivi_sintesi(proposta, chiedi=finto)
    assert p.verbale.sintesi == proposta.verbale.sintesi
    assert any("Il modello non risponde." in d for d in p.da_verificare)
