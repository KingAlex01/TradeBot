import os
import unittest
from unittest import mock

import dashboard_telegram as d
import servizio
from motore import Motore
from momentum import cerca
from test_momentum import ora_di, rottura_apertura, seduta


def codici(risposta):
    return [b["callback_data"] for riga in risposta["tastiera"]["inline_keyboard"] for b in riga]


class DashboardTest(unittest.TestCase):
    def setUp(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": ""}):
            self.m = Motore(":memory:", diretta=False)
        self.addCleanup(self.m.diario.db.close)
        self.p = seduta(*rottura_apertura())
        self.ora = ora_di(self.p)
        self.m.prezzi = {"X": self.p}
        self.m.diario.imposta_momentum(True)
        self.m.diario.registra_momentum(cerca("X", self.p, self.ora), self.m.prezzi, self.ora)

    def premi(self, dati):
        return d.gestisci(self.m, dati, self.ora+10, servizio.esegui_comando)

    def test_codici_validi(self):
        for dati in ("d|home||0", "d|segnali||0", "d|conto||0", "d|stat||0", "d|simboli||0",
                     "d|sim|X|0", "d|news|X|0", "d|imp||0", "d|ign?|1|0", "spazzatura", "d|boh||x"):
            r = self.premi(dati)
            self.assertLessEqual(len(r["testo"]), 4096, dati)
            for c in codici(r):
                self.assertLessEqual(len(c.encode()), 64)

    def test_home_e_menu(self):
        r = servizio.esegui_comando(self.m, "/menu", self.ora+10)
        self.assertIn("dashboard", r["testo"])
        self.assertIn("Da valutare: #1 X", r["testo"])
        self.assertIn("d|conto||0", codici(r))

    def test_ignora_con_conferma(self):
        r = self.premi("d|segnali||0")
        self.assertIn("d|ign?|1|0", codici(r))
        self.assertIn("/compra PREZZO NUMERO", r["testo"])
        conferma = self.premi("d|ign?|1|0")
        self.assertIn("Confermi", conferma["testo"])
        self.assertEqual(self.m.diario.db.execute("SELECT manuale FROM segnali").fetchone()[0], "da valutare")
        r = self.premi("d|ign|1|0")
        self.assertIn("ignorato", r["testo"])
        self.assertEqual(self.m.diario.db.execute("SELECT manuale FROM segnali").fetchone()[0], "ignorato")
        self.assertNotIn("d|ign?|1|0", codici(r))

    def test_impostazioni(self):
        r = self.premi("d|mom|off|0")
        self.assertFalse(self.m.diario.momentum_avvisi())
        self.assertIn("solo registro", r["testo"])
        r = self.premi("d|lim|2|0")
        self.assertIn("Avvisi al giorno: 2", r["testo"])
        self.assertIn("d|lim|3|0", codici(r))
        self.assertIn("d|lim|1|0", codici(r))
        self.assertIn("Avvisi al giorno: tutti", self.premi("d|lim|0|0")["testo"])

    def test_simboli_e_trend(self):
        r = self.premi("d|simboli||0")
        self.assertEqual(codici(r)[0], "d|sim|X|0")
        r = self.premi("d|sim|X|0")
        self.assertIn("X · Trend", r["testo"])
        self.assertIn("d|graf|X|0", codici(r))
        self.assertIn("d|simboli||0", codici(r))

    def test_paginazione(self):
        lungo = "\n".join(f"riga {i}" for i in range(2000))
        with mock.patch.object(servizio, "report", return_value=lungo):
            prima = self.premi("d|stat||0")
            self.assertTrue(prima["testo"].startswith("1/"))
            self.assertIn("d|stat||1", codici(prima))
            ultima = self.premi("d|stat||99")
            totale = ultima["testo"].split(" · ")[0].split("/")[1]
            self.assertTrue(ultima["testo"].startswith(f"{totale}/{totale}"))


class ComandiPulsantiTest(unittest.TestCase):
    def test_pulsante_solo_dalla_chat_associata(self):
        c = servizio.Comandi("1:abc", 42)
        with mock.patch.object(servizio, "api") as api:
            c._pulsante({"id": "9", "data": "d|conto||0", "message": {"chat": {"id": 7}, "message_id": 5}})
            self.assertTrue(c.arrivati.empty())
            api.assert_not_called()
            c._pulsante({"id": "9", "data": "d|conto||0", "message": {"chat": {"id": 42}, "message_id": 5}})
            api.assert_called_once_with("1:abc", "answerCallbackQuery", callback_query_id="9")
        self.assertEqual(c.arrivati.get_nowait(), ("pulsante", "d|conto||0", 5))

    def test_mostra_modifica_o_invia(self):
        c = servizio.Comandi("1:abc", 42)
        risposta = dict(testo="ciao", tastiera={"inline_keyboard": []})
        chiamate = []
        with mock.patch.object(servizio, "api", side_effect=lambda *a, **k: chiamate.append(a[1])), \
                mock.patch.object(servizio.threading, "Thread") as thread:
            thread.side_effect = lambda target, daemon: mock.Mock(start=target)
            c.mostra(risposta, 5)
            c.invia(risposta)
        self.assertEqual(chiamate, ["editMessageText", "sendMessage"])


if __name__ == "__main__":
    unittest.main()
