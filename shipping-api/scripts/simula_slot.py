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
  - fra i giorni ammissibili si riempie A GIRI: primo giro lunedi',
    martedi', mercoledi'; poi secondo giro, e cosi' via fino a dieci.
    Il numero del giro E' il numero di slot (1-10), ed e' anche la
    PRIORITA' di quel giorno: lo slot 1 si imballa per primo.

Quello che la prenotazione deve restituire (decisione del titolare,
15/12/2026) non e' solo "c'e' posto": e' **data di partenza + numero di
slot**. Il cliente sa quando parte la sua merce e in che posizione; il
laboratorio sa in che ordine imballare.
"""
import argparse
import collections
import csv
import datetime
import sys

from dotenv import load_dotenv

load_dotenv('/Users/mvinci/IdeaProjects/shipping/shipping-api/.env')
sys.path.insert(0, '/Users/mvinci/IdeaProjects/shipping/shipping-api')
from app import chiusure, db                                        # noqa: E402

GIORNI = ['lun', 'mar', 'mer', 'gio', 'ven', 'sab', 'dom']


MESI_NOME = {m: i + 1 for i, m in enumerate(
    "gennaio febbraio marzo aprile maggio giugno luglio agosto "
    "settembre ottobre novembre dicembre".split())}


def finestra_dichiarata(quando: str, mese: str, anno: int) -> tuple[datetime.date, datetime.date] | None:
    """La finestra COME L'HA SCRITTA L'AGENTE: "fine ottobre", "inizio
    novembre", "metà settembre". Tre decadi per mese, e "pronta" vale
    tutto il mese.

    Questa è la fonte vera; `finestra_dal_terzo` è il ripiego usato finché
    il catalogo delle schede non esiste."""
    quando = (quando or "").strip().lower().rstrip("'").replace("à", "a")
    numero = MESI_NOME.get((mese or "").strip().lower())
    if not quando or not numero:
        return None
    primo = datetime.date(anno, numero, 1)
    ultimo = (datetime.date(anno + (numero == 12), numero % 12 + 1, 1)
              - datetime.timedelta(days=1))
    if quando.startswith("inizio"):
        return primo, primo + datetime.timedelta(days=9)
    if quando.startswith("meta"):
        return primo + datetime.timedelta(days=10), primo + datetime.timedelta(days=19)
    if quando.startswith("fine"):
        return primo + datetime.timedelta(days=20), ultimo
    if quando.startswith("pronta"):
        return primo, ultimo
    return None


def carica_catalogo(percorso: str) -> dict[str, tuple[datetime.date, datetime.date]]:
    """Catalogo delle schede agenti → finestra per numero d'ordine.

    Colonne attese (le altre si ignorano): `ordine_a_portale`,
    `finestra_quando`, `finestra_mese`, `anno`. Le righe senza ordine o
    senza finestra leggibile vengono saltate: il catalogo si compila a
    mano, e una riga incompleta non deve far fallire tutto."""
    finestre = {}
    with open(percorso, newline="") as f:
        for riga in csv.DictReader(f):
            ordine = (riga.get("ordine_a_portale") or "").strip()
            if not ordine:
                continue
            anno = (riga.get("anno") or "").strip()
            mese_cartella = (riga.get("mese_cartella") or "").strip()
            anno = int(anno) if anno.isdigit() else (
                int(mese_cartella[:4]) if mese_cartella[:4].isdigit() else 0)
            finestra = finestra_dichiarata(
                riga.get("finestra_quando", ""), riga.get("finestra_mese", ""), anno)
            if finestra:
                finestre[ordine] = finestra
    return finestre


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


def simula(anno: int, mese: int, slot: int, verbose: bool = True,
           catalogo: str | None = None) -> dict:
    with db.get_connection() as conn:
        ordini = conn.execute("""
            SELECT o.order_number, o.requested_delivery_date, c.company_name, c.closed_days
            FROM viscotta.orders o JOIN viscotta.customers c ON c.id = o.customer_id
            WHERE o.status = 'submitted' AND o.requested_delivery_date IS NOT NULL
              AND date_trunc('month', o.requested_delivery_date) = make_date(%s, %s, 1)
            ORDER BY o.requested_delivery_date
        """, (anno, mese)).fetchall()

    finestre_vere = carica_catalogo(catalogo) if catalogo else {}
    da_catalogo, ricostruite = 0, 0

    occupati: collections.Counter = collections.Counter()
    assegnati, respinti = [], []
    for numero, consegna, cliente, chiusi in ordini:
        if numero in finestre_vere:
            inizio, fine = finestre_vere[numero]
            da_catalogo += 1
        else:
            inizio, fine = finestra_dal_terzo(consegna)
            ricostruite += 1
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
        # Riempimento a giri: fra i giorni ammissibili vince quello che
        # sta nel giro piu' basso; a parita' di giro, il piu' vicino nel
        # tempo — che dentro una settimana vuol dire lunedi', poi
        # martedi', poi mercoledi'. Il giro assegnato e' il numero di slot.
        liberi = [(occupati[g], g, a) for g, a in candidati if occupati[g] < slot]
        if not liberi:
            respinti.append((numero, cliente, consegna, inizio, fine))
            continue
        _, scelto, arrivo = min(liberi)
        occupati[scelto] += 1
        numero_slot = occupati[scelto]
        assegnati.append((numero, cliente, consegna, scelto, numero_slot, arrivo))

    if verbose:
        print(f"=== {anno}-{mese:02d} · {len(ordini)} ordini · tetto {slot}/giorno lun-mer ===")
        if catalogo:
            print(f"finestre dal catalogo: {da_catalogo} · ricostruite dal terzo di mese: "
                  f"{ricostruite}")
        else:
            print("finestre TUTTE ricostruite dal terzo di mese (nessun catalogo passato)")
        print(f"assegnati: {len(assegnati)} · non collocabili: {len(respinti)}\n")
        print("carico per giorno di partenza (slot occupati):")
        for g in sorted(occupati):
            print(f"   {g} {GIORNI[g.weekday()]}  {occupati[g]:2}/{slot}  {'█'*occupati[g]}")
        picco = max(occupati.values()) if occupati else 0
        print(f"\n   slot massimo assegnato: {picco} su {slot}")
        print("\ncosa restituirebbe la prenotazione (prime 12):")
        print(f"   {'ordine':26} {'cliente':28} {'parte':12} {'slot':>4}  consegna")
        for numero, cliente, consegna, giorno, posizione, arrivo in assegnati[:12]:
            print(f"   {numero:26} {cliente[:27]:28} {giorno} {GIORNI[giorno.weekday()]} "
                  f"{posizione:4}  {arrivo} {GIORNI[arrivo.weekday()]}")
        if respinti:
            print("\nnon collocabili:")
            for numero, cliente, consegna, i, f in respinti:
                print(f"   {numero}  {cliente[:30]:30} consegna {consegna} · finestra {i}→{f}")
    return {"ordini": len(ordini), "assegnati": len(assegnati),
            "respinti": len(respinti), "occupati": dict(occupati),
            "assegnazioni": assegnati, "da_catalogo": da_catalogo,
            "ricostruite": ricostruite}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--anno", type=int, default=2026)
    p.add_argument("--mese", type=int, default=11)
    p.add_argument("--slot", type=int, default=10)
    p.add_argument("--catalogo", default=None,
                   help="CSV delle schede agenti (tmp_out/catalogo_prenotazioni.csv)")
    a = p.parse_args()
    simula(a.anno, a.mese, a.slot, catalogo=a.catalogo)
