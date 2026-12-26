"""Misure di valutazione del monitor: statistiche, slippage e confronto con ingressi di controllo.

Tutto e' calcolato dai dati gia' salvati nel database. Nessuna funzione qui produce
previsioni: descrivono cosa e' successo nelle prove registrate.
"""
import math
import sqlite3
import statistics
import time
from collections import Counter

from diario import NOTA_CIECA, REGOLA, soglia
from momentum import REGOLA_MOMENTUM
from snapshot import decodifica
import trend

GIORNI_MESE = 21
CAMPIONE_MINIMO = 100
PASSO_CONTROLLO = 5       # un ingresso di controllo ogni 5 minuti della seduta
MARGINE_NOTIZIA = 900     # esclusi gli ingressi di controllo vicini alla notizia

# Valori t di Student bilaterali al 95% per 1..30 gradi di liberta'.
T95 = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179,
       2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064,
       2.060, 2.056, 2.052, 2.048, 2.045, 2.042)


def t95(gradi):
    if gradi <= 30:
        return T95[gradi-1]
    return 2.0 if gradi <= 120 else 1.96


def wilson(k, n, z=1.96):
    """Intervallo di Wilson per una proporzione. None se non ci sono osservazioni."""
    if n <= 0:
        return None
    p = k/n
    denom = 1+z*z/n
    centro = (p+z*z/(2*n))/denom
    mezzo = z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/denom
    return max(0.0, centro-mezzo), min(1.0, centro+mezzo)


def ic_media(valori):
    """Intervallo al 95% per la media (t di Student). None con meno di due valori."""
    n = len(valori)
    if n < 2:
        return None
    media = statistics.fmean(valori)
    mezzo = t95(n-1)*statistics.stdev(valori)/math.sqrt(n)
    return media-mezzo, media+mezzo


def operazioni(righe, regola=REGOLA):
    """Prove concluse della regola, in ordine cronologico, con rendimento lordo e netto in euro."""
    ops = []
    for r in righe:
        if r["regola"] != regola or not r["entrata"] or not r["uscita"]:
            continue
        lordo = r["uscita"]/r["entrata"]-1
        capitale, costi = r["capitale"], r["costi"]
        netto = lordo*capitale-costi if capitale and costi is not None else None
        lettura = trend.decodifica(trend.colonna(r)) or {}
        ops.append(dict(id=r["id"], quando=r["segnale"], giorno=r["giorno"], simbolo=r["simbolo"],
                        esito=r["prova"], lordo=lordo, capitale=capitale, netto_eur=netto,
                        allineamento=lettura.get("allineamento")))
    ops.sort(key=lambda o: (o["quando"], o["id"]))
    return ops


def _serie_perdite(valori):
    massimo = corrente = 0
    for v in valori:
        corrente = corrente+1 if v < 0 else 0
        massimo = max(massimo, corrente)
    return massimo


def _drawdown(valori):
    cumulato = picco = massimo = 0.0
    for v in valori:
        cumulato += v
        picco = max(picco, cumulato)
        massimo = max(massimo, picco-cumulato)
    return massimo


def metriche(ops):
    n = len(ops)
    m = {"n": n}
    if not n:
        return m
    lordi = [o["lordo"] for o in ops]
    vinte = [x for x in lordi if x > 0]
    perse = [x for x in lordi if x < 0]
    m.update(vittorie=len(vinte), quota=len(vinte)/n, quota_ic=wilson(len(vinte), n),
             medio=statistics.fmean(lordi), mediana=statistics.median(lordi), medio_ic=ic_media(lordi),
             guadagno_medio=statistics.fmean(vinte) if vinte else None,
             perdita_media=statistics.fmean(perse) if perse else None,
             profit_factor=sum(vinte)/-sum(perse) if perse else None,
             esiti=dict(Counter(o["esito"] for o in ops)))
    con_costi = [o["netto_eur"] for o in ops if o["netto_eur"] is not None]
    if con_costi:
        m["netto"] = dict(n=len(con_costi), totale=sum(con_costi), medio=statistics.fmean(con_costi),
                          ic=ic_media(con_costi), vittorie=sum(x > 0 for x in con_costi),
                          drawdown=_drawdown(con_costi), serie_perdite=_serie_perdite(con_costi))
    return m


# ---------------------------------------------------------------- ingressi di controllo

