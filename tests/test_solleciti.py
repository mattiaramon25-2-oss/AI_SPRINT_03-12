"""Solleciti ai fornitori: testo fisso, nessun modello."""
from __future__ import annotations

import pytest

from agenti import archivio
from agenti.solleciti import solleciti
from agenti.stato import Fornitore, Progetto, Rischio
from tests.conftest import DATA_RIUNIONE

TESTO = ("Gentile Campionaria Srl, in vista di Fiera di Milano del 18-12-2026 a Milano, "
         "vi chiediamo un aggiornamento su: i campioni potrebbero arrivare in ritardo. "
         "Ci serve una conferma scritta dei tempi, oppure un'alternativa, il prima possibile. "
         "Grazie, Marco Bianchi — Logistica")


@pytest.fixture
def fornitori(dati):
    return archivio.leggi_fornitori()


def _rischio(id_, descrizione, impatto="alto"):
    return Rischio(id=id_, descrizione=descrizione, impatto=impatto, riunione_origine=DATA_RIUNIONE)


def test_sollecito_per_cio_che_fornisce_con_testo_esatto(fornitori, rubrica, evento):
    bozze = solleciti([_rischio("R001", "i campioni potrebbero arrivare in ritardo.")],
                      fornitori, rubrica, evento)
    assert len(bozze) == 1
    b = bozze[0]
    assert b.corpo == TESTO
    assert b.tipo == "sollecito"
    assert b.rif_id == "R001"
    assert b.destinatari == ["campionaria@esempio.it"]
    assert b.mittente == "marco.bianchi@esempio.it"   # il referente, sempre
    assert b.oggetto and "Fiera di Milano" in b.oggetto


def test_sollecito_per_cio_che_fornisce_al_singolare(fornitori, rubrica, evento):
    bozze = solleciti([_rischio("R001", "Il campione per lo stand non è ancora arrivato")],
                      fornitori, rubrica, evento)
    assert len(bozze) == 1


def test_sollecito_per_nome_anche_solo_prima_parola(fornitori, rubrica, evento):
    bozze = solleciti([_rischio("R001", "Campionaria non risponde alle email", impatto="medio")],
                      fornitori, rubrica, evento)
    assert len(bozze) == 1
    assert "aggiornamento su: Campionaria non risponde alle email. Ci serve" in bozze[0].corpo


def test_sollecito_per_nome_intero(fornitori, rubrica, evento):
    bozze = solleciti([_rischio("R001", "Ritardo nella consegna di Campionaria Srl")],
                      fornitori, rubrica, evento)
    assert len(bozze) == 1


def test_impatto_con_maiuscole(fornitori, rubrica, evento):
    assert len(solleciti([_rischio("R001", "Campioni in ritardo", impatto="Alto")],
                         fornitori, rubrica, evento)) == 1


def test_niente_per_rischio_basso(fornitori, rubrica, evento):
    assert solleciti([_rischio("R001", "I campioni sono un po' pochi", impatto="basso")],
                     fornitori, rubrica, evento) == []


def test_niente_per_rischio_senza_fornitore(fornitori, rubrica, evento):
    assert solleciti([_rischio("R001", "Il meteo potrebbe essere brutto")],
                     fornitori, rubrica, evento) == []


def test_parola_simile_non_basta(fornitori, rubrica, evento):
    # "campionato" non è "campioni" né "Campionaria"
    assert solleciti([_rischio("R001", "La partita del campionato blocca il traffico")],
                     fornitori, rubrica, evento) == []


def test_niente_per_rischio_gia_risolto(fornitori, rubrica, evento):
    r = _rischio("R001", "I campioni sono in ritardo")
    r.stato = "risolto"
    assert solleciti([r], fornitori, rubrica, evento) == []


def test_uno_per_fornitore(fornitori, rubrica, evento):
    bozze = solleciti([_rischio("R001", "I campioni sono in ritardo"),
                       _rischio("R002", "Campionaria non risponde", impatto="medio")],
                      fornitori, rubrica, evento)
    assert len(bozze) == 1
    assert bozze[0].rif_id == "R001"


def test_un_sollecito_per_ciascun_fornitore(rubrica, evento):
    fornitori = [Fornitore(id="F01", nome="Campionaria Srl", fornisce="campioni",
                           email="campionaria@esempio.it", referente_id="P03"),
                 Fornitore(id="F02", nome="Stampa Veloce", fornisce="volantini",
                           email="stampa@esempio.it", referente_id="P02")]
    bozze = solleciti([_rischio("R001", "I campioni sono in ritardo"),
                       _rischio("R002", "I volantini non sono ancora stampati", impatto="medio")],
                      fornitori, rubrica, evento)
    assert [(b.rif_id, b.destinatari, b.mittente) for b in bozze] == [
        ("R001", ["campionaria@esempio.it"], "marco.bianchi@esempio.it"),
        ("R002", ["stampa@esempio.it"], "giulia.ferri@esempio.it"),
    ]
    assert bozze[1].corpo.endswith("Grazie, Giulia Ferri — Marketing")


def test_referente_fuori_rubrica_e_luogo_vuoto(rubrica):
    fornitori = [Fornitore(id="F01", nome="Campionaria Srl", fornisce="campioni",
                           email="campionaria@esempio.it", referente_id="P99")]
    evento = Progetto(nome_evento="Fiera di Milano", data_evento="2026-12-18", luogo="")
    bozze = solleciti([_rischio("R001", "Campioni in ritardo")], fornitori, rubrica, evento)
    b = bozze[0]
    assert b.mittente is None                     # all'approvazione: chi approva
    assert "del 18-12-2026, vi chiediamo" in b.corpo
    assert " a ," not in b.corpo
    assert "P99" not in b.corpo


def test_nessun_rischio_nessun_sollecito(fornitori, rubrica, evento):
    assert solleciti([], fornitori, rubrica, evento) == []
