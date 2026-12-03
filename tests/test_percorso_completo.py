"""Percorso completo, dalla riunione al piano: pipeline → revisione → anteprima → approvazione.

Date fisse, cartella dati temporanea, modello sempre finto, RIUNIONE_NODI_FINTI=1.
Scenario: seconda riunione. Nel piano c'è già un compito aperto; la riunione ne propone uno
simile senza che nessuno lo prenda in carico, quindi il Project Manager lo mette da parte e una
persona decide. Mailpit è spento: le email finiscono come .eml in outbox.
"""
from __future__ import annotations

import csv
import io
import json
import shutil

import pytest

from agenti import approvazione, archivio, config, pipeline, posta, revisione
from agenti.stato import AggiornamentiPM
from tests.conftest import CARTELLA_FIXTURES, DATA_RIUNIONE, TASK_VUOTI

ID_RIUNIONE = "R" + DATA_RIUNIONE.replace("-", "")
COMPITO_APERTO = ("T001;Preparare il video di presentazione della fiera;;P02;2026-12-12;aperto;"
                  "attivita;;R20261126;2026-11-26;P01;False;False\n")
NUOVA_SCADENZA = "2026-12-10"


@pytest.fixture(autouse=True)
def mailpit_spento_subito(monkeypatch):
    """Mailpit spento senza attese (su Windows una connessione rifiutata costa ~2 s).
    Il ripiego vero di posta.invia (file .eml in outbox) resta quello del programma."""
    def rifiuta(*args, **kwargs):
        raise ConnectionRefusedError("Mailpit spento (finto)")
    monkeypatch.setattr(posta.smtplib, "SMTP", rifiuta)


@pytest.fixture
def fixtures_riunione(tmp_path, monkeypatch):
    """Dati di prova dei nodi finti: la trascrizione vera della fixture e l'analisi con in più un
    compito che nessuno prende in carico (la domanda sul video)."""
    cartella = tmp_path / "fixtures"
    cartella.mkdir()
    shutil.copy(CARTELLA_FIXTURES / "trascrizione_riunione1.json", cartella)
    analisi = json.loads((CARTELLA_FIXTURES / "analisi_riunione1.json").read_text(encoding="utf-8"))
    analisi["task"].append({
        "titolo": "Preparare il video di presentazione",
        "descrizione": "",
        "assegnatario_id": "non_identificato",
        "scadenza": None,
        "tipo": "attivita",
        "citazione": "chi prepara il video di presentazione?",
    })
    (cartella / "analisi_riunione1.json").write_text(json.dumps(analisi, ensure_ascii=False),
                                                    encoding="utf-8")
    monkeypatch.setattr(config, "cartella_fixtures", lambda: cartella)
    return analisi


def _citazioni(analisi: dict) -> list[str]:
    frasi = [t["citazione"] for t in analisi["task"]]
    frasi += [r["citazione"] for r in analisi["rischi"]]
    return [f for f in frasi if f]


def _righe_csv(percorso) -> list[dict]:
    testo = percorso.read_text(encoding="utf-8-sig")
    return list(csv.DictReader(io.StringIO(testo), delimiter=";"))


