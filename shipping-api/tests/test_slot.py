import datetime

from app.slot import (
    OK,
    POSTI_GIORNO,
    TETTO_SETTIMANALE,
    TOLLERANZA_RINVII,
    Motivo,
    RIFIUTI_AL_CLIENTE,
    Rifiuto,
    flag_eccezione,
    giorni_apribili,
    posti_prenotabili,
    slot_per_rinvio,
    valuta_assegnazione,
    valuta_rinvio,
)


class Cap:
    """La riga di viscotta.capacita_spedizione_giorno."""

    def __init__(self, giorno, posti_totali=12, posti_riservati=2, nota=None):
        self.giorno = giorno
        self.posti_totali = posti_totali
        self.posti_riservati = posti_riservati
        self.nota = nota


LUN = datetime.date(2027, 1, 11)   # prima partenza assegnabile del 2027
MAR = datetime.date(2027, 1, 12)
MER = datetime.date(2027, 1, 13)
GIO = datetime.date(2027, 1, 14)
VEN = datetime.date(2027, 1, 15)


def test_i_numeri_del_titolare():
    # 10 + 2 di tolleranza, "sempre dentro ai 30": 12 è il soffitto del
    # giorno, 10 quello che vede chi prenota.
    assert POSTI_GIORNO == 10
    assert POSTI_GIORNO + TOLLERANZA_RINVII == 12
    assert posti_prenotabili(12, 2) == 10
    # tre giorni a 12 farebbero 36: è il motivo per cui al massimo DUE
    # giorni possono stare a 12.
    assert 3 * 12 > TETTO_SETTIMANALE


def test_prenotazione_si_ferma_a_dieci_non_a_dodici():
    cap = Cap(LUN)
    assert valuta_assegnazione(LUN, cap, 9, 20)
    esito = valuta_assegnazione(LUN, cap, 10, 20)
    assert not esito
    assert esito.rifiuto is Rifiuto.GIORNO_PIENO
    assert "10/10" in esito.dettaglio


def test_prenotazione_rifiutata_dal_tetto_settimanale():
    esito = valuta_assegnazione(MER, Cap(MER), 3, 30)
    assert esito.rifiuto is Rifiuto.SETTIMANA_PIENA


def test_giovedi_non_e_un_giorno_di_partenza():
    assert valuta_assegnazione(GIO, Cap(GIO), 0, 0).rifiuto is Rifiuto.GIORNO_NON_VALIDO


def test_riga_assente_e_oltre_orizzonte_non_giorno_chiuso():
    # Nessun default: assenza di riga = giorno non apribile. Ma il
    # messaggio è "periodo non ancora aperto", non "quel giorno non si
    # parte": per il cliente sono due risposte diverse.
    assert valuta_assegnazione(LUN, None, 0, 0).rifiuto is Rifiuto.OLTRE_ORIZZONTE


def test_giorno_azzerato_e_chiuso_e_porta_la_nota():
    cap = Cap(LUN, posti_totali=0, posti_riservati=0, nota="ferie 09-22/08")
    esito = valuta_assegnazione(LUN, cap, 0, 0)
    assert esito.rifiuto is Rifiuto.GIORNO_CHIUSO
    assert "ferie" in esito.dettaglio


def test_rinvio_usa_la_tolleranza_che_la_prenotazione_non_vede():
    cap = Cap(MER)
    # 10 occupati: chi prenota è fuori, chi rinvia entra (soffitto 12).
    assert not valuta_assegnazione(MER, cap, 10, 20)
    assert valuta_rinvio(MER, cap, 10, 20, origine=LUN)
    assert valuta_rinvio(MER, cap, 11, 20, origine=LUN)
    esito = valuta_rinvio(MER, cap, 12, 20, origine=LUN)
    assert esito.rifiuto is Rifiuto.GIORNO_PIENO
    assert "tolleranza" in esito.dettaglio


