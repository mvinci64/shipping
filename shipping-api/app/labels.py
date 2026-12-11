"""Etichette collo interno (WP50/WP40) — porting da prototype/cartonize.py.

Una etichetta per ogni scatola interna, con lotto e quantità: è quella che
conta ai fini di tracciabilità (va applicata sulla scatola interna PRIMA di
chiuderla nello scatolone). Lotto/scadenza reali arrivano da
easyfatt.tmovmagazz (ultimo carico per SKU — vedi db.fetch_ultimo_lotto),
non da viscotta.ordini_produzione (miniMRP), che non li ha in campo
strutturato. Senza il dict `lotti` (es. ordini di test via CSV, senza
riscontro in EasyFatt) resta il placeholder da compilare a mano.

Gerarchia visiva decisa col reparto packaging (02/09/2026): cliente e
quantità sono le informazioni che contano per chi fa i colli, quindi in
grande e ben visibili; VISCOTTA e il formato (WP50/WP40) sono un dettaglio,
in piccolo. Il barcode GS1-128 (GTIN da easyfatt.tarticoli.codbarre, non
censito per tutti gli articoli) resta a fondo etichetta ma ridotto, per non
rubare spazio — con lotto/scadenza quando disponibili (AI(01)+AI(17)+AI(10)),
altrimenti col solo GTIN (AI(01)): serve comunque a identificare il
prodotto quando si stampa in anticipo, prima che tutto l'ordine sia stato
prodotto (mostra_lotto=False, vedi sotto).

NON genera l'etichetta scatolone: quella è un riepilogo interno separato,
e non sostituisce comunque l'etichetta ufficiale del corriere (DHL/BRT).
"""
import io


def _payload_gs1_128(gtin13: str, lotto: str, scadenza_iso: str) -> str:
    """AI(01) GTIN-14 + AI(17) scadenza YYMMDD + AI(10) lotto (ultimo AI,
    lunghezza variabile: non serve separatore FNC1 dopo). \xf1 = FNC1."""
    gtin14 = gtin13.rjust(14, "0")
    yy, mm, dd = scadenza_iso.split("-")
    yymmdd = yy[2:] + mm + dd
    return f"\xf101{gtin14}17{yymmdd}10{lotto}"


def _payload_gs1_solo_gtin(gtin13: str) -> str:
    """Solo AI(01) GTIN-14, senza lotto/scadenza — per le etichette stampate
    in anticipo (mostra_lotto=False), quando serve identificare il prodotto
    ma lotto/scadenza non sono ancora affidabili per tutto l'ordine."""
    return f"\xf101{gtin13.rjust(14, '0')}"


def _disegna_barcode_gtin(c, W, margine, gtin: str) -> None:
    """Barcode GS1-128 col solo AI(01) in fondo all'etichetta, più il GTIN
    in chiaro — usato dalle etichette senza lotto/scadenza."""
    from reportlab.lib.units import mm
    from reportlab.graphics.barcode import code128

    bc = code128.Code128(_payload_gs1_solo_gtin(gtin), barHeight=10 * mm, barWidth=0.22 * mm)
    bc.drawOn(c, W - margine - bc.width, 4 * mm)
    c.setFont("Helvetica", 6)
    c.drawRightString(W - margine, 14.5 * mm, f"GTIN {gtin}")


def _tronca_a_larghezza(c, testo: str, font: str, size: float, larghezza_max: float) -> str:
    """Accorcia testo con '…' finché non entra in larghezza_max, al size dato."""
    if c.stringWidth(testo, font, size) <= larghezza_max:
        return testo
    while testo and c.stringWidth(testo + "…", font, size) > larghezza_max:
        testo = testo[:-1]
    return testo + "…"


def _a_capo(c, testo: str, font: str, size: float, larghezza_max: float, righe_max: int) -> list[str]:
    """Spezza testo su più righe (word-wrap) invece di troncarlo subito — c'è
    spazio sotto per un secondo rigo. Oltre righe_max, l'ultimo rigo viene
    troncato con '…' come in _tronca_a_larghezza."""
    parole = testo.split()
    righe: list[str] = []
    corrente = ""
    i = 0
    while i < len(parole):
        parola = parole[i]
        prova = f"{corrente} {parola}".strip()
        if c.stringWidth(prova, font, size) <= larghezza_max:
            corrente = prova
            i += 1
            continue
        if not corrente:
            corrente = parola  # parola singola più larga della riga: forzata comunque
            i += 1
        righe.append(corrente)
        corrente = ""
        if len(righe) == righe_max:
            break
    else:
        if corrente:
            righe.append(corrente)

    if len(righe) == righe_max and i < len(parole):
        resto = " ".join(parole[i:])
        righe[-1] = _tronca_a_larghezza(c, f"{righe[-1]} {resto}", font, size, larghezza_max)
    return righe or [""]


