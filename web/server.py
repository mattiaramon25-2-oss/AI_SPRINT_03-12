"""Server HTTP locale (solo libreria standard): pagine statiche e API JSON.

Sicurezza: ascolta solo su 127.0.0.1; intestazione Host controllata (127.0.0.1 o localhost con la
porta giusta, altrimenti 403); le richieste che modificano dati sono accettate solo dalle proprie
pagine (Origin, quando c'è). Errori sempre {"errore": "frase in italiano"}.
L'audio caricato resta in memoria: non si scrive mai su disco.
"""
from __future__ import annotations

import base64
import binascii
import json
import mimetypes
import re
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, unquote, urlsplit

from agenti import (approvazione, archivio, config, esporta, formati, lavoro, llm, paracadute,
                    revisione)
from web import viste

INDIRIZZO = "127.0.0.1"
LIMITE_CORPO = 80 * 1024 * 1024          # 80 MB (audio in base64 compreso)
LIMITE_JSON_PICCOLO = 1024 * 1024        # le altre richieste: 1 MB
ESTENSIONI_AUDIO = (".mp3", ".m4a", ".wav")
_NOME_SEMPLICE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_ORA = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_TIPI = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8",
         ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon",
         ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'")

# correzioni e approvazioni una alla volta: due clic vicini non si cancellano a vicenda
_lucchetto_proposta = threading.Lock()


class ErroreRichiesta(Exception):
    def __init__(self, codice: int, messaggio: str):
        super().__init__(messaggio)
        self.codice = codice
        self.messaggio = messaggio


def cartella_web() -> Path:
    return Path(__file__).resolve().parent


def cartella_static() -> Path:
    return cartella_web() / "static"


def cartella_audio() -> Path:
    return cartella_web().parent / "audio"


def audio_esempi() -> list[str]:
    cartella = cartella_audio()
    if not cartella.is_dir():
        return []
    return sorted(p.name for p in cartella.iterdir()
                  if p.is_file() and p.suffix.lower() in ESTENSIONI_AUDIO
                  and _NOME_SEMPLICE.fullmatch(p.name))


def mailpit_acceso() -> bool:
    try:
        with socket.create_connection((config.smtp_host(), config.smtp_port()), timeout=0.3):
            return True
    except OSError:
        return False


def modello_pronto() -> tuple[str, bool]:
    """Motore scelto e se la chiave c'è (mai la chiave)."""
    motore = config.llm_motore()
    if motore == "openai":
        return motore, bool(config.openai_chiave().strip()) and bool(config.openai_modello().strip())
    return motore, bool(config.anthropic_chiave().strip())


# ── lettura delle richieste ────────────────────────────────────────────
def _decodifica_parte(parte, indice: int) -> tuple[bytes, str]:
    if not isinstance(parte, dict):
        raise ErroreRichiesta(400, "File audio non valido: ricarica la pagina e riprova.")
    nome = str(parte.get("nome") or f"parte {indice + 1}").strip()[:200]
    testo = parte.get("base64") or ""
    if not isinstance(testo, str):
        raise ErroreRichiesta(400, f"Il file «{nome}» non si legge.")
    if testo.startswith("data:") and "," in testo:
        testo = testo.split(",", 1)[1]
    try:
        dati = base64.b64decode(testo, validate=False)
    except (binascii.Error, ValueError):
        raise ErroreRichiesta(400, f"Il file «{nome}» non si legge: caricalo di nuovo.") from None
    return dati, nome


