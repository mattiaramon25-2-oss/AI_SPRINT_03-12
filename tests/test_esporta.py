"""Uscite del passo 3: novità per la Direzione, stato, verbale agli assenti, WhatsApp, CSV per Excel."""
from __future__ import annotations

import csv
import io
import re

import pytest

from agenti import esporta
from agenti.stato import (NON_IDENTIFICATO, Persona, Progetto, Readiness, Rischio, Task,
                          Verbale)


DATA_RIUNIONE = "2026-12-03"  # data fissa, mai "oggi"
RUBRICA = [
    Persona(id="P01", nome="Luca", cognome="Moretti", ruolo="Project manager", email="luca.moretti@esempio.it"),
    Persona(id="P02", nome="Giulia", cognome="Ferri", ruolo="Marketing", email="giulia.ferri@esempio.it"),
    Persona(id="P03", nome="Marco", cognome="Bianchi", ruolo="Logistica", email="marco.bianchi@esempio.it"),
    Persona(id="P04", nome="Elena", cognome="Rinaldi", ruolo="Direzione", email="elena.rinaldi@esempio.it"),
    Persona(id="P05", nome="Stefano", cognome="Greco", ruolo="Vendite", email="stefano.greco@esempio.it"),
]
PROGETTO = Progetto(nome_evento="Fiera di Milano", data_evento="2026-12-18", luogo="Milano")
NOMI = ["Luca", "Moretti", "Giulia", "Ferri", "Marco", "Bianchi", "Elena", "Rinaldi", "Stefano", "Greco"]

SEMAFORO = Readiness(livello="A_RISCHIO", motivi=["Compito critico scaduto (Logistica)"],
                     nota="Da ricontrollare entro venerdì.")
VERBALE = Verbale(
    sintesi="Riunione **operativa** sulla fiera. #urgente | ok 🚀",
    partecipanti=["Luca Moretti", "Giulia Ferri"],
    decisioni=["Si conferma lo stand grande"],
    task=["Prenotare i furgoni — Logistica, entro 10-12-2026"],
    rischi=["Ritardo dei campioni (impatto alto)"],
    domande_aperte=["Chi segue i clienti VIP?"],
)


def _task(id, titolo, ass, stato="aperto", scadenza="", critico=False):
    return Task(id=id, titolo=titolo, assegnatario_id=ass, stato=stato, scadenza=scadenza,
                critico=critico)


# ── novità della riunione ──────────────────────────────────────────────
def test_novita_compiti_e_rischi_con_reparto_mai_nomi():
    prima_t = [_task("T001", "Prenotare i furgoni", "P03"),
               _task("T002", "Preparare il listino", NON_IDENTIFICATO),
               _task("T003", "Stampare i badge", "P02", scadenza="2026-12-08")]
    dopo_t = [_task("T001", "Prenotare i furgoni", "P03", stato="completato"),
              _task("T002", "Preparare il listino", "P05"),
              _task("T003", "Stampare i badge", "P02", scadenza="2026-12-12"),
              _task("T004", "Chiamare il fornitore", "P03", scadenza="2026-12-10", critico=True)]
    prima_r = [Rischio(id="R001", descrizione="Ritardo dei campioni", impatto="alto")]
    dopo_r = [Rischio(id="R001", descrizione="Ritardo dei campioni", impatto="alto", stato="risolto"),
              Rischio(id="R002", descrizione="Pioggia durante il montaggio", impatto="medio")]

    novita = esporta.novita_riunione(prima_t, prima_r, dopo_t, dopo_r, RUBRICA)
    testo = "\n".join(novita)

    riga_t1 = next(r for r in novita if "Prenotare i furgoni" in r)
    assert "completato" in riga_t1 and "Logistica" in riga_t1
    riga_t2 = next(r for r in novita if "Preparare il listino" in r)
    assert "assegnato" in riga_t2 and "Vendite" in riga_t2
    riga_t3 = next(r for r in novita if "Stampare i badge" in r)
    assert "12-12-2026" in riga_t3
    riga_t4 = next(r for r in novita if "Chiamare il fornitore" in r)
    assert riga_t4.startswith("Nuovo compito") and "Logistica" in riga_t4 and "10-12-2026" in riga_t4
    assert any(r.startswith("Nuovo rischio") and "Pioggia" in r for r in novita)
    assert any(r.startswith("Rischio risolto") and "Ritardo dei campioni" in r for r in novita)
    for nome in NOMI:
        assert not re.search(rf"\b{nome}\b", testo), nome
    assert "P03" not in testo and "P05" not in testo


def test_novita_vuote_se_nulla_cambia():
    t = [_task("T001", "Prenotare i furgoni", "P03")]
    r = [Rischio(id="R001", descrizione="Ritardo", impatto="alto")]
    assert esporta.novita_riunione(t, r, list(t), list(r), RUBRICA) == []


