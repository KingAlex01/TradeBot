"""Regola «Momentum senza notizia»: rotture di livello con volume, senza un titolo riconosciuto.

Tre schemi sulle chiusure di minuto della seduta regolare, solo al rialzo come la regola
delle notizie, con le stesse uscite simulate (+5%, -1%, fine seduta):

- Gap confermato: apertura almeno +3% sulla chiusura precedente, poi una chiusura sopra il
  massimo dei primi 5 minuti, con volume della seduta almeno doppio della media a quest'ora.
- Range d'apertura: dopo i primi 15 minuti, una chiusura sopra il loro massimo, entro le
  prime due ore, con volume delle ultime due barre almeno 1,5 volte quello delle 10 precedenti.
- Nuovo massimo con volume: dopo 30 minuti, una chiusura sopra tutte le precedenti della
  seduta, con volume doppio delle 10 barre precedenti e un rialzo di almeno lo 0,5% in 12 minuti.

Le chiusure sostituiscono massimi e minimi, che il flusso non fornisce per minuto. Le soglie
sono ipotesi: il backtest e la scheda Statistiche servono a misurarle.
"""
from dataclasses import dataclass

REGOLA_MOMENTUM = "Momentum senza notizia"

GAP_MINIMO = 0.03
MINUTI_GAP = 5
FINESTRA_GAP = 60
VOLUME_GAP = 2.0

MINUTI_APERTURA = 15
FINESTRA_APERTURA = 120
VOLUME_APERTURA = 1.5

MINUTI_MASSIMO = 30
VOLUME_MASSIMO = 2.0
RIALZO_MASSIMO = 0.005

MARGINE_FINE = 900          # nessun ingresso negli ultimi 15 minuti, come la regola delle notizie
FONTE = "Momentum"


@dataclass(frozen=True)
class Rottura:
    simbolo: str
    schema: str
    descrizione: str
    quando: float       # fine della barra che ha superato il livello
    livello: float
    prezzo: float
    rapporto: float     # rapporto di volume usato dallo schema
    movimento: float    # rialzo dal riferimento dello schema


def contigue(barre):
    return all(b[0]-a[0] == 60 for a, b in zip(barre, barre[1:]))


def rottura_recente(barre, livello):
    """Indice della barra che ha superato il livello tra le ultime due, con tutte le
    successive ancora sopra. Tollera una scansione saltata. None se non c'e' rottura."""
    for k in (len(barre)-1, len(barre)-2):
        if k < 1:
            continue
        if barre[k-1][1] <= livello < barre[k][1] and all(b[1] > livello for b in barre[k:]):
            return k
    return None


def rapporto_volume(barre, recenti=2, base=10):
    """Volume medio delle ultime `recenti` barre contro le `base` precedenti."""
    if len(barre) < recenti+base:
        return None
    ultime, prima = barre[-recenti:], barre[-recenti-base:-recenti]
    media = sum(b[2] for b in prima)/base
    return sum(b[2] for b in ultime)/recenti/media if media else None


def volume_seduta(barre, inizio, fine, volume_medio):
    if not volume_medio:
        return None
    frazione = (barre[-1][0]+60-inizio)/(fine-inizio)
    return sum(b[2] for b in barre)/(volume_medio*frazione) if frazione > 0 else None


def minuti(p, barre):
    """Minuti trascorsi dall'apertura fino alla fine dell'ultima barra."""
    return (barre[-1][0]+60-p.inizio)//60


def finestra_continua(barre, n=12):
    """Le ultime n barre (volume di confronto e rottura) sono consecutive."""
    return len(barre) >= n and contigue(barre[-n:])


def apertura_completa(p, barre, n):
    """Le prime n barre esistono tutte, consecutive dall'apertura."""
    return len(barre) >= n and barre[0][0] == p.inizio and barre[n-1][0] == p.inizio+(n-1)*60


