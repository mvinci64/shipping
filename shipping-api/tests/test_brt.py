"""Test sul client BRT e sul suo adapter — nessuna chiamata reale.

I corpi di risposta usati qui sono quelli VERI, catturati il 07/12/2026
dalla spedizione di prova creata e cancellata sul codice 0331009: è il
motivo per cui la prova si è fatta prima di scrivere il codice. Un test
scritto sulla risposta immaginata leggendo lo schema avrebbe confermato
l'immaginazione.
"""
import base64
import io

import pytest
from pypdf import PdfWriter

from app import brt
from app.corrieri import per_nome
from app.corrieri.adapter_brt import (
    CorriereBRT,
    _ordini_in_nota,
    _riferimento_alfanumerico,
)
from app.corrieri.base import CorriereError, Destinazione
from app.routers.spedizioni import RigaTracking


# --------------------------------------------------------------- aiuti

class RispostaFinta:
    def __init__(self, corpo, status_code=200):
        self._corpo = corpo
        self.status_code = status_code
        self.text = str(corpo)

    def json(self):
        return self._corpo


def _etichetta_pdf_base64(pagine: int = 1) -> str:
    """Un PDF vero ma minimo, come lo manda BRT: ANSI in Base64."""
    scrittore = PdfWriter()
    for _ in range(pagine):
        scrittore.add_blank_page(width=105 * 72 / 25.4, height=74 * 72 / 25.4)
    buffer = io.BytesIO()
    scrittore.write(buffer)
    return base64.b64encode(buffer.getvalue()).decode()


def _risposta_create(colli: int = 1) -> dict:
    return {
        "executionMessage": {
            "code": 0, "severity": "INFO", "codeDesc": "SHIPMENT DATA RECEIVED",
            "message": "BRT has received shipment information properly",
        },
        "arrivalTerminal": "031", "arrivalDepot": "033", "deliveryZone": "30",
        "departureDepot": 33, "serviceType": "C", "numberOfParcels": colli,
        "labels": {
            "label": [
                {
                    "dataLength": 4756,
                    "parcelID": f"03303301953000{1300 + i}",
                    "trackingByParcelID": f"0330330195300{10 + i}",
                    "parcelNumberGeoPost": f"0845110978889{i}",
                    "stream": _etichetta_pdf_base64(),
                }
                for i in range(colli)
            ]
        },
    }


DESTINAZIONE = Destinazione(
    nome="ENOTECA RE", indirizzo="Via Patrioti Martiri 21", cap="18035",
    citta="Dolceacqua", provincia="IM", paese="IT",
    email="prova@example.com", telefono="+390184000000",
)


@pytest.fixture(autouse=True)
def _credenziali(monkeypatch):
    monkeypatch.setenv("BRT_USER_ID", "0331009")
    monkeypatch.setenv("BRT_PASSWORD", "segreta")
    monkeypatch.setenv("BRT_SENDER_CUSTOMER_CODE", "0331009")
    monkeypatch.setenv("BRT_DEPARTURE_DEPOT", "033")
    monkeypatch.setenv("BRT_TARIFF_CODE_IT", "310")


# ------------------------------------------------- l'esito sta nel corpo

def test_errore_brt_arriva_in_http_200(monkeypatch):
    """La trappola principale di questa API: HTTP 200 con esito negativo.
    Un client che guarda solo lo status crede sempre che sia andata bene."""
    monkeypatch.setattr(brt.requests, "post", lambda *a, **k: RispostaFinta({
        "executionMessage": {"code": -68, "severity": "ERROR",
                             "codeDesc": "WRONG OR INCONSISTENT DATA",
                             "message": "isCODMandatory [must not be empty]"},
    }))
    with pytest.raises(brt.BRTAPIError) as exc:
        brt.crea_spedizione(
            riferimento_numerico=1, riferimento_alfanumerico="X",
            destinatario_nome="X", destinatario_contatto=None,
            destinatario_indirizzo="Via Prova 1", destinatario_cap="18035",
            destinatario_citta="Dolceacqua", destinatario_provincia="IM",
            destinatario_paese="IT", pesi_scatoloni_kg=[1.0],
        )
    assert exc.value.code == -68
    assert exc.value.status_code == 200


