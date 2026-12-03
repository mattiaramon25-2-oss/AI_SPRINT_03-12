"""agenti.llm con client finti: nessuna chiamata cloud."""

from types import SimpleNamespace

import anthropic
import httpx2
import openai
import pytest

from agenti import llm
from agenti.stato import Analisi, BozzaTesto, Sintesi


# ── client finti ───────────────────────────────────────────────────────
def risposta_claude(testo=None, stop_reason="end_turn", stop_details=None, blocchi=None):
    contenuto = blocchi if blocchi is not None else []
    if testo is not None:
        contenuto = [SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=testo)]
    return SimpleNamespace(stop_reason=stop_reason, stop_details=stop_details, content=contenuto)


class ClaudeFinto:
    """Imita client.beta.messages.create: restituisce in ordine le risposte (o solleva le eccezioni)."""

    def __init__(self, *risposte):
        self.risposte = list(risposte)
        self.chiamate = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.chiamate.append(kw)
        r = self.risposte.pop(0)
        if isinstance(r, BaseException):
            raise r
        return r


def risposta_openai(parsed=None, refusal=None, finish_reason="stop"):
    messaggio = SimpleNamespace(parsed=parsed, refusal=refusal, content=None)
    return SimpleNamespace(choices=[SimpleNamespace(finish_reason=finish_reason, message=messaggio)])


class OpenAIFinto:
    def __init__(self, *risposte):
        self.risposte = list(risposte)
        self.chiamate = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(parse=self._parse))

    def _parse(self, **kw):
        self.chiamate.append(kw)
        r = self.risposte.pop(0)
        if isinstance(r, BaseException):
            raise r
        return r


RICHIESTA = httpx2.Request("POST", "https://esempio.invalid/v1/messages")


