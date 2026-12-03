"""Semaforo (ricetta §6.6): regole rosse e arancioni, reparto al posto del nome, date gg-mm-aaaa."""
from __future__ import annotations

import pytest

from agenti.readiness import calcola_semaforo, etichetta, simbolo
from agenti.stato import NON_IDENTIFICATO, DomandaAperta, Persona, Progetto, Rischio, Task

OGGI_8 = "2026-12-03"    # copione 8: 15 giorni alla fiera
OGGI_9 = "2026-12-10"    # copione 9: 8 giorni alla fiera

RUBRICA = [
    Persona(id="P01", nome="Luca", cognome="Moretti", ruolo="Project manager"),
    Persona(id="P02", nome="Giulia", cognome="Ferri", ruolo="Marketing"),
    Persona(id="P03", nome="Marco", cognome="Bianchi", ruolo="Logistica"),
    Persona(id="P04", nome="Elena", cognome="Rinaldi", ruolo="Direzione"),
    Persona(id="P05", nome="Stefano", cognome="Greco", ruolo="Vendite"),
]
PROGETTO = Progetto(nome_evento="Fiera di Milano", data_evento="2026-12-18", luogo="Milano")


def task(id="T001", titolo="Prenotare hotel", assegnatario_id="P01", scadenza="2026-12-15",
         stato="in_corso", **altro) -> Task:
    return Task(id=id, titolo=titolo, assegnatario_id=assegnatario_id, scadenza=scadenza,
                stato=stato, **altro)


def semaforo(task_=(), rischi=(), domande=(), oggi=OGGI_8, citati=None, nota=""):
    return calcola_semaforo(list(task_), list(rischi), list(domande), RUBRICA, PROGETTO, oggi,
                            citati=citati, nota=nota)


# ── verde ──────────────────────────────────────────────────────────────
def test_tutto_a_posto_pronto():
    r = semaforo(
        [task(), task(id="T002", titolo="Inviti", assegnatario_id="P02", scadenza="2026-12-14")],
        [Rischio(id="R001", descrizione="Pioggia", impatto="basso")],
        [DomandaAperta(domanda="Quanti stand?", responsabile_id="P03")],
    )
    assert r.livello == "PRONTO"
    assert r.motivi == []


def test_nota_conservata():
    assert semaforo(nota="corretto a mano").nota == "corretto a mano"


# ── rosso ──────────────────────────────────────────────────────────────
def test_rosso_task_critico_scaduto_senza_ripetere_arancione():
    t = task(titolo="Ordinare campioni", assegnatario_id="P03", scadenza="2026-12-01", critico=True)
    r = semaforo([t])  # non citato: non deve comparire anche "promessa scaduta"
    assert r.livello == "NON_PRONTO"
    assert len(r.motivi) == 1
    assert "01-12-2026" in r.motivi[0]
    assert "Ordinare campioni (Logistica)" in r.motivi[0]
    assert "romessa" not in r.motivi[0]


def test_rosso_task_critico_scaduto_anche_se_citato():
    t = task(scadenza="2026-12-01", critico=True)
    assert semaforo([t], citati={"T001"}).livello == "NON_PRONTO"


@pytest.mark.parametrize("azione_id, compiti", [
    ("", []),
    ("T009", []),                                                          # azione inesistente
    ("T001", [task(stato="completato")]),                                  # azione completata
    ("T001", [task(assegnatario_id=NON_IDENTIFICATO)]),                     # azione senza persona
    ("T001", [task(assegnatario_id="P99")]),                               # persona fuori rubrica
])
def test_rosso_rischio_alto_senza_azione_con_responsabile(azione_id, compiti):
    rischio = Rischio(id="R001", descrizione="Campioni in ritardo", impatto="alto", azione_id=azione_id)
    r = semaforo(compiti, [rischio])
    assert r.livello == "NON_PRONTO"
    assert any("Rischio alto" in m and "Campioni in ritardo" in m for m in r.motivi)


def test_rosso_critico_senza_responsabile_sotto_i_14_giorni():
    t = task(titolo="Catalogo nuovo", assegnatario_id=NON_IDENTIFICATO, scadenza="", critico=True)
    r = semaforo([t], oggi=OGGI_9)
    assert r.livello == "NON_PRONTO"
    assert len(r.motivi) == 1                     # nessun arancione ripetuto per lo stesso task
    assert "8 giorni" in r.motivi[0]
    assert "Catalogo nuovo" in r.motivi[0]