def make_inner_labels_pdf(
    order_number: str,
    cliente: str,
    result: dict,
    lotti: dict | None = None,
    gtins: dict | None = None,
    nomi_prodotto: dict | None = None,
    mostra_lotto: bool = False,
    note_omaggio: list[str] | None = None,
) -> bytes:
    """mostra_lotto=False (default, deciso dall'utente 07/09/2026): lotto e
    scadenza non sono determinabili in modo affidabile (vedi nota su
    easyfatt.tmovmagazz in cartonizzazioni.py), quindi vengono omessi sempre
    dall'etichetta collo — il barcode GS1 resta col solo GTIN. mostra_lotto=
    True resta disponibile per chi lo richiede esplicitamente.

    note_omaggio: colli omaggio/promozione registrati per l'ordine (vedi
    sql/colli_omaggio_manuali.sql) — una pagina in coda per ciascuno, stesso
    formato di labels.make_gift_label_pdf, deciso dall'utente 27/09/2026
    perché escano nella stessa stampa delle altre etichette collo invece che
    con una chiamata separata."""
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    from reportlab.graphics.barcode import code128

    buf = io.BytesIO()
    # 15x10 cm orizzontale — formato della stampante etichette non trasparenti
    # di laboratorio.
    W, H = 150 * mm, 100 * mm
    c = canvas.Canvas(buf, pagesize=(W, H))
    margine = 8 * mm
    larghezza_utile = W - 2 * margine
    colli = [item for carton in result["scatoloni"] for item in carton["contenuto"]]
    for item in colli:
        y = H - 8 * mm
        # riga piccola: VISCOTTA a sinistra, ordine a destra
        c.setFont("Helvetica-Bold", 9)
        c.drawString(margine, y, "VISCOTTA")
        c.setFont("Helvetica", 8)
        c.drawRightString(W - margine, y, f"Ordine {order_number}")
        y -= 11 * mm

        # cliente: l'informazione dominante, font grande — a capo su 2 righe
        # se non entra su una sola, invece di troncare (c'è spazio sotto)
        righe_cliente = _a_capo(c, cliente, "Helvetica-Bold", 22, larghezza_utile, righe_max=2)
        c.setFont("Helvetica-Bold", 22)
        for riga in righe_cliente:
            c.drawString(margine, y, riga)
            y -= 8.5 * mm
        y -= 6.5 * mm if len(righe_cliente) == 1 else 0

        # Collo misto (più SKU nella stessa scatola interna, decisi a mano
        # dal reparto — vedi cartonize.collo_misto_box): una riga SKU+nome+
        # quantità per componente invece del blocco a SKU singolo qui sotto.
        # Niente barcode: non c'è un solo GTIN da rappresentare.
        # Override dell'etichetta (vedi
        # sql/colli_misti_etichetta_override.sql): le paste sfuse dentro
        # il collo sono state confezionate in un prodotto finito (scatola
        # da 9) ed è quello che va presentato a destino, non l'elenco
        # delle paste. Si rende come un collo a SKU singolo — stesso
        # blocco SKU+nome+quantità — senza barcode, perché il GTIN
        # raccolto è quello delle paste, non della scatola.
        if item.get("etichetta"):
            etichetta = item["etichetta"]
            nome_etichetta = (nomi_prodotto or {}).get(etichetta["sku"])
            c.setFont("Helvetica-Bold", 15)
            titolo = f"{etichetta['sku']} ({item['formato']})" if item["formato"] else etichetta["sku"]
            c.drawString(margine, y, titolo)
            y -= 7 * mm
            if nome_etichetta:
                for riga in _a_capo(c, nome_etichetta, "Helvetica", 12, larghezza_utile, righe_max=2):
                    c.setFont("Helvetica", 12)
                    c.drawString(margine, y, riga)
                    y -= 5.5 * mm
            y -= 2 * mm
            c.setFont("Helvetica-Bold", 20)
            c.drawString(margine, y, f"{etichetta['pezzi']} pz")
            # Il barcode torna solo se il collo ha UN SOLO componente ed è
            # proprio lo SKU dell'override: lì il GTIN è davvero quello del
            # prodotto nella scatola (caso reale UNIGROUP ORD-20261104-3532,
            # 08/11/2026: 4 WP50 da 25 CANTS100 invece dei 24+4 automatici,
            # che il barcode ce l'avevano). Con più componenti resta senza,
            # per il motivo detto sopra: non c'è un solo GTIN da stampare.
            componenti = item.get("componenti") or []
            gtin_override = (gtins or {}).get(etichetta["sku"])
            if gtin_override and len(componenti) == 1 and componenti[0]["sku"] == etichetta["sku"]:
                _disegna_barcode_gtin(c, W, margine, gtin_override)
            c.showPage()
            continue

        if item.get("componenti"):
            componenti = item["componenti"]
            c.setFont("Helvetica-Bold", 11)
            # formato None: gruppo sfuso a scatolone forzato (vedi
            # cartonize.collo_misto_box, 01/10/2026) — niente scatola
            # interna, "Collo misto (WP40)" non avrebbe senso qui.
            titolo = f"Collo misto ({item['formato']})" if item["formato"] else "Sfuso"
            c.drawString(margine, y, titolo)
            y -= 7 * mm

            # Font e interlinea dei componenti scelti dinamicamente in base
            # al numero di sapori nel collo: con un font fisso (13pt nome +
            # 20pt pezzi) un collo a 4-5 componenti sforava il fondo pagina
            # (100mm) — caso reale ORD-20260924-6100 (01/10/2026), 5 paste
            # di mandorla in un solo WP40. Si prova dal font più grande
            # finché il totale non entra nello spazio rimasto; il nome
            # resta a capo su 2 righe al massimo (mai troncato con "…":
            # il sapore esatto è l'informazione che conta di più qui).
            margine_inferiore = 8 * mm
            budget_mm = (y - margine_inferiore) / mm
            nomi_componenti = [
                (f"{comp['sku']} — {nomi_prodotto[comp['sku']]}" if (nomi_prodotto or {}).get(comp["sku"]) else comp["sku"])
                for comp in componenti
            ]
            for font_size in (13, 12, 11, 10, 9, 8, 7):
                line_h = font_size * 0.42
                blocco_h = font_size * 0.6
                righe_per_componente = [
                    _a_capo(c, nome, "Helvetica-Bold", font_size, larghezza_utile, righe_max=2)
                    for nome in nomi_componenti
                ]
                totale_mm = sum(len(righe) * line_h + blocco_h + 1.5 for righe in righe_per_componente)
                if totale_mm <= budget_mm or font_size == 7:
                    break

            for comp, righe in zip(componenti, righe_per_componente):
                c.setFont("Helvetica-Bold", font_size)
                for riga in righe:
                    c.drawString(margine, y, riga)
                    y -= line_h * mm
                c.drawString(margine + 4 * mm, y, f"{comp['pezzi']} pz")
                y -= (blocco_h + 1.5) * mm
            c.showPage()
            continue

        # SKU normale, formato (WP50/WP40) piccolo — omesso per gli SKU
        # sfusi (formato None): niente scatola interna, i pezzi riempiono
        # lo scatolone direttamente, l'etichetta mostra solo la quantità.
        c.setFont("Helvetica-Bold", 14)
        c.drawString(margine, y, item["sku"])
        if item["formato"]:
            c.setFont("Helvetica", 9)
            c.drawString(margine + c.stringWidth(item["sku"], "Helvetica-Bold", 14) + 2 * mm, y, f"({item['formato']})")
        y -= 8 * mm

        # nome prodotto: a fianco dello SKU, deve essere chiaro a colpo
        # d'occhio cosa contiene il collo — su una sola riga, troncato con
        # '…' se troppo lungo (mai a capo)
        nome_prodotto = (nomi_prodotto or {}).get(item["sku"])
        if nome_prodotto:
            c.setFont("Helvetica-Bold", 15)
            c.drawString(margine, y, _tronca_a_larghezza(c, nome_prodotto, "Helvetica-Bold", 15, larghezza_utile))
        y -= 9.2 * mm

        # quantità: seconda informazione dominante, font grande
        c.setFont("Helvetica-Bold", 26)
        c.drawString(margine, y, f"{item['pezzi']} pz")
        y -= 11 * mm

        gtin = (gtins or {}).get(item["sku"])
        if mostra_lotto:
            c.setFont("Helvetica-Bold", 14)
            lotto = (lotti or {}).get(item["sku"])
            if lotto:
                c.drawString(margine, y, f"Lotto: {lotto['lotto']}   Scad.: {lotto['scadenza']}")
            else:
                c.drawString(margine, y, "Lotto: __________   Scad.: __________")

            if gtin and lotto and lotto.get("scadenza"):
                payload = _payload_gs1_128(gtin, lotto["lotto"], lotto["scadenza"])
                bc = code128.Code128(payload, barHeight=10 * mm, barWidth=0.22 * mm)
                bc.drawOn(c, W - margine - bc.width, 4 * mm)
                c.setFont("Helvetica", 6)
                c.drawRightString(W - margine, 14.5 * mm, f"GTIN {gtin}")
            else:
                c.setFont("Helvetica", 8)
                c.drawRightString(W - margine, 6 * mm, "GTIN non censito")
        elif gtin:
            # solo prodotto, senza lotto/scadenza — barcode GS1 col solo AI(01)
            _disegna_barcode_gtin(c, W, margine, gtin)
        c.showPage()

    for nota in note_omaggio or []:
        _draw_gift_page(c, W, H, margine, larghezza_utile, order_number, cliente, nota)

    c.save()
    return buf.getvalue()


