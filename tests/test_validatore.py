"""Validatore: solo codice, nessun modello. Date fisse."""
from __future__ import annotations

from agenti import validatore as v
from agenti.stato import (NON_IDENTIFICATO, Analisi, Interlocutore, Persona, Segmento,
                          TaskEstratto, Trascrizione, Verbale)
from tests.conftest import DATA_RIUNIONE

RUBRICA = [
    Persona(id="P01", nome="Luca", cognome="Moretti", ruolo="Project manager"),
    Persona(id="P02", nome="Giulia", cognome="Ferri", ruolo="Marketing"),
    Persona(id="P03", nome="Marco", cognome="Bianchi", ruolo="Logistica"),
    Persona(id="P04", nome="Elena", cognome="Rinaldi", ruolo="Direzione"),
    Persona(id="P05", nome="Stefano", cognome="Greco", ruolo="Vendite"),
]
OMONIMO = Persona(id="P06", nome="Marco", cognome="Verdi", ruolo="Acquisti")
RUBRICA_OMONIMI = RUBRICA + [OMONIMO]


def trascrizione(*testi: str) -> Trascrizione:
    segmenti = [Segmento(n=i + 1, inizio=i * 5.0, fine=i * 5.0 + 5, testo=t)
                for i, t in enumerate(testi)]
    return Trascrizione(segmenti=segmenti, testo_completo=" ".join(testi), durata_s=len(testi) * 5.0)


def interlocutori(*ids: str) -> list[Interlocutore]:
    return [Interlocutore(segmento=i + 1, persona_id=pid, motivo="") for i, pid in enumerate(ids)]


def task(titolo="Prenotare l'hotel", assegnatario="P01", citazione="prenoto l'hotel",
         scadenza=None) -> TaskEstratto:
    return TaskEstratto(titolo=titolo, assegnatario_id=assegnatario, citazione=citazione,
                        scadenza=scadenza)


TR_BASE = trascrizione(
    "Buongiorno, sono Luca. Io prenoto l'hotel per il team entro il 10 dicembre.",
    "Sono Giulia del marketing. Invio l'email di invito ai clienti.",
)


def analisi_base(**kw) -> Analisi:
    dati = {"task": [task()], "interlocutori": interlocutori("P01", "P02")}
    dati.update(kw)
    return Analisi(**dati)


def senza_codici(errori: list[str]) -> None:
    for e in errori:
        assert "[" not in e and "]" not in e, e
        assert "task[" not in e.lower() and ".scadenza" not in e, e


# ── controlli ───────────────────────────────────────────────────────────
def test_analisi_corretta_nessun_errore():
    assert v.controlla(analisi_base(), TR_BASE, RUBRICA, DATA_RIUNIONE) == []


def test_citazione_tollera_maiuscole_e_punteggiatura():
    a = analisi_base(task=[task(citazione="IO PRENOTO, l'hotel... per il team!")])
    assert v.controlla(a, TR_BASE, RUBRICA, DATA_RIUNIONE) == []


def test_citazione_inventata_rifiutata_in_parole_chiare():
    a = analisi_base(task=[task(titolo="Ordinare i gadget", citazione="ordino mille penne colorate")])
    errori = v.controlla(a, TR_BASE, RUBRICA, DATA_RIUNIONE)
    assert errori == ["Task «Ordinare i gadget»: la frase citata non si trova nella registrazione"]
    senza_codici(errori)


def test_id_fuori_rubrica():
    a = analisi_base(task=[task(assegnatario="P09")])
    errori = v.controlla(a, TR_BASE, RUBRICA, DATA_RIUNIONE)
    assert len(errori) == 1 and "non è nella rubrica" in errori[0]
    assert "P09" not in errori[0]


def test_scadenza_prima_della_riunione():
    a = analisi_base(task=[task(scadenza="2026-11-27")])
    errori = v.controlla(a, TR_BASE, RUBRICA, DATA_RIUNIONE)
    assert len(errori) == 1
    assert "prima della riunione" in errori[0] and "27-11-2026" in errori[0]


