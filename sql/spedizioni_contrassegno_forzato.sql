-- ============================================================
-- VISCOTTA — Contrassegno con importo forzato a mano
-- Dialetto: PostgreSQL 16 — schema viscotta
--
-- Fino a oggi l'importo del contrassegno era SOLO calcolato: il
-- grand_total dell'ordine (o la somma degli ordini, su una spedizione
-- consolidata), deciso al momento della conferma e mai salvato. Due
-- conseguenze, entrambe incontrate sul campo:
--
--   1. non si può chiedere al corriere un importo diverso da quello
--      dell'ordine, nemmeno quando l'ordine è sbagliato — caso reale
--      L'ANGOLO DI BARBARA (ORD-20261021-9156, 29/11/2026): grand_total
--      608,30 €, importo da incassare 555,50 €;
--   2. dell'importo realmente inviato a DHL non restava traccia (vedi il
--      caso LEONARDI del 17/11): se il grand_total cambiava dopo la
--      conferma, non era più possibile sapere quanto il corriere stesse
--      incassando.
--
-- `contrassegno_forzato_eur` risolve entrambe: se valorizzato è l'importo
-- che viene mandato a DHL, e resta scritto accanto alla spedizione.
-- NULL = comportamento di sempre (calcolato dagli ordini), che resta il
-- caso normale.
--
-- NON è un modo per aggirare un ordine sbagliato: l'ordine va corretto
-- comunque dal Portal. Serve a non far partire un contrassegno errato
-- mentre la correzione commerciale segue i suoi tempi.
-- ============================================================

ALTER TABLE viscotta.spedizioni
    ADD COLUMN IF NOT EXISTS contrassegno_forzato_eur NUMERIC(10, 2);

-- Un contrassegno forzato a zero non significa "niente contrassegno" (per
-- quello esiste payment_advance_discount sull'ordine): sarebbe un importo
-- da riscuotere pari a zero, che DHL rifiuta.
ALTER TABLE viscotta.spedizioni
    DROP CONSTRAINT IF EXISTS spedizioni_contrassegno_forzato_positivo;
ALTER TABLE viscotta.spedizioni
    ADD CONSTRAINT spedizioni_contrassegno_forzato_positivo
    CHECK (contrassegno_forzato_eur IS NULL OR contrassegno_forzato_eur > 0);

COMMENT ON COLUMN viscotta.spedizioni.contrassegno_forzato_eur IS
    'Importo contrassegno deciso a mano, inviato a DHL al posto del totale degli ordini. NULL = calcolato.';

-- ============================================================
-- Smoke test: il CHECK deve rifiutare lo zero
-- ============================================================
-- UPDATE viscotta.spedizioni SET contrassegno_forzato_eur = 0
-- WHERE id = (SELECT id FROM viscotta.spedizioni LIMIT 1);   -- DEVE fallire

SELECT count(*) AS spedizioni_con_importo_forzato
FROM viscotta.spedizioni WHERE contrassegno_forzato_eur IS NOT NULL;
