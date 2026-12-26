"""Motore del monitor senza interfaccia grafica, per un server sempre acceso.

Ripete il ciclo di monitor.pyw: scansione di prezzi e notizie circa ogni minuto, regola delle
notizie, regola momentum, prove simulate, verifiche degli scenari, coda Telegram, analisi Groq,
flusso dei prezzi in diretta e lettura IEX facoltativa. Le decisioni restano manuali: il motore
non invia ordini a nessun broker. Misure del piano 2027 in solo registro: prezzo realistico IEX
(prezzo_realistico.py, letture in thread separati), uscita Z (uscite.py) e overnight (notte.py, che tiene
nella scansione i titoli fino alla seduta successiva); classificazione LLM v2 sul testo completo
(classifica_v2.py, in un thread, modello diverso dalla v1); nessuna cambia avvisi, prove o portafogli.
"""
import logging
import os
import re
import queue
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path

import trend
from analisi_groq import Groq
from avvisi_telegram import Riscontro, consegna, prepara as prepara_telegram
from diario import Diario, REGOLA
from mercati import (Strumento, collega_originali, esamina, evento_societario, giornaliero, notizie_strumento,
                     quotazioni_iex, raccogli, radice_ticker, strumenti, universo)
from momentum import REGOLA_MOMENTUM, esamina_momentum
from apertura import REGOLA_APERTURA, esamina_apertura
import classifica
import classifica_v2
from classifica import REGOLA_GROQ
from portafogli import Portafogli
import qualita
import punteggio
import notte
import prezzo_realistico
import registro_prove
import uscite
from conto import Conto
from snapshot import aggiorna_barre
from statistiche import aggiorna_controlli
from verifica_scenari import verifica_scenari

try:
    from diretta import Diretta
except ImportError:
    Diretta = None

BASE = Path(__file__).resolve().parent
LOG = logging.getLogger("motore")
INTERVALLO_SCANSIONE = 60
INTERVALLO_UNIVERSO = 900
DURATA_DINAMICI = 3*3600     # un titolo citato in una notizia di evento resta seguito per 3 ore
MASSIMO_DINAMICI = 20
FINESTRA_DINAMICI = 5400     # notizie degli ultimi 90 minuti, come la regola


def percorso_db():
    return Path(os.environ.get("TRADEBOT_DB") or BASE/"mercati.sqlite3")