def test_invariante_lo_spostamento_non_aggiunge_carico():
    # 10/10/10 → un ordine dal lunedì al martedì → 9/11/10, settimana a 30.
    # Il martedì accetta l'undicesimo ANCHE con la settimana già a 30,
    # perché il lunedì lo sta perdendo nello stesso momento.
    assert valuta_rinvio(MAR, Cap(MAR), 10, TETTO_SETTIMANALE, origine=LUN)


def test_il_confine_esatto_del_rinvio_bloccato():
    # L'unica configurazione in cui un rinvio del lunedì non ha dove
    # andare: lun ≤ 6, mar = 12, mer = 12. Ci vogliono quattro
    # spostamenti fuori dallo stesso lunedì per arrivarci, quindi il
    # quinto è il primo che si blocca.
    for destinazione, occupati in ((MAR, 12), (MER, 12)):
        esito = valuta_rinvio(destinazione, Cap(destinazione), occupati,
                              TETTO_SETTIMANALE, origine=LUN)
        assert esito.rifiuto is Rifiuto.GIORNO_PIENO


def test_eccezione_giovedi_solo_se_il_rinvio_e_di_mercoledi():
    assert valuta_rinvio(GIO, None, 99, 99, origine=MER, eccezione=True)
    assert valuta_rinvio(VEN, None, 99, 99, origine=MER, eccezione=True)
    # Lunedì e martedì hanno ancora giorni utili davanti: niente eccezione.
    for origine in (LUN, MAR):
        esito = valuta_rinvio(GIO, None, 0, 0, origine=origine, eccezione=True)
        assert esito.rifiuto is Rifiuto.GIORNO_NON_VALIDO
        assert "mercoledì" in esito.dettaglio


def test_eccezione_non_apre_il_lunedi():
    esito = valuta_rinvio(LUN, Cap(LUN), 0, 0, origine=MER, eccezione=True)
    assert esito.rifiuto is Rifiuto.GIORNO_NON_VALIDO


def test_il_flag_eccezione_si_ricalcola_dalla_destinazione():
    # Il CHECK della 066 lega il flag al giorno nei due sensi: ereditarlo
    # da uno stato precedente fa fallire il rinvio di ritorno con 23514.
    assert flag_eccezione(GIO) is True
    assert flag_eccezione(VEN) is True
    for giorno in (LUN, MAR, MER):
        assert flag_eccezione(giorno) is False
    # Giovedì -> lunedì: il flag deve spegnersi nello stesso UPDATE.
    assert flag_eccezione(LUN) is False


def test_rinvio_fra_settimane_controlla_la_settimana_di_destinazione():
    lun_dopo = datetime.date(2027, 1, 18)
    assert valuta_rinvio(lun_dopo, Cap(lun_dopo), 5, 29, origine=LUN)
    esito = valuta_rinvio(lun_dopo, Cap(lun_dopo), 5, 30, origine=LUN)
    assert esito.rifiuto is Rifiuto.SETTIMANA_PIENA


def test_slot_del_rinvio_va_in_coda():
    assert slot_per_rinvio(set(range(1, 11)), 12) == 11
    assert slot_per_rinvio(set(range(1, 12)), 12) == 12
    assert slot_per_rinvio(set(range(1, 13)), 12) is None
    # Giorno con un buco: NON si riempie il buco. "Non si rinumera nessuno"
    # (vero, e resta vero) era stato confuso con "si riusa il buco", che e'
    # un'altra cosa e contraddice la coda: vedi
    # test_la_coda_e_max_piu_uno_non_il_primo_libero.
    assert slot_per_rinvio({1, 2, 4, 5}, 12) == 6