def test_scadenza_non_iso():
    a = analisi_base(task=[task(scadenza="10/12/2026")])
    errori = v.controlla(a, TR_BASE, RUBRICA, DATA_RIUNIONE)
    assert len(errori) == 1 and "non è una data valida" in errori[0]


def test_scadenza_il_giorno_della_riunione_va_bene():
    a = analisi_base(task=[task(scadenza=DATA_RIUNIONE)])
    assert v.controlla(a, TR_BASE, RUBRICA, DATA_RIUNIONE) == []


def test_almeno_un_task():
    errori = v.controlla(analisi_base(task=[]), TR_BASE, RUBRICA, DATA_RIUNIONE)
    assert len(errori) == 1 and "compito" in errori[0].lower()


def test_segmento_inesistente():
    a = analisi_base(interlocutori=interlocutori("P01", "P02") + [Interlocutore(segmento=9, persona_id="P01")])
    errori = v.controlla(a, TR_BASE, RUBRICA, DATA_RIUNIONE)
    assert len(errori) == 1 and "9" in errori[0] and "non esiste" in errori[0]


def test_null_diventa_nessuna_scadenza():
    a = analisi_base(task=[task(scadenza="null"), task(titolo="Altro", scadenza=" N/A ")])
    pulita, errori = v.valida(a, TR_BASE, RUBRICA, DATA_RIUNIONE)
    assert [t.scadenza for t in pulita.task] == [None, None]
    assert errori == []


def test_valida_non_modifica_l_originale():
    a = analisi_base(task=[task(scadenza="null")])
    v.valida(a, TR_BASE, RUBRICA, DATA_RIUNIONE)
    assert a.task[0].scadenza == "null"


# ── interlocutori ──────────────────────────────────────────────────────
def test_sono_x_indica_chi_parla():
    a = analisi_base(interlocutori=interlocutori("P03", "P01"))
    corretta = v.correggi_interlocutori(a, TR_BASE, RUBRICA)
    assert [i.persona_id for i in corretta.interlocutori] == ["P01", "P02"]


def test_chi_e_chiamato_per_nome_non_parla():
    tr = trascrizione("Sono Luca.", "Perfetto. Marco, i campioni dei prodotti?")
    a = Analisi(task=[], interlocutori=interlocutori("P01", "P03"))
    corretta = v.correggi_interlocutori(a, tr, RUBRICA)
    assert corretta.interlocutori[1].persona_id == NON_IDENTIFICATO


def test_segmenti_mancanti_completati():
    tr = trascrizione("Sono Luca.", "Va bene.", "Sono Giulia.")
    a = Analisi(task=[], interlocutori=[Interlocutore(segmento=2, persona_id="P04")])
    corretta = v.correggi_interlocutori(a, tr, RUBRICA)
    assert [(i.segmento, i.persona_id) for i in corretta.interlocutori] == [
        (1, "P01"), (2, "P04"), (3, "P02")]


def test_segmento_mancante_senza_presentazione_non_identificato():
    tr = trascrizione("Sono Luca.", "Va bene.")
    a = Analisi(task=[], interlocutori=[Interlocutore(segmento=1, persona_id="P01")])
    corretta = v.correggi_interlocutori(a, tr, RUBRICA)
    assert corretta.interlocutori[1].persona_id == NON_IDENTIFICATO


def test_ci_sono_non_e_una_presentazione():
    tr = trascrizione("Alla fiera ci sono Giulia e Marco.")
    a = Analisi(task=[], interlocutori=interlocutori("P01"))
    assert v.correggi_interlocutori(a, tr, RUBRICA).interlocutori[0].persona_id == "P01"


# ── omonimi ────────────────────────────────────────────────────────────
def test_omonimo_nome_ambiguo_non_riconosciuto():
    tr = trascrizione("Sono Marco, della logistica.")
    a = Analisi(task=[], interlocutori=interlocutori("P03"))
    corretta = v.correggi_interlocutori(a, tr, RUBRICA_OMONIMI)
    assert corretta.interlocutori[0].persona_id == NON_IDENTIFICATO


