from app.routers.spedizioni import _indirizzo_spedizione


def test_indirizzo_spedizione_formato_cap_in_coda():
    assert _indirizzo_spedizione("Via Patrioti Martiri 21, 18035") == "Via Patrioti Martiri 21"


def test_indirizzo_spedizione_toglie_nome_azienda_prima_della_via():
    # caso reale, IMPORT-DMLAB-20260629-01 (15/09/2026): 68 caratteri,
    # DHL rifiuta con 422 "expected maxLength: 45, actual: 68"
    indirizzo = "STELMOKA VIA VITTORIO EMANUELE II 11/13 20842 BESANA IN BRIANZA (MB)"
    risultato = _indirizzo_spedizione(indirizzo)
    assert risultato == "VIA VITTORIO EMANUELE II 11/13"
    assert len(risultato) <= 45


def test_indirizzo_spedizione_secondo_caso_reale():
    # IMPORT-DMLAB-20260716-01 (15/09/2026), stesso motivo
    indirizzo = "ENOTECA PIROVANO VIA DANTE ALIGHIERI 21 23884 CASTELLO DI BRIANZA (LC)"
    assert _indirizzo_spedizione(indirizzo) == "VIA DANTE ALIGHIERI 21"


def test_indirizzo_spedizione_senza_cap_tronca_comunque_a_45():
    indirizzo = "Nome Azienda Molto Lungo Via Something Extremely Long 12345678"
    risultato = _indirizzo_spedizione(indirizzo)
    assert len(risultato) <= 45


def test_indirizzo_spedizione_vuoto_non_solleva():
    assert _indirizzo_spedizione("") == ""
    assert _indirizzo_spedizione(None) == ""


# ---------------------------------------------------------------------------
# Destinazione: viene dall'anagrafica, non dal testo di shipping_address
# (euristica rimossa il 28/11/2026, vedi _destinazione)
# ---------------------------------------------------------------------------
from app.routers.spedizioni import _destinazione


def test_destinazione_usa_sempre_anagrafica_anche_se_indirizzo_dice_altro():
    """GLI AMICI DEL GALLI: shipping_address porta "21047 SARONNO (VA)" ma
    la merce va a TURATE (CO) 22078, come dice l'anagrafica — confermato
    dall'utente il 28/11/2026. Fino a quel giorno vinceva l'indirizzo."""
    destinatario = {
        "indirizzo": "GLI AMICI DEL GALLI VIA SAN GIUSEPPE 18 21047 SARONNO (VA)",
        "cap": "22078", "citta": "TURATE", "provincia": "CO",
    }
    assert _destinazione(destinatario) == ("22078", "TURATE", "CO")


def test_destinazione_cap_dal_testo_solo_se_la_colonna_e_vuota():
    """Il fallback sul parsing resta: serve ai clienti senza cap censito."""
    destinatario = {"indirizzo": "Via Rossi 1, 18035", "cap": None,
                    "citta": "Dolceacqua", "provincia": "IM"}
    assert _destinazione(destinatario) == ("18035", "Dolceacqua", "IM")


# ---------------------------------------------------------------------------
# Destinazione DICHIARATA (migration 016 del Portal, 07/12/2026)
# GLI AMICI DEL GALLI ci ha dato torto due volte: il 28/11 l'anagrafica
# (Turate), il 07/12 la realtà (Saronno) — con due consegne tentate a vuoto e
# 443,52 € di contrassegno in mezzo. Quando la destinazione è dichiarata,
# vince: non si guarda più né la sede né il testo libero.
# ---------------------------------------------------------------------------
from app.routers.spedizioni import _destinazione


def test_destinazione_dichiarata_vince_sulla_sede():
    dest = {
        "indirizzo": "VIA IV NOVEMBRE 21", "cap": "22078", "citta": "TURATE", "provincia": "CO",
        "shipping_cap": "21047", "shipping_city": "Saronno", "shipping_province": "VA",
    }
    assert _destinazione(dest) == ("21047", "Saronno", "VA")


def test_senza_destinazione_dichiarata_resta_l_anagrafica():
    dest = {
        "indirizzo": "VIA IV NOVEMBRE 21", "cap": "22078", "citta": "TURATE", "provincia": "CO",
        "shipping_cap": None, "shipping_city": None, "shipping_province": None,
    }
    assert _destinazione(dest) == ("22078", "TURATE", "CO")


def test_destinazione_dichiarata_a_meta_non_vale():
    """Solo il CAP, o solo la città, non è una destinazione: è un dato
    incompleto, e una consegna si fa con tutti e due. Meglio l'anagrafica
    completa che una dichiarazione a metà."""
    dest = {
        "indirizzo": "VIA IV NOVEMBRE 21", "cap": "22078", "citta": "TURATE", "provincia": "CO",
        "shipping_cap": "21047", "shipping_city": None, "shipping_province": "VA",
    }
    assert _destinazione(dest) == ("22078", "TURATE", "CO")


def test_lo_snapshot_e_quello_mandato_al_corriere_non_l_anagrafica():
    """Lo snapshot deve coincidere con l'ETICHETTA, non con la tabella: insegna
    gia' risolta, via ripulita dal CAP, paese in ISO2. Se congelassimo
    l'anagrafica grezza avremmo storicizzato la riga sbagliata - quella che il
    corriere non ha mai visto."""
    import dataclasses

    from app.routers.spedizioni import _destinazione_corriere

    dest = _destinazione_corriere({
        "nome": "GLI AMICI DEL GALLI S.R.L.", "insegna": None,
        "indirizzo": "VIA SAN GIUSEPPE 18 - 21047 SARONNO (VA)",
        "cap": "22078", "citta": "TURATE", "provincia": "CO", "paese": "Italia",
        "shipping_cap": "", "shipping_city": "", "shipping_province": "",
        "telefono": "", "email": "",
    })
    snapshot = dataclasses.asdict(dest)
    # i campi sono quelli di Destinazione, non le colonne di customers
    assert set(snapshot) == {"nome", "indirizzo", "cap", "citta", "provincia",
                             "paese", "email", "telefono", "contatto"}
    assert snapshot["paese"] == "IT"                       # ISO2, non "Italia"
    assert "21047" not in snapshot["indirizzo"]            # via ripulita
    # Senza destinazione dichiarata vince l'anagrafica: e' il valore con cui
    # la spedizione del 01/12/2026 e' davvero partita, ed e' quello che lo
    # snapshot deve conservare anche dopo che il 07/12 e' stata dichiarata
    # Saronno.
    assert (snapshot["cap"], snapshot["citta"]) == ("22078", "TURATE")


def test_lo_snapshot_segue_la_destinazione_dichiarata():
    """Quando `shipping_cap`/`shipping_city` ci sono, vincono - e lo snapshot
    congela QUELLE: dal 07/12/2026 la stessa spedizione partirebbe per Saronno,
    e la riga nuova deve dirlo mentre quella vecchia continua a dire Turate."""
    import dataclasses

    from app.routers.spedizioni import _destinazione_corriere

    snapshot = dataclasses.asdict(_destinazione_corriere({
        "nome": "GLI AMICI DEL GALLI S.R.L.", "insegna": None,
        "indirizzo": "VIA SAN GIUSEPPE 18", "cap": "22078", "citta": "TURATE",
        "provincia": "CO", "paese": "Italia", "shipping_cap": "21047",
        "shipping_city": "SARONNO", "shipping_province": "VA",
        "telefono": "", "email": "",
    }))
    assert (snapshot["cap"], snapshot["citta"], snapshot["provincia"]) == ("21047", "SARONNO", "VA")
