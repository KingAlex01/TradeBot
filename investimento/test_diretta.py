import base64
import json
import threading
import unittest
from unittest.mock import patch, MagicMock

from diario import Diario
from diretta import Diretta, FormatoYahoo, Tick, prezzo_yahoo
from mercati import Notizia, Prezzi


class DirettaTest(unittest.TestCase):
    def test_decodifica(self):
        dato = FormatoYahoo(simbolo="AAPL", prezzo=105, tempo=1001000)
        frame = {"type":"pricing", "message":base64.b64encode(dato.SerializeToString()).decode()}
        self.assertEqual(prezzo_yahoo(frame), Tick("AAPL",105,1001,"",None))
        self.assertIsNone(prezzo_yahoo({"type":"heartbeat"}))

    def test_uscita_con_scambio_valido(self):
        registro = Diario(":memory:")
        self.addCleanup(registro.db.close)
        mercato = Prezzi("USD",0,2000,0,[(840,100,250)],99)
        n = Notizia("Apple reports earnings","https://example.org",800,"test")
        registro.registra((2,.01,"AAPL",n),{"AAPL":mercato},920)
        registro.compra(registro.recente(),100,950)
        r = registro.recente()
        for ts,valuta in ((940,"USD"),(980,"USD"),(1002,"EUR"),(1005,"USD")):
            tick = Tick("AAPL",106,ts,valuta,None)
            self.assertIsNone(registro.uscita_da_scambio(r,tick,mercato,1003))
        tick = Tick("AAPL",106,1002,"USD",None)
        mercato.ritardo=15
        self.assertIsNone(registro.uscita_da_scambio(r,tick,mercato,1003))
        mercato.ritardo=0
        self.assertIn("Obiettivo +5%",registro.uscita_da_scambio(r,tick,mercato,1003))
        self.assertIsNone(registro.uscita_da_scambio(r,tick,mercato,1003))

    @patch("diretta.connect")
    def test_flusso_notizie(self, connetti):
        ws = MagicMock()
        connetti.return_value.__enter__.return_value = ws
        ws.recv.side_effect = [
            json.dumps([{"T":"success","msg":"authenticated"}]),
            json.dumps([{"T":"subscription","news":["*"]}]),
            json.dumps([{"T":"n","headline":"Company reports results","url":"https://example.org",
                         "created_at":"2026-12-11T12:00:00Z","source":"test"}])]
        with patch.object(Diretta,"avvia"):
            live = Diretta([], "id", "secret")
        articoli=[]
        def ricevi(tipo,dato):
            if tipo=="articolo":
                articoli.append(dato)
                live.ferma.set()
        with patch.object(live,"pubblica",side_effect=ricevi):
            live.notizie()
        self.assertEqual(len(articoli),1)
        self.assertEqual(json.loads(ws.send.call_args.args[0]),{"action":"subscribe","news":["*"]})
