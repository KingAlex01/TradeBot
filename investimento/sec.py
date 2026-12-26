"""Depositi 8-K della SEC (EDGAR) come fonte ufficiale e rapida di notizie societarie USA.

La SEC chiede ai programmi automatici un User-Agent con nome e indirizzo di contatto e rifiuta
gli altri (HTTP 403). La fonte resta spenta finche' la variabile SEC_USER_AGENT non e' impostata,
ad esempio: SEC_USER_AGENT="TradeBot nome@esempio.it". Limite SEC: 10 richieste al secondo; il
monitor ne fa una al minuto, piu' una al giorno per la tabella CIK -> ticker.

Ogni deposito diventa una Notizia con un titolo in inglese costruito dagli Item dichiarati, cosi'
che le stesse regole dei titoli (evento societario o rischio) valgano anche qui. Il link e' il
documento ufficiale su sec.gov e l'orario e' quello di accettazione del deposito.
testo_deposito() legge, solo su richiesta (classificazione v2), il comunicato EX-99 o il documento 8-K.
"""
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from html.parser import HTMLParser
from urllib.request import Request, urlopen

from mercati import Notizia, testo_notizia

URL_8K = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&company=&dateb="
          "&owner=include&start=0&count=100&output=atom")
URL_TICKER = "https://www.sec.gov/files/company_tickers.json"
ATOM = "{http://www.w3.org/2005/Atom}"

# Testo inglese per gli Item principali. Le formulazioni sono scelte per far scattare le regole
# esistenti: «reports ... results», «signs ... agreement», «announces ... acquisition» sono eventi;
# bankruptcy, dilution, delisting, impairment, non-reliance sono rischi.
ITEM = {
    "1.01": "signs a material definitive agreement",
    "1.02": "terminates a material definitive agreement",
    "1.03": "bankruptcy or receivership filing",
    "2.01": "announces completed acquisition or disposition of assets",
    "2.02": "reports results of operations and financial condition",
    "2.05": "announces exit or disposal costs",
    "2.06": "material impairment",
    "3.01": "delisting notice or failure to meet listing standards",
    "3.02": "unregistered sale of equity securities (dilution)",
    "4.02": "non-reliance on previously issued financial statements",
    "5.02": "announces departure or appointment of officers or directors",
    "5.07": "shareholder vote results",
    "7.01": "Regulation FD disclosure",
    "8.01": "other events",
}
SECONDARI = {"9.01", "7.01", "5.07"}   # da soli non descrivono un evento


def user_agent():
    return os.environ.get("SEC_USER_AGENT", "").strip()


def attivo():
    return bool(user_agent())


def scarica_sec(url, limite=5_000_000):
    req = Request(url, headers={"User-Agent": user_agent(), "Accept": "application/atom+xml,application/json,*/*"})
    with urlopen(req, timeout=10) as risposta:
        dati = risposta.read(limite+1)
    if len(dati) > limite:
        raise ValueError("Risposta SEC troppo grande")
    return dati


_TICKER = {"giorno": None, "mappa": {}}


def mappa_ticker(oggi=None, leggi=scarica_sec):
    """CIK (intero) -> ticker, letto al massimo una volta al giorno. Errori: mappa precedente."""
    oggi = oggi or datetime.now().date()
    if _TICKER["giorno"] != oggi:
        try:
            doc = json.loads(leggi(URL_TICKER))
            _TICKER["mappa"] = {int(v["cik_str"]): v["ticker"].upper() for v in doc.values()}
        except (OSError, ValueError, KeyError, TypeError):
            pass
        _TICKER["giorno"] = oggi
    return _TICKER["mappa"]


def titolo_deposito(societa, items, emendamento=False):
    principali = [i for i in items if i in ITEM and i not in SECONDARI] or [i for i in items if i in ITEM]
    descrizione = "; ".join(ITEM[i] for i in principali[:3]) or "files a current report"
    tipo = "8-K/A" if emendamento else "8-K"
    return f"{societa} {descrizione} (SEC {tipo}, Item {', '.join(items) or 'n.d.'})"