def test_iscodmandatory_sempre_presente(monkeypatch):
    """Omesso, la create risponde -68: misurato il 07/12/2026. Va mandato
    anche a '0', anche quando il contrassegno non c'è."""
    inviati = {}
    monkeypatch.setattr(brt.requests, "post",
                        lambda url, json, timeout: inviati.update(json) or RispostaFinta(_risposta_create()))
    brt.crea_spedizione(
        riferimento_numerico=1, riferimento_alfanumerico="X",
        destinatario_nome="X", destinatario_contatto=None,
        destinatario_indirizzo="Via Prova 1", destinatario_cap="18035",
        destinatario_citta="Dolceacqua", destinatario_provincia="IM",
        destinatario_paese="IT", pesi_scatoloni_kg=[1.0], contrassegno_eur=None,
    )
    assert inviati["createData"]["isCODMandatory"] == "0"
    assert "cashOnDelivery" not in inviati["createData"]


def test_contrassegno_valorizza_i_tre_campi(monkeypatch):
    inviati = {}
    monkeypatch.setattr(brt.requests, "post",
                        lambda url, json, timeout: inviati.update(json) or RispostaFinta(_risposta_create()))
    brt.crea_spedizione(
        riferimento_numerico=1, riferimento_alfanumerico="X",
        destinatario_nome="X", destinatario_contatto=None,
        destinatario_indirizzo="Via Prova 1", destinatario_cap="18035",
        destinatario_citta="Dolceacqua", destinatario_provincia="IM",
        destinatario_paese="IT", pesi_scatoloni_kg=[1.0], contrassegno_eur=1037.20,
    )
    dati = inviati["createData"]
    assert dati["isCODMandatory"] == "1"
    assert dati["cashOnDelivery"] == 1037.20
    assert dati["codCurrency"] == "EUR"


def test_peso_totale_a_un_decimale(monkeypatch):
    """weightKG è precision=5 scale=1: due decimali non passano."""
    inviati = {}
    monkeypatch.setattr(brt.requests, "post",
                        lambda url, json, timeout: inviati.update(json) or RispostaFinta(_risposta_create(2)))
    brt.crea_spedizione(
        riferimento_numerico=1, riferimento_alfanumerico="X",
        destinatario_nome="X", destinatario_contatto=None,
        destinatario_indirizzo="Via Prova 1", destinatario_cap="18035",
        destinatario_citta="Dolceacqua", destinatario_provincia="IM",
        destinatario_paese="IT", pesi_scatoloni_kg=[11.645, 11.645],
    )
    dati = inviati["createData"]
    assert dati["weightKG"] == 23.3
    assert dati["numberOfParcels"] == 2
    # `parcels` è nello schema Swagger ma il servizio reale la rifiuta con
    # -68 "Unrecognized field": si manda solo il peso totale.
    assert "parcels" not in dati


def test_servizio_sempre_standard(monkeypatch):
    """E e H costano fino al +30% e +50% e non anticipano la giornata di
    consegna, solo l'ora: detto da BRT il 07/12/2026."""
    inviati = {}
    monkeypatch.setattr(brt.requests, "post",
                        lambda url, json, timeout: inviati.update(json) or RispostaFinta(_risposta_create()))
    brt.crea_spedizione(
        riferimento_numerico=1, riferimento_alfanumerico="X",
        destinatario_nome="X", destinatario_contatto=None,
        destinatario_indirizzo="Via Prova 1", destinatario_cap="18035",
        destinatario_citta="Dolceacqua", destinatario_provincia="IM",
        destinatario_paese="IT", pesi_scatoloni_kg=[1.0],
    )
    assert inviati["createData"]["serviceType"] == ""


# --------------------------------------------------- indirizzo e limiti

def test_indirizzo_oltre_35_caratteri_si_ferma():
    """Non si tronca: un indirizzo tagliato è un pacco che gira a vuoto, e
    ci è già costato due tentativi falliti su GLI AMICI DEL GALLI."""
    with pytest.raises(brt.BRTAPIError) as exc:
        brt._indirizzo_valido("VIA GIUSEPPE GARIBALDI 24 SCALA DESTRA PIANO")
    assert "accorciato" in str(exc.value)


def test_indirizzo_con_a_capo_viene_normalizzato():
    """JOLLY ALIMENTARI ha gli a capo dentro shipping_address."""
    assert brt._indirizzo_valido("corte Bettin\n 9/A") == "corte Bettin 9/A"


def test_oltre_30_colli_si_ferma():
    with pytest.raises(brt.BRTAPIError) as exc:
        brt.crea_spedizione(
            riferimento_numerico=1, riferimento_alfanumerico="X",
            destinatario_nome="X", destinatario_contatto=None,
            destinatario_indirizzo="Via Prova 1", destinatario_cap="18035",
            destinatario_citta="Dolceacqua", destinatario_provincia="IM",
            destinatario_paese="IT", pesi_scatoloni_kg=[1.0] * 31,
        )
    assert "30 colli" in str(exc.value)