def test_ultima_partenza_non_e_max_giorno():
    # Fine 2027: le righe arrivano a mer 29/12 ma 27-28-29 sono azzerati.
    righe = [Cap(datetime.date(2027, 12, 20)), Cap(datetime.date(2027, 12, 21)),
             Cap(datetime.date(2027, 12, 22)),
             Cap(datetime.date(2027, 12, 27), posti_totali=0),
             Cap(datetime.date(2027, 12, 28), posti_totali=0),
             Cap(datetime.date(2027, 12, 29), posti_totali=0)]
    apribili = giorni_apribili(righe)
    assert apribili[-1] == datetime.date(2027, 12, 22)
    assert max(r.giorno for r in righe) == datetime.date(2027, 12, 29)


def test_motivi_sono_un_enum_chiuso():
    # Testo libero qui renderebbe di nuovo indistinguibili lo slittamento
    # subìto e la riprogrammazione decisa.
    assert {m.value for m in Motivo} == {
        "produzione_in_ritardo", "capacita_esaurita",
        "richiesta_cliente", "chiusura_destinatario",
    }


def test_esito_ok_e_vero_e_senza_messaggio():
    assert OK and OK.messaggio == ""


# ---------------------------------------------------------------------------
# Il contratto concordato col portale (docs/DECISIONI_SLOT_SPEDIZIONE.md):
# le due colonne devono DIFFERIRE sulle prime due righe e COINCIDERE su
# tutte le altre. Se divergono dove dovrebbero coincidere c'è un buco; se
# coincidono dove dovrebbero differire, uno dei due ha implementato il
# tetto dell'altro.
# ---------------------------------------------------------------------------

ORIZZONTE = datetime.date(2027, 12, 29)


def test_contratto_differenza_voluta_sul_giorno_a_dieci():
    cap = Cap(MER)
    assert valuta_assegnazione(MER, cap, 10, 20).rifiuto is Rifiuto.GIORNO_PIENO
    assert valuta_rinvio(MER, cap, 10, 20, origine=LUN)


def test_contratto_coincidenza_giorno_azzerato():
    cap = Cap(MER, posti_totali=0, posti_riservati=0, nota="Immacolata")
    a = valuta_assegnazione(MER, cap, 0, 0, orizzonte=ORIZZONTE)
    r = valuta_rinvio(MER, cap, 0, 0, origine=LUN, orizzonte=ORIZZONTE)
    assert a.rifiuto is r.rifiuto is Rifiuto.GIORNO_CHIUSO
    assert a.messaggio == r.messaggio == "giorno chiuso: ferie, festivo o laboratorio fermo (Immacolata)"


def test_contratto_coincidenza_oltre_orizzonte():
    oltre = datetime.date(2028, 1, 10)
    a = valuta_assegnazione(oltre, None, 0, 0, orizzonte=ORIZZONTE)
    r = valuta_rinvio(oltre, None, 0, 0, origine=LUN, orizzonte=ORIZZONTE)
    assert a.rifiuto is r.rifiuto is Rifiuto.OLTRE_ORIZZONTE


def test_contratto_seed_incompleto_non_e_oltre_orizzonte():
    # Il quarto caso, aggiunto dal portale: un buco DENTRO il calendario
    # aperto è un errore nostro, non una risposta al cliente.
    buco = datetime.date(2027, 6, 7)
    a = valuta_assegnazione(buco, None, 0, 0, orizzonte=ORIZZONTE)
    r = valuta_rinvio(buco, None, 0, 0, origine=LUN, orizzonte=ORIZZONTE)
    assert a.rifiuto is r.rifiuto is Rifiuto.SEED_INCOMPLETO
    assert a.rifiuto is not Rifiuto.OLTRE_ORIZZONTE
    assert a.rifiuto not in RIFIUTI_AL_CLIENTE
    assert Rifiuto.OLTRE_ORIZZONTE in RIFIUTI_AL_CLIENTE


def test_contratto_settimana_a_trenta_con_rinvio_infrasettimanale():
    assert valuta_rinvio(MAR, Cap(MAR), 10, TETTO_SETTIMANALE, origine=LUN)