def test_omonimo_cognome_detto():
    tr = trascrizione("Sono Marco Verdi, degli acquisti.")
    a = Analisi(task=[], interlocutori=interlocutori("P03"))
    corretta = v.correggi_interlocutori(a, tr, RUBRICA_OMONIMI)
    assert corretta.interlocutori[0].persona_id == "P06"


def test_omonimo_un_solo_invitato():
    tr = trascrizione("Sono Marco, della logistica.")
    a = Analisi(task=[], interlocutori=interlocutori(NON_IDENTIFICATO))
    corretta = v.correggi_interlocutori(a, tr, RUBRICA_OMONIMI, invitati=["P01", "P03"])
    assert corretta.interlocutori[0].persona_id == "P03"


def test_omonimo_chiamato_per_nome():
    tr = trascrizione("Marco, i campioni?")
    a = Analisi(task=[], interlocutori=interlocutori("P06"))
    corretta = v.correggi_interlocutori(a, tr, RUBRICA_OMONIMI)
    assert corretta.interlocutori[0].persona_id == NON_IDENTIFICATO


def test_omonimo_chiamato_con_cognome_l_altro_puo_parlare():
    tr = trascrizione("Marco Bianchi, i campioni?")
    a = Analisi(task=[], interlocutori=interlocutori("P06"))
    corretta = v.correggi_interlocutori(a, tr, RUBRICA_OMONIMI)
    assert corretta.interlocutori[0].persona_id == "P06"


def test_senza_omonimi_come_prima():
    tr = trascrizione("Sono Marco, della logistica.")
    a = Analisi(task=[], interlocutori=interlocutori(NON_IDENTIFICATO))
    assert v.correggi_interlocutori(a, tr, RUBRICA).interlocutori[0].persona_id == "P03"


# ── impegno a voce ─────────────────────────────────────────────────────
def _impegno(tr, a, rubrica=RUBRICA, **kw):
    return v.applica_impegno(a, tr, rubrica, **kw).task[0].assegnatario_id


def test_impegno_chi_parla():
    assert _impegno(TR_BASE, analisi_base()) == "P01"


def test_impegno_nominato():
    tr = trascrizione("Sono Luca.", "Marco, entro venerdì trova un fornitore alternativo.")
    a = Analisi(task=[task(titolo="Fornitore", assegnatario="P03", citazione="trova un fornitore alternativo")],
                interlocutori=interlocutori("P01", "P01"))
    assert _impegno(tr, a) == "P03"


def test_impegno_interlocutore_sbagliato():
    a = analisi_base(task=[task(assegnatario="P02")])
    assert _impegno(TR_BASE, a) == NON_IDENTIFICATO


def test_impegno_citazione_assente():
    a = analisi_base(task=[task(citazione="ordino mille penne colorate")])
    assert _impegno(TR_BASE, a) == NON_IDENTIFICATO


def test_impegno_frase_impersonale():
    tr = trascrizione("Sono Luca. Bisogna prenotare l'hotel per il team.")
    a = Analisi(task=[task(citazione="Bisogna prenotare l'hotel")], interlocutori=interlocutori("P01"))
    assert _impegno(tr, a) == NON_IDENTIFICATO


def test_impegno_eh_si_impersonale():
    tr = trascrizione("Sono Luca. Eh, sì, l'hotel va prenotato.")
    a = Analisi(task=[task(citazione="Eh, sì, l'hotel va prenotato")], interlocutori=interlocutori("P01"))
    assert _impegno(tr, a) == NON_IDENTIFICATO


def test_impegno_citazione_a_cavallo_di_due_segmenti():
    tr = trascrizione("Sono Giulia. Allora io preparo", "la lista dei clienti VIP entro venerdì.")
    a = Analisi(task=[task(titolo="Lista VIP", assegnatario="P02",
                           citazione="io preparo la lista dei clienti VIP")],
                interlocutori=interlocutori("P02", NON_IDENTIFICATO))
    assert _impegno(tr, a) == "P02"


def test_impegno_nome_nel_segmento_precedente():
    tr = trascrizione("Sono Luca. Marco, chiami tu il fornitore?", "Sì, lo chiamo io domani.")
    a = Analisi(task=[task(titolo="Chiamare il fornitore", assegnatario="P03",
                           citazione="lo chiamo io domani")],
                interlocutori=interlocutori("P01", NON_IDENTIFICATO))
    assert _impegno(tr, a) == "P03"