def gap_confermato(simbolo, p, barre, volume_medio):
    if (not p.precedente or not MINUTI_GAP < minuti(p, barre) <= FINESTRA_GAP
            or not apertura_completa(p, barre, MINUTI_GAP) or not contigue(barre[-3:])):
        return None
    gap = barre[0][1]/p.precedente-1
    if gap < GAP_MINIMO:
        return None
    livello = max(b[1] for b in barre[:MINUTI_GAP])
    k = rottura_recente(barre, livello)
    volume = volume_seduta(barre, p.inizio, p.fine, volume_medio)
    if k is None or k < MINUTI_GAP or volume is None or volume < VOLUME_GAP:
        return None
    return Rottura(simbolo, "Gap confermato",
                   f"Gap {gap:+.1%} confermato sopra il massimo dei primi {MINUTI_GAP} minuti "
                   f"· volume {volume:.1f}× la media a quest'ora",
                   barre[k][0]+60, livello, barre[-1][1], volume, barre[-1][1]/p.precedente-1)


def range_apertura(simbolo, p, barre):
    if (not MINUTI_APERTURA+2 <= minuti(p, barre) <= FINESTRA_APERTURA
            or not apertura_completa(p, barre, MINUTI_APERTURA) or not finestra_continua(barre)):
        return None
    livello = max(b[1] for b in barre[:MINUTI_APERTURA])
    k = rottura_recente(barre, livello)
    volume = rapporto_volume(barre)
    if k is None or k < MINUTI_APERTURA or volume is None or volume < VOLUME_APERTURA:
        return None
    basso = min(b[1] for b in barre[:MINUTI_APERTURA])
    return Rottura(simbolo, "Range d'apertura",
                   f"Rottura del range dei primi {MINUTI_APERTURA} minuti ({basso:.4g}–{livello:.4g}) "
                   f"· volume {volume:.1f}×",
                   barre[k][0]+60, livello, barre[-1][1], volume, barre[-1][1]/livello-1)


def nuovo_massimo(simbolo, p, barre):
    if minuti(p, barre) < MINUTI_MASSIMO or len(barre) < 13 or not finestra_continua(barre):
        return None
    livello = max(b[1] for b in barre[:-2])
    k = rottura_recente(barre, livello)
    volume = rapporto_volume(barre)
    rialzo = barre[-1][1]/barre[-13][1]-1
    if k is None or volume is None or volume < VOLUME_MASSIMO or rialzo < RIALZO_MASSIMO:
        return None
    return Rottura(simbolo, "Nuovo massimo",
                   f"Nuovo massimo di seduta sopra {livello:.4g} · volume {volume:.1f}× · "
                   f"{rialzo:+.1%} in 12 minuti",
                   barre[k][0]+60, livello, barre[-1][1], volume, rialzo)


def cerca(simbolo, p, ora, volume_medio=None):
    """Prima rottura idonea per lo strumento, nell'ordine gap, range d'apertura, nuovo massimo.
    Richiede gli stessi controlli di freschezza della regola delle notizie. Ogni schema chiede
    consecutive solo le barre che usa: i primi minuti per range e gap, le ultime 12 per il
    confronto dei volumi. Un minuto mancante altrove non blocca la ricerca.
    volume_medio: media giornaliera di 20 giorni, se nota."""
    if not p or not p.valuta or not p.barre or not p.fresco(ora) or p.fine-ora < MARGINE_FINE:
        return None
    barre = [b for b in p.barre if p.inizio <= b[0] < p.fine]
    if len(barre) < 3:
        return None
    return (gap_confermato(simbolo, p, barre, volume_medio) or range_apertura(simbolo, p, barre)
            or nuovo_massimo(simbolo, p, barre))


def esamina_momentum(lista, prezzi, ora, con_notizia=frozenset(), volumi=None):
    """Rotture idonee per le azioni della lista. con_notizia: simboli nominati da un titolo
    recente, lasciati alla regola delle notizie. volumi: simbolo -> volume medio 20 giorni."""
    volumi = volumi or {}
    out = []
    for s in lista:
        if s.tipo != "azione" or s.simbolo in con_notizia:
            continue
        r = cerca(s.simbolo, prezzi.get(s.simbolo), ora, volumi.get(s.simbolo))
        if r:
            out.append(r)
    return sorted(out, key=lambda r: (-r.rapporto, r.simbolo))
