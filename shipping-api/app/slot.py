"""Slot di spedizione: chi può atterrare su quale giorno, e perché no.

Aritmetica pura dei tetti decisi dal titolare il 16/12/2026, senza database:
qui si decide soltanto, le righe le scrive il percorso di rinvio.

Il disegno in una riga: **lo spostamento non aggiunge carico, la
prenotazione sì**. Per questo un rinvio può usare il soffitto di 12 e una
prenotazione nuova si ferma a 10 — non è un privilegio del nostro
percorso, è che stiamo contando due cose diverse. Chi prenota chiede se
far entrare una cosa nuova; chi rinvia chiede solo dove atterra una cosa
che è già dentro, e che lasciando il giorno di origine lo decrementa.

Da cui l'invariante: un rinvio infrasettimanale non cambia il totale della
settimana. 10/10/10, un ordine dal lunedì al martedì, 9/11/10 — il lunedì
scende proprio per effetto dello spostamento.

Confine esatto dell'unico caso in cui un rinvio non ha dove andare, visto
che "caso raro" fra un anno diventa "non può succedere": `lun ≤ 6,
mar = 12, mer = 12`. Non ce ne sono altri, perché tre giorni a 12 farebbero
36 e sfonderebbero i 30: al massimo DUE giorni possono stare a 12. Per
arrivarci servono quattro spostamenti fuori dallo stesso lunedì, quindi il
quinto slittamento di quel lunedì è il primo che si blocca. Contro un
massimo storico di 17 partenze a settimana, misurato sul 2026.

Il giovedì e il venerdì non si raggiungono mai in automatico: ci si arriva
solo per eccezione esplicita, e solo per un rinvio deciso di mercoledì -
che è l'unico giorno senza più giorni utili davanti a sé.
"""
import datetime
import enum

# Decisi dal titolare il 16/12/2026: dieci posti al giorno più due di
# tolleranza, "sempre dentro ai 30" la settimana.
POSTI_GIORNO = 10            # quanto può prenotare chi ordina
TOLLERANZA_RINVII = 2        # di quanto un rinvio può far sforare quel 10
TETTO_SETTIMANALE = 30       # massimo PIANIFICATO, non massimo spedito
PARTENZE = (0, 1, 2)         # lunedì, martedì, mercoledì
ECCEZIONE = (3, 4)           # giovedì, venerdì: solo per decisione

#: Nomi dei giorni scritti a mano, NON `strftime("%A")`: quello dipende dalla
#: locale del processo e sotto la locale C - quella con cui gira il container
#: su Fargate - restituisce "Thursday". Il messaggio e' in italiano e lo legge
#: un cliente: un giorno in inglese dentro quella frase e' un difetto visibile,
#: e il contratto col Portal esige che le righe coincidano alla lettera.
GIORNI_SETTIMANA = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica")


def _giorno_esteso(giorno: datetime.date) -> str:
    """'giovedì 14/01' — nome italiano del giorno piu' data breve."""
    return f"{GIORNI_SETTIMANA[giorno.weekday()]} {giorno.strftime('%d/%m')}"


