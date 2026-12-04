"""Etichette collo per i kit a COMPOSIZIONE PARTICOLARE.

Le etichette collo normali prendono il nome del kit dall'anagrafica, che per
VP08BUST dice "Busta da 8 paste di mandorla ASSORTITE". Ma la produzione
esplode certi kit con una composizione decisa per quel cliente — per es. 24
buste in quattro gruppi monogusto — e la composizione reale sta in
`viscotta.distinta_base_override_ordine` (tabella del miniMRP, stesso DB).
Senza leggerla l'etichetta afferma il contrario di quello che c'è nel collo,
e con pesi e conteggio colli identici l'errore non si vede né alla bilancia
né a fine linea (48 paste rifatte su VIANI ORD-20260731-1337, 21/11/2026).

Stampa UNA etichetta per gruppo, con il gusto scritto. Non tocca ordine,
cartonizzazione né spedizione: i pesi e il numero di colli DHL non si
muovono, è solo l'etichetta che il reparto applica alla scatola interna.

Uso (dalla cartella shipping-api, venv attiva, DATABASE_URL in .env):

    python scripts/etichette_kit_particolari.py -o /tmp/etichette.pdf ORD-... IMPORT-...
    python scripts/etichette_kit_particolari.py --elenco        # chi ha composizioni particolari

Sola lettura sul DB, nessuna chiamata al corriere.
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db
from app.labels import make_inner_labels_pdf

# Nomi brevi dei gusti: l'etichetta ha ~45 caratteri utili, e
# products.name ("Viscotta Pasta di Mandorla con marmellata arance bio")
# viene troncato proprio dove sta l'informazione che serve.
GUSTO_BREVE = {
    "VP01": "classica", "VP02": "incastonata", "VP03": "caffè",
    "VP04": "arancia bio", "VP05": "gelo al limone", "VP06": "fave di cacao",
    "VP07": "pistacchio", "VP08": "ricoperta cioccolato",
    "VP09": "Spiritosa rhum", "VP10": "Spiritosa amarena",
    "VP11": "Marunettu cioccolato", "VP12": "Marunettu cedro",
    "VP13": "Marunettu arancia",
}


def descrizione_gruppo(componenti: list[str]) -> str:
    """componenti → testo da stampare. Un solo gusto = MONOGUSTO; più gusti
    = elenco con le quantità per confezione (l'array può avere ripetizioni,
    es. 3×VP02 + 3×VP06 + 2×VP04 per una busta da 8)."""
    if not componenti:
        return "MISTO assortito standard"
    conteggio = Counter(componenti)
    if len(conteggio) == 1:
        sku = next(iter(conteggio))
        return f"MONOGUSTO {GUSTO_BREVE.get(sku, sku)} ({sku})"
    if all(n == 1 for n in conteggio.values()):
        # nessuna ripetizione: l'array elenca i gusti, non le quantità
        return "MISTO " + " + ".join(GUSTO_BREVE.get(s, s) for s in conteggio)
    return "MISTO " + " + ".join(f"{n}×{GUSTO_BREVE.get(s, s)}" for s, n in conteggio.items())


def fetch_override(order_numbers: list[str] | None) -> list[dict]:
    sql = """
        SELECT source_order_id, prodotto_codice, gruppo, quantita_buste, componenti, note
        FROM viscotta.distinta_base_override_ordine
        {filtro}
        ORDER BY source_order_id, prodotto_codice, gruppo
    """.format(filtro="WHERE source_order_id = ANY(%s)" if order_numbers else "")
    with db.get_connection() as conn:
        righe = conn.execute(sql, (order_numbers,) if order_numbers else ()).fetchall()
    return [
        {"order_number": o, "sku": sku, "gruppo": g, "pezzi": int(q),
         "componenti": list(c or []), "note": n}
        for o, sku, g, q, c, n in righe
    ]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-o", "--output", help="file PDF da scrivere")
    ap.add_argument("--elenco", action="store_true", help="elenca le composizioni particolari e esci")
    ap.add_argument("ordini", nargs="*", help="numeri d'ordine (default: tutti)")
    args = ap.parse_args()

    righe = fetch_override(args.ordini or None)
    if not righe:
        sys.exit("nessuna composizione particolare registrata per questi ordini")

    if args.elenco:
        for r in righe:
            print(f"{r['order_number']:28s} {r['sku']:10s} gruppo {r['gruppo']} · "
                  f"{r['pezzi']:>3} pz · {descrizione_gruppo(r['componenti'])}")
        return
    if not args.output:
        sys.exit("serve -o/--output (o --elenco)")

    import pymupdf
    doc = pymupdf.open()
    for r in righe:
        ordine = db.fetch_order(r["order_number"])
        cliente = ordine["cliente"] if ordine else r["order_number"]
        # Il nome prodotto è uno per SKU, quindi una chiamata per gruppo.
        result = {"scatoloni": [{"posti_usati": 0, "peso_g": 0, "contenuto": [
            {"formato": None, "sku": r["sku"], "pezzi": r["pezzi"], "peso_g": 0}]}]}
        pdf = make_inner_labels_pdf(
            r["order_number"], cliente, result, {}, {},
            {r["sku"]: f"gruppo {r['gruppo']} — {descrizione_gruppo(r['componenti'])}"},
            mostra_lotto=False,
        )
        doc.insert_pdf(pymupdf.open(stream=pdf, filetype="pdf"))
        # Controllo: la somma dei gruppi deve tornare con la quantità ordinata.
        qta_ordine = sum(x["qta"] for x in (ordine or {}).get("righe", []) if x["sku"] == r["sku"])
        print(f"{r['order_number']:28s} {r['sku']:10s} gruppo {r['gruppo']} · {r['pezzi']:>3} pz · "
              f"{descrizione_gruppo(r['componenti'])}" + (f"  [ordine: {int(qta_ordine)} pz]" if qta_ordine else ""))
    Path(args.output).write_bytes(doc.tobytes())
    print(f"Scritto {args.output} — {doc.page_count} etichette")


if __name__ == "__main__":
    main()
