"""Riservatezza all'avvio: citazioni e salvataggi più vecchi di 7 giorni, una volta per sessione."""
from __future__ import annotations

import os
from datetime import datetime

import pytest

from agenti import archivio, riservatezza
from agenti.stato import Rischio, Task



OGGI = "2026-12-03"  # giovedì della riunione 8, data fissa

@pytest.fixture
def cartella(dati):
    """Cartella dati temporanea del conftest (Mailpit finto spento: 127.0.0.1:1)."""
    return dati



@pytest.fixture(autouse=True)
def sessione_nuova():
    riservatezza.reset_sessione()
    yield
    riservatezza.reset_sessione()


def _imposta_mtime(percorso, giorno: str):
    t = datetime.fromisoformat(giorno + "T12:00:00").timestamp()
    os.utime(percorso, (t, t))


def _prepara_csv():
    archivio.salva_task([
        Task(id="T001", titolo="Vecchio", citazione="frase vecchia", aggiornato_il="2026-11-20"),
        Task(id="T002", titolo="Recente", citazione="frase recente", aggiornato_il="2026-11-30"),
        Task(id="T003", titolo="Al limite", citazione="frase al limite", aggiornato_il="2026-11-26"),
    ])
    archivio.salva_rischi([
        Rischio(id="R001", descrizione="Vecchio", citazione="rischio vecchio", aggiornato_il="2026-11-01"),
        Rischio(id="R002", descrizione="Recente", citazione="rischio recente", aggiornato_il="2026-12-02"),
    ])


def test_svuota_citazioni_vecchie_e_tiene_le_recenti(cartella):
    _prepara_csv()
    esito = riservatezza.pulisci(OGGI)
    task = {t.id: t for t in archivio.leggi_task()}
    rischi = {r.id: r for r in archivio.leggi_rischi()}
    assert task["T001"].citazione == ""
    assert task["T002"].citazione == "frase recente"
    assert task["T003"].citazione == "frase al limite"  # 7 giorni esatti: non ancora "più vecchio"
    assert rischi["R001"].citazione == ""
    assert rischi["R002"].citazione == "rischio recente"
    assert task["T001"].titolo == "Vecchio"  # il resto della riga resta
    assert esito["eseguita"] is True
    assert esito["citazioni_svuotate"] == 2


def test_cancella_cache_vecchia(cartella):
    cache = cartella / "demo_cache"
    cache.mkdir()
    vecchio = cache / "salvataggio_a.json"
    recente = cache / "salvataggio_b.json"
    nome_vecchio = cache / "riunione_2026-11-10.json"
    nome_recente = cache / "riunione_2026-12-01.json"
    for f in (vecchio, recente, nome_vecchio, nome_recente):
        f.write_text("{}", encoding="utf-8")
    _imposta_mtime(vecchio, "2026-11-20")
    _imposta_mtime(recente, "2026-12-01")
    _imposta_mtime(nome_vecchio, "2026-12-02")   # vale la data nel nome
    _imposta_mtime(nome_recente, "2026-11-01")
    esito = riservatezza.pulisci(OGGI)
    assert not vecchio.exists()
    assert recente.exists()
    assert not nome_vecchio.exists()
    assert nome_recente.exists()
    assert esito["file_cancellati"] == 2


def test_una_volta_per_sessione(cartella):
    _prepara_csv()
    riservatezza.pulisci(OGGI)
    archivio.salva_task([Task(id="T009", titolo="X", citazione="altra vecchia", aggiornato_il="2026-11-01")])
    esito = riservatezza.pulisci(OGGI)
    assert esito["eseguita"] is False
    assert archivio.leggi_task()[0].citazione == "altra vecchia"