class Rifiuto(enum.Enum):
    """Perché un giorno non accetta. Messaggi distinti perché l'operatore
    reagisce in modo diverso a ciascuno: 'quel giorno non si parte' e
    'quel periodo non è aperto' non sono la stessa informazione."""

    GIORNO_NON_VALIDO = "non è un giorno di partenza (si parte lunedì, martedì, mercoledì)"
    GIORNO_CHIUSO = "giorno chiuso: ferie, festivo o laboratorio fermo"
    OLTRE_ORIZZONTE = "periodo non ancora aperto alle prenotazioni"
    SEED_INCOMPLETO = "ERRORE INTERNO: giorno mancante dentro il calendario aperto"
    GIORNO_PIENO = "giorno al completo"
    SETTIMANA_PIENA = "settimana al completo"
    #: Deciso il 22/12/2026 con la scelta (a), "la finestra vincola": la
    #: partenza deve stare entro `window_end` meno il transito, e una finestra
    #: stretta puo' non contenere nessun lunedi'/martedi'/mercoledi'.
    #:
    #: **Questo codice non lo emette mai questo modulo**: nasce dalla logica di
    #: finestra, che vive nelle funzioni SQL (la 068) e non qui. Sta
    #: nell'enum perche' di questo insieme resta contrattuale
    #: l'APPARTENENZA - quali codici si mostrano al cliente e quale no - e un
    #: insieme incompleto e' peggio di un codice che non emettiamo: chi legge
    #: qui per sapere cosa si puo' dire al cliente troverebbe un buco.
    #:
    #: Tenuto distinto da GIORNO_PIENO di proposito: "pieno" e "il periodo che
    #: hai chiesto non ha giorni di partenza" sono due cause diverse, e
    #: usare "pieno" per entrambe manderebbe il cliente a chiedere un altro
    #: giorno quando il problema non e' il giorno.
    #: ⚠️ Il testo precedente era FALSO e l'avevamo scritto noi: diceva "il
    #: periodo richiesto non contiene giorni di partenza (si parte lunedi',
    #: martedi', mercoledi')", cioe' affermava che i giorni di partenza
    #: debbano cadere DENTRO il periodo chiesto. Non e' cosi': la partenza
    #: **precede** la consegna. Dimostrato il 22/12/2026 su dati veri - una
    #: finestra 18-19/02 (giovedi'-venerdi', nessun lun/mar/mer dentro) fa
    #: assegnare lunedi' 15/02, perche' l'intervallo di PARTENZA e'
    #: [15/02, 16/02]. La parentesi era nata da una parola imprecisa in un
    #: commento della 068, e da li' era diventata una frase mostrata a un
    #: cliente.
    FINESTRA_NON_SERVIBILE = "nel periodo richiesto non possiamo far partire la merce: nei giorni utili il laboratorio è chiuso"
    #: Separato da FINESTRA_NON_SERVIBILE il 22/12/2026, dopo che il
    #: riscontro su ordini veri ha mostrato che un codice solo copriva due
    #: cause con rimedi opposti: qui si richiama il cliente, li' si sposta
    #: la data. Ed e' la causa **frequente**, non quella di bordo - un
    #: ordine che arriva in ritardo e' la norma. Un codice che copre insieme
    #: il caso frequente e quello raro non si puo' ne' misurare ne'
    #: monitorare.
    #:
    #: Non e' nemmeno un rifiuto secco: il dettaglio porta la prima partenza
    #: utile, quindi e' una contro-offerta. Va detta come offerta e non come
    #: scadenza.
    DATA_RICHIESTA_PASSATA = "la data di consegna richiesta è già passata"


#: I rifiuti che si possono dire al cliente. `SEED_INCOMPLETO` non è fra
#: questi: un calendario interrotto travestito da "periodo non ancora
#: aperto" è il caso in cui il sistema mente con la faccia seria.
#:
#: **Il CODICE è il contratto, il testo no** (22/12/2026). I valori stringa
#: qui sopra restano come riferimento interno di reparto: la frase che legge
#: il cliente vive in una copia sola nel Portal, dove serve anche tradotta.
#: Le funzioni SQL restituiscono il codice più il dettaglio **in pezzi** - la
#: data, la nota della riga di capacità, occupati/prenotabili, il totale
#: settimanale - e non un messaggio già composto: una frase formattata in SQL
#: verrebbe riscritta sopra dal Portal, e avremmo di nuovo la stessa stringa
#: in tre posti, con l'aggravante che una virgola di differenza non fa
#: fallire nessun test. Di questo insieme resta contrattuale la sola
#: appartenenza: quali codici si mostrano e quale no.
#: I codici che NON si mostrano mai, elencati invece che dedotti. La prima
#: stesura definiva i mostrabili per sottrazione di `SEED_INCOMPLETO` e
#: basta: finche' ogni codice nuovo era mostrabile funzionava, ma dal
#: 22/12/2026 i non mostrabili sono **tre** - la 068 ne aggiunge due che
#: nascono prima della valutazione del giorno. Con la sottrazione di uno
#: solo, chiunque aggiunga qui un codice interno lo rende mostrabile **per
#: difetto**, e il difetto e' il verso sbagliato: si scopre mostrando a un
#: cliente una frase che non doveva vedere.
#:
#: I due della 068 non sono valori di questo enum perche' non li emettiamo
#: mai (`FINESTRA_ASSENTE`, quando l'ordine non ha ne' finestra ne' data
#: richiesta; `ORDINE_NON_ASSEGNATO`, quando chiediamo un rinvio su un
#: ordine mai partito - un errore di chiamata nostro, non una risposta al
#: cliente). Qui c'e' la regola, non il loro elenco.
RIFIUTI_INTERNI = frozenset({Rifiuto.SEED_INCOMPLETO})

