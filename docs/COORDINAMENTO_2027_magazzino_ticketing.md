# Coordinamento 2027 — Magazzino centralizzato & Customer Service

> **Documento di coordinamento CTO.** Non implementare nulla su giacenze/movimenti o ticket prima di aver letto il master e concordato la Fase 0.
> **Master (design & impatto):** https://claude.ai/artifact/RU5RZoU2Qxt6bBWsqgCDCp
> **Bozza DDL Fase 0 (in questo repo, da revisionare insieme):** `sql/FASE0_magazzino_DDL_bozza.sql` — copia condivisa anche in OneDrive `viscotta-architettura/`
> **Aggiornato:** 30 dicembre 2026

## Le due innovazioni 2027 (trasversali ai quattro sistemi)

1. **Magazzino centralizzato** — materie prime e finiti a scorta per servire sito online (Shopify) e laboratorio, oltre agli ordini agenti. Da make-to-order a make-to-order + make-to-stock.
2. **Customer service / ticketing** — post-vendita e richieste agenti (sales ops), scope **solo B2B/agenti**.

## Decisioni già prese

- **Magazzino:** ledger `movimenti_magazzino` nello schema `viscotta`; giacenza disponibile (ATP) derivata, mai scritta a mano. **Un solo scrittore** dei movimenti (posizione da decidere insieme — decisione [D1]).
- **EasyFatt** master fiscale; **riconciliazione manuale giornaliera alle 18:30** (scostamenti segnalati, non sovrascritti), con regola per quando è EasyFatt in errore.
- **miniMRP** si estende a punto di riordino; **lotto e FEFO stanno qui (prelievo/produzione), non su Shipping**.
- **Ticketing:** modulo nel portale, scope solo B2B/agenti.
- **Sito online:** Shopify, già attivo; ATP in sola lettura via API.
- **ETL notturno BI:** **prerequisito di Fase 0**, anticipato dal team viscotta-bi (il 29/12 il RUN_AFTER è fallito, 51 viste mancanti per 2 ore: la riconciliazione delle 18:30 non può poggiare su un aggiornamento manuale).

## ⛔ Fase 0 — prerequisito, nessuna fuga in avanti

Non è "concordare un DDL": **il modello giusto esiste già**, è `bi.giacenze_pf_movimenti` (055) — conteggio come affermazione assoluta, data di competenza, chi ha contato, segno vincolato al tipo. **È vuota non per il disegno ma per la collocazione**: in schema `bi` le app hanno sola lettura, quindi l'unica via di scrittura era DBeaver mentre chi conta è in laboratorio. **Si prende il modello della 055, non la sua collocazione** (una tabella generalizzata dove il banco non arriva resterebbe vuota uguale) — è anche l'argomento che porta **[D5]** verso `viscotta`, con la riserva del portale. Il **gate è il conteggio fisico (dal 5 gennaio): serve per *applicare* il ledger, non per *progettarlo*** — il disegno procede già ora. Blocchi concreti da chiudere prima di scrivere movimenti/giacenze:

- generalizzare la v2 **dalla 055** (il modello giusto) in una collocazione raggiungibile dal laboratorio **[D5]**;
- definire l'unico writer **[D1]**: i grant ci sono già e sono differenziati (`portal_app` 21 INSERT, `shipping_api` 6, `bi_writer` 4, `bi_etl` 3) — **non servono grant nuovi, serve il cutover**, perché oggi tutti i servizi si collegano come `mvinci` e quei privilegi non vengono esercitati;
- **ETL notturno EasyFatt** schedulato e affidabile (viscotta-bi);
- regola di **riconciliazione quando EasyFatt sbaglia** (13 righe-lotto negative su 10 codici, magazzini divergenti ~21.600 €);
- **persistere la composizione del collo** per poter scaricare WP50/WP40 — una tabella, non una colonna. La proposta precedente (`formato` su `colli_confermati`) **non funziona**, verificato: quella tabella registra **scatoloni**, chiave `(order_number, indice_collo)`, 258 righe su 123 ordini e nessuna dimensione di prodotto, quindi varrebbe `'scatolone'` su ogni riga. Lo scarico dello **scatolone** non ha bisogno di DDL (righe per ordine, o `array_length(pesi_scatoloni_kg,1)`); quello delle scatole interne ha bisogno della composizione, che oggi vive solo nel risultato della cartonizzazione e non viene mai salvata;
- definire lo **stato «evaso»** da cui derivare gli impegni (oggi non calcolabili) **[D3]**;
- portare **giacenza/movimenti sull'anagrafica imballo esistente** (`viscotta.imballo`): manca la giacenza, non l'articolo.

Il ticketing (Fase 3) è indipendente dal ledger e può procedere in parallelo.

## Impatto specifico per **Shipping**

**Cosa cambia:** Registra lo scarico dell'**imballo secondario** (scatolone, WP50/WP40), **non il lotto**: il collo arriva già chiuso dal confezionamento. Lotto/FEFO stanno a monte (prelievo/produzione).

**Da non toccare ancora:** la FSM spedizione non tocca le giacenze, quindi lì non c'è nulla da congelare. Il vincolo è che la **composizione del collo non è persistita**: `colli_confermati` registra scatoloni, non scatole interne, quindi scaricare WP50/WP40 richiede una tabella nuova e non una colonna — e sui 258 colli già confermati quel dato non si recupera. *(Questa riga diceva «aggiungere il formato a colli_confermati», ed era sbagliata: corretta il 31/12/2026 dopo averlo verificato sulla tabella.)*

---
*Gli altri tre sistemi hanno un promemoria analogo. Tabella d'impatto completa, modello dati e roadmap nel documento master; bozza DDL di Fase 0 nel file indicato in testa.*
