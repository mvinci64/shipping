"""Client BRT REST API ("Disk B") — ambiente di produzione, modalità AutoConferma.

Tre differenze da MyDHL API che si pagano se si dimenticano:

1. **Gli errori arrivano in HTTP 200.** BRT risponde sempre 200 e mette
   l'esito in `executionMessage.code`: 0 = bene, negativo = male. Un client
   che guarda solo lo status crede che sia andato tutto bene sempre.

2. **Non esiste l'update.** Modificare una spedizione (un collo che diventa
   due, un indirizzo che cambia filiale di arrivo) si fa cancellando e
   ricreando, e i segnacolli nuovi NON proseguono la numerazione vecchia:
   le etichette già stampate vanno staccate dal pacco. Confermato da BRT
   (Seminara, 07/12/2026).

3. **Non si sa quando BRT conferma.** La filiale conferma la sera, quando
   l'autista rientra con il borderò. Non c'è niente da interrogare. La
   regola operativa, data da BRT: il punto di non ritorno è il momento in
   cui l'autista ritira la merce. Finché la merce è da noi la spedizione si
   cancella — ed è il motivo per cui `cancella_spedizione` esiste qui e non
   esiste nel modulo DHL, dove l'emissione dell'AWB è già irreversibile.

Non implementato perché non esiste nell'API: la **prenotazione del ritiro**
(cercata: l'unica occorrenza di "pickup" nella documentazione è
`holdForPickup`, cioè il fermo deposito) e il **borderò**.
"""
import os
import time

import requests
from dotenv import load_dotenv

load_dotenv()

BASE_URL = os.environ.get("BRT_API_BASE_URL", "https://api.brt.it/rest/v1")

# Limiti dichiarati dalla documentazione. Stanno qui e non sparsi nel codice
# perché sono il genere di numero che si scopre solo quando un pacco torna
# indietro: consigneeAddress a 35 è il più stretto, e il nostro
# `_indirizzo_spedizione` tronca a 45 (il limite DHL).
MAX_COLLI = 30
MAX_PESO_COLLO_G = 30000
LUNGHEZZE = {
    "ragione_sociale": 70,
    "indirizzo": 35,
    "cap": 9,
    "citta": 35,
    "provincia": 2,
    "contatto": 35,
    "telefono": 16,
    "email": 70,
    "note": 70,
    "riferimento_alfanumerico": 15,
}

# Quanto si aspetta prima di ritentare la cancellazione. BRT risponde -153
# ("Shipment is still in processing, retry") se la delete arriva mentre sta
# ancora registrando la spedizione: misurato il 07/12/2026, la prima delete
# subito dopo la create ha dato -153 e il tentativo successivo è andato.
ATTESE_RITENTATIVO_DELETE_S = (0, 2, 5, 10, 20, 30)

CODICE_OK = 0
CODICE_IN_LAVORAZIONE = -153          # riprova: non è un rifiuto
CODICE_NON_TROVATA = -151             # non c'è (già cancellata, o mai esistita)
# Sul tracking NON vuol dire "parametro sbagliato": vuol dire che la
# spedizione non è ancora stata confermata dalla filiale, e quindi per
# BRT non esiste. Il tracciamento nasce dopo il borderò della sera.
CODICE_PARAM_MANCANTE = -57


class BRTConfigError(RuntimeError):
    """Manca una variabile d'ambiente necessaria per chiamare BRT."""


class BRTAPIError(RuntimeError):
    """BRT ha risposto con un esito negativo. `code` è il loro
    executionMessage.code, che è il dato utile: lo status HTTP è 200 anche
    quando è andato male."""

    def __init__(self, code: int, descrizione: str, messaggio: str, payload=None,
                 status_code: int = 200):
        self.code = code
        self.descrizione = descrizione
        self.payload = payload
        self.status_code = status_code
        dettaglio = f" — {messaggio}" if messaggio else ""
        super().__init__(f"BRT {code} {descrizione}{dettaglio}")


def _account() -> dict:
    user_id = os.environ.get("BRT_USER_ID")
    password = os.environ.get("BRT_PASSWORD")
    if not (user_id and password):
        raise BRTConfigError("BRT_USER_ID / BRT_PASSWORD non impostate (vedi .env.example)")
    return {"userID": user_id, "password": password}


def _codice_cliente() -> int:
    valore = os.environ.get("BRT_SENDER_CUSTOMER_CODE")
    if not valore:
        raise BRTConfigError("BRT_SENDER_CUSTOMER_CODE non impostata (vedi .env.example)")
    return int(valore)


def _filiale_partenza() -> int:
    valore = os.environ.get("BRT_DEPARTURE_DEPOT")
    if not valore:
        raise BRTConfigError("BRT_DEPARTURE_DEPOT non impostata (vedi .env.example)")
    return int(valore)


