"""Interfaccia web: server locale in un thread (porta libera), nodi finti, nessuna chiamata cloud."""
from __future__ import annotations

import http.client
import json
import re
import threading
import urllib.error
import urllib.request

import pytest

from agenti import lavoro, posta
from web import server

ATTESA = 30
DATA = "2026-12-03"
CODICI_INTERNI = re.compile(r"\b(P0\d|T0\d\d|R0\d\d|A\d{1,2})\b")
CHIAVI_ID = {"id", "assegnatario_id", "azione_id", "chiave", "id_riunione", "persona_id",
             "campo", "livello", "tipo", "stato", "aggiornamento", "decisione", "impatto",
             "data_iso", "scadenza_iso"}


@pytest.fixture
def web(dati, monkeypatch):
    """Server avviato su 127.0.0.1 in un thread, con nodi finti e SMTP che rifiuta subito."""
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")

    def smtp_rifiutato(*args, **kwargs):
        raise ConnectionRefusedError("Mailpit spento (test)")
    monkeypatch.setattr(posta.smtplib, "SMTP", smtp_rifiutato)
    lavoro.scarta()
    lavoro.attendi(ATTESA)
    lavoro.scarta()
    httpd = server.crea_server(0)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    porta = httpd.server_address[1]
    yield f"http://127.0.0.1:{porta}", porta
    httpd.shutdown()
    httpd.server_close()
    lavoro.scarta()
    lavoro.attendi(ATTESA)
    lavoro.scarta()


def chiama(base: str, metodo: str, percorso: str, corpo=None, intestazioni=None):
    dati = None if corpo is None else json.dumps(corpo).encode("utf-8")
    req = urllib.request.Request(base + percorso, data=dati, method=metodo,
                                 headers={"Content-Type": "application/json", **(intestazioni or {})})
    try:
        with urllib.request.urlopen(req, timeout=ATTESA) as r:
            testo = r.read()
            tipo = r.headers.get("Content-Type", "")
            return r.status, (json.loads(testo) if "json" in tipo else testo), r.headers
    except urllib.error.HTTPError as e:
        testo = e.read()
        return e.code, json.loads(testo), e.headers


def attendi_pronta(base: str) -> dict:
    assert lavoro.attendi(ATTESA)
    _, stato, _ = chiama(base, "GET", "/api/analisi")
    return stato


def raccogli_testi(valore, chiave: str = ""):
    """Tutti i testi da mostrare (esclusi i campi che sono solo chiavi)."""
    if isinstance(valore, dict):
        for k, v in valore.items():
            if k not in CHIAVI_ID:
                yield from raccogli_testi(v, k)
    elif isinstance(valore, list):
        for v in valore:
            yield from raccogli_testi(v, chiave)
    elif isinstance(valore, str):
        yield chiave, valore


def senza_codici(vista) -> list[tuple[str, str]]:
    return [(k, t) for k, t in raccogli_testi(vista) if CODICI_INTERNI.search(t)]


def avvia_e_attendi(base: str) -> dict:
    codice, risposta, _ = chiama(base, "POST", "/api/analisi", {"data": DATA, "ora": "09:30",
                                                                "parti": []})
    assert codice == 202, risposta
    stato = attendi_pronta(base)
    assert stato["stato"] == "pronta", stato
    return stato


# ── stato, panoramica, rubrica ─────────────────────────────────────────
def test_stato(web):
    base, _ = web
    codice, s, intest = chiama(base, "GET", "/api/stato")
    assert codice == 200
    assert intest["Cache-Control"] == "no-store"
    assert s["evento"]["nome"] == "Fiera di Milano"
    assert s["evento"]["data"] == "18-12-2026" and s["evento"]["data_iso"] == "2026-12-18"
    assert isinstance(s["evento"]["giorni_mancanti"], int)
    assert s["analisi"]["stato"] == "fermo"
    assert s["modello"] == {"motore": "anthropic", "pronto": False}
    assert s["mailpit"] is False and s["nodi_finti"] is True
    assert "api_key" not in json.dumps(s).lower()


def test_panoramica_e_rubrica(web):
    base, _ = web
    codice, p, _ = chiama(base, "GET", "/api/panoramica")
    assert codice == 200
    assert set(p) >= {"semaforo", "compiti", "rischi"}
    assert p["semaforo"]["etichetta"] in {"Pronto", "A rischio", "Non pronto"}
    codice, r, _ = chiama(base, "GET", "/api/rubrica")
    assert codice == 200 and len(r) == 5
    assert r[0] == {"id": "P01", "nome": "Luca", "cognome": "Moretti", "ruolo": "Project manager",
                    "email": "luca.moretti@esempio.it"}


