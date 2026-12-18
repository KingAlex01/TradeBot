"""Rigioco della regola delle notizie sui dati salvati dal monitor, con soglie e uscite diverse.

Uso:  python rigioca.py [--db mercati.sqlite3] [--uscite] [--csv risultati.csv]

Per ogni evento in snapshot_candidati (una notizia che nominava un'azione seguita) con le barre
della seduta salvate per intero in barre_giorno, ripassa la seduta minuto per minuto con la
stessa funzione del monitor (mercati.esamina) e una griglia di soglie: rialzo minimo dopo la
notizia e rapporto di volume. Al primo segnale entra alla chiusura del minuto successivo e
simula l'uscita. Il controllo usa ingressi ogni 5 minuti della stessa seduta, lontani dalla
notizia, con la stessa uscita.

Limiti: rigioca solo le notizie che il monitor ha visto e collegato a un titolo; il campione
cresce con i giorni di funzionamento. I risultati sono lordi. Molte combinazioni sullo stesso
campione aumentano il rischio di scegliere quella fortunata: una variante va confermata poi
dal vivo, non solo qui.
"""
import argparse
import csv
import statistics
import sys
from collections import defaultdict
from datetime import datetime

from mercati import Notizia, Prezzi, Strumento, esamina
from motore import percorso_db
from snapshot import decodifica
from statistiche import ic_media, wilson
import sqlite3
import uscite

MOVIMENTI = (0.005, 0.01, 0.015, 0.02, 0.03)
VOLUMI = (1.2, 1.5, 2.0, 3.0)
FINESTRA = 5400        # la regola guarda le notizie degli ultimi 90 minuti
MARGINE_CONTROLLO = 900


def eventi(db):
    """Eventi con le barre complete della seduta, uno per notizia e strumento."""
    db.row_factory = sqlite3.Row
    tabelle = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"snapshot_candidati", "barre_giorno"} <= tabelle:
        return []  # database creato prima degli snapshot: niente da rigiocare, e non lo modifichiamo
    return db.execute("""SELECT s.giorno,s.simbolo,s.titolo,s.link,s.pubblicata,s.fonte,s.editore,s.esito,
            b.barre,b.inizio,b.fine,b.valuta,s.precedente
        FROM snapshot_candidati s JOIN barre_giorno b ON b.giorno=s.giorno AND b.simbolo=s.simbolo
        WHERE b.completa=1 AND s.pubblicata IS NOT NULL AND s.fonte<>'Momentum'
        ORDER BY s.pubblicata""").fetchall()


def primo_segnale(evento, barre, soglia_movimento, soglia_volume):
    """Indice della barra su cui la regola avrebbe segnalato, oppure None."""
    n = Notizia(evento["titolo"], evento["link"], evento["pubblicata"], evento["fonte"] or "", evento["editore"] or "")
    # L'alias e' il titolo stesso: l'evento era gia' stato collegato al titolo quando e' stato salvato.
    s = Strumento(evento["simbolo"], evento["simbolo"], "azione", evento["titolo"].replace("|", " "))
    for i, b in enumerate(barre):
        ora = b[0]+90
        if ora < n.quando+120:
            continue
        if ora > n.quando+FINESTRA:
            return None
        p = Prezzi(evento["valuta"], evento["inizio"], evento["fine"], 0, barre[:i+1], evento["precedente"])
        segnali, _ = esamina([s], {s.simbolo: p}, [n], ora, soglia_movimento, soglia_volume)
        if segnali:
            return i
    return None


