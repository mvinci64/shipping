-- Stato 'annullata' per le spedizioni.
--
-- Perché serve. Una spedizione si rifà: AWB emesso con l'importo sbagliato,
-- destinazione corretta dopo la stampa, un collo che in preparazione
-- diventa due. La vecchia non è né 'ritirata' (non è mai partita) né
-- 'fallita' (non c'è stato nessun errore: è stata abbandonata di proposito).
-- Senza un posto dove metterla restava in 'confermata' per sempre e
-- ricompariva ogni volta che si guardava "cosa c'è da ritirare".
--
-- È la terza volta che la mancanza si fa sentire: il contrassegno Leonardi
-- rifatto per 1.037,20 € (novembre), PRANDINI e ORIL (chiuse l'08/12/2026
-- mettendole a 'ritirata', che le faceva contare come spedizioni reali).
--
-- Il doppio conteggio è il motivo vero di questa migrazione: a 'ritirata'
-- quelle righe entravano in qualunque somma di colli, pesi e costi.
-- 'annullata' le toglie da tutte le query che già filtrano per stato.

ALTER TABLE viscotta.spedizioni DROP CONSTRAINT IF EXISTS spedizioni_stato_check;

ALTER TABLE viscotta.spedizioni ADD CONSTRAINT spedizioni_stato_check
    CHECK (stato IN ('bozza', 'confermata', 'ritirata', 'fallita', 'annullata'));

COMMENT ON COLUMN viscotta.spedizioni.stato IS
    'bozza: quotata, niente creato dal corriere. confermata: etichetta emessa. '
    'ritirata: merce affidata al vettore (per BRT è il punto di non ritorno). '
    'fallita: il corriere ha rifiutato. '
    'annullata: abbandonata di proposito, di norma perché rifatta — NON conta '
    'come spedizione, collo o costo; il motivo sta in errore.';