def _tariffa() -> str:
    return os.environ.get("BRT_TARIFF_CODE_IT", "")


def _taglia(valore: str | None, chiave: str) -> str:
    """Tronca ai limiti BRT i campi dove troncare è innocuo (nomi, note).
    L'indirizzo NON passa di qui: vedi `_indirizzo_valido`."""
    pulito = " ".join((valore or "").split())      # via anche gli a capo: JOLLY ne ha
    return pulito[: LUNGHEZZE[chiave]]


def _indirizzo_valido(indirizzo: str) -> str:
    """L'indirizzo non si tronca: 35 caratteri sono pochi e un troncamento
    silenzioso è un pacco che gira a vuoto — ci è già costato due tentativi
    di consegna falliti su GLI AMICI DEL GALLI. Misurato sui 211 indirizzi
    in anagrafica, dopo la pulizia della via sforano in 5 (2%): è un caso
    raro, e per un caso raro è meglio fermare un umano che indovinare."""
    pulito = " ".join((indirizzo or "").split())
    if not pulito:
        raise BRTAPIError(0, "DATO MANCANTE", "indirizzo di consegna vuoto", status_code=400)
    if len(pulito) > LUNGHEZZE["indirizzo"]:
        raise BRTAPIError(
            0, "INDIRIZZO TROPPO LUNGO",
            f"BRT accetta {LUNGHEZZE['indirizzo']} caratteri, questo ne ha {len(pulito)}: "
            f"\"{pulito}\" — va accorciato a mano in anagrafica prima di spedire",
            status_code=400,
        )
    return pulito


def _esito(risposta: requests.Response, chiave: str) -> dict:
    """Estrae il corpo e alza se l'esito è negativo. `chiave` è il nome
    dell'involucro che BRT mette attorno alla risposta (createResponse,
    deleteResponse, ...); alcune risposte non lo mettono, e allora il corpo
    è già quello giusto."""
    if risposta.status_code != 200:
        raise BRTAPIError(
            risposta.status_code, "HTTP", risposta.text[:300],
            payload=risposta.text[:2000], status_code=risposta.status_code,
        )
    try:
        corpo = risposta.json()
    except ValueError as exc:
        raise BRTAPIError(0, "RISPOSTA NON JSON", risposta.text[:300]) from exc

    corpo = corpo.get(chiave, corpo)
    messaggio = corpo.get("executionMessage") or {}
    codice = messaggio.get("code", 0)
    # Il segno conta: i codici NEGATIVI sono errori (-68 dato sbagliato,
    # -151 non trovata, -153 ancora in lavorazione, -57 non confermata), i
    # POSITIVI sono avvisi e la chiamata è riuscita. Trattare "diverso da
    # zero" come errore faceva fallire una quotazione andata a buon fine:
    # il 4 su San Filippo del Mela significa "ho normalizzato io la
    # località", non "rifiutato" (13/12/2026, prima quotazione BRT reale).
    if codice < 0:
        raise BRTAPIError(
            codice, messaggio.get("codeDesc", ""), messaggio.get("message", ""),
            payload=corpo,
        )
    return corpo


def _dati_destinatario(
    *, nome: str, indirizzo: str, cap: str, citta: str, provincia: str, paese: str,
    contatto: str | None, telefono: str, email: str,
) -> dict:
    return {
        "consigneeCompanyName": _taglia(nome, "ragione_sociale"),
        "consigneeAddress": _indirizzo_valido(indirizzo),
        "consigneeZIPCode": _taglia(cap, "cap"),
        "consigneeCity": _taglia(citta, "citta"),
        "consigneeProvinceAbbreviation": _taglia(provincia, "provincia").upper(),
        "consigneeCountryAbbreviationISOAlpha2": (paese or "IT").upper()[:2],
        "consigneeContactName": _taglia(contatto, "contatto"),
        "consigneeTelephone": _taglia(telefono, "telefono"),
        "consigneeEMail": _taglia(email, "email"),
    }


