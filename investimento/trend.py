"""Lettura del trend: indicatori intraday, trend giornaliero, clima di mercato e forza relativa.

Solo calcoli sui dati gia' scaricati, nessuna rete. Il risultato descrive la situazione al
momento della lettura e viene salvato con segnali e snapshot per misurare in seguito quali
letture accompagnano le prove migliori. Le soglie sono ipotesi da verificare, non previsioni.
"""
import json
from dataclasses import dataclass

# Indice di riferimento per suffisso del simbolo Yahoo. Senza suffisso: mercato USA.
INDICI = {
    ".MI": "FTSEMIB.MI",
    ".DE": "^STOXX50E", ".PA": "^STOXX50E", ".AS": "^STOXX50E", ".MC": "^STOXX50E",
    ".BR": "^STOXX50E", ".L": "^STOXX50E", ".SW": "^STOXX50E", ".LS": "^STOXX50E",
    ".T": "^N225", ".HK": "^HSI", ".SA": "^BVSP", ".AX": "^AXJO", ".NS": "^BSESN", ".BO": "^BSESN",
}
INDICE_USA = "^GSPC"
VIX = "^VIX"

MINIMO_INTRADAY = 21        # barre di seduta per EMA 21
SOGLIA_FORZA = 0.005        # differenza di rendimento minima per dare un segno alla forza relativa
SOGLIA_VIX = 0.05           # rialzo del VIX in seduta oltre cui il clima e' considerato teso
MINIMO_FRAZIONE = 0.02      # quota di seduta trascorsa sotto cui il volume relativo non e' calcolato
FRECCE = {1: "↑", -1: "↓", 0: "→"}


@dataclass(frozen=True)
class Giornaliero:
    barre: list  # (inizio giorno UTC, chiusura, massimo, volume) in ordine cronologico


def indice_di(simbolo):
    """Simbolo dell'indice di riferimento, oppure None per un mercato senza indice in elenco."""
    if "." not in simbolo:
        return INDICE_USA
    return INDICI.get(simbolo[simbolo.rindex("."):].upper())


def media(valori):
    return sum(valori)/len(valori) if valori else None


def ema(valori, n):
    """Media mobile esponenziale, avviata dalla media semplice dei primi n valori."""
    if len(valori) < n:
        return []
    k = 2/(n+1)
    serie = [sum(valori[:n])/n]
    for v in valori[n:]:
        serie.append(v*k + serie[-1]*(1-k))
    return serie


def rsi(valori, n=14):
    """RSI di Wilder sulle chiusure. None con meno di n+1 valori."""
    if len(valori) < n+1:
        return None
    variazioni = [b-a for a, b in zip(valori, valori[1:])]
    rialzi = sum(max(x, 0) for x in variazioni[:n])/n
    ribassi = sum(max(-x, 0) for x in variazioni[:n])/n
    for x in variazioni[n:]:
        rialzi = (rialzi*(n-1) + max(x, 0))/n
        ribassi = (ribassi*(n-1) + max(-x, 0))/n
    if ribassi == 0:
        return 100.0 if rialzi else 50.0
    return 100 - 100/(1 + rialzi/ribassi)


def vwap(barre):
    """VWAP approssimato con la chiusura di ogni minuto. None senza volumi."""
    volume = sum(v for _, _, v in barre)
    return sum(p*v for _, p, v in barre)/volume if volume else None


def escursione(valori, n=14):
    """Variazione assoluta media per barra, in frazione del prezzo: una misura di volatilita'."""
    if len(valori) < n+1:
        return None
    ultimi = valori[-(n+1):]
    return media([abs(b/a-1) for a, b in zip(ultimi, ultimi[1:])])


def segno(*voti):
    """+1 se tutti i voti disponibili sono positivi, -1 se tutti negativi, altrimenti 0."""
    voti = [v for v in voti if v is not None]
    if voti and all(v > 0 for v in voti):
        return 1
    if voti and all(v < 0 for v in voti):
        return -1
    return 0


def seduta(p):
    return [b for b in p.barre if p.inizio <= b[0] < p.fine]