def test_novita_compito_nuovo_senza_responsabile():
    novita = esporta.novita_riunione([], [], [_task("T001", "Allestire lo stand", NON_IDENTIFICATO)],
                                     [], RUBRICA)
    assert len(novita) == 1 and "da definire" in novita[0]


# ── stato dell'evento alla Direzione ───────────────────────────────────
def test_email_stato_alla_direzione_da_chi_approva():
    novita = ["Nuovo compito: «Chiamare il fornitore» — Logistica"]
    bozza = esporta.email_stato(SEMAFORO, novita, PROGETTO, RUBRICA, "P01", DATA_RIUNIONE)
    assert bozza is not None
    assert bozza.tipo == "stato"
    assert bozza.destinatari == ["elena.rinaldi@esempio.it"]
    assert bozza.mittente == "luca.moretti@esempio.it"
    assert "03-12-2026" in bozza.oggetto and "Fiera di Milano" in bozza.oggetto
    assert "A rischio" in bozza.corpo
    assert "Chiamare il fornitore" in bozza.corpo
    assert "Compito critico scaduto (Logistica)" in bozza.corpo
    assert "Da ricontrollare entro venerdì." in bozza.corpo
    assert "A_RISCHIO" not in bozza.corpo


def test_email_stato_assente_senza_direzione():
    senza = [p for p in RUBRICA if p.ruolo != "Direzione"]
    assert esporta.email_stato(SEMAFORO, [], PROGETTO, senza, "P01", DATA_RIUNIONE) is None


def test_email_stato_senza_novita_lo_dice():
    bozza = esporta.email_stato(Readiness(livello="PRONTO"), [], PROGETTO, RUBRICA, "P01", DATA_RIUNIONE)
    assert "Pronto" in bozza.corpo and "Nessuna novità" in bozza.corpo


# ── verbale agli assenti ───────────────────────────────────────────────
def test_email_assenti_solo_a_chi_non_cera_escluso_chi_approva():
    bozze = esporta.email_assenti(VERBALE, SEMAFORO, ["P01", "P02"], RUBRICA, "P01", PROGETTO,
                                  DATA_RIUNIONE)
    destinatari = sorted(d for b in bozze for d in b.destinatari)
    assert destinatari == ["elena.rinaldi@esempio.it", "marco.bianchi@esempio.it",
                           "stefano.greco@esempio.it"]
    for b in bozze:
        assert b.tipo == "verbale"
        assert b.mittente == "luca.moretti@esempio.it"
        assert len(b.destinatari) == 1
        assert "03-12-2026" in b.oggetto
        assert "Si conferma lo stand grande" in b.corpo
        assert "Chi segue i clienti VIP?" in b.corpo
        assert "A rischio" in b.corpo


def test_email_assenti_senza_presenti_va_a_tutti_tranne_chi_approva():
    # errore 30: "voce non riconosciuta" non vuol dire "assente", ma senza elenco va a tutti
    bozze = esporta.email_assenti(VERBALE, SEMAFORO, [], RUBRICA, "P01", PROGETTO, DATA_RIUNIONE)
    assert len(bozze) == 4
    assert all("luca.moretti@esempio.it" not in b.destinatari for b in bozze)


def test_email_assenti_tutti_presenti_nessuna_bozza():
    ids = [p.id for p in RUBRICA]
    assert esporta.email_assenti(VERBALE, SEMAFORO, ids, RUBRICA, "P01", PROGETTO, DATA_RIUNIONE) == []


# ── WhatsApp ───────────────────────────────────────────────────────────
def test_whatsapp_testo_semplice():
    testo = esporta.whatsapp(VERBALE, SEMAFORO, PROGETTO, DATA_RIUNIONE)
    righe = testo.splitlines()
    assert righe[0] == "Fiera di Milano — riunione del 03-12-2026"
    assert "Stato dell'evento: A rischio" in righe
    assert "Prenotare i furgoni" in testo
    assert "Ritardo dei campioni" in testo
    assert "Chi segue i clienti VIP?" in testo
    assert "operativa" in testo
    for vietato in ("*", "#", "|", "🚀"):
        assert vietato not in testo
    assert not re.search(r"[\U0001F300-\U0001FAFF☀-➿]", testo)


@pytest.mark.parametrize("livello,etichetta", [("PRONTO", "Pronto"), ("A_RISCHIO", "A rischio"),
                                               ("NON_PRONTO", "Non pronto")])
def test_whatsapp_etichette(livello, etichetta):
    testo = esporta.whatsapp(Verbale(), Readiness(livello=livello), PROGETTO, DATA_RIUNIONE)
    assert f"Stato dell'evento: {etichetta}" in testo.splitlines()


