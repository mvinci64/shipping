"""Adapter BRT: traduce fra l'interfaccia comune e `app/brt.py`.

Le differenze da DHL che l'interfaccia deve assorbire, e come:

- **Niente prezzo.** La tariffa BRT è un contratto, non un dato dell'API:
  `quota()` restituisce l'instradamento (filiale di arrivo, zona) e dice
  esplicitamente che il prezzo non c'è. Una bozza BRT nasce con
  `prezzo_stimato_eur = None`, e va bene: meglio un campo vuoto che un
  numero inventato.
- **Niente numero di spedizione.** BRT numera per COLLO. Come
  `tracking_number` si usa il `trackingByParcelID` del primo collo — è il
  dato con cui BRT stessa dice di cercare la spedizione — e tutti i
  segnacolli stanno in `numeri_colli`.
- **Niente prenotazione del ritiro.** `pickup()` ritorna None: BRT passa su
  giro fisso e l'API non espone nessuna prenotazione. È esattamente il caso
  che `Corriere.pickup` prevedeva.
- **Niente riferimento per collo.** Il `parcel` di BRT porta solo il peso:
  non c'è dove scrivere, collo per collo, il numero dell'ordine. Sulle
  spedizioni consolidate (più ordini, un'etichetta) questo si perde, quindi
  gli ordini finiscono tutti nelle `notes` della spedizione — 70 caratteri,
  e se non ci stanno è giusto che l'operatore lo sappia.
"""
import io

from pypdf import PdfReader, PdfWriter

from app import brt
from app.corrieri.base import (
    Corriere,
    CorriereError,
    Destinazione,
    Emissione,
    Evento,
    Tracciamento,
)


# Pagina pubblica di tracciabilità BRT. La FORMA è confermata (verificata
# cliccandola il 17/12/2026: con il numero giusto apre la spedizione), il
# NUMERO no: `CD` vuole il **numero di spedizione** BRT — 14 cifre, quello
# che si legge nella loro app — e non il `parcelID` del collo che ci
# restituiscono all'emissione.
#
# Il guaio è che quel numero **BRT non ce lo dà**: la risposta di creazione
# porta `parcelID` (18 cifre), `trackingByParcelID` (15) e
# `parcelNumberGeoPost`, e il numero di spedizione non è nessuno dei tre né
# si deriva da loro (caso SINE, ORD-20261209-9775: i nostri segnacolli sono
# 0330300195300033xx, il loro numero è 08453110545512). Finché non ce lo
# restituiscono, un link costruito dal parcelID porta il destinatario su una
# pagina che non trova niente — e un link rotto è peggio di nessun link,
# perché sembra che il tracciamento ci sia.
TRACKING_URL = "https://services.brt.it/it/tracking?OP=N&CD={numero_spedizione}"


def _tradotto(exc: Exception) -> CorriereError:
    if isinstance(exc, brt.BRTAPIError):
        return CorriereError(str(exc), status_code=exc.status_code, payload=exc.payload)
    return CorriereError(str(exc))


def _riferimento_alfanumerico(order_number: str) -> str:
    """15 caratteri: i nostri "ORD-20261019-8334" ne hanno 17 e gli
    "IMPORT-DMLAB-20261117-01" anche di più. Si tolgono i prefissi, che
    sono la parte che non distingue niente; se ancora non basta si tiene
    la CODA, perché è lì che stanno data e progressivo — tagliando da
    sinistra, "IMPORT-DMLAB-20261117-01" e "...-02" diventerebbero la
    stessa stringa sull'etichetta."""
    massimo = brt.LUNGHEZZE["riferimento_alfanumerico"]
    pulito = (order_number or "").strip()
    if len(pulito) > massimo:
        pulito = pulito.removeprefix("ORD-").removeprefix("IMPORT-")
    return pulito[-massimo:] if len(pulito) > massimo else pulito


def _ordini_in_nota(riferimenti_colli: list[list[str]] | None, capofila: str) -> str:
    """Gli ordini della spedizione, in ordine e senza ripetizioni. Su una
    spedizione normale è un ordine solo e la nota è ridondante; su una
    consolidata è l'unico posto dove i riferimenti sopravvivono."""
    ordini: list[str] = []
    for colli in riferimenti_colli or []:
        for ordine in colli:
            if ordine and ordine not in ordini:
                ordini.append(ordine)
    if not ordini:
        ordini = [capofila]
    return " ".join(ordini) if len(ordini) > 1 else ""


def _nota(note_consegna: str, riferimenti_colli, capofila: str) -> str:
    """Le `notes` di BRT sono 70 caratteri e sono l'unico campo libero che
    arriva a chi consegna. Ci finiscono due cose diverse, e in questo
    ordine: prima le **istruzioni di consegna**, che servono all'autista,
    poi i riferimenti degli ordini, che servono solo su una spedizione
    consolidata. Se non ci stanno entrambe, a cedere sono i riferimenti —
    un ordine si ritrova dal nostro riferimento mittente, una portineria
    no."""
    pezzi = [p for p in (note_consegna.strip(), _ordini_in_nota(riferimenti_colli, capofila)) if p]
    return " · ".join(pezzi)[: brt.LUNGHEZZE["note"]]


