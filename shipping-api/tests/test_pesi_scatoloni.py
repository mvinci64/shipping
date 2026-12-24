"""Regressione (18/09/2026): _pesi_scatoloni_kg chiamava cartonize_order()
direttamente, ignorando i colli misti manuali dell'ordine — per
ORD-20260505-4944 (VP01/VP02/VP04/VP05/VP06, senza PEZZI_PER_COLLO
proprio) questo sottostimava peso e numero di scatoloni della spedizione
DHL reale (i pezzi finivano in non_censiti e sparivano dal calcolo).
_pesi_scatoloni_kg deve sempre passare da _cartonize_ordine_reale."""
from app.cartonize import CARTA_RIEMPIMENTO_G, TARA_COLLO_G, TARA_SCATOLONE_G
from app.routers import cartonizzazioni, spedizioni


def test_pesi_scatoloni_kg_include_i_colli_misti_manuali(monkeypatch):
    colli_misti = [
        {"formato": "WP40", "componenti": [{"sku": "VP01", "pezzi": 50}, {"sku": "VP06", "pezzi": 50}]},
    ]
    monkeypatch.setattr(cartonizzazioni.db, "fetch_colli_misti_per_cartonize", lambda order_number: colli_misti)

    ordine = {"righe": [{"sku": "VP01", "qta": 50}, {"sku": "VP06", "qta": 50}]}
    pesi = spedizioni._pesi_scatoloni_kg("ORD-TEST", ordine)

    # senza il fix: cartonize_order() diretta segnala VP01/VP06 come non
    # censiti e restituisce 0 scatoloni (422 "ordine senza prodotti censiti").
    # il collo misto (100 paste + tara del WP40) piu' la tara dello scatolone e
    # la carta da riempimento. In termini delle costanti e non del totale: la
    # tara del collo e' stata corretta il 24/12/2026 e un numero fisso qui
    # avrebbe fatto fallire il test invece di seguirla.
    atteso = (100 * (20 + 6) + TARA_COLLO_G["WP40"] + TARA_SCATOLONE_G + CARTA_RIEMPIMENTO_G) / 1000
    assert pesi == [round(atteso, 3)]