def test_audio_esempi(web):
    base, _ = web
    codice, elenco, _ = chiama(base, "GET", "/api/audio-esempi")
    assert codice == 200 and isinstance(elenco, list)
    assert all(n.lower().endswith((".mp3", ".m4a", ".wav")) for n in elenco)


# ── analisi e proposta ─────────────────────────────────────────────────
def test_analisi_senza_data_400(web):
    base, _ = web
    codice, r, _ = chiama(base, "POST", "/api/analisi", {"data": "", "parti": []})
    assert codice == 400 and "giorno" in r["errore"]
    codice, r, _ = chiama(base, "POST", "/api/analisi", {"data": "0020-01-01", "parti": []})
    assert codice == 400
    codice, r, _ = chiama(base, "POST", "/api/analisi", {"data": DATA, "ora": "25:00"})
    assert codice == 400 and "Ora" in r["errore"]


def test_proposta_assente_404(web):
    base, _ = web
    codice, r, _ = chiama(base, "GET", "/api/proposta")
    assert codice == 404 and r["errore"]


def test_percorso_completo(web):
    base, _ = web
    avvia_e_attendi(base)

    # seconda analisi con una proposta pronta → 409
    codice, r, _ = chiama(base, "POST", "/api/analisi", {"data": DATA, "parti": []})
    assert codice == 409 and r["errore"]

    codice, v, _ = chiama(base, "GET", "/api/proposta")
    assert codice == 200
    assert v["data"] == "03-12-2026" and v["ora"] == "09:30"
    for campo in ("semaforo", "compiti_nuovi", "compiti_citati", "aperti_senza_responsabile",
                  "rischi_nuovi", "rischi_risolti", "accantonati", "buchi", "da_verificare",
                  "presenti", "sintesi", "sintesi_superata", "verbale", "nota", "email", "persone"):
        assert campo in v, campo
    assert len(v["persone"]) == 5 and len(v["presenti"]) == 5
    assert senza_codici(v) == [], senza_codici(v)

    # una correzione valida e una storta
    codice, v2, _ = chiama(base, "POST", "/api/proposta/correggi",
                           {"azione": "nota", "testo": "Serve conferma del fornitore."})
    assert codice == 200, v2
    assert v2["nota"] == "Serve conferma del fornitore."
    if v2["compiti_nuovi"]:
        tid = v2["compiti_nuovi"][0]["id"]
        codice, v3, _ = chiama(base, "POST", "/api/proposta/correggi",
                               {"azione": "modifica_task", "id": tid, "campo": "titolo",
                                "valore": "Titolo corretto a mano"})
        assert codice == 200, v3
        assert v3["compiti_nuovi"][0]["titolo"] == "Titolo corretto a mano"
    codice, r, _ = chiama(base, "POST", "/api/proposta/correggi", {"azione": "boh"})
    assert codice == 400 and r["errore"]
    codice, r, _ = chiama(base, "POST", "/api/proposta/correggi",
                          {"azione": "modifica_task", "id": "T999", "campo": "scadenza",
                           "valore": "0002-01-01"})
    assert codice == 400 and r["errore"]

    # con voci messe da parte non decise l'anteprima risponde 409
    codice, v, _ = chiama(base, "GET", "/api/proposta")
    if any(a["decisione"] == "" for a in v["accantonati"]):
        codice, r, _ = chiama(base, "GET", "/api/approva/anteprima?approvatore=P01")
        assert codice == 409 and "Decidi" in r["errore"]
    for a in v["accantonati"]:
        codice, v, _ = chiama(base, "POST", "/api/proposta/correggi",
                              {"azione": "decidi", "id": a["id"], "decisione": "togli"})
        assert codice == 200, v

    # approvatore sconosciuto → 400
    codice, r, _ = chiama(base, "GET", "/api/approva/anteprima?approvatore=P99")
    assert codice == 400 and r["errore"]

    codice, ant, _ = chiama(base, "GET", "/api/approva/anteprima?approvatore=P01")
    assert codice == 200, ant
    assert ant["impronta"] and isinstance(ant["email"], list)
    for e in ant["email"]:
        assert set(e) >= {"chiave", "tipo", "da", "a", "oggetto", "corpo", "scelta"}
    scelte = [e["chiave"] for e in ant["email"] if e["scelta"]]

    # impronta sbagliata → 409, niente scritto
    codice, r, _ = chiama(base, "POST", "/api/approva",
                          {"approvatore": "P01", "impronta": "sbagliata", "scelte": scelte})
    assert codice == 409
    codice, elenco, _ = chiama(base, "GET", "/api/riunioni")
    assert elenco == []

    codice, esito, _ = chiama(base, "POST", "/api/approva",
                              {"approvatore": "P01", "impronta": ant["impronta"],
                               "scelte": scelte, "nota": "Serve conferma del fornitore."})
    assert codice == 200, esito
    assert esito["inviate"] == 0 and esito["in_outbox"] == len(scelte) and esito["fallite"] == 0
    assert esito["id_riunione"] == "R202612030930"
    assert isinstance(esito["whatsapp"], str) and esito["whatsapp"]

    # doppia conferma → 409; la proposta non c'è più
    codice, r, _ = chiama(base, "POST", "/api/approva",
                          {"approvatore": "P01", "impronta": ant["impronta"], "scelte": scelte})
    assert codice == 409 and r["errore"]
    codice, _, _ = chiama(base, "GET", "/api/proposta")
    assert codice == 404

    # storico
    codice, elenco, _ = chiama(base, "GET", "/api/riunioni")
    assert codice == 200 and len(elenco) == 1
    voce = elenco[0]
    assert voce["id"] == "R202612030930" and voce["data"] == "03-12-2026"
    assert voce["approvato_da"] == "Luca Moretti"
    assert voce["semaforo"] in {"Pronto", "A rischio", "Non pronto"}
    codice, dett, _ = chiama(base, "GET", f"/api/riunioni/{voce['id']}")
    assert codice == 200 and dett["approvato_da"] == "Luca Moretti" and dett["whatsapp"]
    assert senza_codici({k: dett[k] for k in ("verbale", "semaforo", "whatsapp")}) == []
    codice, _, _ = chiama(base, "GET", "/api/riunioni/..%2F..%2Fsegreto")
    assert codice == 404
    codice, _, _ = chiama(base, "GET", "/api/riunioni/R19990101")
    assert codice == 404

    # piano per Excel
    req = urllib.request.Request(base + "/api/piano.csv")
    with urllib.request.urlopen(req, timeout=ATTESA) as r:
        assert r.status == 200
        assert "attachment" in r.headers["Content-Disposition"]
        testo = r.read().decode("utf-8-sig")
    assert testo.splitlines()[0] == "Compito;Responsabile;Scadenza;Stato;Critico"

    # panoramica sul piano salvato: nessun codice interno nei testi
    codice, pan, _ = chiama(base, "GET", "/api/panoramica")
    assert codice == 200 and senza_codici(pan) == [], senza_codici(pan)


