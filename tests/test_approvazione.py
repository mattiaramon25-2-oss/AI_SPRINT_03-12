"""Approvazione: l'unico punto che scrive e invia (Mailpit spento nei test → .eml in outbox).

Ricetta §6.9 (ordine), §6.10 (uscite), §7.3 (impronta, voci non decise, doppia conferma), §8.
"""
from __future__ import annotations

import json
import re
import smtplib

import pytest

from agenti import archivio, posta
from agenti.stato import Accantonato, Rischio, Task
from tests.test_revisione import proposta_base

CODICI = re.compile(r"\b[PTRA]\d{2,3}\b")


@pytest.fixture(autouse=True)
def mailpit_spento_subito(monkeypatch):
    """Mailpit spento senza attese: su Windows una connessione rifiutata a 127.0.0.1 costa ~2 s.
    Il ripiego vero di posta (file .eml in outbox) resta quello del programma."""
    def rifiuta(*args, **kwargs):
        raise ConnectionRefusedError("Mailpit spento (finto)")
    monkeypatch.setattr(posta.smtplib, "SMTP", rifiuta)


@pytest.fixture
def proposta(dati):
    from agenti import revisione
    return revisione.ricalcola(proposta_base())


def eml(dati):
    return sorted((dati.parent / "outbox").glob("*.eml"))


def per_tipo(email, tipo):
    return [e for e in email if e["tipo"] == tipo]


class MailpitAcceso:
    """SMTP finto acceso: registra i messaggi; può rifiutare il primo."""
    inviati: list = []
    rifiuta_il_primo = False

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def send_message(self, msg):
        if MailpitAcceso.rifiuta_il_primo and not MailpitAcceso.inviati:
            MailpitAcceso.inviati.append(None)
            raise smtplib.SMTPRecipientsRefused({"x@esempio.it": (550, b"no")})
        MailpitAcceso.inviati.append(msg)


@pytest.fixture
def mailpit_acceso(monkeypatch):
    MailpitAcceso.inviati = []
    MailpitAcceso.rifiuta_il_primo = False
    monkeypatch.setattr(posta.smtplib, "SMTP", MailpitAcceso)
    return MailpitAcceso


# ── anteprima ──────────────────────────────────────────────────────────
def test_anteprima_email_esatte(proposta):
    from agenti import approvazione
    ante = approvazione.anteprima(proposta, "P01")
    email = ante["email"]
    inviti = per_tipo(email, "invito")
    assert len(inviti) == 4                                   # uno per cliente
    assert all(len(e["destinatari"]) == 1 for e in inviti)
    assert any("Anna Rossi" in e["corpo"] for e in inviti)
    assert not any("[Nome cliente]" in e["corpo"] for e in inviti)
    assert all(e["mittente"] == "giulia.ferri@esempio.it" for e in inviti)
    sollecito = per_tipo(email, "sollecito")
    assert len(sollecito) == 1
    assert sollecito[0]["mittente"] == "marco.bianchi@esempio.it"   # dal referente
    assert sollecito[0]["destinatari"] == ["campionaria@esempio.it"]
    stato = per_tipo(email, "stato")
    assert len(stato) == 1 and stato[0]["destinatari"] == ["elena.rinaldi@esempio.it"]
    assert stato[0]["mittente"] == "luca.moretti@esempio.it"       # da chi approva
    assenti = per_tipo(email, "verbale")
    assert sorted(e["destinatari"][0] for e in assenti) == ["elena.rinaldi@esempio.it",
                                                           "stefano.greco@esempio.it"]
    assert all(e["scelta"] for e in email)
    assert len({e["chiave"] for e in email}) == len(email)
    assert len(ante["impronta"]) == 64
    assert approvazione.anteprima(proposta, "P01")["impronta"] == ante["impronta"]
    assert approvazione.anteprima(proposta, "P02")["impronta"] != ante["impronta"]


def test_anteprima_non_scrive_e_non_invia(proposta, dati):
    from agenti import approvazione
    prima = (dati / "task.csv").read_bytes()
    approvazione.anteprima(proposta, "P01", "una nota")
    assert eml(dati) == []
    assert not archivio.esiste_verbale("r8")
    assert (dati / "task.csv").read_bytes() == prima


def test_anteprima_con_selezione_e_impronta_che_non_cambia(proposta):
    from agenti import approvazione
    tutte = approvazione.anteprima(proposta, "P01")
    chiave = per_tipo(tutte["email"], "sollecito")[0]["chiave"]
    scelte = approvazione.anteprima(proposta, "P01", selezione=[chiave])
    assert [e["chiave"] for e in scelte["email"] if e["scelta"]] == [chiave]
    assert len(scelte["email"]) == len(tutte["email"])        # si vedono comunque tutte
    assert scelte["impronta"] == tutte["impronta"]            # la scelta non cambia l'impronta
    with pytest.raises(approvazione.ApprovazioneErrore) as e:
        approvazione.anteprima(proposta, "P01", selezione=["inesistente|x@y.it"])
    assert e.value.codice == 400


def test_mittente_fisso_poi_chi_ha_il_task_poi_chi_approva(dati):
    from agenti import approvazione, revisione
    from agenti.stato import BozzaEmail
    base = proposta_base()
    base.modifiche.task_nuovi[1].assegnatario_id = "P03"
    base.modifiche.task_nuovi.append(Task(id="T003", titolo="Scrivere al tipografo", tipo="email",
                                          riunione_origine="r8"))
    base.bozze += [
        BozzaEmail(rif_id="T002", tipo="task", destinatari=["hotel@esempio.it"],
                   oggetto="Prenotazione", corpo="Buongiorno", mittente=None),
        BozzaEmail(rif_id="T003", tipo="task", destinatari=["tipografia@esempio.it"],
                   oggetto="Stampa", corpo="Buongiorno", mittente=None),
    ]
    p = revisione.ricalcola(base)
    email = {e["destinatari"][0]: e for e in approvazione.anteprima(p, "P04")["email"]}
    assert email["a.rossi@cliente-alfa.it"]["mittente"] == "giulia.ferri@esempio.it"  # ha il task
    assert email["hotel@esempio.it"]["mittente"] == "marco.bianchi@esempio.it"       # chi ha il task
    assert email["tipografia@esempio.it"]["mittente"] == "elena.rinaldi@esempio.it"  # chi approva


