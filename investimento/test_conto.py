import unittest
from datetime import datetime

import punteggio
from avvisi_telegram import prepara as prepara_telegram
from conto import CAPITALE, ETF, SPREAD_ETF, SOGLIA_SELETTIVO, TASSO_CONTANTI, Conto
from diario import Diario
from mercati import Prezzi
from portafogli import costi

INIZIO = int(datetime(2026, 12, 16, 15, 30).timestamp())
INIZIO -= INIZIO % 60
FINE = INIZIO + 390*60


def serie(chiusure):
    return [(INIZIO+i*60, c, 1000) for i, c in enumerate(chiusure)]


def piatta(n=40, prezzo=100.0):
    return [prezzo + (i % 2)*0.01 for i in range(n)]


class ContoTest(unittest.TestCase):
    def setUp(self):
        self.d = Diario(":memory:")
        self.db = self.d.db
        self.addCleanup(self.db.close)
        prepara_telegram(self.db)
        self.conto = Conto(self.db)
        self.prezzi = {}

    def segnale(self, simbolo, minuto=30, punti=70, avvisato=1, regola="Eventi annunciati", prezzo=100.0, fine=FINE):
        with self.db:
            return self.db.execute("""INSERT INTO segnali(giorno,simbolo,valuta,segnale,fine,prezzo,titolo,link,regola,
                avvisato,manuale,prova,entrata,barra_entrata,punteggio) VALUES('2026-12-16',?,'USD',?,?,?,?,'',?,?,
                'da valutare','in corso',?,?,?) RETURNING id""",
                (simbolo, INIZIO+minuto*60-30, fine, prezzo, f"titolo {simbolo} {minuto}", regola, avvisato, prezzo,
                 INIZIO+minuto*60, punti)).fetchone()[0]

    def quote(self, simbolo, chiusure):
        self.prezzi[simbolo] = Prezzi("USD", INIZIO, FINE, 0, serie(chiusure), chiusure[0])

    def operazioni(self, conto):
        return {r["simbolo"]: r for r in self.db.execute("SELECT * FROM conto_operazioni WHERE conto=?", (conto,))}

    def test_tre_posti_e_priorita_al_punteggio(self):
        for simbolo, punti in (("AAA", 70), ("BBB", 90), ("CCC", 50), ("DDD", 80)):
            self.segnale(simbolo, punti=punti)
            self.quote(simbolo, piatta())
        self.conto.apri(INIZIO+31*60, self.prezzi)
        primi = self.operazioni("A")
        self.assertEqual({s for s, r in primi.items() if r["stato"] == "aperta"}, {"BBB", "DDD", "AAA"})
        self.assertEqual(primi["CCC"]["motivo"], "3 posizioni già aperte")
        self.assertAlmostEqual(primi["BBB"]["importo"], CAPITALE/3)
        self.assertAlmostEqual(self.conto.stato("A")["cassa"], 0.0)
        selettivo = self.operazioni("A sel")
        self.assertEqual({s for s, r in selettivo.items() if r["stato"] == "aperta"}, {"BBB", "DDD", "AAA"})
        self.assertIn(f"sotto {SOGLIA_SELETTIVO}", selettivo["CCC"]["motivo"])

    def test_selettivo_salta_i_punteggi_bassi_anche_con_posti_liberi(self):
        self.segnale("LOW", punti=40)
        self.quote("LOW", piatta())
        self.conto.apri(INIZIO+31*60, self.prezzi)
        self.assertEqual(self.operazioni("A")["LOW"]["stato"], "aperta")
        self.assertEqual(self.operazioni("A sel")["LOW"]["stato"], "saltata")

    def test_stesso_titolo_momentum_e_non_avvisati(self):
        self.segnale("AAA")
        self.segnale("AAA", minuto=32)
        self.segnale("MOM", regola="Momentum senza notizia")
        self.segnale("REG", avvisato=0)
        for s in ("AAA", "MOM", "REG"):
            self.quote(s, piatta())
        self.conto.apri(INIZIO+33*60, self.prezzi)
        righe = self.db.execute("SELECT simbolo, stato, motivo FROM conto_operazioni WHERE conto='A' ORDER BY id").fetchall()
        self.assertEqual([tuple(r) for r in righe],
                         [("AAA", "aperta", None), ("AAA", "saltata", "titolo già in portafoglio")])

    def test_interesse_composto(self):
        self.segnale("AAA")
        self.quote("AAA", [100.0]*31 + [101, 102, 103, 104, 105.2])   # +5,2%: obiettivo della regola A
        self.conto.apri(INIZIO+31*60, self.prezzi)
        self.conto.aggiorna(self.prezzi, INIZIO+37*60)
        a = self.operazioni("A")["AAA"]
        self.assertEqual(a["stato"], "chiusa")
        atteso = CAPITALE + (CAPITALE/3)*0.052 - costi(CAPITALE/3, "USD")
        self.assertAlmostEqual(self.conto.stato("A")["cassa"], atteso)
        self.segnale("BBB", minuto=38)
        self.quote("BBB", piatta(45))
        self.conto.apri(INIZIO+39*60, self.prezzi)
        self.assertAlmostEqual(self.operazioni("A")["BBB"]["importo"], atteso/3)

    def test_obiettivo_giornaliero_chiude_tutto_e_ferma(self):
        for s in ("AAA", "BBB", "CCC"):
            self.segnale(s)
        self.conto.aggiorna(self.prezzi, INIZIO+30*60)          # fissa il valore d'inizio giornata
        for s in ("AAA", "BBB", "CCC"):
            self.quote(s, [100.0]*31 + [103.0])
        self.conto.apri(INIZIO+31*60, self.prezzi)
        for s in ("AAA", "BBB", "CCC"):
            self.quote(s, [100.0]*31 + [103.0, 104.5, 104.9])   # +4,9%: ogni posizione resta sotto il +5% della regola A
        eventi = self.conto.aggiorna(self.prezzi, INIZIO+34*60)
        # Tre posizioni da un terzo a +4,9% non bastano al +5% del conto: niente stop.
        self.assertEqual(eventi, [])
        tick = {"AAA": type("T", (), dict(tempo=INIZIO+34*60+10, prezzo=130.0, valuta="USD"))()}
        eventi = self.conto.aggiorna(self.prezzi, INIZIO+34*60+20, tick=tick)
        self.assertTrue(any("obiettivo giornaliero" in e[2] for e in eventi if e[1].startswith("conto A ")))
        self.assertEqual({r["stato"] for r in self.operazioni("A").values()}, {"chiusa"})
        self.segnale("DDD", minuto=36)
        self.quote("DDD", piatta(40))
        self.conto.apri(INIZIO+37*60, self.prezzi)
        self.assertTrue(self.operazioni("A")["DDD"]["motivo"].startswith("conto fermo oggi"))
        # Il giorno dopo il conto riparte.
        domani = INIZIO+86400
        self.conto.aggiorna({}, domani)
        self.assertIsNone(self.conto.stato("A")["fermo"])

    def test_perdita_giornaliera_blocca_i_nuovi_ingressi(self):
        for s in ("AAA", "BBB"):
            self.segnale(s)
        self.conto.aggiorna(self.prezzi, INIZIO+30*60)
        self.conto.apri(INIZIO+31*60, self.prezzi)
        for s in ("AAA", "BBB"):
            self.quote(s, [100.0]*31 + [99.6])
        # Scambi in diretta a -4% dopo l'ultima barra: la soglia della regola A li chiude li'.
        scambi = {s: [(INIZIO+32*60+5, 96.0, "USD")] for s in ("AAA", "BBB")}
        eventi = self.conto.aggiorna(self.prezzi, INIZIO+32*60+10, scambi=scambi)
        self.assertEqual(self.operazioni("A")["AAA"]["motivo"], "soglia (scambio)")
        self.assertTrue(any("perdita giornaliera" in e[2] for e in eventi if e[1].startswith("conto A ")))
        self.segnale("CCC", minuto=33)
        self.quote("CCC", piatta())
        self.conto.apri(INIZIO+34*60, self.prezzi)
        self.assertIn("perdita giornaliera", self.operazioni("A")["CCC"]["motivo"])

    def test_dati_assenti_rientro_al_prezzo_d_ingresso(self):
        self.segnale("AAA")
        self.quote("AAA", piatta())
        self.conto.apri(INIZIO+31*60, self.prezzi)
        self.conto.aggiorna({}, FINE+3601)
        a = self.operazioni("A")["AAA"]
        self.assertEqual((a["stato"], a["lordo"]), ("chiusa", 0.0))
        self.assertAlmostEqual(self.conto.stato("A")["cassa"], CAPITALE - costi(CAPITALE/3, "USD"))

    def test_testo_e_report(self):
        self.segnale("AAA")
        self.quote("AAA", piatta())
        self.conto.apri(INIZIO+31*60, self.prezzi)
        self.conto.aggiorna(self.prezzi, INIZIO+32*60)
        testo = self.conto.testo(INIZIO+32*60, self.prezzi)
        self.assertIn("CONTO UNICO", testo)
        self.assertIn("Primi arrivati", testo)
        self.assertIn("Selettivo (entra solo con punteggio ≥ 65)", testo)
        report, png = self.conto.report_mensile(2026, 12)
        self.assertIn("CONTO UNICO · mese 12/2026", report)
        self.assertTrue(png.startswith(b"\x89PNG"))