def test_scarta_e_paracadute(web):
    base, _ = web
    avvia_e_attendi(base)
    codice, r, _ = chiama(base, "POST", "/api/paracadute", {})
    assert codice == 200 and r["salvato"].endswith(".json")
    codice, s, _ = chiama(base, "DELETE", "/api/analisi")
    assert codice == 200 and s["stato"] == "fermo"
    codice, s, _ = chiama(base, "POST", "/api/paracadute/carica", {})
    assert codice == 200 and s["stato"] == "pronta"
    codice, r, _ = chiama(base, "POST", "/api/paracadute/carica", {})
    assert codice == 409
    codice, v, _ = chiama(base, "GET", "/api/proposta")
    assert codice == 200 and v["data"] == "03-12-2026"


def test_voce_messa_da_parte_va_decisa_prima_dell_anteprima(web):
    """La fixture dei nodi finti non mette nulla da parte: se ne aggiunge una a mano, poi la
    persona decide con l'azione «decidi» come fa la pagina (decisione «togli»)."""
    from agenti.stato import Accantonato
    base, _ = web
    avvia_e_attendi(base)
    p = lavoro.proposta().model_copy(deep=True)
    p.modifiche.accantonati.append(Accantonato(
        id="A1", tipo="task", titolo="Ordinare i badge", motivo="Somiglia a un compito già aperto."))
    lavoro.imposta_proposta(p)
    codice, v, _ = chiama(base, "GET", "/api/proposta")
    assert codice == 200 and v["accantonati"][0]["titolo"] == "Ordinare i badge"
    assert v["accantonati"][0]["decisione"] == "" and v["da_decidere"] == 1
    approvatore = v["persone"][0]["id"]
    codice, r, _ = chiama(base, "GET", f"/api/approva/anteprima?approvatore={approvatore}")
    assert codice == 409 and r["errore"]
    codice, v, _ = chiama(base, "POST", "/api/proposta/correggi",
                          {"azione": "decidi", "id": "A1", "decisione": "togli"})
    assert codice == 200 and v["accantonati"][0]["decisione"] == "togli" and v["da_decidere"] == 0
    codice, r, _ = chiama(base, "GET", f"/api/approva/anteprima?approvatore={approvatore}")
    assert codice == 200 and r["impronta"], r


