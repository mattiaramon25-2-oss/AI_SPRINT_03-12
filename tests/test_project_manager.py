"""Project Manager: task nuovi, doppioni, aggiornamenti, rischi risolti, voci messe da parte.

Date fisse (tests/conftest.py), modello sempre finto (conftest vieta il cloud e usa cartelle
temporanee). I titoli qui sotto sono solo DATI di prova.
"""
from __future__ import annotations

from agenti import llm
from agenti.project_manager import applica_modifiche, proponi
from agenti.stato import (NON_IDENTIFICATO, Accantonato, AggiornamentiPM, AggiornamentoTask,
                          Analisi, Modifiche, Persona, Rischio, RischioEstratto, RischioRisolto,
                          Segmento, Task, TaskEstratto, Trascrizione)
from tests.conftest import DATA_RIUNIONE, DATA_RIUNIONE_9, ModelloFinto

RUBRICA = [
    Persona(id="P01", nome="Luca", cognome="Moretti", ruolo="Project manager"),
    Persona(id="P02", nome="Giulia", cognome="Ferri", ruolo="Marketing"),
    Persona(id="P03", nome="Marco", cognome="Bianchi", ruolo="Logistica"),
    Persona(id="P04", nome="Elena", cognome="Rinaldi", ruolo="Direzione"),
    Persona(id="P05", nome="Stefano", cognome="Greco", ruolo="Vendite"),
]
VUOTO = {"aggiornamenti": [], "rischi_risolti": []}


def trascr(*frasi: str) -> Trascrizione:
    segmenti = [Segmento(n=i + 1, inizio=i * 5.0, fine=i * 5.0 + 5, testo=f)
                for i, f in enumerate(frasi)]
    return Trascrizione(segmenti=segmenti, testo_completo=" ".join(frasi),
                        durata_s=len(frasi) * 5.0)


def te(titolo, chi=NON_IDENTIFICATO, citazione="", **altro) -> TaskEstratto:
    return TaskEstratto(titolo=titolo, assegnatario_id=chi, citazione=citazione, **altro)


def task(id, titolo, chi=NON_IDENTIFICATO, **altro) -> Task:
    return Task(id=id, titolo=titolo, assegnatario_id=chi, riunione_origine="R1", **altro)


def rischio(id, descrizione, **altro) -> Rischio:
    return Rischio(id=id, descrizione=descrizione, impatto="alto", riunione_origine="R1", **altro)


def assert_senza_codici(testi):
    """Messaggi per le persone: mai codici interni come T001, R002, P03, A1."""
    import re
    for testo in testi:
        assert not re.search(r"\b[TRPA]\d+\b", testo), testo


def nessun_modello():
    """Finto senza risposte: se viene chiamato il test fallisce."""
    return ModelloFinto()


# ── task nuovi ──────────────────────────────────────────────────────────
def test_id_progressivi_dopo_gli_esistenti(modello_finto):
    esistenti = [task("T001", "Prenotare hotel", "P01"),
                 task("T002", "Ordinare badge", "P03", stato="completato")]
    analisi = Analisi(task=[te("Preparare la presentazione", "P02", critico=True),
                            te("Chiamare il trasportatore", "P03", scadenza="2026-12-09")])
    finto = modello_finto(VUOTO)
    mod, _, avvisi = proponi(analisi, trascr("bla"), esistenti, [], RUBRICA,
                             DATA_RIUNIONE, "R2", chiedi=finto)
    assert [t.id for t in mod.task_nuovi] == ["T003", "T004"]
    for t in mod.task_nuovi:
        assert t.stato == "aperto"
        assert t.da_confermare is False
        assert t.riunione_origine == "R2"
        assert t.aggiornato_il == DATA_RIUNIONE
    assert mod.task_nuovi[0].critico is True
    assert mod.task_nuovi[1].critico is False
    assert mod.task_nuovi[1].scadenza == "2026-12-09"
    assert avvisi == []


def test_nessuna_chiamata_al_modello_senza_task_o_rischi_aperti():
    finto = nessun_modello()
    esistenti = [task("T001", "Ordinare badge", "P03", stato="completato")]
    rischi = [rischio("R001", "Ritardo badge", stato="risolto")]
    analisi = Analisi(task=[te("Preparare la presentazione", "P02")])
    mod, _, _ = proponi(analisi, trascr("bla"), esistenti, rischi, RUBRICA,
                        DATA_RIUNIONE, "R2", chiedi=finto)
    assert finto.richieste == []
    assert [t.id for t in mod.task_nuovi] == ["T002"]

    mod, _, _ = proponi(analisi, trascr("bla"), [], [], RUBRICA, DATA_RIUNIONE, "R1",
                        chiedi=finto)
    assert finto.richieste == []
    assert [t.id for t in mod.task_nuovi] == ["T001"]


