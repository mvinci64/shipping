"""Giorni di chiusura del negozio destinatario.

`viscotta.customers.closed_days` è testo libero, scritto a mano dagli
agenti: `"LUNEDI'"`, `"GIOVEDI' POM."`, `"mercoledì pomeriggio"`,
`"MAR. e GIO. POM."`, `"Sabato"`. Cinquantaquattro clienti su 239 ce
l'hanno — ed era lì dal primo giorno senza che nessuno lo interrogasse.

Non è la stessa cosa delle note in prosa che non si possono leggere: è un
campo strutturato che non serviva un parser per usare, serviva una query.
Misurato il 14/12/2026: **otto** consegne richieste in un giorno di
chiusura e **sette** realmente avvenute, fra cui FIORAVANZO ALESSANDRO
(chiuso il mercoledì, consegnato mercoledì 28 ottobre). Nessuna ha ancora
prodotto un tentativo a vuoto: è andata bene per cortesia del cliente, non
perché il sistema lo evitasse.

Qui si trasforma quel testo in giorni della settimana. Volutamente
generoso nel riconoscere e prudente nel concludere: un avviso in più non
costa niente, una consegna a saracinesca chiusa sì.
"""
import re
import unicodedata

_NOMI = {
    "lunedi": 0, "martedi": 1, "mercoledi": 2, "giovedi": 3,
    "venerdi": 4, "sabato": 5, "domenica": 6,
    # abbreviazioni viste nei dati reali ("MAR. e GIO. POM.")
    "lun": 0, "mar": 1, "mer": 2, "gio": 3, "ven": 4, "sab": 5, "dom": 6,
}
GIORNI = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica")


def _senza_accenti(testo: str) -> str:
    scomposto = unicodedata.normalize("NFD", testo or "")
    pulito = "".join(c for c in scomposto if unicodedata.category(c) != "Mn")
    return pulito.lower().replace("'", " ").replace("’", " ")


def giorni_chiusi(closed_days: str | None) -> tuple[set[int], bool]:
    """(giorni della settimana chiusi, chiusura parziale).

    `parziale` è vero quando il testo dice "pom."/"pomeriggio"/"mattina":
    il negozio quel giorno è aperto a metà, quindi la consegna può
    riuscire. Resta un avviso, ma più debole."""
    testo = _senza_accenti(closed_days)
    if not testo.strip():
        return set(), False
    # Parola INTERA (`\b...\b`), non solo prefisso: con il solo confine
    # iniziale `\bmar` cattura anche "marzo", e un cliente che scrive
    # "chiuso in marzo" risultava chiuso di martedì tutto l'anno. Le
    # abbreviazioni reali restano prese: "MAR." normalizzato finisce con un
    # punto, che per la regex e' gia' un confine di parola.
    trovati = {idx for parola, idx in _NOMI.items() if re.search(rf"\b{parola}\b", testo)}
    parziale = any(p in testo for p in ("pom", "mattin"))
    return trovati, parziale


def avviso_consegna(closed_days: str | None, giorno_consegna) -> str | None:
    """Avviso se la consegna cade in un giorno di chiusura. None se va bene."""
    chiusi, parziale = giorni_chiusi(closed_days)
    if giorno_consegna is None or giorno_consegna.weekday() not in chiusi:
        return None
    quando = GIORNI[giorno_consegna.weekday()]
    if parziale:
        return (
            f"Consegna prevista {quando} {giorno_consegna.strftime('%d/%m')}, e il destinatario "
            f"dichiara chiusura parziale ({closed_days.strip()}): il corriere consegna di norma "
            "la mattina, ma vale la pena avvisare il cliente."
        )
    return (
        f"Consegna prevista {quando} {giorno_consegna.strftime('%d/%m')}, giorno in cui il "
        f"destinatario è CHIUSO ({closed_days.strip()}): il corriere troverà la saracinesca "
        "abbassata. Spostare la data o avvisare il cliente prima di confermare."
    )
