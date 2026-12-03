# Ricetta di gara (frontend web) — Dalla riunione al piano dell'evento

Documento unico per rifare tutto da zero in 4 ore, in 4 persone. **Non contiene codice**: dice cosa costruire, in che ordine, con quali regole, come verificarlo e quali errori evitare. Il sistema di riferimento (provato il 2026-11-29, 415 test) è nella cartella del progetto.

> Interfaccia: **frontend web** (Starlette + HTML + Alpine.js), nella cartella `web/`. Non è ancora stata rifatta da 4 persone in 4 ore.


> Prima della gara: chiedere agli organizzatori se questo documento, i prompt e i modelli già scaricati si possono portare. La regola nota è "codice da zero, ammessi documenti, prompt e modelli".

---

## 1. Cosa si costruisce

Un'applicazione locale che ascolta la registrazione di una riunione di preparazione della fiera e propone un piano: compiti, responsabili, scadenze, rischi, domande aperte, semaforo dell'evento, email pronte. Una persona rivede, corregge e conferma; solo allora si scrivono i file del gestionale e partono le email.

Descrizione del prodotto: `docs/Dalla-riunione-al-piano-documento-unico.md`. Demo di 3 minuti sui copioni **8 e 9** (date dalla gara in avanti, evento Fiera di Milano 18-12-2026). I copioni 6 e 7 sono la stessa storia con date precedenti. Il copione 10 è bocciato.

**Principi da non tradire**
- **Gli agenti controllano, una persona valida.** L'AI legge e scrive, le regole controllano, una persona decide. Il codice non scarta da solo compiti, rischi o frasi: li mette da parte, spiega perché e fa decidere.
- Nessuna regola scritta per un nome o un compito della demo (per esempio "Stefano" o "catalogo"): solo regole generali.
- Il grafo degli agenti non scrive e non invia niente: lo fa solo la funzione di approvazione, dopo il clic.
- Tutto in locale. Audio e trascrizione completa mai su disco. Le frasi citate si cancellano all'approvazione.
- Nei motivi del semaforo compare il **reparto**, mai il nome della persona. Nessuna ricerca o conteggio per persona.
- Chi parla si deduce **dalle parole** ("sono Marco", un nome chiamato), non dalla voce. Nelle riunioni chi parla si presenta: è una regola d'uso da dichiarare.
- Un compito ha un nome solo se quella persona l'ha preso a voce o è stata chiamata per nome.

---

## 2. Prima della gara (checklist)