def test_doppione_della_stessa_persona_va_tra_i_citati(modello_finto):
    esistenti = [task("T001", "Preparare il listino prezzi", "P05")]
    analisi = Analisi(task=[te("Preparare listino prezzi", "P05")])
    mod, _, _ = proponi(analisi, trascr("bla"), esistenti, [], RUBRICA, DATA_RIUNIONE, "R2",
                        chiedi=modello_finto(VUOTO))
    assert mod.task_nuovi == []
    assert mod.task_citati == ["T001"]
    assert mod.confermati == []  # non era da confermare


def test_titolo_simile_di_altra_persona_resta_nuovo(modello_finto):
    esistenti = [task("T001", "Preparare il listino prezzi", "P05")]
    analisi = Analisi(task=[te("Preparare listino prezzi", "P02")])
    mod, _, _ = proponi(analisi, trascr("bla"), esistenti, [], RUBRICA, DATA_RIUNIONE, "R2",
                        chiedi=modello_finto(VUOTO))
    assert [t.titolo for t in mod.task_nuovi] == ["Preparare listino prezzi"]
    assert mod.task_citati == []


# ── chiamata al modello: aggiornamenti e rischi risolti ─────────────────
def test_aggiornamenti_e_rischi_risolti_con_modello_finto(modello_finto):
    esistenti = [task("T001", "Spedire gli inviti", "P02"),
                 task("T002", "Prenotare il furgone", "P03")]
    rischi = [rischio("R001", "Ritardo dei campioni dal fornitore"),
              rischio("R002", "Stand troppo piccolo")]
    t = trascr("Gli inviti sono partiti tutti ieri.",
               "Il problema dei campioni è superato, sono arrivati stamattina.",
               "Per lo stand ne parliamo la prossima volta.")
    finto = modello_finto({
        "aggiornamenti": [
            {"id": "T001", "stato": "completato", "citazione": "Gli inviti sono partiti tutti ieri"},
            {"id": "T099", "stato": "completato", "citazione": "Gli inviti sono partiti tutti ieri"},
            {"id": "T002", "stato": "bloccato", "citazione": "frase che nessuno ha detto"},
        ],
        "rischi_risolti": [
            {"id": "R001", "citazione": "Il problema dei campioni è superato"},
            {"id": "R002", "citazione": "Per lo stand ne parliamo la prossima volta"},
            {"id": "R777", "citazione": "Il problema dei campioni è superato"},
        ],
    })
    # il compito estratto dalla stessa frase dell'aggiornamento non è nuovo
    analisi = Analisi(task=[te("Inviti spediti", "P02",
                               citazione="Gli inviti sono partiti tutti ieri.")])
    mod, _, avvisi = proponi(analisi, t, esistenti, rischi, RUBRICA, DATA_RIUNIONE, "R2",
                             chiedi=finto)
    assert [(a.id, a.stato) for a in mod.aggiornamenti] == [("T001", "completato")]
    assert [r.id for r in mod.rischi_risolti] == ["R001"]  # R002 senza parole di chiusura
    assert mod.task_nuovi == []
    assert avvisi  # spiega che cosa è stato ignorato
    assert_senza_codici(avvisi)
    assert any("Prenotare il furgone" in a for a in avvisi)   # citazione assente: col titolo
    assert any("Stand troppo piccolo" in a for a in avvisi)   # rischio che resta aperto
    # la richiesta al modello: schema giusto, id aperti, data per esteso
    sistema, utente, schema = finto.richieste[0]
    assert schema is AggiornamentiPM
    assert "T001" in utente and "R001" in utente
    assert "3 dicembre 2026" in utente
    assert sistema.strip()


def test_aggiornamento_ripetuto_vale_l_ultimo(modello_finto):
    esistenti = [task("T001", "Spedire gli inviti", "P02")]
    t = trascr("Sto ancora spedendo gli inviti.", "Gli inviti sono pronti.")
    finto = modello_finto({"aggiornamenti": [
        {"id": "T001", "stato": "in_corso", "citazione": "Sto ancora spedendo gli inviti"},
        {"id": "T001", "stato": "completato", "citazione": "Gli inviti sono pronti"},
    ], "rischi_risolti": []})
    mod, _, _ = proponi(Analisi(), t, esistenti, [], RUBRICA, DATA_RIUNIONE, "R2", chiedi=finto)
    assert [(a.id, a.stato) for a in mod.aggiornamenti] == [("T001", "completato")]


def test_rischio_non_chiuso_se_la_frase_dice_non(modello_finto):
    rischi = [rischio("R001", "Ritardo dei campioni")]
    t = trascr("I campioni non sono ancora arrivati.")
    finto = modello_finto({"aggiornamenti": [], "rischi_risolti": [
        {"id": "R001", "citazione": "I campioni non sono ancora arrivati"}]})
    mod, _, avvisi = proponi(Analisi(), t, [], rischi, RUBRICA, DATA_RIUNIONE, "R2",
                             chiedi=finto)
    assert mod.rischi_risolti == []
    assert avvisi


