"""Dashboard interattiva su Telegram: un solo messaggio con pulsanti che si aggiorna sul posto.

/menu apre la dashboard. Ogni pulsante porta un codice breve (massimo 64 byte, limite di Telegram)
nella forma «d|vista|argomento|pagina». Il servizio modifica lo stesso messaggio invece di
scriverne uno nuovo, cosi' la chat resta pulita. I contenuti sono gli stessi dei comandi testuali:
la dashboard chiama la stessa funzione esegui_comando, quindi non ci sono due versioni dei dati.

Le azioni che cambiano il registro (ignorare un segnale, momentum, limite) chiedono conferma o
mostrano subito il nuovo valore. Acquisti e vendite restano comandi scritti (/compra, /vendi),
perche' richiedono il prezzo eseguito sul broker.
"""
from datetime import datetime

LIMITE_PAGINA = 3500
MASSIMO_SIMBOLI = 12

VISTE = {
    "stato": ("📊 Stato", "/stato"),
    "segnali": ("🔔 Segnali", "/segnali"),
    "conto": ("💶 Conto", "/conto"),
    "port": ("📁 Portafogli", "/portafoglio"),
    "stat": ("📈 Statistiche", "/statistiche"),
    "riep": ("🗒 Riepilogo", "/riepilogo"),
}


def codice(vista, argomento="", pagina=0):
    dati = f"d|{vista}|{argomento}|{pagina}"
    return dati if len(dati.encode()) <= 64 else f"d|{vista}||0"


def pulsante(testo, vista, argomento="", pagina=0):
    return {"text": testo, "callback_data": codice(vista, argomento, pagina)}


def leggi_codice(dati):
    parti = (dati or "").split("|")
    if len(parti) != 4 or parti[0] != "d":
        return "home", "", 0
    try:
        pagina = max(0, int(parti[3]))
    except ValueError:
        pagina = 0
    return parti[1] or "home", parti[2], pagina


def pagine(testo, limite=LIMITE_PAGINA):
    from servizio import dividi
    return dividi(testo or "—", limite) or ["—"]


def navigazione(vista, argomento, pagina, totale, indietro=("⬅️ Menu", "home", "")):
    righe = []
    if totale > 1:
        riga = []
        if pagina > 0:
            riga.append(pulsante("◀️", vista, argomento, pagina-1))
        riga.append(pulsante(f"{pagina+1}/{totale}", vista, argomento, pagina))
        if pagina < totale-1:
            riga.append(pulsante("▶️", vista, argomento, pagina+1))
        righe.append(riga)
    righe.append([pulsante(indietro[0], indietro[1], indietro[2]), pulsante("🔄 Aggiorna", vista, argomento, pagina)])
    return righe


def tastiera(righe):
    return {"inline_keyboard": righe}


def con_pie(testo, adesso):
    return f"{testo}\n\n— aggiornato {datetime.fromtimestamp(adesso).strftime('%H:%M:%S')}"


def vista_paginata(testo, vista, argomento, pagina, adesso, extra=(), indietro=("⬅️ Menu", "home", "")):
    parti = pagine(testo)
    pagina = min(pagina, len(parti)-1)
    titolo = f"{pagina+1}/{len(parti)} · " if len(parti) > 1 else ""
    return dict(testo=con_pie(titolo + parti[pagina], adesso),
                tastiera=tastiera(list(extra) + navigazione(vista, argomento, pagina, len(parti), indietro)))


