import json
import math
import unittest
from datetime import datetime, timezone
from unittest import mock

import prezzo_realistico as pr
import uscite
from avvisi_telegram import prepara as prepara_telegram
from diario import Diario
from portafogli import Portafogli
from snapshot import codifica

INIZIO = int(datetime(2026, 12, 21, 14, 30, tzinfo=timezone.utc).timestamp())   # lunedi', dopo il 18/12
FINE = INIZIO+390*60


def barre(prezzi, inizio=INIZIO):
    return [(inizio+i*60, p, 100) for i, p in enumerate(prezzi)]


def sincrono(lavoro):
    lavoro()


class DecisioneTest(unittest.TestCase):
    T = 1_800_000_000

    def test_esempio_del_piano(self):
        e = pr.decidi(self.T, "ingresso", [(self.T-8, 20.10, 20.14), (self.T-30, 20.00, 20.02)])
        self.assertEqual((e["fonte"], e["prezzo"], e["eta_s"]), ("ask", 20.14, 8))
        self.assertAlmostEqual((20.14/20.08-1)*1e4, 29.9, places=1)
        u = pr.decidi(self.T, "uscita", [(self.T-8, 20.10, 20.14)])
        self.assertEqual((u["fonte"], u["prezzo"]), ("bid", 20.10))

    def test_quota_vecchia_poi_avanti(self):
        e = pr.decidi(self.T, "ingresso", [(self.T-18, 20.10, 20.14), (self.T+10, 20.11, 20.15), (self.T+31, 1, 1)])
        self.assertEqual((e["fonte"], e["prezzo"], e["eta_s"]), ("ask_avanti", 20.15, -10))
        u = pr.decidi(self.T, "uscita", [(self.T+29, 20.11, 20.15)])
        self.assertEqual(u["fonte"], "bid_avanti")

    def test_barra_e_non_eseguibile(self):
        e = pr.decidi(self.T, "ingresso", [], barra=20.08)
        self.assertEqual((e["fonte"], e["flag"]), ("barra_spread", "spread_10bps"))
        self.assertAlmostEqual(e["prezzo"], 20.08*1.0005)
        e = pr.decidi(self.T, "uscita", [], barra=20.08, spread_mediano=0.002)
        self.assertAlmostEqual(e["prezzo"], 20.08*0.999)
        self.assertEqual(pr.decidi(self.T, "ingresso", [])["fonte"], "non_eseguibile")

    def test_quote_non_valide_ignorate(self):
        quote = [(self.T-1, 10.0, 10.5), (self.T-2, 0, 10.0), (self.T-3, 10.1, 10.0), (self.T-4, None, 10.0)]
        self.assertEqual(pr.decidi(self.T, "ingresso", quote)["fonte"], "non_eseguibile")
        self.assertAlmostEqual(pr.spread_valido(10.0, 10.1), 0.1/10.05)

    def test_barra_di(self):
        b = barre([1.0, 2.0, 3.0])
        self.assertEqual(pr.barra_di(b, INIZIO+61), 2.0)
        self.assertIsNone(pr.barra_di(b, INIZIO+600))


class AlpacaTest(unittest.TestCase):
    def test_tempi(self):
        t = pr.tempo_alpaca("2026-12-16T15:30:01.123456789Z")
        self.assertAlmostEqual(t, datetime(2026, 12, 16, 15, 30, 1, tzinfo=timezone.utc).timestamp()+0.123456)
        self.assertEqual(pr.tempo_alpaca("2026-12-16T15:30:01Z"), pr.tempo_alpaca("2026-12-16T10:30:01-05:00"))
        self.assertEqual(pr.rfc3339(INIZIO), "2026-12-21T14:30:00Z")
        self.assertEqual(pr.rfc3339(INIZIO+0.5), "2026-12-21T14:30:00.500000Z")

    def test_quote_storiche_richiesta_e_lettura(self):
        risposta = mock.MagicMock()
        risposta.__enter__.return_value.read.return_value = json.dumps({"quotes": [
            {"t": "2026-12-21T14:31:55.5Z", "bp": 9.99, "ap": 10.01, "bs": 1, "as": 2}],
            "symbol": "ACME", "next_page_token": None}).encode()
        with mock.patch.object(pr, "urlopen", return_value=risposta) as apri:
            quote = pr.quote_storiche("ACME", INIZIO+105, INIZIO+120, "k", "s", "desc", 50)
        richiesta = apri.call_args[0][0]
        self.assertTrue(richiesta.full_url.startswith("https://data.alpaca.markets/v2/stocks/ACME/quotes?"))
        for pezzo in ("feed=iex", "sort=desc", "limit=50", "start=2026-12-21T14%3A31%3A45Z"):
            self.assertIn(pezzo, richiesta.full_url)
        self.assertEqual(richiesta.get_header("Apca-api-key-id"), "k")
        self.assertEqual(quote, [(INIZIO+115.5, 9.99, 10.01)])

    def test_limitatore(self):
        orologio = [0.0]
        dormite = []

        def dormi(s):
            dormite.append(s)
            orologio[0] += s
        lim = pr.Limitatore(3, 60, orologio=lambda: orologio[0], dormi=dormi)
        for _ in range(4):
            lim.attendi()
        self.assertEqual(dormite, [60.0])


