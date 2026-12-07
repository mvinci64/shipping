"""Registro dei corrieri: `per_nome('dhl')` restituisce l'adapter.

`viscotta.spedizioni.corriere` contiene il nome, quindi una spedizione sa da
sola con chi è stata fatta — e una spedizione vecchia continuerà a tracciarsi
col suo corriere anche quando il default sarà cambiato. È il motivo per cui
il registro prende il nome dalla riga e non da una costante.
"""
from app.corrieri.adapter_brt import CorriereBRT
from app.corrieri.adapter_dhl import CorriereDHL
from app.corrieri.base import (
    Corriere,
    CorriereError,
    Destinazione,
    Emissione,
    Evento,
    Tracciamento,
)

CORRIERE_DEFAULT = "dhl"

_REGISTRO: dict[str, Corriere] = {
    "dhl": CorriereDHL(),
    "brt": CorriereBRT(),
}


def per_nome(nome: str | None) -> Corriere:
    """Adapter per quel nome. Un nome sconosciuto è un errore di
    programmazione o un dato sporco sul DB: meglio fermarsi che spedire col
    corriere sbagliato."""
    chiave = (nome or CORRIERE_DEFAULT).strip().lower()
    try:
        return _REGISTRO[chiave]
    except KeyError:
        raise ValueError(
            f"Corriere '{nome}' non riconosciuto: disponibili {sorted(_REGISTRO)}"
        ) from None


__all__ = [
    "CORRIERE_DEFAULT",
    "Corriere",
    "CorriereBRT",
    "CorriereDHL",
    "CorriereError",
    "Destinazione",
    "Emissione",
    "Evento",
    "Tracciamento",
    "per_nome",
]