def test_contratto_quinto_rinvio_dal_lunedi_con_mar_e_mer_a_dodici():
    for destinazione in (MAR, MER):
        esito = valuta_rinvio(destinazione, Cap(destinazione), 12,
                              TETTO_SETTIMANALE, origine=LUN)
        assert esito.rifiuto is Rifiuto.GIORNO_PIENO
        assert "12/12" in esito.dettaglio   # il motivo deve restare ricostruibile


def test_contratto_flag_acceso_su_un_lunedi():
    # Rifiutato prima del database, dal ricalcolo del flag.
    assert flag_eccezione(LUN) is False
    assert valuta_rinvio(LUN, Cap(LUN), 0, 0, origine=MER,
                         eccezione=True).rifiuto is Rifiuto.GIORNO_NON_VALIDO


def test_il_giorno_rifiutato_si_dice_in_italiano():
    """`strftime("%A")` dipende dalla locale del processo: sotto la locale C,
    quella del container su Fargate, "giovedì" esce "Thursday" dentro una
    frase italiana che legge un cliente. Il nome del giorno va scritto da noi.
    Il Portal esige che le righe del contratto coincidano alla lettera, quindi
    questo e' un valore condiviso, non una preferenza estetica."""
    esito = valuta_assegnazione(GIO, None, 0, 0)
    assert esito.rifiuto is Rifiuto.GIORNO_NON_VALIDO
    assert esito.messaggio == (
        "non è un giorno di partenza (si parte lunedì, martedì, mercoledì) (giovedì 14/01)"
    )
    assert "Thursday" not in esito.messaggio


def test_la_coda_e_max_piu_uno_non_il_primo_libero():
    """Il caso che nessun test copriva e che la batteria di confronto con la
    068 ha trovato prima dell'esecuzione: su un giorno con 1, 2, 4, 5 occupati
    il primo libero e' 3, ma dare la terza posizione a un ordine rinviato e'
    l'opposto di "in coda, imballato per ultimo" - la decisione che
    `slot_per_rinvio` dichiara di applicare."""
    assert slot_per_rinvio({1, 2, 4, 5}, 12) == 6
    assert slot_per_rinvio(set(), 12) == 1
    assert slot_per_rinvio(set(range(1, 11)), 12) == 11


def test_la_valvola_non_rifiuta_un_giorno_mezzo_vuoto():
    """Bordo opposto: con la sola posizione 12 occupata, `max + 1` darebbe 13
    e rifiuterebbe un giorno libero per undici dodicesimi. Si ricade sul primo
    libero solo quando la coda sfora il limite."""
    assert slot_per_rinvio({12}, 12) == 1
    assert slot_per_rinvio({11, 12}, 12) == 1
    assert slot_per_rinvio({1, 12}, 12) == 2
    # pieno davvero: nessun numero libero
    assert slot_per_rinvio(set(range(1, 13)), 12) is None


def test_il_nono_codice_e_mostrabile_e_non_somiglia_a_pieno():
    """`FINESTRA_NON_SERVIBILE` lo emettono le funzioni SQL, non questo modulo:
    nasce dalla logica di finestra, che non vive qui. Sta nell'enum perche' di
    questo insieme resta contrattuale l'APPARTENENZA, e un insieme incompleto
    manderebbe chi legge a credere che i mostrabili siano cinque."""
    assert Rifiuto.FINESTRA_NON_SERVIBILE in RIFIUTI_AL_CLIENTE
    assert RIFIUTI_AL_CLIENTE == frozenset(Rifiuto) - {Rifiuto.SEED_INCOMPLETO}
    # non deve somigliare a "siamo pieni": il cliente che legge "pieno" chiede
    # un altro giorno, e qui il problema non e' il giorno
    for r in (Rifiuto.FINESTRA_NON_SERVIBILE, Rifiuto.DATA_RICHIESTA_PASSATA):
        assert "pien" not in r.value and "completo" not in r.value
    # e non deve piu' affermare che i giorni di partenza cadano DENTRO il
    # periodo chiesto: la partenza precede la consegna
    assert "contiene giorni di partenza" not in Rifiuto.FINESTRA_NON_SERVIBILE.value


