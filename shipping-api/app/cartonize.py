"""Logica di cartonizzazione — porting da prototype/cartonize.py.

Regole (censimento 26/08): scatolone VISCOTTA = 6 posti; WP50 = 2 posti;
WP40 = 1 posto. Ottimizzazione: prima WP50 pieni, resto in WP40; i prodotti
non censiti vengono segnalati come tali.
"""
import math

TARA_SCATOLONE_G = 900        # pesata reale su ORD-20260721-4387 (07/09/2026) — sostituisce il forfait 500g del 04/09
CARTA_RIEMPIMENTO_G = 500      # media di carta da riempimento per scatolone — aggiunta 07/09/2026, prima non contava

POSTI_SCATOLONE = 6
POSTI = {"WP50": 2, "WP40": 1}

# Ingombro esterno in cm (lunghezza, larghezza, altezza) — dato dal titolare il
# 24/12/2026. Qui non serve a cartonizzare: il calcolo dei posti resta quello
# del censimento del 26/08 e non va rifatto sulla geometria. Serve a decidere
# il FORMATO DELLO SCATOLONE, ed e' il dato che mancava per poterlo fare.
#
# Perche' conta: DHL ci fattura il peso VOLUMETRICO, sempre. Su 83 spedizioni di
# ottobre e novembre nessuno scatolone ha mai superato i 14 kg volumetrici col
# peso reale (massimo 11,86), quindi il peso della merce non entra mai in
# fattura — entra il volume del cartone, a 0,4 kg per centimetro di altezza su
# base 50x40.
#
# Cosa dicono queste misure, verificato provando tutte le orientazioni:
#   - 3 x WP50 non si impilano, stanno IN PIEDI affiancati (3 x 13,5 = 40,5 cm
#     sul lato da 50) e bastano 26 cm di altezza;
#   - 6 x WP40 stanno 2 x 3 e richiedono 32 cm: e' LORO il vincolo, non il WP50;
#   - quindi lo scatolone attuale 50x40x35 e' 3 cm piu' alto del necessario, e
#     i WP50 ne riempiono il 52%, i WP40 il 62%. Il resto e' aria pagata.
#   - il formato minimo che regge ENTRAMBI gli schemi e' 44x36x32 (cercato a
#     passo di 1 cm): 10,14 kg volumetrici contro 14,00, cioe' -28%. Sotto si
#     perde un posto, e un posto vale 15,3 kg fatturati.
#
# ⚠️ Non e' una decisione presa: cambiare cartone va valutato dal reparto,
# perche' 44x36x32 lascia 3,5 cm di gioco su un lato e 0,5 sull'altro - poco per
# la carta che impedisce alla merce di ballare. E va fatto INSIEME al problema
# del gonfiamento (dichiariamo 35 cm e ci fatturano 38-39): da soli i due
# effetti si annullano.
DIMENSIONI_COLLO_CM = {
    "WP50": (35.5, 25.5, 13.5),
    "WP40": (31.5, 22.0, 10.5),
}

# Ingombro esterno dello scatolone, quello dichiarato a DHL (le stesse misure
# stanno in DHL_SCATOLONE_*_CM: qui per avere il confronto in un posto solo).
DIMENSIONI_SCATOLONE_CM = (50.0, 40.0, 35.0)

# Costo in posti DIVERSO dal formato, per SKU: un WP50 vale 2 posti qualunque
# cosa contenga, ma non tutti i WP50 ingombrano uguale. MGUS500 (mandorle CON
# GUSCIO da 500 g) ne è il caso: 24 pezzi fanno un WP50 da 12,3 kg che "occupa
# tantissimo spazio e peso" (utente, 18/11/2026), e metterlo in uno scatolone
# da 6 posti lasciandone 4 liberi significa caricare 20 kg su un cartone solo.
# A 4 posti resta vera la regola data dall'utente — il MGUS500 sta da solo con
# UN altro collo, WP50 (4+2) o WP40 (4+1) — e lo scatolone non si riempie oltre.
# Primo ordine reale che lo mostra: OINOKOE ORD-20260613-1046, che a 2 posti
# usciva in 3 scatoloni invece dei 4 reali.
POSTI_PER_SKU = {
    "MGUS500": {"WP50": 4, "WP40": 2},
}

# Righe d'ordine che NON sono merce: non si imballano, non pesano, non sono
# "non censite". Oggi solo il contributo spese di spedizione, che il Portal
# ha iniziato a mettere in riga d'ordine (è a catalogo, attivo, 10,00 € —
# ed è la riga che mancando è costata 12,20 € di contrassegno su BARRA
# DANILO). Senza questo elenco finirebbe fra i non_censiti e il piano del
# giorno mostrerebbe al reparto un falso allarme su una riga contabile.
# `SPEX` è il secondo codice trasporto visto sui documenti (Nobili Egoisti,
# settembre 2025).
SKU_NON_MERCE = frozenset({"SP", "SPEX"})

# L'opposto di SKU_NON_MERCE: materiale di IMBALLO, che non è merce
# dell'ordine ma PESA, e il peso va al corriere.
#
# Le alzate di vetro sono il caso che l'ha reso necessario (ENOTECA
# FLAMINIO, 11/12/2026): le paste di mandorla sono merce dell'ordine, le
# otto alzate in cui vengono presentate no — stanno solo sul documento di
# vendita. Senza questo elenco il collo misto veniva rifiutato ("NATB06
# richiede 8 pezzi ma l'ordine ne ha solo 0") e il peso dichiarato a DHL
# restava indietro di QUATTRO CHILI: 8 × 500 g di vetro contro i 960 g
# delle 48 paste che ci stanno dentro.
#
# Un imballo elencato qui: non viene sottratto dalle righe dell'ordine,
# non viene controllato contro le quantità disponibili, e non finisce fra
# i non censiti — ma la sua grammatura entra nel peso del collo. Va messo
# in un collo misto dall'operatore, perché è lui a sapere quante alzate
# sono entrate davvero.
IMBALLO_SKUS = frozenset({"NATB06", "NATA06"})