def test_impegno_presentazione_nel_segmento_precedente_non_conta():
    tr = trascrizione("Sono Marco, della logistica.", "Io prenoto l'hotel per il team.")
    a = Analisi(task=[task(assegnatario="P03", citazione="Io prenoto l'hotel")],
                interlocutori=interlocutori("P03", "P01"))
    assert _impegno(tr, a) == NON_IDENTIFICATO


def test_impegno_omonimo_chiamato_per_nome():
    tr = trascrizione("Sono Luca. Marco, chiami tu il fornitore?")
    a = Analisi(task=[task(titolo="Chiamare", assegnatario="P03", citazione="chiami tu il fornitore")],
                interlocutori=interlocutori("P01"))
    assert _impegno(tr, a, RUBRICA_OMONIMI) == NON_IDENTIFICATO
    assert _impegno(tr, a, RUBRICA_OMONIMI, invitati=["P01", "P03"]) == "P03"


# ── dopo i tentativi ───────────────────────────────────────────────────
def test_scadenza_non_valida_diventa_buco():
    a = analisi_base(task=[task(scadenza="2026-11-27"), task(titolo="Altro", scadenza="domani")])
    chiusa, frasi = v.chiudi_dubbi(a, TR_BASE, RUBRICA, DATA_RIUNIONE)
    assert [t.scadenza for t in chiusa.task] == [None, None]
    assert frasi == []


def test_da_controllare_in_parole_chiare():
    a = analisi_base(task=[task(titolo="Ordinare i gadget", citazione="ordino mille penne colorate",
                                scadenza="2026-11-01")])
    chiusa, frasi = v.chiudi_dubbi(a, TR_BASE, RUBRICA, DATA_RIUNIONE)
    assert frasi == ["Task «Ordinare i gadget»: la frase citata non si trova nella registrazione"]
    assert chiusa.task[0].titolo == "Ordinare i gadget"   # non scartato: decide una persona
    for f in frasi:
        assert "[" not in f and "task[" not in f


def test_dopo_i_tentativi_persona_sconosciuta_diventa_non_identificato():
    a = analisi_base(task=[task(assegnatario="P09")])
    chiusa, frasi = v.chiudi_dubbi(a, TR_BASE, RUBRICA, DATA_RIUNIONE)
    assert chiusa.task[0].assegnatario_id == NON_IDENTIFICATO
    assert len(frasi) == 1 and "rubrica" in frasi[0]


# ── controllo della sintesi ────────────────────────────────────────────
VERBALE = Verbale(
    partecipanti=["Luca Moretti", "Giulia Ferri"],
    task=["Inviare gli inviti — Giulia Ferri — 05-12-2026",
          "Prenotare l'hotel — Luca Moretti — 2026-12-10"],
    rischi=["Campioni in ritardo (alto)"],
    decisioni=["Allestimento confermato per il 15 dicembre 2026"],
)


def test_sintesi_date_giuste_nei_tre_formati():
    s = ("Giulia invia gli inviti entro il 5 dicembre 2026. Luca prenota l'hotel entro il 2026-12-10. "
         "L'allestimento è fissato al 15/12/2026.")
    testo, scartate = v.controlla_sintesi(s, VERBALE, RUBRICA)
    assert scartate == []
    assert "05-12-2026" in testo and "10-12-2026" in testo and "15-12-2026" in testo
    assert "2026-12-10" not in testo


def test_sintesi_data_non_nel_verbale():
    s = "Giulia invia gli inviti. Il catalogo arriva il 12-10-2026."
    testo, scartate = v.controlla_sintesi(s, VERBALE, RUBRICA)
    assert scartate == ["Il catalogo arriva il 12-10-2026."]
    assert testo == "Giulia invia gli inviti."


def test_sintesi_entro_il_2026():
    s = "Tutto va chiuso entro il 2026. Nel 2026 si cresce. Luca prenota l'hotel."
    testo, scartate = v.controlla_sintesi(s, VERBALE, RUBRICA)
    assert scartate == ["Tutto va chiuso entro il 2026.", "Nel 2026 si cresce."]
    assert testo == "Luca prenota l'hotel."


