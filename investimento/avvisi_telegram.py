"""Collegamento privato a Telegram e coda persistente degli avvisi del monitor."""
import ctypes
import json
import os
import re
import secrets
import time
from ctypes import wintypes
from datetime import datetime
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from mercati import positivo
from momentum import REGOLA_MOMENTUM
import trend
from grafico_mercato import grafico_con_scenario
from verifica_scenari import prepara_verifiche, registra_scenario, testo_verifica
from dataclasses import dataclass


class ErroreTelegram(Exception):
    def __init__(self, testo, attesa=0):
        super().__init__(testo)
        self.attesa = attesa


def api(token, metodo, **campi):
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        raise ErroreTelegram("Formato del token non valido")
    if metodo in ("sendPhoto","sendDocument"):
        campo,tipo_file=("photo","image/png") if metodo=="sendPhoto" else ("document","application/octet-stream")
        foto=campi.pop(campo)
        nome_file=campi.pop("filename","grafico.png" if metodo=="sendPhoto" else "file.bin")
        confine=secrets.token_hex(24)
        parti=[]
        for nome,valore in campi.items():
            dato=valore if isinstance(valore,str) else json.dumps(valore)
            parti.append(f'--{confine}\r\nContent-Disposition: form-data; name="{nome}"\r\n\r\n{dato}\r\n'.encode())
        parti.extend([f'--{confine}\r\nContent-Disposition: form-data; name="{campo}"; filename="{nome_file}"\r\nContent-Type: {tipo_file}\r\n\r\n'.encode(),
                      foto,f'\r\n--{confine}--\r\n'.encode()])
        corpo=b"".join(parti)
        mime="multipart/form-data; boundary="+confine
    else:
        corpo=json.dumps(campi).encode()
        mime="application/json"
    req = Request(f"https://api.telegram.org/bot{token}/{metodo}",data=corpo,headers={"Content-Type":mime})
    try:
        with urlopen(req, timeout=60 if metodo=="sendDocument" else 10) as risposta:
            doc = json.load(risposta)
    except HTTPError as e:
        if e.code == 429:
            try:
                dopo = int(json.loads(e.read())["parameters"]["retry_after"])
            except (ValueError, KeyError, TypeError):
                dopo = 30
            raise ErroreTelegram("Limite temporaneo di Telegram", max(1, dopo)) from None
        testo = {401:"Token rifiutato", 403:"Il bot non può scrivere nella chat",
                 409:"Bot già utilizzato da un altro servizio"}.get(e.code, f"Telegram HTTP {e.code}")
        raise ErroreTelegram(testo) from None
    except (OSError, URLError, ValueError):
        raise ErroreTelegram("Risposta di Telegram non verificabile. Controlla rete e chat.") from None
    if doc.get("ok") is not True:
        raise ErroreTelegram("Telegram non ha confermato la richiesta")
    return doc["result"]


WINDOWS = os.name == "nt"


def token_telegram(protetto):
    """Token del bot: dalla variabile TELEGRAM_TOKEN (server) o dalla protezione Windows (PC)."""
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    if token:
        return token
    return proteggi(protetto, decripta=True).decode()


def proteggi(dati, decripta=False):
    """DPAPI con chiave dell'utente Windows corrente. Fuori da Windows le chiavi arrivano dalle
    variabili d'ambiente e non vengono salvate nel database."""
    if not WINDOWS:
        raise ErroreTelegram("Protezione Windows assente: usa le variabili d'ambiente")
    class Blob(ctypes.Structure):
        _fields_ = [("size",wintypes.DWORD),("data",ctypes.c_void_p)]

    buf = ctypes.create_string_buffer(dati)
    ingresso = Blob(len(dati), ctypes.cast(buf, ctypes.c_void_p))
    uscita = Blob()
    crypt = ctypes.windll.crypt32
    funzione = crypt.CryptUnprotectData if decripta else crypt.CryptProtectData
    if not funzione(ctypes.byref(ingresso), None, None, None, None, 1, ctypes.byref(uscita)):
        raise ErroreTelegram("Protezione delle credenziali Windows indisponibile")
    try:
        return ctypes.string_at(uscita.data, uscita.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(uscita.data))


