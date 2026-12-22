import dataclasses
import datetime
import os
import re

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from app import bordero_brt, chiusure, corrieri, db
from app.routers.cartonizzazioni import _cartonize_ordine_reale, _stato_colli

router = APIRouter()


class SpedizioneResponse(BaseModel):
    id: str
    order_number: str
    # Altri ordini dello stesso destinatario consolidati in questa unica
    # spedizione DHL (vuoto per le spedizioni a ordine singolo, che
    # restano il caso normale) — vedi sql/spedizioni_consolidate.sql.
    ordini_aggregati: list[str] = []
    # None nel caso normale (pesi dalla cartonizzazione); valorizzato se
    # il reparto ha dichiarato a mano i pacchi reali — vedi
    # sql/spedizioni_colli_dichiarati.sql.
    colli_dichiarati: list[dict] | None = None
    #: Destinazione REALMENTE inviata al corriere all'emissione, congelata
    #: nella riga: nome (insegna se c'è), indirizzo, cap, città, provincia,
    #: paese ISO2, telefono, email, contatto. Non si rilegge da `customers`,
    #: che nel frattempo può essere cambiata — caso reale GLI AMICI DEL GALLI,
    #: partita per TURATE e che da anagrafica oggi "risulta" diretta a SARONNO.
    #: None sulle spedizioni emesse prima del 22/12/2026: lì non lo sappiamo, e
    #: chi legge deve ricadere sull'anagrafica sapendo che potrebbe mentire.
    destinazione: dict | None = None
    corriere: str
    stato: str
    product_code: str | None
    pesi_scatoloni_kg: list[float]
    prezzo_stimato_eur: float | None
    shipment_tracking_number: str | None
    tracking_url: str | None
    dispatch_confirmation_number: str | None
    errore: str | None
    # Importo deciso a mano al posto del calcolato (vedi
    # sql/spedizioni_contrassegno_forzato.sql): None nel caso normale.
    contrassegno_forzato_eur: float | None = None
    creata_at: str
    confermata_at: str | None
    ritirata_at: str | None
    contrassegno_eur: float | None = None
    # Segnalazioni per chi guarda la bozza prima di confermare: non
    # bloccano niente, valorizzate solo alla creazione (vedi
    # _avvisi_bozza). Vuote nel caso normale.
    avvisi: list[str] = []

# customers.country nel DB del Portal è incoerente: alcuni clienti hanno il
# nome esteso ("Italia", 109 su 166 attivi), altri già il codice ISO2 ("IT",
# 58 su 166), altri il nome esteso di un altro paese ("Svezia"). MyDHL API
# vuole sempre ISO2. Mappa minima per i nomi estesi noti: si estende quando
# arrivano nuovi paesi reali.
PAESE_ISO2 = {"italia": "IT", "svezia": "SE"}

# customers.shipping_address ha due formati osservati sul DB reale:
# "Via Rossi 1, 18035" (CAP in coda) e "NOME VIA STRADA N 20900 CITTÀ (PROV)"
# (CAP in mezzo, seguito da città/provincia — 12 clienti su 166 attivi,
# es. "DROGHERIA CIRLA VIA ZUCCHI 14 20900 MONZA (MB)"). Cerca un token di
# 5 cifre isolato ovunque nella stringa, non solo in coda.
CAP_RE = re.compile(r"(?<!\d)(\d{5})(?!\d)")


def _estrai_cap(indirizzo: str) -> str:
    match = CAP_RE.search(indirizzo or "")
    if not match:
        raise HTTPException(
            status_code=422,
            detail=f"CAP non trovato nell'indirizzo: {indirizzo!r}",
        )
    return match.group(1)


def _cap_destinatario(destinatario: dict) -> str:
    """customers.cap (colonna dedicata, aggiunta 04/09/2026) se
    valorizzata; altrimenti fallback sul parsing di shipping_address —
    resta utile per i pochi clienti non ancora coperti dal backfill."""
    return destinatario.get("cap") or _estrai_cap(destinatario["indirizzo"])


def _destinazione(destinatario: dict) -> tuple[str, str, str]:
    """CAP, città e provincia da mandare al corriere — (cap, citta, prov):
    quelli di `customers` (cap/city/province), col CAP preso da
    shipping_address solo se la colonna è vuota (vedi _cap_destinatario).

    Fra il 28/10 e il 28/11/2026 qui c'era una regola in più: quando da
    shipping_address si leggeva una destinazione completa che differiva
    dall'anagrafica SIA per città SIA per CAP, si prendeva quella. Era
    stata scritta su un caso solo — GLI AMICI DEL GALLI
    (IMPORT-DMLAB-20261027-01): via di Saronno (VA) in shipping_address,
    Turate (CO) in anagrafica, due comuni e due province. **Quella regola
    sbagliava, e l'utente l'ha corretta il 28/11/2026: la merce va a
    TURATE**, cioè all'anagrafica, e il Saronno scritto nell'indirizzo è
    il dato vecchio.

    Perché la rimuovemmo invece di invertirla: la differenza fra due campi
    dice che uno dei due è sbagliato, non QUALE — e quando una destinazione
    davvero non è quella dell'anagrafica, è un dato da **dichiarare**, non
    da indovinare.

    Dal 07/12/2026 il posto dove dichiararla esiste: `customers.shipping_cap`
    / `shipping_city` / `shipping_province` (migration 016 del Portal).
    Quando sono valorizzati **vincono sull'anagrafica** e non si guarda più
    il testo libero. Dove sono NULL il comportamento resta quello di prima.

    Il caso che ha chiuso la questione è proprio GLI AMICI DEL GALLI, e ci
    ha dato torto due volte: il 28/11 l'utente aveva confermato Turate, il
    07/12 ha dichiarato **Saronno (VA)** — e nel frattempo la spedizione
    AWB 3027588550 (443,52 € in contrassegno) aveva collezionato due
    tentativi di consegna falliti a Turate, "no response at Consignee
    address". Non è un'euristica che mancava: era un dato che nessuno aveva
    un posto per scrivere."""
    dichiarata_cap = (destinatario.get("shipping_cap") or "").strip()
    dichiarata_citta = (destinatario.get("shipping_city") or "").strip()
    dichiarata_prov = (destinatario.get("shipping_province") or "").strip()
    if dichiarata_cap and dichiarata_citta:
        return (dichiarata_cap, dichiarata_citta, dichiarata_prov)
    return (
        _cap_destinatario(destinatario),
        (destinatario.get("citta") or "").strip(),
        (destinatario.get("provincia") or "").strip(),
    )


def _destinazione_corriere(destinatario: dict) -> corrieri.Destinazione:
    """Il nostro dict destinatario tradotto in quello che un corriere vuole:
    via ripulita da CAP/città, paese in ISO2, e l'insegna già risolta — se il
    punto di consegna ha un'insegna diversa dalla ragione sociale, va
    quella sull'etichetta (è quella scritta sulla vetrina) e il nome
    anagrafico resta come persona di riferimento, vedi
    sql/destinatario_insegna.sql."""
    cap, citta, prov = _destinazione(destinatario)
    nome_anagrafico = destinatario["nome"]
    insegna = destinatario.get("insegna")
    return corrieri.Destinazione(
        nome=insegna or nome_anagrafico,
        contatto=nome_anagrafico if insegna else None,
        indirizzo=_indirizzo_spedizione(destinatario["indirizzo"]),
        cap=cap, citta=citta, provincia=prov,
        paese=_iso2(destinatario["paese"]),
        email=destinatario.get("email") or "",
        telefono=destinatario.get("telefono") or "",
    )


# Prefissi di via noti, per tagliare via il nome azienda quando precede la
# via nel formato "NOME VIA STRADA N CAP CITTÀ (PROV)" (vedi commento sopra
# CAP_RE). Elenco minimo, esteso quando emerge un caso reale non coperto.
_PREFISSI_VIA = (
    "via", "viale", "v.le", "corso", "c.so", "piazza", "p.zza", "p.za",
    "vicolo", "largo", "strada", "s.da", "c.da", "contrada", "località",
    "localita", "loc.", "frazione", "fraz.", "lungomare", "lungarno",
)


def _indirizzo_spedizione(indirizzo: str) -> str:
    """Solo la via, ripulita da CAP/città/provincia ed eventuale nome
    azienda in testa — MyDHL API vuole addressLine1 lungo al massimo 45
    caratteri, ma customers.shipping_address è testo libero con tutto
    insieme (es. "STELMOKA VIA VITTORIO EMANUELE II 11/13 20842 BESANA IN
    BRIANZA (MB)", 68 caratteri: 422 "expected maxLength: 45, actual: 68"
    da DHL su IMPORT-DMLAB-20260629-01, 15/09/2026). Troncamento finale a
    45 come rete di sicurezza, anche se l'estrazione qui sopra fallisse."""
    grezzo = (indirizzo or "").strip()
    match = CAP_RE.search(grezzo)
    prima_del_cap = (grezzo[: match.start()] if match else grezzo).strip(" ,")

    parole = prima_del_cap.split()
    for i, parola in enumerate(parole):
        if parola.strip(".").lower() in _PREFISSI_VIA:
            prima_del_cap = " ".join(parole[i:])
            break

    return (prima_del_cap or grezzo)[:45].strip()


