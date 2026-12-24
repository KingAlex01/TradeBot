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
"""
import math
from dataclasses import dataclass

import trend

MARGINE_FINE = 300
MINUTI_VOLATILITA = 30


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