#: I rifiuti che si possono dire al cliente: tutto cio' che non e' interno.
RIFIUTI_AL_CLIENTE = frozenset(Rifiuto) - RIFIUTI_INTERNI


class Motivo(enum.Enum):
    """Perché una partenza si sposta. Enum e non testo libero: è l'unica
    cosa che tiene separato lo slittamento subìto dalla riprogrammazione
    decisa, e quella distinzione è il motivo per cui esiste il registro.
    In prosa tornerebbero indistinguibili per un'altra strada."""

    PRODUZIONE_IN_RITARDO = "produzione_in_ritardo"
    CAPACITA_ESAURITA = "capacita_esaurita"
    RICHIESTA_CLIENTE = "richiesta_cliente"
    CHIUSURA_DESTINATARIO = "chiusura_destinatario"


class Esito:
    """Sì, oppure no con il motivo e la frase da mostrare."""

    def __init__(self, rifiuto: Rifiuto | None = None, dettaglio: str = ""):
        self.rifiuto = rifiuto
        self.dettaglio = dettaglio

    def __bool__(self) -> bool:
        return self.rifiuto is None

    @property
    def messaggio(self) -> str:
        if self.rifiuto is None:
            return ""
        return f"{self.rifiuto.value}{f' ({self.dettaglio})' if self.dettaglio else ''}"

    def __repr__(self) -> str:
        return "Esito(ok)" if self else f"Esito({self.rifiuto.name}: {self.dettaglio})"


OK = Esito()


def posti_prenotabili(posti_totali: int, posti_riservati: int) -> int:
    """Quanti posti vede chi prenota: il totale meno la riserva.

    La riserva non è "la quota per il last-minute" come diceva la prima
    stesura: il last-minute non esiste (zero consegne chieste in giornata,
    2 ordini su 71 sotto i due giorni). Serve ai rinvii, che invece sono il
    48% dei casi. Chi accetta un ordine nuovo non deve potersi mangiare il
    margine di chi dovrà rimediare a una produzione in ritardo."""
    return max(0, posti_totali - posti_riservati)


def settimana(giorno: datetime.date) -> tuple[int, int]:
    """(anno ISO, settimana ISO) — la chiave su cui si contano i 30."""
    return giorno.isocalendar()[:2]