# ── copioni ────────────────────────────────────────────────────────────
def test_copione_8_critico_senza_responsabile_a_15_giorni_e_a_rischio():
    t = task(titolo="Catalogo nuovo", assegnatario_id=NON_IDENTIFICATO, scadenza="", critico=True)
    r = semaforo([task(), t], oggi=OGGI_8)
    assert r.livello == "A_RISCHIO"
    assert r.motivi == ["Task senza responsabile e senza data: Catalogo nuovo"]


def test_copione_9_rosso_poi_da_confermare_arancione():
    catalogo = task(id="T007", titolo="Catalogo nuovo", assegnatario_id=NON_IDENTIFICATO,
                    scadenza="", critico=True)
    assert semaforo([catalogo], oggi=OGGI_9).livello == "NON_PRONTO"

    assegnato = catalogo.model_copy(update={"assegnatario_id": "P05", "da_confermare": True})
    r = semaforo([assegnato], oggi=OGGI_9)
    assert r.livello == "A_RISCHIO"
    assert r.motivi == ["Task da confermare e senza data: Catalogo nuovo (Vendite)"]


# ── arancione, una regola alla volta ───────────────────────────────────
@pytest.mark.parametrize("compito, atteso", [
    (task(assegnatario_id=NON_IDENTIFICATO), "Task senza responsabile: Prenotare hotel"),
    (task(assegnatario_id="P99"), "Task senza responsabile: Prenotare hotel"),
    (task(scadenza=""), "Task senza data: Prenotare hotel (Project manager)"),
    (task(scadenza="domani"), "Task senza data: Prenotare hotel (Project manager)"),
    (task(da_confermare=True), "Task da confermare: Prenotare hotel (Project manager)"),
    (task(scadenza="2026-12-20"), "dopo l'evento"),
    (task(stato="aperto", scadenza="2026-12-05"), "05-12-2026"),
    (task(stato="aperto", scadenza="2026-12-06"), "06-12-2026"),
    (task(scadenza="2026-12-01"), "Promessa scaduta senza notizie"),
])
def test_regole_arancioni_dei_task(compito, atteso):
    r = semaforo([compito])
    assert r.livello == "A_RISCHIO"
    assert len(r.motivi) == 1
    assert atteso in r.motivi[0]


@pytest.mark.parametrize("compito", [
    task(stato="in_corso", scadenza="2026-12-05"),     # entro 3 giorni ma già iniziato
    task(stato="aperto", scadenza="2026-12-07"),       # 4 giorni: non ancora imminente
    task(scadenza="2026-12-18"),                       # il giorno dell'evento non è "dopo"
])
def test_casi_limite_verdi(compito):
    assert semaforo([compito]).livello == "PRONTO"


def test_scaduto_citato_in_riunione_non_e_promessa_senza_notizie():
    assert semaforo([task(scadenza="2026-12-01")], citati={"T001"}).livello == "PRONTO"


def test_rischio_medio_senza_azione():
    r = semaforo([], [Rischio(id="R001", descrizione="Hotel pieni", impatto="medio")])
    assert r.livello == "A_RISCHIO"
    assert len(r.motivi) == 1 and "Hotel pieni" in r.motivi[0]


@pytest.mark.parametrize("impatto", ["medio", "alto"])
def test_rischio_con_azione_in_corso_arancione_con_reparto(impatto):
    rischio = Rischio(id="R001", descrizione="Fornitore lento", impatto=impatto, azione_id="T001")
    r = semaforo([task(assegnatario_id="P03")], [rischio])
    assert r.livello == "A_RISCHIO"
    assert len(r.motivi) == 1
    assert "azione in corso" in r.motivi[0]
    assert "Fornitore lento (Logistica)" in r.motivi[0]


def test_rischio_basso_ignorato():
    assert semaforo([], [Rischio(id="R001", descrizione="Pioggia", impatto="basso")]).livello == "PRONTO"


@pytest.mark.parametrize("responsabile", [None, "", NON_IDENTIFICATO, "P99"])
def test_domanda_senza_responsabile(responsabile):
    r = semaforo([], [], [DomandaAperta(domanda="Chi sente la tipografia?", responsabile_id=responsabile)])
    assert r.livello == "A_RISCHIO"
    assert r.motivi == ["Domanda senza responsabile: Chi sente la tipografia?"]


# ── esclusioni ─────────────────────────────────────────────────────────
def test_task_completati_esclusi():
    t = task(assegnatario_id=NON_IDENTIFICATO, scadenza="2026-12-01", critico=True, stato="completato")
    assert semaforo([t], oggi=OGGI_9).livello == "PRONTO"