def _iso2(paese: str) -> str:
    paese_pulito = (paese or "").strip()
    if len(paese_pulito) == 2 and paese_pulito.isalpha():
        return paese_pulito.upper()
    codice = PAESE_ISO2.get(paese_pulito.lower())
    if codice is None:
        raise HTTPException(
            status_code=422,
            detail=f"Paese '{paese}' non mappato a un codice ISO2 (vedi PAESE_ISO2 in spedizioni.py)",
        )
    return codice


def _prossima_data_spedizione() -> str:
    """Oggi, o il prossimo giorno feriale se oggi è sabato/domenica — DHL
    risponde 404 "product not available for the requested pickup date" su
    /rates e /shipments per una data di weekend (nessun ritiro festivi
    italiani: da rivedere se emerge un caso reale)."""
    giorno = datetime.date.today()
    while giorno.weekday() >= 5:
        giorno += datetime.timedelta(days=1)
    return giorno.isoformat()


def _ordine_e_destinatario(order_number: str) -> tuple[dict, dict]:
    ordine = db.fetch_order(order_number)
    if ordine is None:
        raise HTTPException(status_code=404, detail=f"Ordine {order_number} non trovato")
    return ordine, db.fetch_destinatario(order_number)


def _contrassegno_eur(order_number: str, ordine: dict) -> float | None:
    """Importo da richiedere in contrassegno alla consegna, o None se
    l'ordine è già pagato in anticipo. Stessa logica della vista Ordini del
    Portal (CASE WHEN payment_advance_discount THEN 'Anticipo' ELSE
    'Contrassegno' END, confermata dall'utente 18/09/2026): nessuna colonna
    dedicata "modalità di pagamento", solo questi due casi — NULL si
    comporta come False (contrassegno). L'adapter del corriere aggiunge il
    servizio contrassegno (KB) sulla spedizione, così il corriere non
    rilascia la merce senza prima incassare."""
    if ordine["payment_advance_discount"]:
        return None
    if ordine["grand_total"] is None:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Ordine {order_number} non pagato in anticipo (contrassegno) ma senza grand_total: "
                "impossibile determinare l'importo da richiedere alla consegna"
            ),
        )
    return ordine["grand_total"]


def _vieta_tassativa_con_contrassegno(product_code: str | None, contrassegno_eur: float | None) -> None:
    """Il contrassegno (servizio KB) NON è disponibile sul prodotto della
    tassativa: DHL risponde 400 / codice 7008 "Special Service Code 'KB' is
    not available between this origin and destination" — verificato su
    VERDE PISTACCHIO il 28/11/2026, bozza finita 'fallita'. Le due cose si
    escludono, quindi conviene dirlo prima di provare a emettere l'etichetta
    invece di scoprirlo dall'errore di DHL."""
    if product_code == PRODOTTO_TASSATIVA and contrassegno_eur is not None:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Contrassegno ({contrassegno_eur:.2f} EUR) e consegna tassativa 12:00 "
                f"(prodotto {PRODOTTO_TASSATIVA}) non sono compatibili: DHL non offre il servizio "
                "contrassegno su quel prodotto (errore 7008). Scegliere: contrassegno col prodotto "
                "standard N, oppure tassativa senza contrassegno."
            ),
        )


# Codici EasyFatt del contributo spese di spedizione: `SP` è quello in uso
# (10,00 € di norma, ma l'importo varia fino a 305,00 €), `SPEX` è un
# secondo codice visto su tre fatture del 2025 (Nobili Egoisti).
SKU_SPESE_TRASPORTO = ("SP", "SPEX")


def _avvisi_bozza(
    ordini: list[dict], contrassegno_eur: float | None, destinatario: dict | None = None,
) -> list[str]:
    """Segnalazioni da mostrare a chi guarda la bozza, senza bloccare.

    Contrassegno senza riga spese di trasporto: il contributo spese nasce
    spesso in fattura invece che nell'ordine, e il corriere incassa il
    totale dell'ORDINE. Caso reale BARRA DANILO (ORD-20261008-8964,
    12/10/2026): ordine 117,48 € senza riga trasporto, fattura 129,68 €
    con `SP` 10,00 al 22% — 12,20 € che DHL non ha incassato e che non si
    recuperano a spedizione ritirata. `SP` è ordinabile a portale (attivo,
    10,00 €, categoria VARIE) e l'import agente lo genera con
    `--transport=N`: quando la riga c'è, grand_total la comprende e il
    contrassegno torna da solo.

    Consegna in un giorno di chiusura: `customers.closed_days` dice quando
    il negozio è chiuso, 54 clienti su 239 ce l'hanno — e nessuno lo
    leggeva. Misurato il 14/12/2026: otto consegne richieste in un giorno
    di chiusura e sette avvenute, fra cui FIORAVANZO ALESSANDRO, chiuso il
    mercoledì, consegnato mercoledì 28 ottobre. Vedi app/chiusure.py.

    Avvisi e non blocchi di proposito: un ordine può legittimamente non
    avere spese di trasporto, e un cliente può aver chiesto apposta la
    consegna nel giorno di chiusura perché quel giorno c'è comunque
    qualcuno. Un blocco produrrebbe righe `SP` a zero messe solo per far
    passare il controllo."""
    avvisi: list[str] = []

    if destinatario and destinatario.get("giorni_chiusura"):
        for ordine in ordini:
            consegna = ordine.get("data_consegna")
            if isinstance(consegna, str):
                consegna = datetime.date.fromisoformat(consegna)
            avviso = chiusure.avviso_consegna(destinatario["giorni_chiusura"], consegna)
            if avviso:
                avvisi.append(avviso)
                break

    if contrassegno_eur is None:
        return avvisi
    for ordine in ordini:
        for riga in ordine["righe"]:
            if riga["sku"].strip().upper() in SKU_SPESE_TRASPORTO:
                return avvisi
    numeri = ", ".join(o["order_number"] for o in ordini)
    return avvisi + [
        f"Contrassegno di {contrassegno_eur:.2f} € su un ordine senza riga spese di trasporto "
        f"({numeri}): se in fattura compare il contributo spese (codice SP), il corriere incasserà "
        "meno del fatturato. Controllare la fattura prima di confermare, e in caso usare "
        "contrassegno_eur per forzare l'importo giusto."
    ]


def _pesi_scatoloni_kg(order_number: str, ordine: dict) -> list[float]:
    """Usa SEMPRE _cartonize_ordine_reale (colli misti manuali inclusi):
    cartonize_order() diretta ignora i colli misti registrati per l'ordine
    e sottostima peso/numero scatoloni della spedizione DHL reale — bug
    scoperto il 18/09/2026 preparando ORD-20260505-4944 (VP01/VP02/VP04/
    VP05/VP06 non hanno un PEZZI_PER_COLLO proprio, quindi senza i colli
    misti finivano silenziosamente in non_censiti e sparivano dal peso)."""
    cartonizzazione = _cartonize_ordine_reale(order_number, ordine["righe"])
    if cartonizzazione["n_scatoloni"] == 0:
        raise HTTPException(status_code=422, detail="Nessuno scatolone: ordine senza prodotti censiti")
    return [round(c["peso_g"] / 1000, 3) for c in cartonizzazione["scatoloni"]]


def _quota(destinatario: dict, pesi_kg: list[float], data_iso: str,
           corriere: str | None = None) -> dict:
    try:
        return corrieri.per_nome(corriere).quota(
            _destinazione_corriere(destinatario), pesi_kg, data_iso,
        )
    except corrieri.CorriereError as exc:
        if exc.status_code is None:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        # Il nome del corriere nel dettaglio, non "dhl": con due corrieri un
        # errore etichettato col nome sbagliato manda a cercare il guasto
        # dalla parte sbagliata (visto sulla prima quotazione BRT reale,
        # 13/12/2026, dove il messaggio diceva dhl_payload).
        raise HTTPException(
            status_code=502,
            detail={
                "corriere": corrieri.per_nome(corriere).nome,
                "status": exc.status_code,
                "messaggio": str(exc),
                "payload": exc.payload,
            },
        ) from exc


