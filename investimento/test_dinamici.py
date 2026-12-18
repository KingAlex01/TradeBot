import os
import unittest
from unittest import mock

import motore
from mercati import Notizia, Strumento
from motore import Motore


class DinamiciTest(unittest.TestCase):
    def setUp(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": ""}):
            self.m = Motore(":memory:", diretta=False)
        self.addCleanup(self.m.diario.db.close)
        self.ora = 2_000_000_000

    def notizia(self, titolo, ticker, minuti_fa=5):
        return Notizia(titolo, f"https://e.org/{titolo}", self.ora-minuti_fa*60, "Alpaca", ticker=ticker)

    def test_aggiunge_solo_eventi_recenti_e_titoli_nuovi(self):
        notizie = [
            self.notizia("Acme reports quarterly results", ("ACME", "NVDA")),   # NVDA e' gia' seguito
            self.notizia("Why Beta could rally", ("BETA",)),                    # ipotesi, non evento
            self.notizia("Gamma signs supply agreement", ("GAMA",), minuti_fa=200),  # troppo vecchia
            self.notizia("Delta wins contract", ("DLT.X", "toolong")),          # formati non USA
        ]
        self.assertEqual(self.m.aggiorna_dinamici(notizie, {}, self.ora), ["ACME"])
        self.assertIn("ACME", self.m.dinamici)
        self.assertEqual(self.m.aggiorna_dinamici(notizie, {}, self.ora+60), [])

    def test_errore_yahoo_esclude_per_la_giornata_e_scadenza(self):
        n = [self.notizia("Acme reports quarterly results", ("ACME",))]
        self.m.aggiorna_dinamici(n, {}, self.ora)
        self.m.aggiorna_dinamici(n, {"ACME": "Nessuna quotazione"}, self.ora+60)
        self.assertNotIn("ACME", self.m.dinamici)
        self.assertEqual(self.m.aggiorna_dinamici(n, {}, self.ora+120), [])
        self.m.dinamici["ZETA"] = self.ora+10
        self.m.aggiorna_dinamici([], {}, self.ora+20)
        self.assertNotIn("ZETA", self.m.dinamici)

    def test_limite_massimo(self):
        notizie = [self.notizia(f"Firm{i} reports results", (f"T{chr(65+i)}",)) for i in range(25)]
        self.m.aggiorna_dinamici(notizie, {}, self.ora)
        self.assertEqual(len(self.m.dinamici), motore.MASSIMO_DINAMICI)

    def test_leggi_aggiunge_i_dinamici_alla_scansione(self):
        visti = {}
        def raccogli(elenco):
            visti["simboli"] = [s.simbolo for s in elenco]
            return {}, [], {}, {}
        with mock.patch.object(motore, "raccogli", raccogli):
            self.m.leggi([], False, ["ACME", "NVDA"])
        self.assertIn("ACME", visti["simboli"])
        self.assertEqual(visti["simboli"].count("NVDA"), 1)
        elenco, _ = self.m.coda.get_nowait()
        acme = next(s for s in elenco if s.simbolo == "ACME")
        self.assertEqual((acme.tipo, acme.alias), ("azione", ""))


if __name__ == "__main__":
    unittest.main()