# ── piano per Excel ────────────────────────────────────────────────────
def test_piano_csv_excel():
    task = [_task("T001", "Prenotare i furgoni", "P03", stato="in_corso", scadenza="2026-12-10", critico=True),
            _task("T002", "Allestire lo stand", NON_IDENTIFICATO)]
    dati = esporta.piano_csv(task, RUBRICA)
    assert isinstance(dati, bytes)
    assert dati.startswith(b"\xef\xbb\xbf")
    righe = list(csv.reader(io.StringIO(dati.decode("utf-8-sig")), delimiter=";"))
    assert righe[0] == ["Compito", "Responsabile", "Scadenza", "Stato", "Critico"]
    assert righe[1] == ["Prenotare i furgoni", "Marco Bianchi", "10-12-2026", "In corso", "sì"]
    assert righe[2][0] == "Allestire lo stand"
    assert righe[2][1] != "" and righe[2][2] == "" and righe[2][4] == ""


def test_piano_csv_neutralizza_formule():
    dati = esporta.piano_csv([_task("T001", "=SOMMA(A1:A9)", "P03")], RUBRICA)
    righe = list(csv.reader(io.StringIO(dati.decode("utf-8-sig")), delimiter=";"))
    assert not righe[1][0].startswith("=")


# ── aggiunte: nomi nei testi, da confermare, ruoli, emoji composte ─────
def test_novita_nasconde_i_nomi_scritti_nei_titoli():
    dopo_t = [_task("T001", "Telefonare a Marco Bianchi per i furgoni", "P02")]
    dopo_r = [Rischio(id="R001", descrizione="Giulia potrebbe non avere i badge in tempo", impatto="medio")]
    novita = esporta.novita_riunione([], [], dopo_t, dopo_r, RUBRICA)
    testo = "\n".join(novita)
    for nome in NOMI:
        assert not re.search(rf"\b{nome}\b", testo), nome
    assert "per i furgoni" in testo and "Marketing" in testo
    assert "badge in tempo" in testo


def test_novita_da_confermare_e_poi_preso_in_carico():
    prima = [_task("T001", "Preparare il listino", NON_IDENTIFICATO)]
    dopo = [Task(id="T001", titolo="Preparare il listino", assegnatario_id="P05", da_confermare=True)]
    riga = esporta.novita_riunione(prima, [], dopo, [], RUBRICA)[0]
    assert "Vendite" in riga and "da confermare" in riga

    confermato = [Task(id="T001", titolo="Preparare il listino", assegnatario_id="P05")]
    riga = esporta.novita_riunione(dopo, [], confermato, [], RUBRICA)[0]
    assert "preso in carico" in riga and "Vendite" in riga


def test_novita_compito_nuovo_da_confermare():
    dopo = [Task(id="T001", titolo="Preparare il listino", assegnatario_id="P05", da_confermare=True)]
    riga = esporta.novita_riunione([], [], dopo, [], RUBRICA)[0]
    assert riga.startswith("Nuovo compito") and "da confermare" in riga


def test_novita_senza_codici_interni():
    prima = [_task("T001", "Prenotare i furgoni", "P03")]
    dopo = [_task("T001", "Prenotare i furgoni", "P03", stato="bloccato"),
            _task("T002", "Allestire lo stand", "P09")]  # P09 non è in rubrica
    testo = "\n".join(esporta.novita_riunione(prima, [], dopo, [], RUBRICA))
    assert not re.search(r"\b[PTR]\d{2,3}\b", testo)
    assert "bloccato" in testo


def test_email_stato_a_tutta_la_direzione_anche_con_ruolo_composto():
    rubrica = RUBRICA + [Persona(id="P06", nome="Anna", cognome="Neri", ruolo="Direzione generale",
                                 email="anna.neri@esempio.it"),
                         Persona(id="P07", nome="Ugo", cognome="Blu", ruolo="Vicedirezione",
                                 email="ugo.blu@esempio.it")]
    bozza = esporta.email_stato(SEMAFORO, [], PROGETTO, rubrica, "P01", DATA_RIUNIONE)
    assert bozza.destinatari == ["elena.rinaldi@esempio.it", "anna.neri@esempio.it"]


def test_email_stato_chi_approva_fuori_rubrica_lascia_il_mittente_vuoto():
    bozza = esporta.email_stato(SEMAFORO, [], PROGETTO, RUBRICA, "", DATA_RIUNIONE)
    assert bozza.mittente is None


def test_whatsapp_toglie_anche_le_emoji_composte():
    v = Verbale(sintesi="Punto 1\ufe0f\u20e3 chiuso ✅ 👍🏽 🇮🇹", task=["Stand #2 | pronto"])
    testo = esporta.whatsapp(v, SEMAFORO, PROGETTO, DATA_RIUNIONE)
    assert "\u20e3" not in testo and "\ufe0f" not in testo and "✅" not in testo
    assert not re.search(r"[\U0001F1E6-\U0001F1FF\U0001F3FB-\U0001F3FF]", testo)
    assert "Punto 1 chiuso" in testo and "Stand 2 pronto" in testo


def test_piano_csv_data_non_valida_resta_com_e():
    dati = esporta.piano_csv([_task("T001", "Stand", "P03", scadenza="fine mese")], RUBRICA)
    righe = list(csv.reader(io.StringIO(dati.decode("utf-8-sig")), delimiter=";"))
    assert righe[1][2] == "fine mese"
