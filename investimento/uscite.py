"""Regole di uscita: usate dai portafogli virtuali, dal rigioco e dal backtest.

La prova storica del monitor (colonna «prova» dei segnali) usa sempre la regola attuale
(+5% / -1% / fine seduta). Le altre misurano se un'uscita diversa darebbe risultati migliori
sugli stessi ingressi.

Tipi di regola:
- «fissa»: obiettivo e soglia in percentuale del prezzo d'ingresso.
- «volatilita»: obiettivo e soglia in multipli della volatilita' del titolo su 30 minuti
  (variazione assoluta media per minuto nelle 14 barre prima dell'ingresso per radice di 30).
- «inversione»: obiettivo in percentuale e soglia di sicurezza; esce prima se il trend intraday
  si gira al ribasso (prezzo sotto il VWAP, media a 9 minuti sotto quella a 21 e media a 21 in
  calo sugli ultimi 10 minuti), dopo un'attesa minima dall'ingresso.
- «trailing»: soglia iniziale; quando il guadagno raggiunge l'attivazione la soglia sale al prezzo
  d'ingresso e poi segue il massimo alla distanza indicata. Nessun obiettivo fisso.
In tutti i casi si esce cinque minuti prima della fine della seduta. Le barre passate alle
funzioni sono quelle della seduta, dall'apertura.

Uscita Z (piano 2027, misura 3a), in solo registro e calcolata a seduta conclusa per il segnale e per
gli ingressi di controllo (tabella uscita_z): nessun obiettivo, uscita a tempo 5 minuti prima della
chiusura NYSE dal calendario (comprese le mezze sedute) e stop d'emergenza a k = 3 volte la volatilita'
della seduta residua, stimata all'ingresso e mai aggiornata. Non entra nelle strategie dei portafogli.
"""
import logging
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import trend
from snapshot import decodifica

LOG = logging.getLogger("uscite")
MARGINE_FINE = 300
MINUTI_VOLATILITA = 30

# Uscita Z
K_Z = 3.0
DISTANZA_MASSIMA = 0.15      # stop mai oltre il 15% (piano, 3a)
APERTURA_SALTATA = 300       # primi 5 minuti di seduta esclusi dalla volatilita'
SALTO_MASSIMO = 10           # minuti: coppie di barre piu' distanti escluse dalla volatilita'
MINIMO_RV = 20               # rendimenti minimi per la volatilita' realizzata
SOSPENSIONE = 300            # piu' di 5 minuti senza barre durante la tenuta: sospensione
ATTESA_USCITA = 120          # uscita al denaro a innesco + 120 s (sulle barre: ultima chiusura nota)
PASSO_CONTROLLO = 5          # come statistiche.py
MARGINE_NOTIZIA = 900        # come statistiche.py
# Chiusure anticipate alle 13:00 ET (NYSE, comunicati ICE del 23/12/2025 e del 22/12/2026).
MEZZE_SEDUTE = frozenset({"2026-11-27", "2026-12-24", "2027-11-26", "2028-07-03", "2028-11-24"})
# Festivita' NYSE 2026-2028 (stessi comunicati), per trovare la seduta successiva.
FESTIVI_NYSE = frozenset({
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03", "2026-09-07",
    "2026-11-26", "2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18",
    "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24", "2028-01-17", "2028-02-21", "2028-04-14", "2028-05-29",
    "2028-06-19", "2028-07-04", "2028-09-04", "2028-11-23", "2028-12-25"})


@dataclass(frozen=True)
class Uscita:
    nome: str
    tipo: str            # "fissa", "volatilita", "inversione", "trailing"
    sopra: float         # obiettivo: frazione, o multiplo della volatilita'
    sotto: float         # soglia: frazione, o multiplo della volatilita'
    attivazione: float = 0.0   # trailing: guadagno che attiva l'inseguimento
    distanza: float = 0.0      # trailing: distanza dal massimo
    attesa: int = 0            # inversione: minuti dopo l'ingresso prima di guardare il trend


