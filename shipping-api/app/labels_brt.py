"""Etichette BRT sul foglio A4 adesivo prefustellato.

**Le caselle NON sono 105 × 74 mm**, che è la misura della pagina PDF che
BRT restituisce. La fustellatura del foglio vero è più piccola e il foglio
ha margini. Misurato il 07/12/2026 sulla scansione di un foglio stampato
(`tmp_out/Scontrino_2026-12-07_172954.pdf`, foglio BRT edizione 10/2025):

- quattro righe, le linee di taglio a **12,15 · 80,31 · 148,42 · 216,41 ·
  284,40 mm** dal bordo alto → **passo 68,1 mm**, margini alto e basso ~12,2;
- due colonne, i loghi "brt" prestampati a **10,67** e **110,32 mm** →
  **passo 99,65 mm**.

Prima di questa misura il foglio veniva impaginato a 105 × 74 partendo
dall'angolo (0,0): ogni etichetta usciva **in alto a sinistra rispetto alla
sua casella**, sovrapposta al logo prestampato, e il reparto ha dovuto
stampare dalla GUI di BRT.

Il posizionamento si fa **allineando il riquadro stampato**, non accostando
le pagine: la pagina PDF (105 × 74) è più grande della casella, ma il
riquadro nero che contiene i dati è 95,2 × 65,3 mm e rientra di 4,83 · 4,32
mm dall'angolo della pagina. Quel rientro è la chiave: si sposta la pagina
finché il suo riquadro cade dentro la fustella.
"""
import io

from pypdf import PdfReader, PdfWriter, PageObject, Transformation
from pypdf.generic import RectangleObject

MM = 72 / 25.4
A4_LARGHEZZA, A4_ALTEZZA = 210 * MM, 297 * MM
COLONNE, RIGHE = 2, 4
PER_FOGLIO = COLONNE * RIGHE

# Geometria misurata del foglio prefustellato (mm).
LINEE_TAGLIO_MM = (12.15, 80.31, 148.42, 216.41)   # bordo alto di ogni riga
PASSO_COLONNA_MM = 99.65
LOGO_COLONNA_MM = (10.67, 110.32)                  # logo prestampato, bordo sinistro
LOGO_SOTTO_LINEA_MM = 2.1                          # quanto sta sotto la linea di taglio

# Dove sta il riquadro stampato dentro la pagina PDF che manda BRT.
RIQUADRO_RIENTRO_X_MM = 4.83
RIQUADRO_RIENTRO_Y_MM = 4.32

# Correzione fine, se la stampante ha un suo scarto sistematico: sono i due
# numeri da toccare dopo una prova di stampa, senza rimisurare il foglio.
CORREZIONE_X_MM = 0.0
CORREZIONE_Y_MM = 0.0


def origine_casella_mm(posizione: int) -> tuple[float, float]:
    """Angolo alto-sinistro a cui va messa la PAGINA dell'etichetta perché
    il suo riquadro finisca dentro la casella `posizione` (0-7, per righe).

    Si parte dal logo prestampato — l'unico riferimento stampato sul foglio
    di cui conosciamo l'equivalente sull'etichetta — e si sottrae il rientro
    del riquadro."""
    riga, colonna = divmod(posizione, COLONNE)
    x = LOGO_COLONNA_MM[colonna] - RIQUADRO_RIENTRO_X_MM + CORREZIONE_X_MM
    y = LINEE_TAGLIO_MM[riga] + LOGO_SOTTO_LINEA_MM - RIQUADRO_RIENTRO_Y_MM + CORREZIONE_Y_MM
    return x, y


def foglio_a4(etichette_pdf: bytes, *, prima_casella: int = 0) -> bytes:
    """Le etichette (un PDF con una pagina per collo) impaginate sul foglio
    adesivo da otto caselle.

    `prima_casella` lascia vuote le prime N caselle: serve per riprendere un
    foglio già parzialmente usato, che è il modo in cui il reparto consuma
    davvero gli adesivi.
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
            x_mm, y_mm = origine_casella_mm(posizione)
            # PDF conta la y dal basso; le misure del foglio sono dall'alto.
            x = x_mm * MM
            y = A4_ALTEZZA - (y_mm * MM) - float(etichetta.mediabox.height)
            etichetta.add_transformation(Transformation().translate(x, y))
            etichetta.mediabox = RectangleObject((0, 0, A4_LARGHEZZA, A4_ALTEZZA))
            foglio.merge_page(etichetta)
        scrittore.add_page(foglio)

    uscita = io.BytesIO()
    scrittore.write(uscita)
    return uscita.getvalue()