def test_sintesi_fiera_di_milano_2026_resta():
    s = "Si prepara la Fiera di Milano 2026."
    assert v.controlla_sintesi(s, VERBALE, RUBRICA) == (s, [])


def test_sintesi_giorno_senza_anno():
    s = "Gli inviti partono il 5 dicembre. La consegna è il 12 ottobre. Poi il 12/10 si vede."
    testo, scartate = v.controlla_sintesi(s, VERBALE, RUBRICA)
    assert scartate == ["La consegna è il 12 ottobre.", "Poi il 12/10 si vede."]
    assert testo == "Gli inviti partono il 5 dicembre."


def test_sintesi_nome_non_citato():
    s = "Giulia invia gli inviti. Marco Bianchi cerca un fornitore."
    testo, scartate = v.controlla_sintesi(s, VERBALE, RUBRICA)
    assert scartate == ["Marco Bianchi cerca un fornitore."]
    assert testo == "Giulia invia gli inviti."


def test_sintesi_stato_dell_evento_messo_da_parte():
    s = "Giulia invia gli inviti. L'evento è a rischio. Il semaforo è verde. Siamo quasi pronti."
    testo, scartate = v.controlla_sintesi(s, VERBALE, RUBRICA)
    assert testo == "Giulia invia gli inviti."
    assert len(scartate) == 3
    assert v.motivo_frase("L'evento è a rischio.", VERBALE, RUBRICA) != ""
    assert v.motivo_frase("Giulia invia gli inviti.", VERBALE, RUBRICA) == ""


# ── casi aggiuntivi ────────────────────────────────────────────────────
def test_interlocutore_vuoto_diventa_non_identificato():
    tr = trascrizione("Sono Luca. Io prenoto l'hotel per il team.", "Va bene.")
    a = Analisi(task=[task()], interlocutori=[Interlocutore(segmento=1, persona_id="P01"),
                                             Interlocutore(segmento=2, persona_id="null")])
    pulita, errori = v.valida(a, tr, RUBRICA, DATA_RIUNIONE)
    assert pulita.interlocutori[1].persona_id == NON_IDENTIFICATO
    assert errori == []


def test_assegnatario_vuoto_diventa_non_identificato():
    a = analisi_base(task=[task(assegnatario="")])
    pulita, errori = v.valida(a, TR_BASE, RUBRICA, DATA_RIUNIONE)
    assert pulita.task[0].assegnatario_id == NON_IDENTIFICATO
    assert errori == []


def test_segmento_inesistente_corretto_senza_frase_da_controllare():
    a = analisi_base(interlocutori=interlocutori("P01", "P02") + [Interlocutore(segmento=9, persona_id="P01")])
    chiusa, frasi = v.chiudi_dubbi(a, TR_BASE, RUBRICA, DATA_RIUNIONE)
    assert [i.segmento for i in chiusa.interlocutori] == [1, 2]
    assert frasi == []


def test_impersonale_solo_parole_intere():
    # "qualcunoX" o "bisognava" non sono le parole impersonali: chi parla resta il responsabile
    tr = trascrizione("Sono Luca. Io prenoto l'hotel, bisognava farlo ieri.")
    a = Analisi(task=[task(citazione="Io prenoto l'hotel, bisognava farlo ieri")],
                interlocutori=interlocutori("P01"))
    assert _impegno(tr, a) == "P01"


def test_impersonali_tutte():
    for frase in ("Qualcuno prenota l'hotel", "Si deve prenotare l'hotel", "Andrebbe prenotato l'hotel",
                  "Sarebbe da prenotare l'hotel"):
        tr = trascrizione(f"Sono Luca. {frase}.")
        a = Analisi(task=[task(citazione=frase)], interlocutori=interlocutori("P01"))
        assert _impegno(tr, a) == NON_IDENTIFICATO, frase