def test_rischi_risolti_esclusi():
    rischio = Rischio(id="R001", descrizione="Campioni in ritardo", impatto="alto", stato="risolto")
    assert semaforo([], [rischio]).livello == "PRONTO"


# ── motivi e date ──────────────────────────────────────────────────────
def test_nessun_nome_della_rubrica_nei_motivi():
    compiti = [
        task(id="T001", titolo="Stefano Greco sente la tipografia", assegnatario_id=NON_IDENTIFICATO),
        task(id="T002", titolo="Chiamare giulia per gli inviti", scadenza=""),
        task(id="T003", titolo="Bozza di FERRI", scadenza="2026-12-20"),
    ]
    rischi = [Rischio(id="R001", descrizione="Marco Bianchi in ferie", impatto="alto")]
    domande = [DomandaAperta(domanda="Elena approva il budget di Moretti?")]
    r = semaforo(compiti, rischi, domande)
    assert len(r.motivi) == 5
    testo = " ".join(r.motivi).lower()
    for p in RUBRICA:
        assert p.nome.lower() not in testo
        assert p.cognome.lower() not in testo
    assert "…" in testo
    assert "… sente la tipografia" in testo          # nome e cognome insieme diventano un solo "…"


def test_reparto_dopo_il_titolo_e_mai_il_nome():
    r = semaforo([task(assegnatario_id="P02", scadenza="")])
    assert r.motivi == ["Task senza data: Prenotare hotel (Marketing)"]


def test_un_solo_motivo_senza_persona_e_senza_data():
    r = semaforo([task(assegnatario_id=NON_IDENTIFICATO, scadenza="")])
    assert r.motivi == ["Task senza responsabile e senza data: Prenotare hotel"]


def test_date_nei_motivi_gg_mm_aaaa():
    r = semaforo([task(scadenza="2026-12-20")])
    assert "20-12-2026" in r.motivi[0]
    assert "2026-12-20" not in r.motivi[0]


def test_rossi_prima_degli_arancioni():
    compiti = [task(id="T001", scadenza=""),
               task(id="T002", titolo="Campioni", scadenza="2026-12-01", critico=True)]
    r = semaforo(compiti)
    assert r.livello == "NON_PRONTO"
    assert "Campioni" in r.motivi[0]
    assert "senza data" in r.motivi[1]


# ── etichette ──────────────────────────────────────────────────────────
def test_etichetta_e_simbolo():
    assert etichetta("PRONTO") == "Pronto"
    assert etichetta("A_RISCHIO") == "A rischio"
    assert etichetta("NON_PRONTO") == "Non pronto"
    assert simbolo("PRONTO") == "🟢"
    assert simbolo("A_RISCHIO") == "🟠"
    assert simbolo("NON_PRONTO") == "🔴"


# ── ricalcolo dalla proposta corretta (passo ②) ─────────────────────────
from agenti import archivio                                              # noqa: E402
from agenti.readiness import ricalcola                                   # noqa: E402
from agenti.stato import (Accantonato, AggiornamentoTask, Analisi, Modifiche,  # noqa: E402
                          Proposta, Readiness)


def proposta(data=OGGI_8, nota="", semaforo_=True, domande=(), **modifiche) -> Proposta:
    return Proposta(
        id_riunione="R8", data=data,
        analisi=Analisi(domande_aperte=list(domande)),
        modifiche=Modifiche(**modifiche),
        semaforo=Readiness(livello="PRONTO", motivi=[], nota=nota) if semaforo_ else None,
    )


def ricalcolo(prop, salvati=(), rischi_salvati=(), **altro):
    return ricalcola(prop, list(salvati), list(rischi_salvati), RUBRICA, PROGETTO, **altro)


def test_ricalcola_conserva_la_nota_del_project_manager():
    r = ricalcolo(proposta(nota="Il catalogo lo seguo io"), [task()])
    assert r.livello == "PRONTO"
    assert r.nota == "Il catalogo lo seguo io"


def test_ricalcola_senza_semaforo_precedente_nota_vuota():
    assert ricalcolo(proposta(semaforo_=False), [task()]).nota == ""


def test_ricalcola_nota_nuova_se_passata():
    r = ricalcolo(proposta(nota="vecchia"), [task()], nota="nuova")
    assert r.nota == "nuova"