def privato(update, codice):
    msg = update.get("message", {})
    chat = msg.get("chat", {})
    if (chat.get("type") == "private" and chat.get("id") == msg.get("from", {}).get("id")
            and msg.get("text", "").strip() == "/start " + codice):
        return chat["id"]


def associa(token, coda, annulla):
    try:
        nome = api(token, "getMe")["username"]
        codice = secrets.token_urlsafe(12)
        coda.put(("link", (nome, codice)))
        offset = 0
        fine = time.monotonic() + 300
        while time.monotonic() < fine and not annulla.is_set():
            try:
                aggiornamenti = api(token, "getUpdates", offset=offset, timeout=4, allowed_updates=["message"])
            except ErroreTelegram as e:
                if e.attesa and not annulla.wait(min(e.attesa, max(0, fine-time.monotonic()))):
                    continue
                raise
            for u in aggiornamenti:
                offset = u["update_id"] + 1
                chat = privato(u, codice)
                if chat and not annulla.is_set():
                    api(token, "sendMessage", chat_id=chat, text="Collegamento verificato. Questa chat riceverà gli avvisi del monitor mercati.")
                    coda.put(("collegato", (nome, chat, proteggi(token.encode()) if WINDOWS else b"")))
                    return
        if not annulla.is_set():
            coda.put(("errore", "Codice scaduto. Avvia un nuovo collegamento."))
    except ErroreTelegram as e:
        coda.put(("errore", str(e)))
    except Exception:
        coda.put(("errore", "Collegamento non riuscito"))


