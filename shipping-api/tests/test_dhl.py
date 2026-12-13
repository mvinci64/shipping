"""Test unitari sul client DHL e sul parsing indirizzo — nessuna chiamata
reale a MyDHL API (nessuna credenziale/rete richiesta)."""
import pytest
from fastapi import HTTPException

from app import dhl
from app.routers.spedizioni import _estrai_cap, _iso2


def test_estrai_cap_da_indirizzo():
    assert _estrai_cap("Via Patrioti Martiri 21, 18035") == "18035"


def test_estrai_cap_mancante_solleva_422():
    with pytest.raises(HTTPException) as exc_info:
        _estrai_cap("Via senza CAP")
    assert exc_info.value.status_code == 422


def test_iso2_italia():
    assert _iso2("Italia") == "IT"


def test_iso2_sconosciuto_solleva_422():
    with pytest.raises(HTTPException) as exc_info:
        _iso2("Ruritania")
    assert exc_info.value.status_code == 422


def test_valida_spedizione_senza_credenziali_solleva_config_error(monkeypatch):
    monkeypatch.delenv("DHL_ACCOUNT_NUMBER", raising=False)
    monkeypatch.delenv("DHL_API_USERNAME", raising=False)
    monkeypatch.delenv("DHL_API_PASSWORD", raising=False)
    with pytest.raises(dhl.DHLConfigError):
        dhl.valida_spedizione(
            destinatario_cap="18035",
            destinatario_citta="Dolceacqua",
            destinatario_provincia="IM",
            destinatario_paese="IT",
            pesi_scatoloni_kg=[3.2],
            data_spedizione_iso="2026-08-31",
        )


def test_package_solo_peso_senza_dimensioni_censite(monkeypatch):
    monkeypatch.delenv("DHL_SCATOLONE_LUNGHEZZA_CM", raising=False)
    monkeypatch.setattr(dhl, "SCATOLONE_DIM_CM", {"lunghezza": None, "larghezza": None, "altezza": None})
    package = dhl._package(3.2)
    assert package == {"weight": 3.2}


def _kwargs_crea_spedizione(**override):
    kwargs = dict(
        order_number="TEST-001",
        product_code="N",
        destinatario_nome="Cliente Prova",
        destinatario_email="prova@example.com",
        destinatario_telefono="0000000000",
        destinatario_indirizzo="Via Prova 1",
        destinatario_cap="18035",
        destinatario_citta="Dolceacqua",
        destinatario_provincia="IM",
        destinatario_paese="IT",
        pesi_scatoloni_kg=[3.2],
        data_spedizione_iso="2026-09-02",
    )
    kwargs.update(override)
    return kwargs


def test_crea_spedizione_senza_credenziali_solleva_config_error(monkeypatch):
    monkeypatch.delenv("DHL_ACCOUNT_NUMBER", raising=False)
    monkeypatch.delenv("DHL_API_USERNAME", raising=False)
    monkeypatch.delenv("DHL_API_PASSWORD", raising=False)
    with pytest.raises(dhl.DHLConfigError):
        dhl.crea_spedizione(**_kwargs_crea_spedizione())


def test_crea_spedizione_senza_contatto_mittente_solleva_config_error(monkeypatch):
    monkeypatch.setenv("DHL_ACCOUNT_NUMBER", "127990547")
    monkeypatch.setenv("DHL_API_USERNAME", "user")
    monkeypatch.setenv("DHL_API_PASSWORD", "pass")
    monkeypatch.setattr(dhl, "ORIGIN_COMPANY_NAME", "")
    with pytest.raises(dhl.DHLConfigError):
        dhl.crea_spedizione(**_kwargs_crea_spedizione())


def _kwargs_richiedi_pickup(**override):
    kwargs = dict(
        shipment_tracking_number="7228978945",
        product_code="N",
        pesi_scatoloni_kg=[3.2],
        data_pickup_iso="2026-09-02",
    )
    kwargs.update(override)
    return kwargs