# Prodotto DHL per la consegna TASSATIVA entro mezzogiorno.
#
# SOSPESO dal 09/12/2026 per decisione del titolare: "è stato un fallimento
# totale, spediamo tutto N, andava meglio". Il dato gli dà ragione — delle
# nove tassative 12:00 emesse ne sono state rispettate TRE, con 449,84 € di
# trasporto di cui ~110,64 € di solo supplemento orario, e STELMOKA è
# arrivata in ritardo nonostante il servizio garantito. Più in generale: i
# servizi a orario spostano l'ora dentro la giornata, non la giornata — ce
# l'ha confermato BRT (07/12) parlando dei propri, e vale anche per DHL.
#
# Non è cancellato ma sospeso: per riattivarlo basta rimettere
# TASSATIVA_SOSPESA = False. La costante del prodotto resta perché serve a
# riconoscere e rifiutare le bozze vecchie ancora in piedi.
PRODOTTO_TASSATIVA = "1"
TASSATIVA_SOSPESA = True


def _scegli_prodotto(
    risposta_dhl: dict, product_code: str | None = None, tassativa: bool = False,
) -> tuple[str, float | None]:
    """EXPRESS DOMESTIC standard di default (il prodotto giusto per noi,
    vedi email Alessandro Menna 31/08); altrimenti il primo prodotto
    restituito. La risposta /rates può contenere prodotti non pertinenti
    (es. MEDICAL EXPRESS) — non va preso il primo alla cieca.

    product_code: forza un prodotto diverso, e serve per le **consegne
    tassative** — "DOM EXPRESS DOMESTIC 12:00", codice "1", che consegna
    entro mezzogiorno invece che entro le 23:59 (richiesta dell'utente per
    VINI & TAVOLA, 26/11/2026; su Cremona costa 86,23 € contro 67,55).
    La disponibilità dipende dalla LOCALITÀ: /rates restituisce solo i
    prodotti serviti per quel CAP, quindi un codice non presente va
    rifiutato qui con l'elenco di quelli validi — se lo si mandasse a
    /shipments, DHL risponderebbe 404 "product not available" e la
    spedizione nascerebbe fallita senza spiegare perché."""
    prodotti = risposta_dhl.get("products", [])
    if not prodotti:
        raise HTTPException(status_code=502, detail="MyDHL API non ha restituito nessun prodotto")
    if product_code == PRODOTTO_TASSATIVA and TASSATIVA_SOSPESA:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Consegna tassativa 12:00 (prodotto {PRODOTTO_TASSATIVA}) sospesa dal 09/12/2026: "
                "su nove spedizioni ne sono state rispettate tre, e il supplemento orario non ha "
                "anticipato la giornata di consegna. Usare lo standard N."
            ),
        )
    if product_code:
        scelto = next((p for p in prodotti if p["productCode"] == product_code), None)
        if scelto is None:
            disponibili = ", ".join(f'{p["productCode"]} ({p["productName"]})' for p in prodotti)
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Prodotto '{product_code}' non disponibile per questa destinazione. "
                    f"Disponibili: {disponibili}"
                ),
            )
    elif tassativa and not TASSATIVA_SOSPESA:
        # Regola del titolare (28/11/2026), SOSPESA dal 09/12: chi pagava con
        # bonifico anticipato "si premiava" con la consegna entro mezzogiorno
        # dove c'era. Vedi TASSATIVA_SOSPESA per il motivo.
        scelto = next(
            (p for p in prodotti if p["productCode"] == PRODOTTO_TASSATIVA),
            next((p for p in prodotti if p["productName"] == "EXPRESS DOMESTIC"), prodotti[0]),
        )
    else:
        scelto = next((p for p in prodotti if p["productName"] == "EXPRESS DOMESTIC"), prodotti[0])
    prezzo = next((pr["price"] for pr in scelto.get("totalPrice", []) if pr["currencyType"] == "BILLC"), None)
    return scelto["productCode"], prezzo


@router.post("/spedizioni/valida/{order_number}")
def valida_spedizione(order_number: str) -> dict:
    """Quota la spedizione di un ordine reale via MyDHL API (POST /rates) —
    nessuna spedizione viene creata, nessuna etichetta emessa: è la
    "bozza" emulata. Combina cartonizzazione (pesi scatoloni) e indirizzo
    cliente da DB."""
    ordine, destinatario = _ordine_e_destinatario(order_number)
    pesi_kg = _pesi_scatoloni_kg(order_number, ordine)
    risposta_dhl = _quota(destinatario, pesi_kg, _prossima_data_spedizione())
    return {
        "order_number": order_number,
        "n_scatoloni": len(pesi_kg),
        "pesi_scatoloni_kg": pesi_kg,
        "contrassegno_eur": _contrassegno_eur(order_number, ordine),
        "dhl": risposta_dhl,
    }


def _valida_consolidamento(capofila: str, ordini_aggregati: list[str]) -> None:
    """Controlli obbligatori prima di consolidare più ordini in un'unica
    spedizione DHL (vedi sql/spedizioni_consolidate.sql). Solleva 409/422
    se il consolidamento non è lecito: una spedizione unica significa UNA
    etichetta, UN indirizzo e UN ritiro, quindi gli ordini devono essere
    dello stesso cliente e partire insieme."""
    if len(set(ordini_aggregati)) != len(ordini_aggregati):
        raise HTTPException(status_code=422, detail="ordini_aggregati contiene duplicati")
    if capofila in ordini_aggregati:
        raise HTTPException(
            status_code=422,
            detail=f"L'ordine capofila {capofila} non va ripetuto in ordini_aggregati",
        )

    tutti = [capofila, *ordini_aggregati]
    dati = db.fetch_dati_consolidamento(tutti)
    trovati = {d["order_number"] for d in dati}
    mancanti = [o for o in tutti if o not in trovati]
    if mancanti:
        raise HTTPException(status_code=404, detail=f"Ordini non trovati: {', '.join(mancanti)}")

    # Stesso cliente: si confronta customer_id, non il nome azienda —
    # vedi db.fetch_dati_consolidamento per il perché.
    clienti = {d["customer_id"] for d in dati}
    if len(clienti) > 1:
        raise HTTPException(
            status_code=422,
            detail=(
                "Gli ordini da consolidare non sono dello stesso cliente: una spedizione "
                "unica ha un solo destinatario. Ordini: "
                + ", ".join(f"{d['order_number']} (cliente {d['customer_id']})" for d in dati)
            ),
        )

    date = {d["data_consegna"] for d in dati}
    if len(date) > 1:
        raise HTTPException(
            status_code=422,
            detail=(
                "Gli ordini da consolidare hanno date di consegna diverse ("
                + ", ".join(f"{d['order_number']}: {d['data_consegna']}" for d in dati)
                + "): una spedizione unica parte in un solo giorno"
            ),
        )

    # Un ordine già in viaggio (o con una bozza aperta) non può essere
    # assorbito in una nuova spedizione: si pagherebbe due volte lo stesso
    # ordine, o si lascerebbe una bozza orfana.
    for ordine_numero in tutti:
        esistente = db.fetch_ultima_spedizione_per_ordine(ordine_numero)
        if esistente is not None and esistente["stato"] in ("bozza", "confermata", "ritirata"):
            raise HTTPException(
                status_code=409,
                detail=(
                    f"L'ordine {ordine_numero} ha già una spedizione in stato "
                    f"'{esistente['stato']}' (id {esistente['id']}): annullarla prima di "
                    "consolidarlo in una nuova spedizione"
                ),
            )


def _pesi_e_riferimenti(ordini: list[str]) -> tuple[list[float], list[str]]:
    """Pesi di tutti gli scatoloni degli ordini indicati, con accanto
    l'ordine di appartenenza di ciascun collo (liste parallele). Per una
    spedizione consolidata i colli dei vari ordini restano colli distinti:
    non si rimescola la cartonizzazione, si somma solo ciò che parte
    insieme — così ogni collo può portare il riferimento del proprio
    ordine sull'etichetta del corriere (vedi corrieri/adapter_dhl.py)."""
    pesi: list[float] = []
    riferimenti: list[str] = []
    for order_number in ordini:
        ordine = db.fetch_order(order_number)
        if ordine is None:
            raise HTTPException(status_code=404, detail=f"Ordine {order_number} non trovato")
        pesi_ordine = _pesi_scatoloni_kg(order_number, ordine)
        pesi += pesi_ordine
        riferimenti += [order_number] * len(pesi_ordine)
    return pesi, riferimenti


def _contrassegno_totale(ordini: list[str]) -> float | None:
    """Contrassegno complessivo di una spedizione: somma degli importi
    degli ordini che lo prevedono, None se sono tutti già pagati. Il
    corriere riscuote una volta sola alla consegna, quindi su una
    spedizione consolidata deve riscuotere il TOTALE — chiedere solo
    l'importo del capofila significherebbe consegnare merce non pagata."""
    importi = []
    for order_number in ordini:
        ordine = db.fetch_order(order_number)
        if ordine is None:
            raise HTTPException(status_code=404, detail=f"Ordine {order_number} non trovato")
        importo = _contrassegno_eur(order_number, ordine)
        if importo is not None:
            importi.append(importo)
    return round(sum(importi), 2) if importi else None