def simula_uscita(barre, i, fine, lacuna=60):
    """Rendimento lordo dell'ingresso alla chiusura della barra i con le stesse uscite della prova
    (+5%, -1%, fine seduta). None se tra due barre passano piu' di `lacuna` secondi o se la serie
    termina prima dell'uscita. Il valore predefinito (60) e' quello della prova del monitor."""
    entrata = barre[i][1]
    ultimo = barre[i][0]
    for t, prezzo, _ in barre[i+1:]:
        if t-ultimo > lacuna:
            return None
        ultimo = t
        esito = soglia(prezzo, entrata)
        if not esito and t+60 >= fine-300:
            esito = "fine seduta"
        if esito:
            return prezzo/entrata-1
    return None


def controllo_sessione(barre, inizio, fine, escludi_da, escludi_a, passo=PASSO_CONTROLLO, lacuna=60):
    """Rendimenti di ingressi senza notizia sullo stesso strumento e nella stessa seduta."""
    rendimenti = []
    for i, (t, _, _) in enumerate(barre):
        if t < inizio+300 or t+60 > fine-900 or ((t-inizio)//60) % passo:
            continue
        if escludi_da <= t+60 <= escludi_a:
            continue
        x = simula_uscita(barre, i, fine, lacuna)
        if x is not None:
            rendimenti.append(x)
    return rendimenti


def aggiorna_controlli(db, adesso=None):
    """Calcola una sola volta il controllo dei segnali conclusi con la seduta salvata per intero."""
    righe = db.execute("""SELECT s.id,s.pubblicata,s.segnale,b.barre,b.inizio,b.fine FROM segnali s
        JOIN barre_giorno b ON b.giorno=s.giorno AND b.simbolo=s.simbolo AND b.fine=s.fine
        WHERE s.regola<>'Iniziale' AND s.entrata IS NOT NULL AND s.uscita IS NOT NULL AND b.completa=1
          AND s.id NOT IN (SELECT segnale_id FROM controllo_segnali)""").fetchall()
    if not righe:
        return 0
    with db:
        for r in righe:
            rend = controllo_sessione(decodifica(r["barre"]), r["inizio"], r["fine"],
                                      r["pubblicata"]-MARGINE_NOTIZIA, r["segnale"]+MARGINE_NOTIZIA)
            db.execute("INSERT OR REPLACE INTO controllo_segnali VALUES(?,?,?,?)",
                       (r["id"], len(rend), statistics.fmean(rend) if rend else None, adesso or time.time()))
    return len(righe)


def confronto(db, regola=REGOLA):
    """Segnale contro media dei controlli sulla stessa seduta, coppia per coppia."""
    righe = db.execute("""SELECT s.uscita/s.entrata-1 AS lordo,c.media,c.n FROM segnali s
        JOIN controllo_segnali c ON c.segnale_id=s.id WHERE s.regola=? AND c.n>0
          AND s.entrata>0 AND s.uscita>0""", (regola,)).fetchall()
    if not righe:
        return None
    differenze = [r["lordo"]-r["media"] for r in righe]
    return dict(coppie=len(righe), controlli=sum(r["n"] for r in righe),
                segnale=statistics.fmean(r["lordo"] for r in righe),
                controllo=statistics.fmean(r["media"] for r in righe),
                differenza=statistics.fmean(differenze), ic=ic_media(differenze))


# ---------------------------------------------------------------- slippage

def slippage_operazione(r, ingresso=None, uscita=None):
    """Scostamenti dell'esecuzione manuale. Un valore positivo e' un'esecuzione peggiore del
    riferimento: si e' pagato di piu' in acquisto o incassato di meno in vendita."""
    if not r["acquisto"]:
        return None
    out = dict(capitale=r["capitale"])
    if r["comprato_il"] and r["segnale"]:
        out["latenza_segnale"] = r["comprato_il"]-r["segnale"]
        if ingresso and ingresso["accettato"]:
            out["latenza_telegram"] = r["comprato_il"]-ingresso["accettato"]
    if r["prezzo"]:
        out["ingresso_segnale"] = r["acquisto"]/r["prezzo"]-1
    if r["entrata"]:
        out["ingresso_prova"] = r["acquisto"]/r["entrata"]-1
    if ingresso and ingresso["lettera"]:
        out["ingresso_lettera"] = r["acquisto"]/ingresso["lettera"]-1
    if r["vendita"]:
        reale = r["vendita"]/r["acquisto"]-1
        out["rendimento_reale"] = reale
        if uscita and uscita["denaro"]:
            out["uscita_denaro"] = 1-r["vendita"]/uscita["denaro"]
        if r["entrata"] and r["uscita"]:
            out["differenza_prova"] = reale-(r["uscita"]/r["entrata"]-1)
    return out


def testo_slippage(r, ingresso=None, uscita=None):
    s = slippage_operazione(r, ingresso, uscita)
    if not s:
        return []
    righe = []
    if "latenza_segnale" in s:
        t = f'Tempo dal segnale all\'acquisto registrato: {s["latenza_segnale"]:.0f} s'
        if "latenza_telegram" in s:
            t += f', dalla consegna Telegram: {s["latenza_telegram"]:.0f} s'
        righe.append(t+".")
    voci = (("ingresso_segnale", "Acquisto contro prezzo al segnale"),
            ("ingresso_lettera", "Acquisto contro lettera alla consegna"),
            ("uscita_denaro", "Vendita contro denaro all'avviso di uscita"),
            ("differenza_prova", "Rendimento reale meno prova simulata (punti)"))
    for chiave, nome in voci:
        if chiave in s:
            valore = s[chiave]*100 if chiave == "differenza_prova" else s[chiave]
            righe.append(f'{nome}: {valore:+.2f}{"" if chiave == "differenza_prova" else "%"}'
                         + (" (positivo = peggio)" if chiave != "differenza_prova" else "") + ".")
    return righe


def slippage_righe(db):
    out = []
    # La tabella dei riscontri nasce con il collegamento Telegram: senza, restano solo i prezzi manuali.
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='riscontri_avviso'").fetchone():
        sql = """SELECT s.*,i.accettato AS i_acc,i.lettera AS i_lettera,u.denaro AS u_denaro
            FROM segnali s
            LEFT JOIN riscontri_avviso i ON i.segnale_id=s.id AND i.tipo='ingresso'
            LEFT JOIN riscontri_avviso u ON u.segnale_id=s.id AND u.tipo='uscita'
            WHERE s.acquisto IS NOT NULL ORDER BY s.segnale,s.id"""
    else:
        sql = """SELECT s.*,NULL AS i_acc,NULL AS i_lettera,NULL AS u_denaro FROM segnali s
            WHERE s.acquisto IS NOT NULL ORDER BY s.segnale,s.id"""
    for r in db.execute(sql):
        x = slippage_operazione(r, {"accettato": r["i_acc"], "lettera": r["i_lettera"]},
                                {"denaro": r["u_denaro"]})
        if x:
            out.append(x)
    return out


def riassunto_slippage(operazioni_reali):
    """Per ogni misura: (numero di operazioni, media, mediana). Piu' il costo implicito in euro."""
    out = {}
    for chiave in ("latenza_segnale", "latenza_telegram", "ingresso_segnale", "ingresso_prova",
                   "ingresso_lettera", "uscita_denaro", "rendimento_reale", "differenza_prova"):
        valori = [o[chiave] for o in operazioni_reali if o.get(chiave) is not None]
        if valori:
            out[chiave] = (len(valori), statistics.fmean(valori), statistics.median(valori))
    costi = [(o["ingresso_lettera"]+o["uscita_denaro"])*o["capitale"] for o in operazioni_reali
             if o.get("ingresso_lettera") is not None and o.get("uscita_denaro") is not None and o.get("capitale")]
    if costi:
        out["costo_eur"] = (len(costi), statistics.fmean(costi), statistics.median(costi))
    return out


# ---------------------------------------------------------------- testo per il monitor

def _pct(x, d=2):
    return f"{x:+.{d}%}"


def _intervallo(ic, formato):
    return f"IC 95% {formato(ic[0])} … {formato(ic[1])}" if ic else "IC 95% non calcolabile"


def _eur(x):
    return f"{x:+.2f} €"


def _conteggio(db, sql, parametri=()):
    try:
        return db.execute(sql, parametri).fetchone()[0]
    except sqlite3.OperationalError:
        return None


def per_allineamento(ops):
    """Righe di testo con le prove raggruppate per lettura del trend salvata al segnale."""
    gruppi = {}
    for o in ops:
        gruppi.setdefault(o.get("allineamento") or "non salvato", []).append(o["lordo"])
    righe = []
    for nome in ("concorde al rialzo", "misto", "concorde al ribasso", "non salvato"):
        valori = gruppi.get(nome)
        if not valori:
            continue
        vinte = sum(x > 0 for x in valori)
        righe.append(f"{nome}: {len(valori)} prove · medio {_pct(statistics.fmean(valori))} · "
                     f"vincite {vinte}/{len(valori)} · {_intervallo(ic_media(valori), _pct)}")
    righe.append("Gruppi piccoli: le differenze tra gruppi non sono ancora affidabili.")
    return righe


def report(db):
    t = report_regola(db, REGOLA)
    # Le altre regole compaiono appena hanno almeno un segnale.
    for altra in ("Notizia prima dell'apertura", "Eventi riconosciuti da Groq", REGOLA_MOMENTUM):
        if _conteggio(db, "SELECT COUNT(*) FROM segnali WHERE regola=?", (altra,)):
            t += ["", "="*60, ""] + report_regola(db, altra)
    t += ["", "="*60, ""]
    from conto import Conto
    from portafogli import Portafogli
    t += [Portafogli(db).testo(time.time()), "", "="*60, "", Conto(db).testo(time.time()), "", "="*60, ""]
    t += report_slippage(db)
    return "\n".join(t)


def report_cieco(db):
    """Report per la modalita' cieca: per regola solo conteggi di segnali e prove, nessun rendimento."""
    t = ["STATISTICHE · modalità cieca"]
    for regola in (REGOLA, "Notizia prima dell'apertura", "Eventi riconosciuti da Groq", REGOLA_MOMENTUM):
        n, concluse, in_corso, avvisati = db.execute("""SELECT COUNT(*), COALESCE(SUM(entrata>0 AND uscita>0),0),
            COALESCE(SUM(prova IN ('attesa','in corso') AND NOT (entrata>0 AND uscita>0)),0), COALESCE(SUM(avvisato),0)
            FROM segnali WHERE regola=?""", (regola,)).fetchone()
        if not n:
            continue
        t.append(f"«{regola}»: {n} segnali ({avvisati} avvisati) · {concluse} prove concluse · "
                 f"{n-concluse-in_corso} incomplete o senza dati · {in_corso} in corso")
    if len(t) == 1:
        t.append("Nessun segnale registrato.")
    t += ["Costi, latenze e qualità dei dati: /verifica", NOTA_CIECA]
    return "\n".join(t)


def report_regola(db, regola):
    righe = db.execute("SELECT * FROM segnali WHERE regola=? ORDER BY segnale,id", (regola,)).fetchall()
    ops = operazioni(righe, regola)
    m = metriche(ops)
    n = m["n"]
    in_corso = sum(1 for r in righe if r["prova"] in ("attesa", "in corso") and not (r["entrata"] and r["uscita"]))
    incomplete = len(righe)-n-in_corso
    osservati = _conteggio(db, "SELECT COUNT(*) FROM giorni_regola WHERE regola=?", (regola,))
    con_segnale = _conteggio(db, "SELECT COUNT(DISTINCT giorno) FROM segnali WHERE regola=?", (regola,)) or 0
    t = [f"Regola «{regola}» · prove simulate dal prezzo osservato, non dal prezzo eseguito.", ""]
    stato = "sufficiente per una prima lettura" if n >= CAMPIONE_MINIMO else \
        f"insufficiente: ne servono almeno {CAMPIONE_MINIMO} per distinguere un vantaggio dal caso"
    t.append(f"Campione: {n} prove concluse · {stato}.")
    t.append(f"Prove incomplete o senza dati: {incomplete}"
             + (f" ({incomplete/(n+incomplete):.0%} di quelle chiuse)" if n+incomplete else "")
             + f" · in corso: {in_corso}. Molte incomplete rendono i numeri ottimistici.")
    if osservati is not None:
        giorni = f"Giorni osservati {osservati} · con almeno un candidato {con_segnale} · senza {max(0, osservati-con_segnale)}."
        t.append(giorni)
    if n:
        t += ["", "RENDIMENTO LORDO (per operazione, nella valuta del titolo)",
              f'Medio {_pct(m["medio"])} · mediana {_pct(m["mediana"])} · {_intervallo(m["medio_ic"], _pct)}',
              f'Vincite {m["vittorie"]}/{n} = {m["quota"]:.1%} · {_intervallo(m["quota_ic"], lambda x: f"{x:.1%}")}']
        pf = m["profit_factor"]
        t.append("Guadagno medio " + (_pct(m["guadagno_medio"]) if m["guadagno_medio"] is not None else "—")
                 + " · perdita media " + (_pct(m["perdita_media"]) if m["perdita_media"] is not None else "—")
                 + " · profit factor " + (f"{pf:.2f}" if pf is not None else "—"))
        t.append("Uscite: " + " · ".join(f"{k} {v}" for k, v in sorted(m["esiti"].items())))
        t += ["", "PER ALLINEAMENTO DEL TREND AL SEGNALE (intraday, giornaliero, mercato, forza relativa)"]
        t += per_allineamento(ops)
        netto = m.get("netto")
        t += ["", "NETTO DOPO I COSTI IMPOSTATI (capitale e costi di «Importo e costi»)"]
        if netto:
            t.append(f'Operazioni con costi impostati: {netto["n"]}/{n}'
                     + ("" if netto["n"] == n else " · le altre sono escluse da questa sezione"))
            t.append(f'Medio {_eur(netto["medio"])} · totale {_eur(netto["totale"])} · {_intervallo(netto["ic"], _eur)}')
            t.append(f'Vincite nette {netto["vittorie"]}/{netto["n"]} · massimo drawdown {netto["drawdown"]:.2f} € '
                     f'· massime perdite consecutive {netto["serie_perdite"]}')
            if osservati:
                per_giorno = netto["totale"]/osservati
                t.append(f"Per giorno osservato {_eur(per_giorno)} · su {GIORNI_MESE} giorni di borsa "
                         f"{_eur(per_giorno*GIORNI_MESE)}. Ritmo storico del campione, non una previsione.")
        else:
            t.append("Costi non impostati: usa «Importo e costi» per ottenere il netto.")
    t += ["", "CONFRONTO CON INGRESSI A ORARI FISSI (stesso strumento, stessa seduta, lontano dal segnale)"]
    c = confronto(db, regola)
    if c:
        t.append(f'Coppie {c["coppie"]} ({c["controlli"]} ingressi di controllo) · segnale {_pct(c["segnale"])} '
                 f'· controllo {_pct(c["controllo"])} · differenza {_pct(c["differenza"])} · {_intervallo(c["ic"], _pct)}')
        if not c["ic"]:
            t.append("Servono almeno due coppie per un intervallo.")
        elif c["ic"][0] > 0:
            t.append("L'intervallo e' sopra zero: nel campione il segnale supera il controllo.")
        elif c["ic"][1] < 0:
            t.append("L'intervallo e' sotto zero: nel campione il controllo supera il segnale.")
        else:
            t.append("L'intervallo comprende lo zero: il campione non mostra una differenza misurabile.")
    else:
        t.append("Ancora nessuna coppia: il controllo si calcola a seduta conclusa, con le barre salvate per intero.")
    return t


def report_slippage(db):
    t = ["SLIPPAGE REALE (operazioni registrate a mano; positivo = esecuzione peggiore)"]
    s = riassunto_slippage(slippage_righe(db))
    if not s:
        t.append("Nessuna operazione registrata a mano: registra acquisto e vendita per misurarlo.")
    else:
        nomi = (("latenza_segnale", "Secondi dal segnale all'acquisto", "{:.0f}"),
                ("latenza_telegram", "Secondi dalla consegna Telegram all'acquisto", "{:.0f}"),
                ("ingresso_segnale", "Acquisto contro prezzo al segnale", "{:+.2%}"),
                ("ingresso_prova", "Acquisto contro entrata simulata", "{:+.2%}"),
                ("ingresso_lettera", "Acquisto contro lettera alla consegna", "{:+.2%}"),
                ("uscita_denaro", "Vendita contro denaro all'avviso di uscita", "{:+.2%}"),
                ("differenza_prova", "Rendimento reale meno prova simulata", "{:+.2%}"),
                ("costo_eur", "Costo implicito per operazione completa (ingresso + uscita)", "{:+.2f} €"))
        for chiave, nome, fmt in nomi:
            if chiave in s:
                k, media, mediana = s[chiave]
                t.append(f"{nome}: media {fmt.format(media)} · mediana {fmt.format(mediana)} · n={k}")
        t.append("Se il costo implicito supera i costi impostati, il netto sopra e' ottimistico.")
    return t
