"""Verifica statistica del campione 2027 (piano operativo, sezione 4), versione ridotta.

Contiene solo: somme per seduta, test t con errori raggruppati per seduta (CR1), bootstrap per seduta
(b = 1 e stazionario con la lunghezza dei blocchi di Politis-White, correzione di Patton-Politis-White),
Holm e potenza. Niente Romano-Wolf StepM, Hansen SPA, Deflated Sharpe ne' e-process: gli indicatori che
li richiedono restano «in raccolta».

Distribuzioni senza scipy:
- normale: statistics.NormalDist;
- t di Student: coda calcolata con la beta incompleta regolarizzata, I_x(gl/2, 1/2) con x = gl/(gl+t^2),
  valutata con la frazione continua di Lentz (Numerical Recipes, 2a ed., par. 6.4). Nei test coincide con i
  valori tabulati alla terza cifra decimale.

Indicatori per la dashboard /verifica (sezione 7 del piano): 1 avanzamento, 4 slippage reale, 5 costo
stimato, 6 qualita' dei dati, 8 latenza umana. Nessuno mostra rendimenti, vincite o confronti.
Le query leggono una seduta o un segnale alla volta: niente tabelle intere in memoria.
"""
import math
import sqlite3
import statistics
from datetime import datetime, timedelta
from statistics import NormalDist

import numpy as np

import registro_prove
from momentum import REGOLA_MOMENTUM
from portafogli import fx_per_lato
from snapshot import decodifica

INIZIO_SVILUPPO = "2026-12-18"
INIZIO_VERIFICA = "2027-02-01"
N_MAX = 200
DELTA = 0.002                 # effetto di riferimento: +0,20 punti per prova (P4)
SIGMA_D_PARTENZA = 0.0092     # sigma_d di partenza (P4)
ICC_IPOTIZZATO = 0.3
MIN_CONTROLLI = 6             # P7.2
MIN_SEDUTE_T, MIN_PROVE_T = 30, 50
MIN_SEDUTE_PW = 40
MIN_PROVE_SD, MIN_SEDUTE_ICC = 30, 20
REGOLE_ESCLUSE = (REGOLA_MOMENTUM, "Iniziale")
SEDUTE_RITMO = 20


# ---------------------------------------------------------------- distribuzioni

def _frazione_beta(a, b, x, iterazioni=300, eps=3e-16):
    piccolo = 1e-300
    qab, qap, qam = a+b, a+1.0, a-1.0
    c, d = 1.0, 1.0-qab*x/qap
    d = 1.0/(d if abs(d) > piccolo else piccolo)
    h = d
    for m in range(1, iterazioni+1):
        m2 = 2*m
        aa = m*(b-m)*x/((qam+m2)*(a+m2))
        d = 1.0+aa*d
        d = 1.0/(d if abs(d) > piccolo else piccolo)
        c = 1.0+aa/c
        c = c if abs(c) > piccolo else piccolo
        h *= d*c
        aa = -(a+m)*(qab+m)*x/((a+m2)*(qap+m2))
        d = 1.0+aa*d
        d = 1.0/(d if abs(d) > piccolo else piccolo)
        c = 1.0+aa/c
        c = c if abs(c) > piccolo else piccolo
        delta = d*c
        h *= delta
        if abs(delta-1.0) < eps:
            break
    return h


def beta_incompleta(a, b, x):
    """Beta incompleta regolarizzata I_x(a, b)."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    bt = math.exp(math.lgamma(a+b)-math.lgamma(a)-math.lgamma(b)+a*math.log(x)+b*math.log1p(-x))
    if x < (a+1)/(a+b+2):
        return bt*_frazione_beta(a, b, x)/a
    return 1.0-bt*_frazione_beta(b, a, 1.0-x)/b


def t_coda_destra(t, gl):
    """P(T > t) per una t di Student con gl gradi di liberta'."""
    if math.isinf(t):
        return 0.0 if t > 0 else 1.0
    coda = 0.5*beta_incompleta(gl/2.0, 0.5, gl/(gl+t*t))
    return coda if t >= 0 else 1.0-coda


