"""Test unitari sulla logica di selezione prodotto DHL — nessuna chiamata
reale, nessun accesso a DB (per la FSM completa vedi sql/spedizioni_fsm.sql,
da eseguire manualmente prima di poter testare gli endpoint end-to-end)."""
from app.routers.spedizioni import _scegli_prodotto


def _risposta_con_prodotti(*nomi_prezzi):
    return {
        "products": [
            {
                "productName": nome,
                "productCode": nome[:1],
                "totalPrice": [{"currencyType": "BILLC", "priceCurrency": "EUR", "price": prezzo}],
            }
            for nome, prezzo in nomi_prezzi
        ]
    }


def test_sceglie_express_domestic_anche_se_non_primo():
    risposta = _risposta_con_prodotti(
        ("MEDICAL EXPRESS", 133.89),
        ("EXPRESS DOMESTIC 12:00", 43.91),
        ("EXPRESS DOMESTIC", 25.87),
        ("EXPRESS EASY", 49.01),
    )
    product_code, prezzo = _scegli_prodotto(risposta)
    assert product_code == "E"
    assert prezzo == 25.87


def test_fallback_al_primo_prodotto_se_niente_express_domestic():
    risposta = _risposta_con_prodotti(("MEDICAL EXPRESS", 133.89))
    product_code, prezzo = _scegli_prodotto(risposta)
    assert product_code == "M"
    assert prezzo == 133.89


# ---------------------------------------------------------------------------
# Scelta del prodotto DHL: default EXPRESS DOMESTIC, oppure tassativa 12:00
# ---------------------------------------------------------------------------
import pytest
from fastapi import HTTPException

_RATES_CREMONA = {"products": [
    {"productCode": "C", "productName": "MEDICAL EXPRESS",
     "totalPrice": [{"currencyType": "BILLC", "price": 239.18}]},
    {"productCode": "1", "productName": "EXPRESS DOMESTIC 12:00",
     "totalPrice": [{"currencyType": "BILLC", "price": 86.23}]},
    {"productCode": "N", "productName": "EXPRESS DOMESTIC",
     "totalPrice": [{"currencyType": "BILLC", "price": 67.55}]},
]}


def test_scegli_prodotto_default_express_domestic_non_il_primo():
    """MEDICAL EXPRESS è il primo nella risposta e costa 239 €: prenderlo
    alla cieca significherebbe quadruplicare il costo."""
    assert _scegli_prodotto(_RATES_CREMONA) == ("N", 67.55)


def test_scegli_prodotto_tassativa_12_sospesa():
    """Fino al 09/12/2026 questo test asseriva che forzare "1" dava la
    tassativa a 86,23. Adesso quel prodotto è sospeso e la chiamata viene
    rifiutata con un messaggio che dice perché — non con un errore
    generico: chi la chiede deve leggere che su nove ne sono arrivate tre."""
    with pytest.raises(HTTPException) as exc:
        _scegli_prodotto(_RATES_CREMONA, "1")
    assert exc.value.status_code == 422
    assert "sospesa" in str(exc.value.detail)


def test_scegli_prodotto_non_disponibile_sulla_localita_solleva_422():
    """Un prodotto non servito su quella località va rifiutato qui con
    l'elenco dei validi, meglio che un 404 di DHL alla conferma.

    Il caso si provava con la tassativa "1"; da quando è sospesa viene
    rifiutata prima, quindi il controllo di disponibilità si prova con un
    altro servizio a orario."""
    solo_standard = {"products": [_RATES_CREMONA["products"][2]]}
    with pytest.raises(HTTPException) as exc:
        _scegli_prodotto(solo_standard, "O")
    assert exc.value.status_code == 422
    assert "N (EXPRESS DOMESTIC)" in exc.value.detail


# ---------------------------------------------------------------------------
# Regola del titolare (28/11/2026): contrassegno -> N, anticipato -> tassativa
# ---------------------------------------------------------------------------
from app.routers.spedizioni import _vieta_tassativa_con_contrassegno


def test_anticipato_non_prende_piu_la_tassativa_perche_sospesa():
    """Fino al 09/12/2026 questo test asseriva ("1", 86.23): il bonifico
    anticipato "si premiava" con la consegna entro mezzogiorno. Il titolare
    l'ha sospesa — tre tassative rispettate su nove — e adesso esce lo
    standard, che su Cremona costa anche 18,68 € in meno."""
    assert _scegli_prodotto(_RATES_CREMONA, None, tassativa=True) == ("N", 67.55)


def test_anticipato_torna_allo_standard_se_il_cap_non_serve_la_tassativa():
    """Este, Curtatone, Montagnana, Roncofreddo, Trieste: DHL non offre
    nessun servizio a orario. La tassativa è un premio, non un impegno
    col cliente: si torna a N senza errori."""
    senza_tassativa = {"products": [
        {"productCode": "C", "productName": "MEDICAL EXPRESS",
         "totalPrice": [{"currencyType": "BILLC", "price": 160.15}]},
        {"productCode": "N", "productName": "EXPRESS DOMESTIC",
         "totalPrice": [{"currencyType": "BILLC", "price": 38.35}]},
    ]}
    assert _scegli_prodotto(senza_tassativa, None, tassativa=True) == ("N", 38.35)


def test_contrassegno_resta_sullo_standard():
    assert _scegli_prodotto(_RATES_CREMONA, None, tassativa=False) == ("N", 67.55)


def test_tassativa_con_contrassegno_rifiutata_prima_di_chiamare_dhl():
    """DHL risponde 400/7008 su KB + prodotto 1 (Verde Pistacchio,
    28/11/2026): la bozza finiva 'fallita' dopo la chiamata."""
    with pytest.raises(HTTPException) as exc:
        _vieta_tassativa_con_contrassegno("1", 398.64)
    assert exc.value.status_code == 422
    assert "398.64" in exc.value.detail and "7008" in exc.value.detail


def test_tassativa_senza_contrassegno_passa():
    assert _vieta_tassativa_con_contrassegno("1", None) is None


def test_contrassegno_sullo_standard_passa():
    assert _vieta_tassativa_con_contrassegno("N", 398.64) is None


# ------------------------------------------------- stato 'annullata'

def test_annulla_senza_motivo_rifiutato():
    """Una spedizione annullata senza spiegazione, fra sei mesi, è
    indistinguibile da un dato sbagliato."""
    import pytest

    from app import db

    with pytest.raises(ValueError, match="senza motivo"):
        db.annulla_spedizione("00000000-0000-0000-0000-000000000000", motivo="   ")


def test_annullata_non_e_uno_stato_di_ritiro():
    """'annullata' non deve finire negli elenchi di cosa c'è da ritirare né
    nel tracking: è il motivo per cui lo stato esiste."""
    from app import db

    assert "annullata" not in db.STATI_ANNULLABILI   # non ci si rientra
    assert set(db.STATI_ANNULLABILI) == {"confermata", "fallita"}
