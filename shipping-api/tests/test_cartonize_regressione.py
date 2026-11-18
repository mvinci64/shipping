"""Non-regressione: l'output di app.cartonize deve combaciare con il prototipo
su prototype/ordini_esempio.csv (stesso identico algoritmo, portato)."""
import csv
from collections import defaultdict
from pathlib import Path

from app.cartonize import cartonize_order

CSV_ESEMPIO = Path(__file__).parents[2] / "prototype" / "ordini_esempio.csv"


def _ordini_da_csv():
    orders = defaultdict(list)
    with open(CSV_ESEMPIO, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            orders[row["order_number"]].append(row)
    return orders


def test_cartonizzazione_su_ordini_esempio():
    orders = _ordini_da_csv()
    assert orders, "ordini_esempio.csv non trovato o vuoto"
    for order_number, rows in orders.items():
        result = cartonize_order(rows)
        assert result["n_scatoloni"] >= 1
        assert result["peso_totale_kg"] > 0
        for scatolone in result["scatoloni"]:
            assert scatolone["posti_usati"] <= 6


def test_mtost080_come_msal080_capacita_fitta():
    """MTOST080 (mandorla tostata 80 g), censito il 12/11/2026 "esattamente
    come MSAL080": 36 pezzi pieni un WP50, non 24 come il forfait degli
    altri prodotti da 80 g. La riga in viscotta.prodotto_confezione dice
    24/12 perché là MSAL080 è rimasto al forfait: la fonte per la
    cartonizzazione è questo modulo."""
    from app.cartonize import cartonize_order

    msal = cartonize_order([{"sku": "MSAL080", "qta": 36}])
    mtost = cartonize_order([{"sku": "MTOST080", "qta": 36}])
    assert mtost["n_scatoloni"] == msal["n_scatoloni"] == 1
    assert mtost["peso_totale_kg"] == msal["peso_totale_kg"]
    collo = mtost["scatoloni"][0]["contenuto"][0]
    assert (collo["formato"], collo["pezzi"]) == ("WP50", 36)
    assert mtost["non_censiti"] == []


def test_mcioc20_nobili_egoisti_un_solo_wp50():
    """MCIOC20, censito il 17/11/2026 sul primo ordine reale (NOBILI EGOISTI
    ORD-20261112-9744, uscita 25/11): 250 pezzi vanno in UN SOLO WP50 —
    dato dall'utente. Lo SKU non era in anagrafica e la cartonizzazione di
    quell'ordine si bloccava tra i 'non censiti'."""
    from app.cartonize import cartonize_order

    res = cartonize_order([{"sku": "MCIOC20", "qta": 250}])
    assert res["non_censiti"] == []
    assert res["n_scatoloni"] == 1
    contenuto = res["scatoloni"][0]["contenuto"]
    assert len(contenuto) == 1
    assert (contenuto[0]["formato"], contenuto[0]["pezzi"]) == ("WP50", 250)
    # un WP50 occupa 2 posti su 6: restano 4 posti liberi nello scatolone
    assert res["scatoloni"][0]["posti_usati"] == 2


def test_mgus500_occupa_quattro_posti_e_resta_quasi_solo():
    """MGUS500 (mandorle CON guscio, 500 g): un WP50 da 24 pezzi pesa 12,3 kg
    e ingombra più di un WP50 normale, quindi vale 4 posti e non 2 — regola
    data dall'utente il 18/11/2026 ("MGUS500 occupa tantissimo spazio e peso",
    "deve stare da solo con un pacco WP50 o WP40"). A 2 posti OINOKOE
    (ORD-20260613-1046) usciva in 3 scatoloni invece dei 4 reali, con tutto
    lo sfuso schiacciato nell'unico posto libero dell'ultimo."""
    from app.cartonize import POSTI_PER_SKU, _posti, cartonize_order

    assert POSTI_PER_SKU["MGUS500"] == {"WP50": 4, "WP40": 2}
    assert _posti("WP50", "MGUS500") == 4
    assert _posti("WP50", "CHMS50") == 2, "gli altri SKU non sono toccati"

    # Lo scatolone del MGUS500 accetta UN solo altro collo: 4+2 con un WP50,
    # 4+1 con un WP40, e in nessuno dei due casi ne entra un terzo.
    res = cartonize_order([{"sku": "MGUS500", "qta": 24}, {"sku": "TCAP075", "qta": 12}])
    assert res["n_scatoloni"] == 1
    primo = res["scatoloni"][0]
    assert primo["posti_usati"] == 6
    assert [c["sku"] for c in primo["contenuto"]] == ["MGUS500", "TCAP075"]

    # Un WP50 in più non ci sta: serve un secondo scatolone.
    res2 = cartonize_order([{"sku": "MGUS500", "qta": 24}, {"sku": "TCAP075", "qta": 24}])
    assert res2["n_scatoloni"] == 2