def test_richiedi_pickup_senza_credenziali_solleva_config_error(monkeypatch):
    monkeypatch.delenv("DHL_ACCOUNT_NUMBER", raising=False)
    monkeypatch.delenv("DHL_API_USERNAME", raising=False)
    monkeypatch.delenv("DHL_API_PASSWORD", raising=False)
    with pytest.raises(dhl.DHLConfigError):
        dhl.richiedi_pickup(**_kwargs_richiedi_pickup())


def test_richiedi_pickup_senza_contatto_mittente_solleva_config_error(monkeypatch):
    monkeypatch.setenv("DHL_ACCOUNT_NUMBER", "127990547")
    monkeypatch.setenv("DHL_API_USERNAME", "user")
    monkeypatch.setenv("DHL_API_PASSWORD", "pass")
    monkeypatch.setattr(dhl, "ORIGIN_COMPANY_NAME", "")
    with pytest.raises(dhl.DHLConfigError):
        dhl.richiedi_pickup(**_kwargs_richiedi_pickup())


def test_richiedi_pickup_multiplo_un_solo_shipmentdetails_per_spedizione(monkeypatch):
    monkeypatch.setenv("DHL_ACCOUNT_NUMBER", "127990547")
    monkeypatch.setenv("DHL_API_USERNAME", "user")
    monkeypatch.setenv("DHL_API_PASSWORD", "pass")

    payload_inviato = {}

    class RispostaFinta:
        status_code = 200

        def json(self):
            return {"dispatchConfirmationNumbers": ["PRG260914012345"]}

    def post_finto(url, json, auth, timeout):
        payload_inviato.update(json)
        return RispostaFinta()

    monkeypatch.setattr(dhl.requests, "post", post_finto)

    risposta = dhl.richiedi_pickup_multiplo(
        spedizioni=[
            {"shipment_tracking_number": "1111111111", "product_code": "N", "pesi_scatoloni_kg": [3.2]},
            {"shipment_tracking_number": "2222222222", "product_code": "N", "pesi_scatoloni_kg": [1.5, 2.0]},
        ],
        data_pickup_iso="2026-09-15",
    )

    assert risposta["dispatchConfirmationNumbers"] == ["PRG260914012345"]
    assert [d["shipmentTrackingNumber"] for d in payload_inviato["shipmentDetails"]] == ["1111111111", "2222222222"]
    assert len(payload_inviato["shipmentDetails"][1]["packages"]) == 2


def test_richiedi_pickup_singolo_e_multiplo_con_una_spedizione_producono_stesso_payload(monkeypatch):
    monkeypatch.setenv("DHL_ACCOUNT_NUMBER", "127990547")
    monkeypatch.setenv("DHL_API_USERNAME", "user")
    monkeypatch.setenv("DHL_API_PASSWORD", "pass")

    payloads = []

    class RispostaFinta:
        status_code = 200

        def json(self):
            return {"dispatchConfirmationNumbers": ["PRG260914012345"]}

    def post_finto(url, json, auth, timeout):
        payloads.append(json)
        return RispostaFinta()

    monkeypatch.setattr(dhl.requests, "post", post_finto)

    kwargs = _kwargs_richiedi_pickup()
    dhl.richiedi_pickup(**kwargs)
    dhl.richiedi_pickup_multiplo(
        spedizioni=[{
            "shipment_tracking_number": kwargs["shipment_tracking_number"],
            "product_code": kwargs["product_code"],
            "pesi_scatoloni_kg": kwargs["pesi_scatoloni_kg"],
        }],
        data_pickup_iso=kwargs["data_pickup_iso"],
    )

    assert payloads[0] == payloads[1]


def test_crea_spedizione_contrassegno_metodo_invalido_solleva_config_error(monkeypatch):
    monkeypatch.setenv("DHL_ACCOUNT_NUMBER", "127990547")
    monkeypatch.setenv("DHL_API_USERNAME", "user")
    monkeypatch.setenv("DHL_API_PASSWORD", "pass")
    with pytest.raises(dhl.DHLConfigError):
        dhl.crea_spedizione(**_kwargs_crea_spedizione(contrassegno_eur=260.04, contrassegno_metodo="Z"))


