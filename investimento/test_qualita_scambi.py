import os
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

import motore
import qualita
import trend
from avvisi_telegram import prepara as prepara_telegram
from diario import Diario
from mercati import Prezzi, Strumento
from motore import Motore
from portafogli import Portafogli, costi

INIZIO = int(datetime(2026, 12, 16, 15, 30).timestamp())
INIZIO -= INIZIO % 60
FINE = INIZIO + 390*60


def prezzi_seduta(chiusure, volume=100_000, valuta="USD"):
    return Prezzi(valuta, INIZIO, FINE, 0, [(INIZIO+i*60, c, volume) for i, c in enumerate(chiusure)], chiusure[0])


def storico(volume):
    return trend.Giornaliero([(INIZIO-(30-i)*86400, 10.0, 10.5, volume) for i in range(30)])


class QualitaTest(unittest.TestCase):
    def test_prezzo_minimo(self):
        ok, motivo = qualita.idoneo(prezzi_seduta([0.49]*30), storico(10**9))
        self.assertFalse(ok)
        self.assertIn("prezzo", motivo)

    def test_controvalore_da_storico(self):
        p = prezzi_seduta([10.0]*30)
        self.assertTrue(qualita.idoneo(p, storico(1_000_000))[0])            # 10 milioni al giorno
        ok, motivo = qualita.idoneo(p, storico(100_000))                      # 1 milione al giorno
        self.assertFalse(ok)
        self.assertIn("controvalore", motivo)

    def test_controvalore_stimato_dalla_seduta(self):
        # 30 minuti su 390 con 10 $ x 100.000 al minuto: 30 milioni, in proporzione circa 390 milioni.
        self.assertTrue(qualita.idoneo(prezzi_seduta([10.0]*30), None)[0])
        self.assertFalse(qualita.idoneo(prezzi_seduta([10.0]*30, volume=100), None)[0])
        self.assertFalse(qualita.idoneo(None)[0])

    def test_motore_esclude_e_annota_una_volta(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": ""}):
            m = Motore(":memory:", diretta=False)
        self.addCleanup(m.diario.db.close)
        m.prezzi = {"PENNY": prezzi_seduta([0.5]*30), "BUONO": prezzi_seduta([20.0]*30)}
        with mock.patch.object(motore, "giornaliero", return_value=None), self.assertLogs("motore", "INFO") as log:
            self.assertFalse(m.idoneo("PENNY", INIZIO+1800))
            self.assertFalse(m.idoneo("PENNY", INIZIO+1860))
            self.assertTrue(m.idoneo("BUONO", INIZIO+1800))
        self.assertEqual(sum("PENNY" in riga for riga in log.output), 1)


class ScambiTest(unittest.TestCase):
    def setUp(self):
        self.d = Diario(":memory:")
        self.db = self.d.db
        self.addCleanup(self.db.close)
        prepara_telegram(self.db)
        self.pf = Portafogli(self.db)
        with self.db:
            self.db.execute("""INSERT INTO segnali(giorno,simbolo,valuta,segnale,fine,prezzo,titolo,link,regola,
                avvisato,manuale,prova,entrata,barra_entrata) VALUES('2026-12-16','ACME','USD',?,?,100,'t','',
                'Eventi annunciati',1,'da valutare','in corso',100,?)""", (INIZIO+30*60-30, FINE, INIZIO+30*60))
        self.pf.apri(INIZIO+31*60)
        self.prezzi = {"ACME": prezzi_seduta([100 + (i % 2)*0.05 for i in range(33)], volume=1000)}   # ultima barra: minuto 32
        self.dopo = INIZIO+33*60+5                                      # dopo la chiusura dell'ultima barra

    def stato(self, strategia):
        return self.db.execute("SELECT * FROM portafoglio WHERE strategia=?", (strategia,)).fetchone()

    def test_soglia_toccata_da_uno_scambio(self):
        scambi = {"ACME": [(self.dopo, 99.5, "USD"), (self.dopo+1, 98.95, "USD"), (self.dopo+2, 98.2, "USD")]}
        messaggi = self.pf.aggiorna(self.prezzi, self.dopo+3, scambi)
        a = self.stato("A")
        self.assertEqual((a["stato"], a["motivo"]), ("chiusa", "soglia (scambio)"))
        self.assertAlmostEqual(a["lordo"], -0.0105)          # primo scambio sotto il -1%, non il minimo
        self.assertEqual(a["chiusa"], self.dopo+1)
        self.assertAlmostEqual(a["netto_eur"], 1000*-0.0105 - costi(1000, "USD"))
        self.assertTrue(any("ACME chiusa (soglia (scambio))" in m[2] for m in messaggi))
        self.assertEqual(self.stato("C")["stato"], "chiusa")  # soglia iniziale -1,5% toccata a 98.2
        self.assertEqual(self.stato("B")["stato"], "aperta")  # sicurezza a -2% non toccata

    def test_obiettivo_toccato_da_uno_scambio(self):
        self.pf.aggiorna(self.prezzi, self.dopo+2, {"ACME": [(self.dopo, 105.2, "USD")]})
        a = self.stato("A")
        self.assertEqual(a["motivo"], "obiettivo (scambio)")
        self.assertAlmostEqual(a["lordo"], 0.052)

    def test_scambi_da_ignorare(self):
        prima = INIZIO+32*60+30                               # dentro l'ultima barra, gia' considerata
        scambi = {"ACME": [(prima, 90.0, "USD"), (self.dopo, 90.0, "EUR"), (FINE-200, 90.0, "USD")]}
        self.pf.aggiorna(self.prezzi, self.dopo+3, scambi)
        self.assertEqual({r[0] for r in self.db.execute("SELECT stato FROM portafoglio")}, {"aperta"})


class RaccoltaScambiTest(unittest.TestCase):
    def test_motore_raccoglie_e_consegna_gli_scambi(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": ""}):
            m = Motore(":memory:", diretta=False)
        self.addCleanup(m.diario.db.close)
        coda = __import__("queue").Queue()
        for t, p in ((1000, 10.0), (1001, 10.5)):
            coda.put(("tick", SimpleNamespace(simbolo="ACME", tempo=t, prezzo=p, valuta="USD", recente=lambda o: True)))
        m.live = SimpleNamespace(eventi=coda)
        m.leggi_diretta(1002)
        self.assertEqual(m.scambi["ACME"], [(1000, 10.0, "USD"), (1001, 10.5, "USD")])
        visti = {}
        with mock.patch.object(m.portafogli, "aggiorna", side_effect=lambda prezzi, ora, scambi: visti.update(scambi) or []):
            m.aggiorna_portafogli(1003)
        self.assertIn("ACME", visti)
        self.assertEqual(m.scambi, {})


if __name__ == "__main__":
    unittest.main()