def test_errore_del_modello_nessun_aggiornamento_e_avviso(modello_finto):
    esistenti = [task("T001", "Spedire gli inviti", "P02")]
    finto = modello_finto(llm.LLMErrore("Il modello non ha risposto in tempo: riprova."))
    analisi = Analisi(task=[te("Preparare la presentazione", "P02")])
    mod, _, avvisi = proponi(analisi, trascr("bla"), esistenti, [], RUBRICA, DATA_RIUNIONE,
                             "R2", chiedi=finto)
    assert mod.aggiornamenti == [] and mod.rischi_risolti == []
    assert [t.id for t in mod.task_nuovi] == ["T002"]
    assert any("non ha risposto in tempo" in a for a in avvisi)


def test_scadenza_proposta_non_valida_o_passata_si_ignora(modello_finto):
    esistenti = [task("T001", "Spedire gli inviti", "P02", scadenza="2026-12-05"),
                 task("T002", "Prenotare il furgone", "P03")]
    t = trascr("Gli inviti li spedisco entro mercoledì.", "Il furgone lo prenoto domani.")
    finto = modello_finto({"aggiornamenti": [
        {"id": "T001", "stato": "in_corso", "scadenza": "2026-11-30",
         "citazione": "Gli inviti li spedisco entro mercoledì"},
        {"id": "T002", "stato": "in_corso", "scadenza": "domani",
         "citazione": "Il furgone lo prenoto domani"},
    ], "rischi_risolti": []})
    mod, _, _ = proponi(Analisi(), t, esistenti, [], RUBRICA, DATA_RIUNIONE, "R2", chiedi=finto)
    assert [a.scadenza for a in mod.aggiornamenti] == [None, None]


# ── critico e azione proposta ──────────────────────────────────────────
def test_azione_proposta_del_rischio_nuovo(modello_finto):
    analisi = Analisi(
        task=[te("Prenotare il furgone per la fiera", "P03", critico=True),
              te("Chiamare la tipografia", "P02")],
        rischi=[RischioEstratto(descrizione="Ritardo della tipografia per la fiera",
                                impatto="alto", citazione="la tipografia è in ritardo")])
    mod, _, _ = proponi(analisi, trascr("la tipografia è in ritardo"), [], [], RUBRICA,
                        DATA_RIUNIONE, "R1", chiedi=nessun_modello())
    assert [t.id for t in mod.task_nuovi] == ["T001", "T002"]
    assert mod.task_nuovi[0].critico is True
    assert len(mod.rischi_nuovi) == 1
    r = mod.rischi_nuovi[0]
    assert r.id == "R001" and r.stato == "aperto" and r.impatto == "alto"
    assert r.azione_id == "T002"  # "fiera" e "della" sono parole vuote


def test_rischio_senza_parole_in_comune_non_ha_azione(modello_finto):
    analisi = Analisi(task=[te("Prenotare il furgone", "P03")],
                      rischi=[RischioEstratto(descrizione="Maltempo a Milano", impatto="basso")])
    mod, _, _ = proponi(analisi, trascr("bla"), [], [rischio("R001", "Altro", stato="risolto")],
                        RUBRICA, DATA_RIUNIONE, "R1", chiedi=nessun_modello())
    assert mod.rischi_nuovi[0].id == "R002"
    assert mod.rischi_nuovi[0].azione_id == ""


# ── da confermare ──────────────────────────────────────────────────────
def test_confermato_alla_riunione_dopo(modello_finto):
    esistenti = [task("T001", "Sentire la tipografia", "P05", da_confermare=True)]
    analisi = Analisi(task=[te("Sentire tipografia", "P05")])
    mod, _, _ = proponi(analisi, trascr("bla"), esistenti, [], RUBRICA, DATA_RIUNIONE_9, "R9",
                        chiedi=modello_finto(VUOTO))
    assert mod.task_nuovi == []
    assert mod.task_citati == ["T001"]
    assert mod.confermati == ["T001"]
    nuovi_task, _ = applica_modifiche(esistenti, [], mod, DATA_RIUNIONE_9)
    assert nuovi_task[0].da_confermare is False
    assert nuovi_task[0].aggiornato_il == DATA_RIUNIONE_9
    assert esistenti[0].da_confermare is True  # funzione pura: l'originale non cambia


def test_non_confermato_se_lo_prende_un_altra_persona(modello_finto):
    esistenti = [task("T001", "Sentire la tipografia", "P05", da_confermare=True)]
    analisi = Analisi(task=[te("Sentire tipografia", "P03")])
    mod, _, _ = proponi(analisi, trascr("bla"), esistenti, [], RUBRICA, DATA_RIUNIONE_9, "R9",
                        chiedi=modello_finto(VUOTO))
    assert mod.confermati == []
    assert "T001" not in mod.task_citati


def test_riassegnazione_di_task_esistente():
    esistenti = [task("T001", "Sentire la tipografia", "P05")]
    mod = Modifiche(riassegnati={"T001": "P03"})
    nuovi, _ = applica_modifiche(esistenti, [], mod, DATA_RIUNIONE)
    assert nuovi[0].assegnatario_id == "P03"
    assert nuovi[0].da_confermare is True
    assert nuovi[0].aggiornato_il == DATA_RIUNIONE
    assert esistenti[0].assegnatario_id == "P05"


