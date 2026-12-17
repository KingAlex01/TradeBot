import unittest

from diario import Diario, REGOLA
from mercati import Notizia, Prezzi, Strumento, esamina, valuta
from snapshot import aggiorna_barre, decodifica
from statistiche import (aggiorna_controlli, confronto, controllo_sessione, ic_media, metriche,
                         operazioni, report, riassunto_slippage, simula_uscita, slippage_operazione,
                         slippage_righe, testo_slippage, wilson)


def riga(**campi):
    base = dict(id=1, regola=REGOLA, segnale=1000, giorno="2026-01-01", simbolo="TST", prova="Obiettivo +5%",
                entrata=100.0, uscita=105.0, capitale=1000.0, costi=3.0)
    base.update(campi)
    return base


class MisureTest(unittest.TestCase):
    def test_wilson_e_intervallo_media(self):
        self.assertIsNone(wilson(0, 0))
        basso, alto = wilson(5, 10)
        self.assertAlmostEqual(basso, 0.2366, places=3)
        self.assertAlmostEqual(alto, 0.7634, places=3)
        self.assertEqual(wilson(0, 5)[0], 0.0)
        self.assertIsNone(ic_media([0.01]))
        basso, alto = ic_media([1.0, 3.0])   # media 2, errore standard 1, t(1 gdl)=12,706
        self.assertAlmostEqual(basso, 2-12.706, places=3)
        self.assertAlmostEqual(alto, 2+12.706, places=3)

    def test_operazioni_solo_regola_e_concluse(self):
        righe = [riga(id=3, segnale=3000), riga(id=1), riga(id=2, regola="Iniziale"),
                 riga(id=4, uscita=None), riga(id=5, entrata=None)]
        self.assertEqual([o["id"] for o in operazioni(righe)], [1, 3])

    def test_metriche_valori_calcolati_a_mano(self):
        # Rendimenti +5%, -1%, +5%, -1%, -1%; capitale 1000, costi 3 -> netti 47, -13, 47, -13, -13.
        esiti = [(105, "Obiettivo +5%"), (99, "Soglia −1%"), (105, "Obiettivo +5%"),
                 (99, "Soglia −1%"), (99, "Soglia −1%")]
        righe = [riga(id=i+1, segnale=1000+i, uscita=u, prova=p) for i, (u, p) in enumerate(esiti)]
        m = metriche(operazioni(righe))
        self.assertEqual((m["n"], m["vittorie"]), (5, 2))
        self.assertAlmostEqual(m["medio"], (0.05-0.01+0.05-0.01-0.01)/5)
        self.assertAlmostEqual(m["profit_factor"], 0.10/0.03)
        self.assertEqual(m["esiti"], {"Obiettivo +5%": 2, "Soglia −1%": 3})
        n = m["netto"]
        self.assertAlmostEqual(n["totale"], 55.0)
        self.assertAlmostEqual(n["drawdown"], 26.0)     # picco 81, poi 55
        self.assertEqual(n["serie_perdite"], 2)

    def test_netto_escluso_senza_costi(self):
        m = metriche(operazioni([riga(costi=None)]))
        self.assertNotIn("netto", m)
        self.assertEqual(metriche([]), {"n": 0})

    def test_nessuna_perdita_senza_profit_factor(self):
        m = metriche(operazioni([riga()]))
        self.assertIsNone(m["profit_factor"])
        self.assertIsNone(m["perdita_media"])


