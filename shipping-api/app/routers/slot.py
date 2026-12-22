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

from app import db, slot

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