def _riga_mancante(giorno, orizzonte) -> Esito:
    """Riga assente: ma PRIMA o DOPO la fine del calendario?

    Dopo l'orizzonte è una risposta legittima al cliente - "quel periodo
    non è ancora aperto, richiami". Prima, dentro un calendario che
    dovrebbe essere continuo, è un **nostro errore**: il seed si è
    interrotto. Rispondere "non ancora aperto" a un buco del seed vuol
    dire mandare via un cliente per un difetto nostro, con una frase che
    suona plausibile - l'unico dei rifiuti che non va mai mostrato."""
    # ⚠️ `orizzonte` e' la FINE DELL'INTERVALLO SEMINATO - `max(giorno)`
    # assoluto - **non** l'ultimo giorno aperto. Passare il secondo rifa' lo
    # stesso errore un passo piu' in la': un buco del seed che cade dopo
    # l'ultimo giorno aperto (nel 2027: fra il 23 e il 29 dicembre)
    # risulterebbe "oltre l'orizzonte", cioe' un difetto nostro travestito
    # da "richiami piu' avanti". `giorni_apribili()` serve a un'altra
    # domanda - fin dove si puo' spedire - e non va passata qui.
    if orizzonte is not None and giorno <= orizzonte:
        return Esito(Rifiuto.SEED_INCOMPLETO, giorno.strftime("%d/%m/%Y"))
    return Esito(Rifiuto.OLTRE_ORIZZONTE, giorno.strftime("%d/%m/%Y"))


def valuta_assegnazione(giorno, capacita, occupati_giorno, occupati_settimana,
                        orizzonte=None) -> Esito:
    """Una prenotazione NUOVA può atterrare su `giorno`?

    `capacita` è la riga di `viscotta.capacita_spedizione_giorno`, oppure
    None se la riga non c'è. Nessun default: riga assente = giorno non
    apribile. Un numero scritto nel codice sarebbe un tetto invisibile, e
    scritto in due repo sarebbe due tetti che divergono senza che nessuno
    se ne accorga."""
    if giorno.weekday() not in PARTENZE:
        return Esito(Rifiuto.GIORNO_NON_VALIDO, _giorno_esteso(giorno))
    if capacita is None:
        return _riga_mancante(giorno, orizzonte)
    if capacita.posti_totali == 0:
        return Esito(Rifiuto.GIORNO_CHIUSO, capacita.nota or giorno.strftime("%d/%m/%Y"))

    disponibili = posti_prenotabili(capacita.posti_totali, capacita.posti_riservati)
    if occupati_giorno >= disponibili:
        return Esito(Rifiuto.GIORNO_PIENO, f"{occupati_giorno}/{disponibili} posti prenotabili")
    if occupati_settimana >= TETTO_SETTIMANALE:
        return Esito(Rifiuto.SETTIMANA_PIENA, f"{occupati_settimana}/{TETTO_SETTIMANALE}")
    return OK


def valuta_rinvio(destinazione, capacita, occupati_destinazione,
                  occupati_settimana_destinazione, origine, eccezione=False,
                  orizzonte=None) -> Esito:
    """Un ordine GIÀ assegnato può spostarsi su `destinazione`?

    Due differenze dalla prenotazione, e discendono entrambe dal fatto che
    il carico non aumenta: il soffitto è `posti_totali` (12) e non i posti
    prenotabili (10), e il conteggio settimanale si fa sulla settimana di
    DESTINAZIONE. Nel caso infrasettimanale le due formulazioni coincidono
    - l'origine perde un posto mentre la destinazione ne guadagna uno - ma
    scriverla sulla destinazione regge anche se un giorno si ammetterà lo
    spostamento fra settimane, e non costa niente scriverla già giusta.

    `eccezione` apre il giovedì e il venerdì, e vale solo se il rinvio si
    decide di mercoledì: lunedì e martedì hanno ancora giorni utili davanti
    a sé, il mercoledì no. Fuori dal conteggio dei 30 e fuori dal controllo
    di capacità, per decisione del titolare."""
    if eccezione:
        if origine.weekday() != 2:
            return Esito(Rifiuto.GIORNO_NON_VALIDO,
                         "l'eccezione giovedì/venerdì vale solo per un rinvio deciso di mercoledì")
        if destinazione.weekday() not in ECCEZIONE:
            return Esito(Rifiuto.GIORNO_NON_VALIDO, _giorno_esteso(destinazione))
        return OK

    if destinazione.weekday() not in PARTENZE:
        return Esito(Rifiuto.GIORNO_NON_VALIDO, _giorno_esteso(destinazione))
    if capacita is None:
        return _riga_mancante(destinazione, orizzonte)
    if capacita.posti_totali == 0:
        return Esito(Rifiuto.GIORNO_CHIUSO, capacita.nota or destinazione.strftime("%d/%m/%Y"))

    if occupati_destinazione >= capacita.posti_totali:
        return Esito(Rifiuto.GIORNO_PIENO,
                     f"{occupati_destinazione}/{capacita.posti_totali} compresa la tolleranza")
    if settimana(destinazione) != settimana(origine) and \
            occupati_settimana_destinazione >= TETTO_SETTIMANALE:
        return Esito(Rifiuto.SETTIMANA_PIENA, f"{occupati_settimana_destinazione}/{TETTO_SETTIMANALE}")
    return OK