ATTUALE = Uscita("+5% / −1% (attuale)", "fissa", 0.05, 0.01)
INVERSIONE = Uscita("+5% o inversione (sicurezza −2%)", "inversione", 0.05, 0.02, attesa=5)
TRAILING = Uscita("trailing (−1,5%, insegue dopo +2%)", "trailing", 0.0, 0.015, attivazione=0.02, distanza=0.015)
VOLATILITA = Uscita("volatilità 2σ / 1σ", "volatilita", 2.0, 1.0)

# Le quattro strategie dei portafogli virtuali, nell'ordine dei report (A, B, C, D).
STRATEGIE = (ATTUALE, INVERSIONE, TRAILING, VOLATILITA)

USCITE = (
    ATTUALE,
    Uscita("+2% / −1%", "fissa", 0.02, 0.01),
    Uscita("+3% / −1,5%", "fissa", 0.03, 0.015),
    VOLATILITA,
    Uscita("volatilità 3σ / 1,5σ", "volatilita", 3.0, 1.5),
    INVERSIONE,
    TRAILING,
)


def volatilita_30(barre, i):
    """Volatilita' stimata su 30 minuti all'ingresso nella barra i, in frazione. None se mancano dati."""
    v = trend.escursione([b[1] for b in barre[:i+1]])
    return v*math.sqrt(MINUTI_VOLATILITA) if v else None


def soglie(uscita, barre, i):
    """(obiettivo, soglia) iniziali in prezzo; obiettivo None se la regola non ne ha. None se mancano dati."""
    entrata = barre[i][1]
    if uscita.tipo == "volatilita":
        sigma = volatilita_30(barre, i)
        if not sigma:
            return None
        return entrata*(1+uscita.sopra*sigma), entrata*(1-uscita.sotto*sigma)
    obiettivo = entrata*(1+uscita.sopra) if uscita.sopra else None
    return obiettivo, entrata*(1-uscita.sotto)


def _serie_ema(valori, n):
    """EMA per indice (None prima di n valori)."""
    out = [None]*len(valori)
    k = 2/(n+1)
    for idx in range(len(valori)):
        if idx == n-1:
            out[idx] = sum(valori[:n])/n
        elif idx >= n:
            out[idx] = valori[idx]*k + out[idx-1]*(1-k)
    return out


def _inversioni(barre):
    """Per ogni barra True se il trend intraday e' girato al ribasso a quella chiusura."""
    chiusure = [b[1] for b in barre]
    veloce, lenta = _serie_ema(chiusure, 9), _serie_ema(chiusure, 21)
    out, somma_pv, somma_v = [], 0.0, 0.0
    for idx, (_, p, v) in enumerate(barre):
        somma_pv += p*v
        somma_v += v
        vwap = somma_pv/somma_v if somma_v else None
        giu = (lenta[idx] is not None and idx >= 10 and lenta[idx-10] is not None
               and veloce[idx] < lenta[idx] and lenta[idx] < lenta[idx-10]
               and (vwap is None or p < vwap))
        out.append(giu)
    return out


