# Design — Ricostruzione del backend con modelli cloud (03-12-2026)

## Intento
Rifare da zero, senza copiare codice, l'app "Dalla riunione al piano" del pacchetto
(`AI_SPRINT\pacchetto-gruppo\pacchetto-gruppo`), sostituendo LM Studio con un modello cloud a chiave.
Il comportamento da ottenere è quello della ricetta (`docs/riferimento/Ricetta-di-gara-frontend.md`):
la registrazione di una riunione diventa compiti, rischi, semaforo ed email; una persona rivede e conferma.

## Obiettivi
- Backend completo e indipendente dall'interfaccia: contratti, archivio CSV, trascrizione, agenti, regole,
  semaforo, revisione (passo ②), approvazione con email su Mailpit, uscite (stato alla Direzione,
  verbale agli assenti, WhatsApp, CSV per Excel), riservatezza, analisi in sottofondo.
- Modello scelto dal `.env`: `LLM=anthropic` (predefinito, `claude-opus-5-5`, effort `low`) o `LLM=openai`.
- Test verdi con modello sempre finto; una prova vera con la chiave sulle riunioni 8 e 9.

## Non obiettivi (per ora)
- Frontend (pagine, server HTTP): si decide a parte. Calendario, inviti, più eventi, avatar: con il frontend.
- Trascrizione cloud: Whisper resta locale (`models/whisper-small`).

## Anti-obiettivi
- Codice che scarta da solo compiti/rischi/frasi; email inviate senza approvazione; nomi nei motivi del
  semaforo; regole scritte per nomi o compiti della demo; chiavi nel codice o nei log; test che chiamano il cloud.

## Approcci considerati
1. **Funzioni in sequenza (scelto).** `pipeline.py` chiama i nodi uno dopo l'altro e passa una `Proposta`.
   Meno dipendenze, più facile da testare; il parallelo "contenuti ‖ semaforo" della ricetta non serve
   (il semaforo è codice istantaneo).
2. LangGraph come nel pacchetto: una libreria in più senza guadagno reale per un flusso lineare.
3. Interfaccia OpenAI-compatibile per entrambi: scartato, Claude va usato con il suo SDK (`messages.parse`).

## Decisioni
- Python 3.13 (`.venv`), librerie in `requirements.txt` (anthropic, openai, faster-whisper, av<16, pydantic,
  python-dotenv, pytest). Nessun'altra dipendenza.
- `agenti/llm.py` unico punto verso il cloud: `chiedi(sistema, utente, Schema) -> Schema`.
  Claude: `client.messages.parse(output_format=Schema, output_config={"effort": LLM_EFFORT}, max_tokens=16000)`,
  niente temperature/seed, controllo `stop_reason` (`refusal`, `max_tokens`) → `LLMErrore` leggibile.
  OpenAI: parse strutturato con il modello Pydantic. Client iniettabile per i test.
- Configurazione e percorsi letti al momento dell'uso (`RIUNIONE_DATI` sostituisce la cartella dati nei test).
- `RIUNIONE_NODI_FINTI=1`: trascrittore, analista, contenuti e riassunto restituiscono le fixture.
- Un file per responsabilità in `agenti/`; test in `tests/` con date fisse e cartella temporanea.

## Ordine di costruzione
1. Fondamenta: `config`, `formati`, `stato`, `archivio`, `llm`, `tests/conftest.py`.
2. In parallelo (file separati): `audio`+`trascrittore`; `analista`+`validatore` (anche controllo sintesi);
   `project_manager`; `readiness`; `contenuti`+`solleciti`+`riassunto`; `posta`+`esporta`+`riservatezza`.
3. Integrazione: `pipeline`+`lavoro`; `revisione`+`approvazione`.
4. Revisione avversaria contro la ricetta, correzioni, test completi, prova vera con la chiave.

## Lasciato a chi costruisce
Nomi interni delle funzioni, forma esatta dei messaggi d'errore (in italiano chiaro), struttura dei test.
