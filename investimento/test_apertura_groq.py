import io
import json
import os
import unittest
from unittest import mock

import classifica
import motore
from apertura import REGOLA_APERTURA, esamina_apertura
from diario import Diario
from mercati import Notizia, Prezzi, Strumento, esamina
from motore import Motore

INIZIO = 1_000_020
FINE = INIZIO + 390*60
ACME = Strumento("ACME", "Acme", "azione", "Acme")


def seduta(chiusure, volume=1000, precedente=100):
    barre = [(INIZIO+i*60, c, volume) for i, c in enumerate(chiusure)]
    return Prezzi("USD", INIZIO, FINE, 0, barre, precedente)


def ora_di(p):
    return p.barre[-1][0]+90


GAP = [103, 103.4, 103.2, 103.5, 103.3, 103.1, 103.3, 103.7]   # +3% e rottura del massimo dei primi 5


class AperturaTest(unittest.TestCase):
    def notizia(self, titolo="Acme reports quarterly results", ore_prima=2):
        return Notizia(titolo, "https://e.org/a", INIZIO-ore_prima*3600, "Feed")

    def test_segnale_con_notizia_prima_dell_apertura(self):
        p = seduta(GAP)
        c = esamina_apertura([ACME], {"ACME": p}, [self.notizia()], ora_di(p), {"ACME": 1000})
        self.assertEqual(len(c), 1)
        volume, gap, simbolo, n = c[0]
        self.assertEqual(simbolo, "ACME")
        self.assertGreater(volume, 2)
        self.assertAlmostEqual(gap, 0.037, places=3)

    def test_casi_esclusi(self):
        p = seduta(GAP)
        ora = ora_di(p)
        prova = lambda notizie, volumi={"ACME": 1000}, prezzi=None: esamina_apertura(
            [ACME], prezzi or {"ACME": p}, notizie, ora, volumi)
        self.assertEqual(prova([self.notizia(ore_prima=20)]), [])                      # troppo vecchia
        self.assertEqual(prova([self.notizia("Could Acme report results?")]), [])       # ipotesi
        self.assertEqual(prova([self.notizia(), self.notizia("Acme faces lawsuit", 1)]), [])  # rischio
        self.assertEqual(prova([self.notizia()], volumi={}), [])                        # volume medio ignoto
        piccolo = seduta([101, 101.4, 101.2, 101.5, 101.3, 101.1, 101.3, 101.7])
        self.assertEqual(prova([self.notizia()], prezzi={"ACME": piccolo}), [])         # gap < 2%

    def test_evento_riconosciuto_solo_da_groq(self):
        p = seduta(GAP)
        n = self.notizia("Acme lands deal with big retailer")
        self.assertEqual(esamina_apertura([ACME], {"ACME": p}, [n], ora_di(p), {"ACME": 1000}), [])
        extra = frozenset({n.titolo.casefold()})
        self.assertEqual(len(esamina_apertura([ACME], {"ACME": p}, [n], ora_di(p), {"ACME": 1000}, extra)), 1)

    def test_registrazione_con_regola_propria(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": ""}):
            m = Motore(":memory:", diretta=False)
        self.addCleanup(m.diario.db.close)
        p = seduta(GAP)
        m.prezzi = {"ACME": p}
        m.lista = [ACME]
        with mock.patch.object(motore, "giornaliero", return_value=None), \
             mock.patch.object(m, "volumi_medi", return_value={"ACME": 1000}):
            m.valuta_apertura([self.notizia()], ora_di(p))
        r = m.diario.db.execute("SELECT regola, avvisato FROM segnali").fetchone()
        self.assertEqual(tuple(r), (REGOLA_APERTURA, 1))


class ClassificaTest(unittest.TestCase):
    def setUp(self):
        self.d = Diario(":memory:")
        self.addCleanup(self.d.db.close)
        classifica.prepara(self.d.db)

    def test_interpreta_e_valida(self):
        testo = 'Ecco: {"risultati":[{"i":0,"evento":true,"direzione":"positiva","rilevanza":3,"tipo":"accordo"},' \
                '{"i":1,"evento":"si","direzione":"positiva","rilevanza":2},{"i":5,"evento":false,"direzione":"neutra","rilevanza":1},' \
                '{"i":2,"evento":false,"direzione":"strana","rilevanza":1},{"i":0,"evento":false,"direzione":"neutra","rilevanza":1}]}'
        r = classifica.interpreta(testo, 3)
        self.assertEqual(len(r), 1)
        self.assertEqual((r[0]["i"], r[0]["tipo"]), (0, "accordo"))
        self.assertEqual(classifica.interpreta("niente json", 3), [])

    def test_da_classificare_salva_ed_eventi(self):
        ora = 2_000_000_000
        notizie = [Notizia("Acme lands deal with big retailer", "u1", ora-600, "F"),
                   Notizia("Acme lands deal with big retailer", "u2", ora-500, "G"),
                   Notizia("Unrelated headline", "u3", ora-400, "F")]
        elementi = classifica.da_classificare(self.d.db, [ACME], notizie, ora)
        self.assertEqual([e[0] for e in elementi], ["Acme lands deal with big retailer"])
        classifica.salva(self.d.db, elementi, [dict(i=0, evento=True, direzione="positiva", rilevanza=2, tipo="accordo")], ora)
        self.assertEqual(classifica.da_classificare(self.d.db, [ACME], notizie, ora), [])
        self.assertEqual(classifica.eventi(self.d.db, ora), frozenset({"acme lands deal with big retailer"}))
        self.assertIn("evento · positiva · rilevanza media", classifica.giudizio(self.d.db, notizie[0].titolo))

    def test_risposta_mancante_non_diventa_evento(self):
        ora = 2_000_000_000
        elementi = [("Acme lands deal", "ACME", ora)]
        classifica.salva(self.d.db, elementi, [], ora)
        self.assertEqual(classifica.eventi(self.d.db, ora), frozenset())
        self.assertEqual(classifica.giudizio(self.d.db, "Acme lands deal"), "")

    def test_richiesta_con_errori_http(self):
        from urllib.error import HTTPError
        def rifiuta(req, timeout):
            raise HTTPError(req.full_url, 429, "quota", {}, None)
        with self.assertRaises(ValueError) as e:
            classifica.richiedi("k", [("t", "S", 0)], apri=rifiuta)
        self.assertIn("Quota", str(e.exception))
        def risponde(req, timeout):
            corpo = {"choices": [{"message": {"content": json.dumps({"risultati": [
                {"i": 0, "evento": True, "direzione": "positiva", "rilevanza": 3, "tipo": "risultati"}]})}}]}
            return io.BytesIO(json.dumps(corpo).encode())
        self.assertEqual(classifica.richiedi("k", [("t", "S", 0)], apri=risponde)[0]["rilevanza"], 3)

    def test_esamina_con_eventi_extra(self):
        barre = [(t, 100 if t < 600 else 102, 100 if t < 600 else 200) for t in range(0, 780, 60)]
        prezzi = {"ACME": Prezzi("USD", 0, 6000, 0, barre, 100)}
        n = Notizia("Acme lands deal with big retailer", "https://e.org", 600, "t")
        self.assertEqual(esamina([ACME], prezzi, [n], 800)[0], [])
        segnali, _ = esamina([ACME], prezzi, [n], 800, eventi_extra=frozenset({n.titolo.casefold()}))
        self.assertEqual(len(segnali), 1)


if __name__ == "__main__":
    unittest.main()