class ControlloTest(unittest.TestCase):
    def test_simula_uscita(self):
        barre = [(0, 100, 1), (60, 100.5, 1), (120, 106, 1)]
        self.assertAlmostEqual(simula_uscita(barre, 0, 100000), 0.06)
        self.assertAlmostEqual(simula_uscita([(0, 100, 1), (60, 98.9, 1)], 0, 100000), -0.011)
        self.assertIsNone(simula_uscita([(0, 100, 1), (120, 106, 1)], 0, 100000))   # lacuna
        self.assertIsNone(simula_uscita([(0, 100, 1), (60, 100.2, 1)], 0, 100000))  # serie finita
        # Fine seduta: la barra 60 termina a 120 >= fine-300 con fine=400.
        self.assertAlmostEqual(simula_uscita([(0, 100, 1), (60, 100.2, 1)], 0, 400), 0.002)

    def serie(self):
        return [(t, 100.0 if t < 1500 else 106.0, 100) for t in range(0, 3300, 60)]

    def test_controllo_esclude_la_finestra_della_notizia(self):
        # Seduta 0..3600. Ingressi ammessi t=300,600,...,2400. Notizia a 1800: tolti 840..2700.
        rend = controllo_sessione(self.serie(), 0, 3600, 1800-900, 1860+900)
        self.assertEqual(len(rend), 2)
        for x in rend:
            self.assertAlmostEqual(x, 0.06)

    def prova_conclusa(self, d, prezzi):
        n = Notizia("Test reports results", "https://example.org/a", 1800, "Test")
        self.assertTrue(d.registra((2, .02, "TST", n), {"TST": prezzi}, 1860))
        with d.db:
            d.db.execute("""UPDATE segnali SET prova='Obiettivo +5%',entrata=100,uscita=105,costi=3
                WHERE simbolo='TST'""")

    def test_snapshot_barre_controllo_e_confronto(self):
        d = Diario(":memory:")
        self.addCleanup(d.db.close)
        iniziali = [(t, 100.0, 100) for t in range(0, 1860, 60)]
        p = Prezzi("EUR", 0, 3600, 0, iniziali, 100)
        self.prova_conclusa(d, p)
        snap = d.db.execute("SELECT esito,segnale_id,rapporto FROM snapshot_candidati").fetchall()
        self.assertEqual([(s["esito"], s["rapporto"]) for s in snap], [("registrato", 2)])
        self.assertIsNotNone(snap[0]["segnale_id"])
        self.assertEqual(d.db.execute("SELECT completa,chiuso FROM barre_giorno").fetchone()[:], (0, 0))
        # Un secondo passaggio con lo stesso link non duplica nulla.
        n = Notizia("Test reports results", "https://example.org/a", 1800, "Test")
        self.assertFalse(d.registra((2, .02, "TST", n), {"TST": p}, 1900))
        self.assertEqual(d.db.execute("SELECT COUNT(*) FROM snapshot_candidati").fetchone()[0], 1)
        # Aggiornamento a meta' seduta: rispetta l'intervallo e non chiude.
        completa = Prezzi("EUR", 0, 3600, 0, self.serie_completa(), 100)
        self.assertEqual(aggiorna_barre(d.db, {"TST": completa}, 1900+60), 0)
        self.assertEqual(aggiorna_controlli(d.db), 0)
        # A seduta conclusa le barre intere vengono salvate e il controllo calcolato una volta.
        self.assertEqual(aggiorna_barre(d.db, {"TST": completa}, 3700), 1)
        riga_barre = d.db.execute("SELECT completa,chiuso,barre FROM barre_giorno").fetchone()
        self.assertEqual((riga_barre["completa"], riga_barre["chiuso"]), (1, 1))
        self.assertEqual(len(decodifica(riga_barre["barre"])), 55)
        self.assertEqual(aggiorna_controlli(d.db, 3700), 1)
        self.assertEqual(aggiorna_controlli(d.db, 3701), 0)
        c = d.db.execute("SELECT n,media FROM controllo_segnali").fetchone()
        self.assertEqual(c["n"], 2)
        self.assertAlmostEqual(c["media"], 0.06)
        conf = confronto(d.db)
        self.assertEqual(conf["coppie"], 1)
        self.assertAlmostEqual(conf["differenza"], 0.05-0.06)
        self.assertIsNone(conf["ic"])
        testo = report(d.db)
        for frammento in ("Campione: 1 prove concluse", "insufficiente", "Coppie 1", "differenza -1.00%"):
            self.assertIn(frammento, testo)

    def serie_completa(self):
        return [(t, 100.0 if t < 1500 else 106.0, 100) for t in range(0, 3300, 60)]

    def test_aggiorna_barre_sessione_diversa_o_vecchia(self):
        d = Diario(":memory:")
        self.addCleanup(d.db.close)
        p = Prezzi("EUR", 0, 3600, 0, [(t, 100.0, 100) for t in range(0, 1860, 60)], 100)
        self.prova_conclusa(d, p)
        altra = Prezzi("EUR", 0, 9999, 0, self.serie_completa(), 100)
        self.assertEqual(aggiorna_barre(d.db, {"TST": altra}, 3700), 0)
        self.assertEqual(aggiorna_barre(d.db, {}, 3700), 0)
        aggiorna_barre(d.db, {}, 3600+7201)    # sessione scaduta e mai completata: non piu' seguita
        self.assertEqual(d.db.execute("SELECT chiuso FROM barre_giorno").fetchone()[0], 1)


