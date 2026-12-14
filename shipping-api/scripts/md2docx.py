"""Markdown → Word, per i documenti che finiscono in mail e riunioni.

Sta nel repo e non nello scratchpad perché è già sparito due volte
insieme alla cartella temporanea, portandosi dietro anche la
documentazione BRT estratta. Gli strumenti che si riusano vivono qui.

Uso:  python scripts/md2docx.py <nome-senza-estensione>
      (legge tmp_out/<nome>.md e scrive tmp_out/<nome>.docx)

Supporta quello che usiamo davvero: titoli, grassetto, elenchi, tabelle,
righe di codice. Taglia via la sezione "### Nota interna", che serve a noi
e non al destinatario.
"""
import re
import sys
from pathlib import Path

from docx import Document
from docx.shared import Pt

BASE = Path(__file__).resolve().parent.parent / "tmp_out"


def _grassetto(paragrafo, testo: str) -> None:
    """**grassetto** e `codice` dentro una riga."""
    for pezzo in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", testo):
        if not pezzo:
            continue
        run = paragrafo.add_run(pezzo.strip("*`"))
        if pezzo.startswith("**"):
            run.bold = True
        elif pezzo.startswith("`"):
            run.font.name = "Consolas"
            run.font.size = Pt(9)


def converti(nome: str) -> Path:
    sorgente = BASE / f"{nome}.md"
    testo = sorgente.read_text().split("### Nota interna")[0].rstrip().rstrip("-").rstrip()
    doc = Document()
    righe = testo.splitlines()
    i = 0
    while i < len(righe):
        riga = righe[i].rstrip()
        if riga.startswith("|") and i + 1 < len(righe) and set(righe[i + 1]) <= set("|-: "):
            intestazione = [c.strip() for c in riga.strip("|").split("|")]
            i += 2
            corpo = []
            while i < len(righe) and righe[i].startswith("|"):
                corpo.append([c.strip() for c in righe[i].strip("|").split("|")])
                i += 1
            tabella = doc.add_table(rows=1, cols=len(intestazione))
            tabella.style = "Light Grid Accent 1"
            for cella, valore in zip(tabella.rows[0].cells, intestazione):
                _grassetto(cella.paragraphs[0], valore)
            for r in corpo:
                for cella, valore in zip(tabella.add_row().cells, r):
                    _grassetto(cella.paragraphs[0], valore)
            doc.add_paragraph()
            continue
        if riga.startswith("#"):
            livello = len(riga) - len(riga.lstrip("#"))
            doc.add_heading(riga.lstrip("# ").strip(), level=min(livello, 4))
        elif riga.startswith(("- ", "* ")):
            _grassetto(doc.add_paragraph(style="List Bullet"), riga[2:])
        elif re.match(r"^\d+\. ", riga):
            _grassetto(doc.add_paragraph(style="List Number"), re.sub(r"^\d+\. ", "", riga))
        elif riga.startswith(">"):
            _grassetto(doc.add_paragraph(style="Intense Quote"), riga.lstrip("> "))
        elif riga.strip() in ("---", "```"):
            pass
        elif riga.strip():
            _grassetto(doc.add_paragraph(), riga)
        i += 1
    destinazione = BASE / f"{nome}.docx"
    doc.save(destinazione)
    return destinazione


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("uso: python scripts/md2docx.py <nome-senza-estensione>")
    print("scritto:", converti(sys.argv[1]))