class ColloDichiarato(BaseModel):
    """Un pacco FISICO realmente spedito, dichiarato dal reparto quando
    l'impacchettamento reale non segue la regola dei 6 posti."""
    peso_kg: float
    # Ordini la cui merce è dentro questo pacco: finiscono come
    # riferimenti sull'etichetta DHL del collo. Più di uno quando il
    # pacco contiene merce di ordini diversi (spedizione consolidata).
    ordini: list[str]


def _valida_colli_dichiarati(
    colli: list[ColloDichiarato], ordini_spedizione: list[str], peso_calcolato_kg: float,
) -> None:
    """Controlli sui pacchi dichiarati a mano. Qui si sta sostituendo il
    calcolo con un dato umano su una spedizione a costo reale, quindi i
    controlli servono a intercettare gli errori di battitura prima che
    diventino un'etichetta DHL sbagliata."""
    if not colli:
        raise HTTPException(status_code=422, detail="colli_dichiarati non può essere vuoto")
    for i, collo in enumerate(colli, 1):
        if collo.peso_kg <= 0:
            raise HTTPException(status_code=422, detail=f"Collo {i}: peso_kg deve essere positivo")
        if not collo.ordini:
            raise HTTPException(
                status_code=422,
                detail=f"Collo {i}: indicare almeno un ordine (serve per il riferimento sull'etichetta)",
            )
        estranei = [o for o in collo.ordini if o not in ordini_spedizione]
        if estranei:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Collo {i}: gli ordini {', '.join(estranei)} non fanno parte di questa "
                    f"spedizione (ordini della spedizione: {', '.join(ordini_spedizione)})"
                ),
            )

    # Ogni ordine della spedizione deve stare in almeno un pacco: se un
    # ordine non è in nessun collo, la sua merce non risulta spedita da
    # nessuna parte e la sua etichetta non verrebbe stampata.
    coperti = {o for collo in colli for o in collo.ordini}
    scoperti = [o for o in ordini_spedizione if o not in coperti]
    if scoperti:
        raise HTTPException(
            status_code=422,
            detail=f"Nessun collo dichiarato contiene gli ordini: {', '.join(scoperti)}",
        )

    # Il peso totale dichiarato non può scostarsi troppo dal calcolato: un
    # po' di differenza è normale (meno scatoloni = meno tara e carta), ma
    # un fattore 2 è quasi sempre un errore di digitazione, e il peso è
    # ciò su cui DHL fattura.
    peso_dichiarato = sum(c.peso_kg for c in colli)
    if peso_calcolato_kg > 0 and not (
        0.5 * peso_calcolato_kg <= peso_dichiarato <= 1.5 * peso_calcolato_kg
    ):
        raise HTTPException(
            status_code=422,
            detail=(
                f"Peso dichiarato {round(peso_dichiarato, 2)} kg troppo distante dal calcolato "
                f"{round(peso_calcolato_kg, 2)} kg (atteso entro ±50%): verificare i pesi inseriti"
            ),
        )


@router.post("/spedizioni", response_model=SpedizioneResponse)
def crea_bozza_spedizione(
    order_number: str,
    ordini_aggregati: list[str] | None = None,
    colli_dichiarati: list[ColloDichiarato] | None = None,
    product_code: str | None = None,
    contrassegno_eur: float | None = None,
    corriere: str = corrieri.CORRIERE_DEFAULT,
) -> SpedizioneResponse:
    """Crea la bozza (stato 'bozza'): quota via /rates e salva su DB.
    Nessuna chiamata DHL con effetto reale — solo /rates, come /valida.

    ordini_aggregati: altri ordini dello STESSO cliente e con la STESSA
    data di consegna da spedire in un'unica spedizione DHL (un collo
    fisico, un'etichetta, un ritiro) — caso reale STREGATE TEA SHOP con
    due ordini separati, 21/10/2026. order_number fa da capofila; pesi e
    contrassegno della bozza sono quelli di tutti gli ordini insieme.
    Vedi _valida_consolidamento per i controlli applicati.

    product_code: forza un prodotto DHL. Senza, esce sempre lo **standard
    "N"**: dal 09/12/2026 la tassativa 12:00 è SOSPESA (vedi
    TASSATIVA_SOSPESA) e forzare il prodotto "1" viene rifiutato con 422.
    Fino ad allora valeva la regola del titolare del 28/11: contrassegno ->
    "N", anticipato -> tassativa dove il CAP la serviva. Il prodotto va
    deciso ALLA CREAZIONE: una volta emesso
    l'AWB non si cambia più né via API né dal portale — serve l'intervento
    del referente DHL (indicazione DHL del 26/11/2026). Vedi
    _scegli_prodotto per i codici validi per destinazione.

    corriere: 'dhl' o 'brt', scelto **spedizione per spedizione**
    dall'operatore (decisione del titolare, 10/12/2026). Non c'è una regola
    automatica per destinazione, e per ora non può esserci: di BRT
    conosciamo una spedizione sola e **nessuna tariffa** — l'API non espone
    prezzi, quindi una bozza BRT nasce senza prezzo stimato. Scegliere con
    un numero da una parte e niente dall'altra è una scelta informata a
    metà, ed è meglio che l'operatore lo veda invece che una regola decida
    per lui.

    Le due differenze che l'operatore deve conoscere al momento di
    scegliere: con BRT il **ritiro va prenotato a mano** sul sito (niente
    giro fisso, decisione del 08/12), quindi serve un giorno in più; in
    compenso una spedizione BRT si **annulla** finché la merce è da noi,
    mentre l'AWB DHL è irreversibile appena emesso."""
    # Validazione d'ingresso prima di qualunque lettura dal DB: un corriere
    # inesistente o un prodotto chiesto al corriere sbagliato sono errori di
    # chi chiama, e non devono costare una query.
    try:
        corriere = corrieri.per_nome(corriere).nome
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if corriere != "dhl" and product_code:
        raise HTTPException(
            status_code=422,
            detail=f"Il corriere {corriere} non ha prodotti selezionabili: "
                   "il servizio è sempre lo standard",
        )

    aggregati = ordini_aggregati or []
    if aggregati:
        _valida_consolidamento(order_number, aggregati)

    ordine, destinatario = _ordine_e_destinatario(order_number)
    tutti_gli_ordini = [order_number, *aggregati]
    pesi_calcolati, _riferimenti = _pesi_e_riferimenti(tutti_gli_ordini)

    if colli_dichiarati:
        _valida_colli_dichiarati(colli_dichiarati, tutti_gli_ordini, sum(pesi_calcolati))
        pesi_kg = [c.peso_kg for c in colli_dichiarati]
        dichiarati = [c.model_dump() for c in colli_dichiarati]
    else:
        pesi_kg = pesi_calcolati
        dichiarati = None

    # L'importo forzato vince sul calcolato: serve quando l'ordine a
    # sistema è sbagliato e il corriere deve incassare un'altra cifra —
    # caso reale L'ANGOLO DI BARBARA (29/11/2026), grand_total 608,30 €
    # contro 555,50 € da incassare.
    if contrassegno_eur is not None and contrassegno_eur <= 0:
        raise HTTPException(
            status_code=422,
            detail="contrassegno_eur deve essere positivo: per non chiedere nulla al corriere "
                   "si usa payment_advance_discount sull'ordine, non un contrassegno a zero",
        )
    contrassegno = contrassegno_eur or _contrassegno_totale(tutti_gli_ordini)
    if corriere == "dhl":
        _vieta_tassativa_con_contrassegno(product_code, contrassegno)
        risposta = _quota(destinatario, pesi_kg, _prossima_data_spedizione(), corriere)
        product_code, prezzo = _scegli_prodotto(
            risposta, product_code, tassativa=contrassegno is None,
        )
    else:
        # I "prodotti" sono un concetto DHL: su BRT il servizio è sempre lo
        # standard (i loro a orario costano fino al +50% e non anticipano
        # la giornata — detto da BRT il 07/12). La quotazione si chiama
        # lo stesso perché valida la destinazione: un CAP sbagliato va
        # scoperto adesso, non quando l'etichetta è già stampata.
        _quota(destinatario, pesi_kg, _prossima_data_spedizione(), corriere)
        product_code, prezzo = None, None

    bozza = db.crea_spedizione_bozza(
        order_number=order_number, corriere=corriere, product_code=product_code,
        pesi_scatoloni_kg=pesi_kg, prezzo_stimato_eur=prezzo,
        ordini_aggregati=aggregati, colli_dichiarati=dichiarati,
        contrassegno_forzato_eur=contrassegno_eur,
    )
    ordini_bozza = [ordine, *(db.fetch_order(n) for n in aggregati)]
    return SpedizioneResponse(
        **bozza,
        contrassegno_eur=contrassegno,
        avvisi=_avvisi_bozza([o for o in ordini_bozza if o], contrassegno, destinatario),
    )