def trend_intraday(p):
    """Direzione della seduta: prezzo contro VWAP, EMA 9 contro EMA 21, pendenza della EMA 21."""
    barre = seduta(p)
    if len(barre) < MINIMO_INTRADAY:
        return None
    chiusure = [b[1] for b in barre]
    prezzo = chiusure[-1]
    veloce, lenta = ema(chiusure, 9), ema(chiusure, 21)
    livello = vwap(barre)
    pendenza = lenta[-1]/lenta[-min(len(lenta), 11)]-1 if len(lenta) > 1 else 0
    voti = (prezzo-livello if livello else None, veloce[-1]-lenta[-1], pendenza or None)
    return dict(direzione=segno(*voti), prezzo=prezzo, vwap=livello,
                distanza_vwap=prezzo/livello-1 if livello else None,
                ema9=veloce[-1], ema21=lenta[-1], pendenza_ema21=pendenza,
                rsi=rsi(chiusure), escursione=escursione(chiusure), barre=len(barre))


def volume_medio(g, inizio_seduta, giorni=20):
    """Volume medio delle ultime sedute concluse prima di quella corrente. None se manca."""
    if not g:
        return None
    volumi = [b[3] for b in g.barre if b[0] < inizio_seduta and b[3]][-giorni:]
    return media(volumi) if len(volumi) >= min(giorni, 5) else None


def trend_giornaliero(g, prezzo, inizio_seduta):
    """Trend di fondo dalle chiusure giornaliere concluse prima della seduta corrente."""
    if not g:
        return None
    barre = [b for b in g.barre if b[0] < inizio_seduta]
    if len(barre) < 20:
        return None
    chiusure = [b[1] for b in barre]
    sma = {n: media(chiusure[-n:]) for n in (20, 50, 200) if len(chiusure) >= n}
    lunga = sma.get(200) or sma.get(50)
    breve = sma.get(50) if 200 in sma else sma[20]
    # Prezzo sopra la media breve e media breve sopra la lunga: rialzo. L'opposto: ribasso.
    direzione = segno(prezzo-breve, breve-lunga) if lunga else segno(prezzo-breve)
    massimo = max(b[2] or b[1] for b in barre[-252:])
    volumi = [b[3] for b in barre[-20:] if b[3]]
    return dict(direzione=direzione, sma20=sma.get(20), sma50=sma.get(50), sma200=sma.get(200),
                dal_massimo_52s=prezzo/massimo-1, rendimento_20g=prezzo/chiusure[-20]-1,
                volume_medio_20g=media(volumi), giorni=len(barre))


def clima(prezzi, simbolo_indice, ora):
    """Stato del mercato di riferimento e del VIX. Un indice fuori seduta non da' direzione."""
    out = dict(indice=simbolo_indice, direzione=0)
    p = prezzi.get(simbolo_indice) if simbolo_indice else None
    if p and p.barre:
        out["aperto"] = p.inizio <= ora < p.fine
        if p.precedente:
            out["variazione"] = p.barre[-1][1]/p.precedente-1
        t = trend_intraday(p) if out["aperto"] else None
        if t:
            out["trend"] = t["direzione"]
            out["direzione"] = segno(t["direzione"] or None, out.get("variazione"))
    v = prezzi.get(VIX)
    if v and v.barre and v.precedente:
        out["vix"] = v.barre[-1][1]
        out["vix_variazione"] = v.barre[-1][1]/v.precedente-1
        if out["vix_variazione"] >= SOGLIA_VIX:
            # Un VIX in forte rialzo abbassa di un gradino il clima: favorevole -> neutro -> sfavorevole.
            out["teso"] = True
            out["direzione"] = max(out["direzione"]-1, -1)
    return out


def volume_relativo(p, g):
    """Volume della seduta rispetto alla media di 20 giorni, in proporzione al tempo trascorso.
    Il volume si concentra di solito ad apertura e chiusura: a inizio seduta il valore e' alto."""
    if not g or not g.get("volume_medio_20g"):
        return None
    barre = seduta(p)
    if not barre:
        return None
    frazione = (barre[-1][0]+60-p.inizio)/(p.fine-p.inizio)
    if frazione < MINIMO_FRAZIONE:
        return None
    return sum(b[2] for b in barre)/(g["volume_medio_20g"]*min(frazione, 1))