# -------------------------------------------------------- cancellazione

def test_delete_ritenta_su_153_e_poi_riesce(monkeypatch):
    """-153 non è un rifiuto: è "sto ancora registrando la spedizione".
    Trattarlo come errore significherebbe non riuscire mai a cancellare
    subito dopo aver creato — che è proprio quando serve."""
    monkeypatch.setattr(brt.time, "sleep", lambda _: None)
    esiti = iter([
        {"executionMessage": {"code": -153, "codeDesc": "SHIPMENT NOT DELETABLE",
                              "message": "Shipment is still in processing, retry"}},
        {"executionMessage": {"code": 0, "codeDesc": "SHIPMENT DELETED", "message": ""}},
    ])
    monkeypatch.setattr(brt.requests, "put", lambda *a, **k: RispostaFinta(next(esiti)))
    assert brt.cancella_spedizione(riferimento_numerico=999, riferimento_alfanumerico="X")


def test_delete_su_spedizione_inesistente_alza(monkeypatch):
    monkeypatch.setattr(brt.time, "sleep", lambda _: None)
    monkeypatch.setattr(brt.requests, "put", lambda *a, **k: RispostaFinta(
        {"executionMessage": {"code": -151, "codeDesc": "SHIPMENT NOT DELETABLE",
                              "message": "Shipment is not found with used references"}}))
    with pytest.raises(brt.BRTAPIError) as exc:
        brt.cancella_spedizione(riferimento_numerico=999, riferimento_alfanumerico="X")
    assert exc.value.code == -151


def test_delete_tollerante_ignora_il_non_trovato(monkeypatch):
    monkeypatch.setattr(brt.time, "sleep", lambda _: None)
    monkeypatch.setattr(brt.requests, "put", lambda *a, **k: RispostaFinta(
        {"executionMessage": {"code": -151, "codeDesc": "SHIPMENT NOT DELETABLE", "message": ""}}))
    assert brt.cancella_spedizione(
        riferimento_numerico=999, riferimento_alfanumerico="X", tollera_assente=True
    ) is None


# -------------------------------------------------------------- adapter

def test_adapter_registrato():
    assert per_nome("brt").nome == "brt"


def test_crea_senza_riferimento_numerico_si_ferma():
    """Senza il riferimento la spedizione nascerebbe non più cancellabile:
    meglio non crearla affatto."""
    with pytest.raises(CorriereError) as exc:
        CorriereBRT().crea(
            order_number="ORD-1", product_code="", dest=DESTINAZIONE,
            pesi_kg=[1.0], data_iso="2026-12-09", contrassegno_eur=None,
            riferimenti_colli=None,
        )
    assert "cancella" in str(exc.value)


def test_crea_restituisce_segnacolli_e_un_pdf_per_collo(monkeypatch):
    from pypdf import PdfReader

    monkeypatch.setattr(brt.requests, "post", lambda *a, **k: RispostaFinta(_risposta_create(3)))
    emissione = CorriereBRT().crea(
        order_number="ORD-20261019-8334", product_code="", dest=DESTINAZIONE,
        pesi_kg=[5.0, 6.0, 7.0], data_iso="2026-12-09", contrassegno_eur=None,
        riferimenti_colli=None, riferimento_numerico=42,
    )
    assert len(emissione.numeri_colli) == 3
    assert emissione.tracking_number == "033033019530010"
    assert len(PdfReader(io.BytesIO(emissione.etichetta_pdf)).pages) == 3
    # Nessun URL di tracciamento, e non e' una dimenticanza: la pagina BRT
    # vuole il **numero di spedizione** (14 cifre, quello della loro app) e
    # BRT non ce lo restituisce - ne' il parcelID ne' il trackingByParcelID
    # lo sono. Verificato il 17/12/2026 su SINE (ORD-20261209-9775): col
    # numero giusto la pagina apre la spedizione, col nostro segnacollo no.
    # Un link rotto e' peggio di nessun link: sembra che il tracciamento ci
    # sia. L'interfaccia mostra il segnacollo senza link.
    assert emissione.tracking_url == ""


def test_pickup_brt_non_prenota_nulla():
    """Non è un errore: BRT passa su giro fisso e l'API non espone
    nessuna prenotazione del ritiro."""
    assert CorriereBRT().pickup([{"shipment_tracking_number": "x"}], "2026-12-09") is None


