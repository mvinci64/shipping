"""Riallinea `spedizioni.ritirata_at` al ritiro VERO.

Perché serviva: fino al 13/12/2026 registravamo `now()` al momento in cui
PRENOTAVAMO il ritiro, e lo spacciavamo per la partenza della merce. Su 123
spedizioni DHL ritirate, 113 avevano la data sbagliata — quasi tutte di un
giorno, ma fino a quattro quando la prenotazione cadeva prima del fine
settimana e il ritiro avveniva il lunedì.

Fonte della verità, in ordine:
  1. il checkpoint "Shipment picked up" del tracking DHL — il ritiro
     AVVENUTO, con l'ora esatta;
  2. la data dentro il riferimento di ritiro `PRGyymmdd…` — il ritiro
     PRENOTATO, usato solo se il tracking non risponde più.
Chi non ha né l'uno né l'altro resta com'è: meglio un dato vecchio che un
dato inventato.

L'ora del checkpoint è ora locale italiana: si interpreta con Europe/Rome,
così settembre (ora legale) e dicembre (solare) non si spostano di un'ora.

Idempotente: rilanciarlo non cambia nulla se le date sono già giuste.
"""
import datetime
import re
import sys
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv('/Users/mvinci/IdeaProjects/shipping/shipping-api/.env')
sys.path.insert(0, '/Users/mvinci/IdeaProjects/shipping/shipping-api')
from app import db, dhl                                            # noqa: E402

ROMA = ZoneInfo("Europe/Rome")
PRG = re.compile(r'^PRG(\d{2})(\d{2})(\d{2})')
SCRIVI = "--scrivi" in sys.argv

with db.get_connection() as conn:
    righe = conn.execute("""
        SELECT id, order_number, shipment_tracking_number,
               dispatch_confirmation_number, ritirata_at
        FROM viscotta.spedizioni
        WHERE corriere = 'dhl' AND stato = 'ritirata' AND ritirata_at IS NOT NULL
        ORDER BY ritirata_at
    """).fetchall()

corrette, invariate, senza_fonte = 0, 0, []
for sped_id, ordine, awb, prg, ritirata_at in righe:
    vera = None
    try:
        tracciamento = dhl.traccia_spedizione(awb)
        evento = next((e for e in tracciamento['eventi']
                       if 'picked up' in e['descrizione'].lower()), None)
        if evento:
            vera = datetime.datetime.fromisoformat(evento['data']).replace(tzinfo=ROMA)
    except Exception:
        pass
    if vera is None and prg and (m := PRG.match(prg)):
        aa, mm, gg = (int(x) for x in m.groups())
        try:
            vera = datetime.datetime(2000 + aa, mm, gg, tzinfo=ROMA)
        except ValueError:
            vera = None
    if vera is None:
        senza_fonte.append(ordine)
        continue
    if vera.date() == ritirata_at.date():
        invariate += 1
        continue
    corrette += 1
    if SCRIVI:
        with db.get_connection() as conn:
            conn.execute("UPDATE viscotta.spedizioni SET ritirata_at = %s WHERE id = %s",
                         (vera, sped_id))
            conn.commit()

print(f"{'SCRITTE' if SCRIVI else 'DA CORREGGERE (prova a vuoto)'}: {corrette}")
print(f"già giuste: {invariate} · senza fonte: {len(senza_fonte)} {senza_fonte}")
