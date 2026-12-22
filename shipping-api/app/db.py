"""Connessione PostgreSQL — stesso DB dell'Order Portal, schema `viscotta`."""
import datetime
import os
import psycopg
from psycopg.types.json import Jsonb
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.environ.get("DATABASE_URL")


def get_connection() -> psycopg.Connection:
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL non impostata (vedi .env.example)")
    return psycopg.connect(DATABASE_URL)


def ping() -> bool:
    """Usata da /health: True se il DB risponde, False altrimenti (non solleva)."""
    if not DATABASE_URL:
        return False
    try:
        with get_connection() as conn:
            conn.execute("SELECT 1")
        return True
    except psycopg.Error:
        return False


def fetch_order(order_number: str) -> dict | None:
    """Ordine reale (righe sku/qta + cliente) da viscotta.orders/order_items.
    None se l'ordine non esiste. order_items.sku è denormalizzato in tabella,
    non serve join a products."""
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT o.id, c.company_name, o.requested_delivery_date,
                   o.payment_advance_discount, o.grand_total
            FROM viscotta.orders o
            JOIN viscotta.customers c ON c.id = o.customer_id
            WHERE o.order_number = %s
            """,
            (order_number,),
        ).fetchone()
        if row is None:
            return None
        order_id, cliente, data_consegna, payment_advance_discount, grand_total = row

        righe = conn.execute(
            "SELECT sku, quantity FROM viscotta.order_items WHERE order_id = %s",
            (order_id,),
        ).fetchall()

    return {
        "order_number": order_number,
        "cliente": cliente,
        "data_consegna": data_consegna.isoformat() if data_consegna else None,
        "righe": [{"sku": sku, "qta": float(qta)} for sku, qta in righe],
        # modalità di pagamento: stessa logica della vista Ordini del
        # Portal (CASE WHEN payment_advance_discount THEN 'Anticipo' ELSE
        # 'Contrassegno' END) — nessuna colonna dedicata, solo questi due
        # casi. NULL (mai valorizzato) si comporta come False: contrassegno.
        "payment_advance_discount": bool(payment_advance_discount),
        "grand_total": float(grand_total) if grand_total is not None else None,
    }


def fetch_dati_consolidamento(order_numbers: list[str]) -> list[dict]:
    """customer_id e data di consegna richiesta degli ordini indicati —
    serve a validare un consolidamento (più ordini in un'unica spedizione
    DHL, vedi sql/spedizioni_consolidate.sql) prima di crearlo.

    Si confronta il customer_id, NON il nome azienda: in viscotta.customers
    esistono clienti diversi con ragioni sociali quasi identiche (caso
    reale 21/10/2026: "LA BOTTEGA S.A.S. DI CONTI RAFFAELLA & C." e "LA
    BOTTEGA DEI CONTI di Stefano Conti", due clienti distinti con ordini e
    indirizzi diversi) — consolidare per nome significherebbe spedire la
    merce di un cliente all'indirizzo di un altro. Gli ordini inesistenti
    semplicemente non compaiono nel risultato: il chiamante confronta le
    lunghezze per accorgersene."""
    with get_connection() as conn:
        righe = conn.execute(
            """
            SELECT o.order_number, o.customer_id, o.requested_delivery_date, o.status
            FROM viscotta.orders o
            WHERE o.order_number = ANY(%s)
            """,
            (order_numbers,),
        ).fetchall()
    return [
        {
            "order_number": order_number,
            "customer_id": str(customer_id),
            "data_consegna": data_consegna.isoformat() if data_consegna else None,
            "status": status,
        }
        for order_number, customer_id, data_consegna, status in righe
    ]


def fetch_ordini_consolidabili(order_number: str) -> list[dict]:
    """Altri ordini che potrebbero viaggiare nella STESSA spedizione di
    quello indicato: stesso cliente (customer_id, non il nome — vedi
    fetch_dati_consolidamento), stessa data di consegna richiesta, stesso
    filtro "in prenotazione" del resto del reparto, e senza una spedizione
    già aperta o partita. Lista vuota se non ce n'è nessuno, che è il caso
    normale. Serve alla UI per proporre il consolidamento solo quando è
    davvero possibile."""
    with get_connection() as conn:
        righe = conn.execute(
            """
            SELECT altri.order_number, altri.requested_delivery_date
            FROM viscotta.orders questo
            JOIN viscotta.orders altri
              ON altri.customer_id = questo.customer_id
             AND altri.requested_delivery_date = questo.requested_delivery_date
             AND altri.order_number <> questo.order_number
            WHERE questo.order_number = %s
              AND altri.status = 'submitted'
              AND altri.crm_opportunity_id IS NOT NULL
              AND NOT EXISTS (
                    SELECT 1 FROM viscotta.spedizioni s
                    WHERE (s.order_number = altri.order_number
                           OR altri.order_number = ANY (s.ordini_aggregati))
                      AND s.stato IN ('bozza', 'confermata', 'ritirata')
              )
            ORDER BY altri.order_number
            """,
            (order_number,),
        ).fetchall()
    return [
        {
            "order_number": numero,
            "data_consegna": data_consegna.isoformat() if data_consegna else None,
        }
        for numero, data_consegna in righe
    ]


def fetch_destinatario(order_number: str) -> dict | None:
    """Indirizzo + contatto del cliente per un ordine reale. None se
    l'ordine non esiste. shipping_address è testo libero (via + CAP in
    coda, es. "Via Rossi 1, 18035"); city/province/country sono colonne
    separate. cap è la colonna dedicata su viscotta.customers (aggiunta
    04/09/2026, backfillata da EasyFatt+clienti_geom sul Portal — risolve
    il CAP per 67 clienti su 71 con ordini in prenotazione, contro i 27
    di prima che dipendevano dal parsing di shipping_address): se vuota,
    resta a carico del chiamante estrarla da shipping_address (vedi
    _estrai_cap in routers/spedizioni.py). Se shipping_address è NULL/vuoto
    (mai censito sul Portal — caso reale ORD-20260806-9402, 15/09/2026:
    DHL rifiuta con 422 "addressLine1 expected minLength: 1, actual: 0"),
    fallback su easyfatt.tanagrafica.indirizzo, stessa chiave codanagr =
    customers.code del fallback telefono. email/telefono servono solo per
    dhl.crea_spedizione (non per /rates); se customers.phone è vuoto si fa
    fallback su easyfatt.tanagrafica (tel poi cell). Molti clienti restano
    comunque senza telefono/indirizzo in nessuna delle due fonti — vedi
    note in routers/spedizioni.py.

    insegna: nome con cui la merce va consegnata quando differisce da
    company_name (insegna del negozio allo stesso indirizzo — vedi
    sql/destinatario_insegna.sql). None nel caso normale."""
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT c.company_name, COALESCE(NULLIF(c.shipping_address, ''), a.indirizzo) AS shipping_address,
                   c.city, c.province,
                   c.country, c.email, c.cap,
                   c.shipping_cap, c.shipping_city, c.shipping_province,
                   COALESCE(NULLIF(c.phone, ''), a.tel, a.cell) AS telefono,
                   i.insegna, c.closed_days
            FROM viscotta.orders o
            JOIN viscotta.customers c ON c.id = o.customer_id
            LEFT JOIN easyfatt.tanagrafica a ON a.codanagr = c.code
            LEFT JOIN viscotta.destinatari_insegna i ON i.customer_id = c.id
            WHERE o.order_number = %s
            """,
            (order_number,),
        ).fetchone()
    if row is None:
        return None
    (nome, indirizzo, citta, provincia, paese, email, cap,
     shipping_cap, shipping_city, shipping_province, telefono, insegna,
     giorni_chiusura) = row
    return {
        "nome": nome,
        "indirizzo": indirizzo,
        "citta": citta,
        "provincia": provincia,
        "paese": paese,
        "email": email,
        "cap": cap or None,
        "telefono": telefono,
        "insegna": insegna or None,
        # Giorno di chiusura del negozio, testo libero scritto dagli agenti
        # ("LUNEDI'", "GIOVEDI' POM.", "mercoledì pomeriggio"): 54 clienti
        # su 239 ce l'hanno. Era a sistema da sempre e non lo leggeva
        # nessuno — vedi app/chiusure.py.
        "giorni_chiusura": giorni_chiusura or None,
        # Destinazione DICHIARATA (migration 016 del Portal): quando è
        # valorizzata è quella autorevole e vince sulla sede — vedi
        # _destinazione() in routers/spedizioni.py. NULL = non dichiarata.
        "shipping_cap": shipping_cap or None,
        "shipping_city": shipping_city or None,
        "shipping_province": shipping_province or None,
    }