def test_dhl_non_si_cancella():
    """Con DHL l'emissione dell'AWB è già irreversibile: la differenza fra
    i due corrieri deve essere visibile, non silenziosa."""
    with pytest.raises(CorriereError):
        per_nome("dhl").cancella(riferimento_numerico=1, order_number="ORD-1")


def test_riferimento_alfanumerico_tiene_la_coda():
    """15 caratteri. Tagliando da sinistra, due import dello stesso giorno
    diventerebbero la stessa stringa sull'etichetta."""
    assert _riferimento_alfanumerico("ORD-20261019-8334") == "20261019-8334"
    assert (_riferimento_alfanumerico("IMPORT-DMLAB-20261117-01")
            != _riferimento_alfanumerico("IMPORT-DMLAB-20261117-02"))
    assert len(_riferimento_alfanumerico("IMPORT-DMLAB-20261117-01")) == 15


def test_spedizione_consolidata_mette_gli_ordini_in_nota():
    """BRT non ha un riferimento per collo: su una consolidata le note
    sono l'unico posto dove i riferimenti sopravvivono."""
    assert _ordini_in_nota([["ORD-A"], ["ORD-B"]], "ORD-A") == "ORD-A ORD-B"
    # Ordine singolo: la nota sarebbe ridondante col riferimento mittente.
    assert _ordini_in_nota([["ORD-A"], ["ORD-A"]], "ORD-A") == ""


# -------------------------------------------------- foglio A4 da otto

def _etichette(n: int) -> bytes:
    """Pagine della misura vera che manda BRT: 105 x 74 mm."""
    from app.labels_brt import MM
    scrittore = PdfWriter()
    for _ in range(n):
        scrittore.add_blank_page(width=105 * MM, height=74 * MM)
    buffer = io.BytesIO()
    scrittore.write(buffer)
    return buffer.getvalue()


def test_foglio_a4_otto_caselle_per_pagina():
    from pypdf import PdfReader

    from app import labels_brt

    foglio = PdfReader(io.BytesIO(labels_brt.foglio_a4(_etichette(9))))
    assert len(foglio.pages) == 2          # 8 + 1
    larghezza = float(foglio.pages[0].mediabox.width) / labels_brt.MM
    altezza = float(foglio.pages[0].mediabox.height) / labels_brt.MM
    assert round(larghezza) == 210 and round(altezza) == 297


def test_le_caselle_seguono_la_fustellatura_misurata():
    """Il passo NON è 105x74 (la misura della pagina PDF) ma 99,65 x 68,1,
    e il foglio ha un margine alto di 12,15 mm. Impaginare a 105x74
    dall'angolo è l'errore che ha costretto il reparto alla GUI."""
    from app import labels_brt

    x0, y0 = labels_brt.origine_casella_mm(0)
    x1, _ = labels_brt.origine_casella_mm(1)      # stessa riga, colonna 2
    _, y2 = labels_brt.origine_casella_mm(2)      # riga 2, colonna 1

    assert round(x1 - x0, 2) == round(labels_brt.PASSO_COLONNA_MM, 2)
    assert 67.5 < y2 - y0 < 68.5
    assert y0 > 9.0          # il foglio ha un margine: non si parte da zero
    assert x0 > 5.0


def test_foglio_a4_riprende_un_foglio_gia_usato():
    """Tre caselle già staccate: le prime tre restano vuote e le etichette
    partono dalla quarta, così l'adesivo avanzato non si butta."""
    from pypdf import PdfReader

    from app import labels_brt

    foglio = PdfReader(io.BytesIO(labels_brt.foglio_a4(_etichette(5), prima_casella=3)))
    assert len(foglio.pages) == 1          # 3 vuote + 5 etichette = 8


def test_nota_mette_prima_le_istruzioni_di_consegna():
    """70 caratteri: se non ci stanno entrambe, a cedere sono i
    riferimenti degli ordini — quelli si ritrovano dal riferimento
    mittente, una portineria no."""
    from app.corrieri.adapter_brt import _nota

    assert _nota("Portineria", None, "ORD-A") == "Portineria"
    assert _nota("Portineria", [["ORD-A"], ["ORD-B"]], "ORD-A") == "Portineria · ORD-A ORD-B"
    lunga = _nota("Citofonare al custode, cortile interno a destra", 
                  [["ORD-20261019-8334"], ["ORD-20261019-8335"]], "ORD-20261019-8334")
    assert len(lunga) <= 70
    assert lunga.startswith("Citofonare")


