"""Interfaccia comune ai corrieri.

Perché esiste: la macchina a stati della spedizione (bozza → confermata →
ritirata) è NOSTRA, non del corriere, e `viscotta.spedizioni.corriere` esiste
da sempre con il valore 'dhl'. Finché c'era un corriere solo, il router
parlava direttamente con `app/dhl.py` e ne conosceva le forme: leggeva
`risposta["documents"][0]["content"]`, `shipmentTrackingNumber`,
`dispatchConfirmationNumbers[0]`. Quelle tre righe sono il motivo per cui
aggiungere BRT sembrava un lavoro grosso: non lo è il dominio, lo è il fatto
che il vocabolario di un fornitore è sparso nel router.

Qui stanno i tipi neutri e il contratto. Gli adapter traducono; il router non
sa più come si chiamano i campi di nessuno.

Cosa NON è ancora qui, di proposito: il concetto di "servizio" (standard /
entro mezzogiorno). Oggi il router ragiona ancora su `product_code` DHL — è
una colonna del DB, alimenta la regola del titolare sulla tassativa e ha i
suoi test. Astrarlo è il passo successivo, non questo: un refactor che cambia
due cose insieme non si sa più quale delle due ha rotto.
"""
from dataclasses import dataclass, field


class CorriereError(Exception):
    """Errore di un corriere, già tradotto: `status_code` è quello HTTP del
    fornitore (None se l'errore è di configurazione, es. credenziali
    assenti), `payload` il corpo grezzo per chi deve diagnosticare.

    Il router mappa su 502 gli errori con status_code e su 500 quelli senza:
    è la distinzione fra "il corriere ha risposto male" e "non siamo
    riusciti a chiamarlo", che sono due problemi di persone diverse."""

    def __init__(self, messaggio: str, status_code: int | None = None, payload=None):
        super().__init__(messaggio)
        self.status_code = status_code
        self.payload = payload


@dataclass(frozen=True)
class Destinazione:
    """Dove va la merce, come lo vuole un corriere: già ripulito dal nostro
    lato (via senza CAP, paese in ISO2, insegna risolta)."""
    nome: str
    indirizzo: str
    cap: str
    citta: str
    provincia: str
    paese: str
    email: str = ""
    telefono: str = ""
    # Persona di riferimento quando `nome` è l'insegna del negozio e non la
    # ragione sociale — vedi sql/destinatario_insegna.sql.
    contatto: str | None = None


@dataclass(frozen=True)
class Emissione:
    """Esito della creazione reale della spedizione presso il corriere."""
    tracking_number: str
    etichetta_pdf: bytes
    tracking_url: str
    # BRT numera per COLLO (parcelID a 18 caratteri) e non per spedizione:
    # qui ci staranno i numeri dei singoli colli quando serviranno. Con DHL
    # resta vuoto, e il tracking_number è l'unico numero che esiste.
    numeri_colli: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Evento:
    data: str
    descrizione: str


@dataclass(frozen=True)
class Tracciamento:
    stato: str
    data_evento: str | None
    consegna_stimata: str | None
    peso_rilevato_kg: float | None
    pezzi_rilevati: int | None
    eventi: list[Evento]


class Corriere:
    """Contratto che ogni corriere deve rispettare. Non è un Protocol
    `typing` perché gli adapter hanno bisogno di stato (credenziali, base
    URL) e di un posto dove mettere i commenti sulle differenze."""

    nome: str

    # True se il corriere non assegna un identificativo proprio al momento
    # della creazione e va ritrovato con un riferimento NOSTRO. DHL dà
    # l'AWB e non ne ha bisogno; BRT sì, ed è l'unica chiave con cui la
    # spedizione si cancella. Chi lo dichiara qui ottiene che il
    # riferimento venga allocato e salvato PRIMA della creazione.
    richiede_riferimento: bool = False

    def quota(self, dest: Destinazione, pesi_kg: list[float], data_iso: str) -> dict:
        """Prezzi e servizi disponibili per quella destinazione e quel peso,
        senza creare niente. Ritorna ancora il payload grezzo del fornitore:
        vedi la nota in testa al modulo sul perché il "servizio" non è
        ancora astratto."""
        raise NotImplementedError

    def crea(
        self, *, order_number: str, product_code: str, dest: Destinazione,
        pesi_kg: list[float], data_iso: str, contrassegno_eur: float | None,
        riferimenti_colli: list[list[str]] | None,
        riferimento_numerico: int | None = None,
        note_consegna: str = "",
    ) -> Emissione:
        """EFFETTO REALE: crea la spedizione e restituisce numero ed
        etichetta.

        `note_consegna` sono le istruzioni per chi consegna ("Portineria",
        "citofono interno 3", "chiuso il lunedì"). Nascono con Shopify, che
        ha un secondo rigo di indirizzo: gli indirizzi del Portal stanno su
        una riga sola e questo dato non c'era. Perderlo è la stessa classe
        di errore dell'indirizzo sbagliato — il pacco arriva e torna
        indietro.

        `riferimento_numerico` è un numero NOSTRO, allocato e salvato prima
        della chiamata. DHL non lo usa (lì la spedizione si ritrova con
        l'AWB che DHL stessa assegna); per BRT è l'unica chiave con cui la
        spedizione si ritrova e si CANCELLA, e senza di quella una
        spedizione creata non sarebbe più annullabile."""
        raise NotImplementedError

    def cancella(self, *, riferimento_numerico: int, order_number: str) -> None:
        """EFFETTO REALE: annulla presso il corriere una spedizione già
        creata.

        Non tutti i corrieri possono: con DHL l'emissione dell'AWB è già
        irreversibile e questo metodo alza. Con BRT si può, ma solo finché
        la merce non è stata affidata all'autista — dopo, la filiale ha già
        confermato la sera con il borderò. Il confine lo conosce la nostra
        macchina a stati (`confermata` sì, `ritirata` no), non l'adapter."""
        raise CorriereError(f"Il corriere {self.nome} non permette l'annullamento di una spedizione")

    def pickup(self, spedizioni: list[dict], data_iso: str) -> str | None:
        """EFFETTO REALE: prenota il ritiro per una o più spedizioni già
        create e ritorna il riferimento del ritiro (None per i corrieri che
        passano su giro fisso e non espongono una prenotazione — da BRT ci
        aspettiamo esattamente questo)."""
        raise NotImplementedError

    def identificativo_tracking(self, spedizione: dict) -> str | None:
        """Con quale numero si interroga il tracciamento di QUESTA
        spedizione. Non è sempre `shipment_tracking_number`: DHL traccia
        l'AWB, ma BRT numera il collo e vuole il parcelID a 18 cifre,
        mentre `shipment_tracking_number` per BRT contiene il
        trackingByParcelID a 15 — un altro codice. Lo decide l'adapter,
        così il router non deve sapere come si chiamano i numeri di
        nessuno."""
        return spedizione.get("shipment_tracking_number")

    def traccia(self, tracking_number: str) -> Tracciamento:
        """Sola lettura: eventi, consegna stimata e peso rilevato."""
        raise NotImplementedError
