"""Pipeline: dalla registrazione alla Proposta, senza scrivere file e senza inviare email.

Date fisse. Con RIUNIONE_NODI_FINTI=1 trascrittore, analista, contenuti e riassunto usano i dati
di prova; validatore, Project Manager e semaforo restano veri. Il modello è sempre finto.
"""
from __future__ import annotations

import json

import numpy as np
import pytest

from agenti import audio, llm, pipeline
from agenti.stato import (Analisi, AggiornamentiPM, RispostaEmail, RispostaSintesi,
                          Trascrizione)
from tests.conftest import CARTELLA_FIXTURES, RISCHI_VUOTI, TASK_VUOTI

DATA = "2026-11-20"   # con questa data le scadenze della fixture restano valide


def _trascrizione() -> Trascrizione:
    testo = (CARTELLA_FIXTURES / "trascrizione_riunione1.json").read_text(encoding="utf-8")
    return Trascrizione.model_validate_json(testo)


def _analisi() -> Analisi:
    testo = (CARTELLA_FIXTURES / "analisi_riunione1.json").read_text(encoding="utf-8")
    return Analisi.model_validate_json(testo)


def _wav() -> list[tuple[bytes, str]]:
    return [(audio.a_wav(np.zeros(16000, dtype=np.float32)), "prova.wav")]


def _trascrittore_finto(audio_in, rubrica):
    return _trascrizione()


class ModelloPerSchema:
    """Modello finto che risponde in base allo schema richiesto (registra gli schemi)."""

    def __init__(self, sintesi="La riunione ha fissato i compiti.", errore_sintesi=None):
        self.sintesi = sintesi
        self.errore_sintesi = errore_sintesi
        self.schemi: list[type] = []

    def __call__(self, sistema, utente, schema, *args, **kwargs):
        self.schemi.append(schema)
        if schema is Analisi:
            return _analisi()
        if schema is AggiornamentiPM:
            return AggiornamentiPM()
        if schema is RispostaEmail:
            return RispostaEmail(oggetto="Invito", corpo="Gentile [Nome cliente], la invitiamo.")
        if schema is RispostaSintesi:
            if self.errore_sintesi:
                raise self.errore_sintesi
            return RispostaSintesi(sintesi=self.sintesi)
        raise AssertionError(f"schema inatteso {schema}")


# ── con i nodi finti ────────────────────────────────────────────────────
def test_proposta_completa_con_nodi_finti_senza_scrivere(dati, monkeypatch):
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    passi: list[str] = []
    p = pipeline.esegui(None, DATA, avanzamento=passi.append)

    assert p.id_riunione == "R20261120"
    assert p.data == DATA
    assert p.trascrizione is not None and p.trascrizione.segmenti
    assert p.modifiche.task_nuovi, "i task della riunione diventano task nuovi"
    assert p.semaforo is not None and p.semaforo.livello in {"PRONTO", "A_RISCHIO", "NON_PRONTO"}
    assert p.verbale.sintesi.strip()
    assert p.verbale.task
    assert p.base_sintesi
    assert p.presenti == ["P01", "P02", "P03"]
    assert any(b.tipo == "task" for b in p.bozze), "il task email ha la sua bozza"
    assert set(pipeline.PASSI) <= set(p.tempi)
    assert all(v >= 0 for v in p.tempi.values())

    # nessuna scrittura e nessun invio
    assert (dati / "task.csv").read_text(encoding="utf-8-sig") == TASK_VUOTI
    assert (dati / "rischi.csv").read_text(encoding="utf-8-sig") == RISCHI_VUOTI
    assert not (dati / "riunioni").exists()
    assert not (dati / "demo_cache").exists()
    assert list((dati.parent / "outbox").iterdir()) == []


def test_ordine_dei_passi(dati, monkeypatch):
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    passi: list[str] = []
    pipeline.esegui(None, DATA, avanzamento=passi.append)
    assert passi == list(pipeline.PASSI)
    assert passi[0] == "Conversione dell'audio"
    assert passi.index("Trascrizione") < passi.index("Analisi") < passi.index("Project Manager")
    assert passi.index("Project Manager") < passi.index("Bozze e semaforo") < passi.index("Riassunto")


def test_id_riunione_con_ora_e_unico(dati, monkeypatch):
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    assert pipeline.esegui(None, DATA, "10:30").id_riunione == "R202611201030"
    (dati / "riunioni").mkdir()
    (dati / "riunioni" / "R20261120.json").write_text("{}", encoding="utf-8")
    assert pipeline.esegui(None, DATA).id_riunione == "R20261120-2"