# -------------------------------------------------------------- tracking

def test_tracking_prima_della_conferma_e_un_404_non_un_guasto(monkeypatch):
    """-57 sul tracking non vuol dire "parametro sbagliato": vuol dire che
    la filiale non ha ancora confermato, e quindi per BRT la spedizione non
    esiste. Va mostrato come "non ancora disponibile", non come errore."""
    monkeypatch.setattr(brt.requests, "get", lambda *a, **k: RispostaFinta(
        {"ttParcelIdResponse": {"executionMessage": {"code": -57, "codeDesc": "MISSING PARAM",
                                                     "message": ""}}}))
    with pytest.raises(CorriereError) as exc:
        CorriereBRT().traccia("033110019530002151")
    assert exc.value.status_code == 404
    assert "non ancora confermata" in str(exc.value)


def test_tracking_traduce_i_campi_brt(monkeypatch):
    monkeypatch.setattr(brt.requests, "get", lambda *a, **k: RispostaFinta({
        "ttParcelIdResponse": {
            "executionMessage": {"code": 0, "codeDesc": "OK", "message": ""},
            "bolla": {
                "dati_spedizione": {"descrizione_stato_sped_parte1": "CONSEGNATA",
                                    "descrizione_stato_sped_parte2": "AL DESTINATARIO"},
                "dati_consegna": {"data_teorica_consegna": "09/12/2026",
                                  "ora_teorica_consegna_a": "18:00",
                                  "data_consegna_merce": "09/12/2026",
                                  "ora_consegna_merce": "11:42"},
                "merce": {"colli": 1, "peso_kg": 3.4},
                "eventi": {"evento": [
                    {"data": "07/12/2026", "ora": "18:30", "descrizione": "PARTITA DA", "filiale": "AVOLA"},
                    {"data": "09/12/2026", "ora": "11:42", "descrizione": "CONSEGNATA", "filiale": "BERGAMO"},
                ]},
            },
        }
    }))
    t = CorriereBRT().traccia("033110019530002151")
    assert t.stato == "CONSEGNATA AL DESTINATARIO"
    assert t.consegna_stimata == "2026-12-09T18:00"
    assert t.data_evento == "2026-12-09T11:42"
    assert t.peso_rilevato_kg == 3.4 and t.pezzi_rilevati == 1
    assert len(t.eventi) == 2
    assert t.eventi[0].data == "2026-12-07T18:30"
    assert "AVOLA" in t.eventi[0].descrizione


def test_tracking_con_un_solo_evento(monkeypatch):
    """BRT annida le liste di un elemento come oggetto, non come lista:
    stessa trappola delle etichette."""
    monkeypatch.setattr(brt.requests, "get", lambda *a, **k: RispostaFinta({
        "ttParcelIdResponse": {
            "executionMessage": {"code": 0, "codeDesc": "OK", "message": ""},
            "bolla": {"eventi": {"evento": {"data": "07/12/2026", "ora": "18:30",
                                            "descrizione": "PARTITA", "filiale": ""}}},
        }
    }))
    t = CorriereBRT().traccia("x")
    assert len(t.eventi) == 1 and t.eventi[0].descrizione == "PARTITA"


# ------------------------------- scelta del corriere per spedizione

def test_corriere_sconosciuto_rifiutato():
    with pytest.raises(ValueError, match="non riconosciuto"):
        per_nome("bartolini")


def test_solo_brt_chiede_un_riferimento_nostro():
    """DHL assegna l'AWB e non ha bisogno di niente da noi; BRT sì, ed è
    l'unica chiave con cui la spedizione si cancella. Lo dichiara
    l'adapter, così il router non ha casi speciali per nome."""
    assert per_nome("brt").richiede_riferimento is True
    assert per_nome("dhl").richiede_riferimento is False


def test_bozza_brt_rifiuta_il_product_code():
    """I prodotti sono un concetto DHL: su BRT il servizio è sempre lo
    standard, e chi passa un prodotto sta ragionando col corriere
    sbagliato."""
    from fastapi import HTTPException

    from app.routers import spedizioni as R

    with pytest.raises(HTTPException) as exc:
        R.crea_bozza_spedizione(order_number="X", product_code="N", corriere="brt")
    assert exc.value.status_code == 422
    assert "prodotti selezionabili" in str(exc.value.detail)


