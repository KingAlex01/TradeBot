"""Allarmi di salute e messaggi programmati del servizio sul server.

- Allarme se per 10 minuti non arriva una scansione riuscita, oppure se per 5 scansioni di fila
  almeno meta' delle fonti risponde con un errore. Un solo messaggio per episodio, piu' uno
  quando tutto torna regolare.
- Riepilogo serale nei giorni feriali alle 22:30 (dopo la chiusura USA).
- Report settimanale delle statistiche il sabato alle 10:00.
Con la modalita' cieca attiva (/cieca on) riepilogo serale, report settimanale e report mensile
mostrano solo conteggi e qualita' dei dati: nessun rendimento, vincita o confronto tra conti e uscite.

Gli invii programmati sono annotati nel database, cosi' un riavvio non li ripete.
"""
import gzip
import os
import sqlite3
import tempfile
from datetime import datetime, time as orario_giorno

from momentum import REGOLA_MOMENTUM
from conto import Conto
from diario import NOTA_CIECA, modalita_cieca
from portafogli import Portafogli
from statistiche import report, report_cieco

MINUTI_SENZA_SCANSIONE = 10
SCANSIONI_FONTI = 5
QUOTA_FONTI = 0.5
SERALE = orario_giorno(22, 30)
SETTIMANALE = (5, orario_giorno(10, 0))   # sabato
MENSILE = orario_giorno(9, 0)             # il primo del mese, per il mese precedente
BACKUP = (6, orario_giorno(10, 0))         # domenica
MINUTI_FLUSSO = 10
LIMITE_BACKUP = 45_000_000                 # Telegram accetta file fino a 50 MB


