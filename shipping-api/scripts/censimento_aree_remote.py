"""Quali clienti stanno in area remota secondo DHL. SOLA LETTURA.

Perche'. Dal listino 2027 (in vigore dal 07/01) il contributo trasporto ha un
secondo livello - 20,00 EUR invece di 15,00 - per "aree remote e isole minori"
sotto i 500 EUR di ordine, e determinarlo e' stato assegnato a noi. La
classificazione NON va dedotta da una lista di CAP: `/rates` la restituisce
direttamente come voce `REMOTE AREA DELIVERY` (serviceCode **OO**) nel dettaglio
prezzo, e la chiamata non ha effetti.

Verificato il 29/12/2026 su un caso noto: Dolceacqua (18035) la riceve, Milano no.
E le fatture di ottobre/novembre lo confermano a posteriori - 7 spedizioni su 88
con la voce `CONSEGNA AREE REMOTE`, tutte a 8,00 EUR, e **nessuna di queste e'
un'isola**: sono piccoli comuni del nord (Centro Valle Intelvi, Moltrasio,
Castello di Brianza, Piancogno, Cortemaggiore, Medelana di Ostellato,
Dolceacqua). La definizione DHL e' molto piu' larga di "isole minori".

⚠️ Il dato debole e' il CAP, non la regola: `customers.shipping_cap` e'
valorizzato su 2 clienti su 237, quindi per tutti gli altri si quota il CAP
della SEDE LEGALE, che almeno una volta ha mandato un collo nella provincia
sbagliata (GALLI, Turate contro Saronno). Dove la destinazione dichiarata manca,
il risultato qui vale quanto vale l'anagrafica.

Esito del 29/12/2026:

- **clienti con ordini**: 7 destinazioni remote su 111 (Dolceacqua IM, Moltrasio
  CO, Centro Valle Intelvi CO, Colverde CO, Castello di Brianza LC, Piancogno BS,
  Medelana di Ostellato FE);
- **tutti gli attivi**: 13 su 188 — le sei in piu' sono Castelnuovo Magra SP,
  Scarperia e San Piero FI, Casciana Terme Lari PI, Carmignano PO, Nova Siri PZ,
  Sapri SA. Nessuna e' un'isola, e le ultime due sono le uniche al sud.

Due scostamenti contro le fatture di ottobre/novembre, ed entrambi informano:

- **Colverde** (VOLONTE FABRIZIO) e' remoto e non aveva mai pagato il
  supplemento: e' il caso che il censimento serve a trovare prima della fattura;
- **Cortemaggiore 29016** e' in fattura (AWB 4728786241, ORD-20260919-1551) e il
  censimento NON lo vede, perche' nessun cliente ha quel CAP in anagrafica: e'
  MUSICA DA TAVOLA, registrata a PARMA 43121, con la destinazione vera solo nel
  testo libero di `shipping_address` ("VIA CAVOUR 1/E CORTEMAGGIORE PC"). Stessa
  forma del caso GALLI - la merce va in un comune, l'anagrafica ne dice un altro
  - e qui e' costata 8,00 EUR che nessuno poteva prevedere.

**Quindi il limite non e' piu' la classificazione, e' il CAP che le si da' in
pasto.** Delle 188 destinazioni, 2 sono dichiarate: delle altre 186 non sappiamo
quante siano come Musica da Tavola.

Fuori portata per costruzione: i clienti esteri (Tokyo, Helsingborg), dove
`/rates` vuole un payload internazionale. Per il contributo trasporto e'
irrilevante - il listino parla di aree remote e isole minori italiane.

Uso:  python scripts/censimento_aree_remote.py            (solo i clienti con ordini)
      python scripts/censimento_aree_remote.py --tutti    (tutti gli attivi)
"""
import datetime
import sys

from dotenv import load_dotenv

load_dotenv('/Users/mvinci/IdeaProjects/shipping/shipping-api/.env')
sys.path.insert(0, '/Users/mvinci/IdeaProjects/shipping/shipping-api')
from app import db, dhl                                            # noqa: E402

TUTTI = "--tutti" in sys.argv
REMOTO = "OO"          # serviceCode DHL della voce REMOTE AREA DELIVERY

filtro = "c.is_active" if TUTTI else (
    "EXISTS (SELECT 1 FROM viscotta.orders o WHERE o.customer_id = c.id AND o.status = 'submitted')")

with db.get_connection() as conn:
    righe = conn.execute(f"""
        SELECT coalesce(nullif(btrim(c.shipping_cap), ''), c.cap)           AS cap,
               coalesce(nullif(btrim(c.shipping_city), ''), c.city)         AS citta,
               coalesce(nullif(btrim(c.shipping_province), ''), c.province) AS prov,
               nullif(btrim(c.shipping_cap), '') IS NOT NULL                AS dichiarata,
               array_agg(DISTINCT c.company_name ORDER BY c.company_name)    AS clienti
        FROM viscotta.customers c
        WHERE {filtro}
          AND coalesce(nullif(btrim(c.shipping_cap), ''), c.cap) IS NOT NULL
        GROUP BY 1, 2, 3, 4
        ORDER BY 1
    """).fetchall()

data = (datetime.date.today() + datetime.timedelta(days=9)).isoformat()
remoti, normali, errori = [], 0, []
print(f"destinazioni da quotare: {len(righe)}", flush=True)
for i, (cap, citta, prov, dichiarata, clienti) in enumerate(righe, 1):
    try:
        r = dhl.valida_spedizione(
            destinatario_cap=cap, destinatario_citta=citta or "",
            destinatario_provincia=prov or "", destinatario_paese="IT",
            pesi_scatoloni_kg=[8.0], data_spedizione_iso=data)
    except Exception as exc:
        errori.append((cap, citta, str(exc)[:70])); continue
    voci = [b for p in r.get("products", []) for v in p.get("detailedPriceBreakdown", [])
            for b in v.get("breakdown", [])]
    if any(b.get("serviceCode") == REMOTO for b in voci):
        prezzo = next((b.get("price") for b in voci if b.get("serviceCode") == REMOTO), None)
        remoti.append((cap, citta, prov, dichiarata, clienti, prezzo))
    else:
        normali += 1
    if i % 25 == 0:
        print(f"  ...{i}/{len(righe)}", flush=True)

print(f"\n=== AREE REMOTE: {len(remoti)} destinazioni su {len(righe)} ===")
for cap, citta, prov, dich, clienti, prezzo in sorted(remoti):
    print(f"  {cap}  {str(citta)[:24]:26} ({prov})  supplemento {prezzo} EUR"
          f"{'  [destinazione dichiarata]' if dich else ''}")
    for n in clienti:
        print(f"      {n[:60]}")
print(f"\nnon remote: {normali} · errori: {len(errori)}")
for cap, citta, e in errori[:10]:
    print(f"   {cap} {citta}: {e}")
