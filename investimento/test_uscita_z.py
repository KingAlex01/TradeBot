import math
import unittest
from datetime import date, datetime, timezone

import uscite
from diario import Diario
from portafogli import costo_completo
from snapshot import codifica, prepara as prepara_snapshot
from trend import Giornaliero

# Mercoledi' 16/12/2026: seduta 09:30-16:00 ET = 14:30-21:00 UTC.
INIZIO = int(datetime(2026, 12, 16, 14, 30, tzinfo=timezone.utc).timestamp())
FINE = INIZIO+390*60


def barre(prezzi, inizio=INIZIO, passo=60):
    return [(inizio+i*passo, p, 100) for i, p in enumerate(prezzi)]


class CalendarioTest(unittest.TestCase):
    def utc(self, *a):
        return datetime(*a, tzinfo=timezone.utc).timestamp()

    def test_chiusure(self):
        self.assertEqual(uscite.chiusura_nyse(date(2027, 1, 4)), self.utc(2027, 1, 4, 21))    # ora solare
        self.assertEqual(uscite.chiusura_nyse(date(2027, 7, 6)), self.utc(2027, 7, 6, 20))    # ora legale
        self.assertEqual(uscite.chiusura_nyse(date(2026, 11, 27)), self.utc(2026, 11, 27, 18))  # mezza seduta
        self.assertEqual(uscite.chiusura_nyse(date(2026, 12, 24)), self.utc(2026, 12, 24, 18))
        self.assertEqual(uscite.chiusura_nyse(date(2027, 11, 26)), self.utc(2027, 11, 26, 18))
        # Cambi d'ora 2027: 14 marzo e 7 novembre.
        self.assertFalse(uscite.ora_legale_usa(date(2027, 3, 12)))
        self.assertTrue(uscite.ora_legale_usa(date(2027, 3, 15)))
        self.assertTrue(uscite.ora_legale_usa(date(2027, 11, 5)))
        self.assertFalse(uscite.ora_legale_usa(date(2027, 11, 8)))
        self.assertEqual(uscite.giorno_et(INIZIO), date(2026, 12, 16))
        self.assertEqual(uscite.giorno_et(FINE-60), date(2026, 12, 16))


class VolatilitaTest(unittest.TestCase):
    def test_rendimenti_costanti(self):
        b = barre([100*math.exp(0.001*i) for i in range(40)])
        sigma, n = uscite.sigma_1m(b, 39, INIZIO)
        self.assertAlmostEqual(sigma, 0.001, places=9)
        self.assertEqual(n, 34)            # barre dal minuto 5 al 39: 35 prezzi, 34 rendimenti

    def test_buchi_normalizzati_e_salti_esclusi(self):
        tempi = [INIZIO+300+i*60 for i in range(25)] + [INIZIO+300+26*60]   # un minuto mancante
        tempi += [tempi[-1]+11*60]                                            # salto di 11 minuti: escluso
        prezzi = [100*math.exp(0.001*i) for i in range(25)] + [100*math.exp(0.001*24+0.002), 50.0]
        b = [(t, p, 0) for t, p in zip(tempi, prezzi)]
        sigma, n = uscite.sigma_1m(b, len(b)-1, INIZIO)
        self.assertEqual(n, 25)
        atteso = math.sqrt((24*0.001**2 + (0.002/math.sqrt(2))**2)/25)
        self.assertAlmostEqual(sigma, atteso, places=9)

    def test_pochi_dati_e_titolo_fermo(self):
        self.assertEqual(uscite.sigma_1m(barre([100.0]*15), 14, INIZIO), (None, 9))
        self.assertIsNone(uscite.sigma_1m(barre([100.0]*40), 39, INIZIO)[0])

    def test_riserva_atr(self):
        giorni = [(INIZIO-(20-i)*86400, 100.0, 102.0, 1000) for i in range(20)]
        sigma = uscite.sigma_atr(Giornaliero(giorni), INIZIO)
        self.assertAlmostEqual(sigma, 2.0/100/math.sqrt(390))
        self.assertIsNone(uscite.sigma_atr(Giornaliero(giorni[:10]), INIZIO))
        self.assertIsNone(uscite.sigma_atr(None, INIZIO))


class LivelloTest(unittest.TestCase):
    def test_esempi_del_piano(self):
        sigma_res, distanza, livello = uscite.livello_z(50.0, 0.0025, 325, 0.004)
        self.assertAlmostEqual(sigma_res, 0.0025*math.sqrt(325))
        self.assertAlmostEqual(livello, 43.68, places=2)
        self.assertAlmostEqual(distanza, 0.126, places=3)
        _, distanza, _ = uscite.livello_z(50.0, 0.0008, 60, 0.004)
        self.assertAlmostEqual(distanza, 0.0184, places=4)

    def test_minimo_e_massimo(self):
        self.assertAlmostEqual(uscite.livello_z(10.0, 0.0001, 30, 0.004)[1], 0.008)   # 2 x costo
        self.assertAlmostEqual(uscite.livello_z(10.0, 0.0001, 30, 0.001)[1], 0.002)   # con i dollari sul conto
        self.assertAlmostEqual(uscite.livello_z(10.0, 0.05, 300, 0.004)[1], 0.15)


