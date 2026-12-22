"""Chiusure del destinatario lette da `customers.closed_days` (testo libero)."""
from app.chiusure import giorni_chiusi


def test_i_valori_reali_del_campo():
    """I formati che gli agenti hanno scritto davvero, con la semantica
    scelta: POM./MATTINA e' chiusura PARZIALE, cioe' il giorno resta buono e
    l'avviso e' piu' debole - il corriere consegna di norma la mattina."""
    assert giorni_chiusi("LUNEDI'") == ({0}, False)
    assert giorni_chiusi("GIOVEDI' POM.") == ({3}, True)
    assert giorni_chiusi("mercoledì pomeriggio") == ({2}, True)
    assert giorni_chiusi("MAR. e GIO. POM.") == ({1, 3}, True)
    assert giorni_chiusi("Sabato") == ({5}, False)
    assert giorni_chiusi(None) == (set(), False)
    assert giorni_chiusi("   ") == (set(), False)


def test_un_mese_non_e_un_giorno_della_settimana():
    """Il confine di parola serve in CODA, non solo in testa: con il solo
    `\\bmar` il testo "chiuso in marzo" rendeva il cliente chiuso di martedì
    per tutto l'anno, e l'avviso sarebbe uscito su ogni consegna di martedì.

    Nessuno dei 22 valori distinti oggi in `customers.closed_days` cambia
    esito con il confine in coda (verificato sul DB il 22/12/2026): era una
    trappola latente, non un errore in atto. Il test la tiene chiusa."""
    assert giorni_chiusi("chiuso in marzo") == (set(), False)
    assert giorni_chiusi("chiusura a marzo e aprile") == (set(), False)
    # le abbreviazioni reali continuano a essere riconosciute: il punto
    # dopo "MAR" e' gia' un confine di parola
    assert giorni_chiusi("MAR.") == ({1}, False)
    assert giorni_chiusi("mar e gio") == ({1, 3}, False)
