import json
import unittest

import trend
from diario import Diario
from mercati import GIORNALIERI, Notizia, Prezzi, Strumento, giornalieri_da_leggere, salva_giornaliero, valuta
from statistiche import per_allineamento

INIZIO = 1_000_020  # multiplo di 60
FINE = INIZIO + 390*60


def prezzi_serie(chiusure, volume=100, precedente=None):
    barre = [(INIZIO + i*60, c, volume) for i, c in enumerate(chiusure)]
    return Prezzi("USD", INIZIO, FINE, 0, barre, precedente or chiusure[0])


def giornaliero(chiusure, volume=1000):
    giorno = 86400
    n = len(chiusure)
    return trend.Giornaliero([(INIZIO - (n-i)*giorno, c, c*1.01, volume) for i, c in enumerate(chiusure)])


class IndicatoriTest(unittest.TestCase):
    def test_ema_rsi_vwap(self):
        self.assertEqual(trend.ema([1, 2, 3], 3), [2])
        self.assertEqual(trend.ema([1, 2], 3), [])
        self.assertEqual(trend.rsi(list(range(1, 20))), 100.0)
        self.assertEqual(trend.rsi([5]*20), 50.0)
        self.assertLess(trend.rsi(list(range(20, 1, -1))), 1)
        self.assertAlmostEqual(trend.vwap([(0, 10, 1), (60, 20, 3)]), 17.5)
        self.assertIsNone(trend.vwap([(0, 10, 0)]))

    def test_segno(self):
        self.assertEqual(trend.segno(1, 2, None), 1)
        self.assertEqual(trend.segno(-1, -0.5), -1)
        self.assertEqual(trend.segno(1, -1), 0)
        self.assertEqual(trend.segno(None), 0)

    def test_indice_di(self):
        self.assertEqual(trend.indice_di("NVDA"), "^GSPC")
        self.assertEqual(trend.indice_di("ENI.MI"), "FTSEMIB.MI")
        self.assertEqual(trend.indice_di("SAP.DE"), "^STOXX50E")
        self.assertIsNone(trend.indice_di("2330.TW"))


class TrendTest(unittest.TestCase):
    def test_intraday_rialzo_ribasso_e_dati_scarsi(self):
        self.assertEqual(trend.trend_intraday(prezzi_serie([100+i*0.1 for i in range(40)]))["direzione"], 1)
        self.assertEqual(trend.trend_intraday(prezzi_serie([100-i*0.1 for i in range(40)]))["direzione"], -1)
        self.assertIsNone(trend.trend_intraday(prezzi_serie([100]*10)))

    def test_giornaliero_usa_solo_giorni_conclusi(self):
        g = giornaliero([50+i*0.25 for i in range(220)])
        t = trend.trend_giornaliero(g, 110, INIZIO)
        self.assertEqual(t["direzione"], 1)
        self.assertEqual(t["giorni"], 220)
        self.assertIsNotNone(t["sma200"])
        # Una barra del giorno corrente non entra nelle medie.
        oggi = trend.Giornaliero(g.barre + [(INIZIO, 1, 1, 10**9)])
        self.assertEqual(trend.trend_giornaliero(oggi, 110, INIZIO)["giorni"], 220)
        giu = trend.trend_giornaliero(giornaliero([200-i*0.5 for i in range(60)]), 160, INIZIO)
        self.assertEqual(giu["direzione"], -1)
        self.assertIsNone(trend.trend_giornaliero(giornaliero([10]*5), 10, INIZIO))

    def test_contesto_concorde_e_testo(self):
        salita = [100+i*0.1 for i in range(60)]
        prezzi = {"NVDA": prezzi_serie(salita, precedente=99),
                  "^GSPC": prezzi_serie([50+i*0.01 for i in range(60)], volume=0, precedente=50),
                  "^VIX": prezzi_serie([15]*60, volume=0, precedente=15)}
        ora = INIZIO + 61*60
        c = trend.contesto("NVDA", prezzi, ora, giornaliero([50+i*0.25 for i in range(220)], volume=60*100))
        self.assertEqual(c["voti"], dict(intraday=1, giornaliero=1, mercato=1, forza=1))
        self.assertEqual((c["punteggio"], c["allineamento"]), (4, "concorde al rialzo"))
        self.assertAlmostEqual(c["volume_relativo"], 6000/(6000*60/390))
        riga = trend.testo(c)
        self.assertIn("Trend concorde al rialzo (+4/4)", riga)
        self.assertIn("vs ^GSPC", riga)
        self.assertEqual(trend.decodifica(trend.codifica(c))["punteggio"], 4)

    def test_vix_teso_abbassa_il_clima(self):
        prezzi = {"^GSPC": prezzi_serie([50+i*0.01 for i in range(60)], volume=0, precedente=50),
                  "^VIX": prezzi_serie([16.5]*60, volume=0, precedente=15)}
        m = trend.clima(prezzi, "^GSPC", INIZIO+61*60)
        self.assertTrue(m["teso"])
        self.assertEqual(m["direzione"], 0)
        # Indice chiuso: nessuna direzione dal suo trend.
        self.assertEqual(trend.clima(prezzi, "^GSPC", FINE+10)["aperto"], False)

    def test_senza_dati(self):
        self.assertIsNone(trend.contesto("XYZ", {}, 0))
        self.assertEqual(trend.testo(None), "")
        c = trend.contesto("XYZ", {"XYZ": prezzi_serie([10]*5)}, INIZIO+300)
        self.assertEqual(c["punteggio"], 0)
        self.assertIn("intraday n.d.", trend.testo(c))