# Sfusi che però OCCUPANO posti: pezzi per posto. Uno sfuso di norma riempie
# gli spazi residui senza costare niente (vedi SFUSO_SKUS), e per le torte da
# 200 va bene così. Ma la Torta Caprese da mezzo chilo misura 21×21 cm: tre
# per posto, cioè 18 per scatolone (dato dell'utente, 21/11/2026 su ORIL
# ORD-20260613-4552, che a zero posti usciva in 2 scatoloni invece dei 3
# reali — le 12 torte finivano "gratis" dentro un cartone già pieno di WP40).
# Il costo è sul GRUPPO di pezzi, non sul singolo: ceil(pezzi / 3).
PEZZI_PER_POSTO = {
    "TCAP500IR": 3,
}


def _posti(formato: str | None, sku: str | None, pezzi: int | None = None) -> int:
    """Posti occupati nello scatolone da una scatola interna. Gli sfusi
    (formato None) non occupano posti, tranne quelli in PEZZI_PER_POSTO che
    costano ceil(pezzi / pezzi_per_posto); gli SKU in POSTI_PER_SKU hanno un
    costo proprio, gli altri quello del formato."""
    if formato is None:
        per_posto = PEZZI_PER_POSTO.get(sku or "")
        if per_posto and pezzi:
            return math.ceil(pezzi / per_posto)
    per_sku = POSTI_PER_SKU.get(sku or "")
    if per_sku and formato in per_sku:
        return per_sku[formato]
    return POSTI.get(formato, 0)

# Tara della scatola interna vuota.
#
# Corretta il 24/12/2026 — prima era {"WP50": 200, "WP40": 150}, dal censimento
# del 26/08. Erano **basse**, e il difetto si vedeva da mesi senza che lo
# sapessimo leggere: DHL pesava +1,57 kg di media rispetto a quanto
# dichiaravamo, su 93 spedizioni su 112.
#
# Da dove vengono i valori nuovi: NON da una stima. Sono quelli impliciti nelle
# uniche quattro righe di `viscotta.prodotto_confezione` di cui ci si puo'
# fidare — BRUT150 e CANT200, che si verificano a vicenda perche' hanno
# entrambi i formati e danno la stessa tara. Lo scarto con i nostri era
# costante per formato (114 g su WP40, 178 su WP50) su due prodotti
# indipendenti, che e' il motivo per cui non puo' essere rumore.
#
# E la prova che la correzione colpisce la causa giusta non e' che la media
# scende — una media scende anche per caso — ma che il residuo **smette di
# dipendere dal numero di colli**, che e' la firma di un errore per collo:
#
#     colli interni   scarto prima   dopo
#          1-2            +0,25     +0,01
#          3-5            +1,21     +0,65
#          6-9            +1,65     +0,68
#          10+            +2,21     +0,55
#
# Resta un residuo di ~290 g per SCATOLONE, costante: secondo difetto di altra
# natura (la media della carta da riempimento, la tara dello scatolone, o
# l'arrotondamento del corriere) — da misurare a parte, non da assorbire qui.
#
# Rifare la misura con `scripts/confronto_tara_colli.py`, che ha l'esito del
# 24/12 scritto in testa come termine di paragone.
TARA_COLLO_G = {"WP50": 378, "WP40": 264}

# Sovrappeso confezionamento per singolo pezzo di prodotto (nastro/etichetta
# sulla confezione individuale) — regola confermata dall'utente 04/09/2026.
SOVRAPPESO_CONFEZIONE_G = 6

