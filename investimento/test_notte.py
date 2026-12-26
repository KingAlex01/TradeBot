import math
import unittest
from datetime import date, datetime, timezone

import notte
import prezzo_realistico
import uscite
from avvisi_telegram import prepara as prepara_telegram
from diario import Diario
from mercati import Prezzi
from portafogli import Portafogli, costo_completo
from snapshot import aggiorna_barre, codifica

# Giovedi' 17/12/2026 e venerdi' 18/12/2026, seduta 14:30-21:00 UTC.
INIZIO = int(datetime(2026, 12, 17, 14, 30, tzinfo=timezone.utc).timestamp())
FINE = INIZIO+390*60
DOMANI = INIZIO+86400
FINE_DOMANI = DOMANI+390*60


def barre(prezzi, inizio=INIZIO):
    return [(inizio+i*60, p, 100) for i, p in enumerate(prezzi)]


class CalendarioTest(unittest.TestCase):
    def test_prossima_seduta(self):
        self.assertEqual(uscite.prossima_seduta(date(2026, 12, 17)), date(2026, 12, 18))
        self.assertEqual(uscite.prossima_seduta(date(2026, 12, 18)), date(2026, 12, 21))   # fine settimana
        self.assertEqual(uscite.prossima_seduta(date(2026, 12, 24)), date(2026, 12, 28))   # Natale
        self.assertEqual(uscite.prossima_seduta(date(2027, 3, 25)), date(2027, 3, 29))     # Venerdi' santo
        self.assertFalse(uscite.seduta_nyse(date(2027, 1, 18)))


class MisuraTest(unittest.TestCase):
    def test_uscita_alla_chiusura_del_giorno_dopo(self):
        b0 = barre([100.0]*390)
        b2 = barre([102.0, 95.0] + [101.0]*388, DOMANI)
        m = notte.misura(b0, 60, b2, FINE_DOMANI, 0.004)
        self.assertEqual(m["esito"], "chiusura")
        self.assertEqual(m["t_innesco"], FINE_DOMANI-300)
        self.assertEqual(m["p_uscita"], 101.0)
        self.assertAlmostEqual(m["gap_apertura"], 0.02)
        self.assertAlmostEqual(m["minimo"], -0.05)
        self.assertAlmostEqual(m["r_netto"], 0.01-0.004)

    def test_senza_barre_all_uscita(self):
        m = notte.misura(barre([100.0]*390), 60, barre([101.0]*30, DOMANI), FINE_DOMANI, 0.004)
        self.assertEqual((m["esito"], m["flag"]), ("buco_dati", "senza_prezzo_uscita"))