def test_crea_spedizione_contrassegno_aggiunge_value_added_services(monkeypatch):
    monkeypatch.setenv("DHL_ACCOUNT_NUMBER", "127990547")
    monkeypatch.setenv("DHL_API_USERNAME", "user")
    monkeypatch.setenv("DHL_API_PASSWORD", "pass")

    payload_inviato = {}

    class RispostaFinta:
        status_code = 200

        def json(self):
            return {"shipmentTrackingNumber": "0000000000", "documents": []}

    def post_finto(url, json, auth, timeout):
        payload_inviato.update(json)
        return RispostaFinta()

    monkeypatch.setattr(dhl.requests, "post", post_finto)

    dhl.crea_spedizione(**_kwargs_crea_spedizione(contrassegno_eur=260.04, contrassegno_metodo="Q"))

    assert payload_inviato["valueAddedServices"] == [
        {"serviceCode": "KB", "value": 260.04, "currency": "EUR", "method": "QQQ"}
    ]


def test_crea_spedizione_senza_contrassegno_non_aggiunge_value_added_services(monkeypatch):
    monkeypatch.setenv("DHL_ACCOUNT_NUMBER", "127990547")
    monkeypatch.setenv("DHL_API_USERNAME", "user")
    monkeypatch.setenv("DHL_API_PASSWORD", "pass")

    payload_inviato = {}

    class RispostaFinta:
        status_code = 200

        def json(self):
            return {"shipmentTrackingNumber": "0000000000", "documents": []}

    def post_finto(url, json, auth, timeout):
        payload_inviato.update(json)
        return RispostaFinta()

    monkeypatch.setattr(dhl.requests, "post", post_finto)

    dhl.crea_spedizione(**_kwargs_crea_spedizione())

    assert "valueAddedServices" not in payload_inviato


def test_cancella_pickup_senza_credenziali_solleva_config_error(monkeypatch):
    monkeypatch.delenv("DHL_ACCOUNT_NUMBER", raising=False)
    monkeypatch.delenv("DHL_API_USERNAME", raising=False)
    monkeypatch.delenv("DHL_API_PASSWORD", raising=False)
    with pytest.raises(dhl.DHLConfigError):
        dhl.cancella_pickup(
            dispatch_confirmation_number="PRG260907035858", requestor_name="Prova", reason="Test",
        )


def test_cancella_pickup_chiama_delete_con_parametri_corretti(monkeypatch):
    monkeypatch.setenv("DHL_ACCOUNT_NUMBER", "127990547")
    monkeypatch.setenv("DHL_API_USERNAME", "user")
    monkeypatch.setenv("DHL_API_PASSWORD", "pass")

    chiamata = {}

    class RispostaFinta:
        status_code = 200

    def delete_finto(url, params, auth, timeout):
        chiamata["url"] = url
        chiamata["params"] = params
        return RispostaFinta()

    monkeypatch.setattr(dhl.requests, "delete", delete_finto)

    dhl.cancella_pickup(
        dispatch_confirmation_number="PRG260907035858", requestor_name="Mario Rossi", reason="Errore contrassegno",
    )

    assert chiamata["url"].endswith("/pickups/PRG260907035858")
    assert "/test/" not in chiamata["url"]
    assert chiamata["params"] == {"requestorName": "Mario Rossi", "reason": "Errore contrassegno"}


def test_cancella_pickup_errore_dhl_solleva_dhlapierror(monkeypatch):
    monkeypatch.setenv("DHL_ACCOUNT_NUMBER", "127990547")
    monkeypatch.setenv("DHL_API_USERNAME", "user")
    monkeypatch.setenv("DHL_API_PASSWORD", "pass")

    class RispostaFintaErrore:
        status_code = 404

        def json(self):
            return {"detail": "pickup non trovato"}

    monkeypatch.setattr(dhl.requests, "delete", lambda url, params, auth, timeout: RispostaFintaErrore())

    with pytest.raises(dhl.DHLAPIError):
        dhl.cancella_pickup(
            dispatch_confirmation_number="PRG-INESISTENTE", requestor_name="Prova", reason="Test",
        )