def rigioca(righe, movimenti=MOVIMENTI, volumi=VOLUMI, elenco_uscite=(uscite.ATTUALE,), lacuna=60):
    """Lista di dict, uno per (evento, soglie, uscita) che ha dato un segnale."""
    risultati = []
    for e in righe:
        barre = decodifica(e["barre"])
        for mov in movimenti:
            for vol in volumi:
                i = primo_segnale(e, barre, mov, vol)
                if i is None or i+1 >= len(barre):
                    continue
                for u in elenco_uscite:
                    esito = uscite.simula(barre, i+1, e["fine"], u, lacuna)
                    ctrl = uscite.controllo(barre, e["inizio"], e["fine"], e["pubblicata"]-MARGINE_CONTROLLO,
                                            barre[i][0]+60+MARGINE_CONTROLLO, u, lacuna=lacuna)
                    risultati.append(dict(giorno=e["giorno"], simbolo=e["simbolo"], titolo=e["titolo"],
                                          movimento=mov, volume=vol, uscita=u.nome,
                                          ora=datetime.fromtimestamp(barre[i][0]+60).strftime("%H:%M"),
                                          lordo=esito[0] if esito else None, esito=esito[1] if esito else "incompleta",
                                          controllo=statistics.fmean(ctrl) if ctrl else None))
    return risultati


def riga(nome, rr):
    conclusi = [r for r in rr if r["lordo"] is not None]
    if not conclusi:
        return f"{nome}: {len(rr)} segnali, nessuna prova conclusa"
    lordi = [r["lordo"] for r in conclusi]
    vinte = sum(x > 0 for x in lordi)
    w = wilson(vinte, len(lordi))
    testo = (f"{nome}: {len(rr)} segnali · {len(lordi)} conclusi · medio {statistics.fmean(lordi):+.2%} "
             f"· vincite {vinte}/{len(lordi)} ({w[0]:.0%}–{w[1]:.0%})")
    diff = [r["lordo"]-r["controllo"] for r in conclusi if r["controllo"] is not None]
    if diff:
        ic = ic_media(diff)
        testo += f" · contro controllo {statistics.fmean(diff):+.2%}" + (f" (IC {ic[0]:+.2%} … {ic[1]:+.2%})" if ic else "")
    return testo


def report(righe, risultati, elenco_uscite):
    t = [f"Eventi rigiocabili (notizia + seduta completa): {len(righe)}",
         "Rendimenti lordi. Una combinazione migliore qui va confermata dal vivo prima di cambiare la regola.", ""]
    if not righe:
        t.append("Nessun evento con barre complete: servono giorni di funzionamento del monitor o del servizio.")
        return "\n".join(t)
    t.append(f"SOGLIE (uscita {elenco_uscite[0].nome}) · attuale: rialzo 1%, volume 1,5×")
    gruppi = defaultdict(list)
    for r in risultati:
        if r["uscita"] == elenco_uscite[0].nome:
            gruppi[(r["movimento"], r["volume"])].append(r)
    for (mov, vol), rr in sorted(gruppi.items()):
        segno = "  ◀ attuale" if (mov, vol) == (0.01, 1.5) else ""
        t.append("  " + riga(f"rialzo ≥{mov:.1%} · volume ≥{vol:.1f}×", rr) + segno)
    if len(elenco_uscite) > 1:
        t += ["", "USCITE (soglie attuali: rialzo 1%, volume 1,5×)"]
        for u in elenco_uscite:
            rr = [r for r in risultati if r["uscita"] == u.nome and (r["movimento"], r["volume"]) == (0.01, 1.5)]
            t.append("  " + riga(u.nome, rr))
    return "\n".join(t)


def main(argv=None):
    a = argparse.ArgumentParser(description="Rigioca la regola delle notizie sui dati salvati")
    a.add_argument("--db", help="database (predefinito: TRADEBOT_DB o mercati.sqlite3)")
    a.add_argument("--uscite", action="store_true", help="confronta anche le regole di uscita")
    a.add_argument("--csv", help="file in cui salvare i singoli risultati")
    args = a.parse_args(argv)
    db = sqlite3.connect(args.db or percorso_db())
    righe = eventi(db)
    elenco = uscite.USCITE if args.uscite else (uscite.ATTUALE,)
    risultati = rigioca(righe, elenco_uscite=elenco)
    print(report(righe, risultati, elenco))
    if args.csv and risultati:
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(risultati[0]))
            w.writeheader()
            w.writerows(risultati)
        print(f"\nRisultati salvati in {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
