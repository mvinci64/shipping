-- ============================================================
-- VISCOTTA — Insegna del punto di consegna (nome sull'etichetta DHL)
-- Dialetto: PostgreSQL 16 — schema viscotta
--
-- Caso reale SARA VOLONTE' (ORD-20261104-9188, 21/11/2026): il cliente
-- è intestato alla persona, ma la merce va consegnata al negozio
-- "AL 77 Gastronomia senza glutine", allo STESSO indirizzo
-- (Corso Risorgimento 77b, 28100 Novara). Sul citofono/vetrina c'è
-- l'insegna, non il nome della titolare: con il solo nome anagrafico il
-- corriere non trova il destinatario.
--
-- Perché una tabella e non una correzione di viscotta.customers:
-- company_name è la verità COMMERCIALE (fatture, ordini, CRM, BI) e
-- l'anagrafica è scritta dal Portal — riscriverla per far trovare il
-- pacco al corriere romperebbe l'intestazione dei documenti e verrebbe
-- comunque sovrascritta al prossimo import. Stesso principio già
-- applicato alla destinazione diversa dalla sede (_destinazione in
-- routers/spedizioni.py): l'anagrafica resta, la spedizione aggiunge.
--
-- Effetto: sull'etichetta DHL l'insegna diventa companyName (la riga
-- grande che il corriere legge) e il nome anagrafico resta come
-- fullName (persona di riferimento). Senza riga qui, comportamento di
-- sempre: entrambi i campi col nome anagrafico.
--
-- Chiave su customer_id e non sull'ordine: l'insegna è una proprietà
-- del punto di consegna del cliente, vale per tutte le sue spedizioni.
-- ============================================================

CREATE TABLE IF NOT EXISTS viscotta.destinatari_insegna (
    customer_id UUID PRIMARY KEY REFERENCES viscotta.customers (id),
    -- MyDHL API: contactInformation.companyName ha maxLength 60.
    insegna VARCHAR(60) NOT NULL CHECK (btrim(insegna) <> ''),
    nota TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMENT ON TABLE viscotta.destinatari_insegna IS
    'Nome con cui la merce va consegnata quando differisce da customers.company_name (insegna del negozio). Solo etichetta/corriere: non tocca i documenti commerciali.';

-- ============================================================
-- Riga reale: SARA VOLONTE' -> AL 77 Gastronomia senza glutine
-- ============================================================
INSERT INTO viscotta.destinatari_insegna (customer_id, insegna, nota)
SELECT c.id, 'AL 77 Gastronomia senza glutine',
       'Indicato dall''utente il 21/11/2026 preparando ORD-20261104-9188: stesso indirizzo, insegna del negozio.'
FROM viscotta.customers c
WHERE c.company_name = 'SARA VOLONTE'''
ON CONFLICT (customer_id) DO UPDATE
    SET insegna = EXCLUDED.insegna, nota = EXCLUDED.nota;

-- ============================================================
-- Smoke test (il CHECK deve rifiutare un'insegna vuota)
-- ============================================================
-- INSERT INTO viscotta.destinatari_insegna (customer_id, insegna)
-- SELECT id, '   ' FROM viscotta.customers LIMIT 1;  -- DEVE fallire

SELECT c.company_name, d.insegna, d.nota
FROM viscotta.destinatari_insegna d
JOIN viscotta.customers c ON c.id = d.customer_id
ORDER BY c.company_name;