def fetch_ultimo_lotto(sku: str) -> dict | None:
    """Ultimo lotto prodotto per uno SKU, da easyfatt.tmovmagazz (il gestionale,
    non miniMRP: viscotta.ordini_produzione non ha lotto/scadenza affidabili,
    solo order_number/note libere). Si produce fresco su ordine, quindi
    l'ultimo movimento di carico (qtacaricata) per l'articolo è il lotto
    dell'ordine corrente — niente FEFO su giacenza aggregata. None se lo SKU
    non esiste in easyfatt o non ha mai avuto un carico."""
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT m.lotto, m.datascadenza
            FROM easyfatt.tmovmagazz m
            JOIN easyfatt.tarticoli a ON a.idarticolo = m.idarticolo
            WHERE a.codarticolo = %s AND m.qtacaricata IS NOT NULL
            ORDER BY m.data DESC, m.numproduz DESC NULLS LAST
            LIMIT 1
            """,
            (sku,),
        ).fetchone()
    if row is None:
        return None
    lotto, scadenza = row
    return {"lotto": lotto, "scadenza": scadenza.isoformat() if scadenza else None}


def fetch_gtin(sku: str) -> str | None:
    """GTIN-13 (EAN-13) dell'articolo, da easyfatt.tarticoli.codbarre — non
    censito per tutti gli articoli (27 su 202 al 01/09/2026). None se lo SKU
    non esiste o non ha un codice a barre valorizzato."""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT codbarre FROM easyfatt.tarticoli WHERE codarticolo = %s AND codbarre IS NOT NULL AND codbarre <> ''",
            (sku,),
        ).fetchone()
    return row[0] if row else None


def fetch_nome_prodotto(sku: str) -> str | None:
    """Nome leggibile del prodotto (viscotta.products.name), da mostrare
    accanto allo SKU sull'etichetta collo — a fine linea, di fretta, deve
    essere chiaro cosa contiene il collo senza dover ricordare a memoria
    ogni SKU. None se lo SKU non esiste in anagrafica prodotti."""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT name FROM viscotta.products WHERE sku = %s",
            (sku,),
        ).fetchone()
    return row[0] if row else None


_COLONNE_SPEDIZIONE = """
    id, order_number, corriere, stato, product_code, pesi_scatoloni_kg,
    prezzo_stimato_eur, shipment_tracking_number, tracking_url,
    dispatch_confirmation_number, errore, creata_at, confermata_at, ritirata_at,
    ordini_aggregati, colli_dichiarati, contrassegno_forzato_eur, destinazione
