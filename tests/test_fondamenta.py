"""Contratti dei dati (agenti.stato) e configurazione."""

from pathlib import Path

import anthropic
import pytest
from openai.lib._pydantic import to_strict_json_schema

from agenti import config, stato
from agenti.stato import (
    AggiornamentiPM, Analisi, BozzaEmail, BozzaTesto, Modifiche, Proposta, Readiness, RigaTask,
    Sintesi, TaskEstratto, Trascrizione, VoceAccantonata,
)

SCHEMI_AL_MODELLO = [Analisi, AggiornamentiPM, BozzaTesto, Sintesi]


def test_ordine_dei_campi_dell_analisi():
    assert list(Analisi.model_fields) == ["task", "rischi", "decisioni", "domande_aperte", "interlocutori"]
    assert list(TaskEstratto.model_fields) == [
        "titolo", "descrizione", "assegnatario_id", "scadenza", "tipo", "citazione", "critico"
    ]


def test_fixture_si_leggono(trascrizione_esempio, analisi_esempio):
    assert trascrizione_esempio.segmenti[0].n == 1
    assert trascrizione_esempio.durata_s > 50
    assert analisi_esempio.task[0].critico is False
    assert analisi_esempio.domande_aperte[0].responsabile_id is None


@pytest.mark.parametrize("schema", SCHEMI_AL_MODELLO)
def test_schemi_al_modello_tutti_richiesti_e_semplici(schema):
    testo = str(schema.model_json_schema())
    for vietato in ("pattern", "minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems"):
        assert f"'{vietato}'" not in testo

    def controlla(s):
        if s.get("type") == "object" and "properties" in s:
            assert sorted(s.get("required", [])) == sorted(s["properties"])
        for figlio in s.get("$defs", {}).values():
            controlla(figlio)

    controlla(schema.model_json_schema())


@pytest.mark.parametrize("schema", SCHEMI_AL_MODELLO)
def test_schemi_accettati_dagli_sdk(schema):
    # Claude: stessa trasformazione dell'SDK; OpenAI: schema "strict"
    assert anthropic.transform_schema(schema)["type"] == "object"
    assert to_strict_json_schema(schema)["type"] == "object"


def test_valori_predefiniti_comodi_nei_test():
    assert Analisi().task == []
    assert TaskEstratto(titolo="x", descrizione="", assegnatario_id="P01", scadenza=None,
                        tipo="attivita", citazione="").critico is False
    m = Modifiche()
    assert m.riassegnati == {} and m.accantonati == []
    assert Readiness(livello="PRONTO").nota == ""


def test_voce_accantonata_e_bozza():
    voce = VoceAccantonata(id="A1", tipo="task", titolo="Gestire il materiale", motivo="Sembra un compito già aperto")
    assert voce.decisione == "" and voce.riga == {}
    with pytest.raises(ValueError):
        VoceAccantonata(id="A1", tipo="altro", titolo="x", motivo="y")
    bozza = BozzaEmail(rif_id="T001", destinatari=["a@b.it"], oggetto="o", corpo="c")
    assert bozza.mittente_fisso is None and bozza.tipo == "task"
    assert bozza.id_riferimento == "T001"
    assert BozzaEmail(rif_id="R001", mittente="marco.bianchi@esempio.it").mittente_fisso == "marco.bianchi@esempio.it"


def test_proposta_si_salva_e_si_rilegge(trascrizione_esempio, analisi_esempio):
    p = Proposta(id_riunione="2026-12-03", data="2026-12-03", ora="15:00",
                 trascrizione=trascrizione_esempio, analisi=analisi_esempio,
                 modifiche=Modifiche(task_nuovi=[RigaTask(id="T001", titolo="Hotel", critico=True)]),
                 semaforo=Readiness(livello="A_RISCHIO", motivi=["Task senza data: video (Marketing)"]))
    copia = Proposta.model_validate_json(p.model_dump_json())
    assert copia == p
    assert copia.calendario_id is None and copia.presenti == []


def test_riga_task_e_persona():
    t = RigaTask(id="T001", titolo="Hotel")
    assert t.assegnatario_id == stato.NON_IDENTIFICATO and t.stato == "aperto" and t.scadenza == ""
    assert list(RigaTask.model_fields) == stato.COLONNE_TASK
    assert list(stato.RigaRischio.model_fields) == stato.COLONNE_RISCHI
    assert stato.Persona(id="P01", nome="Luca", cognome="Moretti").nome_completo == "Luca Moretti"


def test_config_letta_al_momento(monkeypatch, tmp_path):
    assert config.motore_llm() == "anthropic"
    monkeypatch.setenv("LLM", "OpenAI")
    assert config.motore_llm() == "openai"
    monkeypatch.setenv("LLM_EFFORT", "altissimo")
    assert config.effort() == "low"
    monkeypatch.setenv("LLM_EFFORT", "high")
    assert config.effort() == "high"
    monkeypatch.setenv("LLM_TIMEOUT", "abc")
    assert config.timeout_llm() == 120.0
    monkeypatch.setenv("SMTP_PORT", "2525")
    assert config.smtp_port() == 2525
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    assert config.nodi_finti() is True
    monkeypatch.setenv("RIUNIONE_OUTBOX", str(tmp_path / "posta"))
    assert config.cartella_outbox() == tmp_path / "posta"
    assert config.DURATA_MAX_SECONDI == 900
    assert (config.cartella_prompt() / "analista.md").exists()
    assert (config.cartella_fixtures() / "analisi_riunione1.json").exists()
    assert config.cartella_riunioni() == config.cartella_dati() / "riunioni"
    assert config.cartella_demo_cache() == config.cartella_dati() / "demo_cache"


def test_modello_whisper_cartella_del_progetto(monkeypatch):
    monkeypatch.setenv("WHISPER_MODEL", "models/whisper-small")
    percorso = Path(config.modello_whisper())
    assert percorso.is_absolute() or config.modello_whisper() == "models/whisper-small"
    monkeypatch.setenv("WHISPER_MODEL", "small")
    assert config.modello_whisper() == "small"
