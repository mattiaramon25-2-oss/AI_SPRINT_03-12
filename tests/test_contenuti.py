"""Contenuti: scelta dei task email, bozze (modello finto), inviti personalizzati."""
from __future__ import annotations

import pytest

from agenti import archivio, llm
from agenti.contenuti import (MAX_PAROLE, bozze_task, email_task_inviate, inviti_personalizzati,
                              task_da_scrivere)
from agenti.stato import AggiornamentoTask, BozzaEmail, Modifiche, Task
from tests.conftest import DATA_RIUNIONE


@pytest.fixture
def clienti(dati):
    return archivio.leggi_clienti_vip()


def _task(id_, titolo, assegnatario="P02", descrizione="", scadenza="2026-12-05", tipo="email",
          stato="aperto"):
    return Task(id=id_, titolo=titolo, descrizione=descrizione, assegnatario_id=assegnatario,
                scadenza=scadenza, tipo=tipo, stato=stato, riunione_origine=DATA_RIUNIONE)


RISPOSTA = {"oggetto": "Invito alla fiera",
            "corpo": "Gentile [Nome cliente],\n\nsiamo lieti di invitarla.\n\nGiulia Ferri — Marketing"}


# ── quali task ricevono una bozza ──────────────────────────────────────
def test_task_da_scrivere_nuovi_e_citati_non_partiti():
    esistenti = [_task("T001", "Mandare il programma", stato="in_corso"),
                 _task("T002", "Mandare la conferma al tipografo"),       # già partita
                 _task("T003", "Preparare lo stand", tipo="attivita"),
                 _task("T004", "Scrivere ai fornitori"),                  # completato oggi
                 _task("T005", "Scrivere alla stampa")]                   # non citato
    nuovi = [_task("T006", "Inviare gli inviti ai clienti"),
             _task("T007", "Montare il banco", tipo="attivita")]
    modifiche = Modifiche(task_nuovi=nuovi, task_citati=["T001", "T002", "T003", "T004", "T001"],
                          aggiornamenti=[AggiornamentoTask(id="T004", stato="completato")])
    scelti = task_da_scrivere(modifiche, esistenti, gia_inviate={"T002"})
    assert [t.id for t in scelti] == ["T006", "T001"]


def test_task_da_scrivere_senza_citati_ne_nuovi():
    assert task_da_scrivere(Modifiche(), [_task("T001", "Mandare il programma")]) == []


def test_task_citato_gia_completato_non_riceve_bozza():
    esistenti = [_task("T001", "Mandare il programma", stato="completato")]
    assert task_da_scrivere(Modifiche(task_citati=["T001"]), esistenti) == []


def test_email_task_inviate_dai_verbali(dati):
    archivio.salva_verbale("2026-12-03", {"id_riunione": "2026-12-03",
                                          "email_task_inviate": ["T001", "T003"]})
    archivio.salva_verbale("2026-12-10", {"id_riunione": "2026-12-10"})   # verbale senza la voce
    assert email_task_inviate() == {"T001", "T003"}


def test_email_task_inviate_senza_verbali(dati):
    assert email_task_inviate() == set()


# ── bozze ──────────────────────────────────────────────────────────────
def test_bozza_con_mittente_firma_e_clienti(rubrica, evento, clienti, modello_finto):
    finto = modello_finto(RISPOSTA)
    bozze, avvisi = bozze_task([_task("T001", "Inviare email di invito ai clienti VIP")],
                               evento, rubrica, clienti, chiedi=finto)
    assert avvisi == []
    assert len(bozze) == 1
    b = bozze[0]
    assert b.tipo == "task" and b.rif_id == "T001"
    assert b.mittente == "giulia.ferri@esempio.it"
    assert b.destinatari == [c.email for c in clienti]
    assert "[Nome cliente]" in b.corpo
    assert "Giulia Ferri" in b.corpo
    sistema, utente, schema = finto.richieste[0]
    assert schema.__name__ == "RispostaEmail"
    assert "120 parole" in sistema
    assert "18 dicembre 2026" in utente and "2026-12-18" not in utente
    assert "5 dicembre 2026" in utente
    assert "@" not in utente          # al modello niente indirizzi email
    assert "Giulia Ferri" in utente and "Marketing" in utente
    assert "P02" not in utente and "T001" not in utente


