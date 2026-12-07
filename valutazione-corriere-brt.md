# Secondo corriere: valutazione dell'integrazione BRT (Bartolini)

**Stato**: studio aperto il 06/12/2026. Nessuna riga di codice scritta: prima servono la
documentazione API e le credenziali dal commerciale BRT.

**Perché adesso**: non per diversificare in astratto, ma perché i tempi DHL misurati sui nostri
documenti non reggono il confronto con quello che il cliente si aspetta — e su alcune destinazioni
Bartolini consegna in un giorno dove DHL si impantana (caso che ha aperto la discussione: Dolceacqua,
Imperia).

---

## 1. Il dato misurato, non l'impressione

Misurato il 06/12/2026 sui checkpoint DHL di **108 spedizioni consegnate** (ritiro → consegna, tempo
reale fra i due eventi di tracking; script `scratchpad/transiti_dhl.py`, CSV in
`shipping-api/tmp_out/transiti_dhl.csv`):

| | |
|---|---|
| Transito medio | **2,91 giorni** |
| Consegne **oltre le 48 ore** | **78 su 108 — il 72%** |
| Peggiori | Novara 8,14 gg · Roma 7,06 · Milano 7,01 · **Dolceacqua (IM) 6,12** · Ostellato (FE) 6,08 · Chieti 5,92 |
| Migliori | Trapani 0,95 gg · Verona 1,90 · Bologna 1,94 (media su 4) · Arezzo 1,97 |

Le 48 ore non sono un impegno contrattuale sul prodotto standard, ma sono lo standard di fatto del
mercato e quello che i clienti danno per scontato: **noi lo manchiamo in sette casi su dieci.**

**Dolceacqua è il caso scuola**: `AWB 1574067622` (ENOTECA RE), **6,12 giorni** con **due checkpoint
"on hold"** — 19 ore ferme a Milano e tre giorni di giacenza a Vado Ligure, motivati con un generico
*"Further consignee information needed"* mai girato a noi. È anche il cliente per cui il titolare ha già
deciso di passare a Bartolini (oggi registrato come `ritiro_a_mano` quando Bartolini passa in
laboratorio).

**E il prodotto a orario non copre il buco**: delle **nove tassative EXPRESS DOMESTIC 12:00**
effettivamente ritirate, **tre sono arrivate nei termini e sei no** — 449,84 € di trasporto, di cui
~110,64 € di solo supplemento per l'orario. Vedi
`shipping-api/tmp_out/reclamo_DHL_urgente_STELMOKA_5dic.md`.

Conclusione operativa: **un secondo corriere non è un'ottimizzazione di costo, è la rimozione di un
singolo punto di rottura** su una merce fresca con shelf life corta.

---

## 2. Quanto è grande il lavoro: la superficie reale di accoppiamento

Buona notizia: il dominio è già progettato per due corrieri. La macchina a stati
(`bozza → confermata → ritirata`) è **nostra**, non di DHL, e `viscotta.spedizioni` ha già la colonna
`corriere` (oggi sempre `'dhl'`).

Tutto il codice DHL-specifico passa da **cinque funzioni** di `app/dhl.py`, chiamate solo da
`app/routers/spedizioni.py`:

| funzione | quando | cosa ci serve davvero |
|---|---|---|
| `valida_spedizione` | creazione bozza | prezzo e servizi disponibili per CAP/peso, consegna stimata |
| `crea_spedizione` | conferma (effetto reale) | numero di tracking + **PDF etichetta** |
| `richiedi_pickup` / `richiedi_pickup_multiplo` | ritiro | conferma di ritiro |
| `traccia_spedizione` | monitoraggio | eventi, consegna stimata, peso rilevato |

Il resto è già neutro: `etichetta_pdf` è una colonna di byte sul nostro DB, riempita alla conferma;
`tracking_url` è una stringa; le etichette collo interne sono roba nostra (`app/labels.py`) e non
cambiano di una riga.

**Interfaccia proposta** (`app/corrieri/base.py`), con `dhl.py` e `brt.py` come implementazioni:

```python
class Corriere(Protocol):
    nome: str                                  # 'dhl' | 'brt'
    def quota(dest, pesi_kg, data) -> Quotazione      # servizi + prezzo + consegna stimata
    def crea(spedizione, dest, riferimenti) -> Emissione   # tracking + etichetta_pdf
    def pickup(spedizioni, data) -> str | None        # conferma ritiro, se il corriere la espone
    def traccia(tracking) -> Tracciamento
```