def test_mittente_segue_il_task_nuovo_anche_con_id_preso(dati):
    """Un id del task nuovo già usato su disco: il mittente resta quello del task nuovo."""
    from agenti import approvazione, revisione
    from agenti.stato import BozzaEmail
    base = proposta_base()
    base.modifiche.task_nuovi[1].assegnatario_id = "P03"
    base.bozze.append(BozzaEmail(rif_id="T002", tipo="task", destinatari=["hotel@esempio.it"],
                                 oggetto="Prenotazione", corpo="Buongiorno", mittente=None))
    archivio.salva_task([Task(id="T002", titolo="Altro", assegnatario_id="P05")])
    p = revisione.ricalcola(base)
    email = {e["destinatari"][0]: e for e in approvazione.anteprima(p, "P01")["email"]}
    assert email["hotel@esempio.it"]["mittente"] == "marco.bianchi@esempio.it"


# ── approvazione: scrittura e invii ────────────────────────────────────
def test_approva_scrive_csv_email_verbale(proposta, dati):
    from agenti import approvazione
    ante = approvazione.anteprima(proposta, "P01")
    esito = approvazione.approva(proposta, "P01", None, ante["impronta"])
    assert esito["fallite"] == 0 and esito["inviate"] == 0
    assert esito["in_outbox"] == len(ante["email"]) == 8
    assert len(eml(dati)) == 8                              # Mailpit spento → .eml
    task = archivio.leggi_task()
    rischi = archivio.leggi_rischi()
    assert [t.id for t in task] == ["T001", "T002"]
    assert task[0].approvato_da == "P01"
    assert rischi[0].azione_id == "T002"
    verbale = archivio.leggi_verbale("r8")
    assert verbale["approvato_da"] == "P01" and verbale["approvato_il"]
    assert verbale["semaforo"]["livello"] == "NON_PRONTO"
    assert verbale["semaforo"]["motivi"]
    assert verbale["email_partite"] == ["T001"]
    assert "email_task_inviate" not in verbale              # una sola voce per le email partite
    assert verbale["presenti"] == ["P01", "P02", "P03"]
    assert verbale["modifiche"]["task_nuovi"][0]["id"] == "T001"
    assert esito["piano_csv"].startswith("﻿".encode("utf-8"))
    assert "Fiera di Milano" in esito["whatsapp"]
    assert esito["messaggio"] and not CODICI.search(esito["messaggio"])


def test_email_partite_lette_da_contenuti(proposta, dati):
    from agenti import approvazione, contenuti
    ante = approvazione.anteprima(proposta, "P01")
    approvazione.approva(proposta, "P01", None, ante["impronta"])
    assert contenuti.email_task_inviate() == {"T001"}


def test_mailpit_acceso(proposta, dati, mailpit_acceso):
    from agenti import approvazione
    ante = approvazione.anteprima(proposta, "P01")
    esito = approvazione.approva(proposta, "P01", None, ante["impronta"])
    assert esito["inviate"] == len(ante["email"]) and esito["in_outbox"] == 0
    assert eml(dati) == []
    destinatari = sorted(m["To"] for m in mailpit_acceso.inviati)
    assert "a.rossi@cliente-alfa.it" in destinatari and "campionaria@esempio.it" in destinatari


def test_nota_nel_verbale_e_nell_email_stato(proposta, dati):
    from agenti import approvazione
    nota = "Hotel da chiudere entro venerdì"
    ante = approvazione.anteprima(proposta, "P01", nota)
    assert nota in per_tipo(ante["email"], "stato")[0]["corpo"]
    with pytest.raises(approvazione.ApprovazioneErrore) as e:      # nota diversa da quella vista
        approvazione.approva(proposta, "P01", "altra nota", ante["impronta"])
    assert e.value.codice == 409
    approvazione.approva(proposta, "P01", nota, ante["impronta"])
    assert archivio.leggi_verbale("r8")["semaforo"]["nota"] == nota


def test_nota_dalla_proposta_se_non_passata(proposta, dati):
    from agenti import approvazione, revisione
    p = revisione.correggi(proposta, {"azione": "nota", "testo": "Scritta al passo due"})
    ante = approvazione.anteprima(p, "P01")
    assert "Scritta al passo due" in per_tipo(ante["email"], "stato")[0]["corpo"]
    approvazione.approva(p, "P01", None, ante["impronta"])
    assert archivio.leggi_verbale("r8")["semaforo"]["nota"] == "Scritta al passo due"


def test_citazioni_svuotate(dati):
    from agenti import approvazione, revisione
    archivio.salva_task([Task(id="T010", titolo="Stampare brochure", assegnatario_id="P02",
                              scadenza="2026-12-08", citazione="stampo io le brochure")])
    voce = Accantonato(id="A1", tipo="task", titolo="Gestire il guardaroba", motivo="Doppione",
                       riga=Task(id="T020", titolo="Gestire il guardaroba",
                                 citazione="qualcuno pensi al guardaroba").model_dump(),
                       decisione="tieni")
    p = revisione.ricalcola(proposta_base(accantonati=[voce]))
    ante = approvazione.anteprima(p, "P01")
    approvazione.approva(p, "P01", None, ante["impronta"])
    assert all(t.citazione == "" for t in archivio.leggi_task())
    assert all(r.citazione == "" for r in archivio.leggi_rischi())
    testo = (dati / "riunioni" / "r8.json").read_text(encoding="utf-8")
    for frase in ("mando io gli inviti", "bisogna prenotare", "i campioni sono in ritardo",
                  "stampo io le brochure", "qualcuno pensi al guardaroba"):
        assert frase not in testo
    assert json.loads(testo)["modifiche"]["task_nuovi"][0]["citazione"] == ""