# ── voci messe da parte ─────────────────────────────────────────────────
def test_compito_doppio_messo_da_parte(modello_finto):
    esistenti = [task("T001", "Catalogo nuovo", "P05")]
    analisi = Analisi(task=[te("Gestire catalogo"),                 # doppione senza impegno
                            te("Stampare catalogo"),                # lavoro diverso: resta
                            te("Verificare il catalogo"),           # altro doppione
                            te("Gestire catalogo", "P02")])         # preso a voce: resta
    mod, analisi_out, _ = proponi(analisi, trascr("bla"), esistenti, [], RUBRICA,
                                  DATA_RIUNIONE, "R2", chiedi=modello_finto(VUOTO))
    assert [t.titolo for t in mod.task_nuovi] == ["Stampare catalogo", "Gestire catalogo"]
    assert [t.id for t in mod.task_nuovi] == ["T002", "T003"]
    assert [a.id for a in mod.accantonati] == ["A1", "A2"]
    a = mod.accantonati[0]
    assert a.tipo == "task"
    assert a.titolo == "Gestire catalogo"
    assert a.compito_esistente == "T001"
    assert a.decisione == ""
    assert "Catalogo nuovo" in a.motivo        # il titolo, mai il codice interno
    assert "T001" not in a.motivo
    assert a.riga["titolo"] == "Gestire catalogo"
    assert a.riga["stato"] == "aperto"
    # i rischi restano, i task non spariscono dall'analisi
    assert len(analisi_out.task) == 4


def test_rischio_gia_risolto_con_superato(modello_finto):
    rischi = [rischio("R001", "Ritardo dei campioni")]
    frase = "Per i campioni il problema è superato."
    finto = modello_finto({"aggiornamenti": [], "rischi_risolti": [
        {"id": "R001", "citazione": "Per i campioni il problema è superato"}]})
    analisi = Analisi(rischi=[RischioEstratto(descrizione="Problema con i campioni del fornitore",
                                              impatto="medio", citazione=frase)])
    mod, analisi_out, _ = proponi(analisi, trascr(frase), [], rischi, RUBRICA, DATA_RIUNIONE,
                                  "R2", chiedi=finto)
    assert [r.id for r in mod.rischi_risolti] == ["R001"]
    assert mod.rischi_nuovi == []
    assert len(mod.accantonati) == 1
    a = mod.accantonati[0]
    assert a.id == "A1" and a.tipo == "rischio" and a.compito_esistente == "R001"
    assert a.riga["descrizione"] == "Problema con i campioni del fornitore"
    assert analisi_out.rischi == []
    assert len(analisi.rischi) == 1  # l'analisi passata non cambia


def test_rischio_gia_risolto_senza_superato(modello_finto):
    rischi = [rischio("R001", "Campioni in ritardo dal fornitore")]
    frase = "Ho trovato un nuovo fornitore per i campioni."
    finto = modello_finto({"aggiornamenti": [], "rischi_risolti": [
        {"id": "R001", "citazione": "Ho trovato un nuovo fornitore per i campioni"}]})
    analisi = Analisi(rischi=[
        RischioEstratto(descrizione="Campioni dal fornitore", impatto="alto", citazione=frase),
        RischioEstratto(descrizione="Costi maggiori del nuovo fornitore", impatto="medio",
                        citazione=frase)])
    mod, analisi_out, _ = proponi(analisi, trascr(frase), [], rischi, RUBRICA, DATA_RIUNIONE,
                                  "R2", chiedi=finto)
    assert [a.titolo for a in mod.accantonati] == ["Campioni dal fornitore"]
    assert [r.descrizione for r in mod.rischi_nuovi] == ["Costi maggiori del nuovo fornitore"]
    assert mod.rischi_nuovi[0].id == "R002"
    assert [r.descrizione for r in analisi_out.rischi] == ["Costi maggiori del nuovo fornitore"]


