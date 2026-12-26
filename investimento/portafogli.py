"""Portafogli virtuali: 1000 euro finti su ogni segnale, quattro regole d'uscita in parallelo.

Ogni segnale apre un'operazione per ciascuna strategia (A attuale, B +5% o inversione,
C trailing, D volatilita') allo stesso prezzo d'ingresso della prova: la chiusura del primo
minuto iniziato dopo il segnale. Le operazioni si chiudono secondo la loro regola o cinque
minuti prima della fine della seduta, e il risultato viene contato in euro dopo i costi stimati.

Gruppi: «avvisi» sono i segnali che ti sono stati inviati, «registro» quelli solo registrati
(momentum in solo registro o oltre il limite giornaliero). Il saldo che conta e' quello degli
avvisi; il registro serve ad avere piu' dati.

Costi stimati per operazione completa: spread di andata e ritorno (0,10%) e, per i titoli non in
euro, 0,15% di cambio valuta per lato. Il cambio e' considerato costante durante la seduta.
Con la variabile d'ambiente OPERA_IN_USD accesa (1, si, on, true) si considerano i dollari gia' sul
conto multivaluta: nessun cambio per i titoli in USD (fx_per_lato = 0), resta per le altre valute.
Il predefinito e' spento e lascia i costi come prima.
Nessun ordine viene inviato: sono numeri, non soldi.
"""
import io
import os
import statistics
from collections import Counter
from datetime import datetime

import uscite
from diario import NOTA_CIECA
from snapshot import decodifica

CAPITALE = 1000.0
SPREAD = 0.001
FX_PER_LATO = 0.0015      # cambio EUR/valuta per lato su Trading 212
CAMBIO = FX_PER_LATO      # nome storico
LACUNA = 180
LETTERE = "ABCD"
STRATEGIE = dict(zip(LETTERE, uscite.STRATEGIE))
NOMI_BREVI = {"A": "A · +5% / −1%", "B": "B · +5% o inversione", "C": "C · trailing", "D": "D · volatilità"}


def prepara(db):
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS portafoglio(
            id INTEGER PRIMARY KEY, segnale_id INTEGER NOT NULL, strategia TEXT NOT NULL, gruppo TEXT,
            giorno TEXT, simbolo TEXT, valuta TEXT, regola TEXT, aperta REAL, prezzo_in REAL, euro REAL,
            fine REAL, stato TEXT DEFAULT 'aperta', chiusa REAL, prezzo_out REAL, motivo TEXT,
            lordo REAL, costi_eur REAL, netto_eur REAL, aggiornata REAL,
            UNIQUE(segnale_id, strategia))""")


def opera_in_usd():
    """True se OPERA_IN_USD e' accesa: si compra e si vende in dollari gia' presenti sul conto."""
    return os.environ.get("OPERA_IN_USD", "").strip().lower() in ("1", "si", "sì", "on", "true", "vero")


def fx_per_lato(valuta):
    """Costo di cambio per lato, in frazione: 0 per l'euro e, con OPERA_IN_USD, per il dollaro."""
    if valuta == "EUR" or (valuta == "USD" and opera_in_usd()):
        return 0.0
    return FX_PER_LATO


def costo_completo(valuta):
    """Costo stimato di un'operazione completa (andata e ritorno), in frazione dell'importo."""
    return SPREAD + 2*fx_per_lato(valuta)


def costi(euro, valuta):
    return euro*costo_completo(valuta)


def seduta(p):
    return [b for b in p.barre if p.inizio <= b[0] < p.fine]