@router.post("/spedizioni/ritiro-a-mano/{order_number}", response_model=SpedizioneResponse)
def registra_ritiro_a_mano(
    order_number: str,
    ordini_aggregati: list[str] | None = None,
    colli_non_confermati_ok: bool = False,
) -> SpedizioneResponse:
    """Registra l'uscita della merce SENZA corriere: il cliente passa a
    ritirarla in sede (caso reale UNIGROUP S.P.A., 09/11/2026). Nessuna
    chiamata DHL di nessun tipo — né quotazione né creazione né pickup —
    quindi nessun costo e niente da confermare in due passi: la riga nasce
    già in stato 'ritirata' con corriere 'ritiro_a_mano' (vedi
    sql/spedizioni_ritiro_a_mano.sql).

    Serve comunque una riga di spedizione: senza, l'ordine resta per
    sempre "non iniziato" nell'elenco, indistinguibile da quelli ancora
    da lavorare. I pesi vengono dalla cartonizzazione, così il peso
    uscito dalla sede resta registrato anche senza corriere.

    colli_non_confermati_ok: il gate sui colli confermati a fine linea
    vale anche qui (non si dichiara uscita merce che è ancora sul tavolo),
    ma a differenza della conferma DHL è superabile: quando la merce è
    già stata caricata e nessuno ha scansionato i colli, il fatto è
    avvenuto e registrarlo è meglio che lasciare l'ordine aperto. Va
    chiesto esplicitamente, non è il default."""
    aggregati = ordini_aggregati or []
    if aggregati:
        _valida_consolidamento(order_number, aggregati)

    tutti_gli_ordini = [order_number, *aggregati]
    for ordine_numero in tutti_gli_ordini:
        esistente = db.fetch_ultima_spedizione_per_ordine(ordine_numero)
        if esistente is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"L'ordine {ordine_numero} ha già una spedizione in stato "
                    f"'{esistente['stato']}' (corriere {esistente['corriere']}): "
                    "un ritiro a mano si registra solo su un ordine senza spedizione"
                ),
            )
        if not colli_non_confermati_ok:
            stato_colli = _stato_colli(ordine_numero)
            if not stato_colli.completo:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"Colli non ancora tutti confermati a fine linea per l'ordine "
                        f"{ordine_numero}: mancano {stato_colli.mancanti} su {stato_colli.n_totale}. "
                        "Se la merce è già stata ritirata, ripetere con colli_non_confermati_ok=true"
                    ),
                )

    pesi_kg, _riferimenti = _pesi_e_riferimenti(tutti_gli_ordini)
    spedizione = db.crea_spedizione_ritiro_a_mano(
        order_number=order_number, pesi_scatoloni_kg=pesi_kg, ordini_aggregati=aggregati,
    )
    return SpedizioneResponse(**spedizione, contrassegno_eur=_contrassegno_totale(tutti_gli_ordini))


class OrdineConsolidabile(BaseModel):
    order_number: str
    data_consegna: str | None
    n_colli: int


@router.get("/spedizioni/consolidabili/{order_number}", response_model=list[OrdineConsolidabile])
def ordini_consolidabili(order_number: str) -> list[OrdineConsolidabile]:
    """Altri ordini che si possono spedire nella stessa spedizione DHL di
    questo (stesso cliente, stessa data di consegna, nessuna spedizione
    già aperta) — vedi POST /spedizioni con ordini_aggregati. Lista vuota
    nel caso normale di un cliente con un solo ordine in partenza.
    Sola lettura, nessun effetto."""
    risultato = []
    for candidato in db.fetch_ordini_consolidabili(order_number):
        ordine = db.fetch_order(candidato["order_number"])
        if ordine is None:
            continue
        cartonizzazione = _cartonize_ordine_reale(candidato["order_number"], ordine["righe"])
        risultato.append(OrdineConsolidabile(
            order_number=candidato["order_number"],
            data_consegna=candidato["data_consegna"],
            n_colli=cartonizzazione["n_scatoloni"],
        ))
    return risultato


class RigaElenco(BaseModel):
    order_number: str
    cliente: str
    data_consegna: str | None
    n_colli: int
    colli_confermati: int
    colli_completo: bool
    spedizione_stato: str  # 'non_iniziata' | 'bozza' | 'confermata' | 'ritirata' | 'fallita'
    spedizione_id: str | None
    # Valorizzato solo se questo ordine viaggia in una spedizione
    # CONSOLIDATA di cui NON è il capofila: contiene il numero d'ordine
    # capofila, così il reparto vede che la merce parte già (sotto
    # un'altra spedizione) invece di credere che manchi.
    spedizione_capofila: str | None = None
    # False se l'ordine NON passa il filtro "in prenotazione" del reparto
    # (status submitted + Opportunity in CRM): valorizzato solo dalla
    # vista per gruppi, dove un ordine fuori filtro va mostrato segnalato
    # invece di sparire. Nella vista per date non capita: il filtro è
    # nella query stessa.
    in_prenotazione: bool = True


@router.get("/spedizioni/elenco-per-ordini", response_model=list[RigaElenco])
def elenco_per_ordini(order_numbers: str) -> list[RigaElenco]:
    """Come /spedizioni/elenco ma su un elenco ESPLICITO di ordini
    (separati da virgola), invece che su una finestra di date. Serve ai
    cartelloni per gruppi di uscita, quando il raggruppamento deciso a
    monte (piano di chiusura miniMRP) non coincide con le
    requested_delivery_date registrate sul Portal e quindi non è
    ricavabile da un intervallo.

    Gli ordini che non passano il filtro "in prenotazione" sono
    restituiti con in_prenotazione=false invece di essere esclusi: sul
    cartellone vanno segnalati, non fatti sparire. Gli ordini inesistenti
    non compaiono. Sola lettura, nessun effetto."""
    numeri = [n.strip() for n in order_numbers.split(",") if n.strip()]
    if not numeri:
        raise HTTPException(status_code=422, detail="order_numbers vuoto")
    if len(numeri) > 200:
        raise HTTPException(status_code=422, detail="troppi ordini in una sola richiesta (max 200)")

    righe = []
    for ordine in db.fetch_elenco_per_ordini(numeri):
        cartonizzazione = _cartonize_ordine_reale(ordine["order_number"], ordine["righe"])
        n_colli = cartonizzazione["n_scatoloni"]
        confermati = ordine["colli_confermati"]
        spedizione = ordine["spedizione"]
        righe.append(RigaElenco(
            order_number=ordine["order_number"],
            cliente=ordine["cliente"],
            data_consegna=ordine.get("data_consegna"),
            n_colli=n_colli,
            colli_confermati=len(confermati),
            colli_completo=n_colli > 0 and len(confermati) >= n_colli,
            spedizione_stato=spedizione["stato"] if spedizione else "non_iniziata",
            spedizione_id=spedizione["id"] if spedizione else None,
            spedizione_capofila=(
                spedizione["order_number"]
                if spedizione and spedizione["order_number"] != ordine["order_number"]
                else None
            ),
            in_prenotazione=ordine["in_prenotazione"],
        ))
    return righe



@router.get("/spedizioni/elenco", response_model=list[RigaElenco])
def elenco_spedizioni(
    data_da: datetime.date | None = None, data_a: datetime.date | None = None,
) -> list[RigaElenco]:
    """Vista d'insieme, sola lettura: tutti gli ordini "in prenotazione" nel
    periodo (default: oggi + 13 giorni, due settimane), con lo stato dei
    colli scansionati e della spedizione — se esiste già una bozza/una
    conferma. Nessuna azione qui: solo per farsi un'idea di cosa c'è da
    processare, prima di agire con le chiamate dedicate."""
    oggi = datetime.date.today()
    data_da = data_da or oggi
    data_a = data_a or (oggi + datetime.timedelta(days=13))
    if data_a < data_da:
        raise HTTPException(status_code=422, detail="data_a precedente a data_da")

    righe = []
    for ordine in db.fetch_elenco_spedizioni(data_da, data_a):
        cartonizzazione = _cartonize_ordine_reale(ordine["order_number"], ordine["righe"])
        n_colli = cartonizzazione["n_scatoloni"]
        confermati = ordine["colli_confermati"]
        spedizione = ordine["spedizione"]
        righe.append(RigaElenco(
            order_number=ordine["order_number"],
            cliente=ordine["cliente"],
            data_consegna=ordine.get("data_consegna"),
            n_colli=n_colli,
            colli_confermati=len(confermati),
            colli_completo=n_colli > 0 and len(confermati) >= n_colli,
            spedizione_stato=spedizione["stato"] if spedizione else "non_iniziata",
            spedizione_id=spedizione["id"] if spedizione else None,
            spedizione_capofila=(
                spedizione["order_number"]
                if spedizione and spedizione["order_number"] != ordine["order_number"]
                else None
            ),
        ))
    return righe