def test_firma_e_segnaposto_aggiunti_se_mancano(rubrica, evento, clienti, modello_finto):
    finto = modello_finto({"oggetto": "Invito", "corpo": "Vi aspettiamo in fiera."})
    bozze, _ = bozze_task([_task("T001", "Invitare i clienti VIP")], evento, rubrica, clienti,
                          chiedi=finto)
    corpo = bozze[0].corpo
    assert corpo.startswith("Gentile [Nome cliente],")
    assert corpo.rstrip().endswith("Giulia Ferri — Marketing")


def test_destinatari_vuoti_se_il_task_non_parla_di_clienti(rubrica, evento, clienti, modello_finto):
    finto = modello_finto({"oggetto": "Conferma", "corpo": "Buongiorno.\n\nMarco Bianchi — Logistica"})
    bozze, _ = bozze_task([_task("T002", "Mandare la conferma al tipografo", assegnatario="P03")],
                          evento, rubrica, clienti, chiedi=finto)
    assert bozze[0].destinatari == []
    assert bozze[0].mittente == "marco.bianchi@esempio.it"


def test_massimo_due_bozze_per_riunione(rubrica, evento, clienti, modello_finto):
    finto = modello_finto(RISPOSTA, RISPOSTA, RISPOSTA)
    task = [_task("T001", "Invito uno"), _task("T002", "Invito due"), _task("T003", "Invito tre")]
    bozze, avvisi = bozze_task(task, evento, rubrica, clienti, chiedi=finto)
    assert len(bozze) == 2
    assert len(finto.richieste) == 2
    assert [b.rif_id for b in bozze] == ["T001", "T002"]
    assert any("Invito tre" in a for a in avvisi)
    assert not any("T003" in a for a in avvisi)


def test_errore_del_modello_salta_la_bozza(rubrica, evento, clienti, modello_finto):
    finto = modello_finto(llm.LLMErrore("Il modello non ha risposto in tempo: riprova."), RISPOSTA)
    task = [_task("T001", "Inviare il programma"), _task("T002", "Inviare gli inviti ai clienti")]
    bozze, avvisi = bozze_task(task, evento, rubrica, clienti, chiedi=finto)
    assert [b.rif_id for b in bozze] == ["T002"]
    assert len(avvisi) == 1
    assert "Inviare il programma" in avvisi[0]
    assert "non ha risposto in tempo" in avvisi[0]


def test_bozza_troppo_lunga_resta_con_un_avviso(rubrica, evento, clienti, modello_finto):
    lungo = " ".join(["parola"] * (MAX_PAROLE + 30))
    finto = modello_finto({"oggetto": "Invito",
                           "corpo": f"Gentile [Nome cliente], {lungo}.\n\nGiulia Ferri — Marketing"})
    bozze, avvisi = bozze_task([_task("T001", "Invitare i clienti")], evento, rubrica, clienti,
                               chiedi=finto)
    assert len(bozze) == 1                          # non si scarta: decide una persona
    assert len(avvisi) == 1
    assert "Invitare i clienti" in avvisi[0] and f"{MAX_PAROLE} parole" in avvisi[0]


def test_task_senza_assegnatario_senza_mittente(rubrica, evento, clienti, modello_finto):
    finto = modello_finto({"oggetto": "Invito", "corpo": "Gentile [Nome cliente], la aspettiamo."})
    bozze, avvisi = bozze_task([_task("T001", "Invitare i clienti", assegnatario="non_identificato")],
                               evento, rubrica, clienti, chiedi=finto)
    assert avvisi == []
    assert bozze[0].mittente is None
    assert "Fiera di Milano" in bozze[0].corpo       # firma dell'organizzazione