def correggi_api(base: str, azione: dict):
    return chiama(base, "POST", "/api/proposta/correggi", azione)


def email_compito(vista: dict) -> dict:
    """L'email del compito preparata dai nodi finti (compito con email, per i clienti VIP)."""
    return next(e for e in vista["email"] if e["tipo"] in ("task", "invito"))


def test_mittente_email_compito_segue_chi_ha_il_compito_adesso(web):
    """Al passo ② il mittente è quello che userà l'approvazione: chi ha il compito dopo le
    correzioni, altrimenti chi approva (non il mittente salvato all'analisi)."""
    base, _ = web
    avvia_e_attendi(base)
    _, v, _ = chiama(base, "GET", "/api/proposta")
    em = email_compito(v)
    assert em["da"] == "giulia.ferri@esempio.it" and em["da_nome"] == "Giulia Ferri"
    tid = next(t["id"] for t in v["compiti_nuovi"] if t["tipo"] == "email")

    codice, v, _ = correggi_api(base, {"azione": "modifica_task", "id": tid,
                                       "campo": "assegnatario_id", "valore": "P03"})
    assert codice == 200, v
    em = email_compito(v)
    assert em["da"] == "marco.bianchi@esempio.it" and em["da_nome"] == "Marco Bianchi"
    codice, ant, _ = chiama(base, "GET", "/api/approva/anteprima?approvatore=P01")
    assert codice == 200, ant
    dei_compiti = [e for e in ant["email"] if e["tipo"] in ("task", "invito")]
    assert dei_compiti and all(e["da"] == "marco.bianchi@esempio.it" for e in dei_compiti)

    # nessun responsabile: parte da chi approva (scelto al passo ③)
    codice, v, _ = correggi_api(base, {"azione": "modifica_task", "id": tid,
                                       "campo": "assegnatario_id", "valore": ""})
    assert codice == 200, v
    em = email_compito(v)
    assert em["da"] == "" and em["da_nome"] == "Chi approva"
    codice, ant, _ = chiama(base, "GET", "/api/approva/anteprima?approvatore=P04")
    assert codice == 200, ant
    dei_compiti = [e for e in ant["email"] if e["tipo"] in ("task", "invito")]
    assert dei_compiti and all(e["da"] == "elena.rinaldi@esempio.it" for e in dei_compiti)
    # il mittente fisso del sollecito non cambia
    sollecito = next(e for e in v["email"] if e["tipo"] == "sollecito")
    assert sollecito["da"] == "marco.bianchi@esempio.it" and sollecito["da_nome"] == "Marco Bianchi"


