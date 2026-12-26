import os
import unittest
from unittest import mock

import conto
import portafogli
from diario import Diario
from mercati import Prezzi
from portafogli import CAMBIO, FX_PER_LATO, SPREAD, Portafogli, costi, costo_completo, fx_per_lato, opera_in_usd
from test_portafogli import FINE, INIZIO, PERCORSO, barre


def senza_variabile():
    ambiente = {k: v for k, v in os.environ.items() if k != "OPERA_IN_USD"}
    return mock.patch.dict(os.environ, ambiente, clear=True)


class CostiUsdTest(unittest.TestCase):
    def test_predefinito_invariato(self):
        with senza_variabile():
            self.assertFalse(opera_in_usd())
            self.assertEqual(CAMBIO, 0.0015)
            self.assertEqual(FX_PER_LATO, CAMBIO)
            self.assertAlmostEqual(costi(1000, "USD"), 1000*(SPREAD+2*CAMBIO))
            self.assertAlmostEqual(costi(1000, "EUR"), 1000*SPREAD)
            self.assertAlmostEqual(costo_completo("USD"), 0.004)
            self.assertEqual(fx_per_lato("EUR"), 0.0)

    def test_valori_accettati(self):
        for valore, atteso in (("1", True), ("si", True), ("ON", True), ("true", True), ("0", False),
                               ("off", False), ("", False)):
            with mock.patch.dict(os.environ, {"OPERA_IN_USD": valore}):
                self.assertEqual(opera_in_usd(), atteso, valore)

    def test_in_usd_niente_cambio_sul_dollaro(self):
        with mock.patch.dict(os.environ, {"OPERA_IN_USD": "1"}):
            self.assertEqual(fx_per_lato("USD"), 0.0)
            self.assertAlmostEqual(costi(1000, "USD"), 1000*SPREAD)
            # Le altre valute pagano ancora il cambio: i dollari sul conto non servono per la sterlina.
            self.assertAlmostEqual(costi(1000, "GBP"), 1000*(SPREAD+2*FX_PER_LATO))

    def test_portafogli_e_conto_usano_lo_stesso_costo(self):
        d = Diario(":memory:")
        self.addCleanup(d.db.close)
        pf = Portafogli(d.db)
        with d.db:
            d.db.execute("""INSERT INTO segnali(giorno,simbolo,valuta,segnale,fine,prezzo,titolo,link,regola,avvisato,
                manuale,prova,entrata,barra_entrata) VALUES('2026-12-16','ACME','USD',?,?,100,'t','','Eventi annunciati',
                1,'da valutare','in corso',100,?)""", (INIZIO+30*60-30, FINE, INIZIO+30*60))
        pf.apri(INIZIO+40*60)
        with mock.patch.dict(os.environ, {"OPERA_IN_USD": "1"}):
            pf.aggiorna({"ACME": Prezzi("USD", INIZIO, FINE, 0, barre(PERCORSO), 100)}, INIZIO+len(PERCORSO)*60)
        a = d.db.execute("SELECT netto_eur, costi_eur FROM portafoglio WHERE strategia='A'").fetchone()
        self.assertAlmostEqual(a["costi_eur"], 1000*SPREAD)
        self.assertAlmostEqual(a["netto_eur"], 50-1000*SPREAD)
        self.assertIs(conto.costi, portafogli.costi)


if __name__ == "__main__":
    unittest.main()