# Grammatura netta per pezzo — per gli SKU standard è il numero nel codice
# (es. CHMS50 -> 50g); per VP08BUST/BOXOV/SCAT20V08, dove il codice non lo
# esprime, il valore è stato confermato a parte dall'utente 04/09/2026.
# MSAL1KG/CHMS1KG/CANTS1KG/GRM1KG (nuovi formati da 1kg, ciascuno diviso in
# buste da 500g) — censiti dall'utente 09/09/2026, primo ordine reale
# ORD-20260908-9232.
# NATB06 — "Alzata Vetro bassa confezionata con 6 paste di mandorla".
# 500 g e' il peso dell'ALZATA VUOTA, cioe' del solo vetro: le paste che
# contiene stanno gia' nel contenuto del collo misto e non vanno contate
# due volte. Dichiarato dal reparto l'11/12/2026 ("ogni cloche pesa 500 g
# circa"). Il vetro pesa piu' della merce che contiene: otto alzate sono
# 4 kg contro gli 0,96 kg delle 48 paste. E' il motivo per cui un
# prodotto non censito non e' un dettaglio contabile — qui spostava il
# peso dichiarato a DHL di quattro chili.
GRAMMATURA_G = {
    "NATB06": 500,
    "CHMS50": 50, "GRM100": 100, "CANTS100": 100, "CMEN080": 80, "MCIOC080": 80, "MSAL080": 80,
    "MTOST080": 80,
    "MPEL150": 150, "MSGU150": 150, "MPEL200": 200, "MSGU200": 200,
    "TCAP075": 75, "CANT200": 200, "BRUT150": 150,
    "VP08BUST": 160, "BOXOV": 150, "SCAT20V08": 160,
    # SCATC20V08 ("Scatola 8 paste classiche da 20g"): stessa scatola da 8
    # paste di SCAT20V08, cambia solo il contenuto (classiche invece che
    # assortite) — quindi stesso peso e stessa capacità collo, confermato
    # dall'utente 04/12/2026 su SPACCIO DEL PARMIGIANO (ORD-20261130-2151,
    # 12 pezzi). Prima finiva in non_censiti e SPARIVA dal peso della
    # spedizione: il collo ne risultava più leggero di 2,3 kg.
    "SCATC20V08": 160,
    "MSAL1KG": 1000, "CHMS1KG": 1000, "CANTS1KG": 1000, "GRM1KG": 1000,
    # CANT1KG (Cantucci Siciliani Gluten Free da 1 kg): 1 kg netto, dato di
    # miniMRP (base CANT200 × 5), censito su decisione dell'utente il
    # 05/12/2026 — era attivo a portale e fuori censimento, con 6 righe di
    # documento nel 2025 (LA SPESA SFUSA, WUNDERBAR).
    "CANT1KG": 1000,
    # MPEL1KG (Pelata da 1Kg) e MSGU1000 (sgusciata/al Naturale da 1 kg):
    # altri due formati da 1kg, censiti 24/10/2026 — "i chili seguono le
    # scelte fatte per MSAL1KG" (utente), quindi anche la capacità collo.
    # ATTENZIONE: MSGU1000 (sgusciata) è diverso da MGUS500 (con guscio),
    # sigle invertite e prodotti diversi — non confonderli.
    "MPEL1KG": 1000, "MSGU1000": 1000,
    "MCIOC1KG": 1000, "CMEN1KG": 1000,
    "TCAP200SC": 200,
    # Scatole regalo/Natale (SKU confermati 12/09/2026, prima "da confermare"
    # — vedi valutazione-cartonizzazione.md). Qui "grammatura" è il peso
    # dell'intera confezione (non del singolo pasticcino: queste SKU sono
    # vendute come scatola assortita, ogni unità ordinata = una scatola),
    # dato dall'utente: 100g le scatole da 5 pezzi, 200g quelle da 10.
    # La regola 5pz=100g / 10pz=200g vale per TUTTE le regalo/natalizie,
    # Marunetta e Spiritose incluse (confermato dall'utente 24/10/2026);
    # restano pesate a parte solo le scatole da 6 di quelle due ricette,
    # che sono un'altra famiglia di prodotto (SCATM06*, qui sotto).
    "SCATR05A": 100, "SCATRN05A": 100,
    # SCATR08A (scatola da 8 paste, catalogo Pasqua) — censita il 24/12/2026,
    # prima che arrivasse il primo ordine. Non e' un'interpolazione fra i due
    # riferimenti vicini: e' la REGOLA DI FAMIGLIA gia' dichiarata
    # dall'utente il 24/10/2026 (5 pz = 100 g, 10 pz = 200 g, cioe' 20 g a
    # pasta) applicata a un nuovo membro della stessa famiglia, e quei 20 g
    # sono gli stessi gia' censiti per le paste sfuse (GRAMMATURA_G["VP01"]).
    # Il peso del collo NON si scrive: lo calcola `_peso_collo_g` come per
    # tutti gli altri, e viene 1146 g.
    #
    # Il formato e i pezzi per collo sono dichiarati dal titolare, parole sue:
    # «il censimento e' esattamente quello di SCATR05A e SCATR10A, la scatola
    # e' sempre la stessa e tale sara' lo spazio occupato negli scatoloni».
    "SCATR08A": 160,
    # SCATR05A_VP09 (Spiritosa al Rhum) e SCATR05A_VP10 (Spiritosa ad
    # Amarena e Maraschino): stessa scatola da 5 paste di SCATR05A, cambia
    # solo il gusto (monogusto invece che assortita) — quindi stesso peso e
    # stessa capacità collo, come SCATC20V08 verso SCAT20V08. Censite il
    # 05/12/2026 perché il primo ordine reale le aveva già: Le Volpi e
    # L'Uva ORD-20261204-4759, 10 SCATR05A_VP10 che finivano in
    # non_censiti e sparivano dal peso della spedizione.
    "SCATR05A_VP09": 100, "SCATR05A_VP10": 100,
    # I dodici codici monogusto che il Portal sta per aprire agli agenti
    # (annunciati il 04-05/12/2026): dieci buste da 8 paste della famiglia
    # VP08BUST e due scatole da 5 paste delle famiglie SCATR05A/SCATRN05A.
    # Censiti PRIMA dell'attivazione, non al primo ordine: i due monogusto
    # delle Spiritose erano stati annunciati e non censiti, e un ordine in
    # partenza ci ha portato 1,36 kg fuori dal peso dichiarato a DHL
    # (ORD-20261204-4759). Il gusto non cambia il peso della busta.
    "VP08BUST_VP01": 160, "VP08BUST_VP02": 160, "VP08BUST_VP04": 160,
    "VP08BUST_VP05": 160, "VP08BUST_VP08": 160, "VP08BUST_VP14": 160,
    "VP08BUST_VP24": 160, "VP08BUST_VP45": 160, "VP08BUST_VP1245": 160,
    "VP08BUST_VP910": 160,
    "SCATR05A_VP01": 100, "SCATRN05A_VP08": 100,
    "SCATR10A": 200, "SCATRN10A": 200,
    "SCATRM05A": 100, "SCATRS05A": 100,
    "SCATM06M": 180,
    "SCATM06SR": 150, "SCATM06SA": 150,
    # Pasta di mandorla singola, stesso biscotto delle scatole/buste
    # assortite (20 g/pz) — censita 14/09/2026 per il primo collo misto
    # reale, ORD-20260505-4944 (50+50 VP01/VP06 e VP05/VP04 in due WP40).
    "VP01": 20, "VP02": 20, "VP04": 20, "VP05": 20, "VP06": 20,
    # VP08 ("ricoperto al Cioccolato Fondente"), stessa famiglia e peso
    # delle altre paste singole — censita 01/10/2026, primo ordine reale
    # con VP08 IMPORT-DMLAB-20260923-01 (100 VP01 + 100 VP08).
    "VP08": 20,
    # Stessa Torta Caprese di TCAP200SC, formato da 500g — TCAP500IR
    # ("confezione con ruoto") confermato dall'utente 14/09/2026 stesso
    # peso di TCAP500SC (500gr esplicito nel nome prodotto), cambia solo
    # la confezione (in ruoto invece che scatola).
    "TCAP500SC": 500, "TCAP500IR": 500,
    # SCAT20V16, stessa famiglia di SCAT20V08 ma formato più grande —
    # trattato come sfuso (etichetta generica, come le Torte da 500) su
    # richiesta dell'utente 27/09/2026, peso confermato a parte (320 g/pz).
    "SCAT20V16": 320,
    # CIOCCM40SC (Barretta di Cioc Fondente, 40g a pezzo come da codice) e
    # MGUS500 (Mandorle Pizzuta d'Avola con Guscio, 500g a confezione,
    # stessa convenzione delle scatole regalo/Natale sopra) — censiti
    # dall'utente 04/10/2026 per i primi colli misti reali su ORD-20260611-1104
    # (CAPSULA CAFFE') e ORD-20260720-2056 (NERO 65). CIOCCM80SC, stessa
    # famiglia di barrette, formato da 80g — stessa regola (numero nel
    # codice = grammi a pezzo), confermata dall'utente lo stesso giorno.
    "CIOCCM40SC": 40, "MGUS500": 500, "CIOCCM80SC": 80,
    # VP09/VP10, nuove paste di mandorla — NON la stessa grammatura delle
    # altre (20g): confermato dall'utente 07/10/2026 a 25g/pz, primo ordine
    # reale IMPORT-DMLAB-20260617-01-B (DROGHERIA CIRLA).
    "VP09": 25, "VP10": 25,
    # VP11/VP12, stessa famiglia e stessa grammatura di VP09 ("sono come
    # VP09", utente 24/10/2026) — 25 g/pz, non i 20 g delle paste più
    # vecchie. Primi ordini reali ORD-20260930-4454 (VP12) e
    # ORD-20260505-5931 (VP11+VP12).
    "VP11": 25, "VP12": 25,
    # MCIOC20 (mandorla ricoperta di cioccolato, singola) — 20 g/pz dalla
    # distinta base del miniMRP (8 g di mandorla pelata più cioccolato,
    # zucchero a velo, fior di sale, cacao), comunicata il 17/11/2026.
    # Stessa grammatura delle paste VP01-VP06, capacità collo diversa.
    "MCIOC20": 20,
}