def percorri(barre, i, fine, uscita=ATTUALE, lacuna=60):
    """Segue l'ingresso alla chiusura della barra i con le barre disponibili.

    Ritorna un dict con stato «chiusa» (rendimento, motivo, ora della barra d'uscita),
    «aperta» (rendimento all'ultima barra) o «incompleta» (lacuna oltre `lacuna` secondi o dati
    insufficienti per la regola)."""
    livelli = soglie(uscita, barre, i)
    if not livelli:
        if uscita.tipo != "volatilita":
            return dict(stato="incompleta", motivo="dati insufficienti")
        # Ingresso nei primi minuti della seduta: la volatilita' si misura appena ci sono abbastanza
        # barre, intanto vale solo la fine seduta (prima si chiudeva subito come «incompleta»).
        livelli = (None, None)
    obiettivo, soglia = livelli
    entrata, ultimo, massimo = barre[i][1], barre[i][0], barre[i][1]
    girato = _inversioni(barre) if uscita.tipo == "inversione" else None
    rendimento = 0.0
    for k in range(i+1, len(barre)):
        t, prezzo, _ = barre[k]
        if t-ultimo > lacuna:
            return dict(stato="incompleta", motivo="lacuna nei dati", ora=t)
        ultimo = t
        rendimento = prezzo/entrata-1
        massimo = max(massimo, prezzo)
        if soglia is None:
            sigma = volatilita_30(barre, k)
            if sigma:
                obiettivo, soglia = entrata*(1+uscita.sopra*sigma), entrata*(1-uscita.sotto*sigma)
        if uscita.tipo == "trailing" and massimo >= entrata*(1+uscita.attivazione):
            soglia = max(soglia, entrata, massimo*(1-uscita.distanza))
        if obiettivo and prezzo >= obiettivo:
            return dict(stato="chiusa", rendimento=rendimento, motivo="obiettivo", ora=t)
        if soglia is not None and prezzo <= soglia:
            motivo = "soglia mobile" if uscita.tipo == "trailing" and soglia >= entrata else "soglia"
            return dict(stato="chiusa", rendimento=rendimento, motivo=motivo, ora=t)
        if girato and girato[k] and t-barre[i][0] >= uscita.attesa*60:
            return dict(stato="chiusa", rendimento=rendimento, motivo="inversione", ora=t)
        if t+60 >= fine-MARGINE_FINE:
            return dict(stato="chiusa", rendimento=rendimento, motivo="fine seduta", ora=t)
    return dict(stato="aperta", rendimento=rendimento, ora=ultimo, obiettivo=obiettivo, soglia=soglia,
                soglia_mobile=uscita.tipo == "trailing" and soglia is not None and soglia >= entrata)


def simula(barre, i, fine, uscita=ATTUALE, lacuna=60):
    """(rendimento lordo, esito) dell'uscita, oppure None se l'operazione non si chiude."""
    esito = percorri(barre, i, fine, uscita, lacuna)
    if esito["stato"] != "chiusa":
        return None
    nome = {"soglia mobile": "soglia"}.get(esito["motivo"], esito["motivo"])
    return esito["rendimento"], nome


