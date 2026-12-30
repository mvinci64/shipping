-- ============================================================
-- VISCOTTA — Fase 1: seed anagrafica dal censimento imballi (26/08)
-- Da eseguire DOPO anagrafica_configurazioni.sql (stesso DB, schema viscotta).
-- Dialetto: PostgreSQL 16
--
-- Non tocca viscotta.products (catalogo del Portal, sola lettura da
-- qui): i prodotti vengono AGGANCIATI per sku, mai creati. Uno sku del
-- censimento senza corrispondenza in viscotta.products viene saltato
-- (segnalato nello smoke test finale), non inventato.
-- ============================================================

-- ---- 1. Imballi reali ---------------------------------------
-- ⚠️ Le tare qui sotto sono quelle DI PARTENZA del censimento del 26/08 e sono
-- SUPERATE. Sono state pesate dopo: scatolone 900 g piu' 500 di carta da
-- riempimento (pesata reale su ORD-20260721-4387), WP50 378 g e WP40 264 g
-- (ricavate il 24/12/2026 confrontando il nostro peso con quello rilevato dal
-- corriere su 112 spedizioni: lo scarto medio e' passato da +1,57 a +0,61 kg e
-- la dipendenza dal numero di colli e' sparita, che e' la firma di un errore
-- per collo).
--
-- Non sono state allineate QUI di proposito: la tara e' una misura e vive in
-- `cartonize.py`, che e' la fonte autorevole. Allinearla anche in `imballo`
-- creerebbe un secondo posto da aggiornare alla prossima misura - e una
-- prossima misura ci sara', perche' resta da spiegare un residuo di ~290 g per
-- scatolone. `viscotta.imballo` resta un censimento di partenza da consultare
-- come documento, non un'anagrafica da leggere a runtime.
--
-- Chi rilancia questo seed sappia che riscrive quei valori: oggi sono identici
-- a quelli in tabella, quindi non cambia niente, ma li riafferma come se
-- fossero correnti.
INSERT INTO viscotta.imballo (codice, descrizione, tipo, tara_g, capacita_posti, posti_occupati) VALUES
    ('VISCOTTA', 'Scatolone siglato VISCOTTA (6 posti WP40)', 'ESTERNO', 400, 6, NULL),  -- superata: 900 + 500 di carta
    ('WP50',     'Scatola interna WP50',                      'INTERNO', 200, NULL, 2),
    ('WP40',     'Scatola interna WP40',                      'INTERNO', 150, NULL, 1)
ON CONFLICT (codice) DO UPDATE
    SET tara_g = EXCLUDED.tara_g,
        capacita_posti = EXCLUDED.capacita_posti,
        posti_occupati = EXCLUDED.posti_occupati;