# SKU "sfusi": niente scatola interna WP40/WP50, i pezzi riempiono
# direttamente lo spazio residuo dello scatolone (nessuna tara scatola
# interna nel peso, nessun posto occupato nello scatolone). L'etichetta
# collo per questi SKU mostra solo la quantità, senza formato — deciso
# dall'utente 11/09/2026 per TCAP200SC, esteso alle scatole regalo/Natale
# il 12/09/2026. Primi ordini reali: ORD-20260908-6587, ORD-20260505-4944.
# NOTA (19/10/2026 -> 24/10/2026): le scatole regalo/natalizie assortite
# (SCATR05A/SCATR10A/SCATRN05A/SCATRN10A) NON sono più sfuse — vanno in
# WP40 da 6 scatole, vedi PEZZI_PER_COLLO. Restano sfuse solo le scatole
# da 6 Marunetta/Spiritose e le torte.
SFUSO_SKUS = {
    "TCAP200SC", "TCAP500SC", "TCAP500IR",
    "SCATM06M", "SCATM06SR", "SCATM06SA",
    "SCAT20V16",
}


def _peso_collo_g(sku: str, formato: str, pezzi: int) -> int:
    """peso = grammatura netta * pezzi + sovrappeso confezione * pezzi + tara scatola interna."""
    return pezzi * (GRAMMATURA_G[sku] + SOVRAPPESO_CONFEZIONE_G) + TARA_COLLO_G[formato]


def _peso_sfuso_g(sku: str, pezzi: int) -> int:
    """peso = grammatura netta * pezzi + sovrappeso confezione * pezzi — niente tara, non c'è scatola interna."""
    return pezzi * (GRAMMATURA_G[sku] + SOVRAPPESO_CONFEZIONE_G)