**Software sul portatile della demo (Windows, senza GPU)**
- [ ] Python 3.13 e ambiente `.venv`.
- [ ] Librerie con queste versioni (provate insieme): `langgraph` 1.2.24, `openai` 3.59.0, `faster-whisper` 1.2.1, `av` 15.1.0 (**obbligatorio `av<16`**), `starlette` 1.10.0, `uvicorn` 0.54.0, `jinja2` 3.1.6, `python-multipart` 0.0.34, `pillow` (avatar), `pydantic` 2.14.4, `python-dotenv` 1.2.4. Sviluppo: `pytest` 9.2.0, `httpx` 0.28.1, `edge-tts` 7.3.1. Installate da sole in un ambiente nuovo: test verdi.
- [ ] Cartella con i pacchetti scaricati (wheelhouse) se in sala non c'è rete: da verificare nel regolamento.
- [ ] LM Studio con il modello **`google/gemma-4-e2b`** (questo è l'identificatore esatto), contesto 8.192 token.
- [ ] Modello Whisper `small` già scaricato in `models/whisper-small`.
- [ ] Docker con il contenitore **Mailpit** (SMTP `127.0.0.1:1025`, web `127.0.0.1:8025`).

**Materiale da portare (non è codice)**
- [ ] Questo documento, il documento unico, i prompt (`agenti/prompt/*.md`), i copioni (`docs/copione-demo*.md`).
- [ ] Audio di prova `audio/riunione_test_8.mp3` e `_9.mp3`, più `_5` (caso difficile). **Da chiarire con gli organizzatori se si possono preparare prima**; altrimenti si generano in gara con `edge-tts` (serve internet; due audio in circa 46 s). Dichiarare che dati e voci sono sintetici.
- [ ] File dati: `rubrica.csv` (5 reparti), `clienti_vip.csv` (4 clienti finti), `fornitori.csv` (1 fornitore), `progetto.json`.
- [ ] Un file `.env.example` con: `LM_BASE_URL=http://127.0.0.1:1234/v1`, `LM_MODEL=google/gemma-4-e2b`, `WHISPER_MODEL=models/whisper-small`, `SMTP_HOST=127.0.0.1`, `SMTP_PORT=1025`.
- [ ] `alpine.js`, `fullcalendar.js`, `fullcalendar-it.js` (versioni nella sezione 7.1), se ammessi.
- [ ] Un video di riserva della demo, registrato prima.

**Organizzazione**
- [ ] Un repository condiviso e un solo file di istruzioni per tutti.
- [ ] Ruoli P1-P4 assegnati (sezione 9).
- [ ] Prova generale cronometrata in 4 persone.

---

## 3. Struttura delle cartelle

| Percorso | Contiene |
|---|---|
| `agenti/` | un file per agente o responsabilità, più `config`, `stato` (contratti dati), `llm`, `archivio`, `pipeline` |
| `agenti/prompt/` | `analista.md`, `analista_retry.md`, `project_manager.md`, `contenuti.md`, `riassunto.md` |
| `web/` | `server` (pagine e API, pulizia dei 7 giorni all'avvio), `lavoro` (analisi in sottofondo), `viste` (dati pronti per le pagine), `pagine/*.html`, `static/` (app.js, stile.css, `vendor/`) |
| `agenti/revisione` · `agenti/agenda` | correzioni del passo ② senza interfaccia · calendario (`data/calendario.csv`) |
| `agenti/inviti` · `agenti/eventi` (facoltativi) | inviti, risposte e confronto con le voci (`data/inviti.csv`) · più eventi |
| `tools/` | `genera_audio_test` (copioni → mp3 con edge-tts, serve internet), `reset_demo` (`vuoto` / `tutto` / `riunione1`) |
| `tests/` | pytest + `starlette.testclient.TestClient` (serve `httpx`) |
| `data/` | CSV (`;`, `utf-8-sig`), `progetto.json`, verbali in `riunioni/`, salvataggi in `demo_cache/` |
| `fixtures/` | trascrizione e analisi di esempio in JSON: permettono di lavorare senza modello |
| `outbox/` | email salvate come `.eml` se Mailpit è spento |

---

## 4. Configurazione

- Lettura di `.env` all'avvio. Costanti: cartella dati, cartella outbox, cartella prompt, host e porta SMTP, **durata massima audio = 15 minuti**.
- Il percorso della cartella dati va letto **al momento dell'uso**, non fissato all'import: i test lo sostituiscono con una cartella temporanea.
- Interruttore `RIUNIONE_NODI_FINTI=1`: rende finti solo i nodi che usano Whisper o il modello (trascrittore, analista, contenuti, riassunto), che restituiscono i JSON di `fixtures/`. Validatore, Project Manager e semaforo restano veri.

---

## 5. Contratti dei dati (da scrivere per primi, nei primi 20 minuti)

Tutti come modelli Pydantic. L'ordine dei campi conta: è l'ordine in cui il modello li genera.

| Contratto | Campi |
|---|---|
| Segmento | numero, inizio (s), fine (s), testo |
| Trascrizione | segmenti, testo completo, durata |
| Interlocutore | numero del segmento, id persona, motivo |
| TaskEstratto | titolo, descrizione, assegnatario (id rubrica o `non_identificato`), scadenza (AAAA-MM-GG o vuota), tipo (`email` / `attivita`), citazione, **critico** (sì/no, predefinito no) |
| RischioEstratto | descrizione, impatto (alto/medio/basso), citazione |
| Decisione | testo, citazione |
| DomandaAperta | domanda, responsabile (o vuoto), citazione |
| **Analisi** | **task, rischi, decisioni, domande aperte, interlocutori** — in quest'ordine (con gli interlocutori per primi il modello perde task) |
| AggiornamentoTask | id, stato (`in_corso`/`completato`/`bloccato`), scadenza, nota, citazione |
| RischioRisolto | id, citazione |
| Modifiche | task nuovi, aggiornamenti, rischi nuovi, rischi risolti, task citati, **confermati**, **riassegnati** (id → persona), **scadenze** (id → data messa a mano), **accantonati** (voci messe da parte: id A1…, tipo task/rischio/frase/presenza, titolo, motivo, eventuale compito esistente, riga pronta, decisione vuota/`togli`/`tieni`) |
| BozzaEmail | id di riferimento, destinatari, oggetto, corpo, **mittente fisso** (facoltativo) |
| Readiness (semaforo) | livello (`PRONTO`/`A_RISCHIO`/`NON_PRONTO`), motivi, **nota** del project manager, punteggio (facoltativo, solo per leggere verbali vecchi) |
| Verbale | sintesi, partecipanti, decisioni, task, rischi, domande aperte |
| Proposta | id riunione, data, **ora**, trascrizione, analisi, modifiche, bozze, semaforo, verbale, da verificare, tempi, **presenti** (elenco corretto da una persona), **base_sintesi** (righe su cui è scritta la sintesi), **calendario_id** (facoltativo) |

**Colonne dei CSV**
- `task.csv`: id, titolo, descrizione, assegnatario_id, scadenza, stato, tipo, citazione, riunione_origine, aggiornato_il, approvato_da, **critico**, **da_confermare**.
- `rischi.csv`: id, descrizione, impatto, stato, citazione, riunione_origine, aggiornato_il, **azione_id**.
- `rubrica.csv`: id, nome, cognome, ruolo, email. **5 persone**: P01 Luca Moretti (Project manager), P02 Giulia Ferri (Marketing), P03 Marco Bianchi (Logistica), P04 Elena Rinaldi (Direzione), P05 Stefano Greco (Vendite).
- `fornitori.csv`: id, nome, fornisce, email, referente_id. Riga: Campionaria Srl, campioni, referente P03.
- `clienti_vip.csv`: id, nome, cognome, azienda, email.
- `calendario.csv`: id, tipo (`riunione`/`evento`/`obiettivo`), titolo, data, data_fine, ora, durata_min, note, evento, **link**.
- `inviti.csv`: calendario_id, persona_id, codice, inviato_il, risposta (`presenza`/`online`/`assente`/vuota), risposto_il, **organizza**.
- Un CSV vecchio senza le colonne nuove si deve leggere e riscrivere senza errori (colonne mancanti = vuote).
- Scrittura atomica (file temporaneo e poi sostituzione). Se il file è aperto in Excel: messaggio "Chiudi il file in Excel e riprova", **prima** di qualsiasi invio.

---

## 6. Gli agenti (grafo LangGraph sincrono)

**Date:** nei file AAAA-MM-GG; a video, nelle email e nell'Excel **gg-mm-aaaa**; al modello per esteso ("10 dicembre 2026"). Una sola funzione per ogni direzione.

Ordine: trascrittore → analista → validatore (→ analista una seconda volta se ci sono errori) → project manager → in parallelo contenuti e semaforo → riassunto (dopo il semaforo) → proposta.

### 6.1 Conversione audio
- Qualsiasi formato da telefono o microfono (m4a, mp3, wav, aac, ogg, opus, amr, 3gp, webm) → WAV 16 kHz mono, tutto in memoria.
- Rifiutare file vuoti o illeggibili con un messaggio chiaro ("esportalo in m4a o mp3"). Catturare solo gli errori di decodifica, non tutti.
- Rifiutare un audio oltre 15 minuti **e** un insieme di parti che superi 15 minuti **in totale**.
- L'interfaccia converte prima dell'ascolto: il browser non riproduce amr e 3gp.

### 6.2 Trascrittore (Whisper `small`)
- Restituisce i segmenti con l'ora di inizio. Parole chiave iniziali: fiera, campioni, fornitore, hotel, video, VIP, e i nomi della rubrica.
- Caricare il modello una volta sola (cache).

### 6.3 Analista (LLM)
- Riceve la rubrica (id, nome, ruolo), un calendario dei giorni (per tradurre "venerdì 27" in data) e i segmenti numerati.
- Risposta in JSON con schema obbligatorio. `temperature=0`, `seed=42`, `timeout=180`, nessun nuovo tentativo automatico della libreria. Se la risposta è vuota o troncata, riprovare una volta con il doppio dei token (il modello ragiona prima di rispondere).
- Regole del prompt (13): solo id della rubrica o `non_identificato`; un interlocutore per **ogni** segmento; "sono X" indica chi parla, un nome chiamato indica chi ascolta; task solo per azioni concrete; **frasi generiche ("bisogna", "eh sì") non assegnano il task: estrarlo comunque con `non_identificato`**; scadenza AAAA-MM-GG o vuota; tipo email se si invia un'email o un invito; rischi = ritardi e problemi; domande aperte; citazione copiata esatta, massimo 12 parole; niente invenzioni; una domanda senza responsabile non è un task; brevità; un'attività già fatta non è un task né un rischio; **critico = sì se senza quel task l'evento salta o se qualcuno lo dice "indispensabile"**.
- Secondo tentativo con il prompt di retry che elenca gli errori del validatore.

### 6.4 Validatore (codice, nessun LLM)
In quest'ordine:
1. **Correggi interlocutori:** "sono X" → X; chi viene chiamato per nome in un segmento non lo sta dicendo; segmenti mancanti completati. **Omonimi:** con due persone con lo stesso nome la voce resta non riconosciuta, salvo cognome detto o un solo invitato con quel nome (gli invitati solo nel web); lo stesso per chi viene chiamato per nome.
2. **Pulisci scadenze:** "null", "none", "nessuna", "n/a", vuoto → nessuna scadenza.
3. **Impegno a voce:** un task conserva il responsabile solo se la citazione si trova nella trascrizione **e** (chi parla in quei segmenti è il responsabile **oppure** il testo nomina il responsabile come parola intera). La citazione si cerca su un segmento e, se non basta, su **due segmenti consecutivi**; il nome si cerca anche nel **segmento precedente**. Se la citazione contiene "bisogna", "qualcuno", "si deve", "eh si", "andrebbe", "sarebbe da" (parole intere) → `non_identificato`.
4. **Controlli:** persone solo dalla rubrica; scadenze ISO e non prima della riunione; ogni citazione presente nella trascrizione (testo normalizzato senza accenti e punteggiatura, somiglianza ≥ 0,8); almeno un task; numeri di segmento esistenti.
5. Con errori: secondo tentativo dell'analista; se restano: **una scadenza non valida si toglie** (diventa il buco "Quale giorno?"), gli altri dubbi vanno in "Da controllare" **in parole chiare** ("Task «titolo»: la frase citata non si trova nella registrazione"), mai come percorso tecnico tipo `task[1].scadenza`.
6. **Controllo della sintesi** (stesse regole in codice, eseguite subito dopo il Riassunto e a ogni riscrittura). Ogni frase si mette da parte se contiene: una data completa che non è nel verbale; un giorno e mese senza anno che non c'è ("12 ottobre", "12/10"); il solo anno ("entro il 2026", "nel 2026"); un nome o cognome della rubrica che non compare nel verbale. Le date giuste si riscrivono gg-mm-aaaa. **Limite:** non si accorge di una frase sbagliata che usa solo date e nomi giusti.

### 6.5 Project Manager
- Task nuovi con id progressivi, stato `aperto`, `critico` sì/vuoto, `da_confermare` vuoto.
- **Niente doppioni:** un task estratto con titolo simile (≥ 0,7) a uno esistente della stessa persona non è nuovo: va tra i "task citati".
- **Confermati:** se un task citato era "da confermare" e la stessa persona l'ha preso a voce, il segno "da confermare" si toglie all'approvazione.
- **Azione proposta per un rischio nuovo:** il primo task nuovo che ha in comune con la descrizione del rischio una parola di almeno 5 lettere (escluse parole vuote come della, entro, fiera, evento, arrivano).
- Se ci sono task o rischi aperti: una chiamata LLM chiede gli aggiornamenti (completato, bloccato) e i rischi risolti. Tenere solo id esistenti, citazioni presenti, e rischi chiusi solo se la frase dice che il problema è superato (parole come superato, risolto, trovato, arrivato, confermato).
- Le citazioni usate negli aggiornamenti non generano task nuovi. Il modello a volte ripete lo stesso id: tenerne uno (vale l'ultimo).
- **Compito doppio:** un task senza impegno (`non_identificato`) il cui argomento è già in un compito aperto si **mette da parte**. Argomento = parole del titolo di almeno 5 lettere, tolte quelle generiche (gestire, verificare, controllare, seguire, stato, situazione, sentire, informazioni…); è un doppione se sono tutte nel titolo del compito aperto. "Gestire catalogo" è un doppione di "catalogo nuovo"; "Stampare catalogo" no. Se qualcuno l'ha preso a voce resta un task nuovo.
- Un aggiornamento cambia la scadenza solo con una data AAAA-MM-GG non precedente alla riunione; un task completato non la cambia.
- **Rischio già risolto:** un rischio nuovo si **mette da parte** se la sua frase è la stessa che chiude un rischio e (dice "superato" o "risolto" senza "non", **oppure** tutte le sue parole sono nella descrizione del rischio chiuso). Si toglie anche dall'analisi, così non entra nel verbale e nella sintesi.
- **Voci messe da parte:** al passo ② una persona sceglie "Giusto, non aggiungere" o "Aggiungi lo stesso". Finché non decide, la voce non conta nel semaforo.
- Applicare le modifiche: aggiornamenti, rischi risolti, task nuovi, rischi nuovi, **riassegnati** (persona + "da confermare"), **scadenze** messe a mano, **confermati**.

### 6.6 Semaforo (codice)
Task completati esclusi.

| Livello | Regole |
|---|---|
| 🔴 Non pronto | task critico scaduto; rischio alto aperto senza un'azione con responsabile; a meno di 14 giorni dall'evento, task critico senza responsabile |
| 🟠 A rischio | task senza responsabile; task senza data; task dopo l'evento; task in stato `aperto` che scade entro 3 giorni; task scaduto non citato né aggiornato in questa riunione ("promessa scaduta senza notizie"); rischio medio o alto con azione in corso; rischio medio senza azione; domanda senza responsabile |
| 🟢 Pronto | nessuna delle condizioni sopra |

- Un rischio "ha un'azione con responsabile" se la sua azione punta a un task non completato con una persona della rubrica.
- Un task "da confermare" conta come assegnato (non è rosso) ma **tiene 🟠**: motivo "Task da confermare: … (reparto)". Diventa 🟢 solo quando la persona lo prende a voce.
- Un motivo critico non si ripete tra gli arancioni.
- Nei motivi ogni nome e cognome della rubrica diventa "…". Dopo il titolo, tra parentesi, il reparto di chi se ne occupa: "Task da confermare e senza data: catalogo nuovo (Vendite)".
- Un task senza responsabile **e** senza data ha un solo motivo; il rosso dei critici resta a parte.
- **Ricalcolo:** funzione che ricalcola il semaforo dalla proposta corretta (task e rischi salvati + modifiche corrette), conservando la nota. Si usa al passo ② a ogni modifica e il risultato è quello salvato nel verbale.

### 6.7 Contenuti
- Per i task email nuovi, o già esistenti citati di nuovo se le email non sono ancora partite: una bozza scritta dal modello (massimo 2 per riunione, massimo 120 parole, segnaposto `[Nome cliente]`, firma del mittente). All'approvazione un invito personalizzato per ogni cliente VIP.
- **Solleciti ai fornitori (testo fisso, nessun LLM):** per ogni rischio nuovo alto o medio che cita il nome del fornitore (anche solo la prima parola) o ciò che fornisce. Massimo uno per fornitore. Mittente = referente. Testo: "Gentile {fornitore}, in vista di {evento} del {gg-mm-aaaa} a {luogo}, vi chiediamo un aggiornamento su: {rischio, senza punto finale}. Ci serve una conferma scritta dei tempi, oppure un'alternativa, il prima possibile. Grazie, {nome} {cognome} — {ruolo}". I solleciti si preparano anche se non ci sono task email.
- Errori del modello: la bozza si salta, la riunione prosegue.

### 6.8 Riassunto
- Verbale composto in codice (partecipanti, decisioni, task "Nome: titolo (entro gg-mm-aaaa)" più "(da confermare)" se serve, rischi, domande) + sintesi del modello in massimo 3 frasi (60 parole). Il modello **non riceve lo stato dell'evento** e una frase che ne parla si toglie in codice: lo stato lo scrive solo il codice, aggiornato. Al modello si passano anche le **novità** (compiti aggiornati, rischi risolti) e "(da confermare)" per esteso: "…: assegnato a X, che deve ancora confermare di occuparsene" (altrimenti scrive che si conferma il compito). Una data non valida si mostra così com'è, senza errore.

### 6.9 Approvazione (l'unico punto che scrive e invia)
In quest'ordine:
1. Rileggere task e rischi dal disco e **rinumerare** gli id nuovi (i CSV possono essere cambiati).
2. **Rinumerare anche l'azione dei rischi nuovi**; se punta a un task eliminato, svuotarla.
3. Applicare le modifiche.
4. **Svuotare tutte le citazioni** di task e rischi.
5. Salvare i CSV **e il verbale: tutto o niente**, prima di qualsiasi invio. Se un passo fallisce si rimettono i dati di prima: si può riprovare senza doppioni e senza email già partite.
6. Inviare solo le bozze selezionate. Mittente: mittente fisso se presente, altrimenti chi ha il task, altrimenti chi approva. Inviti VIP: un'email per cliente. Mailpit spento → file `.eml` in outbox. Un invio fallito non ferma gli altri e si conta.
7. Il verbale contiene semaforo e nota, modifiche **senza citazioni**, chi ha approvato, quando, e l'elenco dei task le cui email sono partite (solo bozze senza mittente fisso).

### 6.10 Uscite del passo ③ (testi fissi)
- **Stato dell'evento:** email alle persone con ruolo Direzione, da chi approva: semaforo, **novità della riunione** (compiti aggiornati, nuovi e assegnati, rischi nuovi e risolti, scritte dal codice con i reparti, mai i nomi), motivi, nota. Assente se nessuno ha ruolo Direzione.
- **Verbale agli assenti:** un'email per ogni persona della rubrica che non è nell'elenco **Presenti** del passo ② (esclusa chi approva). L'elenco parte dalle voci riconosciute (più gli inviti confermati, se ci sono) e lo corregge una persona.
- **Verbale per WhatsApp:** testo semplice, senza asterischi, cancelletti, barre verticali né emoji: "{evento} — riunione del {data}", "Stato dell'evento: {etichetta}", sintesi, compiti, rischi, domande aperte.
- **Piano per Excel:** CSV `;` `utf-8-sig` con Compito; Responsabile (nome e cognome); Scadenza (gg-mm-aaaa); Stato; Critico.

### 6.11 Riservatezza all'avvio
Una volta per sessione: svuotare le citazioni più vecchie di 7 giorni (data `aggiornato_il`) e cancellare i salvataggi in `demo_cache/` più vecchi di 7 giorni. Se un CSV è bloccato, riprovare alla sessione dopo.

---

## 7. Interfaccia web (solo in locale, http://127.0.0.1:8000)

### 7.1 Architettura
- **Server:** Starlette + uvicorn, con `jinja2` e `python-multipart`. Avvio `python -m web`. Pagine Jinja2, API JSON.
- **Browser:** HTML, **Alpine.js 3.14.9** e **FullCalendar 6.1.17** (più la lingua italiana) come **file locali** in `web/static/vendor/`; stile scritto a mano in un solo CSS (niente Tailwind: 260 KB e più lento). Nessun CDN, nessun Node.js. Chiedere se questi tre file si possono portare.
- **Analisi in sottofondo:** un solo lavoro alla volta, in un thread; proposta solo in memoria. Stati: fermo, in_corso, pronta, errore. Con `in_corso` o `pronta` una nuova analisi (o "Carica risultati salvati") risponde **409**. Un'analisi scartata non deve scrivere in quella successiva.
- **Sicurezza:** server solo su `127.0.0.1`; controllo dell'intestazione Host; le richieste che modificano dati accettate solo dalle proprie pagine (Origin). Testi sempre inseriti come testo, mai come HTML. L'audio caricato resta in memoria (alzare la soglia oltre cui Starlette scrive su file temporaneo) e ha una dimensione massima.
- Errori sempre come `{"errore": "frase in italiano"}` con 400, 403, 404 o 409.

### 7.2 API

| Percorso | Cosa fa |
|---|---|
| `GET /api/stato` | evento, giorni mancanti, LM Studio e Mailpit, analisi |
| `GET /api/panoramica` | semaforo, contatori, linea del tempo, prossimi appuntamenti, compiti e rischi aperti |
| `GET/PUT /api/evento` · `GET/POST /api/rubrica` · `GET /api/avatar/{id}.png` | evento, persone, avatar |
| `POST/GET/DELETE /api/analisi` · `GET /api/analisi/audio` | avvia (audio o esempio, giorno, ora), stato, scarta · riascolto |
| `GET /api/proposta` · `POST /api/proposta/correggi` | passo ②; ogni correzione ricalcola semaforo, buchi e verbale |
| `POST /api/proposta/riscrivi-sintesi` | una chiamata al modello, solo se premuto |
| `GET /api/approva/anteprima` · `POST /api/approva` | email esatte con **impronta**; conferma |
| `POST /api/paracadute` · `POST /api/paracadute/carica` | salva e ricarica i risultati |
| `GET/POST /api/calendario` · `PUT/DELETE /api/calendario/{id}` | calendario |
| `GET/POST /api/calendario/{id}/inviti` · `POST …/inviti/anteprima` · `GET/POST /invito/{codice}` | invitati e risposte · anteprima con impronta · pagina di risposta |
| `GET/POST /api/eventi` · `DELETE /api/eventi/{id}` · `POST /api/eventi/{id}/scegli` · `…/archivia` | più eventi: elenco e nuovo, elimina se vuoto, apri, archivia |
| `GET /api/riunioni` · `/api/riunioni/{id}` · `/api/piano.csv` · `/api/audio-esempio` | storico, Excel, esempi |

### 7.3 Regole che evitano guai
- **Correzioni una casella alla volta** (modifica un campo, aggiungi, togli, presenza di una persona…), mai liste intere: due clic vicini si cancellavano a vicenda. Le richieste si mettono in coda.
- **Impronta:** l'anteprima restituisce un codice calcolato su proposta, email, mittenti e approvatore; la conferma lo richiede e risponde 409 se è cambiato. Si invia solo ciò che si è visto.
- Le email si identificano per compito + destinatari, non per posizione. Un'email tolta resta tolta anche cambiando approvatore.
- "da confermare" lo decide il server, mai la pagina.
- La nota per la direzione vive nella proposta sul server e si vede nell'anteprima.
- Un compito eliminato porta via la sua email e non è più l'azione di un rischio.
- Date: mentre si digita l'anno il browser manda 0002, 0020…: si aspetta una data dal 2020 in poi e il server rifiuta le altre.
- Una riunione già approvata non si riapprova (409). Dopo la conferma la proposta si scarta: niente doppio invio.
- Con voci messe da parte non decise: anteprima e conferma rispondono 409 "Decidi prima che cosa fare di …".
- Mai codici interni a video (P02, T001, R001): gli id restano solo come chiavi.

### 7.4 Pagine
**Comune:** menu (Tutti gli eventi come pagina iniziale, Nuova riunione, Calendario, Riunioni, Rubrica), barra con scelta dell'evento (se più di uno) e giorni mancanti, indicatore dell'analisi (chiede lo stato ogni secondo solo mentre lavora), LM Studio e Mailpit, tema scuro. **Semaforo:** tre luci in fila, etichetta, "N motivi · vedi" (aperto: "nascondi").

**Evento** (si apre dalla sua scheda in Tutti gli eventi, con "← Tutti gli eventi" per tornare): compiti aperti (quanti senza responsabile), rischi aperti (quanti con azione), semaforo; **linea del tempo fino all'evento**: un compito per riga con reparto, punto nel giorno di scadenza, linea da oggi, righe verticali di oggi ed evento, testo "tra 5 giorni / oggi / domani / ! scaduto da 2 giorni / ✓ fatto / ! dopo l'evento" (forma e testo, non solo colore); riquadro "Senza data"; prossimi appuntamenti; elenchi.

**Nuova riunione**
1. **Audio:** file (anche più parti), microfono, esempio; giorno **vuoto all'inizio** (senza, Analizza è spento) e ora; se quel giorno c'è una riunione in calendario, si può sceglierla (serve per gli inviti); "Carica risultati salvati"; processo degli agenti dal vivo; "C'è una riunione da approvare: Riprendi / Scarta".
2. **Rivedi:** riquadro "Da chiarire" (Assegna, Data, Elimina); **"Controllato dagli agenti: decidi tu"** (Giusto, non aggiungere / Aggiungi lo stesso; per le presenze Era presente / Era assente); "Da controllare"; compiti (righe senza responsabile in rosso, + Aggiungi compito); compiti già aperti senza responsabile (persona **e data**); compiti già aperti di cui si è parlato (stato, eliminabili); rischi (azione, eliminabili) e rischi risolti in verde; email (quante, da chi, a chi, testo); a destra **Riascolta e controlla** (audio solo in memoria fino a conferma o scarto, `no-store`; lettore sempre visibile; 🔊 sui compiti), semaforo, sintesi con avviso e "Riscrivi la sintesi", Presenti, processo.
3. **Approva e invia:** approvatore, nota, cosa cambierà, anteprima esatta di ogni email con "Invia", "Salva risultati", "Conferma e invia"; poi esito (anche email fallite), Mailpit, Excel, WhatsApp con "Copia".

**Calendario:** mese/settimana/giorno in italiano; riunioni blu (ora obbligatoria), scadenze arancioni (dai compiti, sola lettura), eventi verdi, verbali blu con ✓. Da una riunione: Invita, Carica la registrazione (porta giorno e ora in Nuova riunione), Modifica, Elimina; il verbale sostituisce la voce programmata.

**Inviti alla riunione (facoltativo, tra i primi da tagliare):** da una riunione in calendario si sceglie chi invita (non riceve l'email: indica subito come partecipa) e gli invitati dalla rubrica, si vede l'anteprima e si inviano (un'email per persona, testo e HTML con tre pulsanti, testi sempre protetti). Ogni persona ha un codice casuale; la pagina `/invito/{codice}` registra **solo con POST** (alcuni programmi di posta aprono i link da soli), mostra il nome, non si conserva nella memoria del browser. `data/inviti.csv`: riunione, persona, codice, inviato il, risposta, risposto il, organizza. Presenti = voci riconosciute con la rubrica **più** inviti confermati; una persona decide ("Era presente" / "Era assente") se: ha confermato ma non si sente, ha detto no ma si sente, non ha risposto, non era invitata ma si sente. Senza inviti non cambia niente. Riunione spostata: risposte azzerate; eliminata: inviti cancellati; approvata: non si risponde più. I link funzionano solo sullo stesso computer. Il collegamento Meet o Teams si incolla (solo `https://`): il programma non legge chi si collega.

**Più eventi (facoltativo, primo da tagliare):** un evento vuoto si elimina, uno con dati si archivia; l'evento principale in `data/`, gli altri in `data/eventi/E00n/` (compiti, rischi, riunioni, salvataggi); rubrica, fornitori, invitati e calendario in comune. L'evento corrente è una variabile di contesto (non globale) scelta con un cookie validato; il thread dell'analisi e la proposta restano sul **loro** evento, qualunque pagina si guardi. Pagina "Tutti gli eventi": schede con semaforo, linea del tempo con una riga per evento, prossime scadenze, + Nuovo evento, Elimina (solo un evento vuoto, non il principale e senza appuntamenti in calendario), Archivia (sposta, non cancella; bloccata con una riunione aperta). Calendario di tutti gli eventi; tipi riunione (ora e durata), evento (anche più giorni), obiettivo (solo il giorno). Test: dati separati, id non valido o `..` rifiutato, analisi di un evento mentre se ne guarda un altro.

**Riunioni:** storico con dettaglio e WhatsApp. **Rubrica:** schede con avatar, fornitori, "+ Aggiungi persona".

---

## 8. Test da scrivere (con data fissa, mai "oggi")

| Area | Casi |
|---|---|
| Audio | formati da telefono; mp3 → WAV 16 kHz; 16 minuti rifiutato; 15 accettato; due parti da 8 minuti rifiutate |
| Validatore | citazione tollera maiuscole e punteggiatura; citazione inventata rifiutata; id fuori rubrica; scadenza prima della riunione e non ISO; correzione interlocutori; impegno a voce: chi parla, nominato, interlocutore sbagliato, citazione assente, frase impersonale, **citazione a cavallo di due segmenti**; "null" → nessuna scadenza |
| Project Manager | id progressivi; doppioni della stessa persona; aggiornamenti e rischi risolti; critico e azione proposta; da confermare; confermato alla riunione dopo; non confermato se altra persona; riassegnazione di task esistente; righe dei task aperti senza responsabile che ricordano le scelte |
| Semaforo | copione 1 → A rischio; copione 2 → Pronto; ogni regola rossa e arancione; da confermare = assegnato; completati esclusi; nessun nome nei motivi; ricalcolo dopo una riga eliminata |
| Solleciti | per ciò che fornisce; per nome; niente per rischio basso o senza fornitore; uno per fornitore |
| Approvazione | CSV, email e verbale; Mailpit spento → .eml; id rinumerati; **azione dei rischi rinumerata**; CSV bloccato → nessuna email; inviti uno per cliente; sollecito dal referente; citazioni svuotate |
| Uscite | CSV per Excel; WhatsApp senza markdown; stato alla Direzione; verbale solo agli assenti |
| Inviti (facoltativo) | anteprima che non scrive e non invia; un codice diverso per persona; aprire il link non registra; codice o risposta sbagliati; altro sito 403; riunione spostata, eliminata, approvata; chi invita escluso e come partecipa; testi pericolosi protetti; concordano / non concordano / senza inviti; ripensarci |
| Omonimi | nome ambiguo non riconosciuto; cognome detto; un solo invitato; chiamato per nome; senza omonimi come prima |
| Riascolto (facoltativo) | audio solo in memoria; sparisce con conferma e scarto; più parti unite; secondo della frase di un compito |
| Riservatezza | pulizia dopo 7 giorni; nessuna ricerca per persona |
| Voci messe da parte | compito doppio; lavoro diverso che resta; rischio già risolto (con e senza "superato"); togli, tieni, ripensarci; non contano finché non decise; citazioni cancellate |
| Sintesi | date giuste nei tre formati; "entro il 2026"; giorno senza anno; nome non citato; "Fiera di Milano 2026" resta; novità e "da confermare" per esteso al modello |
| Motivi e date | reparto e mai il nome; un solo motivo senza persona e senza data; gg-mm-aaaa |
| Validatore (dopo i tentativi) | scadenza non valida diventa buco; "Da controllare" in parole chiare, senza parentesi quadre |
| Archivio | evento salvato con nome, luogo e data; nome vuoto rifiutato |
| Avatar | iniziali; PNG uguale per la stessa persona; foto vera se presente |
| Server e API | ogni percorso; nessun codice interno a video; 409 per due analisi e per proposta pronta; correzioni storte 400; righe senza titolo; email cambiate dopo l'anteprima 409; solo email scelte; doppia conferma 409; riunione già approvata 409; voci non decise 409; audio troppo grande; altro sito 403 |
| Analisi in sottofondo | arriva a pronta; seconda rifiutata; scarta libera; errore del modello mostrato; riscrittura lenta che non tocca un'altra proposta |
| Pagine e calendario | ogni pagina 200, niente indirizzi esterni, parametri non diventano codice; riunione senza ora rifiutata; una sola voce con il verbale; scadenza non valida ignorata; linea del tempo: scaduto, fatto, oggi, domani, dopo, senza data |
| Browser vero | percorso completo pilotato o a mano: cambio pagina durante l'analisi, decisione, date digitate, tema scuro, console senza errori |

---

## 9. Piano delle 4 ore

**Dimensioni del sistema di riferimento** (righe, per decidere con realismo): server e API 485, viste 209, lavoro 111, pagine HTML 524, JavaScript 322, CSS 112, più `revisione` 215, `agenda` 129, `eventi` 87 e `inviti` 218: circa 2.450, compresi più eventi, riascolto e inviti.

| Persona | Cosa costruisce |
|---|---|
| **P1** (portatile della demo) | configurazione, client LLM, audio, trascrittore, analista, validatore (anche della sintesi), prompt, `web/lavoro.py` |
| **P2** | base, stile, semaforo, Tutti gli eventi, Evento con linea del tempo, Riunioni, Rubrica |
| **P3** | archivio, Project Manager, semaforo, approvazione, riservatezza, `agenti/revisione.py`, server e API |
| **P4** | Nuova riunione (3 passi), contenuti, solleciti, riassunto, copioni e audio; poi Calendario |

Slide e pitch: chi finisce per primo, al più tardi dalle 3:00. File mai in comune; unione ogni 30-45 minuti.

| Ora | Traguardo |
|---|---|
| 0:00-0:30 | P1: scheletro con contratti, grafo con nodi finti e fixtures. P3: server che risponde con dati finti a **tutte** le API della sezione 7.2 (così P2 e P4 partono subito). Prima unione. |
| 0:30-1:30 | Ognuno il suo pezzo, con i test e i nodi finti. |
| 1:30-2:15 | **Traguardo 1:** `riunione_test_8.mp3` con nodi veri, dalla pagina fino a CSV e Mailpit. |
| 2:15-3:00 | `riunione_test_9.mp3`: memoria, voci messe da parte, 🔴 → 🟠; Calendario se c'è tempo. |
| **3:00** | **Stop alle funzioni nuove.** Salvare i risultati della 9 rossa. |
| 3:00-3:40 | Demo cronometrata due volte, la seconda con i risultati salvati. |
| 3:40-4:00 | Margine. |

**Se alle 1:30 l'API non risponde con dati veri, o alle 2:15 il percorso non è completo:** tagliare nell'ordine inviti alla riunione, più eventi, riascolto, linea del tempo, viste settimana e giorno, Calendario, "+ Aggiungi persona", tema scuro, microfono, Excel, WhatsApp. Non si tagliano: Nuova riunione completa, voci messe da parte, semaforo, conferma con anteprima, Riunioni.

---

## 10. Errori da evitare (successi già pagati)

**Ambiente e librerie**
1. `av` 16 o più rompe `faster-whisper` 1.2.1 (errore `metadata_errors`): fissare `av<16`.
2. Il modello in LM Studio si chiama `google/gemma-4-e2b`, non `gemma-4-e2b-it`.
3. Un "except" generico nascondeva il vero errore di Whisper dietro "file non leggibile": catturare solo gli errori di decodifica.
4. Sulla CPU il modello fa circa 12 token al secondo: timeout di 180 s e nessun nuovo tentativo automatico, altrimenti l'analisi va in timeout e si ripete da sola.
5. Con temperatura diversa da 0 lo stesso audio dà risultati diversi: `temperature=0`, `seed=42`.
6. Il modello ragiona prima di rispondere: con pochi token la risposta esce vuota. Riprovare con il doppio dei token.

**Modello e dati**
7. L'ordine dei campi dello schema è l'ordine di generazione: interlocutori in fondo, altrimenti si perdono task.
8. Il modello attribuisce le frasi a chi viene chiamato per nome: correggere in codice ("sono X", nome chiamato = ascolta).
9. Il modello trasforma domande e frasi di conversazione in task: ora diventano buchi da eliminare, mai penalità nascoste.
10. Dire al modello "questa frase non assegna il task" gli fa scartare il task: dire anche cosa fare (estrarlo con `non_identificato`).
11. Il modello scrive "null" come testo nei campi data: normalizzare i valori vuoti e non convertire mai una data senza gestire l'errore (prima della correzione il riassunto si bloccava).
12. Whisper non divide per persona: un segmento può contenere pezzi di due interventi e una frase può stare su due segmenti. Le regole sul testo devono guardare anche i segmenti vicini.
13. Il modello a volte non chiude un task già fatto ("gli inviti sono partiti") o inventa un rischio basso: si corregge al passo ②.
14. Con 3 o più riunioni in catena gli errori si accumulano: la demo usa 2 riunioni.

**Codice e test**
15. Le barre rovesciate (`\b`, `\n`, `\r`) scritte in stringhe non grezze o passate da script della shell diventano caratteri di controllo: le espressioni regolari non trovano più niente. Usare stringhe grezze e controllare il file.
16. Un test che usa la data di oggi diventa rosso col passare dei giorni: date fisse nei test.
17. Il percorso della cartella dati e dell'outbox va letto quando serve, non all'import, altrimenti i test scrivono nei dati veri.
18. Dopo l'approvazione la proposta si scarta sul server: una seconda conferma risponde 409.
19. Due persone spuntate di fila si cancellavano a vicenda: correzioni una alla volta (sezione 7.3).
20. Il semaforo calcolato una volta sola non vede le correzioni: ricalcolarlo dalla tabella e salvare quello.
21. All'approvazione gli id dei task nuovi cambiano: rinumerare anche l'azione dei rischi.
22. La proposta vive sul server: le scelte restano anche cambiando pagina e tornando.
23. Il verbale va ricomposto dalla tabella corretta, altrimenti verbale e semaforo raccontano due riunioni diverse.
24. Il limite di durata va controllato sul totale delle parti, non sul singolo file.
25. Con la Direzione in rubrica c'è sempre almeno una bozza (lo stato): il messaggio "Nessuna email" deve guardare solo le email dei task.
26. Nome, luogo e data dell'evento si cambiano in Tutti gli eventi e alterano il semaforo: in demo non toccarli.
27. I test copiavano `progetto.json` dai dati veri: appena l'utente ha rinominato l'evento dall'app, i test sono diventati rossi. I test scrivono un evento fisso.
28. Mostrare codici interni (P02, T001, R001, `task[1].scadenza`) rende l'interfaccia incomprensibile: sempre nomi, titoli e frasi.
29. Con Alpine, una tendina le cui voci arrivano da un ciclo va marcata con `:selected` su ogni voce, altrimenti mostra la prima.
30. "Voce non riconosciuta" non vuol dire "assente": senza l'elenco Presenti il verbale per gli assenti va anche a chi c'era.
31. La sintesi scritta prima delle correzioni contraddice lo stato corretto: il modello non deve parlare dello stato.
32. **Anche con `temperature=0` e `seed` la stessa registrazione può dare risultati diversi:** nella riunione 6 l'hotel è uscito a volte senza responsabile e a volte a Luca, e la riunione 7 è diventata 🔴 o 🟠. In demo non affidare il passaggio 🔴 → 🟠 al modello: aggiungere a mano il catalogo, critico e senza responsabile, al passo ② della riunione 6.
33. Date a video gg-mm-aaaa, ma al modello per esteso ("10 dicembre 2026"): 10-12-2026 lo legge come 12 ottobre. Togliere in codice le frasi della sintesi con date che non sono nel verbale.
34. La data della riunione parte vuota: con la data di oggi proposta, l'analisi è partita con il giorno sbagliato (scadenze tolte, semaforo diverso).
35. Se compiti o rischi cambiano dopo la sintesi: avviso e pulsante "Riscrivi la sintesi". Il salvataggio dei risultati si spegne dopo la conferma.
36. Il modello ripete lo stesso aggiornamento o rischio: tenerne uno per id. Lo stato dei task già aperti deve essere modificabile (gli inviti partiti restano "in corso").
37. Il reset dei dati cancella anche i risultati salvati per la demo: non rilanciarlo dopo averli salvati. **Mai azzerare con un'analisi in corso**: il risultato parte dai dati vecchi e va scartato.
38. `localhost` verso LM Studio su Windows perdeva 2 s a ogni chiamata: usare `127.0.0.1` (riunione 9 da 70-87 s a 54-59 s, interfaccia molto più veloce).
39. Due agenti leggono la stessa frase e si contraddicono: l'Analista vede un rischio, il Project Manager lo chiude. Serve la regola del rischio già risolto.
40. Una domanda ("qualcuno ha sentito la tipografia?") diventa un compito: doppione da mettere da parte o riga da eliminare.
40-bis. Due persone con lo stesso nome: un dizionario per nome fa vincere l'ultima in silenzio. Nome ambiguo → voce non riconosciuta, decide una persona, salvo cognome detto o un solo invitato con quel nome. Vale anche per l'impegno a voce ("Marco, chiami tu?").
41. Un testo ambiguo al modello produce una frase sbagliata: prima si chiarisce il dato, poi si controlla l'uscita.
42. Le parole del copione contano: "l'11 dicembre" trascritto "intro l'11" e "Mancano otto giorni… Facciamo il punto" facevano rifare l'analisi (149 s) o inventare 5 compiti. Frasi corte, date semplici, ognuno si presenta.
43. Un copione "pulito" non è per forza migliore: nel 10 il modello ha creato un rischio finto e inviti doppi. Provare ogni copione almeno due volte con il modello vero.

---

## 11. Dati di prova e demo

Evento: **Fiera di Milano, 18-12-2026**. Dati e voci sintetici, da dichiarare.

**Copione 8** (giovedì 03-12, 15 giorni alla fiera, tutti e 5 presenti): inviti VIP di Giulia entro il 14-12; campioni in ritardo (17 invece del 4); Marco cerca un fornitore entro il 14-12; Luca prenota l'hotel entro il 15-12; Stefano dice "il catalogo, eh sì, bisogna sentire la tipografia"; Elena lo dice indispensabile; il video resta senza responsabile.
Atteso: 🟠 A rischio; 6 email (4 inviti, sollecito a Campionaria da Marco, stato a Elena). Il catalogo di solito **non** viene estratto: aggiungerlo al passo ②, critico, "Da assegnare", **senza data**.

**Copione 9** (giovedì 10-12, 8 giorni, simulata, Stefano assente): fornitore trovato e ritardo superato; inviti partiti; video a Giulia entro il 16-12; Elena chiede del catalogo e nessuno risponde.
Atteso: 🔴 per il catalogo critico senza responsabile; assegnandolo a Stefano → "da confermare" → 🟠; 2 email (stato a Elena, verbale a Stefano).

**Perché il catalogo non si assegna da solo:** nessuno l'ha preso. È il momento della demo: "nessuno riceve un compito che non ha preso".

**Da correggere a mano, osservato:** sintesi della 8 ("entro il 2026", "è stato deciso" quando nessuno ha deciso), testo dell'invito con frasi non dette (stand, sito web), "Verificare tipografia" nella 9, inviti partiti non chiusi, hotel a volte alla persona sbagliata.

**Demo di 3 minuti:** due analisi dal vivo non ci stanno. Riunione 8 già approvata poco prima, riunione 9 dal vivo lanciata **all'inizio**; mentre lavora si racconta il problema; poi 🔴 → Stefano → 🟠 → conferma → Mailpit. Se a 1:35 non ha finito: "Carica risultati salvati" (versione 🔴), **dichiarandolo**.

**Riunione 5** (solo per le domande, non si conferma): una persona fuori rubrica. Il sistema non inventa nessuno e lascia il compito senza responsabile.

**Piani B**

| Problema | Cosa fare |
|---|---|
| Modello lento o bloccato | caricare il paracadute salvato alle 3:00 e dichiararlo |
| Mailpit spento | le email finiscono in `outbox/` come `.eml` |
| Rumore in sala | usare solo i file registrati, mai il microfono dal vivo |
| Demo bloccata | video di riserva |

---

## 12. Avvio il giorno della demo

1. `docker start mailpit` → controllare http://localhost:8025
2. LM Studio: `lms server start`, poi `lms load google/gemma-4-e2b --context-length 8192 -y`
3. Nessuna analisi aperta; copia di `data/`, poi `tools\reset_demo.py vuoto` (cancella i dati dell'evento principale; `tutto` anche altri eventi, calendario e inviti).
4. `.\.venv\Scripts\python.exe -m web` → **http://127.0.0.1:8000**. Controllare l'evento aperto: 18-12-2026.
5. Riunione 8 (03-12-2026): catalogo a mano, conferma, copia di `data/`. Riunione 9 (10-12-2026): decidere le voci messe da parte, **non** assegnare il catalogo, "Salva risultati", non confermare.
6. Passi dettagliati e comandi: `docs/Avvio-e-prova-8-9.md`.
