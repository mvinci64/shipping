# Richiesta a BRT — tracciamento spedizioni via API

**Da**: VISCOTTA — **A**: referente commerciale / supporto tecnico BRT
**Oggetto**: abilitazione del tracciamento API e numero di spedizione nella risposta di creazione
**Data**: 24/12/2026 · codice cliente / userID BRT: `<BRT_USER_ID>` (lo stesso valore per entrambi)

Buongiorno,

abbiamo completato l'integrazione con le vostre API REST v1 e le spedizioni
funzionano: creazione, etichette, borderò e annullamento sono in produzione e
abbiamo già spedito realmente. **Il tracciamento no, e non riusciamo a farlo
funzionare in nessun modo.** Vi chiediamo due cose precise.

## 1. Abilitare il tracciamento sul nostro userID

Ogni chiamata a `GET /rest/v1/tracking/parcelID/{id}` risponde **HTTP 200** con
`executionMessage.code = -57 MISSING PARAM`, qualunque identificativo passiamo.

Abbiamo provato, sulla stessa spedizione reale e con la stessa credenziale che
crea le spedizioni senza problemi:

| cosa abbiamo passato | esito |
|---|---|
| `parcelID` a 18 cifre (il segnacollo stampato sull'etichetta) | `-57 MISSING PARAM` |
| `trackingByParcelID` a 15 cifre | `-57 MISSING PARAM` |
| numero di spedizione a 14 cifre letto nella vostra app | `-57 MISSING PARAM` |
| gli stessi numeri senza zeri iniziali | `-57 MISSING PARAM` |
| identificativo in query string invece che nel path | `-57 MISSING PARAM` |
| credenziali in query, nel body e nel path | `-57 MISSING PARAM` |
| `senderCustomerCode` e `codiceCliente` come parametri aggiuntivi | `-57 MISSING PARAM` |

Il punto che ci fa pensare a un servizio non abilitato più che a un parametro
sbagliato è questo: **non abbiamo mai ottenuto un `-151` "spedizione non
trovata"**, che invece sulle altre chiamate funziona correttamente. La
richiesta sembra fermarsi prima di arrivare a cercare il collo. Inoltre in v1
l'unico endpoint di tracciamento che risponde è `/tracking/parcelID`:
`shipment`, `shipmentNumber`, `numeroSpedizione`, `shipmentId`, `spedizione` e
`trackingByShipmentID` danno tutti 404.

Vi chiediamo di verificare se il servizio di tracciamento risulta attivo sul
nostro codice e, se non lo è, di abilitarlo.

**Una correzione da parte nostra**: il 07/12 vi avevamo scritto di esserci
convinti che il `-57` significasse "spedizione non ancora confermata dalla
filiale". Era una nostra ipotesi, e l'abbiamo poi verificata: le spedizioni
sono state ritirate e consegnate, e il codice di risposta è rimasto identico.
Quella spiegazione non regge, quindi la ritiriamo.

## 2. Restituire il numero di spedizione alla creazione

La risposta di `shipments/shipment` ci restituisce `parcelID` (18 cifre),
`trackingByParcelID` (15) e `parcelNumberGeoPost`. **Non contiene il numero di
spedizione a 14 cifre**, e non è derivabile da nessuno dei tre.

Quel numero però è l'unico che la vostra pagina pubblica di tracciabilità
accetta: con `https://services.brt.it/it/tracking?OP=N&CD=<numero a 14 cifre>`
la spedizione si apre correttamente, con il nostro segnacollo la pagina non
trova niente. Oggi quindi non possiamo dare al destinatario nessun link di
tracciamento, e nelle nostre pagine interne la colonna resta senza link.

Vi chiediamo di includere il numero di spedizione nella risposta di creazione,
o di indicarci quale chiamata ce lo restituisce a partire dal segnacollo.

## Perché ci serve

Stiamo valutando BRT come secondo corriere accanto a DHL, con cui il
tracciamento è automatico: leggiamo il checkpoint di consegna e lo registriamo
sull'ordine. Su 123 spedizioni DHL abbiamo la data di consegna certificata su
121. Sulle spedizioni BRT non ne abbiamo nessuna, e oggi non siamo in grado di
dire ai nostri clienti — né a noi stessi — se la merce è arrivata. È l'ostacolo
principale all'estensione del volume su di voi.

Restiamo a disposizione per una verifica tecnica congiunta: possiamo fornire
data, ora e identificativi di qualsiasi chiamata, log compresi.

Cordiali saluti
