"""Strategia overnight (piano 2027, solo registro): uscita alla chiusura della seduta NYSE successiva.

Per ogni segnale USD (tutte le regole, avvisati e solo registro) si misurano due ingressi:
- N0: chiusura della barra d'ingresso della prova (lo stesso ingresso di A);
- N15: chiusura della prima barra almeno 15 minuti dopo.
L'uscita e' 5 minuti prima della chiusura della seduta successiva dal calendario NYSE, alla chiusura di
minuto nota 120 s dopo (come l'uscita Z). Nessun obiettivo e nessuno stop: la ricerca misura la deriva
senza stop; si registrano il salto d'apertura (gap_apertura) e il minimo toccato, per valutare dopo
qualsiasi stop sulle barre salvate. Gli ingressi di controllo sono quelli di statistiche.py, con N0.

Il giorno dopo il bot non salverebbe le barre del titolo (barre_giorno nasce con una notizia): i titoli
in notte_seguiti restano nella scansione e alla seduta attesa si apre la loro riga di barre_giorno, che
aggiorna_barre completa come le altre. Se la seduta attesa passa senza barre complete la prova e'
buco_dati. I prezzi realistici IEX (uscita 'N0' e 'N15', ingresso 'N15') si pianificano per i segnali
che hanno gia' l'ingresso realistico. Nessun avviso dipende da queste misure.
"""
import logging
from datetime import date, datetime

import prezzo_realistico
import uscite
from snapshot import codifica, decodifica

LOG = logging.getLogger("notte")
ATTESA_N15 = 900
PASSO_CONTROLLO = 5          # come statistiche.py
MARGINE_NOTIZIA = 900        # come statistiche.py
GIORNI_ATTESA = 2            # dopo la seduta attesa, quanto aspettare le barre complete
COLONNE = ("segnale_id", "ruolo", "variante", "t_ingresso", "p_ingresso", "t_innesco", "t_uscita", "p_uscita",
           "gap_apertura", "minimo", "r_lordo", "r_netto", "esito", "flag")


def prepara(db):
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS uscita_notte(
            segnale_id INTEGER NOT NULL,
            ruolo TEXT NOT NULL CHECK (ruolo IN ('segnale','controllo')),
            variante TEXT NOT NULL CHECK (variante IN ('N0','N15')),
            t_ingresso REAL NOT NULL, p_ingresso REAL,
            t_innesco REAL, t_uscita REAL, p_uscita REAL,
            gap_apertura REAL, minimo REAL, r_lordo REAL, r_netto REAL,
            esito TEXT CHECK (esito IN ('chiusura','buco_dati')),
            flag TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (segnale_id, ruolo, variante, t_ingresso))""")
        db.execute("""CREATE TABLE IF NOT EXISTS notte_seguiti(
            segnale_id INTEGER PRIMARY KEY, simbolo TEXT NOT NULL, valuta TEXT, giorno TEXT, fine_segnale REAL,
            giorno_uscita TEXT NOT NULL, stato TEXT NOT NULL DEFAULT 'attesa', creato REAL)""")


def registra(db, ora):
    """Segue i segnali USD della seduta in corso. Ritorna quanti ne aggiunge."""
    righe = db.execute("""SELECT id, simbolo, valuta, giorno, fine FROM segnali s WHERE fine>? AND valuta='USD'
        AND instr(simbolo,'.')=0 AND barra_entrata IS NOT NULL AND regola<>'Iniziale'
        AND NOT EXISTS(SELECT 1 FROM notte_seguiti n WHERE n.segnale_id=s.id)""", (ora,)).fetchall()
    with db:
        for r in righe:
            atteso = uscite.prossima_seduta(uscite.giorno_et(r["fine"]-60))
            db.execute("INSERT OR IGNORE INTO notte_seguiti VALUES(?,?,?,?,?,?,'attesa',?)",
                       (r["id"], r["simbolo"], r["valuta"], r["giorno"], r["fine"], atteso.isoformat(), ora))
    return len(righe)


def simboli(db):
    """Titoli da tenere nella scansione per la seduta successiva."""
    return {r[0] for r in db.execute("SELECT DISTINCT simbolo FROM notte_seguiti WHERE stato='attesa'")}


def segui(db, prezzi, ora):
    """Apre la riga di barre_giorno della seduta attesa per i titoli seguiti. Ritorna le righe aperte."""
    aperte = 0
    with db:
        for r in db.execute("SELECT * FROM notte_seguiti WHERE stato='attesa'").fetchall():
            p = prezzi.get(r["simbolo"])
            if (not p or not p.barre or p.valuta != r["valuta"] or p.inizio <= r["fine_segnale"]
                    or uscite.giorno_et(p.inizio).isoformat() != r["giorno_uscita"]):
                continue
            giorno = datetime.fromtimestamp(p.inizio).date().isoformat()
            aperte += db.execute("""INSERT OR IGNORE INTO barre_giorno(giorno,simbolo,valuta,inizio,fine,barre,
                aggiornato,completa) VALUES(?,?,?,?,?,?,?,0)""",
                (giorno, r["simbolo"], p.valuta, p.inizio, p.fine, codifica(p.barre), ora)).rowcount
    return aperte


def misura(barre0, i, barre2, t_fine, costo):
    """Riga di uscita_notte (senza segnale_id, ruolo e variante) per l'ingresso alla chiusura della barra i."""
    t_e, p_e = barre0[i][0], barre0[i][1]
    t_innesco = t_fine-uscite.MARGINE_FINE
    t_uscita = t_innesco+uscite.ATTESA_USCITA
    flag = ["prezzi_barra"]
    p_u = uscite.prezzo_noto(barre2, t_uscita)
    if p_u is None:
        p_u = uscite.prezzo_noto(barre2, t_innesco)
        flag.append("prezzo_all_innesco")
    if p_u is None:
        return dict(t_ingresso=t_e, p_ingresso=p_e, t_innesco=t_innesco, t_uscita=None, p_uscita=None,
                    gap_apertura=None, minimo=None, r_lordo=None, r_netto=None, esito="buco_dati",
                    flag="senza_prezzo_uscita")
    tenuta = [b[1] for b in barre0[i+1:]] + [b[1] for b in barre2 if b[0]+60 <= t_uscita]
    r = p_u/p_e-1
    return dict(t_ingresso=t_e, p_ingresso=p_e, t_innesco=t_innesco, t_uscita=t_uscita, p_uscita=p_u,
                gap_apertura=barre2[0][1]/barre0[-1][1]-1, minimo=min([p_e]+tenuta)/p_e-1, r_lordo=r,
                r_netto=r-costo, esito="chiusura", flag=",".join(flag))


