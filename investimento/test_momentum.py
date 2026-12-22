import unittest
from datetime import datetime

import backtest
import momentum
from avvisi_telegram import testo
from diario import Diario
from mercati import Prezzi, Strumento
from momentum import REGOLA_MOMENTUM, cerca, esamina_momentum
from statistiche import report, simula_uscita

INIZIO = 1_000_020
FINE = INIZIO + 390*60


def seduta(chiusure, volumi=None, precedente=100, salta=()):
    volumi = volumi or [100]*len(chiusure)
    barre = [(INIZIO+i*60, c, v) for i, (c, v) in enumerate(zip(chiusure, volumi)) if i not in salta]
    return Prezzi("USD", INIZIO, FINE, 0, barre, precedente)


def ora_di(p):
    return p.barre[-1][0]+90


def rottura_apertura(n_dopo=6, volume_finale=400):
    """15 minuti in un range 100-101, poi laterale, poi rottura con volume nelle ultime due barre."""
    chiusure = [100 + (i % 2) for i in range(15)] + [100.5]*n_dopo + [101.2, 101.4]
    volumi = [100]*(len(chiusure)-2) + [volume_finale]*2
    return chiusure, volumi


class SchemiTest(unittest.TestCase):
    def test_range_apertura(self):
        p = seduta(*rottura_apertura())
        r = cerca("X", p, ora_di(p))
        self.assertEqual(r.schema, "Range d'apertura")
        self.assertEqual(r.livello, 101)
        self.assertAlmostEqual(r.rapporto, 4)
        self.assertEqual(r.quando, p.barre[-2][0]+60)

    def test_volume_insufficiente_o_dati_vecchi(self):
        p = seduta(*rottura_apertura(volume_finale=120))
        self.assertIsNone(cerca("X", p, ora_di(p)))
        p = seduta(*rottura_apertura())
        self.assertIsNone(cerca("X", p, ora_di(p)+300))          # barra non fresca
        tardi = Prezzi("USD", INIZIO, p.barre[-1][0]+600, 0, p.barre, 100)
        self.assertIsNone(cerca("X", tardi, ora_di(p)))           # ultimi 15 minuti

    def test_lacune(self):
        chiusure, volumi = rottura_apertura(n_dopo=20)
        # Un minuto mancante prima della finestra finale non blocca la ricerca.
        p = seduta(chiusure, volumi, salta={16})
        self.assertEqual(cerca("X", p, ora_di(p)).schema, "Range d'apertura")
        # Un minuto mancante nell'apertura impedisce il range d'apertura.
        p = seduta(chiusure, volumi, salta={3})
        self.assertIsNone(momentum.range_apertura("X", p, p.barre))
        # Un minuto mancante nelle ultime 12 barre blocca tutto.
        p = seduta(chiusure, volumi, salta={len(chiusure)-4})
        self.assertIsNone(cerca("X", p, ora_di(p)))

    def test_nuovo_massimo(self):
        chiusure = [100 + (i % 3)*0.1 for i in range(140)] + [100.3]*10 + [100.9, 101.0]
        volumi = [100]*(len(chiusure)-2) + [300, 300]
        p = seduta(chiusure, volumi)
        r = cerca("X", p, ora_di(p))
        self.assertEqual(r.schema, "Nuovo massimo")
        # Senza un rialzo sufficiente in 12 minuti non c'e' segnale.
        piatto = [100]*150 + [100.01, 100.02]
        p = seduta(piatto, [100]*150+[300, 300])
        self.assertIsNone(cerca("X", p, ora_di(p)))

    def test_gap_confermato(self):
        chiusure = [104, 104.5, 104.2, 104.4, 104.3, 104.1, 104.6, 104.8]
        p = seduta(chiusure, [1000]*8, precedente=100)
        r = cerca("X", p, ora_di(p), volume_medio=1000)
        self.assertEqual(r.schema, "Gap confermato")
        self.assertGreater(r.rapporto, 2)
        self.assertIsNone(cerca("X", p, ora_di(p)))               # senza volume medio giornaliero
        p = seduta(chiusure, [1000]*8, precedente=103)            # gap sotto il 3%
        self.assertIsNone(cerca("X", p, ora_di(p), volume_medio=1000))

    def test_esamina_esclude_titoli_con_notizia_e_non_azioni(self):
        p = seduta(*rottura_apertura())
        lista = [Strumento("A", "A", "azione", ""), Strumento("B", "B", "azione", ""), Strumento("C", "C", "indice", "")]
        out = esamina_momentum(lista, {"A": p, "B": p, "C": p}, ora_di(p), con_notizia={"B"})
        self.assertEqual([r.simbolo for r in out], ["A"])


