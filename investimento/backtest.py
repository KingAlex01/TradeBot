"""Backtest della regola «Momentum senza notizia» sulle barre di 1 minuto degli ultimi giorni.

Uso:  python backtest.py [--giorni 8] [--simboli NVDA,AAPL] [--csv risultati.csv]

Scarica da Yahoo Finance le barre di 1 minuto (al massimo 8 sedute) e lo storico giornaliero
delle azioni di strumenti.csv, poi rigioca minuto per minuto la stessa funzione usata dal
monitor. Per ogni strumento e seduta conta la prima rottura, come il monitor. La prova parte
dalla chiusura del minuto successivo al segnale ed esce a +5%, -1% o cinque minuti prima della
fine seduta. Il controllo usa ingressi ogni 5 minuti nella stessa seduta, lontani dal segnale.

I risultati sono lordi, prima di spread, commissioni e cambio. Otto sedute sono poche: il
backtest serve a vedere se la regola merita di essere osservata, non a stimarne il rendimento.
Il filtro «senza notizia» non e' rigiocato: lo storico dei titoli non e' disponibile.
"""
import argparse
import csv
import json
import statistics
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import trend
from mercati import Prezzi, positivo, scarica, storico_giornaliero, strumenti
from momentum import cerca
from statistiche import ic_media, wilson
import uscite

BASE = Path(__file__).resolve().parent
# Yahoo salta a volte un minuto anche sui titoli liquidi. Il backtest tollera lacune fino a
# 3 minuti, per segnale e controllo allo stesso modo; la prova del monitor si ferma a 1 minuto.
LACUNA = 180
INDICI = sorted({*trend.INDICI.values(), trend.INDICE_USA, trend.VIX})


def sedute(simbolo, giorni):
    """Lista di Prezzi, una per seduta regolare conclusa, con le barre complete di 1 minuto."""
    url = "https://query1.finance.yahoo.com/v8/finance/chart/" + quote(simbolo, safe="")
    doc = json.loads(scarica(url + f"?interval=1m&range={giorni}d"))["chart"]["result"]
    if not doc:
        raise ValueError("nessun dato")
    r = doc[0]
    meta, q = r["meta"], r["indicators"]["quote"][0]
    adesso = time.time()
    barre = [(int(t), p, v or 0) for t, p, v in zip(r.get("timestamp", []), q.get("close") or [], q.get("volume") or [])
             if positivo(p) and t % 60 == 0 and t+60 <= adesso]
    out, precedente = [], meta.get("chartPreviousClose")
    for periodo in meta.get("tradingPeriods") or []:
        for regolare in periodo:
            inizio, fine = regolare["start"], regolare["end"]
            serie = [b for b in barre if inizio <= b[0] < fine]
            if serie and fine <= adesso:
                out.append(Prezzi(meta.get("currency", ""), inizio, fine, 0, serie, precedente))
            if serie:
                precedente = serie[-1][1]
    return out


def taglia(elenco, ora):
    """Seduta dell'indice con le sole barre concluse entro `ora` (o l'ultima seduta conclusa)."""
    scelta = None
    for p in elenco:
        if p.inizio <= ora:
            scelta = p
    if not scelta:
        return None
    barre = [b for b in scelta.barre if b[0]+60 <= ora]
    return Prezzi(scelta.valuta, scelta.inizio, scelta.fine, 0, barre, scelta.precedente) if barre else None


def scarica_tutto(simboli, giorni):
    dati, giornalieri, errori = {}, {}, {}
    def leggi(s):
        try:
            sed = sedute(s, giorni)
        except Exception as e:
            return s, None, None, str(e)[:120]
        try:
            g = None if s in INDICI else storico_giornaliero(s)
        except Exception:
            g = None  # senza storico: niente gap confermato e trend giornaliero n.d.
        return s, sed, g, None
    with ThreadPoolExecutor(max_workers=4) as pool:
        for s, sed, g, err in pool.map(leggi, simboli):
            if err:
                errori[s] = err
            else:
                dati[s], giornalieri[s] = sed, g
    return dati, giornalieri, errori


def rigioca(simbolo, seduta, g, indici):
    """Prima rottura della seduta con esito simulato, oppure None."""
    volume = trend.volume_medio(g, seduta.inizio)
    barre = seduta.barre
    for i in range(len(barre)):
        ora = barre[i][0]+90
        p = Prezzi(seduta.valuta, seduta.inizio, seduta.fine, 0, barre[:i+1], seduta.precedente)
        r = cerca(simbolo, p, ora, volume)
        if not r:
            continue
        per_uscita = {}
        for u in uscite.USCITE:
            esito = uscite.simula(barre, i+1, seduta.fine, u, LACUNA) if i+1 < len(barre) else None
            ctrl = uscite.controllo(barre, seduta.inizio, seduta.fine, r.quando-900, r.quando+900, u, lacuna=LACUNA)
            per_uscita[u.nome] = (esito[0] if esito else None, statistics.fmean(ctrl) if ctrl else None)
        lordo, controllo = per_uscita[uscite.ATTUALE.nome]
        prezzi = {simbolo: p}
        for nome, elenco in indici.items():
            x = taglia(elenco, ora)
            if x:
                prezzi[nome] = x
        c = trend.contesto(simbolo, prezzi, ora, g)
        return dict(simbolo=simbolo, giorno=time.strftime("%Y-%m-%d", time.localtime(seduta.inizio)),
                    ora=time.strftime("%H:%M", time.localtime(r.quando)), schema=r.schema,
                    descrizione=r.descrizione, lordo=lordo, controllo=controllo, uscite=per_uscita,
                    allineamento=c["allineamento"] if c else None, punteggio=c["punteggio"] if c else None)
    return None