def test_id_rinumerati_e_azione_dei_rischi(proposta, dati):
    from agenti import approvazione
    # dopo l'analisi qualcuno ha aggiunto righe ai CSV
    archivio.salva_task([Task(id="T001", titolo="Prenotare lo stand", assegnatario_id="P01",
                              scadenza="2026-12-05")])
    archivio.salva_rischi([Rischio(id="R001", descrizione="Pioggia", impatto="basso")])
    ante = approvazione.anteprima(proposta, "P01")
    esito = approvazione.approva(proposta, "P01", None, ante["impronta"])
    task = {t.id: t for t in archivio.leggi_task()}
    rischi = {r.id: r for r in archivio.leggi_rischi()}
    assert task["T001"].titolo == "Prenotare lo stand"
    assert task["T002"].titolo == "Inviti ai clienti VIP"
    assert task["T003"].titolo == "Prenotare hotel"
    assert rischi["R001"].descrizione == "Pioggia"
    assert rischi["R002"].descrizione == "I campioni arrivano in ritardo"
    assert rischi["R002"].azione_id == "T003"
    assert archivio.leggi_verbale("r8")["email_partite"] == ["T002"]
    assert esito["id_nuovi"] == {"T001": "T002", "T002": "T003"}
    assert esito["fallite"] == 0


def test_anteprima_con_id_presi_mostra_i_compiti_giusti(proposta, dati):
    """Righe salvate con gli stessi id dei task nuovi: il verbale agli assenti e l'email alla
    Direzione parlano dei compiti di questa riunione, come verranno salvati."""
    from agenti import approvazione
    archivio.salva_task([Task(id="T001", titolo="Prenotare lo stand", assegnatario_id="P01",
                              scadenza="2026-11-30", stato="completato")])
    ante = approvazione.anteprima(proposta, "P01")
    verbale = per_tipo(ante["email"], "verbale")[0]["corpo"]
    assert "Giulia Ferri: Inviti ai clienti VIP (entro 10-12-2026)" in verbale
    assert "Da assegnare: Prenotare hotel" in verbale
    assert "Prenotare lo stand" not in verbale
    stato = per_tipo(ante["email"], "stato")[0]
    approvazione.approva(proposta, "P01", None, ante["impronta"])
    salvato = archivio.leggi_verbale("r8")
    assert any("Prenotare hotel" in r for r in salvato["verbale"]["task"])
    assert esporta_etichetta(salvato["semaforo"]["livello"]) in stato["oggetto"]


def esporta_etichetta(livello):
    from agenti import readiness
    return readiness.etichetta(livello)


def test_scadenza_a_mano_segue_il_task_rinumerato(dati):
    from agenti import approvazione, revisione
    p = revisione.ricalcola(proposta_base(scadenze={"T002": "2026-12-12"}))
    archivio.salva_task([Task(id="T001", titolo="Prenotare lo stand", assegnatario_id="P01")])
    ante = approvazione.anteprima(p, "P01")
    approvazione.approva(p, "P01", None, ante["impronta"])
    task = {t.id: t for t in archivio.leggi_task()}
    assert task["T003"].titolo == "Prenotare hotel" and task["T003"].scadenza == "2026-12-12"
    assert task["T002"].scadenza == "2026-12-10"
    assert task["T001"].scadenza == ""


def test_azione_verso_task_eliminato_svuotata(dati):
    from agenti import approvazione, revisione
    base = proposta_base()
    base.modifiche.rischi_nuovi[0].azione_id = "T009"
    p = revisione.ricalcola(base)
    ante = approvazione.anteprima(p, "P01")
    approvazione.approva(p, "P01", None, ante["impronta"])
    assert archivio.leggi_rischi()[0].azione_id == ""


def test_azione_verso_task_salvato_resta(dati):
    from agenti import approvazione, revisione
    archivio.salva_task([Task(id="T005", titolo="Chiamare il fornitore", assegnatario_id="P03")])
    base = proposta_base()
    base.modifiche.task_nuovi[0].id, base.modifiche.task_nuovi[1].id = "T006", "T007"
    base.bozze[0].rif_id = "T006"
    base.modifiche.rischi_nuovi[0].azione_id = "T005"
    p = revisione.ricalcola(base)
    ante = approvazione.anteprima(p, "P01")
    approvazione.approva(p, "P01", None, ante["impronta"])
    assert archivio.leggi_rischi()[0].azione_id == "T005"


# ── tutto o niente ─────────────────────────────────────────────────────
def test_csv_bloccato_nessuna_email_poi_riprova_senza_doppioni(proposta, dati, monkeypatch):
    from agenti import approvazione
    prima_task = (dati / "task.csv").read_bytes()
    prima_rischi = (dati / "rischi.csv").read_bytes()
    originale = archivio.verifica_scrivibile
    bloccato = {"si": True}

    def verifica(percorso):
        if bloccato["si"] and percorso.name == "rischi.csv":
            raise archivio.FileBloccato(percorso)
        return originale(percorso)

    monkeypatch.setattr(archivio, "verifica_scrivibile", verifica)
    ante = approvazione.anteprima(proposta, "P01")
    with pytest.raises(approvazione.ApprovazioneErrore, match="Chiudi il file in Excel e riprova") as e:
        approvazione.approva(proposta, "P01", None, ante["impronta"])
    assert e.value.codice == 409
    assert eml(dati) == []
    assert (dati / "task.csv").read_bytes() == prima_task
    assert (dati / "rischi.csv").read_bytes() == prima_rischi
    assert not archivio.esiste_verbale("r8")

    bloccato["si"] = False                                   # file chiuso in Excel: si riprova
    esito = approvazione.approva(proposta, "P01", None, ante["impronta"])
    assert esito["in_outbox"] == len(ante["email"]) == len(eml(dati))
    assert [t.id for t in archivio.leggi_task()] == ["T001", "T002"]
    assert len(archivio.leggi_rischi()) == 1