def test_citazione_simile_sopra_soglia_accettata():
    # Whisper e il modello differiscono di una parola: somiglianza >= 0,8 sul testo normalizzato
    a = analisi_base(task=[task(citazione="io prenoto l'hotel per tutto il team entro il 10 dicembre")])
    assert v.controlla(a, TR_BASE, RUBRICA, DATA_RIUNIONE) == []


def test_da_controllare_senza_codici_interni():
    a = analisi_base(task=[task(assegnatario="P09", citazione="frase che non esiste proprio")],
                     domande_aperte=[{"domanda": "Chi sente la tipografia?", "responsabile_id": "P09",
                                      "citazione": "tipografia"}])
    _, frasi = v.chiudi_dubbi(a, TR_BASE, RUBRICA, DATA_RIUNIONE)
    assert frasi
    for f in frasi:
        assert "P09" not in f and "[" not in f and "]" not in f and "responsabile_id" not in f


def test_sintesi_solo_anno_altre_forme():
    s = ("Il catalogo va chiuso entro fine 2026. Le vendite crescono entro la fine del 2026. "
         "Si riparte all'inizio del 2027. Luca prenota l'hotel.")
    testo, scartate = v.controlla_sintesi(s, VERBALE, RUBRICA)
    assert len(scartate) == 3
    assert testo == "Luca prenota l'hotel."


def test_sintesi_parola_comune_uguale_a_un_cognome_resta():
    # "greco" scritto minuscolo è un aggettivo, non la persona della rubrica
    s = "Per la cena si sceglie un menù greco."
    assert v.controlla_sintesi(s, VERBALE, RUBRICA) == (s, [])


def test_sintesi_cognome_non_citato():
    s = "Ferri invia gli inviti. Greco segue i clienti."
    testo, scartate = v.controlla_sintesi(s, VERBALE, RUBRICA)
    assert scartate == ["Greco segue i clienti."]
    assert testo == "Ferri invia gli inviti."


def test_sintesi_data_estesa_con_giorno_della_settimana():
    s = "Giulia invia gli inviti entro sabato 5 dicembre 2026."
    testo, scartate = v.controlla_sintesi(s, VERBALE, RUBRICA)
    assert scartate == []
    assert "05-12-2026" in testo


def test_sintesi_vuota():
    assert v.controlla_sintesi("", VERBALE, RUBRICA) == ("", [])


# ── correzioni dopo la verifica ────────────────────────────────────────
def test_citazione_con_plurale_o_genere_diverso_accettata():
    tr = trascrizione("Sono Stefano. Chiamo i fornitori lunedì.", "Le brochure sono pronte.",
                      "Io mando gli inviti domani.")
    a = Analisi(task=[task(titolo="Chiamare il fornitore", assegnatario="P05",
                           citazione="Chiamo il fornitore lunedì"),
                      task(titolo="Brochure", assegnatario=NON_IDENTIFICATO,
                           citazione="Le brochures sono pronti"),
                      task(titolo="Inviti", assegnatario=NON_IDENTIFICATO,
                           citazione="Mandiamo gli invito domani")],
                interlocutori=interlocutori("P05", NON_IDENTIFICATO, NON_IDENTIFICATO))
    pulita, errori = v.valida(a, tr, RUBRICA, DATA_RIUNIONE)
    assert errori == []
    assert pulita.task[0].assegnatario_id == "P05"


def test_citazione_dentro_una_parola_non_conta():
    tr = trascrizione("Il fornitore non è soddisfatto.")
    a = Analisi(task=[task(titolo="Fatto", assegnatario=NON_IDENTIFICATO, citazione="fatto")],
                interlocutori=interlocutori(NON_IDENTIFICATO))
    assert v.controlla(a, tr, RUBRICA, DATA_RIUNIONE) == [
        "Task «Fatto»: la frase citata non si trova nella registrazione"]


def test_due_presentazioni_nello_stesso_segmento_resta_quella_del_modello():
    tr = trascrizione("Sono Luca, per me è tutto. Sono Giulia, mando io gli inviti ai clienti.")
    a = Analisi(task=[task(titolo="Inviti", assegnatario="P02",
                           citazione="mando io gli inviti ai clienti")],
                interlocutori=interlocutori("P02"))
    pulita, errori = v.valida(a, tr, RUBRICA, DATA_RIUNIONE)
    assert errori == []
    assert pulita.interlocutori[0].persona_id == "P02"
    assert pulita.task[0].assegnatario_id == "P02"


