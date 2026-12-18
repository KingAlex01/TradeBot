import json
import os
import unittest
from datetime import date
from unittest import mock

import mercati
import sec
from mercati import Strumento, categoria, evento_societario, notizie_strumento

ATOM = b"""<?xml version="1.0" encoding="ISO-8859-1" ?>
<feed xmlns="http://www.w3.org/2005/Atom">
<entry>
 <title>8-K - NVIDIA CORP (0001045810) (Filer)</title>
 <link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/1045810/000104581026000001/0001045810-26-000001-index.htm"/>
 <summary type="html"> &lt;b&gt;Filed:&lt;/b&gt; 2026-12-17 &lt;b&gt;AccNo:&lt;/b&gt; 0001045810-26-000001 &lt;b&gt;Size:&lt;/b&gt; 1 MB
 &lt;br&gt;Item 2.02: Results of Operations and Financial Condition
 &lt;br&gt;Item 9.01: Financial Statements and Exhibits</summary>
 <updated>2026-12-17T16:05:12-05:00</updated>
 <category scheme="https://www.sec.gov/" label="form type" term="8-K"/>
</entry>
<entry>
 <title>8-K/A - Small Biotech, Inc. (0000999999) (Filer)</title>
 <link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/999999/000099999926000002/x-index.htm"/>
 <summary type="html">&lt;br&gt;Item 3.02: Unregistered Sales of Equity Securities</summary>
 <updated>2026-12-17T16:06:00-05:00</updated>
</entry>
<entry>
 <title>10-K - Other Company (0000111111) (Filer)</title>
 <link href="https://www.sec.gov/x"/><updated>2026-12-17T16:07:00-05:00</updated>
</entry>
</feed>"""


class SecTest(unittest.TestCase):
    def test_spenta_senza_user_agent(self):
        with mock.patch.dict(os.environ, {"SEC_USER_AGENT": ""}):
            self.assertFalse(sec.attivo())
            with self.assertRaises(ValueError):
                sec.notizie_sec()

    def test_atom_in_notizie(self):
        n = sec.notizie_da_atom(ATOM, {1045810: "NVDA"})
        self.assertEqual(len(n), 2)
        nvda, bio = n
        self.assertEqual(nvda.titolo, "Nvidia Corp reports results of operations and financial condition (SEC 8-K, Item 2.02, 9.01)")
        self.assertEqual(nvda.ticker, ("NVDA",))
        self.assertEqual((nvda.originale, nvda.ora_originale), (nvda.url, nvda.quando))
        self.assertTrue(mercati.documento_ufficiale(nvda.url))
        self.assertEqual(evento_societario(nvda.titolo), "Risultati")
        self.assertIn("8-K/A", bio.titolo)
        self.assertEqual(categoria(bio.titolo), "Rischio")
        self.assertIsNone(evento_societario(bio.titolo))
        self.assertEqual(bio.ticker, ())

    def test_collegamento_per_nome_e_ticker(self):
        nvda = sec.notizie_da_atom(ATOM, {1045810: "NVDA"})[0]
        per_nome = Strumento("NVDA", "Nvidia", "azione", "Nvidia")
        per_ticker = Strumento("NVDA", "NVIDIA", "azione", "")
        self.assertEqual(notizie_strumento(per_nome, [nvda], nvda.quando+60, 600), [nvda])
        self.assertEqual(notizie_strumento(per_ticker, [nvda], nvda.quando+60, 600), [nvda])

    def test_titoli(self):
        self.assertIn("files a current report", sec.titolo_deposito("Acme", []))
        self.assertIn("Regulation FD", sec.titolo_deposito("Acme", ["7.01", "9.01"]))
        self.assertIn("signs a material definitive agreement", sec.titolo_deposito("Acme", ["1.01", "9.01"]))
        self.assertEqual(evento_societario(sec.titolo_deposito("Acme", ["1.01"])), "Accordi")
        self.assertEqual(evento_societario(sec.titolo_deposito("Acme", ["2.01"])), "Accordi")
        self.assertEqual(categoria(sec.titolo_deposito("Acme", ["1.03"])), "Rischio")
        self.assertEqual(sec.nome_societa("APPLE INC."), "Apple Inc.")
        self.assertEqual(sec.nome_societa("Small Biotech, Inc."), "Small Biotech, Inc.")

    def test_mappa_ticker_una_volta_al_giorno(self):
        sec._TICKER.update(giorno=None, mappa={})
        letture = []
        def leggi(url):
            letture.append(url)
            return json.dumps({"0": {"cik_str": 320193, "ticker": "aapl", "title": "Apple Inc."}}).encode()
        self.assertEqual(sec.mappa_ticker(date(2026, 12, 17), leggi), {320193: "AAPL"})
        sec.mappa_ticker(date(2026, 12, 17), leggi)
        self.assertEqual(len(letture), 1)
        def rotta(url):
            raise OSError("rete")
        self.assertEqual(sec.mappa_ticker(date(2026, 12, 18), rotta), {320193: "AAPL"})
        sec._TICKER.update(giorno=None, mappa={})


if __name__ == "__main__":
    unittest.main()