XETRA = INIZIO - 390*60      # 9:00, la seduta Xetra finisce alle 17:30 (INIZIO+120 minuti)


class ProveTest(ContoTest):
    """Conti di prova aggiunti il 24/12/2026: E, F, G, H, I, J ed ETF fermo."""

    def etf(self, ora, prezzo=100.0, giorno=0):
        inizio = XETRA + giorno*86400
        n = max(1, int((ora-inizio)//60))
        self.prezzi[ETF] = Prezzi("EUR", inizio, inizio+510*60, 0,
                                  [(inizio+i*60, prezzo, 0) for i in range(n)], prezzo)

    def test_stop_largo_resta_dove_a_esce(self):
        self.segnale("AAA")
        self.quote("AAA", [100.0]*31 + [99.5, 98.8, 100.5, 103, 105.2])
        self.conto.apri(INIZIO+31*60, self.prezzi)
        self.conto.aggiorna(self.prezzi, INIZIO+37*60)
        self.assertEqual(self.operazioni("A")["AAA"]["motivo"], "soglia")
        self.assertEqual(self.operazioni("E")["AAA"]["motivo"], "obiettivo")

    def test_meta_conto(self):
        self.segnale("AAA")
        self.quote("AAA", piatta())
        self.conto.apri(INIZIO+31*60, self.prezzi)
        self.assertAlmostEqual(self.operazioni("G")["AAA"]["importo"], CAPITALE/2)

    def test_piu_giorni_tiene_la_notte_e_segue_il_massimo(self):
        self.segnale("AAA")
        self.quote("AAA", [100.0]*31 + [101, 102.5, 104])
        self.conto.apri(INIZIO+31*60, self.prezzi)
        self.conto.aggiorna(self.prezzi, INIZIO+34*60)
        self.conto.aggiorna({}, FINE+7200)          # fine seduta senza dati: la posizione su piu' giorni resta
        f = self.operazioni("F")["AAA"]
        self.assertEqual((f["stato"], f["massimo"], f["sedute"]), ("aperta", 104, 1))
        self.assertEqual(self.operazioni("A")["AAA"]["stato"], "chiusa")
        domani = INIZIO+86400
        self.prezzi["AAA"] = Prezzi("USD", domani, FINE+86400, 0,
                                    [(domani, 103.5, 1000), (domani+60, 102.0, 1000), (domani+120, 100.5, 1000)], 104)
        self.conto.aggiorna(self.prezzi, domani+180)
        f = self.operazioni("F")["AAA"]
        self.assertEqual((f["stato"], f["motivo"]), ("chiusa", "soglia mobile"))
        self.assertAlmostEqual(f["lordo"], 0.005)    # 104 × 0,97 = 100,88: chiude a 100,5

    def test_interessi_sui_contanti(self):
        self.conto.aggiorna({}, INIZIO)
        self.conto.aggiorna({}, INIZIO+3*86400)
        self.assertAlmostEqual(self.conto.stato("H")["cassa"], CAPITALE*(1+TASSO_CONTANTI*3/365))
        self.assertAlmostEqual(self.conto.stato("A")["cassa"], CAPITALE)

    def test_etf_giorno_e_settimana(self):
        self.etf(XETRA+5*60)
        self.conto.aggiorna(self.prezzi, XETRA+5*60)
        quote = CAPITALE*2/3*(1-SPREAD_ETF)/100
        for chiave in ("I", "J"):
            s = self.conto.stato(chiave)
            self.assertAlmostEqual(s["cassa"], CAPITALE/3)
            self.assertAlmostEqual(s["etf"], quote)
        self.assertAlmostEqual(self.conto.stato("ETF")["etf"], CAPITALE*(1-SPREAD_ETF)/100)
        # Due segnali con Xetra aperta: il secondo vende l'ETF che serve.
        for s in ("AAA", "BBB"):
            self.segnale(s)
            self.quote(s, piatta())
        self.etf(INIZIO+31*60)
        self.conto.apri(INIZIO+31*60, self.prezzi)
        i = self.operazioni("I")
        self.assertEqual({r["stato"] for r in i.values()}, {"aperta"})
        valore = CAPITALE - CAPITALE*2/3*SPREAD_ETF
        self.assertAlmostEqual(i["BBB"]["importo"], valore/3, places=1)   # AAA vale gia' +0,01%
        self.assertLess(self.conto.stato("I")["etf"], quote)
        # Dopo la chiusura di Xetra l'ETF non si vende: senza contanti il segnale salta.
        self.segnale("CCC", minuto=150)
        self.quote("CCC", piatta(160))
        self.etf(INIZIO+151*60)
        self.conto.apri(INIZIO+151*60, self.prezzi)
        self.assertIn("Xetra chiusa", self.operazioni("I")["CCC"]["motivo"])
        # Il giorno dopo (stessa settimana) I ricompra l'ETF, J no.
        self.conto.aggiorna({}, FINE+3601)
        cassa_j = self.conto.stato("J")["cassa"]
        self.etf(XETRA+86400+5*60, giorno=1)
        self.conto.aggiorna(self.prezzi, XETRA+86400+5*60)
        self.assertAlmostEqual(self.conto.stato("J")["cassa"], cassa_j)
        s = self.conto.stato("I")
        self.assertAlmostEqual(s["cassa"], self.conto.valore("I", self.prezzi)/3, delta=0.1)   # meno lo spread dell'acquisto

    def test_testo_con_le_prove(self):
        testo = self.conto.testo(INIZIO, self.prezzi)
        self.assertIn("Prove dal", testo)
        self.assertIn("ETF fermo", testo)

    def test_volatilita_con_ingresso_nei_primi_minuti(self):
        import uscite
        barre = serie([100.0, 100.2, 99.9, 100.1] + [100 + (i % 3)*0.1 for i in range(30)])
        esito = uscite.percorri(barre, 3, FINE, uscite.VOLATILITA)
        self.assertEqual(esito["stato"], "aperta")
        self.assertIsNotNone(esito["soglia"])


class PunteggioTest(unittest.TestCase):
    def test_componenti(self):
        alto, parti = punteggio.calcola("Eventi annunciati", 3.5, 0.015, {"punteggio": 3},
                                        {"direzione": "positiva", "rilevanza": 3}, True, 0, 4*3600)
        self.assertEqual(alto, 25+25+10+10+15+9+5)
        basso, _ = punteggio.calcola("Eventi riconosciuti da Groq", 1.6, 0.05, {"punteggio": -2},
                                     {"direzione": "negativa", "rilevanza": 1}, False, 0, 1800)
        self.assertEqual(basso, 0)
        medio, parti = punteggio.calcola("Eventi annunciati", 2.0, 0.01, None, None, False, None, None)
        self.assertEqual(medio, 25+12+10)
        self.assertIn("Punteggio 47/100", punteggio.testo(medio, parti))


if __name__ == "__main__":
    unittest.main()
