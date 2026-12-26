"""Misura 3b del piano 2027: prezzo d'ingresso e d'uscita realistico dalle quote IEX, in solo registro.

Per ogni prova si cerca la quota IEX a t* = t0 + 120 s:
- segnale, ingresso: t0 = invio dell'avviso su Telegram (riscontri_avviso.accettato), alla lettera;
- segnale, uscita A: t0 = innesco dell'uscita del portafoglio A (portafoglio.chiusa), al denaro;
- controllo, a seduta conclusa: t0 = chiusura della barra d'ingresso di controllo (stessa selezione di
  statistiche.controllo_sessione) e innesco della sua uscita A; uscita Z dalla tabella uscita_z.

Regole (piano, 3b): vale l'ultima quota con ts <= t*, eta' <= 15 s, denaro > 0, lettera >= denaro e
spread relativo <= 2% (fonte ask o bid). Senza: la prima quota valida in (t*, t* + 30 s] (ask_avanti,
bid_avanti); poi la chiusura della barra di 1 minuto che contiene t*, piu' (ingresso) o meno (uscita)
meta' dello spread mediano delle ultime 30 quote valide del titolo, 10 bps se non ce ne sono
(barra_spread); altrimenti non_eseguibile (criterio di esclusione P7.1).

Da dove arrivano le quote:
- in diretta, per i segnali: quotazioni_iex di mercati.py (REST, nessuno streaming), una lettura ogni
  5 s da t* - 15 s a t* + 30 s;
- dallo storico IEX di Alpaca (v2/stocks/{simbolo}/quotes, feed=iex) per il controllo, per le uscite Z
  e per le letture in diretta rimaste senza quote o pianificate troppo tardi. Il piano gratuito non da'
  gli ultimi 15 minuti, quindi lo storico si legge almeno 16 minuti dopo t*.
Limiti di frequenza: 140 chiamate al minuto per lo storico e 20 per la diretta, cosi' con le letture
IEX gia' fatte dal motore si resta sotto le 200 al minuto di Alpaca.

Le chiamate di rete girano in thread separati; il database si scrive solo dal ciclo del motore.
Nessuna regola d'ingresso o d'uscita cambia e nessun avviso dipende da queste misure.

Convenzioni della tabella prezzo_realistico:
- le righe d'ingresso hanno uscita='A' ma valgono per tutte le uscite, perche' l'ingresso e' lo stesso;
- t_ingresso lega una riga d'uscita alla riga d'ingresso della stessa prova (= t0 dell'ingresso);
- chiusura_barra e' il prezzo simulato di oggi (chiusura di minuto), per il confronto;
- eta_s = t* - ts_quota: negativa per le quote prese dopo t* (ask_avanti, bid_avanti).
"""
import json
import queue
import re
import sqlite3
import statistics
import threading
import time
from collections import deque
from datetime import datetime, timezone
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

import uscite
from mercati import positivo, quotazioni_iex
from snapshot import decodifica

ATTESA = 120                 # t* = t0 + 120 s
ETA_MASSIMA = 15             # eta' massima della quota a t*
AVANTI = 30                  # finestra dopo t* per ask_avanti / bid_avanti
SPREAD_MASSIMO = 0.02        # spread relativo massimo di una quota valida (soglia di sanita' del piano)
SPREAD_RISERVA = 0.0010      # 10 bps quando non ci sono quote per lo spread mediano
QUOTE_SPREAD = 30            # quote usate per lo spread mediano
PASSO_DIRETTA = 5            # secondi tra due letture in diretta dello stesso simbolo
RITARDO_STORICO = 16*60      # lo storico gratuito esclude gli ultimi 15 minuti
CHIAMATE_STORICO = 140       # al minuto
CHIAMATE_DIRETTA = 20        # al minuto
LOTTO_STORICO = 40           # letture storiche per thread
TENTATIVI = 5
INTERVALLO_PIANO = 10        # secondi tra due pianificazioni
CONSERVA_QUOTE = 3*86400
CONTROLLI_PER_PASSO = 2      # segnali di cui pianificare il controllo a ogni pianificazione
INIZIO_MISURE = "2026-12-18" # inizio del campione di sviluppo
PASSO_CONTROLLO = 5          # come statistiche.py
MARGINE_NOTIZIA = 900        # come statistiche.py
STORICO = "https://data.alpaca.markets/v2/stocks/"
TEMPO_ALPACA = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:\d\d)?$")