class EventoTracking(BaseModel):
    data: str
    descrizione: str


class RigaTracking(BaseModel):
    order_number: str
    #: None quando la spedizione non ha un ordine nel Portal (caso reale
    #: SHOPIFY-1016): `spedizioni` non porta snapshot del destinatario,
    #: quindi il nome non ce l'abbiamo. Si dice che non c'e', non si
    #: inventa - un nome messo a caso in una lista operativa diventa il
    #: nome con cui qualcuno cerca il pacco.
    cliente: str | None
    data_consegna: str | None
    stato: str  # 'confermata' | 'ritirata' (FSM nostra, non del corriere)
    # Con quale corriere è partita QUESTA spedizione: va mostrato, perché
    # cambia cosa significano gli stati e cosa si può fare dopo.
    corriere: str
    shipment_tracking_number: str
    # Segnacolli per collo, uno per scatolone. Con BRT sono gli UNICI
    # riferimenti utili: `shipment_tracking_number` li' e' il
    # `trackingByParcelID` a 15 cifre, cioe' il segnacollo troncato delle
    # ultime 3 (033030019530003 sta a 033030019530003305) — un numero che
    # non e' stampato su nessuna etichetta e che la pagina pubblica BRT non
    # accetta. Questi invece sono quelli che il reparto legge sull'etichetta
    # e gli unici che `GET /tracking/parcelID` riconosce. DHL non li
    # valorizza: li' il riferimento e' l'AWB.
    numeri_colli: list[str] = []
    dispatch_confirmation_number: str | None
    tracking_url: str | None
    stato_corriere: str | None
    consegna_stimata: str | None
    # Peso dichiarato da noi e peso rilevato dal corriere, accanto: lo
    # scarto è ciò su cui il corriere fattura, e un peso rilevato MOLTO più basso del
    # dichiarato è il segnale di un collo partito incompleto.
    peso_dichiarato_kg: float | None = None
    peso_rilevato_kg: float | None = None
    scarto_peso_kg: float | None = None
    eventi: list[EventoTracking]
    errore: str | None
    # True quando DHL risponde 404 "No data found": il tracking di quella
    # spedizione non esiste più (o non è mai esistito) e non esisterà
    # domani. Non è un errore da guardare: è un fatto da scrivere, e chi
    # legge la lista non deve fare niente. Caso reale PRANDINI
    # (ORD-20260721-4387): i due AWB del 04/09/2026 — i primi due che
    # abbiamo mai emesso — sono gli unici 2 su 121 che DHL non conosce,
    # mentre quello del 10/09 si traccia ancora. La merce è partita.
    tracking_non_disponibile: bool = False


@router.get("/spedizioni/tracking", response_model=list[RigaTracking])
def tracking_spedizioni(
    data_da: datetime.date | None = None, data_a: datetime.date | None = None,
) -> list[RigaTracking]:
    """Stato di tracciamento reale (sola lettura, nessun effetto) per tutte
    le spedizioni confermate/ritirate con consegna richiesta nel periodo
    (default: oggi + 13 giorni).

    **Ogni riga va al SUO corriere**: una spedizione vecchia continua a
    tracciarsi con quello con cui è partita, e con quale numero si
    interroga lo decide l'adapter — DHL traccia l'AWB, BRT il parcelID del
    collo. Una chiamata per spedizione: se una fallisce le altre righe
    restano valorizzate, l'errore va nel campo `errore` di quella riga.

    I due corrieri falliscono in modo diverso e la differenza va mostrata:
    DHL risponde 404 quando la spedizione non esiste **più**, BRT quando
    non esiste **ancora** (la filiale non ha registrato il borderò)."""
    oggi = datetime.date.today()
    data_da = data_da or oggi
    data_a = data_a or (oggi + datetime.timedelta(days=13))
    if data_a < data_da:
        raise HTTPException(status_code=422, detail="data_a precedente a data_da")

    righe = []
    for s in db.fetch_spedizioni_tracciabili(data_da, data_a):
        peso_rilevato = None
        adapter = corrieri.per_nome(s.get("corriere"))
        try:
            identificativo = adapter.identificativo_tracking(s)
            if not identificativo:
                raise corrieri.CorriereError(
                    f"Nessun numero con cui interrogare {adapter.nome.upper()}", status_code=404
                )
            tracking = adapter.traccia(identificativo)
            stato_corriere, consegna_stimata, errore = tracking.stato, tracking.consegna_stimata, None
            eventi = [{"data": e.data, "descrizione": e.descrizione} for e in tracking.eventi]
            peso_rilevato = tracking.peso_rilevato_kg
            non_disponibile = False
        except corrieri.CorriereError as exc:
            stato_corriere, consegna_stimata, eventi, errore = None, None, [], str(exc)
            # 404 = il corriere non ha quella spedizione, e non è un
            # errore da guardare. Ma il motivo cambia col corriere: DHL
            # non ce l'ha PIÙ (tracking scaduto), BRT non ce l'ha ANCORA
            # (la filiale non ha registrato il borderò). Il testo esatto
            # resta in `errore`, che l'interfaccia mostra.
            non_disponibile = exc.status_code == 404
        dichiarato = round(sum(float(p) for p in s["pesi_scatoloni_kg"]), 3) if s.get("pesi_scatoloni_kg") else None
        righe.append(RigaTracking(
            order_number=s["order_number"], cliente=s["cliente"], data_consegna=s["data_consegna"],
            stato=s["stato"], corriere=adapter.nome,
            shipment_tracking_number=s["shipment_tracking_number"],
            numeri_colli=s.get("numeri_colli") or [],
            dispatch_confirmation_number=s["dispatch_confirmation_number"], tracking_url=s["tracking_url"],
            stato_corriere=stato_corriere, consegna_stimata=consegna_stimata,
            peso_dichiarato_kg=dichiarato, peso_rilevato_kg=peso_rilevato,
            scarto_peso_kg=(round(peso_rilevato - dichiarato, 3)
                            if peso_rilevato is not None and dichiarato is not None else None),
            eventi=eventi, errore=errore, tracking_non_disponibile=non_disponibile,
        ))
    return righe


def _con_contrassegno(spedizione: dict) -> SpedizioneResponse:
    """Contrassegno da mostrare per una spedizione già esistente: il
    TOTALE di tutti i suoi ordini, così una spedizione consolidata non
    espone l'importo del solo capofila (l'operatore lo leggerebbe come
    cifra da riscuotere, ed è quella sbagliata)."""
    return SpedizioneResponse(
        **spedizione,
        contrassegno_eur=(
            spedizione["contrassegno_forzato_eur"]
            or _contrassegno_totale(db.ordini_di_spedizione(spedizione))
        ),
    )


@router.get("/spedizioni/per-ordine/{order_number}", response_model=SpedizioneResponse | None)
def spedizione_per_ordine(order_number: str) -> SpedizioneResponse | None:
    """Spedizione più recente per un ordine, o null se non è mai stata
    creata una bozza — non è un errore, è lo stato "da iniziare". Usato
    dalla pagina di dettaglio ordine, che non ha altrimenti modo di
    risalire allo spedizione_id partendo dal solo order_number."""
    spedizione = db.fetch_ultima_spedizione_per_ordine(order_number)
    return _con_contrassegno(spedizione) if spedizione else None


@router.get("/spedizioni/{spedizione_id}", response_model=SpedizioneResponse)
def dettaglio_spedizione(spedizione_id: str) -> SpedizioneResponse:
    spedizione = db.fetch_spedizione(spedizione_id)
    if spedizione is None:
        raise HTTPException(status_code=404, detail=f"Spedizione {spedizione_id} non trovata")
    return _con_contrassegno(spedizione)