def prepara(db):
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS servizio_invii(
            tipo TEXT, chiave TEXT, inviato REAL, PRIMARY KEY(tipo, chiave))""")


def backup_compresso(db):
    """Copia coerente del database compressa con gzip, in byte."""
    cartella = tempfile.mkdtemp(prefix="tradebot-")
    percorso = os.path.join(cartella, "copia.sqlite3")
    try:
        copia = sqlite3.connect(percorso)
        with copia:
            db.backup(copia)
        copia.close()
        with open(percorso, "rb") as f:
            return gzip.compress(f.read(), compresslevel=6)
    finally:
        try:
            os.remove(percorso)
            os.rmdir(cartella)
        except OSError:
            pass


def mercato_usa_aperto(prezzi, ora):
    return any(p.valuta == "USD" and p.inizio <= ora < p.fine for p in prezzi.values())


def quota_errori(errori, letture):
    totale = len(set(errori) | set(letture))
    return len(errori)/totale if totale else 0.0


def riepilogo_giorno(db, giorno, scansioni=None, cieca=None):
    """Testo del riepilogo di una giornata (data ISO locale). cieca None: legge la preferenza nel database."""
    if cieca is None:
        cieca = modalita_cieca(db)
    righe = [f"Riepilogo del {datetime.fromisoformat(giorno).strftime('%d/%m/%Y')}"]
    if scansioni is not None:
        righe.append(f"Scansioni riuscite oggi (dall'ultimo avvio): {scansioni}")
    for regola, nome in ((None, "Notizie"), (REGOLA_MOMENTUM, "Momentum")):
        filtro = "regola=?" if regola else "regola<>?"
        r = db.execute(f"""SELECT COUNT(*), COALESCE(SUM(avvisato),0) FROM segnali
            WHERE giorno=? AND {filtro}""", (giorno, REGOLA_MOMENTUM)).fetchone()
        righe.append(f"{nome}: {r[0]} segnali ({r[1]} avvisati)")
    concluse = db.execute("""SELECT simbolo, prova, uscita/entrata-1 AS lordo FROM segnali
        WHERE giorno=? AND entrata>0 AND uscita>0 ORDER BY segnale""", (giorno,)).fetchall()
    if cieca:
        righe.append(f"Prove concluse oggi: {len(concluse)}")
    elif concluse:
        righe.append("Prove concluse: " + " · ".join(f'{c["simbolo"]} {c["lordo"]:+.2%} ({c["prova"]})'
                                                     for c in concluse))
    else:
        righe.append("Nessuna prova conclusa oggi.")
    scartati = db.execute("SELECT COUNT(*) FROM snapshot_candidati WHERE giorno=? AND esito='scartato'",
                          (giorno,)).fetchone()[0]
    righe.append(f"Notizie su titoli seguiti scartate per prezzo o volume: {scartati}")
    portafogli = Portafogli(db)
    oggi = portafogli.operazioni("avvisi", giorno, giorno)
    if oggi and cieca:
        righe.append("Portafogli virtuali oggi (segnali avvisati): " + portafogli.conteggi(oggi))
    elif oggi:
        righe.append("Portafogli virtuali oggi (segnali avvisati):")
        righe += ["  " + x for x in portafogli.righe_totali(oggi)]
    conto = Conto(db)
    if cieca:
        righe.append("Conto unico: " + conto.conteggi())
    else:
        righe.append("Conto unico (1000 € iniziali, si reinveste) · primi arrivati:")
        righe += ["  " + x for x in conto.righe(metodo="primi")]
        righe.append("Conto unico · selettivo:")
        righe += ["  " + x for x in conto.righe(metodo="selettivo")]
        righe.append("Conti di prova (stop largo, più giorni, metà conto, interessi, ETF):")
        righe += ["  " + x for x in conto.righe(gruppo="prove")]
    aperta = db.execute("SELECT simbolo,acquisto,valuta FROM segnali WHERE manuale IN ('aperta','avviso uscita')").fetchone()
    if aperta:
        righe.append(f'Posizione registrata ancora aperta: {aperta["simbolo"]} a {aperta["acquisto"]:.4f} {aperta["valuta"]}')
    if cieca:
        righe.append(NOTA_CIECA)
    return "\n".join(righe)


class Sorveglianza:
    def __init__(self, db, avvio):
        self.db = db
        self.avvio = avvio
        self.versione_vista = None
        self.fonti_in_errore = 0
        self.allarmi = set()
        self.scansioni = {}
        prepara(db)

    def gia_inviato(self, tipo, chiave):
        return bool(self.db.execute("SELECT 1 FROM servizio_invii WHERE tipo=? AND chiave=?", (tipo, chiave)).fetchone())

    def segna(self, tipo, chiave, ora):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO servizio_invii VALUES(?,?,?)", (tipo, chiave, ora))

    def controlla(self, m, ora):
        """Messaggi da inviare ora, in base allo stato del motore m."""
        messaggi = []
        adesso = datetime.fromtimestamp(ora)
        giorno = adesso.date().isoformat()
        if m.versione != self.versione_vista:
            self.versione_vista = m.versione
            if m.ultima_scansione:
                self.scansioni[giorno] = self.scansioni.get(giorno, 0)+1
                quota = quota_errori(m.errori_fonti, m.letture)
                self.fonti_in_errore = self.fonti_in_errore+1 if quota >= QUOTA_FONTI else 0
        riferimento = m.ultima_scansione or self.avvio
        ferme = ora-riferimento >= MINUTI_SENZA_SCANSIONE*60
        messaggi += self._allarme("scansioni", ferme,
            f"⚠️ Nessuna scansione riuscita da {int((ora-riferimento)//60)} minuti. Ultimo stato: {m.ultimo_stato}",
            "✅ Le scansioni sono ripartite.")
        fonti = self.fonti_in_errore >= SCANSIONI_FONTI
        elenco = ", ".join(sorted(m.errori_fonti)[:10])
        messaggi += self._allarme("fonti", fonti,
            f"⚠️ Da {self.fonti_in_errore} scansioni almeno metà delle fonti è in errore: {elenco}",
            "✅ Le fonti rispondono di nuovo.")
        if adesso.weekday() < 5 and adesso.time() >= SERALE and not self.gia_inviato("serale", giorno):
            self.segna("serale", giorno, ora)
            messaggi.append(riepilogo_giorno(self.db, giorno, self.scansioni.get(giorno, 0)))
        settimana = f"{adesso.isocalendar().year}-W{adesso.isocalendar().week:02d}"
        giorno_sett, ora_sett = SETTIMANALE
        if adesso.weekday() == giorno_sett and adesso.time() >= ora_sett and not self.gia_inviato("settimanale", settimana):
            self.segna("settimanale", settimana, ora)
            cieca = modalita_cieca(self.db)
            messaggi.append("Report settimanale\n\n" + (report_cieco(self.db) if cieca else report(self.db)))
        messaggi += self._flussi(m, ora)
        giorno_backup, ora_backup = BACKUP
        if adesso.weekday() == giorno_backup and adesso.time() >= ora_backup and not self.gia_inviato("backup", settimana):
            self.segna("backup", settimana, ora)
            messaggi.append(self.backup(giorno))
        mese = f"{adesso.year:04d}-{adesso.month:02d}"
        if adesso.day == 1 and adesso.time() >= MENSILE and not self.gia_inviato("mensile", mese):
            self.segna("mensile", mese, ora)
            anno, precedente = (adesso.year, adesso.month-1) if adesso.month > 1 else (adesso.year-1, 12)
            cieca = modalita_cieca(self.db)
            messaggi.append(Portafogli(self.db).report_mensile(anno, precedente, cieca=cieca))
            messaggi.append(Conto(self.db).report_mensile(anno, precedente, cieca=cieca))
        return messaggi

    def _flussi(self, m, ora):
        """Allarmi sui flussi in diretta: prezzi Yahoo a mercato USA aperto, notizie Alpaca se configurate."""
        stati = getattr(m, "stati_live", {}) or {}
        dal = getattr(m, "stati_dal", {}) or {}
        messaggi = []
        if "Prezzi" in stati:
            fermo = (stati["Prezzi"] != "stream Yahoo connesso" and mercato_usa_aperto(getattr(m, "prezzi", {}), ora)
                     and ora-dal.get("Prezzi", self.avvio) >= MINUTI_FLUSSO*60)
            messaggi += self._allarme("flusso prezzi", fermo,
                f"⚠️ Flusso prezzi in diretta non attivo da almeno {MINUTI_FLUSSO} minuti a mercato aperto: {stati['Prezzi']}",
                "✅ Flusso prezzi in diretta di nuovo attivo.")
        if getattr(m, "key", "") and getattr(m, "secret", "") and "Notizie" in stati:
            fermo = stati["Notizie"] != "diretta Alpaca" and ora-dal.get("Notizie", self.avvio) >= MINUTI_FLUSSO*60
            messaggi += self._allarme("flusso notizie", fermo,
                f"⚠️ Notizie Alpaca non in diretta da almeno {MINUTI_FLUSSO} minuti: {stati['Notizie']}",
                "✅ Notizie Alpaca di nuovo in diretta.")
        return messaggi

    def backup(self, giorno):
        try:
            dati = backup_compresso(self.db)
        except Exception as e:
            return f"⚠️ Backup settimanale non riuscito: {e}"
        if len(dati) > LIMITE_BACKUP:
            return f"⚠️ Backup settimanale troppo grande per Telegram ({len(dati)/1e6:.0f} MB): scaricalo con scp."
        return dict(testo=f"Backup settimanale del database ({len(dati)/1e6:.1f} MB compressi). Conservalo: "
                          "per ripristinarlo decomprimilo e sostituisci tradebot-dati/mercati.sqlite3 a servizio fermo.",
                    documento=(f"mercati-{giorno}.sqlite3.gz", dati))

    def _allarme(self, nome, attivo, testo, rientro):
        if attivo and nome not in self.allarmi:
            self.allarmi.add(nome)
            return [testo]
        if not attivo and nome in self.allarmi:
            self.allarmi.discard(nome)
            return [rientro]
        return []