def test_un_codice_nuovo_non_diventa_mostrabile_per_difetto():
    """I non mostrabili si ELENCANO, non si deducono. Con la sottrazione del
    solo `SEED_INCOMPLETO` chiunque aggiunga un codice interno lo rende
    mostrabile per difetto, e il difetto e' nel verso sbagliato: lo si scopre
    mostrando a un cliente una frase che non doveva vedere. Dal 22/12/2026 i
    non mostrabili sono tre contando quelli della 068, quindi la sottrazione
    di uno solo non regge piu' come regola."""
    from app.slot import RIFIUTI_INTERNI
    assert RIFIUTI_INTERNI <= frozenset(Rifiuto)
    assert RIFIUTI_AL_CLIENTE & RIFIUTI_INTERNI == frozenset()
    assert RIFIUTI_AL_CLIENTE | RIFIUTI_INTERNI == frozenset(Rifiuto)
    # i sei mostrabili sono quelli concordati col Portal il 22/12/2026
    assert {r.name for r in RIFIUTI_AL_CLIENTE} == {
        "GIORNO_NON_VALIDO", "GIORNO_CHIUSO", "OLTRE_ORIZZONTE",
        "GIORNO_PIENO", "SETTIMANA_PIENA", "FINESTRA_NON_SERVIBILE",
        "DATA_RICHIESTA_PASSATA",
    }


def test_un_giorno_chiuso_non_e_oltre_l_orizzonte():
    """La discriminante e' l'ESISTENZA DELLA RIGA, non il massimo giorno
    aperto. Caso reale trovato dal Portal il 22/12/2026 sulla 068: il
    27/12/2027 ha la sua riga a zero posti con la nota "Chiusura aziendale -
    fine anno", ma la loro funzione lo chiamava OLTRE_ORIZZONTE perche'
    calcolava l'orizzonte come `max(giorno) FILTER (posti_totali > 0)` =
    22/12. Al cliente si sarebbe detto "periodo non ancora aperto, richiami" -
    e richiamando avrebbe avuto la stessa risposta, perche' quel periodo non
    si apre mai."""
    chiuso = Cap(datetime.date(2027, 12, 27), posti_totali=0, posti_riservati=0,
                 nota="Chiusura aziendale - fine anno (24/12-06/01)")
    esito = valuta_assegnazione(chiuso.giorno, chiuso, 0, 0,
                                orizzonte=datetime.date(2027, 12, 22))
    assert esito.rifiuto is Rifiuto.GIORNO_CHIUSO
    assert "fine anno" in esito.dettaglio


def test_l_orizzonte_da_passare_e_la_fine_del_seminato():
    """Variante dello stesso errore un passo piu' in la', e tocca noi: se si
    passa l'ultimo giorno APERTO come orizzonte, un buco del seed che cade
    dopo quel giorno diventa OLTRE_ORIZZONTE - un difetto nostro travestito
    da "richiami piu' avanti", che e' l'unica cosa che SEED_INCOMPLETO esiste
    per non dire."""
    buco = datetime.date(2027, 12, 28)
    sbagliato = valuta_assegnazione(buco, None, 0, 0, orizzonte=datetime.date(2027, 12, 22))
    giusto = valuta_assegnazione(buco, None, 0, 0, orizzonte=datetime.date(2027, 12, 29))
    assert sbagliato.rifiuto is Rifiuto.OLTRE_ORIZZONTE      # cosa NON fare
    assert giusto.rifiuto is Rifiuto.SEED_INCOMPLETO
    assert Rifiuto.SEED_INCOMPLETO not in RIFIUTI_AL_CLIENTE