"""

# Un ordine QUALSIASI della spedizione, capofila o aggregato (vedi
# sql/spedizioni_consolidate.sql): serve per ritrovare la spedizione
# partendo da un ordine consolidato, che altrimenti risulterebbe "da
# iniziare" pur essendo già spedito.
_SPEDIZIONE_CONTIENE_ORDINE = "(order_number = %s OR %s = ANY (ordini_aggregati))"


def ordini_di_spedizione(spedizione: dict) -> list[str]:
    """Tutti gli ordini di una spedizione: il capofila più gli eventuali
    ordini consolidati nella stessa spedizione DHL (spedizione unica per
    più ordini dello stesso destinatario — vedi
    sql/spedizioni_consolidate.sql). Per una spedizione normale
    (non consolidata) restituisce la sola lista [order_number]."""
    return [spedizione["order_number"], *spedizione["ordini_aggregati"]]


def _spedizione_da_riga(row) -> dict:
    (id_, order_number, corriere, stato, product_code, pesi_scatoloni_kg,
     prezzo_stimato_eur, shipment_tracking_number, tracking_url,
     dispatch_confirmation_number, errore, creata_at, confermata_at, ritirata_at,
     ordini_aggregati, colli_dichiarati, contrassegno_forzato_eur, destinazione) = row
    return {
        "id": str(id_),
        "order_number": order_number,
        "ordini_aggregati": list(ordini_aggregati or []),
        # None = pesi calcolati dalla cartonizzazione (caso normale).
        # Valorizzato = pacchi reali dichiarati a mano dal reparto, vedi
        # sql/spedizioni_colli_dichiarati.sql.
        "colli_dichiarati": colli_dichiarati,
        "corriere": corriere,
        "stato": stato,
        "product_code": product_code,
        "pesi_scatoloni_kg": [float(p) for p in pesi_scatoloni_kg],
        "prezzo_stimato_eur": float(prezzo_stimato_eur) if prezzo_stimato_eur is not None else None,
        "shipment_tracking_number": shipment_tracking_number,
        "tracking_url": tracking_url,
        "dispatch_confirmation_number": dispatch_confirmation_number,
        "errore": errore,
        "creata_at": creata_at.isoformat(),
        "confermata_at": confermata_at.isoformat() if confermata_at else None,
        "ritirata_at": ritirata_at.isoformat() if ritirata_at else None,
        # None = contrassegno calcolato dai totali degli ordini (caso
        # normale); valorizzato = importo deciso a mano e inviato a DHL
        # al posto del calcolato (vedi sql/spedizioni_contrassegno_forzato.sql).
        "contrassegno_forzato_eur": (
            float(contrassegno_forzato_eur) if contrassegno_forzato_eur is not None else None
        ),
    }


def crea_spedizione_bozza(
    *, order_number: str, corriere: str, product_code: str,
    pesi_scatoloni_kg: list[float], prezzo_stimato_eur: float | None,
    ordini_aggregati: list[str] | None = None,
    colli_dichiarati: list[dict] | None = None,
    contrassegno_forzato_eur: float | None = None,
) -> dict:
    """Crea la riga in stato 'bozza' — nessuna chiamata DHL con effetto
    reale è ancora avvenuta a questo punto (solo /rates, già fatto dal
    chiamante per ottenere product_code/prezzo).

    ordini_aggregati: altri ordini dello stesso destinatario consolidati
    in questa unica spedizione DHL (vedi sql/spedizioni_consolidate.sql);
    order_number resta il capofila. pesi_scatoloni_kg deve già contenere
    i pesi di TUTTI gli ordini, capofila incluso.

    colli_dichiarati: pacchi reali dichiarati a mano quando il reparto ha
    impacchettato diversamente dalla regola dei 6 posti (vedi
    sql/spedizioni_colli_dichiarati.sql). Quando è valorizzato,
    pesi_scatoloni_kg deve esserne la proiezione (un peso per pacco, nello
    stesso ordine), così tutto ciò che legge i pesi resta coerente.

    contrassegno_forzato_eur: importo da chiedere al corriere al posto del
    totale degli ordini, quando l'ordine a sistema è sbagliato (vedi
    sql/spedizioni_contrassegno_forzato.sql). None = calcolato."""
    with get_connection() as conn:
        row = conn.execute(
            f"""
            INSERT INTO viscotta.spedizioni
                (order_number, corriere, product_code, pesi_scatoloni_kg,
                 prezzo_stimato_eur, ordini_aggregati, colli_dichiarati,
                 contrassegno_forzato_eur)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {_COLONNE_SPEDIZIONE}
            """,
            (order_number, corriere, product_code, pesi_scatoloni_kg,
             prezzo_stimato_eur, ordini_aggregati or [],
             Jsonb(colli_dichiarati) if colli_dichiarati is not None else None,
             contrassegno_forzato_eur),
        ).fetchone()
        conn.commit()
    return _spedizione_da_riga(row)


def fetch_spedizione(spedizione_id: str) -> dict | None:
    with get_connection() as conn:
        row = conn.execute(
            f"SELECT {_COLONNE_SPEDIZIONE} FROM viscotta.spedizioni WHERE id = %s",
            (spedizione_id,),
        ).fetchone()
    return _spedizione_da_riga(row) if row else None


def conferma_spedizione(
    spedizione_id: str, *, shipment_tracking_number: str, tracking_url: str, etichetta_pdf: bytes,
    destinazione: dict | None = None,
) -> dict:
    """bozza/fallita -> confermata. Chiamare SOLO dopo che dhl.crea_spedizione
    ha già avuto successo (ha effetto reale, non è idempotente). Accetta
    anche 'fallita' per permettere il retry di un tentativo precedente non
    andato a buon fine (vedi routers/spedizioni.py conferma_spedizione)."""
    with get_connection() as conn:
        row = conn.execute(
            f"""
            UPDATE viscotta.spedizioni
            SET stato = 'confermata', shipment_tracking_number = %s,
                tracking_url = %s, etichetta_pdf = %s, confermata_at = now(), errore = NULL,
                -- Scritta QUI e non alla bozza: la bozza si puo' rifare, e fra
                -- bozza e conferma l'anagrafica puo' cambiare. Lo snapshot deve
                -- coincidere con l'etichetta emessa, quindi si fissa nello
                -- stesso UPDATE che registra l'AWB. `coalesce` perche' un retry
                -- dopo un tentativo fallito non deve cancellarlo.
                destinazione = coalesce(%s, destinazione)
            WHERE id = %s AND stato IN ('bozza', 'fallita')
            RETURNING {_COLONNE_SPEDIZIONE}
            """,
            (shipment_tracking_number, tracking_url, etichetta_pdf,
             Jsonb(destinazione) if destinazione is not None else None, spedizione_id),
        ).fetchone()
        conn.commit()
    if row is None:
        raise ValueError(f"Spedizione {spedizione_id} non trovata o non in stato 'bozza'/'fallita'")
    return _spedizione_da_riga(row)


def registra_pickup_spedizione(
    spedizione_id: str, *, dispatch_confirmation_number: str | None,
    data_ritiro: datetime.date | None = None,
) -> dict:
    """confermata -> ritirata. Chiamare SOLO dopo che il ritiro presso il
    corriere è già avvenuto o è stato prenotato (ha effetto reale, non è
    idempotente).

    `dispatch_confirmation_number` può essere None: BRT passa su giro fisso
    e non espone nessuna prenotazione, quindi non c'è nessun riferimento da
    salvare. Lo stato cambia lo stesso — anzi, per BRT questo passaggio è
    più importante che per DHL, perché il ritiro è il **punto di non
    ritorno**: da qui la spedizione non si cancella più.

    `data_ritiro` è il giorno in cui la merce esce davvero, non quello in
    cui si prenota. Senza, `ritirata_at` finiva a `now()` e registrava la
    PRENOTAZIONE: verificato il 13/12/2026 su quattro spedizioni DHL, in
    tutte `ritirata_at` è il giorno prima di quello scritto nel
    riferimento di ritiro di DHL stessa (PRG261209… marcata il 08/12).
    Una data di uscita sbagliata di un giorno falsa qualunque misura di
    transito fatta sui nostri dati invece che sui checkpoint del
    corriere."""
    with get_connection() as conn:
        row = conn.execute(
            f"""
            UPDATE viscotta.spedizioni
            SET stato = 'ritirata', dispatch_confirmation_number = %s,
                ritirata_at = COALESCE(%s::timestamptz, now())
            WHERE id = %s AND stato = 'confermata'
            RETURNING {_COLONNE_SPEDIZIONE}
            """,
            (dispatch_confirmation_number, data_ritiro, spedizione_id),
        ).fetchone()
        conn.commit()
    if row is None:
        raise ValueError(f"Spedizione {spedizione_id} non trovata o non in stato 'confermata'")
    return _spedizione_da_riga(row)


def registra_pickup_multiplo(
    spedizione_ids: list[str], *, dispatch_confirmation_number: str | None,
) -> list[dict]:
    """Come registra_pickup_spedizione ma per più spedizioni con lo STESSO
    dispatch_confirmation_number (un solo ritiro DHL per tutte — vedi
    dhl.richiedi_pickup_multiplo). Chiamare SOLO dopo che la richiesta a
    DHL ha già avuto successo per l'intero gruppo."""
    with get_connection() as conn:
        rows = conn.execute(
            f"""
            UPDATE viscotta.spedizioni
            SET stato = 'ritirata', dispatch_confirmation_number = %s, ritirata_at = now()
            WHERE id = ANY(%s) AND stato = 'confermata'
            RETURNING {_COLONNE_SPEDIZIONE}
            """,
            (dispatch_confirmation_number, spedizione_ids),
        ).fetchall()
        conn.commit()
    return [_spedizione_da_riga(row) for row in rows]


def assegna_riferimento_corriere(spedizione_id: str) -> int:
    """Alloca (una volta sola) il riferimento numerico da comunicare al
    corriere e lo salva sulla spedizione, restituendolo.

    Serve a BRT, dove quel numero è l'unica chiave con cui la spedizione si
    ritrova e si CANCELLA: va salvato PRIMA di creare la spedizione, non
    dopo. Se la create fallisse a metà — rete caduta, risposta persa — un
    riferimento già nostro permette comunque di chiamare la delete e
    scoprire se qualcosa era nato; un riferimento allocato dopo, no.

    Idempotente: richiamarla su una spedizione che ce l'ha già restituisce
    quello, non ne brucia un altro.
    """
    with get_connection() as conn:
        row = conn.execute(
            """
            UPDATE viscotta.spedizioni
            SET riferimento_corriere = COALESCE(
                riferimento_corriere,
                nextval('viscotta.spedizione_riferimento_corriere_seq')
            )
            WHERE id = %s
            RETURNING riferimento_corriere
            """,
            (spedizione_id,),
        ).fetchone()
        conn.commit()
    if row is None:
        raise ValueError(f"Spedizione {spedizione_id} non trovata")
    return int(row[0])


def salva_numeri_colli(spedizione_id: str, numeri: list[str]) -> None:
    """Segnacolli per collo, nell'ordine dei pesi. Serve a BRT, che numera
    il COLLO e non la spedizione: il parcelID a 18 cifre è il codice a
    barre stampato sull'etichetta, ed è quello che l'autista confronta col
    pacco quando firma il borderò. `shipment_tracking_number` per BRT
    contiene invece il trackingByParcelID a 15 cifre, che è un altro
    codice: metterlo sul borderò vorrebbe dire dare all'autista un numero
    che sul pacco non c'è."""
    if not numeri:
        return
    with get_connection() as conn:
        conn.execute(
            "UPDATE viscotta.spedizioni SET numeri_colli = %s WHERE id = %s",
            (list(numeri), spedizione_id),
        )
        conn.commit()