# sku: {formato: pezzi} — quanti pezzi entrano in ogni formato di scatola interna (censimento 26/08).
PEZZI_PER_COLLO = {
    "CHMS50":    {"WP50": 24, "WP40": 12},
    "GRM100":    {"WP50": 24, "WP40": 12},
    "CANTS100":  {"WP50": 24, "WP40": 12},
    "CMEN080":   {"WP50": 24, "WP40": 12},
    "MCIOC080":  {"WP50": 24, "WP40": 12},
    # CIOCCM80SC (Barretta di Cioc Fondente 80g) — stesso forfait 24/12 dei
    # prodotti standard da 80g (CMEN080/MCIOC080), confermato dall'utente
    # 13/10/2026 sul primo ordine reale con questo SKU (UNIGROUP,
    # ORD-20260928-3067, 24 pz → 1 WP50 pieno).
    "CIOCCM80SC": {"WP50": 24, "WP40": 12},
    # CIOCCM40SC (Barretta di Cioc Fondente 40g) — capacità propria,
    # confermata dall'utente 19/10/2026 sul primo ordine reale con questo
    # SKU (STREGATE TEA SHOP, ORD-20260613-9021, 36 pz → 1 WP50 pieno).
    "CIOCCM40SC": {"WP50": 36, "WP40": 24},
    # MSAL080 entra più fitto degli altri prodotti da 80g: capacità propria,
    # non il forfait 24/12 condiviso col resto del gruppo — confermato
    # dall'utente 09/09/2026 (36 pezzi pieni un WP50, 24 pieni un WP40).
    "MSAL080":   {"WP50": 36, "WP40": 24},
    # MTOST080 (Mandorla Pizzuta d'Avola Sgusciata Naturale Tostata 80 g) —
    # censito il 12/11/2026 su indicazione dell'utente: "esattamente come
    # quello che funziona per MSAL080", quindi la capacità fitta 36/24 e non
    # il forfait 24/12 degli altri prodotti da 80 g. ATTENZIONE: la riga
    # scritta in viscotta.prodotto_confezione da miniMRP lo stesso giorno
    # dice 24/12, perché in quella tabella MSAL080 è rimasto al forfait
    # (la correzione del 09/09/2026 è stata fatta solo qui). La tabella non
    # è letta da questo modulo — vedi sql/anagrafica_configurazioni.sql,
    # Fase 1 — ma le due fonti vanno riallineate.
    "MTOST080":  {"WP50": 36, "WP40": 24},
    "MPEL150":   {"WP50": 24, "WP40": 12},
    "MSGU150":   {"WP50": 24, "WP40": 12},
    "MPEL200":   {"WP50": 24, "WP40": 12},
    "MSGU200":   {"WP50": 24, "WP40": 12},
    "TCAP075":   {"WP50": 12, "WP40": 6},
    "CANT200":   {"WP50": 12, "WP40": 6},
    "BRUT150":   {"WP50": 12, "WP40": 6},
    # VP08BUST: resta al censimento del 26/08 (12 per WP50, 6 per WP40).
    # Il 12/11/2026 DITTA LEONARDI (ORD-20260930-4454) ha chiesto 8/WP50 e
    # 4/WP40 perché in quelle buste c'erano i pupazzetti, più ingombranti:
    # è un'ECCEZIONE DI QUELL'ORDINE, registrata come collo misto manuale
    # (sql/colli_misti_manuali.sql), non una capacità nuova dello SKU.
    "VP08BUST":  {"WP50": 12, "WP40": 6},
    "VP08BUST_VP01":   {"WP50": 12, "WP40": 6},
    "VP08BUST_VP02":   {"WP50": 12, "WP40": 6},
    "VP08BUST_VP04":   {"WP50": 12, "WP40": 6},
    "VP08BUST_VP05":   {"WP50": 12, "WP40": 6},
    "VP08BUST_VP08":   {"WP50": 12, "WP40": 6},
    "VP08BUST_VP14":   {"WP50": 12, "WP40": 6},
    "VP08BUST_VP24":   {"WP50": 12, "WP40": 6},
    "VP08BUST_VP45":   {"WP50": 12, "WP40": 6},
    "VP08BUST_VP1245": {"WP50": 12, "WP40": 6},
    "VP08BUST_VP910":  {"WP50": 12, "WP40": 6},
    "BOXOV":     {"WP40": 6},
    "SCAT20V08": {"WP40": 6},
    "SCATC20V08": {"WP40": 6},
    # Scatole regalo/natalizie assortite: 6 scatole per WP40, niente WP50
    # — confermato dall'utente 24/10/2026, stessa regola per tutte e
    # quattro indipendentemente da regalo/natalizia e da 5/10 paste.
    # Prima erano trattate come sfuse (un'unica riga con tutti i pezzi):
    # un cliente con 12 scatole deve invece ricevere DUE colli, quindi due
    # etichette — caso reale ENOTECA INCONTRI DIVINI (STAMERRA),
    # IMPORT-DMLAB-20260713-01, con 12 SCATRN05A e 12 SCATRN10A.
    "SCATR05A":  {"WP40": 6},
    # SCATR08A: stessa scatola, stesso ingombro — dichiarato dal titolare il
    # 24/12/2026 («la scatola e' sempre la stessa e tale sara' lo spazio
    # occupato negli scatoloni»), non dedotto da noi.
    "SCATR08A":  {"WP40": 6},
    "SCATR05A_VP09": {"WP40": 6},
    "SCATR05A_VP10": {"WP40": 6},
    # Monogusto in attesa di attivazione a portale: stessa capacità della
    # famiglia di cui sono varianti (vedi GRAMMATURA_G qui sopra).
    "SCATR05A_VP01": {"WP40": 6},
    "SCATRN05A_VP08": {"WP40": 6},
    "SCATR10A":  {"WP40": 6},
    "SCATRN05A": {"WP40": 6},
    "SCATRN10A": {"WP40": 6},
    # SCATRM05A (Regalo 5 Marunetta) e SCATRS05A (Natale 5 Spiritose):
    # attive in catalogo ma mai censite, finivano tra i "non censiti" al
    # primo ordine — aggiunte 24/10/2026 con la stessa regola delle altre
    # regalo/natalizie, prima che arrivi un ordine a bloccarsi.
    "SCATRM05A": {"WP40": 6},
    "SCATRS05A": {"WP40": 6},
    # MSAL1KG: configurazione ideale precisata dall'utente 15/09/2026 —
    # solo WP40 (niente WP50), 2 unità da 1kg (= 4 buste da 500g, ~2kg) a
    # collo, capacità propria diversa dagli altri tre formati da 1kg.
    "MSAL1KG":   {"WP40": 2},
    # MPEL1KG/MSGU1000: stessa scelta di MSAL1KG, confermata dall'utente
    # 24/10/2026 ("i chili seguono le scelte fatte per MSAL1KG").
    "MPEL1KG":   {"WP40": 2},
    "MSGU1000":  {"WP40": 2},
    # MGUS500 (Mandorle con Guscio, 500g): 24 per WP50 dato dall'utente
    # 24/10/2026. Il valore WP40 (12) è la metà per convenzione, non una
    # pesata: serve solo se un giorno si ordina una quantità che non
    # riempie un WP50 — con i 24 pz del primo ordine reale
    # (ORD-20260613-1046) esce esattamente un WP50 pieno e non si usa.
    "MGUS500":   {"WP50": 24, "WP40": 12},
    # MCIOC1KG/CMEN1KG: stessa capacità propria di MSAL1KG (solo WP40, 2
    # unità da 1kg a collo) — confermato dall'utente 20/10/2026, primo
    # ordine reale STREGATE TEA SHOP (ORD-20261019-8334).
    "MCIOC1KG":  {"WP40": 2},
    "CMEN1KG":   {"WP40": 2},
    "CHMS1KG":   {"WP50": 2, "WP40": 1},
    "CANTS1KG":  {"WP50": 2, "WP40": 1},
    # CANT1KG: stessa capacità dei fratelli da 1 kg di prodotto da forno
    # (CHMS1KG/CANTS1KG/GRM1KG), non quella della famiglia mandorle
    # (MSAL1KG e compagnia stanno a 2 per WP40 e niente WP50).
    "CANT1KG":   {"WP50": 2, "WP40": 1},
    "GRM1KG":    {"WP50": 2, "WP40": 1},
    # Pasta di mandorla singola (VP01/VP02/VP04/VP05/VP06/VP08/VP09/VP10):
    # capacità aggiornata dall'utente 19/10/2026 a 50 pz/WP40, 100 pz/WP50
    # per tutta la famiglia VPnn (prima solo 100 pz/WP40, niente WP50 —
    # vedi ORD-20260611-1104/ORD-20260720-2056 per i primi colli misti
    # manuali pre-censimento). Resta comunque possibile registrare un
    # collo misto quando in uno stesso WP40/WP50 vanno mescolati più
    # sapori invece di un solo SKU.
    "VP01": {"WP50": 100, "WP40": 50}, "VP02": {"WP50": 100, "WP40": 50},
    "VP04": {"WP50": 100, "WP40": 50}, "VP05": {"WP50": 100, "WP40": 50},
    "VP06": {"WP50": 100, "WP40": 50}, "VP08": {"WP50": 100, "WP40": 50},
    "VP09": {"WP50": 100, "WP40": 50}, "VP10": {"WP50": 100, "WP40": 50},
    "VP11": {"WP50": 100, "WP40": 50}, "VP12": {"WP50": 100, "WP40": 50},
    # MCIOC20: 250 pezzi riempiono un solo WP50 — dato dall'utente
    # 17/11/2026 sul primo ordine reale con questo SKU (NOBILI EGOISTI,
    # ORD-20261112-9744, uscita 25/11: 250 pz = 1 WP50 esatto). Entra molto
    # più fitto delle paste VP, che pure pesano 20 g/pz (100 per WP50).
    # Il valore WP40 (125) è la metà per convenzione, non una pesata —
    # come per MGUS500: serve solo se un giorno si ordina una quantità che
    # non riempie un WP50.
    "MCIOC20":   {"WP50": 250, "WP40": 125},
}