def home(m, adesso, esegui):
    stato = esegui(m, "/stato", adesso) or ""
    da_valutare = m.diario.db.execute("""SELECT id, simbolo FROM segnali WHERE giorno=? AND manuale='da valutare'
        AND avvisato=1 ORDER BY segnale DESC LIMIT 3""", (datetime.fromtimestamp(adesso).date().isoformat(),)).fetchall()
    righe = ["TradeBot · dashboard", "", stato]
    if da_valutare:
        righe += ["", "Da valutare: " + ", ".join(f'#{r["id"]} {r["simbolo"]}' for r in da_valutare)]
    bottoni = [
        [pulsante(*_voce("stato")), pulsante(*_voce("segnali"))],
        [pulsante(*_voce("conto")), pulsante(*_voce("port"))],
        [pulsante(*_voce("stat")), pulsante(*_voce("riep"))],
        [pulsante("🔎 Titoli: trend, notizie, grafico", "simboli")],
        [pulsante("⚙️ Impostazioni", "imp"), pulsante("🔄 Aggiorna", "home")],
    ]
    return dict(testo=con_pie("\n".join(righe), adesso), tastiera=tastiera(bottoni))


def _voce(chiave):
    return VISTE[chiave][0], chiave


def simboli(m, adesso):
    """Titoli utili da consultare: segnali di oggi, posizioni aperte dei conti, poi le azioni USA della lista."""
    db = m.diario.db
    oggi = datetime.fromtimestamp(adesso).date().isoformat()
    elenco = [r[0] for r in db.execute("SELECT simbolo FROM segnali WHERE giorno=? ORDER BY segnale DESC", (oggi,))]
    try:
        elenco += [r[0] for r in db.execute("SELECT simbolo FROM conto_operazioni WHERE stato='aperta'")]
    except Exception:
        pass
    elenco += [s.simbolo for s in m.lista if getattr(s, "tipo", "") == "azione" and "." not in s.simbolo]
    visti = []
    for s in elenco:
        if s and s not in visti:
            visti.append(s)
    return visti[:MASSIMO_SIMBOLI]


def vista_simboli(m, adesso):
    elenco = simboli(m, adesso)
    righe = [elenco[i:i+3] for i in range(0, len(elenco), 3)]
    bottoni = [[pulsante(s, "sim", s) for s in riga] for riga in righe]
    bottoni.append([pulsante("⬅️ Menu", "home"), pulsante("🔄 Aggiorna", "simboli")])
    testo = ("Scegli un titolo. In cima i segnali di oggi e le posizioni aperte dei conti.\n"
             "Per un simbolo fuori elenco scrivi /trend SIMBOLO, /notizie SIMBOLO o /grafico SIMBOLO.")
    return dict(testo=con_pie(testo, adesso), tastiera=tastiera(bottoni))


def bottoni_simbolo(simbolo):
    return [[pulsante("📐 Trend", "sim", simbolo), pulsante("📰 Notizie", "news", simbolo),
             pulsante("🖼 Grafico", "graf", simbolo)]]


def vista_segnali(m, adesso, esegui, pagina):
    testo = esegui(m, "/segnali", adesso) or "Nessun segnale oggi."
    da_valutare = m.diario.db.execute("""SELECT id, simbolo FROM segnali WHERE giorno=? AND manuale='da valutare'
        ORDER BY segnale DESC LIMIT 4""", (datetime.fromtimestamp(adesso).date().isoformat(),)).fetchall()
    extra = [[pulsante(f'🚫 Ignora #{r["id"]} {r["simbolo"]}', "ign?", r["id"])] for r in da_valutare]
    if da_valutare:
        testo += ("\n\nPer registrare un acquisto fatto sul broker scrivi /compra PREZZO NUMERO, "
                  "per esempio /compra 12,34 " + str(da_valutare[0]["id"]) + ".")
    return vista_paginata(testo, "segnali", "", pagina, adesso, extra)


