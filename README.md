# Dalla riunione al piano

Un'applicazione locale che ascolta la registrazione di una riunione di preparazione di un evento (per esempio una
fiera) e propone un piano: compiti, responsabili, scadenze, rischi, domande aperte, semaforo dell'evento ed email
pronte. **Una persona rivede, corregge e conferma**: solo allora si scrivono i file del gestionale e partono le email.

> Dati e voci della demo sono **sintetici** (persone, clienti e fornitori inventati).

## Come funziona

1. **Audio** → conversione in memoria (m4a, mp3, wav, aac, ogg, opus, amr, 3gp, webm; massimo 15 minuti in totale).
2. **Trascrizione locale** con Whisper `small` (faster-whisper): l'audio non esce dal PC.
3. **Analisi** con un modello cloud (Claude o OpenAI): al modello va solo il testo trascritto, la rubrica
   (id, nome, ruolo) e il calendario dei giorni.
4. **Controlli in codice**: chi parla si deduce dalle parole ("sono Marco"), non dalla voce; un compito ha un nome
   solo se quella persona l'ha preso a voce; date, persone e frasi citate vengono verificate.
5. **Project manager**: niente doppioni, aggiornamenti dei compiti già aperti, voci dubbie messe da parte con il
   motivo (decide una persona).
6. **Semaforo** a regole spiegate (Pronto / A rischio / Non pronto), con il reparto nei motivi e mai il nome.
7. **Bozze**: inviti ai clienti VIP, solleciti ai fornitori, stato dell'evento alla Direzione, verbale agli assenti.
8. **Approvazione**: l'unico punto che scrive i CSV e invia le email, dopo il clic di una persona.

Le email vanno **solo a Mailpit** (casella di prova locale); se Mailpit è spento diventano file `.eml` in `outbox/`.

## Requisiti

