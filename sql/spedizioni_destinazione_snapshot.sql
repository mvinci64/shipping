-- Snapshot della destinazione al momento dell'emissione.
--
-- PERCHE'. `spedizioni` non conserva nessun dato del destinatario: ogni lettura
-- lo ricostruisce da `viscotta.customers`. Finche' l'anagrafica non cambia
-- funziona; quando cambia, una spedizione gia' partita viene riletta con
-- l'indirizzo di OGGI e non con quello su cui e' partita.
--
-- Il caso che l'ha reso evidente: GLI AMICI DEL GALLI (IMPORT-DMLAB-20261027-01,
-- AWB 3027588550). Partita il 01/12/2026 verso TURATE (CO), perche' il 30/11
-- l'anagrafica diceva Turate; il 07/12 e' stata dichiarata la destinazione vera,
-- SARONNO (VA), e da quel momento la stessa spedizione "risulta" diretta a
-- Saronno. Il tracking dice il contrario — due tentativi falliti sulla filiale
-- di Grandate, che serve Como — ma il nostro database non lo sa piu'.
--
-- Non e' un problema teorico di storicizzazione: e' il motivo per cui, guardando
-- oggi quella riga, non si capisce PERCHE' siano serviti 15 giorni. Con lo
-- snapshot la domanda ha una risposta senza passare dal tracking del corriere,
-- che per BRT non abbiamo e per DHL scade.
--
-- COSA CI VA DENTRO: esattamente cio' che e' stato mandato al corriere, cioe'
-- i campi di `corrieri.Destinazione` dopo `_destinazione_corriere()` — insegna
-- gia' risolta, via ripulita, paese in ISO2. NON l'anagrafica grezza: il valore
-- sta nel coincidere con l'etichetta, non con la tabella.
--
-- NULLABLE e senza default: le 129 spedizioni gia' in tabella non hanno uno
-- snapshot e non si puo' inventare. NULL qui vuol dire "non lo sappiamo",
-- e chi legge deve ricadere sull'anagrafica come fa oggi — un default
-- riempito dall'anagrafica attuale sarebbe la bugia che questa colonna
-- esiste per evitare, scritta nel momento stesso in cui la si crea.
--
-- Validato su PostgreSQL 16 (RDS, schema viscotta).

ALTER TABLE viscotta.spedizioni
    ADD COLUMN IF NOT EXISTS destinazione jsonb;

COMMENT ON COLUMN viscotta.spedizioni.destinazione IS
    'Destinazione realmente inviata al corriere all''emissione (campi di '
    'corrieri.Destinazione: nome, contatto, indirizzo, cap, citta, provincia, '
    'paese ISO2, telefono, email). Snapshot: non si rilegge da customers. '
    'NULL sulle spedizioni emesse prima del 22/12/2026, dove resta l''anagrafica '
    'come unica fonte. Vedi sql/spedizioni_destinazione_snapshot.sql.';