class Portafogli:
    def __init__(self, db, capitale=CAPITALE):
        self.db = db
        self.capitale = capitale
        prepara(db)

    # ------------------------------------------------------------ ciclo

    def apri(self, ora):
        """Apre le operazioni dei segnali che hanno appena un prezzo d'ingresso. Ritorna quante."""
        righe = self.db.execute("""SELECT s.* FROM segnali s WHERE s.barra_entrata IS NOT NULL
            AND s.entrata>0 AND s.fine>? AND NOT EXISTS(SELECT 1 FROM portafoglio p WHERE p.segnale_id=s.id)""",
            (ora,)).fetchall()
        with self.db:
            for s in righe:
                for lettera in LETTERE:
                    self.db.execute("""INSERT OR IGNORE INTO portafoglio(segnale_id,strategia,gruppo,giorno,simbolo,
                        valuta,regola,aperta,prezzo_in,euro,fine,aggiornata) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (s["id"], lettera, "avvisi" if s["avvisato"] else "registro", s["giorno"], s["simbolo"],
                         s["valuta"], s["regola"], s["barra_entrata"], s["entrata"], self.capitale, s["fine"], ora))
        return len(righe)

    def aggiorna(self, prezzi, ora, scambi=None):
        """Fa avanzare le operazioni aperte con le barre disponibili. Ritorna (segnale_id, id, testo)
        per ogni chiusura del gruppo «avvisi».

        scambi: simbolo -> [(ora, prezzo, valuta)] degli scambi in diretta ricevuti dall'ultimo
        controllo. Dopo l'ultima barra chiusa, il primo scambio che tocca obiettivo o soglia chiude
        l'operazione a quel prezzo, come farebbe un ordine. Inversione, attivazione del trailing e
        fine seduta restano sulle chiusure di minuto."""
        scambi = scambi or {}
        messaggi = []
        aperte = self.db.execute("SELECT * FROM portafoglio WHERE stato='aperta'").fetchall()
        with self.db:
            for r in aperte:
                p = prezzi.get(r["simbolo"])
                if not p or p.fine != r["fine"] or p.valuta != r["valuta"]:
                    if ora > r["fine"]+3600:
                        self._incompleta(r, ora, "seduta terminata senza dati")
                    continue
                barre = seduta(p)
                i = next((k for k, b in enumerate(barre) if b[0] == r["aperta"]), None)
                if i is None:
                    if ora > r["fine"]+3600 or (barre and barre[-1][0] > r["aperta"]+LACUNA):
                        self._incompleta(r, ora, "barra d'ingresso assente nei dati")
                    continue
                esito = uscite.percorri(barre, i, r["fine"], STRATEGIE[r["strategia"]], LACUNA)
                if esito["stato"] == "aperta":
                    esito = self._da_scambi(esito, r, scambi.get(r["simbolo"], ()))
                if esito["stato"] == "chiusa":
                    lordo = esito["rendimento"]
                    spese = costi(r["euro"], r["valuta"])
                    netto = r["euro"]*lordo - spese
                    self.db.execute("""UPDATE portafoglio SET stato='chiusa', chiusa=?, prezzo_out=?, motivo=?,
                        lordo=?, costi_eur=?, netto_eur=?, aggiornata=? WHERE id=?""",
                        (esito["ora"]+60, r["prezzo_in"]*(1+lordo), esito["motivo"], lordo, spese, netto, ora, r["id"]))
                    if r["gruppo"] == "avvisi":
                        messaggi.append((r["segnale_id"], r["id"],
                                         f'Portafoglio {NOMI_BREVI[r["strategia"]]} · {r["simbolo"]} chiusa ({esito["motivo"]}) '
                                         f'{lordo:+.2%} → {netto:+.2f} € netti su {r["euro"]:.0f} € finti'))
                elif esito["stato"] == "incompleta":
                    self._incompleta(r, ora, esito.get("motivo", "dati incompleti"))
                elif ora > r["fine"]+3600:
                    self._incompleta(r, ora, "uscita non osservata")
                else:
                    self.db.execute("UPDATE portafoglio SET lordo=?, aggiornata=? WHERE id=?",
                                    (esito["rendimento"], ora, r["id"]))
        return messaggi

    @staticmethod
    def _da_scambi(esito, r, scambi):
        """Chiude al primo scambio dopo l'ultima barra che tocca obiettivo o soglia, se c'e'."""
        dopo = esito["ora"]+60
        for t, prezzo, valuta in sorted(scambi):
            if t < dopo or t < r["aperta"]+60 or t >= r["fine"]-uscite.MARGINE_FINE or (valuta and valuta != r["valuta"]):
                continue
            if esito.get("obiettivo") and prezzo >= esito["obiettivo"]:
                motivo = "obiettivo (scambio)"
            elif esito.get("soglia") is not None and prezzo <= esito["soglia"]:
                motivo = ("soglia mobile" if esito.get("soglia_mobile") else "soglia") + " (scambio)"
            else:
                continue
            return dict(stato="chiusa", rendimento=prezzo/r["prezzo_in"]-1, motivo=motivo, ora=t-60)
        return esito

    def _incompleta(self, r, ora, motivo):
        self.db.execute("UPDATE portafoglio SET stato='incompleta', motivo=?, aggiornata=? WHERE id=?",
                        (motivo, ora, r["id"]))

    # ------------------------------------------------------------ riepiloghi

    def operazioni(self, gruppo="avvisi", da=None, a=None):
        sql, par = "SELECT * FROM portafoglio WHERE gruppo=?", [gruppo]
        if da:
            sql += " AND giorno>=?"
            par.append(da)
        if a:
            sql += " AND giorno<=?"
            par.append(a)
        return self.db.execute(sql + " ORDER BY COALESCE(chiusa, aperta), id", par).fetchall()

    @staticmethod
    def conteggi(righe):
        """Solo conteggi, per la modalita' cieca: nessun saldo, nessuna vincita, nessun confronto."""
        stati = Counter(r["stato"] for r in righe)
        return (f'{len({r["segnale_id"] for r in righe})} segnali · operazioni {stati["chiusa"]} chiuse, '
                f'{stati["aperta"]} aperte, {stati["incompleta"]} incomplete (somma delle {len(LETTERE)} strategie)')

    def totali(self, righe):
        """Per strategia: conteggi e saldo netto delle operazioni chiuse."""
        out = {}
        for lettera in LETTERE:
            rr = [r for r in righe if r["strategia"] == lettera]
            chiuse = [r for r in rr if r["stato"] == "chiusa"]
            netti = [r["netto_eur"] for r in chiuse]
            out[lettera] = dict(chiuse=len(chiuse), aperte=sum(r["stato"] == "aperta" for r in rr),
                                incomplete=sum(r["stato"] == "incompleta" for r in rr),
                                vinte=sum(x > 0 for x in netti), netto=sum(netti),
                                medio=statistics.fmean(netti) if netti else None,
                                lordo_medio=statistics.fmean(r["lordo"] for r in chiuse) if chiuse else None)
        return out

    def righe_totali(self, righe):
        t = self.totali(righe)
        testo = []
        for lettera in LETTERE:
            x = t[lettera]
            if not (x["chiuse"] or x["aperte"] or x["incomplete"]):
                continue
            riga = f'{NOMI_BREVI[lettera]}: {x["netto"]:+.2f} € netti · {x["chiuse"]} chiuse ({x["vinte"]} in utile)'
            if x["aperte"]:
                riga += f' · {x["aperte"]} aperte'
            if x["incomplete"]:
                riga += f' · {x["incomplete"]} incomplete'
            testo.append(riga)
        return testo or ["nessuna operazione"]

    def testo(self, ora):
        """Stato dei portafogli per /portafoglio e per la scheda Statistiche."""
        oggi = datetime.fromtimestamp(ora).date()
        inizio_mese = oggi.replace(day=1).isoformat()
        t = [f"PORTAFOGLI VIRTUALI · {self.capitale:.0f} € finti per segnale, netti dei costi stimati"]
        for titolo, da, a in (("Oggi", oggi.isoformat(), oggi.isoformat()),
                              ("Mese corrente", inizio_mese, None), ("Dall'inizio", None, None)):
            t.append(f"\n{titolo} · segnali avvisati")
            t += ["  " + x for x in self.righe_totali(self.operazioni("avvisi", da, a))]
        registro = self.operazioni("registro", inizio_mese)
        if registro:
            t.append("\nMese corrente · solo registro (non avvisati, per avere più dati)")
            t += ["  " + x for x in self.righe_totali(registro)]
        from notte import righe_testo   # qui per evitare l'import circolare (notte usa costo_completo)
        overnight = righe_testo(self.db)
        if overnight:
            t.append("\nOvernight per segnale (esce alla chiusura della seduta dopo, senza stop; tutte le regole)")
            t += ["  " + x for x in overnight]
        aperte = self.db.execute("""SELECT simbolo, strategia, lordo FROM portafoglio
            WHERE stato='aperta' AND gruppo='avvisi' ORDER BY aperta""").fetchall()
        if aperte:
            t.append("\nAperte ora: " + " · ".join(f'{r["simbolo"]} {r["strategia"]} {(r["lordo"] or 0):+.2%}'
                                                  for r in aperte))
        t.append("\nSono operazioni simulate: il prezzo reale su Trading 212 può essere diverso.")
        return "\n".join(t)

    def testo_cieco(self, ora):
        """Come testo(), ma solo con i conteggi (modalita' cieca)."""
        oggi = datetime.fromtimestamp(ora).date()
        t = ["PORTAFOGLI VIRTUALI · modalità cieca"]
        for titolo, da, a in (("Oggi", oggi.isoformat(), oggi.isoformat()),
                              ("Mese corrente", oggi.replace(day=1).isoformat(), None), ("Dall'inizio", None, None)):
            t.append(f"{titolo} · segnali avvisati: " + self.conteggi(self.operazioni("avvisi", da, a)))
        t.append(NOTA_CIECA)
        return "\n".join(t)

    # ------------------------------------------------------------ controllo e report mensile

    def controllo(self, r):
        """Euro netti medi di ingressi a caso nella stessa seduta con la stessa strategia, o None."""
        b = self.db.execute("SELECT barre,inizio,fine FROM barre_giorno WHERE giorno=? AND simbolo=? AND completa=1",
                            (r["giorno"], r["simbolo"])).fetchone()
        if not b:
            return None
        rend = uscite.controllo(decodifica(b["barre"]), b["inizio"], b["fine"], r["aperta"]-900, r["aperta"]+900,
                                STRATEGIE[r["strategia"]], lacuna=LACUNA)
        if not rend:
            return None
        return r["euro"]*statistics.fmean(rend) - costi(r["euro"], r["valuta"])

    def report_mensile(self, anno, mese, cieca=False):
        """(testo, png o None) del mese indicato, gruppo «avvisi», con confronto con ingressi a caso.
        cieca: solo conteggi, nessun saldo, nessun confronto e nessun grafico."""
        da = f"{anno:04d}-{mese:02d}-01"
        a = f"{anno+(mese == 12):04d}-{(mese % 12)+1:02d}-01"
        righe = [r for r in self.operazioni("avvisi", da) if r["giorno"] < a]
        t = [f"REPORT DEL MESE {mese:02d}/{anno} · portafogli virtuali da {self.capitale:.0f} € per segnale"]
        segnali = len({r["segnale_id"] for r in righe})
        t.append(f"Segnali avvisati con ingresso: {segnali}")
        if not righe:
            t.append("Nessuna operazione nel mese.")
            return "\n".join(t), None
        if cieca:
            t.append("Operazioni: " + self.conteggi(righe))
            t.append(NOTA_CIECA)
            return "\n".join(t), None
        for lettera in LETTERE:
            rr = [r for r in righe if r["strategia"] == lettera and r["stato"] == "chiusa"]
            if not rr:
                continue
            netti = [r["netto_eur"] for r in rr]
            controlli = [c for c in (self.controllo(r) for r in rr) if c is not None]
            riga = (f'{NOMI_BREVI[lettera]}: {sum(netti):+.2f} € netti · {len(rr)} operazioni · '
                    f'{sum(x > 0 for x in netti)} in utile · migliore {max(netti):+.2f} € · peggiore {min(netti):+.2f} €')
            if controlli:
                riga += (f'\n    ingressi a caso negli stessi titoli e giorni: {sum(controlli)/len(controlli)*len(rr):+.2f} € '
                         f'(su {len(controlli)} operazioni con seduta completa)')
            t.append(riga)
        incomplete = sum(r["stato"] == "incompleta" for r in righe)
        if incomplete:
            t.append(f"Operazioni incomplete per dati mancanti (escluse): {incomplete}")
        t.append("Con poche operazioni il risultato dipende molto dal caso: guarda anche il confronto con gli ingressi a caso.")
        return "\n".join(t), self.grafico(righe, f"{mese:02d}/{anno}")

    def grafico(self, righe, titolo):
        """PNG con il saldo cumulato di ogni strategia. None se matplotlib manca o non ci sono chiusure."""
        try:
            from matplotlib.figure import Figure
            from matplotlib.backends.backend_agg import FigureCanvasAgg
        except ImportError:
            return None
        chiuse = [r for r in righe if r["stato"] == "chiusa"]
        if not chiuse:
            return None
        fig = Figure(figsize=(8, 4.5), dpi=130, facecolor="white")
        FigureCanvasAgg(fig)
        ax = fig.subplots()
        for lettera, colore in zip(LETTERE, ("#204b84", "#b5651d", "#2e7d32", "#7b3f99")):
            rr = sorted((r for r in chiuse if r["strategia"] == lettera), key=lambda r: r["chiusa"])
            if not rr:
                continue
            x, saldo, y = [], 0.0, []
            for n, r in enumerate(rr, 1):
                saldo += r["netto_eur"]
                x.append(n)
                y.append(saldo)
            ax.plot([0, *x], [0, *y], marker="o", markersize=3, color=colore, label=f"{NOMI_BREVI[lettera]} ({saldo:+.0f} €)")
        ax.axhline(0, color="#5b6673", linewidth=1)
        ax.set_title(f"Portafogli virtuali · {titolo}")
        ax.set_xlabel("Operazioni chiuse")
        ax.set_ylabel("Saldo netto cumulato (€)")
        ax.grid(alpha=.2)
        ax.legend(fontsize=8, loc="best")
        fig.tight_layout()
        buf = io.BytesIO()
        fig.savefig(buf, format="png")
        return buf.getvalue()