@pytest.fixture(autouse=True)
def configurazione_fissa(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-opus-5-5")
    monkeypatch.setenv("LLM_EFFORT", "low")
    monkeypatch.setenv("OPENAI_MODEL", "modello-finto")
    monkeypatch.setenv("LLM_TIMEOUT", "30")


# ── Claude ─────────────────────────────────────────────────────────────
def test_claude_risposta_buona():
    client = ClaudeFinto(risposta_claude('{"sintesi": "Riunione breve."}'))
    out = llm.chiedi("sistema", "utente", Sintesi, client=client)
    assert out == Sintesi(sintesi="Riunione breve.")
    kw = client.chiamate[0]
    assert kw["model"] == "claude-opus-5-5"
    assert kw["system"] == "sistema"
    assert kw["messages"] == [{"role": "user", "content": "utente"}]
    assert kw["max_tokens"] == 16000
    assert kw["output_config"]["effort"] == "low"
    assert kw["output_config"]["format"]["type"] == "json_schema"
    assert "sintesi" in kw["output_config"]["format"]["schema"]["properties"]
    assert kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert kw["fallbacks"] == "default"
    for vietato in ("temperature", "seed", "thinking", "top_p"):
        assert vietato not in kw


def test_claude_analisi_completa(analisi_esempio):
    client = ClaudeFinto(risposta_claude(analisi_esempio.model_dump_json()))
    out = llm.chiedi("s", "u", Analisi, client=client)
    assert out == analisi_esempio
    schema = client.chiamate[0]["output_config"]["format"]["schema"]
    assert list(schema["properties"]) == ["task", "rischi", "decisioni", "domande_aperte", "interlocutori"]


def test_claude_rifiuto():
    dettagli = SimpleNamespace(category="cyber", explanation="non posso")
    client = ClaudeFinto(risposta_claude(stop_reason="refusal", stop_details=dettagli, blocchi=[]))
    with pytest.raises(llm.LLMErrore, match="rifiutato") as errore:
        llm.chiedi("s", "u", Sintesi, client=client)
    assert "cyber" in str(errore.value)
    assert len(client.chiamate) == 1


def test_claude_max_tokens_poi_buona():
    client = ClaudeFinto(
        risposta_claude('{"sintesi": "tron', stop_reason="max_tokens"),
        risposta_claude('{"sintesi": "ok"}'),
    )
    out = llm.chiedi("s", "u", Sintesi, client=client, max_tokens=1000)
    assert out.sintesi == "ok"
    assert [c["max_tokens"] for c in client.chiamate] == [1000, 2000]


def test_claude_max_tokens_due_volte():
    client = ClaudeFinto(
        risposta_claude('{"sintesi": "tron', stop_reason="max_tokens"),
        risposta_claude('{"sintesi": "tron', stop_reason="max_tokens"),
    )
    with pytest.raises(llm.LLMErrore, match="troppo lunga"):
        llm.chiedi("s", "u", Sintesi, client=client)
    assert len(client.chiamate) == 2


def test_claude_risposta_vuota():
    client = ClaudeFinto(risposta_claude(blocchi=[SimpleNamespace(type="thinking", thinking="")]))
    with pytest.raises(llm.LLMErrore, match="vuota"):
        llm.chiedi("s", "u", Sintesi, client=client)


def test_claude_formato_sbagliato():
    client = ClaudeFinto(risposta_claude('{"altro": 1}'))
    with pytest.raises(llm.LLMErrore, match="formato"):
        llm.chiedi("s", "u", Sintesi, client=client)


def test_claude_errore_di_rete():
    client = ClaudeFinto(anthropic.APIConnectionError(request=RICHIESTA))
    with pytest.raises(llm.LLMErrore, match="connessione"):
        llm.chiedi("s", "u", Sintesi, client=client)


def test_claude_timeout():
    client = ClaudeFinto(anthropic.APITimeoutError(request=RICHIESTA))
    with pytest.raises(llm.LLMErrore, match="in tempo"):
        llm.chiedi("s", "u", Sintesi, client=client)


def test_claude_chiave_non_valida_senza_mostrarla():
    risposta = httpx2.Response(401, request=RICHIESTA)
    client = ClaudeFinto(anthropic.AuthenticationError("invalid x-api-key", response=risposta, body=None))
    with pytest.raises(llm.LLMErrore, match="chiave") as errore:
        llm.chiedi("s", "u", Sintesi, client=client)
    assert "x-api-key" not in str(errore.value)


def test_claude_troppe_richieste():
    risposta = httpx2.Response(429, request=RICHIESTA)
    client = ClaudeFinto(anthropic.RateLimitError("rate", response=risposta, body=None))
    with pytest.raises(llm.LLMErrore, match="Troppe richieste"):
        llm.chiedi("s", "u", Sintesi, client=client)


def test_claude_errore_del_servizio():
    risposta = httpx2.Response(529, request=RICHIESTA)
    client = ClaudeFinto(anthropic.APIStatusError("overloaded", response=risposta, body=None))
    with pytest.raises(llm.LLMErrore, match="servizio"):
        llm.chiedi("s", "u", Sintesi, client=client)


# ── OpenAI ─────────────────────────────────────────────────────────────
def test_openai_risposta_buona(monkeypatch):
    monkeypatch.setenv("LLM", "openai")
    client = OpenAIFinto(risposta_openai(parsed=BozzaTesto(oggetto="Invito", corpo="Gentile [Nome cliente]")))
    out = llm.chiedi("sistema", "utente", BozzaTesto, client=client)
    assert out.oggetto == "Invito"
    kw = client.chiamate[0]
    assert kw["model"] == "modello-finto"
    assert kw["response_format"] is BozzaTesto
    assert kw["messages"][0] == {"role": "system", "content": "sistema"}
    assert kw["messages"][1] == {"role": "user", "content": "utente"}
    assert "temperature" not in kw


def test_openai_rifiuto(monkeypatch):
    monkeypatch.setenv("LLM", "openai")
    client = OpenAIFinto(risposta_openai(refusal="Non posso aiutare."))
    with pytest.raises(llm.LLMErrore, match="rifiutato"):
        llm.chiedi("s", "u", Sintesi, client=client)


def test_openai_risposta_vuota(monkeypatch):
    monkeypatch.setenv("LLM", "openai")
    client = OpenAIFinto(risposta_openai(parsed=None))
    with pytest.raises(llm.LLMErrore, match="vuota"):
        llm.chiedi("s", "u", Sintesi, client=client)


def test_openai_troncata_poi_buona(monkeypatch):
    monkeypatch.setenv("LLM", "openai")
    troncata = openai.LengthFinishReasonError.__new__(openai.LengthFinishReasonError)
    Exception.__init__(troncata, "troncata")
    client = OpenAIFinto(troncata, risposta_openai(parsed=Sintesi(sintesi="ok")))
    out = llm.chiedi("s", "u", Sintesi, client=client, max_tokens=500)
    assert out.sintesi == "ok"
    assert [c["max_completion_tokens"] for c in client.chiamate] == [500, 1000]


def test_openai_errore_di_rete(monkeypatch):
    monkeypatch.setenv("LLM", "openai")
    client = OpenAIFinto(openai.APIConnectionError(request=RICHIESTA))
    with pytest.raises(llm.LLMErrore, match="connessione"):
        llm.chiedi("s", "u", Sintesi, client=client)


def test_openai_senza_modello(monkeypatch):
    monkeypatch.setenv("LLM", "openai")
    monkeypatch.setenv("OPENAI_MODEL", "")
    with pytest.raises(llm.LLMErrore, match="OPENAI_MODEL"):
        llm.chiedi("s", "u", Sintesi, client=OpenAIFinto())


# ── varie ──────────────────────────────────────────────────────────────
def test_senza_client_nei_test_il_cloud_e_vietato():
    with pytest.raises(AssertionError, match="modello cloud"):
        llm.chiedi("s", "u", Sintesi)


def test_client_posizionale():
    client = ClaudeFinto(risposta_claude('{"sintesi": "ok"}'))
    assert llm.chiedi("s", "u", Sintesi, client).sintesi == "ok"


def test_motore_sconosciuto(monkeypatch):
    monkeypatch.setenv("LLM", "altro")
    with pytest.raises(llm.LLMErrore, match="Motore"):
        llm.chiedi("s", "u", Sintesi, client=ClaudeFinto())


def test_leggi_prompt():
    assert "analista" in llm.leggi_prompt("analista").lower()
    with pytest.raises(llm.LLMErrore, match="istruzioni"):
        llm.leggi_prompt("non_esiste")


def test_una_sola_leggi_prompt():
    """Il testo dei prompt si legge in un solo punto (llm.leggi_prompt, errore leggibile)."""
    from agenti import config
    assert not hasattr(config, "leggi_prompt")


def test_llm_finto_della_conftest(llm_finto):
    llm_finto.risposte.extend([{"sintesi": "da dict"}, BozzaTesto(oggetto="o", corpo="c"),
                               llm.LLMErrore("Modello spento")])
    assert llm.chiedi("s", "u", Sintesi).sintesi == "da dict"
    assert llm.chiedi("s", "u", BozzaTesto).oggetto == "o"
    with pytest.raises(llm.LLMErrore):
        llm.chiedi("s", "u", BozzaTesto)
    assert [r[2] for r in llm_finto.richieste] == [Sintesi, BozzaTesto, BozzaTesto]


def test_modello_finto_iniettato(modello_finto):
    finto = modello_finto({"oggetto": "Invito", "corpo": "Gentile [Nome cliente]"})
    assert finto("s", "u", BozzaTesto).oggetto == "Invito"
    with pytest.raises(AssertionError):
        finto("s", "u", BozzaTesto)


def test_indirizzo_ufficiale_anche_con_base_url_di_altri_programmi(monkeypatch):
    """ANTHROPIC_BASE_URL/OPENAI_BASE_URL impostate da altri programmi non devono dirottare la chiave."""
    from agenti import config
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9/proxy-di-altri")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9/proxy-di-altri")
    # vuote ma presenti: il .env vero (che può avere un indirizzo scelto da chi usa l'app) non
    # entra nel test, perché load_dotenv non sovrascrive le variabili già impostate
    monkeypatch.setenv("LLM_ANTHROPIC_URL", "")
    monkeypatch.setenv("LLM_OPENAI_URL", "")
    assert config.anthropic_indirizzo() == "https://api.anthropic.com"
    assert config.openai_indirizzo() == "https://api.openai.com/v1"