def test_voci_tenute_nei_compiti_e_rischi_nuovi_si_correggono(web):
    """Le voci messe da parte e tenute («Aggiungi lo stesso») compaiono tra i compiti e i rischi
    nuovi con un id stabile e si correggono come le altre righe."""
    from agenti.stato import Accantonato, Rischio, Task
    base, _ = web
    avvia_e_attendi(base)
    p = lavoro.proposta().model_copy(deep=True)
    riga_t = Task(id="", titolo="Ordinare i badge", assegnatario_id="P05",
                  riunione_origine=p.id_riunione).model_dump()
    riga_r = Rischio(id="", descrizione="Badge in ritardo", impatto="alto",
                     riunione_origine=p.id_riunione).model_dump()
    p.modifiche.accantonati += [
        Accantonato(id="A1", tipo="task", titolo="Ordinare i badge",
                    motivo="Somiglia a un compito già aperto.", riga=riga_t),
        Accantonato(id="A2", tipo="rischio", titolo="Badge in ritardo",
                    motivo="Sembra un problema già superato.", riga=riga_r)]
    lavoro.imposta_proposta(p)
    _, v, _ = chiama(base, "GET", "/api/proposta")
    assert all(t["titolo"] != "Ordinare i badge" for t in v["compiti_nuovi"])    # non ancora decisa
    assert all(r["descrizione"] != "Badge in ritardo" for r in v["rischi_nuovi"])

    for aid in ("A1", "A2"):
        codice, v, _ = correggi_api(base, {"azione": "decidi", "id": aid, "decisione": "tieni"})
        assert codice == 200, v
    tenuto = next(t for t in v["compiti_nuovi"] if t["titolo"] == "Ordinare i badge")
    assert tenuto["id"] and tenuto["tenuto"] is True
    assert tenuto["responsabile"] == "Stefano Greco" and tenuto["reparto"] == "Vendite"
    tid = tenuto["id"]
    assert all(t["tenuto"] is False for t in v["compiti_nuovi"] if t["id"] != tid)
    rischio = next(r for r in v["rischi_nuovi"] if r["descrizione"] == "Badge in ritardo")
    assert rischio["id"] and rischio["tenuto"] is True
    rid = rischio["id"]

    for azione in ({"azione": "modifica_task", "id": tid, "campo": "titolo",
                    "valore": "Ordinare i badge per lo stand"},
                   {"azione": "modifica_task", "id": tid, "campo": "assegnatario_id", "valore": "P02"},
                   {"azione": "modifica_task", "id": tid, "campo": "scadenza", "valore": "2026-12-12"},
                   {"azione": "modifica_task", "id": tid, "campo": "critico", "valore": True},
                   {"azione": "azione_rischio", "id": rid, "task_id": tid}):
        codice, v, _ = correggi_api(base, azione)
        assert codice == 200, (azione, v)
    tenuto = next(t for t in v["compiti_nuovi"] if t["id"] == tid)
    assert tenuto["titolo"] == "Ordinare i badge per lo stand"
    assert tenuto["responsabile"] == "Giulia Ferri" and tenuto["assegnatario_id"] == "P02"
    assert tenuto["scadenza"] == "12-12-2026" and tenuto["scadenza_iso"] == "2026-12-12"
    assert tenuto["critico"] is True
    rischio = next(r for r in v["rischi_nuovi"] if r["id"] == rid)
    assert rischio["azione_id"] == tid and rischio["azione"] == "Ordinare i badge per lo stand"
    assert senza_codici(v) == [], senza_codici(v)

    # togli: la voce torna «non aggiungere» e il rischio perde l'azione
    codice, v, _ = correggi_api(base, {"azione": "togli_task", "id": tid})
    assert codice == 200, v
    assert all(t["id"] != tid for t in v["compiti_nuovi"])
    assert next(a for a in v["accantonati"] if a["id"] == "A1")["decisione"] == "togli"
    rischio = next(r for r in v["rischi_nuovi"] if r["id"] == rid)
    assert rischio["azione_id"] == "" and rischio["azione"] == ""
    codice, v, _ = correggi_api(base, {"azione": "togli_rischio", "id": rid})
    assert codice == 200, v
    assert all(r["id"] != rid for r in v["rischi_nuovi"])


def test_indirizzi_per_scegliere_i_destinatari(web):
    """La vista espone rubrica, clienti VIP e fornitori con nomi leggibili (nessun codice)."""
    base, _ = web
    avvia_e_attendi(base)
    _, v, _ = chiama(base, "GET", "/api/proposta")
    indirizzi = v["indirizzi"]
    assert all(set(i) == {"email", "nome", "tipo"} for i in indirizzi)
    assert {"email": "luca.moretti@esempio.it", "nome": "Luca Moretti", "tipo": "persona"} in indirizzi
    assert {"email": "a.rossi@cliente-alfa.it", "nome": "Anna Rossi (Alfa Srl)",
            "tipo": "cliente"} in indirizzi
    assert {"email": "campionaria@esempio.it", "nome": "Campionaria Srl",
            "tipo": "fornitore"} in indirizzi
    assert len(indirizzi) == 5 + 4 + 1
    assert [i["tipo"] for i in indirizzi] == ["persona"] * 5 + ["cliente"] * 4 + ["fornitore"]
    em = email_compito(v)
    assert em["destinatari_modificabili"] is True and em["manca_destinatario"] is False
    assert {"email": "a.rossi@cliente-alfa.it", "nome": "Anna Rossi (Alfa Srl)"} in em["destinatari"]
    sollecito = next(e for e in v["email"] if e["tipo"] == "sollecito")
    assert sollecito["destinatari_modificabili"] is False
    assert sollecito["destinatari"] == [{"email": "campionaria@esempio.it", "nome": "Campionaria Srl"}]
    assert senza_codici(v) == [], senza_codici(v)