class EsameTest(unittest.TestCase):
    def setUp(self):
        self.s = Strumento("NVDA", "Nvidia", "azione", "Nvidia")
        self.n = Notizia("Nvidia reports quarterly results", "https://example.org/n", 600, "test")

    def prezzi(self, dopo, volume_dopo):
        barre = [(t, 100 if t < 600 else dopo, 100 if t < 600 else volume_dopo) for t in range(0, 780, 60)]
        return {"NVDA": Prezzi("USD", 0, 6000, 0, barre, 100)}

    def test_motivi_di_scarto(self):
        casi = ((102, 200, "", True), (102, 100, "volume sotto soglia", False),
                (100.5, 200, "rialzo sotto soglia", False), (100.5, 100, "rialzo e volume sotto soglia", False))
        for prezzo, volume, motivo, accettato in casi:
            segnali, scartati = esamina([self.s], self.prezzi(prezzo, volume), [self.n], 800)
            self.assertEqual(bool(segnali), accettato, motivo)
            self.assertEqual([x["motivo"] for x in scartati], [motivo] if motivo else [])
            self.assertEqual(len(valuta([self.s], self.prezzi(prezzo, volume), [self.n], 800)), int(accettato))

    def test_scartato_poi_segnale_e_duplicati(self):
        d = Diario(":memory:")
        self.addCleanup(d.db.close)
        debole = self.prezzi(102, 100)
        _, scartati = esamina([self.s], debole, [self.n], 800)
        d.registra_scartati(scartati, debole, 800)
        d.registra_scartati(scartati, debole, 810)
        righe = d.db.execute("SELECT esito,motivo,segnale_id FROM snapshot_candidati").fetchall()
        self.assertEqual([(r["esito"], r["motivo"], r["segnale_id"]) for r in righe],
                         [("scartato", "volume sotto soglia", None)])
        forte = self.prezzi(102, 200)
        segnali, scartati = esamina([self.s], forte, [self.n], 820)
        self.assertTrue(d.registra(segnali[0], forte, 820))
        righe = d.db.execute("SELECT esito,motivo,segnale_id FROM snapshot_candidati").fetchall()
        self.assertEqual(len(righe), 1)
        self.assertEqual((righe[0]["esito"], righe[0]["motivo"]), ("registrato", ""))
        self.assertIsNotNone(righe[0]["segnale_id"])
        # Un evento gia' registrato non torna scartato se una lettura successiva lo respinge.
        d.registra_scartati([dict(simbolo="NVDA", notizia=self.n, motivo="volume sotto soglia",
                                  rapporto=1.0, movimento=.02)], debole, 830)
        self.assertEqual(d.db.execute("SELECT esito FROM snapshot_candidati").fetchone()[0], "registrato")

    def test_solo_registro_viene_registrato_con_il_suo_stato(self):
        d = Diario(":memory:")
        self.addCleanup(d.db.close)
        with d.db:
            d.db.execute("UPDATE preferenze_avvisi SET massimo=1")
        p = self.prezzi(102, 200)
        a = Notizia("Nvidia reports quarterly results", "https://example.org/1", 600, "test")
        b = Notizia("Nvidia signs a supply contract", "https://example.org/2", 600, "test")
        self.assertTrue(d.registra((2, .02, "NVDA", a), p, 800))
        self.assertFalse(d.registra((2, .02, "NVDA", b), p, 801))
        self.assertEqual([r[0] for r in d.db.execute("SELECT esito FROM snapshot_candidati ORDER BY id")],
                         ["registrato", "solo registro"])