- Windows 11 (provato), **Python 3.13**.
- Modello Whisper `small` in `models/whisper-small` (circa **460 MB**, non è nel repository).
- Una chiave per il modello cloud (Anthropic oppure OpenAI, anche tramite un gateway compatibile).
- Facoltativo: [Mailpit](https://mailpit.axllent.org/) in Docker per vedere le email
  (SMTP `127.0.0.1:1025`, pagina `http://localhost:8025`).

## Installazione

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env      # poi apri .env e scrivi la chiave
```

`av` deve restare sotto la versione 16 (con la 16 faster-whisper 1.2.1 si rompe): la versione giusta è già in
`requirements.txt`.

## Configurazione (`.env`)

Il file `.env` contiene le chiavi e **non si pubblica** (è in `.gitignore`). Il modello è in `.env.example`.

| Variabile | Che cosa |
|---|---|
| `LLM` | `anthropic` (predefinito) oppure `openai` |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | chiave e modello Claude (predefinito `claude-opus-5-5`) |
| `LLM_EFFORT` | sforzo di ragionamento: `low` (più veloce), `medium`, `high` |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | chiave e modello OpenAI |
| `LLM_ANTHROPIC_URL`, `LLM_OPENAI_URL` | indirizzo del servizio; vuoto = indirizzo ufficiale |
| `LLM_TIMEOUT` | secondi massimi per una chiamata (predefinito 120) |
| `WHISPER_MODEL` | cartella del modello Whisper (predefinito `models/whisper-small`) |
| `SMTP_HOST`, `SMTP_PORT` | Mailpit locale (`127.0.0.1`, `1025`) |

**Gateway dell'hackathon:** l'indirizzo del gateway va in `LLM_ANTHROPIC_URL` (o `LLM_OPENAI_URL`), la **chiave di
gruppo** in `ANTHROPIC_API_KEY` (o `OPENAI_API_KEY`). L'indirizzo non è la chiave.

Le variabili `ANTHROPIC_BASE_URL` / `OPENAI_BASE_URL` impostate da altri programmi vengono ignorate di proposito,
così la chiave non finisce a un indirizzo diverso da quello scelto nel `.env`.

## Avvio

```powershell
.\.venv\Scripts\python.exe -m web
```

Poi apri **http://127.0.0.1:8000** (il server ascolta solo su questo PC). Se la porta 8000 è occupata:

```powershell
$env:RIUNIONE_PORTA = "8010"; .\.venv\Scripts\python.exe -m web
```

Dopo aver cambiato il `.env` il server va riavviato.

### Uso in tre passi (Nuova riunione)

1. **Audio**: scegli uno o più file (oppure un esempio di `audio/`), il **giorno** della riunione (parte vuoto) e
   l'ora, poi *Analizza*. L'analisi gira in sottofondo; puoi cambiare pagina.
2. **Rivedi**: compiti, rischi, voci messe da parte dagli agenti ("Giusto, non aggiungere" / "Aggiungi lo stesso"),
   presenti, sintesi, email. Ogni correzione ricalcola semaforo e verbale.
3. **Approva e invia**: scegli chi approva, guarda l'anteprima esatta delle email, *Conferma e invia*. Poi trovi
   l'esito, il testo per WhatsApp e il piano per Excel.

Le altre pagine: **Panoramica** (semaforo, compiti e rischi aperti, piano per Excel), **Riunioni** (storico dei
verbali), **Rubrica**.

### Senza modello e senza Whisper (prove)

```powershell
$env:RIUNIONE_NODI_FINTI = "1"; .\.venv\Scripts\python.exe -m web
```

Trascrizione e analisi restituiscono i file di esempio di `fixtures/`; validatore, project manager e semaforo restano
veri. Con `RIUNIONE_DATI` e `RIUNIONE_OUTBOX` si usa un'altra cartella dati / outbox (utile per non toccare `data/`).

## Test

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Nei test il modello è **sempre finto** (nessuna chiamata cloud) e le date sono fisse. Il test con il vero Whisper è
saltato di default.

## Strumenti

- `tools/prova_vera.py` — un audio → proposta con Whisper e il modello cloud del `.env`, senza scrivere dati né
  inviare email (costa una chiamata al modello):
  `.\.venv\Scripts\python.exe tools\prova_vera.py audio\riunione_test_8.mp3 2026-12-03 15:00`

## Struttura

| Percorso | Contiene |
|---|---|
| `agenti/` | un file per responsabilità: `config`, `stato` (contratti), `archivio`, `llm`, `audio`, `trascrittore`, `analista`, `validatore`, `project_manager`, `readiness` (semaforo), `contenuti`, `solleciti`, `riassunto`, `posta`, `esporta`, `riservatezza`, `pipeline`, `lavoro`, `paracadute`, `revisione`, `approvazione` |
| `agenti/prompt/` | istruzioni per il modello |
| `web/` | server (libreria standard di Python) con API JSON, pagina in `web/static/` |
| `data/` | rubrica, fornitori, clienti VIP, evento (`progetto.json`); i CSV del gestionale si creano usando l'app |
| `audio/`, `fixtures/` | registrazioni di prova sintetiche, trascrizione e analisi di esempio |
| `docs/` | ricetta, documento del prodotto, copioni delle riunioni di prova, contratto tra i moduli (`INTERFACCE.md`) |
| `tests/` | suite pytest |

## Regole del progetto

- **Gli agenti controllano, una persona valida**: il codice non scarta da solo compiti, rischi o frasi, li mette da
  parte e spiega perché.
- La pipeline degli agenti non scrive e non invia: lo fa solo l'approvazione, dopo il clic.
- Audio e trascrizione mai su disco, tranne "Salva risultati", che sceglie l'utente; le frasi citate si cancellano
  all'approvazione e le citazioni più vecchie di 7 giorni si svuotano all'avvio.
- Nei motivi del semaforo il reparto, mai il nome; nessuna ricerca o statistica per persona.
- Il sistema **non riconosce le voci**: chi parla si deduce dalle parole. Nelle riunioni ognuno si presenta.