def fetch_numeri_colli(spedizione_id: str) -> list[str]:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT numeri_colli FROM viscotta.spedizioni WHERE id = %s",
            (spedizione_id,),
        ).fetchone()
    return list(row[0] or []) if row else []


def fetch_riferimento_corriere(spedizione_id: str) -> int | None:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT riferimento_corriere FROM viscotta.spedizioni WHERE id = %s",
            (spedizione_id,),
        ).fetchone()
    return int(row[0]) if row and row[0] is not None else None


# Da 'ritirata' non si torna indietro: con BRT la merce è dall'autista e la
# filiale ha già confermato, con DHL l'AWB è in rete. Da 'bozza' si cancella
# e basta (elimina_spedizione_bozza): annullare serve quando qualcosa di
# reale è già stato emesso.
STATI_ANNULLABILI = ("confermata", "fallita")


def fetch_spedizioni_da_bordero(corriere: str) -> list[dict]:
    """Spedizioni di quel corriere pronte per essere affidate all'autista:
    stato 'confermata', cioè etichetta emessa e merce ancora da noi.

    È esattamente l'elenco che va sul borderò — e il borderò, per BRT, non
    è un modulo di cortesia: è il documento che fa partire la conferma in
    filiale e che sostituisce i singoli DDT davanti a un controllo. Chi è
    già 'ritirata' non ci va: è partito con un borderò precedente."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT s.id, s.order_number, s.shipment_tracking_number, s.numeri_colli,
                   s.pesi_scatoloni_kg, s.contrassegno_forzato_eur,
                   c.company_name, c.city, c.province
            FROM viscotta.spedizioni s
            LEFT JOIN viscotta.orders o ON o.order_number = s.order_number
            LEFT JOIN viscotta.customers c ON c.id = o.customer_id
            WHERE s.corriere = %s AND s.stato = 'confermata'
            ORDER BY s.confermata_at
            """,
            (corriere,),
        ).fetchall()
    return [
        {
            "id": str(r[0]),
            "order_number": r[1],
            # Sul borderò va il numero STAMPATO sul collo, non quello
            # interno: è quello che l'autista confronta col pacco.
            "shipment_tracking_number": (list(r[3] or []) or [r[2]])[0],
            "numeri_colli": list(r[3] or []),
            "pesi_scatoloni_kg": [float(p) for p in r[4]],
            "contrassegno_eur": float(r[5]) if r[5] is not None else None,
            "destinatario": r[6] or r[1],
            "localita": f"{r[7]} ({r[8]})" if r[7] else "",
        }
        for r in rows
    ]


def annulla_spedizione(spedizione_id: str, *, motivo: str) -> dict:
    """Marca la spedizione come abbandonata di proposito.

    NON è 'fallita' (nessun errore: l'abbiamo rifatta) e NON è 'ritirata'
    (non è mai partita). Prima che questo stato esistesse queste righe
    restavano in 'confermata' per sempre, ricomparivano a ogni "cosa c'è da
    ritirare", e messe a 'ritirata' contavano come spedizioni reali in
    qualunque somma di colli, pesi e costi.

    `motivo` è obbligatorio e finisce in `errore`: una spedizione annullata
    senza spiegazione, fra sei mesi, è indistinguibile da un dato sbagliato.
    Dire QUALE spedizione l'ha sostituita è la cosa più utile da scriverci.
    """
    if not (motivo or "").strip():
        raise ValueError("Una spedizione non si annulla senza motivo")
    with get_connection() as conn:
        row = conn.execute(
            f"""
            UPDATE viscotta.spedizioni
            SET stato = 'annullata', ritirata_at = NULL, errore = %s
            WHERE id = %s AND stato = ANY(%s)
            RETURNING {_COLONNE_SPEDIZIONE}
            """,
            (motivo.strip(), spedizione_id, list(STATI_ANNULLABILI)),
        ).fetchone()
        conn.commit()
    if row is None:
        raise ValueError(
            f"Spedizione {spedizione_id} non trovata o in uno stato non annullabile "
            f"(annullabili: {', '.join(STATI_ANNULLABILI)})"
        )
    return _spedizione_da_riga(row)


def segna_spedizione_fallita(spedizione_id: str, *, errore: str) -> None:
    """La bozza resta consultabile (stato 'fallita', non cancellata) —
    l'operatore capisce cos'è andato storto senza dover rifare tutto da
    capo; nessun retry automatico (Sprint 5)."""
    with get_connection() as conn:
        conn.execute(
            "UPDATE viscotta.spedizioni SET stato = 'fallita', errore = %s WHERE id = %s",
            (errore, spedizione_id),
        )
        conn.commit()


def elimina_spedizione_bozza(spedizione_id: str) -> bool:
    """Cancella SOLO se ancora in stato 'bozza' (nessuna chiamata DHL con
    effetto reale è mai avvenuta per questa riga). True se cancellata."""
    with get_connection() as conn:
        cur = conn.execute(
            "DELETE FROM viscotta.spedizioni WHERE id = %s AND stato = 'bozza'",
            (spedizione_id,),
        )
        conn.commit()
        return cur.rowcount > 0


def conferma_collo(order_number: str, indice_collo: int) -> None:
    """Registra la scansione di fine linea per un collo (uno scatolone).
    Idempotente: se il collo era già confermato, non fa nulla (doppia
    scansione per errore non deve rompere il flusso a reparto)."""
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO viscotta.colli_confermati (order_number, indice_collo)
            VALUES (%s, %s)
            ON CONFLICT (order_number, indice_collo) DO NOTHING
            """,
            (order_number, indice_collo),
        )
        conn.commit()


def annulla_conferma_collo(order_number: str, indice_collo: int) -> bool:
    """Annulla una conferma (errore di scansione). True se c'era da annullare."""
    with get_connection() as conn:
        cur = conn.execute(
            "DELETE FROM viscotta.colli_confermati WHERE order_number = %s AND indice_collo = %s",
            (order_number, indice_collo),
        )
        conn.commit()
        return cur.rowcount > 0


def fetch_colli_confermati(order_number: str) -> set[int]:
    with get_connection() as conn:
        righe = conn.execute(
            "SELECT indice_collo FROM viscotta.colli_confermati WHERE order_number = %s",
            (order_number,),
        ).fetchall()
    return {indice for (indice,) in righe}


def fetch_orders_by_delivery_date(data_consegna) -> list[dict]:
    """Tutti gli ordini realmente 'in prenotazione' con questa data di consegna
    richiesta — stesso filtro di vw_lotto_suggerito / Q6. "In prenotazione"
    richiede sia status='submitted' sia un riscontro reale in CRM
    (crm_opportunity_id valorizzato): esistono ordini submitted con
    crm_export_status='exported' ma senza crm_opportunity_id, cioè mai
    arrivati a diventare un'Opportunity in CRM — non vanno cartonizzati.
    Un dict per ordine, righe sku/qta incluse (stessa forma di fetch_order)."""
    with get_connection() as conn:
        ordini = conn.execute(
            """
            SELECT o.id, o.order_number, c.company_name
            FROM viscotta.orders o
            JOIN viscotta.customers c ON c.id = o.customer_id
            WHERE o.status = 'submitted'
              AND o.crm_opportunity_id IS NOT NULL
              AND o.requested_delivery_date = %s
            ORDER BY o.order_number
            """,
            (data_consegna,),
        ).fetchall()

        risultato = []
        for order_id, order_number, cliente in ordini:
            righe = conn.execute(
                "SELECT sku, quantity FROM viscotta.order_items WHERE order_id = %s",
                (order_id,),
            ).fetchall()
            risultato.append({
                "order_number": order_number,
                "cliente": cliente,
                "righe": [{"sku": sku, "qta": float(qta)} for sku, qta in righe],
            })
    return risultato


