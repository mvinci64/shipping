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

## AGGIORNAMENTO 07/12/2026 (sera) — prova eseguita e risposte di BRT

Due fonti nuove: una **prova tecnica reale** sul codice 0331009 e la **risposta punto per punto di
Michele Seminara**. Quello che segue non è più dedotto dalla documentazione: è misurato o confermato
dal vettore.

### La prova: creata e cancellata, senza lasciare traccia

Spedizione intestata a noi stessi, 1 collo, 1 kg, nessuna merce.

| passo | esito |
|---|---|
| `POST /shipments/shipment` senza `isCODMandatory` | `-68 isCODMandatory [must not be empty]` |
| idem con `isCODMandatory: "0"` | `0 SHIPMENT DATA RECEIVED` + etichetta |
| `PUT /shipments/delete` immediato | `-153 Shipment is still in processing, retry` |
| delete ritentato | `0 SHIPMENT DELETED` |
| delete ancora | `-151 Shipment is not found with used references` |

BRT ha poi confermato dal suo lato: *"In questo momento in cui scrivo, non ci sono spedizioni
trasmesse sul codice 0331009"*. La prova non ha lasciato niente.

Tre conseguenze per il codice:

- **`isCODMandatory` va sempre valorizzato**, anche a `"0"`, anche senza contrassegno.
- **`-153` non è un rifiuto**: è "sto ancora registrando, riprova". L'adapter deve ritentare su `-153`
  e trattare `-151` come "non c'è più / non c'è mai stata". I due casi sono distinti da codici
  diversi: **non esiste il fallimento silenzioso** che temevamo.
- L'etichetta è **105 × 74 mm orizzontale** (il "95 × 65" della documentazione è il riquadro stampato
  dentro), una pagina per collo, e la ragione sociale viene **troncata a ~26 caratteri**.

### Il foglio A4 da otto caselle lo componiamo noi

L'API restituisce una pagina per collo; `offsetX`/`offsetY` servono alla GUI di BRT per piazzare
l'etichetta nella casella. A noi non servono: 105 × 74 mm × (2 colonne × 4 righe) = **210 × 296 mm**,
cioè esattamente l'A4 adesivo prefustellato che il reparto già usa. Impaginiamo noi, e possiamo
riempire un foglio con i colli di **più spedizioni della stessa giornata**, nell'ordine in cui stanno
sul bancone. Prova riuscita: `shipping-api/tmp_out/brt_PROVA_foglio_A4.pdf`.

### L'instradamento è per CAP, mai per città

Seminara: Trieste **34121** → linea di arrivo **040**; Trieste **34123** → linea **170**. Qualunque
cache o tabella di routing va chiavata sul **CAP intero**, mai su città o provincia. È la stessa
classe di errore del CAP di destinazione preso dalla sede legale.

### Non esiste l'update: modificare è cancellare e ricreare

Confermato: l'operazione di update che immaginavamo **non c'è**. Se cambia il numero di colli, o
l'indirizzo in modo da cambiare la filiale di arrivo, si invoca `delete` e **contestualmente** una
`create` nuova. I segnacolli nuovi **non** proseguono la numerazione precedente (una spedizione nata
`123001` che diventa da 2 colli rinasce `123002`-`123003`, non `123001`-`123002`): le etichette
vecchie vanno **staccate dal pacco e buttate**, sempre.

Per noi significa che la spedizione BRT ha bisogno di un'operazione **"rifai"** — cancella e ricrea in
un passo solo, con avviso esplicito all'operatore che le etichette in mano sono da sostituire. Non è
un dettaglio: è lo scenario quotidiano del "non ci sta in un collo solo".

### Il punto di non ritorno è il ritiro, non l'emissione

Questa è la risposta che aspettavamo, ed è un **no**: *"non c'è un modo per saperlo. La filiale
conferma le trasmissioni la sera quando l'autista rientra e consegna la distinta borderò in ufficio.
Per sicurezza, voi considerate il momento in cui l'autista ritira la merce."*

Quindi niente polling, niente stato da interrogare: la regola è temporale e la conosciamo noi.

