"""Test unitari sul parsing del codice scansionato — nessun accesso a DB
(per il flusso end-to-end vedi sql/colli_confermati.sql, da eseguire
manualmente prima di poter testare gli endpoint)."""
import pytest
from fastapi import HTTPException

from app.routers.cartonizzazioni import _parse_codice_collo


def test_parse_codice_collo_ordine_semplice():
    order_number, indice = _parse_codice_collo("ORD-0001-01")
    assert order_number == "ORD-0001"
    assert indice == 1


def test_parse_codice_collo_order_number_con_piu_trattini():
    # order_number reale ha la forma ORD-YYYYMMDD-NNNN: il codice del
    # barcode aggiunge un ulteriore "-NN" in coda, l'indice è sempre le
    # ultime 2 cifre
    order_number, indice = _parse_codice_collo("ORD-20260910-1234-02")
    assert order_number == "ORD-20260910-1234"
    assert indice == 2


def test_parse_codice_collo_spazi_bianchi_ignorati():
    order_number, indice = _parse_codice_collo("  ORD-0001-01  ")
    assert order_number == "ORD-0001"
    assert indice == 1


def test_parse_codice_collo_senza_indice_numerico_rifiutato():
    with pytest.raises(HTTPException) as exc:
        _parse_codice_collo("ORD-0001")
    assert exc.value.status_code == 422


def test_parse_codice_collo_indice_a_una_cifra_rifiutato():
    # il barcode stampa sempre l'indice su 2 cifre (i:02d) — un formato
    # diverso indica un codice non generato da noi
    with pytest.raises(HTTPException) as exc:
        _parse_codice_collo("ORD-0001-1")
    assert exc.value.status_code == 422


def test_parse_codice_collo_stringa_vuota_rifiutata():
    with pytest.raises(HTTPException) as exc:
        _parse_codice_collo("")
    assert exc.value.status_code == 422


# ---------------------------------------------------------------------------
# Quanti colli il reparto deve confermare: cartonizzazione, o i pacchi
# dichiarati a mano quando ce ne sono (vedi _n_colli_da_confermare).
# ---------------------------------------------------------------------------
from app.routers import cartonizzazioni


def _finta_spedizione(stato, colli_dichiarati, order_number="ORD-1"):
    return {"id": "x", "order_number": order_number, "ordini_aggregati": [],
            "stato": stato, "colli_dichiarati": colli_dichiarati}


def test_colli_da_confermare_senza_spedizione_sono_quelli_cartonizzati(monkeypatch):
    monkeypatch.setattr(cartonizzazioni.db, "fetch_ultima_spedizione_per_ordine", lambda o: None)
    assert cartonizzazioni._n_colli_da_confermare("ORD-1", 4) == 4


def test_colli_da_confermare_con_pacchi_dichiarati_contano_i_pacchi(monkeypatch):
    """CAVAL (22/11/2026): 4 colli cartonizzati più un quinto pacco con la
    merce rifatta di una consegna persa, che non è una riga d'ordine."""
    dichiarati = [{"peso_kg": 4.9, "ordini": ["ORD-1"]}] * 4 + [{"peso_kg": 2.5, "ordini": ["ORD-1"]}]
    monkeypatch.setattr(cartonizzazioni.db, "fetch_ultima_spedizione_per_ordine",
                        lambda o: _finta_spedizione("bozza", dichiarati))
    assert cartonizzazioni._n_colli_da_confermare("ORD-1", 4) == 5


def test_colli_da_confermare_spedizione_gia_confermata_non_cambia_il_conto(monkeypatch):
    """A spedizione confermata il gate ha già fatto il suo lavoro: si resta
    sulla cartonizzazione, così una ristampa non chiede conferme nuove."""
    dichiarati = [{"peso_kg": 10.0, "ordini": ["ORD-1"]}]
    monkeypatch.setattr(cartonizzazioni.db, "fetch_ultima_spedizione_per_ordine",
                        lambda o: _finta_spedizione("confermata", dichiarati))
    assert cartonizzazioni._n_colli_da_confermare("ORD-1", 3) == 3


def test_colli_da_confermare_consolidata_conta_solo_i_pacchi_del_proprio_ordine(monkeypatch):
    """Spedizione consolidata: 3 pacchi, di cui 1 del capofila, 1 misto e 1
    del secondo ordine. Il secondo ordine deve confermarne 2, non 3."""
    dichiarati = [
        {"peso_kg": 8.0, "ordini": ["ORD-1"]},
        {"peso_kg": 9.0, "ordini": ["ORD-1", "ORD-2"]},
        {"peso_kg": 4.0, "ordini": ["ORD-2"]},
    ]
    monkeypatch.setattr(cartonizzazioni.db, "fetch_ultima_spedizione_per_ordine",
                        lambda o: _finta_spedizione("bozza", dichiarati, order_number="ORD-1"))
    assert cartonizzazioni._n_colli_da_confermare("ORD-2", 1) == 2
    assert cartonizzazioni._n_colli_da_confermare("ORD-1", 1) == 2