def riga(nome, valori, controlli=None):
    n = len(valori)
    if not n:
        return f"{nome}: nessuna prova conclusa"
    vinte = sum(x > 0 for x in valori)
    w = wilson(vinte, n)
    ic = ic_media(valori)
    testo = (f"{nome}: {n} prove · medio {statistics.fmean(valori):+.2%} · mediana {statistics.median(valori):+.2%} "
             f"· vincite {vinte}/{n} ({w[0]:.0%}–{w[1]:.0%})"
             + (f" · IC 95% media {ic[0]:+.2%} … {ic[1]:+.2%}" if ic else ""))
    if controlli:
        diff = [a-b for a, b in controlli]
        icd = ic_media(diff)
        testo += (f"\n    contro controllo: {len(diff)} coppie · differenza media {statistics.fmean(diff):+.2%}"
                  + (f" · IC 95% {icd[0]:+.2%} … {icd[1]:+.2%}" if icd else ""))
    return testo


def report(risultati, esaminate, errori):
    t = [f"Sedute esaminate (strumento × giorno): {esaminate} · segnali {len(risultati)}"
         + (f" · strumenti non letti {len(errori)}" if errori else "")]
    conclusi = [r for r in risultati if r["lordo"] is not None]
    t.append(f"Prove concluse {len(conclusi)} · incomplete per lacune nei dati {len(risultati)-len(conclusi)}")
    t.append("Rendimenti lordi per operazione, prima di spread, commissioni e cambio.\n")
    def coppie(rr):
        return [(r["lordo"], r["controllo"]) for r in rr if r["controllo"] is not None]
    t.append(riga("TUTTI", [r["lordo"] for r in conclusi], coppie(conclusi)))
    for chiave, titolo in (("schema", "PER SCHEMA"), ("allineamento", "PER ALLINEAMENTO DEL TREND")):
        t.append(f"\n{titolo}")
        gruppi = defaultdict(list)
        for r in conclusi:
            gruppi[r[chiave] or "n.d."].append(r)
        for nome, rr in sorted(gruppi.items()):
            t.append("  " + riga(nome, [r["lordo"] for r in rr], coppie(rr)))
    t.append("\nPER REGOLA DI USCITA (stessi ingressi, controllo con la stessa uscita)")
    for u in uscite.USCITE:
        valori = [r["uscite"][u.nome] for r in risultati if r["uscite"][u.nome][0] is not None]
        t.append("  " + riga(u.nome, [v[0] for v in valori], [v for v in valori if v[1] is not None]))
    if errori:
        t.append("\nNon letti: " + ", ".join(f"{s} ({e})" for s, e in sorted(errori.items())))
    t.append("\nCampione piccolo: un intervallo che comprende lo zero non mostra un vantaggio misurabile.")
    return "\n".join(t)


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--giorni", type=int, default=8, help="sedute di barre da 1 minuto (massimo 8)")
    a.add_argument("--simboli", help="elenco separato da virgole; predefinito: le azioni di strumenti.csv")
    a.add_argument("--csv", help="file in cui salvare i singoli segnali")
    args = a.parse_args(argv)
    giorni = max(1, min(args.giorni, 8))
    azioni = (args.simboli.split(",") if args.simboli else
              [s.simbolo for s in strumenti(BASE/"strumenti.csv") if s.tipo == "azione"])
    print(f"Scarico {len(azioni)} azioni e {len(INDICI)} indici…", file=sys.stderr)
    dati, giornalieri, errori = scarica_tutto([*azioni, *INDICI], giorni)
    indici = {s: dati.pop(s) for s in INDICI if s in dati}
    for s in INDICI:
        errori.pop(s, None)
    risultati, esaminate = [], 0
    for simbolo in azioni:
        for seduta in dati.get(simbolo, []):
            esaminate += 1
            r = rigioca(simbolo, seduta, giornalieri.get(simbolo), indici)
            if r:
                risultati.append(r)
    print(report(risultati, esaminate, errori))
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(risultati[0]) if risultati else ["simbolo"])
            w.writeheader()
            w.writerows(risultati)
        print(f"\nSegnali salvati in {args.csv}")
    return risultati


if __name__ == "__main__":
    main()