# ---------------------------------------------------------------- statistiche per seduta

def indici_seduta(giorni):
    """Indici di seduta 0..G-1 in ordine di calendario, e l'elenco ordinato delle sedute."""
    ordine = sorted(set(giorni))
    posizione = {g: k for k, g in enumerate(ordine)}
    return np.array([posizione[g] for g in giorni], dtype=int), ordine


def per_seduta(valori, sid, G):
    """Somme per seduta: (N,) -> (G,), (N, K) -> (G, K)."""
    valori = np.asarray(valori, float)
    sid = np.asarray(sid, int)
    if valori.ndim == 1:
        return np.bincount(sid, weights=valori, minlength=G)
    return np.stack([np.bincount(sid, weights=valori[:, k], minlength=G) for k in range(valori.shape[1])], axis=1)


def t_raggruppato(d, sid):
    """Media per prova con errore standard raggruppato per seduta (CR1) e p unilaterale per H1: mu > 0.
    sufficiente e' False sotto 30 sedute o 50 prove: in quel caso il piano ammette solo le descrittive."""
    d = np.asarray(d, float)
    sid = np.asarray(sid, int)
    N = len(d)
    if N < 2:
        return None
    G = int(sid.max())+1
    mu = float(d.mean())
    if G < 2:
        return dict(media=mu, se=None, t=None, gl=0, p_unilaterale=None, sedute=G, prove=N, sufficiente=False)
    S = per_seduta(d-mu, sid, G)
    se = math.sqrt(G/(G-1)*float(np.sum(S**2))/N**2)
    t = mu/se if se > 0 else (math.inf if mu > 0 else (-math.inf if mu < 0 else 0.0))
    return dict(media=mu, se=se, t=t, gl=G-1, p_unilaterale=t_coda_destra(t, G-1), sedute=G, prove=N,
                sufficiente=G >= MIN_SEDUTE_T and N >= MIN_PROVE_T)


def lunghezza_blocco_pw(x):
    """Lunghezza media dei blocchi del bootstrap stazionario (Politis-White 2004, con la correzione
    D_SB = 2 g(0)^2 di Patton-Politis-White 2009), sulla serie delle medie per seduta."""
    x = np.asarray(x, float)
    n = len(x)
    if n < 4:
        return 1.0
    x = x-x.mean()
    acov0 = float(x @ x)/n
    if acov0 <= 0:
        return 1.0
    kn = max(5, int(math.sqrt(math.log10(n))))
    mmax = min(int(math.ceil(math.sqrt(n)))+kn, n-1)
    acov = np.array([float(x[:n-k] @ x[k:])/n for k in range(mmax+1)])
    rho = acov/acov[0]
    soglia = 2.0*math.sqrt(math.log10(n)/n)
    m = max(mmax-kn, 0)
    for mm in range(0, max(mmax-kn, 0)+1):
        if np.all(np.abs(rho[mm+1:mm+kn+1]) < soglia):
            m = mm
            break
    M = min(2*m, mmax)
    if M == 0:
        return 1.0
    k = np.arange(-M, M+1)
    u = np.abs(k)/M
    lam = np.where(u <= 0.5, 1.0, np.where(u <= 1.0, 2.0*(1.0-u), 0.0))
    ac = acov[np.abs(k)]
    g0 = float(np.sum(lam*ac))
    G_ = float(np.sum(lam*np.abs(k)*ac))
    if g0 <= 0:
        return 1.0
    b = (2.0*G_**2/(2.0*g0**2))**(1/3)*n**(1/3)
    return float(np.clip(b, 1.0, n/4))


def indici_stazionari(G, b, rng):
    """Indici di un ricampionamento stazionario di G sedute con blocchi di lunghezza media b."""
    p = 1.0/b
    idx = np.empty(G, int)
    idx[0] = rng.integers(G)
    salti = rng.random(G) < p
    nuovi = rng.integers(G, size=G)
    for t in range(1, G):
        idx[t] = nuovi[t] if salti[t] else (idx[t-1]+1) % G
    return idx