@router.post("/spedizioni/{spedizione_id}/conferma", response_model=SpedizioneResponse)
def conferma_spedizione(spedizione_id: str) -> SpedizioneResponse:
    """bozza -> confermata. QUESTA CHIAMATA HA EFFETTO REALE: crea la
    spedizione vera presso il corriere, con relativo costo. Va
    invocata solo dopo controllo umano della bozza (GET /spedizioni/{id}).

    Gate: rifiuta (409) se il reparto non ha ancora scansionato tutti i
    colli dell'ordine (vedi POST /cartonizzazioni/colli/conferma) — senza
    questo controllo si potrebbe confermare (costo reale, ritiro reale)
    una spedizione con uno scatolone ancora aperto sul tavolo.

    Accetta anche stato 'fallita' (non solo 'bozza'): un tentativo
    precedente può fallire per un motivo nel frattempo corretto (es. dati
    destinatario) senza che sia mai stata creata una spedizione DHL reale
    — vedi db.segna_spedizione_fallita, non ha effetto lato DHL."""
    spedizione = db.fetch_spedizione(spedizione_id)
    if spedizione is None:
        raise HTTPException(status_code=404, detail=f"Spedizione {spedizione_id} non trovata")
    if spedizione["stato"] not in ("bozza", "fallita"):
        raise HTTPException(
            status_code=409, detail=f"Spedizione in stato '{spedizione['stato']}', non 'bozza'/'fallita'"
        )

    # Il gate vale per OGNI ordine della spedizione, non solo per il
    # capofila: su una spedizione consolidata basterebbe altrimenti avere
    # i colli del capofila pronti per far partire (costo e ritiro reali)
    # una spedizione a cui manca ancora la merce del secondo ordine.
    ordini_spedizione = db.ordini_di_spedizione(spedizione)
    for ordine_numero in ordini_spedizione:
        stato_colli = _stato_colli(ordine_numero)
        if not stato_colli.completo:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Colli non ancora tutti confermati a fine linea per l'ordine "
                    f"{ordine_numero}: mancano {stato_colli.mancanti} "
                    f"su {stato_colli.n_totale} (vedi GET /cartonizzazioni/{ordine_numero}/colli)"
                ),
            )

    ordine, destinatario = _ordine_e_destinatario(spedizione["order_number"])
    if not _indirizzo_spedizione(destinatario["indirizzo"]):
        raise HTTPException(
            status_code=422,
            detail=(
                f"Indirizzo mancante per il cliente dell'ordine {spedizione['order_number']} "
                "(né viscotta.customers.shipping_address né easyfatt.tanagrafica.indirizzo) — "
                "va aggiunto a mano prima di poter confermare"
            ),
        )

    if spedizione["colli_dichiarati"]:
        # Pacchi dichiarati a mano dal reparto (vedi
        # sql/spedizioni_colli_dichiarati.sql): sono un dato umano sui
        # pacchi FISICI, non vanno ricalcolati né confrontati con la
        # cartonizzazione — è proprio il caso in cui i due numeri
        # divergono di proposito.
        riferimenti_colli = [c["ordini"] for c in spedizione["colli_dichiarati"]]
    else:
        # I riferimenti per collo vanno ricalcolati dalla cartonizzazione
        # di adesso, ma i pesi su cui si è quotato (e che DHL fatturerà)
        # sono quelli salvati sulla bozza: se nel frattempo la
        # cartonizzazione è cambiata (un collo misto registrato dopo la
        # bozza, una capacità SKU censita nel frattempo) le due cose non
        # combaciano più e l'etichetta riporterebbe riferimenti sbagliati.
        # Meglio fermarsi e far ricreare la bozza che emettere una
        # spedizione reale incoerente.
        pesi_ora, riferimenti_per_collo = _pesi_e_riferimenti(ordini_spedizione)
        if pesi_ora != [float(p) for p in spedizione["pesi_scatoloni_kg"]]:
            raise HTTPException(
                status_code=409,
                detail=(
                    "La cartonizzazione è cambiata dopo la creazione della bozza "
                    f"(bozza: {spedizione['pesi_scatoloni_kg']} kg, adesso: {pesi_ora} kg): "
                    "annullare questa bozza e ricrearla prima di confermare"
                ),
            )
        riferimenti_colli = [[o] for o in riferimenti_per_collo]

    nome_anagrafico = destinatario["nome"] or ordine["cliente"]
    # Il contrassegno si calcola adesso, non alla bozza: se il pagamento è
    # cambiato nel frattempo (succede: un ordine passa ad anticipato, o il
    # contrario) una bozza in tassativa diventerebbe inemettibile. Meglio
    # fermarsi qui che farsi rifiutare da DHL con la spedizione a metà.
    contrassegno_da_inviare = (
        spedizione["contrassegno_forzato_eur"] or _contrassegno_totale(ordini_spedizione)
    )
    _vieta_tassativa_con_contrassegno(spedizione["product_code"], contrassegno_da_inviare)
    adapter = corrieri.per_nome(spedizione["corriere"])
    # Allocato e salvato PRIMA della chiamata: se la creazione si perde a
    # metà — rete caduta, risposta mai arrivata — con un riferimento già
    # nostro possiamo chiedere al corriere di cancellare e scoprire se
    # qualcosa era nato. Allocandolo dopo, resterebbe una spedizione
    # fantasma non più annullabile.
    riferimento = (
        db.assegna_riferimento_corriere(spedizione_id)
        if adapter.richiede_riferimento else None
    )
    # La destinazione si costruisce UNA volta: la stessa che va al corriere
    # viene congelata nella riga. Ricostruirla dopo la rileggerebbe
    # dall'anagrafica, che nel frattempo può essere cambiata — ed è
    # esattamente il difetto che lo snapshot esiste per chiudere.
    dest = _destinazione_corriere({**destinatario, "nome": nome_anagrafico})
    try:
        emissione = adapter.crea(
            order_number=spedizione["order_number"],
            product_code=spedizione["product_code"],
            dest=dest,
            pesi_kg=spedizione["pesi_scatoloni_kg"],
            data_iso=_prossima_data_spedizione(),
            # Totale di tutti gli ordini della spedizione: il corriere
            # riscuote una volta sola alla consegna (vedi
            # _contrassegno_totale).
            contrassegno_eur=contrassegno_da_inviare,
            # Ogni collo porta il riferimento del proprio ordine (allineato
            # ai pesi dal controllo qui sopra).
            riferimenti_colli=riferimenti_colli,
            riferimento_numerico=riferimento,
        )
    except corrieri.CorriereError as exc:
        db.segna_spedizione_fallita(spedizione_id, errore=str(exc))
        raise HTTPException(
            status_code=502 if exc.status_code is not None else 500, detail=str(exc),
        ) from exc

    aggiornata = db.conferma_spedizione(
        spedizione_id,
        shipment_tracking_number=emissione.tracking_number,
        tracking_url=emissione.tracking_url,
        etichetta_pdf=emissione.etichetta_pdf,
        destinazione=dataclasses.asdict(dest),
    )
    # BRT numera il collo, non la spedizione: senza questi numeri il
    # borderò darebbe all'autista un codice che sul pacco non è stampato.
    db.salva_numeri_colli(spedizione_id, emissione.numeri_colli)
    # Si riporta l'importo REALMENTE inviato a DHL: finora la risposta della
    # conferma lo mostrava sempre vuoto (il modello non lo rileggeva), e su
    # VIANI il 22/11 è servita l'etichetta per sapere che il contrassegno
    # era partito.
    return SpedizioneResponse(**aggiornata, contrassegno_eur=contrassegno_da_inviare)


class RichiestaAnnullamento(BaseModel):
    motivo: str


@router.post("/spedizioni/{spedizione_id}/annulla", response_model=SpedizioneResponse)
def annulla_spedizione(spedizione_id: str, body: RichiestaAnnullamento) -> SpedizioneResponse:
    """Abbandona una spedizione già emessa, di norma perché rifatta.

    QUESTA CHIAMATA PUÒ AVERE EFFETTO REALE: se il corriere permette
    l'annullamento (BRT sì, DHL no) la spedizione viene cancellata anche
    da lui, non solo da noi.

    Da 'ritirata' non si annulla: la merce è già partita. Per BRT quel
    confine è esatto — la filiale conferma la sera col borderò dell'autista
    — e sbagliarlo significa credere di aver fermato un pacco che invece
    viaggia."""
    spedizione = db.fetch_spedizione(spedizione_id)
    if spedizione is None:
        raise HTTPException(status_code=404, detail=f"Spedizione {spedizione_id} non trovata")
    if spedizione["stato"] == "ritirata":
        raise HTTPException(
            status_code=409,
            detail=(
                "Spedizione già ritirata: la merce è partita e non si annulla dal sistema. "
                "Va chiesto al corriere, al telefono."
            ),
        )
    if spedizione["stato"] == "bozza":
        raise HTTPException(
            status_code=409,
            detail="Una bozza non si annulla: si elimina (DELETE /spedizioni/{id})",
        )

    nota = body.motivo.strip()
    if not nota:
        raise HTTPException(status_code=422, detail="Il motivo dell'annullamento è obbligatorio")

    riferimento = db.fetch_riferimento_corriere(spedizione_id)
    if riferimento is not None and spedizione["stato"] == "confermata":
        try:
            corrieri.per_nome(spedizione["corriere"]).cancella(
                riferimento_numerico=riferimento, order_number=spedizione["order_number"],
            )
            nota = f"{nota} — annullata anche presso {spedizione['corriere'].upper()}."
        except corrieri.CorriereError as exc:
            raise HTTPException(
                status_code=502 if exc.status_code is not None else 500,
                detail=(
                    f"Il corriere non ha annullato la spedizione: {exc}. "
                    "Lo stato NON è stato cambiato: se la spedizione va comunque abbandonata, "
                    "va risolta col corriere prima."
                ),
            ) from exc
    else:
        # DHL non annulla: l'AWB resta emesso e semplicemente non si usa.
        # È il caso di PRANDINI e ORIL, rifatte lo stesso giorno.
        nota = (
            f"{nota} — presso {spedizione['corriere'].upper()} la spedizione resta emessa "
            f"e non utilizzata."
        )

    return SpedizioneResponse(**db.annulla_spedizione(spedizione_id, motivo=nota))