SCHEMA_REALISTICO = """CREATE TABLE IF NOT EXISTS prezzo_realistico(
    segnale_id INTEGER NOT NULL,
    ruolo TEXT NOT NULL CHECK (ruolo IN ('segnale','controllo')),
    lato TEXT NOT NULL CHECK (lato IN ('ingresso','uscita')),
    uscita TEXT NOT NULL DEFAULT 'A',
    t0 REAL NOT NULL, t_obiettivo REAL NOT NULL,
    ts_quota REAL, eta_s REAL, denaro REAL, lettera REAL, spread_rel REAL,
    prezzo REAL,
    fonte TEXT CHECK (fonte IN ('ask','bid','ask_avanti','bid_avanti','barra_spread','non_eseguibile')),
    chiusura_barra REAL,
    flag TEXT NOT NULL DEFAULT '',
    t_ingresso REAL, simbolo TEXT, giorno TEXT, letto REAL,
    PRIMARY KEY (segnale_id, ruolo, lato, uscita, t0, t_ingresso))"""
# Letture da fare: una riga per prezzo da misurare, anche dopo un riavvio.
SCHEMA_ATTESE = """CREATE TABLE IF NOT EXISTS prezzo_attese(
    segnale_id INTEGER NOT NULL, ruolo TEXT NOT NULL, lato TEXT NOT NULL, uscita TEXT NOT NULL,
    t0 REAL NOT NULL, t_obiettivo REAL NOT NULL, t_ingresso REAL, simbolo TEXT NOT NULL,
    giorno TEXT, fine REAL, simulato REAL, modo TEXT NOT NULL DEFAULT 'storico',
    stato TEXT NOT NULL DEFAULT 'attesa', tentativi INTEGER NOT NULL DEFAULT 0,
    prossimo REAL NOT NULL DEFAULT 0, errore TEXT, creato REAL,
    PRIMARY KEY (segnale_id, ruolo, lato, uscita, t0, t_ingresso))"""
CHIAVE = "segnale_id=? AND ruolo=? AND lato=? AND uscita=? AND t0=? AND t_ingresso IS ?"


def chiave_di(a):
    """Chiave di una lettura: piu' uscite di controllo possono scattare nello stesso istante (fine seduta),
    quindi la riga d'ingresso a cui appartengono (t_ingresso) fa parte della chiave."""
    return (a["segnale_id"], a["ruolo"], a["lato"], a["uscita"], a["t0"], a["t_ingresso"])


def _ricrea(db, tabella, schema):
    """Versione del 26/12/2026 mattina: chiave senza t_ingresso, che scartava le uscite di controllo con lo
    stesso istante d'innesco. Si ricrea la tabella con la chiave nuova e si copiano le righe. True se ricreata."""
    chiave = [c[1] for c in sorted(db.execute(f"PRAGMA table_info({tabella})"), key=lambda c: c[5]) if c[5]]
    if not chiave or "t_ingresso" in chiave:
        return False
    db.execute(f"ALTER TABLE {tabella} RENAME TO {tabella}_precedente")
    db.execute(schema)
    colonne = ",".join(c[1] for c in db.execute(f"PRAGMA table_info({tabella}_precedente)"))
    db.execute(f"INSERT OR IGNORE INTO {tabella}({colonne}) SELECT {colonne} FROM {tabella}_precedente")
    db.execute(f"DROP TABLE {tabella}_precedente")
    return True


