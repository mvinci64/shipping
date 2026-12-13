"""Borderò BRT: la distinta della merce affidata all'autista.

Perché lo stampiamo noi. Le spedizioni create via API **non compaiono nella
GUI di BRT**, quindi da lì il borderò non si può produrre (scoperto il
07/12/2026, prima spedizione reale). E il borderò non è un modulo di
cortesia: secondo BRT è il documento che l'autista riporta in filiale la
sera, ed **è quello che fa partire la conferma** delle spedizioni. Senza, la
merce viaggia senza essere registrata.

Due copie: una resta all'autista, una torna a noi firmata. La copia firmata
è la nostra unica prova che la merce è stata consegnata al vettore, ed è
anche il momento del **punto di non ritorno**: da lì la spedizione non si
annulla più.

**Confermato da BRT il 07/12/2026**: il borderò lo dobbiamo fare noi, e
serve a due cose.

1. Dire all'ufficio partenze che sul nostro codice cliente ci sono
   spedizioni da confermare, **e quali**. Per questo porta il codice
   cliente in testa e l'elenco completo.
2. **Vale come documento di trasporto.** Se le forze dell'ordine fermano
   l'autista, il borderò riepilogativo sostituisce a tutti i fini di legge
   i singoli DDT. Non è un promemoria interno: è il documento che viaggia
   col camion.

Il contenuto minimo richiesto da BRT, per ogni spedizione: **destinatario,
colli, peso, numero di segnacollo**. Il **contrassegno** è gradito, per le
verifiche incrociate. Sono esattamente le colonne qui sotto — il che
significa che questo formato va bene, non che è stato approvato riga per
riga: se un giorno l'ufficio partenze chiede altro, si aggiunge qui.

Il segnacollo stampato è il **parcelID a 18 cifre**, quello del codice a
barre sull'etichetta: è il numero che l'autista confronta col pacco.
"""
import datetime
import io

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

MITTENTE = "FUTURO CF S.r.l. — VISCOTTA"
MITTENTE_INDIRIZZO = "C.da Cacarozzo snc, 96012 Avola (SR)"

# A4 VERTICALE, e il contenuto disegnato in verticale.
#
# Il 13/12/2026 ci abbiamo provato in orizzontale, prima con la pagina
# 297x210 e poi con la stessa pagina marcata /Rotate 90: in entrambi i
# casi la stampa usciva rimpicciolita o troncata. La stampante ha A4
# verticale e CUPS riscala per farci stare una pagina orizzontale; non
# c'e' un'opzione di orientamento da passarle. Combattere con la coda di
# stampa per un documento di una pagina non vale: si disegna in verticale
# e basta.
#
# Il problema che aveva spinto all'orizzontale era la localita' troncata.
# Risolto diversamente, e meglio: la localita' sta su una RIGA PROPRIA
# sotto il destinatario, indentata. Nessun troncamento, e l'autista legge
# il nome e il posto uno sotto l'altro invece che su una riga sola.
PAGINA = A4

COLONNE = (
    ("Segnacollo", 48 * mm),
    ("Destinatario", 78 * mm),
    ("Colli", 14 * mm),
    ("Kg", 16 * mm),
    ("Contrassegno", 24 * mm),
)


def _taglia_alla_colonna(c, testo: str, font: str, size: float, larghezza: float) -> str:
    """Testo accorciato finché sta nella colonna, con i puntini se tagliato.
    Si misura la LARGHEZZA, non i caratteri: tagliare a un numero fisso di
    lettere lascia sborda re i nomi larghi e accorcia inutilmente quelli
    stretti. Senza, "San Filippo del Mela-Olivarella (ME)" finiva sopra la
    colonna dei colli e non si leggeva nessuna delle due."""
    if c.stringWidth(testo, font, size) <= larghezza:
        return testo
    while testo and c.stringWidth(testo + "…", font, size) > larghezza:
        testo = testo[:-1]
    return testo + "…"


