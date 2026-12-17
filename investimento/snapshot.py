"""Snapshot dei candidati e delle barre di minuto, per rigiocare le regole offline.

Ogni evento (notizia + strumento) viene registrato una sola volta per giorno, anche quando
non diventa un segnale. Le barre della seduta sono salvate una volta per strumento e giorno
e aggiornate ogni pochi minuti finche' la seduta non e' completa.
"""
import json

INTERVALLO_BARRE = 300


def prepara(db):
    db.execute("""CREATE TABLE IF NOT EXISTS snapshot_candidati(
        id INTEGER PRIMARY KEY, giorno TEXT NOT NULL, simbolo TEXT NOT NULL, link TEXT NOT NULL,
        creato REAL, titolo TEXT, editore TEXT, fonte TEXT, pubblicata REAL,
        esito TEXT, motivo TEXT DEFAULT '', segnale_id INTEGER, rapporto REAL, movimento REAL,
        prezzo REAL, valuta TEXT, ora_barra REAL, ritardo INTEGER, precedente REAL,
        inizio REAL, fine REAL, contesto TEXT, UNIQUE(giorno,simbolo,link))""")
    if "contesto" not in [c[1] for c in db.execute("PRAGMA table_info(snapshot_candidati)")]:
        db.execute("ALTER TABLE snapshot_candidati ADD COLUMN contesto TEXT")
    db.execute("""CREATE TABLE IF NOT EXISTS barre_giorno(
        giorno TEXT NOT NULL, simbolo TEXT NOT NULL, valuta TEXT, inizio REAL, fine REAL,
        barre TEXT NOT NULL, aggiornato REAL, completa INTEGER DEFAULT 0, chiuso INTEGER DEFAULT 0,
        PRIMARY KEY(giorno,simbolo))""")
    db.execute("""CREATE TABLE IF NOT EXISTS controllo_segnali(
        segnale_id INTEGER PRIMARY KEY, n INTEGER, media REAL, calcolato REAL)""")


def codifica(barre):
    return json.dumps([[int(t), p, v] for t, p, v in barre], separators=(",", ":"))


def decodifica(testo):
    return [(int(t), p, v) for t, p, v in json.loads(testo)]


def registra_snapshot(db, giorno, ora, simbolo, n, p, esito, motivo, rapporto, movimento, segnale_id=None,
                      contesto=None):
    """Da chiamare dentro una transazione gia' aperta dal chiamante. contesto: lettura del trend in JSON."""
    ultimo = p.barre[-1] if p.barre else None
    chiave = (giorno, simbolo, n.url or "")
    nuovo = db.execute("""INSERT OR IGNORE INTO snapshot_candidati
        (giorno,simbolo,link,creato,titolo,editore,fonte,pubblicata,esito,motivo,segnale_id,
         rapporto,movimento,prezzo,valuta,ora_barra,ritardo,precedente,inizio,fine,contesto)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (*chiave, ora, n.titolo, n.editore, n.fonte, n.quando, esito, motivo, segnale_id,
         rapporto, movimento, ultimo[1] if ultimo else None, p.valuta,
         ultimo[0] if ultimo else None, p.ritardo, p.precedente, p.inizio, p.fine, contesto)).rowcount
    if not nuovo:
        if segnale_id is not None:
            # L'evento era stato scartato e poi e' diventato un segnale: vale lo stato del segnale.
            db.execute("""UPDATE snapshot_candidati SET esito=?,motivo=?,segnale_id=?,rapporto=?,movimento=?,
                prezzo=?,ora_barra=?,contesto=COALESCE(?,contesto)
                WHERE giorno=? AND simbolo=? AND link=? AND segnale_id IS NULL""",
                (esito, motivo, segnale_id, rapporto, movimento, ultimo[1] if ultimo else None,
                 ultimo[0] if ultimo else None, contesto, *chiave))
        else:
            db.execute("""UPDATE snapshot_candidati SET motivo=?,rapporto=?,movimento=?,contesto=COALESCE(?,contesto)
                WHERE giorno=? AND simbolo=? AND link=? AND segnale_id IS NULL""",
                (motivo, rapporto, movimento, contesto, *chiave))
    db.execute("""INSERT OR IGNORE INTO barre_giorno(giorno,simbolo,valuta,inizio,fine,barre,aggiornato,completa)
        VALUES(?,?,?,?,?,?,?,0)""",
        (giorno, simbolo, p.valuta, p.inizio, p.fine, codifica(p.barre), ora))


def aggiorna_barre(db, prezzi, ora, intervallo=INTERVALLO_BARRE):
    """Aggiorna le barre salvate degli strumenti con snapshot aperti. Ritorna le righe scritte."""
    scritte = 0
    with db:
        # Le righe di sedute concluse da tempo e mai completate non vanno piu' seguite.
        db.execute("UPDATE barre_giorno SET chiuso=1 WHERE chiuso=0 AND fine<?", (ora-7200,))
        for giorno, simbolo, fine, aggiornato in db.execute(
                "SELECT giorno,simbolo,fine,aggiornato FROM barre_giorno WHERE chiuso=0").fetchall():
            p = prezzi.get(simbolo)
            if not p or not p.barre or p.fine != fine:
                continue
            finale = ora >= fine
            if not finale and ora-aggiornato < intervallo:
                continue
            completa = p.barre[-1][0] >= fine-360
            db.execute("""UPDATE barre_giorno SET barre=?,aggiornato=?,completa=?,chiuso=?
                WHERE giorno=? AND simbolo=?""",
                (codifica(p.barre), ora, int(completa), int(completa or finale), giorno, simbolo))
            scritte += 1
    return scritte
