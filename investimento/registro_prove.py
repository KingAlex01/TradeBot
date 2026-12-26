"""Registro delle prove (misura 3f del piano 2027): ogni test tentato, in sola aggiunta.

Serve a contare le prove davvero tentate per famiglia (P, S1, S1b, S2, S3, S4), come richiede il
Deflated Sharpe, e a fissare con la data i valori decisi in cieco, per esempio N_max a 50 prove
(famiglia P, ipotesi «N_max», parametri {"n_max": ...}).

Le righe non si modificano e non si cancellano: due trigger bloccano UPDATE e DELETE e un terzo blocca
un INSERT che riusa un id gia' presente (INSERT OR REPLACE cancellerebbe la riga vecchia senza far
scattare il trigger sul DELETE). Una correzione e' una riga nuova che cita la precedente in «note».
"""
import json
import time

FAMIGLIE = ("P", "S1", "S1b", "S2", "S3", "S4")
CAMPIONI = ("sviluppo", "verifica")


def prepara(db):
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS registro_prove(
            id INTEGER PRIMARY KEY, creato REAL NOT NULL, famiglia TEXT NOT NULL,
            ipotesi TEXT NOT NULL, parametri TEXT NOT NULL,
            campione TEXT NOT NULL CHECK (campione IN ('sviluppo','verifica')),
            n INTEGER, sedute INTEGER, stat REAL, p_grezzo REAL, p_corretto REAL, note TEXT)""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS registro_prove_senza_modifiche
            BEFORE UPDATE ON registro_prove
            BEGIN SELECT RAISE(ABORT, 'registro_prove: solo aggiunte, nessuna modifica'); END""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS registro_prove_senza_cancellazioni
            BEFORE DELETE ON registro_prove
            BEGIN SELECT RAISE(ABORT, 'registro_prove: solo aggiunte, nessuna cancellazione'); END""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS registro_prove_senza_sostituzioni
            BEFORE INSERT ON registro_prove
            WHEN NEW.id IS NOT NULL AND EXISTS(SELECT 1 FROM registro_prove WHERE id=NEW.id)
            BEGIN SELECT RAISE(ABORT, 'registro_prove: id già usato, le righe non si sostituiscono'); END""")


def registra_prova(db, famiglia, ipotesi, parametri, campione, n=None, sedute=None, stat=None, p_grezzo=None,
                   p_corretto=None, note=None, creato=None):
    """Aggiunge una prova al registro e ne ritorna l'id. parametri: dict (salvato in JSON con le chiavi
    ordinate) oppure testo JSON gia' pronto."""
    if famiglia not in FAMIGLIE:
        raise ValueError(f"Famiglia sconosciuta: {famiglia!r}. Ammesse: {', '.join(FAMIGLIE)}")
    if campione not in CAMPIONI:
        raise ValueError(f"Campione sconosciuto: {campione!r}. Ammessi: {', '.join(CAMPIONI)}")
    if not ipotesi or not str(ipotesi).strip():
        raise ValueError("Ipotesi vuota")
    testo = parametri if isinstance(parametri, str) else json.dumps(parametri, sort_keys=True, ensure_ascii=False)
    json.loads(testo)   # deve essere JSON valido
    with db:
        return db.execute("""INSERT INTO registro_prove(creato,famiglia,ipotesi,parametri,campione,n,sedute,stat,
            p_grezzo,p_corretto,note) VALUES(?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
            (creato or time.time(), famiglia, str(ipotesi).strip(), testo, campione, n, sedute, stat, p_grezzo,
             p_corretto, note)).fetchone()[0]


def conta(db, famiglia=None, campione=None):
    """Numero di prove registrate, per famiglia e campione se indicati."""
    sql, par = "SELECT COUNT(*) FROM registro_prove WHERE 1=1", []
    if famiglia:
        sql += " AND famiglia=?"
        par.append(famiglia)
    if campione:
        sql += " AND campione=?"
        par.append(campione)
    return db.execute(sql, par).fetchone()[0]


def ultimo_valore(db, famiglia, ipotesi, chiave, predefinito=None):
    """Valore `chiave` dei parametri dell'ultima riga con quella famiglia e ipotesi (es. N_max)."""
    r = db.execute("""SELECT parametri FROM registro_prove WHERE famiglia=? AND ipotesi=?
        ORDER BY id DESC LIMIT 1""", (famiglia, ipotesi)).fetchone()
    if not r:
        return predefinito
    return json.loads(r[0]).get(chiave, predefinito)
