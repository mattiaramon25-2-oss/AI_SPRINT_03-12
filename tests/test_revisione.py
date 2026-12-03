"""Passo ②: correzioni una alla volta, ricalcolo del semaforo e del verbale, buchi, sintesi."""
from __future__ import annotations

import re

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


# ── correzioni dopo la verifica ────────────────────────────────────────
def _con_voci_tenute(dati):
    """T001 salvato; voce A1 = compito doppio senza responsabile (riga con id vuoto), critico;
    voce A2 = rischio alto. Tutte e due tenute con «Aggiungi lo stesso»."""
    from agenti import revisione
    archivio.salva_task([Task(id="T010", titolo="Catalogo nuovo", assegnatario_id="P05",
                              scadenza="2026-12-12")])
    a1 = Accantonato(id="A1", tipo="task", titolo="Gestire catalogo", motivo="doppione",
                     compito_esistente="T010",
                     riga=Task(id="", titolo="Gestire catalogo", critico=True).model_dump())
    a2 = Accantonato(id="A2", tipo="rischio", titolo="Hotel pieno", motivo="già superato",
                     riga=Rischio(id="", descrizione="Hotel pieno", impatto="alto").model_dump())
    p = revisione.ricalcola(proposta_base(accantonati=[a1, a2]))
    p = revisione.correggi(p, {"azione": "decidi", "id": "A1", "decisione": "tieni"})
    p = revisione.correggi(p, {"azione": "decidi", "id": "A2", "decisione": "tieni"})
    return p


def test_voce_tenuta_ha_un_id_stabile_e_si_corregge(dati):
    from agenti import revisione
    p = _con_voci_tenute(dati)
    tid = p.modifiche.accantonati[0].riga["id"]
    rid = p.modifiche.accantonati[1].riga["id"]
    assert tid and tid not in {"T001", "T002", "T010"}
    assert rid and rid != "R001"
    buchi = revisione.buchi(p)
    assert {"id": tid, "campo": "assegnatario_id", "domanda": "Chi?", "titolo": "Gestire catalogo"} in buchi
    # un compito aggiunto a mano non prende l'id della voce tenuta
    p = revisione.correggi(p, {"azione": "aggiungi_task", "titolo": "Stampare badge"})
    assert p.modifiche.task_nuovi[-1].id != tid
    assert p.modifiche.accantonati[0].riga["id"] == tid
    assert any(b["id"] == tid and b["titolo"] == "Gestire catalogo" for b in revisione.buchi(p))
    # le caselle di «Da chiarire» si riempiono
    p = revisione.correggi(p, {"azione": "modifica_task", "id": tid, "campo": "assegnatario_id",
                               "valore": "P03"})
    p = revisione.correggi(p, {"azione": "scadenza", "id": tid, "valore": "2026-12-15"})
    assert not any(b["id"] == tid for b in revisione.buchi(p))
    riga = p.modifiche.accantonati[0].riga
    assert (riga["assegnatario_id"], riga["scadenza"], riga["da_confermare"]) == ("P03", "2026-12-15", True)
    assert any("Marco Bianchi: Gestire catalogo" in r for r in p.verbale.task)
    p = revisione.correggi(p, {"azione": "riassegna", "id": tid, "persona_id": "P02"})
    assert p.modifiche.accantonati[0].riga["assegnatario_id"] == "P02"
    p = revisione.correggi(p, {"azione": "modifica_task", "id": tid, "campo": "titolo",
                               "valore": "Gestire il catalogo"})
    assert p.modifiche.accantonati[0].riga["titolo"] == "Gestire il catalogo"


def test_rischio_tenuto_si_corregge_e_si_toglie(dati):
    from agenti import revisione
    p = _con_voci_tenute(dati)
    tid = p.modifiche.accantonati[0].riga["id"]
    rid = p.modifiche.accantonati[1].riga["id"]
    assert any("Hotel pieno" in m for m in p.semaforo.motivi)
    p = revisione.correggi(p, {"azione": "modifica_task", "id": tid, "campo": "assegnatario_id",
                               "valore": "P03"})
    p = revisione.correggi(p, {"azione": "azione_rischio", "id": rid, "task_id": tid})
    assert p.modifiche.accantonati[1].riga["azione_id"] == tid
    assert not any("senza un'azione" in m and "Hotel pieno" in m for m in p.semaforo.motivi)
    p = revisione.correggi(p, {"azione": "togli_rischio", "id": rid})
    assert p.modifiche.accantonati[1].decisione == "togli"
    assert not any("Hotel pieno" in m for m in p.semaforo.motivi)


def test_togli_task_di_una_voce_tenuta(dati):
    from agenti import revisione
    p = _con_voci_tenute(dati)
    tid = p.modifiche.accantonati[0].riga["id"]
    rid = p.modifiche.accantonati[1].riga["id"]
    p = revisione.correggi(p, {"azione": "azione_rischio", "id": rid, "task_id": tid})
    p = revisione.correggi(p, {"azione": "togli_task", "id": tid})
    assert p.modifiche.accantonati[0].decisione == "togli"
    assert p.modifiche.accantonati[1].riga["azione_id"] == ""
    assert not any(b["id"] == tid for b in revisione.buchi(p))


