"""Scanner locale per barre complete di cinque minuti, prezzi in EUR."""
import csv
import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from itertools import groupby

FINE = time(17, 25)
PASSO = timedelta(minutes=5)


@dataclass(frozen=True)
class Barra:
    fine: datetime
    simbolo: str
    massimo: float
    ultimo: float
    denaro: float
    lettera: float
    qty_lettera: float


def numero(testo):
    valore = float(str(testo).replace(",", "."))
    if not math.isfinite(valore) or valore <= 0:
        raise ValueError("Inserire un numero positivo e finito")
    return valore


def leggi(percorso):
    righe = {}
    with open(percorso, encoding="utf-8-sig", newline="") as file:
        lettore = csv.DictReader(file)
        campi = set(Barra.__dataclass_fields__)
        if not campi.issubset(lettore.fieldnames or []):
            raise ValueError("Intestazione CSV errata. Vedi LEGGIMI.md")
        for r in lettore:
            try:
                fine = datetime.fromisoformat(r["fine"])
                if fine.tzinfo or fine.minute % 5 or fine.second or fine.microsecond:
                    raise ValueError("Attesa fine barra ogni 5 minuti, ora italiana senza offset")
                b = Barra(fine, r["simbolo"].strip(),
                          *(numero(r[k]) for k in ("massimo", "ultimo", "denaro", "lettera", "qty_lettera")))
                if not b.simbolo or b.ultimo > b.massimo or b.denaro > b.lettera:
                    raise ValueError("Simbolo o prezzi incoerenti")
                chiave = (fine, b.simbolo)
                if chiave in righe:
                    raise ValueError("Barra duplicata")
                righe[chiave] = b
            except (TypeError, ValueError, AttributeError) as err:
                raise ValueError(f"Riga {lettore.line_num}: {err}") from err
    return list(righe.values())


def candidati(barre, ora):
    """Usa solo l'ultima barra attesa e un'apertura completa per ciascun titolo."""
    fine = ora.replace(minute=ora.minute // 5 * 5, second=0, microsecond=0)
    if ora - fine > timedelta(seconds=75) or ora.time() >= FINE:
        return []
    oggi = [b for b in barre if b.fine.date() == ora.date() and b.fine <= fine]
    risultati = []
    for _, gruppo in groupby(sorted(oggi, key=lambda b: b.simbolo), lambda b: b.simbolo):
        serie = {b.fine: b for b in gruppo}
        apertura = [serie.get(fine.replace(hour=9, minute=m)) for m in (5, 10, 15)]
        prima, barra = serie.get(fine - PASSO), serie.get(fine)
        if not all(apertura) or not prima or not barra or fine.time() <= time(9, 15):
            continue
        massimo = max(b.massimo for b in apertura)
        spread = (barra.lettera - barra.denaro) / barra.lettera
        if (prima.ultimo <= massimo < barra.ultimo and spread <= 0.002
                and barra.lettera * barra.qty_lettera >= 1000):
            risultati.append((spread, barra.simbolo, barra, massimo))
    return sorted(risultati)


class Registro:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE IF NOT EXISTS avvisi (
            giorno TEXT PRIMARY KEY, simbolo TEXT, ora TEXT, riferimento REAL,
            massimo REAL, stato TEXT, eseguito REAL, motivo TEXT)""")

    def attivo(self):
        return self.db.execute("""SELECT * FROM avvisi WHERE stato IN
            ('proposto','aperto','uscita') ORDER BY giorno DESC LIMIT 1""").fetchone()

    def segnala(self, barra, massimo):
        with self.db:
            return self.db.execute("""INSERT OR IGNORE INTO avvisi VALUES
                (?,?,?,?,?,'proposto',NULL,NULL)""", (barra.fine.date().isoformat(),
                barra.simbolo, barra.fine.isoformat(), barra.lettera, massimo)).rowcount

    def cambia(self, giorno, da, a, prezzo=None, motivo=None):
        with self.db:
            return self.db.execute("""UPDATE avvisi SET stato=?, eseguito=COALESCE(?,eseguito),
                motivo=COALESCE(?,motivo) WHERE giorno=? AND stato=?""",
                (a, prezzo, motivo, giorno, da)).rowcount

    def aggiorna(self, barre, ora):
        r = self.attivo()
        if r:
            scadenza = datetime.combine(datetime.fromisoformat(r["giorno"]).date(), FINE)
            if r["stato"] == "proposto" and (ora >= scadenza or
                    ora >= datetime.fromisoformat(r["ora"]) + PASSO):
                self.cambia(r["giorno"], "proposto", "scaduto")
                return "Segnale di ingresso scaduto"
            if r["stato"] != "aperto":
                return
            motivo = None
            if ora >= scadenza:
                motivo = "Fine seduta • verifica la posizione su Trading 212"
            else:
                recenti = [b for b in barre if b.simbolo == r["simbolo"] and
                           datetime.fromisoformat(r["ora"]) < b.fine <= ora and
                           ora - b.fine <= timedelta(seconds=75)]
                if recenti:
                    b = max(recenti, key=lambda x: x.fine)
                    prezzo = r["eseguito"]
                    if b.denaro <= prezzo * 0.99 or b.denaro >= prezzo * 1.02:
                        soglia = "−1%" if b.denaro < prezzo else "+2%"
                        motivo = f"Soglia {soglia} • denaro {b.denaro:.3f} € alle {b.fine:%H:%M}"
            if motivo and self.cambia(r["giorno"], "aperto", "uscita", motivo=motivo):
                return motivo
        else:
            lista = candidati(barre, ora)
            if lista:
                _, _, b, massimo = lista[0]
                if self.segnala(b, massimo):
                    return f"Ingresso da valutare • {b.simbolo} • lettera {b.lettera:.3f} €"


def demo():
    base = datetime(2026, 12, 10, 9)
    out = []
    for i, prezzo in enumerate([20, 20.05, 20.03, 20.12, 20.22, 20.57], 1):
        data = base + PASSO * i
        for simbolo, p in [("ALFA-DEMO", prezzo), ("BETA-DEMO", 12)]:
            out.append(Barra(data, simbolo, p + 0.02, p, p - 0.01, p + 0.01, 500))
    return out