def _crea_spedizione_catturando_payload(monkeypatch, **override):
    monkeypatch.setenv("DHL_ACCOUNT_NUMBER", "127990547")
    monkeypatch.setenv("DHL_API_USERNAME", "user")
    monkeypatch.setenv("DHL_API_PASSWORD", "pass")

    payload_inviato = {}

    class RispostaFinta:
        status_code = 200

        def json(self):
            return {"shipmentTrackingNumber": "0000000000", "documents": []}

    def post_finto(url, json, auth, timeout):
        payload_inviato.update(json)
        return RispostaFinta()

    monkeypatch.setattr(dhl.requests, "post", post_finto)
    dhl.crea_spedizione(**_kwargs_crea_spedizione(**override))
    return payload_inviato["customerDetails"]["receiverDetails"]["contactInformation"]


def test_crea_spedizione_insegna_in_companyname_e_anagrafica_in_fullname(monkeypatch):
    """Caso SARA VOLONTE' (21/11/2026): la merce va consegnata al negozio
    "AL 77 Gastronomia senza glutine", allo stesso indirizzo. L'insegna
    deve finire in companyName (quello che il corriere cerca in vetrina) e
    il nome anagrafico restare come persona di riferimento."""
    contatto = _crea_spedizione_catturando_payload(
        monkeypatch,
        destinatario_nome="AL 77 Gastronomia senza glutine",
        destinatario_contatto="SARA VOLONTE'",
    )
    assert contatto["companyName"] == "AL 77 Gastronomia senza glutine"
    assert contatto["fullName"] == "SARA VOLONTE'"


def test_crea_spedizione_senza_contatto_fullname_uguale_al_nome(monkeypatch):
    """Caso normale (nessuna insegna censita): comportamento di sempre."""
    contatto = _crea_spedizione_catturando_payload(monkeypatch)
    assert contatto["companyName"] == "Cliente Prova"
    assert contatto["fullName"] == "Cliente Prova"


def test_traccia_spedizione_restituisce_peso_rilevato_ed_eventi(monkeypatch):
    """Il peso RILEVATO da DHL è il solo dato che dica cosa c'era in un
    collo chiuso, ed è quello su cui fattura: ENOTECA RE 31,4 kg rilevati
    contro 28,596 dichiarati (29/11/2026)."""
    monkeypatch.setenv("DHL_ACCOUNT_NUMBER", "127990547")
    monkeypatch.setenv("DHL_API_USERNAME", "user")
    monkeypatch.setenv("DHL_API_PASSWORD", "pass")

    class RispostaFinta:
        status_code = 200

        def json(self):
            return {"shipments": [{
                "shipmentTrackingNumber": "1574067622",
                "totalWeight": 31.4, "unitOfMeasurements": "metric", "numberOfPieces": 4,
                "estimatedDeliveryDate": "2026-11-30T23:59:00",
                "events": [
                    {"date": "2026-11-24", "time": "10:26:29", "description": "Shipment picked up"},
                    {"date": "2026-11-27", "time": "13:16:30", "description": "Shipment is on hold"},
                ],
            }]}

    monkeypatch.setattr(dhl.requests, "get", lambda url, auth, timeout: RispostaFinta())
    t = dhl.traccia_spedizione("1574067622")
    assert t["peso_rilevato_kg"] == 31.4
    assert t["pezzi_rilevati"] == 4
    assert t["stato"] == "Shipment is on hold"          # ultimo evento, non il campo "status"
    assert t["data_evento"] == "2026-11-27T13:16:30"
    assert len(t["eventi"]) == 2


def test_traccia_spedizione_senza_peso_rilevato_non_esplode(monkeypatch):
    """Spedizione appena creata: DHL non ha ancora né peso né eventi."""
    monkeypatch.setenv("DHL_ACCOUNT_NUMBER", "127990547")
    monkeypatch.setenv("DHL_API_USERNAME", "user")
    monkeypatch.setenv("DHL_API_PASSWORD", "pass")

    class RispostaFinta:
        status_code = 200

        def json(self):
            return {"shipments": [{"shipmentTrackingNumber": "0000000000"}]}

    monkeypatch.setattr(dhl.requests, "get", lambda url, auth, timeout: RispostaFinta())
    t = dhl.traccia_spedizione("0000000000")
    assert t == {"stato": "Nessun evento", "data_evento": None, "consegna_stimata": None,
                 "peso_rilevato_kg": None, "pezzi_rilevati": None, "eventi": []}


