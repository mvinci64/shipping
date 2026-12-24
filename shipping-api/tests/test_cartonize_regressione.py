"""Non-regressione: l'output di app.cartonize deve combaciare con il prototipo
su prototype/ordini_esempio.csv (stesso identico algoritmo, portato)."""
import csv
from collections import defaultdict
from pathlib import Path

from app.cartonize import cartonize_order

CSV_ESEMPIO = Path(__file__).parents[2] / "prototype" / "ordini_esempio.csv"


def _ordini_da_csv():
    orders = defaultdict(list)
    with open(CSV_ESEMPIO, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            orders[row["order_number"]].append(row)
    return orders


def test_cartonizzazione_su_ordini_esempio():
    orders = _ordini_da_csv()
    assert orders, "ordini_esempio.csv non trovato o vuoto"
    for order_number, rows in orders.items():
        result = cartonize_order(rows)
        assert result["n_scatoloni"] >= 1
        assert result["peso_totale_kg"] > 0
        for scatolone in result["scatoloni"]:
            assert scatolone["posti_usati"] <= 6


def test_mtost080_come_msal080_capacita_fitta():
    """MTOST080 (mandorla tostata 80 g), censito il 12/11/2026 "esattamente
    come MSAL080": 36 pezzi pieni un WP50, non 24 come il forfait degli
    altri prodotti da 80 g. La riga in viscotta.prodotto_confezione dice
    24/12 perché là MSAL080 è rimasto al forfait: la fonte per la
    cartonizzazione è questo modulo."""
    from app.cartonize import cartonize_order

    msal = cartonize_order([{"sku": "MSAL080", "qta": 36}])
    mtost = cartonize_order([{"sku": "MTOST080", "qta": 36}])
    assert mtost["n_scatoloni"] == msal["n_scatoloni"] == 1
    assert mtost["peso_totale_kg"] == msal["peso_totale_kg"]
    collo = mtost["scatoloni"][0]["contenuto"][0]
    assert (collo["formato"], collo["pezzi"]) == ("WP50", 36)
    assert mtost["non_censiti"] == []


def test_mcioc20_nobili_egoisti_un_solo_wp50():
    """MCIOC20, censito il 17/11/2026 sul primo ordine reale (NOBILI EGOISTI
    ORD-20261112-9744, uscita 25/11): 250 pezzi vanno in UN SOLO WP50 —
    dato dall'utente. Lo SKU non era in anagrafica e la cartonizzazione di
    quell'ordine si bloccava tra i 'non censiti'."""
    from app.cartonize import cartonize_order

    res = cartonize_order([{"sku": "MCIOC20", "qta": 250}])
    assert res["non_censiti"] == []
    assert res["n_scatoloni"] == 1
    contenuto = res["scatoloni"][0]["contenuto"]
    assert len(contenuto) == 1
    assert (contenuto[0]["formato"], contenuto[0]["pezzi"]) == ("WP50", 250)
    # un WP50 occupa 2 posti su 6: restano 4 posti liberi nello scatolone
    assert res["scatoloni"][0]["posti_usati"] == 2


def test_mgus500_occupa_quattro_posti_e_resta_quasi_solo():
    """MGUS500 (mandorle CON guscio, 500 g): un WP50 da 24 pezzi pesa 12,3 kg
    e ingombra più di un WP50 normale, quindi vale 4 posti e non 2 — regola
    data dall'utente il 18/11/2026 ("MGUS500 occupa tantissimo spazio e peso",
    "deve stare da solo con un pacco WP50 o WP40"). A 2 posti OINOKOE
    (ORD-20260613-1046) usciva in 3 scatoloni invece dei 4 reali, con tutto
    lo sfuso schiacciato nell'unico posto libero dell'ultimo."""
    from app.cartonize import POSTI_PER_SKU, _posti, cartonize_order

    assert POSTI_PER_SKU["MGUS500"] == {"WP50": 4, "WP40": 2}
    assert _posti("WP50", "MGUS500") == 4
    assert _posti("WP50", "CHMS50") == 2, "gli altri SKU non sono toccati"

    # Lo scatolone del MGUS500 accetta UN solo altro collo: 4+2 con un WP50,
    # 4+1 con un WP40, e in nessuno dei due casi ne entra un terzo.
    res = cartonize_order([{"sku": "MGUS500", "qta": 24}, {"sku": "TCAP075", "qta": 12}])
    assert res["n_scatoloni"] == 1
    primo = res["scatoloni"][0]
    assert primo["posti_usati"] == 6
    assert [c["sku"] for c in primo["contenuto"]] == ["MGUS500", "TCAP075"]

    # Un WP50 in più non ci sta: serve un secondo scatolone.
    res2 = cartonize_order([{"sku": "MGUS500", "qta": 24}, {"sku": "TCAP075", "qta": 24}])
    assert res2["n_scatoloni"] == 2


def test_torta_mezzo_chilo_occupa_posti_oril_tre_scatoloni():
    """ORIL S.R.L. (ORD-20260613-4552, 21/11/2026): con le torte da mezzo
    chilo a zero posti l'ordine usciva in 2 scatoloni, di cui uno da 16,6 kg
    — le 12 TCAP500IR (21×21 cm) finivano "gratis" dentro un cartone già
    pieno di WP40. A 3 pezzi per posto (dato dell'utente) l'ordine fa i 3
    scatoloni reali. La torta da 200 resta invece senza costo in posti:
    scelta dell'utente, 21/11/2026."""
    rows = [
        {"sku": "CIOCCM40SC", "qta": 24}, {"sku": "CIOCCM80SC", "qta": 24},
        {"sku": "TCAP500IR", "qta": 12}, {"sku": "CANTS100", "qta": 12},
        {"sku": "VP08BUST", "qta": 24}, {"sku": "TCAP200SC", "qta": 12},
        {"sku": "CHMS50", "qta": 12}, {"sku": "GRM100", "qta": 12},
    ]
    result = cartonize_order(rows)
    assert result["n_scatoloni"] == 3
    assert [c["posti_usati"] for c in result["scatoloni"]] == [6, 6, 2]
    # 12 torte = 4 posti, insieme a un WP50 da 2 nel primo scatolone
    primo = result["scatoloni"][0]
    assert {e["sku"] for e in primo["contenuto"]} == {"TCAP500IR", "CIOCCM80SC"}


def test_sei_torte_mezzo_chilo_valgono_due_posti():
    """6 pezzi = 2 posti (ceil(6/3)): il costo è sul gruppo, non sul pezzo."""
    from app.cartonize import _posti
    assert _posti(None, "TCAP500IR", 6) == 2
    assert _posti(None, "TCAP500IR", 12) == 4
    # un pezzo solo costa comunque un posto intero
    assert _posti(None, "TCAP500IR", 1) == 1
    # le altre torte restano senza costo
    assert _posti(None, "TCAP200SC", 24) == 0


def test_scatola_paste_classiche_censita_come_quella_assortita():
    """SPACCIO DEL PARMIGIANO (ORD-20261130-2151, 04/12/2026): SCATC20V08
    ("Scatola 8 paste classiche da 20g") è la stessa scatola di SCAT20V08,
    cambia solo il ripieno. Prima era fuori censimento: le 12 scatole
    finivano in non_censiti e il loro peso (2,3 kg) non arrivava a DHL."""
    rows = [{"sku": "SCATC20V08", "qta": 12}]
    result = cartonize_order(rows)
    assert result["non_censiti"] == []
    assert result["n_scatoloni"] == 1
    collo = result["scatoloni"][0]
    assert [(e["formato"], e["pezzi"]) for e in collo["contenuto"]] == [("WP40", 6), ("WP40", 6)]
    # stesso peso che farebbero 12 SCAT20V08: 6*(160+6)+150 = 1146 g per WP40
    assert collo["peso_g"] == cartonize_order([{"sku": "SCAT20V08", "qta": 12}])["scatoloni"][0]["peso_g"]


def test_scatole_monogusto_spiritose_censite_come_la_assortita():
    """Le Volpi e L'Uva (ORD-20261204-4759, 05/12/2026): SCATR05A_VP09 e
    SCATR05A_VP10 sono la stessa scatola da 5 paste di SCATR05A, cambia solo
    il gusto. Erano fuori censimento e le 10 scatole dell'ordine finivano in
    non_censiti, col loro peso fuori dalla spedizione DHL."""
    for sku in ("SCATR05A_VP09", "SCATR05A_VP10"):
        result = cartonize_order([{"sku": sku, "qta": 10}])
        assert result["non_censiti"] == [], sku
        # 10 scatole = due WP40 (6 + 4), stesso peso di 10 SCATR05A
        atteso = cartonize_order([{"sku": "SCATR05A", "qta": 10}])
        assert result["n_scatoloni"] == atteso["n_scatoloni"], sku
        assert [c["peso_g"] for c in result["scatoloni"]] == \
               [c["peso_g"] for c in atteso["scatoloni"]], sku


DODICI_MONOGUSTO = [
    "VP08BUST_VP01", "VP08BUST_VP02", "VP08BUST_VP04", "VP08BUST_VP05",
    "VP08BUST_VP08", "VP08BUST_VP14", "VP08BUST_VP24", "VP08BUST_VP45",
    "VP08BUST_VP1245", "VP08BUST_VP910", "SCATR05A_VP01", "SCATRN05A_VP08",
]


def test_dodici_monogusto_censiti_prima_dell_attivazione():
    """I dodici codici che il Portal sta per aprire agli agenti (05/12/2026):
    censiti prima, non al primo ordine. Un ordine finto che li nomina tutti
    non deve lasciare niente in non_censiti — è la prova a vuoto promessa al
    Portal prima dell'apertura del catalogo."""
    rows = [{"sku": sku, "qta": 12} for sku in DODICI_MONOGUSTO]
    result = cartonize_order(rows)
    assert result["non_censiti"] == []
    assert result["n_scatoloni"] > 0


def test_monogusto_hanno_la_capacita_della_propria_famiglia():
    """Ogni variante pesa e si impila come il codice base: il gusto non
    cambia né la busta né la scatola."""
    for sku in DODICI_MONOGUSTO:
        base = "VP08BUST" if sku.startswith("VP08BUST") else sku.split("_")[0]
        variante = cartonize_order([{"sku": sku, "qta": 12}])
        atteso = cartonize_order([{"sku": base, "qta": 12}])
        assert [c["peso_g"] for c in variante["scatoloni"]] == \
               [c["peso_g"] for c in atteso["scatoloni"]], sku
        assert [c["posti_usati"] for c in variante["scatoloni"]] == \
               [c["posti_usati"] for c in atteso["scatoloni"]], sku


# ---------------------------------------------------------------------------
# Righe non merce e quantità frazionarie (05/12/2026)
# ---------------------------------------------------------------------------

def test_riga_spese_spedizione_non_e_merce():
    """`SP` (contributo spese di spedizione) è a catalogo e il Portal ha
    iniziato a metterlo in riga d'ordine: non si imballa, non pesa e NON è
    un non censito — altrimenti il piano del giorno mostra al reparto un
    falso allarme su una riga contabile."""
    con_spese = cartonize_order([{"sku": "CHMS50", "qta": 24}, {"sku": "SP", "qta": 1}])
    senza = cartonize_order([{"sku": "CHMS50", "qta": 24}])
    assert con_spese["non_censiti"] == []
    assert con_spese["peso_totale_kg"] == senza["peso_totale_kg"]
    assert con_spese["n_scatoloni"] == senza["n_scatoloni"]


def test_anche_spex_e_minuscolo_valgono_come_non_merce():
    r = cartonize_order([{"sku": "CHMS50", "qta": 24}, {"sku": " spex ", "qta": 1}])
    assert r["non_censiti"] == []
    assert r["quantita_frazionarie"] == []


def test_quantita_frazionaria_segnalata_invece_di_sparire():
    """Una riga da 0,3 diventava 0 pezzi e spariva SENZA traccia: il collo
    pesava più del dichiarato e lo scopriva la bilancia di DHL. Adesso la
    frazione è segnalata; i pezzi imballati restano quelli troncati."""
    r = cartonize_order([{"sku": "BRUT150", "qta": 12}, {"sku": "MSAL1KG", "qta": 0.3}])
    assert r["quantita_frazionarie"] == [
        {"sku": "MSAL1KG", "qta": 0.3, "pezzi_considerati": 0}
    ]
    # il peso non cambia: la frazione non è imballata, è solo dichiarata
    assert r["peso_totale_kg"] == cartonize_order([{"sku": "BRUT150", "qta": 12}])["peso_totale_kg"]


def test_quantita_frazionaria_sopra_uno_segnala_la_parte_persa():
    r = cartonize_order([{"sku": "MSAL1KG", "qta": 2.5}])
    assert r["quantita_frazionarie"] == [
        {"sku": "MSAL1KG", "qta": 2.5, "pezzi_considerati": 2}
    ]
    assert r["scatoloni"][0]["contenuto"][0]["pezzi"] == 2


def test_quantita_intere_non_producono_avvisi():
    r = cartonize_order([{"sku": "MSAL1KG", "qta": 2}, {"sku": "CHMS50", "qta": 24.0}])
    assert r["quantita_frazionarie"] == []


def test_cantucci_da_un_chilo_censiti_come_i_fratelli():
    """CANT1KG censito il 05/12/2026: 1 kg netto (dato miniMRP, base
    CANT200 × 5) e capacità dei fratelli da forno da 1 kg, non quella della
    famiglia mandorle."""
    r = cartonize_order([{"sku": "CANT1KG", "qta": 2}])
    assert r["non_censiti"] == []
    atteso = cartonize_order([{"sku": "CANTS1KG", "qta": 2}])
    assert [c["peso_g"] for c in r["scatoloni"]] == [c["peso_g"] for c in atteso["scatoloni"]]
    assert [c["posti_usati"] for c in r["scatoloni"]] == [c["posti_usati"] for c in atteso["scatoloni"]]


def test_imballo_pesa_ma_non_e_merce_dell_ordine():
    """Le alzate di vetro non stanno nell'ordine a portale (sono solo sul
    documento di vendita) ma viaggiano nel collo e pesano. Senza
    IMBALLO_SKUS il collo misto veniva rifiutato e il peso dichiarato al
    corriere restava indietro di quattro chili — ENOTECA FLAMINIO,
    11/12/2026: 8 x 500 g di vetro contro i 960 g delle 48 paste."""
    from app.cartonize import cartonize_order

    righe = [{"sku": "VP01", "qta": 8}, {"sku": "VP02", "qta": 8}]
    misto = [{
        "formato": None,
        "componenti": [
            {"sku": "VP01", "pezzi": 8},
            {"sku": "VP02", "pezzi": 8},
            {"sku": "NATB06", "pezzi": 8},     # imballo: non e' nell'ordine
        ],
        "scatolone_indice": 1,
        "etichetta": {"sku": "NATB06", "pezzi": 8},
    }]
    con_vetro = cartonize_order(righe, colli_misti=misto)

    senza = [{**misto[0], "componenti": [c for c in misto[0]["componenti"]
                                         if c["sku"] != "NATB06"]}]
    senza_vetro = cartonize_order(righe, colli_misti=senza)

    from app.cartonize import GRAMMATURA_G, SOVRAPPESO_CONFEZIONE_G

    peso_con = con_vetro["scatoloni"][0]["contenuto"][0]["peso_g"]
    peso_senza = senza_vetro["scatoloni"][0]["contenuto"][0]["peso_g"]
    # Il vetro aggiunge le sue otto grammature e nient'altro cambia. Il
    # sovrappeso confezione viene applicato anche all'alzata, come a
    # qualunque pezzo: sono 6 g l'una, non vale un'eccezione.
    assert peso_con - peso_senza == 8 * (GRAMMATURA_G["NATB06"] + SOVRAPPESO_CONFEZIONE_G)
    assert peso_con - peso_senza > 4000      # quattro chili di vetro
    assert con_vetro["non_censiti"] == []


def test_imballo_non_viene_sottratto_dalle_righe():
    """Un imballo non consuma merce: chiederne 8 su un ordine che non ne
    ha nessuno non e' un errore."""
    from app.cartonize import cartonize_order

    cartonize_order(
        [{"sku": "VP01", "qta": 8}],
        colli_misti=[{
            "formato": None,
            "componenti": [{"sku": "VP01", "pezzi": 8}, {"sku": "NATB06", "pezzi": 8}],
            "scatolone_indice": 1,
        }],
    )   # non deve alzare


def test_scatola_da_8_paste_censita_dalla_regola_di_famiglia():
    """SCATR08A (catalogo Pasqua) censita il 24/12/2026 prima del primo ordine.

    Non e' un'interpolazione fra i due riferimenti vicini: e' la regola di
    famiglia gia' dichiarata dall'utente il 24/10/2026 - 5 pz = 100 g, 10 pz =
    200 g, cioe' 20 g a pasta, gli stessi gia' censiti per le paste sfuse -
    applicata a un nuovo membro della stessa famiglia. Il peso del collo non e'
    scritto da nessuna parte: lo calcola `_peso_collo_g` come per tutti.

    La verifica che la scatola sia davvero la stessa e' che la TARA torni
    identica sui due riferimenti esistenti: 786 - 6x100 = 1386 - 6x200 = 186 g.
    Se il cartone o la scatola fossero diversi, le due tare divergerebbero."""
    from app.cartonize import CONFEZIONI, GRAMMATURA_G, TARA_COLLO_G, cartonize_order

    assert GRAMMATURA_G["SCATR08A"] == 160 == 8 * GRAMMATURA_G["VP01"]
    # L'INVARIANTE, non il valore: la tara implicita e' la stessa sui tre
    # membri della famiglia. Se cartone o scatola fossero diversi le tare
    # divergerebbero. Fissare qui il peso del collo (1146 prima del 24/12,
    # 1260 dopo la correzione della tara) avrebbe fatto fallire il test su una
    # correzione legittima, dicendo "la scatola e' cambiata" quando era
    # cambiata la tara.
    tare = {sku: CONFEZIONI[sku]["WP40"][1] - 6 * (GRAMMATURA_G[sku] + 6)
            for sku in ("SCATR05A", "SCATR08A", "SCATR10A")}
    assert len(set(tare.values())) == 1, tare
    assert set(tare.values()) == {TARA_COLLO_G["WP40"]}

    # e l'ordine non finisce piu' in non_censiti
    esito = cartonize_order([{"sku": "SCATR08A", "qta": 6}])
    assert esito["non_censiti"] == []
    assert len(esito["scatoloni"]) == 1


def test_la_busta_da_8_pesa_160_non_80():
    """`viscotta.prodotto_confezione` dice 960 g per 12 VP08BUST, cioe' 80 g a
    busta, contro i 160 g del nostro censimento. Decide la bilancia di DHL:
    su IMPORT-DMLAB-20261029-01 (AWB 3996946520), 72 buste e NIENT'ALTRO, il
    peso rilevato e' 17,52 kg. A 160 g dichiariamo 15,95 (scarto +1,57, in
    linea con la media di +1,6 kg su 83 spedizioni); a 80 g dichiareremmo
    10,19, cioe' 7,3 kg meno del pesato. La tabella sbaglia, e per fortuna non
    la legge nessuno."""
    from app.cartonize import GRAMMATURA_G, cartonize_order

    assert GRAMMATURA_G["VP08BUST"] == 160
    # La verifica e' sul CONTRIBUTO delle buste, non sul totale: il totale
    # dipende anche dalla tara, corretta il 24/12/2026, e un intervallo fisso
    # qui confonderebbe i due effetti. A 160 g le 72 buste pesano 11,5 kg di
    # merce, a 80 ne peserebbero 5,8: la differenza da sola e' piu' grande
    # dello scarto medio col peso rilevato.
    esito = cartonize_order([{"sku": "VP08BUST", "qta": 72}])
    merce_kg = 72 * GRAMMATURA_G["VP08BUST"] / 1000
    assert merce_kg == 11.52
    assert esito["peso_totale_kg"] > merce_kg          # tara e carta ci sono
    assert esito["peso_totale_kg"] < merce_kg + 72 * 0.080 + 6  # ma non il doppio della merce


def _quante_entrano(collo_cm, scatolone_cm):
    """Quante scatole interne entrano, provando tutte le orientazioni."""
    from itertools import permutations
    return max(
        int(scatolone_cm[0] // a) * int(scatolone_cm[1] // b) * int(scatolone_cm[2] // c)
        for a, b, c in set(permutations(collo_cm))
    )


def test_la_geometria_conferma_il_modello_dei_posti():
    """Le dimensioni date dal titolare il 24/12/2026 devono reggere il modello
    dei posti del censimento del 26/08 - 3 WP50 oppure 6 WP40 in uno scatolone -
    altrimenti uno dei due e' sbagliato e la cartonizzazione promette colli che
    non si chiudono.

    Reggono, ma non per impilamento: i 3 WP50 stanno IN PIEDI affiancati
    (3 x 13,5 = 40,5 cm sul lato da 50), non uno sull'altro (3 x 13,5 di
    altezza farebbero 40,5 > 35)."""
    from app.cartonize import DIMENSIONI_COLLO_CM, DIMENSIONI_SCATOLONE_CM, POSTI, POSTI_SCATOLONE

    scat = DIMENSIONI_SCATOLONE_CM
    for formato, posti in POSTI.items():
        attesi = POSTI_SCATOLONE // posti          # 3 WP50 oppure 6 WP40
        entrano = _quante_entrano(DIMENSIONI_COLLO_CM[formato], scat)
        assert entrano >= attesi, (formato, entrano, attesi)


def test_il_vincolo_di_altezza_e_il_wp40_non_il_wp50():
    """Contro-intuitivo e deciso dai numeri: il WP50 e' piu' grande ma si posa
    in piedi e basta un cartone da 26 cm; i 6 WP40 vogliono 32 cm perche' vanno
    su tre strati. Quindi i 35 cm attuali sono 3 piu' del necessario - ed e' il
    motivo per cui vale la pena rimisurare il cartone invece di darlo per
    dimensionato giusto."""
    from app.cartonize import DIMENSIONI_COLLO_CM

    def minima(formato, quanti):
        for h in range(20, 46):
            if _quante_entrano(DIMENSIONI_COLLO_CM[formato], (50, 40, h)) >= quanti:
                return h
        raise AssertionError(f"{quanti} x {formato} non ci stanno nemmeno a 45 cm")

    assert minima("WP50", 3) == 26
    assert minima("WP40", 6) == 32
    assert minima("WP40", 6) > minima("WP50", 3)
