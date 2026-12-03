# Interfacce del backend (contratto tra i moduli)

Aggiornato il 03-12-2026. Vale per tutti gli agenti che scrivono in `agenti/`.
Le firme dei moduli paralleli (sezione 4) sono quelle **già scritte nel codice**; dove differiscono dalla
prima proposta è indicato. Chi cambia una firma pubblica aggiorna questo file nello stesso momento.

## 1. Convenzioni (valgono ovunque)

- **Date**: nel codice e nei file stringhe `"AAAA-MM-GG"` (anche `data_riunione: str`); a video e nelle
  email `gg-mm-aaaa` (`formati.a_video` / `formati.mostra_data`); al modello per esteso
  (`formati.per_esteso`, "10 dicembre 2026"). Mai "oggi" nel codice di regole: la data arriva come parametro.
- **Dati**: righe dei CSV e anagrafiche sono modelli Pydantic di `agenti.stato`
  (`Task`, `Rischio`, `Persona`, `Fornitore`, `ClienteVip`, `Progetto`). La rubrica è `list[Persona]`,
  l'evento è un `Progetto`.
- **Modello cloud**: solo tramite `llm.chiedi`. Ogni funzione che lo usa accetta `*, chiedi=None` e risolve
  `chiedi = chiedi or llm.chiedi` **al momento della chiamata** (non come valore predefinito del parametro).
  Errori del modello: `llm.LLMErrore` con frase in italiano.
- **Nessuna scrittura né invio** fuori da `approvazione` (e da `revisione` solo in memoria sulla proposta).
- **Mai codici interni a video** (P02, T001, R001, `task[1].scadenza`): gli id restano chiavi.
  Nei motivi del semaforo e nelle novità il **reparto** (`archivio.reparto_di`), mai il nome.
- Espressioni regolari in stringhe grezze `r"..."`. Percorsi e configurazione letti al momento dell'uso.

## 2. Base comune (proprietario: base; gli altri NON la modificano)

Nomi originali e nomi alternativi della specifica: **valgono entrambi** (sono la stessa funzione/classe).

### `agenti/config.py`
| Funzione | Restituisce |
|---|---|
| `cartella_dati()` | `Path` (env `RIUNIONE_DATI`, predefinita `<progetto>/data`) |
| `cartella_outbox()` | `Path` (env `RIUNIONE_OUTBOX`, predefinita `<progetto>/outbox`) |
| `cartella_prompt()` · `cartella_fixtures()` | `Path` di `agenti/prompt` · `fixtures` |
| `cartella_riunioni()` · `cartella_demo_cache()` | `<dati>/riunioni` · `<dati>/demo_cache` |
| `nodi_finti()` | `bool` (env `RIUNIONE_NODI_FINTI == "1"`) |
| `llm_motore()` = `motore_llm()` | `"anthropic"` (predefinito) o `"openai"` |
| `anthropic_modello()` = `modello_anthropic()` | `str` (predefinito `claude-opus-5-5`) |
| `llm_effort()` = `effort()` | `low/medium/high/xhigh/max` (altro → `low`) |
| `openai_modello()` = `modello_openai()` | `str` (può essere vuoto) |
| `llm_timeout()` = `timeout_llm()` | `float` secondi (predefinito 120) |
| `whisper_modello()` = `modello_whisper()` | percorso assoluto se la cartella esiste nel progetto, altrimenti il nome |
| `smtp_host()` · `smtp_port()` | `"127.0.0.1"` · `1025` |
| `DURATA_MAX_S` = `DURATA_MAX_SECONDI` | `900` (15 minuti, sul totale delle parti) |
| `carica_env()` | carica `.env` senza sovrascrivere variabili già impostate |