def test_destinatari_email_dalla_pagina(web):
    """Azione destinatari_email: cambia la chiave, una email tolta resta tolta, lista vuota
    ammessa (non parte), indirizzi fuori anagrafica e solleciti rifiutati con una frase chiara."""
    base, _ = web
    avvia_e_attendi(base)
    _, v, _ = chiama(base, "GET", "/api/proposta")
    em = email_compito(v)
    codice, v, _ = correggi_api(base, {"azione": "togli_email", "chiave": em["chiave"]})
    assert codice == 200 and email_compito(v)["tolta"] is True

    nuovi = ["giulia.ferri@esempio.it", "a.rossi@cliente-alfa.it"]
    codice, v, _ = correggi_api(base, {"azione": "destinatari_email", "chiave": em["chiave"],
                                       "destinatari": nuovi})
    assert codice == 200, v
    em2 = email_compito(v)
    assert sorted(em2["a"]) == sorted(nuovi) and em2["chiave"] != em["chiave"]
    assert em2["tolta"] is True                                     # resta tolta con la chiave nuova
    assert {"email": "giulia.ferri@esempio.it", "nome": "Giulia Ferri"} in em2["destinatari"]
    codice, v, _ = correggi_api(base, {"azione": "rimetti_email", "chiave": em2["chiave"]})
    assert codice == 200 and email_compito(v)["tolta"] is False

    codice, v, _ = correggi_api(base, {"azione": "destinatari_email", "chiave": em2["chiave"],
                                       "destinatari": []})
    assert codice == 200, v
    em3 = email_compito(v)
    assert em3["a"] == [] and em3["destinatari"] == [] and em3["manca_destinatario"] is True

    codice, r, _ = correggi_api(base, {"azione": "destinatari_email", "chiave": em3["chiave"],
                                       "destinatari": ["sconosciuto@altrove.it"]})
    assert codice == 400 and r["errore"] and not CODICI_INTERNI.search(r["errore"])
    sollecito = next(e for e in v["email"] if e["tipo"] == "sollecito")
    codice, r, _ = correggi_api(base, {"azione": "destinatari_email", "chiave": sollecito["chiave"],
                                       "destinatari": ["giulia.ferri@esempio.it"]})
    assert codice == 400 and r["errore"] and not CODICI_INTERNI.search(r["errore"])
    _, v, _ = chiama(base, "GET", "/api/proposta")
    assert email_compito(v)["a"] == []                              # gli errori non cambiano nulla


def test_pagina_sceglie_i_destinatari_senza_html(web):
    """app.js: scelta dei destinatari con l'azione destinatari_email, frase chiara se manca il
    destinatario, testi solo con textContent/createElement."""
    base, _ = web
    codice, testo, _ = chiama(base, "GET", "/static/app.js")
    assert codice == 200
    testo = testo.decode("utf-8")
    assert "destinatari_email" in testo
    assert "Manca il destinatario: scegli a chi mandarla, altrimenti non parte" in testo
    assert "indirizzi" in testo
    for vietato in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert vietato not in testo, vietato


def test_riscrivi_sintesi_con_nodi_finti(web):
    base, _ = web
    avvia_e_attendi(base)
    codice, v, _ = chiama(base, "POST", "/api/proposta/riscrivi-sintesi", {})
    assert codice == 200, v
    assert "sintesi" in v


# ── sicurezza ──────────────────────────────────────────────────────────
def _grezza(porta: int, metodo: str, percorso: str, intestazioni: dict, corpo: bytes = b""):
    conn = http.client.HTTPConnection("127.0.0.1", porta, timeout=ATTESA)
    conn.putrequest(metodo, percorso, skip_host=True)
    for k, v in intestazioni.items():
        conn.putheader(k, v)
    conn.putheader("Content-Length", str(len(corpo)))
    conn.endheaders()
    if corpo:
        conn.send(corpo)
    r = conn.getresponse()
    dati = json.loads(r.read() or b"{}")
    conn.close()
    return r.status, dati


