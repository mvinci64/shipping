"""Simulazione: con dieci slot al giorno lun-mer, novembre 2026 ci stava?

La domanda nasce da una scoperta: le prenotazioni degli agenti non
dichiarano una data ma una FINESTRA ("inizio novembre", "fine ottobre").
Se la finestra sopravvivesse fino a noi, la data di partenza sarebbe una
NOSTRA decisione dentro otto-dieci giorni, e il carico si potrebbe
livellare invece di ammucchiarsi sul mercoledi'.

IPOTESI DICHIARATA, perche' il catalogo delle schede non e' ancora
completo: la finestra di ogni ordine viene ricostruita dal terzo di mese
in cui cade la consegna richiesta — giorni 1-10 "inizio", 11-20 "meta'",
21-fine "fine". E' un'approssimazione di quello che la scheda dell'agente
avrebbe detto. Quando il catalogo vero sara' pronto, si sostituisce la
finestra e si rilancia: il resto non cambia.

Vincoli applicati:
  - partenze solo lunedi', martedi', mercoledi';
  - tetto di N spedizioni al giorno (default 10);
  - consegna stimata = partenza + 2 giorni lavorativi, accettata anche a 3;
  - la consegna non deve cadere nel giorno di CHIUSURA del destinatario
    (viscotta.customers.closed_days, vedi app/chiusure.py);
  - fra i giorni ammissibili si sceglie quello MENO carico: e' il
    livellamento, ed e' tutta la differenza con una formula fissa.
"""
import argparse
import collections
import datetime
import sys

from dotenv import load_dotenv

load_dotenv('/Users/mvinci/IdeaProjects/shipping/shipping-api/.env')
sys.path.insert(0, '/Users/mvinci/IdeaProjects/shipping/shipping-api')
from app import chiusure, db                                        # noqa: E402

GIORNI = ['lun', 'mar', 'mer', 'gio', 'ven', 'sab', 'dom']


def finestra_dal_terzo(consegna: datetime.date) -> tuple[datetime.date, datetime.date]:
    """Il terzo di mese in cui cade la consegna → la finestra che l'agente
    avrebbe scritto."""
    primo = consegna.replace(day=1)
    if consegna.month == 12:
        ultimo = consegna.replace(day=31)
    else:
        ultimo = consegna.replace(month=consegna.month + 1, day=1) - datetime.timedelta(days=1)
    if consegna.day <= 10:
        return primo, primo + datetime.timedelta(days=9)
    if consegna.day <= 20:
        return primo + datetime.timedelta(days=10), primo + datetime.timedelta(days=19)
    return primo + datetime.timedelta(days=20), ultimo


def piu_giorni_lavorativi(giorno: datetime.date, quanti: int) -> datetime.date:
    for _ in range(quanti):
        giorno += datetime.timedelta(days=1)
        while giorno.weekday() >= 5:
            giorno += datetime.timedelta(days=1)
    return giorno


def simula(anno: int, mese: int, slot: int, verbose: bool = True) -> dict:
    with db.get_connection() as conn:
        ordini = conn.execute("""
            SELECT o.order_number, o.requested_delivery_date, c.company_name, c.closed_days
            FROM viscotta.orders o JOIN viscotta.customers c ON c.id = o.customer_id
            WHERE o.status = 'submitted' AND o.requested_delivery_date IS NOT NULL
              AND date_trunc('month', o.requested_delivery_date) = make_date(%s, %s, 1)
            ORDER BY o.requested_delivery_date
        """, (anno, mese)).fetchall()

    occupati: collections.Counter = collections.Counter()
    assegnati, respinti = [], []
    for numero, consegna, cliente, chiusi in ordini:
        inizio, fine = finestra_dal_terzo(consegna)
        candidati = []
        giorno = inizio - datetime.timedelta(days=7)
        while giorno <= fine:
            if giorno.weekday() <= 2:
                for ritardo in (2, 3):
                    arrivo = piu_giorni_lavorativi(giorno, ritardo)
                    if inizio <= arrivo <= fine and not chiusure.avviso_consegna(chiusi, arrivo):
                        candidati.append((giorno, arrivo))
                        break
            giorno += datetime.timedelta(days=1)
        liberi = [(occupati[g], g, a) for g, a in candidati if occupati[g] < slot]
        if not liberi:
            respinti.append((numero, cliente, consegna, inizio, fine))
            continue
        _, scelto, arrivo = min(liberi)
        occupati[scelto] += 1
        assegnati.append((numero, cliente, consegna, scelto, arrivo))

    if verbose:
        print(f"=== {anno}-{mese:02d} · {len(ordini)} ordini · tetto {slot}/giorno lun-mer ===")
        print(f"assegnati: {len(assegnati)} · non collocabili: {len(respinti)}\n")
        print("carico per giorno di partenza:")
        for g in sorted(occupati):
            print(f"   {g} {GIORNI[g.weekday()]}  {occupati[g]:2}/{slot}  {'█'*occupati[g]}")
        if respinti:
            print("\nnon collocabili:")
            for numero, cliente, consegna, i, f in respinti:
                print(f"   {numero}  {cliente[:30]:30} consegna {consegna} · finestra {i}→{f}")
    return {"ordini": len(ordini), "assegnati": len(assegnati),
            "respinti": len(respinti), "occupati": dict(occupati)}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--anno", type=int, default=2026)
    p.add_argument("--mese", type=int, default=11)
    p.add_argument("--slot", type=int, default=10)
    a = p.parse_args()
    simula(a.anno, a.mese, a.slot)
