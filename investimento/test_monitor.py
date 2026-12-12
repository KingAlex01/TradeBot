import sqlite3
import tempfile
import unittest
from pathlib import Path

from diario import Diario, REGOLA
from mercati import Notizia, Prezzi, Strumento, collega_originali, provenienza, valuta


class MonitorTest(unittest.TestCase):
    def setUp(self):
        self.strumento = Strumento("NVDA", "Nvidia", "azione", "Nvidia")
        barre = [(t, 100 if t < 600 else 102, 100 if t < 600 else 200) for t in range(0, 780, 60)]
        self.prezzi = {"NVDA": Prezzi("USD", 0, 6000, 0, barre, 100)}

    def candidati(self, titolo):
        notizia = Notizia(titolo, "https://example.org", 600, "test")
        return valuta([self.strumento], self.prezzi, [notizia], 800)

    def test_notizia_e_ipotesi(self):
        self.assertFalse(self.candidati("Nvidia is changing the way it supplies its new chips. Here’s what that could mean for revenue."))
        self.assertFalse(self.candidati("Nvidia expected to announce earnings tomorrow"))
        self.assertTrue(self.candidati("Nvidia reports quarterly results"))
        self.assertTrue(self.candidati("Nvidia firma un contratto di fornitura"))

    def test_orario_originale_e_ripresa(self):
        url="https://nvidianews.nvidia.com/news/risultati"
        originale=provenienza(Notizia("Nvidia reports results",url,500,"NVIDIA Newsroom"),diretta_ufficiale=True)
        ripresa=Notizia(originale.titolo,"https://news.example/risultati",600,"Feed","Editore")
        n=collega_originali([ripresa,originale])[0]
        self.assertEqual((n.url,n.originale,n.quando,n.ora_originale),(ripresa.url,url,600,500))
        self.assertEqual(collega_originali([n])[0].ora_originale,500)
        citato=provenienza(ripresa,f'<a href="{url}">Comunicato</a>')
        self.assertEqual((citato.originale,citato.ora_originale),(url,None))
        self.assertFalse(provenienza(ripresa,'<a href="https://nvidianews.nvidia.com.falso.example/news/x">Link</a>').originale)

    def simula(self, barre):
        d = Diario(":memory:")
        self.addCleanup(d.db.close)
        d.registra(self.candidati("Nvidia reports quarterly results")[0], self.prezzi, 800)
        p = self.prezzi["NVDA"]
        p.barre.append((840, 100, 100))
        d.aggiorna(self.prezzi, 910)
        p.barre.extend(barre)
        d.aggiorna(self.prezzi, 1030)
        return d.recente()

    def test_prima_soglia(self):
        r = self.simula([(900, 98, 100), (960, 106, 100)])
        self.assertEqual((r["prova"], r["uscita"], r["regola"]), ("Soglia −1%", 98, REGOLA))

    def test_lacuna(self):
        r = self.simula([(960, 106, 100)])
        self.assertEqual(r["prova"], "copertura interrotta")
        self.assertIsNone(r["uscita"])

    def test_migrazione(self):
        with tempfile.TemporaryDirectory() as cartella:
            path = Path(cartella)/"registro.db"
            with sqlite3.connect(path) as vecchio:
                vecchio.execute("CREATE TABLE segnali (giorno TEXT PRIMARY KEY, prezzo REAL)")
                vecchio.execute("INSERT INTO segnali VALUES ('2026-12-11',100)")
            vecchio.close()
            for _ in range(2):
                db = Diario(path)
                self.assertEqual(tuple(db.db.execute("SELECT prezzo,regola FROM segnali").fetchone()),(100,"Iniziale"))
                db.db.close()