def test_semaforo_non_conta_gli_accantonati_non_decisi(dati, monkeypatch):
    """Un task messo da parte (compito doppio) non entra nel semaforo finché nessuno decide."""
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    p = pipeline.esegui(None, DATA)
    assert all(a.decisione == "" for a in p.modifiche.accantonati)
    for a in p.modifiche.accantonati:
        if a.riga.get("id"):
            assert a.riga["id"] not in " ".join(p.verbale.task)


# ── errori ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("data", ["", "03-12-2026", "domani"])
def test_data_della_riunione_obbligatoria(dati, monkeypatch, data):
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    with pytest.raises(pipeline.PipelineErrore, match="data della riunione"):
        pipeline.esegui(None, data)


def test_senza_audio_e_senza_nodi_finti(dati):
    with pytest.raises(pipeline.PipelineErrore, match="audio"):
        pipeline.esegui(None, DATA)


def test_audio_illeggibile_errore_leggibile(dati):
    with pytest.raises(audio.AudioErrore):
        pipeline.esegui([(b"non sono un audio", "nota.m4a")], DATA)


def test_trascrizione_vuota(dati):
    with pytest.raises(pipeline.PipelineErrore, match="parol"):
        pipeline.esegui(_wav(), DATA, trascrittore=lambda a, r: Trascrizione())


def test_errore_del_modello_mostrato(dati, modello_finto):
    finto = modello_finto(llm.LLMErrore("Il modello non risponde: riprova tra qualche minuto."))
    with pytest.raises(llm.LLMErrore, match="non risponde"):
        pipeline.esegui(_wav(), DATA, chiedi=finto, trascrittore=_trascrittore_finto)
    assert (dati / "task.csv").read_text(encoding="utf-8-sig") == TASK_VUOTI


# ── con il modello finto (nodi veri) ────────────────────────────────────
def test_frasi_della_sintesi_tolte_vanno_da_verificare(dati):
    finto = ModelloPerSchema(sintesi="L'evento è a rischio per il semaforo. "
                                     "Si sono decisi i compiti della fiera.")
    p = pipeline.esegui(_wav(), DATA, chiedi=finto, trascrittore=_trascrittore_finto)
    assert "semaforo" not in p.verbale.sintesi
    assert any("semaforo" in r for r in p.da_verificare)
    frasi = [a for a in p.modifiche.accantonati if a.tipo == "frase"]
    assert frasi and frasi[0].motivo and frasi[0].decisione == ""
    assert Analisi in finto.schemi and RispostaSintesi in finto.schemi


def test_errore_della_sintesi_non_ferma_la_proposta(dati):
    finto = ModelloPerSchema(errore_sintesi=llm.LLMErrore("Il modello non risponde."))
    p = pipeline.esegui(_wav(), DATA, chiedi=finto, trascrittore=_trascrittore_finto)
    assert p.verbale.sintesi == ""
    assert any("sintesi" in r.lower() and "non risponde" in r for r in p.da_verificare)
    assert p.semaforo is not None


def test_bozza_per_task_email_citato_non_ancora_inviato(dati, monkeypatch):
    """Un task email già aperto e citato di nuovo riceve la bozza se l'email non è partita."""
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    riga = ("T001;Inviare email di invito ai clienti VIP;;P02;2026-12-05;aperto;email;;R1;"
            "2026-11-13;;;\n")
    (dati / "task.csv").write_text(TASK_VUOTI + riga, encoding="utf-8-sig")
    finto = ModelloPerSchema()
    p = pipeline.esegui(None, DATA, chiedi=finto)
    assert "T001" in p.modifiche.task_citati
    assert any(b.tipo == "task" and b.rif_id == "T001" for b in p.bozze)

    # se il verbale di una riunione approvata dice che l'email è partita: niente bozza
    (dati / "riunioni").mkdir()
    (dati / "riunioni" / "R20261113.json").write_text(
        json.dumps({"email_partite": ["T001"]}), encoding="utf-8")
    p2 = pipeline.esegui(None, DATA, chiedi=ModelloPerSchema())
    assert not any(b.rif_id == "T001" for b in p2.bozze)


# ── analizza_riunione: trascrizione pronta, audio in memoria, parametri ──────
def _istantanea(cartella) -> dict[str, bytes]:
    """Tutti i file sotto la cartella, con il loro contenuto (per dire "nessun file scritto")."""
    return {str(p.relative_to(cartella)): p.read_bytes()
            for p in sorted(cartella.rglob("*")) if p.is_file()}


