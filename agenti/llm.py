"""Unico punto verso il modello cloud: chiedi(sistema, utente, Schema) -> Schema.

Motore scelto nel .env: LLM=anthropic (predefinito) oppure LLM=openai.
Con Claude niente temperature/seed/thinking: risposta JSON con schema (structured output),
controllo di stop_reason (refusal, max_tokens) e fallback automatico lato server in caso di rifiuto.
Ogni errore del modello diventa LLMErrore con una frase leggibile (mai la chiave, mai un crash).
"""
from __future__ import annotations

from typing import Any, Callable, TypeVar

from pydantic import BaseModel, ValidationError

from agenti import config

S = TypeVar("S", bound=BaseModel)
MAX_TOKENS = 16000
# Fallback lato server se il modello rifiuta (verificato nell'SDK anthropic 2.16.0:
# client.beta.messages accetta betas=[...] e fallbacks="default").
BETA_FALLBACK = "server-side-fallback-2026-07-01"

TRONCATA = "La risposta del modello è troppo lunga ed è stata troncata anche con il doppio dello spazio."
VUOTA = "Il modello ha dato una risposta vuota."
FORMATO = "Il modello ha risposto in un formato non valido."


class LLMErrore(Exception):
    """Errore del modello in parole chiare."""


# ── client (i test sostituiscono _client_anthropic e _client_openai) ────
def _client_anthropic() -> Any:
    import anthropic
    if not config.anthropic_chiave():
        raise LLMErrore("Manca ANTHROPIC_API_KEY nel file .env.")
    return anthropic.Anthropic(api_key=config.anthropic_chiave(), base_url=config.anthropic_indirizzo(),
                               timeout=config.llm_timeout(),
                               max_retries=2)


def _client_openai() -> Any:
    import openai
    if not config.openai_chiave():
        raise LLMErrore("Manca OPENAI_API_KEY nel file .env.")
    return openai.OpenAI(api_key=config.openai_chiave(), base_url=config.openai_indirizzo(),
                         timeout=config.llm_timeout(), max_retries=2)


def crea_client(motore: str | None = None) -> Any:
    """Client del motore scelto (creato al momento, con la chiave letta dal .env)."""
    motore = motore or config.llm_motore()
    return _client_openai() if motore == "openai" else _client_anthropic()


def leggi_prompt(nome: str) -> str:
    """Testo di agenti/prompt/<nome>.md, letto al momento."""
    try:
        return (config.cartella_prompt() / f"{nome}.md").read_text(encoding="utf-8")
    except FileNotFoundError:
        raise LLMErrore(f"Manca il file delle istruzioni del modello: {nome}.md") from None


# ── chiamata ───────────────────────────────────────────────────────────
def chiedi(sistema: str, utente: str, schema: type[S], client: Any = None,
           max_tokens: int = MAX_TOKENS) -> S:
    """Una domanda al modello; la risposta è un'istanza di `schema`. Errori → LLMErrore.
    Se la risposta è troncata, un secondo tentativo con il doppio dei token."""
    motore = config.llm_motore()
    if motore not in {"anthropic", "openai"}:
        raise LLMErrore("Motore del modello sconosciuto nel .env: usa LLM=anthropic oppure LLM=openai.")
    if motore == "openai":
        if not config.openai_modello():
            raise LLMErrore("Manca OPENAI_MODEL nel file .env.")
        return _chiedi_openai(sistema, utente, schema, client or crea_client("openai"), max_tokens)
    return _chiedi_anthropic(sistema, utente, schema, client or crea_client("anthropic"), max_tokens)


def _messaggio_api(errore: Exception) -> str:
    nome = type(errore).__name__
    stato = getattr(errore, "status_code", None)
    if nome == "APITimeoutError":
        return f"Il modello non ha risposto in tempo ({config.llm_timeout():.0f} secondi): riprova."
    if nome == "APIConnectionError":
        return "Nessuna connessione con il modello cloud: controlla la rete."
    if stato == 401 or nome == "AuthenticationError":
        return "La chiave del modello non è valida: controlla il file .env."
    if stato == 403 or nome == "PermissionDeniedError":
        return "La chiave non ha accesso a questo modello: controlla il file .env."
    if stato == 429 or nome == "RateLimitError":
        return "Troppe richieste al modello: aspetta un momento e riprova."
    if stato == 404 or nome == "NotFoundError":
        return "Il modello indicato nel .env non esiste o non è disponibile."
    if stato and stato >= 500:
        return "Il servizio del modello ha un problema temporaneo: riprova."
    if stato == 400:
        dettaglio = str(getattr(errore, "message", "") or "")[:200]
        return f"Il servizio del modello ha rifiutato la richiesta: {dettaglio}".rstrip(": ")
    if stato:
        return f"Errore del modello cloud (codice {stato}): riprova."
    return "Errore del modello cloud: controlla la chiave e la configurazione nel file .env."