def test_file_bloccato_a_meta_rimette_i_dati(proposta, dati, monkeypatch):
    """task.csv scritto, poi rischi.csv bloccato: task.csv torna com'era, nessuna email."""
    from agenti import approvazione
    prima_task = (dati / "task.csv").read_bytes()
    chiamate = []

    def salva_rischi_bloccato(rischi):
        raise archivio.FileBloccato(archivio.percorso("rischi.csv"))

    monkeypatch.setattr(archivio, "salva_rischi", salva_rischi_bloccato)
    monkeypatch.setattr(posta, "invia_tutte", lambda invii: chiamate.append(invii))
    monkeypatch.setattr(posta, "invia", lambda *a: chiamate.append(a))
    ante = approvazione.anteprima(proposta, "P01")
    with pytest.raises(approvazione.ApprovazioneErrore, match="Chiudi il file in Excel") as e:
        approvazione.approva(proposta, "P01", None, ante["impronta"])
    assert e.value.codice == 409
    assert chiamate == [] and eml(dati) == []
    assert (dati / "task.csv").read_bytes() == prima_task
    assert not archivio.esiste_verbale("r8")


def test_salvataggio_fallito_rimette_i_file(proposta, dati, monkeypatch):
    from agenti import approvazione
    prima_task = (dati / "task.csv").read_bytes()

    def rotto(*a, **k):
        raise OSError("disco pieno")

    monkeypatch.setattr(archivio, "salva_verbale", rotto)
    ante = approvazione.anteprima(proposta, "P01")
    with pytest.raises(approvazione.ApprovazioneErrore) as e:
        approvazione.approva(proposta, "P01", None, ante["impronta"])
    assert "nessuna email" in str(e.value)
    assert (dati / "task.csv").read_bytes() == prima_task
    assert eml(dati) == []


# ── regole §7.3 ────────────────────────────────────────────────────────
def test_impronta_cambiata_409(proposta):
    from agenti import approvazione, revisione
    ante = approvazione.anteprima(proposta, "P01")
    cambiata = revisione.correggi(proposta, {"azione": "presenza", "persona_id": "P05",
                                             "presente": True})
    with pytest.raises(approvazione.ApprovazioneErrore) as e:
        approvazione.approva(cambiata, "P01", None, ante["impronta"])
    assert e.value.codice == 409 and "anteprima" in str(e.value)
    with pytest.raises(approvazione.ApprovazioneErrore) as e:
        approvazione.approva(proposta, "P02", None, ante["impronta"])   # altro approvatore
    assert e.value.codice == 409
    with pytest.raises(approvazione.ApprovazioneErrore) as e:
        approvazione.approva(proposta, "P01", None, "")                 # nessuna anteprima
    assert e.value.codice == 409
    assert not archivio.esiste_verbale("r8")


def test_impronta_cambiata_se_cambiano_i_csv(proposta, dati):
    """Dopo l'anteprima cambia il piano salvato e con lui l'email alla Direzione: 409."""
    from agenti import approvazione
    ante = approvazione.anteprima(proposta, "P01")
    archivio.salva_task([Task(id="T001", titolo="Prenotare lo stand", assegnatario_id="P01",
                              scadenza="2026-12-01", critico=True)])      # critico scaduto
    with pytest.raises(approvazione.ApprovazioneErrore) as e:
        approvazione.approva(proposta, "P01", None, ante["impronta"])
    assert e.value.codice == 409
    assert eml(dati) == [] and not archivio.esiste_verbale("r8")


def test_csv_cambiati_dopo_l_anteprima_email_uguali_si_rinumera(proposta, dati):
    """Una riga in più che non cambia le email: si approva e i nuovi id vengono dopo."""
    from agenti import approvazione
    ante = approvazione.anteprima(proposta, "P01")
    archivio.salva_task([Task(id="T001", titolo="Prenotare lo stand", assegnatario_id="P01",
                              scadenza="2026-11-30", stato="completato")])
    esito = approvazione.approva(proposta, "P01", None, ante["impronta"])
    assert [t.id for t in archivio.leggi_task()] == ["T001", "T002", "T003"]
    assert archivio.leggi_rischi()[0].azione_id == "T003"
    assert archivio.leggi_verbale("r8")["email_partite"] == ["T002"]
    assert esito["in_outbox"] == len(ante["email"])


def test_doppia_approvazione_409(proposta, dati):
    from agenti import approvazione
    ante = approvazione.anteprima(proposta, "P01")
    approvazione.approva(proposta, "P01", None, ante["impronta"])
    quante = len(eml(dati))
    righe = (dati / "task.csv").read_bytes()
    with pytest.raises(approvazione.ApprovazioneErrore) as e:
        approvazione.approva(proposta, "P01", None, ante["impronta"])
    assert e.value.codice == 409 and "già approvata" in str(e.value)
    with pytest.raises(approvazione.ApprovazioneErrore):
        approvazione.anteprima(proposta, "P01")
    assert len(eml(dati)) == quante
    assert (dati / "task.csv").read_bytes() == righe


def test_accantonati_non_decisi_409(dati):
    from agenti import approvazione, revisione
    voce = Accantonato(id="A1", tipo="task", titolo="Gestire il guardaroba", motivo="Doppione",
                       riga=Task(id="T003", titolo="Gestire il guardaroba").model_dump())
    p = revisione.ricalcola(proposta_base(accantonati=[voce]))
    with pytest.raises(approvazione.ApprovazioneErrore, match="Decidi prima che cosa fare di") as e:
        approvazione.anteprima(p, "P01")
    assert e.value.codice == 409 and "Gestire il guardaroba" in str(e.value)
    with pytest.raises(approvazione.ApprovazioneErrore, match="Decidi prima"):
        approvazione.approva(p, "P01", None, "qualsiasi")
    p = revisione.correggi(p, {"azione": "decidi", "id": "A1", "decisione": "tieni"})
    ante = approvazione.anteprima(p, "P01")
    approvazione.approva(p, "P01", None, ante["impronta"])
    assert "Gestire il guardaroba" in [t.titolo for t in archivio.leggi_task()]