# ── applica_modifiche ───────────────────────────────────────────────────
def test_applica_aggiornamenti_scadenze_e_rischi():
    esistenti = [task("T001", "Spedire inviti", "P02", scadenza="2026-12-05"),
                 task("T002", "Prenotare furgone", "P03", scadenza="2026-12-05"),
                 task("T003", "Ordinare badge", "P03", scadenza="2026-12-05"),
                 task("T004", "Stampare volantini", "P02", scadenza="2026-12-05")]
    rischi = [rischio("R001", "Ritardo campioni")]
    mod = Modifiche(
        aggiornamenti=[
            AggiornamentoTask(id="T001", stato="in_corso", scadenza="2026-12-10"),
            AggiornamentoTask(id="T002", stato="in_corso", scadenza="2026-12-01"),  # passata
            AggiornamentoTask(id="T003", stato="completato", scadenza="2026-12-20"),
            AggiornamentoTask(id="T004", stato="bloccato", scadenza="venerdì"),
            AggiornamentoTask(id="T999", stato="completato"),
        ],
        rischi_risolti=[RischioRisolto(id="R001", citazione="superato")],
        task_nuovi=[task("T005", "Preparare la presentazione", "P02")],
        rischi_nuovi=[rischio("R002", "Maltempo")],
        scadenze={"T004": "2026-12-15"},
    )
    nuovi_t, nuovi_r = applica_modifiche(esistenti, rischi, mod, DATA_RIUNIONE, approvato_da="P01")
    per_id = {t.id: t for t in nuovi_t}
    assert (per_id["T001"].stato, per_id["T001"].scadenza) == ("in_corso", "2026-12-10")
    assert (per_id["T002"].stato, per_id["T002"].scadenza) == ("in_corso", "2026-12-05")
    assert (per_id["T003"].stato, per_id["T003"].scadenza) == ("completato", "2026-12-05")
    assert (per_id["T004"].stato, per_id["T004"].scadenza) == ("bloccato", "2026-12-15")
    assert per_id["T001"].aggiornato_il == DATA_RIUNIONE
    assert per_id["T005"].approvato_da == "P01"
    assert [t.id for t in nuovi_t] == ["T001", "T002", "T003", "T004", "T005"]
    assert [(r.id, r.stato) for r in nuovi_r] == [("R001", "risolto"), ("R002", "aperto")]
    assert nuovi_r[0].aggiornato_il == DATA_RIUNIONE
    assert esistenti[0].stato == "aperto" and rischi[0].stato == "aperto"


def test_applica_accantonati_solo_se_tenuti():
    riga_t = task("T002", "Gestire catalogo").model_dump()
    riga_r = rischio("R002", "Campioni dal fornitore").model_dump()
    mod = Modifiche(accantonati=[
        Accantonato(id="A1", tipo="task", titolo="Gestire catalogo", motivo="doppione",
                    compito_esistente="T001", riga=riga_t, decisione="tieni"),
        Accantonato(id="A2", tipo="task", titolo="Altro", motivo="doppione",
                    riga=task("T003", "Altro").model_dump(), decisione="togli"),
        Accantonato(id="A3", tipo="task", titolo="Ancora", motivo="doppione",
                    riga=task("T004", "Ancora").model_dump(), decisione=""),
        Accantonato(id="A4", tipo="rischio", titolo="Campioni dal fornitore", motivo="risolto",
                    compito_esistente="R001", riga=riga_r, decisione="tieni"),
    ])
    nuovi_t, nuovi_r = applica_modifiche([task("T001", "Catalogo nuovo", "P05")],
                                         [rischio("R001", "Campioni", stato="risolto")],
                                         mod, DATA_RIUNIONE)
    assert [t.titolo for t in nuovi_t] == ["Catalogo nuovo", "Gestire catalogo"]
    assert [r.descrizione for r in nuovi_r] == ["Campioni", "Campioni dal fornitore"]


def test_applica_riga_tenuta_con_id_gia_usato_prende_un_id_nuovo():
    mod = Modifiche(
        task_nuovi=[task("T002", "Stampare catalogo")],
        accantonati=[Accantonato(id="A1", tipo="task", titolo="Gestire catalogo",
                                 motivo="doppione", riga=task("T002", "Gestire catalogo").model_dump(),
                                 decisione="tieni")])
    nuovi_t, _ = applica_modifiche([task("T001", "Catalogo nuovo")], [], mod, DATA_RIUNIONE)
    assert [t.id for t in nuovi_t] == ["T001", "T002", "T003"]


# ── messaggi chiari, citazioni tolleranti, prompt ──────────────────────
def test_citazione_con_piccolo_errore_di_trascrizione_e_accettata(modello_finto):
    esistenti = [task("T001", "Spedire gli inviti", "P02")]
    t = trascr("Gli inviti sono partiti tutti ieri sera.")
    finto = modello_finto({"aggiornamenti": [
        {"id": "T001", "stato": "completato", "citazione": "Gli invito sono partiti tutti ieri"},
    ], "rischi_risolti": []})
    mod, _, avvisi = proponi(Analisi(), t, esistenti, [], RUBRICA, DATA_RIUNIONE, "R2",
                             chiedi=finto)
    assert [a.id for a in mod.aggiornamenti] == ["T001"]
    assert avvisi == []


def test_frase_gia_usata_da_un_aggiornamento_lo_spiega(modello_finto):
    esistenti = [task("T001", "Spedire gli inviti", "P02")]
    t = trascr("Gli inviti sono partiti tutti ieri.")
    finto = modello_finto({"aggiornamenti": [
        {"id": "T001", "stato": "completato", "citazione": "Gli inviti sono partiti tutti ieri"},
    ], "rischi_risolti": []})
    analisi = Analisi(task=[te("Inviti spediti", "P02",
                               citazione="Gli inviti sono partiti tutti ieri.")])
    mod, _, avvisi = proponi(analisi, t, esistenti, [], RUBRICA, DATA_RIUNIONE, "R2",
                             chiedi=finto)
    assert mod.task_nuovi == []
    assert any("Inviti spediti" in a and "Spedire gli inviti" in a for a in avvisi)
    assert_senza_codici(avvisi)


