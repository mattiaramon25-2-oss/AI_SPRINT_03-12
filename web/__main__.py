"""Avvio: python -m web  (porta 8000 o variabile RIUNIONE_PORTA; solo 127.0.0.1)."""
from __future__ import annotations

import os
import sys
from datetime import date

from agenti import riservatezza
from web import server

PORTA_PREDEFINITA = 8000


def _porta() -> int:
    valore = (os.environ.get("RIUNIONE_PORTA") or "").strip()
    if not valore:
        return PORTA_PREDEFINITA
    try:
        porta = int(valore)
    except ValueError:
        porta = -1
    if not 1 <= porta <= 65535:
        print(f"RIUNIONE_PORTA non valida ({valore}): uso la porta {PORTA_PREDEFINITA}.", flush=True)
        return PORTA_PREDEFINITA
    return porta


def main() -> int:
    esito = riservatezza.pulisci(date.today().isoformat())
    if esito.get("messaggio"):
        print(esito["messaggio"], flush=True)
    try:
        httpd = server.crea_server(_porta())
    except OSError as errore:
        print(f"Non riesco ad avviare il server: {errore}. La porta è forse già in uso: "
              "chiudi l'altro programma o imposta RIUNIONE_PORTA.")
        return 1
    porta = httpd.server_address[1]
    print(f"Apri nel browser: http://127.0.0.1:{porta}", flush=True)
    print("Per fermare il server premi Ctrl+C.", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nServer fermato.", flush=True)
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