class CacheGiornalieraTest(unittest.TestCase):
    def tearDown(self):
        GIORNALIERI.clear()

    def test_rilettura_giornaliera_e_riprova_dopo_errore(self):
        ora = 1_800_000_000
        self.assertEqual(giornalieri_da_leggere(["A"], ora), ["A"])
        salva_giornaliero("A", "dati", ora)
        self.assertEqual(giornalieri_da_leggere(["A"], ora+60), [])
        self.assertEqual(giornalieri_da_leggere(["A"], ora+86400), ["A"])
        salva_giornaliero("A", None, ora+86400, errore=True)
        self.assertEqual(GIORNALIERI["A"][1], "dati")
        self.assertEqual(giornalieri_da_leggere(["A"], ora+86400+60), [])
        self.assertEqual(giornalieri_da_leggere(["A"], ora+86400+1900), ["A"])


class RegistrazioneTest(unittest.TestCase):
    def test_contesto_salvato_con_segnale_e_snapshot(self):
        s = Strumento("NVDA", "Nvidia", "azione", "Nvidia")
        barre = [(t, 100 if t < 600 else 102, 100 if t < 600 else 200) for t in range(0, 780, 60)]
        prezzi = {"NVDA": Prezzi("USD", 0, 6000, 0, barre, 100)}
        candidato = valuta([s], prezzi, [Notizia("Nvidia reports quarterly results", "https://e.org", 600, "t")], 800)[0]
        d = Diario(":memory:")
        self.addCleanup(d.db.close)
        lettura = dict(punteggio=2, allineamento="misto")
        self.assertTrue(d.registra(candidato, prezzi, 800, contesto=lettura))
        r = d.db.execute("SELECT contesto FROM segnali").fetchone()
        self.assertEqual(json.loads(r[0]), lettura)
        snap = d.db.execute("SELECT contesto FROM snapshot_candidati").fetchone()
        self.assertEqual(json.loads(snap[0]), lettura)

    def test_statistiche_per_allineamento(self):
        ops = [dict(lordo=0.05, allineamento="concorde al rialzo"), dict(lordo=-0.01, allineamento="misto"),
               dict(lordo=0.02, allineamento=None)]
        righe = per_allineamento(ops)
        self.assertTrue(righe[0].startswith("concorde al rialzo: 1 prove"))
        self.assertTrue(any(r.startswith("non salvato") for r in righe))


if __name__ == "__main__":
    unittest.main()