def flag_eccezione(destinazione: datetime.date) -> bool:
    """Il valore che `orders.shipping_eccezione` deve avere per quella data.

    Il `CHECK` della 066 lega il flag al giorno nei DUE sensi: giovedì e
    venerdì lo esigono, lunedì-mercoledì lo vietano. Quindi riportare un
    ordine dal giovedì al lunedì senza spegnere il flag fallisce con
    `23514` - e, se non fallisse, lascerebbe acceso un flag su una data che
    eccezione non è più, sgonfiando il conteggio delle eccezioni dal lato
    opposto a quello che temevamo.

    Da cui la regola: il flag non si eredita mai dallo stato precedente, si
    **ricalcola dalla destinazione** nello stesso UPDATE che scrive la
    data. Chi chiama non deve ricordarselo: lo chiede qui."""
    return destinazione.weekday() in ECCEZIONE


def slot_per_rinvio(slot_occupati, posti_totali: int) -> int | None:
    """Il numero di slot per un ordine che arriva per rinvio: in CODA.

    Opzione A, decisa dal titolare: nessuna rinumerazione degli ordini già
    in quel giorno. La posizione comunicata a chi era già lì non si tocca,
    e un rinvio non produce N righe di registro per un solo spostamento.
    Costo accettato: l'ordine rinviato è già in ritardo e viene imballato
    per ultimo.

    **In coda vuol dire `max + 1`, non "il primo libero"** (corretto il
    22/12/2026). Fino a qui prendevamo il primo numero libero, quindi su un
    giorno con 1, 2, 4, 5 occupati - un buco lasciato da un ordine che se
    n'è andato - restituivamo 3: l'ordine rinviato veniva imballato terzo,
    cioè l'opposto della decisione che questa funzione dichiara di
    applicare. Nessun test lo copriva perché nessuno copriva il buco in
    mezzo; l'ha trovato la batteria di confronto con le funzioni SQL della
    068, prima che venissero eseguite.

    La valvola serve al bordo opposto: se di un giorno risultasse occupata
    la sola posizione 12, `max + 1` darebbe 13 e rifiuterebbe un giorno
    vuoto per undici dodicesimi. Quindi `max + 1`, e **solo se sfora il
    limite** si ricade sul primo libero. Nessun numero libero davvero =
    None, che e' l'unico caso in cui il giorno e' pieno."""
    if not slot_occupati:
        return 1
    prossimo = max(slot_occupati) + 1
    if prossimo <= posti_totali:
        return prossimo
    for numero in range(1, posti_totali + 1):
        if numero not in slot_occupati:
            return numero
    return None


def giorni_apribili(righe_capacita) -> list[datetime.date]:
    """I giorni su cui si può davvero partire, in ordine.

    Da usare al posto di `max(giorno)` per rispondere a "fin dove si può
    spedire": nel 2027 le righe arrivano a mer 29/12 ma il 27, 28 e 29
    sono azzerati per la chiusura di fine anno, quindi l'ultima partenza
    utile è mer 22/12. `max(giorno)` sbaglierebbe di una settimana."""
    return sorted(r.giorno for r in righe_capacita if r.posti_totali > 0)