def test_dalla_riunione_al_piano(dati, monkeypatch, fixtures_riunione, modello_finto):
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    (dati / "task.csv").write_text(TASK_VUOTI + COMPITO_APERTO, encoding="utf-8-sig")
    task_prima = (dati / "task.csv").read_text(encoding="utf-8-sig")
    outbox = dati.parent / "outbox"

    # ① pipeline: solo in memoria. C'è un compito aperto, quindi il Project Manager chiede al
    # modello (finto) se la riunione lo aggiorna: risposta "nessun aggiornamento".
    finto = modello_finto(AggiornamentiPM())
    passi: list[str] = []
    p = pipeline.esegui(None, DATA_RIUNIONE, avanzamento=passi.append, chiedi=finto)
    assert passi == list(pipeline.PASSI)
    assert len(finto.richieste) == 1 and finto.richieste[0][2] is AggiornamentiPM
    assert p.id_riunione == ID_RIUNIONE
    assert (dati / "task.csv").read_text(encoding="utf-8-sig") == task_prima
    assert not (dati / "riunioni").exists()
    assert list(outbox.iterdir()) == []

    # il compito simile a quello aperto è messo da parte, con il motivo, e non conta nel semaforo
    assert len(p.modifiche.accantonati) == 1
    voce = p.modifiche.accantonati[0]
    assert voce.tipo == "task" and voce.compito_esistente == "T001"
    assert voce.motivo and voce.decisione == ""
    assert all(t.titolo != voce.titolo for t in p.modifiche.task_nuovi)
    titoli_nuovi = {t.titolo for t in p.modifiche.task_nuovi}
    assert {"Inviare email di invito ai clienti VIP", "Trovare un fornitore alternativo",
            "Prenotare l'hotel per il team"} <= titoli_nuovi

    # finché la voce non è decisa, l'approvazione è rifiutata
    with pytest.raises(approvazione.ApprovazioneErrore) as non_deciso:
        approvazione.anteprima(p, "P01")
    assert non_deciso.value.codice == 409

    # ② revisione: le scadenze passate sono buchi "Quale giorno?"; se ne riempie una
    hotel = next(t for t in p.modifiche.task_nuovi if t.titolo == "Prenotare l'hotel per il team")
    assert any(b["id"] == hotel.id and b["domanda"] == "Quale giorno?" for b in revisione.buchi(p))
    p = revisione.correggi(p, {"azione": "scadenza", "id": hotel.id, "valore": NUOVA_SCADENZA})
    assert not any(b["id"] == hotel.id for b in revisione.buchi(p))
    for a in p.modifiche.accantonati:
        p = revisione.correggi(p, {"azione": "decidi", "id": a.id, "decisione": "tieni"})
    assert all(a.decisione for a in p.modifiche.accantonati)
    with pytest.raises(revisione.CorrezioneErrore):
        revisione.correggi(p, {"azione": "scadenza", "id": hotel.id, "valore": "31-02-2026"})

    # ③ anteprima: le email esatte, nessuna scritta ancora
    ante = approvazione.anteprima(p, "P01")
    email = ante["email"]
    tipi = [e["tipo"] for e in email]
    assert tipi.count("invito") == 4                          # uno per cliente VIP
    assert tipi.count("sollecito") == 1 and tipi.count("stato") == 1
    assert all(e["destinatari"] and e["mittente"] for e in email)
    assert list(outbox.iterdir()) == []
    assert not (dati / "riunioni").exists()

    # ④ approvazione: CSV, verbale, poi le email (Mailpit spento → .eml)
    esito = approvazione.approva(p, "P01", impronta=ante["impronta"])
    assert esito["fallite"] == 0 and esito["inviate"] == 0
    assert esito["in_outbox"] == len(email)
    assert len(list(outbox.glob("*.eml"))) == len(email)

    righe_task = _righe_csv(dati / "task.csv")
    righe_rischi = _righe_csv(dati / "rischi.csv")
    assert righe_task[0]["id"] == "T001"                       # il compito già aperto resta
    assert len(righe_task) == 1 + 3 + 1                        # 3 nuovi + 1 tenuto dalla revisione
    assert len({r["id"] for r in righe_task}) == len(righe_task)
    assert any(r["titolo"] == voce.titolo for r in righe_task)
    assert next(r for r in righe_task if r["titolo"] == hotel.titolo)["scadenza"] == NUOVA_SCADENZA
    assert all(r["approvato_da"] == "P01" for r in righe_task[1:])
    assert righe_rischi and all(r["citazione"] == "" for r in righe_rischi)
    assert all(r["citazione"] == "" for r in righe_task)

    # nessuna frase della trascrizione su disco: né nei CSV né nel verbale
    file_verbale = dati / "riunioni" / f"{ID_RIUNIONE}.json"
    assert file_verbale.exists()
    su_disco = ((dati / "task.csv").read_text(encoding="utf-8-sig")
                + (dati / "rischi.csv").read_text(encoding="utf-8-sig")
                + file_verbale.read_text(encoding="utf-8"))
    for frase in _citazioni(fixtures_riunione):
        assert frase not in su_disco, frase

    verbale = archivio.leggi_verbale(ID_RIUNIONE)
    assert verbale["approvato_da"] == "P01" and verbale["data"] == DATA_RIUNIONE
    assert verbale["semaforo"]["livello"] in {"PRONTO", "A_RISCHIO", "NON_PRONTO"}
    invito = next(r for r in righe_task if r["titolo"] == "Inviare email di invito ai clienti VIP")
    assert verbale["email_partite"] == [invito["id"]]
    assert "Fiera di Milano" in esito["whatsapp"]

    # ⑤ seconda approvazione della stessa riunione: rifiutata, nessuna email in più
    with pytest.raises(approvazione.ApprovazioneErrore) as doppia:
        approvazione.approva(p, "P01", impronta=ante["impronta"])
    assert doppia.value.codice == 409
    assert len(list(outbox.glob("*.eml"))) == len(email)
    assert len(_righe_csv(dati / "task.csv")) == len(righe_task)