def bootstrap_seduta(d, sid, B=2000, b=1.0, livello=0.95, seed=0):
    """Intervallo bootstrap per la media per prova, ricampionando sedute intere.
    b=1: sedute indipendenti; b='auto': stazionario con b di Politis-White sulle medie per seduta, solo
    con almeno 40 sedute (sotto si usa b=1 e lo si dichiara in «nota»); b>1: stazionario con quella media."""
    d = np.asarray(d, float)
    sid = np.asarray(sid, int)
    G = int(sid.max())+1
    S = per_seduta(d, sid, G)
    cnt = np.bincount(sid, minlength=G).astype(float)
    nota = ""
    if b == "auto":
        if G >= MIN_SEDUTE_PW:
            b = lunghezza_blocco_pw(S/cnt)
        else:
            b, nota = 1.0, f"b=1 dichiarato: {G} sedute, Politis-White richiede almeno {MIN_SEDUTE_PW}"
    b = float(b)
    rng = np.random.default_rng(seed)
    if b <= 1.0:
        idx = rng.integers(G, size=(B, G))
        stime = S[idx].sum(1)/cnt[idx].sum(1)
    else:
        stime = np.empty(B)
        for r in range(B):
            idx = indici_stazionari(G, b, rng)
            stime[r] = S[idx].sum()/cnt[idx].sum()
    a = (1-livello)/2
    basso, alto = np.quantile(stime, [a, 1-a])
    return dict(media=float(S.sum()/cnt.sum()), ic=(float(basso), float(alto)), b=b, livello=livello, B=B,
                metodo="sedute indipendenti" if b <= 1.0 else "stazionario per seduta", nota=nota)


def holm(p, alpha=0.05):
    """Procedura di Holm: (rifiutate, p aggiustati) nello stesso ordine dei p dati."""
    p = [float(x) for x in p]
    m = len(p)
    ordine = sorted(range(m), key=lambda i: p[i])
    rifiutate, aggiustati = [False]*m, [0.0]*m
    massimo, continua = 0.0, True
    for j, i in enumerate(ordine):
        massimo = max(massimo, min(1.0, (m-j)*p[i]))
        aggiustati[i] = massimo
        if continua and p[i] <= alpha/(m-j):
            rifiutate[i] = True
        else:
            continua = False
    return rifiutate, aggiustati


def icc_anova(d, sid):
    """Correlazione intra-seduta stimata con l'ANOVA a una via (stimatore troncato a 0). None se non stimabile."""
    d = np.asarray(d, float)
    sid = np.asarray(sid, int)
    G = int(sid.max())+1
    N = len(d)
    if G < 2 or N <= G:
        return None
    cnt = np.bincount(sid, minlength=G).astype(float)
    medie = per_seduta(d, sid, G)/cnt
    m0 = (N-(cnt**2).sum()/N)/(G-1)
    msb = float((cnt*(medie-d.mean())**2).sum())/(G-1)
    msw = float(((d-medie[sid])**2).sum())/(N-G)
    denominatore = msb+(m0-1)*msw
    if denominatore <= 0:
        return 0.0
    return max(0.0, (msb-msw)/denominatore)