def fetch_orders_da_spedire(data_da, data_a) -> list[dict]:
    """Come fetch_orders_by_delivery_date, ma su un intervallo di date invece
    che un giorno singolo — per la vista d'insieme "ordini da spedire" del
    reparto (GET /spedizioni/elenco), non per la cartonizzazione di un
    singolo giorno. Stesso filtro "in prenotazione" (status='submitted' +
    crm_opportunity_id valorizzato). Ordinato per data consegna poi ordine."""
    with get_connection() as conn:
        ordini = conn.execute(
            """
            SELECT o.id, o.order_number, c.company_name, o.requested_delivery_date
            FROM viscotta.orders o
            JOIN viscotta.customers c ON c.id = o.customer_id
            WHERE o.status = 'submitted'
              AND o.crm_opportunity_id IS NOT NULL
              AND o.requested_delivery_date BETWEEN %s AND %s
            ORDER BY o.requested_delivery_date, o.order_number
            """,
            (data_da, data_a),
        ).fetchall()

        risultato = []
        for order_id, order_number, cliente, data_consegna in ordini:
            righe = conn.execute(
                "SELECT sku, quantity FROM viscotta.order_items WHERE order_id = %s",
                (order_id,),
            ).fetchall()
            risultato.append({
                "order_number": order_number,
                "cliente": cliente,
                "data_consegna": data_consegna.isoformat() if data_consegna else None,
                "righe": [{"sku": sku, "qta": float(qta)} for sku, qta in righe],
            })
    return risultato


def fetch_elenco_spedizioni(data_da, data_a) -> list[dict]:
    """Come fetch_orders_da_spedire, ma con colli confermati e spedizione
    più recente già inclusi — tutto su una sola connessione. GET
    /spedizioni/elenco usava fetch_orders_da_spedire + una fetch_colli_
    confermati e una fetch_ultima_spedizione_per_ordine PER ORDINE: ogni
    chiamata apriva una nuova connessione all'RDS (nessun pooling), quindi
    con N ordini nella finestra la pagina apriva fino a 1+2N connessioni —
    osservato in pratica (04/09/2026) come pagina lenta/in timeout con una
    finestra di 2 settimane. cartonize_order(righe) resta a carico del
    chiamante (logica pura, non serve il DB)."""
    with get_connection() as conn:
        ordini = conn.execute(
            """
            SELECT o.id, o.order_number, c.company_name, o.requested_delivery_date
            FROM viscotta.orders o
            JOIN viscotta.customers c ON c.id = o.customer_id
            WHERE o.status = 'submitted'
              AND o.crm_opportunity_id IS NOT NULL
              AND o.requested_delivery_date BETWEEN %s AND %s
            ORDER BY o.requested_delivery_date, o.order_number
            """,
            (data_da, data_a),
        ).fetchall()

        risultato = []
        for order_id, order_number, cliente, data_consegna in ordini:
            righe = conn.execute(
                "SELECT sku, quantity FROM viscotta.order_items WHERE order_id = %s",
                (order_id,),
            ).fetchall()
            colli = conn.execute(
                "SELECT indice_collo FROM viscotta.colli_confermati WHERE order_number = %s",
                (order_number,),
            ).fetchall()
            spedizione_row = conn.execute(
                f"""
                SELECT {_COLONNE_SPEDIZIONE} FROM viscotta.spedizioni
                WHERE {_SPEDIZIONE_CONTIENE_ORDINE}
                ORDER BY creata_at DESC
                LIMIT 1
                """,
                (order_number, order_number),
            ).fetchone()
            risultato.append({
                "order_number": order_number,
                "cliente": cliente,
                "data_consegna": data_consegna.isoformat() if data_consegna else None,
                "righe": [{"sku": sku, "qta": float(qta)} for sku, qta in righe],
                "colli_confermati": {indice for (indice,) in colli},
                "spedizione": _spedizione_da_riga(spedizione_row) if spedizione_row else None,
            })
    return risultato


def fetch_elenco_per_ordini(order_numbers: list[str]) -> list[dict]:
    """Come fetch_elenco_spedizioni, ma su un elenco ESPLICITO di ordini
    invece che su un intervallo di date. Serve quando i gruppi di uscita
    non coincidono con le date del Portal: il piano di chiusura di
    miniMRP (nota del 04/11/2026) raggruppa 26 ordini in tre uscite che
    tagliano trasversalmente le `requested_delivery_date` registrate,
    quindi i gruppi non sono ricavabili da una finestra temporale.

    A differenza di fetch_elenco_spedizioni NON applica il filtro "in
    prenotazione" (status='submitted' + crm_opportunity_id valorizzato):
    gli ordini richiesti vengono restituiti comunque, con
    `in_prenotazione` che dice se lo passano. Così un ordine che il
    reparto deve spedire ma che sul Portal non è ancora una Opportunity
    in CRM compare sul cartellone **segnalato**, invece di sparire senza
    che nessuno se ne accorga — caso reale TUTTO PER LA CASA
    (ORD-20261102-5007, crm_opportunity_id vuoto). L'ordine restituito
    segue quello della lista in ingresso, che è l'ordine deciso a monte."""
    with get_connection() as conn:
        ordini = conn.execute(
            """
            SELECT o.id, o.order_number, c.company_name, o.requested_delivery_date,
                   (o.status = 'submitted' AND o.crm_opportunity_id IS NOT NULL) AS in_prenotazione,
                   o.status
            FROM viscotta.orders o
            JOIN viscotta.customers c ON c.id = o.customer_id
            WHERE o.order_number = ANY(%s)
            """,
            (order_numbers,),
        ).fetchall()

        per_numero = {}
        for order_id, order_number, cliente, data_consegna, in_prenotazione, status in ordini:
            righe = conn.execute(
                "SELECT sku, quantity FROM viscotta.order_items WHERE order_id = %s",
                (order_id,),
            ).fetchall()
            colli = conn.execute(
                "SELECT indice_collo FROM viscotta.colli_confermati WHERE order_number = %s",
                (order_number,),
            ).fetchall()
            spedizione_row = conn.execute(
                f"""
                SELECT {_COLONNE_SPEDIZIONE} FROM viscotta.spedizioni
                WHERE {_SPEDIZIONE_CONTIENE_ORDINE}
                ORDER BY creata_at DESC
                LIMIT 1
                """,
                (order_number, order_number),
            ).fetchone()
            per_numero[order_number] = {
                "order_number": order_number,
                "cliente": cliente,
                "data_consegna": data_consegna.isoformat() if data_consegna else None,
                "righe": [{"sku": sku, "qta": float(qta)} for sku, qta in righe],
                "colli_confermati": {indice for (indice,) in colli},
                "spedizione": _spedizione_da_riga(spedizione_row) if spedizione_row else None,
                "in_prenotazione": bool(in_prenotazione),
                "status": status,
            }

    # Gli ordini inesistenti non vengono inventati: restano fuori, e il
    # chiamante li riconosce confrontando le lunghezze.
    return [per_numero[n] for n in order_numbers if n in per_numero]


