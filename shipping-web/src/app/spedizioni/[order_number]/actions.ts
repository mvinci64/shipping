"use server";

import { revalidatePath } from "next/cache";
import { shippingClient } from "@/lib/shipping-client";

export type StatoAzione = { errore: string | null };

function messaggioErrore(error: unknown): string {
  if (error && typeof error === "object" && "detail" in error) {
    const detail = (error as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((d) => (d as { msg?: string }).msg).filter(Boolean).join("; ");
    if (detail && typeof detail === "object") return JSON.stringify(detail);
  }
  return "Errore sconosciuto";
}

// Nessun effetto reale: solo quotazione e salvataggio in stato 'bozza' —
// vedi shipping-api/app/routers/spedizioni.py.
//
// Il corriere arriva dal form e si sceglie spedizione per spedizione
// (decisione del titolare, 10/12/2026): non c'è una regola automatica per
// destinazione, e per ora non potrebbe esserci perché di BRT non abbiamo
// né tariffa né transiti misurati. Se il campo manca si resta su DHL, che
// è il default anche lato API.
export async function creaBozzaAction(
  orderNumber: string, _prev: StatoAzione, formData: FormData,
): Promise<StatoAzione> {
  const scelto = formData.get("corriere");
  const corriere = typeof scelto === "string" && scelto ? scelto : "dhl";
  const { error } = await shippingClient.POST("/spedizioni", {
    params: { query: { order_number: orderNumber, corriere } },
  });
  if (error) return { errore: messaggioErrore(error) };
  revalidatePath(`/spedizioni/${orderNumber}`);
  return { errore: null };
}

// Come creaBozzaAction, ma CONSOLIDA più ordini dello stesso cliente in
// un'unica spedizione DHL (una etichetta, un ritiro, un costo) — vedi
// sql/spedizioni_consolidate.sql. Gli ordini da unire arrivano dalle
// checkbox del form; i controlli (stesso cliente, stessa data, nessuna
// spedizione già aperta) sono lato shipping-api, che risponde 409/422.
// Nessun effetto reale: solo /rates.
export async function creaBozzaConsolidataAction(
  orderNumber: string, _prev: StatoAzione, formData: FormData,
): Promise<StatoAzione> {
  const aggregati = formData.getAll("ordine_aggregato").filter((v): v is string => typeof v === "string");
  if (aggregati.length === 0) {
    return { errore: "Seleziona almeno un ordine da unire, o usa «Crea bozza» per il solo ordine corrente." };
  }
  // ordini_aggregati va nel BODY, non in query: shipping-api lo dichiara
  // come campo del corpo (lista, quindi FastAPI non lo tratta come query
  // param) e il corpo è opzionale — passarlo in query non darebbe errore,
  // creerebbe silenziosamente una bozza NON consolidata.
  const { error } = await shippingClient.POST("/spedizioni", {
    params: { query: { order_number: orderNumber } },
    body: { ordini_aggregati: aggregati, colli_dichiarati: null },
  });
  if (error) return { errore: messaggioErrore(error) };
  revalidatePath(`/spedizioni/${orderNumber}`);
  return { errore: null };
}

// Nessun effetto reale: cancella una BOZZA, cioè una spedizione che su
// DHL non è mai stata creata (nessuna etichetta, nessun costo). Serve
// quando la bozza è diventata obsoleta: se la cartonizzazione cambia
// dopo averla creata, la conferma viene rifiutata con 409 e l'unica via
// è buttarla e rifarla — caso reale PALLOTTI ADRIANO 03/11/2026, bozza
// del 06/09 da 4,4 kg contro 10,27 kg reali.
export async function annullaBozzaAction(
  spedizioneId: string, orderNumber: string, _prev: StatoAzione, _formData: FormData,
): Promise<StatoAzione> {
  const { error } = await shippingClient.DELETE("/spedizioni/{spedizione_id}", {
    params: { path: { spedizione_id: spedizioneId } },
  });
  if (error) return { errore: messaggioErrore(error) };
  revalidatePath(`/spedizioni/${orderNumber}`);
  return { errore: null };
}

// EFFETTO REALE: crea la spedizione DHL vera con relativo costo. Il gate
// sui colli confermati è lato shipping-api (409 se mancano) — qui si
// propaga solo l'errore.
export async function confermaSpedizioneAction(
  spedizioneId: string, orderNumber: string, _prev: StatoAzione, _formData: FormData,
): Promise<StatoAzione> {
  const { error } = await shippingClient.POST("/spedizioni/{spedizione_id}/conferma", {
    params: { path: { spedizione_id: spedizioneId } },
  });
  if (error) return { errore: messaggioErrore(error) };
  revalidatePath(`/spedizioni/${orderNumber}`);
  return { errore: null };
}

// Nessun effetto reale sul corriere: conferma solo che il collo è stato
// fisicamente chiuso in reparto (viscotta.colli_confermati). Idempotente
// lato backend — confermare due volte lo stesso collo non è un errore.
export async function confermaColloAction(
  orderNumber: string, indiceCollo: number, _prev: StatoAzione, _formData: FormData,
): Promise<StatoAzione> {
  const codice = `${orderNumber}-${String(indiceCollo).padStart(2, "0")}`;
  const { error } = await shippingClient.POST("/cartonizzazioni/colli/conferma", {
    body: { codice },
  });
  if (error) return { errore: messaggioErrore(error) };
  revalidatePath(`/spedizioni/${orderNumber}`);
  return { errore: null };
}

// EFFETTO REALE: prenota il ritiro DHL vero.
export async function richiediPickupAction(
  spedizioneId: string, orderNumber: string, _prev: StatoAzione, formData: FormData,
): Promise<StatoAzione> {
  const dataPickup = formData.get("data_pickup");
  const { error } = await shippingClient.POST("/spedizioni/{spedizione_id}/pickup", {
    params: {
      path: { spedizione_id: spedizioneId },
      query: { data_pickup: typeof dataPickup === "string" && dataPickup ? dataPickup : undefined },
    },
  });
  if (error) return { errore: messaggioErrore(error) };
  revalidatePath(`/spedizioni/${orderNumber}`);
  return { errore: null };
}

// Nessun effetto reale sul corriere, perché non c'è nessun corriere: il
// cliente passa a ritirare la merce in sede e l'ordine va comunque
// chiuso, altrimenti resta per sempre "non iniziato" nell'elenco (vedi
// sql/spedizioni_ritiro_a_mano.sql). La riga nasce già 'ritirata'.
// La checkbox serve quando la merce è già stata caricata senza che
// nessuno abbia scansionato i colli: il backend rifiuta con 409 se non
// glielo si dice esplicitamente.
export async function registraRitiroAManoAction(
  orderNumber: string, _prev: StatoAzione, formData: FormData,
): Promise<StatoAzione> {
  const forza = formData.get("colli_non_confermati_ok") === "on";
  const { error } = await shippingClient.POST("/spedizioni/ritiro-a-mano/{order_number}", {
    params: { path: { order_number: orderNumber }, query: { colli_non_confermati_ok: forza } },
  });
  if (error) return { errore: messaggioErrore(error) };
  revalidatePath(`/spedizioni/${orderNumber}`);
  return { errore: null };
}