def potenza_report(d, sid, delta=DELTA, alpha=0.045, infl_gs=1.026, beta=0.20):
    """Prove richieste ed effetto minimo rilevabile. Usa solo la dispersione, mai la media osservata.
    Sotto 30 prove sd = sigma_d di partenza; sotto 20 sedute ICC ipotizzato 0,3 (piano, 4.7).
    n_max_cieco e' la formula del ricalcolo in cieco di P4: clip(ceil(161 (s_d/0,92%)^2), 200, 300)."""
    d = np.asarray(d, float)
    sid = np.asarray(sid, int)
    N = len(d)
    G = int(sid.max())+1 if N else 0
    if N >= MIN_PROVE_SD:
        sd, fonte_sd = float(d.std(ddof=1)), "stimata"
    else:
        sd, fonte_sd = SIGMA_D_PARTENZA, "ipotizzata"
    icc = icc_anova(d, sid) if G >= MIN_SEDUTE_ICC else None
    fonte_icc = "stimata" if icc is not None else "ipotizzata"
    icc = ICC_IPOTIZZATO if icc is None else icc
    prove_per_seduta = N/G if G else 1.5
    deff = 1+(prove_per_seduta-1)*icc
    z = NormalDist()
    z_a, z_b = z.inv_cdf(1-alpha), z.inv_cdf(1-beta)
    n_richiesto = ((z_a+z_b)*sd/delta)**2*deff*infl_gs
    mde = (z_a+z_b)*sd*math.sqrt(deff/N) if N else None
    n_max_cieco = int(min(300, max(200, math.ceil(161*(sd/SIGMA_D_PARTENZA)**2))))
    return dict(sd=sd, fonte_sd=fonte_sd, icc=icc, fonte_icc=fonte_icc, deff=deff,
                n_richiesto=int(math.ceil(n_richiesto)), mde_ora=mde, n_max_cieco=n_max_cieco, prove=N, sedute=G)


# ---------------------------------------------------------------- prove dal database

def _tabella(db, nome):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nome,)).fetchone())


def n_max(db):
    """N_max in vigore: l'ultimo annotato nel registro delle prove (famiglia P, ipotesi N_max), altrimenti 200."""
    if not _tabella(db, "registro_prove"):
        return N_MAX
    return int(registro_prove.ultimo_valore(db, "P", "N_max", "n_max", N_MAX))


def prove_primarie(db, da=INIZIO_VERIFICA, a=None):
    """Prove dell'ipotesi primaria (P1): segnali delle regole sulle notizie entrati nel conto A «primi
    arrivati», con ingresso alla lettera e uscita A al denaro realistici. Per ogni segnale un dict con
    stato 'valida', 'in_attesa', 'non_eseguibile', 'uscita_assente' o 'pochi_controlli' (P7); d e' la
    differenza con la media dei controlli, solo per le valide. Uso interno: la dashboard mostra conteggi."""
    for nome in ("conto_operazioni", "prezzo_realistico", "prezzo_attese", "prezzo_pianificati"):
        if not _tabella(db, nome):
            return []
    sql = """SELECT s.id, s.giorno FROM segnali s WHERE s.giorno>=? AND s.regola NOT IN (?,?)
        AND EXISTS(SELECT 1 FROM conto_operazioni c WHERE c.segnale_id=s.id AND c.conto='A' AND c.stato<>'saltata')"""
    par = [da, *REGOLE_ESCLUSE]
    if a:
        sql += " AND s.giorno<=?"
        par.append(a)
    out = []
    for sid, giorno in db.execute(sql + " ORDER BY s.giorno, s.id", par).fetchall():
        out.append(dict(segnale_id=sid, giorno=giorno, **_prova(db, sid)))
    return out