def fetch_ultima_spedizione_per_ordine(order_number: str) -> dict | None:
    """Spedizione più recente per un ordine (per order_number possono
    esistere più righe nel tempo: una bozza cancellata e poi ricreata, un
    tentativo fallito seguito da uno riuscito). None se non è mai stata
    creata nessuna bozza — l'ordine è "da iniziare", non è un errore.

    Trova anche le spedizioni CONSOLIDATE in cui l'ordine non è il
    capofila ma uno degli ordini_aggregati (vedi
    sql/spedizioni_consolidate.sql)."""
    with get_connection() as conn:
        row = conn.execute(
            f"""
            SELECT {_COLONNE_SPEDIZIONE} FROM viscotta.spedizioni
            WHERE {_SPEDIZIONE_CONTIENE_ORDINE}
            ORDER BY creata_at DESC
            LIMIT 1
            """,
            (order_number, order_number),
        ).fetchone()
    return _spedizione_da_riga(row) if row else None


def fetch_user_by_email(email: str) -> dict | None:
    """Utente reale del Portal (viscotta.users/user_roles) — stesso account,
    stesso hash bcrypt. None se non esiste o non ha nessun ruolo "admin"
    (unico ruolo che dà accesso al reparto: "agent" nel Portal indica agenti
    commerciali esterni, non personale di magazzino)."""
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, email, full_name, password_hash, is_active
            FROM viscotta.users
            WHERE lower(email) = lower(%s)
            """,
            (email,),
        ).fetchone()
        if row is None:
            return None
        user_id, email_reale, full_name, password_hash, is_active = row

        ruoli = conn.execute(
            "SELECT role::text FROM viscotta.user_roles WHERE user_id = %s",
            (user_id,),
        ).fetchall()

    return {
        "id": str(user_id),
        "email": email_reale,
        "full_name": full_name,
        "password_hash": password_hash,
        "is_active": is_active,
        "roles": [r for (r,) in ruoli],
    }


def create_session(user_id: str, ip_address: str | None, user_agent: str | None, ttl_giorni: int = 7) -> tuple[str, str]:
    """Crea una sessione in viscotta.sessions (stessa tabella del Portal,
    login separato). Ritorna (token in chiaro, expires_at ISO) — solo
    l'hash SHA-256 del token viene salvato, come fa il Portal."""
    import hashlib
    import secrets

    token = secrets.token_hex(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    expires_at = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=ttl_giorni)

    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO viscotta.sessions (user_id, token_hash, expires_at, ip_address, user_agent, last_seen_at)
            VALUES (%s, %s, %s, %s, %s, now())
            """,
            (user_id, token_hash, expires_at, ip_address, user_agent),
        )
        conn.commit()

    return token, expires_at.isoformat()


def fetch_session_user(token: str) -> dict | None:
    """Utente per un token di sessione valido (non scaduto, non revocato,
    account attivo, ruolo admin). None altrimenti — niente distinzione tra
    i vari casi di invalidità, al chiamante interessa solo autorizzato/no."""
    import hashlib

    token_hash = hashlib.sha256(token.encode()).hexdigest()

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.email, u.full_name
            FROM viscotta.sessions s
            JOIN viscotta.users u ON u.id = s.user_id
            WHERE s.token_hash = %s
              AND s.revoked_at IS NULL
              AND s.expires_at > now()
              AND u.is_active
            """,
            (token_hash,),
        ).fetchone()
        if row is None:
            return None
        user_id, email, full_name = row

        ruoli = conn.execute(
            "SELECT role::text FROM viscotta.user_roles WHERE user_id = %s",
            (user_id,),
        ).fetchall()

    ruoli = [r for (r,) in ruoli]
    if "admin" not in ruoli:
        return None

    return {"id": str(user_id), "email": email, "full_name": full_name, "roles": ruoli}


def revoke_session(token: str) -> None:
    import hashlib

    token_hash = hashlib.sha256(token.encode()).hexdigest()
    with get_connection() as conn:
        conn.execute(
            "UPDATE viscotta.sessions SET revoked_at = now() WHERE token_hash = %s AND revoked_at IS NULL",
            (token_hash,),
        )
        conn.commit()


def aggiungi_collo_misto(
    order_number: str, formato: str | None, contenuto: list[dict], scatolone_indice: int | None = None,
    etichetta_sku: str | None = None, etichetta_pezzi: int | None = None,
) -> dict:
    """Registra un collo misto (più SKU nella stessa scatola interna,
    decisi a mano dal reparto — vedi sql/colli_misti_manuali.sql).
    contenuto: [{"sku": ..., "pezzi": ...}, ...].

    formato=None + scatolone_indice: gruppo sfuso a scatolone forzato (vedi
    sql/colli_misti_manuali_sfuso_indice.sql, 01/10/2026) — pezzi senza
    scatola interna che l'operatore vuole piazzare in uno scatolone
    specifico del risultato, invece di lasciarli alla cartonizzazione
    automatica.

    etichetta_sku/etichetta_pezzi: l'etichetta del collo riporta questo
    SKU e questa quantità invece di "Collo misto" con l'elenco dei
    componenti — serve quando le paste sfuse del contenuto sono state
    confezionate in un prodotto finito (scatola da 9) che è ciò che va
    presentato a destino. Vedi sql/colli_misti_etichetta_override.sql.
    Il contenuto resta quello reale: è da lì che si calcola il peso."""
    with get_connection() as conn:
        row = conn.execute(
            """
            INSERT INTO viscotta.colli_misti_manuali
                (order_number, formato, contenuto, scatolone_indice, etichetta_sku, etichetta_pezzi)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING id, order_number, formato, contenuto, scatolone_indice,
                      etichetta_sku, etichetta_pezzi
            """,
            (order_number, formato, Jsonb(contenuto), scatolone_indice, etichetta_sku, etichetta_pezzi),
        ).fetchone()
        conn.commit()
    id_, order_number, formato, contenuto, scatolone_indice, etichetta_sku, etichetta_pezzi = row
    return {
        "id": str(id_), "order_number": order_number, "formato": formato,
        "contenuto": contenuto, "scatolone_indice": scatolone_indice,
        "etichetta_sku": etichetta_sku, "etichetta_pezzi": etichetta_pezzi,
    }


def fetch_colli_misti(order_number: str) -> list[dict]:
    """Colli misti registrati per un ordine, più vecchi prima (l'ordine
    in cui sono stati decisi in reparto)."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, formato, contenuto, scatolone_indice, etichetta_sku, etichetta_pezzi
            FROM viscotta.colli_misti_manuali
            WHERE order_number = %s
            ORDER BY creata_at
            """,
            (order_number,),
        ).fetchall()
    return [
        {
            "id": str(id_), "formato": formato, "contenuto": contenuto,
            "scatolone_indice": scatolone_indice,
            "etichetta_sku": etichetta_sku, "etichetta_pezzi": etichetta_pezzi,
        }
        for id_, formato, contenuto, scatolone_indice, etichetta_sku, etichetta_pezzi in rows
    ]


def elimina_collo_misto(collo_id: str) -> bool:
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM viscotta.colli_misti_manuali WHERE id = %s", (collo_id,))
        conn.commit()
    return cur.rowcount > 0


def fetch_colli_misti_per_cartonize(order_number: str) -> list[dict] | None:
    """fetch_colli_misti già nel formato atteso da cartonize_order(...,
    colli_misti=...) — None se non ce ne sono, per passarlo direttamente."""
    colli_misti = [
        {
            "formato": cm["formato"],
            "componenti": cm["contenuto"],
            "scatolone_indice": cm["scatolone_indice"],
            # Override dell'etichetta (vedi
            # sql/colli_misti_etichetta_override.sql): viaggia fino a
            # labels.py attraverso la cartonizzazione, senza entrare nel
            # calcolo del peso, che resta basato sui componenti reali.
            "etichetta_sku": cm["etichetta_sku"],
            "etichetta_pezzi": cm["etichetta_pezzi"],
        }
        for cm in fetch_colli_misti(order_number)
    ]
    return colli_misti or None


