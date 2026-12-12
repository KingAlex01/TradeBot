import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from avvisi_telegram import consegna, prepara
from diario import Diario
from grafico_mercato import grafico_con_scenario
from mercati import Notizia, Prezzi
from verifica_scenari import registra_scenario, verifica_scenari


class VerificaScenariTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"registro.db"
        self.d=Diario(self.path)
        self.addCleanup(lambda:self.d.db.close())
        db=self.d.db
        prepara(db)
        self.ora=1800000000
        barre=[(self.ora-(14-i)*60,100+i%2,1000) for i in range(12)]
        barre.extend([(self.ora-120,102,1600),(self.ora-60,103,1700)])
        self.p=Prezzi("EUR",self.ora-3600,self.ora+7200,0,barre,100)
        self.termine=self.p.fine-300
        n=Notizia("Impresa firma un contratto","https://example.org",self.ora-180,"Test")
        self.d.registra((2,.03,"TEST",n),{"TEST":self.p},self.ora)
        self.id=self.d.recente()["id"]
        with db:
            db.execute("INSERT INTO telegram_chat VALUES(1,'test',123,X'01')")

    def registra(self,tipo,previsto,chat=123):
        r=dict(segnale_id=self.id,tipo=tipo,chat=chat)
        with self.d.db:
            registra_scenario(self.d.db,r,(self.ora,self.termine,100,101,previsto),321,self.ora+3)

    def test_scadenza_del_grafico_e_demo(self):
        args=(self.p,"TEST","EUR",self.p.fine,self.ora,self.ora-180,"Impresa firma un contratto")
        _,didascalia,previsione=grafico_con_scenario(*args)
        self.assertIn("Verifica di seduta",didascalia)
        self.assertEqual(previsione,(self.ora,self.termine,100,101,"Sopra resistenza"))
        self.assertIsNone(grafico_con_scenario(*args,simulato=True)[2])

    @patch("avvisi_telegram.proteggi",return_value=b"test")
    @patch("avvisi_telegram.api",return_value={"date":1800007100,"message_id":55})
    def test_riavvio_confini_e_riepilogo(self,api,_):
        self.registra("Grafico ingresso","Nel range")
        self.registra("Grafico ingresso","Sopra resistenza")  # stesso evento
        self.registra("Grafico AI notizia 8","Sotto supporto")
        self.registra("Grafico AI notizia 9",None)
        self.d.db.close()
        self.d=Diario(self.path)
        prepara(self.d.db)
        self.p.barre.extend([(self.termine-120,99,1000),(self.termine-60,101,1000),(self.termine,105,1000)])
        with self.d.db:
            self.d.db.execute("UPDATE segnali SET manuale='scaduto'")
        verifica_scenari(self.d.db,{"TEST":self.p},self.termine-1)
        self.assertFalse(self.d.db.execute("SELECT 1 FROM telegram_coda").fetchone())
        for _ in range(2):
            verifica_scenari(self.d.db,{"TEST":self.p},self.termine+180)
        for _ in range(3):
            consegna(self.d.db)
        self.assertEqual(api.call_count,2)
        messaggi=[c.kwargs["text"] for c in api.call_args_list]
        self.assertTrue(any("Centrato." in m for m in messaggi))
        self.assertTrue(any("Mancato." in m for m in messaggi))
        for m in messaggi:
            self.assertIn("Giornata: 1/2 · Storico prechiusura: 1/2 centrati (50,0%)",m)
            self.assertIn("Senza ipotesi prevalente: 1",m)
        self.assertEqual(api.call_args.kwargs["reply_parameters"]["message_id"],321)

    def test_minuto_mancante_e_destinatario(self):
        self.registra("Grafico ingresso","Sopra resistenza")
        self.p.barre.extend([(self.termine-120,103,1000),(self.termine,104,1000)])
        verifica_scenari(self.d.db,{"TEST":self.p},self.termine+30)
        self.assertIsNone(self.d.db.execute("SELECT esito FROM verifiche_scenari").fetchone()[0])
        with self.d.db:
            self.d.db.execute("UPDATE telegram_chat SET chat=456")
        verifica_scenari(self.d.db,{"TEST":self.p},self.termine+301)
        self.assertEqual(self.d.db.execute("SELECT esito FROM verifiche_scenari").fetchone()[0],"dato mancante")
        self.assertFalse(self.d.db.execute("SELECT 1 FROM telegram_coda").fetchone())

    def test_fuori_dai_livelli_e_consegna_tardiva(self):
        for i,(prezzo,scelta) in enumerate(((101.1,"Sopra resistenza"),(99.9,"Sotto supporto"),(100,"Nel range"))):
            tipo=f"Grafico AI notizia {i}"
            self.registra(tipo,scelta)
            self.p.barre=[(self.termine-60,prezzo,1000)]
            verifica_scenari(self.d.db,{"TEST":self.p},self.termine+10)
            r=self.d.db.execute("SELECT esito FROM verifiche_scenari WHERE grafico=?",(tipo,)).fetchone()
            self.assertEqual(r["esito"],scelta)
        with self.d.db:
            registra_scenario(self.d.db,dict(segnale_id=self.id,tipo="Grafico tardivo",chat=123),
                              (self.ora,self.termine,100,101,"Nel range"),321,self.termine)
        self.assertEqual(self.d.db.execute("SELECT COUNT(*) FROM verifiche_scenari").fetchone()[0],3)