def parti_audio(corpo: dict) -> Optional[list[tuple[bytes, str]]]:
    """Le parti audio in memoria: dall'esempio scelto o dai file caricati.
    None solo con i nodi finti (la trascrizione arriva dalla fixture)."""
    finti = config.nodi_finti()
    esempio = corpo.get("esempio")
    if esempio:
        if not isinstance(esempio, str) or esempio not in audio_esempi():
            raise ErroreRichiesta(400, "L'audio di esempio scelto non c'è.")
        try:
            return [((cartella_audio() / esempio).read_bytes(), esempio)]
        except OSError:
            raise ErroreRichiesta(400, "L'audio di esempio non si legge.") from None
    elenco = corpo.get("parti") or []
    if not isinstance(elenco, list):
        raise ErroreRichiesta(400, "File audio non validi: ricarica la pagina e riprova.")
    parti = [_decodifica_parte(p, i) for i, p in enumerate(elenco)]
    vuote = [nome for dati, nome in parti if not dati]
    if vuote and not finti:
        raise ErroreRichiesta(400, f"Il file «{vuote[0]}» è vuoto: scegline un altro.")
    parti = [(dati, nome) for dati, nome in parti if dati]
    if not parti:
        if finti:
            return None
        raise ErroreRichiesta(400, "Carica almeno un file audio della riunione o scegli un esempio.")
    return parti


