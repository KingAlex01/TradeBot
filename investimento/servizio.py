"""Servizio senza finestra: il monitor sempre acceso su un server, comandato da Telegram.

Uso:
  python servizio.py               avvia il servizio (scansioni, avvisi, comandi Telegram)
  python servizio.py --collega     associa la chat Telegram al bot (TELEGRAM_TOKEN richiesto)
  python servizio.py --controlla   verifica variabili, Yahoo Finance e Telegram, poi esce
  python servizio.py --scansione   esegue una sola scansione e ne stampa il riepilogo

Variabili d'ambiente: TELEGRAM_TOKEN (obbligatoria per gli avvisi), GROQ_API_KEY, APCA_API_KEY_ID,
APCA_API_SECRET_KEY, SEC_USER_AGENT (facoltative), TRADEBOT_DB (percorso del database), TRADEBOT_LOG (file di log).
I comandi arrivano solo dalla chat associata. Il servizio non invia ordini: acquisti e vendite
si fanno sul broker e si registrano qui con /compra e /vendi.
"""
import argparse
import logging
import os
import queue
import signal
import sys
import threading
import time
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

import dashboard_telegram
import trend
from avvisi_telegram import ErroreTelegram, api, associa, orario
from momentum import REGOLA_MOMENTUM
from motore import BASE, Motore, percorso_db
from segnali import numero
from sorveglianza import Sorveglianza, riepilogo_giorno
from statistiche import report, report_cieco

LOG = logging.getLogger("servizio")
LIMITE_MESSAGGIO = 3900

AIUTO = """Comandi disponibili
/menu · dashboard con i pulsanti (stato, segnali, conti, titoli, impostazioni)
/stato · scansione, flussi, posizione e impostazioni
/segnali · segnali di oggi con il loro numero
/compra PREZZO [numero] · registra l'acquisto fatto sul broker (entro 3 minuti dal segnale)
/vendi PREZZO · registra la vendita della posizione aperta
/ignora [numero] · ignora un segnale da valutare
/trend SIMBOLO · lettura del trend di uno strumento
/statistiche · riepilogo delle prove
/riepilogo · riepilogo di oggi (arriva anche da solo alle 22:30 nei giorni feriali)
/portafoglio · saldo dei portafogli virtuali da 1000 € finti per segnale
/conto · conto unico da 1000 € che si reinveste (primi arrivati, selettivo e conti di prova con ETF)
/grafico SIMBOLO · grafico della seduta con l'ultima notizia (durante la seduta)
/notizie SIMBOLO · ultimi titoli sullo strumento, con tema e giudizio di Groq
/momentum on|off · avvisi della regola momentum o solo registro
/limite N · massimo di avvisi al giorno (0 = tutti)
/verifica · campione di verifica 2027: avanzamento, slippage, costi, qualità dei dati, latenza
/cieca on|off · modalità cieca: dashboard e messaggi automatici senza rendimenti né confronti
/llm · classificazione v2 sul testo completo: stato e confronto con la v1 (solo registro)
/pagina · dashboard in una pagina HTML con grafici, mandata come file da aprire nel browser
I prezzi accettano la virgola. Il bot non invia ordini al broker."""


def ora(t):
    return datetime.fromtimestamp(t).strftime("%H:%M:%S") if t else "—"


def dividi(testo, limite=LIMITE_MESSAGGIO):
    """Divide un testo lungo in messaggi Telegram, preferibilmente a fine riga."""
    parti = []
    while len(testo) > limite:
        taglio = testo.rfind("\n", 0, limite)
        taglio = taglio if taglio > limite//2 else limite
        parti.append(testo[:taglio])
        testo = testo[taglio:].lstrip("\n")
    return parti + [testo] if testo else parti


def segnale_scelto(db, numero_segnale=None, stati=("da valutare",)):
    segnaposti = ",".join("?"*len(stati))
    if numero_segnale is not None:
        return db.execute(f"SELECT * FROM segnali WHERE id=? AND manuale IN ({segnaposti})",
                          (numero_segnale, *stati)).fetchone()
    return db.execute(f"""SELECT * FROM segnali WHERE manuale IN ({segnaposti}) AND avvisato=1
        ORDER BY segnale DESC, id DESC LIMIT 1""", stati).fetchone()