def _pdf_unico(etichette: list[dict]) -> bytes:
    """Le etichette BRT arrivano una per collo; qui diventano un PDF solo,
    una pagina per collo — la stessa forma in cui arriva l'etichetta DHL,
    così chi la stampa non deve sapere da quale corriere viene.
    L'impaginazione sul foglio A4 da otto caselle è un'altra cosa e sta
    altrove."""
    import base64

    scrittore = PdfWriter()
    for etichetta in etichette:
        flusso = etichetta.get("stream")
        if not flusso:
            continue
        for pagina in PdfReader(io.BytesIO(base64.b64decode(flusso))).pages:
            scrittore.add_page(pagina)
    uscita = io.BytesIO()
    scrittore.write(uscita)
    return uscita.getvalue()


def _quando(data: str, ora: str = "") -> str:
    """Le date BRT arrivano come gg/mm/aaaa; le nostre viaggiano in ISO,
    perché è così che le legge il resto del sistema (e DHL)."""
    data = (data or "").strip()
    ora = (ora or "").strip()
    if len(data) == 10 and data[2] == "/" and data[5] == "/":
        giorno, mese, anno = data.split("/")
        data = f"{anno}-{mese}-{giorno}"
    return f"{data}T{ora}" if data and ora else data


def _tracciamento(risposta: dict) -> Tracciamento:
    """Traduzione dei campi del tracking BRT.

    I nomi dei campi non sono immaginati: sono quelli dello scheletro che
    l'API ci ha restituito davvero (vuoto, con -57) il 07/12/2026. La
    forma dei VALORI invece non l'abbiamo ancora vista piena — va
    riverificata sulla prima spedizione consegnata."""
    bolla = risposta.get("bolla") or {}
    spedizione = bolla.get("dati_spedizione") or {}
    consegna = bolla.get("dati_consegna") or {}
    merce = bolla.get("merce") or {}

    grezzi = (bolla.get("eventi") or {})
    grezzi = grezzi.get("evento", grezzi) if isinstance(grezzi, dict) else grezzi
    if isinstance(grezzi, dict):
        grezzi = [grezzi]
    eventi = [
        Evento(data=_quando(e.get("data", ""), e.get("ora", "")),
               descrizione=" ".join(filter(None, (e.get("descrizione", ""), e.get("filiale", "")))).strip())
        for e in (grezzi or [])
    ]

    stato = " ".join(filter(None, (
        spedizione.get("descrizione_stato_sped_parte1", ""),
        spedizione.get("descrizione_stato_sped_parte2", ""),
    ))).strip()

    consegnata = _quando(consegna.get("data_consegna_merce", ""),
                         consegna.get("ora_consegna_merce", ""))
    return Tracciamento(
        stato=stato or "—",
        data_evento=consegnata or (eventi[-1].data if eventi else None),
        consegna_stimata=_quando(consegna.get("data_teorica_consegna", ""),
                                 consegna.get("ora_teorica_consegna_a", "")) or None,
        # BRT pesa come DHL: è il numero che conta per la fattura, non il nostro.
        peso_rilevato_kg=float(merce["peso_kg"]) if merce.get("peso_kg") else None,
        pezzi_rilevati=int(merce["colli"]) if merce.get("colli") else None,
        eventi=eventi,
    )


