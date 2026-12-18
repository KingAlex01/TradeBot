"""Regole di uscita da confrontare nel rigioco e nel backtest.

La prova del monitor usa sempre la regola attuale (+5% / -1% / fine seduta). Le altre servono a
misurare se un'uscita diversa avrebbe dato risultati migliori sugli stessi ingressi.

- «fissa»: obiettivo e soglia in percentuale del prezzo d'ingresso.
- «volatilita»: obiettivo e soglia in multipli della volatilita' del titolo su 30 minuti, stimata
  come variazione assoluta media per minuto nelle 14 barre precedenti l'ingresso per la radice di
  30. Un titolo tranquillo ha soglie strette, uno nervoso soglie larghe.
In tutti i casi si esce comunque cinque minuti prima della fine della seduta.
"""
import math
from dataclasses import dataclass

import trend

MARGINE_FINE = 300
MINUTI_VOLATILITA = 30


@dataclass(frozen=True)
class Uscita:
    nome: str
    tipo: str        # "fissa" o "volatilita"
    sopra: float     # frazione (fissa) o multiplo della volatilita'
    sotto: float


ATTUALE = Uscita("+5% / −1% (attuale)", "fissa", 0.05, 0.01)
USCITE = (
    ATTUALE,
    Uscita("+2% / −1%", "fissa", 0.02, 0.01),
    Uscita("+3% / −1,5%", "fissa", 0.03, 0.015),
    Uscita("volatilità 2σ / 1σ", "volatilita", 2.0, 1.0),
    Uscita("volatilità 3σ / 1,5σ", "volatilita", 3.0, 1.5),
)


def volatilita_30(barre, i):
    """Volatilita' stimata su 30 minuti all'ingresso nella barra i, in frazione. None se mancano dati."""
    v = trend.escursione([b[1] for b in barre[:i+1]])
    return v*math.sqrt(MINUTI_VOLATILITA) if v else None


def soglie(uscita, barre, i):
    entrata = barre[i][1]
    if uscita.tipo == "fissa":
        return entrata*(1+uscita.sopra), entrata*(1-uscita.sotto)
    sigma = volatilita_30(barre, i)
    if not sigma:
        return None
    return entrata*(1+uscita.sopra*sigma), entrata*(1-uscita.sotto*sigma)


def simula(barre, i, fine, uscita=ATTUALE, lacuna=60):
    """(rendimento lordo, esito) dell'ingresso alla chiusura della barra i, oppure None se la
    serie ha una lacuna oltre `lacuna` secondi, finisce prima dell'uscita o mancano i dati."""
    livelli = soglie(uscita, barre, i)
    if not livelli:
        return None
    alto, basso = livelli
    entrata, ultimo = barre[i][1], barre[i][0]
    for t, prezzo, _ in barre[i+1:]:
        if t-ultimo > lacuna:
            return None
        ultimo = t
        if prezzo >= alto:
            return prezzo/entrata-1, "obiettivo"
        if prezzo <= basso:
            return prezzo/entrata-1, "soglia"
        if t+60 >= fine-MARGINE_FINE:
            return prezzo/entrata-1, "fine seduta"
    return None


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
