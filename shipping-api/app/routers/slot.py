"""Calendario delle partenze: quali giorni sono aperti e quanto sono pieni.

**Qui non si assegna niente.** La regola di assegnazione e di rinvio vive
in due funzioni SQL in `viscotta` (deciso dal titolare il 22/12/2026, su
proposta del BI): il motivo e' che nessun vincolo di unicita' su
(`shipping_date`, `shipping_slot`) e' esprimibile nel database, quindi con
la regola scritta in due codici - il loro TypeScript e il nostro Python -
"un giorno-posizione = un cliente" non avrebbe nessun presidio, e due
prenotazioni concorrenti riceverebbero la stessa posizione.

Da cui la disciplina di questo modulo: espone lo **stato**, mai il
giudizio. `app/slot.py` resta come specifica eseguibile da cui si scrivono
le funzioni SQL, e `tests/test_slot.py` come batteria di confronto, ma non
deve tornare nel percorso di decisione: chiamarlo da qui per rispondere
"ci sta" ricostruirebbe esattamente la seconda verita' che la decisione
toglie di mezzo.
"""
import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import cartonize, db, slot

router = APIRouter()


class GiornoCalendario(BaseModel):
    giorno: datetime.date
    #: Com'e' dimensionato il giorno. `posti_totali = 0` vuol dire giorno
    #: CHIUSO (ferie, festivo, laboratorio fermo) e la `nota` dice perche':
    #: e' un'informazione diversa da "pieno", e l'operatore reagisce in modo
    #: diverso alle due.
    posti_totali: int
    posti_riservati: int
    nota: str | None
    #: Quanti posti vede chi prenota: il totale meno la riserva. La riserva
    #: non e' una quota per il last-minute (che non esiste: 2 ordini su 71
    #: sotto i due giorni), serve ai rinvii, che sono il 48% dei casi.
    posti_prenotabili: int
    #: Ordini che hanno gia' `shipping_date` su questo giorno. Si conta sugli
    #: ORDINI, non sulle spedizioni: un posto e' impegnato da quando e' stato
    #: promesso a un cliente, molto prima che esista una bozza.
    occupati: int
    slot_occupati: list[int]
    #: Vero se il giorno e' pieno per chi PRENOTA. Non dice niente su un
    #: rinvio, che ha due posti di tolleranza in piu': quella valutazione la
    #: fa la funzione SQL, non questa vista.
    pieno_per_prenotazione: bool


class Calendario(BaseModel):
    """Lo stato, piu' i due numeri che spiegano perche' un giorno manca."""

    giorni: list[GiornoCalendario]
    #: Ultima partenza utile: il massimo dei giorni con posti, NON
    #: `max(giorno)`. Nel 2027 le righe arrivano a mer 29/12 ma il 27, 28 e
    #: 29 sono azzerati per la chiusura: `max(giorno)` sbaglierebbe di una
    #: settimana.
    ultima_partenza_utile: datetime.date | None
    #: Nessuna riga nel periodo. Oggi e' il caso NORMALE, non un guasto:
    #: `capacita_spedizione_giorno` e' deliberatamente vuota finche' il
    #: titolare non fa aprire il calendario. Nessun numero scritto in codice,
    #: percio' nessun giorno apribile per difetto.
    calendario_non_aperto: bool


@router.get("/slot/calendario", response_model=Calendario)
def calendario_partenze(
    data_da: datetime.date | None = None, data_a: datetime.date | None = None,
) -> Calendario:
    """Stato del calendario delle partenze nel periodo (default: oggi + 30
    giorni). Sola lettura, nessun effetto, nessuna assegnazione."""
    oggi = datetime.date.today()
    data_da = data_da or oggi
    data_a = data_a or (oggi + datetime.timedelta(days=30))
    if data_a < data_da:
        raise HTTPException(status_code=422, detail="data_a precedente a data_da")

    righe = db.fetch_calendario_spedizione(data_da, data_a)
    giorni = []
    for r in righe:
        prenotabili = slot.posti_prenotabili(r["posti_totali"], r["posti_riservati"])
        giorni.append(GiornoCalendario(
            giorno=r["giorno"], posti_totali=r["posti_totali"],
            posti_riservati=r["posti_riservati"], nota=r["nota"],
            posti_prenotabili=prenotabili, occupati=r["occupati"],
            slot_occupati=r["slot_occupati"],
            pieno_per_prenotazione=r["occupati"] >= prenotabili,
        ))
    aperti = [g.giorno for g in giorni if g.posti_totali > 0]
    return Calendario(
        giorni=giorni,
        ultima_partenza_utile=max(aperti) if aperti else None,
        calendario_non_aperto=not righe,
    )


