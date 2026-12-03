# Copione riunione 9 di prova — una settimana dopo (simulata)

Uso: `tools/genera_audio_test.py --riunione 9` → `audio/riunione_test_9.mp3`.
Si elabora **dopo** aver approvato la riunione 8, senza aver assegnato il catalogo. Data di riferimento: **giovedì 2026-12-10** (8 giorni alla fiera del 18 dicembre). **Stefano è assente.**

Stessa storia del copione 7, con le date spostate in avanti. Dati e voci sono sintetici; la data è futura rispetto alla demo e va dichiarata come simulata.

## Copione

**LUCA:** Buongiorno, sono Luca. Oggi Stefano non c'è. La fiera è tra otto giorni.

**MARCO:** Sono Marco. Ho trovato un fornitore alternativo: i campioni arrivano il 15 dicembre, quindi il ritardo è superato.

**GIULIA:** Sono Giulia. Gli inviti ai clienti VIP sono partiti. Il video di presentazione lo preparo io entro il 16 dicembre.

**ELENA:** Sono Elena. E il catalogo? Qualcuno ha sentito la tipografia?

**LUCA:** Nessuno, per ora. Ne parlo con Stefano quando rientra.

## Risultato atteso

- Task "fornitore alternativo" (Marco) → completato. Rischio "campioni in ritardo" → risolto, nessun rischio nuovo.
- Task inviti VIP (Giulia) → completato (se il modello scrive "in corso" o lo dimentica, si corregge al passo ②).
- Nuovo task: Giulia Ferri, video di presentazione entro 2026-12-16.
- **Semaforo atteso prima delle correzioni:** 🔴 **Non pronto**, "Task critico senza responsabile a 8 giorni dall'evento: catalogo".
- **Correzione al passo ②:** il project manager assegna a mano il catalogo a Stefano → "da confermare" e 🟠 **A rischio**.
- **Email al passo ③:** stato dell'evento a Elena; verbale a Stefano (assente).

## Osservato nella prova reale (2026-11-29, due prove uguali con script)

- 70-71 s, 🔴 Non pronto per il catalogo (aggiunto a mano nella 8), 🟠 dopo Stefano. Fornitore completato, rischio chiuso, video a Giulia. Limiti: "Verificare tipografia" è una domanda diventata compito (da eliminare), inviti non chiusi. La prima versione ("Mancano otto giorni… Facciamo il punto") generava 5 compiti finti e Whisper scriveva "Manca notto".