-- ---- 2. Confezionamenti censiti, agganciati a viscotta.products per sku ----
-- Una riga per (prodotto, formato). peso_netto_g derivato dalla
-- grammatura SKU (DA VERIFICARE con pesata reale); dove il censimento
-- ha dato il peso del collo pieno, peso_collo_noto_g.
WITH dati (sku, imballo, pezzi, peso_netto_g, peso_collo_noto_g) AS (
    VALUES
        -- prodotti standard: 24 in WP50, 12 in WP40
        ('CHMS50',    'WP50', 24, 1200.0, NULL::numeric),
        ('CHMS50',    'WP40', 12,  600.0, NULL),
        ('GRM100',    'WP50', 24, 2400.0, NULL),
        ('GRM100',    'WP40', 12, 1200.0, NULL),
        ('CANTS100',  'WP50', 24, 2400.0, NULL),
        ('CANTS100',  'WP40', 12, 1200.0, NULL),
        ('CMEN080',   'WP50', 24, 1920.0, NULL),
        ('CMEN080',   'WP40', 12,  960.0, NULL),
        ('MCIOC080',  'WP50', 24, 1920.0, NULL),
        ('MCIOC080',  'WP40', 12,  960.0, NULL),
        ('MSAL080',   'WP50', 24, 1920.0, NULL),
        ('MSAL080',   'WP40', 12,  960.0, NULL),
        -- prodotti nuovi (28/08): stesso comportamento di MSAL080 a livello
        -- di pezzi/collo; peso netto da grammatura 150 g / 200 g dichiarata
        ('MPEL150',   'WP50', 24, 3600.0, NULL),
        ('MPEL150',   'WP40', 12, 1800.0, NULL),
        ('MSGU150',   'WP50', 24, 3600.0, NULL),
        ('MSGU150',   'WP40', 12, 1800.0, NULL),
        ('MPEL200',   'WP50', 24, 4800.0, NULL),
        ('MPEL200',   'WP40', 12, 2400.0, NULL),
        ('MSGU200',   'WP50', 24, 4800.0, NULL),
        ('MSGU200',   'WP40', 12, 2400.0, NULL),
        -- tortine capresi: 12 in WP50, 6 in WP40
        ('TCAP075',   'WP50', 12,  900.0, NULL),
        ('TCAP075',   'WP40',  6,  450.0, NULL),
        -- pesi collo noti dal censimento
        ('CANT200',   'WP50', 12, 2400.0, 2850.0),
        ('CANT200',   'WP40',  6, 1200.0, 1500.0),
        ('BRUT150',   'WP50', 12, 1800.0, 2250.0),
        ('BRUT150',   'WP40',  6,  900.0, 1200.0),
        -- ⚠️ CORRETTE il 30/12/2026. Le tre righe qui sotto erano sbagliate FIN
        -- DA QUI: il seed del 25/08 e' l'origine delle copie che poi abbiamo
        -- trovato in `prodotto_confezione` credendole di qualcun altro.
        --
        -- VP08BUST portava il peso collo di BRUT150 (2250 / 1200, due righe piu'
        -- su, identici) con un netto dimezzato: 80 g a busta invece di 160. Gli
        -- 8 pezzi da 20 g fanno 160, confermato dalla bilancia DHL su
        -- IMPORT-DMLAB-20261029-01 (72 buste e nient'altro, 17,52 kg rilevati:
        -- a 160 g dichiariamo 15,95, a 80 ne dichiareremmo 10,19).
        --
        -- BOXOV e SCAT20V08 avevano la riga IDENTICA, netto compreso, con un
        -- «220 g/pezzo» applicato a tutti e due. Nessuno dei due e' 220: la
        -- distinta dice BOXOV = 1 CHMS50 + 1 GRM100 = 150 g, e SCAT20V08 =
        -- 8 paste da 20 = 160 g. Lo stesso 220 e' finito anche in CLAUDE.md:
        -- discendono da qui, non l'uno dall'altro.
        --
        -- `peso_collo_noto_g` va a NULL su tutte e tre, per la regola concordata
        -- col miniMRP il 30/12: **un peso netto si calcola** (dalla grammatura, o
        -- dalla distinta per un kit), **un peso collo si pesa**, e nessuno dei due
        -- si eredita da un altro SKU. Questi tre colli non sono mai stati pesati:
        -- i valori erano presi in prestito. Il peso del collo lo calcola
        -- `cartonize.py`, che e' la fonte autorevole.
        ('VP08BUST',  'WP50', 12, 1920.0, NULL),
        ('VP08BUST',  'WP40',  6,  960.0, NULL),
        ('BOXOV',     'WP40',  6,  900.0, NULL),
        ('SCAT20V08', 'WP40',  6,  960.0, NULL)
        -- scatole regalo/Natale: 6 per WP40, conf.5 paste 1.100 g,
        -- conf.10 paste 1.650 g — inserire con gli SKU definitivi
)
INSERT INTO viscotta.prodotto_confezione
    (prodotto_id, imballo_interno_id, pezzi_per_confezione, peso_netto_g, peso_collo_noto_g)
SELECT p.id, i.id, d.pezzi, d.peso_netto_g, d.peso_collo_noto_g
FROM dati d
JOIN viscotta.products p ON p.sku = d.sku
JOIN viscotta.imballo i  ON i.codice = d.imballo
-- ⚠️ QUESTO ON CONFLICT NON CORREGGE LE RIGHE ESISTENTI (verificato 31/12/2026).
-- `valido_dal` ha default CURRENT_DATE e fa parte della chiave del conflitto:
-- rilanciare il seed oggi inserisce righe NUOVE accanto a quelle del 25/08
-- invece di aggiornarle - provato in transazione con rollback, 24 righe
-- diventavano 54, e `vw_peso_confezione` ne avrebbe restituite due per sku
-- (il suo filtro e' su `valido_al`, NULL su entrambe). Il DO UPDATE funziona
-- solo nel giorno in cui il seed gira la prima volta.
--
-- Per correggere un valore sbagliato serve un UPDATE mirato sulle righe con
-- `valido_dal = DATE '2026-08-25'`: e' una CORREZIONE, non una variazione nel
-- tempo, quindi chiudere le vecchie con `valido_al` sarebbe falso - direbbe che
-- BOXOV ha pesato 220 g/pezzo fino a oggi. Le quattro righe di BOXOV,
-- SCAT20V08 e VP08BUST sono state corrette cosi' il 31/12/2026.
ON CONFLICT (prodotto_id, imballo_interno_id, valido_dal) DO UPDATE
    SET pezzi_per_confezione = EXCLUDED.pezzi_per_confezione,
        peso_netto_g = EXCLUDED.peso_netto_g,
        peso_collo_noto_g = EXCLUDED.peso_collo_noto_g;

-- ============================================================
-- Smoke test
-- ============================================================

-- SKU del censimento senza corrispondenza in viscotta.products
-- (da creare nel catalogo Portal, o da correggere qui se il codice è cambiato)
WITH sku_censiti (sku) AS (
    VALUES ('CHMS50'), ('GRM100'), ('CANTS100'), ('CMEN080'), ('MCIOC080'),
           ('MSAL080'), ('MPEL150'), ('MSGU150'), ('MPEL200'), ('MSGU200'),
           ('TCAP075'), ('CANT200'), ('BRUT150'), ('VP08BUST'),
           ('BOXOV'), ('SCAT20V08')
)
SELECT sc.sku AS sku_senza_prodotto_portal
FROM sku_censiti sc
LEFT JOIN viscotta.products p ON p.sku = sc.sku
WHERE p.id IS NULL;

SELECT * FROM viscotta.vw_peso_confezione ORDER BY sku, imballo;
