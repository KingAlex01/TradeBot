import json
import math
import os
import unittest
from datetime import datetime, timezone
from unittest import mock
from urllib.error import HTTPError

import classifica
import classifica_v2 as v2
import sec
from diario import Diario
from mercati import Notizia, provenienza, testo_notizia
from snapshot import codifica

INIZIO = int(datetime(2026, 12, 21, 14, 30, tzinfo=timezone.utc).timestamp())
FINE = INIZIO+390*60

BUONA = {"is_event": True, "event_type": "contract_award", "information_status": "new", "direction": "positive",
         "relevance": 3, "cash_flow_link": "direct", "expectation_revision": "none", "promotion_flags": [],
         "dilution_flag": False, "hypothetical_or_question": False, "rationale": "Signed a $40M contract."}


def risposta(contenuto):
    r = mock.MagicMock()
    r.__enter__.return_value.read.return_value = json.dumps(
        {"choices": [{"message": {"content": contenuto if isinstance(contenuto, str) else json.dumps(contenuto)}}]}).encode()
    return r


class TestoTest(unittest.TestCase):
    def test_testo_html_e_corpo_della_notizia(self):
        self.assertEqual(testo_notizia("<p>Acme &amp; Co <b>wins</b></p><script>x()</script>\n  deal"), "Acme & Co wins deal")
        self.assertEqual(len(testo_notizia("a "*5000)), 4000)
        n = provenienza(Notizia("Acme wins", "https://e.org/a", 1, "Feed"), "<p>Testo del comunicato</p>")
        self.assertEqual(n.corpo, "Testo del comunicato")
        # Il corpo non entra nei confronti: due riprese restano uguali come prima.
        self.assertEqual(n, Notizia("Acme wins", "https://e.org/a", 1, "Feed"))
        self.assertEqual(len({n, Notizia("Acme wins", "https://e.org/a", 1, "Feed", corpo="altro")}), 1)

    def test_indice_sec(self):
        indice = """<table><tr><th>Seq</th><th>Description</th><th>Document</th><th>Type</th><th>Size</th></tr>
            <tr><td>1</td><td>8-K</td><td><a href="/ix?doc=/Archives/edgar/data/1/0001/acme-8k.htm">acme-8k.htm</a></td>
                <td>8-K</td><td>30 KB</td></tr>
            <tr><td>2</td><td>PRESS RELEASE</td><td><a href="/Archives/edgar/data/1/0001/ex99-1.htm">ex99-1.htm</a></td>
                <td>EX-99.1</td><td>12 KB</td></tr></table>"""
        self.assertEqual(sec.documento_deposito(indice), "/Archives/edgar/data/1/0001/ex99-1.htm")
        senza_ex = indice.replace("EX-99.1", "EX-10.1")
        self.assertEqual(sec.documento_deposito(senza_ex), "/Archives/edgar/data/1/0001/acme-8k.htm")
        letti = []

        def leggi(url):
            letti.append(url)
            return (indice if url.endswith("-index.htm") else "<html><p>Acme Corp reports results</p></html>").encode()
        testo = sec.testo_deposito("https://www.sec.gov/Archives/edgar/data/1/0001/0001-index.htm", leggi)
        self.assertEqual(testo, "Acme Corp reports results")
        self.assertEqual(letti[1], "https://www.sec.gov/Archives/edgar/data/1/0001/ex99-1.htm")
        with self.assertRaises(ValueError):
            sec.testo_deposito("https://falso.example/Archives/x", leggi)

    def test_anonimizza(self):
        t = v2.anonimizza("Acme Robotics Inc (NASDAQ: ACME) and $BETA sign deal on December 3, 2026 with ACME",
                          "ACME", ["Acme Robotics Inc"], ["ACME", "BETA"])
        self.assertEqual(t, "the Company and another company sign deal on [date] with the Company")
        self.assertEqual(v2.anonimizza("Acme Robotics wins", "ACME", ["Acme Robotics, Inc."]), "the Company wins")
        self.assertEqual(v2.anonimizza("A new deal", "A"), "A new deal")       # ticker di una lettera lasciato
        self.assertEqual(v2.nomi_da_titolo_sec("Nvidia Corp signs a material definitive agreement (SEC 8-K, Item 1.01)"),
                         "Nvidia Corp")

    def test_fonti(self):
        self.assertEqual(v2.categoria_fonte("SEC 8-K", "SEC EDGAR", "https://www.sec.gov/x"), "edgar_8k")
        self.assertEqual(v2.categoria_fonte("benzinga", "benzinga", ""), "benzinga")
        self.assertEqual(v2.categoria_fonte("PR Newswire", "www.prnewswire.com", ""), "prnewswire")
        self.assertTrue(v2.da_alpaca("benzinga"))
        self.assertFalse(v2.da_alpaca("PR Newswire"))
        self.assertFalse(v2.da_alpaca("Yahoo · gruppo 2"))