def test_ricalcola_conta_i_task_nuovi_della_proposta():
    nuovo = task(id="T002", titolo="Video promozionale", assegnatario_id=NON_IDENTIFICATO, scadenza="")
    r = ricalcolo(proposta(task_nuovi=[nuovo]), [task()])
    assert r.livello == "A_RISCHIO"
    assert r.motivi == ["Task senza responsabile e senza data: Video promozionale"]


def test_ricalcolo_dopo_una_riga_eliminata():
    nuovo = task(id="T002", titolo="Video promozionale", assegnatario_id=NON_IDENTIFICATO, scadenza="")
    prima = proposta(task_nuovi=[nuovo], nota="nota")
    assert ricalcolo(prima, [task()]).livello == "A_RISCHIO"
    dopo = prima.model_copy(deep=True)
    dopo.modifiche.task_nuovi = []                # la persona elimina la riga al passo ②
    r = ricalcolo(dopo, [task()])
    assert r.livello == "PRONTO" and r.motivi == [] and r.nota == "nota"


def test_ricalcola_usa_la_data_della_riunione_come_oggi():
    catalogo = task(id="T007", titolo="Catalogo nuovo", assegnatario_id=NON_IDENTIFICATO,
                    scadenza="", critico=True)
    assert ricalcolo(proposta(data=OGGI_8), [catalogo]).livello == "A_RISCHIO"   # 15 giorni
    assert ricalcolo(proposta(data=OGGI_9), [catalogo]).livello == "NON_PRONTO"  # 8 giorni


def test_ricalcola_copione_9_riassegnato_poi_confermato():
    catalogo = task(id="T007", titolo="Catalogo nuovo", assegnatario_id=NON_IDENTIFICATO,
                    scadenza="2026-12-16", critico=True)
    assert ricalcolo(proposta(data=OGGI_9), [catalogo]).livello == "NON_PRONTO"
    r = ricalcolo(proposta(data=OGGI_9, riassegnati={"T007": "P05"}), [catalogo])
    assert r.livello == "A_RISCHIO"
    assert r.motivi == ["Task da confermare: Catalogo nuovo (Vendite)"]
    preso = task(id="T007", titolo="Catalogo nuovo", assegnatario_id="P05", scadenza="2026-12-16",
                 critico=True, da_confermare=True)
    assert ricalcolo(proposta(data=OGGI_9, confermati=["T007"]), [preso]).livello == "PRONTO"


def test_ricalcola_scadenza_messa_a_mano():
    r = ricalcolo(proposta(scadenze={"T001": "16-12-2026"}), [task(scadenza="")])
    assert r.livello == "PRONTO"


@pytest.mark.parametrize("decisione, livello", [("", "PRONTO"), ("togli", "PRONTO"),
                                                ("tieni", "A_RISCHIO")])
def test_voci_messe_da_parte_contano_solo_se_tenute(decisione, livello):
    voce = Accantonato(id="A1", tipo="task", titolo="Gestire video", motivo="Sembra un doppione",
                       compito_esistente="T001",
                       riga=task(id="T002", titolo="Gestire video",
                                 assegnatario_id=NON_IDENTIFICATO, scadenza="").model_dump(),
                       decisione=decisione)
    assert ricalcolo(proposta(accantonati=[voce]), [task()]).livello == livello


def test_rischio_messo_da_parte_non_conta_finche_non_deciso():
    voce = Accantonato(id="A1", tipo="rischio", titolo="Campioni in ritardo", motivo="Già superato",
                       riga=Rischio(id="R002", descrizione="Campioni in ritardo",
                                    impatto="alto").model_dump())
    assert ricalcolo(proposta(accantonati=[voce]), [task()]).livello == "PRONTO"


@pytest.mark.parametrize("modifiche, livello", [
    ({}, "A_RISCHIO"),                                                         # nessuna notizia
    ({"task_citati": ["T001"]}, "PRONTO"),                                     # citato
    ({"aggiornamenti": [AggiornamentoTask(id="T001", stato="in_corso")]}, "PRONTO"),  # aggiornato
    ({"confermati": ["T001"]}, "PRONTO"),                                      # preso a voce
])
def test_ricalcola_promessa_scaduta_solo_senza_notizie(modifiche, livello):
    r = ricalcolo(proposta(**modifiche), [task(scadenza="2026-12-01")])
    assert r.livello == livello


