-- Riferimento numerico del mittente per le spedizioni BRT.
--
-- Perché serve: BRT non ha un identificativo di spedizione che possiamo
-- usare per ritrovarla. Una spedizione si individua — e soprattutto si
-- CANCELLA — con la terna
--     senderCustomerCode + numericSenderReference + alphanumericSenderReference
-- dove i due riferimenti sono NOSTRI. Se non lo salviamo al momento della
-- creazione, la spedizione diventa non annullabile: l'unica strada resta
-- il telefono alla filiale.
--
-- Con DHL non serve e resta NULL: lì la chiave è l'AWB, che assegna DHL.
--
-- La sequenza, e non l'id della spedizione: `spedizioni.id` è un uuid e
-- BRT vuole un numero (precision 15, scale 0). Parte da un valore alto per
-- non collidere con i riferimenti 999000001+ usati nelle prove tecniche
-- del 07/12/2026.

CREATE SEQUENCE IF NOT EXISTS viscotta.spedizione_riferimento_corriere_seq
    AS bigint START WITH 1000001 INCREMENT BY 1 MINVALUE 1;

ALTER TABLE viscotta.spedizioni
    ADD COLUMN IF NOT EXISTS riferimento_corriere bigint;

COMMENT ON COLUMN viscotta.spedizioni.riferimento_corriere IS
    'Riferimento numerico mittente comunicato al corriere. Valorizzato solo '
    'per BRT, dove è la chiave con cui la spedizione si ritrova e si cancella '
    '(numericSenderReference). NULL per DHL, che usa il proprio AWB.';

-- Unico per corriere: la terna che individua la spedizione presso BRT deve
-- individuarne una sola. Parziale, perché su DHL la colonna è sempre NULL.
CREATE UNIQUE INDEX IF NOT EXISTS spedizioni_riferimento_corriere_unico
    ON viscotta.spedizioni (corriere, riferimento_corriere)
    WHERE riferimento_corriere IS NOT NULL;