class SlippageTest(unittest.TestCase):
    def riga(self, **campi):
        base = dict(acquisto=101.0, prezzo=100.0, entrata=100.5, comprato_il=1090, segnale=1000,
                    vendita=104.0, uscita=105.0, capitale=1000.0)
        base.update(campi)
        return base

    def test_misure_con_segno(self):
        s = slippage_operazione(self.riga(), {"accettato": 1030, "lettera": 100.5}, {"denaro": 105.0})
        self.assertEqual(s["latenza_segnale"], 90)
        self.assertEqual(s["latenza_telegram"], 60)
        self.assertAlmostEqual(s["ingresso_segnale"], 0.01)
        self.assertAlmostEqual(s["ingresso_prova"], 101/100.5-1)
        self.assertAlmostEqual(s["ingresso_lettera"], 101/100.5-1)
        self.assertAlmostEqual(s["uscita_denaro"], 1-104/105)
        self.assertAlmostEqual(s["rendimento_reale"], 104/101-1)
        self.assertAlmostEqual(s["differenza_prova"], (104/101-1)-(105/100.5-1))

    def test_senza_acquisto_o_riscontri(self):
        self.assertIsNone(slippage_operazione(self.riga(acquisto=None)))
        s = slippage_operazione(self.riga(vendita=None))
        self.assertNotIn("uscita_denaro", s)
        self.assertNotIn("ingresso_lettera", s)
        self.assertEqual(testo_slippage(self.riga(acquisto=None)), [])
        self.assertTrue(any("peggio" in x for x in testo_slippage(self.riga())))

    def test_riassunto_e_costo_implicito(self):
        ops = [slippage_operazione(self.riga(), {"accettato": 1030, "lettera": 100.0}, {"denaro": 105.0}),
               slippage_operazione(self.riga(acquisto=100.0, vendita=105.0, comprato_il=1030),
                                   {"accettato": 1010, "lettera": 100.0}, {"denaro": 105.0})]
        r = riassunto_slippage(ops)
        self.assertEqual(r["latenza_segnale"][0], 2)
        self.assertAlmostEqual(r["latenza_segnale"][1], 60)
        # Operazione 1: 1% in ingresso + (1-104/105) in uscita; operazione 2: 0 + 0.
        atteso = ((0.01+(1-104/105))*1000+0)/2
        self.assertAlmostEqual(r["costo_eur"][1], atteso)
        self.assertEqual(riassunto_slippage([]), {})

    def test_da_database(self):
        d = Diario(":memory:")
        self.addCleanup(d.db.close)
        from avvisi_telegram import prepara
        prepara(d.db)
        n = Notizia("Test reports results", "https://example.org/s", 900, "Test")
        p = Prezzi("EUR", 0, 99999, 0, [(940, 100.0, 100)], 100)
        self.assertTrue(d.registra((2, .02, "TST", n), {"TST": p}, 1000))
        sid = d.recente()["id"]
        with d.db:
            d.db.execute("UPDATE segnali SET acquisto=101,comprato_il=1090,vendita=104,entrata=100.5,uscita=105 WHERE id=?", (sid,))
            d.db.execute("INSERT INTO riscontri_avviso(segnale_id,tipo,accettato,lettera) VALUES(?,?,?,?)", (sid, "ingresso", 1030, 100.5))
            d.db.execute("INSERT INTO riscontri_avviso(segnale_id,tipo,accettato,denaro) VALUES(?,?,?,?)", (sid, "uscita", 1500, 105.0))
        ops = slippage_righe(d.db)
        self.assertEqual(len(ops), 1)
        self.assertAlmostEqual(ops[0]["ingresso_lettera"], 101/100.5-1)
        self.assertAlmostEqual(ops[0]["uscita_denaro"], 1-104/105)
        testo = report(d.db)
        self.assertIn("SLIPPAGE REALE", testo)
        self.assertIn("n=1", testo)

    def test_report_a_database_vuoto(self):
        d = Diario(":memory:")
        self.addCleanup(d.db.close)
        testo = report(d.db)
        self.assertIn("Campione: 0 prove concluse", testo)
        self.assertIn("Nessuna operazione registrata a mano", testo)
        self.assertIn("Ancora nessuna coppia", testo)


if __name__ == "__main__":
    unittest.main()