**Con DHL l'emissione dell'AWB è già irreversibile. Con BRT no.** Finché la merce è da noi, la
spedizione si cancella. Questo si innesta esattamente sulla nostra macchina a stati:

| stato nostro | BRT |
|---|---|
| `bozza` | niente creato |
| `confermata` (etichetta stampata) | creata ma **ancora cancellabile** |
| `ritirata` (merce all'autista) | **punto di non ritorno** |

Regola da implementare: `delete` permessa su una spedizione BRT in `confermata`, **vietata** da
`ritirata` in poi — e in quel caso l'operatore va mandato al telefono, non all'API.

### Il borderò non è un adempimento: è ciò che fa partire la conferma

*"fin quando non affidate merce e borderò, nulla viene confermato"*. La distinta che l'autista riporta
in filiale la sera **è** il meccanismo di conferma. Non è un modulo burocratico da stampare per
abitudine: è il documento che chiude il giro. Resta da chiedere se la distinta possiamo generarla noi
(i parcelID li abbiamo) o se deve nascere dai loro sistemi — è l'unica domanda che separa questo pezzo
dall'essere completamente automatico.

### Il servizio a orario non serve, e qui il confronto con DHL si chiude

Seminara, non richiesto, sui servizi a orario: `E` (entro mezzogiorno) **fino al +30%**, `H` (entro le
10:30) **fino al +50%**, disponibili su un sottoinsieme di CAP — e soprattutto **non anticipano il
giorno di consegna**, solo l'ora dentro quel giorno. Lo standard dichiarato è **24h Sicilia, 48h resto
d'Italia**, a tariffa piena senza supplementi.

È esattamente la lezione che abbiamo pagato con DHL, detta da loro prima di vendercelo: il servizio a
orario sposta l'ora, non la data. E il confronto diventa secco — **lo standard gratuito di BRT promette
le 48 ore che il 12:00 a pagamento di DHL ha mancato nel 72% di 108 spedizioni misurate.**

Conseguenza sul disegno: l'astrazione del "servizio" (STANDARD / ENTRO_MEZZOGIORNO / ENTRO_1030) resta
**solo per DHL**. Su BRT `serviceType` va vuoto e basta.

### Il contrassegno non è un problema

*"è tutto automatizzato... che affidiate una sola spedizione con contrassegno, o il 100% tutte con
contrassegno, non aggiunge difficoltà"*. Cade la preoccupazione del massimale e della gestione
manuale, che su DHL ci è costata un AWB rifatto (Leonardi, 1.037,20 €).

### Due cose scoperte solo spedendo davvero (07/12/2026, ordine Shopify #1016)

- **`parcels` non esiste.** La definizione Swagger di `createData` elenca un array `parcels` con il
  peso lordo di ogni collo; il servizio reale lo rifiuta con `-68 Unrecognized field "parcels"`. BRT
  vuole **solo** `numberOfParcels` e `weightKG` totale. Dove schema pubblicato e servizio non
  coincidono, comanda il servizio.
- **Le `notes` non si stampano sull'etichetta.** "Portineria" è stata accettata dalla create ma sul
  segnacollo non compare: l'etichetta porta ragione sociale, via, località, provincia, peso e
  riferimento mittente, nient'altro. Se l'istruzione di consegna arrivi all'autista sul palmare non
  lo sappiamo — **domanda aperta con BRT**. Finché non lo sappiamo, un'istruzione di consegna va
  scritta anche **a mano sul collo**.

### Cosa resta aperto

1. **Il borderò**: nostro o loro? (unica domanda che blocca l'automazione completa)
2. **Il ritiro**: l'API non lo espone — cercato a fondo, `pickup` nella documentazione è solo
   `holdForPickup`, cioè il fermo deposito. O si concorda un **giro fisso quotidiano**, e allora non si
   prenota più niente, o resta la GUI — ma una volta al giorno, non una per spedizione.
3. **Il tracking**: `GET /tracking/parcelID/{parcelID}` risponde `-57 MISSING PARAM` su cinque
   varianti di chiamata. Credenziali diverse o servizio da attivare a parte.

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
