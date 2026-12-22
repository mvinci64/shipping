"""Casi di confronto per le funzioni SQL di assegnazione (viscotta, 068).

`app/slot.py` e' la **specifica eseguibile** della regola: deciso il
22/12/2026 che la regola vive nelle funzioni SQL, questo script emette i casi
in forma di tabella input/output **generandoli dal nostro codice**, non
trascrivendoli a mano - una trascrizione e' proprio il modo in cui le due
implementazioni divergono senza che nessun test fallisca.

Il BI esegue gli stessi casi in SQL. Dove divergono, si guarda chi ha ragione
PRIMA di toccare il codice.

Settimana di prova: lun 11/01 - ven 15/01/2027, `posti_totali=12`,
`posti_riservati=2` (la stessa dell'appendice D della 062).

Uso:  python scripts/casi_confronto_slot.py          (tabella leggibile)
      python scripts/casi_confronto_slot.py --sql    (VALUES per il confronto)
"""
import datetime
import sys

sys.path.insert(0, '/Users/mvinci/IdeaProjects/shipping/shipping-api')
from app import slot                                                # noqa: E402

SQL = "--sql" in sys.argv

LUN, MAR, MER = (datetime.date(2027, 1, d) for d in (11, 12, 13))
GIO, VEN = datetime.date(2027, 1, 14), datetime.date(2027, 1, 15)
LUN_DOPO = datetime.date(2027, 1, 18)
ORIZZONTE = datetime.date(2027, 12, 22)   # ultima partenza utile del 2027


class Cap:
    def __init__(self, posti_totali=12, posti_riservati=2, nota=None):
        self.posti_totali, self.posti_riservati, self.nota = posti_totali, posti_riservati, nota


# (descrizione, giorno, capacita, occupati_giorno, occupati_settimana, orizzonte)
PRENOTAZIONI = [
    ("giorno libero", LUN, Cap(), 0, 0, ORIZZONTE),
    ("ultimo posto prenotabile", LUN, Cap(), 9, 9, ORIZZONTE),
    ("decimo occupato: pieno per chi prenota", LUN, Cap(), 10, 10, ORIZZONTE),
    ("la tolleranza non si vede in prenotazione", LUN, Cap(), 11, 11, ORIZZONTE),
    ("settimana al tetto", MAR, Cap(), 0, 30, ORIZZONTE),
    ("giovedì non è giorno di partenza", GIO, Cap(), 0, 0, ORIZZONTE),
    ("venerdì nemmeno", VEN, Cap(), 0, 0, ORIZZONTE),
    ("giorno azzerato per ferie", MER, Cap(0, 0, "ferie 09-22/08"), 0, 0, ORIZZONTE),
    ("oltre l'orizzonte", datetime.date(2028, 1, 10), None, 0, 0, ORIZZONTE),
    ("buco dentro il calendario aperto", LUN, None, 0, 0, ORIZZONTE),
]

# (descrizione, destinazione, capacita, occ_dest, occ_sett_dest, origine, eccezione)
RINVII = [
    ("rinvio nella tolleranza", MER, Cap(), 10, 12, MAR, False),
    ("rinvio all'undicesimo", MER, Cap(), 11, 13, MAR, False),
    ("rinvio al dodicesimo: pieno anche per il rinvio", MER, Cap(), 12, 14, MAR, False),
    ("rinvio fra settimane con settimana piena", LUN_DOPO, Cap(), 0, 30, MER, False),
    ("eccezione giovedì da un rinvio di mercoledì", GIO, None, 0, 0, MER, True),
    ("eccezione giovedì da un rinvio di lunedì", GIO, None, 0, 0, LUN, True),
    ("eccezione verso lunedì non esiste", LUN, Cap(), 0, 0, MER, True),
]


def codice(esito):
    return "OK" if esito else esito.rifiuto.name


def dettaglio(esito):
    return esito.dettaglio if not esito else ""


righe = []
for desc, giorno, cap, og, os_, orizz in PRENOTAZIONI:
    e = slot.valuta_assegnazione(giorno, cap, og, os_, orizzonte=orizz)
    righe.append(("assegnazione", desc, giorno, og, os_, codice(e), dettaglio(e)))
for desc, dest, cap, od, osd, orig, ecc in RINVII:
    e = slot.valuta_rinvio(dest, cap, od, osd, orig, eccezione=ecc, orizzonte=ORIZZONTE)
    righe.append(("rinvio", desc, dest, od, osd, codice(e), dettaglio(e)))

# lo slot assegnato: in coda, con il riuso che NON e' qui (lo decide la 068
# guardando il cliente) - qui c'e' solo la numerazione
SLOT = [
    ("coda su giorno vuoto", set(), 12, None),
    ("coda con 1-10 presi", set(range(1, 11)), 12, None),
    ("coda con un buco in mezzo", {1, 2, 4, 5}, 12, None),
    # la valvola: max+1 sforerebbe, si ricade sul primo libero invece di
    # rifiutare un giorno vuoto per undici dodicesimi
    ("solo la 12 occupata", {12}, 12, None),
    ("la 1 e la 12 occupate", {1, 12}, 12, None),
    ("giorno pieno fino a 12", set(range(1, 13)), 12, None),
]
SLOT = [(c, occ, tot, slot.slot_per_rinvio(occ, tot)) for c, occ, tot, _ in SLOT]

if SQL:
    print("-- generato da shipping-api/scripts/casi_confronto_slot.py")
    print("-- confronto con le funzioni della 068, stessa settimana e stessa capacità")
    print("WITH atteso(tipo, caso, giorno, occupati, settimana, codice, dettaglio) AS (VALUES")
    print(",\n".join(
        f"  ('{t}', '{c.replace(chr(39), chr(39)*2)}', DATE '{g}', {og}, {os_}, "
        f"'{cod}', {'NULL' if not det else chr(39) + det.replace(chr(39), chr(39)*2) + chr(39)})"
        for t, c, g, og, os_, cod, det in righe))
    print(")\nSELECT * FROM atteso;")
    print("\n-- numerazione dello slot (in coda):")
    print("WITH atteso_slot(caso, slot_occupati, posti_totali, slot_atteso) AS (VALUES")
    print(",\n".join(
        f"  ('{c}', ARRAY{sorted(occ)}::int[], {tot}, {n if n is not None else 'NULL'})"
        for c, occ, tot, n in SLOT))
    print(")\nSELECT * FROM atteso_slot;")
else:
    print(f"{'tipo':13} {'caso':48} {'giorno':11} {'occ':>4} {'sett':>5}  esito")
    print("-" * 118)
    for t, c, g, og, os_, cod, det in righe:
        print(f"{t:13} {c:48} {g:%d/%m/%Y} {og:>4} {os_:>5}  {cod}"
              f"{'  (' + det + ')' if det else ''}")
    print()
    print(f"{'numerazione slot':48} {'occupati':26} {'posti':>6}  atteso")
    print("-" * 118)
    for c, occ, tot, n in SLOT:
        print(f"{c:48} {str(sorted(occ)):26} {tot:>6}  {n if n is not None else 'nessuno libero'}")
