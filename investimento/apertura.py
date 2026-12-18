"""Regola «Notizia prima dell'apertura»: eventi societari usciti fuori seduta, confermati all'apertura.

Molte notizie (trimestrali, accordi, autorizzazioni) escono prima dell'apertura o dopo la chiusura.
La regola delle notizie in seduta le ignora, perche' chiede minuti di contrattazione prima e dopo
il titolo. Questa regola le valuta all'apertura successiva:

1. un titolo di evento societario (stesso filtro della regola delle notizie, oppure riconosciuto
   da Groq) pubblicato nelle 18 ore prima dell'apertura, senza notizie di rischio nello stesso periodo;
2. la prima chiusura della seduta almeno il 2% sopra la chiusura precedente (gap al rialzo);
3. tra il 6° e il 60° minuto, una chiusura sopra il massimo dei primi 5 minuti, con la rottura in
   una delle ultime due barre;
4. volume della seduta almeno doppio della media di 20 giorni in proporzione al tempo trascorso.
Stessi controlli di freschezza delle altre regole, nessun ingresso negli ultimi 15 minuti.
"""
import re

from mercati import categoria, evento_societario
from momentum import apertura_completa, contigue, minuti, rottura_recente, volume_seduta

REGOLA_APERTURA = "Notizia prima dell'apertura"
ORE_PRIMA = 18
GAP_MINIMO = 0.02
MINUTI_RANGE = 5
FINESTRA = 60
VOLUME_MINIMO = 2.0
MARGINE_FINE = 900


def notizie_fuori_seduta(s, articoli, inizio):
    """Titoli che nominano lo strumento usciti nelle ORE_PRIMA ore prima dell'apertura."""
    alias = [re.escape(a.strip()) for a in s.alias.split("|") if a.strip()]
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(alias) + r")(?!\w)", re.I) if alias else None
    radice = s.simbolo.split(".")[0].upper()
    return [n for n in articoli if inizio-ORE_PRIMA*3600 <= n.quando < inizio and
            ((pattern and pattern.search(n.titolo)) or radice in n.ticker)]


def esamina_apertura(lista, prezzi, articoli, ora, volumi=None, eventi_extra=frozenset()):
    """Lista di candidati (rapporto_volume, gap, simbolo, notizia) nel formato della regola delle
    notizie, ordinati per volume. eventi_extra: titoli (casefold) riconosciuti come evento da Groq."""
    volumi = volumi or {}
    out = []
    for s in lista:
        p = prezzi.get(s.simbolo)
        if (s.tipo != "azione" or not p or not p.valuta or not p.precedente or not p.barre
                or not p.fresco(ora) or p.fine-ora < MARGINE_FINE):
            continue
        pertinenti = notizie_fuori_seduta(s, articoli, p.inizio)
        if not pertinenti or any(categoria(n.titolo) == "Rischio" for n in pertinenti):
            continue
        eventi = [n for n in pertinenti if evento_societario(n.titolo) or n.titolo.strip().casefold() in eventi_extra]
        if not eventi:
            continue
        barre = [b for b in p.barre if p.inizio <= b[0] < p.fine]
        if (not barre or not MINUTI_RANGE < minuti(p, barre) <= FINESTRA
                or not apertura_completa(p, barre, MINUTI_RANGE) or not contigue(barre[-3:])):
            continue
        gap = barre[0][1]/p.precedente-1
        if gap < GAP_MINIMO:
            continue
        k = rottura_recente(barre, max(b[1] for b in barre[:MINUTI_RANGE]))
        volume = volume_seduta(barre, p.inizio, p.fine, volumi.get(s.simbolo))
        if k is None or k < MINUTI_RANGE or volume is None or volume < VOLUME_MINIMO:
            continue
        notizia = max(eventi, key=lambda n: n.quando)
        out.append((volume, barre[-1][1]/p.precedente-1, s.simbolo, notizia))
    return sorted(out, key=lambda x: (-x[0], x[2]))
