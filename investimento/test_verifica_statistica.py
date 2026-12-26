import math
import unittest
from datetime import date, datetime
from statistics import NormalDist

import numpy as np

import prezzo_realistico
import registro_prove
import verifica_statistica as vs
from avvisi_telegram import prepara as prepara_telegram
from conto import Conto
from diario import Diario


class DistribuzioniTest(unittest.TestCase):
    def test_t_di_student_contro_le_tavole(self):
        for t, gl, p in ((2.228, 10, 0.025), (1.812, 10, 0.05), (1.697, 30, 0.05), (2.042, 30, 0.025),
                         (12.706, 1, 0.025), (2.0, 120, 0.0239)):
            self.assertAlmostEqual(vs.t_coda_destra(t, gl), p, places=3, msg=(t, gl))
        self.assertAlmostEqual(vs.t_coda_destra(0.0, 5), 0.5)
        self.assertAlmostEqual(vs.t_coda_destra(-1.812, 10), 0.95, places=3)
        self.assertAlmostEqual(vs.t_coda_destra(1.5, 10_000), 1-NormalDist().cdf(1.5), places=4)
        # Con 1 grado di liberta' la t e' una Cauchy: P(T > t) = 1/2 - atan(t)/pi.
        self.assertAlmostEqual(vs.t_coda_destra(2.5, 1), 0.5-math.atan(2.5)/math.pi, places=10)


class StatisticheTest(unittest.TestCase):
    def test_per_seduta_e_indici(self):
        sid, ordine = vs.indici_seduta(["2027-02-03", "2027-02-01", "2027-02-03"])
        self.assertEqual(list(sid), [1, 0, 1])
        self.assertEqual(ordine, ["2027-02-01", "2027-02-03"])
        self.assertEqual(list(vs.per_seduta([1.0, 2.0, 3.0], sid, 2)), [2.0, 4.0])
        self.assertEqual(vs.per_seduta(np.array([[1.0, 0.0], [2.0, 1.0], [3.0, 1.0]]), sid, 2).tolist(),
                         [[2.0, 1.0], [4.0, 1.0]])

    def test_t_raggruppato_a_mano(self):
        r = vs.t_raggruppato([1.0, 2.0, 3.0, 4.0], [0, 0, 1, 1])
        self.assertAlmostEqual(r["media"], 2.5)
        self.assertAlmostEqual(r["se"], 1.0)          # S = [-2, 2]; V = 2/1 * 8 / 16 = 1
        self.assertAlmostEqual(r["t"], 2.5)
        self.assertEqual(r["gl"], 1)
        self.assertAlmostEqual(r["p_unilaterale"], 0.5-math.atan(2.5)/math.pi)
        self.assertFalse(r["sufficiente"])
        rng = np.random.default_rng(3)
        d = rng.normal(0.001, 0.01, 120)
        self.assertTrue(vs.t_raggruppato(d, np.repeat(np.arange(40), 3))["sufficiente"])
        self.assertIsNone(vs.t_raggruppato([1.0], [0]))

    def test_bootstrap(self):
        costante = vs.bootstrap_seduta([0.01]*12, [0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5], B=200)
        self.assertAlmostEqual(costante["ic"][0], 0.01)
        self.assertAlmostEqual(costante["ic"][1], 0.01)
        rng = np.random.default_rng(1)
        d = rng.normal(0, 0.01, 60)
        sid = np.repeat(np.arange(30), 2)
        a = vs.bootstrap_seduta(d, sid, B=500, b="auto", seed=7)
        self.assertEqual(a["b"], 1.0)
        self.assertIn("b=1 dichiarato", a["nota"])
        self.assertEqual(a, vs.bootstrap_seduta(d, sid, B=500, b="auto", seed=7))     # ripetibile
        self.assertLess(a["ic"][0], d.mean())
        self.assertGreater(a["ic"][1], d.mean())
        stazionario = vs.bootstrap_seduta(d, sid, B=300, b=3.0)
        self.assertEqual(stazionario["metodo"], "stazionario per seduta")

    def test_politis_white_su_ar1(self):
        rng = np.random.default_rng(0)
        rumore = rng.normal(size=500)
        ar = np.empty(500)
        ar[0] = rumore[0]
        for t in range(1, 500):
            ar[t] = 0.7*ar[t-1]+rumore[t]
        b_iid = vs.lunghezza_blocco_pw(rng.normal(size=500))
        b_ar = vs.lunghezza_blocco_pw(ar)
        self.assertLess(b_iid, 3)
        self.assertGreater(b_ar, 4)
        self.assertLessEqual(b_ar, 125)
        self.assertEqual(vs.lunghezza_blocco_pw([1.0, 1.0, 1.0, 1.0, 1.0]), 1.0)
        idx = vs.indici_stazionari(50, 5.0, np.random.default_rng(2))
        self.assertEqual(len(idx), 50)
        self.assertTrue(((idx >= 0) & (idx < 50)).all())

    def test_holm(self):
        rifiutate, aggiustati = vs.holm([0.01, 0.04, 0.03, 0.005])
        self.assertEqual(rifiutate, [True, False, False, True])
        for x, y in zip(aggiustati, [0.03, 0.06, 0.06, 0.02]):
            self.assertAlmostEqual(x, y)

    def test_potenza(self):
        poche = vs.potenza_report([0.01, -0.01, 0.0], [0, 1, 2])
        self.assertEqual((poche["fonte_sd"], poche["fonte_icc"]), ("ipotizzata", "ipotizzata"))
        z = NormalDist()
        deff = 1+(1-1)*0.3
        atteso = ((z.inv_cdf(0.955)+z.inv_cdf(0.8))*0.0092/0.002)**2*deff*1.026
        self.assertEqual(poche["n_richiesto"], math.ceil(atteso))
        self.assertEqual(poche["n_max_cieco"], 200)
        rng = np.random.default_rng(5)
        sid = np.repeat(np.arange(40), 2)
        effetto = rng.normal(0, 0.02, 40)[sid]
        d = effetto + rng.normal(0, 0.001, 80)
        p = vs.potenza_report(d, sid)
        self.assertEqual(p["fonte_icc"], "stimata")
        self.assertGreater(p["icc"], 0.8)
        self.assertEqual(p["n_max_cieco"], 300)
        self.assertAlmostEqual(vs.icc_anova(rng.normal(size=400), np.repeat(np.arange(100), 4)), 0.0, delta=0.15)