def test_accantonato_tolto_non_entra(dati):
    from agenti import approvazione, revisione
    voce = Accantonato(id="A1", tipo="task", titolo="Gestire il guardaroba", motivo="Doppione",
                       riga=Task(id="T003", titolo="Gestire il guardaroba").model_dump(),
                       decisione="togli")
    p = revisione.ricalcola(proposta_base(accantonati=[voce]))
    ante = approvazione.anteprima(p, "P01")
    approvazione.approva(p, "P01", None, ante["impronta"])
    assert "Gestire il guardaroba" not in [t.titolo for t in archivio.leggi_task()]
    assert archivio.leggi_verbale("r8")["accantonati"][0]["decisione"] == "togli"


def test_solo_email_scelte(proposta, dati):
    from agenti import approvazione
    ante = approvazione.anteprima(proposta, "P01")
    chiave = per_tipo(ante["email"], "sollecito")[0]["chiave"]
    esito = approvazione.approva(proposta, "P01", None, ante["impronta"], [chiave])
    assert esito["in_outbox"] == 1 and len(eml(dati)) == 1
    assert archivio.leggi_verbale("r8")["email_partite"] == []


def test_nessuna_email_scelta_salva_lo_stesso(proposta, dati):
    from agenti import approvazione
    ante = approvazione.anteprima(proposta, "P01")
    esito = approvazione.approva(proposta, "P01", None, ante["impronta"], [])
    assert esito["in_outbox"] == esito["inviate"] == 0 and eml(dati) == []
    assert archivio.esiste_verbale("r8") and len(archivio.leggi_task()) == 2


def test_email_non_vista_400(proposta, dati):
    from agenti import approvazione
    ante = approvazione.anteprima(proposta, "P01")
    with pytest.raises(approvazione.ApprovazioneErrore) as e:
        approvazione.approva(proposta, "P01", None, ante["impronta"], ["task:T999|x@esempio.it"])
    assert e.value.codice == 400
    assert not archivio.esiste_verbale("r8") and eml(dati) == []


def test_email_tolta_resta_tolta_cambiando_approvatore(proposta, dati):
    from agenti import approvazione, revisione
    stato = per_tipo(approvazione.anteprima(proposta, "P01")["email"], "stato")[0]
    p = revisione.correggi(proposta, {"azione": "togli_email", "chiave": stato["chiave"]})
    ante = approvazione.anteprima(p, "P02")
    stato2 = per_tipo(ante["email"], "stato")[0]
    assert stato2["chiave"] == stato["chiave"] and stato2["scelta"] is False
    esito = approvazione.approva(p, "P02", None, ante["impronta"])
    assert esito["in_outbox"] == len(ante["email"]) - 1


def test_invio_fallito_non_ferma_gli_altri(proposta, dati, mailpit_acceso):
    from agenti import approvazione
    mailpit_acceso.rifiuta_il_primo = True
    ante = approvazione.anteprima(proposta, "P01")
    esito = approvazione.approva(proposta, "P01", None, ante["impronta"])
    assert esito["fallite"] == 1 and esito["inviate"] == len(ante["email"]) - 1
    assert len(esito["avvisi"]) == 1 and not CODICI.search(esito["avvisi"][0])
    assert "non è partita" in esito["messaggio"]
    assert archivio.esiste_verbale("r8")                   # i dati restano salvati


def test_approvatore_fuori_rubrica_400(proposta):
    from agenti import approvazione
    with pytest.raises(approvazione.ApprovazioneErrore) as e:
        approvazione.anteprima(proposta, "P99")
    assert e.value.codice == 400 and "P99" not in str(e.value)
    with pytest.raises(approvazione.ApprovazioneErrore) as e:
        approvazione.approva(proposta, "P99", None, "x")
    assert e.value.codice == 400


def test_senza_direzione_nessuna_email_di_stato(proposta, dati):
    from agenti import approvazione
    rubrica = [p for p in archivio.leggi_rubrica() if p.id != "P04"]
    archivio.salva_rubrica(rubrica)
    email = approvazione.anteprima(proposta, "P01")["email"]
    assert per_tipo(email, "stato") == []


# ── correzioni dopo la verifica (email, mittenti, chiavi, errori) ──────
def destinatari_eml(dati):
    from email import message_from_bytes
    return sorted(message_from_bytes(f.read_bytes())["To"] for f in eml(dati))


def _con_task_email(base, tid, titolo, bozza_destinatari, corpo, assegnatario="P03"):
    """Aggiunge alla proposta un task email nuovo e la sua bozza (mittente come in contenuti)."""
    from agenti.stato import BozzaEmail
    base.modifiche.task_nuovi.append(Task(id=tid, titolo=titolo, assegnatario_id=assegnatario,
                                          tipo="email", riunione_origine="r8"))
    base.bozze.append(BozzaEmail(rif_id=tid, tipo="task", destinatari=list(bozza_destinatari),
                                 oggetto=f"{titolo} — Fiera di Milano", corpo=corpo,
                                 mittente="marco.bianchi@esempio.it"))
    return base


def test_email_non_per_i_clienti_non_diventa_inviti_vip(dati):
    """§6.7: gli inviti VIP solo per le email ai clienti. Una bozza di un compito che non
    riguarda i clienti (destinatari vuoti) resta com'è anche se il testo ha il segnaposto."""
    from agenti import approvazione, revisione
    base = _con_task_email(proposta_base(), "T003", "Scrivere al tipografo per la stampa", [],
                           "Gentile [Nome cliente],\nle scriviamo per la stampa.\n"
                           "Marco Bianchi — Logistica")
    p = revisione.ricalcola(base)
    ante = approvazione.anteprima(p, "P01")
    tipografo = [e for e in ante["email"] if e["rif_id"] == "T003"]
    assert len(tipografo) == 1 and tipografo[0]["tipo"] == "task"
    assert tipografo[0]["destinatari"] == []
    inviti = per_tipo(ante["email"], "invito")
    assert len(inviti) == 4 and all(e["rif_id"] == "T001" for e in inviti)
    esito = approvazione.approva(p, "P01", None, ante["impronta"])
    assert len(eml(dati)) == 8 and esito["fallite"] == 0
    assert destinatari_eml(dati).count("a.rossi@cliente-alfa.it") == 1