def vista_impostazioni(m, adesso):
    db = m.diario.db
    massimo = db.execute("SELECT massimo FROM preferenze_avvisi WHERE id=1").fetchone()[0]
    momentum = m.diario.momentum_avvisi()
    testo = ("Impostazioni\n\n"
             f"Momentum: {'avvisi attivi' if momentum else 'solo registro'}\n"
             f"Avvisi al giorno: {massimo if massimo else 'tutti'}\n\n"
             "Le regole d'ingresso e d'uscita non si cambiano da qui.")
    bottoni = [
        [pulsante("Momentum: " + ("passa a solo registro" if momentum else "attiva gli avvisi"),
                  "mom", "off" if momentum else "on")],
        [pulsante("➖ Limite", "lim", max(0, (massimo or 0)-1) if massimo else 0),
         pulsante("Tutti", "lim", 0),
         pulsante("➕ Limite", "lim", (massimo or 0)+1)],
        [pulsante("⬅️ Menu", "home"), pulsante("🔄 Aggiorna", "imp")],
    ]
    return dict(testo=con_pie(testo, adesso), tastiera=tastiera(bottoni))


def gestisci(m, dati, adesso, esegui):
    """Risposta per un pulsante: dict con testo e tastiera, piu' foto e didascalia per il grafico."""
    vista, argomento, pagina = leggi_codice(dati)
    if vista in VISTE:
        if vista == "segnali":
            return vista_segnali(m, adesso, esegui, pagina)
        return vista_paginata(esegui(m, VISTE[vista][1], adesso) or "—", vista, "", pagina, adesso)
    if vista == "simboli":
        return vista_simboli(m, adesso)
    if vista in ("sim", "news", "graf"):
        simbolo = argomento.upper()[:15]
        if not simbolo:
            return vista_simboli(m, adesso)
        indietro = ("⬅️ Titoli", "simboli", "")
        if vista == "news":
            testo = esegui(m, f"/notizie {simbolo}", adesso)
            return vista_paginata(testo, "news", simbolo, pagina, adesso, bottoni_simbolo(simbolo), indietro)
        risposta = esegui(m, f"/trend {simbolo}", adesso)
        if vista == "graf":
            grafico = esegui(m, f"/grafico {simbolo}", adesso)
            r = vista_paginata(risposta, "sim", simbolo, 0, adesso, bottoni_simbolo(simbolo), indietro)
            if isinstance(grafico, dict):
                r.update(foto=grafico["foto"], didascalia=grafico.get("didascalia", simbolo))
            else:
                r["testo"] = con_pie(f"{risposta}\n\n{grafico}", adesso)
            return r
        return vista_paginata(risposta, "sim", simbolo, pagina, adesso, bottoni_simbolo(simbolo), indietro)
    if vista == "ign?":
        testo = f"Confermi di ignorare il segnale #{argomento}? Non potrai più registrarne l'acquisto."
        bottoni = [[pulsante(f"Sì, ignora #{argomento}", "ign", argomento), pulsante("Annulla", "segnali")]]
        return dict(testo=con_pie(testo, adesso), tastiera=tastiera(bottoni))
    if vista == "ign":
        esito = esegui(m, f"/ignora {argomento}", adesso) if argomento.isdigit() else "Segnale non valido."
        r = vista_segnali(m, adesso, esegui, 0)
        r["testo"] = f"{esito}\n\n{r['testo']}"
        return r
    if vista == "mom" and argomento in ("on", "off"):
        esegui(m, f"/momentum {argomento}", adesso)
        return vista_impostazioni(m, adesso)
    if vista == "lim" and argomento.isdigit():
        esegui(m, f"/limite {argomento}", adesso)
        return vista_impostazioni(m, adesso)
    if vista == "imp":
        return vista_impostazioni(m, adesso)
    return home(m, adesso, esegui)


COMANDI_MENU = [
    ("menu", "dashboard con i pulsanti"),
    ("stato", "scansione, flussi e posizione"),
    ("segnali", "segnali di oggi"),
    ("conto", "conto unico e conti di prova"),
    ("compra", "registra un acquisto: /compra PREZZO [numero]"),
    ("vendi", "registra la vendita: /vendi PREZZO"),
    ("statistiche", "riepilogo delle prove"),
    ("aiuto", "elenco dei comandi"),
]
