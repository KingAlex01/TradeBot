import time
import unittest
from unittest.mock import patch

from avvisi_telegram import ErroreTelegram, Riscontro, consegna, prepara, privato
from diario import Diario
from mercati import Notizia, Prezzi


class TelegramTest(unittest.TestCase):
    def setUp(self):
        self.d = Diario(":memory:")
        self.addCleanup(self.d.db.close)
        prepara(self.d.db)
        self.ora = int(time.time())
        self.n = Notizia("Esempio reports results","https://example.org/news",self.ora-600,"Test")

    def collega(self):
        with self.d.db:
            self.d.db.execute("INSERT INTO telegram_chat VALUES(1,'test',123,X'01')")

    def registra(self, quando):
        p = Prezzi("EUR",quando-6000,quando+6000,0,[(quando-60,100,100)],100)
        return self.d.registra((2,.02,"TST",self.n),{"TST":p},quando)

    def stato(self):
        return self.d.db.execute("SELECT stato FROM telegram_coda ORDER BY rowid DESC").fetchone()[0]

    def test_senza_chat_e_storico(self):
        self.registra(self.ora)
        self.collega()
        self.assertEqual(self.d.db.execute("SELECT count(*) FROM telegram_coda").fetchone()[0],0)

    @patch("avvisi_telegram.proteggi",return_value=b"test")
    @patch("avvisi_telegram.api")
    def test_ingresso_uscita_una_volta(self, api, _):
        self.collega()
        self.registra(self.ora)
        self.registra(self.ora)
        consegna(self.d.db)
        consegna(self.d.db)
        self.assertEqual(api.call_count,1)
        self.assertIn(self.n.url,api.call_args.kwargs["text"])
        self.assertEqual(api.call_args.kwargs["chat_id"],123)
        self.d.compra(self.d.recente(),100,self.ora)
        self.d.aggiorna({},self.ora+3,("TST",self.ora+2,106))
        consegna(self.d.db)
        self.assertEqual(api.call_count,2)
        self.assertIn("Uscita da valutare",api.call_args.kwargs["text"])

    @patch("avvisi_telegram.api")
    def test_scadenza(self, api):
        self.collega()
        self.registra(self.ora-181)
        consegna(self.d.db)
        self.assertEqual(self.stato(),"scaduto")
        api.assert_not_called()

    @patch("avvisi_telegram.proteggi",return_value=b"test")
    @patch("avvisi_telegram.api")
    def test_tre_candidati_scelta_e_limite_giornaliero(self, api, _):
        self.d.db.execute("UPDATE preferenze_avvisi SET massimo=3")
        self.collega()
        prezzi = Prezzi("EUR",self.ora-6000,self.ora+6000,0,[(self.ora-60,100,100)],100)
        def candidato(simbolo, ora):
            return self.d.registra((2,.02,simbolo,self.n),{simbolo:prezzi},ora)
        self.assertTrue(candidato("AAA",self.ora))
        consegna(self.d.db)
        self.d.ignora(self.d.recente())
        self.assertFalse(candidato("AAA",self.ora+1))
        self.assertTrue(candidato("BBB",self.ora+1))
        consegna(self.d.db)
        b=self.d.recente()
        self.assertTrue(self.d.compra(b,100,self.ora+2))
        self.assertTrue(candidato("CCC",self.ora+2))
        consegna(self.d.db)
        c=self.d.db.execute("SELECT * FROM segnali WHERE simbolo='CCC'").fetchone()
        self.assertFalse(self.d.compra(c,100,self.ora+3))
        self.assertFalse(candidato("DDD",self.ora+3))
        self.assertEqual(self.d.db.execute("SELECT manuale FROM segnali WHERE simbolo='DDD'").fetchone()[0],"solo registro")
        self.d.aggiorna({},self.ora+4,("BBB",self.ora+4,106))
        consegna(self.d.db)
        self.assertEqual([x.kwargs["text"].splitlines()[0] for x in api.call_args_list],
                         ["Ingresso da valutare · AAA","Ingresso da valutare · BBB",
                          "Ingresso da valutare · CCC","Uscita da valutare · BBB"])
        self.d.chiudi(b,105)
        self.assertTrue(self.d.compra(c,101,self.ora+5))
        self.assertTrue(candidato("AAA",self.ora+86400))

    @patch("avvisi_telegram.proteggi",return_value=b"test")
    @patch("avvisi_telegram.api")
    def test_tutti_e_confronto_alla_consegna(self, api, _):
        self.collega()
        p=Prezzi("EUR",self.ora-6000,self.ora+6000,0,[(self.ora-60,100,100)],100)
        api.return_value={"date":self.ora}
        for i in range(5):
            n=Notizia(f"Esempio reports results {i}",f"https://example.org/{i}",self.ora-200,"Test")
            self.assertTrue(self.d.registra((2,.02,"TST",n),{"TST":p},self.ora))
            self.assertFalse(self.d.registra((2,.02,"TST",n),{"TST":p},self.ora))
            consegna(self.d.db,lambda *_:Riscontro("Alpaca IEX",self.ora-1,100,101))
        self.assertEqual(api.call_count,5)
        self.assertIn("lettera 101.0000",api.call_args.kwargs["text"])
        self.assertIn("+1.00%",api.call_args.kwargs["text"])
        self.assertEqual(self.d.db.execute("SELECT COUNT(*) FROM riscontri_avviso WHERE accettato=? AND lettera=101",(self.ora,)).fetchone()[0],5)
        self.d.posizioni_lettera(self.ora+10,{"TST":(self.ora+9,107,108)})
        self.assertEqual(self.d.db.execute("SELECT COUNT(*) FROM riscontri_avviso WHERE bid_uscita=107 AND esito='Obiettivo +5%'").fetchone()[0],5)

    @patch("avvisi_telegram.proteggi",return_value=b"test")
    @patch("avvisi_telegram.api")
    def test_quotazione_vecchia(self, api, _):
        self.collega()
        self.registra(self.ora)
        consegna(self.d.db,lambda *_:Riscontro("Alpaca IEX",self.ora-300,100,101))
        self.assertIn("Prezzo recente indisponibile",api.call_args.kwargs["text"])
        self.assertIsNone(self.d.db.execute("SELECT lettera FROM riscontri_avviso").fetchone()[0])

    @patch("avvisi_telegram.proteggi",return_value=b"test")
    @patch("avvisi_telegram.api",side_effect=[ErroreTelegram("limite",3),ErroreTelegram("risposta incerta")])
    def test_ritenta_solo_rifiuto_esplicito(self, api, _):
        self.collega()
        self.registra(self.ora)
        consegna(self.d.db)
        self.assertEqual(self.stato(),"attesa")
        consegna(self.d.db)
        self.assertEqual(api.call_count,1)
        with patch("avvisi_telegram.time.time",return_value=self.ora+5):
            consegna(self.d.db)
            consegna(self.d.db)
        self.assertEqual(self.stato(),"non confermato")
        self.assertEqual(api.call_count,2)

    def test_associazione_solo_privata(self):
        msg={"text":"/start abc","from":{"id":12},"chat":{"id":12,"type":"private"}}
        self.assertEqual(privato({"message":msg},"abc"),12)
        self.assertIsNone(privato({"message":msg},"altro"))
        msg["chat"]["type"]="group"
        self.assertIsNone(privato({"message":msg},"abc"))
