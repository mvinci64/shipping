-- Segnacolli per collo (BRT).
--
-- DHL assegna UN numero alla spedizione (l'AWB) e i colli non hanno un
-- numero proprio: `shipment_tracking_number` basta. BRT fa il contrario:
-- numera ogni COLLO con un parcelID di 18 cifre, ed è quello il codice a
-- barre stampato sull'etichetta che va sul pacco.
--
-- Senza questa colonna il numero che finisce sul borderò (e che l'autista
-- confronta col pacco che ha in mano) non è quello scritto sul pacco:
-- `shipment_tracking_number` per BRT contiene il trackingByParcelID a 15
-- cifre, che è un altro codice. Scoperto stampando il primo borderò,
-- 07/12/2026.

ALTER TABLE viscotta.spedizioni
    ADD COLUMN IF NOT EXISTS numeri_colli text[];

COMMENT ON COLUMN viscotta.spedizioni.numeri_colli IS
    'Segnacolli per collo, nell''ordine dei pesi. Valorizzato per BRT '
    '(parcelID a 18 cifre, il codice a barre stampato sull''etichetta); '
    'NULL per DHL, che numera la spedizione e non i colli.';
