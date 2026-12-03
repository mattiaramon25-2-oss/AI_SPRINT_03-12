import json
import os
import sys

import pytest

from agenti import archivio, config
from agenti.stato import COLONNE_TASK, Evento, RigaRischio, RigaTask


def test_cartella_dati_letta_al_momento(dati, tmp_path, monkeypatch):
    assert config.cartella_dati() == dati
    altra = tmp_path / "altra"
    monkeypatch.setenv("RIUNIONE_DATI", str(altra))
    assert config.cartella_dati() == altra


def test_leggi_anagrafiche(dati):
    rubrica = archivio.leggi_rubrica()
    assert [p.id for p in rubrica] == ["P01", "P02", "P03", "P04", "P05"]
    assert rubrica[3].nome_completo == "Elena Rinaldi"
    fornitori = archivio.leggi_fornitori()
    assert fornitori[0].nome == "Campionaria Srl" and fornitori[0].referente_id == "P03"
    assert len(archivio.leggi_clienti_vip()) == 4


def test_task_vuoti_e_file_mancante(dati):
    assert archivio.leggi_task() == []
    (dati / "rischi.csv").unlink()
    assert archivio.leggi_rischi() == []


def test_scrivi_e_rileggi_task(dati):
    task = [
        RigaTask(id="T001", titolo="Prenotare l'hotel; per il team", assegnatario_id="P01",
                 scadenza="2026-12-15", citazione="Io prenoto l'hotel", critico=False),
        RigaTask(id="T002", titolo="Catalogo nuovo", critico=True, da_confermare=True),
    ]
    archivio.scrivi_task(task)
    letti = archivio.leggi_task()
    assert letti == task
    testo = (dati / "task.csv").read_bytes()
    assert testo.startswith(b"\xef\xbb\xbf")  # utf-8-sig
    righe = testo.decode("utf-8-sig").splitlines()
    assert righe[0] == ";".join(COLONNE_TASK)
    assert ";sì;sì" in righe[2]
    # nessun file temporaneo rimasto
    assert sorted(p.name for p in dati.iterdir() if p.name.startswith(".")) == []


def test_scrivi_e_rileggi_rischi(dati):
    rischi = [RigaRischio(id="R001", descrizione="Campioni in ritardo", impatto="alto", azione_id="T002")]
    archivio.scrivi_rischi(rischi)
    assert archivio.leggi_rischi() == rischi


def test_csv_vecchio_senza_colonne_nuove(dati):
    (dati / "task.csv").write_text(
        "id;titolo;assegnatario_id;scadenza;stato\nT001;Hotel;P01;2026-12-15;aperto\n", encoding="utf-8-sig"
    )
    (dati / "rischi.csv").write_text(
        "id;descrizione;impatto;stato\nR001;Campioni in ritardo;alto;aperto\n", encoding="utf-8-sig"
    )
    task = archivio.leggi_task()
    assert task[0].critico is False and task[0].da_confermare is False and task[0].tipo == "attivita"
    rischi = archivio.leggi_rischi()
    assert rischi[0].azione_id == ""
    archivio.scrivi_task(task)
    archivio.scrivi_rischi(rischi)
    assert (dati / "task.csv").read_text(encoding="utf-8-sig").splitlines()[0] == ";".join(COLONNE_TASK)
    assert archivio.leggi_task()[0].titolo == "Hotel"


def test_file_bloccato_simulato(dati, monkeypatch):
    def replace_bloccato(sorgente, destinazione):
        raise PermissionError("bloccato")

    monkeypatch.setattr(archivio.os, "replace", replace_bloccato)
    with pytest.raises(archivio.ArchivioBloccato) as errore:
        archivio.scrivi_task([RigaTask(id="T001", titolo="Hotel")])
    assert "Chiudi il file in Excel e riprova" in str(errore.value)
    assert errore.value.file == "task.csv"
    assert sorted(p.name for p in dati.iterdir() if p.name.startswith(".")) == []


def test_lettura_bloccata_simulata(dati, monkeypatch):
    originale = open

    def open_bloccato(percorso, *args, **kwargs):
        if str(percorso).endswith("task.csv"):
            raise PermissionError("bloccato")
        return originale(percorso, *args, **kwargs)

    monkeypatch.setattr("builtins.open", open_bloccato)
    with pytest.raises(archivio.ArchivioBloccato):
        archivio.leggi_task()


@pytest.mark.skipif(sys.platform != "win32", reason="il blocco reale dei file vale su Windows")
def test_file_aperto_davvero_blocca_la_scrittura(dati):
    with open(dati / "task.csv", "rb"):
        with pytest.raises(archivio.ArchivioBloccato):
            archivio.scrivi_task([RigaTask(id="T001", titolo="Hotel")])
    assert archivio.leggi_task() == []


def test_verifica_scrivibili(dati, monkeypatch):
    archivio.verifica_scrivibili("task.csv", "rischi.csv", "non_esiste.csv")
    originale = open

    def open_bloccato(percorso, *args, **kwargs):
        if str(percorso).endswith("rischi.csv"):
            raise PermissionError("bloccato")
        return originale(percorso, *args, **kwargs)

    monkeypatch.setattr("builtins.open", open_bloccato)
    with pytest.raises(archivio.ArchivioBloccato) as errore:
        archivio.verifica_scrivibili("task.csv", "rischi.csv")
    assert errore.value.file == "rischi.csv"