class CorriereBRT(Corriere):
    nome = "brt"
    richiede_riferimento = True

    def quota(self, dest: Destinazione, pesi_kg: list[float], data_iso: str) -> dict:
        """Instradamento, non quotazione: BRT non espone prezzi. `products`
        resta vuoto di proposito — chi sceglie un "prodotto" sta ragionando
        in DHL, e su BRT quella scelta non esiste (il servizio è sempre lo
        standard)."""
        try:
            instradamento = brt.instrada(
                destinatario_nome=dest.nome,
                destinatario_contatto=dest.contatto,
                destinatario_indirizzo=dest.indirizzo,
                destinatario_cap=dest.cap,
                destinatario_citta=dest.citta,
                destinatario_provincia=dest.provincia,
                destinatario_paese=dest.paese,
                destinatario_telefono=dest.telefono,
                destinatario_email=dest.email,
                numero_colli=len(pesi_kg),
                peso_totale_kg=sum(float(p) for p in pesi_kg),
            )
        except (brt.BRTConfigError, brt.BRTAPIError) as exc:
            raise _tradotto(exc) from exc
        # Un avviso (codice positivo) va mostrato, non ingoiato: il più
        # frequente è la normalizzazione della località, che significa che
        # la nostra anagrafica non coincide con la loro — utile saperlo
        # prima che un pacco parta su un indirizzo "corretto" da altri.
        messaggio = instradamento.get("executionMessage") or {}
        avvisi = []
        if messaggio.get("code", 0) > 0:
            avvisi.append(
                f"BRT {messaggio['code']} {messaggio.get('codeDesc', '')}: "
                f"{messaggio.get('message', '')}".strip()
            )
        return {
            "products": [],
            "prezzo_non_disponibile": True,
            "instradamento": instradamento,
            "avvisi": avvisi,
        }

    def crea(
        self, *, order_number: str, product_code: str, dest: Destinazione,
        pesi_kg: list[float], data_iso: str, contrassegno_eur: float | None,
        riferimenti_colli: list[list[str]] | None,
        riferimento_numerico: int | None = None,
        note_consegna: str = "",
    ) -> Emissione:
        if riferimento_numerico is None:
            raise CorriereError(
                "Spedizione BRT senza riferimento numerico: è la chiave con cui la "
                "spedizione si cancella, e senza non sarebbe più annullabile"
            )
        try:
            risposta = brt.crea_spedizione(
                riferimento_numerico=riferimento_numerico,
                riferimento_alfanumerico=_riferimento_alfanumerico(order_number),
                destinatario_nome=dest.nome,
                destinatario_contatto=dest.contatto,
                destinatario_indirizzo=dest.indirizzo,
                destinatario_cap=dest.cap,
                destinatario_citta=dest.citta,
                destinatario_provincia=dest.provincia,
                destinatario_paese=dest.paese,
                destinatario_telefono=dest.telefono,
                destinatario_email=dest.email,
                pesi_scatoloni_kg=pesi_kg,
                contrassegno_eur=contrassegno_eur,
                note=_nota(note_consegna, riferimenti_colli, order_number),
            )
        except (brt.BRTConfigError, brt.BRTAPIError) as exc:
            raise _tradotto(exc) from exc

        etichette = brt.etichette_della_risposta(risposta)
        if not etichette:
            raise CorriereError(
                "BRT ha accettato la spedizione ma non ha restituito etichette: "
                f"riferimento {riferimento_numerico}, da verificare prima di rifarla",
                payload=risposta,
            )
        return Emissione(
            tracking_number=etichette[0].get("trackingByParcelID") or etichette[0]["parcelID"],
            etichetta_pdf=_pdf_unico(etichette),
            # Vuoto di proposito: vedi TRACKING_URL. Il numero che la pagina
            # vuole non è fra quelli che BRT ci restituisce, e il parcelID
            # apre una pagina vuota. L'interfaccia mostra il segnacollo senza
            # link finché non abbiamo il numero di spedizione.
            tracking_url="",
            numeri_colli=[e["parcelID"] for e in etichette if e.get("parcelID")],
        )

    def pickup(self, spedizioni: list[dict], data_iso: str) -> str | None:
        """BRT passa su giro fisso e l'API non espone la prenotazione del
        ritiro: cercata, l'unica occorrenza di "pickup" nella
        documentazione è `holdForPickup`, cioè il fermo deposito. Nessuna
        chiamata, nessun riferimento da salvare — e nessun errore, perché
        non è un guasto: è il modo in cui lavora questo corriere."""
        return None

    def cancella(self, *, riferimento_numerico: int, order_number: str) -> None:
        """EFFETTO REALE. Da chiamare solo finché la merce è ancora da noi:
        dopo il ritiro la filiale ha già confermato e qui non arriva più
        niente di utile. La macchina a stati è l'unica che può saperlo,
        quindi il divieto sta lì, non qui."""
        try:
            brt.cancella_spedizione(
                riferimento_numerico=riferimento_numerico,
                riferimento_alfanumerico=_riferimento_alfanumerico(order_number),
            )
        except (brt.BRTConfigError, brt.BRTAPIError) as exc:
            raise _tradotto(exc) from exc

    def identificativo_tracking(self, spedizione: dict) -> str | None:
        """Il parcelID del PRIMO collo, non `shipment_tracking_number`:
        quello per BRT contiene il trackingByParcelID a 15 cifre, mentre
        `GET /tracking/parcelID/{id}` vuole il segnacollo a 18 — quello
        stampato sull'etichetta. Interrogarlo col numero sbagliato non dà
        un errore chiaro, dà "non trovata"."""
        numeri = spedizione.get("numeri_colli") or []
        return numeri[0] if numeri else spedizione.get("shipment_tracking_number")

    def traccia(self, tracking_number: str) -> Tracciamento:
        """Il tracking BRT **nasce dopo la conferma della filiale**, non
        all'emissione dell'etichetta: prima di quel momento l'endpoint
        risponde `-57 MISSING PARAM`, che non è un problema di credenziali
        ma "questa spedizione per me non esiste ancora" (BRT, 07/12/2026).
        È la stessa asimmetria del resto: con DHL l'AWB esiste appena
        emesso, con BRT la spedizione diventa reale quando parte."""
        try:
            risposta = brt.traccia_spedizione(tracking_number)
        except (brt.BRTConfigError, brt.BRTAPIError) as exc:
            if getattr(exc, "code", None) == brt.CODICE_PARAM_MANCANTE:
                raise CorriereError(
                    "Spedizione non ancora confermata da BRT: il tracciamento compare "
                    "dopo che la filiale ha registrato il borderò, di norma la sera del ritiro",
                    status_code=404,
                ) from exc
            raise _tradotto(exc) from exc
        return _tracciamento(risposta)