def aggiungi_collo_omaggio(order_number: str, nota: str) -> dict:
    """Registra un collo omaggio/promozione (WP40 aggiunto a mano, non da
    riga d'ordine — vedi sql/colli_omaggio_manuali.sql). nota: testo libero
    che finisce stampato sull'etichetta collo insieme alle altre."""
    with get_connection() as conn:
        row = conn.execute(
            """
            INSERT INTO viscotta.colli_omaggio_manuali (order_number, nota)
            VALUES (%s, %s)
            RETURNING id, order_number, nota
            """,
            (order_number, nota),
        ).fetchone()
        conn.commit()
    id_, order_number, nota = row
    return {"id": str(id_), "order_number": order_number, "nota": nota}


def fetch_colli_omaggio(order_number: str) -> list[dict]:
    """Colli omaggio registrati per un ordine, più vecchi prima."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, nota FROM viscotta.colli_omaggio_manuali
            WHERE order_number = %s
            ORDER BY creata_at
            """,
            (order_number,),
        ).fetchall()
    return [{"id": str(id_), "nota": nota} for id_, nota in rows]


def elimina_collo_omaggio(collo_id: str) -> bool:
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM viscotta.colli_omaggio_manuali WHERE id = %s", (collo_id,))
        conn.commit()
    return cur.rowcount > 0


def fetch_spedizioni_tracciabili(data_da, data_a) -> list[dict]:
    """Spedizioni con un tracking number reale (stato 'confermata' o
    'ritirata') per ordini con consegna richiesta nella finestra — la
    lista su cui interrogare il tracciamento del CORRIERE di ciascuna
    (sola lettura). Una riga per order_number: la più recente. Torna anche
    `corriere` e `numeri_colli`, perché con quale numero si traccia lo
    decide l'adapter e non tutti usano shipment_tracking_number.

    Una spedizione CONSOLIDATA (vedi sql/spedizioni_consolidate.sql)
    produce una riga per OGNI suo ordine, capofila e aggregati, tutte con
    lo stesso tracking number: cercando il secondo ordine di un cliente
    consolidato si trova comunque la spedizione che lo trasporta, invece
    di non trovare nulla.

    **LEFT JOIN su `orders` e `customers`, non INNER** (22/12/2026). Con
    l'inner join una spedizione il cui ordine non viene dal Portal spariva
    dalla lista: `SHOPIFY-1016` e' partita con BRT il 09/12 e non compariva
    affatto. Una spedizione che non si vede e' peggio di una che si vede
    con un numero sbagliato - sul numero sbagliato qualcuno inciampa, su
    quella che manca no, e infatti non se n'era accorto nessuno finche' non
    abbiamo contato le spedizioni BRT e ne sono uscite due invece di una.

    Per la stessa ragione la data del periodo e' un `coalesce`: senza riga
    in `orders` non c'e' `requested_delivery_date`, e filtrare su una
    colonna NULL avrebbe rimesso fuori la riga appena fatta entrare,
    stavolta in silenzio dentro una query che dichiara di includerla. Si
    ricade sulle date della spedizione, che per una gia' partita sono
    l'unica cosa che abbiamo.

    Il cliente resta `None`: `spedizioni` non porta nessuno snapshot del
    destinatario, quindi per un ordine fuori Portal non abbiamo il nome.
    Si dice che non c'e', non si inventa."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT ON (so.order_number)
                so.order_number, c.company_name, s.stato,
                s.shipment_tracking_number, s.dispatch_confirmation_number,
                s.tracking_url,
                coalesce(o.requested_delivery_date,
                         s.ritirata_at::date, s.confermata_at::date) AS data_consegna,
                s.pesi_scatoloni_kg, s.corriere, s.numeri_colli
            FROM viscotta.spedizioni s
            CROSS JOIN LATERAL unnest(ARRAY[s.order_number] || s.ordini_aggregati)
                AS so(order_number)
            LEFT JOIN viscotta.orders o ON o.order_number = so.order_number
            LEFT JOIN viscotta.customers c ON c.id = o.customer_id
            WHERE s.stato IN ('confermata', 'ritirata')
              AND s.shipment_tracking_number IS NOT NULL
              AND coalesce(o.requested_delivery_date,
                           s.ritirata_at::date, s.confermata_at::date) BETWEEN %s AND %s
            ORDER BY so.order_number, s.creata_at DESC
            """,
            (data_da, data_a),
        ).fetchall()
    return [
        {
            "order_number": order_number,
            "cliente": cliente,
            "stato": stato,
            "shipment_tracking_number": tracking,
            "dispatch_confirmation_number": prg,
            "tracking_url": tracking_url,
            "data_consegna": data_consegna.isoformat() if data_consegna else None,
            # serve al confronto col peso rilevato da DHL (vedi
            # routers/spedizioni.tracking_spedizioni)
            "pesi_scatoloni_kg": [float(x) for x in pesi] if pesi else [],
            # Con quale corriere è stata fatta QUELLA spedizione: una riga
            # vecchia continua a tracciarsi col suo, anche quando il default
            # sarà cambiato (vedi app/corrieri/__init__.py).
            "corriere": corriere,
            # Segnacolli per collo: con BRT il tracciamento si interroga
            # con il parcelID, non con shipment_tracking_number — lo
            # decide l'adapter (Corriere.identificativo_tracking).
            "numeri_colli": list(numeri or []),
        }
        for (order_number, cliente, stato, tracking, prg, tracking_url,
             data_consegna, pesi, corriere, numeri) in rows
    ]


def fetch_kit_senza_distinta() -> set[str]:
    """SKU attivi con modo_gestione='kit' ma SENZA distinta base — i kit che
    il miniMRP non riesce a esplodere: la riga resta in sospeso nel piano di
    produzione e la merce non viene prodotta. Alcuni di questi (SCATRM05A,
    SCATRS05A) sono invece censiti in cartonize.CONFEZIONI, quindi senza
    questo controllo il piano del giorno escirebbe pulito e il reparto
    imballerebbe una scatola che nessuno ha riempito. Letto a ogni stampa
    perché le distinte le chiude l'utente nel tempo (09/11/2026)."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT k.codice
            FROM viscotta.prodotti k
            LEFT JOIN viscotta.distinta_base d ON d.id_prodotto = k.id
            WHERE k.modo_gestione = 'kit' AND k.attivo
            GROUP BY k.codice
            HAVING count(d.id_componente) = 0
            """
        ).fetchall()
    return {codice for (codice,) in rows}


def crea_spedizione_ritiro_a_mano(
    *, order_number: str, pesi_scatoloni_kg: list[float],
    ordini_aggregati: list[str] | None = None,
) -> dict:
    """Ritiro a mano: la merce lascia la sede senza corriere (il cliente
    passa a prenderla) — vedi sql/spedizioni_ritiro_a_mano.sql.

    Nasce direttamente in stato 'ritirata': non esiste una bozza da
    controllare né una conferma da dare, perché non c'è nessuna chiamata
    con effetto reale da proteggere. `confermata_at` resta NULL — nessuna
    spedizione è mai stata emessa presso un corriere — mentre
    `ritirata_at` è il momento in cui registriamo l'uscita della merce.
    Tracking, etichetta, prezzo e product_code restano vuoti: lo impone
    anche un CHECK a DB, così nessuno li legge come se DHL avesse emesso
    qualcosa."""
    with get_connection() as conn:
        row = conn.execute(
            f"""
            INSERT INTO viscotta.spedizioni
                (order_number, corriere, stato, pesi_scatoloni_kg, ordini_aggregati, ritirata_at)
            VALUES (%s, 'ritiro_a_mano', 'ritirata', %s, %s, now())
            RETURNING {_COLONNE_SPEDIZIONE}
            """,
            (order_number, pesi_scatoloni_kg, ordini_aggregati or []),
        ).fetchone()
        conn.commit()
    return _spedizione_da_riga(row)


