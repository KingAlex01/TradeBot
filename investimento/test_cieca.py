import os
import unittest
from datetime import datetime
from unittest import mock

import dashboard_telegram as d
import servizio
from diario import NOTA_CIECA, Diario, modalita_cieca
from mercati import Prezzi
from motore import Motore
from sorveglianza import Sorveglianza, riepilogo_giorno
from test_portafogli import FINE, INIZIO, PERCORSO, barre


def codici(risposta):
    return [b["callback_data"] for riga in risposta["tastiera"]["inline_keyboard"] for b in riga]


class Finto:
    """Motore minimo per la sorveglianza."""
    def __init__(self, ora):
        self.versione, self.ultima_scansione, self.errori_fonti, self.letture = 1, ora-30, {}, {}
        self.ultimo_stato = ""


class CiecaTest(unittest.TestCase):
    def setUp(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": ""}):
            self.m = Motore(":memory:", diretta=False)
        self.db = self.m.diario.db
        self.addCleanup(self.db.close)

    def chiusura(self):
        """Un segnale avvisato che il portafoglio A chiude all'obiettivo."""
        with self.db:
            self.db.execute("INSERT INTO telegram_chat VALUES(1,'bot',123,X'')")
            self.db.execute("""INSERT INTO segnali(giorno,simbolo,valuta,segnale,fine,prezzo,titolo,link,regola,avvisato,
                manuale,prova,entrata,uscita,barra_entrata) VALUES('2026-12-16','ACME','USD',?,?,100,'t','',
                'Eventi annunciati',1,'da valutare','Obiettivo +5%',100,105,?)""",
                (INIZIO+30*60-30, FINE, INIZIO+30*60))
        self.m.prezzi = {"ACME": Prezzi("USD", INIZIO, FINE, 0, barre(PERCORSO), 100)}
        self.m.aggiorna_portafogli(INIZIO+len(PERCORSO)*60)
        return self.db.execute("SELECT COUNT(*) FROM telegram_coda WHERE tipo LIKE 'Portafoglio %'").fetchone()[0]

    def test_predefinito_spento(self):
        self.assertFalse(self.m.diario.cieca())
        self.assertFalse(modalita_cieca(self.db))
        self.assertGreater(self.chiusura(), 0)

    def test_comando_e_chiusure_non_inviate(self):
        self.assertIn("Usa /cieca on", servizio.esegui_comando(self.m, "/cieca"))
        self.assertIn("Modalità cieca attiva", servizio.esegui_comando(self.m, "/cieca on"))
        self.assertTrue(self.m.diario.cieca())
        self.assertEqual(self.chiusura(), 0)
        self.assertEqual(self.db.execute("SELECT stato FROM portafoglio WHERE strategia='A'").fetchone()[0], "chiusa")
        self.assertIn("spenta", servizio.esegui_comando(self.m, "/cieca off"))
        self.assertFalse(self.m.diario.cieca())

    def test_comandi_senza_rendimenti(self):
        self.chiusura()
        ora = INIZIO+len(PERCORSO)*60
        prima = servizio.esegui_comando(self.m, "/portafoglio", ora)
        self.assertIn("netti", prima)
        servizio.esegui_comando(self.m, "/cieca on")
        for comando in ("/portafoglio", "/conto", "/statistiche", "/riepilogo", "/segnali"):
            testo = servizio.esegui_comando(self.m, comando, ora)
            for vietato in ("€", "netti", "in utile", "Obiettivo +5%", "+5.00%", "RENDIMENTO", "valore"):
                self.assertNotIn(vietato, testo, (comando, vietato))
        self.assertIn(NOTA_CIECA, servizio.esegui_comando(self.m, "/statistiche", ora))
        self.assertIn("prova conclusa", servizio.esegui_comando(self.m, "/segnali", ora))
        self.assertIn("Oggi · segnali avvisati: 1 segnali · operazioni", servizio.esegui_comando(self.m, "/portafoglio", ora))

    def test_dashboard_verifica_e_impostazioni(self):
        ora = INIZIO+3600
        home = d.gestisci(self.m, "d|home||0", ora, servizio.esegui_comando)
        self.assertIn("d|verif||0", codici(home))
        verifica = d.gestisci(self.m, "d|verif||0", ora, servizio.esegui_comando)
        self.assertIn("TradeBot · verifica 2027", verifica["testo"])
        self.assertIn("in raccolta", verifica["testo"])
        self.assertEqual(verifica["testo"], d.gestisci(self.m, "d|verif||0", ora, servizio.esegui_comando)["testo"])
        r = d.gestisci(self.m, "d|cie|on|0", ora, servizio.esegui_comando)
        self.assertTrue(self.m.diario.cieca())
        self.assertIn("Modalità cieca: attiva", r["testo"])
        self.assertIn("d|cie|off|0", codici(r))
        for c in codici(r) + codici(home):
            self.assertLessEqual(len(c.encode()), 64)
        self.assertIn("/verifica", servizio.AIUTO)
        self.assertIn(("verifica", "campione di verifica 2027: processo e qualità dei dati"), d.COMANDI_MENU)


class CiecaSorveglianzaTest(unittest.TestCase):
    def setUp(self):
        self.d = Diario(":memory:")
        self.db = self.d.db
        self.addCleanup(self.db.close)
        with self.db:
            self.db.execute("""INSERT INTO segnali(giorno,simbolo,regola,avvisato,entrata,uscita,prova,segnale)
                VALUES('2026-12-16','NVDA','Eventi annunciati',1,100,105,'Obiettivo +5%',1)""")

    def test_riepilogo_serale(self):
        self.assertIn("NVDA +5.00%", riepilogo_giorno(self.db, "2026-12-16"))
        self.d.imposta_cieca(True)
        testo = riepilogo_giorno(self.db, "2026-12-16")
        self.assertIn("Prove concluse oggi: 1", testo)
        self.assertIn("Notizie: 1 segnali (1 avvisati)", testo)
        for vietato in ("+5.00%", "€", "valore"):
            self.assertNotIn(vietato, testo)
        self.assertIn(NOTA_CIECA, testo)

    def test_report_mensile_e_settimanale(self):
        self.d.imposta_cieca(True)
        s = Sorveglianza(self.db, 0)
        primo = datetime(2027, 1, 1, 9, 5).timestamp()
        mensili = [x for x in s.controlla(Finto(primo), primo) if isinstance(x, tuple)]
        self.assertEqual(len(mensili), 2)
        self.assertTrue(all(png is None for _, png in mensili))
        self.assertTrue(all(NOTA_CIECA in testo or "Nessuna operazione" in testo for testo, _ in mensili))
        sabato = datetime(2027, 1, 2, 10, 5).timestamp()
        settimanale = [x for x in s.controlla(Finto(sabato), sabato) if isinstance(x, str) and x.startswith("Report")]
        self.assertEqual(len(settimanale), 1)
        self.assertIn("STATISTICHE · modalità cieca", settimanale[0])
        self.assertNotIn("RENDIMENTO", settimanale[0])


if __name__ == "__main__":
    unittest.main()