Il refactor va fatto **prima** dell'adapter BRT e **senza cambiare un comportamento**: i 117 test
esistenti sono la rete di sicurezza, e `product_code` va astratto in un concetto di *servizio* nostro
(standard / entro mezzogiorno) con la mappatura dentro ciascun adapter.

---

## 3. Dove BRT è diverso: le domande per il commerciale

## AGGIORNAMENTO 07/12/2026 — abbiamo la documentazione ufficiale

BRT ha risposto in un giorno. **Chiara Scaravilli** (Inside Sales): il nostro codice cliente **0330870**
è attivo e apre **un secondo codice per la bollettazione** API, coinvolgendo il CED. **Michele Seminara**
(IT Area Senior Specialist, Area Sicilia Est) ha mandato il link alla documentazione — scaricata da
`https://www.brt.it/wp-content/uploads/sites/275/2026/09/BrtRestApi-IT.zip`, è l'help ufficiale
dell'API Shipment + Tracking — e ha fatto **una sola domanda**: Auto Conferma o Conferma Esplicita.

**Fatti dalla documentazione ufficiale (non più da client di terze parti):**

- **base URL `https://api.brt.it/rest/v1/`** — confermato
- `POST /shipments/shipment` crea (soluzione **Disk B**): calcola l'instradamento, crea la spedizione e
  stampa l'etichetta segnacolli nel formato richiesto (opzionale)
- `PUT /shipments/shipment` **conferma** — solo per chi lavora in Conferma Esplicita; se la chiama un
  cliente in AutoConferma risponde `executionCode -101`
- `PUT /shipments/delete` cancella **fino a quando la spedizione viene presa in gestione dalla filiale**,
  e questo **vale in entrambe le modalità**
- `PUT /shipments/routing`, `GET /tracking/parcelID/{parcelID}`
- etichetta: `stream` in **Base64** (ANSI, da decodificare prima di stampare) e `streamDigitalLabel`
  (2DCode PNG); per ogni collo si ricevono `parcelID` (barcode BRT, code128, 18 caratteri),
  `trackingByParcelID` (15) e `parcelNumberGeoPost`
- campi obbligatori del `createData`: **`departureDepot`** (linea di partenza, comunicata da BRT),
  **`senderCustomerCode`**, `network` (vuoto = standard BRT)
- **la modalità (auto/esplicita) è un accordo per CODICE CLIENTE**, vale per tutto il traffico e **non si
  può cambiare per singola spedizione**

**Scelta: AUTO CONFERMA** (risposta inviata il 07/12). Il nostro dominio ha già la bozza: creiamo presso
il corriere solo quando l'operatore conferma i colli chiusi, quindi la conferma umana c'è già a monte.
Una seconda conferma serale non aggiungerebbe un controllo, aggiungerebbe un passaggio dimenticabile —
e le spedizioni non confermate vengono **cancellate dopo 15 giorni**. La finestra di annullo non si
perde: il `delete` funziona uguale nelle due modalità.

**Resta da BRT**: `userID`/`password`, quale dei due codici cliente va nel payload (e se `0330870` resta
valido allo sportello), se esiste un ambiente di collaudo separato da `api.brt.it`, conferma del
`network` vuoto.

---

**Quello che si ricavava da client di terze parti pubblici** (06/12/2026 — ora superato dalla
documentazione ufficiale, lo teniamo per confronto):

- `POST /rest/v1/shipments/shipment` — crea la spedizione ("Disco B"), calcola l'instradamento e può
  restituire l'etichetta
- `PUT /rest/v1/shipments/delete` — annulla **prima della presa in carico della filiale di partenza**
- `GET /rest/v1/tracking/parcelID/{parcelID}` — tracking
- autenticazione con un oggetto **`account { userID, password }` nel CORPO della richiesta** (non Basic
  Auth come DHL), più **codice cliente** e **filiale di partenza**
- etichetta restituita in **Base64**, nei formati **PDF / ZPL / QR 2D**
- limite **30 colli per spedizione** (noi arriviamo a 5)
- il servizio REST Spedizioni **va abilitato dalla filiale** su richiesta

**Il base URL non è confermato**: in giro si leggono sia `api.brt.it` sia `wsr.brt.it`, nessuno dei due
verificato. È la prima domanda al commerciale.