def prepara(db):
    with db:
        db.execute(SCHEMA_REALISTICO)
        db.execute(SCHEMA_ATTESE)
        ricreate = _ricrea(db, "prezzo_realistico", SCHEMA_REALISTICO)
        ricreate = _ricrea(db, "prezzo_attese", SCHEMA_ATTESE) or ricreate
        db.execute("CREATE INDEX IF NOT EXISTS ix_pr_fonte ON prezzo_realistico(fonte)")
        db.execute("CREATE INDEX IF NOT EXISTS ix_attese_stato ON prezzo_attese(stato, modo, t_obiettivo)")
        # Quote IEX lette (diretta e storico), per lo spread mediano e le decisioni in diretta.
        db.execute("""CREATE TABLE IF NOT EXISTS quote_iex(
            simbolo TEXT NOT NULL, ts REAL NOT NULL, denaro REAL, lettera REAL,
            PRIMARY KEY (simbolo, ts)) WITHOUT ROWID""")
        # Segnali di cui e' gia' stato pianificato il controllo (anche quando non ha ingressi).
        db.execute("""CREATE TABLE IF NOT EXISTS prezzo_pianificati(
            segnale_id INTEGER PRIMARY KEY, controlli INTEGER, creato REAL)""")
        if ricreate:
            # Si ripianificano i controlli: le uscite scartate rientrano, le righe gia' presenti restano.
            db.execute("DELETE FROM prezzo_pianificati")


def aggiungi_attese(db, righe, ora):
    """Letture storiche pianificate da altre misure (overnight). righe: dict con segnale_id, ruolo, lato,
    uscita, t0, t_ingresso, simulato, simbolo, giorno, fine (fine della seduta di t0)."""
    with db:
        db.executemany("""INSERT OR IGNORE INTO prezzo_attese(segnale_id,ruolo,lato,uscita,t0,t_obiettivo,t_ingresso,
            simulato,simbolo,giorno,fine,modo,creato) VALUES(?,?,?,?,?,?,?,?,?,?,?,'storico',?)""",
            [(r["segnale_id"], r["ruolo"], r["lato"], r["uscita"], r["t0"], r["t0"]+ATTESA, r["t_ingresso"],
              r["simulato"], r["simbolo"], r["giorno"], r["fine"], ora) for r in righe])


# ------------------------------------------------------------ regole della quota

def spread_valido(denaro, lettera):
    """Spread relativo (sul punto medio) di una quota utilizzabile, altrimenti None."""
    if not (positivo(denaro) and positivo(lettera)) or lettera < denaro:
        return None
    spread = (lettera-denaro)/((lettera+denaro)/2)
    return spread if spread <= SPREAD_MASSIMO else None


def decidi(t_obiettivo, lato, quote, barra=None, spread_mediano=None):
    """Prezzo realistico a t* secondo il piano (3b).

    quote: (ts, denaro, lettera) in qualunque ordine. barra: chiusura della barra di 1 minuto che
    contiene t*, o None. Ritorna un dict con ts_quota, eta_s, denaro, lettera, spread_rel, prezzo,
    fonte e flag."""
    ingresso = lato == "ingresso"
    valide = []
    for ts, denaro, lettera in quote:
        spread = spread_valido(denaro, lettera)
        if spread is not None and ts is not None:
            valide.append((ts, denaro, lettera, spread))
    valide.sort()
    prima = [q for q in valide if t_obiettivo-ETA_MASSIMA <= q[0] <= t_obiettivo]
    if prima:
        scelta, fonte = prima[-1], ("ask" if ingresso else "bid")
    else:
        dopo = [q for q in valide if t_obiettivo < q[0] <= t_obiettivo+AVANTI]
        scelta, fonte = (dopo[0] if dopo else None), ("ask_avanti" if ingresso else "bid_avanti")
    if scelta:
        ts, denaro, lettera, spread = scelta
        return dict(ts_quota=ts, eta_s=t_obiettivo-ts, denaro=denaro, lettera=lettera, spread_rel=spread,
                    prezzo=lettera if ingresso else denaro, fonte=fonte, flag="")
    vuoto = dict(ts_quota=None, eta_s=None, denaro=None, lettera=None, spread_rel=None)
    if positivo(barra):
        flag = ""
        if spread_mediano is None:
            spread_mediano, flag = SPREAD_RISERVA, "spread_10bps"
        meta = spread_mediano/2
        return dict(vuoto, prezzo=barra*(1+meta) if ingresso else barra*(1-meta), fonte="barra_spread", flag=flag)
    return dict(vuoto, prezzo=None, fonte="non_eseguibile", flag="senza_quote_e_barra")