def _prova(db, sid):
    ingresso = db.execute("""SELECT t0, prezzo, fonte FROM prezzo_realistico WHERE segnale_id=? AND ruolo='segnale'
        AND lato='ingresso' ORDER BY t0 LIMIT 1""", (sid,)).fetchone()
    if not ingresso:
        attesa = db.execute("SELECT 1 FROM prezzo_attese WHERE segnale_id=? AND ruolo='segnale' AND lato='ingresso'",
                            (sid,)).fetchone()
        return dict(stato="in_attesa" if attesa else "non_eseguibile", d=None)
    if ingresso[2] == "non_eseguibile":
        return dict(stato="non_eseguibile", d=None)
    if db.execute("SELECT 1 FROM prezzo_attese WHERE segnale_id=? AND stato='attesa' LIMIT 1", (sid,)).fetchone() \
            or not db.execute("SELECT 1 FROM prezzo_pianificati WHERE segnale_id=?", (sid,)).fetchone():
        return dict(stato="in_attesa", d=None)
    uscita = db.execute("""SELECT prezzo FROM prezzo_realistico WHERE segnale_id=? AND ruolo='segnale' AND lato='uscita'
        AND uscita='A' AND t_ingresso=? AND prezzo IS NOT NULL ORDER BY t0 LIMIT 1""", (sid, ingresso[0])).fetchone()
    if not uscita:
        return dict(stato="uscita_assente", d=None)
    controlli = [u/i-1 for i, u in db.execute("""SELECT i.prezzo, u.prezzo FROM prezzo_realistico i
        JOIN prezzo_realistico u ON u.segnale_id=i.segnale_id AND u.ruolo='controllo' AND u.lato='uscita'
             AND u.uscita='A' AND u.t_ingresso=i.t0
        WHERE i.segnale_id=? AND i.ruolo='controllo' AND i.lato='ingresso' AND i.prezzo IS NOT NULL
          AND u.prezzo IS NOT NULL""", (sid,))]
    if len(controlli) < MIN_CONTROLLI:
        return dict(stato="pochi_controlli", d=None)
    return dict(stato="valida", d=uscita[0]/ingresso[1]-1-statistics.fmean(controlli))


# ---------------------------------------------------------------- indicatori della dashboard

def aggiungi_sedute(giorno, n):
    """Data dopo n giorni feriali (le festivita' non sono considerate: stima)."""
    d = giorno
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def _quartili(valori):
    if len(valori) == 1:
        return valori[0], valori[0], valori[0]
    q1, q2, q3 = statistics.quantiles(valori, n=4, method="inclusive")
    return q1, q2, q3


def _avanzamento(db, prove, da, oggi):
    valide = [p for p in prove if p["stato"] == "valida"]
    massimo = n_max(db)
    sedute = len({p["giorno"] for p in valide})
    fine = None
    try:
        giorni = [r[0] for r in db.execute("""SELECT DISTINCT giorno FROM giorni_regola WHERE giorno>=? AND regola NOT IN (?,?)
            ORDER BY giorno DESC LIMIT ?""", (da, *REGOLE_ESCLUSE, SEDUTE_RITMO))]
    except sqlite3.OperationalError:
        giorni = []
    if giorni and len(valide) < massimo:
        ritmo = sum(p["giorno"] in set(giorni) for p in valide)/len(giorni)
        if ritmo > 0:
            fine = aggiungi_sedute(oggi, math.ceil((massimo-len(valide))/ritmo))
    conteggi = {s: sum(p["stato"] == s for p in prove)
                for s in ("in_attesa", "non_eseguibile", "uscita_assente", "pochi_controlli")}
    return dict(valide=len(valide), n_max=massimo, sedute=sedute, fine_prevista=fine, **conteggi)


def _slippage(db, da):
    bps = [(acquisto/prezzo-1)*1e4 for acquisto, prezzo in db.execute("""SELECT s.acquisto, p.prezzo FROM segnali s
        JOIN prezzo_realistico p ON p.segnale_id=s.id AND p.ruolo='segnale' AND p.lato='ingresso'
        WHERE s.acquisto IS NOT NULL AND s.giorno>=? AND p.prezzo>0""", (da,))]
    if not bps:
        return None
    q1, mediana, q3 = _quartili(bps)
    return dict(n=len(bps), mediana=mediana, q1=q1, q3=q3)