def testo_stato(m, adesso):
    db = m.diario.db
    r = m.posizione()
    massimo = db.execute("SELECT massimo FROM preferenze_avvisi WHERE id=1").fetchone()[0]
    oggi = datetime.fromtimestamp(adesso).date().isoformat()
    segnali = db.execute("SELECT COUNT(*), SUM(avvisato) FROM segnali WHERE giorno=?", (oggi,)).fetchone()
    righe = [f"Ultima scansione {ora(m.ultima_scansione)} · {m.ultimo_stato}",
             f"Prezzi in diretta: {m.stati_live.get('Prezzi')} · notizie: {m.stati_live.get('Notizie')}",
             f"Segnali oggi {segnali[0]} (avvisati {segnali[1] or 0})",
             "Momentum: " + ("avvisi" if m.diario.momentum_avvisi() else "solo registro")
             + " · avvisi al giorno: " + (str(massimo) if massimo else "tutti"),
             f"Groq: {m.groq.stato.get()} · {m.iex_stato}"]
    if r:
        righe.append(f'Posizione {r["simbolo"]} ({r["manuale"]}) · acquisto {r["acquisto"]:.4f} {r["valuta"]} '
                     f'· obiettivo {r["acquisto"]*1.05:.4f} · soglia {r["acquisto"]*0.99:.4f}')
    else:
        righe.append("Nessuna posizione registrata.")
    if m.errori_fonti:
        righe.append("Fonti in errore: " + ", ".join(sorted(m.errori_fonti)[:8]))
    return "\n".join(righe)


def testo_segnali(m, adesso):
    oggi = datetime.fromtimestamp(adesso).date().isoformat()
    cieca = m.diario.cieca()

    def prova(r):
        return "conclusa" if cieca and r["uscita"] is not None else r["prova"]
    righe = [f'#{r["id"]} {ora(r["segnale"])} {r["simbolo"]} · {"momentum" if r["regola"]==REGOLA_MOMENTUM else "notizia"}'
             f' · {r["manuale"]} · prova {prova(r)}'
             for r in m.diario.db.execute("SELECT * FROM segnali WHERE giorno=? ORDER BY segnale,id", (oggi,))]
    return "\n".join(righe) if righe else "Nessun segnale oggi."


def notizie_simbolo(m, simbolo, adesso, finestra=86400):
    """Titoli delle ultime 24 ore sullo strumento, dal piu' recente."""
    from mercati import Strumento, notizie_strumento
    s = next((x for x in m.lista if x.simbolo == simbolo), None) or Strumento(simbolo, simbolo, "azione", "")
    return sorted(notizie_strumento(s, m.notizie, adesso, finestra), key=lambda n: -n.quando)


def comando_notizie(m, simbolo, adesso):
    from classifica import giudizio
    from mercati import categoria, evento_societario
    elenco = notizie_simbolo(m, simbolo, adesso)
    if not elenco:
        return f"{simbolo}: nessun titolo nelle ultime 24 ore tra le fonti lette."
    righe = [f"{simbolo} · ultimi titoli"]
    for n in elenco[:8]:
        tema = evento_societario(n.titolo) or categoria(n.titolo)
        extra = giudizio(m.diario.db, n.titolo)
        righe.append(f"{orario(n.quando)} · {n.editore or n.fonte} · {tema}\n{n.titolo[:300]}"
                     + (f"\n{extra}" if extra else "") + f"\n{n.url[:300]}")
    return "\n\n".join(righe)


def comando_grafico(m, simbolo, adesso):
    from grafico_mercato import grafico
    from mercati import quotazioni
    p = m.prezzi.get(simbolo)
    if not p:
        try:
            p = quotazioni(simbolo)
        except Exception as e:
            return f"{simbolo}: prezzi non disponibili ({str(e)[:80]})."
    elenco = notizie_simbolo(m, simbolo, adesso)
    ultima = elenco[0] if elenco else None
    png, didascalia = grafico(p, simbolo, p.valuta, p.fine, adesso, ultima.quando if ultima else 0,
                              ultima.titolo if ultima else "")
    if not png:
        return didascalia + " Il grafico è disponibile durante la seduta di quel mercato."
    lettura = trend.testo(m.contesto(simbolo, adesso))
    return dict(testo=f"{simbolo} · {lettura}" if lettura else "", foto=png, didascalia=didascalia)


