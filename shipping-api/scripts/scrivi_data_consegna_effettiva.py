"""Scrive `orders.effective_delivery_date` dal checkpoint del corriere.

Perche'. La colonna l'avevamo chiesta noi il 09/11/2026 per smettere di
riscrivere `requested_delivery_date` quando la merce parte in un'altra
data; il Portal l'ha applicata il 09/12 e **non ne e' stata scritta
nemmeno una** su 181 ordini. Questo script ripaga il debito.

Cosa ci scrive: la data in cui il corriere dichiara **Delivered**. Non una
previsione, non la data prenotata del ritiro: il fatto, come lo certifica
chi ha consegnato. Dove il corriere non lo dice ancora - BRT non espone il
tracciamento finche' la filiale non registra il bordero' - non si scrive
niente.

Cosa NON tocca: `updated_at`. E' una deroga deliberata alla nostra regola
sulle scritture nelle tabelle del Portal (updated_at + nota + messaggio),
decisa dal titolare il 15/12/2026, e il motivo e' preciso: su `orders`
tredici dei quattordici UPDATE del Portal scrivono gia' `updated_at`, di
cui nove sono contabilita' di export, e il campo misura ormai il traffico
sulla riga invece delle modifiche dell'ordine. Aggiungerci 117 scritture
di sistema peggiorerebbe proprio la cosa che vogliamo tornare a misurare.
Al posto delle 117 note c'e' un annuncio solo al Portal.

Le spedizioni CONSOLIDATE valgono per tutti i loro ordini: la stessa
consegna chiude il capofila e gli aggregati.

Uso:  python scripts/scrivi_data_consegna_effettiva.py            (prova a vuoto)
      python scripts/scrivi_data_consegna_effettiva.py --scrivi
"""
import datetime
import sys

from dotenv import load_dotenv

load_dotenv('/Users/mvinci/IdeaProjects/shipping/shipping-api/.env')
sys.path.insert(0, '/Users/mvinci/IdeaProjects/shipping/shipping-api')
from app import corrieri, db                                        # noqa: E402

SCRIVI = "--scrivi" in sys.argv

with db.get_connection() as conn:
    spedizioni = conn.execute("""
        SELECT s.id, s.order_number, s.ordini_aggregati, s.corriere,
               s.shipment_tracking_number, s.numeri_colli
        FROM viscotta.spedizioni s
        WHERE s.stato = 'ritirata' AND s.shipment_tracking_number IS NOT NULL
        ORDER BY s.ritirata_at
    """).fetchall()

scritte, gia_presenti, senza_consegna, non_tracciabili = 0, 0, 0, 0
for sped_id, capofila, aggregati, corriere, tracking, numeri in spedizioni:
    ordini = [capofila, *(aggregati or [])]
    with db.get_connection() as conn:
        da_riempire = [r[0] for r in conn.execute("""
            SELECT order_number FROM viscotta.orders
            WHERE order_number = ANY(%s) AND effective_delivery_date IS NULL
        """, (ordini,)).fetchall()]
    if not da_riempire:
        gia_presenti += 1
        continue

    adapter = corrieri.per_nome(corriere)
    identificativo = adapter.identificativo_tracking(
        {"shipment_tracking_number": tracking, "numeri_colli": list(numeri or [])}
    )
    try:
        tracciamento = adapter.traccia(identificativo)
    except corrieri.CorriereError:
        non_tracciabili += 1
        continue

    consegna = next((e for e in tracciamento.eventi
                     if "delivered" in e.descrizione.lower()), None)
    if consegna is None:
        senza_consegna += 1
        continue
    data = datetime.date.fromisoformat(consegna.data[:10])

    if SCRIVI:
        with db.get_connection() as conn:
            conn.execute("""
                UPDATE viscotta.orders SET effective_delivery_date = %s
                WHERE order_number = ANY(%s) AND effective_delivery_date IS NULL
            """, (data, da_riempire))
            conn.commit()
    scritte += len(da_riempire)

print(f"{'SCRITTI' if SCRIVI else 'DA SCRIVERE (prova a vuoto)'}: {scritte} ordini")
print(f"gia' valorizzati: {gia_presenti} spedizioni · non ancora consegnate: {senza_consegna} · "
      f"tracciamento non disponibile: {non_tracciabili}")