def test_nessun_task_nessuna_chiamata(rubrica, evento, clienti, modello_finto):
    finto = modello_finto()
    assert bozze_task([], evento, rubrica, clienti, chiedi=finto) == ([], [])
    assert finto.richieste == []


def test_usa_llm_chiedi_al_momento_della_chiamata(rubrica, evento, clienti, llm_finto):
    llm_finto.risposte.append(RISPOSTA)
    bozze, _ = bozze_task([_task("T001", "Invitare i clienti")], evento, rubrica, clienti)
    assert len(bozze) == 1 and len(llm_finto.richieste) == 1


def test_nodi_finti_testo_fisso_senza_modello(rubrica, evento, clienti, modello_finto, monkeypatch):
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    finto = modello_finto()   # nessuna risposta: se venisse chiamato, il test fallirebbe
    bozze, avvisi = bozze_task([_task("T001", "Inviare email di invito ai clienti VIP")],
                               evento, rubrica, clienti, chiedi=finto)
    assert finto.richieste == []
    assert avvisi == []
    b = bozze[0]
    assert "[Nome cliente]" in b.corpo
    assert "18-12-2026" in b.corpo
    assert "Giulia Ferri" in b.corpo
    assert b.mittente == "giulia.ferri@esempio.it"
    assert len(b.corpo.split()) <= MAX_PAROLE


# ── inviti all'approvazione ────────────────────────────────────────────
def test_inviti_uno_per_cliente(clienti):
    bozza = BozzaEmail(rif_id="T001", tipo="task", destinatari=[c.email for c in clienti],
                       oggetto="Invito per [Nome cliente]",
                       corpo="Gentile [Nome cliente],\n\nla aspettiamo.\n\nGiulia Ferri — Marketing",
                       mittente="giulia.ferri@esempio.it")
    inviti = inviti_personalizzati(bozza, clienti)
    assert len(inviti) == 4
    assert [i.destinatari for i in inviti] == [[c.email] for c in clienti]
    assert all(i.tipo == "invito" and i.rif_id == "T001" for i in inviti)
    assert all(i.mittente == "giulia.ferri@esempio.it" for i in inviti)
    assert inviti[0].corpo.startswith("Gentile Anna Rossi,")
    assert inviti[0].oggetto == "Invito per Anna Rossi"
    assert all("[Nome cliente]" not in i.corpo for i in inviti)
    assert "[Nome cliente]" in bozza.corpo   # la bozza di partenza non cambia


def test_inviti_saltano_i_clienti_senza_email(clienti):
    clienti[1].email = "  "
    bozza = BozzaEmail(rif_id="T001", oggetto="Invito", corpo="Gentile [Nome cliente], a presto.")
    inviti = inviti_personalizzati(bozza, clienti)
    assert len(inviti) == 3
    assert all(i.destinatari and i.destinatari[0].strip() for i in inviti)


# ── correzioni dopo la verifica ────────────────────────────────────────
def test_bozza_non_per_i_clienti_senza_segnaposto(rubrica, evento, clienti, modello_finto):
    # il modello segue il prompt e mette comunque il segnaposto: in codice si toglie
    finto = modello_finto({"oggetto": "Conferma stampa",
                           "corpo": "Gentile [Nome cliente],\n\nconfermiamo l'ordine dei cataloghi.\n\n"
                                    "Marco Bianchi — Logistica"})
    bozze, _ = bozze_task([_task("T002", "Mandare la conferma al tipografo", assegnatario="P03")],
                          evento, rubrica, clienti, chiedi=finto)
    b = bozze[0]
    assert b.destinatari == []
    assert "[Nome cliente]" not in b.corpo and "[Nome cliente]" not in b.oggetto
    assert b.corpo.startswith("Buongiorno,")
    assert "confermiamo l'ordine dei cataloghi" in b.corpo
    _, utente, _ = finto.richieste[0]
    assert "non usare [Nome cliente]" in utente