def test_compito_per_i_clienti_senza_indirizzi_avvisa(dati):
    """Il compito parla di clienti ma nessun cliente ha un indirizzo: nessun invito, un avviso."""
    from agenti import approvazione, revisione
    (dati / "clienti_vip.csv").write_text("id;nome;cognome;azienda;email\nC01;Anna;Rossi;Alfa;\n",
                                          encoding="utf-8-sig")
    base = proposta_base()
    base.bozze[0].destinatari = []
    ante = approvazione.anteprima(revisione.ricalcola(base), "P01")
    assert per_tipo(ante["email"], "invito") == []
    assert any("nessun cliente ha un indirizzo email" in a for a in ante["avvisi"])


def test_invito_tolto_con_la_chiave_senza_tipo_non_parte(proposta, dati):
    """Chiave nel formato scritto finora in stato.py (rif_id|destinatari): l'email resta tolta."""
    from agenti import approvazione, revisione
    chiave = revisione.chiave_email("T001", ["a.rossi@cliente-alfa.it"])
    p = revisione.correggi(proposta, {"azione": "togli_email", "chiave": chiave})
    ante = approvazione.anteprima(p, "P01")
    rossi = next(e for e in ante["email"] if e["destinatari"] == ["a.rossi@cliente-alfa.it"])
    assert rossi["scelta"] is False
    approvazione.approva(p, "P01", None, ante["impronta"])
    assert "a.rossi@cliente-alfa.it" not in destinatari_eml(dati)
    assert len(eml(dati)) == 7


def test_bozza_tolta_al_passo_due_toglie_tutti_i_suoi_inviti(proposta, dati):
    """§7.3: la pagina del passo ② toglie la bozza con la sua chiave (tipo task, tutti i
    clienti). Nell'anteprima diventa quattro inviti: nessuno parte."""
    from agenti import approvazione, revisione
    from tests.test_revisione import CLIENTI_EMAIL
    bozza = proposta.bozze[0]
    chiave = revisione.chiave_email(bozza.rif_id, bozza.destinatari, bozza.tipo)
    p = revisione.correggi(proposta, {"azione": "togli_email", "chiave": chiave})
    ante = approvazione.anteprima(p, "P01")
    inviti = per_tipo(ante["email"], "invito")
    assert len(inviti) == 4 and not any(e["scelta"] for e in inviti)
    assert all(e["origine"] == chiave for e in inviti)
    esito = approvazione.approva(p, "P01", None, ante["impronta"])
    assert not set(CLIENTI_EMAIL) & set(destinatari_eml(dati))
    assert esito["in_outbox"] == len(eml(dati)) == 4
    assert archivio.leggi_verbale("r8")["email_partite"] == []


def test_email_tolta_che_non_corrisponde_a_niente_avvisa(proposta):
    from agenti import approvazione, revisione
    p = revisione.correggi(proposta, {"azione": "togli_email", "chiave": "task:T009|x@esempio.it"})
    ante = approvazione.anteprima(p, "P01")
    assert all(e["scelta"] for e in ante["email"])
    assert any("tolta" in a and "non corrisponde" in a for a in ante["avvisi"])
    assert not CODICI.search(" ".join(ante["avvisi"]))


def test_mittente_segue_la_riassegnazione_di_un_task_salvato(dati):
    """§6.9.6 «altrimenti chi ha il task»: il task salvato riassegnato al passo ②."""
    from agenti import approvazione, revisione
    from agenti.stato import BozzaEmail
    archivio.salva_task([Task(id="T005", titolo="Scrivere al tipografo", tipo="email",
                              assegnatario_id="non_identificato")])
    base = proposta_base(task_citati=["T005"])
    base.bozze.append(BozzaEmail(rif_id="T005", tipo="task", destinatari=["tipografia@esempio.it"],
                                 oggetto="Stampa", corpo="Buongiorno", mittente=None))
    p = revisione.correggi(revisione.ricalcola(base),
                           {"azione": "riassegna", "id": "T005", "persona_id": "P03"})
    email = {e["destinatari"][0]: e for e in approvazione.anteprima(p, "P01")["email"]}
    assert email["tipografia@esempio.it"]["mittente"] == "marco.bianchi@esempio.it"


def test_inviti_partono_da_chi_ha_il_compito_dopo_il_cambio(proposta):
    """Le bozze dei compiti non hanno un mittente fisso: cambiato il responsabile, gli inviti
    partono da lui e la firma in fondo al testo segue."""
    from agenti import approvazione, revisione
    p = revisione.correggi(proposta, {"azione": "modifica_task", "id": "T001",
                                      "campo": "assegnatario_id", "valore": "P05"})
    ante = approvazione.anteprima(p, "P01")
    inviti = per_tipo(ante["email"], "invito")
    assert len(inviti) == 4
    assert all(e["mittente"] == "stefano.greco@esempio.it" and e["fisso"] is False for e in inviti)
    assert all(e["corpo"].endswith("Stefano Greco — Vendite") for e in inviti)
    assert not any("Giulia Ferri" in e["corpo"] for e in inviti)


def test_firma_dentro_al_testo_cambiando_responsabile_avvisa(dati):
    from agenti import approvazione, revisione
    base = proposta_base()
    base.bozze[0].corpo = "Gentile [Nome cliente],\nGiulia Ferri vi aspetta allo stand.\nA presto"
    p = revisione.correggi(revisione.ricalcola(base),
                           {"azione": "modifica_task", "id": "T001", "campo": "assegnatario_id",
                            "valore": "P05"})
    ante = approvazione.anteprima(p, "P01")
    assert all(e["mittente"] == "stefano.greco@esempio.it" for e in per_tipo(ante["email"], "invito"))
    avvisi = [a for a in ante["avvisi"] if "Giulia Ferri" in a]
    assert len(avvisi) == 1 and "Stefano Greco" in avvisi[0]
    assert not CODICI.search(avvisi[0])