# ── gestore delle richieste ────────────────────────────────────────────
class Gestore(BaseHTTPRequestHandler):
    server_version = "Riunione"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, formato, *args):  # niente percorsi o dati nei log del terminale
        return

    # ── risposte ──
    def _invia(self, codice: int, corpo: bytes, tipo: str, extra: Optional[dict] = None,
               api: bool = True) -> None:
        self.send_response(codice)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        if api:
            self.send_header("Cache-Control", "no-store")
        for chiave, valore in (extra or {}).items():
            self.send_header(chiave, valore)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corpo)

    def _json(self, codice: int, dati) -> None:
        corpo = json.dumps(dati, ensure_ascii=False).encode("utf-8")
        self._invia(codice, corpo, "application/json; charset=utf-8")

    def _errore(self, codice: int, messaggio: str) -> None:
        self._json(codice, {"errore": messaggio})

    # ── controlli ──
    def _porta(self) -> int:
        return self.server.server_address[1]

    def _host_valido(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        porta = self._porta()
        return host in {f"127.0.0.1:{porta}", f"localhost:{porta}"}

    def _origine_valida(self) -> bool:
        origine = self.headers.get("Origin")
        if origine is None:
            return True
        porta = self._porta()
        return origine.strip().lower() in {f"http://127.0.0.1:{porta}", f"http://localhost:{porta}"}

    def _corpo(self, limite: int = LIMITE_JSON_PICCOLO) -> dict:
        try:
            lunghezza = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ErroreRichiesta(400, "Richiesta non valida.") from None
        if lunghezza < 0:
            raise ErroreRichiesta(400, "Richiesta non valida.")
        if lunghezza > limite:
            self._corpo_letto = True      # troppo grande: non si legge, la connessione si chiude
            self.close_connection = True
            mb = limite // (1024 * 1024)
            raise ErroreRichiesta(413, f"I dati inviati sono troppo grandi (massimo {mb} MB): "
                                       "usa un file audio più piccolo o dividilo in parti.")
        self._corpo_letto = True
        if lunghezza == 0:
            return {}
        grezzo = self.rfile.read(lunghezza)
        try:
            dati = json.loads(grezzo.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ErroreRichiesta(400, "Richiesta non valida: i dati non si leggono.") from None
        if not isinstance(dati, dict):
            raise ErroreRichiesta(400, "Richiesta non valida.")
        return dati

    def _svuota_corpo(self) -> None:
        """Prima di una risposta d'errore legge (e butta) il corpo non ancora letto: altrimenti
        resta nella connessione e il client riceve una connessione interrotta."""
        if getattr(self, "_corpo_letto", True):
            return
        self._corpo_letto = True
        try:
            lunghezza = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self.close_connection = True
            return
        if lunghezza <= 0:
            return
        if lunghezza > LIMITE_CORPO:
            self.close_connection = True
            return
        try:
            resto = lunghezza
            while resto > 0:
                pezzo = self.rfile.read(min(resto, 65536))
                if not pezzo:
                    break
                resto -= len(pezzo)
        except OSError:
            self.close_connection = True

    # ── smistamento ──
    def do_GET(self):
        self._gestisci("GET")

    def do_HEAD(self):
        self._gestisci("GET")

    def do_POST(self):
        self._gestisci("POST")

    def do_DELETE(self):
        self._gestisci("DELETE")

    def do_PUT(self):
        self._gestisci("PUT")

    def _gestisci(self, metodo: str) -> None:
        self._corpo_letto = False
        try:
            if not self._host_valido():
                self.close_connection = True
                raise ErroreRichiesta(403, "Accesso consentito solo da questo computer "
                                           "(http://127.0.0.1).")
            if metodo != "GET" and not self._origine_valida():
                self.close_connection = True
                raise ErroreRichiesta(403, "Richiesta rifiutata: arriva da una pagina che non è "
                                           "di questa applicazione.")
            parti = urlsplit(self.path)
            percorso = unquote(parti.path)
            query = parse_qs(parti.query)
            if percorso.startswith("/api/"):
                self._api(metodo, percorso, query)
            elif metodo == "GET":
                self._statico(percorso)
            else:
                raise ErroreRichiesta(404, "Pagina non trovata.")
        except ErroreRichiesta as e:
            self._svuota_corpo()
            self._errore(e.codice, e.messaggio)
        except archivio.FileBloccato as e:
            self._svuota_corpo()
            self._errore(409, str(e))
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:  # noqa: BLE001 — mai una traccia dello stack nella pagina
            self.close_connection = True
            try:
                self._errore(500, "Errore imprevisto del server: riprova. Se succede di nuovo, "
                                  "riavvia il programma.")
            except OSError:
                pass

    # ── file statici ──
    def _statico(self, percorso: str) -> None:
        if percorso in ("/", "/index.html"):
            nome = "index.html"
        elif percorso.startswith("/static/"):
            nome = percorso[len("/static/"):]
        else:
            raise ErroreRichiesta(404, "Pagina non trovata.")
        if not _NOME_SEMPLICE.fullmatch(nome) or ".." in nome:
            raise ErroreRichiesta(404, "File non trovato.")
        file = cartella_static() / nome
        if not file.is_file():
            if nome == "index.html":
                corpo = ("L'interfaccia non è ancora installata: manca web/static/index.html. "
                         "Le API rispondono su /api/stato.").encode("utf-8")
                self._invia(404, corpo, "text/plain; charset=utf-8")
                return
            raise ErroreRichiesta(404, "File non trovato.")
        estensione = file.suffix.lower()
        tipo = _TIPI.get(estensione) or mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        extra = {"Content-Security-Policy": CSP} if estensione == ".html" else {}
        extra["Cache-Control"] = "no-cache"
        self._invia(200, file.read_bytes(), tipo, extra, api=False)

    # ── API ──
    def _api(self, metodo: str, percorso: str, query: dict) -> None:
        percorso = percorso.rstrip("/") or "/"
        rotte = {
            ("GET", "/api/stato"): self._stato,
            ("GET", "/api/panoramica"): lambda: self._json(200, viste.panoramica(viste.oggi())),
            ("GET", "/api/rubrica"):
                lambda: self._json(200, viste.rubrica_vista(archivio.leggi_rubrica())),
            ("GET", "/api/audio-esempi"): lambda: self._json(200, audio_esempi()),
            ("GET", "/api/analisi"): lambda: self._json(200, lavoro.stato()),
            ("POST", "/api/analisi"): self._avvia_analisi,
            ("DELETE", "/api/analisi"): self._scarta,
            ("GET", "/api/proposta"): self._proposta,
            ("POST", "/api/proposta/correggi"): self._correggi,
            ("POST", "/api/proposta/riscrivi-sintesi"): self._riscrivi_sintesi,
            ("GET", "/api/approva/anteprima"): lambda: self._anteprima(query),
            ("POST", "/api/approva"): self._approva,
            ("GET", "/api/piano.csv"): self._piano_csv,
            ("POST", "/api/paracadute"): self._salva_paracadute,
            ("POST", "/api/paracadute/carica"): self._carica_paracadute,
            ("GET", "/api/riunioni"): lambda: self._json(200, viste.riunioni()),
        }
        azione = rotte.get((metodo, percorso))
        if azione is not None:
            azione()
            return
        if metodo == "GET" and percorso.startswith("/api/riunioni/"):
            self._riunione(percorso[len("/api/riunioni/"):])
            return
        if any(p == percorso for _, p in rotte) or percorso.startswith("/api/riunioni/"):
            raise ErroreRichiesta(404, "Operazione non disponibile su questo indirizzo.")
        raise ErroreRichiesta(404, "Indirizzo dell'API sconosciuto.")

    def _stato(self) -> None:
        motore, pronto = modello_pronto()
        self._json(200, {
            "evento": viste.evento(viste.oggi()),
            "analisi": lavoro.stato(),
            "modello": {"motore": motore, "pronto": pronto},
            "mailpit": mailpit_acceso(),
            "nodi_finti": config.nodi_finti(),
        })

    def _avvia_analisi(self) -> None:
        corpo = self._corpo(LIMITE_CORPO)
        data = str(corpo.get("data") or "").strip()
        if not formati.e_iso(data):
            raise ErroreRichiesta(400, "Indica il giorno della riunione prima di avviare l'analisi.")
        if formati.da_iso(data).year < revisione.ANNO_MINIMO:
            raise ErroreRichiesta(400, f"Il giorno della riunione deve essere dal "
                                       f"{revisione.ANNO_MINIMO} in poi.")
        ora = str(corpo.get("ora") or "").strip()
        if ora and not _ORA.fullmatch(ora):
            raise ErroreRichiesta(400, "Ora non valida: scrivila come HH:MM (per esempio 09:30).")
        parti = parti_audio(corpo)
        try:
            lavoro.avvia(parti, data, ora)
        except lavoro.LavoroOccupato as e:
            raise ErroreRichiesta(409, str(e)) from None
        self._json(202, lavoro.stato())

    def _scarta(self) -> None:
        with _lucchetto_proposta:
            lavoro.scarta()
        self._json(200, lavoro.stato())

    def _proposta_o_errore(self, codice: int = 404):
        p = lavoro.proposta()
        if p is None:
            raise ErroreRichiesta(codice, "Non c'è nessuna proposta da rivedere: avvia prima "
                                          "l'analisi di una riunione.")
        return p

    def _proposta(self) -> None:
        self._json(200, viste.proposta(self._proposta_o_errore()))

    def _sostituisci(self, nuova) -> None:
        try:
            lavoro.imposta_proposta(nuova)
        except lavoro.LavoroOccupato as e:
            raise ErroreRichiesta(409, str(e)) from None

    def _correggi(self) -> None:
        azione = self._corpo()
        with _lucchetto_proposta:
            p = self._proposta_o_errore()
            try:
                nuova = revisione.correggi(p, azione)
            except revisione.CorrezioneErrore as e:
                raise ErroreRichiesta(400, str(e) or "Correzione non valida.") from None
            except archivio.ErroreArchivio as e:
                raise ErroreRichiesta(400, str(e) or "Dati del progetto non validi.") from None
            self._sostituisci(nuova)
        self._json(200, viste.proposta(nuova))

    def _riscrivi_sintesi(self) -> None:
        self._corpo()
        with _lucchetto_proposta:
            p = self._proposta_o_errore()
            try:
                nuova = revisione.riscrivi_sintesi(p)
            except llm.LLMErrore as e:
                raise ErroreRichiesta(400, f"La sintesi non è stata riscritta: {e}") from None
            self._sostituisci(nuova)
        self._json(200, viste.proposta(nuova))

    @staticmethod
    def _nota_da_passare(p, nota) -> Optional[str]:
        """La nota cambia l'impronta: si passa solo se diversa da quella già nella proposta."""
        if nota is None:
            return None
        attuale = p.semaforo.nota if p.semaforo is not None else ""
        testo = str(nota).strip()
        return None if testo == (attuale or "").strip() else testo

    def _anteprima(self, query: dict) -> None:
        approvatore = (query.get("approvatore") or [""])[0].strip()
        nota = query.get("nota", [None])[0]
        p = self._proposta_o_errore()
        try:
            risultato = approvazione.anteprima(p, approvatore, self._nota_da_passare(p, nota))
        except approvazione.ApprovazioneErrore as e:
            raise ErroreRichiesta(e.codice, str(e)) from None
        self._json(200, viste.anteprima(risultato))

    def _approva(self) -> None:
        corpo = self._corpo()
        approvatore = str(corpo.get("approvatore") or "").strip()
        impronta = str(corpo.get("impronta") or "").strip()
        scelte = corpo.get("scelte")
        if scelte is not None and (not isinstance(scelte, list)
                                   or any(not isinstance(c, str) for c in scelte)):
            raise ErroreRichiesta(400, "Scelta delle email non valida: aggiorna la pagina e riprova.")
        with _lucchetto_proposta:
            p = lavoro.proposta()
            if p is None:
                raise ErroreRichiesta(409, "Non c'è nessuna proposta da approvare: forse è già "
                                           "stata approvata o scartata.")
            try:
                risultato = approvazione.approva(p, approvatore,
                                                 self._nota_da_passare(p, corpo.get("nota")),
                                                 impronta=impronta, selezione=scelte)
            except approvazione.ApprovazioneErrore as e:
                raise ErroreRichiesta(e.codice, str(e)) from None
            lavoro.scarta()   # dopo la conferma la proposta si scarta: niente doppio invio
        self._json(200, viste.esito_approvazione(risultato, p.id_riunione))

    def _piano_csv(self) -> None:
        corpo = esporta.piano_csv(archivio.leggi_task(), archivio.leggi_rubrica())
        self._invia(200, corpo, "text/csv; charset=utf-8",
                    {"Content-Disposition": 'attachment; filename="piano.csv"'})

    def _salva_paracadute(self) -> None:
        self._corpo()
        p = self._proposta_o_errore()
        try:
            percorso = paracadute.salva(p)
        except OSError:
            raise ErroreRichiesta(409, "Non riesco a salvare i risultati: controlla che la "
                                       "cartella dei dati sia scrivibile.") from None
        self._json(200, {"salvato": percorso.name})

    def _carica_paracadute(self) -> None:
        corpo = self._corpo()
        nome = corpo.get("nome")
        if nome is not None and not isinstance(nome, str):
            raise ErroreRichiesta(400, "Nome del risultato salvato non valido.")
        with _lucchetto_proposta:
            try:
                p = paracadute.carica(nome or None)
            except paracadute.ParacaduteErrore as e:
                raise ErroreRichiesta(404, str(e)) from None
            try:
                lavoro.imposta_proposta(p, nuova=True)
            except lavoro.LavoroOccupato as e:
                raise ErroreRichiesta(409, str(e)) from None
        self._json(200, lavoro.stato())

    def _riunione(self, rid: str) -> None:
        if not archivio.id_riunione_valido(rid):
            raise ErroreRichiesta(404, "Riunione non trovata.")
        vista = viste.riunione(rid)
        if vista is None:
            raise ErroreRichiesta(404, "Riunione non trovata.")
        self._json(200, vista)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def crea_server(porta: int = 8000) -> Server:
    """Server sempre e solo su 127.0.0.1 (porta 0 = una porta libera, per i test)."""
    return Server((INDIRIZZO, porta), Gestore)
