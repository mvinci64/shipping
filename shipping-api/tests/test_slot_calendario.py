"""Endpoint di stato del calendario: espone lo stato, mai il giudizio."""
import datetime

import pytest

from app.routers.slot import calendario_partenze

LUN = datetime.date(2027, 1, 11)
MAR = datetime.date(2027, 1, 12)


def _righe(monkeypatch, righe):
    monkeypatch.setattr("app.db.fetch_calendario_spedizione", lambda a, b: righe)


def test_calendario_vuoto_non_e_un_guasto(monkeypatch):
    """Zero righe e' lo stato NORMALE di oggi: `capacita_spedizione_giorno` e'
    deliberatamente vuota finche' il titolare non fa aprire il calendario.
    Va detto come fatto esplicito, non come lista vuota che chi legge
    interpreta come "nessun giorno libero" - sono due cose opposte."""
    _righe(monkeypatch, [])
    c = calendario_partenze(LUN, MAR)
    assert c.calendario_non_aperto is True
    assert c.giorni == []
    assert c.ultima_partenza_utile is None


def test_la_riserva_non_si_vede_da_chi_prenota(monkeypatch):
    """12 posti con 2 riservati fanno 10 prenotabili: la riserva serve ai
    rinvii (48% dei casi), non al last-minute, che non esiste."""
    _righe(monkeypatch, [{"giorno": LUN, "posti_totali": 12, "posti_riservati": 2,
                          "nota": None, "occupati": 9, "slot_occupati": list(range(1, 10))}])
    g = calendario_partenze(LUN, LUN).giorni[0]
    assert (g.posti_prenotabili, g.occupati) == (10, 9)
    assert g.pieno_per_prenotazione is False


def test_pieno_per_la_prenotazione_ma_non_per_un_rinvio(monkeypatch):
    """A 10 occupati su 12 posti il giorno e' chiuso per chi prenota e aperto
    per un rinvio. Qui si dice solo il primo: la valutazione del rinvio la fa
    la funzione SQL, e duplicarla qui ricostruirebbe la seconda verita' che
    la decisione del 22/12 toglie di mezzo."""
    _righe(monkeypatch, [{"giorno": LUN, "posti_totali": 12, "posti_riservati": 2,
                          "nota": None, "occupati": 10, "slot_occupati": list(range(1, 11))}])
    g = calendario_partenze(LUN, LUN).giorni[0]
    assert g.pieno_per_prenotazione is True
    assert g.posti_totali == 12          # i due di tolleranza restano visibili
    assert "rinvio" not in g.model_dump()  # nessun giudizio sul rinvio


def test_giorno_azzerato_resta_in_lista_con_la_sua_nota(monkeypatch):
    """Un giorno chiuso per ferie non sparisce: "chiuso perche' ferie" e
    "giorno che non esiste nel calendario" sono informazioni diverse."""
    _righe(monkeypatch, [{"giorno": LUN, "posti_totali": 0, "posti_riservati": 0,
                          "nota": "ferie 09-22/08", "occupati": 0, "slot_occupati": []}])
    c = calendario_partenze(LUN, LUN)
    assert c.giorni[0].nota == "ferie 09-22/08"
    assert c.calendario_non_aperto is False
    assert c.ultima_partenza_utile is None


def test_ultima_partenza_non_e_il_massimo_delle_righe(monkeypatch):
    """Nel 2027 le righe arrivano a fine dicembre ma gli ultimi giorni sono
    azzerati per la chiusura: `max(giorno)` darebbe una partenza su cui non
    si parte, sbagliando di una settimana."""
    _righe(monkeypatch, [
        {"giorno": LUN, "posti_totali": 12, "posti_riservati": 2, "nota": None,
         "occupati": 0, "slot_occupati": []},
        {"giorno": MAR, "posti_totali": 0, "posti_riservati": 0, "nota": "chiusura",
         "occupati": 0, "slot_occupati": []},
    ])
    assert calendario_partenze(LUN, MAR).ultima_partenza_utile == LUN


def test_periodo_rovesciato_e_un_422():
    with pytest.raises(Exception) as exc:
        calendario_partenze(MAR, LUN)
    assert "422" in str(exc.value) or "precedente" in str(exc.value)