def _draw_gift_page(c, W, H, margine, larghezza_utile, order_number: str, cliente: str, nota: str | None) -> None:
    """Una pagina di etichetta omaggio/promozione (WP40): cliente, dicitura
    generica e — se registrata via colli_omaggio_manuali — la nota testuale
    libera del reparto (es. "materiale POP", "30 paste assortite
    flowpaccate..."). Condivisa da make_gift_label_pdf (stampa isolata) e
    make_inner_labels_pdf (stampata insieme alle altre etichette collo
    dell'ordine, deciso dall'utente 27/09/2026)."""
    from reportlab.lib.units import mm

    y = H - 8 * mm
    c.setFont("Helvetica-Bold", 9)
    c.drawString(margine, y, "VISCOTTA")
    c.setFont("Helvetica", 8)
    c.drawRightString(W - margine, y, f"Ordine {order_number}")
    y -= 11 * mm

    righe_cliente = _a_capo(c, cliente, "Helvetica-Bold", 22, larghezza_utile, righe_max=2)
    c.setFont("Helvetica-Bold", 22)
    for riga in righe_cliente:
        c.drawString(margine, y, riga)
        y -= 8.5 * mm
    y -= 6.5 * mm if len(righe_cliente) == 1 else 0

    y -= 4 * mm
    c.setFont("Helvetica-Bold", 20)
    c.drawString(margine, y, "OMAGGIO / PROMOZIONE")
    y -= 9 * mm
    c.setFont("Helvetica", 9)
    c.drawString(margine, y, "(WP40)")

    if nota:
        y -= 8 * mm
        c.setFont("Helvetica-Bold", 13)
        for riga in _a_capo(c, nota, "Helvetica-Bold", 13, larghezza_utile, righe_max=4):
            c.drawString(margine, y, riga)
            y -= 6 * mm

    c.showPage()


