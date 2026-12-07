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
