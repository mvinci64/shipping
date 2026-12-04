"""Controllo ordine <-> fattura sui KIT A COMPOSIZIONE PARTICOLARE.

In EasyFatt i sacchetti da 8 paste hanno un codice per combinazione di gusti
(`VP08BUST_VP01` classica, `_VP45` arancia+limone, `_VP1245` quattro gusti...,
nove codici usati davvero: 45 righe di documento dal maggio 2026). La
composizione reale di ogni gruppo sta invece in
`viscotta.distinta_base_override_ordine`, tabella del miniMRP. Sono due fonti
parziali che non si parlano: nessuno controlla che il codice fatturato
corrisponda alla composizione registrata.

Questo script le confronta e segnala i due versi:
  A) override registrato, documento col codice GENERICO -> il documento dice
     "assortite" su merce monogusto (il cliente legge il prodotto sbagliato);
  B) documento con un codice per combinazione ma NESSUN override -> il
     laboratorio ha fatto una composizione che il piano di produzione non sa.

Primo giro (23/11/2026): 22 gruppi registrati, 14 corretti, 8 col codice
generico; 4 ordini nel verso opposto. Caso esemplare VIANI ORD-20260731-1337,
dove 3 gruppi su 4 sono fatturati col codice giusto e l'unico generico e'
proprio il gruppo "incastonata" la cui eccezione era scritta sbagliata anche
nel piano: due sistemi, lo stesso errore, lo stesso gruppo.

Sola lettura. Uso: python scripts/controllo_codici_buste.py [--tutti]
(senza --tutti mostra solo le righe da sistemare).
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db

# I documenti portano il numero d'ordine in testa a `noteinterne`: e' l'unico
# agganciamento fra gestionale e portale (nessuna chiave condivisa).
RE_ORD = re.compile(r"^((?:ORD|IMPORT-DMLAB|IMPORT-TEL|DRAFT)-[0-9]{8}-[0-9]+)")


def codice_atteso(componenti: list[str]) -> str:
    """Composizione -> codice EasyFatt atteso. ['VP02'] -> VP08BUST_VP02,
    ['VP04','VP05'] -> VP08BUST_VP45, vuoto -> VP08BUST (assortito standard).
    Le cifre dei gusti si concatenano in ordine, come fa l'anagrafica."""
    if not componenti:
        return "VP08BUST"
    cifre = sorted({c.replace("VP", "").lstrip("0") or "0" for c in componenti}, key=int)
    if len(cifre) == 1:
        return f"VP08BUST_VP{int(cifre[0]):02d}"
    return "VP08BUST_VP" + "".join(cifre)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tutti", action="store_true", help="mostra anche i gruppi corretti")
    args = ap.parse_args()

    with db.get_connection() as conn:
        override: dict[str, list[tuple]] = {}
        for ordine, _cod, gruppo, qta, comp in conn.execute(
            """
            SELECT source_order_id, prodotto_codice, gruppo, quantita_buste, componenti
            FROM viscotta.distinta_base_override_ordine
            WHERE prodotto_codice = 'VP08BUST'
            ORDER BY source_order_id, gruppo
            """
        ).fetchall():
            override.setdefault(ordine, []).append((gruppo, int(qta), list(comp or [])))

        varianti_produzione = {
            r[0] for r in conn.execute(
                """
                SELECT DISTINCT source_order_id
                FROM viscotta.ordini_produzione
                WHERE note_lotto ILIKE '%variante%'
                """
            ).fetchall()
        }

        righe_omonime = conn.execute(
            """
            SELECT o.order_number, i.sku, array_agg(DISTINCT i.product_name)
            FROM viscotta.order_items i JOIN viscotta.orders o ON o.id = i.order_id
            WHERE i.sku LIKE 'VP08BUST%' OR i.sku LIKE 'SCAT20%'
            GROUP BY 1, 2 HAVING count(DISTINCT i.product_name) > 1
            ORDER BY 1
            """
        ).fetchall()

        documenti: dict[str, dict[str, int]] = {}
        for note, codice, qta in conn.execute(
            """
            SELECT t.noteinterne, r.codarticolo, r.qta
            FROM easyfatt.tdocrighe r JOIN easyfatt.tdoctestate t ON t.iddoc = r.iddoc
            WHERE r.codarticolo LIKE 'VP08BUST%'
            """
        ).fetchall():
            match = RE_ORD.match((note or "").strip())
            if match:
                per_ordine = documenti.setdefault(match.group(1), {})
                per_ordine[codice] = per_ordine.get(codice, 0) + int(qta)

    print("A) override registrato ma documento col codice GENERICO")
    da_sistemare = 0
    for ordine, gruppi in sorted(override.items()):
        doc = documenti.get(ordine)
        if doc is None:
            print(f"   {ordine:28s} nessun documento con buste (non ancora fatturato)")
            continue
        for gruppo, qta, comp in gruppi:
            atteso = codice_atteso(comp)
            ok = doc.get(atteso, 0) >= qta
            if ok and not args.tutti:
                continue
            da_sistemare += 0 if ok else 1
            stato = "ok" if ok else "DA SISTEMARE"
            print(f"   {ordine:28s} gruppo {gruppo} · {qta:>3} buste · atteso {atteso:16s} {stato}")
            if not ok:
                print(f"   {'':28s} in documento: {doc}")

    print(f"\nB) codice per combinazione in documento ma NESSUN override (il piano non lo sa)")
    for ordine, codici in sorted(documenti.items()):
        combinazioni = {c: q for c, q in codici.items() if "_" in c}
        if not combinazioni or ordine in override:
            continue
        if ordine in varianti_produzione:
            # Secondo meccanismo del miniMRP: la variante è scritta nella
            # riga di produzione, non nella tabella override. Il piano la
            # conosce, quindi non è un caso da segnalare — senza questo
            # controllo GLI AMICI DEL GALLI risultava sospetto a torto.
            print(f"   {ordine:28s} {combinazioni}  (coperto da variante in produzione, ok)")
            continue
        print(f"   {ordine:28s} {combinazioni}  DA GUARDARE")

    # Segnale leggibile dal nostro lato, senza chiedere niente al miniMRP:
    # lo stesso SKU su più righe dell'ordine con product_name diversi è un
    # kit a composizione particolare che nessuna tabella dichiara.
    print("\nC) stesso SKU su più righe con nomi prodotto diversi (variante dichiarata solo nel nome)")
    for ordine, sku, nomi in righe_omonime:
        print(f"   {ordine:28s} {sku}: " + " | ".join(nomi))

    print(f"\nTotale gruppi da sistemare: {da_sistemare}")


if __name__ == "__main__":
    main()