def make_gift_label_pdf(order_number: str, cliente: str, n_etichette: int = 1, nota: str | None = None) -> bytes:
    """Etichetta collo per omaggi/promozioni (WP40) — generata su richiesta,
    non da una riga d'ordine: niente SKU/pezzi/lotto, solo cliente e la
    dicitura "OMAGGIO/PROMOZIONE" (deciso dall'utente 27/09/2026), più
    l'eventuale nota libera del reparto. Stesso formato fisico (15×10 cm)
    delle altre etichette collo per coerenza in laboratorio. n_etichette
    genera più copie identiche in pagine separate, per il caso di più WP40
    omaggio sullo stesso ordine."""
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    W, H = 150 * mm, 100 * mm
    c = canvas.Canvas(buf, pagesize=(W, H))
    margine = 8 * mm
    larghezza_utile = W - 2 * margine

    for _ in range(n_etichette):
        _draw_gift_page(c, W, H, margine, larghezza_utile, order_number, cliente, nota)
    c.save()
    return buf.getvalue()


def _spezza(c, testo: str, font: str, size: float, larghezza: float) -> list[str]:
    """`testo` diviso in righe che stanno dentro `larghezza`, spezzando sugli
    spazi. Una parola più lunga della riga resta intera e sborda: meglio una
    riga larga di un codice articolo tagliato a metà."""
    righe, corrente = [], ""
    for parola in testo.split(" "):
        prova = f"{corrente} {parola}".strip()
        if corrente and c.stringWidth(prova, font, size) > larghezza:
            righe.append(corrente)
            corrente = parola
        else:
            corrente = prova
    if corrente:
        righe.append(corrente)
    return righe or [""]