class LettoreTest(unittest.TestCase):
    def setUp(self):
        self.d = Diario(":memory:")
        self.db = self.d.db
        self.addCleanup(self.db.close)
        prepara_telegram(self.db)
        Portafogli(self.db)
        uscite.prepara_z(self.db)
        self.diretta, self.storico = [], []
        self.quota_diretta = None
        self.l = pr.Lettore(self.db, lambda: ("k", "s"), leggi_diretta=self.leggi_diretta,
                            leggi_storico=self.leggi_storico, avvia=sincrono)
        self.l.limite_storico = self.l.limite_diretta = mock.Mock()

    def leggi_diretta(self, simboli, key, secret):
        self.diretta.append(tuple(simboli))
        return {"ACME": self.quota_diretta} if self.quota_diretta else {}

    def leggi_storico(self, simbolo, inizio, fine, key, secret, ordine, limite):
        self.storico.append((simbolo, inizio, fine, ordine))
        if ordine == "desc":
            return [(fine-5, 9.99, 10.01)]
        return []

    def segnale(self, accettato, giorno="2026-12-21", valuta="USD", simbolo="ACME"):
        with self.db:
            sid = self.db.execute("""INSERT INTO segnali(giorno,simbolo,valuta,segnale,fine,prezzo,titolo,link,pubblicata,
                regola,entrata,barra_entrata,prova) VALUES(?,?,?,?,?,10,'t','',?,'Eventi annunciati',10,?,'in corso')
                RETURNING id""", (giorno, simbolo, valuta, accettato-20, FINE, accettato-60, accettato-30)).fetchone()[0]
            self.db.execute("INSERT INTO riscontri_avviso(segnale_id,tipo,accettato) VALUES(?,'ingresso',?)",
                            (sid, accettato))
        return sid

    def riga(self, sid, ruolo="segnale", lato="ingresso", uscita="A"):
        return self.db.execute("""SELECT * FROM prezzo_realistico WHERE segnale_id=? AND ruolo=? AND lato=? AND uscita=?""",
                               (sid, ruolo, lato, uscita)).fetchone()

    def test_ingresso_in_diretta(self):
        t0 = INIZIO+3600
        sid = self.segnale(t0)
        self.quota_diretta = (t0+112, 10.00, 10.04)
        self.l.passo(t0+100)                     # pianifica, ma e' presto per leggere
        self.assertEqual(self.diretta, [])
        a = self.db.execute("SELECT modo, t_obiettivo FROM prezzo_attese").fetchone()
        self.assertEqual((a["modo"], a["t_obiettivo"]), ("diretta", t0+120))
        self.l.passo(t0+106)                     # t*-14 s: prima lettura
        self.l.passo(t0+108)                     # meno di 5 s dopo: nessuna lettura
        self.l.passo(t0+112)
        self.assertEqual(self.diretta, [("ACME",), ("ACME",)])
        self.l.passo(t0+156)                     # dopo t*+35 s: decide
        r = self.riga(sid)
        self.assertEqual((r["fonte"], r["prezzo"], r["eta_s"], r["chiusura_barra"]), ("ask", 10.04, 8, 10))
        self.assertIn("diretta", r["flag"])
        self.assertEqual(self.storico, [])

    def test_diretta_senza_quote_passa_allo_storico(self):
        t0 = INIZIO+3600
        sid = self.segnale(t0)
        self.l.passo(t0+106)
        self.l.passo(t0+156)
        self.assertIsNone(self.riga(sid))
        self.assertEqual(self.db.execute("SELECT modo FROM prezzo_attese").fetchone()[0], "storico")
        self.l.passo(t0+120+30+pr.RITARDO_STORICO-1)
        self.assertEqual(self.storico, [])       # lo storico gratuito non ha gli ultimi 15 minuti
        self.l.passo(t0+120+30+pr.RITARDO_STORICO+1)
        self.l.passo(t0+120+30+pr.RITARDO_STORICO+2)
        r = self.riga(sid)
        self.assertEqual((r["fonte"], r["prezzo"], r["ts_quota"]), ("ask", 10.01, t0+115))
        self.assertEqual(self.storico[0], ("ACME", t0+105, t0+120, "desc"))

    def test_pianificato_tardi_va_allo_storico_e_non_usd_ignorato(self):
        self.segnale(INIZIO+3600)
        self.segnale(INIZIO+3700, valuta="EUR", simbolo="ENI.MI")
        self.l.passo(INIZIO+3600+200)
        attese = self.db.execute("SELECT simbolo, modo FROM prezzo_attese").fetchall()
        self.assertEqual([tuple(a) for a in attese], [("ACME", "storico")])

    def test_errore_di_rete_riprova(self):
        t0 = INIZIO+3600
        sid = self.segnale(t0)
        self.l.leggi_storico = mock.Mock(side_effect=OSError("rete"))
        ora = t0+120+30+pr.RITARDO_STORICO+5
        self.l.passo(ora)
        self.l.passo(ora+1)
        a = self.db.execute("SELECT stato, tentativi, prossimo, errore FROM prezzo_attese").fetchone()
        self.assertEqual((a["stato"], a["tentativi"], a["errore"]), ("attesa", 1, "rete"))
        self.assertEqual(a["prossimo"], ora+1+60)
        self.assertIsNone(self.riga(sid))

    def test_oltre_la_seduta(self):
        sid = self.segnale(FINE-60)
        self.l.passo(FINE-50)
        r = self.riga(sid)
        self.assertEqual((r["fonte"], r["flag"]), ("non_eseguibile", "senza_quote_e_barra,oltre_la_seduta"))

    def test_uscita_A_e_controllo_a_fine_seduta(self):
        prezzi = [10.0]*60 + [10.0+0.01*i for i in range(1, 331)]
        t0 = INIZIO+60*60+30
        sid = self.segnale(t0)
        with self.db:
            self.db.execute("""INSERT INTO portafoglio(segnale_id,strategia,gruppo,giorno,simbolo,valuta,aperta,prezzo_in,
                euro,fine,stato,chiusa,prezzo_out,motivo) VALUES(?,'A','avvisi','2026-12-21','ACME','USD',?,10,1000,?,
                'chiusa',?,10.5,'obiettivo')""", (sid, INIZIO+60*60, FINE, INIZIO+110*60))
            self.db.execute("INSERT INTO barre_giorno VALUES('2026-12-21','ACME','USD',?,?,?,0,1,1)",
                            (INIZIO, FINE, codifica(barre(prezzi))))
        uscite.aggiorna_z(self.db, FINE+60)
        ora = FINE+pr.RITARDO_STORICO+600
        for k in range(40):
            self.l.passo(ora+k*11)
        uscita = self.riga(sid, lato="uscita")
        self.assertEqual((uscita["fonte"], uscita["prezzo"], uscita["t_ingresso"]), ("bid", 9.99, t0))
        self.assertEqual(uscita["t_obiettivo"], INIZIO+110*60+120)
        controlli = self.db.execute("""SELECT COUNT(*) FROM prezzo_realistico WHERE segnale_id=? AND ruolo='controllo'
            AND lato='ingresso' AND fonte='ask'""", (sid,)).fetchone()[0]
        piano = self.db.execute("SELECT controlli FROM prezzo_pianificati WHERE segnale_id=?", (sid,)).fetchone()[0]
        self.assertGreater(piano, 50)
        self.assertEqual(controlli, piano)
        legati = self.db.execute("""SELECT COUNT(*) FROM prezzo_realistico u JOIN prezzo_realistico i
            ON i.segnale_id=u.segnale_id AND i.ruolo='controllo' AND i.lato='ingresso' AND i.t0=u.t_ingresso
            WHERE u.segnale_id=? AND u.ruolo='controllo' AND u.lato='uscita' AND u.uscita='A'""", (sid,)).fetchone()[0]
        pianificate = self.db.execute("""SELECT COUNT(*) FROM prezzo_attese WHERE segnale_id=? AND ruolo='controllo'
            AND lato='uscita' AND uscita='A'""", (sid,)).fetchone()[0]
        chiuse = sum(uscite.percorri([b for b in barre(prezzi)], i, FINE, uscite.ATTUALE, 60)["stato"] == "chiusa"
                     for i in pr.ingressi_controllo(barre(prezzi), INIZIO, FINE, t0-60, t0-20))
        self.assertEqual(pianificate, chiuse)     # anche le uscite con lo stesso innesco (fine seduta)
        self.assertEqual(legati, chiuse)
        self.assertTrue(self.riga(sid, lato="uscita", uscita="Z"))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM prezzo_attese WHERE stato='attesa'").fetchone()[0], 0)

    def test_senza_chiavi_nessuna_rete(self):
        l = pr.Lettore(self.db, lambda: ("", ""), leggi_diretta=self.leggi_diretta, leggi_storico=self.leggi_storico,
                       avvia=sincrono)
        self.segnale(INIZIO+3600)
        l.passo(INIZIO+3600+106)
        self.assertEqual((self.diretta, self.storico), ([], []))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM prezzo_attese").fetchone()[0], 1)