def barra_di(barre, t):
    """Chiusura della barra di 1 minuto che contiene l'istante t, o None."""
    inizio = int(t//60)*60
    return next((p for ts, p, _ in barre if ts == inizio), None)


def spread_mediano(db, simbolo, t):
    """Spread relativo mediano delle ultime 30 quote valide del titolo fino a t (stesso giorno), o None."""
    valori = []
    for denaro, lettera in db.execute("""SELECT denaro, lettera FROM quote_iex WHERE simbolo=? AND ts<=? AND ts>?
            ORDER BY ts DESC LIMIT ?""", (simbolo, t, t-86400, QUOTE_SPREAD*3)):
        s = spread_valido(denaro, lettera)
        if s is not None:
            valori.append(s)
            if len(valori) >= QUOTE_SPREAD:
                break
    return statistics.median(valori) if valori else None


# ------------------------------------------------------------ Alpaca, storico IEX

def tempo_alpaca(testo):
    """Epoch da un tempo RFC 3339 di Alpaca, anche con i nanosecondi."""
    m = TEMPO_ALPACA.match(testo.strip())
    if not m:
        return datetime.fromisoformat(testo).timestamp()
    base, frazione, zona = m.groups()
    zona = "+00:00" if zona in (None, "Z") else zona
    secondi = datetime.fromisoformat(base + zona).timestamp()
    return secondi + (int((frazione or "0")[:6].ljust(6, "0"))/1e6)


def rfc3339(t):
    d = datetime.fromtimestamp(t, timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S") + (f".{d.microsecond:06d}" if d.microsecond else "") + "Z"


def quote_storiche(simbolo, inizio, fine, key, secret, ordine="asc", limite=50):
    """Quote IEX storiche di Alpaca tra inizio e fine (epoch): lista di (ts, denaro, lettera)."""
    parametri = dict(start=rfc3339(inizio), end=rfc3339(fine), feed="iex", limit=limite, sort=ordine)
    req = Request(f"{STORICO}{quote(simbolo, safe='')}/quotes?" + urlencode(parametri),
                  headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret})
    with urlopen(req, timeout=10) as res:
        doc = json.loads(res.read())
    return [(tempo_alpaca(q["t"]), q.get("bp"), q.get("ap")) for q in (doc.get("quotes") or []) if q.get("t")]


class Limitatore:
    """Al massimo `chiamate` nella finestra mobile di `finestra` secondi. Sicuro tra thread."""

    def __init__(self, chiamate, finestra=60.0, orologio=time.monotonic, dormi=time.sleep):
        self.chiamate, self.finestra = chiamate, finestra
        self.orologio, self.dormi = orologio, dormi
        self.fatte = deque()
        self.lock = threading.Lock()

    def attendi(self):
        while True:
            with self.lock:
                adesso = self.orologio()
                while self.fatte and adesso-self.fatte[0] >= self.finestra:
                    self.fatte.popleft()
                if len(self.fatte) < self.chiamate:
                    self.fatte.append(adesso)
                    return
                attesa = self.finestra-(adesso-self.fatte[0])
            self.dormi(max(attesa, 0.01))


# ------------------------------------------------------------ pianificazione

def _sql(db, sql, parametri=()):
    """Esegue una pianificazione; una tabella non ancora creata (Telegram mai collegato) non e' un errore."""
    try:
        with db:
            return db.execute(sql, parametri).rowcount
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return 0
        raise


def pianifica_ingressi(db, ora):
    """Ingresso dei segnali avvisati: t0 = invio su Telegram. Solo azioni USA, quotate su IEX."""
    return _sql(db, """INSERT OR IGNORE INTO prezzo_attese(segnale_id,ruolo,lato,uscita,t0,t_obiettivo,t_ingresso,
            simbolo,giorno,fine,simulato,modo,creato)
        SELECT r.segnale_id,'segnale','ingresso','A',r.accettato,r.accettato+?,r.accettato,s.simbolo,s.giorno,s.fine,
               s.entrata, CASE WHEN ?<=r.accettato+?-10 THEN 'diretta' ELSE 'storico' END, ?
        FROM riscontri_avviso r JOIN segnali s ON s.id=r.segnale_id
        WHERE r.tipo='ingresso' AND r.accettato IS NOT NULL AND s.valuta='USD' AND instr(s.simbolo,'.')=0
          AND s.giorno>=?""", (ATTESA, ora, ATTESA, ora, INIZIO_MISURE))


def pianifica_uscite(db, ora):
    """Uscita A dei segnali con ingresso pianificato: t0 = innesco dell'uscita del portafoglio A."""
    return _sql(db, """INSERT OR IGNORE INTO prezzo_attese(segnale_id,ruolo,lato,uscita,t0,t_obiettivo,t_ingresso,
            simbolo,giorno,fine,simulato,modo,creato)
        SELECT p.segnale_id,'segnale','uscita','A',p.chiusa,p.chiusa+?,a.t0,a.simbolo,a.giorno,a.fine,p.prezzo_out,
               CASE WHEN ?<=p.chiusa+?-10 THEN 'diretta' ELSE 'storico' END, ?
        FROM portafoglio p JOIN prezzo_attese a ON a.segnale_id=p.segnale_id AND a.ruolo='segnale'
             AND a.lato='ingresso'
        WHERE p.strategia='A' AND p.stato='chiusa' AND p.chiusa IS NOT NULL""", (ATTESA, ora, ATTESA, ora))


def ingressi_controllo(barre, inizio, fine, pubblicata, segnale):
    """Indici degli ingressi di controllo, con la stessa selezione di statistiche.controllo_sessione."""
    out = []
    for i, (t, _, _) in enumerate(barre):
        if t < inizio+300 or t+60 > fine-900 or ((t-inizio)//60) % PASSO_CONTROLLO:
            continue
        if pubblicata-MARGINE_NOTIZIA <= t+60 <= segnale+MARGINE_NOTIZIA:
            continue
        out.append(i)
    return out


def pianifica_controlli(db, ora, limite=CONTROLLI_PER_PASSO):
    """A seduta conclusa: ingressi di controllo, loro uscite A e uscite Z (segnale e controllo).
    Aspetta che uscite.aggiorna_z abbia gia' calcolato l'uscita Z del segnale."""
    try:
        ids = [r[0] for r in db.execute("""SELECT a.segnale_id FROM prezzo_attese a
            JOIN segnali s ON s.id=a.segnale_id
            JOIN barre_giorno b ON b.giorno=s.giorno AND b.simbolo=s.simbolo AND b.fine=s.fine
            WHERE a.ruolo='segnale' AND a.lato='ingresso' AND b.completa=1
              AND EXISTS(SELECT 1 FROM uscita_z z WHERE z.segnale_id=a.segnale_id AND z.ruolo='segnale')
              AND NOT EXISTS(SELECT 1 FROM prezzo_pianificati p WHERE p.segnale_id=a.segnale_id)
            ORDER BY a.segnale_id LIMIT ?""", (limite,))]
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return 0
        raise
    for sid in ids:
        r = db.execute("""SELECT a.t0, s.simbolo, s.giorno, s.fine, s.pubblicata, s.segnale, b.barre, b.inizio,
                b.fine AS fine_b FROM prezzo_attese a JOIN segnali s ON s.id=a.segnale_id
            JOIN barre_giorno b ON b.giorno=s.giorno AND b.simbolo=s.simbolo AND b.fine=s.fine
            WHERE a.segnale_id=? AND a.ruolo='segnale' AND a.lato='ingresso'""", (sid,)).fetchone()
        barre = [b for b in decodifica(r["barre"]) if r["inizio"] <= b[0] < r["fine_b"]]
        righe = []
        comuni = (r["simbolo"], r["giorno"], r["fine"], "storico", ora)
        indici = ingressi_controllo(barre, r["inizio"], r["fine_b"], r["pubblicata"] or r["segnale"], r["segnale"])
        for i in indici:
            t, prezzo = barre[i][0], barre[i][1]
            righe.append((sid, "controllo", "ingresso", "A", t+60, t+60+ATTESA, t+60, prezzo, *comuni))
            esito = uscite.percorri(barre, i, r["fine_b"], uscite.ATTUALE, 60)
            if esito["stato"] == "chiusa":
                innesco = esito["ora"]+60
                righe.append((sid, "controllo", "uscita", "A", innesco, innesco+ATTESA, t+60,
                              prezzo*(1+esito["rendimento"]), *comuni))
        for z in db.execute("""SELECT ruolo, t_ingresso, t_innesco, p_uscita FROM uscita_z WHERE segnale_id=?
                AND t_innesco IS NOT NULL AND esito IN ('tempo','stop','sospensione')""", (sid,)):
            legato = r["t0"] if z["ruolo"] == "segnale" else z["t_ingresso"]+60
            righe.append((sid, z["ruolo"], "uscita", "Z", z["t_innesco"], z["t_innesco"]+ATTESA, legato,
                          z["p_uscita"], *comuni))
        with db:
            db.executemany("""INSERT OR IGNORE INTO prezzo_attese(segnale_id,ruolo,lato,uscita,t0,t_obiettivo,
                t_ingresso,simulato,simbolo,giorno,fine,modo,creato) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""", righe)
            db.execute("INSERT OR IGNORE INTO prezzo_pianificati VALUES(?,?,?)", (sid, len(indici), ora))
    return len(ids)


def pianifica(db, ora):
    pianifica_ingressi(db, ora)
    pianifica_uscite(db, ora)
    pianifica_controlli(db, ora)
    with db:
        db.execute("DELETE FROM quote_iex WHERE ts<?", (ora-CONSERVA_QUOTE,))


# ------------------------------------------------------------ lettore

class Lettore:
    """Pianifica e legge i prezzi realistici. passo(ora) va chiamato dal ciclo del motore: non fa rete,
    avvia al massimo un thread per la diretta e uno per lo storico e scrive i risultati arrivati.

    chiavi: funzione senza argomenti che ritorna (key, secret) di Alpaca, cosi' valgono le chiavi
    inserite dopo l'avvio. leggi_diretta, leggi_storico e avvia si sostituiscono nei test."""

    def __init__(self, db, chiavi, leggi_diretta=None, leggi_storico=None, avvia=None):
        self.db = db
        self.chiavi = chiavi
        self.leggi_diretta = leggi_diretta or quotazioni_iex
        self.leggi_storico = leggi_storico or quote_storiche
        self.avvia = avvia or (lambda lavoro: threading.Thread(target=lavoro, daemon=True).start())
        self.risultati = queue.Queue()
        self.diretta_attiva = self.storico_attivo = False
        self.letture = {}
        self.prossimo_piano = 0
        self.limite_storico = Limitatore(CHIAMATE_STORICO)
        self.limite_diretta = Limitatore(CHIAMATE_DIRETTA)
        self.stato = "in attesa"
        self._barre_chiave, self._barre, self._barre_complete = None, [], False
        prepara(db)

    def passo(self, ora):
        self.ricevi(ora)
        if ora >= self.prossimo_piano:
            self.prossimo_piano = ora+INTERVALLO_PIANO
            pianifica(self.db, ora)
            self.fuori_seduta(ora)
        self.decidi_diretta(ora)
        key, secret = self.chiavi()
        if key and secret:
            self.avvia_diretta(ora, key, secret)
            self.avvia_storico(ora, key, secret)

    # ---------------------------------------------------------- scrittura

    def _attesa(self, chiave):
        return self.db.execute(f"SELECT * FROM prezzo_attese WHERE {CHIAVE}", chiave).fetchone()

    def _scrivi(self, a, esito, ora, flag=""):
        simulato = a["simulato"]
        if simulato is None and a["ruolo"] == "segnale" and a["lato"] == "ingresso":
            riga = self.db.execute("SELECT entrata FROM segnali WHERE id=?", (a["segnale_id"],)).fetchone()
            simulato = riga[0] if riga else None
        flag = ",".join(x for x in (esito.get("flag", ""), flag) if x)
        with self.db:
            self.db.execute("""INSERT OR IGNORE INTO prezzo_realistico(segnale_id,ruolo,lato,uscita,t0,t_obiettivo,
                ts_quota,eta_s,denaro,lettera,spread_rel,prezzo,fonte,chiusura_barra,flag,t_ingresso,simbolo,giorno,letto)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (a["segnale_id"], a["ruolo"], a["lato"], a["uscita"], a["t0"], a["t_obiettivo"], esito["ts_quota"],
                 esito["eta_s"], esito["denaro"], esito["lettera"], esito["spread_rel"], esito["prezzo"], esito["fonte"],
                 simulato, flag, a["t_ingresso"], a["simbolo"], a["giorno"], ora))
            self.db.execute("""UPDATE prezzo_attese SET stato='fatta', errore=NULL WHERE segnale_id=? AND ruolo=?
                AND lato=? AND uscita=? AND t0=? AND t_ingresso IS ?""", chiave_di(a))

    def _salva_quote(self, simbolo, quote):
        righe = [(simbolo, ts, denaro, lettera) for ts, denaro, lettera in quote
                 if ts is not None and positivo(denaro) and positivo(lettera) and denaro <= lettera]
        if righe:
            with self.db:
                self.db.executemany("INSERT OR IGNORE INTO quote_iex VALUES(?,?,?,?)", righe)

    def fuori_seduta(self, ora):
        """Una t* oltre la fine della seduta non si puo' eseguire: si registra subito, senza rete."""
        for a in self.db.execute("""SELECT * FROM prezzo_attese WHERE stato='attesa' AND fine IS NOT NULL
                AND t_obiettivo>=fine""").fetchall():
            self._scrivi(a, decidi(a["t_obiettivo"], a["lato"], []), ora, "oltre_la_seduta")

    # ---------------------------------------------------------- risultati dei thread

    def ricevi(self, ora):
        while True:
            try:
                tipo, chiave, dati, errore = self.risultati.get_nowait()
            except queue.Empty:
                return
            if tipo == "fine diretta":
                self.diretta_attiva = False
            elif tipo == "fine storico":
                self.storico_attivo = False
            elif tipo == "diretta":
                if errore:
                    self.stato = "IEX in diretta non disponibile · " + errore
                else:
                    for simbolo, q in (dati or {}).items():
                        self._salva_quote(simbolo, [q[:3]])
                    self.stato = "IEX in diretta · lettura completata"
            elif tipo == "storico":
                self._storico_arrivato(chiave, dati, errore, ora)

    def _storico_arrivato(self, chiave, quote, errore, ora):
        a = self._attesa(chiave)
        if not a or a["stato"] != "attesa":
            return
        if errore:
            tentativi = a["tentativi"]+1
            with self.db:
                self.db.execute("""UPDATE prezzo_attese SET tentativi=?, prossimo=?, errore=?, stato=? WHERE
                    segnale_id=? AND ruolo=? AND lato=? AND uscita=? AND t0=? AND t_ingresso IS ?""",
                    (tentativi, ora+60*tentativi, errore, "errore" if tentativi >= TENTATIVI else "attesa", *chiave))
            self.stato = "storico IEX non disponibile · " + errore
            return
        self._salva_quote(a["simbolo"], quote)
        barra, complete = self._barra(a["giorno"], a["simbolo"], a["t_obiettivo"])
        esito = decidi(a["t_obiettivo"], a["lato"], quote, barra,
                       spread_mediano(self.db, a["simbolo"], a["t_obiettivo"]))
        if esito["fonte"] == "non_eseguibile" and not complete and a["fine"] and ora < a["fine"]+3600:
            # Le barre della seduta non sono ancora salvate per intero: si riprova piu' tardi.
            with self.db:
                self.db.execute("""UPDATE prezzo_attese SET prossimo=? WHERE segnale_id=? AND ruolo=? AND lato=?
                    AND uscita=? AND t0=? AND t_ingresso IS ?""", (ora+600, *chiave))
            return
        self._scrivi(a, esito, ora, "storico" + ("" if barra is not None or esito["fonte"] != "non_eseguibile"
                                                  else ",senza_barre"))

    def _barra(self, giorno, simbolo, t):
        if self._barre_chiave != (giorno, simbolo):
            r = self.db.execute("SELECT barre, completa FROM barre_giorno WHERE giorno=? AND simbolo=?",
                                (giorno, simbolo)).fetchone()
            self._barre_chiave = (giorno, simbolo)
            self._barre, self._barre_complete = (decodifica(r[0]), bool(r[1])) if r else ([], False)
        return barra_di(self._barre, t), self._barre_complete

    # ---------------------------------------------------------- diretta

    def decidi_diretta(self, ora):
        """Letture in diretta concluse: decide con le quote salvate; senza quote passa allo storico."""
        for a in self.db.execute("""SELECT * FROM prezzo_attese WHERE stato='attesa' AND modo='diretta'
                AND t_obiettivo<?""", (ora-AVANTI-5,)).fetchall():
            quote = self.db.execute("""SELECT ts, denaro, lettera FROM quote_iex WHERE simbolo=? AND ts>=? AND ts<=?""",
                                    (a["simbolo"], a["t_obiettivo"]-ETA_MASSIMA, a["t_obiettivo"]+AVANTI)).fetchall()
            esito = decidi(a["t_obiettivo"], a["lato"], [tuple(q) for q in quote])
            if esito["fonte"] in ("barra_spread", "non_eseguibile"):
                with self.db:
                    self.db.execute("""UPDATE prezzo_attese SET modo='storico', errore='diretta senza quote valide'
                        WHERE segnale_id=? AND ruolo=? AND lato=? AND uscita=? AND t0=? AND t_ingresso IS ?""", chiave_di(a))
            else:
                self._scrivi(a, esito, ora, "diretta")

    def avvia_diretta(self, ora, key, secret):
        if self.diretta_attiva:
            return
        righe = self.db.execute("""SELECT DISTINCT simbolo FROM prezzo_attese WHERE stato='attesa' AND modo='diretta'
            AND t_obiettivo-?<=? AND ?<=t_obiettivo+?""", (ETA_MASSIMA, ora, ora, AVANTI)).fetchall()
        simboli = sorted(r[0] for r in righe if ora-self.letture.get(r[0], 0) >= PASSO_DIRETTA)
        if not simboli:
            return
        for s in simboli:
            self.letture[s] = ora
        self.diretta_attiva = True

        def lavoro():
            try:
                self.limite_diretta.attendi()
                self.risultati.put(("diretta", None, self.leggi_diretta(simboli, key, secret), None))
            except Exception as e:
                self.risultati.put(("diretta", None, None, str(e)[:160] or type(e).__name__))
            finally:
                self.risultati.put(("fine diretta", None, None, None))
        self.avvia(lavoro)

    # ---------------------------------------------------------- storico

    def avvia_storico(self, ora, key, secret):
        if self.storico_attivo:
            return
        righe = self.db.execute("""SELECT segnale_id, ruolo, lato, uscita, t0, t_ingresso, t_obiettivo, simbolo FROM prezzo_attese
            WHERE stato='attesa' AND modo='storico' AND t_obiettivo<=? AND prossimo<=?
            ORDER BY t_obiettivo LIMIT ?""", (ora-AVANTI-RITARDO_STORICO, ora, LOTTO_STORICO)).fetchall()
        if not righe:
            return
        lavori = [tuple(r) for r in righe]
        self.storico_attivo = True

        def lavoro():
            try:
                for *chiave, t_obiettivo, simbolo in lavori:
                    try:
                        quote = self.leggi_finestra(simbolo, t_obiettivo, key, secret)
                        self.risultati.put(("storico", tuple(chiave), quote, None))
                    except Exception as e:
                        self.risultati.put(("storico", tuple(chiave), None, str(e)[:160] or type(e).__name__))
            finally:
                self.risultati.put(("fine storico", None, None, None))
        self.avvia(lavoro)

    def leggi_finestra(self, simbolo, t_obiettivo, key, secret):
        """Quote della finestra [t*-15 s, t*+30 s] con al massimo due chiamate: all'indietro da t*, e solo se
        non c'e' una quota valida, in avanti fino a t*+30 s. Gira nel thread dello storico."""
        self.limite_storico.attendi()
        prima = self.leggi_storico(simbolo, t_obiettivo-ETA_MASSIMA, t_obiettivo, key, secret, "desc", 50)
        if any(ts <= t_obiettivo and spread_valido(d, l) is not None for ts, d, l in prima):
            return prima
        self.limite_storico.attendi()
        dopo = self.leggi_storico(simbolo, t_obiettivo+0.000001, t_obiettivo+AVANTI, key, secret, "asc", 50)
        return prima + dopo