def test_email_senza_destinatario_non_scelta_con_avviso(dati):
    """Si invia ciò che si è visto: un'email che non può partire si dice prima, non dopo."""
    from agenti import approvazione, revisione
    base = _con_task_email(proposta_base(), "T003", "Mandare la conferma al tipografo", [],
                           "Buongiorno,\nconfermiamo la stampa.\nMarco Bianchi — Logistica")
    p = revisione.ricalcola(base)
    ante = approvazione.anteprima(p, "P01")
    voce = next(e for e in ante["email"] if e["rif_id"] == "T003")
    assert voce["scelta"] is False
    assert any("Mandare la conferma al tipografo" in a and "destinatario" in a
               for a in ante["avvisi"])
    with pytest.raises(approvazione.ApprovazioneErrore) as e:
        approvazione.approva(p, "P01", None, ante["impronta"], [voce["chiave"]])
    assert e.value.codice == 400 and not archivio.esiste_verbale("r8") and eml(dati) == []
    esito = approvazione.approva(p, "P01", None, ante["impronta"])
    assert esito["fallite"] == 0 and esito["in_outbox"] == 8


def test_chi_approva_senza_email_avvisa_prima(proposta, dati):
    from agenti import approvazione
    rubrica = archivio.leggi_rubrica()
    for persona in rubrica:
        if persona.id == "P01":
            persona.email = ""
    archivio.salva_rubrica(rubrica)
    ante = approvazione.anteprima(proposta, "P01")
    senza = [e for e in ante["email"] if not e["mittente"]]
    assert len(senza) == 3 and not any(e["scelta"] for e in senza)     # stato e 2 verbali
    assert sum("mittente" in a for a in ante["avvisi"]) == 3
    esito = approvazione.approva(proposta, "P01", None, ante["impronta"])
    assert esito["fallite"] == 0 and esito["in_outbox"] == 5


def test_evento_mancante_o_rotto_diventa_errore_leggibile(proposta, dati, monkeypatch):
    from agenti import approvazione
    (dati / "progetto.json").unlink()
    with pytest.raises(approvazione.ApprovazioneErrore) as e:
        approvazione.anteprima(proposta, "P01")
    assert e.value.codice == 409 and "evento" in str(e.value)
    (dati / "progetto.json").write_text("{non json", encoding="utf-8")
    for chiama in (lambda: approvazione.anteprima(proposta, "P01"),
                   lambda: approvazione.approva(proposta, "P01", None, "x")):
        with pytest.raises(approvazione.ApprovazioneErrore) as e:
            chiama()
        assert e.value.codice == 409 and "Expecting" not in str(e.value)
    (dati / "progetto.json").write_text('{"nome_evento": "Fiera di Milano", '
                                        '"data_evento": "2026-12-18"}', encoding="utf-8")

    def bloccato():
        raise archivio.FileBloccato(archivio.percorso("task.csv"))

    monkeypatch.setattr(archivio, "leggi_task", bloccato)
    with pytest.raises(approvazione.ApprovazioneErrore,
                       match="Chiudi il file in Excel e riprova") as e:
        approvazione.anteprima(proposta, "P01")
    assert e.value.codice == 409
    assert eml(dati) == [] and not archivio.esiste_verbale("r8")


def test_riga_tolta_dal_csv_la_riassegnazione_non_passa_a_un_task_nuovo(dati):
    """§6.9 1-3: i CSV possono cambiare. Una riga riassegnata al passo ② e poi tolta dal CSV
    non presta il suo id (e la sua riassegnazione) a un task nuovo."""
    from agenti import approvazione, revisione
    salvati = [Task(id="T001", titolo="Prenotare lo stand", assegnatario_id="P01"),
               Task(id="T002", titolo="Noleggiare le luci", assegnatario_id="P05")]
    archivio.salva_task(salvati + [Task(id="T003", titolo="Stampare il catalogo",
                                        assegnatario_id="P02")])
    base = proposta_base()
    base.modifiche.task_nuovi[0].id, base.modifiche.task_nuovi[1].id = "T004", "T005"
    base.bozze[0].rif_id = "T004"
    base.modifiche.rischi_nuovi[0].azione_id = "T005"
    p = revisione.correggi(revisione.ricalcola(base),
                           {"azione": "riassegna", "id": "T003", "persona_id": "P03"})
    archivio.salva_task(salvati)                      # qualcuno toglie la riga dal CSV
    ante = approvazione.anteprima(p, "P01")
    esito = approvazione.approva(p, "P01", None, ante["impronta"])
    task = {t.titolo: t for t in archivio.leggi_task()}
    assert task["Inviti ai clienti VIP"].assegnatario_id == "P02"
    assert task["Inviti ai clienti VIP"].da_confermare is False
    assert not any(t.assegnatario_id == "P03" for t in task.values())
    assert esito["id_nuovi"] == {"T004": "T004", "T005": "T005"}
    assert archivio.leggi_rischi()[0].azione_id == "T005"


def test_file_aperto_in_excel_frasi_separate(proposta, dati, monkeypatch):
    from agenti import approvazione

    def verifica(*nomi):
        raise archivio.FileBloccato(archivio.percorso("rischi.csv"))

    monkeypatch.setattr(archivio, "verifica_scrivibili", verifica)
    ante = approvazione.anteprima(proposta, "P01")
    with pytest.raises(approvazione.ApprovazioneErrore) as e:
        approvazione.approva(proposta, "P01", None, ante["impronta"])
    assert str(e.value) == "Chiudi il file in Excel e riprova: rischi.csv. Nessuna email è partita."
    assert eml(dati) == []


def test_chiamata_con_la_vecchia_firma_rifiutata_con_frase_chiara(proposta, dati):
    """La vecchia firma approva(p, id, bozze_scelte) metteva la lista nella nota: ora 400 chiaro."""
    from agenti import approvazione
    ante = approvazione.anteprima(proposta, "P01")
    chiavi = [e["chiave"] for e in ante["email"]]
    with pytest.raises(approvazione.ApprovazioneErrore) as e:
        approvazione.approva(proposta, "P01", chiavi)
    assert e.value.codice == 400 and "nota" in str(e.value)
    with pytest.raises(approvazione.ApprovazioneErrore):
        approvazione.anteprima(proposta, "P01", chiavi)
    assert not archivio.esiste_verbale("r8") and eml(dati) == []