class MigrazioneTest(unittest.TestCase):
    def test_chiave_vecchia_ricreata(self):
        import sqlite3
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        with db:
            db.execute(pr.SCHEMA_ATTESE.replace(", t_ingresso))", "))"))
            db.execute(pr.SCHEMA_REALISTICO.replace(", t_ingresso))", "))"))
            db.execute("""CREATE TABLE prezzo_pianificati(segnale_id INTEGER PRIMARY KEY, controlli INTEGER, creato REAL)""")
            db.execute("""INSERT INTO prezzo_attese(segnale_id,ruolo,lato,uscita,t0,t_obiettivo,t_ingresso,simbolo)
                VALUES(1,'controllo','uscita','A',100,220,40,'ACME')""")
            db.execute("INSERT INTO prezzo_pianificati VALUES(1,5,0)")
        pr.prepara(db)
        pr.prepara(db)
        chiave = [c[1] for c in sorted(db.execute("PRAGMA table_info(prezzo_attese)"), key=lambda c: c[5]) if c[5]]
        self.assertEqual(chiave, ["segnale_id", "ruolo", "lato", "uscita", "t0", "t_ingresso"])
        self.assertEqual(db.execute("SELECT COUNT(*) FROM prezzo_attese").fetchone()[0], 1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM prezzo_pianificati").fetchone()[0], 0)
        with db:   # stessa uscita, altro ingresso: ora entra
            db.execute("""INSERT INTO prezzo_attese(segnale_id,ruolo,lato,uscita,t0,t_obiettivo,t_ingresso,simbolo)
                VALUES(1,'controllo','uscita','A',100,220,45,'ACME')""")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM prezzo_attese").fetchone()[0], 2)
        self.assertTrue(db.execute("SELECT 1 FROM sqlite_master WHERE name='ix_attese_stato'").fetchone())


class MotoreTest(unittest.TestCase):
    def test_il_motore_crea_le_tabelle_e_il_lettore(self):
        import os
        from motore import Motore
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": ""}):
            m = Motore(":memory:", diretta=False)
        self.addCleanup(m.diario.db.close)
        tabelle = {r[0] for r in m.diario.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"prezzo_realistico", "prezzo_attese", "uscita_z", "registro_prove"} <= tabelle)
        m.aggiorna_prezzi_realistici(INIZIO)
        self.assertTrue(math.isfinite(m.lettore.prossimo_piano))


if __name__ == "__main__":
    unittest.main()