def test_csv_bloccato_riprova_alla_sessione_dopo(cartella, monkeypatch):
    _prepara_csv()
    originale = archivio.salva_task

    def bloccato(task):
        raise archivio.FileBloccato(cartella / "task.csv")

    monkeypatch.setattr(archivio, "salva_task", bloccato)
    esito = riservatezza.pulisci(OGGI)
    assert esito["bloccati"] == ["task.csv"]
    assert "Excel" in esito["messaggio"]

    monkeypatch.setattr(archivio, "salva_task", originale)
    esito = riservatezza.pulisci(OGGI)
    assert esito["eseguita"] is True
    assert {t.id: t for t in archivio.leggi_task()}["T001"].citazione == ""


def test_senza_file_non_si_rompe(cartella):
    esito = riservatezza.pulisci(OGGI)
    assert esito["eseguita"] is True
    assert esito["citazioni_svuotate"] == 0 and esito["file_cancellati"] == 0


def test_nessuna_ricerca_per_persona():
    pubbliche = {n for n in dir(riservatezza) if not n.startswith("_") and callable(getattr(riservatezza, n))
                 and getattr(getattr(riservatezza, n), "__module__", "") == riservatezza.__name__}
    assert pubbliche == {"pulisci", "reset_sessione"}


def test_csv_illeggibile_non_e_un_errore(cartella, monkeypatch):
    _prepara_csv()

    def illeggibile():
        raise archivio.FileBloccato(cartella / "rischi.csv")

    monkeypatch.setattr(archivio, "leggi_rischi", illeggibile)
    esito = riservatezza.pulisci(OGGI)
    assert esito["bloccati"] == ["rischi.csv"] and esito["eseguita"] is False
    assert {t.id: t for t in archivio.leggi_task()}["T001"].citazione == ""  # task puliti lo stesso


def test_cache_sottocartelle_vuote_tolte(cartella):
    sotto = cartella / "demo_cache" / "riunione_8"
    sotto.mkdir(parents=True)
    vecchio = sotto / "proposta.json"
    vecchio.write_text("{}", encoding="utf-8")
    _imposta_mtime(vecchio, "2026-11-01")
    esito = riservatezza.pulisci(OGGI)
    assert not vecchio.exists() and not sotto.exists()
    assert (cartella / "demo_cache").exists()
    assert esito["file_cancellati"] == 1


def test_cartella_senza_nessun_file():
    # solo la cartella vuota del conftest: niente CSV, niente demo_cache
    esito = riservatezza.pulisci(OGGI)
    assert esito["eseguita"] is True and esito["bloccati"] == []


def test_data_non_valida_non_rompe_l_avvio():
    esito = riservatezza.pulisci("03-12-2026")
    assert esito["eseguita"] is False
    assert "data" in esito["messaggio"].lower()


def test_csv_non_utf8_non_ferma_l_avvio(cartella):
    """§6.11: un task.csv risalvato da Excel come «CSV (delimitato)» (cp1252) non si legge:
    nessuna eccezione, una frase chiara, si riprova alla sessione dopo; rischi.csv si pulisce."""
    _prepara_csv()
    (cartella / "task.csv").write_bytes(
        ("id;titolo;descrizione;assegnatario_id;scadenza;stato;tipo;citazione;riunione_origine;"
         "aggiornato_il;approvato_da;critico;da_confermare\n"
         "T001;Città è pronta;;P01;;aperto;attivita;frase vecchia;;2026-11-01;;False;False\n"
         ).encode("cp1252"))
    esito = riservatezza.pulisci(OGGI)
    assert esito["eseguita"] is False
    assert esito["illeggibili"] == ["task.csv"] and esito["bloccati"] == []
    assert "task.csv" in esito["messaggio"] and "UTF-8" in esito["messaggio"]
    assert "riprover" in esito["messaggio"]
    assert {r.id: r for r in archivio.leggi_rischi()}["R001"].citazione == ""

    _prepara_csv()                                    # file risalvato bene: si riprova
    esito = riservatezza.pulisci(OGGI)
    assert esito["eseguita"] is True and esito["illeggibili"] == []
