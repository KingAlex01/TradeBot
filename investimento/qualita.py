"""Filtro di qualita' degli strumenti prima di registrare un segnale, per tutte le regole.

I titoli da pochi centesimi o poco scambiati hanno spread ampi, barre con lacune e salti che una
simulazione a chiusure di minuto non sa rappresentare: i loro risultati non sono credibili.
Un segnale viene registrato solo se:
- l'ultimo prezzo e' almeno PREZZO_MINIMO nella valuta del titolo;
- il controvalore medio giornaliero (volume medio di 20 giorni per prezzo) e' almeno
  CONTROVALORE_MINIMO. Senza storico giornaliero si stima dal controvalore della seduta in corso,
  in proporzione al tempo trascorso.
Le soglie sono nella valuta di quotazione: per i titoli in pence (GBp) o in yen sono di fatto piu'
basse, ma riguardano grandi societa' gia' in elenco.
"""
import trend

PREZZO_MINIMO = 3.0
CONTROVALORE_MINIMO = 5_000_000


def controvalore_giornaliero(p, g=None):
    """Controvalore medio giornaliero stimato, nella valuta del titolo. None se non stimabile."""
    if not p or not p.barre:
        return None
    prezzo = p.barre[-1][1]
    volume = trend.volume_medio(g, p.inizio)
    if volume:
        return volume*prezzo
    seduta = [b for b in p.barre if p.inizio <= b[0] < p.fine]
    if not seduta:
        return None
    frazione = (seduta[-1][0]+60-p.inizio)/(p.fine-p.inizio)
    if frazione <= 0:
        return None
    return sum(c*v for _, c, v in seduta)/frazione


def idoneo(p, g=None):
    """(True, "") se lo strumento supera il filtro, altrimenti (False, motivo)."""
    if not p or not p.barre:
        return False, "prezzi assenti"
    prezzo = p.barre[-1][1]
    if prezzo < PREZZO_MINIMO:
        return False, f"prezzo {prezzo:.4g} sotto {PREZZO_MINIMO:g}"
    controvalore = controvalore_giornaliero(p, g)
    if controvalore is None or controvalore < CONTROVALORE_MINIMO:
        stima = "ignoto" if controvalore is None else f"{controvalore/1e6:.1f} mln"
        return False, f"controvalore medio {stima} sotto {CONTROVALORE_MINIMO/1e6:g} mln"
    return True, ""
