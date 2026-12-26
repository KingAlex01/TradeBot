import os
import unittest
from unittest import mock

import servizio
from motore import Motore
from test_momentum import ora_di, rottura_apertura, seduta
from momentum import cerca


class ComandiTest(unittest.TestCase):
    def setUp(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": ""}):
            self.m = Motore(":memory:", diretta=False)
        self.addCleanup(self.m.diario.db.close)
        self.p = seduta(*rottura_apertura())
        self.ora = ora_di(self.p)
        self.m.prezzi = {"X": self.p}
        self.m.diario.imposta_momentum(True)
        self.m.diario.registra_momentum(cerca("X", self.p, self.ora), self.m.prezzi, self.ora)

    def comando(self, testo, dopo=10):
        return servizio.esegui_comando(self.m, testo, self.ora+dopo)

    def test_aiuto_e_sconosciuti(self):
        self.assertIn("/compra", self.comando("/aiuto"))
        self.assertIn("/menu", self.comando("/aiuto"))
        self.assertIn("inline_keyboard", self.comando("/start")["tastiera"])
        self.assertTrue(self.comando("/boh").startswith("Comando sconosciuto"))
        self.assertIsNone(self.comando("ciao"))
        self.assertIsNone(self.comando("   "))

    def test_ciclo_compra_vendi(self):
        self.assertIn("#1", self.comando("/segnali"))
        self.assertIn("Numero non valido", self.comando("/compra abc"))
        risposta = self.comando("/compra 101,5")
        self.assertIn("Acquisto registrato · X 101.5000", risposta)
        self.assertIn("Posizione X (aperta)", self.comando("/stato"))
        self.assertIn("+0.99% lordo", self.comando("/vendi 102,5"))
        self.assertEqual(self.m.diario.db.execute("SELECT manuale FROM segnali").fetchone()[0], "chiusa")
        self.assertEqual(self.comando("/vendi 1"), "Nessuna posizione aperta.")

    def test_compra_scaduta_e_ignora(self):
        self.assertIn("scaduto", self.comando("/compra 101", dopo=400))
        self.assertIn("ignorato", self.comando("/ignora #1"))
        self.assertEqual(self.comando("/ignora"), "Nessun segnale da valutare.")

    def test_impostazioni(self):
        self.assertEqual(self.comando("/momentum off"), "Momentum: solo registro.")
        self.assertFalse(self.m.diario.momentum_avvisi())
        self.assertIn("Usa /momentum", self.comando("/momentum forse"))
        self.assertEqual(self.comando("/limite 3"), "Avvisi al giorno: 3.")
        self.assertIn("Usa /limite", self.comando("/limite"))
        self.assertIn("avvisi al giorno: 3", self.comando("/stato"))

    def test_trend_e_statistiche(self):
        self.assertIn("X · Trend", self.comando("/trend x"))
        self.assertIn("prezzi non disponibili", self.comando("/trend ZZZ"))
        self.assertIn("Regola «Eventi annunciati»", self.comando("/statistiche"))


class DividiTest(unittest.TestCase):
    def test_dividi(self):
        testo = "\n".join(f"riga {i}" for i in range(2000))
        parti = servizio.dividi(testo)
        self.assertTrue(all(len(p) <= servizio.LIMITE_MESSAGGIO for p in parti))
        self.assertEqual("\n".join(parti), testo)
        self.assertEqual(servizio.dividi(""), [])


if __name__ == "__main__":
    unittest.main()