class RegistrazioneTest(unittest.TestCase):
    def setUp(self):
        self.d = Diario(":memory:")
        self.addCleanup(self.d.db.close)
        self.p = seduta(*rottura_apertura())
        self.r = cerca("X", self.p, ora_di(self.p))

    def test_solo_registro_predefinito_e_una_al_giorno(self):
        self.assertFalse(self.d.momentum_avvisi())
        self.assertFalse(self.d.registra_momentum(self.r, {"X": self.p}, ora_di(self.p), contesto={"punteggio": 1}))
        riga = self.d.db.execute("SELECT * FROM segnali").fetchone()
        self.assertEqual((riga["regola"], riga["manuale"], riga["avvisato"], riga["prova"]),
                         (REGOLA_MOMENTUM, "solo registro", 0, "attesa"))
        self.assertEqual(riga["editore"], "Range d'apertura")
        snap = self.d.db.execute("SELECT esito,motivo FROM snapshot_candidati").fetchone()
        self.assertEqual(tuple(snap), ("solo registro", "Range d'apertura"))
        self.assertEqual(self.d.db.execute("SELECT COUNT(*) FROM barre_giorno").fetchone()[0], 1)
        # Una seconda rottura lo stesso giorno non viene registrata.
        altra = momentum.Rottura("X", "Nuovo massimo", "altro", self.r.quando+600, 1, 1, 3, 0.01)
        self.assertFalse(self.d.registra_momentum(altra, {"X": self.p}, ora_di(self.p)+600))
        self.assertEqual(self.d.db.execute("SELECT COUNT(*) FROM segnali").fetchone()[0], 1)

    def test_avvisi_attivi_e_limite_giornaliero(self):
        self.d.imposta_momentum(True)
        self.assertTrue(self.d.registra_momentum(self.r, {"X": self.p}, ora_di(self.p)))
        with self.d.db:
            self.d.db.execute("UPDATE preferenze_avvisi SET massimo=1")
        r2 = momentum.Rottura("Y", "Range d'apertura", "y", self.r.quando, 1, 1, 3, 0.01)
        self.assertFalse(self.d.registra_momentum(r2, {"Y": self.p}, ora_di(self.p)))

    def test_niente_momentum_se_il_titolo_ha_gia_un_segnale_da_notizia(self):
        self.d.imposta_momentum(True)
        giorno = datetime.fromtimestamp(ora_di(self.p)).date().isoformat()
        with self.d.db:
            self.d.db.execute("INSERT INTO segnali(giorno,simbolo,regola,avvisato) VALUES(?,?,?,1)",
                              (giorno, "X", "Eventi riconosciuti da Groq"))
        self.assertFalse(self.d.registra_momentum(self.r, {"X": self.p}, ora_di(self.p)))
        self.assertEqual(self.d.db.execute("SELECT COUNT(*) FROM segnali WHERE regola=?",
                                           (REGOLA_MOMENTUM,)).fetchone()[0], 0)

    def test_testo_telegram_e_statistiche(self):
        self.d.imposta_momentum(True)
        self.d.registra_momentum(self.r, {"X": self.p}, ora_di(self.p))
        r = dict(self.d.db.execute("SELECT * FROM segnali").fetchone())
        msg = testo(dict(r, messaggio=None, tipo="ingresso", scade=r["segnale"]+180))
        self.assertIn(REGOLA_MOMENTUM, msg)
        self.assertIn("Nessun titolo recente", msg)
        self.assertNotIn("Documento", msg)
        self.assertIn(f"Regola «{REGOLA_MOMENTUM}»", report(self.d.db))


class BacktestTest(unittest.TestCase):
    def test_lacuna_tollerata(self):
        barre = [(0, 100, 1), (60, 100, 1), (240, 106, 1)]
        self.assertIsNone(simula_uscita(barre, 0, 10_000))
        self.assertAlmostEqual(simula_uscita(barre, 0, 10_000, lacuna=180), 0.06)

    def test_rigioca_prima_rottura(self):
        chiusure, volumi = rottura_apertura()
        chiusure += [101.5 + i*0.2 for i in range(40)]
        volumi += [400]*40
        r = backtest.rigioca("X", seduta(chiusure, volumi), None, {})
        self.assertEqual(r["schema"], "Range d'apertura")
        self.assertAlmostEqual(r["lordo"], 0.05, delta=0.005)

    def test_taglia(self):
        p = seduta([1, 2, 3, 4])
        x = backtest.taglia([p], INIZIO+150)
        self.assertEqual(len(x.barre), 2)
        self.assertIsNone(backtest.taglia([p], INIZIO-1))


if __name__ == "__main__":
    unittest.main()