def _riga(c, x, y, valori, grassetto=False):
    font = "Helvetica-Bold" if grassetto else "Helvetica"
    c.setFont(font, 8)
    for (_, larghezza), valore in zip(COLONNE, valori):
        c.drawString(x + 1 * mm, y,
                     _taglia_alla_colonna(c, str(valore), font, 8, larghezza - 2 * mm))
        x += larghezza


def _copia(c, spedizioni, data, codice_cliente, titolo_copia):
    larghezza, altezza = PAGINA
    margine = 15 * mm
    y = altezza - margine

    c.setFont("Helvetica-Bold", 14)
    c.drawString(margine, y, "BORDERÒ DI CONSEGNA AL VETTORE — BRT")
    c.setFont("Helvetica-Bold", 9)
    c.drawRightString(larghezza - margine, y, titolo_copia)
    y -= 7 * mm

    c.setFont("Helvetica", 9)
    for testo in (
        f"Mittente: {MITTENTE} — {MITTENTE_INDIRIZZO}",
        f"Codice cliente BRT: {codice_cliente}        Data: {data.strftime('%d/%m/%Y')}",
    ):
        c.drawString(margine, y, testo)
        y -= 5 * mm

    y -= 2 * mm
    c.line(margine, y, larghezza - margine, y)
    y -= 5 * mm
    _riga(c, margine, y, [nome for nome, _ in COLONNE], grassetto=True)
    y -= 2 * mm
    c.line(margine, y, larghezza - margine, y)
    y -= 5 * mm

    totale_colli = totale_kg = totale_cod = 0
    for s in spedizioni:
        colli = len(s["pesi_scatoloni_kg"])
        kg = sum(float(p) for p in s["pesi_scatoloni_kg"])
        cod = s.get("contrassegno_eur") or 0
        totale_colli += colli
        totale_kg += kg
        totale_cod += float(cod)
        _riga(c, margine, y, [
            s.get("shipment_tracking_number") or "—",
            s.get("destinatario") or s["order_number"],
            colli,
            f"{kg:.1f}",
            f"{float(cod):.2f} €" if cod else "—",
        ])
        y -= 4.2 * mm
        localita = s.get("localita") or ""
        if localita:
            c.setFont("Helvetica-Oblique", 8)
            c.drawString(margine + COLONNE[0][1] + 1 * mm, y, localita)
            y -= 5 * mm
        else:
            y -= 0.8 * mm
        if y < 70 * mm:        # lo spazio per firme e totali non si invade
            break

    y -= 1 * mm
    c.line(margine, y, larghezza - margine, y)
    y -= 5 * mm
    _riga(c, margine, y, [
        f"TOTALE  {len(spedizioni)} spedizioni", "",
        totale_colli, f"{totale_kg:.1f}",
        f"{totale_cod:.2f} €" if totale_cod else "—",
    ], grassetto=True)

    y = 46 * mm
    c.setFont("Helvetica", 8)
    c.drawString(margine, y, "La merce sopra elencata è stata consegnata al vettore nella data indicata.")
    y -= 14 * mm
    meta = larghezza / 2
    for x0, etichetta in ((margine, "Il mittente"), (meta, "L'autista (firma e timbro)")):
        c.line(x0, y, x0 + 75 * mm, y)
        c.drawString(x0, y - 4 * mm, etichetta)

    c.setFont("Helvetica-Oblique", 7)
    c.drawString(margine, 15 * mm,
                 "Documento generato dal sistema spedizioni VISCOTTA. "
                 "Le spedizioni sono state create tramite BRT REST API.")


def bordero(spedizioni: list[dict], *, data: datetime.date, codice_cliente: str) -> bytes:
    """Due pagine identiche: copia vettore e copia mittente.

    A4 verticale, contenuto verticale: vedi la nota su PAGINA per perché
    l'orizzontale è stato abbandonato."""
    if not spedizioni:
        raise ValueError("Nessuna spedizione da mettere in borderò")
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=PAGINA)
    for titolo in ("COPIA PER IL VETTORE", "COPIA PER IL MITTENTE — da restituire firmata"):
        _copia(c, spedizioni, data, codice_cliente, titolo)
        c.showPage()
    c.save()

    return buffer.getvalue()