class SeguitiTest(unittest.TestCase):
    def setUp(self):
        self.d = Diario(":memory:")
        self.db = self.d.db
        self.addCleanup(self.db.close)
        prepara_telegram(self.db)
        Portafogli(self.db)
        prezzo_realistico.prepara(self.db)
        notte.prepara(self.db)

    def segnale(self, minuto=60, valuta="USD", simbolo="ACME"):
        with self.db:
            sid = self.db.execute("""INSERT INTO segnali(giorno,simbolo,valuta,segnale,fine,prezzo,titolo,link,pubblicata,
                regola,entrata,barra_entrata,prova) VALUES('2026-12-17',?,?,?,?,100,?,'',?,'Eventi annunciati',100,?,
                'in corso') RETURNING id""", (simbolo, valuta, INIZIO+minuto*60-20, FINE, f"t{simbolo}",
                                               INIZIO+(minuto-1)*60, INIZIO+minuto*60)).fetchone()[0]
            self.db.execute("INSERT INTO barre_giorno VALUES('2026-12-17',?,?,?,?,?,0,1,1)",
                            (simbolo, valuta, INIZIO, FINE, codifica(barre([100.0]*390))))
        return sid

    def test_ciclo_completo(self):
        sid = self.segnale()
        self.segnale(simbolo="ENI.MI", valuta="EUR")
        self.assertEqual(notte.registra(self.db, INIZIO+61*60), 1)
        self.assertEqual(notte.registra(self.db, INIZIO+62*60), 0)
        self.assertEqual(notte.simboli(self.db), {"ACME"})
        r = self.db.execute("SELECT giorno_uscita FROM notte_seguiti").fetchone()
        self.assertEqual(r[0], "2026-12-18")
        # Il giorno dopo la riga di barre_giorno nasce con la scansione e si completa con aggiorna_barre.
        p = Prezzi("USD", DOMANI, FINE_DOMANI, 0, barre([103.0]*200, DOMANI), 100)
        self.assertEqual(notte.segui(self.db, {"ACME": p}, DOMANI+200*60), 1)
        self.assertEqual(notte.aggiorna(self.db, DOMANI+200*60), 0)       # seduta non ancora completa
        p = Prezzi("USD", DOMANI, FINE_DOMANI, 0, barre([103.0]*390, DOMANI), 100)
        aggiorna_barre(self.db, {"ACME": p}, FINE_DOMANI+60)
        self.assertEqual(notte.aggiorna(self.db, FINE_DOMANI+120), 1)
        righe = self.db.execute("SELECT * FROM uscita_notte WHERE segnale_id=? ORDER BY ruolo, variante", (sid,)).fetchall()
        segnale = {r["variante"]: r for r in righe if r["ruolo"] == "segnale"}
        self.assertAlmostEqual(segnale["N0"]["r_lordo"], 0.03)
        self.assertAlmostEqual(segnale["N0"]["r_netto"], 0.03-costo_completo("USD"))
        self.assertEqual(segnale["N15"]["t_ingresso"], INIZIO+75*60)
        controlli = [r for r in righe if r["ruolo"] == "controllo"]
        self.assertGreater(len(controlli), 50)
        self.assertEqual(self.db.execute("SELECT stato FROM notte_seguiti").fetchone()[0], "fatta")
        self.assertIn("N0 · ingresso al segnale: 1 prove", Portafogli(self.db).testo(FINE_DOMANI+120))

    def test_letture_realistiche_solo_con_ingresso_realistico(self):
        sid = self.segnale()
        with self.db:
            self.db.execute("""INSERT INTO prezzo_attese(segnale_id,ruolo,lato,uscita,t0,t_obiettivo,t_ingresso,simbolo,
                giorno,fine,stato) VALUES(?,'segnale','ingresso','A',?,?,?,'ACME','2026-12-17',?,'fatta')""",
                (sid, INIZIO+61*60, INIZIO+63*60, INIZIO+61*60, FINE))
        notte.registra(self.db, INIZIO+61*60)
        with self.db:
            self.db.execute("INSERT INTO barre_giorno VALUES('2026-12-18','ACME','USD',?,?,?,0,1,1)",
                            (DOMANI, FINE_DOMANI, codifica(barre([101.0]*390, DOMANI))))
        notte.aggiorna(self.db, FINE_DOMANI+120)
        uscite_n = self.db.execute("""SELECT uscita, ruolo, fine, giorno, t_ingresso FROM prezzo_attese WHERE lato='uscita'
            AND uscita IN ('N0','N15')""").fetchall()
        segnale = [r for r in uscite_n if r["ruolo"] == "segnale"]
        self.assertEqual(sorted(r["uscita"] for r in segnale), ["N0", "N15"])
        self.assertTrue(all(r["fine"] == FINE_DOMANI and r["giorno"] == "2026-12-18" for r in uscite_n))
        self.assertEqual([r["t_ingresso"] for r in segnale if r["uscita"] == "N0"], [INIZIO+61*60])
        controlli = [r for r in uscite_n if r["ruolo"] == "controllo"]
        self.assertEqual(len(controlli), len({r["t_ingresso"] for r in controlli}))   # stesso innesco, righe distinte
        self.assertGreater(len(controlli), 50)

    def test_seduta_saltata_diventa_buco(self):
        sid = self.segnale()
        notte.registra(self.db, INIZIO+61*60)
        self.assertEqual(notte.aggiorna(self.db, FINE_DOMANI+3600), 0)
        self.assertEqual(notte.aggiorna(self.db, FINE_DOMANI+3*86400), 1)
        r = self.db.execute("SELECT esito, flag FROM uscita_notte WHERE segnale_id=?", (sid,)).fetchone()
        self.assertEqual((r["esito"], r["flag"]), ("buco_dati", "seduta_successiva_assente"))
        self.assertEqual(self.db.execute("SELECT stato FROM notte_seguiti").fetchone()[0], "buco_dati")

    def test_seduta_sbagliata_non_aperta(self):
        self.segnale()
        notte.registra(self.db, INIZIO+61*60)
        dopo = DOMANI+3*86400            # lunedi' 21: non e' la seduta attesa (venerdi' 18)
        p = Prezzi("USD", dopo, dopo+390*60, 0, barre([103.0]*10, dopo), 100)
        self.assertEqual(notte.segui(self.db, {"ACME": p}, dopo+600), 0)


if __name__ == "__main__":
    unittest.main()
