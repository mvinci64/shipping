"""Scarto fra il nostro peso dichiarato e il peso RILEVATO da DHL, con la tara
dei colli interni attuale e con quella implicita in viscotta.prodotto_confezione.

Perche'. DHL ci pesa sistematicamente di piu' - +1,57 kg di media - e per mesi
non ce lo siamo spiegato. Il 24/12/2026 il confronto fra le quattro righe
attendibili di `prodotto_confezione` (BRUT150 e CANT200, che si verificano a
vicenda tramite la tara) e la nostra formula ha mostrato uno scarto COSTANTE per
formato: 114 g su WP40, 178 g su WP50. Questo script verifica l'ipotesi su tutte
le spedizioni pesate dal corriere, invece che su un caso.

Esito su 112 spedizioni (24/12/2026), PRIMA della correzione:

    tara di allora (150/200)   media +1,57 · |media| 1,85 · 93 sotto / 17 sopra
    tara implicita (264/378)   media +0,61 · |media| 1,31 · 72 sotto / 39 sopra

La seconda riga e' stata applicata lo stesso giorno. Rifatta la misura dopo,
un ulteriore delta della stessa entita' darebbe media -0,35 (48 sotto / 64
sopra): ci si e' fermati al punto giusto, e lo script serve anche a ricontrollarlo.

E la prova che l'ipotesi colpisce la causa giusta non e' la media che scende, e'
che il residuo smette di dipendere dal numero di colli:

    colli interni   scarto oggi   dopo la correzione
         1-2            +0,25          +0,01
         3-5            +1,21          +0,65
         6-9            +1,65          +0,68
         10+            +2,21          +0,55

Il residuo che resta e' invece costante per SCATOLONE (~290 g, contro i 1400 che
gia' contiamo fra tara 900 e carta 500): e' un secondo difetto, di un'altra
natura, e va misurato a parte.

NON scrive niente e non tocca nessuna costante. Una chiamata di tracking per
spedizione, ~3 minuti.

Uso:  python scripts/confronto_tara_colli.py
"""
import sys, json, statistics
from dotenv import load_dotenv
load_dotenv("/Users/mvinci/IdeaProjects/shipping/shipping-api/.env")
sys.path.insert(0, "/Users/mvinci/IdeaProjects/shipping/shipping-api")
from app import cartonize as c, corrieri, db

# ⚠️ La correzione E' GIA' APPLICATA in `cartonize.TARA_COLLO_G` dal 24/12/2026
# (WP40 150->264, WP50 200->378). Questo delta serve ora a misurare cosa
# farebbe un'ULTERIORE correzione della stessa entita': rifatta la misura dopo
# l'applicazione, da' media -0,35, cioe' si passerebbe a sovradichiarare. E' il
# controllo che ci si e' fermati al punto giusto, non un suggerimento.
DELTA = {"WP40": 114, "WP50": 178}

with db.get_connection() as conn:
    spedizioni = conn.execute("""
        SELECT s.id, s.order_number, s.ordini_aggregati, s.shipment_tracking_number,
               s.pesi_scatoloni_kg, s.colli_dichiarati IS NOT NULL AS manuale
        FROM viscotta.spedizioni s
        WHERE s.corriere = 'dhl' AND s.stato = 'ritirata'
          AND s.shipment_tracking_number IS NOT NULL
        ORDER BY s.ritirata_at
    """).fetchall()

print(f"spedizioni DHL ritirate da confrontare: {len(spedizioni)}", flush=True)
righe, saltate = [], []
for i, (sid, capofila, aggregati, awb, pesi, manuale) in enumerate(spedizioni, 1):
    ordini = [capofila, *(aggregati or [])]
    try:
        tr = corrieri.per_nome("dhl").traccia(awb)
    except Exception as exc:
        saltate.append((capofila, awb, f"tracking: {str(exc)[:60]}")); continue
    if tr.peso_rilevato_kg is None:
        saltate.append((capofila, awb, "nessun peso rilevato")); continue

    n40 = n50 = 0
    nostro_g = 0
    incompleto = False
    for num in ordini:
        o = db.fetch_order(num)
        if o is None:
            incompleto = True; continue
        esito = c.cartonize_order(o["righe"], colli_misti=db.fetch_colli_misti_per_cartonize(num))
        if esito["non_censiti"] or esito["quantita_frazionarie"]:
            incompleto = True
        nostro_g += sum(s["peso_g"] for s in esito["scatoloni"])
        for s in esito["scatoloni"]:
            for x in s["contenuto"]:
                if x["formato"] == "WP40": n40 += 1
                elif x["formato"] == "WP50": n50 += 1
    if incompleto or nostro_g == 0:
        saltate.append((capofila, awb, "cartonizzazione incompleta")); continue

    nostro = nostro_g / 1000
    corretto = nostro + (n40 * DELTA["WP40"] + n50 * DELTA["WP50"]) / 1000
    righe.append({
        "ordine": capofila, "awb": awb, "manuale": bool(manuale),
        "dhl": tr.peso_rilevato_kg, "nostro": round(nostro, 2), "corretto": round(corretto, 2),
        "scarto_oggi": round(tr.peso_rilevato_kg - nostro, 2),
        "scarto_corretto": round(tr.peso_rilevato_kg - corretto, 2),
        "wp40": n40, "wp50": n50,
    })
    if i % 20 == 0:
        print(f"  ...{i}/{len(spedizioni)}", flush=True)

json.dump({"righe": righe, "saltate": saltate}, open(
    "/private/tmp/claude-501/-Users-mvinci-IdeaProjects-shipping/ddeb3dc4-7fa3-4acd-94c9-948255b69b36/scratchpad/confronto_tara.json", "w"))

print(f"\nconfrontate {len(righe)} spedizioni · saltate {len(saltate)}", flush=True)
if righe:
    a = [r["scarto_oggi"] for r in righe]
    b = [r["scarto_corretto"] for r in righe]
    def riassunto(nome, v):
        print(f"  {nome:22} media {statistics.mean(v):+6.2f} · mediana {statistics.median(v):+6.2f} · "
              f"|media| {statistics.mean(map(abs,v)):5.2f} · sotto {sum(1 for x in v if x>0)} · sopra {sum(1 for x in v if x<0)}")
    riassunto("tara in vigore", a)
    riassunto("con un ulteriore delta", b)