def nome_societa(grezzo):
    """«NVIDIA CORP» -> «Nvidia Corp», lasciando com'e' un nome gia' in maiuscole e minuscole."""
    return grezzo.title() if grezzo.isupper() else grezzo


def notizie_da_atom(dati, ticker=None):
    ticker = ticker or {}
    out = []
    for e in ET.fromstring(dati).findall(ATOM+"entry"):
        titolo = (e.findtext(ATOM+"title") or "").strip()
        m = re.match(r"^(8-K(?:/A)?)\s*-\s*(.+?)\s*\((\d{4,10})\)", titolo)
        link = next((l.get("href", "") for l in e.findall(ATOM+"link")), "")
        try:
            quando = datetime.fromisoformat(e.findtext(ATOM+"updated") or "").timestamp()
        except ValueError:
            continue
        if not m or not link.startswith("https://www.sec.gov/"):
            continue
        tipo, societa, cik = m.groups()
        items = sorted(set(re.findall(r"Item\s+(\d\.\d\d)", e.findtext(ATOM+"summary") or "")))
        simbolo = ticker.get(int(cik))
        out.append(Notizia(titolo_deposito(nome_societa(societa), items, tipo == "8-K/A"), link, quando,
                           "SEC 8-K", "SEC EDGAR", originale=link, ora_originale=quando,
                           ticker=(simbolo,) if simbolo else ()))
    return out


def notizie_sec():
    """Ultimi depositi 8-K. Solleva un errore se la fonte non e' configurata o non risponde."""
    if not attivo():
        raise ValueError("SEC_USER_AGENT non impostata")
    notizie = notizie_da_atom(scarica_sec(URL_8K), mappa_ticker())
    if not notizie:
        raise ValueError("Nessun deposito 8-K leggibile")
    return notizie


class IndiceDeposito(HTMLParser):
    """Righe della tabella dei documenti di un indice EDGAR: celle (Seq, Description, Document, Type, Size)
    e link del documento."""
    def __init__(self):
        super().__init__()
        self.righe, self._riga, self._cella = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._riga = {"celle": [], "link": None}
        elif tag in ("td", "th") and self._riga is not None:
            self._cella = []
        elif tag == "a" and self._riga is not None and self._riga["link"] is None:
            href = dict(attrs).get("href") or ""
            if href.startswith(("/Archives/", "/ix?doc=/Archives/")):
                self._riga["link"] = href.replace("/ix?doc=", "", 1)

    def handle_data(self, data):
        if self._cella is not None:
            self._cella.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cella is not None and self._riga is not None:
            self._riga["celle"].append("".join(self._cella).strip())
            self._cella = None
        elif tag == "tr" and self._riga is not None:
            self.righe.append(self._riga)
            self._riga = None


def documento_deposito(indice_html):
    """Percorso del comunicato (EX-99.x) o, in mancanza, del documento principale 8-K. None se assente."""
    p = IndiceDeposito()
    p.feed(indice_html)
    documenti = [(r["celle"][3].upper() if len(r["celle"]) > 3 else "", r["link"]) for r in p.righe if r["link"]]
    for prefisso in ("EX-99", "8-K"):
        for tipo, link in documenti:
            if tipo.startswith(prefisso) and not link.lower().endswith((".txt", ".xml", ".jpg", ".gif", ".png")):
                return link
    return None


def testo_deposito(link, leggi=scarica_sec):
    """Testo del comunicato di un deposito 8-K dal link dell'indice su sec.gov. Stringa vuota se manca."""
    if not link.startswith("https://www.sec.gov/Archives/"):
        raise ValueError("Link SEC non valido")
    documento = documento_deposito(leggi(link).decode("utf-8", errors="replace"))
    if not documento:
        return ""
    return testo_notizia(leggi("https://www.sec.gov" + documento).decode("utf-8", errors="replace"))