class PercorsoTest(unittest.TestCase):
    def test_uscita_a_tempo(self):
        b = barre([100.0]*390)
        e = uscite.percorri_z(b, 30, FINE, stop=90.0)
        self.assertEqual(e["esito"], "tempo")
        self.assertEqual(e["t_innesco"], FINE-300)
        self.assertEqual(e["t_uscita"], FINE-180)
        self.assertEqual(e["p_uscita"], 100.0)

    def test_stop_sulla_chiusura(self):
        prezzi = [100.0]*40 + [89.0] + [95.0]*349
        e = uscite.percorri_z(barre(prezzi), 30, FINE, stop=90.0)
        self.assertEqual(e["esito"], "stop")
        self.assertEqual(e["t_innesco"], INIZIO+41*60)
        self.assertEqual(e["p_uscita"], 95.0)       # ultima chiusura nota a innesco + 120 s

    def test_sospensione_e_buco(self):
        b = barre([100.0]*60) + barre([97.0]*300, inizio=INIZIO+70*60)
        e = uscite.percorri_z(b, 30, FINE, stop=90.0)
        self.assertEqual((e["esito"], e["flag"]), ("sospensione", "halt"))
        self.assertEqual(e["t_innesco"], INIZIO+71*60)
        corta = uscite.percorri_z(barre([100.0]*100), 30, FINE, stop=90.0)
        self.assertEqual(corta["esito"], "buco_dati")

    def test_misura_completa(self):
        prezzi = [100*math.exp(0.002*((-1)**i)) for i in range(390)]
        m = uscite.misura_z(barre(prezzi), 60, INIZIO, FINE, 0.004)
        self.assertEqual(m["sigma_fonte"], "rv")
        self.assertEqual(m["minuti_resid"], 390-5-61)
        self.assertEqual(m["esito"], "tempo")
        self.assertAlmostEqual(m["r_netto"], m["r_lordo"]-0.004)
        self.assertIn("prezzi_barra", m["flag"])


class AggiornaZTest(unittest.TestCase):
    def setUp(self):
        self.d = Diario(":memory:")
        self.db = self.d.db
        self.addCleanup(self.db.close)
        prepara_snapshot(self.db)
        uscite.prepara_z(self.db)

    def segnale(self, completa=1):
        prezzi = [100*math.exp(0.001*((-1)**i)) for i in range(390)]
        with self.db:
            sid = self.db.execute("""INSERT INTO segnali(giorno,simbolo,valuta,segnale,fine,prezzo,titolo,link,pubblicata,
                regola,entrata,uscita,barra_entrata,prova) VALUES('2026-12-16','ACME','USD',?,?,100,'t','',?,
                'Eventi annunciati',?,?,?,'fine seduta') RETURNING id""",
                (INIZIO+60*60+20, FINE, INIZIO+59*60, prezzi[61], prezzi[380], INIZIO+61*60)).fetchone()[0]
            self.db.execute("INSERT INTO barre_giorno VALUES('2026-12-16','ACME','USD',?,?,?,0,?,1)",
                            (INIZIO, FINE, codifica(barre(prezzi)), completa))
        return sid

    def test_segnale_e_controllo_una_volta(self):
        sid = self.segnale()
        self.assertEqual(uscite.aggiorna_z(self.db, FINE+600), 1)
        self.assertEqual(uscite.aggiorna_z(self.db, FINE+700), 0)
        righe = self.db.execute("SELECT * FROM uscita_z WHERE segnale_id=? ORDER BY ruolo, t_ingresso", (sid,)).fetchall()
        segnale = [r for r in righe if r["ruolo"] == "segnale"]
        controlli = [r for r in righe if r["ruolo"] == "controllo"]
        self.assertEqual(len(segnale), 1)
        self.assertEqual(segnale[0]["t_ingresso"], INIZIO+61*60)
        self.assertEqual(segnale[0]["esito"], "tempo")
        self.assertAlmostEqual(segnale[0]["r_netto"], segnale[0]["r_lordo"]-costo_completo("USD"))
        # Stessa selezione del controllo di statistiche.py: ogni 5 minuti, lontano dalla notizia.
        attesi = [t for t, _, _ in barre([0]*390) if t >= INIZIO+300 and t+60 <= FINE-900
                  and ((t-INIZIO)//60) % 5 == 0 and not (INIZIO+59*60-900 <= t+60 <= INIZIO+60*60+20+900)]
        self.assertEqual([r["t_ingresso"] for r in controlli], attesi)
        self.assertTrue(all(r["sigma_fonte"] in ("rv", None) for r in controlli))

    def test_barre_non_complete_e_barra_mancante(self):
        self.segnale(completa=0)
        self.assertEqual(uscite.aggiorna_z(self.db), 0)
        with self.db:
            self.db.execute("UPDATE barre_giorno SET completa=1")
            self.db.execute("UPDATE segnali SET barra_entrata=barra_entrata+30")
        uscite.aggiorna_z(self.db)
        r = self.db.execute("SELECT esito, flag FROM uscita_z WHERE ruolo='segnale'").fetchone()
        self.assertEqual((r["esito"], r["flag"]), ("buco_dati", "barra_ingresso_assente"))


if __name__ == "__main__":
    unittest.main()