def prepara(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        prepara_verifiche(db)
        db.execute("""CREATE TABLE IF NOT EXISTS telegram_chat (
            id INTEGER PRIMARY KEY CHECK(id=1), nome TEXT, chat INTEGER, token BLOB)""")
        colonne = {c[1] for c in db.execute("PRAGMA table_info(telegram_coda)")}
        if "giorno" in colonne:
            db.execute("ALTER TABLE telegram_coda RENAME TO telegram_coda_precedente")
            db.execute("DROP TRIGGER IF EXISTS telegram_ingresso")
            db.execute("DROP TRIGGER IF EXISTS telegram_uscita")
        db.execute("""CREATE TABLE IF NOT EXISTS telegram_coda (
            segnale_id INTEGER, tipo TEXT, creato REAL, scade REAL, stato TEXT DEFAULT 'attesa',
            prossimo REAL DEFAULT 0, info TEXT DEFAULT '', PRIMARY KEY(segnale_id,tipo))""")
        if "giorno" in colonne:
            db.execute("""INSERT INTO telegram_coda SELECT s.id,c.tipo,c.creato,c.scade,c.stato,c.prossimo,c.info
                FROM telegram_coda_precedente c JOIN segnali s USING(giorno)""")
            db.execute("DROP TABLE telegram_coda_precedente")
        if "messaggio" not in {c[1] for c in db.execute("PRAGMA table_info(telegram_coda)")}:
            db.execute("ALTER TABLE telegram_coda ADD COLUMN messaggio TEXT")
        if "evento_grafico" not in colonne:
            db.execute("ALTER TABLE telegram_coda ADD COLUMN evento_grafico TEXT")
        db.execute("""CREATE TABLE IF NOT EXISTS riscontri_avviso(
            segnale_id INTEGER, tipo TEXT, accettato REAL, fonte TEXT, ora_prezzo REAL,
            denaro REAL, lettera REAL, ultimo REAL, bid_uscita REAL, ora_uscita REAL,
            ultima_lettura REAL, esito TEXT, PRIMARY KEY(segnale_id,tipo))""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS telegram_ingresso AFTER INSERT ON segnali
        WHEN NEW.avvisato=1 AND EXISTS (SELECT 1 FROM telegram_chat) BEGIN
            INSERT OR IGNORE INTO telegram_coda(segnale_id,tipo,creato,scade) VALUES
                (NEW.id,'ingresso',NEW.segnale,MIN(NEW.segnale+180,NEW.fine-300));
        END""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS telegram_uscita AFTER UPDATE OF manuale ON segnali
        WHEN NEW.manuale='avviso uscita' AND OLD.manuale='aperta'
             AND EXISTS (SELECT 1 FROM telegram_chat) BEGIN
            INSERT OR IGNORE INTO telegram_coda(segnale_id,tipo,creato,scade) VALUES
                (NEW.id,'uscita',strftime('%s','now'),strftime('%s','now')+180);
        END""")


def orario(t):
    return datetime.fromtimestamp(t).strftime("%d/%m %H:%M:%S")


@dataclass(frozen=True)
class Riscontro:
    fonte: str
    ora: float
    denaro: float | None = None
    lettera: float | None = None
    ultimo: float | None = None

    def valido(self, quando):
        soglia = 90 if self.fonte=="Yahoo · chiusura minuto" else 15
        return (0<=quando-self.ora<=soglia and (positivo(self.ultimo) or
                (positivo(self.lettera) and positivo(self.denaro) and self.denaro<=self.lettera)))


def prezzo_avviso(r, q):
    if not q:
        return "Prezzo recente indisponibile. Controlla la quotazione su Trading 212."
    uscita = r["tipo"]=="uscita"
    prezzo = q.denaro if uscita else q.lettera
    lato = "denaro" if uscita else "lettera"
    if prezzo is None:
        prezzo,lato = q.ultimo,"ultimo prezzo indicativo"
    msg = (f'{q.fonte} · {lato} {prezzo:.4f} {r["valuta"]} alle {orario(q.ora)} '
           f'({prezzo/r["prezzo"]-1:+.2%} dal segnale).')
    if q.lettera:
        msg+=f' Spread {(q.lettera/q.denaro-1):.2%}.'
    else:
        msg+=" Denaro e lettera indisponibili."
    return msg


def origine(r):
    fonte = r["fonte"] or "feed sconosciuto"
    editore = r["editore"] or fonte
    righe = [f'Fonte {editore[:100]}' + (f' · via {fonte[:100]}' if editore!=fonte else ""),
             f'Titolo nel feed {orario(r["pubblicata"])} · {r["link"][:900]}']
    if r["originale"]:
        data = orario(r["ora_originale"]) if r["ora_originale"] else "ora di pubblicazione sconosciuta"
        righe.append(f'Documento ufficiale · {data}' +
                     (f' · {r["originale"][:900]}' if r["originale"]!=r["link"] else " · link sopra"))
    else:
        righe.append("Documento originale non identificato.")
    return "\n".join(righe)


def testo(r,q=None):
    if r["messaggio"]:
        return r["messaggio"]
    if r["tipo"] == "uscita":
        return (f'Uscita da valutare · {r["simbolo"]}\n{r["motivo"]}\n'
                f'Acquisto registrato {r["acquisto"]:.4f} {r["valuta"]}.\n'
                f'Avviso delle {orario(r["creato"])}. {prezzo_avviso(r,q)}')
    lettura = trend.testo(trend.decodifica(trend.colonna(r)))
    if trend.colonna(r, "regola") == REGOLA_MOMENTUM:
        return (f'Ingresso da valutare · {r["simbolo"]} · {REGOLA_MOMENTUM}\n{r["titolo"][:600]}\n'
                f'Rottura {orario(r["pubblicata"])} · segnale {orario(r["segnale"])}\n'
                f'Prezzo indicativo {r["prezzo"]:.4f} {r["valuta"]} · rialzo {r["variazione"]:+.2%}\n'
                + (lettura[:700]+'\n' if lettura else '') +
                f'Valido fino alle {orario(r["scade"])} (ora del PC).\n{prezzo_avviso(r,q)}\n'
                'Nessun titolo recente riconosciuto sulla società: controlla le notizie prima di decidere.')
    regola = trend.colonna(r, "regola")
    etichetta = f' · {regola}' if regola and regola not in ("Eventi annunciati", "Iniziale") else ""
    dettaglio = trend.colonna(r, "punteggio_dettaglio")
    if dettaglio:
        lettura = (lettura + "\n" if lettura else "") + dettaglio[:400]
    return (f'Ingresso da valutare · {r["simbolo"]}{etichetta}\n{r["titolo"][:600]}\n'
            f'Pubblicazione {orario(r["pubblicata"])} · segnale {orario(r["segnale"])}\n'
            f'Prezzo indicativo {r["prezzo"]:.4f} {r["valuta"]} · movimento {r["variazione"]:+.2%} '
            f'· volume {r["volume"]:.1f}×\n' + (lettura[:700]+'\n' if lettura else '') + f'Valido fino alle {orario(r["scade"])} (ora del PC). '
            f'\n{prezzo_avviso(r,q)}\n{origine(r)}')


def consegna(db, osserva=None, prezzi_grafico=None):
    """Un solo tentativo per evento, salvo rifiuto esplicito per limite di frequenza."""
    adesso = time.time()
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""UPDATE telegram_coda SET stato='non confermato',info='Verifica la chat dopo l’interruzione'
                      WHERE stato='in invio' AND prossimo<=?""", (adesso,))
        db.execute("""UPDATE telegram_coda SET stato='scaduto',info=''
                      WHERE stato='attesa' AND scade<=?""", (adesso,))
        r = db.execute("""SELECT c.*,s.*,t.chat,t.token FROM telegram_coda c
            JOIN segnali s ON s.id=c.segnale_id CROSS JOIN telegram_chat t
            WHERE c.stato='attesa' AND c.prossimo<=?
            ORDER BY CASE WHEN c.tipo IN ('ingresso','uscita') THEN 0
                          WHEN c.tipo LIKE 'Verifica %' THEN 1 WHEN c.tipo LIKE 'Grafico %' THEN 3 ELSE 2 END,
                     c.creato,c.rowid LIMIT 1""",(adesso,)).fetchone()
        if not r:
            return
        chiave = (r["segnale_id"], r["tipo"])
        foto = r["tipo"].startswith("Grafico ")
        verifica = r["tipo"].startswith("Verifica ")
        if verifica:
            evento=json.loads(r["evento_grafico"])
            valido = r["chat"]==evento["chat"]
        elif foto:
            evento=json.loads(r["evento_grafico"])
            stati=("da valutare","aperta") if r["tipo"]=="Grafico ingresso" else ("aperta",)
            valido = r["manuale"] in stati and r["chat"]==evento["chat"]
        elif r["tipo"].startswith("AI ingresso"):
            valido = r["manuale"] in ("da valutare","aperta")
            base = db.execute("SELECT stato FROM telegram_coda WHERE segnale_id=? AND tipo='ingresso'",
                              (r["segnale_id"],)).fetchone()
            if valido and base and base[0] in ("attesa","in invio"):
                db.execute("UPDATE telegram_coda SET prossimo=? WHERE segnale_id=? AND tipo=?",
                           (adesso+2,*chiave))
                return
            valido = valido and base and base[0]=="consegnato a Telegram"
        elif r["tipo"].startswith("AI notizia"):
            valido = r["manuale"] == "aperta"
        elif r["tipo"].startswith("Portafoglio "):
            valido = True
        else:
            valido = r["manuale"] == ("da valutare" if r["tipo"] == "ingresso" else "avviso uscita")
        db.execute("UPDATE telegram_coda SET stato=?,prossimo=?,info='' WHERE segnale_id=? AND tipo=?",
                   ("in invio" if valido else "superato", adesso+60, *chiave))
    if not valido:
        return
    accettato = None
    previsione = None
    q = None
    def osservazione(quando, consulta):
        if osserva and r["tipo"] in ("ingresso","uscita"):
            try:
                valore = osserva(r,quando,consulta)
                if valore and valore.valido(time.time() if consulta else quando):
                    return valore
            except Exception:
                pass
        return None
    try:
        token = token_telegram(r["token"])
        prima = osservazione(time.time(),True)
        scade=r["scade"]
        if foto:
            mercato=prezzi_grafico(r["simbolo"]) if prezzi_grafico else None
            png,didascalia,previsione=grafico_con_scenario(mercato,r["simbolo"],r["valuta"],r["fine"],time.time(),
                                                          evento["pubblicata"],evento["titolo"],
                                                          etichetta=evento.get("etichetta","Notizia"))
            if png:
                scade=min(scade,mercato.barre[-1][0]+150)
        if verifica or foto:
            risposta={"reply_parameters":{"message_id":evento["messaggio"],"allow_sending_without_reply":True}} if evento["messaggio"] else {}
        invio = time.time()
        if scade is not None and invio>=scade:
            stato,info,dopo = "scaduto","",0
        else:
            prima = prima if prima and prima.valido(invio) else None
            if verifica:
                ricevuta=api(token,"sendMessage",chat_id=r["chat"],text=testo_verifica(db,r,evento["grafico"]),**risposta)
            elif foto and png:
                ricevuta=api(token,"sendPhoto",chat_id=r["chat"],photo=png,caption=didascalia,**risposta)
            elif foto:
                ricevuta=api(token,"sendMessage",chat_id=r["chat"],text=didascalia,**risposta)
            else:
                messaggio=testo(r,prima)
                if r["tipo"]=="ingresso" and not r["messaggio"]:
                    try:
                        from classifica import giudizio
                        extra=giudizio(db,r["titolo"] or "")
                    except Exception:
                        extra=""  # il giudizio di Groq e' facoltativo: non deve fermare l'avviso
                    messaggio+=("\n"+extra) if extra else ""
                ricevuta=api(token,"sendMessage",chat_id=r["chat"],text=messaggio[:4000],link_preview_options={"is_disabled":True})
            accettato = ricevuta.get("date") if isinstance(ricevuta,dict) else None
            if not isinstance(accettato,(int,float)):
                accettato=time.time()
            # La data Telegram ha precisione di un secondo. La quotazione pre-invio era
            # già disponibile; per gli aggiornamenti successivi usiamo il limite inferiore.
            istante = min(time.time(),accettato)
            q = prima if prima and prima.valido(max(invio,istante)) else None
            aggiornato = osservazione(istante,False)
            if aggiornato and (q is None or ((aggiornato.lettera or not q.lettera) and aggiornato.ora>=q.ora)):
                q = aggiornato
            stato, info, dopo = "consegnato a Telegram", "", 0
    except ErroreTelegram as e:
        stato, info, dopo = ("attesa" if e.attesa else "non confermato"), str(e), e.attesa
    except Exception:
        stato, info, dopo = "non confermato", "Invio non verificabile", 0
    with db:
        if accettato is not None and previsione is not None:
            registra_scenario(db,r,previsione,ricevuta.get("message_id"),accettato)
        if accettato is not None and prezzi_grafico and (r["tipo"]=="ingresso" or r["tipo"].startswith("AI notizia ")):
            evento = (json.loads(r["evento_grafico"]) if r["evento_grafico"] else
                      {"pubblicata":r["pubblicata"],"titolo":r["titolo"]} if r["tipo"]=="ingresso" else None)
            if evento:
                if r["tipo"]=="ingresso" and trend.colonna(r,"regola")==REGOLA_MOMENTUM:
                    evento["etichetta"]="Rottura"
                evento.update(chat=r["chat"],messaggio=ricevuta.get("message_id") if isinstance(ricevuta,dict) else None)
                db.execute("""INSERT OR IGNORE INTO telegram_coda(segnale_id,tipo,creato,scade,evento_grafico)
                    VALUES(?,?,?,?,?)""",(r["segnale_id"],"Grafico "+r["tipo"],accettato,r["scade"],json.dumps(evento)))
        if accettato is not None and r["tipo"] in ("ingresso","uscita"):
            db.execute("""INSERT OR REPLACE INTO riscontri_avviso
                (segnale_id,tipo,accettato,fonte,ora_prezzo,denaro,lettera,ultimo) VALUES(?,?,?,?,?,?,?,?)""",
                       (*chiave,accettato,q.fonte if q else None,q.ora if q else None,
                        q.denaro if q else None,q.lettera if q else None,q.ultimo if q else None))
        db.execute("""UPDATE telegram_coda SET stato=?,info=?,prossimo=? WHERE segnale_id=? AND tipo=?""",
                   (stato,info,time.time()+dopo,*chiave))
