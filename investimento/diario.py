"""Traccia separatamente prezzi osservati e operazioni dichiarate dall'utente."""
import sqlite3
from datetime import datetime

import snapshot
import trend
from mercati import Notizia
from momentum import FONTE as FONTE_MOMENTUM, REGOLA_MOMENTUM

REGOLA = "Eventi annunciati"
NOTA_CIECA = "Modalità cieca: rendimenti, vincite e confronti nascosti (/cieca off per mostrarli)."


def modalita_cieca(db):
    """True se la modalita' cieca e' attiva (preferenze_avvisi.cieca). False se la colonna non c'e' ancora."""
    try:
        r = db.execute("SELECT cieca FROM preferenze_avvisi WHERE id=1").fetchone()
    except sqlite3.OperationalError:
        return False
    return bool(r and r[0])


class Diario:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        schema = """CREATE TABLE IF NOT EXISTS segnali (
            id INTEGER PRIMARY KEY, giorno TEXT, simbolo TEXT, valuta TEXT, segnale REAL,
            fine REAL, prezzo REAL, titolo TEXT, link TEXT, pubblicata REAL,
            variazione REAL, volume REAL, manuale TEXT DEFAULT 'da valutare',
            acquisto REAL, comprato_il REAL, vendita REAL, motivo TEXT,
            prova TEXT DEFAULT 'attesa', entrata REAL, uscita REAL, barra_entrata REAL,
            ultima_barra REAL, capitale REAL, costi REAL, regola TEXT DEFAULT 'Iniziale',
            avvisato INTEGER NOT NULL DEFAULT 1, fonte TEXT, editore TEXT, originale TEXT,
            ora_originale REAL, spese_extra REAL, contesto TEXT, UNIQUE(giorno,simbolo,titolo COLLATE NOCASE))"""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            colonne = [c[1] for c in self.db.execute("PRAGMA table_info(segnali)")]
            if colonne and "fonte" not in colonne:
                # I trigger sui nuovi segnali vengono ricreati da Telegram dopo la migrazione.
                self.db.execute("DROP TRIGGER IF EXISTS telegram_ingresso")
                self.db.execute("DROP TRIGGER IF EXISTS telegram_uscita")
                self.db.execute("ALTER TABLE segnali RENAME TO segnali_precedenti")
                self.db.execute(schema)
                nomi = ",".join(colonne)
                self.db.execute(f"INSERT INTO segnali ({nomi}) SELECT {nomi} FROM segnali_precedenti")
                self.db.execute("DROP TABLE segnali_precedenti")
            else:
                self.db.execute(schema)
            colonne_segnali = [c[1] for c in self.db.execute("PRAGMA table_info(segnali)")]
            if "contesto" not in colonne_segnali:
                self.db.execute("ALTER TABLE segnali ADD COLUMN contesto TEXT")
            if "punteggio" not in colonne_segnali:
                self.db.execute("ALTER TABLE segnali ADD COLUMN punteggio REAL")
                self.db.execute("ALTER TABLE segnali ADD COLUMN punteggio_dettaglio TEXT")
            self.db.execute("""CREATE TABLE IF NOT EXISTS preferenze_avvisi(
                id INTEGER PRIMARY KEY CHECK(id=1), massimo INTEGER DEFAULT 0, spese_extra REAL)""")
            self.db.execute("INSERT OR IGNORE INTO preferenze_avvisi(id) VALUES(1)")
            if "momentum" not in [c[1] for c in self.db.execute("PRAGMA table_info(preferenze_avvisi)")]:
                self.db.execute("ALTER TABLE preferenze_avvisi ADD COLUMN momentum INTEGER NOT NULL DEFAULT 0")
            if "cieca" not in [c[1] for c in self.db.execute("PRAGMA table_info(preferenze_avvisi)")]:
                self.db.execute("ALTER TABLE preferenze_avvisi ADD COLUMN cieca INTEGER NOT NULL DEFAULT 0")
            snapshot.prepara(self.db)

    def recente(self):
        return self.db.execute("""SELECT * FROM segnali ORDER BY
            (manuale IN ('aperta','avviso uscita')) DESC, avvisato DESC,
            (manuale='da valutare') DESC, segnale DESC, id LIMIT 1""").fetchone()

    def posizioni_lettera(self, ora, quotes):
        simboli = set()
        with self.db:
            for r in self.db.execute("""SELECT a.*,s.simbolo,s.fine FROM riscontri_avviso a
                    JOIN segnali s ON s.id=a.segnale_id WHERE tipo='ingresso' AND lettera IS NOT NULL
                    AND esito IS NULL""").fetchall():
                ultimo = r["ultima_lettura"] or max(r["accettato"], r["ora_prezzo"])
                dati = quotes.get(r["simbolo"])
                ts, bid = None,None
                esito = None
                if ora-ultimo>90 or ora>=r["fine"]:
                    esito = "copertura interrotta"
                elif dati and ultimo<dati[0]<=ora and ora-dati[0]<=15:
                    ts,bid,_ = dati
                    esito = soglia(bid,r["lettera"])
                    if not esito and ts>=r["fine"]-300:
                        esito = "fine seduta"
                if esito or ts:
                    self.db.execute("""UPDATE riscontri_avviso SET ultima_lettura=?, esito=?,
                        bid_uscita=?, ora_uscita=? WHERE segnale_id=? AND tipo='ingresso'""",
                        (ts or ultimo,esito,bid if esito else None,ts if esito else None,r["segnale_id"]))
                if not esito:
                    simboli.add(r["simbolo"])
        return simboli

    def registra(self, candidato, prezzi, ora, capitale=1000, costi=None, contesto=None, regola=REGOLA):
        rapporto, movimento, simbolo, n = candidato
        p = prezzi[simbolo]
        lettura = trend.codifica(contesto)
        with self.db:
            giorno = datetime.fromtimestamp(ora).date().isoformat()
            r = self.db.execute("""INSERT OR IGNORE INTO segnali
                (giorno,simbolo,valuta,segnale,fine,prezzo,titolo,link,pubblicata,variazione,volume,
                 capitale,costi,regola,fonte,editore,originale,ora_originale,contesto,spese_extra,avvisato,manuale)
                SELECT ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,spese_extra, ammesso,
                       CASE WHEN ammesso THEN 'da valutare' ELSE 'solo registro' END
                FROM (SELECT spese_extra, massimo=0 OR
                     (SELECT COUNT(*) FROM segnali WHERE giorno=? AND avvisato=1)<massimo AS ammesso
                     FROM preferenze_avvisi WHERE id=1)
                WHERE NOT EXISTS(SELECT 1 FROM segnali WHERE giorno=? AND simbolo=? AND link=? AND link<>'')
                RETURNING avvisato,id""",
                (giorno, simbolo, p.valuta, ora, p.fine,p.barre[-1][1], n.titolo, n.url,
                 n.quando, movimento, rapporto,capitale,costi,regola,n.fonte,n.editore,n.originale,
                 n.ora_originale,lettura,giorno,giorno,simbolo,n.url)).fetchone()
            if r:
                snapshot.registra_snapshot(self.db, giorno, ora, simbolo, n, p,
                                           "registrato" if r[0] else "solo registro", "",
                                           rapporto, movimento, r[1], lettura)
            if not r and n.originale:
                self.db.execute("""UPDATE segnali SET originale=?,ora_originale=?
                    WHERE giorno=? AND simbolo=? AND (link=? OR titolo=? COLLATE NOCASE)
                    AND (COALESCE(originale,'')='' OR (originale=? AND ora_originale IS NULL AND ? IS NOT NULL))""",
                    (n.originale,n.ora_originale,giorno,simbolo,n.url,n.titolo,n.originale,n.ora_originale))
            return bool(r and r[0])

    def momentum_avvisi(self):
        return bool(self.db.execute("SELECT momentum FROM preferenze_avvisi WHERE id=1").fetchone()[0])

    def imposta_momentum(self, attivi):
        with self.db:
            self.db.execute("UPDATE preferenze_avvisi SET momentum=? WHERE id=1", (int(bool(attivi)),))

    def cieca(self):
        """Modalita' cieca: dashboard e messaggi automatici senza rendimenti, vincite ne' confronti."""
        return modalita_cieca(self.db)

    def imposta_cieca(self, attiva):
        with self.db:
            self.db.execute("UPDATE preferenze_avvisi SET cieca=? WHERE id=1", (int(bool(attiva)),))

    def registra_momentum(self, rottura, prezzi, ora, capitale=1000, costi=None, contesto=None):
        """Una sola rottura per strumento e giorno, e nessuna se lo strumento ha gia' un segnale
        di un'altra regola nello stesso giorno: la notizia puo' essere uscita da piu' dei 90 minuti
        guardati dal motore, ma la rottura non e' «senza notizia» (HAWK il 21/12/2026: avviso doppio
        e operazione contata due volte). Con gli avvisi momentum disattivati o oltre il limite
        giornaliero la riga resta «solo registro» ma la prova simulata parte comunque.
        Ritorna True se il segnale va avvisato."""
        r, p = rottura, prezzi[rottura.simbolo]
        lettura = trend.codifica(contesto)
        with self.db:
            giorno = datetime.fromtimestamp(ora).date().isoformat()
            riga = self.db.execute("""INSERT OR IGNORE INTO segnali
                (giorno,simbolo,valuta,segnale,fine,prezzo,titolo,link,pubblicata,variazione,volume,
                 capitale,costi,regola,fonte,editore,contesto,spese_extra,avvisato,manuale)
                SELECT ?,?,?,?,?,?,?,'',?,?,?,?,?,?,?,?,?,spese_extra, ammesso,
                       CASE WHEN ammesso THEN 'da valutare' ELSE 'solo registro' END
                FROM (SELECT spese_extra, momentum AND (massimo=0 OR
                     (SELECT COUNT(*) FROM segnali WHERE giorno=? AND avvisato=1)<massimo) AS ammesso
                     FROM preferenze_avvisi WHERE id=1)
                WHERE NOT EXISTS(SELECT 1 FROM segnali WHERE giorno=? AND simbolo=?)
                RETURNING avvisato,id""",
                (giorno, r.simbolo, p.valuta, ora, p.fine, p.barre[-1][1], r.descrizione, r.quando,
                 r.movimento, r.rapporto, capitale, costi, REGOLA_MOMENTUM, FONTE_MOMENTUM, r.schema,
                 lettura, giorno, giorno, r.simbolo)).fetchone()
            if riga:
                evento = Notizia(r.descrizione, "", r.quando, FONTE_MOMENTUM, r.schema)
                snapshot.registra_snapshot(self.db, giorno, ora, r.simbolo, evento, p,
                                           "registrato" if riga[0] else "solo registro", r.schema,
                                           r.rapporto, r.movimento, riga[1], lettura)
            return bool(riga and riga[0])

    def registra_scartati(self, scartati, prezzi, ora):
        """Salva gli eventi che hanno nominato lo strumento ma non hanno superato le soglie."""
        giorno = datetime.fromtimestamp(ora).date().isoformat()
        with self.db:
            for x in scartati:
                n, simbolo = x["notizia"], x["simbolo"]
                p = prezzi.get(simbolo)
                if not p:
                    continue
                if self.db.execute("""SELECT 1 FROM segnali WHERE giorno=? AND simbolo=?
                        AND (link=? OR titolo=? COLLATE NOCASE)""", (giorno, simbolo, n.url, n.titolo)).fetchone():
                    continue
                snapshot.registra_snapshot(self.db, giorno, ora, simbolo, n, p, "scartato",
                                           x["motivo"], x["rapporto"], x["movimento"],
                                           contesto=trend.codifica(x.get("contesto")))

    def compra(self, r, prezzo, ora):
        with self.db:
            return self.db.execute("""UPDATE segnali SET manuale='aperta', acquisto=?, comprato_il=?
                WHERE id=? AND manuale='da valutare' AND segnale+180>? AND fine-300>?
                AND NOT EXISTS (SELECT 1 FROM segnali WHERE manuale IN ('aperta','avviso uscita'))""",
                (prezzo, ora, r["id"], ora, ora)).rowcount

    def chiudi(self, r, prezzo):
        with self.db:
            self.db.execute("""UPDATE segnali SET manuale='chiusa', vendita=?
                WHERE id=? AND manuale IN ('aperta','avviso uscita')""", (prezzo, r["id"]))

    def ignora(self, r):
        with self.db:
            self.db.execute("UPDATE segnali SET manuale='ignorato' WHERE id=? AND manuale='da valutare'",
                            (r["id"],))

    def uscita_da_scambio(self, r, tick, mercato, ora):
        if (not r or r["manuale"] != "aperta" or r["simbolo"] != tick.simbolo
                or not tick.recente(ora) or tick.tempo < r["comprato_il"] or not mercato
                or mercato.ritardo not in (0,None) or mercato.valuta != r["valuta"]
                or (tick.valuta and tick.valuta != r["valuta"])
                or mercato.fine != r["fine"] or not mercato.inizio <= tick.tempo <= ora < r["fine"]-300):
            return
        esito = soglia(tick.prezzo, r["acquisto"])
        if esito:
            motivo = f'{esito} · scambio indicativo Yahoo {tick.prezzo:.4f} {r["valuta"]}'
            with self.db:
                cambiato = self.db.execute("""UPDATE segnali SET manuale='avviso uscita',motivo=?
                    WHERE id=? AND manuale='aperta'""",(motivo,r["id"])).rowcount
            if cambiato:
                return f'{tick.simbolo} · {motivo}'

    def aggiorna(self, prezzi, ora, denaro=None):
        avvisi = []
        with self.db:
            righe = self.db.execute("""SELECT * FROM segnali WHERE manuale IN ('da valutare','aperta')
                OR prova IN ('attesa','in corso')""").fetchall()
            for r in righe:
                identificativo = r["id"]
                p = prezzi.get(r["simbolo"])
                b = None
                if p and p.fresco(ora) and p.valuta == r["valuta"] and p.fine == r["fine"]:
                    b = p.barre[-1]
                fine = ora >= r["fine"]-300
                if r["manuale"] == "da valutare" and (ora >= r["segnale"]+180 or fine):
                    self.db.execute("UPDATE segnali SET manuale='scaduto' WHERE id=?", (identificativo,))
                if r["manuale"] == "aperta":
                    motivo = "Fine seduta" if fine else None
                    if not motivo and b and b[0] >= r["comprato_il"]:
                        motivo = soglia(b[1], r["acquisto"])
                        if motivo:
                            motivo += " · ultima transazione indicativa"
                    if not fine and denaro and denaro[0] == r["simbolo"]:
                        _, ts, bid = denaro
                        if 0 <= ora-ts <= 15 and ts >= r["comprato_il"]:
                            riscontro = soglia(bid, r["acquisto"])
                            if riscontro:
                                motivo = riscontro + f" · denaro IEX {bid:.4f} USD"
                    if motivo:
                        self.db.execute("UPDATE segnali SET manuale='avviso uscita', motivo=? WHERE id=?",
                                        (motivo, identificativo))
                        avvisi.append(f'{r["simbolo"]} · {motivo}')
                if r["prova"] == "attesa":
                    if fine or ora-r["segnale"] > 240:
                        self.db.execute("UPDATE segnali SET prova='dati insufficienti' WHERE id=?", (identificativo,))
                    elif b and b[0] >= r["segnale"]:
                        self.db.execute("""UPDATE segnali SET prova='in corso',entrata=?,barra_entrata=?,ultima_barra=?
                            WHERE id=?""", (b[1],b[0],b[0],identificativo))
                elif r["prova"] == "in corso":
                    if ora-r["ultima_barra"] > 240:
                        self.db.execute("UPDATE segnali SET prova='copertura interrotta' WHERE id=?", (identificativo,))
                    elif b and b[0] > r["ultima_barra"]:
                        ultima = r["ultima_barra"]
                        for ts, prezzo, _ in p.barre:
                            if ts <= ultima:
                                continue
                            if ts != ultima + 60:
                                self.db.execute("UPDATE segnali SET prova='copertura interrotta' WHERE id=?", (identificativo,))
                                break
                            ultima = ts
                            esito = soglia(prezzo, r["entrata"])
                            if not esito and ts + 60 >= r["fine"] - 300:
                                esito = "fine seduta"
                            if esito:
                                self.db.execute("UPDATE segnali SET prova=?,uscita=? WHERE id=?",
                                                (esito, prezzo, identificativo))
                                break
                        self.db.execute("UPDATE segnali SET ultima_barra=? WHERE id=?", (ultima, identificativo))
                    elif ora >= r["fine"]:
                        self.db.execute("UPDATE segnali SET prova='uscita non osservata' WHERE id=?", (identificativo,))
        return avvisi


def soglia(prezzo, entrata):
    if prezzo >= entrata * 1.05:
        return "Obiettivo +5%"
    if prezzo <= entrata * 0.99:
        return "Soglia −1%"
