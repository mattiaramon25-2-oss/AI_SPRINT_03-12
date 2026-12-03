from datetime import date

import pytest

from agenti import formati


def test_iso_a_ita():
    assert formati.iso_a_ita("2026-12-14") == "14-12-2026"
    assert formati.iso_a_ita(date(2026, 12, 3)) == "03-12-2026"


def test_iso_a_ita_rifiuta_data_non_valida():
    with pytest.raises(ValueError):
        formati.iso_a_ita("2026-13-40")
    with pytest.raises(ValueError):
        formati.iso_a_ita("14-12-2026")


def test_ita_a_iso():
    assert formati.ita_a_iso("14-12-2026") == "2026-12-14"
    assert formati.ita_a_iso("3/12/2026") == "2026-12-03"
    with pytest.raises(ValueError):
        formati.ita_a_iso("31-02-2026")
    with pytest.raises(ValueError):
        formati.ita_a_iso("2026-12-14")


def test_data_estesa():
    assert formati.data_estesa("2026-12-10") == "10 dicembre 2026"
    assert formati.data_estesa(date(2026, 1, 1)) == "1 gennaio 2026"
    assert formati.data_estesa("2026-12-03", con_giorno=True) == "giovedì 3 dicembre 2026"
    with pytest.raises(ValueError):
        formati.data_estesa("null")


@pytest.mark.parametrize("valore", [None, "", "   ", "null", "NULL", "None", "none", "nessuna", "Nessuna", "n/a", "N/A"])
def test_normalizza_scadenza_vuota(valore):
    assert formati.normalizza_scadenza(valore) is None


def test_normalizza_scadenza_iso_e_grezza():
    assert formati.normalizza_scadenza(" 2026-12-14 ") == "2026-12-14"
    assert formati.normalizza_scadenza(date(2026, 12, 14)) == "2026-12-14"
    # non ISO: resta com'è, la giudica il validatore
    assert formati.normalizza_scadenza("venerdì 27") == "venerdì 27"
    assert formati.normalizza_scadenza("2026-02-31") == "2026-02-31"


def test_mostra_data_mai_eccezioni():
    assert formati.mostra_data("2026-12-14") == "14-12-2026"
    assert formati.mostra_data(date(2026, 12, 14)) == "14-12-2026"
    assert formati.mostra_data("2026-13-40") == "2026-13-40"
    assert formati.mostra_data("entro il 2026") == "entro il 2026"
    assert formati.mostra_data(None) == ""
    assert formati.mostra_data("") == ""


def test_leggi_iso_ed_e_iso():
    assert formati.leggi_iso("2026-12-18") == date(2026, 12, 18)
    assert formati.leggi_iso("20261218") is None
    assert formati.leggi_iso("null") is None
    assert formati.leggi_iso(None) is None
    assert formati.e_iso("2026-12-18")
    assert not formati.e_iso("18-12-2026")


def test_calendario_giorni():
    testo = formati.calendario_giorni(date(2026, 12, 3), giorni=10)
    assert "venerdì 4 dicembre 2026 = 2026-12-04" in testo
    assert "giovedì 3 dicembre 2026 = 2026-12-03" in testo
    assert "2026-11-26" in testo  # anche i 7 giorni prima
    assert "2026-12-12" in testo and "2026-12-13" not in testo


def test_normalizza_testo_e_parole():
    assert formati.normalizza_testo("È già fatto, Luca!") == "e gia fatto luca"
    assert formati.parole("L'hotel, per il team.") == ["l", "hotel", "per", "il", "team"]


def test_contiene_parola_intera():
    assert formati.contiene_parola("Marco, chiami tu?", "marco")
    assert formati.contiene_parola("ok, eh sì, bisogna", "eh si")
    assert not formati.contiene_parola("Marcolini arriva", "marco")
    assert not formati.contiene_parola("testo", "")


def test_somiglianza():
    assert formati.somiglianza("Prenotare l'hotel", "prenotare l hotel") == 1.0
    assert formati.somiglianza("hotel", "catalogo") < 0.5


def test_citazione_in_testo():
    testo = "Io prenoto l'hotel per il team entro il 2 dicembre. Ultima cosa."
    assert formati.citazione_in_testo("io prenoto l'hotel per il team", testo)
    assert formati.citazione_in_testo("Io prenoto l hotel per il tem", testo)  # piccolo errore tollerato
    assert not formati.citazione_in_testo("Giulia stampa il catalogo", testo)
    assert not formati.citazione_in_testo("", testo)


def test_vero():
    for v in ["sì", "si", "SI", "true", "1", "x", "yes", True]:
        assert formati.vero(v)
    for v in ["", "no", "0", None, False]:
        assert not formati.vero(v)


# ── citazioni: una sola regola per validatore e project manager ───────
def test_citazione_in_testo_solo_parole_intere():
    # "fatto" dentro "soddisfatto" non è la citazione (somiglianza 0,71 con la parola intera);
    # "risolto"/"irrisolto" invece supera 0,8: lo ferma il controllo di chiusura del project manager
    assert not formati.citazione_in_testo("fatto", "Il fornitore non è soddisfatto, i campioni no.")
    assert not formati.citazione_in_testo("ok", "Chiamo il trasportatore per i bookshop domani.")
    assert formati.citazione_in_testo("risolto", "Campioni: risolto.")


def test_citazione_in_testo_plurale_e_genere_diversi():
    # somiglianza >= 0,8 sul testo normalizzato anche con due parole su quattro diverse
    assert formati.citazione_in_testo("Chiamo il fornitore lunedì", "Sono Stefano. Chiamo i fornitori lunedì.")
    assert formati.citazione_in_testo("Le brochures sono pronti", "Allora: le brochure sono pronte.")
    assert formati.citazione_in_testo("Mandiamo gli invito domani", "Io mando gli inviti domani.")


def test_somiglianza_citazione_stessa_per_tutti():
    from agenti import validatore
    casi = [("Chiamo il fornitore lunedì", "Sono Stefano. Chiamo i fornitori lunedì."),
            ("fatto", "Il fornitore non è soddisfatto."),
            ("ordino mille penne colorate", "Io prenoto l'hotel per il team.")]
    for citazione, testo in casi:
        assert formati.citazione_in_testo(citazione, testo) == (validatore._trova(citazione, testo) >= 0.8)
