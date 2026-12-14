"""Bozza del catalogo delle prenotazioni, letta dalle schede degli agenti.

Le prenotazioni vere stanno in OneDrive, `VISCOTTA/Vendite Fatturazioni`,
una cartella per mese con dentro una sottocartella per agente (telotti,
dmlab, savini, ...). Dentro ci sono due famiglie di documenti:

- le schede Word di Telotti, che dichiarano una FINESTRA ("Consegna: FINE
  OTTOBRE 2026") e spesso il giorno di chiusura del negozio;
- le stampe PDF di ordini gia' a portale (Savini, dmlab), che hanno gia'
  una data precisa e un numero d'ordine.

Questo script legge quello che e' leggibile a macchina e scrive un CSV da
CORREGGERE A MANO: l'abbinamento scheda-anagrafica per parola chiave
sbaglia (DROGHERIA NEGROTTI pescata per "Alessandro"), quindi la colonna
cliente e' un suggerimento, non un dato.

Uso:  python scripts/cataloga_schede_agenti.py
      → tmp_out/catalogo_prenotazioni.csv
"""
import csv
import re
import subprocess
import sys
from pathlib import Path

BASE = Path.home() / ("Library/CloudStorage/OneDrive-viscotta.com/VISCOTTA/"
                      "Vendite Fatturazioni")
USCITA = Path(__file__).resolve().parent.parent / "tmp_out" / "catalogo_prenotazioni.csv"

MESI = ("gennaio febbraio marzo aprile maggio giugno luglio agosto "
        "settembre ottobre novembre dicembre").split()
FINESTRA = re.compile(
    r"(inizio|met[aà]'?|fine|pronta)\s*\.?\s*(" + "|".join(MESI) + r")?\s*(\d{4})?",
    re.IGNORECASE)
ORDINE = re.compile(r"\b(ORD-\d{8}-\d{4}|IMPORT-[A-Z0-9\-]+)\b")


def testo_di(percorso: Path) -> str:
    if percorso.suffix.lower() in (".doc", ".docx", ".rtf"):
        r = subprocess.run(["textutil", "-convert", "txt", "-stdout", str(percorso)],
                           capture_output=True, text=True)
        return r.stdout
    if percorso.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader
            return "\n".join((p.extract_text() or "") for p in PdfReader(percorso).pages[:2])
        except Exception:
            return ""
    return ""


def campo(testo: str, etichetta: str) -> str:
    m = re.search(rf"{etichetta}\s*:?\s*([^\n\r]*)", testo, re.IGNORECASE)
    return m.group(1).strip() if m else ""


righe = []
for cartella_mese in sorted(p for p in BASE.iterdir() if p.is_dir() and re.match(r"\d{4}-\d{2}", p.name)):
    for cartella_agente in sorted(p for p in cartella_mese.iterdir() if p.is_dir()):
        agente = cartella_agente.name
        if agente.lower() in ("proforma", "preventivi"):
            continue
        for documento in sorted(cartella_agente.iterdir()):
            if documento.is_dir() or documento.suffix.lower() not in (".doc", ".docx", ".pdf", ".rtf"):
                continue
            testo = testo_di(documento)
            if not testo.strip():
                continue
            consegna = campo(testo, "Consegna")
            m = FINESTRA.search(consegna)
            righe.append({
                "mese_cartella": cartella_mese.name,
                "agente": agente,
                "documento": documento.name,
                "consegna_dichiarata": consegna,
                "finestra_quando": (m.group(1).lower().rstrip("'") if m else ""),
                "finestra_mese": (m.group(2).lower() if m and m.group(2) else ""),
                "giorno_chiusura": campo(testo, "Giorno chiusura"),
                "orari": campo(testo, "Orari"),
                "ordine_a_portale": (ORDINE.search(testo).group(1) if ORDINE.search(testo) else ""),
                "cliente_DA_VERIFICARE": "",
            })

USCITA.parent.mkdir(exist_ok=True)
with USCITA.open("w", newline="") as f:
    scrittore = csv.DictWriter(f, fieldnames=list(righe[0]) if righe else [])
    scrittore.writeheader()
    scrittore.writerows(righe)

con_finestra = sum(1 for r in righe if r["finestra_quando"])
con_ordine = sum(1 for r in righe if r["ordine_a_portale"])
con_chiusura = sum(1 for r in righe if r["giorno_chiusura"])
print(f"documenti letti: {len(righe)}")
print(f"  con finestra di consegna: {con_finestra}")
print(f"  con giorno di chiusura:   {con_chiusura}")
print(f"  gia' legati a un ordine:  {con_ordine}")
print(f"scritto: {USCITA}")