def esegui_comando(m, testo, adesso=None):
    """Esegue un comando Telegram e ritorna la risposta. Nessun effetto per testi sconosciuti."""
    adesso = adesso or time.time()
    parti = testo.strip().split()
    if not parti:
        return None
    comando = parti[0].split("@")[0].lower()
    argomenti = parti[1:]
    db = m.diario.db
    try:
        if comando in ("/aiuto", "/help"):
            return AIUTO
        if comando in ("/menu", "/dashboard", "/start"):
            return dashboard_telegram.gestisci(m, "d|home||0", adesso, esegui_comando)
        if comando == "/stato":
            return testo_stato(m, adesso)
        if comando == "/segnali":
            return testo_segnali(m, adesso)
        if comando == "/statistiche":
            return report_cieco(db) if m.diario.cieca() else report(db)
        if comando in ("/grafico", "/notizie"):
            if not argomenti:
                return f"Scrivi il simbolo, per esempio {comando} NVDA"
            simbolo = argomenti[0].upper()
            return comando_grafico(m, simbolo, adesso) if comando == "/grafico" else comando_notizie(m, simbolo, adesso)
        if comando == "/conto":
            return m.conto.testo_cieco(adesso) if m.diario.cieca() else m.conto.testo(adesso, m.prezzi)
        if comando == "/portafoglio":
            return m.portafogli.testo_cieco(adesso) if m.diario.cieca() else m.portafogli.testo(adesso)
        if comando == "/riepilogo":
            return riepilogo_giorno(db, datetime.fromtimestamp(adesso).date().isoformat())
        if comando == "/verifica":
            return dashboard_telegram.testo_verifica(db, adesso)
        if comando == "/llm":
            import classifica_v2
            return classifica_v2.testo(db, adesso, m.diario.cieca())
        if comando == "/pagina":
            import pagina
            dati = pagina.genera(db, adesso, m.diario.cieca(), testo_stato(m, adesso).splitlines())
            nome = f"tradebot-{datetime.fromtimestamp(adesso):%Y-%m-%d-%H%M}.html"
            return dict(testo="Dashboard TradeBot: apri il file nel browser.", documento=(nome, dati))
        if comando == "/cieca":
            if not argomenti or argomenti[0].lower() not in ("on", "off"):
                return ("Usa /cieca on oppure /cieca off. Ora la modalità cieca è "
                        + ("attiva." if m.diario.cieca() else "spenta."))
            m.diario.imposta_cieca(argomenti[0].lower() == "on")
            if m.diario.cieca():
                return ("Modalità cieca attiva: dashboard e messaggi automatici mostrano solo conteggi e qualità "
                        "dei dati. Gli avvisi d'ingresso e d'uscita restano identici.")
            return "Modalità cieca spenta: rendimenti e confronti di nuovo visibili."
        if comando == "/trend":
            if not argomenti:
                return "Scrivi il simbolo, per esempio /trend NVDA"
            simbolo = argomenti[0].upper()
            lettura = trend.testo(m.contesto(simbolo, adesso))
            return f"{simbolo} · {lettura}" if lettura else f"{simbolo}: prezzi non disponibili nell'ultima scansione."
        if comando == "/compra":
            if not argomenti:
                return "Scrivi il prezzo eseguito, per esempio /compra 12,34"
            prezzo = numero(argomenti[0])
            scelto = segnale_scelto(db, int(argomenti[1].lstrip("#")) if len(argomenti) > 1 else None)
            if not scelto:
                return "Nessun segnale da valutare. Controlla /segnali."
            if not m.diario.compra(scelto, prezzo, adesso):
                return "Registrazione non riuscita: segnale scaduto (3 minuti) o un'altra posizione già aperta."
            return (f'Acquisto registrato · {scelto["simbolo"]} {prezzo:.4f} {scelto["valuta"]}. '
                    f'Avviso a +5% ({prezzo*1.05:.4f}), −1% ({prezzo*0.99:.4f}) o a fine seduta.')
        if comando == "/vendi":
            if not argomenti:
                return "Scrivi il prezzo eseguito, per esempio /vendi 12,80"
            prezzo = numero(argomenti[0])
            r = m.posizione()
            if not r:
                return "Nessuna posizione aperta."
            m.diario.chiudi(r, prezzo)
            return f'Vendita registrata · {r["simbolo"]} {prezzo:.4f} {r["valuta"]} ({prezzo/r["acquisto"]-1:+.2%} lordo).'
        if comando == "/ignora":
            scelto = segnale_scelto(db, int(argomenti[0].lstrip("#")) if argomenti else None)
            if not scelto:
                return "Nessun segnale da valutare."
            m.diario.ignora(scelto)
            return f'Segnale #{scelto["id"]} {scelto["simbolo"]} ignorato.'
        if comando == "/momentum":
            if not argomenti or argomenti[0].lower() not in ("on", "off"):
                return "Usa /momentum on oppure /momentum off"
            m.diario.imposta_momentum(argomenti[0].lower() == "on")
            return "Momentum: " + ("avvisi attivi." if m.diario.momentum_avvisi() else "solo registro.")
        if comando == "/limite":
            n = int(argomenti[0]) if argomenti else -1
            if n < 0:
                return "Usa /limite N con N ≥ 0 (0 = tutti)."
            with db:
                db.execute("UPDATE preferenze_avvisi SET massimo=? WHERE id=1", (n,))
            return "Avvisi al giorno: " + (str(n) if n else "tutti") + "."
    except ValueError:
        return "Numero non valido. Esempio: /compra 12,34"
    return None if not comando.startswith("/") else "Comando sconosciuto. " + AIUTO