class IndicatoriTest(unittest.TestCase):
    def setUp(self):
        self.d = Diario(":memory:")
        self.db = self.d.db
        self.addCleanup(self.db.close)
        prepara_telegram(self.db)
        Conto(self.db)
        prezzo_realistico.prepara(self.db)
        registro_prove.prepara(self.db)
        with self.db:   # come in motore.py
            self.db.execute("CREATE TABLE IF NOT EXISTS giorni_regola (giorno TEXT, regola TEXT, PRIMARY KEY(giorno, regola))")

    def prova(self, giorno, lettera=10.05, controlli=6, acquisto=None, fonte="ask"):
        db = self.db
        with db:
            sid = db.execute("""INSERT INTO segnali(giorno,simbolo,valuta,segnale,fine,prezzo,titolo,link,regola,
                acquisto,comprato_il) VALUES(?,'ACME','USD',1000,99999,10,?,'','Eventi annunciati',?,?) RETURNING id""",
                (giorno, f"t{giorno}{controlli}{fonte}", acquisto, 1100 if acquisto else None)).fetchone()[0]
            db.execute("INSERT INTO riscontri_avviso(segnale_id,tipo,accettato) VALUES(?,'ingresso',1000)", (sid,))
            db.execute("""INSERT INTO conto_operazioni(conto,segnale_id,giorno,simbolo,stato) VALUES('A',?,?,'ACME',
                'chiusa')""", (sid, giorno))
            riga = """INSERT INTO prezzo_realistico(segnale_id,ruolo,lato,uscita,t0,t_obiettivo,prezzo,fonte,spread_rel,
                t_ingresso,giorno) VALUES(?,?,?,?,?,?,?,?,?,?,?)"""
            db.execute(riga, (sid, "segnale", "ingresso", "A", 1000, 1120, lettera if fonte != "non_eseguibile" else None,
                              fonte, 0.004, 1000, giorno))
            db.execute(riga, (sid, "segnale", "uscita", "A", 5000, 5120, 10.20, "bid", 0.002, 1000, giorno))
            for k in range(controlli):
                db.execute(riga, (sid, "controllo", "ingresso", "A", 2000+k, 2120+k, 10.0, "ask", 0.004, 2000+k, giorno))
                db.execute(riga, (sid, "controllo", "uscita", "A", 3000+k, 3120+k, 10.0, "bid", 0.004, 2000+k, giorno))
            db.execute("INSERT INTO prezzo_pianificati VALUES(?,?,0)", (sid, controlli))
            db.execute("INSERT OR IGNORE INTO giorni_regola VALUES(?, 'Eventi annunciati')", (giorno,))
        return sid

    def test_prove_primarie(self):
        valida = self.prova("2027-02-02")
        self.prova("2027-02-02", controlli=5)
        self.prova("2027-02-03", fonte="non_eseguibile")
        prove = {p["segnale_id"]: p for p in vs.prove_primarie(self.db)}
        stati = sorted(p["stato"] for p in prove.values())
        self.assertEqual(stati, ["non_eseguibile", "pochi_controlli", "valida"])
        self.assertAlmostEqual(prove[valida]["d"], 10.20/10.05-1)
        self.assertEqual(vs.prove_primarie(self.db, da="2027-03-01"), [])

    def test_indicatori_e_testo(self):
        import dashboard_telegram
        self.prova("2027-02-02", acquisto=10.10)
        self.prova("2027-02-03")
        adesso = datetime(2027, 2, 4, 12).timestamp()
        x = vs.indicatori(self.db, adesso)
        self.assertTrue(x["verifica"])
        a = x["avanzamento"]
        self.assertEqual((a["valide"], a["n_max"], a["sedute"]), (2, 200, 2))
        self.assertEqual(a["fine_prevista"], vs.aggiungi_sedute(date(2027, 2, 4), 198))
        self.assertAlmostEqual(x["slippage"]["mediana"], (10.10/10.05-1)*1e4)
        self.assertEqual(x["costo"]["n"], 2)
        self.assertAlmostEqual(x["costo"]["spread"], 30.0)
        self.assertAlmostEqual(x["costo"]["cambio"], 30.0)
        self.assertEqual(x["latenza"], dict(avvisi=2, eseguiti=1, mediana=100, entro_3_min=0.5))
        self.assertEqual(x["qualita"]["barra"], 0.0)
        registro_prove.registra_prova(self.db, "P", "N_max", {"n_max": 240}, "verifica")
        testo = dashboard_telegram.testo_verifica(self.db, adesso)
        self.assertIn("1 Prove 2/240 (1%) · 2 sedute", testo)
        self.assertEqual(testo.count("in raccolta"), 3)
        self.assertIn("4 Slippage reale: med +50 bps", testo)
        self.assertIn("8 Tu: med 100 s · entro 3 min 50%", testo)
        self.assertNotIn("€", testo)

    def test_prima_della_verifica_e_database_vuoto(self):
        import dashboard_telegram
        adesso = datetime(2027, 1, 10, 12).timestamp()
        testo = dashboard_telegram.testo_verifica(self.db, adesso)
        self.assertIn("campione di sviluppo", testo)
        self.assertIn("1 Verifica dal 01/02/2027 · sviluppo: 0 prove valide", testo)
        self.assertIn("8 Tu: nessun avviso consegnato", testo)
        self.assertEqual(vs.aggiungi_sedute(date(2027, 1, 8), 1), date(2027, 1, 11))   # venerdi' -> lunedi'


if __name__ == "__main__":
    unittest.main()
