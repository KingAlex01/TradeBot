import os
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

import avvisi_telegram
import uscite
from avvisi_telegram import consegna, prepara as prepara_telegram
from diario import Diario
from mercati import Prezzi
from portafogli import CAMBIO, Portafogli, SPREAD, costi
from snapshot import codifica
from sorveglianza import Sorveglianza

INIZIO = int(datetime(2026, 12, 16, 15, 30).timestamp())
INIZIO -= INIZIO % 60
FINE = INIZIO + 390*60


def barre(chiusure, inizio=INIZIO):
    return [(inizio+i*60, c, 100) for i, c in enumerate(chiusure)]


# 30 minuti piatti, ingresso al minuto 30 a 100, salita fino a 106, poi discesa a 103.
PERCORSO = [100.0]*31 + [100+i*0.5 for i in range(1, 13)] + [106-i*0.5 for i in range(1, 7)] + [103.0]*20


class PortafogliTest(unittest.TestCase):
    def setUp(self):
        self.d = Diario(":memory:")
        self.db = self.d.db
        self.addCleanup(self.db.close)
        prepara_telegram(self.db)
        self.pf = Portafogli(self.db)

    def segnale(self, avvisato=1, valuta="USD", minuto=30):
        with self.db:
            return self.db.execute("""INSERT INTO segnali(giorno,simbolo,valuta,segnale,fine,prezzo,titolo,link,
                regola,avvisato,manuale,prova,entrata,barra_entrata) VALUES('2026-12-16','ACME',?,?,?,100,'t','',
                'Eventi annunciati',?,?, 'in corso',100,?) RETURNING id""",
                (valuta, INIZIO+minuto*60-30, FINE, avvisato, "da valutare" if avvisato else "solo registro",
                 INIZIO+minuto*60)).fetchone()[0]

    def prezzi(self, chiusure, valuta="USD"):
        return {"ACME": Prezzi(valuta, INIZIO, FINE, 0, barre(chiusure), 100)}

    def test_costi(self):
        self.assertAlmostEqual(costi(1000, "EUR"), 1000*SPREAD)
        self.assertAlmostEqual(costi(1000, "USD"), 1000*(SPREAD+2*CAMBIO))

    def test_quattro_strategie_sullo_stesso_ingresso(self):
        self.segnale()
        ora = INIZIO+40*60
        self.assertEqual(self.pf.apri(ora), 1)
        self.assertEqual(self.pf.apri(ora), 0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM portafoglio").fetchone()[0], 4)
        messaggi = self.pf.aggiorna(self.prezzi(PERCORSO), INIZIO+len(PERCORSO)*60)
        r = {x["strategia"]: x for x in self.db.execute("SELECT * FROM portafoglio")}
        self.assertEqual((r["A"]["stato"], r["A"]["motivo"]), ("chiusa", "obiettivo"))
        self.assertAlmostEqual(r["A"]["lordo"], 0.05)
        self.assertAlmostEqual(r["A"]["netto_eur"], 50-costi(1000, "USD"))
        self.assertEqual(r["B"]["motivo"], "obiettivo")
        self.assertEqual((r["C"]["stato"], r["C"]["motivo"]), ("chiusa", "soglia mobile"))
        self.assertGreater(r["C"]["lordo"], 0.03)
        self.assertEqual(len([m for m in messaggi]), sum(x["stato"] == "chiusa" for x in r.values()))
        self.assertTrue(all(m[2].startswith("Portafoglio ") for m in messaggi))

    def test_aperta_poi_incompleta_senza_dati(self):
        self.segnale()
        self.pf.apri(INIZIO+31*60)
        self.assertEqual(self.pf.aggiorna(self.prezzi([100.0]*35), INIZIO+35*60), [])
        self.assertEqual(self.db.execute("SELECT DISTINCT stato FROM portafoglio").fetchall()[0][0], "aperta")
        self.pf.aggiorna({}, FINE+3601)
        self.assertEqual({x[0] for x in self.db.execute("SELECT stato FROM portafoglio")}, {"incompleta"})

    def test_registro_senza_messaggi(self):
        self.segnale(avvisato=0, valuta="EUR")
        self.pf.apri(INIZIO+40*60)
        self.assertEqual(self.pf.aggiorna(self.prezzi(PERCORSO, "EUR"), INIZIO+len(PERCORSO)*60), [])
        a = self.db.execute("SELECT gruppo, netto_eur FROM portafoglio WHERE strategia='A'").fetchone()
        self.assertEqual(a["gruppo"], "registro")
        self.assertAlmostEqual(a["netto_eur"], 50-costi(1000, "EUR"))

    def test_testo_e_report_mensile(self):
        self.segnale()
        self.pf.apri(INIZIO+40*60)
        self.pf.aggiorna(self.prezzi(PERCORSO), INIZIO+len(PERCORSO)*60)
        with self.db:
            self.db.execute("INSERT INTO barre_giorno VALUES('2026-12-16','ACME','USD',?,?,?,0,1,1)",
                            (INIZIO, FINE, codifica(barre(PERCORSO + [103.0]*320))))
        testo = self.pf.testo(INIZIO+3600)
        self.assertIn("PORTAFOGLI VIRTUALI", testo)
        self.assertIn("A · +5% / −1%: +46.00 € netti", testo)
        report, png = self.pf.report_mensile(2026, 12)
        self.assertIn("REPORT DEL MESE 12/2026", report)
        self.assertIn("ingressi a caso", report)
        self.assertTrue(png.startswith(b"\x89PNG"))
        vuoto, nessun_png = self.pf.report_mensile(2026, 11)
        self.assertIn("Nessuna operazione", vuoto)
        self.assertIsNone(nessun_png)

    def test_messaggio_consegnato_da_telegram(self):
        sid = self.segnale()
        with self.db:
            self.db.execute("INSERT INTO telegram_chat VALUES(1,'bot',123,X'')")
            self.db.execute("""INSERT INTO telegram_coda(segnale_id,tipo,creato,scade,messaggio)
                VALUES(?,?,?,?,?)""", (sid, "Portafoglio 1", 0, 4e9, "Portafoglio A · ACME chiusa"))
            self.db.execute("UPDATE telegram_coda SET stato='superato' WHERE tipo='ingresso'")
        inviati = []
        def api(token, metodo, **campi):
            inviati.append(campi.get("text"))
            return {"date": 1, "message_id": 7}
        with mock.patch.dict(os.environ, {"TELEGRAM_TOKEN": "123:abc"}), mock.patch.object(avvisi_telegram, "api", api):
            consegna(self.db)
        self.assertEqual(inviati, ["Portafoglio A · ACME chiusa"])
        stato = self.db.execute("SELECT stato FROM telegram_coda WHERE tipo='Portafoglio 1'").fetchone()[0]
        self.assertEqual(stato, "consegnato a Telegram")

    def test_report_mensile_il_primo_del_mese(self):
        s = Sorveglianza(self.db, 0)
        m = SimpleNamespace(versione=1, ultima_scansione=None, errori_fonti={}, letture={}, ultimo_stato="")
        primo = datetime(2027, 1, 1, 9, 5).timestamp()
        m.ultima_scansione = primo-30
        messaggi = s.controlla(m, primo)
        mensili = [x for x in messaggi if isinstance(x, tuple)]
        self.assertEqual(len(mensili), 2)          # portafogli per segnale e conto unico
        self.assertIn("REPORT DEL MESE 12/2026", mensili[0][0])
        self.assertIn("CONTO UNICO · mese 12/2026", mensili[1][0])
        self.assertFalse([x for x in s.controlla(m, primo+60) if isinstance(x, tuple)])


class NuoveUsciteTest(unittest.TestCase):
    def test_trailing_e_inversione(self):
        b = barre(PERCORSO)
        esito = uscite.percorri(b, 30, FINE, uscite.TRAILING, 180)
        self.assertEqual((esito["stato"], esito["motivo"]), ("chiusa", "soglia mobile"))
        # Senza obiettivo raggiunto, l'inversione chiude quando il trend si gira.
        salita_discesa = [100.0]*31 + [100+i*0.2 for i in range(1, 16)] + [103-i*0.1 for i in range(1, 60)]
        esito = uscite.percorri(barre(salita_discesa), 30, FINE, uscite.INVERSIONE, 180)
        self.assertEqual(esito["motivo"], "inversione")
        self.assertGreater(esito["rendimento"], -0.02)
        aperta = uscite.percorri(barre([100.0]*40), 30, FINE, uscite.TRAILING, 180)
        self.assertEqual(aperta["stato"], "aperta")


if __name__ == "__main__":
    unittest.main()