def test_avvisi_senza_codici_interni(modello_finto):
    esistenti = [task("T001", "Spedire gli inviti", "P02", scadenza="2026-12-05")]
    rischi = [rischio("R001", "Ritardo dei campioni")]
    t = trascr("Gli inviti li spedisco entro mercoledì.", "I campioni non sono arrivati.")
    finto = modello_finto({
        "aggiornamenti": [
            {"id": "T001", "stato": "in_corso", "scadenza": "2026-11-30",
             "citazione": "Gli inviti li spedisco entro mercoledì"},
            {"id": "T042", "stato": "completato", "citazione": "Gli inviti li spedisco"},
        ],
        "rischi_risolti": [{"id": "R001", "citazione": "I campioni non sono arrivati"},
                           {"id": "R009", "citazione": "I campioni non sono arrivati"}],
    })
    _, _, avvisi = proponi(Analisi(), t, esistenti, rischi, RUBRICA, DATA_RIUNIONE, "R2",
                           chiedi=finto)
    assert len(avvisi) == 4
    assert_senza_codici(avvisi)


def test_formato_non_valido_del_modello_diventa_avviso(modello_finto):
    esistenti = [task("T001", "Spedire gli inviti", "P02")]
    finto = modello_finto({"aggiornamenti": [{"id": "T001", "stato": "sconosciuto"}]})
    mod, _, avvisi = proponi(Analisi(), trascr("bla"), esistenti, [], RUBRICA, DATA_RIUNIONE,
                             "R2", chiedi=finto)
    assert mod.aggiornamenti == []
    assert avvisi and "formato" in avvisi[0]


def test_richiesta_al_modello_solo_con_i_dati_necessari(modello_finto):
    esistenti = [task("T001", "Spedire gli inviti", "P02", scadenza="2026-12-09"),
                 task("T002", "Ordinare badge", "P03", stato="completato")]
    rischi = [rischio("R001", "Ritardo dei campioni"),
              rischio("R002", "Stand piccolo", stato="risolto")]
    finto = modello_finto(VUOTO)
    proponi(Analisi(), trascr("Prima frase.", "Seconda frase."), esistenti, rischi, RUBRICA,
            DATA_RIUNIONE, "R2", chiedi=finto)
    _, utente, _ = finto.richieste[0]
    assert "T001" in utente and "R001" in utente
    assert "T002" not in utente and "R002" not in utente     # solo task e rischi aperti
    assert "Giulia" in utente and "Marketing" in utente
    assert "Ferri" not in utente                              # niente cognomi al cloud
    assert "9 dicembre 2026" in utente                        # scadenze per esteso
    assert "2026-12-03" in utente                             # calendario per le date ISO
    assert "[1] Prima frase." in utente and "[2] Seconda frase." in utente


def test_chiedi_predefinito_letto_al_momento_della_chiamata(llm_finto):
    llm_finto.risposte.append(VUOTO)
    esistenti = [task("T001", "Spedire gli inviti", "P02")]
    proponi(Analisi(), trascr("bla"), esistenti, [], RUBRICA, DATA_RIUNIONE, "R2")
    assert len(llm_finto.richieste) == 1


# ── applica_modifiche: correzioni a mano ───────────────────────────────
def test_riassegnato_vince_sulla_conferma():
    esistenti = [task("T001", "Sentire la tipografia", "P05", da_confermare=True)]
    mod = Modifiche(confermati=["T001"], riassegnati={"T001": "P03"})
    nuovi, _ = applica_modifiche(esistenti, [], mod, DATA_RIUNIONE)
    assert nuovi[0].assegnatario_id == "P03"
    assert nuovi[0].da_confermare is True   # la nuova persona non l'ha ancora preso a voce


def test_riassegnato_alla_stessa_persona_non_cambia_nulla():
    esistenti = [task("T001", "Sentire la tipografia", "P05")]
    mod = Modifiche(riassegnati={"T001": "P05"})
    nuovi, _ = applica_modifiche(esistenti, [], mod, DATA_RIUNIONE)
    assert nuovi[0].assegnatario_id == "P05"
    assert nuovi[0].da_confermare is False


def test_scadenza_a_mano_in_formato_video_e_vuota():
    esistenti = [task("T001", "Spedire inviti", "P02", scadenza="2026-12-05"),
                 task("T002", "Prenotare furgone", "P03", scadenza="2026-12-05")]
    mod = Modifiche(scadenze={"T001": "14-12-2026", "T002": "nessuna"})
    nuovi, _ = applica_modifiche(esistenti, [], mod, DATA_RIUNIONE)
    assert nuovi[0].scadenza == "2026-12-14"
    assert nuovi[1].scadenza == "2026-12-05"   # valore non valido: resta quella di prima