SEI_FRASI = ("Gli inviti ai clienti partono. L'evento è in linea con i tempi. "
             "Lo stato complessivo è buono. Lo stand grande è confermato. "
             "Resta da prenotare l'hotel. Il gruppo lavora bene.")


def test_riscrivi_sintesi_stesse_regole_della_pipeline(proposta, modello_finto):
    from agenti import revisione
    p = revisione.riscrivi_sintesi(proposta, chiedi=modello_finto({"sintesi": SEI_FRASI}))
    assert p.verbale.sintesi == ("Gli inviti ai clienti partono. Lo stand grande è confermato. "
                                 "Resta da prenotare l'hotel.")
    frasi = [a for a in p.modifiche.accantonati if a.tipo == "frase"]
    assert [a.titolo for a in frasi] == ["L'evento è in linea con i tempi.",
                                         "Lo stato complessivo è buono.", "Il gruppo lavora bene."]
    assert all(a.motivo and a.riga["frase"] == a.titolo for a in frasi)
    assert sum(d.startswith("Frase della sintesi messa da parte:") for d in p.da_verificare) == 3


def test_riscrivi_sintesi_non_riusa_gli_id_e_tiene_le_frasi_tenute(proposta, modello_finto):
    from agenti import revisione
    p = revisione.riscrivi_sintesi(proposta, chiedi=modello_finto(
        {"sintesi": "Gli inviti partono. Il semaforo e rosso."}))
    assert [(a.id, a.titolo) for a in p.modifiche.accantonati] == [("A1", "Il semaforo e rosso.")]
    # una seconda riscrittura partendo dalla stessa proposta: la frase nuova non prende A1
    q = revisione.riscrivi_sintesi(p, chiedi=modello_finto(
        {"sintesi": "Gli inviti partono. Marco Bianchi chiude tutto il 25 dicembre 2026."}))
    voci = [(a.id, a.titolo) for a in q.modifiche.accantonati]
    assert voci == [("A2", "Marco Bianchi chiude tutto il 25 dicembre 2026.")]
    with pytest.raises(revisione.CorrezioneErrore):
        revisione.correggi(q, {"azione": "decidi", "id": "A1", "decisione": "tieni"})
    # una frase già tenuta da una persona non sparisce con la riscrittura
    t = revisione.correggi(p, {"azione": "decidi", "id": "A1", "decisione": "tieni"})
    r = revisione.riscrivi_sintesi(t, chiedi=modello_finto({"sintesi": "Gli inviti partono."}))
    assert [(a.id, a.decisione) for a in r.modifiche.accantonati] == [("A1", "tieni")]
    assert revisione.sintesi_finale(r) == "Gli inviti partono. Il semaforo e rosso."


def test_riscrivi_sintesi_aggiorna_da_controllare(proposta, modello_finto):
    from agenti import revisione
    errore = llm.LLMErrore("Il modello non risponde.")
    p = proposta
    for _ in range(3):
        p = revisione.riscrivi_sintesi(p, chiedi=modello_finto(errore))
    assert sum("Sintesi non riscritta" in d for d in p.da_verificare) == 1
    p = revisione.riscrivi_sintesi(p, chiedi=modello_finto({"sintesi": "Gli inviti partono. L'evento e pronto."}))
    p = revisione.riscrivi_sintesi(p, chiedi=modello_finto({"sintesi": "Gli inviti partono. Il semaforo e rosso."}))
    assert not any("Sintesi non riscritta" in d for d in p.da_verificare)
    assert not any("L'evento e pronto" in d for d in p.da_verificare)
    assert any("Il semaforo e rosso." in d for d in p.da_verificare)


# ── destinatari di una bozza (azione "destinatari_email") ──────────────
CODICI_INTERNI = re.compile(r"\b[PTRACF]\d{2,3}\b")


def _chiave_bozza(p: Proposta, rif_id: str = "T001") -> str:
    from agenti import revisione
    b = next(b for b in p.bozze if b.rif_id == rif_id)
    return revisione.chiave_email(b.rif_id, b.destinatari, b.tipo)


def _destinatari(p: Proposta, chiave: str, destinatari) -> Proposta:
    from agenti import revisione
    return revisione.correggi(p, {"azione": "destinatari_email", "chiave": chiave,
                                  "destinatari": destinatari})


def test_indirizzi_ammessi_con_nomi_leggibili(dati):
    from agenti import revisione
    voci = revisione.indirizzi()
    assert {"email": "giulia.ferri@esempio.it", "nome": "Giulia Ferri", "tipo": "persona"} in voci
    assert {"email": "a.rossi@cliente-alfa.it", "nome": "Anna Rossi (Alfa Srl)", "tipo": "cliente"} in voci
    assert {"email": "campionaria@esempio.it", "nome": "Campionaria Srl", "tipo": "fornitore"} in voci
    assert len(voci) == 5 + 4 + 1
    assert all(set(v) == {"email", "nome", "tipo"} for v in voci)
    assert not any(CODICI_INTERNI.search(v["nome"]) for v in voci)