def test_due_presentazioni_e_modello_fuori_da_loro_non_identificato():
    tr = trascrizione("Sono Luca, per me è tutto. Sono Giulia, mando io gli inviti ai clienti.")
    a = Analisi(task=[], interlocutori=interlocutori("P03"))
    corretta = v.correggi_interlocutori(a, tr, RUBRICA)
    assert corretta.interlocutori[0].persona_id == NON_IDENTIFICATO


def test_impegno_presentazione_nello_stesso_segmento_conta():
    # il modello dice che parla Luca (presentato), il compito è di Giulia, che si presenta lì
    tr = trascrizione("Sono Luca, per me è tutto. Sono Giulia, mando io gli inviti ai clienti.")
    a = Analisi(task=[task(titolo="Inviti", assegnatario="P02",
                           citazione="mando io gli inviti ai clienti")],
                interlocutori=interlocutori("P01"))
    pulita, _ = v.valida(a, tr, RUBRICA, DATA_RIUNIONE)
    assert pulita.interlocutori[0].persona_id == "P01"
    assert pulita.task[0].assegnatario_id == "P02"


def test_elenco_con_sono_non_e_una_presentazione():
    for frase in ("Buongiorno a tutti, oggi gli assenti sono Marco ed Elena. Io prenoto l'hotel.",
                  "I responsabili sono Marco e Giulia. Io prenoto l'hotel.",
                  "Gli unici che mancano sono Marco ed Elena. Io prenoto l'hotel."):
        tr = trascrizione(frase)
        a = Analisi(task=[task(citazione="Io prenoto l'hotel")], interlocutori=interlocutori("P01"))
        pulita, _ = v.valida(a, tr, RUBRICA, DATA_RIUNIONE)
        assert pulita.interlocutori[0].persona_id == "P01", frase
        assert pulita.task[0].assegnatario_id == "P01", frase


def test_presentazioni_in_testa_alla_frase_valgono_ancora():
    for frase, atteso in (("Buongiorno a tutti sono Luca.", "P01"), ("Io sono Marco.", "P03"),
                          ("Ciao Luca, sono Giulia.", "P02"), ("Allora sono Elena.", "P04"),
                          ("Mi chiamo Stefano.", "P05"), ("Sono Marco, della logistica.", "P03")):
        a = Analisi(task=[], interlocutori=interlocutori(NON_IDENTIFICATO))
        corretta = v.correggi_interlocutori(a, trascrizione(frase), RUBRICA)
        assert corretta.interlocutori[0].persona_id == atteso, frase


def test_sintesi_date_in_altre_forme_messe_da_parte():
    verbale = Verbale(task=["Inviare gli inviti — Giulia Ferri — 05-12-2026",
                            "Prenotare l'hotel — Luca Moretti — 10-12-2026"])
    for frase in ("Il catalogo arriva il 12-10.", "Il catalogo arriva il 12.10.",
                  "Giulia invia gli inviti entro il 5 dicembre del 2027.",
                  "Giulia invia gli inviti il 5/12/27.", "Il catalogo arriva il 12 ott. 2026.",
                  "Il catalogo arriva il 12 ott."):
        testo, scartate = v.controlla_sintesi(frase, verbale, RUBRICA)
        assert scartate == [frase] and testo == "", frase
        assert v.motivo_frase(frase, verbale, RUBRICA), frase


def test_sintesi_date_giuste_in_altre_forme_riscritte_o_tenute():
    verbale = Verbale(task=["Inviare gli inviti — Giulia Ferri — 05-12-2026"])
    testo, scartate = v.controlla_sintesi("Giulia invia gli inviti entro il 5 dicembre del 2026.",
                                          verbale, RUBRICA)
    assert scartate == [] and testo == "Giulia invia gli inviti entro il 05-12-2026."
    testo, scartate = v.controlla_sintesi("Giulia invia gli inviti il 5 dic. 2026.", verbale, RUBRICA)
    assert scartate == [] and testo == "Giulia invia gli inviti il 05-12-2026."
    assert v.controlla_sintesi("Gli inviti partono il 5-12.", verbale, RUBRICA)[1] == []