def _buco(sid, t, variante, flag, ruolo="segnale"):
    riga = dict.fromkeys(COLONNE)
    riga.update(segnale_id=sid, ruolo=ruolo, variante=variante, t_ingresso=t, esito="buco_dati", flag=flag)
    return riga


def righe_segnale(s, b0, b2, costo):
    """Righe di uscita_notte del segnale s (con barra_entrata, pubblicata, segnale) e dei suoi controlli."""
    barre0 = [b for b in decodifica(b0["barre"]) if b0["inizio"] <= b[0] < b0["fine"]]
    barre2 = [b for b in decodifica(b2["barre"]) if b2["inizio"] <= b[0] < b2["fine"]]
    d2 = uscite.giorno_et(b2["inizio"])
    t_fine = uscite.chiusura_nyse(d2)
    extra = "fine_yahoo_diversa" if abs(t_fine-b2["fine"]) > 60 else ""
    out = []
    i = next((k for k, b in enumerate(barre0) if b[0] == s["barra_entrata"]), None)
    if i is None or not barre2:
        out.append(_buco(s["id"], s["barra_entrata"], "N0", "barra_ingresso_assente" if i is None else "barre_assenti"))
    else:
        out.append(dict(misura(barre0, i, barre2, t_fine, costo), segnale_id=s["id"], ruolo="segnale", variante="N0"))
        k = next((k for k, b in enumerate(barre0) if b[0] >= s["barra_entrata"]+ATTESA_N15), None)
        if k is None or barre0[k][0]+60 > b0["fine"]-uscite.MARGINE_FINE:
            out.append(_buco(s["id"], s["barra_entrata"]+ATTESA_N15, "N15", "oltre_la_seduta"))
        else:
            out.append(dict(misura(barre0, k, barre2, t_fine, costo), segnale_id=s["id"], ruolo="segnale",
                            variante="N15"))
        pubblicata = s["pubblicata"] or s["segnale"]
        for j, (t, _, _) in enumerate(barre0):
            if t < b0["inizio"]+300 or t+60 > b0["fine"]-900 or ((t-b0["inizio"])//60) % PASSO_CONTROLLO:
                continue
            if pubblicata-MARGINE_NOTIZIA <= t+60 <= s["segnale"]+MARGINE_NOTIZIA:
                continue
            out.append(dict(misura(barre0, j, barre2, t_fine, costo), segnale_id=s["id"], ruolo="controllo",
                            variante="N0"))
    if extra:
        for x in out:
            x["flag"] = ",".join(f for f in (x["flag"], extra) if f)
    return out


def _letture(db, sid, righe, b0, b2, ora):
    """Prezzi realistici IEX: solo per i segnali con l'ingresso realistico gia' pianificato."""
    a = db.execute("""SELECT t0, simbolo FROM prezzo_attese WHERE segnale_id=? AND ruolo='segnale' AND lato='ingresso'
        AND uscita='A'""", (sid,)).fetchone()
    if not a:
        return
    attese = []
    comuni = dict(segnale_id=sid, simbolo=a["simbolo"])
    for x in righe:
        if x["esito"] != "chiusura":
            continue
        if x["ruolo"] == "segnale" and x["variante"] == "N0":
            legato = a["t0"]
        else:
            legato = x["t_ingresso"]+60
        if x["variante"] == "N15":
            attese.append(dict(comuni, ruolo="segnale", lato="ingresso", uscita="N15", t0=legato, t_ingresso=legato,
                               simulato=x["p_ingresso"], giorno=b0["giorno"], fine=b0["fine"]))
        attese.append(dict(comuni, ruolo=x["ruolo"], lato="uscita", uscita=x["variante"], t0=x["t_innesco"],
                           t_ingresso=legato, simulato=x["p_uscita"], giorno=b2["giorno"], fine=b2["fine"]))
    prezzo_realistico.aggiungi_attese(db, attese, ora)


def aggiorna(db, ora, limite=5):
    """Calcola l'uscita overnight dei segnali seguiti quando la seduta successiva e' salvata per intero.
    Al massimo `limite` segnali per chiamata. Ritorna i segnali chiusi (misurati o buco_dati)."""
    from portafogli import costo_completo   # qui per evitare l'import circolare con portafogli
    fatti = 0
    segnaposti = ",".join("?"*len(COLONNE))
    for r in db.execute("""SELECT * FROM notte_seguiti WHERE stato='attesa' AND fine_segnale<?
            ORDER BY segnale_id LIMIT ?""", (ora, limite)).fetchall():
        sid, atteso = r["segnale_id"], date.fromisoformat(r["giorno_uscita"])
        b2 = db.execute("""SELECT * FROM barre_giorno WHERE simbolo=? AND inizio>? AND completa=1
            ORDER BY inizio LIMIT 1""", (r["simbolo"], r["fine_segnale"])).fetchone()
        if b2 and uscite.giorno_et(b2["inizio"]) != atteso:
            b2 = None
        s = db.execute("SELECT * FROM segnali WHERE id=?", (sid,)).fetchone()
        b0 = db.execute("SELECT * FROM barre_giorno WHERE giorno=? AND simbolo=?", (r["giorno"], r["simbolo"])).fetchone()
        if not b2 or not s or not b0:
            if ora < uscite.chiusura_nyse(atteso)+GIORNI_ATTESA*86400:
                continue
            righe = [_buco(sid, s["barra_entrata"] if s else r["fine_segnale"], "N0",
                           "seduta_successiva_assente" if not b2 else "barre_segnale_assenti")]
        else:
            try:
                righe = righe_segnale(s, b0, b2, costo_completo(r["valuta"]))
            except Exception:
                LOG.exception("uscita overnight del segnale %s", sid)
                righe = [_buco(sid, s["barra_entrata"], "N0", "errore_di_calcolo")]
        with db:
            db.executemany(f"INSERT OR IGNORE INTO uscita_notte({','.join(COLONNE)}) VALUES({segnaposti})",
                           [tuple(x[c] for c in COLONNE) for x in righe])
            db.execute("UPDATE notte_seguiti SET stato=? WHERE segnale_id=?",
                       ("fatta" if righe[0]["esito"] == "chiusura" else "buco_dati", sid))
        if b2 and b0 and righe[0]["esito"] == "chiusura":
            _letture(db, sid, righe, b0, b2, ora)
        fatti += 1
    return fatti


def righe_testo(db):
    """Righe per /portafoglio: prove overnight per segnale, netto medio dopo i costi stimati."""
    out = []
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='uscita_notte'").fetchone():
        return out   # tabella creata dal motore: un database senza motore non ha prove overnight
    for variante, nome in (("N0", "ingresso al segnale"), ("N15", "ingresso a +15 minuti")):
        n, medio, vinte = db.execute("""SELECT COUNT(*), AVG(r_netto), COALESCE(SUM(r_netto>0),0) FROM uscita_notte
            WHERE ruolo='segnale' AND variante=? AND esito='chiusura'""", (variante,)).fetchone()
        if n:
            out.append(f"{variante} · {nome}: {n} prove · netto medio {medio:+.2%} · {vinte} in utile")
    return out