def test_trascrizione_pronta_senza_whisper(dati, monkeypatch):
    """Con una Trascrizione già pronta non si converte né si trascrive niente."""
    from datetime import date
    from agenti import trascrittore

    def vietato(*a, **k):
        raise AssertionError("non doveva trascrivere")
    monkeypatch.setattr(trascrittore, "trascrivi", vietato)
    monkeypatch.setattr(audio, "converti_parti", vietato)
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    t = _trascrizione()
    p = pipeline.analizza_riunione(t, date(2026, 11, 20), "09:15", "R-PROVA")
    assert p.id_riunione == "R-PROVA"
    assert p.data == DATA and p.ora == "09:15"
    assert p.trascrizione == t
    assert p.modifiche.task_nuovi and p.semaforo is not None
    assert set(pipeline.PASSI) <= set(p.tempi)


def test_audio_in_memoria_va_al_trascrittore(dati):
    ricevuto = {}

    def trascrittore_finto(segnale, rubrica):
        ricevuto["segnale"], ricevuto["rubrica"] = segnale, rubrica
        return _trascrizione()
    segnale = np.zeros(1600, dtype=np.float32)
    p = pipeline.analizza_riunione(segnale, DATA, "", "R1", chiedi=ModelloPerSchema(),
                                   trascrittore=trascrittore_finto)
    assert ricevuto["segnale"] is segnale
    assert [x.id for x in ricevuto["rubrica"]] == ["P01", "P02", "P03", "P04", "P05"]
    assert p.modifiche.task_nuovi


def test_rubrica_passata_come_parametro(dati):
    """La rubrica passata vale al posto di quella salvata (per esempio: dopo un'aggiunta)."""
    from agenti import archivio
    rubrica = archivio.leggi_rubrica()[:3]
    p = pipeline.analizza_riunione(_trascrizione(), DATA, "", "R1", rubrica=rubrica,
                                   chiedi=ModelloPerSchema())
    assert p.presenti == ["P01", "P02", "P03"]
    assert all(t.assegnatario_id in {"P01", "P02", "P03", "non_identificato"}
               for t in p.modifiche.task_nuovi)


def test_presenti_iniziali_voci_riconosciute_piu_confermati(dati):
    """Presenti = persone riconosciute dalle parole + chi ha confermato l'invito, senza doppioni
    e senza voci non riconosciute; una persona fuori rubrica non entra."""
    p = pipeline.analizza_riunione(_trascrizione(), DATA, "", "R1", chiedi=ModelloPerSchema(),
                                   presenti=["P04", "P02", "P99"])
    assert p.presenti == ["P01", "P02", "P03", "P04"]
    assert "non_identificato" not in p.presenti


def test_invitati_e_calendario_arrivano_dove_servono(dati, monkeypatch):
    from agenti import analista
    visti = {}
    vero = analista.analizza

    def analizza_spia(*a, **k):
        visti.update(k)
        return vero(*a, **k)
    monkeypatch.setattr(analista, "analizza", analizza_spia)
    p = pipeline.analizza_riunione(_trascrizione(), DATA, "", "R1", chiedi=ModelloPerSchema(),
                                   invitati=["P01", "P02"], calendario_id="C007")
    assert visti["invitati"] == ["P01", "P02"]
    assert visti["data_evento"] == "2026-12-18"
    assert p.calendario_id == "C007"


def test_esegui_accetta_una_data_come_date(dati, monkeypatch):
    from datetime import date
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    assert pipeline.esegui(None, date(2026, 11, 20)).data == DATA


def test_esegui_con_trascrizione_pronta(dati):
    p = pipeline.esegui(None, DATA, trascrizione=_trascrizione(), chiedi=ModelloPerSchema())
    assert p.modifiche.task_nuovi


def test_evento_mancante_errore_leggibile(dati):
    (dati / "progetto.json").unlink()
    with pytest.raises(pipeline.PipelineErrore, match="evento"):
        pipeline.analizza_riunione(_trascrizione(), DATA, "", "R1", chiedi=ModelloPerSchema())


# ── secondo tentativo dell'analista ──────────────────────────────────────
def _analisi_con_citazione_inventata() -> Analisi:
    a = _analisi()
    a.task[0].citazione = "parole che in questa riunione nessuno ha mai pronunciato davvero"
    return a