# ---------------------------------------------------------------------------
# Tracking non più disponibile vs errore vero (06/12/2026)
# PRANDINI ORD-20260721-4387: i due AWB del 04/09 — i primi emessi in assoluto —
# sono gli unici 2 su 121 che DHL non conosce più. La merce è partita, quindi la
# lista non deve mostrare un errore rosso su una riga dove non c'è niente da fare.
# ---------------------------------------------------------------------------

def _riga_tracking_con(monkeypatch, errore_dhl):
    from app import db as db_mod, dhl as dhl_mod
    from app.routers import spedizioni as S

    monkeypatch.setattr(db_mod, "fetch_spedizioni_tracciabili", lambda da, a: [{
        "order_number": "ORD-20260721-4387", "cliente": "PRANDINI",
        "stato": "ritirata", "shipment_tracking_number": "3339690045",
        "dispatch_confirmation_number": "PRG260907043261",
        "tracking_url": "https://x", "data_consegna": "2026-11-16",
        "pesi_scatoloni_kg": [7.87],
    }])

    def traccia(_awb):
        raise errore_dhl
    monkeypatch.setattr(dhl_mod, "traccia_spedizione", traccia)
    return S.tracking_spedizioni()[0]


def test_404_no_data_found_non_e_un_errore_da_mostrare(monkeypatch):
    from app import dhl as dhl_mod
    riga = _riga_tracking_con(monkeypatch, dhl_mod.DHLAPIError(404, {"detail": "No data found"}))
    assert riga.tracking_non_disponibile is True
    # l'errore resta leggibile (tooltip), ma la UI non lo colora di rosso
    assert riga.errore is not None
    assert riga.stato_corriere is None


def test_altri_errori_dhl_restano_errori(monkeypatch):
    from app import dhl as dhl_mod
    riga = _riga_tracking_con(monkeypatch, dhl_mod.DHLAPIError(500, {"detail": "boom"}))
    assert riga.tracking_non_disponibile is False
    assert riga.errore is not None


def test_credenziali_mancanti_non_e_tracking_non_disponibile(monkeypatch):
    from app import dhl as dhl_mod
    riga = _riga_tracking_con(monkeypatch, dhl_mod.DHLConfigError("credenziali assenti"))
    assert riga.tracking_non_disponibile is False
    assert riga.errore is not None


# ---------------------------------------------------------------------------
# Interfaccia comune corrieri (07/12/2026)
# L'adapter DHL deve tradurre e NON cambiare comportamento: i test qui sotto
# fissano il contratto, non l'implementazione di MyDHL API.
# ---------------------------------------------------------------------------
import base64

from app import corrieri


DEST = corrieri.Destinazione(
    nome="ENOTECA RE", indirizzo="Via Roma 12", cap="18035", citta="Dolceacqua",
    provincia="IM", paese="IT", email="x@y.it", telefono="0184000000",
)


def test_registro_corrieri_e_default():
    assert corrieri.per_nome("dhl").nome == "dhl"
    assert corrieri.per_nome(None).nome == "dhl"      # default: le righe vecchie
    assert corrieri.per_nome("DHL ").nome == "dhl"    # tollerante su spazi e maiuscole
    with pytest.raises(ValueError):
        corrieri.per_nome("bartolini")                # meglio fermarsi che spedire col corriere sbagliato


def test_adapter_crea_traduce_etichetta_e_url(monkeypatch):
    from app import dhl as dhl_mod
    visto = {}

    def crea_finta(**kwargs):
        visto.update(kwargs)
        return {
            "shipmentTrackingNumber": "1234567890",
            "documents": [{"content": base64.b64encode(b"%PDF-finto").decode()}],
            "trackingUrl": "https://express.api.dhl.com/mydhlapi/shipments/1234567890/tracking",
        }
    monkeypatch.setattr(dhl_mod, "crea_spedizione", crea_finta)

    em = corrieri.per_nome("dhl").crea(
        order_number="ORD-1", product_code="N", dest=DEST, pesi_kg=[5.0],
        data_iso="2026-12-07", contrassegno_eur=None, riferimenti_colli=None,
    )
    assert em.tracking_number == "1234567890"
    assert em.etichetta_pdf == b"%PDF-finto"           # decodificato dall'adapter
    # mai l'URL dell'API: quella pagina non si apre nel browser
    assert em.tracking_url == (
        "https://www.dhl.com/it-it/home/tracciabilita.html?tracking-id=1234567890&submit=1"
    )
    assert visto["destinatario_nome"] == "ENOTECA RE"
    assert visto["destinatario_cap"] == "18035"