def test_destinatari_email_cambia_i_destinatari_e_la_chiave(proposta):
    from agenti import revisione
    vecchia = _chiave_bozza(proposta)
    p = _destinatari(proposta, vecchia, ["S.Neri@gamma.com", "a.rossi@cliente-alfa.it", " a.rossi@cliente-alfa.it",
                                         "marco.bianchi@esempio.it", "campionaria@esempio.it"])
    b = p.bozze[0]
    assert b.destinatari == ["s.neri@gamma.com", "a.rossi@cliente-alfa.it", "marco.bianchi@esempio.it",
                             "campionaria@esempio.it"]
    assert b.destinatari_scelti is True
    nuova = revisione.chiave_email(b.rif_id, b.destinatari, b.tipo)
    assert nuova != vecchia
    assert proposta.bozze[0].destinatari == CLIENTI_EMAIL          # l'originale non cambia
    # lista vuota ammessa: l'email resta, senza destinatari (non partirà)
    q = _destinatari(p, nuova, [])
    assert q.bozze[0].destinatari == [] and q.bozze[0].destinatari_scelti is True
    # la chiave di prima non c'è più
    with pytest.raises(revisione.CorrezioneErrore):
        _destinatari(p, vecchia, [])


def test_destinatari_email_indirizzo_sconosciuto_rifiutato(proposta):
    from agenti import revisione
    chiave = _chiave_bozza(proposta)
    with pytest.raises(revisione.CorrezioneErrore) as e:
        _destinatari(proposta, chiave, ["a.rossi@cliente-alfa.it", "chiunque@altrove.it"])
    messaggio = str(e.value)
    assert "chiunque@altrove.it" in messaggio and "rubrica" in messaggio and "fornitori" in messaggio
    assert not CODICI_INTERNI.search(messaggio)
    for storto in ("a.rossi@cliente-alfa.it", None, [1], {"a": 1}):
        with pytest.raises(revisione.CorrezioneErrore):
            _destinatari(proposta, chiave, storto)
    with pytest.raises(revisione.CorrezioneErrore):
        _destinatari(proposta, "", ["a.rossi@cliente-alfa.it"])


def test_destinatari_email_tolta_resta_tolta_con_la_chiave_nuova(proposta):
    from agenti import revisione
    vecchia = _chiave_bozza(proposta)
    p = revisione.correggi(proposta, {"azione": "togli_email", "chiave": vecchia})
    p = _destinatari(p, vecchia, ["a.rossi@cliente-alfa.it"])
    nuova = revisione.chiave_email("T001", ["a.rossi@cliente-alfa.it"], "task")
    assert p.email_tolte == [nuova]
    # anche con la chiave scritta nel formato di prima (senza tipo)
    senza_tipo = revisione.chiave_email("T001", CLIENTI_EMAIL)
    q = revisione.correggi(proposta, {"azione": "togli_email", "chiave": senza_tipo})
    q = _destinatari(q, senza_tipo, ["a.rossi@cliente-alfa.it"])
    assert q.email_tolte == [nuova]
    # un'email non tolta resta non tolta
    r = _destinatari(proposta, vecchia, ["a.rossi@cliente-alfa.it"])
    assert r.email_tolte == []


def test_destinatari_email_solo_per_compiti_e_inviti(proposta):
    from agenti import revisione
    p = proposta.model_copy(deep=True)
    p.bozze.append(BozzaEmail(rif_id="R001", tipo="sollecito", destinatari=["campionaria@esempio.it"],
                              oggetto="Sollecito", corpo="Buongiorno.", mittente="marco.bianchi@esempio.it"))
    p.bozze.append(BozzaEmail(rif_id="T002", tipo="invito", destinatari=["a.rossi@cliente-alfa.it"],
                              oggetto="Invito", corpo="Gentile Anna Rossi."))
    sollecito = revisione.chiave_email("R001", ["campionaria@esempio.it"], "sollecito")
    stato = revisione.chiave_email("r8", ["elena.rinaldi@esempio.it"], "stato")
    verbale = revisione.chiave_email("r8", ["stefano.greco@esempio.it"], "verbale")
    for chiave in (sollecito, stato, verbale):
        with pytest.raises(revisione.CorrezioneErrore) as e:
            _destinatari(p, chiave, ["elena.rinaldi@esempio.it"])
        assert "compiti" in str(e.value) and not CODICI_INTERNI.search(str(e.value))
    invito = revisione.chiave_email("T002", ["a.rossi@cliente-alfa.it"], "invito")
    q = _destinatari(p, invito, ["m.verdi@beta-spa.it"])
    assert q.bozze[-1].destinatari == ["m.verdi@beta-spa.it"] and q.bozze[-1].tipo == "invito"
