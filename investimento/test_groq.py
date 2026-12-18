import io
import time
import unittest
from unittest.mock import patch

from analisi_groq import APPROFONDIMENTI, Groq, analizza, chiedi, contesto
from avvisi_telegram import consegna, prepara
from diario import Diario
from mercati import Notizia, Prezzi, Strumento


class GroqTest(unittest.TestCase):
    def setUp(self):
        self.d = Diario(":memory:")
        db = self.d.db
        self.addCleanup(db.close)
        prepara(db)
        db.execute("INSERT INTO telegram_chat VALUES(1,'test',123,X'01')")
        # Senza finestra Groq usa il proprio sostituto di StringVar: niente Tkinter nei test.
        with patch.dict("os.environ", {"GROQ_API_KEY": ""}):
            self.ai = Groq(None,db)
        self.ts = int(time.time())
        self.n = Notizia("Test reports results","https://example.org/news",self.ts-200,"Test")
        self.p = Prezzi("EUR",self.ts-3600,self.ts+3600,0,[(self.ts-70,101,50)],100)
        self.d.registra((2,.01,"TST",self.n),{"TST":self.p},self.ts)
        self.r = self.d.recente()

    def inserisci(self):
        self.ai.aggiungi(self.r,"ingresso",self.n,self.p,self.ts)

    @patch("analisi_groq.urlopen")
    def test_testo_libero_del_modello_rifiutato(self, apri):
        apri.return_value = io.BytesIO(b'{"choices":[{"finish_reason":"stop","message":{"content":"Evento confermato dal feed"}}]}')
        with self.assertRaises(ValueError):
            chiedi("test",{})

    @patch("analisi_groq.chiedi",return_value=APPROFONDIMENTI["contratto"])
    def test_finestre_rispetto_alla_notizia_corrente(self, _):
        pub = self.ts-180
        n = Notizia("Test firma un contratto","",pub,"Feed simulato")
        self.p.barre = [(pub-600+i*60,19.96+0.04*i/9,1000) for i in range(10)]
        self.p.barre += [(pub,20.10,1600),(pub+60,20.24,2000),(pub+120,20.36,2200)]
        dati = contesto(self.r,n,self.p,self.ts)
        msg = analizza("test",dati)
        for valore in ("solo il titolo","+0,20%","3 barre complete","+1,80%","20,36 EUR"):
            self.assertIn(valore,msg)
        aggiornamento = Notizia("Test rettifica il comunicato","",pub+90,"Feed")
        dati = contesto(self.r,aggiornamento,self.p,self.ts)
        self.assertEqual(dati["barre_complete_dopo"],1)
        self.assertAlmostEqual(dati["variazione_dopo_pct"],1.29)
        self.assertIn("una barra completa",analizza("test",dati))
        dati = contesto(self.r,n,None,self.ts)
        self.assertNotIn("variazione_dopo_pct",dati)
        self.assertIn("barre complete indisponibili",analizza("test",dati))

    def completa(self):
        self.ai.aggiorna(lambda *_:(101,self.ts))
        evento = self.ai.eventi.get(timeout=2)
        self.ai.eventi.put(evento)
        self.ai.aggiorna(lambda *_:(101,self.ts))

    @patch("avvisi_telegram.proteggi",return_value=b"test")
    @patch("avvisi_telegram.api")
    @patch("analisi_groq.chiedi",return_value="Commento di prova")
    def test_ingresso_poi_analisi(self, chiedi, api, _):
        self.inserisci()
        self.assertIsNone(self.d.db.execute("SELECT id FROM groq_analisi").fetchone())
        self.ai.chiave="test"
        self.inserisci()
        self.inserisci()
        self.completa()
        consegna(self.d.db)
        consegna(self.d.db)
        self.assertEqual(api.call_count,2)
        self.assertIn("Ingresso da valutare",api.call_args_list[0].kwargs["text"])
        self.assertIn("Commento di prova",api.call_args.kwargs["text"])
        self.assertEqual(chiedi.call_count,1)
        self.assertEqual(self.d.db.execute("SELECT prezzo FROM groq_analisi").fetchone()[0],101)

    @patch("analisi_groq.chiedi",side_effect=ValueError("Quota raggiunta"))
    def test_errore_preserva_ingresso(self, _):
        self.ai.chiave="test"
        self.inserisci()
        self.completa()
        self.assertEqual(self.d.db.execute("SELECT stato FROM groq_analisi").fetchone()[0],"errore")
        self.assertEqual(tuple(self.d.db.execute("SELECT tipo,stato FROM telegram_coda").fetchone()),
                         ("ingresso","attesa"))

    @patch("analisi_groq.chiedi",return_value="Commento tardivo")
    def test_risposta_tardiva_solo_registro(self, _):
        self.ai.chiave="test"
        self.inserisci()
        self.ai.aggiorna(lambda *_:(None,None))
        evento = self.ai.eventi.get(timeout=2)
        self.ai.eventi.put(evento)
        with patch("analisi_groq.time.time",return_value=self.ts+181):
            self.ai.aggiorna(lambda *_:(None,None))
        self.assertEqual(self.d.db.execute("SELECT COUNT(*) FROM telegram_coda").fetchone()[0],1)

    def test_notizia_su_posizione_deduplicata(self):
        self.ai.chiave="test"
        self.d.compra(self.r,101,self.ts)
        lista=[Strumento("TST","Test","azione","Test")]
        notizie=[self.n,Notizia("Test denies deal","https://example.org/update",self.ts+10,"Feed")]
        for _ in range(2):
            self.ai.notizie_posizione(lista,notizie,{"TST":self.p},self.ts+11)
        self.assertEqual([x[0] for x in self.d.db.execute("SELECT tipo FROM groq_analisi")],["notizia"])