def test_adapter_pickup_una_o_piu_spedizioni(monkeypatch):
    from app import dhl as dhl_mod
    chiamate = []

    def singolo(**kw):
        chiamate.append("singolo"); return {"dispatchConfirmationNumbers": ["PRG-1"]}

    def multiplo(**kw):
        chiamate.append(f"multiplo:{len(kw['spedizioni'])}")
        return {"dispatchConfirmationNumbers": ["PRG-2"]}

    monkeypatch.setattr(dhl_mod, "richiedi_pickup", singolo)
    monkeypatch.setattr(dhl_mod, "richiedi_pickup_multiplo", multiplo)
    c = corrieri.per_nome("dhl")
    sped = {"shipment_tracking_number": "1", "product_code": "N", "pesi_scatoloni_kg": [1.0]}

    assert c.pickup([sped], "2026-12-07") == "PRG-1"
    assert c.pickup([sped, sped], "2026-12-07") == "PRG-2"
    assert chiamate == ["singolo", "multiplo:2"]


def test_adapter_traduce_gli_errori_mantenendo_lo_status(monkeypatch):
    from app import dhl as dhl_mod

    def esplode(**kw):
        raise dhl_mod.DHLAPIError(404, {"detail": "No data found"})
    monkeypatch.setattr(dhl_mod, "traccia_spedizione", lambda _awb: esplode())

    with pytest.raises(corrieri.CorriereError) as exc:
        corrieri.per_nome("dhl").traccia("5096927021")
    assert exc.value.status_code == 404      # serve a distinguere "non esiste" da "guasto"

    def manca_config(**kw):
        raise dhl_mod.DHLConfigError("credenziali assenti")
    monkeypatch.setattr(dhl_mod, "traccia_spedizione", lambda _awb: manca_config())
    with pytest.raises(corrieri.CorriereError) as exc2:
        corrieri.per_nome("dhl").traccia("5096927021")
    assert exc2.value.status_code is None    # non è colpa del corriere: è nostra


# ------------------------------------- tassativa 12:00 sospesa (09/12/2026)

def _rates_con_tassativa():
    return {"products": [
        {"productCode": "N", "productName": "EXPRESS DOMESTIC",
         "totalPrice": [{"currencyType": "BILLC", "price": 28.32}]},
        {"productCode": "1", "productName": "DOM EXPRESS DOMESTIC 12:00",
         "totalPrice": [{"currencyType": "BILLC", "price": 86.23}]},
    ]}


def test_anticipato_non_prende_piu_la_tassativa():
    """La regola 'anticipato -> 12:00' è sospesa: tre tassative rispettate
    su nove, e il supplemento orario non anticipa la giornata."""
    from app.routers.spedizioni import _scegli_prodotto

    codice, prezzo = _scegli_prodotto(_rates_con_tassativa(), None, tassativa=True)
    assert codice == "N"
    assert prezzo == 28.32


def test_forzare_la_tassativa_viene_rifiutato():
    from app.routers.spedizioni import _scegli_prodotto

    with pytest.raises(HTTPException) as exc:
        _scegli_prodotto(_rates_con_tassativa(), "1")
    assert exc.value.status_code == 422
    assert "sospesa" in str(exc.value.detail)


def test_gli_altri_prodotti_restano_forzabili():
    """Sospesa è solo la 12:00: se un giorno servisse un altro prodotto
    disponibile per quella destinazione, deve restare possibile."""
    from app.routers.spedizioni import _scegli_prodotto

    rates = _rates_con_tassativa()
    rates["products"].append({"productCode": "O", "productName": "DOM EXPRESS 10:30",
                              "totalPrice": [{"currencyType": "BILLC", "price": 120.0}]})
    assert _scegli_prodotto(rates, "O")[0] == "O"