class ColliGiorno(BaseModel):
    giorno: datetime.date
    ordini: int
    #: Posizioni distinte occupate. NON coincide con `ordini`: due ordini dello
    #: stesso cliente condividono la posizione (`riuso_cliente` della 068), e in
    #: quel caso sono **un collo in più, non uno slot in più**. Il tetto di
    #: dieci conta le posizioni; il carico di imballaggio conta gli ordini. Chi
    #: legge un numero solo sbaglia una delle due letture, e la differenza fra i
    #: due è l'unica cosa che dice se il giorno è pieno o solo pesante.
    posizioni_occupate: int
    #: Colli PREVISTI dalla cartonizzazione degli ordini assegnati a questo
    #: giorno. Previsione, non fatto: la capacità dei colli vive solo in
    #: `app/cartonize.py` e il conto cambia se il reparto imballa diversamente.
    colli_previsti: int
    #: Colli davvero usciti, dalle spedizioni di quel giorno: `colli_dichiarati`
    #: quando il reparto li ha dichiarati a mano, altrimenti un collo per peso
    #: pesato. Questo è il fatto.
    colli_usciti: int
    spedizioni_uscite: int
    #: Ordini la cui cartonizzazione è INCOMPLETA: SKU non censito o quantità
    #: frazionaria. `cartonize_order` non solleva niente in questi casi - li
    #: riporta in `non_censiti` e `quantita_frazionarie` e restituisce gli
    #: scatoloni che sa fare - quindi il totale del giorno **è più basso del
    #: vero** e senza questa lista si legge come una giornata leggera. La
    #: quantità frazionaria è la peggiore delle due: una riga da 0,3 viene
    #: troncata a zero pezzi e sparisce senza che niente lo dica.
    ordini_incompleti: list[str]


class ColliPerGiorno(BaseModel):
    """Carico di imballaggio per giorno di partenza.

    **Un numero da guardare, non un limite da rispettare.** Il tetto deciso dal
    titolare conta ordini e non colli, e nessuna soglia sui colli è stata
    fissata (21/12/2026): per il calendario dieci ordini piccoli e dieci grossi
    sono lo stesso giorno pieno. Questa vista è l'unico posto da cui si vede
    arrivare un lunedì pesante prima della mattina in cui si imballa.
    """

    giorni: list[ColliGiorno]
    #: Media e massimo storici, per dare una scala al numero del giorno: "14
    #: colli" non dice niente, "14 contro un massimo di 27" sì.
    storico_media: float | None
    storico_massimo: int
    storico_giorni_misurati: int


@router.get("/slot/colli-per-giorno", response_model=ColliPerGiorno)
def colli_per_giorno(
    data_da: datetime.date | None = None, data_a: datetime.date | None = None,
) -> ColliPerGiorno:
    """Colli per giorno di partenza nel periodo (default: oggi + 30 giorni).
    Sola lettura, nessun effetto."""
    oggi = datetime.date.today()
    data_da = data_da or oggi
    data_a = data_a or (oggi + datetime.timedelta(days=30))
    if data_a < data_da:
        raise HTTPException(status_code=422, detail="data_a precedente a data_da")

    giorni = []
    for r in db.fetch_colli_per_giorno_partenza(data_da, data_a):
        previsti, incompleti = 0, []
        for ordine in r["ordini_assegnati"]:
            esito = cartonize.cartonize_order(
                ordine["righe"],
                colli_misti=db.fetch_colli_misti_per_cartonize(ordine["order_number"]),
            )
            # Gli scatoloni che sa fare si contano comunque: scartare l'ordine
            # intero renderebbe il totale più sbagliato, non più prudente. Ma
            # l'ordine va nominato, perché quella parte di merce nel numero non
            # c'è e il totale è più basso del vero.
            previsti += len(esito["scatoloni"])
            if esito["non_censiti"] or esito["quantita_frazionarie"]:
                incompleti.append(ordine["order_number"])
        posizioni = {o["shipping_slot"] for o in r["ordini_assegnati"]
                     if o["shipping_slot"] is not None}
        giorni.append(ColliGiorno(
            giorno=r["giorno"], ordini=len(r["ordini_assegnati"]),
            posizioni_occupate=len(posizioni),
            colli_previsti=previsti, colli_usciti=r["colli_usciti"],
            spedizioni_uscite=r["spedizioni_uscite"],
            ordini_incompleti=incompleti,
        ))
    storico = db.storico_colli_per_giorno()
    return ColliPerGiorno(
        giorni=giorni, storico_media=storico["media"],
        storico_massimo=storico["massimo"],
        storico_giorni_misurati=storico["giorni_misurati"],
    )