class Comandi:
    """Legge i messaggi del bot con getUpdates e passa al ciclo principale quelli della chat associata."""

    def __init__(self, token, chat):
        self.token, self.chat = token, chat
        self.arrivati = queue.Queue()
        self.ferma = threading.Event()
        self.offset = 0

    def avvia(self):
        threading.Thread(target=self._ascolta, daemon=True).start()

    def _ascolta(self):
        pausa = 2
        while not self.ferma.is_set():
            try:
                # Attesa lunga di 8 secondi: la richiesta HTTP di api() scade a 10.
                aggiornamenti = api(self.token, "getUpdates", offset=self.offset, timeout=8,
                                    allowed_updates=["message", "callback_query"])
                pausa = 2
            except ErroreTelegram as e:
                LOG.warning("comandi Telegram · %s", e)
                if self.ferma.wait(e.attesa or pausa):
                    return
                pausa = min(60, pausa*2)
                continue
            for u in aggiornamenti:
                self.offset = u["update_id"]+1
                pulsante = u.get("callback_query")
                if pulsante:
                    self._pulsante(pulsante)
                    continue
                msg = u.get("message") or {}
                if (msg.get("chat") or {}).get("id") == self.chat and msg.get("text"):
                    self.arrivati.put(msg["text"])

    def _pulsante(self, cq):
        """Pulsante della dashboard: conferma subito a Telegram (toglie l'attesa), poi passa al ciclo."""
        msg = cq.get("message") or {}
        if (msg.get("chat") or {}).get("id") != self.chat:
            return
        try:
            api(self.token, "answerCallbackQuery", callback_query_id=cq["id"])
        except ErroreTelegram as e:
            LOG.debug("risposta al pulsante non inviata · %s", e)
        self.arrivati.put(("pulsante", cq.get("data") or "", msg.get("message_id")))

    def mostra(self, risposta, messaggio=None):
        """Dashboard: modifica il messaggio del pulsante, oppure ne invia uno nuovo."""
        def invia():
            if risposta.get("foto"):
                try:
                    api(self.token, "sendPhoto", chat_id=self.chat, photo=risposta["foto"],
                        caption=risposta.get("didascalia", "")[:1000])
                except ErroreTelegram as e:
                    LOG.warning("grafico Telegram non inviato · %s", e)
            campi = dict(chat_id=self.chat, text=risposta["testo"][:4096], reply_markup=risposta["tastiera"],
                         link_preview_options={"is_disabled": True})
            try:
                if messaggio:
                    api(self.token, "editMessageText", message_id=messaggio, **campi)
                else:
                    api(self.token, "sendMessage", **campi)
            except ErroreTelegram as e:
                # Un messaggio troppo vecchio non si puo' modificare: si manda una dashboard nuova.
                LOG.info("dashboard non modificata · %s", e)
                if messaggio:
                    try:
                        api(self.token, "sendMessage", **campi)
                    except ErroreTelegram as e2:
                        LOG.warning("dashboard Telegram non inviata · %s", e2)
            if risposta.get("documento"):
                nome, dati = risposta["documento"]
                try:
                    api(self.token, "sendDocument", chat_id=self.chat, document=dati, filename=nome,
                        caption="Dashboard TradeBot: apri il file nel browser.")
                except ErroreTelegram as e:
                    LOG.warning("pagina della dashboard non inviata · %s", e)
        threading.Thread(target=invia, daemon=True).start()

    def imposta_comandi(self):
        try:
            api(self.token, "setMyCommands",
                commands=[{"command": c, "description": d} for c, d in dashboard_telegram.COMANDI_MENU])
        except ErroreTelegram as e:
            LOG.warning("elenco comandi Telegram non impostato · %s", e)

    def documento(self, nome, dati, didascalia=""):
        def invia():
            try:
                api(self.token, "sendDocument", chat_id=self.chat, document=dati, filename=nome,
                    caption=didascalia[:1000])
            except ErroreTelegram as e:
                LOG.warning("documento Telegram non inviato · %s", e)
        threading.Thread(target=invia, daemon=True).start()

    def invia(self, elemento):
        """Testo, (testo, png) oppure dict con chiavi testo, foto, documento=(nome, byte)."""
        if isinstance(elemento, tuple):
            elemento = dict(testo=elemento[0], foto=elemento[1])
        elif isinstance(elemento, str):
            elemento = dict(testo=elemento)
        if elemento.get("tastiera"):
            self.mostra(elemento)
            return
        if elemento.get("documento"):
            nome, dati = elemento["documento"]
            self.documento(nome, dati, elemento.get("testo", ""))
            return
        if elemento.get("testo"):
            self.rispondi(elemento["testo"])
        if elemento.get("foto"):
            self.foto(elemento["foto"], elemento.get("didascalia", "Portafogli virtuali"))

    def foto(self, png, didascalia=""):
        def invia():
            try:
                api(self.token, "sendPhoto", chat_id=self.chat, photo=png, caption=didascalia[:1000])
            except ErroreTelegram as e:
                LOG.warning("foto Telegram non inviata · %s", e)
        threading.Thread(target=invia, daemon=True).start()

    def rispondi(self, testo):
        def invia():
            for parte in dividi(testo):
                try:
                    api(self.token, "sendMessage", chat_id=self.chat, text=parte,
                        link_preview_options={"is_disabled": True})
                except ErroreTelegram as e:
                    LOG.warning("risposta Telegram non inviata · %s", e)
                    return
        threading.Thread(target=invia, daemon=True).start()


