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


def _carico(monkeypatch, giorni, storico=None):
    monkeypatch.setattr("app.db.fetch_colli_per_giorno_partenza", lambda a, b: giorni)
    monkeypatch.setattr("app.db.fetch_colli_misti_per_cartonize", lambda o: [])
    monkeypatch.setattr("app.db.storico_colli_per_giorno",
                        lambda: storico or {"media": 7.2, "massimo": 27, "giorni_misurati": 38})


def test_colli_previsti_e_colli_usciti_restano_distinti(monkeypatch):
    """Previsione e fatto non si sommano e non si sostituiscono. I colli usciti
    sono quelli davvero imballati; i previsti escono da `cartonize_order`, che
    e' l'unico posto dove vive la capacita' dei colli. Mischiarli darebbe un
    numero piu' grande e meno vero."""
    from app.routers.slot import colli_per_giorno
    _carico(monkeypatch, [{
        "giorno": LUN, "colli_usciti": 27, "spedizioni_uscite": 13,
        "ordini_assegnati": [{"order_number": "ORD-X", "shipping_slot": 1,
                              "righe": [{"sku": "CHMS50", "qta": 24}]}],
    }])
    g = colli_per_giorno(LUN, LUN).giorni[0]
    assert (g.colli_usciti, g.spedizioni_uscite) == (27, 13)
    assert g.colli_previsti >= 1
    assert g.ordini == 1


def test_un_ordine_incompleto_si_nomina(monkeypatch):
    """SKU non censito e quantita' frazionaria: `cartonize_order` NON solleva -
    li riporta e restituisce gli scatoloni che sa fare. Quindi il totale del
    giorno e' piu' basso del vero, e senza nominare l'ordine si legge come una
    giornata leggera. La frazionaria e' la peggiore: 0,3 viene troncata a zero
    pezzi e sparisce senza che niente lo dica."""
    from app.routers.slot import colli_per_giorno
    _carico(monkeypatch, [{
        "giorno": LUN, "colli_usciti": 0, "spedizioni_uscite": 0,
        "ordini_assegnati": [
            {"order_number": "ORD-IGNOTO", "shipping_slot": 1,
             "righe": [{"sku": "SKU-CHE-NON-ESISTE", "qta": 10}]},
        ],
    }])
    g = colli_per_giorno(LUN, LUN).giorni[0]
    assert g.ordini_incompleti == ["ORD-IGNOTO"]
    assert g.colli_previsti == 0   # merce c'e', scatoloni calcolabili zero
    assert g.ordini == 1


def test_lo_storico_da_la_scala(monkeypatch):
    """"14 colli" non dice niente, "14 contro un massimo di 27" si'. Il massimo
    e' il 09/11/2026: 13 spedizioni e 27 colli, cioe' un giorno gia' sopra il
    tetto di 10+2, e quasi il quadruplo della media di 7,2."""
    from app.routers.slot import colli_per_giorno
    _carico(monkeypatch, [])
    r = colli_per_giorno(LUN, LUN)
    assert (r.storico_media, r.storico_massimo, r.storico_giorni_misurati) == (7.2, 27, 38)
    assert r.giorni == []


def test_la_quantita_frazionaria_rende_incompleto_senza_azzerare(monkeypatch):
    """Una riga da 0,3 viene troncata a zero pezzi: l'ordine ha merce e zero
    scatoloni calcolabili. Gli scatoloni delle altre righe si contano lo
    stesso - scartare l'ordine intero renderebbe il totale piu' sbagliato, non
    piu' prudente - ma l'ordine va nominato."""
    from app.routers.slot import colli_per_giorno
    _carico(monkeypatch, [{
        "giorno": LUN, "colli_usciti": 0, "spedizioni_uscite": 0,
        "ordini_assegnati": [{"order_number": "ORD-FRAZ", "shipping_slot": 1,
                              "righe": [{"sku": "CHMS50", "qta": 24},
                                        {"sku": "CHMS50", "qta": 0.3}]}],
    }])
    g = colli_per_giorno(LUN, LUN).giorni[0]
    assert g.ordini_incompleti == ["ORD-FRAZ"]
    assert g.colli_previsti >= 1   # i 24 pezzi contano comunque


def test_due_ordini_sulla_stessa_posizione_sono_un_collo_in_piu(monkeypatch):
    """Due ordini dello stesso cliente condividono la posizione (`riuso_cliente`
    della 068): per il tetto di dieci contano UNO, per chi imballa contano DUE.
    Se la vista dicesse un numero solo, una delle due letture sarebbe sbagliata
    - e la differenza fra i due e' precisamente cio' che distingue un giorno
    PIENO da un giorno PESANTE."""
    from app.routers.slot import colli_per_giorno
    _carico(monkeypatch, [{
        "giorno": LUN, "colli_usciti": 0, "spedizioni_uscite": 0,
        "ordini_assegnati": [
            {"order_number": "ORD-A", "shipping_slot": 1, "righe": [{"sku": "CHMS50", "qta": 24}]},
            {"order_number": "ORD-B", "shipping_slot": 1, "righe": [{"sku": "CHMS50", "qta": 24}]},
        ],
    }])
    g = colli_per_giorno(LUN, LUN).giorni[0]
    assert g.ordini == 2
    assert g.posizioni_occupate == 1
    assert g.colli_previsti == 2      # la merce di entrambi parte
