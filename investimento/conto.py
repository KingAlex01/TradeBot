"""Conto unico: 1000 euro finti che si reinvestono, come un conto vero con capitale limitato.

Quattro conti in parallelo, uno per regola d'uscita (A attuale, B +5% o inversione, C trailing,
D volatilita'), tutti con le stesse regole di allocazione:

- ogni ingresso usa un terzo del valore attuale del conto (contanti piu' posizioni aperte ai prezzi
  correnti), quindi i guadagni e le perdite si reinvestono;
- al massimo 3 posizioni aperte; un segnale che arriva con i posti pieni viene «saltato», mai si
  chiude una posizione per far posto a un'altra (nell'analisi del 20/12/2026 cambiare posizione era
  la politica peggiore: costi doppi e uscite a caso);
- solo i segnali avvisati delle regole sulle notizie, mai il momentum; niente due posizioni sullo
  stesso titolo;
- se nella giornata il conto perde il 2%, niente nuovi ingressi fino al giorno dopo; se guadagna il
  5%, chiude tutte le posizioni al prezzo corrente e si ferma per la giornata.

Ogni regola d'uscita ha due versioni del conto:
- «primi arrivati»: entra sui segnali nell'ordine in cui arrivano, finche' ci sono posti;
- «selettivo»: entra solo se il punteggio del segnale (punteggio.py) e' almeno SOGLIA_SELETTIVO,
  per tenere i posti ai segnali migliori, visto che non si sa se piu' tardi ne arriveranno altri.
Se piu' segnali arrivano insieme, passa prima quello con il punteggio piu' alto.

Prezzi d'ingresso, uscite, controllo sugli scambi in diretta e costi sono quelli dei portafogli
virtuali. I portafogli continuano a misurare ogni segnale con 1000 euro; il conto mostra cosa
farebbe un capitale vero. Nessun ordine viene inviato.
"""
import io
from datetime import datetime

import uscite
from momentum import REGOLA_MOMENTUM
from portafogli import LACUNA, LETTERE, NOMI_BREVI, STRATEGIE, Portafogli, costi, seduta

CAPITALE = 1000.0
POSTI = 3
PERDITA_GIORNO = 0.02
OBIETTIVO_GIORNO = 0.05
IMPORTO_MINIMO = 10.0
SOGLIA_SELETTIVO = 65
# (chiave del conto, regola d'uscita, metodo di scelta)
CONTI = tuple((l, l, "primi") for l in LETTERE) + tuple((f"{l} sel", l, "selettivo") for l in LETTERE)
METODO = {c: m for c, _, m in CONTI}
STRATEGIA = {c: l for c, l, _ in CONTI}


def nome_conto(chiave):
    return NOMI_BREVI[STRATEGIA[chiave]] + (" · selettivo" if METODO[chiave] == "selettivo" else " · primi arrivati")