def configura_log():
    formato = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    radice = logging.getLogger()
    radice.setLevel(logging.INFO)
    schermo = logging.StreamHandler()
    schermo.setFormatter(formato)
    radice.addHandler(schermo)
    file = RotatingFileHandler(os.environ.get("TRADEBOT_LOG") or BASE/"servizio.log",
                               maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    file.setFormatter(formato)
    radice.addHandler(file)


def collega(db_path):
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    if not token:
        sys.exit("Imposta TELEGRAM_TOKEN con il token di @BotFather.")
    m = Motore(db_path, diretta=False)
    eventi, annulla = queue.Queue(), threading.Event()
    threading.Thread(target=associa, args=(token, eventi, annulla), daemon=True).start()
    while True:
        tipo, dati = eventi.get()
        if tipo == "link":
            nome, codice = dati
            print(f"Apri https://t.me/{nome}?start={codice} e premi Avvia,\n"
                  f"oppure invia al bot il messaggio: /start {codice}\n(entro 5 minuti)")
        elif tipo == "collegato":
            with m.diario.db:
                m.diario.db.execute("INSERT OR REPLACE INTO telegram_chat VALUES(1,?,?,?)", dati)
            print(f"Chat collegata a @{dati[0]}. Avvia il servizio.")
            return
        else:
            sys.exit(dati)


def controlla(db_path):
    esito = 0
    print(f"Database: {db_path}")
    from mercati import quotazioni
    try:
        p = quotazioni("^GSPC")
        print(f"Yahoo Finance: ok · ultima barra {orario(p.barre[-1][0]+60)}")
    except Exception as e:
        esito = 1
        print(f"Yahoo Finance: ERRORE · {e}")
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    if token:
        try:
            print(f"Telegram: ok · @{api(token, 'getMe')['username']}")
        except ErroreTelegram as e:
            esito = 1
            print(f"Telegram: ERRORE · {e}")
    else:
        print("Telegram: TELEGRAM_TOKEN non impostata")
    m = Motore(db_path, diretta=False)
    chat = m.diario.db.execute("SELECT nome,chat FROM telegram_chat").fetchone()
    print("Chat associata: " + (f"@{chat[0]}" if chat else "nessuna (usa --collega)"))
    print("Groq: " + ("chiave impostata" if os.environ.get("GROQ_API_KEY") else "non impostato (facoltativo)"))
    chiave, segreto = os.environ.get("APCA_API_KEY_ID", "").strip(), os.environ.get("APCA_API_SECRET_KEY", "").strip()
    if chiave and segreto:
        from mercati import quotazioni_iex
        try:
            quotazioni_iex(["AAPL"], chiave, segreto)
            print("Alpaca: ok · chiavi accettate (prezzi IEX; le notizie in diretta partono con il servizio)")
        except Exception as e:
            esito = 1
            print(f"Alpaca: ERRORE · {str(e)[:120]}")
    else:
        print("Alpaca: non impostato (facoltativo: notizie in tempo reale e prezzi IEX)")
    import sec
    if sec.attivo():
        try:
            print(f"SEC 8-K: ok · {len(sec.notizie_sec())} depositi recenti")
        except Exception as e:
            esito = 1
            print(f"SEC 8-K: ERRORE · {e}")
    else:
        print("SEC 8-K: SEC_USER_AGENT non impostata (facoltativo)")
    try:
        import websockets, google.protobuf  # noqa: F401
        print("Flusso prezzi: librerie presenti")
    except ImportError as e:
        print(f"Flusso prezzi: libreria mancante ({e.name})")
    return esito


def servi(db_path):
    fermo = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: fermo.set())
    signal.signal(signal.SIGINT, lambda *_: fermo.set())
    comandi = None

    def avvisa(testo):
        LOG.info("avviso · %s", testo)

    m = Motore(db_path, avvisa=avvisa)
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    chat = m.diario.db.execute("SELECT chat FROM telegram_chat WHERE id=1").fetchone()
    if token and chat:
        comandi = Comandi(token, chat[0])
        comandi.avvia()
        threading.Thread(target=comandi.imposta_comandi, daemon=True).start()
        comandi.rispondi("Servizio avviato. /menu per la dashboard, /aiuto per i comandi.")
    else:
        LOG.warning("Telegram non configurato: imposta TELEGRAM_TOKEN ed esegui --collega")
    LOG.info("servizio avviato · database %s", db_path)
    sorveglianza = Sorveglianza(m.diario.db, time.time())
    while not fermo.is_set():
        m.passo()
        try:
            for messaggio in sorveglianza.controlla(m, time.time()):
                testo = messaggio if isinstance(messaggio, str) else (
                    messaggio[0] if isinstance(messaggio, tuple) else messaggio.get("testo", ""))
                LOG.info("sorveglianza · %s", (testo.splitlines() or [""])[0])
                if comandi:
                    comandi.invia(messaggio)
        except Exception:
            LOG.exception("sorveglianza")
        if comandi:
            while True:
                try:
                    testo = comandi.arrivati.get_nowait()
                except queue.Empty:
                    break
                if isinstance(testo, tuple):
                    _, dati, messaggio = testo
                    try:
                        comandi.mostra(dashboard_telegram.gestisci(m, dati, time.time(), esegui_comando), messaggio)
                    except Exception:
                        LOG.exception("dashboard · %s", dati)
                    LOG.info("pulsante · %s", dati)
                    continue
                risposta = esegui_comando(m, testo)
                LOG.info("comando · %s", testo.split()[0] if testo.split() else "")
                if risposta:
                    comandi.invia(risposta)
        fermo.wait(2)
    if comandi:
        comandi.ferma.set()
    m.ferma()
    LOG.info("servizio fermato")


def main(argv=None):
    a = argparse.ArgumentParser(description="Monitor mercati senza finestra")
    gruppo = a.add_mutually_exclusive_group()
    gruppo.add_argument("--collega", action="store_true", help="associa la chat Telegram")
    gruppo.add_argument("--controlla", action="store_true", help="verifica configurazione e fonti")
    gruppo.add_argument("--scansione", action="store_true", help="una sola scansione")
    a.add_argument("--db", help="percorso del database (predefinito: TRADEBOT_DB o mercati.sqlite3)")
    args = a.parse_args(argv)
    db_path = Path(args.db) if args.db else percorso_db()
    if args.collega:
        return collega(db_path)
    if args.controlla:
        return controlla(db_path)
    if args.scansione:
        m = Motore(db_path, diretta=False)
        esito = m.scansione_sincrona()
        print(m.ultimo_stato)
        print(f"Segnali notizia: {len(esito['candidati'])} · scartati {len(esito['scartati'])} · "
              f"momentum avvisati {len(esito['momentum'])}")
        return 0
    configura_log()
    servi(db_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
