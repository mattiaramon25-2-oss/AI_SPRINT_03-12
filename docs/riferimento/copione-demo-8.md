# Copione riunione 8 di prova — la riunione di oggi (giorno della demo)

Uso: `tools/genera_audio_test.py --riunione 8` → `audio/riunione_test_8.mp3`.
Riunione **iniziale**: si elabora partendo da dati vuoti (`tools/reset_demo.py vuoto`, chiedere prima all'utente). Data di riferimento: **giovedì 2026-12-03**. Evento: **Fiera di Milano, venerdì 2026-12-18** (15 giorni): nell'app va impostata la data dell'evento.

Stessa storia del copione 6, con le date spostate in avanti. Le scadenze cadono dopo la riunione 9 (10 dicembre): se il modello non chiude un task, non compare un secondo rosso.

Dati e voci sono sintetici. Rubrica e fornitore: gli stessi del copione 6.

## Copione

**LUCA:** Buongiorno, sono Luca, responsabile del progetto. Ci siamo tutti: marketing, logistica, direzione e vendite. Parliamo della fiera di Milano del 18 dicembre.

**GIULIA:** Sono Giulia del marketing. Preparo la lista dei clienti VIP e invio l'email di invito entro il 14 dicembre.

**MARCO:** Sono Marco, della logistica. Brutta notizia: il fornitore è in ritardo, i campioni arrivano il 17 dicembre invece del 4.

**LUCA:** È troppo vicino alla fiera. Marco, entro il 14 dicembre trova un fornitore alternativo per i campioni.

**STEFANO:** Sono Stefano, delle vendite. Il catalogo nuovo, eh sì, bisogna sentire la tipografia.

**ELENA:** Sono Elena, della direzione. Per me il catalogo nuovo è indispensabile: senza catalogo non andiamo in fiera.

**LUCA:** Sono Luca. L'hotel per il team lo prenoto io entro il 15 dicembre.

**GIULIA:** Ultima cosa: chi prepara il video di presentazione? Non l'abbiamo deciso.

**LUCA:** Ne riparliamo la prossima settimana.

## Risultato atteso

- **Task:** Giulia, invito VIP entro 2026-12-14 (bozza email) · Marco, fornitore alternativo entro 2026-12-14 · Luca, hotel entro 2026-12-15 · catalogo nuovo, critico, `non_identificato`, senza data (se il modello non lo estrae, si aggiunge a mano al passo ②).
- **Rischio:** campioni in ritardo (17/12, fiera il 18/12), impatto alto, azione = task di Marco.
- **Domanda aperta:** video di presentazione senza responsabile.
- **Semaforo atteso:** 🟠 **A rischio** (mancano 15 giorni: la regola rossa sui critici senza responsabile vale sotto i 14).
- **Email al passo ③:** 4 inviti da Giulia, 1 sollecito a Campionaria Srl da Marco, 1 stato a Elena. Nessun verbale agli assenti.
- **Per la riunione 9:** non assegnare il catalogo.

## Osservato nella prova reale (2026-11-29, due prove uguali con script)

- 104-105 s, 🟠 A rischio. Inviti a Giulia, fornitore a Marco, hotel a Luca: corretti in entrambe. Catalogo **non estratto**: aggiunto a mano. Sintesi con "entro il 2026" da correggere. La prima versione del copione ("l'11 dicembre", hotel nella stessa battuta di Marco) faceva rifare l'analisi (144-149 s) e dava l'hotel a Giulia.