def test_correzioni_seguono_il_task_nuovo_rinumerato():
    """Se nel frattempo un id è stato preso (CSV cambiato), il task nuovo prende un id libero
    e riassegnazione, scadenza e azione del rischio vanno a lui, non al task già salvato."""
    salvati = [task("T001", "Catalogo nuovo", "P05"), task("T002", "Altro lavoro", "P04")]
    mod = Modifiche(task_nuovi=[task("T002", "Chiamare la tipografia", "P02")],
                    rischi_nuovi=[rischio("R001", "Ritardo tipografia", azione_id="T002")],
                    riassegnati={"T002": "P03"}, scadenze={"T002": "2026-12-12"})
    nuovi_t, nuovi_r = applica_modifiche(salvati, [], mod, DATA_RIUNIONE)
    per_id = {t.id: t for t in nuovi_t}
    assert per_id["T002"].titolo == "Altro lavoro"
    assert per_id["T002"].assegnatario_id == "P04" and per_id["T002"].scadenza == ""
    assert per_id["T003"].titolo == "Chiamare la tipografia"
    assert per_id["T003"].assegnatario_id == "P03" and per_id["T003"].scadenza == "2026-12-12"
    assert nuovi_r[0].azione_id == "T003"


def test_aggiornamento_completato_non_cambia_la_scadenza_e_tocca_la_data():
    esistenti = [task("T001", "Spedire inviti", "P02", scadenza="2026-12-05",
                      aggiornato_il="2026-11-26")]
    mod = Modifiche(aggiornamenti=[AggiornamentoTask(id="T001", stato="completato",
                                                     scadenza="2026-12-20")])
    nuovi, _ = applica_modifiche(esistenti, [], mod, DATA_RIUNIONE_9)
    assert (nuovi[0].stato, nuovi[0].scadenza) == ("completato", "2026-12-05")
    assert nuovi[0].aggiornato_il == DATA_RIUNIONE_9


# ── correzioni dopo la verifica ────────────────────────────────────────
def _chiude(frase_detta: str, citazione: str, modello_finto):
    rischi = [rischio("R001", "Ritardo dei campioni")]
    finto = modello_finto({"aggiornamenti": [], "rischi_risolti": [
        {"id": "R001", "citazione": citazione}]})
    mod, _, avvisi = proponi(Analisi(), trascr(frase_detta), [], rischi, RUBRICA, DATA_RIUNIONE,
                             "R2", chiedi=finto)
    return mod, avvisi


def test_rischio_non_chiuso_con_non_lontano_dalla_parola_di_chiusura(modello_finto):
    for frase in ("Il fornitore non ci ha ancora confermato le date",
                  "Non lo abbiamo ancora trovato",
                  "Il problema non è stato ancora risolto",
                  "Non credo che sia arrivato"):
        mod, avvisi = _chiude(frase + ".", frase, modello_finto)
        assert mod.rischi_risolti == [], frase
        assert any("chiudilo a mano" in a for a in avvisi), frase
        _, nuovi_r = applica_modifiche([], [rischio("R001", "Ritardo dei campioni")], mod,
                                       DATA_RIUNIONE)
        assert nuovi_r[0].stato == "aperto", frase


def test_rischio_non_chiuso_se_la_citazione_toglie_il_non(modello_finto):
    for detta, citata in (("Il problema dei campioni non è ancora risolto.",
                           "Il problema dei campioni è risolto"),
                          ("I campioni non sono arrivati.", "I campioni sono arrivati"),
                          ("Il fornitore non ha confermato.", "Il fornitore ha confermato"),
                          ("Il problema dei campioni è ancora irrisolto, il fornitore non risponde.",
                           "risolto")):
        mod, avvisi = _chiude(detta, citata, modello_finto)
        assert mod.rischi_risolti == [], detta
        assert avvisi, detta


def test_rischio_chiuso_se_la_frase_vera_lo_dice(modello_finto):
    mod, avvisi = _chiude("Il problema dei campioni è risolto. Il palco invece non è pronto.",
                          "Il problema dei campioni è risolto", modello_finto)
    assert [r.id for r in mod.rischi_risolti] == ["R001"] and avvisi == []
    mod, _ = _chiude("Campioni: risolto.", "risolto", modello_finto)
    assert [r.id for r in mod.rischi_risolti] == ["R001"]