class Motore:
    """Ciclo condiviso da servizio.py (server) e monitor.pyw (finestra sul PC).

    root: finestra Tk per i pannelli di Groq, None senza interfaccia.
    invia_telegram: False quando la finestra gestisce gia' la coda Telegram con il suo pannello.
    versione: cresce a ogni scansione elaborata o rivalutazione da notizie in diretta, cosi'
    l'interfaccia sa quando ridisegnare le tabelle."""

    def __init__(self, db_path=None, elenco=None, avvisa=None, diretta=True, root=None, invia_telegram=True):
        self.db_path = Path(db_path or percorso_db())
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.base = strumenti(elenco or BASE/"strumenti.csv")
        self.lista = self.base
        self.diario = Diario(self.db_path)
        db = self.diario.db
        prepara_telegram(db)
        db.execute("CREATE TABLE IF NOT EXISTS parametri(id INTEGER PRIMARY KEY, capitale REAL, costi REAL)")
        db.execute("CREATE TABLE IF NOT EXISTS copertura(giorno TEXT PRIMARY KEY, prima REAL, ultima REAL, cicli INTEGER)")
        db.execute("CREATE TABLE IF NOT EXISTS giorni_regola (giorno TEXT, regola TEXT, PRIMARY KEY(giorno, regola))")
        self.groq = Groq(root, db)
        self.portafogli = Portafogli(db)
        self.conto = Conto(db)
        classifica.prepara(db)
        classifica_v2.prepara(db)
        uscite.prepara_z(db)
        notte.prepara(db)
        registro_prove.prepara(db)
        # Le chiavi si leggono a ogni passo: valgono anche quelle inserite dopo l'avvio.
        self.lettore = prezzo_realistico.Lettore(db, lambda: (self.key, self.secret))
        self.coda_groq = queue.Queue()
        self.classifica_attiva, self.prossima_classifica = False, 0
        self.coda_v2, self.v2_attiva, self.prossimo_v2, self.prossimo_recupero = queue.Queue(), False, 0, 0
        self.invia_telegram = invia_telegram
        self.versione = 0
        self.notizie, self.letture = [], {}
        self.dinamici, self.esclusi = {}, {}
        self.scartati_qualita = set()   # (giorno, simbolo) gia' annotati nel log
        self.avvisa = avvisa or (lambda testo: LOG.info("avviso · %s", testo))
        self.prezzi, self.news_rss, self.news_live = {}, [], {}
        self.coda, self.coda_iex = queue.Queue(), queue.Queue()
        self.occupa = False
        self.scadenza = 0
        self.ultimo_elenco = 0
        self.ultima_scansione = None
        self.ultimo_stato = "In attesa della prima scansione"
        self.errori_fonti = {}
        self.key = os.getenv("APCA_API_KEY_ID", "")
        self.secret = os.getenv("APCA_API_SECRET_KEY", "")
        self.iex_attivo, self.prossimo_iex, self.denaro, self.ultime_iex = False, 0, None, {}
        self.iex_stato = "IEX facoltativo"
        self.invio = None
        self.live, self.ultimi_tick = None, {}
        self.stati_live = {"Prezzi": "non avviato", "Notizie": "RSS circa 1 min"}
        self.stati_dal = {}   # da quando ogni flusso e' nello stato attuale
        self.scambi = {}      # simbolo -> scambi in diretta dall'ultimo controllo dei portafogli
        if diretta:
            self.avvia_diretta()

    def avvia_diretta(self):
        """(Ri)avvia i flussi in diretta: prezzi Yahoo e, con le chiavi Alpaca, notizie Alpaca."""
        if self.live:
            self.live.ferma.set()
        self.live = None
        self.ultimi_tick.clear()
        self.stati_live = {"Prezzi": "connessione…", "Notizie": "RSS circa 1 min"}
        self.stati_dal = {k: time.time() for k in self.stati_live}
        if Diretta:
            self.live = Diretta([s.simbolo for s in self.lista], self.key, self.secret)
        else:
            self.stati_live["Prezzi"] = "WebSocket indisponibile: mancano websockets o protobuf"

    def imposta_alpaca(self, key, secret):
        self.key, self.secret = key.strip(), secret.strip()
        self.iex_stato = "Chiavi inserite · verifica alla prossima lettura"
        self.avvia_diretta()

    # ------------------------------------------------------------ parametri e stato

    @property
    def capitale_costi(self):
        conf = self.diario.db.execute("SELECT capitale,costi FROM parametri WHERE id=1").fetchone()
        return tuple(conf) if conf else (1000, None)

    def posizione(self):
        return self.diario.db.execute("""SELECT * FROM segnali WHERE manuale IN ('aperta','avviso uscita')
            ORDER BY segnale DESC LIMIT 1""").fetchone()

    def ferma(self):
        if self.live:
            self.live.ferma.set()

    # ------------------------------------------------------------ ciclo

    def passo(self, adesso=None):
        """Un giro del ciclo, da chiamare ogni 1-2 secondi. Gli errori finiscono nel log."""
        adesso = adesso or time.time()
        try:
            self.leggi_diretta(adesso)
            try:
                evento = self.coda.get_nowait()
            except queue.Empty:
                evento = None
            if evento is not None:
                self.occupa = False
                if isinstance(evento, str):
                    self.prezzi = {}
                    self.ultimo_stato = "Raccolta interrotta · " + evento
                    LOG.warning(self.ultimo_stato)
                else:
                    self.lista, dati = evento
                    self.elabora(dati, adesso)
                verifica_scenari(self.diario.db, self.prezzi, adesso)
            self.aggiorna_iex(adesso)
            for messaggio in self.diario.aggiorna(self.prezzi, adesso, self.denaro):
                self.avvisa(messaggio)
            self.aggiorna_portafogli(adesso)
            self.aggiorna_prezzi_realistici(adesso)
            self.ricevi_classifiche(adesso)
            self.aggiorna_v2(adesso)
            if self.invia_telegram:
                self.spedisci_telegram()
            self.groq.aggiorna(self.quotazione_ai)
            if adesso >= self.scadenza:
                self.avvia_scansione(adesso)
        except Exception:
            LOG.exception("errore nel ciclo del motore")

    def avvia_scansione(self, adesso):
        if self.occupa:
            return
        pos = [r[0] for r in self.diario.db.execute("""SELECT simbolo FROM segnali WHERE
            manuale IN ('da valutare','aperta','avviso uscita') OR prova IN ('attesa','in corso')
            UNION SELECT s.simbolo FROM verifiche_scenari v JOIN segnali s ON s.id=v.segnale_id
            WHERE v.esito IS NULL
            UNION SELECT simbolo FROM conto_operazioni WHERE stato='aperta'
            UNION SELECT simbolo FROM notte_seguiti WHERE stato='attesa'
            UNION SELECT simbolo FROM barre_giorno WHERE chiuso=0 AND fine>?""", (adesso-900,))]
        rinnova = adesso-self.ultimo_elenco >= INTERVALLO_UNIVERSO
        attivi = sorted(s for s, scadenza in self.dinamici.items() if scadenza > adesso)
        threading.Thread(target=self.leggi, args=(pos, rinnova, attivi), daemon=True).start()
        self.occupa = True
        self.scadenza = adesso+INTERVALLO_SCANSIONE
        if rinnova:
            self.ultimo_elenco = adesso

    def leggi(self, posizioni, aggiorna_elenco, dinamici=()):
        try:
            elenco, errori, letture = self.lista, {}, {}
            if aggiorna_elenco:
                elenco, errori, letture = universo(self.base, posizioni)
            presenti = {s.simbolo for s in elenco}
            elenco = list(elenco) + [Strumento(t, t, "azione", "") for t in dinamici if t not in presenti]
            prezzi, news, problemi, ok = raccogli(elenco)
            self.coda.put((elenco, (prezzi, news, problemi | errori, ok | letture)))
        except Exception as e:
            self.coda.put(str(e))

    def scansione_sincrona(self):
        """Una scansione completa senza thread, per le prove da riga di comando."""
        adesso = time.time()
        self.leggi([], True)
        evento = self.coda.get()
        if isinstance(evento, str):
            raise RuntimeError(evento)
        self.lista, dati = evento
        return self.elabora(dati, adesso)

    def elabora(self, dati, adesso):
        self.prezzi, self.news_rss, errori, letture = dati
        self.errori_fonti, self.letture = errori, letture
        if self.live:
            self.live.simboli = frozenset(s.simbolo for s in self.lista)
        notizie = self.aggiorna_notizie(adesso)
        self.aggiorna_dinamici(notizie, errori, adesso)
        self.avvia_classifica(notizie, adesso)
        candidati, scartati = esamina(self.lista, self.prezzi, notizie, adesso, eventi_extra=self.eventi_groq())
        freschi = any(s.tipo == "azione" and s.simbolo in self.prezzi and self.prezzi[s.simbolo].fresco(adesso)
                      for s in self.lista)
        giorno = datetime.fromtimestamp(adesso).date().isoformat()
        if freschi:
            with self.diario.db:
                self.diario.db.execute("INSERT OR IGNORE INTO giorni_regola VALUES (?,?)", (giorno, REGOLA_MOMENTUM))
                if notizie:
                    self.diario.db.execute("INSERT OR IGNORE INTO giorni_regola VALUES (?,?)", (giorno, REGOLA))
                    self.diario.db.execute("""INSERT INTO copertura VALUES(?,?,?,1)
                        ON CONFLICT(giorno) DO UPDATE SET ultima=excluded.ultima,cicli=cicli+1""",
                        (giorno, adesso, adesso))
        self.valuta_ingresso(candidati, adesso, scartati)
        self.valuta_apertura(notizie, adesso)
        nuovi_momentum = self.valuta_momentum(notizie, adesso)
        self.misure(adesso)
        self.ultima_scansione = adesso
        self.versione += 1
        self.ultimo_stato = (f"{len(self.prezzi)}/{len(self.lista)} strumenti · {len(notizie)} titoli · "
                             f"{len(candidati)} candidati · {len(errori)} fonti in errore")
        LOG.info("scansione · %s", self.ultimo_stato)
        return dict(candidati=candidati, scartati=scartati, momentum=nuovi_momentum, notizie=len(notizie))

    def aggiorna_notizie(self, adesso):
        self.news_live = {u: n for u, n in self.news_live.items() if n.quando >= adesso-86400}
        notizie = collega_originali([*self.news_rss, *self.news_live.values()])
        self.groq.notizie_posizione(self.lista, notizie, self.prezzi, adesso)
        self.notizie = notizie
        return notizie

    def aggiorna_dinamici(self, notizie, errori, adesso):
        """Aggiunge alla scansione successiva i titoli USA citati in notizie di evento recenti
        (simboli Alpaca, «(NASDAQ: XYZ)», «$XYZ») che non sono gia' seguiti. Un simbolo che
        Yahoo non riconosce viene escluso per il resto della giornata."""
        giorno = datetime.fromtimestamp(adesso).date()
        for simbolo in list(self.dinamici):
            if simbolo in errori:
                self.dinamici.pop(simbolo)
                self.esclusi[simbolo] = giorno
            elif self.dinamici[simbolo] <= adesso:
                self.dinamici.pop(simbolo)
        seguiti = {radice_ticker(s.simbolo) for s in self.lista if s.tipo == "azione"}
        nuovi = []
        for n in notizie:
            if adesso-n.quando > FINESTRA_DINAMICI or not n.ticker or not evento_societario(n.titolo):
                continue
            for t in n.ticker:
                if (len(self.dinamici) >= MASSIMO_DINAMICI or not re.fullmatch(r"[A-Z]{1,5}", t)
                        or t in seguiti or t in self.dinamici or self.esclusi.get(t) == giorno):
                    continue
                self.dinamici[t] = adesso+DURATA_DINAMICI
                nuovi.append(t)
        if nuovi:
            LOG.info("universo dinamico · aggiunti %s", ", ".join(nuovi))
        return nuovi

    # ------------------------------------------------------------ regole

    def contesto(self, simbolo, adesso):
        try:
            return trend.contesto(simbolo, self.prezzi, adesso, giornaliero(simbolo))
        except Exception:
            LOG.exception("lettura del trend di %s", simbolo)
            return None

    def valuta_ingresso(self, candidati, adesso, scartati=(), regola=None):
        """Registra i candidati. regola: None per la regola delle notizie (con «Eventi Groq» per i
        titoli riconosciuti solo da Groq), oppure il nome della regola da usare per tutti."""
        if scartati:
            try:
                for x in scartati:
                    x["contesto"] = self.contesto(x["simbolo"], adesso)
                self.diario.registra_scartati(scartati, self.prezzi, adesso)
            except Exception:
                LOG.exception("registrazione dei candidati scartati")
        capitale, costi = self.capitale_costi
        notificati = []
        for candidato in candidati:
            simbolo = candidato[2]
            if not self.idoneo(simbolo, adesso):
                continue
            nome = regola or (REGOLA if evento_societario(candidato[3].titolo) else REGOLA_GROQ)
            lettura = self.contesto(simbolo, adesso)
            avvisato = self.diario.registra(candidato, self.prezzi, adesso, capitale, costi, lettura, nome)
            self.assegna_punteggio(candidato, nome, lettura, adesso)
            if avvisato:
                notificati.append(simbolo)
                if self.groq.chiave:
                    r = self.diario.db.execute("SELECT * FROM segnali WHERE simbolo=? AND segnale=? AND titolo=?",
                                               (simbolo, adesso, candidato[3].titolo)).fetchone()
                    self.groq.aggiungi(r, "ingresso", candidato[3], self.prezzi[simbolo], adesso)
        if notificati:
            self.avvisa("Nuovi segnali · " + ", ".join(notificati))
        self.accoda_v2(candidati, scartati, adesso)
        return notificati

    # ------------------------------------------------------------ classificazione Groq

    def eventi_groq(self):
        try:
            return classifica.eventi(self.diario.db, time.time())
        except Exception:
            LOG.exception("lettura delle classificazioni Groq")
            return frozenset()

    def avvia_classifica(self, notizie, adesso):
        """Manda a Groq i titoli nuovi collegati ad azioni seguite, una richiesta alla volta."""
        if not self.groq.chiave or self.classifica_attiva or adesso < self.prossima_classifica:
            return
        try:
            elementi = classifica.da_classificare(self.diario.db, self.lista, notizie, adesso)
        except Exception:
            LOG.exception("scelta dei titoli da classificare")
            return
        if not elementi:
            return
        self.classifica_attiva = True
        chiave = self.groq.chiave

        def esegui():
            try:
                self.coda_groq.put((elementi, classifica.richiedi(chiave, elementi), None))
            except ValueError as e:
                self.coda_groq.put((elementi, None, str(e)))
        threading.Thread(target=esegui, daemon=True).start()

    def ricevi_classifiche(self, adesso):
        try:
            elementi, risultati, errore = self.coda_groq.get_nowait()
        except queue.Empty:
            return
        self.classifica_attiva = False
        if errore:
            # Quota o rete: i titoli restano da classificare e si riprova fra 10 minuti.
            LOG.warning("classificazione Groq · %s", errore)
            self.prossima_classifica = adesso+600
            return
        classifica.salva(self.diario.db, elementi, risultati, adesso)
        positivi = sum(1 for r in risultati if r["evento"] and r["direzione"] == "positiva")
        LOG.info("classificazione Groq · %d titoli, %d eventi positivi", len(elementi), positivi)

    # ------------------------------------------------------------ classificazione v2 (solo registro)

    def nomi_societa(self, simbolo):
        s = next((x for x in self.lista if x.simbolo == simbolo), None)
        return [x for x in (s.nome, s.alias) if x and x != simbolo] if s else []

    def accoda_v2(self, candidati, scartati, adesso):
        """Mette in coda per la v2 i candidati e gli scartati di questa valutazione. Errori solo nel log."""
        try:
            elementi = [(c[3], c[2], self.nomi_societa(c[2]), "candidato") for c in candidati]
            elementi += [(x["notizia"], x["simbolo"], self.nomi_societa(x["simbolo"]), "scartato") for x in scartati or ()]
            if elementi:
                classifica_v2.accoda(self.diario.db, elementi, adesso)
        except Exception:
            LOG.exception("coda della classificazione v2")

    def aggiorna_v2(self, adesso):
        """Riceve il risultato della v2 e avvia la voce successiva: una alla volta, una ogni 20 secondi."""
        try:
            try:
                r, esito = self.coda_v2.get_nowait()
                self.v2_attiva = False
                classifica_v2.salva(self.diario.db, r, esito, adesso)
                if esito["errore"]:
                    LOG.warning("classificazione v2 · %s · %s", r["simbolo"], esito["errore"])
            except queue.Empty:
                pass
            if adesso >= self.prossimo_recupero:
                self.prossimo_recupero = adesso+600
                classifica_v2.recupera(self.diario.db, adesso, self.nomi_societa)
            chiave = self.groq.chiave
            if self.v2_attiva or not chiave or adesso < self.prossimo_v2:
                return
            r = classifica_v2.prossimo(self.diario.db, adesso)
            if not r:
                return
            r = dict(r)
            self.v2_attiva, self.prossimo_v2 = True, adesso+classifica_v2.INTERVALLO
            key, secret = self.key, self.secret

            def esegui():
                try:
                    esito = classifica_v2.lavora(r, chiave, key, secret)
                except Exception as e:   # anche un errore imprevisto deve liberare la coda
                    esito = dict(chiamate=0, fonte_testo="", testo="", titolo="", risultato=None,
                                 errore=f"errore interno: {type(e).__name__}", attesa=600)
                self.coda_v2.put((r, esito))
            threading.Thread(target=esegui, daemon=True).start()
        except Exception:
            LOG.exception("classificazione v2")

    def assegna_punteggio(self, candidato, regola, lettura, adesso):
        """Calcola e salva il punteggio del segnale appena registrato (per il conto selettivo)."""
        rapporto, movimento, simbolo, n = candidato
        try:
            p = self.prezzi.get(simbolo)
            totale, parti = punteggio.calcola(regola, rapporto, movimento, lettura,
                                              classifica.valutazione(self.diario.db, n.titolo),
                                              bool(n.originale), adesso, p.fine if p else None)
            with self.diario.db:
                self.diario.db.execute("""UPDATE segnali SET punteggio=?, punteggio_dettaglio=?
                    WHERE simbolo=? AND segnale=? AND titolo=? AND punteggio IS NULL""",
                    (totale, punteggio.testo(totale, parti), simbolo, adesso, n.titolo))
        except Exception:
            LOG.exception("punteggio del segnale %s", simbolo)

    def idoneo(self, simbolo, adesso):
        """Filtro di qualita' (prezzo minimo e controvalore) prima di registrare un segnale."""
        ok, motivo = qualita.idoneo(self.prezzi.get(simbolo), giornaliero(simbolo))
        chiave = (datetime.fromtimestamp(adesso).date(), simbolo)
        if not ok and chiave not in self.scartati_qualita:
            self.scartati_qualita.add(chiave)
            LOG.info("segnale escluso dal filtro di qualità · %s · %s", simbolo, motivo)
        return ok

    def volumi_medi(self):
        return {s.simbolo: trend.volume_medio(giornaliero(s.simbolo), self.prezzi[s.simbolo].inizio)
                for s in self.lista if s.tipo == "azione" and s.simbolo in self.prezzi}

    def valuta_apertura(self, notizie, adesso):
        """Regola «Notizia prima dell'apertura». Errori solo nel log."""
        try:
            candidati = esamina_apertura(self.lista, self.prezzi, notizie, adesso, self.volumi_medi(),
                                         self.eventi_groq())
            return self.valuta_ingresso(candidati, adesso, regola=REGOLA_APERTURA)
        except Exception:
            LOG.exception("valutazione della regola prima dell'apertura")
            return []

    def valuta_momentum(self, notizie, adesso):
        try:
            azioni = [s for s in self.lista if s.tipo == "azione"]
            con_notizia = frozenset(s.simbolo for s in azioni if notizie_strumento(s, notizie, adesso, 5400))
            volumi = {s.simbolo: trend.volume_medio(giornaliero(s.simbolo), self.prezzi[s.simbolo].inizio)
                      for s in azioni if s.simbolo in self.prezzi}
            capitale, costi = self.capitale_costi
            notificati = []
            for rottura in esamina_momentum(azioni, self.prezzi, adesso, con_notizia, volumi):
                if not self.idoneo(rottura.simbolo, adesso):
                    continue
                if self.diario.registra_momentum(rottura, self.prezzi, adesso, capitale, costi,
                                                 self.contesto(rottura.simbolo, adesso)):
                    notificati.append(f"{rottura.simbolo} ({rottura.schema})")
            if notificati:
                self.avvisa("Momentum senza notizia · " + ", ".join(notificati))
            return notificati
        except Exception:
            LOG.exception("valutazione dei segnali momentum")
            return []

    def misure(self, adesso):
        try:
            notte.registra(self.diario.db, adesso)
            notte.segui(self.diario.db, self.prezzi, adesso)
        except Exception:
            LOG.exception("overnight: titoli seguiti")
        try:
            aggiorna_barre(self.diario.db, self.prezzi, adesso)
            aggiorna_controlli(self.diario.db, adesso)
        except Exception:
            LOG.exception("aggiornamento di barre e controlli")
        try:
            uscite.aggiorna_z(self.diario.db, adesso, giornaliero)
        except Exception:
            LOG.exception("uscita Z")
        try:
            notte.aggiorna(self.diario.db, adesso)
        except Exception:
            LOG.exception("uscita overnight")

    # ------------------------------------------------------------ prezzi in diretta e IEX

    def leggi_diretta(self, adesso):
        nuovi_articoli = False
        for _ in range(600):
            if not self.live:
                break
            try:
                tipo, dato = self.live.eventi.get_nowait()
            except queue.Empty:
                break
            if tipo == "tick":
                precedente = self.ultimi_tick.get(dato.simbolo)
                if precedente and dato.tempo < precedente.tempo:
                    continue
                self.ultimi_tick[dato.simbolo] = dato
                elenco = self.scambi.setdefault(dato.simbolo, [])
                if len(elenco) < 2000:
                    elenco.append((dato.tempo, dato.prezzo, dato.valuta))
                self.imposta_stato("Prezzi", "stream Yahoo connesso", adesso)
                esito = self.diario.uscita_da_scambio(self.posizione(), dato, self.prezzi.get(dato.simbolo), adesso)
                if esito:
                    self.avvisa(esito)
            elif tipo == "articolo":
                self.news_live[dato.url] = dato
                nuovi_articoli = True
            else:
                self.imposta_stato(tipo, dato, adesso)
        if nuovi_articoli and self.prezzi:
            notizie = self.aggiorna_notizie(adesso)
            candidati, scartati = esamina(self.lista, self.prezzi, notizie, adesso, eventi_extra=self.eventi_groq())
            self.valuta_ingresso(candidati, adesso, scartati)
            self.versione += 1

    def imposta_stato(self, flusso, stato, adesso):
        if self.stati_live.get(flusso) != stato:
            self.stati_live[flusso] = stato
            self.stati_dal[flusso] = adesso
            LOG.info("flusso %s · %s", flusso, stato)

    def aggiorna_iex(self, adesso):
        try:
            risultato = self.coda_iex.get_nowait()
        except queue.Empty:
            risultato = None
        if risultato is not None:
            self.iex_attivo = False
            if isinstance(risultato, str):
                self.iex_stato, self.denaro, self.ultime_iex = risultato, None, {}
                self.prossimo_iex = adesso+60
            else:
                self.ultime_iex = risultato
                self.iex_stato = "IEX · lettura completata"
        richiesti = self.diario.posizioni_lettera(adesso, self.ultime_iex)
        r = self.diario.recente()
        self.denaro = None
        if r and r["manuale"] == "aperta" and r["valuta"] == "USD" and "." not in r["simbolo"] and adesso < r["fine"]:
            richiesti.add(r["simbolo"])
            q = self.ultime_iex.get(r["simbolo"])
            if q and 0 <= adesso-q[0] <= 15:
                self.denaro = (r["simbolo"], q[0], q[1])
        if self.iex_attivo or adesso < self.prossimo_iex or not self.key or not self.secret or not richiesti:
            return
        self.iex_attivo = True
        self.prossimo_iex = adesso+5

        def ricevi(simboli, key, secret):
            try:
                self.coda_iex.put(quotazioni_iex(simboli, key, secret))
            except Exception as e:
                self.coda_iex.put("IEX indisponibile · "+str(e)[:100])
        threading.Thread(target=ricevi, args=(sorted(richiesti), self.key, self.secret), daemon=True).start()

    def quotazione_ai(self, r, quando):
        p = self.prezzi.get(r["simbolo"])
        if (not p or p.valuta != r["valuta"] or p.fine != r["fine"] or p.ritardo not in (0, None)
                or not p.inizio <= quando < p.fine):
            return None, None
        tick = self.ultimi_tick.get(r["simbolo"])
        if (tick and tick.recente(quando) and tick.tempo >= p.inizio
                and tick.valuta in ("", p.valuta) and self.stati_live.get("Prezzi") == "stream Yahoo connesso"):
            return tick.prezzo, tick.tempo
        if p.fresco(quando):
            t, prezzo, _ = p.barre[-1]
            return prezzo, t+60
        return None, None

    def prezzo_consegna(self, r, quando, consulta):
        simbolo = r["simbolo"]
        if self.key and self.secret and r["valuta"] == "USD" and "." not in simbolo and quando < r["fine"]:
            q = self.ultime_iex.get(simbolo)
            if consulta and (not q or not 0 <= quando-q[0] <= 5):
                try:
                    q = quotazioni_iex([simbolo], self.key, self.secret).get(simbolo)
                except (OSError, ValueError, TypeError, KeyError):
                    pass
            riferimento = time.time() if consulta else quando
            if q and 0 <= riferimento-q[0] <= 15 and riferimento < r["fine"]:
                return Riscontro("Alpaca IEX", q[0], q[1], q[2])
        quando = time.time() if consulta else quando
        prezzo, ts = self.quotazione_ai(r, quando)
        if prezzo:
            tick = self.ultimi_tick.get(simbolo)
            fonte = "Yahoo · scambio" if tick and tick.tempo == ts else "Yahoo · chiusura minuto"
            return Riscontro(fonte, ts, ultimo=prezzo)

    def aggiorna_portafogli(self, adesso):
        """Apre e chiude le operazioni virtuali; ogni chiusura avvisata va in coda Telegram."""
        try:
            self.portafogli.apri(adesso)
            scambi, self.scambi = self.scambi, {}
            chiusure = self.portafogli.aggiorna(self.prezzi, adesso, scambi)
            chiusure += self.conto.aggiorna(self.prezzi, adesso, scambi, self.ultimi_tick)
            self.conto.apri(adesso, self.prezzi, self.ultimi_tick)
            if chiusure and self.diario.cieca():
                # Modalita' cieca: chiusure dei portafogli e limiti dei conti restano nel log, senza Telegram.
                for _, _, testo in chiusure:
                    LOG.info("portafoglio (modalità cieca, non inviato) · %s", testo)
                chiusure = []
            if chiusure:
                with self.diario.db:
                    for segnale_id, operazione, testo in chiusure:
                        LOG.info("portafoglio · %s", testo)
                        self.diario.db.execute("""INSERT OR IGNORE INTO telegram_coda
                            (segnale_id,tipo,creato,scade,messaggio) SELECT ?,?,?,?,?
                            WHERE EXISTS(SELECT 1 FROM telegram_chat)""",
                            (segnale_id, f"Portafoglio {operazione}", adesso, adesso+6*3600, testo))
        except Exception:
            LOG.exception("portafogli virtuali")

    def aggiorna_prezzi_realistici(self, adesso):
        """Misura 3b: pianifica e scrive le letture IEX; la rete gira nei thread del lettore."""
        try:
            self.lettore.passo(adesso)
        except Exception:
            LOG.exception("prezzo realistico")

    # ------------------------------------------------------------ Telegram

    def spedisci_telegram(self):
        """Avvia un invio in un thread separato quando la coda ha messaggi pronti."""
        if self.invio and self.invio.is_alive():
            return
        ora = time.time()
        if self.diario.db.execute("""SELECT 1 FROM telegram_coda WHERE (stato='attesa'
                AND (prossimo<=? OR scade<=?)) OR (stato='in invio' AND prossimo<=?) LIMIT 1""",
                (ora, ora, ora)).fetchone():
            self.invio = threading.Thread(target=self._consegna, daemon=True)
            self.invio.start()

    def _consegna(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        try:
            db.row_factory = sqlite3.Row
            consegna(db, self.prezzo_consegna, lambda simbolo: self.prezzi.get(simbolo))
        except Exception:
            LOG.exception("invio Telegram")
        finally:
            db.close()