class ModelloConDueAnalisi(ModelloPerSchema):
    """Prima analisi con un errore, poi quella giusta (o di nuovo sbagliata)."""

    def __init__(self, *analisi, **kw):
        super().__init__(**kw)
        self.analisi = list(analisi)
        self.messaggi_analisi: list[str] = []

    def __call__(self, sistema, utente, schema, *args, **kwargs):
        if schema is Analisi:
            self.schemi.append(schema)
            self.messaggi_analisi.append(utente)
            return self.analisi.pop(0)
        return super().__call__(sistema, utente, schema, *args, **kwargs)


def test_errori_del_validatore_portano_al_secondo_tentativo(dati):
    finto = ModelloConDueAnalisi(_analisi_con_citazione_inventata(), _analisi())
    p = pipeline.analizza_riunione(_trascrizione(), DATA, "", "R1", chiedi=finto)
    assert len(finto.messaggi_analisi) == 2
    secondo = finto.messaggi_analisi[1]
    assert "Inviare email di invito ai clienti VIP" in secondo   # l'errore è elencato
    assert "risposta precedente" in secondo
    # vale il secondo tentativo: nessun dubbio sulla citazione
    assert not any("non si trova" in r for r in p.da_verificare)
    assert any(t.titolo == "Inviare email di invito ai clienti VIP" for t in p.modifiche.task_nuovi)


def test_senza_errori_un_solo_tentativo(dati):
    finto = ModelloConDueAnalisi(_analisi())
    pipeline.analizza_riunione(_trascrizione(), DATA, "", "R1", chiedi=finto)
    assert len(finto.messaggi_analisi) == 1


def test_errori_rimasti_vanno_da_verificare_in_parole_chiare(dati):
    sbagliata = _analisi_con_citazione_inventata()
    sbagliata.task[1].scadenza = "venerdì prossimo"
    finto = ModelloConDueAnalisi(sbagliata, sbagliata.model_copy(deep=True))
    p = pipeline.analizza_riunione(_trascrizione(), DATA, "", "R1", chiedi=finto)
    assert any("Inviare email di invito ai clienti VIP" in r and "non si trova" in r
               for r in p.da_verificare)
    # la scadenza non valida si toglie: diventa il buco "Quale giorno?"
    fornitore = [t for t in p.modifiche.task_nuovi if t.titolo == "Trovare un fornitore alternativo"]
    assert fornitore and fornitore[0].scadenza == ""
    testo = " ".join(p.da_verificare)
    assert "task[" not in testo and ".scadenza" not in testo


# ── semaforo, sintesi, nessuna scrittura ─────────────────────────────────
def test_semaforo_uguale_al_ricalcolo(dati):
    """Il semaforo della proposta è quello che darà il ricalcolo al passo ② senza correzioni."""
    from agenti import readiness
    p = pipeline.analizza_riunione(_trascrizione(), DATA, "", "R1", chiedi=ModelloPerSchema())
    assert p.semaforo == readiness.ricalcola(p)


def test_sintesi_troppo_lunga_frasi_messe_da_parte(dati):
    lunga = ("Si sono decisi i compiti. Si cerca un fornitore alternativo. "
             "Si prenota l'hotel. Si prepara il video.")
    finto = ModelloPerSchema(sintesi=lunga)
    p = pipeline.analizza_riunione(_trascrizione(), DATA, "", "R1", chiedi=finto)
    frasi = [a for a in p.modifiche.accantonati if a.tipo == "frase"]
    assert any("video" in a.titolo for a in frasi)
    assert "video" not in p.verbale.sintesi
    assert all(a.decisione == "" and a.motivo for a in frasi)
    ids = [a.id for a in p.modifiche.accantonati]
    assert len(ids) == len(set(ids))


def test_al_modello_della_sintesi_non_va_lo_stato(dati):
    """La sintesi riceve le righe del verbale e le novità, mai lo stato dell'evento."""
    class Spia(ModelloPerSchema):
        def __call__(self, sistema, utente, schema, *a, **k):
            if schema is RispostaSintesi:
                self.utente_sintesi = utente
            return super().__call__(sistema, utente, schema, *a, **k)
    finto = Spia()
    p = pipeline.analizza_riunione(_trascrizione(), DATA, "", "R1", chiedi=finto)
    assert p.base_sintesi
    testo = finto.utente_sintesi.lower()
    for parola in ("semaforo", "non pronto", "a rischio", "stato dell'evento"):
        assert parola not in testo


