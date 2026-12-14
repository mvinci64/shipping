"""Dimensionamento degli slot di spedizione sui dati veri. Sola lettura.

Risponde a: quante spedizioni escono per giorno e per settimana, in che
giorni si chiedono le consegne, con quanto preavviso si ordina, e - la
domanda che conta - quante PARTENZE servirebbero in un singolo giorno se
ogni consegna partisse due giorni lavorativi prima.

L'ultima e' quella decisiva: il volume settimanale sta largamente sotto i
30, ma le consegne si ammucchiano su giovedi' e venerdi' e quindi le
partenze si ammucchiano di mercoledi'. Un tetto settimanale non lo
intercetta; uno giornaliero si'.

Rifabile a ogni revisione del tetto: `python scripts/slot_capacita.py`
"""
import collections
import datetime
import statistics
import sys

from dotenv import load_dotenv

load_dotenv('/Users/mvinci/IdeaProjects/shipping/shipping-api/.env')
sys.path.insert(0, '/Users/mvinci/IdeaProjects/shipping/shipping-api')
from app import db                                                  # noqa: E402

GIORNI = ['lun', 'mar', 'mer', 'gio', 'ven', 'sab', 'dom']
SLOT_GIORNO = 10


def partenza(consegna: datetime.date) -> datetime.date:
    """Consegna meno due giorni lavorativi, riportata a lunedi'-mercoledi'."""
    giorno = consegna
    for _ in range(2):
        giorno -= datetime.timedelta(days=1)
        while giorno.weekday() >= 5:
            giorno -= datetime.timedelta(days=1)
    while giorno.weekday() > 2:
        giorno -= datetime.timedelta(days=1)
    return giorno


with db.get_connection() as conn:
    uscite = [r[0].date() for r in conn.execute("""
        SELECT ritirata_at FROM viscotta.spedizioni
        WHERE stato='ritirata' AND ritirata_at IS NOT NULL AND corriere <> 'ritiro_a_mano'
    """).fetchall()]
    ordini = conn.execute("""
        SELECT created_at::date, requested_delivery_date FROM viscotta.orders
        WHERE status='submitted' AND requested_delivery_date IS NOT NULL
    """).fetchall()

per_giorno = collections.Counter(uscite)
per_sett = collections.Counter(d.isocalendar()[:2] for d in uscite)
print(f"spedizioni uscite: {len(uscite)}  ({min(uscite)} → {max(uscite)})")
print(f"  al giorno:    mediana {statistics.median(per_giorno.values()):.0f} · max {max(per_giorno.values())}")
print(f"  a settimana:  mediana {statistics.median(per_sett.values()):.0f} · max {max(per_sett.values())}")

dow = collections.Counter(d.weekday() for d in uscite)
lun_mer = sum(dow.get(d, 0) for d in (0, 1, 2))
print(f"  lun-mer: {100*lun_mer/len(uscite):.0f}% delle uscite")

preavviso = sorted((c - o).days for o, c in ordini if (c - o).days >= 0)
print(f"\npreavviso ordine→consegna: mediana {statistics.median(preavviso):.0f} giorni · "
      f"sotto i 2 giorni {sum(1 for x in preavviso if x <= 2)}/{len(preavviso)}")

part = collections.Counter(partenza(c) for _, c in ordini)
sforano = {g: n for g, n in part.items() if n > SLOT_GIORNO}
print(f"\npartenze necessarie in un giorno: max {max(part.values())} · "
      f"giorni oltre {SLOT_GIORNO} slot: {len(sforano)}")
for g, n in sorted(sforano.items(), key=lambda x: -x[1]):
    print(f"   {g} {GIORNI[g.weekday()]}  {n} partenze  → ne avanzano {n - SLOT_GIORNO}")
