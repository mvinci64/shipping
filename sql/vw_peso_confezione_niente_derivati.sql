-- ============================================================
-- vw_peso_confezione smette di derivare il peso del collo.
-- PostgreSQL 16, schema viscotta. Validato in transazione prima di applicarlo.
-- ============================================================
--
-- PERCHE'. La vista nasceva il 25/08/2026 in `anagrafica_configurazioni.sql` con
-- un COALESCE che, dove il peso collo non era noto, lo COSTRUIVA:
--
--     COALESCE(pc.peso_collo_noto_g, ii.tara_g + pc.peso_netto_g)
--
-- cioe' sulla tara di `viscotta.imballo`, ferma al censimento di agosto: WP40
-- 150 g e WP50 200 contro i 264 e 378 misurati il 24/12/2026 confrontando il
-- nostro peso con quello rilevato dal corriere su 112 spedizioni (scarto medio
-- da +1,57 a +0,61 kg, e la dipendenza dal numero di colli sparita - la firma di
-- un errore per collo). Sbaglia quindi di 114 g su WP40 e 178 su WP50, per collo.
--
-- Dopo la correzione delle quattro righe prestate (31/12/2026) le righe derivate
-- sono **20 su 24**: il difetto e' cresciuto proprio mentre si chiudeva l'altro.
--
-- Oggi e' dormiente - nessun codice dei quattro sistemi la legge a runtime - ma
-- non e' disinnescata: se la Fase 0 crea gli SKU dell'imballo e qualcuno cerca
-- «il peso del collo» nello schema condiviso, questa vista risponde, e risponde
-- con l'errore corretto il 24/12.
--
-- PERCHE' COSI' E NON ALLINEANDO `imballo.tara_g`. Allinearla a 264/378/1400
-- renderebbe vivi dei numeri oggi innocui e creerebbe un SECONDO posto da
-- aggiornare alla prossima misura - e una prossima misura ci sara': resta da
-- spiegare un residuo di ~290 g per scatolone. Togliendo la derivazione invece
-- nessuno legge piu' quella tara, che torna a essere quello che e': un censimento
-- di partenza datato, da consultare come documento. La tara vive in
-- `cartonize.py`, pesata contro una bilancia terza, ed e' li' che resta.
--
-- COSA CAMBIA PER CHI LEGGE. `peso_confezione_g` e' NULL dove il peso non e'
-- stato pesato, e `peso_derivato` cambia significato: non piu' «questo l'ho
-- calcolato» ma «questo qui non lo so, chiedilo a cartonize.py». Un NULL e' una
-- risposta onesta; un numero costruito su una costante di agosto no.
--
-- Restano con un peso collo dichiarato solo BRUT150 e CANT200 (4 righe), le
-- uniche che si confermano a vicenda dando la stessa tara implicita.
--
-- Regola concordata col miniMRP il 30/12/2026: un peso NETTO si calcola (dalla
-- grammatura, o dalla distinta per un kit), un peso COLLO si pesa, e nessuno dei
-- due si eredita da un altro SKU.

CREATE OR REPLACE VIEW viscotta.vw_peso_confezione AS
 SELECT p.sku,
    ii.codice AS imballo,
    pc.pezzi_per_confezione,
    ii.posti_occupati,
    -- il cast a `numeric` senza precisione e' obbligatorio: il COALESCE
    -- precedente produceva `numeric` e CREATE OR REPLACE VIEW non puo' cambiare
    -- il tipo di una colonna esistente (`peso_collo_noto_g` e' numeric(8,1)).
    pc.peso_collo_noto_g::numeric AS peso_confezione_g,
    (pc.peso_collo_noto_g IS NULL) AS peso_derivato
   FROM ((viscotta.prodotto_confezione pc
     JOIN viscotta.products p ON ((p.id = pc.prodotto_id)))
     JOIN viscotta.imballo ii ON ((ii.id = pc.imballo_interno_id)))
  WHERE ((pc.valido_al IS NULL) OR (pc.valido_al >= CURRENT_DATE));

COMMENT ON VIEW viscotta.vw_peso_confezione IS
    'Peso del collo DOVE È STATO PESATO. Non deriva più il peso mancante dalla '
    'tara di viscotta.imballo (ferma al censimento del 25/08/2026 e sbagliata di '
    '114 g su WP40 e 178 su WP50): peso_confezione_g è NULL e peso_derivato '
    'significa "non lo so, chiedilo a cartonize.py", che è la fonte autorevole '
    'di tara, capacità e dimensioni. Vedi sql/vw_peso_confezione_niente_derivati.sql.';
