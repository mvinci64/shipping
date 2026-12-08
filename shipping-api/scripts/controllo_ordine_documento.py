"""Primo giro del controllo ordine<->documento. Sola lettura.

Aggancio: easyfatt.tdoctestate.noteinterne porta il numero d'ordine
(pattern ORD|IMPORT). Confronto riga per riga su SKU, quantita' e prezzo
unitario, contro il documento piu' avanzato della catena (I > L > Q).
"""
import sys, re, collections
from decimal import Decimal
from dotenv import load_dotenv
load_dotenv('/Users/mvinci/IdeaProjects/shipping/shipping-api/.env')
sys.path.insert(0, '/Users/mvinci/IdeaProjects/shipping/shipping-api')
from app import db

PAT = r'(?:ORD|IMPORT)[A-Za-z0-9.\-]*[0-9]'
PRIORITA = {'I': 3, 'L': 2, 'Q': 1}

with db.get_connection() as conn:
    doc = conn.execute(f"""
        SELECT (regexp_match(noteinterne, '{PAT}'))[1] AS ordine,
               iddoc, tipodoc, numdoc, data
        FROM easyfatt.tdoctestate
        WHERE noteinterne ~ '{PAT}'
    """).fetchall()
    ordini_validi = {r[0] for r in conn.execute(
        "SELECT order_number FROM viscotta.orders").fetchall()}

    # per ogni ordine, il documento piu' avanzato
    scelto = {}
    for ordine, iddoc, tipodoc, numdoc, data in doc:
        if ordine not in ordini_validi:
            continue
        p = PRIORITA.get(tipodoc, 0)
        if ordine not in scelto or p > scelto[ordine][0]:
            scelto[ordine] = (p, iddoc, tipodoc, numdoc, data)
    print(f"ordini con almeno un documento: {len(scelto)}")

    categorie = collections.Counter()
    dettaglio = []
    for ordine, (_, iddoc, tipodoc, numdoc, data) in sorted(scelto.items()):
        righe_ord = {r[0].strip(): (Decimal(str(r[1])), Decimal(str(r[2])))
                     for r in conn.execute("""
            SELECT i.sku, i.quantity, i.unit_price
            FROM viscotta.order_items i JOIN viscotta.orders o ON o.id = i.order_id
            WHERE o.order_number = %s AND i.sku IS NOT NULL
        """, (ordine,)).fetchall()}
        righe_doc = {}
        extra_senza_codice = 0
        for cod, qta, prezzo in conn.execute("""
            SELECT codarticolo, qta, prezzonetto FROM easyfatt.tdocrighe
            WHERE iddoc = %s
        """, (iddoc,)).fetchall():
            if not cod or not str(cod).strip():
                if qta is not None:
                    extra_senza_codice += 1      # trasporto, contributi
                continue
            righe_doc[str(cod).strip()] = (Decimal(str(qta or 0)), Decimal(str(prezzo or 0)))

        if not righe_ord or not righe_doc:
            categorie['senza righe confrontabili'] += 1
            continue

        mancanti = sorted(set(righe_ord) - set(righe_doc))
        in_piu   = sorted(set(righe_doc) - set(righe_ord))
        qta_div, prezzo_div = [], []
        for sku in set(righe_ord) & set(righe_doc):
            qo, po = righe_ord[sku]; qd, pd = righe_doc[sku]
            if qo != qd: qta_div.append((sku, qo, qd))
            elif po != pd: prezzo_div.append((sku, po, pd))

        # --- trasformazioni NOTE, da non contare come anomalie ---
        NON_MERCE = {'SP', 'SPEX'}
        in_piu_noti = [s for s in in_piu if s in NON_MERCE]
        in_piu = [s for s in in_piu if s not in NON_MERCE]
        # buste per gusto: l'ordine dice il codice base, il documento lo esplode
        basi_mancanti = set(mancanti)
        varianti = [s for s in in_piu if '_' in s and s.split('_')[0] in basi_mancanti]
        if varianti:
            mancanti = [s for s in mancanti if s not in {v.split('_')[0] for v in varianti}]
            in_piu = [s for s in in_piu if s not in varianti]
        # varianti comparse senza che la base manchi (base presente in entrambi)
        varianti_extra = [s for s in in_piu if '_' in s and s.split('_')[0] in righe_ord]
        in_piu = [s for s in in_piu if s not in varianti_extra]

        tipi = []
        if mancanti: tipi.append('sku mancanti nel documento')
        if in_piu: tipi.append('sku in piu nel documento')
        if qta_div: tipi.append('quantita diverse')
        if prezzo_div: tipi.append('solo prezzo diverso')
        if in_piu_noti: categorie['(noto) contributo SP/SPEX'] += 1
        if varianti or varianti_extra: categorie['(noto) buste esplose per gusto'] += 1
        if not tipi: tipi.append('TUTTO COINCIDE')
        for t in tipi: categorie[t] += 1
        if tipi != ['TUTTO COINCIDE']:
            dettaglio.append((ordine, f"{tipodoc} {numdoc}", mancanti, in_piu, qta_div, prezzo_div))

    print("\n=== categorie (un ordine puo' ricadere in piu' di una) ===")
    for k, v in categorie.most_common():
        print(f"   {k:32} {v:4}")
    print(f"\n=== ordini con almeno uno scarto: {len(dettaglio)} ===")
    for o, d, m, p, q, pr in dettaglio[:14]:
        print(f"  {o}  [{d}]")
        if m: print(f"      mancanti:   {m}")
        if p: print(f"      in piu':    {p}")
        if q: print(f"      quantita':  {[(s, str(a), str(b)) for s,a,b in q][:5]}")
        if pr: print(f"      prezzo:     {[(s, str(a), str(b)) for s,a,b in pr][:5]}")