# ── destinatari scelti al passo ② e mittente di una bozza ──────────────
def _destinatari_scelti(p, destinatari):
    from agenti import revisione
    b = p.bozze[0]
    chiave = revisione.chiave_email(b.rif_id, b.destinatari, b.tipo)
    return revisione.correggi(p, {"azione": "destinatari_email", "chiave": chiave,
                                  "destinatari": destinatari})


def test_anteprima_rispetta_i_destinatari_scelti(proposta, dati):
    from agenti import approvazione, revisione
    p = _destinatari_scelti(proposta, ["m.verdi@beta-spa.it", "s.neri@gamma.com"])
    b = p.bozze[0]
    ante = approvazione.anteprima(p, "P01")
    inviti = per_tipo(ante["email"], "invito")
    assert sorted(e["destinatari"][0] for e in inviti) == ["m.verdi@beta-spa.it", "s.neri@gamma.com"]
    assert any("Marco Verdi" in e["corpo"] for e in inviti)
    assert not any("[Nome cliente]" in e["corpo"] for e in inviti)
    assert all(e["origine"] == revisione.chiave_email(b.rif_id, b.destinatari, b.tipo) for e in inviti)
    approvazione.approva(p, "P01", None, ante["impronta"])
    inviati = destinatari_eml(dati)
    assert "a.rossi@cliente-alfa.it" not in inviati and "m.verdi@beta-spa.it" in inviati


def test_destinatari_scelti_vuoti_l_email_non_parte(proposta, dati):
    """Il compito parla di clienti, ma una persona ha tolto tutti i destinatari: niente inviti."""
    from agenti import approvazione
    p = _destinatari_scelti(proposta, [])
    ante = approvazione.anteprima(p, "P01")
    assert per_tipo(ante["email"], "invito") == []
    compito = [e for e in ante["email"] if e["rif_id"] == "T001"]
    assert len(compito) == 1 and compito[0]["destinatari"] == [] and compito[0]["scelta"] is False
    assert any("manca il destinatario" in a for a in ante["avvisi"])
    approvazione.approva(p, "P01", None, ante["impronta"])
    assert archivio.leggi_verbale("r8")["email_partite"] == []


def test_destinatari_scelti_clienti_e_altri_indirizzi(proposta, dati):
    """Ai clienti scelti un invito ciascuno; agli altri indirizzi una sola email, senza segnaposto."""
    from agenti import approvazione
    p = _destinatari_scelti(proposta, ["a.rossi@cliente-alfa.it", "marco.bianchi@esempio.it",
                                       "campionaria@esempio.it"])
    ante = approvazione.anteprima(p, "P01")
    inviti = per_tipo(ante["email"], "invito")
    assert [e["destinatari"] for e in inviti] == [["a.rossi@cliente-alfa.it"]]
    assert "Anna Rossi" in inviti[0]["corpo"]
    altri = [e for e in ante["email"] if e["rif_id"] == "T001" and e["tipo"] == "task"]
    assert len(altri) == 1
    assert sorted(altri[0]["destinatari"]) == ["campionaria@esempio.it", "marco.bianchi@esempio.it"]
    assert "[Nome cliente]" not in altri[0]["corpo"] + altri[0]["oggetto"]
    assert altri[0]["origine"] == inviti[0]["origine"] and altri[0]["scelta"] is True
    assert len({e["chiave"] for e in ante["email"]}) == len(ante["email"])


def test_destinatari_scelti_tolta_resta_tolta_all_anteprima(proposta, dati):
    from agenti import approvazione, revisione
    b = proposta.bozze[0]
    p = revisione.correggi(proposta, {"azione": "togli_email",
                                      "chiave": revisione.chiave_email(b.rif_id, b.destinatari, b.tipo)})
    p = _destinatari_scelti(p, ["m.verdi@beta-spa.it"])
    ante = approvazione.anteprima(p, "P01")
    inviti = per_tipo(ante["email"], "invito")
    assert len(inviti) == 1 and inviti[0]["scelta"] is False
    assert not any("non corrisponde" in a for a in ante["avvisi"])


def test_mittente_bozza_come_all_approvazione(proposta, dati):
    """Il frontend chiede il mittente all'approvazione invece di rifare la regola."""
    from agenti import approvazione, revisione
    from agenti.stato import BozzaEmail
    assert approvazione.mittente_bozza(proposta, proposta.bozze[0]) == "giulia.ferri@esempio.it"
    # riassegnato al passo ②: parte da chi ha il task adesso, come nell'anteprima
    p = revisione.correggi(proposta, {"azione": "riassegna", "id": "T001", "persona_id": "P03"})
    assert approvazione.mittente_bozza(p, p.bozze[0]) == "marco.bianchi@esempio.it"
    ante = approvazione.anteprima(p, "P01")
    for b in p.bozze:
        origine = revisione.chiave_email(b.rif_id, b.destinatari, b.tipo)
        derivate = [e for e in ante["email"] if e["origine"] == origine]
        assert derivate and all(e["mittente"] == approvazione.mittente_bozza(p, b, "P01") for e in derivate)
    # senza responsabile: chi approva ("" finché non si sa chi approva)
    q = revisione.correggi(proposta, {"azione": "modifica_task", "id": "T001",
                                      "campo": "assegnatario_id", "valore": ""})
    assert approvazione.mittente_bozza(q, q.bozze[0]) == ""
    assert approvazione.mittente_bozza(q, q.bozze[0], "P01") == "luca.moretti@esempio.it"
    # fisso per solleciti, stato e verbale; senza mittente fisso, chi approva
    sollecito = BozzaEmail(rif_id="R001", tipo="sollecito", destinatari=["campionaria@esempio.it"],
                           mittente="marco.bianchi@esempio.it")
    assert approvazione.mittente_bozza(q, sollecito, "P01") == "marco.bianchi@esempio.it"
    stato = BozzaEmail(rif_id="r8", tipo="stato", destinatari=["elena.rinaldi@esempio.it"])
    assert approvazione.mittente_bozza(q, stato, "P02") == "giulia.ferri@esempio.it"
    assert approvazione.mittente_bozza(q, stato) == ""