def test_simile_a_un_compito_completato_messo_da_parte(modello_finto):
    esistenti = [task("T001", "Prenotare il furgone", "P03", stato="completato")]
    analisi = Analisi(task=[te("Prenotare il furgone", "P03", scadenza="2026-12-12",
                               citazione="prenoto di nuovo il furgone per il ritorno")])
    mod, _, avvisi = proponi(analisi, trascr("Sono Marco, prenoto di nuovo il furgone per il ritorno."),
                             esistenti, [], RUBRICA, DATA_RIUNIONE, "R2", chiedi=nessun_modello())
    assert mod.task_nuovi == [] and mod.task_citati == []
    assert len(mod.accantonati) == 1
    voce = mod.accantonati[0]
    assert voce.tipo == "task" and voce.compito_esistente == "T001" and voce.decisione == ""
    assert "Prenotare il furgone" in voce.motivo and "completato" in voce.motivo
    assert voce.riga["scadenza"] == "2026-12-12" and voce.riga["id"] == "T002"
    assert_senza_codici([voce.motivo])
    voce.decisione = "tieni"
    nuovi_t, _ = applica_modifiche(esistenti, [], mod, DATA_RIUNIONE)
    assert [(t.id, t.stato) for t in nuovi_t] == [("T001", "completato"), ("T002", "aperto")]


def test_simile_a_un_compito_aperto_resta_citato(modello_finto):
    esistenti = [task("T001", "Prenotare il furgone", "P03", stato="in_corso"),
                 task("T002", "Prenotare il furgone", "P03", stato="completato")]
    analisi = Analisi(task=[te("Prenotare il furgone", "P03")])
    mod, _, _ = proponi(analisi, trascr("bla"), esistenti, [], RUBRICA, DATA_RIUNIONE, "R2",
                        chiedi=modello_finto(VUOTO))
    assert mod.task_citati == ["T001"] and mod.accantonati == [] and mod.task_nuovi == []


def test_frase_breve_dell_aggiornamento_dentro_una_parola_non_toglie_il_task(modello_finto):
    esistenti = [task("T001", "Prenotare la sala", "P01")]
    t = trascr("Sala? Ok.", "Sono Marco, chiamo il trasportatore per i bookshop domani.")
    finto = modello_finto({"aggiornamenti": [
        {"id": "T001", "stato": "completato", "citazione": "Ok"}], "rischi_risolti": []})
    analisi = Analisi(task=[te("Chiamare il trasportatore", "P03",
                               citazione="chiamo il trasportatore per i bookshop domani")])
    mod, _, avvisi = proponi(analisi, t, esistenti, [], RUBRICA, DATA_RIUNIONE, "R2", chiedi=finto)
    assert [x.titolo for x in mod.task_nuovi] == ["Chiamare il trasportatore"]
    assert mod.accantonati == []
    assert not any("Chiamare il trasportatore" in a for a in avvisi)


def test_stessa_frase_dell_aggiornamento_messa_da_parte_non_scartata(modello_finto):
    esistenti = [task("T001", "Spedire gli inviti", "P02")]
    t = trascr("Gli inviti sono partiti tutti ieri.")
    finto = modello_finto({"aggiornamenti": [
        {"id": "T001", "stato": "completato", "citazione": "Gli inviti sono partiti tutti ieri"},
    ], "rischi_risolti": []})
    analisi = Analisi(task=[te("Inviti spediti", "P02",
                               citazione="Gli inviti sono partiti tutti ieri.")])
    mod, _, _ = proponi(analisi, t, esistenti, [], RUBRICA, DATA_RIUNIONE, "R2", chiedi=finto)
    assert mod.task_nuovi == []
    assert len(mod.accantonati) == 1
    voce = mod.accantonati[0]
    assert voce.tipo == "task" and voce.compito_esistente == "T001"
    assert "Spedire gli inviti" in voce.motivo and voce.riga["titolo"] == "Inviti spediti"
    assert voce.riga["id"] == "T002"


def test_rischio_nuovo_che_dice_non_risolto_non_messo_da_parte(modello_finto):
    rischi = [rischio("R001", "Ritardo dei campioni")]
    t = trascr("Campioni: risolto.", "Il problema del palco invece non è risolto.")
    finto = modello_finto({"aggiornamenti": [], "rischi_risolti": [
        {"id": "R001", "citazione": "risolto"}]})
    analisi = Analisi(rischi=[RischioEstratto(descrizione="Palco non pronto", impatto="alto",
                                              citazione="Il problema del palco invece non è risolto")])
    mod, analisi_out, _ = proponi(analisi, t, [], rischi, RUBRICA, DATA_RIUNIONE, "R2", chiedi=finto)
    assert [r.id for r in mod.rischi_risolti] == ["R001"]
    assert [r.descrizione for r in mod.rischi_nuovi] == ["Palco non pronto"]
    assert mod.accantonati == []
    assert [r.descrizione for r in analisi_out.rischi] == ["Palco non pronto"]


def test_prompt_mancante_avviso_leggibile(modello_finto, monkeypatch, tmp_path):
    from agenti import config
    monkeypatch.setattr(config, "cartella_prompt", lambda: tmp_path / "nessun_prompt")
    esistenti = [task("T001", "Spedire gli inviti", "P02")]
    mod, _, avvisi = proponi(Analisi(), trascr("bla"), esistenti, [], RUBRICA, DATA_RIUNIONE, "R2",
                             chiedi=modello_finto(VUOTO))
    assert mod.aggiornamenti == []
    assert any("project_manager.md" in a for a in avvisi)