def _testo_della_risposta(risposta: Any) -> str:
    parti = []
    for blocco in getattr(risposta, "content", None) or []:
        if getattr(blocco, "type", None) == "text":
            parti.append(getattr(blocco, "text", "") or "")
    return "".join(parti)


def _valida(schema: type[S], testo: str) -> S:
    if not testo.strip():
        raise LLMErrore(VUOTA)
    try:
        return schema.model_validate_json(testo)
    except ValidationError:
        raise LLMErrore(FORMATO) from None


def _chiedi_anthropic(sistema: str, utente: str, schema: type[S], client: Any, max_tokens: int) -> S:
    import anthropic
    formato = {"type": "json_schema", "schema": anthropic.transform_schema(schema)}
    tokens = max_tokens
    for tentativo in range(2):
        try:
            # create + validazione nostra (non parse): parse convalida il testo prima che si
            # possa leggere stop_reason, e una risposta troncata o rifiutata diventerebbe un
            # errore di formato invece di un secondo tentativo o di un messaggio chiaro.
            risposta = client.beta.messages.create(
                model=config.anthropic_modello(),
                max_tokens=tokens,
                system=sistema,
                messages=[{"role": "user", "content": utente}],
                output_config={"effort": config.llm_effort(), "format": formato},
                betas=[BETA_FALLBACK],
                fallbacks="default",
            )
        except anthropic.AnthropicError as e:
            raise LLMErrore(_messaggio_api(e)) from None
        motivo = getattr(risposta, "stop_reason", None)
        if motivo == "refusal":
            dettagli = getattr(risposta, "stop_details", None)
            categoria = getattr(dettagli, "category", None) if dettagli else None
            extra = f" (categoria: {categoria})" if categoria else ""
            raise LLMErrore(f"Il modello si è rifiutato di rispondere{extra}.")
        if motivo == "model_context_window_exceeded":
            raise LLMErrore("La trascrizione è troppo lunga per il modello.")
        if motivo == "max_tokens":
            if tentativo == 0:
                tokens *= 2
                continue
            raise LLMErrore(TRONCATA)
        return _valida(schema, _testo_della_risposta(risposta))
    raise LLMErrore(TRONCATA)


def _chiedi_openai(sistema: str, utente: str, schema: type[S], client: Any, max_tokens: int) -> S:
    import openai
    tokens = max_tokens
    for tentativo in range(2):
        try:
            risposta = client.chat.completions.parse(
                model=config.openai_modello(),
                messages=[{"role": "system", "content": sistema},
                          {"role": "user", "content": utente}],
                response_format=schema,
                max_completion_tokens=tokens,
            )
        except openai.LengthFinishReasonError:
            if tentativo == 0:
                tokens *= 2
                continue
            raise LLMErrore(TRONCATA) from None
        except openai.ContentFilterFinishReasonError:
            raise LLMErrore("Il modello si è rifiutato di rispondere.") from None
        except openai.OpenAIError as e:
            raise LLMErrore(_messaggio_api(e)) from None
        except ValidationError:
            raise LLMErrore(FORMATO) from None
        scelta = risposta.choices[0]
        if getattr(scelta.message, "refusal", None):
            raise LLMErrore("Il modello si è rifiutato di rispondere.")
        if getattr(scelta, "finish_reason", None) == "length":
            if tentativo == 0:
                tokens *= 2
                continue
            raise LLMErrore(TRONCATA)
        dati = getattr(scelta.message, "parsed", None)
        if dati is None:
            raise LLMErrore(VUOTA)
        return dati
    raise LLMErrore(TRONCATA)


# Tipo della funzione iniettabile negli agenti (i test passano una funzione finta).
Chiedi = Callable[[str, str, type], BaseModel]
