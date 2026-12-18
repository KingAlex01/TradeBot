import unittest
from datetime import datetime
from types import SimpleNamespace

from diario import Diario
from sorveglianza import Sorveglianza, quota_errori, riepilogo_giorno


def ts(testo):
    return datetime.fromisoformat(testo).timestamp()


class SorveglianzaTest(unittest.TestCase):
    def setUp(self):
        self.d = Diario(":memory:")
        self.addCleanup(self.d.db.close)
        self.avvio = ts("2026-12-16T09:00:00")   # mercoledi'
        self.s = Sorveglianza(self.d.db, self.avvio)
        self.m = SimpleNamespace(versione=0, ultima_scansione=None, errori_fonti={}, letture={},
                                 ultimo_stato="In attesa")

    def scansione(self, ora, errori=(), ok=("a", "b", "c", "d")):
        self.m.versione += 1
        self.m.ultima_scansione = ora
        self.m.errori_fonti = {e: "errore" for e in errori}
        self.m.letture = {o: ora for o in ok}

    def test_quota(self):
        self.assertEqual(quota_errori({}, {}), 0)
        self.assertEqual(quota_errori({"a": 1}, {"b": 1}), 0.5)

    def test_allarme_scansioni_una_volta_e_rientro(self):
        self.assertEqual(self.s.controlla(self.m, self.avvio+300), [])
        msg = self.s.controlla(self.m, self.avvio+601)
        self.assertEqual(len(msg), 1)
        self.assertIn("Nessuna scansione", msg[0])
        self.assertEqual(self.s.controlla(self.m, self.avvio+900), [])
        self.scansione(self.avvio+960)
        self.assertEqual(self.s.controlla(self.m, self.avvio+961), ["✅ Le scansioni sono ripartite."])

    def test_allarme_fonti_dopo_cinque_scansioni(self):
        ora = self.avvio
        for i in range(4):
            ora += 60
            self.scansione(ora, errori=("x", "y", "z"), ok=("a",))
            self.assertEqual(self.s.controlla(self.m, ora), [])
        ora += 60
        self.scansione(ora, errori=("x", "y", "z"), ok=("a",))
        msg = self.s.controlla(self.m, ora)
        self.assertTrue(msg[0].startswith("⚠️ Da 5 scansioni"))
        self.assertIn("x, y, z", msg[0])
        ora += 60
        self.scansione(ora)
        self.assertEqual(self.s.controlla(self.m, ora), ["✅ Le fonti rispondono di nuovo."])

    def test_serale_una_volta_anche_dopo_riavvio(self):
        sera = ts("2026-12-16T22:31:00")
        self.scansione(sera-60)
        msg = self.s.controlla(self.m, sera)
        self.assertEqual(len(msg), 1)
        self.assertTrue(msg[0].startswith("Riepilogo del 16/12/2026"))
        self.assertEqual(self.s.controlla(self.m, sera+60), [])
        nuova = Sorveglianza(self.d.db, sera)
        self.m.versione += 1
        self.assertEqual(nuova.controlla(self.m, sera+120), [])

    def test_niente_serale_nel_weekend_e_settimanale_il_sabato(self):
        sabato = ts("2026-12-19T22:40:00")
        self.scansione(sabato-30)
        msg = self.s.controlla(self.m, sabato)
        self.assertEqual(len(msg), 1)
        self.assertTrue(msg[0].startswith("Report settimanale"))
        self.assertEqual(self.s.controlla(self.m, sabato+60), [])

    def test_riepilogo_con_segnali(self):
        db = self.d.db
        with db:
            db.execute("""INSERT INTO segnali(giorno,simbolo,regola,avvisato,entrata,uscita,prova,segnale)
                VALUES('2026-12-16','NVDA','Eventi annunciati',1,100,105,'Obiettivo +5%',1)""")
            db.execute("""INSERT INTO segnali(giorno,simbolo,regola,avvisato,segnale)
                VALUES('2026-12-16','AMD','Momentum senza notizia',0,2)""")
        testo = riepilogo_giorno(db, "2026-12-16", 390)
        self.assertIn("Scansioni riuscite oggi (dall'ultimo avvio): 390", testo)
        self.assertIn("Notizie: 1 segnali (1 avvisati)", testo)
        self.assertIn("Momentum: 1 segnali (0 avvisati)", testo)
        self.assertIn("NVDA +5.00% (Obiettivo +5%)", testo)


if __name__ == "__main__":
    unittest.main()