class SchemaTest(unittest.TestCase):
    def test_valida(self):
        self.assertEqual(v2.valida(BUONA)["relevance"], 3)
        for guasto in ({"relevance": 4}, {"relevance": True}, {"direction": "up"}, {"promotion_flags": ["x"]},
                       {"promotion_flags": ["theme_hype", "theme_hype"]}, {"is_event": "yes"}):
            self.assertIsNone(v2.valida(dict(BUONA, **guasto)), guasto)
        self.assertIsNone(v2.valida(dict(BUONA, extra=1)))
        self.assertIsNone(v2.valida({k: v for k, v in BUONA.items() if k != "rationale"}))
        self.assertEqual(len(v2.valida(dict(BUONA, rationale="x"*300))["rationale"]), 160)
        self.assertEqual(v2.interpreta("testo prima " + json.dumps(BUONA))["event_type"], "contract_award")
        self.assertIsNone(v2.interpreta("non json"))

    def test_punteggio(self):
        self.assertEqual(v2.punteggio_v2(BUONA), 1)
        self.assertEqual(v2.punteggio_v2(dict(BUONA, promotion_flags=["theme_hype"])), 0)
        self.assertEqual(v2.punteggio_v2(dict(BUONA, information_status="confirmation")), 0)
        self.assertEqual(v2.punteggio_v2(dict(BUONA, dilution_flag=True)), -1)
        self.assertEqual(v2.punteggio_v2(dict(BUONA, direction="negative")), -1)

    def test_richiesta_strict_e_riprova(self):
        v2.STRICT["attivo"] = True
        corpi = []

        def apri(req, timeout):
            corpi.append(json.loads(req.data))
            return risposta("rotto" if len(corpi) == 1 else BUONA)
        r, chiamate, errore = v2.richiedi("k", "Headline", "text", "benzinga", INIZIO, apri)
        self.assertEqual((r["direction"], chiamate, errore), ("positive", 2, None))
        primo = corpi[0]
        self.assertEqual(primo["model"], "openai/gpt-oss-20b")
        self.assertEqual(primo["temperature"], 0)
        self.assertTrue(primo["response_format"]["json_schema"]["strict"])
        self.assertIn('Text: "text"', primo["messages"][1]["content"])
        self.assertEqual(corpi[1]["messages"][-1]["content"], v2.RIPROVA)
        r, chiamate, errore = v2.richiedi("k", "H", "", "x", INIZIO, lambda req, timeout: risposta("no"))
        self.assertEqual((r, chiamate, errore), (None, 2, "schema"))

    def test_errori_http(self):
        v2.STRICT["attivo"] = True

        def errore(codice, intestazioni=None):
            def apri(req, timeout):
                raise HTTPError(req.full_url, codice, "x", intestazioni or {}, None)
            return apri
        with self.assertRaises(v2.LimiteGroq) as e:
            v2.richiedi("k", "H", "", "x", INIZIO, errore(429, {"retry-after": "90"}))
        self.assertEqual(e.exception.attesa, 90)
        with self.assertRaises(v2.LimiteGroq):
            v2.richiedi("k", "H", "", "x", INIZIO, errore(400))
        self.assertFalse(v2.STRICT["attivo"])
        self.assertEqual(v2._corpo([])["response_format"], {"type": "json_object"})
        v2.STRICT["attivo"] = True
        with self.assertRaises(ValueError):
            v2.richiedi("k", "H", "", "x", INIZIO, errore(500))

    def test_statistiche(self):
        self.assertAlmostEqual(v2.mcnemar(2, 8), 2*sum(math.comb(10, i) for i in range(3))/1024)
        self.assertEqual(v2.mcnemar(0, 0), 1.0)
        self.assertAlmostEqual(v2.kappa(20, 5, 10, 15), (35/50-(25*30+25*20)/2500)/(1-(25*30+25*20)/2500))
        self.assertIsNone(v2.kappa(0, 0, 0, 0))