# sku: {formato: (pezzi, peso_g)} — peso ricalcolato dalla formula sopra,
# non più un numero pesato/derivato a mano per ogni riga.
CONFEZIONI = {
    sku: {fmt: (pz, _peso_collo_g(sku, fmt, pz)) for fmt, pz in formati.items()}
    for sku, formati in PEZZI_PER_COLLO.items()
}


def cartonize_line(sku: str, qta: int):
    """Riga d'ordine → lista di scatole interne [(formato, pezzi, peso_g)].
    Per gli SKU sfusi (vedi SFUSO_SKUS) formato è None: niente scatola
    interna, un'unica riga con tutti i pezzi dell'ordine."""
    if sku in SFUSO_SKUS:
        return [(None, qta, _peso_sfuso_g(sku, qta))]
    conf = CONFEZIONI.get(sku)
    if conf is None:
        return None
    boxes = []
    resto = qta
    if "WP50" in conf:
        pezzi50, peso50 = conf["WP50"]
        n50 = resto // pezzi50
        boxes += [("WP50", pezzi50, peso50)] * n50
        resto -= n50 * pezzi50
    pezzi40, peso40 = conf["WP40"]
    tara40 = TARA_COLLO_G["WP40"]
    n40 = math.ceil(resto / pezzi40) if resto else 0
    for i in range(n40):
        pezzi_in_box = min(pezzi40, resto)
        peso = peso40 if pezzi_in_box == pezzi40 else round(tara40 + (peso40 - tara40) * pezzi_in_box / pezzi40)
        boxes.append(("WP40", pezzi_in_box, peso))
        resto -= pezzi_in_box
    return boxes


