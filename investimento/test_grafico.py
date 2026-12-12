import json
import time
import unittest
from unittest.mock import patch

from avvisi_telegram import consegna, prepara
from diario import Diario
from grafico_mercato import grafico, lettura_scenario, livelli, storico
from mercati import Notizia, Prezzi


class GraficoTest(unittest.TestCase):
    def setUp(self):
        self.ora=int(time.time())
        self.barre=[(self.ora-(14-i)*60,100+(i%2),1000) for i in range(12)]
        self.barre.extend([(self.ora-120,102,1500),(self.ora-60,103,1700)])
        self.p=Prezzi("EUR",self.ora-7200,self.ora+7200,0,self.barre,100)

    def test_schemi_e_dati_discontinui(self):
        serie=storico(self.p,"EUR",self.p.fine,self.ora)
        self.assertEqual(livelli(serie),(100,101,"Due chiusure sopra la resistenza"))
        for ultimo,atteso in ((99,"Prima chiusura sotto il supporto"),(101,"Rientro nell’intervallo precedente")):
            self.assertEqual(livelli(serie[:-1]+[(self.ora,ultimo,1000)])[2],atteso)
        del self.barre[-3]
        self.assertIsNone(livelli(storico(self.p,"EUR",self.p.fine,self.ora)))
        self.assertFalse(storico(self.p,"USD",self.p.fine,self.ora))
        self.assertFalse(storico(self.p,"EUR",self.p.fine,self.ora+200))

    @patch("avvisi_telegram.proteggi",return_value=b"test")
    @patch("avvisi_telegram.api",return_value={"date":0,"message_id":12})
    def test_foto_collegata_a_ingresso_e_aggiornamento(self,api,_):
        d=Diario(":memory:")
        self.addCleanup(d.db.close)
        prepara(d.db)
        d.db.execute("INSERT INTO telegram_chat VALUES(1,'test',123,X'01')")
        n=Notizia("Annuncio iniziale","https://example.com/1",self.ora-180,"Test")
        d.registra((2,.02,"TEST",n),{"TEST":self.p},self.ora)
        def invia():
            return consegna(d.db,prezzi_grafico=lambda _:self.p)
        invia()
        invia()
        invia()
        self.assertEqual(api.call_count,2)
        self.assertEqual(api.call_args.args[1],"sendPhoto")
        self.assertTrue(api.call_args.kwargs["photo"].startswith(b"\x89PNG"))
        self.assertEqual(api.call_args.kwargs["reply_parameters"]["message_id"],12)
        self.assertIn("Annuncio iniziale",api.call_args.kwargs["caption"])
        registrate=d.db.execute("SELECT termine,messaggio,esito FROM verifiche_scenari").fetchall()
        self.assertEqual([tuple(r) for r in registrate],[(self.p.fine-300,12,"astenuto")])
        r=d.recente()
        d.compra(r,103,self.ora)
        evento=json.dumps({"titolo":"Aggiornamento","pubblicata":self.ora})
        with d.db:
            d.db.execute("""INSERT INTO telegram_coda(segnale_id,tipo,creato,scade,messaggio,evento_grafico)
                        VALUES(?,'AI notizia 8',?,?,'Commento',?)""",(r["id"],self.ora,self.ora+120,evento))
        invia()
        invia()
        self.assertEqual(api.call_args.args[1],"sendPhoto")
        self.assertIn("Aggiornamento",api.call_args.kwargs["caption"])
        self.assertNotIn("Annuncio iniziale",api.call_args.kwargs["caption"])

    def test_grafico_senza_serie_recente(self):
        png,testo=grafico(None,"TEST","EUR",self.p.fine,self.ora,self.ora,"Titolo")
        self.assertIsNone(png)
        self.assertIn("indisponibile",testo)

    def test_scenario_e_motivazione(self):
        serie=storico(self.p,"EUR",self.p.fine,self.ora)
        def verifica(prezzi,volume,titolo,atteso,pub=None):
            barre=serie[:-2]+[(t,p,volume) for (t,_,_),p in zip(serie[-2:],prezzi)]
            scelta,testo=lettura_scenario(barre,livelli(barre),self.ora-180 if pub is None else pub,titolo)
            self.assertEqual(scelta,atteso)
            self.assertIn("titolo",testo.lower())
            self.assertIn("olume",testo)
            return testo
        verifica([102,103],1500,"Impresa firma un contratto","Sopra resistenza")
        verifica([99,98],1600,"Company cuts guidance","Sotto supporto")
        verifica([100,101],800,"Impresa comunica i risultati","Nel range")
        verifica([102,103],800,"Impresa firma un contratto",None)
        verifica([102,103],2000,"Company cuts guidance",None)
        verifica([102,103],2000,"Company denies it awarded a contract",None)
        verifica([102,103],2000,"Company wins a contract but cuts guidance",None)
        verifica([102,103],0,"Impresa firma un contratto",None)
        verifica([102,103],2000,"Impresa firma un contratto",None,self.ora-119)
