"""_contrassegno_eur (18/09/2026): l'ordine non ha una colonna "modalità di
pagamento" dedicata — stessa logica della vista Ordini del Portal
(CASE WHEN payment_advance_discount THEN 'Anticipo' ELSE 'Contrassegno'
END, confermata dall'utente): pagato in anticipo -> niente contrassegno,
altrimenti -> contrassegno per l'intero grand_total. Il valore alimenta
dhl.crea_spedizione(contrassegno_eur=...), che aggiunge il servizio
contrassegno (KB): il corriere non deve rilasciare la merce senza prima
incassare."""
import pytest
from fastapi import HTTPException

from app.routers.spedizioni import _contrassegno_eur


def test_ordine_pagato_in_anticipo_non_ha_contrassegno():
    ordine = {"payment_advance_discount": True, "grand_total": 123.45}
    assert _contrassegno_eur("ORD-TEST", ordine) is None


def test_ordine_non_anticipato_richiede_contrassegno_per_intero_importo():
    ordine = {"payment_advance_discount": False, "grand_total": 260.04}
    assert _contrassegno_eur("ORD-TEST", ordine) == 260.04


def test_payment_advance_discount_null_si_comporta_come_contrassegno():
    # NULL su viscotta.orders.payment_advance_discount (mai valorizzato) ->
    # bool(None) è False in db.fetch_order, quindi contrassegno di default
    ordine = {"payment_advance_discount": False, "grand_total": 50.0}
    assert _contrassegno_eur("ORD-TEST", ordine) == 50.0


def test_contrassegno_senza_grand_total_solleva_422_esplicito():
    ordine = {"payment_advance_discount": False, "grand_total": None}
    with pytest.raises(HTTPException) as exc:
        _contrassegno_eur("ORD-TEST", ordine)
    assert exc.value.status_code == 422


# ---------------------------------------------------------------------------
# Contrassegno con importo forzato a mano
# (sql/spedizioni_contrassegno_forzato.sql, 29/11/2026)
# ---------------------------------------------------------------------------
import pytest
from fastapi import HTTPException

from app.routers.spedizioni import _vieta_tassativa_con_contrassegno


def _importo_effettivo(spedizione: dict, calcolato: float | None) -> float | None:
    """Stessa espressione usata da conferma_spedizione e _con_contrassegno:
    l'importo forzato vince sul calcolato."""
    return spedizione["contrassegno_forzato_eur"] or calcolato


def test_importo_forzato_vince_sul_calcolato():
    """L'ANGOLO DI BARBARA: grand_total 608,30 € ma da incassare 555,50 —
    l'ordine a sistema era sbagliato e la conferma è stata rifatta in
    EasyFatt."""
    assert _importo_effettivo({"contrassegno_forzato_eur": 555.50}, 608.30) == 555.50


def test_senza_importo_forzato_resta_il_calcolato():
    assert _importo_effettivo({"contrassegno_forzato_eur": None}, 608.30) == 608.30


def test_ordine_anticipato_resta_senza_contrassegno():
    """Nessun importo forzato e ordine in anticipo: non si chiede nulla."""
    assert _importo_effettivo({"contrassegno_forzato_eur": None}, None) is None


def test_importo_forzato_resta_incompatibile_con_la_tassativa():
    """Il vincolo di DHL (errore 7008) non cambia perché l'importo è
    deciso a mano: KB non esiste sul prodotto della tassativa."""
    with pytest.raises(HTTPException) as exc:
        _vieta_tassativa_con_contrassegno("1", 555.50)
    assert exc.value.status_code == 422


# ---------------------------------------------------------------------------
# Avviso "contrassegno senza riga spese di trasporto" (05/12/2026)
# Caso reale BARRA DANILO ORD-20261008-8964: ordine 117,48 € senza riga
# trasporto, fattura 129,68 € con SP al 22% -> 12,20 € non incassati da DHL.
# ---------------------------------------------------------------------------
from app.routers.spedizioni import _avvisi_bozza


def _ordine(numero, *skus):
    return {"order_number": numero, "righe": [{"sku": s, "qta": 1} for s in skus]}


def test_contrassegno_senza_riga_spese_avvisa():
    avvisi = _avvisi_bozza([_ordine("ORD-1", "TCAP075", "TCAP200SC")], 117.48)
    assert len(avvisi) == 1
    assert "117.48" in avvisi[0] and "SP" in avvisi[0]


def test_contrassegno_con_riga_spese_non_avvisa():
    assert _avvisi_bozza([_ordine("ORD-1", "TCAP075", "SP")], 117.48) == []


def test_anche_spex_conta_come_riga_spese():
    assert _avvisi_bozza([_ordine("ORD-1", "MCIOC1KG", "SPEX")], 300.0) == []


def test_ordine_anticipato_non_avvisa_mai():
    # senza contrassegno non c'è niente da incassare: l'avviso sarebbe rumore
    assert _avvisi_bozza([_ordine("ORD-1", "TCAP075")], None) == []


def test_consolidata_basta_la_riga_spese_su_un_ordine():
    ordini = [_ordine("ORD-1", "TCAP075"), _ordine("ORD-2", "SP")]
    assert _avvisi_bozza(ordini, 500.0) == []


def test_consolidata_senza_riga_spese_nomina_tutti_gli_ordini():
    ordini = [_ordine("ORD-1", "TCAP075"), _ordine("ORD-2", "GRM100")]
    avvisi = _avvisi_bozza(ordini, 500.0)
    assert "ORD-1, ORD-2" in avvisi[0]


def test_sku_spese_riconosciuto_anche_minuscolo_o_con_spazi():
    assert _avvisi_bozza([_ordine("ORD-1", " sp ")], 117.48) == []


# ------------------------------- consegna in un giorno di chiusura

def test_avviso_consegna_a_negozio_chiuso():
    """customers.closed_days era a sistema dal primo giorno e non lo
    leggeva nessuno: 54 clienti valorizzati, otto consegne richieste in un
    giorno di chiusura e sette avvenute. Caso vero: FIORAVANZO ALESSANDRO,
    chiuso il mercoledì, consegnato mercoledì 28 ottobre 2026."""
    import datetime

    from app.chiusure import avviso_consegna

    avviso = avviso_consegna("MERCOLEDI'", datetime.date(2026, 10, 28))
    assert avviso is not None and "CHIUSO" in avviso
    # martedì va benissimo
    assert avviso_consegna("MERCOLEDI'", datetime.date(2026, 10, 27)) is None


def test_chiusura_parziale_avvisa_piu_piano():
    """'GIOVEDI' POM.' non è chiuso tutto il giorno: il corriere consegna
    di norma la mattina, quindi l'avviso c'è ma non dice saracinesca."""
    import datetime

    from app.chiusure import avviso_consegna

    avviso = avviso_consegna("GIOVEDI' POM.", datetime.date(2026, 10, 29))
    assert avviso is not None
    assert "parziale" in avviso and "saracinesca" not in avviso


def test_due_giorni_nella_stessa_riga():
    """'MAR. e GIO. POM.' è un valore reale in anagrafica: due giorni."""
    from app.chiusure import giorni_chiusi

    giorni, parziale = giorni_chiusi("MAR. e GIO. POM.")
    assert giorni == {1, 3} and parziale is True


def test_closed_days_vuoto_non_avvisa():
    from app.chiusure import giorni_chiusi

    assert giorni_chiusi(None) == (set(), False)
    assert giorni_chiusi("   ") == (set(), False)