def make_carton_summary_labels_pdf(
    order_number: str,
    cliente: str,
    data_consegna: str | None,
    result: dict,
) -> bytes:
    """Etichetta scatolone — riepilogo interno di cosa contiene il collo di
    spedizione (quali WP50/WP40, pesi). NON è l'etichetta ufficiale del
    corriere (quella la emette DHL/BRT sul collo alla creazione della
    spedizione) e non sostituisce le etichette dei singoli WP50/WP40 già
    applicate alle scatole interne. Stesso formato/stampante delle etichette
    collo (15×10 cm orizzontale) per coerenza fisica in laboratorio — una
    pagina per scatolone, nell'ordine di `result["scatoloni"]`."""
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    W, H = 150 * mm, 100 * mm
    c = canvas.Canvas(buf, pagesize=(W, H))
    margine = 8 * mm
    larghezza_utile = W - 2 * margine
    n_tot = result["n_scatoloni"]

    for i, carton in enumerate(result["scatoloni"], 1):
        y = H - 8 * mm
        c.setFont("Helvetica-Bold", 9)
        c.drawString(margine, y, "VISCOTTA")
        c.setFont("Helvetica", 8)
        etichetta_ordine = f"Ordine {order_number}"
        if data_consegna:
            etichetta_ordine += f" — consegna {data_consegna}"
        c.drawRightString(W - margine, y, etichetta_ordine)
        y -= 11 * mm

        righe_cliente = _a_capo(c, cliente, "Helvetica-Bold", 20, larghezza_utile, righe_max=2)
        c.setFont("Helvetica-Bold", 20)
        for riga in righe_cliente:
            c.drawString(margine, y, riga)
            y -= 7.5 * mm
        y -= 5.5 * mm if len(righe_cliente) == 1 else 0

        c.setFont("Helvetica-Bold", 11)
        c.drawString(margine, y, "Contenuto:")
        y -= 6 * mm
        c.setFont("Helvetica", 9)
        for item in carton["contenuto"]:
            # SKU sfusi (formato None): niente scatola interna, riempiono
            # lo scatolone direttamente — nessun "1× WPxx" da mostrare.
            # Colli misti (sku None, formato valorizzato): più SKU nella
            # stessa scatola interna — vedi cartonize.collo_misto_box.
            if item.get("componenti"):
                contenuto_misto = " + ".join(f"{comp['pezzi']}× {comp['sku']}" for comp in item["componenti"])
                # formato None: gruppo sfuso a scatolone forzato (vedi
                # cartonize.collo_misto_box, 01/10/2026) — niente scatola
                # interna da mostrare, stessa dicitura "(sfuso)" degli SKU
                # sfusi singoli.
                descrizione = f"1× {item['formato']}  {contenuto_misto}" if item["formato"] else f"{contenuto_misto}  (sfuso)"
            elif item["formato"]:
                descrizione = f"1× {item['formato']}  {item['sku']}  ({item['pezzi']} pz)"
            else:
                descrizione = f"{item['sku']}  ({item['pezzi']} pz, sfuso)"
            # La descrizione non deve mai invadere la colonna del peso: un
            # collo misto con molti componenti produce una riga lunga, e
            # senza questo controllo le due scritte si sovrappongono e non
            # si legge nessuna delle due (visto su ENOTECA FLAMINIO,
            # 11/12/2026: sette componenti nello stesso gruppo). Quando non
            # ci sta, la descrizione va a capo indentata invece di essere
            # troncata: su un'etichetta di riepilogo interno è peggio
            # perdere un componente che occupare una riga in più.
            peso_testo = f"{item['peso_g'] / 1000:.2f} kg"
            larghezza_peso = c.stringWidth(peso_testo, "Helvetica", 9)
            disponibile = (W - margine) - (margine + 2 * mm) - larghezza_peso - 3 * mm
            righe_descrizione = _spezza(c, descrizione, "Helvetica", 9, disponibile)

            c.drawString(margine + 2 * mm, y, righe_descrizione[0])
            c.drawRightString(W - margine, y, peso_testo)
            y -= 5 * mm
            for continua in righe_descrizione[1:]:
                c.drawString(margine + 6 * mm, y, continua)
                y -= 4.5 * mm

        if i == n_tot and result["non_censiti"]:
            c.setFont("Helvetica-Oblique", 8)
            for nc in result["non_censiti"]:
                c.drawString(margine + 2 * mm, y, f"+ {nc['qta']}× {nc['sku']} (da sistemare a mano)")
                y -= 4.5 * mm

        c.setFont("Helvetica-Bold", 13)
        c.drawString(margine, 22 * mm, f"Peso lordo: {carton['peso_g'] / 1000:.2f} kg")
        c.drawRightString(W - margine, 22 * mm, f"Collo {i}/{n_tot}")

        c.setFont("Helvetica", 7)
        c.drawCentredString(W / 2, 10 * mm, "Riepilogo interno — non sostituisce l'etichetta del corriere")

        c.showPage()
    c.save()
    return buf.getvalue()