def contesto(simbolo, prezzi, ora, giornaliero=None):
    """Lettura completa per uno strumento. None se mancano le barre della seduta."""
    p = prezzi.get(simbolo)
    if not p or not p.barre:
        return None
    intraday = trend_intraday(p)
    prezzo = p.barre[-1][1]
    giorni = trend_giornaliero(giornaliero, prezzo, p.inizio)
    mercato = clima(prezzi, indice_di(simbolo), ora)
    forza = None
    if p.precedente and "variazione" in mercato:
        forza = (prezzo/p.precedente-1) - mercato["variazione"]
    voti = dict(intraday=intraday["direzione"] if intraday else 0,
                giornaliero=giorni["direzione"] if giorni else 0,
                mercato=mercato["direzione"],
                forza=0 if forza is None or abs(forza) < SOGLIA_FORZA else (1 if forza > 0 else -1))
    punteggio = sum(voti.values())
    return dict(ora=ora, intraday=intraday, giornaliero=giorni, mercato=mercato,
                forza_relativa=forza, volume_relativo=volume_relativo(p, giorni),
                voti=voti, punteggio=punteggio, allineamento=allineamento(punteggio))


def allineamento(punteggio):
    if punteggio >= 3:
        return "concorde al rialzo"
    if punteggio <= -3:
        return "concorde al ribasso"
    return "misto"


def _pct(x):
    return f"{x*100:+.1f}%"


def testo(c):
    """Una riga leggibile per avvisi e dettaglio. Stringa vuota senza contesto."""
    if not c:
        return ""
    parti = []
    i = c.get("intraday")
    if i:
        dettagli = []
        if i.get("distanza_vwap") is not None:
            dettagli.append(("sopra" if i["distanza_vwap"] >= 0 else "sotto") + f' VWAP {_pct(i["distanza_vwap"])}')
        dettagli.append("EMA 9 " + (">" if i["ema9"] >= i["ema21"] else "<") + " 21")
        if i.get("rsi") is not None:
            dettagli.append(f'RSI {i["rsi"]:.0f}')
        parti.append(f'intraday {FRECCE[i["direzione"]]} ({", ".join(dettagli)})')
    else:
        parti.append("intraday n.d.")
    g = c.get("giornaliero")
    if g:
        medie = "50/200" if g.get("sma200") else "20/50" if g.get("sma50") else "20"
        parti.append(f'giornaliero {FRECCE[g["direzione"]]} (medie {medie}, {_pct(g["dal_massimo_52s"])} dal massimo, '
                     f'20 giorni {_pct(g["rendimento_20g"])})')
    else:
        parti.append("giornaliero n.d.")
    if c.get("forza_relativa") is not None:
        parti.append(f'forza relativa {c["forza_relativa"]*100:+.1f} pt vs {c["mercato"]["indice"]}')
    if c.get("volume_relativo") is not None:
        parti.append(f'volume {c["volume_relativo"]:.1f}× la media a quest\'ora')
    m = c.get("mercato") or {}
    if m.get("indice"):
        stato = {1: "favorevole", -1: "sfavorevole", 0: "neutro"}[m["direzione"]]
        if m.get("aperto") is False:
            stato += ", indice chiuso"
        if m.get("vix_variazione") is not None:
            stato += f', VIX {_pct(m["vix_variazione"])}'
        parti.append(f"mercato {stato}")
    return (f'Trend {c["allineamento"]} ({c["punteggio"]:+d}/4) · ' + " · ".join(parti))


def codifica(c):
    return json.dumps(c, separators=(",", ":"), ensure_ascii=False) if c else None


def decodifica(testo_json):
    try:
        return json.loads(testo_json) if testo_json else None
    except (TypeError, ValueError):
        return None


def colonna(r, nome="contesto"):
    """Legge una colonna opzionale da sqlite3.Row o dict, anche nei database non migrati."""
    try:
        return r[nome] if nome in r.keys() else None
    except (AttributeError, IndexError, KeyError):
        return None
