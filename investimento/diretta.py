"""Flussi pubblici di prezzi e notizie Alpaca opzionali. Nessun accesso agli ordini."""
import base64
import json
import queue
import threading
import time
from dataclasses import dataclass
from datetime import datetime

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from google.protobuf.message import DecodeError
from websockets.sync.client import connect

from mercati import Notizia, positivo, provenienza, ticker_citati


def formato_yahoo():
    file = descriptor_pb2.FileDescriptorProto(name="prezzi.proto", syntax="proto2")
    msg = file.message_type.add(name="Prezzo")
    campo = descriptor_pb2.FieldDescriptorProto
    for nome, numero, tipo in (("simbolo",1,campo.TYPE_STRING), ("prezzo",2,campo.TYPE_FLOAT),
            ("tempo",3,campo.TYPE_SINT64), ("valuta",4,campo.TYPE_STRING),
            ("variazione",8,campo.TYPE_FLOAT)):
        msg.field.add(name=nome, number=numero, type=tipo, label=campo.LABEL_OPTIONAL)
    descr = descriptor_pool.DescriptorPool().Add(file)
    return message_factory.GetMessageClass(descr.message_types_by_name["Prezzo"])


FormatoYahoo = formato_yahoo()


@dataclass(frozen=True)
class Tick:
    simbolo: str
    prezzo: float
    tempo: float
    valuta: str
    variazione: float | None

    def recente(self, adesso):
        return 0 <= adesso-self.tempo <= 15


def prezzo_yahoo(doc):
    if doc.get("type") == "pricing":
        p = FormatoYahoo.FromString(base64.b64decode(doc["message"], validate=True))
        if p.simbolo and positivo(p.prezzo) and positivo(p.tempo):
            return Tick(p.simbolo,p.prezzo,p.tempo/1000,p.valuta,
                        p.variazione if p.HasField("variazione") else None)


class CredenzialiRifiutate(Exception):
    pass


class Diretta:
    def __init__(self, simboli, key="", secret=""):
        self.simboli = frozenset(simboli)
        self.ferma = threading.Event()
        self.eventi = queue.Queue(maxsize=4096)
        self.key, self.secret = key,secret
        self.avvia("Prezzi",self.prezzi)
        if key and secret:
            self.avvia("Notizie",self.notizie)

    def pubblica(self, tipo, dato):
        while not self.ferma.is_set():
            try:
                self.eventi.put((tipo,dato), timeout=0.25)
                return
            except queue.Full:
                continue

    def avvia(self, nome, leggi):
        def ricevi():
            pausa = 2
            while not self.ferma.is_set():
                self.pubblica(nome,"connessione…")
                inizio = time.monotonic()
                try:
                    leggi()
                except CredenzialiRifiutate:
                    self.pubblica(nome,"credenziali o accesso al feed rifiutati")
                    return
                except Exception as e:
                    self.pubblica(nome, f"disconnesso ({type(e).__name__}) · nuovo tentativo")
                if time.monotonic()-inizio > 60:
                    pausa = 2
                if self.ferma.wait(pausa):
                    return
                pausa = min(60,pausa*2)
        threading.Thread(target=ricevi,daemon=True).start()

    def prezzi(self):
        with connect("wss://streamer.finance.yahoo.com/?version=2",open_timeout=8,close_timeout=2) as ws:
            iscritti = frozenset()
            rinnovo = 0
            self.pubblica("Prezzi","connesso · in attesa di prezzi")
            while not self.ferma.is_set():
                richiesti = self.simboli
                if iscritti-richiesti:
                    ws.send(json.dumps({"unsubscribe":sorted(iscritti-richiesti)}))
                if richiesti != iscritti or time.monotonic() >= rinnovo:
                    ws.send(json.dumps({"subscribe":sorted(richiesti)}))
                    iscritti = richiesti
                    rinnovo = time.monotonic()+15
                try:
                    doc = json.loads(ws.recv(timeout=1))
                    tick = prezzo_yahoo(doc)
                    if tick and tick.simbolo in richiesti:
                        self.pubblica("tick",tick)
                except (TimeoutError,KeyError,ValueError,DecodeError):
                    continue

    def notizie(self):
        with connect("wss://stream.data.alpaca.markets/v1beta1/news",open_timeout=8,close_timeout=2) as ws:
            ws.send(json.dumps({"action":"auth","key":self.key,"secret":self.secret}))
            scadenza = time.monotonic()+15
            iscritto = False
            while not self.ferma.is_set():
                if not iscritto and time.monotonic()>scadenza:
                    raise ConnectionError("Conferma di sottoscrizione scaduta")
                try:
                    eventi = json.loads(ws.recv(timeout=1))
                except TimeoutError:
                    continue
                for e in eventi:
                    if e.get("T")=="error":
                        if e.get("code") in (401,402,409):
                            raise CredenzialiRifiutate()
                        raise ConnectionError("Flusso non disponibile")
                    if e.get("T")=="success" and e.get("msg")=="authenticated":
                        ws.send(json.dumps({"action":"subscribe","news":["*"]}))
                    if e.get("T")=="subscription" and "*" in e.get("news",[]):
                        iscritto = True
                        self.pubblica("Notizie","diretta Alpaca")
                    if e.get("T")=="n" and e.get("headline") and (e.get("url") or "").startswith(("https://","http://")):
                        try:
                            ts = datetime.fromisoformat(e["created_at"]).timestamp()
                        except (KeyError,ValueError,TypeError):
                            continue
                        nome = e.get("source") or "Alpaca"
                        simboli = tuple(x.upper() for x in e.get("symbols") or [] if isinstance(x, str))
                        self.pubblica("articolo",provenienza(Notizia(e["headline"],e["url"],ts,nome,nome,
                                                                     ticker=simboli+ticker_citati(e["headline"])),
                                                            e.get("content") or e.get("summary") or ""))