def test_nodi_finti_bozza_non_per_i_clienti_senza_segnaposto(rubrica, evento, clienti, monkeypatch):
    monkeypatch.setenv("RIUNIONE_NODI_FINTI", "1")
    bozze, _ = bozze_task([_task("T002", "Mandare la conferma al tipografo", assegnatario="P03")],
                          evento, rubrica, clienti)
    assert "[Nome cliente]" not in bozze[0].corpo
    assert bozze[0].corpo.startswith("Buongiorno,")


@pytest.mark.parametrize("titolo, atteso", [
    ("Inviare email di invito ai clienti VIP", True),
    ("Invito VIP", True),
    ("Invitare i giornalisti alla conferenza stampa", False),
    ("Mandare l'invito al relatore", False),
    ("Scrivere al cliente Alfa per il preventivo", False),
    ("Mandare la conferma al tipografo", False),
])
def test_parla_di_clienti_solo_per_i_clienti_vip(titolo, atteso):
    from agenti.contenuti import parla_di_clienti
    assert parla_di_clienti(_task("T001", titolo)) is atteso


def test_parla_di_clienti_guarda_anche_la_frase_detta():
    from agenti.contenuti import parla_di_clienti
    t = _task("T001", "Inviare l'email di invito")
    t.citazione = "Preparo la lista dei clienti VIP e invio l'email di invito"
    assert parla_di_clienti(t)


def test_corpo_vuoto_dal_modello_salta_la_bozza(rubrica, evento, clienti, modello_finto):
    finto = modello_finto({"oggetto": "", "corpo": "   "})
    bozze, avvisi = bozze_task([_task("T001", "Invitare i clienti VIP")], evento, rubrica, clienti,
                               chiedi=finto)
    assert bozze == []
    assert len(avvisi) == 1 and "Invitare i clienti VIP" in avvisi[0] and "senza testo" in avvisi[0]


def test_email_task_inviate_legge_le_due_voci_e_salta_i_verbali_rovinati(dati):
    archivio.salva_verbale("R20261203", {"id_riunione": "R20261203", "email_partite": ["T001"],
                                         "email_task_inviate": ["T001"]})
    archivio.salva_verbale("R20261210", {"id_riunione": "R20261210", "email_partite": ["T004"]})
    (archivio.cartella_riunioni() / "R20261211.json").write_text("{rotto", encoding="utf-8")
    (archivio.cartella_riunioni() / "R20261212.json").write_text("[1, 2]", encoding="utf-8")
    assert email_task_inviate() == {"T001", "T004"}


def test_prompt_mancante_salta_la_bozza_con_frase_leggibile(rubrica, evento, clienti, modello_finto,
                                                            monkeypatch, tmp_path):
    from agenti import config
    monkeypatch.setattr(config, "cartella_prompt", lambda: tmp_path / "nessun_prompt")
    bozze, avvisi = bozze_task([_task("T001", "Invitare i clienti VIP")], evento, rubrica, clienti,
                               chiedi=modello_finto(RISPOSTA))
    assert bozze == []
    assert len(avvisi) == 1 and "contenuti.md" in avvisi[0]


# ── prompt e verbali: una regola sola ──────────────────────────────────
def test_prompt_segnaposto_solo_per_le_email_ai_clienti():
    """Il prompt non contraddice la richiesta: il segnaposto solo se l'email è per i clienti."""
    from agenti import formati
    from agenti.contenuti import SEGNAPOSTO
    testo = llm.leggi_prompt("contenuti")
    righe = [r for r in testo.splitlines() if SEGNAPOSTO in r]
    assert righe, "il prompt deve spiegare quando usare il segnaposto"
    assert all("solo" in r and "clienti" in r for r in righe)
    assert "Buongiorno" in testo
    assert not formati.contiene_parola(testo, "stand")     # nessun dettaglio della demo


def test_una_sola_voce_scritta_per_le_email_partite():
    """L'approvazione scrive solo "email_partite"; i lettori accettano anche la voce vecchia."""
    from agenti import contenuti
    assert contenuti.CHIAVE_EMAIL_PARTITE == "email_partite"
    assert set(contenuti.CHIAVI_EMAIL_PARTITE) == {"email_partite", "email_task_inviate"}