def test_sintesi_pronto_o_a_rischio_di_un_compito_resta():
    for frase in ("Le brochure sono pronte per Giulia.", "I campioni sono a rischio di ritardo."):
        assert v.motivo_frase(frase, VERBALE, RUBRICA) == "", frase
    for frase in ("La fiera è pronta.", "Siamo a rischio.", "È tutto pronto."):
        assert "stato dell'evento" in v.motivo_frase(frase, VERBALE, RUBRICA), frase
    assert v.motivo_frase("Il Salone è pronto.", VERBALE, RUBRICA, nome_evento="Salone del Gusto")


def test_trascrizione_senza_segmenti_come_un_segmento():
    tr = Trascrizione(segmenti=[], testo_completo="Buongiorno, sono Luca. Io prenoto l'hotel per il team.")
    a = Analisi(task=[task()], interlocutori=interlocutori("P01"))
    pulita, errori = v.valida(a, tr, RUBRICA, DATA_RIUNIONE)
    assert errori == []
    assert [(i.segmento, i.persona_id) for i in pulita.interlocutori] == [(1, "P01")]
    assert pulita.task[0].assegnatario_id == "P01"
    chiusa, frasi = v.chiudi_dubbi(pulita, tr, RUBRICA, DATA_RIUNIONE)
    assert frasi == [] and chiusa.interlocutori[0].persona_id == "P01"


# ── voci «frase» (una funzione per pipeline e revisione) ───────────────
def test_voci_frase_nuove_numerate_dopo_le_altre():
    from agenti.stato import Accantonato
    altra = Accantonato(id="A1", tipo="task", titolo="Doppione", motivo="già nel piano")
    nuove = [("Lo stato è buono.", "parla dello stato."), ("Lo stato è buono.", "di nuovo"),
             ("  ", "vuota"), ("Il gruppo lavora.", "")]
    voci, righe = v.voci_frase([altra], "Si sono decisi i compiti.", nuove)
    assert voci[0] == altra
    frasi = [a for a in voci if a.tipo == "frase"]
    assert [(a.id, a.titolo) for a in frasi] == [("A2", "Lo stato è buono."), ("A3", "Il gruppo lavora.")]
    assert all(a.riga == {"frase": a.titolo} and a.decisione == "" for a in frasi)
    assert frasi[0].motivo == ("Frase della sintesi messa da parte: parla dello stato. "
                               "Decidi tu se tenerla.")
    assert "non si ritrova nei dati della riunione" in frasi[1].motivo
    assert righe == [
        "Frase della sintesi messa da parte: «Lo stato è buono.» (parla dello stato).",
        "Frase della sintesi messa da parte: «Il gruppo lavora.» (non si ritrova nei dati della riunione).",
    ]


def test_voci_frase_tengono_id_e_decisioni_delle_voci_di_prima():
    from agenti.stato import Accantonato
    tenuta = Accantonato(id="A4", tipo="frase", titolo="Il gruppo lavora.", motivo="x",
                         riga={"frase": "Il gruppo lavora."}, decisione="tieni")
    stessa = Accantonato(id="A2", tipo="frase", titolo="Lo stato è buono.", motivo="vecchio",
                         riga={"frase": "Lo stato è buono."})
    tolta = Accantonato(id="A3", tipo="frase", titolo="Frase sparita.", motivo="x",
                        riga={"frase": "Frase sparita."})
    voci, righe = v.voci_frase([stessa, tolta, tenuta], "Altro.", [("Lo stato è buono.", "stato"),
                                                                ("Frase nuova.", "data")])
    assert [(a.id, a.titolo, a.decisione) for a in voci] == [
        ("A2", "Lo stato è buono.", ""), ("A4", "Il gruppo lavora.", "tieni"), ("A5", "Frase nuova.", "")]
    assert len(righe) == 2
    # la sintesi nuova contiene la frase tenuta: la voce non serve più
    voci, _ = v.voci_frase([tenuta], "Il gruppo lavora.", [])
    assert voci == []