`anthropic_chiave()` e `openai_chiave()` servono solo a `llm.py`: le chiavi non si stampano mai.
Il testo dei prompt si legge **solo** con `llm.leggi_prompt(nome)` (in `config` non c'è più).

### `agenti/formati.py`
| Funzione | Cosa fa |
|---|---|
| `da_iso(s) -> date \| None` · `leggi_iso(s \| date)` | `"AAAA-MM-GG"` → `date`, altrimenti `None` (mai eccezioni) |
| `e_iso(s) -> bool` | data ISO valida? |
| `a_video(s) -> str` · `mostra_data(s \| date \| None)` | ISO → `gg-mm-aaaa`; non valida → com'è; vuoto → `""` (mai eccezioni) |
| `iso_a_ita(s \| date) -> str` | ISO → `gg-mm-aaaa`, **ValueError** se non valida |
| `da_video(s) -> str \| None` | `gg-mm-aaaa` / `gg/mm/aaaa` → ISO, altrimenti `None` |
| `ita_a_iso(s) -> str` | come `da_video` ma **ValueError** se non valida |
| `per_esteso(s \| date, con_giorno=False) -> str` | "10 dicembre 2026" (non valida → com'è) |
| `data_estesa(s \| date, con_giorno=False) -> str` | come `per_esteso` ma **ValueError** se non valida |
| `pulisci_scadenza(v) -> str \| None` | `null/none/nessuna/n/a/vuoto…` → `None`, il resto ripulito |
| `normalizza_scadenza(v) -> str \| None` | vuoti → `None`; ISO valida → ISO; altro → testo grezzo (lo giudica il validatore) |
| `calendario_giorni(dal, giorni=45) -> str` | righe "giovedì 3 dicembre 2026 = 2026-12-03" (da 7 giorni prima) |
| `normalizza(s)` = `normalizza_testo(s)` | minuscole, senza accenti né punteggiatura, spazi singoli |
| `parole(s) -> list[str]` · `contiene_parola(testo, parola) -> bool` | parole normalizzate · parola intera |
| `somiglianza(a, b) -> float` | 0..1 sui testi normalizzati |
| `citazione_in_testo(citazione, testo, soglia=0.8) -> bool` | citazione presente (uguale o tratto simile ≥ soglia) |
| `vero(v) -> bool` | `"sì"`, `"si"`, `"true"`, `"1"`, `"x"`, `"yes"`, `True` |

### `agenti/stato.py` (contratti)
- Costanti: `NON_IDENTIFICATO = "non_identificato"`, `SI = "sì"`, `COLONNE_TASK`, `COLONNE_RISCHI`,
  `COLONNE_RUBRICA`, `COLONNE_FORNITORI`, `COLONNE_CLIENTI`.
- Trascrizione: `Segmento(n, inizio, fine, testo)`, `Trascrizione(segmenti, testo_completo, durata_s)`.
- **Schemi che vanno al modello** (base `SchemaModello`: tipi semplici, tutti i campi obbligatori nello
  schema JSON, valori predefiniti solo in Python):
  `Interlocutore(segmento, persona_id, motivo)`,
  `TaskEstratto(titolo, descrizione, assegnatario_id, scadenza: str|None, tipo: "email"|"attivita", citazione, critico=False)`,
  `RischioEstratto(descrizione, impatto: alto|medio|basso, citazione)`, `Decisione(testo, citazione)`,
  `DomandaAperta(domanda, responsabile_id: str|None, citazione)`,
  `Analisi(task, rischi, decisioni, domande_aperte, interlocutori)` — **interlocutori per ultimi**,
  `AggiornamentoTask(id, stato: in_corso|completato|bloccato, scadenza, nota, citazione)`,
  `RischioRisolto(id, citazione)`, `AggiornamentiPM(aggiornamenti, rischi_risolti)`,
  `RispostaEmail(oggetto, corpo)` = `BozzaTesto`, `RispostaSintesi(sintesi)` = `Sintesi`.
- Righe CSV: `Task` = `RigaTask` (colonne di `task.csv`, `critico`/`da_confermare` bool, `scadenza` `""` se
  assente, `stato` aperto|in_corso|completato|bloccato), `Rischio` = `RigaRischio` (colonne di `rischi.csv`,
  `stato` aperto|risolto, `azione_id`).
- `Accantonato` = `VoceAccantonata(id "A1"…, tipo task|rischio|frase|presenza, titolo, motivo (parole chiare),
  compito_esistente (id del compito/rischio già aperto, solo chiave), riga: dict pronta per "tieni",
  decisione ""|"togli"|"tieni")`.
- `Modifiche(task_nuovi: list[Task], aggiornamenti, rischi_nuovi: list[Rischio], rischi_risolti, task_citati: list[id],
  confermati: list[id], riassegnati: dict id→persona, scadenze: dict id→data, accantonati)`.
- `BozzaEmail(rif_id, tipo: task|invito|sollecito|stato|verbale, destinatari: list[email], oggetto, corpo,
  mittente: email|None, destinatari_scelti: bool = False)`; proprietà di sola lettura `id_riferimento`
  (= `rif_id`) e `mittente_fisso` (= `mittente`). `destinatari_scelti` = True quando una persona ha scelto
  i destinatari al passo ② (azione `destinatari_email`): l'approvazione li usa così come sono.
- `Readiness(livello PRONTO|A_RISCHIO|NON_PRONTO, motivi, nota, punteggio=None)`,
  `Verbale(sintesi, partecipanti, decisioni, task, rischi, domande_aperte)` (righe già pronte da mostrare).
- `Proposta(id_riunione, data, ora, trascrizione, analisi, modifiche, bozze, semaforo, verbale, da_verificare,
  tempi, presenti: list[id], base_sintesi, calendario_id=None, email_tolte: list[chiave email])`
  (chiavi `"tipo:rif_id|destinatari"` di `revisione.chiave_email`, vedi sezione 5).
- Anagrafiche: `Persona(id, nome, cognome, ruolo, email)` con `.nome_completo`, `Fornitore`, `ClienteVip`,
  `Progetto(nome_evento, data_evento ISO, luogo)` = `Evento`.

### `agenti/archivio.py`
| Funzione | Cosa fa |
|---|---|
| `leggi_task() -> list[Task]` · `salva_task(task)` = `scrivi_task` | `task.csv` |
| `leggi_rischi() -> list[Rischio]` · `salva_rischi(r)` = `scrivi_rischi` | `rischi.csv` |
| `leggi_rubrica() -> list[Persona]` · `salva_rubrica(p)` | `rubrica.csv` |
| `leggi_fornitori()` · `leggi_clienti_vip()` | anagrafiche |
| `leggi_progetto() -> Progetto` · `salva_progetto(p)` = `scrivi_progetto` | `progetto.json`; nome vuoto o data non ISO → `ErroreArchivio` (= `EventoNonValido`) |
| `salva_verbale(id, dict) -> Path` · `leggi_verbale(id) -> dict \| None` · `elenco_riunioni()` = `elenco_verbali()` · `esiste_verbale(id)` | `data/riunioni/<id>.json`; id solo lettere/cifre/`-`/`_` |
| `salva_tutto(task, rischi, id_riunione, verbale: dict)` | task + rischi + verbale **tutto o niente**: se un passo fallisce rimette i file di prima e rilancia |
| `verifica_scrivibile(path)` · `verifica_scrivibili(*nomi)` | `FileBloccato` se un file è aperto in Excel (prima degli invii) |
| `prossimo_id(prefisso, ids)` · `prossimo_id_task(task)` · `prossimo_id_rischio(rischi)` | `T001…`, `R001…` |
| `persona(rubrica, id) -> Persona \| None` | **ordine: (rubrica, id)** |
| `reparto_di(id, rubrica=None) -> str` · `nome_completo(id, rubrica=None) -> str` | `""` se non in rubrica |
| `leggi_csv(nome, colonne)` · `scrivi_csv(nome, colonne, righe)` | CSV generici (`;`, `utf-8-sig`, atomici); colonne mancanti = `""` |
| `FileBloccato` = `ArchivioBloccato` | messaggio "Chiudi il file in Excel e riprova: <file>"; attributi `.percorso`, `.file` |

### `agenti/llm.py`
- `chiedi(sistema: str, utente: str, schema: type[S], client=None, max_tokens=16000) -> S`
- `LLMErrore(Exception)`, `leggi_prompt(nome) -> str` (testo di `agenti/prompt/<nome>.md`, letto al momento;
  file mancante → `LLMErrore` con frase leggibile: è l'unica funzione che legge i prompt),
  `crea_client(motore=None)`, tipo `Chiedi`.
- Claude: `client.beta.messages.create(..., output_config={"effort", "format": json_schema}, betas=["server-side-fallback-2026-07-01"], fallbacks="default")`,
  niente temperature/seed/thinking; `refusal` → LLMErrore (con categoria), `max_tokens` → un secondo tentativo
  con il doppio dei token, risposta vuota o fuori schema → LLMErrore. OpenAI: `chat.completions.parse(response_format=Schema)`.

## 3. Test (tests/conftest.py)

- Autouse `nessun_cloud`: client cloud vietati, chiavi vuote, `LLM=anthropic`, cartella dati e outbox
  temporanee anche senza `dati`.
- `dati`: cartella temporanea con rubrica (5 persone), fornitori, clienti VIP, evento fisso, `task.csv` e
  `rischi.csv` vuoti; Mailpit "spento" (`SMTP_PORT=1`). Costanti `DATA_RIUNIONE = "2026-12-03"`,
  `DATA_RIUNIONE_9 = "2026-12-10"`, `DATA_EVENTO = "2026-12-18"`.
- `rubrica` (list[Persona]), `evento` (Progetto), `trascrizione_esempio`, `analisi_esempio` (fixture JSON).
- `modello_finto` → classe `ModelloFinto(*risposte)` da passare come `chiedi=` (risposte: oggetto, dict o eccezione;
  richieste in `.richieste`). `llm_finto` → sostituisce `llm.chiedi` con un `ModelloFinto` vuoto.
- **Non usare `monkeypatch.undo()`**: annulla anche `RIUNIONE_DATI` e il test leggerebbe i dati veri.

## 4. Moduli paralleli (firme presenti nel codice)

| Proprietario | Modulo | Firme pubbliche |
|---|---|---|
| A1 | `audio` | `AudioErrore`; `converti(dati: bytes, nome="") -> np.ndarray` (float32, 16 kHz, mono); `converti_parti(parti: list[tuple[bytes, str]]) -> np.ndarray` (limite sul totale); `a_wav(audio) -> bytes`; `durata_s(audio) -> float` |
| A1 | `trascrittore` | `trascrivi(audio, rubrica, *, modello=None) -> Trascrizione` (nodi finti → fixture); `suggerimento_iniziale(rubrica) -> str` |
| A2 | `analista` | `analizza(trascrizione, rubrica, data_riunione: str, *, invitati=None, data_evento=None, chiedi=None) -> tuple[Analisi, list[str]]` (analisi validata, "Da controllare"); `messaggio_utente(trascrizione, rubrica, data_riunione, data_evento=None) -> str` |
| A2 | `validatore` | `valida(analisi, trascrizione, rubrica, data_riunione, invitati=None) -> tuple[Analisi, list[str]]`; `chiudi_dubbi(analisi, trascrizione, rubrica, data_riunione) -> tuple[Analisi, list[str]]` (ex `finalizza`); `controlla_sintesi(sintesi, verbale, rubrica, nome_evento="") -> tuple[str, list[str]]` (sintesi con le date riscritte, frasi da mettere da parte); `motivo_frase(frase, verbale, rubrica, nome_evento="") -> str` (perché va messa da parte, `""` se va bene); `nome_evento`: le frasi sullo stato che nominano l'evento si riconoscono anche così (pipeline e revisione lo passano sempre); `frasi_della_sintesi(sintesi) -> list[str]`; **`voci_frase(accantonati, sintesi, nuove: list[(frase, motivo)]) -> tuple[list[Accantonato], list[str]]`** (tutte le voci messe da parte, prima le altre e poi le «frase» in ordine di id; righe per "Da controllare"): l'unica funzione che fa le voci «frase», la usano la pipeline e `revisione.riscrivi_sintesi` (la stessa frase tiene il suo id, una frase nuova prende un numero dopo tutti quelli usati, le frasi tenute da una persona restano salvo che la sintesi le contenga); `frase_della_voce(voce) -> str`; `FRASE_DA_PARTE`; `correggi_interlocutori`, `applica_impegno`, `controlla` |
| A3 | `project_manager` | `proponi(analisi, trascrizione, task_esistenti, rischi_esistenti, rubrica, data_riunione: str, id_riunione: str, *, chiedi=None) -> tuple[Modifiche, Analisi, list[str]]` (modifiche, analisi ripulita, avvisi); `applica_modifiche(task, rischi, modifiche, data_riunione, approvato_da="") -> tuple[list[Task], list[Rischio]]` (ex `applica`) |
| A4 | `readiness` | `calcola_semaforo(task, rischi, domande, rubrica, progetto, oggi: str, citati: set[str] \| None = None, nota="") -> Readiness` (ex `calcola`; task e rischi già con le modifiche applicate); `ricalcola(proposta, task_salvati=None, rischi_salvati=None, rubrica=None, progetto=None, nota=None) -> Readiness` (argomenti a None letti dall'archivio; `oggi` = data della riunione): **esiste ed è l'unico ricalcolo del semaforo di una proposta**, lo usano la pipeline e `revisione.ricalcola` (modifiche effettive di `revisione.modifiche_effettive`, task citati di `revisione.citati`; le voci messe da parte non decise non contano); l'approvazione applica le stesse regole (`calcola_semaforo` con `revisione.citati`) alla tabella finale rinumerata; `etichetta(livello)`, `simbolo(livello)` |
| A5 | `contenuti` | `bozze_task(task_email, progetto, rubrica, clienti, *, chiedi=None) -> tuple[list[BozzaEmail], list[str]]` (max 2, errori → avvisi; `destinatari` = clienti VIP solo se `parla_di_clienti(task)`, altrimenti `[]`); `inviti_personalizzati(bozza, clienti) -> list[BozzaEmail]` (un invito per ogni cliente passato con un indirizzo); `parla_di_clienti(task) -> bool`; `task_da_scrivere(modifiche, task_esistenti, gia_inviate=None)`; `email_task_inviate() -> set[str]` (id dei task con l'email partita: **l'unico lettore** dei verbali per questo, lo usa la pipeline; legge `"email_partite"` e, nei verbali vecchi, `"email_task_inviate"`); `CHIAVE_EMAIL_PARTITE = "email_partite"` (l'unica voce che l'approvazione scrive), `CHIAVI_EMAIL_PARTITE` (le voci lette); `senza_segnaposto(corpo)`, `oggetto_senza_segnaposto(oggetto)`. Il segnaposto `[Nome cliente]` solo nelle email per i clienti VIP (prompt e richiesta dicono la stessa cosa) |
| A5 | `solleciti` | `solleciti(rischi_nuovi, fornitori, rubrica, progetto) -> list[BozzaEmail]` (ex `prepara`) |
| A5 | `riassunto` | `componi_verbale(task, rischi, analisi, presenti, rubrica, modifiche) -> Verbale`; `novita_per_sintesi(task_prima, rischi_prima, modifiche, rubrica) -> list[str]`; `base_sintesi(verbale, novita) -> list[str]`; `scrivi_sintesi(righe, *, chiedi=None, messe_da_parte=None, nome_evento="") -> str` (LLMErrore si propaga): con `messe_da_parte` (una lista) le frasi sullo stato dell'evento e quelle oltre i limiti (3 frasi, 60 parole) non entrano e si aggiungono alla lista come `{"frase", "motivo"}`; `nome_evento` serve a riconoscere le frasi sullo stato che nominano l'evento. La pipeline e `revisione.riscrivi_sintesi` passano sempre tutte e due, poi `validatore.controlla_sintesi` e `validatore.voci_frase` |
| A6 | `posta` | `PostaErrore`; `invia(mittente: str, destinatari: list[str], oggetto: str, corpo: str) -> str` (`"mailpit"` oppure `"outbox"` con `.eml`); `invia_tutte(invii: list[(mittente, destinatari, oggetto, corpo)]) -> {"mailpit": n, "outbox": n, "falliti": [frasi], "esiti": [...]}` (un invio fallito non ferma gli altri) |
| A6 | `esporta` | `novita_riunione(task_prima, rischi_prima, task_dopo, rischi_dopo, rubrica) -> list[str]`; `email_stato(semaforo, novita, progetto, rubrica, approvatore_id, data_riunione) -> BozzaEmail \| None`; `email_assenti(verbale, semaforo, presenti, rubrica, approvatore_id, progetto, data_riunione) -> list[BozzaEmail]`; `whatsapp(verbale, semaforo, progetto, data_riunione) -> str`; `piano_csv(task, rubrica) -> bytes`; `etichetta(semaforo)` |
| A6 | `riservatezza` | `pulisci(oggi: str) -> dict` con `eseguita`, `citazioni_svuotate`, `file_cancellati`, `bloccati` (CSV aperti in Excel), `illeggibili` (CSV che non si leggono, per esempio non UTF-8), `non_cancellati`, `messaggio`; mai eccezioni per un CSV bloccato o illeggibile (riprova alla sessione dopo); `reset_sessione()` |

## 5. Integrazione (firme presenti nel codice: le usa il frontend)

| Modulo | Firme |
|---|---|
| `pipeline` | `esegui(audio_in=None, data_riunione=None, ora="", *, trascrizione=None, presenti=None, invitati=None, calendario_id=None, id_riunione="", avanzamento=None, chiedi=None, trascrittore=None) -> Proposta` (`audio_in`: bytes, elenco di parti `(bytes, nome)`, segnale numpy o `Trascrizione`; None solo con i nodi finti) — trascrittore → analista (con validatore) → project_manager → solleciti + contenuti → semaforo (`readiness.ricalcola`) → verbale + sintesi (+ `controlla_sintesi` e `motivo_frase` con `nome_evento`, frasi messe da parte come voci `tipo="frase"` con `validatore.voci_frase`, come al passo ②). Le email già partite le chiede a `contenuti.email_task_inviate`. Non scrive e non invia. `PASSI` (nomi dei passi per `avanzamento`), `PipelineErrore`, `nuovo_id_riunione(data, ora="")`. |
| `lavoro` | analisi in un thread, una alla volta: `avvia(parti_audio, data_riunione, ora="", *, chiedi=None, trascrittore=None) -> int` (generazione); `stato() -> {"stato": fermo\|in_corso\|pronta\|errore, "passo", "errore"}`; `proposta() -> Proposta \| None`; `imposta_proposta(p, *, nuova=False)` (revisione; `nuova=True` = risultati salvati); `scarta()`; `occupato() -> bool`; `attendi(timeout=None) -> bool`; `diagnosi() -> str` (tipo e punto dell'ultimo errore imprevisto, per chi sviluppa: **non** si mostra in pagina; lo stesso finisce nel log `agenti.lavoro`). `LavoroOccupato` (= `Occupato`, valgono entrambi) se già in corso o pronta → 409. |
| `revisione` | correzioni una casella alla volta sulla proposta in memoria: `correggi(proposta, azione: dict) -> Proposta` (`CorrezioneErrore` con frase chiara → 400), con ricalcolo di semaforo e verbale; `ricalcola(proposta) -> Proposta`; `buchi(proposta) -> list[{"id", "campo", "domanda", "titolo"}]` ("Chi?", "Quale giorno?"); `riscrivi_sintesi(proposta, *, chiedi=None) -> Proposta` (una chiamata al modello, solo se premuto; errore del modello → "Da controllare"); `sintesi_superata(proposta) -> bool`; `chiave_email(rif_id, destinatari, tipo="") -> str`; `indirizzi(rubrica=None, clienti=None, fornitori=None) -> list[{"email", "nome", "tipo": "persona"\|"cliente"\|"fornitore"}]` (gli indirizzi ammessi per `destinatari_email`, con nomi leggibili e mai codici interni; elenchi non passati letti al momento; la vista della proposta li espone come `"indirizzi"`). Azioni di `correggi` (campo `"azione"`): `modifica_task` (`id`, `campo`, `valore`), `aggiungi_task`, `togli_task`, `riassegna` (`id`, `persona_id`), `scadenza` (`id`, `valore`), `stato_aggiornamento`, `togli_aggiornamento`, `togli_rischio`, `azione_rischio` (`id`, `task_id`), `decidi` (`id`, `decisione` togli\|tieni), `presenza` (`persona_id`, `presente`), `nota` (`testo`), `togli_email` / `rimetti_email` (`chiave`), `destinatari_email` (`chiave` attuale dell'email, `destinatari`: elenco di indirizzi; vedi sotto). |
| `approvazione` | vedi sotto. `ApprovazioneErrore(messaggio, codice)` con `codice` 400 o 409: è l'unica eccezione che esce da `anteprima` e `approva` per errori previsti (anche evento mancante o rovinato, CSV illeggibile o aperto in Excel → 409). |
| `paracadute` | `salva(proposta) -> Path`; `elenco() -> list[dict]`; `carica(nome=None) -> Proposta`; `ParacaduteErrore`. |

### Destinatari di una bozza (`revisione.correggi`, azione `destinatari_email`)

`POST /api/proposta/correggi {"azione": "destinatari_email", "chiave": <chiave attuale>, "destinatari": [indirizzi]}`

- Solo per le bozze di tipo `task` o `invito`; per `sollecito`, `stato` e `verbale` → `CorrezioneErrore`
  («Si possono cambiare solo i destinatari delle email dei compiti e degli inviti…»). Chiave che non
  corrisponde a nessuna bozza → `CorrezioneErrore` («Questa email non c'è più…»). Vale anche la chiave nel
  formato di prima, senza `tipo:`.
- Ogni indirizzo deve essere tra quelli di `revisione.indirizzi()` (rubrica, clienti VIP, fornitori),
  maiuscole a parte; altrimenti `CorrezioneErrore` con l'indirizzo e una frase chiara. `destinatari` non è un
  elenco di testi → `CorrezioneErrore`. Doppioni e voci vuote non contano; si salva l'indirizzo come è scritto
  nell'anagrafica. **Lista vuota ammessa**: l'email resta e non partirà (anteprima: "manca il destinatario").
- La bozza riceve `destinatari_scelti = True`. La chiave cambia (contiene i destinatari): se l'email era tolta
  (`email_tolte`, con la chiave di prima, con o senza `tipo:`) resta tolta con la chiave nuova.
- All'anteprima e all'approvazione valgono i destinatari scelti e basta: ai clienti VIP tra loro un invito
  ciascuno (nome al posto del segnaposto), agli altri indirizzi una sola email del compito senza segnaposto,
  tutte con `origine` = chiave della bozza. Niente inviti a tutti i clienti dedotti dal compito.

### Mittente di una bozza (per mostrarlo prima dell'anteprima)

```python
approvazione.mittente_bozza(proposta, bozza, approvatore_id: str | None = None) -> str
```

La stessa regola che userà l'anteprima (il frontend la usa invece di rifarla): `sollecito`, `stato`,
`verbale` → il mittente fisso della bozza, altrimenti chi approva; `task` e `invito` → chi ha il task
**adesso** (tabella dopo le correzioni del passo ②), altrimenti chi approva; se il task non c'è più, il
mittente della bozza, altrimenti chi approva. Chi approva non ancora scelto (`None`) o fuori rubrica → `""` al
suo posto ("partirà da chi approva"). Non scrive e non invia; file illeggibili → `ApprovazioneErrore` (409).

### Approvazione: anteprima e conferma

```python
anteprima(proposta, approvatore_id: str, nota: str | None = None,
          selezione: list[str] | None = None) -> dict
approva(proposta, approvatore_id: str, nota: str | None = None,
        impronta: str = "", selezione: list[str] | None = None) -> dict
```

Passare `impronta` e `selezione` **per nome**. `nota` None = la nota già nella proposta; una nota
che non è un testo (per esempio un elenco di chiavi passato con la vecchia firma) → 400.

- **`anteprima`** non scrive e non invia. Restituisce `{"email": [...], "impronta": str, "avvisi": [frasi]}`.
  Ogni email: `chiave`, `origine`, `tipo` (task\|invito\|sollecito\|stato\|verbale), `rif_id`, `mittente`,
  `destinatari`, `oggetto`, `corpo`, `fisso` (mittente fisso: solleciti, stato, verbale; mai le bozze dei
  compiti), `scelta` (bool). Le email si vedono tutte; `scelta` dice quali partirebbero.
- **Mittente**: quello di `mittente_bozza` (fisso per solleciti, stato e verbale; per i compiti chi ha il
  task **adesso**, tabella dopo le correzioni del passo ②; altrimenti chi approva). Cambiato il responsabile, la firma in fondo al testo segue; se il nome
  di prima resta nel testo c'è un avviso.
- **Inviti VIP**: una bozza di compito diventa un invito per cliente solo se è per i clienti (destinatari tra
  i clienti VIP, oppure `contenuti.parla_di_clienti` sul task); il segnaposto da solo non basta. Con
  `destinatari_scelti` valgono solo i destinatari scelti (vedi «Destinatari di una bozza»).
- **Chiave di un'email** = `revisione.chiave_email(rif_id, destinatari, tipo)` = `"tipo:rif_id|dest1,dest2"`
  (indirizzi in minuscolo, in ordine alfabetico). `origine` = chiave della bozza del passo ② da cui viene
  (per un invito: la bozza del compito con tutti i clienti; per le altre: uguale a `chiave`).
- **Email tolte al passo ②** (`proposta.email_tolte`, azione `togli_email`): un'email è tolta se la sua
  `chiave` o la sua `origine` è tra quelle tolte (anche nel vecchio formato senza `tipo:`). Togliere la bozza
  di un invito toglie tutti i suoi inviti. Una chiave tolta che non corrisponde a niente → un avviso.
- **Email che non possono partire** (senza destinatario o senza mittente): `scelta = False` e un avviso.
- **`selezione`**: None = tutte quelle che possono partire, tranne le tolte. Altrimenti l'elenco delle chiavi
  da inviare (un sottoinsieme di ciò che si è visto): una chiave che non è nell'anteprima → 400; un'email
  che non può partire → 400. La selezione non cambia l'impronta.
- **Impronta**: codice su proposta (con la nota), email esatte (mittenti compresi) e approvatore. `approva`
  la richiede: vuota o diversa → 409 «Le email o la proposta sono cambiate dopo l'anteprima…».
- **Errori**: 400 = richiesta da correggere (riunione o data non valida, approvatore fuori rubrica,
  nota non testuale, scelta delle email non valida); 409 = conflitto da sistemare e riprovare (già approvata, voci messe da
  parte non decise, impronta cambiata, evento o CSV non leggibili, file aperto in Excel, salvataggio non
  riuscito: in questi ultimi casi nessuna email è partita).
- **`approva`**: rilegge e rinumera (anche `azione_id`; gli id nuovi vengono dopo quelli su disco e dopo
  quelli citati dalla proposta), applica, svuota le citazioni, `archivio.salva_tutto` **prima** degli invii,
  poi `posta.invia_tutte` per le email scelte. Restituisce `{"messaggio", "inviate", "in_outbox", "fallite",
  "avvisi", "id_nuovi": {id nella proposta: id salvato}, "verbale": dict salvato, "semaforo": Readiness,
  "piano_csv": bytes, "whatsapp": str}`.

### Contenuto del verbale salvato (`data/riunioni/<id>.json`)
`{"id_riunione", "data", "ora", "approvato_da", "approvato_il", "semaforo": Readiness, "modifiche": Modifiche senza citazioni,
"verbale": Verbale, "accantonati": voci senza citazioni, "presenti": [id], "email_partite": [id task],
"calendario_id"}`. **Una sola voce** per le email dei compiti partite: `"email_partite"`
(`contenuti.CHIAVE_EMAIL_PARTITE`). I verbali vecchi possono avere `"email_task_inviate"`: chi legge
(`contenuti.email_task_inviate`) accetta tutte e due.