def instrada(
    *, destinatario_nome: str, destinatario_indirizzo: str, destinatario_cap: str,
    destinatario_citta: str, destinatario_provincia: str, destinatario_paese: str,
    destinatario_contatto: str | None = None, destinatario_telefono: str = "",
    destinatario_email: str = "", numero_colli: int, peso_totale_kg: float,
) -> dict:
    """Calcolo del solo instradamento: terminal, filiale di arrivo, zona.
    NON crea niente. È la cosa più vicina a una quotazione che l'API
    espone: **il prezzo non c'è** — la tariffa BRT è un contratto, non un
    dato dell'API, quindi una bozza BRT nasce senza prezzo stimato.

    **Il routing vuole la stessa anagrafica della create**, anche i campi
    che con l'instradamento non c'entrano: questo dipende dal solo CAP, ma
    BRT risponde `-68 WRONG OR INCONSISTENT DATA` sul primo campo
    mancante, uno per volta — `weightKG` il 07/12, poi `consigneeAddress`
    e `consigneeCompanyName` il 13/12 sulla prima quotazione reale.
    Ma NON si manda l'intero blocco della create: contatto, telefono ed
    email fanno rispondere **HTTP 500 con una pagina HTML**. `routingData`
    ha un insieme di campi suo, piu' stretto. Qui c'e' l'elenco che
    funziona davvero, trovato per tentativi sulla prima quotazione reale.
    """
    corpo = {
        "account": _account(),
        "routingData": {
            "network": "",
            "departureDepot": _filiale_partenza(),
            "senderCustomerCode": _codice_cliente(),
            "deliveryFreightTypeCode": "DAP",
            "numberOfParcels": numero_colli,
            "weightKG": round(float(peso_totale_kg), 1),
            # SOLO i campi che il routing chiede. Mandargli l'intero blocco
            # destinatario della create (contatto, telefono, email) fa
            # rispondere HTTP 500 con una pagina HTML: `routingData` ha un
            # insieme di campi suo, piu' stretto di `createData`.
            "consigneeCompanyName": _taglia(destinatario_nome, "ragione_sociale"),
            "consigneeAddress": _indirizzo_valido(destinatario_indirizzo),
            "consigneeZIPCode": _taglia(destinatario_cap, "cap"),
            "consigneeCity": _taglia(destinatario_citta, "citta"),
            "consigneeProvinceAbbreviation": _taglia(destinatario_provincia, "provincia").upper(),
            "consigneeCountryAbbreviationISOAlpha2": (destinatario_paese or "IT").upper()[:2],
        },
    }
    risposta = requests.put(f"{BASE_URL}/shipments/routing", json=corpo, timeout=40)
    return _esito(risposta, "routingResponse")


def crea_spedizione(
    *, riferimento_numerico: int, riferimento_alfanumerico: str,
    destinatario_nome: str, destinatario_contatto: str | None,
    destinatario_indirizzo: str, destinatario_cap: str, destinatario_citta: str,
    destinatario_provincia: str, destinatario_paese: str,
    destinatario_telefono: str = "", destinatario_email: str = "",
    pesi_scatoloni_kg: list[float], contrassegno_eur: float | None = None,
    note: str = "",
) -> dict:
    """EFFETTO REALE: crea la spedizione e restituisce i segnacolli e le
    etichette (una pagina per collo, PDF 105×74 mm).

    `riferimento_numerico` è NOSTRO ed è la chiave con cui la spedizione si
    ritrova e si cancella: senza, la cancellazione è impossibile. Va
    allocato e salvato prima di chiamare qui.
    """
    if not pesi_scatoloni_kg:
        raise BRTAPIError(0, "DATO MANCANTE", "nessun collo da spedire", status_code=400)
    if len(pesi_scatoloni_kg) > MAX_COLLI:
        raise BRTAPIError(
            0, "TROPPI COLLI",
            f"BRT accetta al massimo {MAX_COLLI} colli per spedizione, questa ne ha "
            f"{len(pesi_scatoloni_kg)}",
            status_code=400,
        )
    # I pesi per collo si controllano ma NON si mandano: `parcels` è nella
    # definizione Swagger di createData, ma il servizio reale la rifiuta con
    # -68 'Unrecognized field "parcels"' (07/12/2026, prima spedizione
    # Shopify). BRT vuole il solo peso totale e il numero di colli. Lo
    # schema pubblicato e il servizio non coincidono: comanda il servizio.
    for peso_kg in pesi_scatoloni_kg:
        grammi = int(round(float(peso_kg) * 1000))
        if not 1 <= grammi <= MAX_PESO_COLLO_G:
            raise BRTAPIError(
                0, "PESO COLLO FUORI LIMITE",
                f"collo da {grammi} g: BRT accetta da 1 a {MAX_PESO_COLLO_G} g",
                status_code=400,
            )

    dati = {
        "network": "",
        "departureDepot": _filiale_partenza(),
        "senderCustomerCode": _codice_cliente(),
        "deliveryFreightTypeCode": "DAP",          # porto franco: paghiamo noi
        "pricingConditionCode": _tariffa(),
        "numericSenderReference": int(riferimento_numerico),
        "alphanumericSenderReference": _taglia(
            riferimento_alfanumerico, "riferimento_alfanumerico"
        ),
        "numberOfParcels": len(pesi_scatoloni_kg),
        # precision=5 scale=1: un decimale, non due.
        "weightKG": round(sum(float(p) for p in pesi_scatoloni_kg), 1),
        "notes": _taglia(note, "note"),
        # Vuoto = servizio standard. I servizi a orario (E = entro
        # mezzogiorno, H = entro le 10:30) costano fino al +30% e +50% e
        # NON anticipano la giornata di consegna, solo l'ora dentro quella
        # giornata — detto da BRT, non dedotto. Non li usiamo.
        "serviceType": "",
        **_dati_destinatario(
            nome=destinatario_nome, indirizzo=destinatario_indirizzo,
            cap=destinatario_cap, citta=destinatario_citta,
            provincia=destinatario_provincia, paese=destinatario_paese,
            contatto=destinatario_contatto, telefono=destinatario_telefono,
            email=destinatario_email,
        ),
    }

    # isCODMandatory va SEMPRE valorizzato, anche a "0" e anche senza
    # contrassegno: omettendolo la create risponde
    # -68 "isCODMandatory [must not be empty]" (misurato il 07/12/2026).
    if contrassegno_eur and float(contrassegno_eur) > 0:
        dati["isCODMandatory"] = "1"
        dati["cashOnDelivery"] = round(float(contrassegno_eur), 2)
        dati["codCurrency"] = "EUR"
        # codPaymentType è facoltativo e i valori ammessi li comunica BRT:
        # finché non ce li danno non lo mandiamo, invece di indovinarlo.
    else:
        dati["isCODMandatory"] = "0"

    corpo = {
        "account": _account(),
        "createData": dati,
        "isLabelRequired": "1",
        "labelParameters": {
            "outputType": "PDF",
            # L'impaginazione sul foglio A4 da otto caselle la facciamo noi
            # (app/labels_brt.py): offsetX/offsetY servono a chi stampa una
            # etichetta per volta dalla GUI di BRT.
            "offsetX": "0",
            "offsetY": "0",
            "isBorderRequired": "1",
            "isLogoRequired": "1",
            "isBarcodeControlRowRequired": "1",
            "labelFormat": "",                      # etichetta BRT standard
        },
    }
    risposta = requests.post(f"{BASE_URL}/shipments/shipment", json=corpo, timeout=60)
    return _esito(risposta, "createResponse")