def test_ricalcola_aggiornamento_completato_esclude_il_task():
    critico_scaduto = task(scadenza="2026-12-01", critico=True)
    agg = AggiornamentoTask(id="T001", stato="completato")
    assert ricalcolo(proposta(), [critico_scaduto]).livello == "NON_PRONTO"
    assert ricalcolo(proposta(aggiornamenti=[agg]), [critico_scaduto]).livello == "PRONTO"


def test_ricalcola_rischio_nuovo_con_azione_nuova():
    azione = task(id="T002", titolo="Cercare un fornitore", assegnatario_id="P03")
    rischio = Rischio(id="R001", descrizione="Campioni in ritardo", impatto="alto", azione_id="T002")
    r = ricalcolo(proposta(task_nuovi=[azione], rischi_nuovi=[rischio]), [task()])
    assert r.livello == "A_RISCHIO"
    assert r.motivi == ["Rischio alto aperto, azione in corso: Campioni in ritardo (Logistica)"]


def test_ricalcola_rischio_risolto_in_riunione():
    from agenti.stato import RischioRisolto
    rischio = Rischio(id="R001", descrizione="Campioni in ritardo", impatto="alto")
    assert ricalcolo(proposta(), [], [rischio]).livello == "NON_PRONTO"
    r = ricalcolo(proposta(rischi_risolti=[RischioRisolto(id="R001")]), [], [rischio])
    assert r.livello == "PRONTO"


def test_ricalcola_domande_della_proposta():
    domanda = DomandaAperta(domanda="Chi sente Stefano per il catalogo?", responsabile_id=None)
    r = ricalcolo(proposta(domande=[domanda]), [task()])
    assert r.motivi == ["Domanda senza responsabile: Chi sente … per il catalogo?"]


def test_ricalcola_non_cambia_proposta_ne_righe_salvate():
    salvati = [task(assegnatario_id=NON_IDENTIFICATO)]
    prop = proposta(riassegnati={"T001": "P02"}, nota="n")
    copia_prop, copia_salvati = prop.model_dump(), [t.model_dump() for t in salvati]
    ricalcolo(prop, salvati)
    assert prop.model_dump() == copia_prop
    assert [t.model_dump() for t in salvati] == copia_salvati


def test_ricalcola_legge_archivio_se_non_passato(dati):
    archivio.salva_task([task(id="T001", titolo="Prenotare hotel", assegnatario_id="P01", scadenza="")])
    r = ricalcola(proposta(nota="dai file"))
    assert r.livello == "A_RISCHIO"
    assert r.motivi == ["Task senza data: Prenotare hotel (Project manager)"]
    assert r.nota == "dai file"


# ── correzioni dopo la verifica ────────────────────────────────────────
def test_nomi_composti_e_apostrofo_tipografico_nascosti():
    rubrica = RUBRICA + [Persona(id="P06", nome="Anna Maria", cognome="D'Amico", ruolo="Acquisti"),
                         Persona(id="P07", nome="Paolo", cognome="D’Angelo", ruolo="Stampa")]
    compiti = [task(id="T001", titolo="Sentire la D’Amico", assegnatario_id=NON_IDENTIFICATO),
               task(id="T002", titolo="Sentire la D'Angelo", assegnatario_id=NON_IDENTIFICATO),
               task(id="T003", titolo="Sentire Anna per il catalogo", assegnatario_id=NON_IDENTIFICATO),
               task(id="T004", titolo="Chiamare Maria D’Amico", assegnatario_id=NON_IDENTIFICATO)]
    r = calcola_semaforo(compiti, [], [], rubrica, PROGETTO, OGGI_8)
    testo = " ".join(r.motivi)
    for parola in ("Amico", "Angelo", "Anna", "Maria"):
        assert parola not in testo, testo
    assert "Sentire la …" in testo and "Chiamare …" in testo


def test_ricalcola_uguale_al_semaforo_salvato(dati):
    """Un solo ricalcolo: readiness.ricalcola dà lo stesso semaforo della revisione (quello
    salvato all'approvazione), anche per un task salvato scaduto e riassegnato al passo ②."""
    from agenti import revisione
    scaduto = task(id="T001", titolo="Prenotare hotel", assegnatario_id="P03", scadenza="2026-12-01")
    archivio.salva_task([scaduto])
    p = revisione.ricalcola(proposta(nota="n"))
    p = revisione.correggi(p, {"azione": "riassegna", "id": "T001", "persona_id": "P05"})
    r = ricalcola(p)
    assert r == p.semaforo
    assert r.motivi == ["Task da confermare: Prenotare hotel (Vendite)"]