def pack_cartons(boxes):
    """Scatole interne → scatoloni (first-fit, WP50 prima). Gli SKU sfusi
    (fmt None) non occupano posti: riempiono lo scatolone corrente dopo
    aver piazzato le scatole interne WP50/WP40. boxes è una lista di
    4-tuple (fmt, sku, pezzi, peso), 5-tuple con componenti per i colli
    misti (sku è None in quel caso — vedi collo_misto_box) o 6-tuple con
    in coda l'override dell'etichetta (vedi
    sql/colli_misti_etichetta_override.sql)."""
    cartons = []
    # Ordinati per posti DECRESCENTI usando il costo reale (_posti), non quello
    # del formato: un MGUS500 da 4 posti va piazzato prima dei WP50 da 2,
    # altrimenti il first-fit gli trova solo scatoloni già troppo pieni.
    for box in sorted(boxes, key=lambda b: -_posti(b[0], b[1], b[2])):
        fmt, sku, pezzi, peso = box[:4]
        componenti = box[4] if len(box) > 4 else None
        etichetta = box[5] if len(box) > 5 else None
        posti = _posti(fmt, sku, pezzi)
        target = next(
            (c for c in cartons if c["posti_usati"] < POSTI_SCATOLONE and c["posti_usati"] + posti <= POSTI_SCATOLONE),
            None,
        )
        if target is None:
            target = {"posti_usati": 0, "contenuto": [], "peso_g": TARA_SCATOLONE_G + CARTA_RIEMPIMENTO_G}
            cartons.append(target)
        target["posti_usati"] += posti
        entry = {"formato": fmt, "sku": sku, "pezzi": pezzi, "peso_g": peso}
        if componenti:
            entry["componenti"] = componenti
        if etichetta:
            entry["etichetta"] = etichetta
        target["contenuto"].append(entry)
        target["peso_g"] += peso
    return cartons


def _etichetta_di(collo_misto: dict) -> dict | None:
    """Override dell'etichetta di un collo misto, se registrato: lo SKU e
    la quantità da stampare al posto di "Collo misto" con l'elenco dei
    componenti. Serve quando le paste sfuse del contenuto sono state
    confezionate in un prodotto finito (scatola da 9) che è ciò che va
    presentato a destino — vedi sql/colli_misti_etichetta_override.sql.
    Non entra nel calcolo del peso: quello resta sui componenti reali."""
    sku = collo_misto.get("etichetta_sku")
    pezzi = collo_misto.get("etichetta_pezzi")
    if sku and pezzi:
        return {"sku": sku, "pezzi": pezzi}
    return None


def collo_misto_box(formato: str | None, componenti: list[dict], etichetta: dict | None = None) -> tuple:
    """Costruisce un box 'misto' pronto per pack_cartons: più SKU nella
    stessa scatola interna, peso somma dei componenti (stessa formula di
    _peso_collo_g). componenti: [{"sku": ..., "pezzi": ...}, ...]. Ogni sku
    deve avere un peso noto in GRAMMATURA_G — KeyError esplicito altrimenti
    (niente peso indovinato per una spedizione DHL reale).

    formato=None: gruppo SFUSO (niente scatola interna, niente tara, zero
    posti occupati — stesso trattamento di SFUSO_SKUS), per un collo misto
    "a scatolone forzato" (vedi sql/colli_misti_manuali_sfuso_indice.sql,
    01/10/2026): un gruppo di pezzi sfusi che l'operatore vuole piazzare in
    uno scatolone specifico invece di lasciarlo alla cartonizzazione
    automatica."""
    peso = sum(c["pezzi"] * (GRAMMATURA_G[c["sku"]] + SOVRAPPESO_CONFEZIONE_G) for c in componenti)
    if formato is not None:
        peso += TARA_COLLO_G[formato]
    pezzi_totali = sum(c["pezzi"] for c in componenti)
    return (formato, None, pezzi_totali, peso, componenti, etichetta)


