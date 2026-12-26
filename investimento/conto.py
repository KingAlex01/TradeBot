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

Conti di prova, aggiunti il 24/12/2026 e partiti da 1000 € quel giorno (i conti sopra restano
identici, cosi' il confronto non si rompe). Usano i segnali dei «primi arrivati»:
- E · stop piu' largo: +5% / −2,5% invece di −1%, che esce spesso su oscillazioni normali;
- F · piu' giorni: la posizione resta aperta anche di notte, fino a 10 sedute. Soglia −3%; dopo +3%
  la soglia sale al prezzo d'ingresso e poi segue il massimo a 3% di distanza. All'obiettivo
  giornaliero del conto smette di entrare ma non chiude;
- G · meta' conto: come A, ma 2 posizioni da meta' conto invece di 3 da un terzo;
- H · A + interessi: come A, e i contanti fermi rendono il TASSO_CONTANTI annuo, giorno per giorno;
- I · A + ETF giorno per giorno: come A, ma ogni mattina all'apertura di Xetra i contanti oltre la
  riserva di un posto vanno nell'ETF; quando arriva un segnale e mancano contanti vende l'ETF che
  serve, se Xetra e' aperta (9:00–17:30), altrimenti usa i contanti che ci sono;
- J · A + ETF settimana per settimana: come I, ma ricompra l'ETF solo il primo giorno di borsa
  della settimana; i contanti tornati dalle posizioni restano fermi fino al lunedi' dopo;
- ETF fermo: 1000 € nell'ETF e basta, il riferimento da battere.
L'ETF e' Vanguard FTSE All-World UCITS ad accumulazione su Xetra (VWCE.DE, in euro): tutto il mondo
in un solo strumento. Costo stimato: 0,05% di spread per lato, nessuna commissione su Trading 212.

Prezzi d'ingresso, uscite, controllo sugli scambi in diretta e costi sono quelli dei portafogli
virtuali. I portafogli continuano a misurare ogni segnale con 1000 euro; il conto mostra cosa
farebbe un capitale vero. Nessun ordine viene inviato. Con OPERA_IN_USD accesa (portafogli.py) le
posizioni in USD non pagano il cambio: i dollari si considerano gia' sul conto multivaluta.
"""
import io
from dataclasses import dataclass
from datetime import date, datetime

import uscite
from diario import NOTA_CIECA
from momentum import REGOLA_MOMENTUM
from portafogli import (FX_PER_LATO, LACUNA, LETTERE, NOMI_BREVI, STRATEGIE, Portafogli, costi, opera_in_usd,
                        seduta)

CAPITALE = 1000.0
POSTI = 3
PERDITA_GIORNO = 0.02
OBIETTIVO_GIORNO = 0.05
IMPORTO_MINIMO = 10.0
SOGLIA_SELETTIVO = 65
ETF = "VWCE.DE"
SPREAD_ETF = 0.0005          # per lato
TASSO_CONTANTI = 0.025       # annuo sui contanti fermi: Trading 212 paga circa 2,5–2,8%, da verificare nell'app
GIORNI_SENZA_DATI = 5        # posizione su piu' giorni senza prezzi per tanto: chiusa all'ultimo prezzo noto
INIZIO_PROVE = "24/12/2026"

STOP_LARGO = uscite.Uscita("+5% / −2,5%", "fissa", 0.05, 0.025)
PIU_GIORNI = uscite.Uscita("trailing su più giorni (−3%, insegue a 3% dopo +3%)", "trailing", 0.0, 0.03,
                           attivazione=0.03, distanza=0.03)


@dataclass(frozen=True)
class Profilo:
    chiave: str
    nome: str
    uscita: uscite.Uscita
    gruppo: str = "primi"     # "primi", "selettivo" o "prove"
    selettivo: bool = False
    posti: int = POSTI
    sedute: int = 1           # oltre 1 la posizione resta aperta anche di notte
    parcheggio: str = ""      # "", "interessi", "etf giorno", "etf settimana", "etf fermo"
    colore: str = "#204b84"
    tratto: str = "-"


COLORI = dict(zip(LETTERE, ("#204b84", "#b5651d", "#2e7d32", "#7b3f99")))
PROFILI = {}
for _l in LETTERE:
    PROFILI[_l] = Profilo(_l, NOMI_BREVI[_l] + " · primi arrivati", STRATEGIE[_l], colore=COLORI[_l])
for _l in LETTERE:
    PROFILI[f"{_l} sel"] = Profilo(f"{_l} sel", NOMI_BREVI[_l] + " · selettivo", STRATEGIE[_l], "selettivo", True,
                                   colore=COLORI[_l], tratto="--")
for _p in (
    Profilo("E", "E · stop largo +5% / −2,5%", STOP_LARGO, "prove", colore="#c62828", tratto=":"),
    Profilo("F", "F · più giorni (trailing 3%, max 10 sedute)", PIU_GIORNI, "prove", sedute=10,
            colore="#00838f", tratto=":"),
    Profilo("G", "G · metà conto (2 posti)", uscite.ATTUALE, "prove", posti=2, colore="#6d4c41", tratto=":"),
    Profilo("H", "H · A + interessi sui contanti", uscite.ATTUALE, "prove", parcheggio="interessi",
            colore="#9e9d24", tratto=":"),
    Profilo("I", "I · A + ETF giorno per giorno", uscite.ATTUALE, "prove", parcheggio="etf giorno",
            colore="#ad1457", tratto=":"),
    Profilo("J", "J · A + ETF settimana per settimana", uscite.ATTUALE, "prove", parcheggio="etf settimana",
            colore="#283593", tratto=":"),
    Profilo("ETF", "ETF fermo (VWCE, riferimento)", uscite.ATTUALE, "prove", parcheggio="etf fermo",
            colore="#000000", tratto="-"),
):
    PROFILI[_p.chiave] = _p
del _l, _p
CONTI = tuple(PROFILI)


def nome_conto(chiave):
    return PROFILI[chiave].nome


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
        for tabella, colonne in (("conto_stato", ("etf REAL DEFAULT 0", "etf_prezzo REAL", "etf_acquisto TEXT",
                                                  "interessi REAL DEFAULT 0")),
                                 ("conto_operazioni", ("massimo REAL", "ultimo REAL", "ultima_barra REAL",
                                                       "sedute INTEGER", "fine_corrente REAL"))):
            presenti = {r[1] for r in db.execute(f"PRAGMA table_info({tabella})")}
            for c in colonne:
                if c.split()[0] not in presenti:
                    db.execute(f"ALTER TABLE {tabella} ADD COLUMN {c}")
        for chiave in CONTI:
            db.execute("INSERT OR IGNORE INTO conto_stato(conto, cassa) VALUES(?,?)", (chiave, CAPITALE))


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


def prezzo_lungo(r, prezzi, tick=None):
    """Come prezzo_corrente per una posizione su piu' giorni: vale anche una seduta successiva."""
    p = prezzi.get(r["simbolo"])
    prezzo, quando = r["ultimo"], r["ultima_barra"] or 0
    if p and p.valuta == r["valuta"]:
        barre = [b for b in seduta(p) if b[0] >= r["aperta"]]
        if barre and barre[-1][0] >= quando:
            prezzo, quando = barre[-1][1], barre[-1][0]+60
    if tick and tick.tempo > quando and tick.valuta in ("", r["valuta"]) and tick.tempo >= r["aperta"]+60:
        prezzo = tick.prezzo
    return prezzo


def quota_etf(prezzi, ora):
    """(ultimo prezzo dell'ETF o None, True se Xetra e' aperta e il prezzo e' recente)."""
    p = prezzi.get(ETF)
    if not p or not p.barre or p.valuta != "EUR":
        return None, False
    t, prezzo = p.barre[-1][:2]
    return prezzo, p.inizio <= ora < p.fine-uscite.MARGINE_FINE and ora-t <= 300


def livello_trailing(u, entrata, massimo):
    soglia = entrata*(1-u.sotto)
    if massimo >= entrata*(1+u.attivazione):
        soglia = max(soglia, entrata, massimo*(1-u.distanza))
    return soglia


class Conto:
    def __init__(self, db):
        self.db = db
        prepara(db)

    # ------------------------------------------------------------ stato

    def stato(self, chiave):
        return self.db.execute("SELECT * FROM conto_stato WHERE conto=?", (chiave,)).fetchone()

    def aperte(self, chiave):
        return self.db.execute("SELECT * FROM conto_operazioni WHERE conto=? AND stato='aperta' ORDER BY aperta",
                               (chiave,)).fetchall()

    def in_etf(self, chiave, prezzi=None, ora=None):
        s = self.stato(chiave)
        if not s["etf"]:
            return 0.0
        prezzo = quota_etf(prezzi or {}, ora or 0)[0] or s["etf_prezzo"]
        return s["etf"]*prezzo if prezzo else 0.0

    def valore(self, chiave, prezzi, tick=None):
        """Contanti, ETF e posizioni aperte ai prezzi correnti (prezzo d'ingresso se ignoto)."""
        tick = tick or {}
        lungo = PROFILI[chiave].sedute > 1
        totale = self.stato(chiave)["cassa"] + self.in_etf(chiave, prezzi)
        for r in self.aperte(chiave):
            stima = prezzo_lungo if lungo else prezzo_corrente
            prezzo = stima(r, prezzi, tick.get(r["simbolo"])) or r["prezzo_in"]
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

    def _nuovo_giorno(self, chiave, ora, prezzi, tick):
        giorno = datetime.fromtimestamp(ora).date().isoformat()
        s = self.stato(chiave)
        if s["giorno"] != giorno:
            if PROFILI[chiave].parcheggio == "interessi" and s["giorno"]:
                giorni = (date.fromisoformat(giorno)-date.fromisoformat(s["giorno"])).days
                interessi = s["cassa"]*TASSO_CONTANTI*giorni/365
                self.db.execute("UPDATE conto_stato SET cassa=cassa+?, interessi=interessi+? WHERE conto=?",
                                (interessi, interessi, chiave))
            self.db.execute("UPDATE conto_stato SET giorno=?, inizio_giorno=?, fermo=NULL WHERE conto=?",
                            (giorno, self.valore(chiave, prezzi, tick), chiave))
        return giorno

    # ------------------------------------------------------------ ETF

    def _parcheggia(self, chiave, prezzi, ora, giorno):
        """Compra l'ETF con i contanti oltre la riserva di un posto, una volta per periodo."""
        prof = PROFILI[chiave]
        if not prof.parcheggio.startswith("etf"):
            return
        prezzo, aperta = quota_etf(prezzi, ora)
        if prezzo:
            self.db.execute("UPDATE conto_stato SET etf_prezzo=? WHERE conto=?", (prezzo, chiave))
        if not aperta:
            return
        if prof.parcheggio == "etf settimana":
            anno, settimana, _ = date.fromisoformat(giorno).isocalendar()
            periodo = f"{anno}-W{settimana:02d}"
        elif prof.parcheggio == "etf fermo":
            periodo = "sempre"
        else:
            periodo = giorno
        s = self.stato(chiave)
        if s["etf_acquisto"] == periodo:
            return
        riserva = 0.0 if prof.parcheggio == "etf fermo" else self.valore(chiave, prezzi)/prof.posti
        spesa = s["cassa"]-riserva
        if spesa >= IMPORTO_MINIMO:
            self.db.execute("UPDATE conto_stato SET cassa=cassa-?, etf=etf+? WHERE conto=?",
                            (spesa, spesa*(1-SPREAD_ETF)/prezzo, chiave))
        self.db.execute("UPDATE conto_stato SET etf_acquisto=? WHERE conto=?", (periodo, chiave))

    def _vendi_etf(self, chiave, euro, prezzi, ora):
        """Vende ETF per ottenere circa `euro` di contanti, se Xetra e' aperta."""
        prezzo, aperta = quota_etf(prezzi, ora)
        s = self.stato(chiave)
        if not aperta or not s["etf"] or euro <= 0:
            return
        quote = min(s["etf"], euro/(prezzo*(1-SPREAD_ETF)))
        self.db.execute("UPDATE conto_stato SET cassa=cassa+?, etf=etf-? WHERE conto=?",
                        (quote*prezzo*(1-SPREAD_ETF), quote, chiave))

    # ------------------------------------------------------------ ciclo

    def aggiorna(self, prezzi, ora, scambi=None, tick=None):
        """Chiude le posizioni secondo la loro regola e applica i limiti giornalieri.
        Ritorna (segnale_id, chiave, testo) per gli eventi da avvisare (limiti giornalieri)."""
        scambi, tick = scambi or {}, tick or {}
        eventi = []
        with self.db:
            for chiave, prof in PROFILI.items():
                giorno = self._nuovo_giorno(chiave, ora, prezzi, tick)
                for r in self.aperte(chiave):
                    if prof.sedute > 1:
                        self._avanza_lungo(r, prof, prezzi, ora, scambi.get(r["simbolo"], ()))
                    else:
                        self._avanza(r, prof, prezzi, ora, scambi.get(r["simbolo"], ()))
                if prof.parcheggio != "etf fermo":
                    eventi += self._limiti(chiave, giorno, prezzi, ora, tick)
                self._parcheggia(chiave, prezzi, ora, giorno)
                self.db.execute("INSERT OR REPLACE INTO conto_storia VALUES(?,?,?)",
                                (chiave, giorno, self.valore(chiave, prezzi, tick)))
        return eventi

    def _avanza(self, r, prof, prezzi, ora, scambi):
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
        esito = uscite.percorri(barre, i, r["fine"], prof.uscita, LACUNA)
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

    def _avanza_lungo(self, r, prof, prezzi, ora, scambi):
        """Posizione su piu' sedute: soglia mobile sulle chiusure di minuto e sugli scambi in diretta.
        Un'apertura sotto la soglia chiude al primo prezzo della seduta, come farebbe un ordine."""
        u, entrata = prof.uscita, r["prezzo_in"]
        massimo = r["massimo"] or entrata
        ultima = r["ultima_barra"] or r["aperta"]
        sedute, fine = r["sedute"] or 1, r["fine_corrente"] or r["fine"]
        ultimo = r["ultimo"] or entrata
        p = prezzi.get(r["simbolo"])
        barre = [b for b in seduta(p) if b[0] > ultima] if p and p.valuta == r["valuta"] else []
        if barre and p.fine > fine:
            sedute, fine = sedute+1, p.fine
        for t, prezzo, _ in barre:
            massimo = max(massimo, prezzo)
            soglia = livello_trailing(u, entrata, massimo)
            ultima, ultimo = t, prezzo
            if prezzo <= soglia:
                motivo = "soglia mobile" if soglia >= entrata else "soglia"
                self._chiudi(r, ora, prezzo/entrata-1, motivo, t+60)
                return
            if sedute >= prof.sedute and t+60 >= fine-uscite.MARGINE_FINE:
                self._chiudi(r, ora, prezzo/entrata-1, f"fine delle {prof.sedute} sedute", t+60)
                return
        soglia = livello_trailing(u, entrata, massimo)
        for t, prezzo, valuta in sorted(scambi):
            if t < ultima+60 or t < r["aperta"]+60 or (valuta and valuta != r["valuta"]):
                continue
            if p and t >= p.fine-uscite.MARGINE_FINE:
                continue
            if prezzo <= soglia:
                motivo = ("soglia mobile" if soglia >= entrata else "soglia") + " (scambio)"
                self._chiudi(r, ora, prezzo/entrata-1, motivo, t)
                return
        if sedute >= prof.sedute and ora > fine+3600:
            self._chiudi(r, ora, ultimo/entrata-1, f"fine delle {prof.sedute} sedute: ultimo prezzo noto")
            return
        if ora > ultima+GIORNI_SENZA_DATI*86400:
            self._chiudi(r, ora, ultimo/entrata-1, "dati assenti: chiusa all'ultimo prezzo noto")
            return
        self.db.execute("""UPDATE conto_operazioni SET massimo=?, ultimo=?, ultima_barra=?, sedute=?,
            fine_corrente=?, lordo=?, aggiornata=? WHERE id=?""",
            (massimo, ultimo, ultima, sedute, fine, ultimo/entrata-1, ora, r["id"]))

    def _limiti(self, chiave, giorno, prezzi, ora, tick):
        s = self.stato(chiave)
        if s["fermo"] or not s["inizio_giorno"]:
            return []
        valore = self.valore(chiave, prezzi, tick)
        variazione = valore/s["inizio_giorno"]-1
        aperte = self.aperte(chiave)
        lungo = PROFILI[chiave].sedute > 1
        if variazione >= OBIETTIVO_GIORNO:
            if lungo:
                motivo = f"obiettivo giornaliero +{OBIETTIVO_GIORNO:.0%} raggiunto: niente nuovi ingressi oggi"
            else:
                for r in aperte:
                    prezzo = prezzo_corrente(r, prezzi, tick.get(r["simbolo"])) or r["prezzo_in"]
                    self._chiudi(r, ora, prezzo/r["prezzo_in"]-1, "obiettivo giornaliero del conto +5%")
                motivo = f"obiettivo giornaliero +{OBIETTIVO_GIORNO:.0%} raggiunto"
        elif variazione <= -PERDITA_GIORNO:
            motivo = f"perdita giornaliera −{PERDITA_GIORNO:.0%}: niente nuovi ingressi oggi"
        else:
            return []
        self.db.execute("UPDATE conto_stato SET fermo=? WHERE conto=?", (motivo, chiave))
        ultimo = self.db.execute("SELECT segnale_id FROM conto_operazioni WHERE conto=? ORDER BY id DESC LIMIT 1",
                                 (chiave,)).fetchone()
        if not ultimo:
            return []
        testo = (f"Conto {nome_conto(chiave)} · {motivo} · valore {self.valore(chiave, prezzi, tick):.2f} € "
                 f"({variazione:+.2%} oggi)")
        return [(ultimo[0], f"conto {chiave} {giorno}", testo)]

    def apri(self, ora, prezzi, tick=None):
        """Decide per ogni conto sui segnali avvisati che hanno appena un prezzo d'ingresso."""
        tick = tick or {}
        segnali = self.db.execute("""SELECT * FROM segnali WHERE barra_entrata IS NOT NULL AND entrata>0
            AND avvisato=1 AND regola<>? AND fine>? ORDER BY barra_entrata, COALESCE(punteggio,0) DESC, id""",
            (REGOLA_MOMENTUM, ora)).fetchall()
        with self.db:
            for chiave, prof in PROFILI.items():
                if prof.parcheggio == "etf fermo":
                    continue
                giorno = self._nuovo_giorno(chiave, ora, prezzi, tick)
                for s in segnali:
                    if self.db.execute("SELECT 1 FROM conto_operazioni WHERE conto=? AND segnale_id=?",
                                       (chiave, s["id"])).fetchone():
                        continue
                    self._decidi(chiave, s, giorno, prezzi, ora, tick)

    def _decidi(self, chiave, s, giorno, prezzi, ora, tick):
        prof = PROFILI[chiave]
        stato, aperte = self.stato(chiave), self.aperte(chiave)
        motivo, importo = None, 0.0
        punti = s["punteggio"] if "punteggio" in s.keys() and s["punteggio"] is not None else 0
        if stato["fermo"]:
            motivo = "conto fermo oggi: " + stato["fermo"]
        elif prof.selettivo and punti < SOGLIA_SELETTIVO:
            motivo = f"punteggio {punti:.0f} sotto {SOGLIA_SELETTIVO}"
        elif any(r["simbolo"] == s["simbolo"] for r in aperte):
            motivo = "titolo già in portafoglio"
        elif len(aperte) >= prof.posti:
            motivo = f"{prof.posti} posizioni già aperte"
        else:
            quota = self.valore(chiave, prezzi, tick)/prof.posti
            if stato["cassa"] < quota and prof.parcheggio.startswith("etf"):
                self._vendi_etf(chiave, quota-stato["cassa"], prezzi, ora)
                stato = self.stato(chiave)
            importo = min(stato["cassa"], quota)
            if importo < IMPORTO_MINIMO:
                motivo = "contanti insufficienti" + (" (Xetra chiusa, ETF non vendibile)" if stato["etf"] else "")
        self.db.execute("""INSERT INTO conto_operazioni(conto,segnale_id,giorno,simbolo,valuta,aperta,fine,prezzo_in,
            importo,stato,motivo,aggiornata) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (chiave, s["id"], giorno, s["simbolo"], s["valuta"], s["barra_entrata"], s["fine"], s["entrata"],
             0.0 if motivo else importo, "saltata" if motivo else "aperta", motivo, ora))
        if not motivo:
            self.db.execute("UPDATE conto_stato SET cassa=cassa-? WHERE conto=?", (importo, chiave))

    # ------------------------------------------------------------ testi e report

    def riepilogo(self, chiave, da=None, a=None, prezzi=None):
        sql, par = "SELECT * FROM conto_operazioni WHERE conto=?", [chiave]
        if da:
            sql += " AND giorno>=?"
            par.append(da)
        if a:
            sql += " AND giorno<=?"
            par.append(a)
        righe = self.db.execute(sql, par).fetchall()
        chiuse = [r for r in righe if r["stato"] == "chiusa"]
        s = self.stato(chiave)
        return dict(valore=self.valore(chiave, prezzi or {}), chiuse=len(chiuse),
                    vinte=sum(r["netto_eur"] > 0 for r in chiuse), netto=sum(r["netto_eur"] for r in chiuse),
                    aperte=sum(r["stato"] == "aperta" for r in righe), saltate=sum(r["stato"] == "saltata" for r in righe),
                    fermo=s["fermo"], etf=self.in_etf(chiave, prezzi), interessi=s["interessi"] or 0.0)

    def righe(self, da=None, a=None, prezzi=None, gruppo=None, metodo=None):
        gruppo = gruppo or metodo
        out = []
        for chiave, prof in PROFILI.items():
            if gruppo and prof.gruppo != gruppo:
                continue
            x = self.riepilogo(chiave, da, a, prezzi)
            nome = prof.nome if prof.gruppo == "prove" else NOMI_BREVI[chiave.split()[0]]
            riga = f'{nome}: valore {x["valore"]:.2f} € ({x["valore"]/CAPITALE-1:+.2%} dall\'inizio)'
            if prof.parcheggio != "etf fermo":
                riga += (f' · {x["chiuse"]} chiuse ({x["vinte"]} in utile, {x["netto"]:+.2f} €) · {x["aperte"]} aperte · '
                         f'{x["saltate"]} segnali saltati')
            if x["etf"]:
                riga += f' · {x["etf"]:.0f} € in ETF'
            if x["interessi"]:
                riga += f' · interessi {x["interessi"]:+.2f} €'
            if x["fermo"]:
                riga += f' · {x["fermo"]}'
            out.append(riga)
        return out

    def testo(self, ora, prezzi=None):
        oggi = datetime.fromtimestamp(ora).date().isoformat()
        t = [f"CONTO UNICO · {CAPITALE:.0f} € iniziali che si reinvestono · {POSTI} posizioni da un terzo · "
             f"stop giornaliero −{PERDITA_GIORNO:.0%} / +{OBIETTIVO_GIORNO:.0%} · solo segnali avvisati"]
        t.append("Primi arrivati (entra finché ci sono posti):")
        t += ["  " + x for x in self.righe(prezzi=prezzi, gruppo="primi")]
        t.append(f"Selettivo (entra solo con punteggio ≥ {SOGLIA_SELETTIVO}):")
        t += ["  " + x for x in self.righe(prezzi=prezzi, gruppo="selettivo")]
        t.append(f"Prove dal {INIZIO_PROVE} (partono da {CAPITALE:.0f} €, segnali dei primi arrivati):")
        t += ["  " + x for x in self.righe(prezzi=prezzi, gruppo="prove")]
        oggi_righe = self.db.execute("""SELECT conto, simbolo, stato, motivo, importo, netto_eur FROM conto_operazioni
            WHERE giorno=? OR stato='aperta' ORDER BY id""", (oggi,)).fetchall()
        if oggi_righe:
            t.append("Oggi e posizioni aperte:")
            for chiave in CONTI:
                rr = [r for r in oggi_righe if r["conto"] == chiave]
                if rr:
                    t.append(f"  {chiave} · " + " · ".join(
                        f'{r["simbolo"]} {r["stato"]}' + (f' {r["netto_eur"]:+.2f} €' if r["netto_eur"] is not None else "")
                        + (f' ({r["importo"]:.0f} €)' if r["stato"] == "aperta" else "")
                        for r in rr))
        t.append(f"ETF: {ETF} (Vanguard FTSE All-World, Xetra). Interessi sui contanti al {TASSO_CONTANTI:.1%} annuo.")
        if opera_in_usd():
            t.append(f"Costi: si opera in USD (OPERA_IN_USD), nessun cambio sui titoli in dollari; "
                     f"{FX_PER_LATO:.2%} per lato sulle altre valute.")
        t.append("Simulazione: nessun ordine inviato, i prezzi eseguibili possono essere diversi.")
        return "\n".join(t)

    def conteggi(self, da=None, a=None):
        """Solo conteggi, per la modalita' cieca: niente valori, saldi, segnali saltati o confronti tra conti
        (i saltati dipendono dai limiti giornalieri, quindi dai risultati)."""
        sql, par = "SELECT COUNT(DISTINCT segnale_id) FROM conto_operazioni WHERE 1=1", []
        if da:
            sql += " AND giorno>=?"
            par.append(da)
        if a:
            sql += " AND giorno<?"
            par.append(a)
        segnali = self.db.execute(sql, par).fetchone()[0]
        aperte = self.db.execute("SELECT COUNT(*) FROM conto_operazioni WHERE stato='aperta'").fetchone()[0]
        return f"{segnali} segnali valutati dai conti · {aperte} posizioni aperte ora (somma sui conti)"

    def testo_cieco(self, ora):
        return "\n".join(["CONTO UNICO · modalità cieca", self.conteggi(), NOTA_CIECA])

    def report_mensile(self, anno, mese, cieca=False):
        """(testo, png) del mese indicato. cieca: solo conteggi, nessun grafico."""
        da = f"{anno:04d}-{mese:02d}-01"
        a = f"{anno+(mese == 12):04d}-{(mese % 12)+1:02d}-01"
        t = [f"CONTO UNICO · mese {mese:02d}/{anno}"]
        if cieca:
            t += [self.conteggi(da, a).split(" · ")[0], NOTA_CIECA]
            return "\n".join(t), None
        serie = {}
        for chiave in CONTI:
            storia = self.db.execute("SELECT giorno, valore FROM conto_storia WHERE conto=? AND giorno<? ORDER BY giorno",
                                     (chiave, a)).fetchall()
            prima = [v for g, v in storia if g < da]
            del_mese = [(g, v) for g, v in storia if g >= da]
            if not del_mese:
                continue
            inizio = prima[-1] if prima else CAPITALE
            fine = del_mese[-1][1]
            x = self.riepilogo(chiave, da, None)
            t.append(f'{nome_conto(chiave)}: da {inizio:.2f} € a {fine:.2f} € ({fine/inizio-1:+.2%}) · '
                     f'{x["chiuse"]} operazioni · {x["saltate"]} segnali saltati')
            serie[chiave] = [(None, inizio)] + del_mese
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
        fig = Figure(figsize=(9, 5.5), dpi=130, facecolor="white")
        FigureCanvasAgg(fig)
        ax = fig.subplots()
        for chiave in serie:
            prof = PROFILI[chiave]
            valori = [v for _, v in serie[chiave]]
            ax.plot(range(len(valori)), valori, marker="o", markersize=3, color=prof.colore,
                    linestyle=prof.tratto, label=f"{prof.nome} ({valori[-1]:.0f} €)")
        ax.axhline(CAPITALE, color="#5b6673", linewidth=1)
        ax.set_title(f"Conto unico · {titolo}")
        ax.set_xlabel("Giorni")
        ax.set_ylabel("Valore del conto (€)")
        ax.grid(alpha=.2)
        ax.legend(fontsize=6, loc="best", ncol=2)
        fig.tight_layout()
        buf = io.BytesIO()
        fig.savefig(buf, format="png")
        return buf.getvalue()