def test_nessun_file_scritto_con_il_modello_finto(dati):
    prima = _istantanea(dati.parent)
    pipeline.analizza_riunione(_trascrizione(), DATA, "", "R1", chiedi=ModelloPerSchema())
    pipeline.esegui(_wav(), DATA, chiedi=ModelloPerSchema(), trascrittore=_trascrittore_finto)
    assert _istantanea(dati.parent) == prima


def test_nessun_file_scritto_con_i_nodi_finti(dati, monkeypatch):
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    prima = _istantanea(dati.parent)
    pipeline.esegui(None, DATA)
    assert _istantanea(dati.parent) == prima


def test_errore_del_modello_frase_leggibile_con_il_passo(dati, modello_finto):
    finto = modello_finto(llm.LLMErrore("Il modello non risponde: riprova tra qualche minuto."))
    with pytest.raises(llm.LLMErrore) as info:
        pipeline.analizza_riunione(_trascrizione(), DATA, "", "R1", chiedi=finto)
    testo = str(info.value)
    assert "analisi" in testo.lower() and "non risponde" in testo
    assert "Traceback" not in testo


def test_email_partita_secondo_entrambe_le_voci_del_verbale(dati, monkeypatch):
    """Il verbale può ricordare le email partite come "email_task_inviate" o "email_partite"."""
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    riga = ("T001;Inviare email di invito ai clienti VIP;;P02;2026-12-05;aperto;email;;R1;"
            "2026-11-13;;;\n")
    (dati / "task.csv").write_text(TASK_VUOTI + riga, encoding="utf-8-sig")
    (dati / "riunioni").mkdir()
    for chiave in ("email_task_inviate", "email_partite"):
        (dati / "riunioni" / "R20261113.json").write_text(json.dumps({chiave: ["T001"]}),
                                                          encoding="utf-8")
        p = pipeline.esegui(None, DATA, chiedi=ModelloPerSchema())
        assert "T001" in p.modifiche.task_citati
        assert not any(b.rif_id == "T001" for b in p.bozze), chiave


def test_email_partite_lette_da_contenuti_senza_doppione(dati, monkeypatch):
    """La pipeline chiede a contenuti.email_task_inviate quali email sono partite (un solo lettore)."""
    from agenti import contenuti
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    riga = ("T001;Inviare email di invito ai clienti VIP;;P02;2026-12-05;aperto;email;;R1;"
            "2026-11-13;;;\n")
    (dati / "task.csv").write_text(TASK_VUOTI + riga, encoding="utf-8-sig")
    monkeypatch.setattr(contenuti, "email_task_inviate", lambda: {"T001"})
    p = pipeline.esegui(None, DATA, chiedi=ModelloPerSchema())
    assert "T001" in p.modifiche.task_citati
    assert not any(b.rif_id == "T001" for b in p.bozze)
    assert not hasattr(pipeline, "_email_gia_partite")


def test_frasi_messe_da_parte_come_al_passo_due(dati, monkeypatch):
    """Le voci «frase» si fanno con la stessa funzione della revisione e i controlli della
    sintesi ricevono il nome dell'evento, come in revisione.riscrivi_sintesi."""
    from agenti import revisione, validatore
    chiamate = []
    controlla_vero, motivo_vero = validatore.controlla_sintesi, validatore.motivo_frase

    def controlla(*a, **k):
        chiamate.append(("controlla", k.get("nome_evento")))
        return controlla_vero(*a, **k)

    def motivo(*a, **k):
        chiamate.append(("motivo", k.get("nome_evento")))
        return motivo_vero(*a, **k)
    monkeypatch.setattr(validatore, "controlla_sintesi", controlla)
    monkeypatch.setattr(validatore, "motivo_frase", motivo)
    finto = ModelloPerSchema(sintesi="Si sono decisi i compiti. Tutto si chiude il 25 dicembre 2031.")
    p = pipeline.analizza_riunione(_trascrizione(), DATA, "", "R1", chiedi=finto)
    assert ("controlla", "Fiera di Milano") in chiamate and ("motivo", "Fiera di Milano") in chiamate
    frasi = [a for a in p.modifiche.accantonati if a.tipo == "frase"]
    assert [a.titolo for a in frasi] == ["Tutto si chiude il 25 dicembre 2031."]
    assert all(a.riga == {"frase": a.titolo} and a.motivo for a in frasi)
    assert "2031" not in p.verbale.sintesi
    assert not hasattr(pipeline, "_metti_da_parte") and not hasattr(revisione, "_voci_frase")