def _costo(db, da):
    righe = db.execute("""SELECT i.spread_rel, u.spread_rel, s.valuta FROM prezzo_realistico i
        JOIN prezzo_realistico u ON u.segnale_id=i.segnale_id AND u.ruolo='segnale' AND u.lato='uscita'
             AND u.uscita='A' AND u.t_ingresso=i.t0
        JOIN segnali s ON s.id=i.segnale_id
        WHERE i.ruolo='segnale' AND i.lato='ingresso' AND s.giorno>=? AND i.spread_rel IS NOT NULL
          AND u.spread_rel IS NOT NULL""", (da,)).fetchall()
    if not righe:
        return None
    spread = statistics.fmean((a+b)/2*1e4 for a, b, _ in righe)
    cambio = statistics.fmean(2*fx_per_lato(v)*1e4 for _, _, v in righe)
    return dict(n=len(righe), spread=spread, cambio=cambio, totale=spread+cambio)


def _minuti_mancanti(db, da, limite=30):
    attesi = presenti = 0
    for r in db.execute("""SELECT s.barra_entrata, s.fine, s.giorno, s.simbolo FROM segnali s WHERE s.giorno>=?
            AND s.barra_entrata IS NOT NULL AND s.regola NOT IN (?,?) ORDER BY s.id DESC LIMIT ?""",
            (da, *REGOLE_ESCLUSE, limite)).fetchall():
        b = db.execute("SELECT barre FROM barre_giorno WHERE giorno=? AND simbolo=?", (r[2], r[3])).fetchone()
        if not b:
            continue
        fine = min(r[0]+7200, r[1]-300)
        minuti = set(range(int(r[0])+60, int(fine)+1, 60))
        if not minuti:
            continue
        trovati = {t for t, _, _ in decodifica(b[0]) if t in minuti}
        attesi += len(minuti)
        presenti += len(trovati)
    return (1-presenti/attesi) if attesi else None


def _qualita(db, da):
    fonti = dict(db.execute("""SELECT p.fonte, COUNT(*) FROM prezzo_realistico p WHERE p.ruolo='segnale'
        AND p.lato='ingresso' AND p.giorno>=? GROUP BY p.fonte""", (da,)).fetchall())
    totale = sum(fonti.values())
    attese = dict(db.execute("SELECT stato, COUNT(*) FROM prezzo_attese WHERE giorno>=? GROUP BY stato",
                             (da,)).fetchall())
    return dict(ingressi=totale,
                barra=fonti.get("barra_spread", 0)/totale if totale else None,
                avanti=fonti.get("ask_avanti", 0)/totale if totale else None,
                non_eseguibile=fonti.get("non_eseguibile", 0)/totale if totale else None,
                minuti_mancanti=_minuti_mancanti(db, da),
                in_attesa=attese.get("attesa", 0), in_errore=attese.get("errore", 0))


def _latenza(db, da):
    righe = db.execute("""SELECT r.accettato, s.comprato_il FROM riscontri_avviso r JOIN segnali s ON s.id=r.segnale_id
        WHERE r.tipo='ingresso' AND r.accettato IS NOT NULL AND s.giorno>=?""", (da,)).fetchall()
    if not righe:
        return None
    tempi = [c-a for a, c in righe if c is not None]
    return dict(avvisi=len(righe), eseguiti=len(tempi), mediana=statistics.median(tempi) if tempi else None,
                entro_3_min=sum(t <= 180 for t in tempi)/len(righe))


def indicatori(db, adesso):
    """Indicatori 1, 4, 5, 6 e 8 della sezione 7. Prima del 01/02/2027 si riferiscono al campione di sviluppo."""
    oggi = datetime.fromtimestamp(adesso).date()
    verifica = oggi.isoformat() >= INIZIO_VERIFICA
    da = INIZIO_VERIFICA if verifica else INIZIO_SVILUPPO
    out = dict(verifica=verifica, da=da)
    for nome, funzione in (("avanzamento", lambda: _avanzamento(db, prove_primarie(db, da), da, oggi)),
                           ("slippage", lambda: _slippage(db, da)), ("costo", lambda: _costo(db, da)),
                           ("qualita", lambda: _qualita(db, da)), ("latenza", lambda: _latenza(db, da))):
        try:
            out[nome] = funzione()
        except sqlite3.OperationalError:
            out[nome] = None   # tabella non ancora creata (per esempio Telegram mai collegato)
    return out
