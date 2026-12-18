import unittest

import rigioca
import uscite
from diario import Diario
from snapshot import codifica

INIZIO = 1_000_020
FINE = INIZIO + 390*60


def barre_sessione(prima=30, salto=0.02, dopo=None, volume_dopo=400):
    """30 minuti piatti, notizia, poi un rialzo con volume e una salita lenta."""
    chiusure = [100.0]*prima + [100*(1+salto)]*2 + (dopo or [102 + i*0.05 for i in range(200)])
    volumi = [100]*prima + [volume_dopo]*2 + [150]*(len(chiusure)-prima-2)
    return [(INIZIO+i*60, c, v) for i, (c, v) in enumerate(zip(chiusure, volumi))]


class UsciteTest(unittest.TestCase):
    def test_fissa(self):
        barre = [(i*60, p, 1) for i, p in enumerate([100, 101, 103, 106])]
        self.assertEqual(uscite.simula(barre, 0, 10_000)[1], "obiettivo")
        self.assertEqual(uscite.simula(barre, 0, 10_000, uscite.USCITE[1])[1], "obiettivo")
        self.assertAlmostEqual(uscite.simula(barre, 0, 10_000, uscite.USCITE[1])[0], 0.03)
        giu = [(i*60, p, 1) for i, p in enumerate([100, 99.5, 98.9])]
        self.assertEqual(uscite.simula(giu, 0, 10_000)[1], "soglia")
        self.assertIsNone(uscite.simula([(0, 100, 1), (180, 100, 1)], 0, 10_000))

    def test_fine_seduta(self):
        barre = [(i*60, 100+i*0.01, 1) for i in range(20)]
        self.assertEqual(uscite.simula(barre, 0, 20*60+300)[1], "fine seduta")

    def test_volatilita(self):
        tranquilla = [(i*60, 100+(i % 2)*0.05, 1) for i in range(20)]
        alto, basso = uscite.soglie(uscite.USCITE[3], tranquilla, 19)
        sigma = uscite.volatilita_30(tranquilla, 19)
        self.assertAlmostEqual(alto, tranquilla[19][1]*(1+2*sigma))
        self.assertAlmostEqual(basso, tranquilla[19][1]*(1-sigma))
        self.assertLess(alto/tranquilla[19][1]-1, 0.02)          # soglie strette su un titolo calmo
        self.assertIsNone(uscite.soglie(uscite.USCITE[3], tranquilla[:5], 4))

    def test_controllo_esclude_la_finestra(self):
        barre = [(INIZIO+i*60, 100+i*0.001, 1) for i in range(390)]
        tutti = uscite.controllo(barre, INIZIO, FINE, 0, 0)
        esclusi = uscite.controllo(barre, INIZIO, FINE, INIZIO, FINE)
        self.assertTrue(tutti)
        self.assertEqual(esclusi, [])


class RigiocoTest(unittest.TestCase):
    def setUp(self):
        self.d = Diario(":memory:")
        self.addCleanup(self.d.db.close)

    def aggiungi(self, barre, titolo="Acme reports quarterly results", minuto=30, completa=1):
        with self.d.db:
            self.d.db.execute("""INSERT INTO snapshot_candidati(giorno,simbolo,link,titolo,fonte,editore,pubblicata,
                esito,precedente,valuta,inizio,fine) VALUES('2026-12-16','ACME',?,?,'Feed','Feed',?,'scartato',100,'USD',?,?)""",
                (f"https://e.org/{titolo}", titolo, INIZIO+minuto*60-30, INIZIO, FINE))
            self.d.db.execute("INSERT OR REPLACE INTO barre_giorno VALUES('2026-12-16','ACME','USD',?,?,?,0,?,1)",
                              (INIZIO, FINE, codifica(barre), completa))

    def test_soglie_decidono_il_segnale(self):
        self.aggiungi(barre_sessione(salto=0.015, dopo=[101.5 + i*0.001 for i in range(360)]))
        righe = rigioca.eventi(self.d.db)
        self.assertEqual(len(righe), 1)
        r = rigioca.rigioca(righe, movimenti=(0.01, 0.02), volumi=(1.5, 5.0))
        combinazioni = {(x["movimento"], x["volume"]) for x in r}
        self.assertEqual(combinazioni, {(0.01, 1.5)})
        self.assertIsNotNone(r[0]["lordo"])
        self.assertIsNotNone(r[0]["controllo"])

    def test_rischio_e_ipotesi_non_segnalano(self):
        self.aggiungi(barre_sessione(), titolo="Acme could report results")
        self.assertEqual(rigioca.rigioca(rigioca.eventi(self.d.db)), [])

    def test_seduta_incompleta_esclusa(self):
        self.aggiungi(barre_sessione(), completa=0)
        self.assertEqual(rigioca.eventi(self.d.db), [])

    def test_report_e_uscite(self):
        self.aggiungi(barre_sessione())
        righe = rigioca.eventi(self.d.db)
        r = rigioca.rigioca(righe, elenco_uscite=uscite.USCITE)
        testo = rigioca.report(righe, r, uscite.USCITE)
        self.assertIn("◀ attuale", testo)
        self.assertIn("USCITE", testo)
        self.assertIn("volatilità 2σ / 1σ", testo)
        self.assertIn("Nessun evento", rigioca.report([], [], uscite.USCITE))


if __name__ == "__main__":
    unittest.main()