class CodaTest(unittest.TestCase):
    def setUp(self):
        self.d = Diario(":memory:")
        self.db = self.d.db
        self.addCleanup(self.db.close)
        classifica.prepara(self.db)
        v2.prepara(self.db)

    def notizia(self, titolo="Acme wins $40M Navy contract", corpo="Acme Corp said on Monday it won a contract."):
        return Notizia(titolo, "https://e.org/a", INIZIO+60*60, "benzinga", "benzinga", ticker=("ACME",), corpo=corpo)

    def test_coda_lavoro_e_salvataggio(self):
        n = self.notizia()
        v2.accoda(self.db, [(n, "ACME", ["Acme Corp"], "scartato"), (n, "ACME", [], "candidato")], INIZIO)
        r = v2.prossimo(self.db, INIZIO+3600)
        self.assertEqual((r["origine"], r["priorita"]), ("scartato", 1))   # la prima voce vince, niente doppioni
        inviati = []

        def apri(req, timeout):
            inviati.append(json.loads(req.data)["messages"][1]["content"])
            return risposta(BUONA)
        esito = v2.lavora(dict(r), "k", apri=apri)
        self.assertEqual((esito["fonte_testo"], esito["chiamate"], esito["errore"]), ("feed", 1, None))
        self.assertNotIn("Acme", inviati[0])
        self.assertIn("the Company said", inviati[0])
        self.assertTrue(v2.salva(self.db, r, esito, INIZIO+3601))
        riga = self.db.execute("SELECT * FROM groq_classifiche_v2").fetchone()
        self.assertEqual((riga["s_v2"], riga["modello"], riga["prompt"], riga["errore"]), (1, v2.MODELLO, v2.IMPRONTA, None))
        self.assertIn("the Company", v2.decomprimi(riga["testo"]))
        self.assertIsNone(v2.prossimo(self.db, INIZIO+3602))
        self.assertEqual(v2.chiamate_24h(self.db, INIZIO+3602), 1)

    def test_quota_e_attesa(self):
        v2.accoda(self.db, [(self.notizia(), "ACME", [], "candidato")], INIZIO)
        r = v2.prossimo(self.db, INIZIO)
        esito = dict(chiamate=1, fonte_testo="feed", testo="", titolo="", risultato=None, errore="Quota", attesa=120)
        self.assertFalse(v2.salva(self.db, r, esito, INIZIO))
        self.assertIsNone(v2.prossimo(self.db, INIZIO+60))
        self.assertIsNotNone(v2.prossimo(self.db, INIZIO+121))
        with self.db:
            self.db.execute("INSERT INTO groq_v2_uso VALUES(?,?)", (INIZIO, v2.MASSIMO_GIORNO))
        self.assertIsNone(v2.prossimo(self.db, INIZIO+200))
        self.assertIsNotNone(v2.prossimo(self.db, INIZIO+86401))

    def test_testo_8k_e_alpaca_nel_thread(self):
        with mock.patch.dict(os.environ, {"SEC_USER_AGENT": "Prova prova@example.org"}):
            r = dict(corpo=None, link="https://www.sec.gov/Archives/edgar/data/1/x-index.htm", fonte="SEC 8-K",
                     editore="SEC EDGAR", simbolo="ACME", titolo="Acme Corp signs a material definitive agreement",
                     quando=INIZIO, nomi='["Acme Corp"]', altri="[]")
            esito = v2.lavora(r, "k", apri=lambda req, timeout: risposta(BUONA), leggi_sec=lambda link: "Acme Corp agrees")
        self.assertEqual(esito["fonte_testo"], "sec")
        self.assertEqual(esito["testo"], "the Company agrees")
        r.update(link="https://e.org", fonte="benzinga")
        esito = v2.lavora(r, "k", "key", "secret", apri=lambda req, timeout: risposta(BUONA),
                          leggi_alpaca=lambda *a: "Acme Corp content")
        self.assertEqual(esito["fonte_testo"], "alpaca")
        esito = v2.lavora(r, "k", apri=lambda req, timeout: risposta(BUONA))      # senza chiavi Alpaca
        self.assertEqual(esito["fonte_testo"], "solo_titolo")

    def test_notizia_alpaca(self):
        doc = {"news": [{"headline": "Altro", "content": "no"}, {"headline": "Acme Wins Deal", "content": "<p>Testo</p>"}]}
        with mock.patch.object(v2, "urlopen") as apri:
            apri.return_value.__enter__.return_value.read.return_value = json.dumps(doc).encode()
            self.assertEqual(v2.notizia_alpaca("ACME", "acme wins deal", INIZIO, "k", "s", apri), "Testo")
        url = apri.call_args[0][0].full_url
        self.assertIn("include_content=true", url)
        self.assertIn("symbols=ACME", url)

    def test_recupero_a_lotti(self):
        with self.db:
            for i in range(3):
                self.db.execute("""INSERT INTO snapshot_candidati(giorno,simbolo,link,titolo,fonte,editore,pubblicata,esito)
                    VALUES('2026-12-21','ACME',?,?,'SEC 8-K','SEC EDGAR',?,'scartato')""",
                                (f"https://www.sec.gov/{i}", f"Acme Corp files a current report {i}", INIZIO+i))
            self.db.execute("""INSERT INTO snapshot_candidati(giorno,simbolo,link,titolo,fonte,pubblicata,esito)
                VALUES('2026-12-10','ACME','u','Vecchio',' Feed',1,'scartato')""")
        self.assertEqual(v2.recupera(self.db, INIZIO, lambda s: ["Acme Corp"], limite=2), 2)
        self.assertEqual(v2.recupera(self.db, INIZIO, limite=2), 1)
        self.assertEqual(v2.recupera(self.db, INIZIO), 0)
        r = self.db.execute("SELECT * FROM groq_v2_coda ORDER BY quando LIMIT 1").fetchone()
        self.assertEqual((r["origine"], json.loads(r["nomi"])), ("recupero", ["Acme Corp", "Acme Corp"]))

    def test_confronto_e_testo(self):
        prezzi = [10.0]*80 + [11.0]*310
        with self.db:
            self.db.execute("INSERT INTO barre_giorno VALUES('2026-12-21','ACME','USD',?,?,?,0,1,1)",
                            (INIZIO, FINE, codifica([(INIZIO+i*60, p, 1) for i, p in enumerate(prezzi)])))
        for i, (v1, s) in enumerate(((1, 1), (1, 0), (0, 1), (0, -1))):
            titolo = f"Acme news {i}"
            classifica.salva(self.db, [(titolo, "ACME", INIZIO)],
                             [{"i": 0, "evento": bool(v1), "direzione": "positiva", "rilevanza": 3, "tipo": "accordo"}], INIZIO)
            with self.db:
                self.db.execute("""INSERT INTO groq_classifiche_v2(chiave,simbolo,quando,giorno,s_v2,creato,fonte_testo)
                    VALUES(?,?,?,?,?,?,'feed')""", (classifica.chiave_titolo(titolo), "ACME", INIZIO+60*60, "2026-12-21", s, 0))
        self.assertEqual(v2.tabella(self.db), (1, 1, 1, 1))
        gruppi, giorni = v2.contenuto(self.db)
        self.assertAlmostEqual(gruppi[1][0], 0.1)
        testo = v2.testo(self.db, INIZIO)
        self.assertIn("v1 sì / v2 sì 1", testo)
        self.assertIn("servono almeno 25 disaccordi", testo)
        self.assertIn("Solo descrittivo", testo)
        cieco = v2.testo(self.db, INIZIO, cieca=True)
        self.assertNotIn("Contenuto informativo", cieco)
        self.assertIn("Modalità cieca", cieco)