def cartonize_order(rows, colli_misti: list[dict] | None = None, kit_senza_distinta: set[str] | None = None):
    """Righe di un ordine (dict con sku, qta) → risultato completo.
    kit_senza_distinta (opzionale): SKU che il miniMRP non esplode perché
    senza distinta base (vedi db.fetch_kit_senza_distinta) — qui non
    cambiano la cartonizzazione, finiscono in "kit_senza_distinta" perché
    chi stampa li segnali: due di loro (SCATRM05A, SCATRS05A) sono censiti
    in CONFEZIONI, quindi altrimenti il piano uscirebbe pulito e il reparto
    imballerebbe una scatola che in produzione non è mai stata riempita.
    colli_misti (opzionale): colli WP40/WP50 con più SKU decisi a mano
    dall'operatore (vedi sql/colli_misti_manuali.sql), ciascuno
    {"formato": ..., "componenti": [{"sku": ..., "pezzi": ...}, ...]}. Le
    quantità già assegnate a un collo misto vengono sottratte dalle righe
    prima della cartonizzazione automatica, così non finiscono duplicate
    né segnalate come non censite."""
    colli_misti = colli_misti or []
    consumo: dict[str, int] = {}
    for cm in colli_misti:
        for comp in cm["componenti"]:
            # L'imballo (IMBALLO_SKUS) non si consuma dalle righe: non è
            # merce dell'ordine. Pesa e basta.
            if comp["sku"].strip().upper() in IMBALLO_SKUS:
                continue
            consumo[comp["sku"]] = consumo.get(comp["sku"], 0) + comp["pezzi"]

    # Le righe non merce (vedi SKU_NON_MERCE) escono di scena subito: non
    # vanno imballate né segnalate, e non devono consumare un collo misto.
    rows = [r for r in rows if r["sku"].strip().upper() not in SKU_NON_MERCE]

    # Quantità con la virgola: `int(float(...))` TRONCA, quindi una riga da
    # 0,3 diventa 0 e spariscee senza lasciare traccia — il collo pesa più
    # del dichiarato e lo scopre la bilancia di DHL. Non sappiamo
    # rappresentare mezzo pezzo (il peso è per pezzo intero), ma il guasto
    # non è non saperlo: è non dirlo. Qui la frazione viene segnalata e
    # l'intero troncato resta quello di prima, così niente cambia nei pesi
    # già visti e il reparto legge l'avviso. Caso che lo renderà reale: il
    # formato da 500 g che oggi viaggia sotto BRUT1KG (0,3 kg su BAR IEZZI,
    # 0,5 MSAL1KG su SPIZZICHIAMO) — nasce in EasyFatt, non ancora negli
    # ordini del Portal.
    frazioni = [
        {
            "sku": r["sku"].strip(),
            "qta": float(r["qta"]),
            "pezzi_considerati": int(float(r["qta"])),
        }
        for r in rows
        if float(r["qta"]) != int(float(r["qta"]))
    ]

    disponibile: dict[str, int] = {}
    for r in rows:
        sku = r["sku"].strip()
        disponibile[sku] = disponibile.get(sku, 0) + int(float(r["qta"]))
    for sku, qta_richiesta in consumo.items():
        if qta_richiesta > disponibile.get(sku, 0):
            raise ValueError(
                f"Collo misto: {sku} richiede {qta_richiesta} pezzi ma l'ordine ne ha solo {disponibile.get(sku, 0)}"
            )

    boxes, non_censiti = [], []
    consumo_rimanente = dict(consumo)
    for r in rows:
        sku, qta = r["sku"].strip(), int(float(r["qta"]))
        # se lo stesso sku è su più righe, il prelievo si spalma tra le
        # righe nell'ordine in cui compaiono, senza sottrarlo più volte
        prelievo = min(qta, consumo_rimanente.get(sku, 0))
        consumo_rimanente[sku] = consumo_rimanente.get(sku, 0) - prelievo
        qta_residua = qta - prelievo
        if qta_residua <= 0:
            continue
        line_boxes = cartonize_line(sku, qta_residua)
        if line_boxes is None:
            non_censiti.append({"sku": sku, "qta": qta_residua})
        else:
            boxes += [(fmt, sku, pezzi, peso) for fmt, pezzi, peso in line_boxes]

    # Colli "a scatolone forzato" (scatolone_indice valorizzato): gruppi
    # sfusi (formato None) oppure scatole interne WP50/WP40 che l'operatore
    # vuole in uno scatolone preciso — serve anche per fondere due
    # scatoloni del risultato automatico in uno (caso reale ALIMENTAZIONE
    # B.M. di Bergomas, ORD-20260628-7898, 09/11/2026: 2 e 3 uniti):
    # non entrano nel first-fit automatico di pack_cartons, vengono inseriti
    # a colpo sicuro nello scatolone indicato dall'operatore DOPO che gli
    # altri colli (automatici + misti normali) hanno già determinato quanti
    # scatoloni servono — l'operatore ha verificato fisicamente che ci
    # stanno, anche se l'algoritmo li considererebbe "pieni" per posti.
    colli_misti_forzati = [cm for cm in colli_misti if cm.get("scatolone_indice")]
    for cm in colli_misti:
        if cm not in colli_misti_forzati:
            boxes.append(collo_misto_box(cm["formato"], cm["componenti"], _etichetta_di(cm)))

    cartons = pack_cartons(boxes)

    for cm in colli_misti_forzati:
        indice = cm["scatolone_indice"] - 1
        while len(cartons) <= indice:
            cartons.append({"posti_usati": 0, "contenuto": [], "peso_g": TARA_SCATOLONE_G + CARTA_RIEMPIMENTO_G})
        formato = cm.get("formato")
        _, _, pezzi_totali, peso, componenti, etichetta = collo_misto_box(
            formato, cm["componenti"], _etichetta_di(cm)
        )
        entry = {
            "formato": formato, "sku": None, "pezzi": pezzi_totali,
            "peso_g": peso, "componenti": componenti,
        }
        if etichetta:
            entry["etichetta"] = etichetta
        cartons[indice]["contenuto"].append(entry)
        cartons[indice]["peso_g"] += peso
        # Con un formato (WP50/WP40) il collo forzato è una scatola interna
        # vera: occupa il suo posto e ha la sua tara (la mette
        # collo_misto_box). I posti possono così superare POSTI_SCATOLONE —
        # è il senso del forzamento: l'operatore ha verificato fisicamente
        # che ci sta, e il peso deve restare quello reale per DHL.
        cartons[indice]["posti_usati"] += _posti(formato, None)

    return {
        "scatoloni": cartons,
        "n_scatoloni": len(cartons),
        # mai negativo: un collo forzato può portare lo scatolone oltre i 6 posti
        "posti_liberi_ultimo": max(0, POSTI_SCATOLONE - cartons[-1]["posti_usati"]) if cartons else 0,
        "peso_totale_kg": round(sum(c["peso_g"] for c in cartons) / 1000, 2),
        "non_censiti": non_censiti,
        # Righe con quantità non intera: la frazione è stata troncata e NON
        # è imballata né pesata (vedi sopra).
        "quantita_frazionarie": frazioni,
        "kit_senza_distinta": [
            {"sku": sku, "qta": qta}
            for sku, qta in sorted(
                (r["sku"].strip(), int(float(r["qta"]))) for r in rows
                if r["sku"].strip() in (kit_senza_distinta or set())
            )
        ],
    }