def test_salva_tutto_o_niente(dati, monkeypatch):
    vecchi = [RigaTask(id="T001", titolo="Hotel")]
    archivio.scrivi_task(vecchi)
    replace_vero = os.replace
    bloccato = {"rischi": True}

    def replace_che_blocca_rischi(sorgente, destinazione):
        if bloccato["rischi"] and str(destinazione).endswith("rischi.csv"):
            raise PermissionError("bloccato")
        return replace_vero(sorgente, destinazione)

    monkeypatch.setattr(archivio.os, "replace", replace_che_blocca_rischi)
    nuovi = vecchi + [RigaTask(id="T002", titolo="Video")]
    with pytest.raises(archivio.ArchivioBloccato):
        archivio.salva_tutto(nuovi, [RigaRischio(id="R001", descrizione="x", impatto="alto")],
                             "2026-12-03", {"semaforo": "A_RISCHIO"})
    # (niente monkeypatch.undo(): annullerebbe anche RIUNIONE_DATI e si leggerebbero i dati veri)
    assert archivio.leggi_task() == vecchi  # dati di prima rimessi
    assert archivio.leggi_verbale("2026-12-03") is None
    # riprova senza blocco: tutto scritto
    bloccato["rischi"] = False
    archivio.salva_tutto(nuovi, [RigaRischio(id="R001", descrizione="x", impatto="alto")],
                         "2026-12-03", {"semaforo": "A_RISCHIO"})
    assert [t.id for t in archivio.leggi_task()] == ["T001", "T002"]
    assert archivio.leggi_verbale("2026-12-03") == {"semaforo": "A_RISCHIO"}


def test_evento(dati):
    evento = archivio.leggi_progetto()
    assert evento == Evento(nome_evento="Fiera di Milano", data_evento="2026-12-18", luogo="Milano")
    archivio.scrivi_progetto(Evento(nome_evento="Fiera di Roma", data_evento="2027-03-01", luogo="Roma"))
    assert archivio.leggi_progetto().luogo == "Roma"
    assert json.loads((dati / "progetto.json").read_text(encoding="utf-8"))["nome_evento"] == "Fiera di Roma"


def test_evento_nome_vuoto_o_data_sbagliata_rifiutati(dati):
    with pytest.raises(archivio.EventoNonValido, match="nome"):
        archivio.scrivi_progetto(Evento(nome_evento="  ", data_evento="2026-12-18", luogo="Milano"))
    with pytest.raises(archivio.EventoNonValido, match="data"):
        archivio.scrivi_progetto(Evento(nome_evento="Fiera", data_evento="18-12-2026", luogo="Milano"))
    assert archivio.leggi_progetto().nome_evento == "Fiera di Milano"


def test_verbali(dati):
    assert archivio.elenco_verbali() == []
    archivio.salva_verbale("2026-12-03", {"sintesi": "Riunione di prova", "semaforo": {"livello": "A_RISCHIO"}})
    archivio.salva_verbale("2026-12-10", {"sintesi": "Seconda"})
    assert archivio.elenco_verbali() == ["2026-12-03", "2026-12-10"]
    assert archivio.leggi_verbale("2026-12-03")["sintesi"] == "Riunione di prova"
    assert (dati / "riunioni" / "2026-12-03.json").exists()
    assert archivio.leggi_verbale("non-esiste") is None


@pytest.mark.parametrize("id_sbagliato", ["../fuori", "a/b", "a\\b", "", "..", "con spazio"])
def test_verbale_id_non_valido(dati, id_sbagliato):
    with pytest.raises(ValueError):
        archivio.salva_verbale(id_sbagliato, {})
    assert archivio.leggi_verbale(id_sbagliato) is None


def test_prossimi_id():
    task = [RigaTask(id="T001", titolo="a"), RigaTask(id="T009", titolo="b")]
    assert archivio.prossimo_id_task(task) == "T010"
    assert archivio.prossimo_id_task([]) == "T001"
    assert archivio.prossimo_id_rischio([RigaRischio(id="R002", descrizione="x", impatto="basso")]) == "R003"
    assert archivio.prossimo_id("T", ["T001", "R005", "Txyz", "T012"]) == "T013"


def test_persone_e_reparti(dati):
    assert archivio.reparto_di("P05") == "Vendite"
    assert archivio.reparto_di("non_identificato") == ""
    rubrica = archivio.leggi_rubrica()
    assert archivio.reparto_di("P02", rubrica) == "Marketing"
    assert archivio.persona(rubrica, "P03").nome == "Marco"   # ordine: (rubrica, id)
    assert archivio.persona(rubrica, "P99") is None
    assert archivio.nome_completo("P01", rubrica) == "Luca Moretti"
    assert archivio.nome_completo("P99", rubrica) == ""


def test_csv_generico(dati):
    archivio.scrivi_csv("calendario.csv", ["id", "titolo"], [{"id": "1", "titolo": "Riunione; di prova"}])
    assert archivio.leggi_csv("calendario.csv", ["id", "titolo", "link"]) == [
        {"id": "1", "titolo": "Riunione; di prova", "link": ""}
    ]
    assert archivio.leggi_csv("mancante.csv", ["id"]) == []
