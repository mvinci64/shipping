"""Adapter DHL: traduce fra l'interfaccia comune e `app/dhl.py`.

`app/dhl.py` non si tocca — è il modulo che parla MyDHL API, ha i suoi test
e le sue cicatrici (il servizio contrassegno KB, il metodo di incasso
ripetuto tre volte, i riferimenti per collo). Qui c'è solo traduzione: le
chiamate restano risolte per attributo su `dhl.*`, così i test che le
sostituiscono con monkeypatch continuano a funzionare e a dire la verità.
"""
import base64

from app import dhl
from app.corrieri.base import Corriere, CorriereError, Destinazione, Emissione, Evento, Tracciamento


def _tradotto(exc: Exception) -> CorriereError:
    """DHLAPIError porta lo status HTTP, DHLConfigError no: la differenza
    serve al router per scegliere fra 502 e 500, e a `tracking_spedizioni`
    per distinguere un 404 "No data found" da un guasto."""
    if isinstance(exc, dhl.DHLAPIError):
        return CorriereError(str(exc), status_code=exc.status_code, payload=exc.payload)
    return CorriereError(str(exc))


class CorriereDHL(Corriere):
    nome = "dhl"

    def quota(self, dest: Destinazione, pesi_kg: list[float], data_iso: str) -> dict:
        try:
            return dhl.valida_spedizione(
                destinatario_cap=dest.cap,
                destinatario_citta=dest.citta,
                destinatario_provincia=dest.provincia,
                destinatario_paese=dest.paese,
                pesi_scatoloni_kg=pesi_kg,
                data_spedizione_iso=data_iso,
            )
        except (dhl.DHLConfigError, dhl.DHLAPIError) as exc:
            raise _tradotto(exc) from exc

    def crea(
        self, *, order_number: str, product_code: str, dest: Destinazione,
        pesi_kg: list[float], data_iso: str, contrassegno_eur: float | None,
        riferimenti_colli: list[list[str]] | None,
        # DHL non ha bisogno di un riferimento nostro: l'AWB che assegna
        # lei è già la chiave. Accettato e ignorato perché la firma è
        # comune — vedi Corriere.crea.
        riferimento_numerico: int | None = None,
        # Non ancora mandato a DHL: il campo esiste in MyDHL API
        # (deliveryInstructions) ma non l'abbiamo mai usato e non ha test.
        # Accettato qui perché la firma è comune; da collegare quando
        # servirà anche su DHL.
        note_consegna: str = "",
    ) -> Emissione:
        try:
            risposta = dhl.crea_spedizione(
                order_number=order_number,
                product_code=product_code,
                destinatario_nome=dest.nome,
                destinatario_contatto=dest.contatto,
                destinatario_email=dest.email,
                destinatario_telefono=dest.telefono,
                destinatario_indirizzo=dest.indirizzo,
                destinatario_cap=dest.cap,
                destinatario_citta=dest.citta,
                destinatario_provincia=dest.provincia,
                destinatario_paese=dest.paese,
                pesi_scatoloni_kg=pesi_kg,
                data_spedizione_iso=data_iso,
                contrassegno_eur=contrassegno_eur,
                riferimenti_colli=riferimenti_colli,
            )
        except (dhl.DHLConfigError, dhl.DHLAPIError) as exc:
            raise _tradotto(exc) from exc

        tracking_number = risposta["shipmentTrackingNumber"]
        return Emissione(
            tracking_number=tracking_number,
            etichetta_pdf=base64.b64decode(risposta["documents"][0]["content"]),
            # NON risposta["trackingUrl"]: quello è l'URL dell'API
            # (express.api.dhl.com/...), non la pagina pubblica di
            # tracciabilità che si apre nel browser.
            tracking_url=(
                "https://www.dhl.com/it-it/home/tracciabilita.html"
                f"?tracking-id={tracking_number}&submit=1"
            ),
        )

    def pickup(self, spedizioni: list[dict], data_iso: str) -> str | None:
        """Una spedizione sola o più insieme: MyDHL API ha due chiamate
        diverse e la differenza non interessa a chi prenota un ritiro."""
        try:
            if len(spedizioni) == 1:
                s = spedizioni[0]
                risposta = dhl.richiedi_pickup(
                    shipment_tracking_number=s["shipment_tracking_number"],
                    product_code=s["product_code"],
                    pesi_scatoloni_kg=s["pesi_scatoloni_kg"],
                    data_pickup_iso=data_iso,
                )
            else:
                risposta = dhl.richiedi_pickup_multiplo(
                    spedizioni=[
                        {
                            "shipment_tracking_number": s["shipment_tracking_number"],
                            "product_code": s["product_code"],
                            "pesi_scatoloni_kg": s["pesi_scatoloni_kg"],
                        }
                        for s in spedizioni
                    ],
                    data_pickup_iso=data_iso,
                )
        except (dhl.DHLConfigError, dhl.DHLAPIError) as exc:
            raise _tradotto(exc) from exc
        return risposta["dispatchConfirmationNumbers"][0]

    def traccia(self, tracking_number: str) -> Tracciamento:
        try:
            t = dhl.traccia_spedizione(tracking_number)
        except (dhl.DHLConfigError, dhl.DHLAPIError) as exc:
            raise _tradotto(exc) from exc
        return Tracciamento(
            stato=t["stato"],
            data_evento=t["data_evento"],
            consegna_stimata=t["consegna_stimata"],
            peso_rilevato_kg=t["peso_rilevato_kg"],
            pezzi_rilevati=t["pezzi_rilevati"],
            eventi=[Evento(data=e["data"], descrizione=e["descrizione"]) for e in t["eventi"]],
        )
