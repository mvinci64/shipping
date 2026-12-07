"""Etichette BRT sul foglio A4 adesivo da otto caselle.

L'API restituisce una pagina per collo, 105 × 74 mm. Il reparto però stampa
su fogli A4 prefustellati a otto caselle, da staccare e attaccare: 105 × 74
× (2 colonne × 4 righe) = 210 × 296 mm, cioè esattamente l'A4. I conti
tornano perché è lo stesso foglio che la GUI di BRT riempie usando
`offsetX`/`offsetY`.

Facendolo noi si guadagna una cosa che la GUI non dà: un foglio può portare
i colli di **più spedizioni della stessa giornata**, nell'ordine in cui
stanno sul bancone, invece di un foglio per spedizione con sei caselle
buttate.
"""
import io

from pypdf import PdfReader, PdfWriter, PageObject, Transformation
from pypdf.generic import RectangleObject

MM = 72 / 25.4
A4_LARGHEZZA, A4_ALTEZZA = 210 * MM, 297 * MM
COLONNE, RIGHE = 2, 4
CASELLA_LARGHEZZA, CASELLA_ALTEZZA = 105 * MM, 74 * MM
PER_FOGLIO = COLONNE * RIGHE


def foglio_a4(etichette_pdf: bytes, *, prima_casella: int = 0) -> bytes:
    """Le etichette (un PDF con una pagina per collo) impaginate su fogli
    A4 da otto caselle.

    `prima_casella` lascia vuote le prime N caselle: serve quando si
    riprende un foglio già parzialmente usato, che è il modo in cui il
    reparto consuma davvero gli adesivi. Si riempie per righe, da sinistra
    a destra e dall'alto in basso — l'ordine in cui una persona li stacca.
    """
    if not 0 <= prima_casella < PER_FOGLIO:
        raise ValueError(f"prima_casella dev'essere fra 0 e {PER_FOGLIO - 1}, non {prima_casella}")

    pagine = PdfReader(io.BytesIO(etichette_pdf)).pages
    posti = [None] * prima_casella + list(pagine)

    scrittore = PdfWriter()
    for inizio in range(0, len(posti), PER_FOGLIO):
        foglio = PageObject.create_blank_page(width=A4_LARGHEZZA, height=A4_ALTEZZA)
        for posizione, etichetta in enumerate(posti[inizio:inizio + PER_FOGLIO]):
            if etichetta is None:
                continue
            riga, colonna = divmod(posizione, COLONNE)
            x = colonna * CASELLA_LARGHEZZA
            y = A4_ALTEZZA - (riga + 1) * CASELLA_ALTEZZA
            # L'etichetta BRT misura 105 × 74, ma non si dà per scontato:
            # se un giorno cambiasse formato, meglio una scalata che una
            # etichetta che esce dalla casella.
            scala = min(
                CASELLA_LARGHEZZA / float(etichetta.mediabox.width),
                CASELLA_ALTEZZA / float(etichetta.mediabox.height),
            )
            etichetta.add_transformation(Transformation().scale(scala, scala).translate(x, y))
            etichetta.mediabox = RectangleObject((0, 0, A4_LARGHEZZA, A4_ALTEZZA))
            foglio.merge_page(etichetta)
        scrittore.add_page(foglio)

    uscita = io.BytesIO()
    scrittore.write(uscita)
    return uscita.getvalue()