def test_host_estraneo_403(web):
    _, porta = web
    codice, r = _grezza(porta, "GET", "/api/stato", {"Host": "esempio.com"})
    assert codice == 403 and r["errore"]
    codice, r = _grezza(porta, "GET", "/api/stato", {"Host": f"localhost:{porta}"})
    assert codice == 200


def test_origin_estraneo_403(web):
    base, porta = web
    corpo = json.dumps({"data": DATA, "parti": []}).encode()
    codice, r = _grezza(porta, "POST", "/api/analisi",
                        {"Host": f"127.0.0.1:{porta}", "Origin": "http://cattivo.example",
                         "Content-Type": "application/json"}, corpo)
    assert codice == 403 and r["errore"]
    assert lavoro.stato()["stato"] == "fermo"
    codice, r = _grezza(porta, "DELETE", "/api/analisi",
                        {"Host": f"127.0.0.1:{porta}", "Origin": "http://127.0.0.1:1"})
    assert codice == 403
    codice, r = _grezza(porta, "DELETE", "/api/analisi",
                        {"Host": f"127.0.0.1:{porta}", "Origin": f"http://localhost:{porta}"})
    assert codice == 200


def test_errore_con_corpo_non_sporca_la_connessione(web):
    """Un errore prima di leggere il corpo (API sconosciuta) non lascia byte nella connessione:
    la richiesta seguente sulla stessa connessione risponde normalmente."""
    _, porta = web
    conn = http.client.HTTPConnection("127.0.0.1", porta, timeout=ATTESA)
    corpo = json.dumps({"x": "y" * 5000}).encode()
    conn.request("POST", "/api/inesistente", body=corpo, headers={"Content-Type": "application/json"})
    r = conn.getresponse()
    assert r.status == 404 and json.loads(r.read())["errore"]
    conn.request("GET", "/api/analisi")
    r = conn.getresponse()
    assert r.status == 200 and json.loads(r.read())["stato"] == "fermo"
    conn.close()


def test_corpo_troppo_grande_413(web):
    _, porta = web
    conn = http.client.HTTPConnection("127.0.0.1", porta, timeout=ATTESA)
    conn.putrequest("POST", "/api/analisi")
    conn.putheader("Content-Type", "application/json")
    conn.putheader("Content-Length", str(server.LIMITE_CORPO + 1))
    conn.endheaders()
    r = conn.getresponse()
    dati = json.loads(r.read())
    conn.close()
    assert r.status == 413 and "troppo grandi" in dati["errore"]


def test_json_storto_400_e_api_sconosciuta_404(web):
    _, porta = web
    codice, r = _grezza(porta, "POST", "/api/proposta/correggi",
                        {"Host": f"127.0.0.1:{porta}", "Content-Type": "application/json"},
                        b"{non json")
    assert codice == 400 and r["errore"]
    codice, r = _grezza(porta, "GET", "/api/niente", {"Host": f"127.0.0.1:{porta}"})
    assert codice == 404 and r["errore"]


def test_statici_senza_uscire_dalla_cartella(web):
    _, porta = web
    for percorso in ("/static/..%2F..%2F.env", "/static/../server.py", "/static/.env"):
        conn = http.client.HTTPConnection("127.0.0.1", porta, timeout=ATTESA)
        conn.request("GET", percorso)
        r = conn.getresponse()
        r.read()
        conn.close()
        assert r.status == 404, percorso


def test_compito_aperto_assegnato_mostra_la_persona_scelta(dati):
    """Dopo «riassegna» la riga dei compiti già aperti senza responsabile mostra chi è stato scelto."""
    from agenti import archivio
    from agenti.stato import Modifiche, Proposta, Task
    from web import viste
    archivio.salva_task([Task(id="T001", titolo="Catalogo nuovo", critico=True)])
    p = Proposta(id_riunione="R20261210", data="2026-12-10",
                 modifiche=Modifiche(riassegnati={"T001": "P05"}))
    riga = viste.proposta(p)["aperti_senza_responsabile"][0]
    assert riga["assegnatario_id"] == "P05"
    assert riga["responsabile"] == "Stefano Greco"
    assert riga["da_confermare"] is True
    vuota = viste.proposta(Proposta(id_riunione="R20261210", data="2026-12-10"))["aperti_senza_responsabile"][0]
    assert vuota["responsabile"] == "" and vuota["da_confermare"] is False