def test_tracking_brt_usa_il_parcelid_non_il_numero_spedizione():
    """BRT numera il COLLO: `GET /tracking/parcelID/{id}` vuole il
    segnacollo a 18 cifre, quello stampato sull'etichetta, mentre
    shipment_tracking_number contiene il trackingByParcelID a 15 — un
    altro codice. Interrogarlo col numero sbagliato non dà un errore
    chiaro, dà "non trovata"."""
    spedizione = {
        "shipment_tracking_number": "033030019530003",          # 15 cifre
        "numeri_colli": ["033030019530003305", "033030019530004303"],
    }
    assert per_nome("brt").identificativo_tracking(spedizione) == "033030019530003305"
    # DHL traccia l'AWB e non ha numeri per collo
    assert per_nome("dhl").identificativo_tracking(
        {"shipment_tracking_number": "6972083941"}) == "6972083941"


def test_tracking_brt_senza_segnacolli_ricade_sul_numero_spedizione():
    """Le spedizioni BRT create prima che salvassimo i segnacolli non
    hanno numeri_colli: meglio provare col numero che abbiamo che non
    provare affatto."""
    assert per_nome("brt").identificativo_tracking(
        {"shipment_tracking_number": "033110019530002", "numeri_colli": []}
    ) == "033110019530002"


def test_riga_tracking_porta_i_segnacolli_in_pagina():
    """Il numero che l'interfaccia mostrava per BRT era inutilizzabile: il
    `trackingByParcelID` a 15 cifre e' il segnacollo troncato delle ultime 3
    (033030019530003 per il collo 033030019530003305), non e' stampato su
    nessuna etichetta e la pagina pubblica BRT non lo accetta. I segnacolli
    c'erano gia' nel database e si fermavano nel router: `identificativo_tracking`
    li usava per interrogare il corriere ma `RigaTracking` non li esponeva,
    quindi non entravano nell'OpenAPI e la pagina non poteva mostrarli.
    Caso reale SINE, ORD-20261209-9775 (17/12/2026)."""
    riga = RigaTracking(
        order_number="ORD-20261209-9775", cliente="SINE DI GIUNTA FRANCESCA",
        data_consegna="2026-12-16", stato="ritirata", corriere="brt",
        shipment_tracking_number="033030019530003",
        numeri_colli=["033030019530003305", "033030019530004303"],
        dispatch_confirmation_number=None, tracking_url="",
        stato_corriere=None, consegna_stimata=None, eventi=[], errore=None,
    )
    assert riga.numeri_colli == ["033030019530003305", "033030019530004303"]
    # il segnacollo mostrato contiene il numero troncato, non viceversa
    assert riga.numeri_colli[0].startswith(riga.shipment_tracking_number)


def test_riga_tracking_dhl_resta_senza_segnacolli():
    """DHL numera la SPEDIZIONE, non il collo: `numeri_colli` resta vuoto e
    l'interfaccia deve continuare a mostrare l'AWB. Senza questo, il campo
    nuovo svuoterebbe la colonna per il corriere principale."""
    riga = RigaTracking(
        order_number="ORD-20261119-1234", cliente="UN CLIENTE",
        data_consegna="2026-12-16", stato="ritirata", corriere="dhl",
        shipment_tracking_number="6972083941",
        dispatch_confirmation_number="PRG123", tracking_url="https://www.dhl.com/track",
        stato_corriere="Delivered", consegna_stimata=None, eventi=[], errore=None,
    )
    assert riga.numeri_colli == []


def test_riga_tracking_senza_ordine_nel_portal():
    """Una spedizione il cui ordine non viene dal Portal deve comparire lo
    stesso nella lista: con l'inner join su `orders`/`customers` SHOPIFY-1016
    - partita con BRT il 09/12/2026 - non compariva affatto, e una spedizione
    che non si vede e' peggio di una che si vede col numero sbagliato: sul
    numero sbagliato qualcuno inciampa, su quella che manca no. Il cliente
    resta None perche' `spedizioni` non porta snapshot del destinatario: si
    dice che non c'e', non si inventa."""
    riga = RigaTracking(
        order_number="SHOPIFY-1016", cliente=None, data_consegna="2026-12-09",
        stato="ritirata", corriere="brt",
        shipment_tracking_number="033110019530002",
        numeri_colli=["033110019530002151"],
        dispatch_confirmation_number=None, tracking_url="",
        stato_corriere=None, consegna_stimata=None, eventi=[], errore=None,
    )
    assert riga.cliente is None
    assert riga.order_number == "SHOPIFY-1016"
