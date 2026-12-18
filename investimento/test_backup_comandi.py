import gzip
import io
import json
import os
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

import avvisi_telegram
import servizio
from diario import Diario
from mercati import Notizia, Prezzi, Strumento
from motore import Motore
from sorveglianza import Sorveglianza, backup_compresso


class Sincrono:
    """Sostituisce threading.Thread: esegue subito il lavoro, per i test."""
    def __init__(self, target, args=(), daemon=None):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


class BackupFlussiTest(unittest.TestCase):
    def setUp(self):
        self.d = Diario(":memory:")
        self.addCleanup(self.d.db.close)

    def test_backup_compresso_e_un_database(self):
        dati = backup_compresso(self.d.db)
        self.assertTrue(gzip.decompress(dati).startswith(b"SQLite format 3"))

    def test_backup_la_domenica_una_volta(self):
        s = Sorveglianza(self.d.db, 0)
        domenica = datetime(2026, 12, 20, 10, 5).timestamp()
        m = SimpleNamespace(versione=1, ultima_scansione=domenica-30, errori_fonti={}, letture={}, ultimo_stato="")
        elementi = [x for x in s.controlla(m, domenica) if isinstance(x, dict)]
        self.assertEqual(len(elementi), 1)
        nome, dati = elementi[0]["documento"]
        self.assertEqual(nome, "mercati-2026-12-20.sqlite3.gz")
        self.assertTrue(gzip.decompress(dati).startswith(b"SQLite format 3"))
        self.assertFalse([x for x in s.controlla(m, domenica+60) if isinstance(x, dict)])

    def test_allarmi_flussi(self):
        ora = 2_000_000_000
        s = Sorveglianza(self.d.db, ora-3600)
        usa = Prezzi("USD", ora-600, ora+3600, 0, [(ora-120, 1, 1)], 1)
        m = SimpleNamespace(versione=1, ultima_scansione=ora, errori_fonti={}, letture={}, ultimo_stato="",
                            prezzi={"X": usa}, key="k", secret="s",
                            stati_live={"Prezzi": "connessione…", "Notizie": "credenziali rifiutate"},
                            stati_dal={"Prezzi": ora-700, "Notizie": ora-700})
        messaggi = s.controlla(m, ora)
        self.assertTrue(any("Flusso prezzi" in x for x in messaggi))
        self.assertTrue(any("Notizie Alpaca" in x for x in messaggi))
        self.assertEqual(s.controlla(m, ora+60), [])
        m.stati_live = {"Prezzi": "stream Yahoo connesso", "Notizie": "diretta Alpaca"}
        rientri = s.controlla(m, ora+120)
        self.assertIn("✅ Flusso prezzi in diretta di nuovo attivo.", rientri)
        self.assertIn("✅ Notizie Alpaca di nuovo in diretta.", rientri)

    def test_niente_allarme_prezzi_a_mercato_chiuso(self):
        ora = 2_000_000_000
        s = Sorveglianza(self.d.db, ora-3600)
        chiuso = Prezzi("USD", ora-7200, ora-3600, 0, [(ora-3700, 1, 1)], 1)
        m = SimpleNamespace(versione=1, ultima_scansione=ora, errori_fonti={}, letture={}, ultimo_stato="",
                            prezzi={"X": chiuso}, key="", secret="",
                            stati_live={"Prezzi": "connesso · in attesa di prezzi"}, stati_dal={"Prezzi": 0})
        self.assertEqual(s.controlla(m, ora), [])


class InvioTest(unittest.TestCase):
    def test_invia_testo_foto_documento(self):
        chiamate = []
        def api(token, metodo, **campi):
            chiamate.append((metodo, campi.get("filename"), campi.get("text") or campi.get("caption")))
            return {}
        c = servizio.Comandi("1:a", 99)
        with mock.patch.object(servizio, "api", api), mock.patch.object(servizio.threading, "Thread", Sincrono):
            c.invia("ciao")
            c.invia(("report", b"png"))
            c.invia(dict(testo="backup", documento=("f.gz", b"x")))
        self.assertEqual([x[0] for x in chiamate], ["sendMessage", "sendMessage", "sendPhoto", "sendDocument"])
        self.assertEqual(chiamate[3][1:], ("f.gz", "backup"))

    def test_api_multipart_documento(self):
        visto = {}
        def apri(req, timeout):
            visto.update(dati=req.data, tipo=req.headers.get("Content-type"), timeout=timeout)
            return io.BytesIO(json.dumps({"ok": True, "result": {}}).encode())
        with mock.patch.object(avvisi_telegram, "urlopen", apri):
            avvisi_telegram.api("1:abc", "sendDocument", chat_id=5, document=b"CONTENUTO", filename="b.gz")
        self.assertIn(b'name="document"; filename="b.gz"', visto["dati"])
        self.assertIn(b"CONTENUTO", visto["dati"])
        self.assertTrue(visto["tipo"].startswith("multipart/form-data"))
        self.assertEqual(visto["timeout"], 60)


class ComandiNuoviTest(unittest.TestCase):
    def setUp(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": ""}):
            self.m = Motore(":memory:", diretta=False)
        self.addCleanup(self.m.diario.db.close)
        self.ora = 2_000_000_000
        inizio = self.ora - 40*60 - (self.ora % 60)
        barre = [(inizio+i*60, 100+i*0.1, 100) for i in range(40)]
        self.m.prezzi = {"ACME": Prezzi("USD", inizio, inizio+390*60, 0, barre, 99)}
        self.m.lista = [Strumento("ACME", "Acme", "azione", "Acme")]
        self.m.notizie = [Notizia("Acme reports quarterly results", "https://e.org/1", self.ora-600, "Feed", "Editore")]

    def test_notizie(self):
        testo = servizio.esegui_comando(self.m, "/notizie acme", self.ora)
        self.assertIn("ACME · ultimi titoli", testo)
        self.assertIn("Acme reports quarterly results", testo)
        self.assertIn("Risultati", testo)
        self.assertIn("nessun titolo", servizio.esegui_comando(self.m, "/notizie ZZZ", self.ora))
        self.assertIn("Scrivi il simbolo", servizio.esegui_comando(self.m, "/notizie", self.ora))

    def test_grafico(self):
        r = servizio.esegui_comando(self.m, "/grafico ACME", self.ora)
        self.assertIsInstance(r, dict)
        self.assertTrue(r["foto"].startswith(b"\x89PNG"))
        self.assertIn("ACME", r["didascalia"])
        with mock.patch("mercati.quotazioni", side_effect=ValueError("Nessuna quotazione")):
            self.assertIn("prezzi non disponibili", servizio.esegui_comando(self.m, "/grafico ZZZ", self.ora))


if __name__ == "__main__":
    unittest.main()