def etichette_della_risposta(risposta: dict) -> list[dict]:
    """Le etichette dalla risposta della create, normalizzate a lista: BRT
    le annida in `labels.label`, che è un oggetto solo se il collo è uno."""
    contenitore = risposta.get("labels") or {}
    etichette = contenitore.get("label") if isinstance(contenitore, dict) else contenitore
    if isinstance(etichette, dict):
        etichette = [etichette]
    return list(etichette or [])


def cancella_spedizione(
    *, riferimento_numerico: int, riferimento_alfanumerico: str,
    tollera_assente: bool = False,
) -> dict | None:
    """EFFETTO REALE: cancella la spedizione presso BRT.

    Funziona solo finché la merce non è stata affidata all'autista: dopo,
    la filiale ha già confermato e qui non arriva più niente di utile —
    quel caso si risolve al telefono, e la macchina a stati deve impedirlo
    prima di chiamare.

    Ritenta su -153 ("still in processing"), che non è un rifiuto ma un
    "non ho ancora finito di registrarla".
    """
    corpo = {
        "account": _account(),
        "deleteData": {
            "senderCustomerCode": _codice_cliente(),
            "numericSenderReference": int(riferimento_numerico),
            "alphanumericSenderReference": _taglia(
                riferimento_alfanumerico, "riferimento_alfanumerico"
            ),
        },
    }
    ultimo: BRTAPIError | None = None
    for attesa in ATTESE_RITENTATIVO_DELETE_S:
        if attesa:
            time.sleep(attesa)
        try:
            return _esito(
                requests.put(f"{BASE_URL}/shipments/delete", json=corpo, timeout=40),
                "deleteResponse",
            )
        except BRTAPIError as exc:
            if exc.code == CODICE_NON_TROVATA and tollera_assente:
                return None
            if exc.code != CODICE_IN_LAVORAZIONE:
                raise
            ultimo = exc
    raise ultimo  # type: ignore[misc]


def traccia_spedizione(parcel_id: str) -> dict:
    """Sola lettura. Risponde `-57 MISSING PARAM` finché la spedizione non
    è stata **confermata dalla filiale**: non è un problema di credenziali
    (sono le stesse della Shipment API) ma il fatto che per BRT quella
    spedizione non esiste ancora. La conferma avviene la sera del ritiro,
    quando l'autista riporta il borderò (BRT, 07/12/2026)."""
    account = _account()
    risposta = requests.get(
        f"{BASE_URL}/tracking/parcelID/{parcel_id}",
        params={"userID": account["userID"], "password": account["password"]},
        timeout=40,
    )
    return _esito(risposta, "ttParcelIdResponse")