**Correzione a `CLAUDE.md`**: non risulta nessun `confirmShipment`. Il flusso sembra **crea + annulla
finché la filiale non prende in carico**, non *bozza provvisoria + conferma* come avevamo ipotizzato. Se
confermato è una buona notizia: la nostra macchina a stati non cambia di una riga — la bozza resta
interna e la chiamata BRT avviene alla conferma, esattamente come già facciamo con DHL.

Restano da chiarire le differenze che **cambiano il nostro codice**, in ordine di impatto:

1. **Draft nativo.** BRT ha `createShipment` provvisoria + `confirmShipment` / `deleteShipment`: il
   flusso che noi oggi **emuliamo** (quotiamo e creiamo solo alla conferma). Da capire se la bozza BRT
   ha una scadenza e se il numero segnacollo è già assegnato alla bozza — cambia cosa salviamo in
   `spedizioni` e quando.
2. **Numerazione per collo, non AWB unico.** BRT lavora per **segnacollo**: se assegna un numero per
   ciascun pacco, `shipment_tracking_number` (uno per spedizione) non basta più e serve una colonna per
   i numeri dei singoli colli. Da confermare.
3. **Il ritiro.** BRT di norma passa con un **giro fisso quotidiano**, non su prenotazione per
   spedizione. Se è così, lo stato `ritirata` per BRT non nasce da una chiamata API ma da un fatto
   (il furgone è passato): va deciso se lo registra l'operatore o se c'è un endpoint.
4. **Contrassegno.** Modalità di incasso, massimali e commissioni sono diversi da DHL (`KB`). Serve la
   tabella dei metodi ammessi e il massimale, perché i nostri contrassegni arrivano a 1.037 €.
5. **Etichetta.** Formato restituito (PDF? ZPL per stampante termica?) e dimensione. Le nostre
   etichette collo sono 150×100 mm: se BRT restituisce ZPL serve una conversione o una stampante
   diversa.
6. **Servizi a orario.** Esiste un equivalente del 12:00 e su quali CAP? Dopo l'esperienza DHL, da
   comprare solo se contrattualmente garantito e con penale, non "stimato".
7. **Tracking.** Granularità degli eventi e se espone il **peso rilevato** — oggi è il solo dato che ci
   dica cosa c'era davvero in un collo chiuso (`reference_peso_rilevato_dhl`).
8. **Copertura CAP e tempi dichiarati**, in particolare Liguria di ponente (Imperia) e isole: è la
   ragione per cui iniziamo.

---

## 4. Cosa manca da noi, prima di poter spedire con BRT

- **Credenziali** (test e produzione) e documentazione API: dal commerciale BRT.
- **Telefono del destinatario**: BRT usa SMS/avviso di consegna molto più di DHL. Oggi **58 clienti
  attivi non hanno telefono** in nessuna delle due anagrafiche (`clienti_senza_telefono.csv`). Con DHL
  passa una stringa vuota; con BRT probabilmente no.
- **Regola di scelta del corriere**. Proposta: `spedizioni.corriere` resta il campo, default `dhl`,
  e una **tabella di routing per CAP/provincia** alimentata dai tempi misurati — non una scelta a
  intuito dell'operatore, che non vede la statistica. Dolceacqua e la Liguria di ponente sono le prime
  righe.

---

## 5. Passi proposti, in ordine

1. **Chiedere al commerciale BRT** documentazione API, credenziali di test, massimale contrassegno,
   formato etichetta, e i tempi dichiarati su Imperia (lo fa il titolare; noi prepariamo le domande —
   sono quelle della sezione 3).
2. **Refactor a interfaccia comune** con DHL dietro, senza cambi di comportamento: test verdi uguali
   prima e dopo. Si può fare **adesso**, non dipende da BRT.
3. **Adapter BRT in sandbox**: quota → bozza → conferma → etichetta, su una spedizione finta.
4. **Prima spedizione reale su Dolceacqua** (ENOTECA RE), che oggi è già fuori da DHL e registrata come
   ritiro a mano: il rischio è minimo e il confronto è diretto.
5. **Routing per CAP** e misura: ritiro → consegna su BRT con lo stesso metodo della sezione 1, così
   fra un mese il confronto è fra due numeri e non fra due impressioni.

Il passo 2 è l'unico che possiamo iniziare senza aspettare nessuno.