def fetch_calendario_spedizione(data_da, data_a) -> list[dict]:
    """Stato del calendario delle partenze: una riga per giorno aperto.

    SOLA LETTURA, e volutamente **senza nessuna decisione**: non dice se un
    ordine ci sta, dice com'e' messo il giorno. La regola di assegnazione
    vive nelle funzioni SQL di `viscotta` (deciso dal titolare il
    22/12/2026): duplicarla qui per rispondere "ci sta" vorrebbe dire
    ricreare le due verita' che quella decisione toglie di mezzo.

    L'occupazione si conta su `orders.shipping_date`, non sulle spedizioni:
    uno slot e' impegnato dal momento in cui e' stato promesso a un
    cliente, molto prima che esista una bozza di spedizione.

    `capacita_spedizione_giorno` e' oggi a ZERO righe, e la LEFT JOIN
    e' al contrario di quanto verrebbe naturale - si parte dai giorni con
    capacita', non dagli ordini - proprio perche' un giorno senza riga **non
    e' un giorno aperto**: comparire qui con "0 posti" lo farebbe sembrare
    un giorno chiuso, che e' un'altra cosa (ferie, festivo) e si dice con
    `posti_totali = 0` e la nota."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT c.giorno, c.posti_totali, c.posti_riservati, c.nota,
                   count(o.order_number) AS occupati,
                   array_remove(array_agg(o.shipping_slot ORDER BY o.shipping_slot), NULL)
                       AS slot_occupati
            FROM viscotta.capacita_spedizione_giorno c
            LEFT JOIN viscotta.orders o ON o.shipping_date = c.giorno
            WHERE c.giorno BETWEEN %s AND %s
            GROUP BY c.giorno, c.posti_totali, c.posti_riservati, c.nota
            ORDER BY c.giorno
            """,
            (data_da, data_a),
        ).fetchall()
    return [
        {
            "giorno": giorno,
            "posti_totali": posti_totali,
            "posti_riservati": posti_riservati,
            "nota": nota,
            "occupati": occupati,
            "slot_occupati": list(slot_occupati or []),
        }
        for (giorno, posti_totali, posti_riservati, nota, occupati, slot_occupati) in rows
    ]


def fetch_colli_per_giorno_partenza(data_da, data_a) -> list[dict]:
    """Per ogni giorno di partenza: gli ordini assegnati con le loro righe, e i
    colli delle spedizioni gia' uscite. SOLA LETTURA.

    **Misura il carico di imballaggio, che dagli slot non si vede.** Il tetto
    deciso dal titolare conta ORDINI - dieci al giorno, piu' due di tolleranza
    sui rinvii - e nessuna soglia sui colli e' stata fissata (decisione del
    21/12/2026, confermata: il contratto col cliente dev'essere uno solo, e due
    tetti che si contraddicono sono peggio di un tetto largo). Conseguenza
    accettata: per il calendario un giorno da dieci ordini piccoli e uno da
    dieci ordini grossi sono lo stesso giorno pieno. Questo e' il numero da
    guardare, **non un limite da rispettare**: se salta, oggi lo scopre chi
    imballa quella mattina.

    Due fonti, e vanno tenute distinte perche' non hanno lo stesso valore:
    `spedizioni.pesi_scatoloni_kg` e' il **fatto** (colli davvero usciti, uno
    per peso pesato), le righe d'ordine sono la **previsione** - vanno passate
    a `cartonize_order`, che e' l'unico posto dove vive la capacita' dei colli
    (vedi `app/cartonize.py`: il miniMRP non la duplica).

    I colli_dichiarati, quando ci sono, vincono sul conteggio dei pesi: sono i
    pacchi reali dichiarati a mano dal reparto quando ha imballato diversamente
    da come avevamo previsto."""
    with get_connection() as conn:
        spedizioni = conn.execute(
            """
            SELECT coalesce(s.ritirata_at::date, o.shipping_date) AS giorno,
                   count(*) AS spedizioni,
                   sum(coalesce(jsonb_array_length(s.colli_dichiarati),
                                array_length(s.pesi_scatoloni_kg, 1), 0)) AS colli
            FROM viscotta.spedizioni s
            LEFT JOIN viscotta.orders o ON o.order_number = s.order_number
            WHERE s.stato IN ('confermata', 'ritirata')
              AND coalesce(s.ritirata_at::date, o.shipping_date) BETWEEN %s AND %s
            GROUP BY 1
            """,
            (data_da, data_a),
        ).fetchall()

        ordini = conn.execute(
            """
            SELECT o.shipping_date, o.order_number, o.shipping_slot,
                   coalesce(json_agg(json_build_object('sku', i.sku, 'qta', i.quantity)
                            ORDER BY i.sku) FILTER (WHERE i.sku IS NOT NULL), '[]') AS righe
            FROM viscotta.orders o
            LEFT JOIN viscotta.order_items i ON i.order_id = o.id
            WHERE o.shipping_date BETWEEN %s AND %s
            GROUP BY o.shipping_date, o.order_number, o.shipping_slot
            ORDER BY o.shipping_date, o.shipping_slot
            """,
            (data_da, data_a),
        ).fetchall()

    reali = {g: (sp, int(colli or 0)) for g, sp, colli in spedizioni}
    per_giorno: dict = {}
    for giorno, order_number, slot, righe in ordini:
        per_giorno.setdefault(giorno, []).append(
            {"order_number": order_number, "shipping_slot": slot,
             "righe": [{"sku": r["sku"], "qta": float(r["qta"])} for r in righe]}
        )
    giorni = sorted(set(reali) | set(per_giorno))
    return [
        {
            "giorno": g,
            "ordini_assegnati": per_giorno.get(g, []),
            "spedizioni_uscite": reali.get(g, (0, 0))[0],
            "colli_usciti": reali.get(g, (0, 0))[1],
        }
        for g in giorni
    ]


def storico_colli_per_giorno() -> dict:
    """Riferimento storico: media e massimo di colli in un giorno di partenza.

    Serve a dare una scala al numero del giorno: "14 colli" non dice niente,
    "14 contro un massimo storico di 27" si'. Il massimo e' il 09/11/2026 - 13
    spedizioni, 27 colli - cioe' un giorno sopra il tetto di 10+2 che sta per
    entrare in vigore, e il 29% sopra i 21 colli che un calendario tarato su
    dieci slot si aspetta. L'esposizione non e' ipotetica: e' gia' successa."""
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT round(avg(colli), 1), max(colli), count(*)
            FROM (
                SELECT sum(coalesce(jsonb_array_length(colli_dichiarati),
                                    array_length(pesi_scatoloni_kg, 1), 0)) AS colli
                FROM viscotta.spedizioni
                WHERE stato = 'ritirata' AND ritirata_at IS NOT NULL
                GROUP BY ritirata_at::date
            ) g
            """
        ).fetchone()
    media, massimo, giorni = row
    return {"media": float(media) if media is not None else None,
            "massimo": int(massimo or 0), "giorni_misurati": int(giorni or 0)}