@router.get("/spedizioni/bordero/{corriere}")
def bordero_spedizioni(corriere: str, data_ritiro: datetime.date | None = None) -> Response:
    """Borderò di consegna al vettore, in due copie: tutte le spedizioni di
    quel corriere ancora in stato 'confermata', cioè con l'etichetta emessa
    e la merce ancora da noi.

    Per BRT non è un modulo di cortesia. È il documento che dice all'ufficio
    partenze quali spedizioni confermare sul nostro codice cliente, e —
    detto da loro — **sostituisce a tutti i fini di legge i singoli DDT** se
    le forze dell'ordine fermano l'autista. Lo dobbiamo produrre noi: le
    spedizioni create via API non compaiono nella loro GUI.

    Con DHL non serve (il ritiro si prenota e si traccia dal loro sistema),
    ma l'endpoint non lo vieta: un elenco di cosa si sta consegnando al
    corriere è utile comunque, e il giorno che un autista lo chiedesse
    sarebbe peggio non averlo."""
    try:
        nome = corrieri.per_nome(corriere).nome
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    spedizioni = db.fetch_spedizioni_da_bordero(nome)
    if not spedizioni:
        raise HTTPException(
            status_code=404,
            detail=f"Nessuna spedizione {nome.upper()} in stato 'confermata': "
                   "il borderò elenca la merce ancora da affidare all'autista",
        )
    # Il contrassegno si legge adesso, non alla conferma: è lo stesso
    # importo che il corriere incasserà, e sul borderò serve a BRT per le
    # verifiche incrociate.
    for s in spedizioni:
        if s["contrassegno_eur"] is None:
            # Un ordine che non esiste nel Portal non è un errore: le
            # spedizioni da Shopify nascono con un order_number nostro
            # (SHOPIFY-1016) e il contrassegno lì non c'è per definizione,
            # è già stato incassato sul sito.
            try:
                s["contrassegno_eur"] = _contrassegno_totale([s["order_number"]])
            except HTTPException:
                s["contrassegno_eur"] = None

    pdf = bordero_brt.bordero(
        spedizioni,
        data=data_ritiro or datetime.date.today(),
        codice_cliente=os.environ.get("BRT_SENDER_CUSTOMER_CODE", "—"),
    )
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition":
                 f'attachment; filename="bordero_{nome}_{data_ritiro or datetime.date.today()}.pdf"'},
    )


@router.get("/spedizioni/{spedizione_id}/etichetta")
def etichetta_spedizione(spedizione_id: str) -> Response:
    """PDF etichetta ufficiale DHL — solo per spedizioni 'confermata'/'ritirata'."""
    with db.get_connection() as conn:
        row = conn.execute(
            "SELECT etichetta_pdf, order_number FROM viscotta.spedizioni WHERE id = %s",
            (spedizione_id,),
        ).fetchone()
    if row is None or row[0] is None:
        raise HTTPException(status_code=404, detail="Etichetta non disponibile (spedizione non confermata?)")
    pdf, order_number = row
    return Response(
        content=bytes(pdf),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="dhl_{order_number}.pdf"'},
    )


@router.post("/spedizioni/{spedizione_id}/pickup", response_model=SpedizioneResponse)
def richiedi_pickup_spedizione(spedizione_id: str, data_pickup: datetime.date | None = None) -> SpedizioneResponse:
    """confermata -> ritirata. data_pickup di default domani (i ritiri lo
    stesso giorno spesso non sono più prenotabili dopo il cutoff — vedi
    pickupCapabilities in /rates).

    **Con DHL ha effetto reale**: prenota il ritiro vero e restituisce il
    riferimento. **Con BRT no**: il ritiro si prenota a mano sul sito
    (niente giro fisso, decisione del titolare 08/12/2026) e qui non si
    chiama niente — `dispatch_confirmation_number` resta vuoto.

    Per BRT questo passaggio conta comunque, anzi più che per DHL: è il
    **punto di non ritorno**. Finché la spedizione è 'confermata' si
    annulla; da 'ritirata' la merce è dall'autista e la filiale la
    confermerà la sera col borderò. Registrarlo quando la merce non è
    ancora uscita significa perdere la possibilità di annullarla."""
    spedizione = db.fetch_spedizione(spedizione_id)
    if spedizione is None:
        raise HTTPException(status_code=404, detail=f"Spedizione {spedizione_id} non trovata")
    if spedizione["stato"] != "confermata":
        raise HTTPException(status_code=409, detail=f"Spedizione in stato '{spedizione['stato']}', non 'confermata'")

    data_iso = (data_pickup or (datetime.date.today() + datetime.timedelta(days=1))).isoformat()
    try:
        riferimento = corrieri.per_nome(spedizione["corriere"]).pickup([spedizione], data_iso)
    except corrieri.CorriereError as exc:
        raise HTTPException(
            status_code=502 if exc.status_code is not None else 500, detail=str(exc),
        ) from exc

    aggiornata = db.registra_pickup_spedizione(
        spedizione_id, dispatch_confirmation_number=riferimento,
        # La data del RITIRO, non quella della prenotazione: è il giorno in
        # cui la merce esce davvero.
        data_ritiro=data_pickup or (datetime.date.today() + datetime.timedelta(days=1)),
    )
    return SpedizioneResponse(**aggiornata)


class RichiestaPickupMultiplo(BaseModel):
    spedizione_ids: list[str]
    data_pickup: datetime.date | None = None


@router.post("/spedizioni/pickup-multiplo", response_model=list[SpedizioneResponse])
def richiedi_pickup_multiplo(body: RichiestaPickupMultiplo) -> list[SpedizioneResponse]:
    """Come /spedizioni/{id}/pickup ma per PIÙ spedizioni insieme, con UN
    SOLO ritiro DHL (un solo passaggio del corriere, un solo PRG) invece di
    uno per spedizione — usarlo quando più ordini vanno ritirati lo stesso
    giorno. QUESTA CHIAMATA HA EFFETTO REALE: prenota il ritiro DHL vero
    per tutte le spedizioni elencate in un'unica chiamata."""
    if not body.spedizione_ids:
        raise HTTPException(status_code=422, detail="spedizione_ids non può essere vuoto")

    spedizioni = []
    for spedizione_id in body.spedizione_ids:
        spedizione = db.fetch_spedizione(spedizione_id)
        if spedizione is None:
            raise HTTPException(status_code=404, detail=f"Spedizione {spedizione_id} non trovata")
        if spedizione["stato"] != "confermata":
            raise HTTPException(
                status_code=409,
                detail=f"Spedizione {spedizione_id} in stato '{spedizione['stato']}', non 'confermata'",
            )
        spedizioni.append(spedizione)

    data_iso = (body.data_pickup or (datetime.date.today() + datetime.timedelta(days=1))).isoformat()
    # Tutte le spedizioni di un ritiro unico devono essere dello stesso
    # corriere: un furgone solo non può essere di due vettori.
    nomi = {s["corriere"] for s in spedizioni}
    if len(nomi) > 1:
        raise HTTPException(
            status_code=422,
            detail=f"Ritiro unico con corrieri diversi ({sorted(nomi)}): servono due ritiri",
        )
    try:
        riferimento = corrieri.per_nome(nomi.pop()).pickup(spedizioni, data_iso)
    except corrieri.CorriereError as exc:
        raise HTTPException(
            status_code=502 if exc.status_code is not None else 500, detail=str(exc),
        ) from exc

    aggiornate = db.registra_pickup_multiplo(
        body.spedizione_ids, dispatch_confirmation_number=riferimento,
    )
    return [SpedizioneResponse(**a) for a in aggiornate]


@router.delete("/spedizioni/{spedizione_id}", status_code=204)
def elimina_bozza_spedizione(spedizione_id: str) -> None:
    """Cancella SOLO se ancora in stato 'bozza' — nessuna chiamata DHL con
    effetto reale è mai avvenuta per una bozza, quindi non c'è nulla da
    annullare lato DHL."""
    if not db.elimina_spedizione_bozza(spedizione_id):
        raise HTTPException(status_code=404, detail=f"Spedizione {spedizione_id} non trovata o non in stato 'bozza'")
