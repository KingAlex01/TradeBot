import json
import sqlite3
import unittest

import registro_prove
from registro_prove import conta, prepara, registra_prova, ultimo_valore


class RegistroProveTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        prepara(self.db)
        prepara(self.db)   # idempotente

    def test_registra_e_legge(self):
        i = registra_prova(self.db, "S1", "uscita Z contro controllo", {"uscita": "Z", "k": 3}, "sviluppo",
                           n=40, sedute=28, stat=0.8, p_grezzo=0.21, creato=1000.0)
        r = self.db.execute("SELECT * FROM registro_prove WHERE id=?", (i,)).fetchone()
        self.assertEqual((r["famiglia"], r["campione"], r["n"], r["creato"]), ("S1", "sviluppo", 40, 1000.0))
        self.assertEqual(json.loads(r["parametri"]), {"k": 3, "uscita": "Z"})
        self.assertEqual(r["parametri"], '{"k": 3, "uscita": "Z"}')   # chiavi ordinate
        self.assertEqual(conta(self.db), 1)
        self.assertEqual(conta(self.db, "S1", "verifica"), 0)

    def test_update_e_delete_bloccati(self):
        i = registra_prova(self.db, "P", "N_max", {"n_max": 200}, "sviluppo")
        with self.assertRaises(sqlite3.DatabaseError):
            with self.db:
                self.db.execute("UPDATE registro_prove SET note='x' WHERE id=?", (i,))
        with self.assertRaises(sqlite3.DatabaseError):
            with self.db:
                self.db.execute("DELETE FROM registro_prove")
        with self.assertRaises(sqlite3.DatabaseError):
            with self.db:
                self.db.execute("""INSERT OR REPLACE INTO registro_prove(id,creato,famiglia,ipotesi,parametri,campione)
                    VALUES(?,1,'P','N_max','{"n_max": 300}','verifica')""", (i,))
        self.assertEqual(conta(self.db), 1)
        self.assertEqual(ultimo_valore(self.db, "P", "N_max", "n_max"), 200)

    def test_correzione_e_ultimo_valore(self):
        registra_prova(self.db, "P", "N_max", {"n_max": 200}, "sviluppo")
        registra_prova(self.db, "P", "N_max", {"n_max": 240}, "verifica", note="ricalcolo in cieco a 50 prove")
        self.assertEqual(ultimo_valore(self.db, "P", "N_max", "n_max"), 240)
        self.assertEqual(ultimo_valore(self.db, "P", "assente", "n_max", 7), 7)

    def test_valori_non_ammessi(self):
        with self.assertRaises(ValueError):
            registra_prova(self.db, "S9", "x", {}, "sviluppo")
        with self.assertRaises(ValueError):
            registra_prova(self.db, "S1", "x", {}, "prova")
        with self.assertRaises(ValueError):
            registra_prova(self.db, "S1", " ", {}, "sviluppo")
        with self.assertRaises(ValueError):
            registra_prova(self.db, "S1", "x", "non json", "sviluppo")
        self.assertEqual(conta(self.db), 0)
        self.assertEqual(registro_prove.FAMIGLIE, ("P", "S1", "S1b", "S2", "S3", "S4"))


if __name__ == "__main__":
    unittest.main()