def prepara(db):
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS conto_stato(
            conto TEXT PRIMARY KEY, cassa REAL, giorno TEXT, inizio_giorno REAL, fermo TEXT, aggiornato REAL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS conto_operazioni(
            id INTEGER PRIMARY KEY, conto TEXT NOT NULL, segnale_id INTEGER NOT NULL, giorno TEXT, simbolo TEXT,
            valuta TEXT, aperta REAL, fine REAL, prezzo_in REAL, importo REAL, stato TEXT, chiusa REAL,
            prezzo_out REAL, motivo TEXT, lordo REAL, costi_eur REAL, netto_eur REAL, aggiornata REAL,
            UNIQUE(conto, segnale_id))""")
        db.execute("""CREATE TABLE IF NOT EXISTS conto_storia(
            conto TEXT, giorno TEXT, valore REAL, PRIMARY KEY(conto, giorno))""")
        for chiave, _, _ in CONTI:
            db.execute("INSERT OR IGNORE INTO conto_stato VALUES(?,?,NULL,NULL,NULL,NULL)", (chiave, CAPITALE))


def prezzo_corrente(r, prezzi, tick=None):
    """Ultimo prezzo noto della posizione: scambio in diretta se piu' recente dell'ultima barra."""
    p = prezzi.get(r["simbolo"])
    prezzo, quando = None, 0
    if p and p.fine == r["fine"] and p.valuta == r["valuta"]:
        barre = seduta(p)
        if barre:
            prezzo, quando = barre[-1][1], barre[-1][0]+60
    if tick and tick.tempo > quando and tick.valuta in ("", r["valuta"]) and tick.tempo >= r["aperta"]+60:
        prezzo = tick.prezzo
    return prezzo


class Conto:
    def __init__(self, db):
        self.db = db
        prepara(db)

    # ------------------------------------------------------------ stato

    def stato(self, lettera):
        return self.db.execute("SELECT * FROM conto_stato WHERE conto=?", (lettera,)).fetchone()

    def aperte(self, lettera):
        return self.db.execute("SELECT * FROM conto_operazioni WHERE conto=? AND stato='aperta' ORDER BY aperta",
                               (lettera,)).fetchall()

    def valore(self, lettera, prezzi, tick=None):
        """Contanti piu' posizioni aperte ai prezzi correnti (prezzo d'ingresso se ignoto)."""
        tick = tick or {}
        totale = self.stato(lettera)["cassa"]
        for r in self.aperte(lettera):
            prezzo = prezzo_corrente(r, prezzi, tick.get(r["simbolo"])) or r["prezzo_in"]
            totale += r["importo"]*prezzo/r["prezzo_in"]
        return totale

    def _chiudi(self, r, ora, lordo, motivo, quando=None):
        spese = costi(r["importo"], r["valuta"])
        netto = r["importo"]*lordo - spese
        self.db.execute("""UPDATE conto_operazioni SET stato='chiusa', chiusa=?, prezzo_out=?, motivo=?, lordo=?,
            costi_eur=?, netto_eur=?, aggiornata=? WHERE id=?""",
            (quando or ora, r["prezzo_in"]*(1+lordo), motivo, lordo, spese, netto, ora, r["id"]))
        self.db.execute("UPDATE conto_stato SET cassa=cassa+?, aggiornato=? WHERE conto=?",
                        (r["importo"]*(1+lordo) - spese, ora, r["conto"]))
        return netto

    def _nuovo_giorno(self, lettera, ora, prezzi, tick):
        giorno = datetime.fromtimestamp(ora).date().isoformat()
        s = self.stato(lettera)
        if s["giorno"] != giorno:
            self.db.execute("UPDATE conto_stato SET giorno=?, inizio_giorno=?, fermo=NULL WHERE conto=?",
                            (giorno, self.valore(lettera, prezzi, tick), lettera))
        return giorno

    # ------------------------------------------------------------ ciclo

    def aggiorna(self, prezzi, ora, scambi=None, tick=None):
        """Chiude le posizioni secondo la loro regola e applica i limiti giornalieri.
        Ritorna (segnale_id, chiave, testo) per gli eventi da avvisare (limiti giornalieri)."""
        scambi, tick = scambi or {}, tick or {}
        eventi = []
        with self.db:
            for lettera, _, _ in CONTI:
                giorno = self._nuovo_giorno(lettera, ora, prezzi, tick)
                for r in self.aperte(lettera):
                    self._avanza(r, prezzi, ora, scambi.get(r["simbolo"], ()))
                eventi += self._limiti(lettera, giorno, prezzi, ora, tick)
                self.db.execute("INSERT OR REPLACE INTO conto_storia VALUES(?,?,?)",
                                (lettera, giorno, self.valore(lettera, prezzi, tick)))
        return eventi

    def _avanza(self, r, prezzi, ora, scambi):
        p = prezzi.get(r["simbolo"])
        if not p or p.fine != r["fine"] or p.valuta != r["valuta"]:
            if ora > r["fine"]+3600:
                # Senza dati il capitale non puo' restare bloccato: rientra al prezzo d'ingresso.
                self._chiudi(r, ora, 0.0, "dati assenti: rientro al prezzo d'ingresso")
            return
        barre = seduta(p)
        i = next((k for k, b in enumerate(barre) if b[0] == r["aperta"]), None)
        if i is None:
            if ora > r["fine"]+3600 or (barre and barre[-1][0] > r["aperta"]+LACUNA):
                self._chiudi(r, ora, 0.0, "barra d'ingresso assente: rientro al prezzo d'ingresso")
            return
        esito = uscite.percorri(barre, i, r["fine"], STRATEGIE[STRATEGIA[r["conto"]]], LACUNA)
        if esito["stato"] == "aperta":
            esito = Portafogli._da_scambi(esito, r, scambi)
        if esito["stato"] == "chiusa":
            self._chiudi(r, ora, esito["rendimento"], esito["motivo"], esito["ora"]+60)
        elif esito["stato"] == "incompleta" or ora > r["fine"]+3600:
            ultimo = barre[-1][1] if barre else r["prezzo_in"]
            self._chiudi(r, ora, ultimo/r["prezzo_in"]-1, "dati incompleti: chiusa all'ultimo prezzo noto")
        else:
            self.db.execute("UPDATE conto_operazioni SET lordo=?, aggiornata=? WHERE id=?",
                            (esito["rendimento"], ora, r["id"]))

    def _limiti(self, lettera, giorno, prezzi, ora, tick):
        s = self.stato(lettera)
        if s["fermo"] or not s["inizio_giorno"]:
            return []
        valore = self.valore(lettera, prezzi, tick)
        variazione = valore/s["inizio_giorno"]-1
        aperte = self.aperte(lettera)
        if variazione >= OBIETTIVO_GIORNO:
            for r in aperte:
                prezzo = prezzo_corrente(r, prezzi, tick.get(r["simbolo"])) or r["prezzo_in"]
                self._chiudi(r, ora, prezzo/r["prezzo_in"]-1, "obiettivo giornaliero del conto +5%")
            motivo = f"obiettivo giornaliero +{OBIETTIVO_GIORNO:.0%} raggiunto"
        elif variazione <= -PERDITA_GIORNO:
            motivo = f"perdita giornaliera −{PERDITA_GIORNO:.0%}: niente nuovi ingressi oggi"
        else:
            return []
        self.db.execute("UPDATE conto_stato SET fermo=? WHERE conto=?", (motivo, lettera))
        ultimo = self.db.execute("SELECT segnale_id FROM conto_operazioni WHERE conto=? ORDER BY id DESC LIMIT 1",
                                 (lettera,)).fetchone()
        if not ultimo:
            return []
        testo = (f"Conto {nome_conto(lettera)} · {motivo} · valore {self.valore(lettera, prezzi, tick):.2f} € "
                 f"({variazione:+.2%} oggi)")
        return [(ultimo[0], f"conto {lettera} {giorno}", testo)]

    def apri(self, ora, prezzi, tick=None):
        """Decide per ogni conto sui segnali avvisati che hanno appena un prezzo d'ingresso."""
        tick = tick or {}
        segnali = self.db.execute("""SELECT * FROM segnali WHERE barra_entrata IS NOT NULL AND entrata>0
            AND avvisato=1 AND regola<>? AND fine>? ORDER BY barra_entrata, COALESCE(punteggio,0) DESC, id""",
            (REGOLA_MOMENTUM, ora)).fetchall()
        with self.db:
            for lettera, _, _ in CONTI:
                giorno = self._nuovo_giorno(lettera, ora, prezzi, tick)
                for s in segnali:
                    if self.db.execute("SELECT 1 FROM conto_operazioni WHERE conto=? AND segnale_id=?",
                                       (lettera, s["id"])).fetchone():
                        continue
                    self._decidi(lettera, s, giorno, prezzi, ora, tick)

    def _decidi(self, lettera, s, giorno, prezzi, ora, tick):
        stato, aperte = self.stato(lettera), self.aperte(lettera)
        motivo, importo = None, 0.0
        punti = s["punteggio"] if "punteggio" in s.keys() and s["punteggio"] is not None else 0
        if stato["fermo"]:
            motivo = "conto fermo oggi: " + stato["fermo"]
        elif METODO[lettera] == "selettivo" and punti < SOGLIA_SELETTIVO:
            motivo = f"punteggio {punti:.0f} sotto {SOGLIA_SELETTIVO}"
        elif any(r["simbolo"] == s["simbolo"] for r in aperte):
            motivo = "titolo già in portafoglio"
        elif len(aperte) >= POSTI:
            motivo = f"{POSTI} posizioni già aperte"
        else:
            importo = min(stato["cassa"], self.valore(lettera, prezzi, tick)/POSTI)
            if importo < IMPORTO_MINIMO:
                motivo = "contanti insufficienti"
        self.db.execute("""INSERT INTO conto_operazioni(conto,segnale_id,giorno,simbolo,valuta,aperta,fine,prezzo_in,
            importo,stato,motivo,aggiornata) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (lettera, s["id"], giorno, s["simbolo"], s["valuta"], s["barra_entrata"], s["fine"], s["entrata"],
             0.0 if motivo else importo, "saltata" if motivo else "aperta", motivo, ora))
        if not motivo:
            self.db.execute("UPDATE conto_stato SET cassa=cassa-? WHERE conto=?", (importo, lettera))

    # ------------------------------------------------------------ testi e report

    def riepilogo(self, lettera, da=None, a=None, prezzi=None):
        sql, par = "SELECT * FROM conto_operazioni WHERE conto=?", [lettera]
        if da:
            sql += " AND giorno>=?"
            par.append(da)
        if a:
            sql += " AND giorno<=?"
            par.append(a)
        righe = self.db.execute(sql, par).fetchall()
        chiuse = [r for r in righe if r["stato"] == "chiusa"]
        return dict(valore=self.valore(lettera, prezzi or {}), chiuse=len(chiuse),
                    vinte=sum(r["netto_eur"] > 0 for r in chiuse), netto=sum(r["netto_eur"] for r in chiuse),
                    aperte=sum(r["stato"] == "aperta" for r in righe), saltate=sum(r["stato"] == "saltata" for r in righe),
                    fermo=self.stato(lettera)["fermo"])

    def righe(self, da=None, a=None, prezzi=None, metodo=None):
        out = []
        for lettera, _, m in CONTI:
            if metodo and m != metodo:
                continue
            x = self.riepilogo(lettera, da, a, prezzi)
            riga = (f'{NOMI_BREVI[STRATEGIA[lettera]]}: valore {x["valore"]:.2f} € ({x["valore"]/CAPITALE-1:+.2%} dall\'inizio) · '
                    f'{x["chiuse"]} chiuse ({x["vinte"]} in utile, {x["netto"]:+.2f} €) · {x["aperte"]} aperte · '
                    f'{x["saltate"]} segnali saltati')
            if x["fermo"]:
                riga += f' · {x["fermo"]}'
            out.append(riga)
        return out

    def testo(self, ora, prezzi=None):
        oggi = datetime.fromtimestamp(ora).date().isoformat()
        t = [f"CONTO UNICO · {CAPITALE:.0f} € iniziali che si reinvestono · {POSTI} posizioni da un terzo · "
             f"stop giornaliero −{PERDITA_GIORNO:.0%} / +{OBIETTIVO_GIORNO:.0%} · solo segnali avvisati"]
        t.append("Primi arrivati (entra finché ci sono posti):")
        t += ["  " + x for x in self.righe(prezzi=prezzi, metodo="primi")]
        t.append(f"Selettivo (entra solo con punteggio ≥ {SOGLIA_SELETTIVO}):")
        t += ["  " + x for x in self.righe(prezzi=prezzi, metodo="selettivo")]
        oggi_righe = self.db.execute("""SELECT conto, simbolo, stato, motivo, importo, netto_eur FROM conto_operazioni
            WHERE giorno=? ORDER BY id""", (oggi,)).fetchall()
        if oggi_righe:
            t.append("Oggi:")
            for lettera, _, _ in CONTI:
                rr = [r for r in oggi_righe if r["conto"] == lettera]
                if rr:
                    t.append(f"  {lettera} · " + " · ".join(
                        f'{r["simbolo"]} {r["stato"]}' + (f' {r["netto_eur"]:+.2f} €' if r["netto_eur"] is not None else "")
                        + (f' ({r["importo"]:.0f} €)' if r["stato"] == "aperta" else "")
                        for r in rr))
        t.append("Simulazione: nessun ordine inviato, i prezzi eseguibili possono essere diversi.")
        return "\n".join(t)

    def report_mensile(self, anno, mese):
        """(testo, png) del mese indicato."""
        da = f"{anno:04d}-{mese:02d}-01"
        a = f"{anno+(mese == 12):04d}-{(mese % 12)+1:02d}-01"
        t = [f"CONTO UNICO · mese {mese:02d}/{anno}"]
        serie = {}
        for lettera, _, _ in CONTI:
            storia = self.db.execute("SELECT giorno, valore FROM conto_storia WHERE conto=? AND giorno<? ORDER BY giorno",
                                     (lettera, a)).fetchall()
            prima = [v for g, v in storia if g < da]
            del_mese = [(g, v) for g, v in storia if g >= da]
            if not del_mese:
                continue
            inizio = prima[-1] if prima else CAPITALE
            fine = del_mese[-1][1]
            x = self.riepilogo(lettera, da, None)
            t.append(f'{nome_conto(lettera)}: da {inizio:.2f} € a {fine:.2f} € ({fine/inizio-1:+.2%}) · '
                     f'{x["chiuse"]} operazioni · {x["saltate"]} segnali saltati')
            serie[lettera] = [(None, inizio)] + del_mese
        if not serie:
            t.append("Nessun movimento nel mese.")
            return "\n".join(t), None
        return "\n".join(t), self.grafico(serie, f"{mese:02d}/{anno}")

    def grafico(self, serie, titolo):
        try:
            from matplotlib.figure import Figure
            from matplotlib.backends.backend_agg import FigureCanvasAgg
        except ImportError:
            return None
        fig = Figure(figsize=(8, 4.5), dpi=130, facecolor="white")
        FigureCanvasAgg(fig)
        ax = fig.subplots()
        colori = dict(zip(LETTERE, ("#204b84", "#b5651d", "#2e7d32", "#7b3f99")))
        for lettera in serie:
            valori = [v for _, v in serie[lettera]]
            selettivo = METODO[lettera] == "selettivo"
            ax.plot(range(len(valori)), valori, marker="o", markersize=3, color=colori[STRATEGIA[lettera]],
                    linestyle="--" if selettivo else "-", label=f"{nome_conto(lettera)} ({valori[-1]:.0f} €)")
        ax.axhline(CAPITALE, color="#5b6673", linewidth=1)
        ax.set_title(f"Conto unico · {titolo}")
        ax.set_xlabel("Giorni")
        ax.set_ylabel("Valore del conto (€)")
        ax.grid(alpha=.2)
        ax.legend(fontsize=8, loc="best")
        fig.tight_layout()
        buf = io.BytesIO()
        fig.savefig(buf, format="png")
        return buf.getvalue()
