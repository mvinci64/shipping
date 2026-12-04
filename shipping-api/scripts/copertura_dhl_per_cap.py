"""Copertura dei servizi DHL A ORARIO, CAP per CAP.

La consegna tassativa (prodotto "1", EXPRESS DOMESTIC 12:00) e le sue
sorelle piu' strette (O = 10:30, I = 9:00) **non esistono su tutti i CAP**:
DHL le offre dove ha la rete per farlo, e dove non le offre non c'e' niente
da comprare. Finche' lo si scopre il giorno della bozza e' tardi: un cliente
con chiusure pomeridiane su un CAP senza servizio a orario va fatto uscire
un giorno prima, e quella e' una decisione di produzione che si prende una
settimana avanti (richiesta di miniMRP, 29/11/2026).

Interroga /rates una volta per CAP distinto dei clienti attivi, con un collo
campione, e scrive un CSV: cap, citta, provincia, quali prodotti a orario
esistono, prezzo dello standard. Sola lettura, nessuna spedizione creata.

Uso:  python scripts/copertura_dhl_per_cap.py -o tmp_out/copertura_dhl.csv
"""
import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, dhl
from app.routers.spedizioni import _prossima_data_spedizione

# Collo campione: un peso medio dei nostri scatoloni. Il prezzo cambia col
# peso, la DISPONIBILITA' no — ed e' la disponibilita' il dato che serve.
PESO_CAMPIONE_KG = 10.0
PRODOTTI_A_ORARIO = {"I": "9:00", "O": "10:30", "1": "12:00"}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-o", "--output", required=True, help="file CSV da scrivere")
    args = ap.parse_args()

    with db.get_connection() as conn:
        destinazioni = conn.execute(
            """
            SELECT DISTINCT ON (c.cap) c.cap, c.city, c.province, count(*) OVER (PARTITION BY c.cap) AS clienti
            FROM viscotta.customers c
            WHERE c.is_active AND c.cap IS NOT NULL AND c.cap <> '' AND c.province IS NOT NULL
            ORDER BY c.cap
            """
        ).fetchall()

    data = _prossima_data_spedizione()
    righe = []
    for i, (cap, citta, prov, clienti) in enumerate(destinazioni, 1):
        try:
            risposta = dhl.valida_spedizione(
                destinatario_cap=cap, destinatario_citta=citta, destinatario_provincia=prov,
                destinatario_paese="IT", pesi_scatoloni_kg=[PESO_CAMPIONE_KG], data_spedizione_iso=data,
            )
            prodotti = {
                p["productCode"]: next(
                    (x["price"] for x in p.get("totalPrice", []) if x["currencyType"] == "BILLC"), None
                )
                for p in risposta.get("products", [])
            }
            orari = [f"{PRODOTTI_A_ORARIO[c]} ({c})" for c in ("I", "O", "1") if c in prodotti]
            righe.append({
                "cap": cap, "citta": citta, "provincia": prov, "clienti": clienti,
                "servizi_a_orario": " · ".join(orari) or "NESSUNO",
                "tassativa_1200": "si" if "1" in prodotti else "no",
                "prezzo_standard_10kg": prodotti.get("N"),
                "prezzo_tassativa_10kg": prodotti.get("1"),
                "errore": "",
            })
        except Exception as exc:
            righe.append({"cap": cap, "citta": citta, "provincia": prov, "clienti": clienti,
                          "servizi_a_orario": "", "tassativa_1200": "?",
                          "prezzo_standard_10kg": None, "prezzo_tassativa_10kg": None,
                          "errore": str(exc)[:120]})
        if i % 20 == 0:
            print(f"  ...{i}/{len(destinazioni)}", flush=True)

    with open(args.output, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(righe[0].keys()), delimiter=";")
        w.writeheader()
        w.writerows(righe)

    con = sum(1 for r in righe if r["tassativa_1200"] == "si")
    senza = sum(1 for r in righe if r["tassativa_1200"] == "no")
    errori = sum(1 for r in righe if r["errore"])
    print(f"\n{len(righe)} CAP · tassativa disponibile su {con} · NON disponibile su {senza} · errori {errori}")
    print(f"Scritto {args.output}")
    if senza:
        print("\nCAP senza nessun servizio a orario:")
        for r in righe:
            if r["tassativa_1200"] == "no":
                print(f"   {r['cap']} {r['citta']} ({r['provincia']}) · {r['clienti']} clienti")


if __name__ == "__main__":
    main()
