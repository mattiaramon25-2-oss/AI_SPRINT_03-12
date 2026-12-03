# Copione riunione 5 di prova — caso difficile

Uso: `tools/genera_audio_test.py --riunione 5` → `audio/riunione_test_5.mp3`.
Riunione **indipendente**: si elabora partendo da dati vuoti (`tools/reset_demo.py vuoto`). Data di riferimento: **mercoledì 2026-11-25**.

Serve a vedere come si comporta il sistema quando la riunione **non** segue le regole del copione ideale:

- chi apre la riunione non si presenta;
- parla una persona che **non è in rubrica** (Paolo, amministrazione);
- una scadenza cade **dopo** la fiera.

## Copione

**VOCE:** Allora, partiamo. Per la fiera ci manca ancora il catalogo dei prezzi.

**PAOLO:** Ci penso io, sono Paolo dell'amministrazione. Il catalogo lo preparo entro il 20 dicembre.

**VOCE:** Ma la fiera è il 15 dicembre, così è troppo tardi. Giulia, puoi aiutare Paolo?

**GIULIA:** Sì, me ne occupo io dopo gli inviti.

## Risultato atteso

- Interlocutori: battute 1 e 3 **non identificate**, Paolo **non identificato** (non è in rubrica), Giulia riconosciuta solo se chiamata e poi risponde.
- Task: catalogo dei prezzi entro 2026-12-20, assegnatario **non_identificato** oppure Giulia.
- Rischio probabile: catalogo pronto dopo la fiera.
- Semaforo atteso: 🔴 **Non pronto** se c'è un rischio alto senza azione con responsabile; altrimenti 🟠 **A rischio** (task dopo l'evento, assegnatario mancante). Prima del 2026-11-28: "NON PRONTO" a punteggio.
- Da controllare: il sistema **non deve inventare** un id della rubrica per Paolo.