def controllo(barre, inizio, fine, escludi_da, escludi_a, uscita=ATTUALE, passo=5, lacuna=60):
    """Rendimenti di ingressi ogni `passo` minuti nella stessa seduta, lontani dal segnale."""
    out = []
    for i, (t, _, _) in enumerate(barre):
        if t < inizio+300 or t+60 > fine-900 or ((t-inizio)//60) % passo or escludi_da <= t+60 <= escludi_a:
            continue
        x = simula(barre, i, fine, uscita, lacuna)
        if x:
            out.append(x[0])
    return out


# ---------------------------------------------------------------- uscita Z (misura 3a)

def ora_legale_usa(d):
    """True se a New York vale l'ora legale: dalla seconda domenica di marzo alla prima di novembre."""
    marzo = date(d.year, 3, 8)
    novembre = date(d.year, 11, 1)
    return marzo+timedelta(days=(6-marzo.weekday()) % 7) <= d < novembre+timedelta(days=(6-novembre.weekday()) % 7)


def giorno_et(t):
    """Data di borsa a New York di un istante della seduta regolare."""
    return (datetime.fromtimestamp(t, timezone.utc)-timedelta(hours=5)).date()


def chiusura_nyse(d):
    """Epoch della chiusura regolare NYSE nella data d: 16:00 ET, 13:00 ET nelle mezze sedute."""
    ora = 13 if d.isoformat() in MEZZE_SEDUTE else 16
    return datetime(d.year, d.month, d.day, ora+(4 if ora_legale_usa(d) else 5), tzinfo=timezone.utc).timestamp()


def seduta_nyse(d):
    return d.weekday() < 5 and d.isoformat() not in FESTIVI_NYSE


def prossima_seduta(d):
    """Prima seduta NYSE dopo la data d (salta fine settimana e festivita')."""
    d += timedelta(days=1)
    while not seduta_nyse(d):
        d += timedelta(days=1)
    return d


def sigma_1m(barre, i, inizio):
    """Volatilita' a 1 minuto fino alla barra i (piano, 3a, punto 4): (sigma, n rendimenti).
    r_j = ln(p_j/p_j-1)/sqrt(g_j), g_j in minuti; esclusi i primi 5 minuti e i salti oltre 10 minuti.
    sigma None se i rendimenti sono meno di 20 o tutti nulli."""
    somma, n, prec = 0.0, 0, None
    for t, p, _ in barre[:i+1]:
        if t < inizio+APERTURA_SALTATA or not p or p <= 0:
            continue
        if prec:
            g = (t-prec[0])/60
            if 0 < g <= SALTO_MASSIMO:
                r = math.log(p/prec[1])/math.sqrt(g)
                somma += r*r
                n += 1
        prec = (t, p)
    if n >= MINIMO_RV and somma > 0:
        return math.sqrt(somma/n), n
    return None, n


def sigma_atr(g, inizio):
    """Riserva: (ATR14 / chiusura precedente) / sqrt(390) dallo storico giornaliero (trend.Giornaliero).
    Lo storico non ha i minimi: il true range e' approssimato con max(massimo, chiusura precedente) -
    min(chiusura, chiusura precedente), che lo sottostima. None se lo storico manca o e' corto."""
    if not g:
        return None
    barre = [b for b in g.barre if b[0] < inizio]
    if len(barre) < 15:
        return None
    intervalli = []
    for (_, c0, _, _), (_, c1, h1, _) in zip(barre[-15:-1], barre[-14:]):
        intervalli.append(max(h1 or c1, c0)-min(c1, c0))
    precedente = barre[-1][1]
    if not precedente or precedente <= 0:
        return None
    valore = sum(intervalli)/len(intervalli)/precedente/math.sqrt(390)
    return valore or None


def livello_z(prezzo, sigma, minuti, costo, k=K_Z):
    """(sigma_res, distanza, livello) dello stop d'emergenza: P*exp(-k*sigma*sqrt(M)), distanza tra
    2 volte il costo dell'operazione completa e il 15%."""
    sigma_res = sigma*math.sqrt(max(minuti, 0))
    distanza = min(max(1-math.exp(-k*sigma_res), 2*costo), DISTANZA_MASSIMA)
    return sigma_res, distanza, prezzo*(1-distanza)


def prezzo_noto(barre, quando, eta=SOSPENSIONE):
    """Ultima chiusura di minuto nota all'istante quando (barra conclusa da al massimo `eta` secondi)."""
    scelta = None
    for t, p, _ in barre:
        if t+60 > quando:
            break
        scelta = (t, p)
    if scelta and quando-(scelta[0]+60) <= eta:
        return scelta[1]
    return None


def percorri_z(barre, i, t_fine, stop=None):
    """Uscita Z dell'ingresso alla chiusura della barra i, controllata sulle chiusure di minuto.
    Ritorna esito ('tempo', 'stop', 'sospensione', 'buco_dati'), t_innesco, t_uscita, p_uscita e flag."""
    t_tempo = t_fine-MARGINE_FINE
    ultimo = barre[i][0]
    esito, innesco, flag = None, None, []
    for k in range(i+1, len(barre)):
        t, p, _ = barre[k]
        if t-ultimo > SOSPENSIONE:
            esito, innesco = "sospensione", t+60
            flag.append("halt")
            break
        ultimo = t
        if stop is not None and p <= stop:
            esito, innesco = "stop", t+60
            break
        if t+60 >= t_tempo:
            esito, innesco = "tempo", t_tempo
            break
    if esito is None:
        if t_tempo-(ultimo+60) <= SOSPENSIONE:
            esito, innesco = "tempo", t_tempo
            flag.append("uscita_ultima_barra")
        else:
            return dict(esito="buco_dati", t_innesco=None, t_uscita=None, p_uscita=None,
                        flag=",".join(flag + ["barre_finite"]))
    uscita = innesco+ATTESA_USCITA
    prezzo = prezzo_noto(barre, uscita)
    if prezzo is None and esito == "tempo":
        prezzo = prezzo_noto(barre, innesco)
        flag.append("prezzo_all_innesco")
    if prezzo is None:
        return dict(esito="buco_dati", t_innesco=innesco, t_uscita=None, p_uscita=None,
                    flag=",".join(flag + ["senza_prezzo_uscita"]))
    return dict(esito=esito, t_innesco=innesco, t_uscita=uscita, p_uscita=prezzo, flag=",".join(flag))


def misura_z(barre, i, inizio, t_fine, costo, g=None, k=K_Z):
    """Riga della tabella uscita_z (senza segnale_id e ruolo) per l'ingresso alla chiusura della barra i.
    I prezzi sono chiusure di minuto: la versione al denaro IEX e' in prezzo_realistico (uscita 'Z')."""
    t_e, p_e = barre[i][0], barre[i][1]
    flag = ["prezzi_barra"]
    sigma, n = sigma_1m(barre, i, inizio)
    fonte = "rv" if sigma else None
    if not sigma:
        sigma = sigma_atr(g, inizio)
        fonte = "atr" if sigma else None
        if sigma:
            flag.append("atr_senza_minimo")
    minuti = max(0, int(round((t_fine-MARGINE_FINE-(t_e+60))/60)))
    sigma_res = distanza = stop = None
    if sigma:
        sigma_res, distanza, stop = livello_z(p_e, sigma, minuti, costo, k)
    else:
        flag.append("senza_sigma")
    esito = percorri_z(barre, i, t_fine, stop)
    if esito["flag"]:
        flag.append(esito["flag"])
    r_lordo = esito["p_uscita"]/p_e-1 if esito["p_uscita"] else None
    return dict(t_ingresso=t_e, p_ingresso=p_e, sigma_1m=sigma, sigma_fonte=fonte, n_ret=n, minuti_resid=minuti,
                sigma_res=sigma_res, k=k, stop_livello=stop, stop_dist=distanza, esito=esito["esito"],
                t_innesco=esito["t_innesco"], t_uscita=esito["t_uscita"], p_uscita=esito["p_uscita"],
                r_lordo=r_lordo, r_netto=r_lordo-costo if r_lordo is not None else None, flag=",".join(flag))


COLONNE_Z = ("segnale_id", "ruolo", "t_ingresso", "p_ingresso", "sigma_1m", "sigma_fonte", "n_ret", "minuti_resid",
             "sigma_res", "k", "stop_livello", "stop_dist", "esito", "t_innesco", "t_uscita", "p_uscita",
             "r_lordo", "r_netto", "flag")


def prepara_z(db):
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS uscita_z(
            segnale_id INTEGER NOT NULL,
            ruolo TEXT NOT NULL CHECK (ruolo IN ('segnale','controllo')),
            t_ingresso REAL NOT NULL,
            p_ingresso REAL,
            sigma_1m REAL, sigma_fonte TEXT CHECK (sigma_fonte IN ('rv','atr')), n_ret INTEGER,
            minuti_resid INTEGER, sigma_res REAL, k REAL DEFAULT 3.0,
            stop_livello REAL, stop_dist REAL,
            esito TEXT CHECK (esito IN ('tempo','stop','sospensione','buco_dati')),
            t_innesco REAL, t_uscita REAL, p_uscita REAL,
            r_lordo REAL, r_netto REAL,
            flag TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (segnale_id, ruolo, t_ingresso))""")


def righe_z(r, costo, g=None):
    """Righe di uscita_z per il segnale r (segnale con barre: colonne barre, b_inizio, b_fine) e per i
    suoi ingressi di controllo, con la stessa selezione di statistiche.controllo_sessione."""
    inizio, fine_b = r["b_inizio"], r["b_fine"]
    barre = [b for b in decodifica(r["barre"]) if inizio <= b[0] < fine_b]
    t_fine = chiusura_nyse(giorno_et(inizio))
    extra = "fine_yahoo_diversa" if abs(t_fine-fine_b) > 60 else ""
    vuota = dict.fromkeys(COLONNE_Z)
    out = []
    i = next((k for k, b in enumerate(barre) if b[0] == r["barra_entrata"]), None)
    if i is None:
        out.append(dict(vuota, segnale_id=r["id"], ruolo="segnale", t_ingresso=r["barra_entrata"], k=K_Z,
                        esito="buco_dati", flag="barra_ingresso_assente"))
    else:
        out.append(dict(misura_z(barre, i, inizio, t_fine, costo, g), segnale_id=r["id"], ruolo="segnale"))
    pubblicata = r["pubblicata"] or r["segnale"]
    for k, (t, _, _) in enumerate(barre):
        if t < inizio+300 or t+60 > fine_b-900 or ((t-inizio)//60) % PASSO_CONTROLLO:
            continue
        if pubblicata-MARGINE_NOTIZIA <= t+60 <= r["segnale"]+MARGINE_NOTIZIA:
            continue
        out.append(dict(misura_z(barre, k, inizio, t_fine, costo, g), segnale_id=r["id"], ruolo="controllo"))
    if extra:
        for x in out:
            x["flag"] = ",".join(f for f in (x["flag"], extra) if f)
    return out


def aggiorna_z(db, adesso=None, giornaliero=None, limite=5):
    """Calcola una sola volta l'uscita Z dei segnali conclusi con la seduta salvata per intero, al massimo
    `limite` segnali per chiamata (una seduta alla volta in memoria). giornaliero: simbolo -> storico
    giornaliero o None, per la volatilita' di riserva. Ritorna i segnali elaborati."""
    from portafogli import costo_completo   # qui per evitare l'import circolare con portafogli
    ids = [r[0] for r in db.execute("""SELECT s.id FROM segnali s JOIN barre_giorno b ON b.giorno=s.giorno
        AND b.simbolo=s.simbolo AND b.fine=s.fine WHERE s.regola<>'Iniziale' AND s.barra_entrata IS NOT NULL
        AND s.entrata>0 AND b.completa=1
        AND NOT EXISTS(SELECT 1 FROM uscita_z z WHERE z.segnale_id=s.id AND z.ruolo='segnale')
        ORDER BY s.id LIMIT ?""", (limite,))]
    segnaposti = ",".join("?"*len(COLONNE_Z))
    for sid in ids:
        r = db.execute("""SELECT s.id, s.simbolo, s.valuta, s.barra_entrata, s.pubblicata, s.segnale, b.barre,
            b.inizio AS b_inizio, b.fine AS b_fine FROM segnali s JOIN barre_giorno b ON b.giorno=s.giorno
            AND b.simbolo=s.simbolo AND b.fine=s.fine WHERE s.id=?""", (sid,)).fetchone()
        try:
            g = giornaliero(r["simbolo"]) if giornaliero else None
            righe = righe_z(r, costo_completo(r["valuta"]), g)
        except Exception:
            LOG.exception("uscita Z del segnale %s", sid)
            righe = [dict(dict.fromkeys(COLONNE_Z), segnale_id=sid, ruolo="segnale", t_ingresso=r["barra_entrata"],
                          k=K_Z, esito="buco_dati", flag="errore_di_calcolo")]
        with db:
            db.executemany(f"INSERT OR IGNORE INTO uscita_z({','.join(COLONNE_Z)}) VALUES({segnaposti})",
                           [tuple(x[c] for c in COLONNE_Z) for x in righe])
    return len(ids)
