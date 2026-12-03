# Istruzioni per Claude — Dalla riunione al piano (versione con modelli cloud)

Ricostruzione da zero dell'app di `C:\Users\Ramon\Desktop\progetti\AI_SPRINT\pacchetto-gruppo\pacchetto-gruppo`
(solo riferimento: **il codice non si copia**, si riscrive). Il documento da seguire per contratti dei dati,
regole degli agenti, test ed errori da evitare è la ricetta del pacchetto:
`docs/Ricetta-di-gara-frontend.md`. Dove questo file e la ricetta non coincidono, vale questo file.

Comunicare in italiano, una domanda alla volta.

## Che cosa cambia rispetto al pacchetto

- **Modello di linguaggio via API cloud con chiave** (non più LM Studio). Motore scelto nel `.env`:
  `LLM=anthropic` (predefinito, `ANTHROPIC_MODEL`) oppure `LLM=openai` (`OPENAI_MODEL`).
- **Trascrizione ancora locale** con Whisper (faster-whisper): con le chiavi attuali non c'è un modello di
  trascrizione cloud. L'audio non esce dal PC; al modello cloud va solo il testo trascritto.
- Niente `temperature`/`seed` con Claude (il modello li rifiuta): risposta JSON con schema Pydantic e
  controllo di `stop_reason` (`refusal`, `max_tokens`). Errori del modello → un errore leggibile, mai un crash.
- Il frontend non è ancora deciso: si discute a parte. Il backend non deve dipendere dall'interfaccia.

## Regole fisse

- **Gli agenti controllano, una persona valida.** Il codice non scarta da solo compiti, rischi o frasi:
  li mette da parte, spiega perché e fa decidere.
- La pipeline degli agenti **non scrive e non invia**: lo fa solo la funzione di approvazione, dopo il clic
  di una persona.
- **Chiavi API solo nel `.env`**: mai nel codice, nei log, nei test, nei messaggi o nei documenti.
  Il `.env` non si pubblica (è in `.gitignore`).
- Al modello cloud vanno solo i dati necessari (trascrizione, rubrica con id/nome/ruolo, calendario dei giorni).
  Dati inventati e sintetici: niente dati o voci di persone vere senza consenso.
- Email solo verso **Mailpit** (SMTP `127.0.0.1:1025`), nessuna email vera; se è spento, file `.eml` in `outbox/`.
- Server solo su `127.0.0.1`.
- Audio e trascrizione mai su disco, tranne "Salva risultati", che sceglie l'utente.
- Nei motivi del semaforo il **reparto**, mai il nome. Nessuna ricerca o statistica per persona.
- Nessuna regola scritta per un nome o un compito della demo.
- Non dire che il sistema riconosce le voci: chi parla si deduce dalle parole.
- Nessuna dipendenza nuova senza accordo. Niente Git o pubblicazioni se l'utente non lo chiede.
- Programmi e download grandi: dire che cosa serve e quanto pesa, e chiedere prima di installare.
- Dichiarare fatto solo ciò che è stato verificato con un comando o nel browser.
- Nei test il modello è **sempre finto**: nessuna chiamata cloud (costa e non è ripetibile).

## Metodo

Per ogni passo prima i test (date fisse, mai "oggi"; cartella dati temporanea), vederli fallire, poi il codice.
Codice sincrono, un file per responsabilità. Percorsi e configurazione letti al momento dell'uso, non all'import.
Date: nei file AAAA-MM-GG; a video e nelle email gg-mm-aaaa; al modello per esteso ("14 dicembre 2026").

## Tecnologia

- Python 3.13 in `.venv` (sul PC il `python` predefinito è 3.14: creare l'ambiente con 3.13).
- Whisper `small` con faster-whisper 1.2.1 e `av<16` (con `av` 16 si rompe).
- SDK `anthropic` e `openai` per il modello. Pydantic per i contratti. CSV `;` `utf-8-sig`, scrittura atomica.
- pytest per i test.

## Configurazione (`.env`, modello in `.env.example`)

`LLM`, `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`, `LLM_EFFORT`, `OPENAI_API_KEY`, `OPENAI_MODEL`, `LLM_TIMEOUT`,
`WHISPER_MODEL`, `SMTP_HOST`, `SMTP_PORT`.
