# Coordinamento 2027 — Magazzino centralizzato & Customer Service

> **Documento di coordinamento CTO.** Non implementare nulla su giacenze/movimenti o ticket prima di aver letto il documento master e concordato la Fase 0.
> **Master (documento di design & impatto):** https://claude.ai/artifact/RU5RZoU2Qxt6bBWsqgCDCp
> **Aggiornato:** 30 dicembre 2026

## Le due innovazioni 2027 (trasversali ai quattro sistemi)

1. **Magazzino centralizzato** — materie prime e finiti tenuti a scorta per servire sito online e visite in laboratorio, oltre agli ordini agenti. Si passa da puro make-to-order a make-to-order + make-to-stock.
2. **Customer service / ticketing** — post-vendita e richieste agenti (sales ops), oggi gestiti come rework ad-hoc.

## Decisioni già prese

- **Magazzino:** ledger operativo di giacenza (`movimenti_magazzino`) nello schema `viscotta` condiviso come fonte real-time; giacenza disponibile (ATP) derivata, mai scritta a mano. **Un solo scrittore dei movimenti** (posizione da decidere insieme ai quattro team).
- **EasyFatt** resta master fiscale e di tracciabilità; **riconciliazione manuale giornaliera alle 18:30** nelle procedure di backoffice (scostamenti segnalati, non sovrascritti).
- **miniMRP** si estende a punto di riordino.
- **Ticketing:** modulo costruito nel portale, tabelle nello schema `viscotta`; **scope solo B2B/agenti** (niente B2C per ora).
- **Sito online:** **Shopify**, già attivo; integrato in sola lettura sull'ATP via API.
- **ETL notturno BI:** tempi e modalità li decide il team viscotta-bi.

## ⛔ Regola di sequenza — nessuna fuga in avanti

**Fase 0 = modello dati del magazzino (DDL `movimenti_magazzino` + viste giacenza + riconciliazione EasyFatt).**
È **prerequisito** e va **concordata tra i quattro repo** prima di scrivere movimenti o giacenze. Il ticketing (Fase 3) è indipendente dal ledger e può procedere in parallelo.

## Impatto specifico per **Shipping**

> ⚠️ **Aggiornato il 30/12/2026.** La versione precedente di questa sezione assegnava a Shipping il consumo di lotto/scadenza con FEFO. Cinque obiezioni di Shipping sono state accettate dal CTO lo stesso giorno e il master è stato corretto: quanto segue recepisce quelle correzioni. Per il testo autorevole vale sempre il master, non questa copia.

**Cosa cambia:** registra lo scarico dell'imballo **secondario** consumato (scatolone, WP50/WP40).

**Il lotto NON è dominio della spedizione.** Il collo arriva già chiuso dal confezionamento, e dal 07/09/2026 le etichette collo omettono lotto e scadenza perché `easyfatt.tmovmagazz` è scritta da un ETL lanciato a mano senza orario fisso. Il FEFO si applica dove il lotto si lega — prelievo e produzione, cioè miniMRP — non alla consegna al corriere.

**Da non toccare ancora:** la FSM spedizione non tocca le giacenze, quindi lì non c'è nulla da congelare. Il vincolo vero è che `colli_confermati` non registra il **formato** del collo: senza due colonne in più nessun contratto permette di scaricare WP50/WP40, e sui 258 colli già confermati quel dato non si recupera.

**Prerequisito di Fase 0 che riguarda noi.** In EasyFatt tutti e 59 gli articoli in categoria PACKAGING sono imballo **primario** (sacchetti, dischi sottotorta, cartellini): non esiste nessun articolo per scatolone o WP50/WP40. Finché non vengono creati, lo scarico assegnato a Shipping non ha voci su cui atterrare — **o si creano gli SKU dell'imballo secondario, o Shipping non scrive giacenza.** Per dimensionarlo: spediamo circa 1.100 scatoloni l'anno (183 misurati sulle fatture DHL di ottobre e novembre), ed è l'unico consumo che varia in proporzione fissa alle spedizioni.

Nota sulle 13 giacenze negative: **10 sono packaging ma nessuna passa dal nostro percorso** — SACCH, DISC03/04, CARTCHIPS, COFAN, BUST01/03, PACKM, PACKM02, PACK30 sono tutti consumi del **confezionamento**. Cercare la causa nella spedizione porta dalla parte sbagliata.

---
*Gli altri tre sistemi hanno un promemoria analogo nei rispettivi `docs/`. La tabella d'impatto completa e il modello dati sono nel documento master.*