class MotoreV2Test(unittest.TestCase):
    def test_motore_mette_in_coda_e_lavora_in_thread(self):
        import motore
        from motore import Motore
        from mercati import Strumento
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": ""}):
            m = Motore(":memory:", diretta=False)
        self.addCleanup(m.diario.db.close)
        m.lista = [Strumento("ACME", "Acme Robotics Inc", "azione", "Acme Robotics")]
        n = Notizia("Acme Robotics wins contract", "https://e.org/a", INIZIO, "benzinga", corpo="Acme Robotics said")
        m.accoda_v2([(3.0, 0.02, "ACME", n)], [], INIZIO)
        r = m.diario.db.execute("SELECT nomi, origine FROM groq_v2_coda").fetchone()
        self.assertEqual((json.loads(r[0]), r[1]), (["Acme Robotics Inc", "Acme Robotics"], "candidato"))
        m.groq.chiave = "k"
        with mock.patch.object(v2, "lavora", return_value=dict(chiamate=1, fonte_testo="feed", testo="t", titolo="h",
                                                               risultato=BUONA, errore=None, attesa=None)), \
                mock.patch.object(motore.threading, "Thread") as thread:
            thread.side_effect = lambda target, daemon: mock.Mock(start=target)
            m.aggiorna_v2(INIZIO)
            self.assertTrue(m.v2_attiva)
            m.aggiorna_v2(INIZIO+1)
        self.assertFalse(m.v2_attiva)
        self.assertEqual(m.diario.db.execute("SELECT s_v2 FROM groq_classifiche_v2").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
