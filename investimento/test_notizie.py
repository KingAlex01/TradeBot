import unittest
from unittest import mock

import mercati
from mercati import Notizia, Strumento, notizie_strumento, radice_ticker, ticker_citati


class TickerTest(unittest.TestCase):
    def test_ticker_citati(self):
        self.assertEqual(ticker_citati("Acme Corp (NASDAQ: ACME) reports results"), ("ACME",))
        self.assertEqual(ticker_citati("Ford (NYSE: F) and $TSLA rally", "also NYSE American: XYZ"), ("F", "TSLA", "XYZ"))
        self.assertEqual(ticker_citati("Eni (BIT: ENI) firma un contratto"), ("ENI",))
        self.assertEqual(ticker_citati("Prices up $5 and US$TSLA no"), ())
        self.assertEqual(ticker_citati("Nasdaq: ACME", "(NASDAQ: ACME)"), ("ACME",))
        self.assertEqual(ticker_citati(None, ""), ())

    def test_radice(self):
        self.assertEqual(radice_ticker("ENI.MI"), "ENI")
        self.assertEqual(radice_ticker("NVDA"), "NVDA")
        self.assertIsNone(radice_ticker("^GSPC"))
        self.assertIsNone(radice_ticker("EURUSD=X"))
        self.assertIsNone(radice_ticker("BTC-EUR"))

    def test_notizie_strumento_per_ticker(self):
        acme = Strumento("ACME", "Acme Holdings", "azione", "")
        nvda = Strumento("NVDA", "Nvidia", "azione", "Nvidia")
        indice = Strumento("^GSPC", "S&P 500", "indice", "")
        con_ticker = Notizia("Leading chipmaker signs a new supply contract", "u1", 100, "PR", ticker=("ACME",))
        per_nome = Notizia("Nvidia reports results", "u2", 100, "Feed")
        self.assertEqual(notizie_strumento(acme, [con_ticker, per_nome], 200, 600), [con_ticker])
        self.assertEqual(notizie_strumento(nvda, [con_ticker, per_nome], 200, 600), [per_nome])
        self.assertEqual(notizie_strumento(indice, [con_ticker, per_nome], 200, 600), [])
        self.assertEqual(notizie_strumento(acme, [con_ticker], 1000, 600), [])

    def test_feed_rss_estrae_i_ticker_dalla_descrizione(self):
        rss = b"""<rss><channel><item><title>Acme Announces Quarterly Dividend</title>
            <link>https://www.prnewswire.com/news/acme.html</link>
            <pubDate>Thu, 17 Dec 2026 15:00:00 GMT</pubDate>
            <description>WESTERLY, R.I. -- Acme Corp (NASDAQ: ACME) announced...</description></item></channel></rss>"""
        with mock.patch.object(mercati, "scarica", return_value=rss):
            n = mercati.notizie("PR Newswire", "https://example.org")[0]
        self.assertEqual(n.ticker, ("ACME",))
        acme = Strumento("ACME", "Acme Corp", "azione", "")
        self.assertEqual(notizie_strumento(acme, [n], n.quando+60, 600), [n])


if __name__ == "__main__":
    unittest.main()
