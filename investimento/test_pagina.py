import os
import unittest
from datetime import datetime, timezone
from html.parser import HTMLParser
from unittest import mock

import classifica
import classifica_v2
import dashboard_telegram as d
import notte
import pagina
import prezzo_realistico
import servizio
import uscite
from avvisi_telegram import prepara as prepara_telegram
from conto import Conto
from diario import NOTA_CIECA, Diario
from motore import Motore

INIZIO = int(datetime(2026, 12, 21, 14, 30, tzinfo=timezone.utc).timestamp())
FINE = INIZIO+390*60
MALIZIOSO = '<script>alert(1)</script><img src=x onerror=alert(2)>'


class Struttura(HTMLParser):
    """Conta i tag e controlla che ogni tag aperto (tranne quelli vuoti) venga chiuso nell'ordine giusto."""
    VUOTI = {"meta", "br", "img", "line", "circle", "polyline"}

    def __init__(self):
        super().__init__()
        self.pila, self.tag, self.errori = [], [], []

    def handle_starttag(self, tag, attrs):
        self.tag.append(tag)
        if tag not in self.VUOTI:
            self.pila.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.tag.append(tag)

    def handle_endtag(self, tag):
        if tag in self.VUOTI:
            return
        if not self.pila or self.pila[-1] != tag:
            self.errori.append(tag)
        else:
            self.pila.pop()


def analizza(dati):
    p = Struttura()
    p.feed(dati.decode("utf-8"))
    p.close()
    return p


class PaginaTest(unittest.TestCase):
    def setUp(self):
        self.d = Diario(":memory:")
        self.db = self.d.db
        self.addCleanup(self.db.close)
        prepara_telegram(self.db)
        Conto(self.db)
        prezzo_realistico.prepara(self.db)
        uscite.prepara_z(self.db)
        notte.prepara(self.db)
        classifica.prepara(self.db)
        classifica_v2.prepara(self.db)
        with self.db:
            self.db.execute("""INSERT INTO segnali(giorno,simbolo,valuta,segnale,fine,prezzo,titolo,link,regola,avvisato,
                manuale,prova,entrata,uscita,barra_entrata) VALUES('2026-12-21',?,'USD',?,?,10,?,'','Eventi annunciati',1,
                'scaduto','Obiettivo +5%',10,10.5,?)""", ("AC<b>ME", INIZIO+600, FINE, MALIZIOSO, INIZIO+660))
            for giorno, valore in (("2026-12-18", 1000.0), ("2026-12-21", 1012.5), ("2026-12-22", 1031.0)):
                self.db.execute("INSERT OR REPLACE INTO conto_storia VALUES('A',?,?)", (giorno, valore))
                self.db.execute("INSERT OR REPLACE INTO conto_storia VALUES('A notte',?,?)", (giorno, valore-5))
            self.db.execute("""INSERT INTO uscita_notte(segnale_id,ruolo,variante,t_ingresso,r_netto,esito)
                VALUES(1,'segnale','N0',1,0.012,'chiusura')""")
            self.db.execute("""INSERT INTO prezzo_realistico(segnale_id,ruolo,lato,uscita,t0,t_obiettivo,fonte,t_ingresso)
                VALUES(1,'segnale','ingresso','A',1,121,'ask',1)""")

    def test_pagina_autonoma_e_sicura(self):
        dati = pagina.genera(self.db, INIZIO+3600, stato=["Ultima scansione 15:30", MALIZIOSO])
        testo = dati.decode("utf-8")
        self.assertTrue(testo.startswith("<!DOCTYPE html>"))
        self.assertLess(len(dati), 1_000_000)
        self.assertIn("Content-Security-Policy", testo)
        p = analizza(dati)
        self.assertNotIn("script", p.tag)
        self.assertNotIn("img", p.tag)
        self.assertEqual((p.errori, p.pila), ([], []))
        self.assertNotIn("http://", testo)
        self.assertNotIn("https://", testo)
        self.assertIn("&lt;script&gt;", testo)
        self.assertIn("AC&lt;b&gt;ME", testo)
        for titolo in ("Verifica 2027", "Valore dei conti", "Segnale contro ingressi a caso", "Uscite a confronto",
                       "Ultimi 30 segnali", "Qualità dei dati"):
            self.assertIn(titolo, testo)
        self.assertIn("<polyline", testo)
        self.assertIn("stroke-dasharray", testo)              # la versione notte e' tratteggiata
        self.assertIn("1,031 €", testo)
        self.assertIn("N0 · notte", testo)
        self.assertIn('class="pos">+5.00%', testo)

    def test_modalita_cieca(self):
        testo = pagina.genera(self.db, INIZIO+3600, cieca=True).decode("utf-8")
        self.assertIn(pagina.e(NOTA_CIECA), testo)
        for nascosto in ("Valore dei conti", "Segnale contro ingressi a caso", "Uscite a confronto", "+5.00%",
                         "Obiettivo +5%", "<polyline"):
            self.assertNotIn(nascosto, testo)
        self.assertIn("conclusa", testo)
        self.assertIn("Qualità dei dati", testo)

    def test_database_minimo(self):
        db = Diario(":memory:").db
        self.addCleanup(db.close)
        dati = pagina.genera(db, INIZIO)
        self.assertEqual(analizza(dati).errori, [])
        self.assertIn("Nessun segnale", dati.decode("utf-8"))

    def test_grafici(self):
        self.assertIn("vuoto", pagina.grafico_linee([], []))
        punto = pagina.grafico_linee([("A", "#000", "-", [1000.0])], ["21/12"], 1000)
        self.assertIn("<circle", punto)
        barre = pagina.grafico_intervalli([("R", 0.01, -0.002, 0.02), ("Vuota", None, None, None)])
        self.assertEqual(barre.count("<circle"), 1)


class ComandoPaginaTest(unittest.TestCase):
    def setUp(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": ""}):
            self.m = Motore(":memory:", diretta=False)
        self.addCleanup(self.m.diario.db.close)

    def test_comando_e_pulsante(self):
        r = servizio.esegui_comando(self.m, "/pagina", INIZIO)
        nome, dati = r["documento"]
        self.assertTrue(nome.startswith("tradebot-") and nome.endswith(".html"))
        self.assertIn(b"Ultima scansione", dati)
        home = d.gestisci(self.m, "d|home||0", INIZIO, servizio.esegui_comando)
        self.assertIn("d|pag||0", [b["callback_data"] for riga in home["tastiera"]["inline_keyboard"] for b in riga])
        r = d.gestisci(self.m, "d|pag||0", INIZIO, servizio.esegui_comando)
        self.assertTrue(r["testo"].startswith("📊 Pagina HTML inviata"))
        self.assertEqual(r["documento"][0][-5:], ".html")
        self.assertIn(("pagina", "dashboard in una pagina HTML con grafici"), d.COMANDI_MENU)

    def test_mostra_manda_il_documento(self):
        c = servizio.Comandi("1:abc", 42)
        chiamate = []
        with mock.patch.object(servizio, "api", side_effect=lambda *a, **k: chiamate.append((a[1], k.get("filename")))), \
                mock.patch.object(servizio.threading, "Thread") as thread:
            thread.side_effect = lambda target, daemon: mock.Mock(start=target)
            c.mostra(dict(testo="x", tastiera={"inline_keyboard": []}, documento=("p.html", b"<html>")), 5)
            c.invia(dict(testo="Dashboard", documento=("q.html", b"<html>")))
        self.assertEqual(chiamate, [("editMessageText", None), ("sendDocument", "p.html"), ("sendDocument", "q.html")])


if __name__ == "__main__":
    unittest.main()
