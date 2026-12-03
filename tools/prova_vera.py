"""Prova vera: un audio → Proposta con Whisper locale e il modello cloud del .env.

Non scrive dati e non invia email (la pipeline non lo fa mai): mostra soltanto il risultato
da rivedere. Uso:  .venv\\Scripts\\python.exe tools\\prova_vera.py audio\\riunione_test_8.mp3 2026-12-03 15:00
Salva la proposta in memoria come JSON solo se si passa --salva <file> (scelta dell'utente).
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for _flusso in (sys.stdout, sys.stderr):  # console di Windows: niente crash sui caratteri speciali
    _flusso.reconfigure(errors="replace")

from agenti import config, pipeline  # noqa: E402


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    percorso, data = Path(sys.argv[1]), sys.argv[2]
    ora = sys.argv[3] if len(sys.argv) > 3 and not sys.argv[3].startswith("--") else ""
    salva = sys.argv[sys.argv.index("--salva") + 1] if "--salva" in sys.argv else None

    print(f"Motore: {config.motore_llm()} · modello: "
          f"{config.modello_anthropic() if config.motore_llm() == 'anthropic' else config.modello_openai()}")
    inizio = time.perf_counter()
    p = pipeline.analizza_riunione([(percorso.read_bytes(), percorso.name)], data, ora,
                                   avanzamento=lambda passo: print(f"  … {passo}", flush=True))
    print(f"\nTempo totale: {time.perf_counter() - inizio:.1f} s · per passo: "
          + ", ".join(f"{k} {v:.1f}s" for k, v in p.tempi.items()))
    s = p.semaforo
    print(f"\nSEMAFORO: {s.livello if s else '?'}")
    for m in (s.motivi if s else []):
        print("  -", m)
    print("\nTASK NUOVI:")
    for t in p.modifiche.task_nuovi:
        print(f"  - {t.titolo} | {t.assegnatario_id} | {t.scadenza or 'senza data'} | critico={t.critico}")
    print("TASK CITATI:", p.modifiche.task_citati, "· AGGIORNAMENTI:", len(p.modifiche.aggiornamenti))
    print("RISCHI NUOVI:")
    for r in p.modifiche.rischi_nuovi:
        print(f"  - {r.descrizione} | {r.impatto} | azione={r.azione_id}")
    print("RISCHI RISOLTI:", [r.id for r in p.modifiche.rischi_risolti])
    print("VOCI MESSE DA PARTE:")
    for a in p.modifiche.accantonati:
        print(f"  - {a.tipo}: {a.titolo} — {a.motivo}")
    print("DOMANDE APERTE:", [d.domanda for d in p.analisi.domande_aperte])
    print("DA CONTROLLARE:", p.da_verificare)
    print("PRESENTI:", p.presenti)
    print(f"BOZZE EMAIL ({len(p.bozze)}):")
    for b in p.bozze:
        print(f"  - [{b.tipo}] {b.oggetto} → {', '.join(b.destinatari)}")
    print("\nSINTESI:", p.verbale.sintesi)
    if salva:
        Path(salva).write_text(p.model_dump_json(indent=2), encoding="utf-8")
        print("Proposta salvata in", salva)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
