"""Fonti di sola lettura e regole del monitor internazionale."""
import csv
import json
import math
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, replace
from html.parser import HTMLParser
from functools import lru_cache
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen
from datetime import datetime

from trend import Giornaliero


FONTI = {
    "Federal Reserve": "https://www.federalreserve.gov/feeds/press_all.xml",
    "BBC Business": "https://feeds.bbci.co.uk/news/business/rss.xml",
    "MarketWatch": "https://feeds.content.dowjones.io/public/rss/mw_topstories",
    "NVIDIA Newsroom": "https://nvidianews.nvidia.com/cats/press_release.xml",
    "Apple Newsroom": "https://www.apple.com/newsroom/rss-feed.rss",
    "PR Newswire": "https://www.prnewswire.com/rss/news-releases-list.rss",
}


def scarica(url):
    richiesta = Request(url, headers={"User-Agent": "MarketMonitor/1.0 (personal desktop reader)"})
    with urlopen(richiesta, timeout=8) as risposta:
        dati = risposta.read(3_000_001)
        if len(dati) > 3_000_000:
            raise ValueError("Risposta troppo grande")
        return dati


@dataclass(frozen=True)
class Strumento:
    simbolo: str
    nome: str
    tipo: str
    alias: str


def strumenti(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = [Strumento(**r) for r in csv.DictReader(f)]
    if not rows or len({r.simbolo for r in rows}) != len(rows):
        raise ValueError("Controllare strumenti.csv: elenco vuoto o simboli duplicati")
    return rows


CLASSIFICHE = ("small_cap_gainers", "day_gainers", "day_losers", "most_actives")


def universo(base, posizioni):
    elenco = {s.simbolo: s for s in base}
    for simbolo in posizioni:
        elenco.setdefault(simbolo, Strumento(simbolo, simbolo, "azione", ""))
    errori, letture = {}, {}
    for lista in CLASSIFICHE:
        try:
            url = "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved?"
            doc = json.loads(scarica(url + urlencode(dict(count=5, scrIds=lista))))
            for q in doc["finance"]["result"][0]["quotes"]:
                nome = q.get("longName") or q.get("shortName")
                if q.get("quoteType") != "EQUITY" or not nome:
                    continue
                breve = re.split(r",|\s+(?:Inc\.?|Corporation|plc|Ltd\.?|Holdings)\b", nome, flags=re.I)[0].strip()
                alias = breve if len(breve) >= 4 else nome
                elenco.setdefault(q["symbol"], Strumento(q["symbol"], nome, "azione", alias))
            letture[lista] = time.time()
        except Exception as e:
            errori[lista] = str(e)[:160]
    return list(elenco.values()), errori, letture


def quotazioni_iex(simboli, key, secret):
    url = "https://data.alpaca.markets/v2/stocks/quotes/latest?" + urlencode(dict(symbols=",".join(simboli),feed="iex"))
    req = Request(url, headers={"APCA-API-KEY-ID":key,"APCA-API-SECRET-KEY":secret})
    with urlopen(req, timeout=5) as res:
        quotes = json.load(res)["quotes"]
    return {s:(datetime.fromisoformat(q["t"]).timestamp(),q["bp"],q["ap"]) for s,q in quotes.items()
            if positivo(q.get("bp")) and positivo(q.get("ap")) and q["bp"]<=q["ap"]}


def denaro_iex(simbolo, key, secret):
    return quotazioni_iex([simbolo],key,secret)[simbolo][:2]


@dataclass(frozen=True)
class Notizia:
    titolo: str
    url: str
    quando: float
    fonte: str
    editore: str = ""
    originale: str = ""
    ora_originale: float | None = None
    ticker: tuple = ()  # simboli citati: «(NASDAQ: XYZ)», «$XYZ» o dichiarati dal feed
    # Testo del feed ripulito dall'HTML (classificazione v2). Escluso dai confronti: due riprese della stessa
    # notizia restano uguali come prima anche con testi diversi.
    corpo: str = field(default="", compare=False, repr=False)


# «(NASDAQ: NVDA)», «NYSE: F», «(BIT: ENI)» e cashtag «$NVDA».
TICKER_BORSA = re.compile(
    r"\(?\b(?:NASDAQ|Nasdaq|NYSE(?:\s+American|\s+Arca)?|NYSE\s+MKT|AMEX|OTC(?:QX|QB|\s+Pink)?|TSXV?|CSE|LSE|"
    r"BIT|ETR|XETRA|EPA|AMS|SIX|TYO|HKEX|ASX|TWSE)\s*:\s*([A-Z][A-Z0-9]{0,5}(?:\.[A-Z])?)\b\)?")
CASHTAG = re.compile(r"(?<![\w$])\$([A-Z]{1,5})(?![\w])")


def ticker_citati(*testi):
    """Ticker citati nei testi, in maiuscolo e senza duplicati, nell'ordine in cui compaiono."""
    visti = []
    for testo in testi:
        for t in [*TICKER_BORSA.findall(testo or ""), *CASHTAG.findall(testo or "")]:
            if t not in visti:
                visti.append(t)
    return tuple(visti)


def radice_ticker(simbolo):
    """Ticker di borsa senza suffisso Yahoo (ENI.MI -> ENI). None per indici, cambi e cripto."""
    if any(c in simbolo for c in "^=-"):
        return None
    return simbolo.split(".")[0].upper()


PERCORSI_UFFICIALI = {
    "www.sec.gov": ("/archives/edgar/data/", "/newsroom/press-releases/"),
    "www.federalreserve.gov": ("/newsevents/pressreleases/",),
    "www.fda.gov": ("/news-events/press-announcements/", "/drugs/drug-approvals-and-databases/"),
    "www.apple.com": ("/newsroom/",),
    "nvidianews.nvidia.com": ("/news/", "/releases/"),
    "news.microsoft.com": ("/source/",),
    "ir.amd.com": ("/news-events/press-releases/detail/",),
    "www.eni.com": ("/en-it/media/press-release/", "/it-it/media/comunicati-stampa/"),
    "www.enel.com": ("/media/explore/search-press-releases/press/",),
    "www.airbus.com": ("/en/newsroom/press-releases/",),
    "www.asml.com": ("/en/news/press-releases/",),
    "global.toyota": ("/en/newsroom/",),
    "investors.palantir.com": ("/news-details/",),
    "investors.sofi.com": ("/news/news-details/",),
    "investors.ionq.com": ("/news/news-details/",),
}


def documento_ufficiale(link):
    try:
        u = urlsplit(link)
        path = u.path.lower().rstrip("/")
        return (u.scheme == "https" and not u.username and not u.password
                and u.port in (None,443) and any(path.startswith(p) for p in PERCORSI_UFFICIALI.get(u.hostname,())))
    except ValueError:
        return False


class LinkDocumenti(HTMLParser):
    def __init__(self):
        super().__init__()
        self.link = set()

    def handle_starttag(self, tag, attrs):
        link = dict(attrs).get("href") or ""
        if tag=="a" and documento_ufficiale(link):
            self.link.add(link)


class PaginaArticolo(LinkDocumenti):
    def __init__(self):
        super().__init__()
        self.articolo = False
        self.pubblicazione = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag=="article":
            self.articolo=True
        if self.articolo:
            super().handle_starttag(tag,attrs)
        if tag=="meta" and (a.get("property") or a.get("name") or a.get("itemprop")) in (
                "article:published_time","datePublished"):
            try:
                dt=datetime.fromisoformat(a.get("content",""))
                if dt.tzinfo is not None:
                    self.pubblicazione=dt.timestamp()
            except ValueError:
                pass

    def handle_endtag(self, tag):
        if tag=="article":
            self.articolo=False


class SenzaRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


@lru_cache(maxsize=256)
def pagina_pubblica(link, intervallo):
    # La cache scade anche per un errore temporaneo. Legge solo gli editori riconosciuti.
    try:
        u=urlsplit(link)
        if not documento_ufficiale(link) and (u.scheme!="https" or u.hostname not in (
                "finance.yahoo.com","it.finance.yahoo.com","www.marketwatch.com","www.benzinga.com",
                "www.bbc.com","www.bbc.co.uk") or u.username or u.password or u.port not in (443,None)):
            return None
        req=Request(link,headers={"User-Agent":"MarketMonitor/1.0 (personal desktop reader)"})
        with build_opener(SenzaRedirect).open(req,timeout=2) as res:
            if res.headers.get_content_type()!="text/html":
                return None
            html=res.read(750_000).decode("utf-8",errors="replace")
        pagina=PaginaArticolo()
        pagina.feed(html)
        return pagina
    except (OSError,ValueError):
        return None


def approfondisci(n):
    originale=n.originale
    intervallo=int(time.time()//600)
    if not originale:
        articolo=pagina_pubblica(n.url,intervallo)
        if articolo and len(articolo.link)==1:
            originale=next(iter(articolo.link))
    if not originale or n.ora_originale is not None:
        return n
    pagina=pagina_pubblica(originale,intervallo)
    ts=pagina.pubblicazione if pagina else None
    return replace(n,originale=originale,ora_originale=ts if ts and ts<=n.quando else None)


MASSIMO_CORPO = 4000


class TestoPagina(HTMLParser):
    """Solo il testo visibile di un frammento HTML (niente script e stili)."""
    def __init__(self):
        super().__init__()
        self.parti, self.salta = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.salta += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.salta:
            self.salta -= 1

    def handle_data(self, data):
        if not self.salta:
            self.parti.append(data)


def testo_notizia(html, massimo=MASSIMO_CORPO):
    """Testo semplice da HTML o testo del feed, spazi compattati e tagliato a `massimo` caratteri."""
    p = TestoPagina()
    p.feed(html or "")
    p.close()
    return re.sub(r"\s+", " ", " ".join(p.parti)).strip()[:massimo]


def provenienza(n, corpo="", diretta_ufficiale=False):
    if corpo and not n.corpo:
        n = replace(n, corpo=testo_notizia(corpo))
    if documento_ufficiale(n.url):
        return replace(n,originale=n.url,ora_originale=n.quando if diretta_ufficiale else None)
    parser = LinkDocumenti()
    parser.feed(corpo)
    if len(parser.link)==1:
        return replace(n,originale=next(iter(parser.link)))
    return n


def collega_originali(notizie):
    ufficiali = [n for n in notizie if n.originale and n.ora_originale is not None]
    per_url = {}
    per_titolo = {}
    for n in ufficiali:
        per_url[n.originale]=min(n.ora_originale,per_url.get(n.originale,n.ora_originale))
        per_titolo.setdefault(n.titolo.casefold(),set()).add(n.originale)
    uniche = {}
    for n in notizie:
        tit = n.titolo.casefold()
        link = n.originale
        if not link and len(per_titolo.get(tit,()))==1:
            link = next(iter(per_titolo[tit]))
        if link in per_url and per_url[link]<=n.quando:
            n = replace(n,originale=link,ora_originale=per_url[link])
        prima = uniche.get(tit)
        # Mantieni la ripresa che cita il documento, per poter confrontare entrambi gli orari.
        def priorita(item):
            return (item.ora_originale is not None, bool(item.originale),
                    item.url!=item.originale, -item.quando)
        if prima is None or priorita(n)>priorita(prima):
            uniche[tit]=n
    return sorted(uniche.values(),key=lambda n:-n.quando)


def notizie(nome, url):
    out = []
    root = ET.fromstring(scarica(url))
    ufficiale = nome in ("Federal Reserve","NVIDIA Newsroom","Apple Newsroom")
    for item in root.findall(".//{http://www.w3.org/2005/Atom}entry"):
        ns = "{http://www.w3.org/2005/Atom}"
        link = next((e.get("href","") for e in item.findall(ns+"link") if e.get("rel","alternate")=="alternate"),"")
        titolo = (item.findtext(ns+"title") or "").strip()
        pubblicata = item.findtext(ns+"published")
        try:
            data = datetime.fromisoformat(pubblicata or item.findtext(ns+"updated")).timestamp()
        except (ValueError,TypeError):
            continue
        if titolo and link.startswith(("https://","http://")):
            sommario = (item.findtext(ns+"summary") or "") + " " + (item.findtext(ns+"content") or "")
            out.append(provenienza(Notizia(titolo,link,data,nome,nome,ticker=ticker_citati(titolo,sommario),
                                           corpo=testo_notizia(sommario)),
                                   diretta_ufficiale=ufficiale and bool(pubblicata)))
    for item in root.findall(".//item"):
        try:
            titolo = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            data = parsedate_to_datetime(item.findtext("pubDate")).timestamp()
            if titolo and link.startswith(("https://", "http://")):
                editore = item.findtext("source") or urlsplit(link).hostname or nome
                corpo = (item.findtext("description") or "")+" "+(item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or "")
                out.append(provenienza(Notizia(titolo,link,data,nome,editore,ticker=ticker_citati(titolo,corpo)),
                                       corpo,ufficiale))
        except (ValueError, TypeError, OverflowError):
            continue
    if not out:
        raise ValueError("Nessuna notizia datata")
    return out


def categoria(t):
    for nome, parole in [
        ("Rischio", r"lawsuit|investigat\w*|recall|downgrade\w*|cut[s]? guidance|bankrupt\w*|fraud|profit warning|dilution|offering of shares|delisting|impairment|non-reliance|restatement"),
        ("Risultati", r"earnings|profit[s]?|revenue|guidance|quarterly results|trimestrale"),
        ("Accordi", r"contract|deal|agreement|acqui\w*|merger|partnership|contratto"),
        ("Prodotti e autorizzazioni", r"approval|launch\w*|approvazione|clearance"),
        ("Politica monetaria", r"rate[s]?|inflation|monetary|inflazione"),
    ]:
        if re.search(r"\b(?:" + parole + r")\b", t, re.I):
            return nome
    return "Altro"


# Formulazioni che descrivono un evento già comunicato nel titolo dell'articolo.
COMMENTO = re.compile(
    r"\?|\b(could|might|may|preview|previews|rumou?rs?|what to expect|"
    r"expected to|set to|in talks|potrebbe|potrebbero|indiscrezion\w*|verso un)\b", re.I)
EVENTI = (
    ("Risultati", r"\b(?:reports?|reported|posts?|posted|announces?|announced|pubblica|comunica)\b.{0,50}\b(?:earnings|results|revenue|profit|risultati|ricavi|utile)\b|\b(?:earnings|revenue|profit|ricavi|utile)\b.{0,25}\b(?:rose|grew|jumped|rises?|beats?|beat|cresce|crescono)\b"),
    ("Accordi", r"\b(?:wins?|won|signs?|signed|awarded|secures?|announces?|announced|firma|ottiene|si aggiudica)\b.{0,45}\b(?:contract|deal|agreement|merger|acquisition|partnership|ordine|accordo|contratto)\b|\b(?:acquires|ha acquisito)\b"),
    ("Prodotti e autorizzazioni", r"\b(?:wins?|receives?|received|granted|ottiene)\b.{0,35}\b(?:approval|clearance|approvazione|autorizzazione)\b|\b(?:approves|approved|launches|launched|lancia)\b"),
)


def evento_societario(titolo):
    if COMMENTO.search(titolo) or categoria(titolo) == "Rischio":
        return None
    for tema, pattern in EVENTI:
        if re.search(pattern, titolo, re.I):
            return tema
    return None


def positivo(x):
    return isinstance(x, (int, float)) and math.isfinite(x) and x > 0


@dataclass
class Prezzi:
    valuta: str
    inizio: int
    fine: int
    ritardo: int | None
    barre: list  # (inizio del minuto UTC, ultima transazione, volume)
    precedente: float | None

    def fresco(self, ora):
        t = self.barre[-1][0]
        return (self.inizio <= t < self.fine and self.inizio <= ora < self.fine and
                60 <= ora - t <= 150 and self.ritardo in (0, None))


def quotazioni(simbolo):
    url = "https://query1.finance.yahoo.com/v8/finance/chart/" + quote(simbolo, safe="")
    data = json.loads(scarica(url + "?interval=1m&range=1d"))
    chart = data["chart"]["result"]
    if not chart:
        raise ValueError("Nessuna quotazione")
    r = chart[0]
    meta = r["meta"]
    sessione = meta["currentTradingPeriod"]["regular"]
    q = r["indicators"]["quote"][0]
    adesso = time.time()
    if not q.get("close") or not q.get("volume"):
        raise ValueError("Serie intraday assente per questo simbolo")
    barre = [(int(t), p, v or 0) for t, p, v in zip(r.get("timestamp", []), q["close"], q["volume"])
             if positivo(p) and t + 60 <= adesso and t % 60 == 0]
    if not barre:
        raise ValueError("Nessuna barra completa")
    return Prezzi(meta.get("currency", ""), sessione["start"], sessione["end"],
                  meta.get("exchangeDataDelayedBy"), barre, meta.get("chartPreviousClose"))


# Storico giornaliero per simbolo: (giorno locale della lettura, Giornaliero o None, prossimo tentativo).
GIORNALIERI = {}
RIPROVA_GIORNALIERO = 1800


def storico_giornaliero(simbolo):
    url = "https://query1.finance.yahoo.com/v8/finance/chart/" + quote(simbolo, safe="")
    data = json.loads(scarica(url + "?interval=1d&range=1y"))
    chart = data["chart"]["result"]
    if not chart:
        raise ValueError("Nessuno storico giornaliero")
    r = chart[0]
    q = r["indicators"]["quote"][0]
    barre = [(int(t), c, h if positivo(h) else None, v or 0) for t, c, h, v in
             zip(r.get("timestamp", []), q.get("close") or [], q.get("high") or [], q.get("volume") or [])
             if positivo(c)]
    if len(barre) < 20:
        raise ValueError("Storico giornaliero troppo breve")
    return Giornaliero(barre)


def giornaliero(simbolo):
    """Storico giornaliero in memoria, senza rete. None se non ancora letto."""
    voce = GIORNALIERI.get(simbolo)
    return voce[1] if voce else None


def giornalieri_da_leggere(simboli, ora):
    oggi = datetime.fromtimestamp(ora).date()
    out = []
    for s in simboli:
        voce = GIORNALIERI.get(s)
        if voce is None or (voce[0] != oggi and ora >= voce[2]):
            out.append(s)
    return out


def salva_giornaliero(simbolo, dati, ora, errore=False):
    precedente = GIORNALIERI.get(simbolo)
    if errore:
        # Conserva lo storico gia' letto e riprova piu' tardi.
        GIORNALIERI[simbolo] = (precedente[0] if precedente else None,
                                precedente[1] if precedente else None, ora+RIPROVA_GIORNALIERO)
    else:
        # Si rilegge al cambio di data locale, senza attese.
        GIORNALIERI[simbolo] = (datetime.fromtimestamp(ora).date(), dati, ora)


def raccogli(lista):
    fonti = dict(FONTI)
    azioni = [s.simbolo for s in lista if s.tipo == "azione"]
    for i in range(0, len(azioni), 5):
        params = urlencode(dict(s=",".join(azioni[i:i+5]), region="US", lang="en-US"))
        fonti[f"Yahoo · gruppo {i//5+1}"] = "https://feeds.finance.yahoo.com/rss/2.0/headline?" + params
    prezzi, articoli, errori, letture = {}, [], {}, {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        lavori = {pool.submit(notizie, nome, url): ("news", nome) for nome, url in fonti.items()}
        lavori.update({pool.submit(quotazioni, s.simbolo): ("prezzo", s.simbolo) for s in lista})
        from sec import attivo as sec_attiva, notizie_sec
        if sec_attiva():
            lavori[pool.submit(notizie_sec)] = ("news", "SEC 8-K")
        lavori.update({pool.submit(storico_giornaliero, s): ("giornaliero", s)
                       for s in giornalieri_da_leggere(azioni, time.time())})
        for futuro in as_completed(lavori):
            tipo, nome = lavori[futuro]
            if tipo == "giornaliero":
                try:
                    salva_giornaliero(nome, futuro.result(), time.time())
                except Exception as e:
                    salva_giornaliero(nome, None, time.time(), errore=True)
                    errori["Storico giornaliero · "+nome] = str(e)[:160]
                continue
            try:
                valore = futuro.result()
                if tipo == "prezzo":
                    prezzi[nome] = valore
                else:
                    articoli.extend(valore)
                letture[nome] = time.time()
            except Exception as e:
                errori[nome] = str(e)[:160]
        articoli=collega_originali(articoli)
        idonee={c[3] for c in valuta(lista,prezzi,articoli,time.time()) if c[3].ora_originale is None}
        aggiornate=dict(zip(idonee,pool.map(approfondisci,idonee)))
        articoli=[aggiornate.get(n,n) for n in articoli]
    return prezzi, articoli, errori, letture


def notizie_strumento(s, articoli, ora, finestra):
    """Notizie recenti che nominano lo strumento nel titolo o ne citano il ticker."""
    alias = [re.escape(a.strip()) for a in s.alias.split("|") if a.strip()]
    radice = radice_ticker(s.simbolo) if s.tipo == "azione" else None
    if not alias and not radice:
        return []
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(alias) + r")(?!\w)", re.I) if alias else None
    return [n for n in articoli if 0 <= ora-n.quando <= finestra and
            ((pattern and pattern.search(n.titolo)) or (radice and radice in n.ticker))]


SOGLIA_MOVIMENTO = 0.01
SOGLIA_VOLUME = 1.5


def valuta(lista, prezzi, articoli, ora):
    return esamina(lista, prezzi, articoli, ora)[0]


def esamina(lista, prezzi, articoli, ora, soglia_movimento=None, soglia_volume=None, eventi_extra=frozenset()):
    """Ritorna (segnali, scartati). Gli scartati hanno nominato lo strumento con un evento
    societario e dati sufficienti, ma non hanno superato le soglie di prezzo o volume."""
    soglia_movimento = SOGLIA_MOVIMENTO if soglia_movimento is None else soglia_movimento
    soglia_volume = SOGLIA_VOLUME if soglia_volume is None else soglia_volume
    segnali, scartati = [], []
    for s in lista:
        p = prezzi.get(s.simbolo)
        if s.tipo != "azione" or not p or not p.valuta or not p.fresco(ora) or p.fine - ora < 900:
            continue
        pertinenti = notizie_strumento(s, articoli, ora, 5400)
        if any(categoria(n.titolo) == "Rischio" for n in pertinenti):
            continue
        for n in pertinenti:
            # eventi_extra: titoli (casefold) che il filtro non riconosce ma Groq ha classificato come evento.
            if not evento_societario(n.titolo) and n.titolo.strip().casefold() not in eventi_extra:
                continue
            prima = [b for b in p.barre if p.inizio <= b[0] and b[0]+60 <= n.quando]
            dopo = [b for b in p.barre if b[0] >= n.quando]
            if len(prima) < 10 or len(dopo) < 2 or n.quando-prima[-1][0] > 150:
                continue
            base = prima[-10:]
            if base[-1][0]-base[0][0] != 540 or dopo[-1][0]-dopo[-2][0] != 60:
                continue
            vol = sum(b[2] for b in base)/len(base)
            prezzo = dopo[-1][1]
            movimento = prezzo/prima[-1][1]-1
            rapporto = (dopo[-1][2]+dopo[-2][2])/(2*vol) if vol else 0
            basso_movimento = movimento < soglia_movimento
            basso_volume = rapporto < soglia_volume
            if not basso_movimento and not basso_volume:
                segnali.append((rapporto, movimento, s.simbolo, n))
            else:
                motivo = ("rialzo e volume sotto soglia" if basso_movimento and basso_volume else
                          "rialzo sotto soglia" if basso_movimento else "volume sotto soglia")
                scartati.append(dict(simbolo=s.simbolo, notizia=n, motivo=motivo,
                                     rapporto=rapporto, movimento=movimento))
    return sorted(segnali, key=lambda x: (-x[0], -x[1], x[2])), scartati
