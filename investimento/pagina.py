"""Dashboard in una pagina HTML, mandata su Telegram come documento (comando /pagina, pulsante «📊 Pagina»).

Il file e' autonomo: grafici SVG disegnati qui, nessun JavaScript, nessuna risorsa esterna, nessun server.
Una regola Content-Security-Policy nella pagina vieta script e caricamenti esterni, e ogni testo che arriva
da fuori (titoli, simboli, fonti) passa da html.escape. Tema chiaro e scuro secondo il dispositivo.

Sezioni: intestazione con lo stato del servizio; indicatori di /verifica; curve dei conti dall'inizio (le
versioni «notte» tratteggiate); segnale contro controllo per regola; uscite a confronto; ultimi segnali;
qualita' dei dati. Con la modalita' cieca attiva curve, confronti e uscite non ci sono e gli esiti delle
prove sono «conclusa»: restano conteggi e qualita' dei dati, come nel resto del bot.
Ogni sezione legge solo le righe che mostra.
"""
import html
from datetime import datetime

from conto import CAPITALE, PROFILI
from diario import NOTA_CIECA, REGOLA
from momentum import REGOLA_MOMENTUM
from statistiche import confronto

REGOLE = (REGOLA, "Notizia prima dell'apertura", "Eventi riconosciuti da Groq", REGOLA_MOMENTUM)
GRUPPI = (("primi", "Conto unico · primi arrivati"), ("selettivo", "Conto unico · selettivo"),
          ("prove", "Conti di prova"))
TRATTI = {"-": "", "--": "6 4", ":": "2 3", "-.": "8 3 2 3"}
ULTIMI = 30
CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"

STILE = """
:root{--sfondo:#f6f7f9;--carta:#fff;--testo:#1d2430;--tenue:#5b6673;--riga:#e3e6ea;--accento:#204b84;
--bene:#2e7d32;--male:#c62828}
@media (prefers-color-scheme:dark){:root{--sfondo:#11151b;--carta:#1a2028;--testo:#e6e9ee;--tenue:#9aa4b1;
--riga:#2c343f;--accento:#7fb0f0;--bene:#7bc67e;--male:#ef8a8a}}
*{box-sizing:border-box}body{margin:0;background:var(--sfondo);color:var(--testo);
font:15px/1.45 -apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
main{max-width:980px;margin:0 auto;padding:16px}h1{font-size:22px;margin:4px 0 2px}
h2{font-size:17px;margin:0 0 10px}section{background:var(--carta);border:1px solid var(--riga);
border-radius:12px;padding:14px 16px;margin:14px 0}.tenue{color:var(--tenue)}.vuoto{color:var(--tenue);font-style:italic}
.schede{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px}
.scheda{border:1px solid var(--riga);border-radius:10px;padding:10px 12px}
.scheda b{display:inline-block;min-width:22px;height:22px;border-radius:11px;background:var(--accento);
color:var(--carta);text-align:center;font-size:13px;line-height:22px;margin-right:6px}
.cieca{border-left:4px solid var(--accento);padding:8px 12px;margin:10px 0;background:var(--carta)}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:left;padding:5px 6px;
border-bottom:1px solid var(--riga);vertical-align:top}th{color:var(--tenue);font-weight:600}
.num{text-align:right;font-variant-numeric:tabular-nums}.pos{color:var(--bene)}.neg{color:var(--male)}
.scorri{overflow-x:auto}svg.grafico{width:100%;height:auto;display:block}
svg text{fill:var(--tenue);font-size:11px}svg .griglia{stroke:var(--riga)}svg .zero{stroke:var(--tenue)}
.legenda{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:12px;margin-top:6px}
.legenda i{display:inline-block;width:18px;height:0;border-top:3px solid;vertical-align:middle;margin-right:5px}
footer{color:var(--tenue);font-size:12px;margin:18px 0}
"""


def e(testo):
    return html.escape(str(testo), quote=True)


def _tabella(db, nome):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nome,)).fetchone())


def _pct(x, cifre=2):
    if x is None:
        return "—"
    classe = "pos" if x > 0 else "neg" if x < 0 else ""
    return f'<span class="{classe}">{x:+.{cifre}%}</span>'


def _sezione(titolo, corpo, nota=""):
    nota = f'<p class="tenue">{e(nota)}</p>' if nota else ""
    return f"<section><h2>{e(titolo)}</h2>{nota}{corpo}</section>"


def _righe_tabella(intestazione, righe, numeriche=()):
    testa = "".join(f'<th class="num">{e(x)}</th>' if k in numeriche else f"<th>{e(x)}</th>"
                    for k, x in enumerate(intestazione))
    corpo = "".join("<tr>" + "".join(f'<td class="num">{x}</td>' if k in numeriche else f"<td>{x}</td>"
                                      for k, x in enumerate(r)) + "</tr>" for r in righe)
    return f'<div class="scorri"><table><tr>{testa}</tr>{corpo}</table></div>'


# ------------------------------------------------------------ grafici SVG

def grafico_linee(serie, etichette, riferimento=None, larghezza=680, altezza=240):
    """serie: (nome, colore, tratto, valori) con un valore per etichetta, None se manca."""
    valori = [v for *_, vv in serie for v in vv if v is not None]
    if not valori or not etichette:
        return '<p class="vuoto">Nessun dato.</p>'
    basso, alto = min(valori+[riferimento or valori[0]]), max(valori+[riferimento or valori[0]])
    if alto-basso < 1e-9:
        basso, alto = basso-1, alto+1
    margine = (alto-basso)*0.08
    basso, alto = basso-margine, alto+margine
    sx, dx, su, giu = 58, 14, 10, 26
    n = len(etichette)

    def x(i):
        return sx+(larghezza-sx-dx)*(i/(n-1) if n > 1 else 0.5)

    def y(v):
        return su+(altezza-su-giu)*(alto-v)/(alto-basso)
    parti = [f'<svg class="grafico" viewBox="0 0 {larghezza} {altezza}" role="img">']
    for k in range(5):
        v = basso+(alto-basso)*k/4
        parti.append(f'<line class="griglia" x1="{sx}" x2="{larghezza-dx}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
                     f'<text x="{sx-6}" y="{y(v)+4:.1f}" text-anchor="end">{v:,.0f}</text>')
    if riferimento is not None:
        parti.append(f'<line class="zero" stroke-dasharray="3 3" x1="{sx}" x2="{larghezza-dx}" '
                     f'y1="{y(riferimento):.1f}" y2="{y(riferimento):.1f}"/>')
    for i in sorted({0, n//2, n-1}):
        parti.append(f'<text x="{x(i):.1f}" y="{altezza-8}" text-anchor="middle">{e(etichette[i])}</text>')
    legenda = []
    for nome, colore, tratto, vv in serie:
        punti = [(x(i), y(v)) for i, v in enumerate(vv) if v is not None]
        if not punti:
            continue
        trattino = f' stroke-dasharray="{TRATTI.get(tratto, "")}"' if TRATTI.get(tratto) else ""
        if len(punti) == 1:
            parti.append(f'<circle cx="{punti[0][0]:.1f}" cy="{punti[0][1]:.1f}" r="3" fill="{e(colore)}"/>')
        else:
            coordinate = " ".join(f"{a:.1f},{b:.1f}" for a, b in punti)
            parti.append(f'<polyline fill="none" stroke="{e(colore)}" stroke-width="2"{trattino} points="{coordinate}"/>')
        ultimo = next(v for v in reversed(vv) if v is not None)
        stile = "dashed" if trattino else "solid"
        legenda.append(f'<span><i style="border-color:{e(colore)};border-top-style:{stile}"></i>'
                       f'{e(nome)} · {ultimo:,.0f} €</span>')
    parti.append("</svg>")
    return "".join(parti) + f'<div class="legenda">{"".join(legenda)}</div>'


def grafico_intervalli(righe, larghezza=680):
    """righe: (nome, centro, basso, alto) in frazione; basso e alto None se l'intervallo non c'e'."""
    righe = [r for r in righe if r[1] is not None]
    if not righe:
        return '<p class="vuoto">Nessun dato.</p>'
    estremo = max(abs(v) for r in righe for v in r[1:] if v is not None) or 0.01
    altezza, sx, dx = 26*len(righe)+24, 210, 20
    zero = sx+(larghezza-sx-dx)/2

    def x(v):
        return zero+(larghezza-sx-dx)/2*v/estremo
    parti = [f'<svg class="grafico" viewBox="0 0 {larghezza} {altezza}" role="img">',
             f'<line class="zero" x1="{zero:.1f}" x2="{zero:.1f}" y1="4" y2="{altezza-18}"/>',
             f'<text x="{sx}" y="{altezza-4}">{-estremo:+.2%}</text>',
             f'<text x="{larghezza-dx}" y="{altezza-4}" text-anchor="end">{estremo:+.2%}</text>']
    for k, (nome, centro, basso, alto) in enumerate(righe):
        cy = 16+26*k
        colore = "var(--bene)" if centro > 0 else "var(--male)"
        parti.append(f'<text x="{sx-8}" y="{cy+4}" text-anchor="end">{e(nome)}</text>')
        if basso is not None and alto is not None:
            parti.append(f'<line stroke="{colore}" stroke-width="2" x1="{x(basso):.1f}" x2="{x(alto):.1f}" '
                         f'y1="{cy}" y2="{cy}"/>')
        parti.append(f'<circle cx="{x(centro):.1f}" cy="{cy}" r="4.5" style="fill:{colore}"/>')
    parti.append("</svg>")
    return "".join(parti)


# ------------------------------------------------------------ sezioni

def sezione_verifica(db, adesso):
    from dashboard_telegram import testo_verifica
    righe = testo_verifica(db, adesso).splitlines()
    schede = []
    for riga in righe[1:-1]:
        numero, _, resto = riga.partition(" ")
        schede.append(f'<div class="scheda"><b>{e(numero)}</b>{e(resto)}</div>')
    return _sezione("Verifica 2027 · processo e qualità dei dati", f'<div class="schede">{"".join(schede)}</div>',
                    righe[0] + " · " + righe[-1])


def sezione_conti(db):
    if not _tabella(db, "conto_storia"):
        return ""
    storia = {}
    for conto, giorno, valore in db.execute("SELECT conto, giorno, valore FROM conto_storia ORDER BY giorno"):
        storia.setdefault(conto, {})[giorno] = valore
    giorni = sorted({g for v in storia.values() for g in v})
    if not giorni:
        return _sezione("Conti", '<p class="vuoto">Nessun dato.</p>')
    etichette = [datetime.fromisoformat(g).strftime("%d/%m") for g in giorni]
    corpo = []
    for gruppo, titolo in GRUPPI:
        serie = [(p.nome, p.colore, "--" if p.notte else p.tratto, [storia.get(k, {}).get(g) for g in giorni])
                 for k, p in PROFILI.items() if p.gruppo == gruppo and k in storia]
        corpo.append(f"<h2>{e(titolo)}</h2>" + grafico_linee(serie, etichette, CAPITALE))
    return _sezione("Valore dei conti, giorno per giorno", "".join(corpo),
                    f"Partenza {CAPITALE:.0f} €. Le versioni «notte» sono tratteggiate. Simulazione: nessun ordine inviato.")


def sezione_confronto(db):
    righe = []
    for regola in REGOLE:
        c = confronto(db, regola)
        if c:
            basso, alto = c["ic"] if c["ic"] else (None, None)
            righe.append((f'{regola} ({c["coppie"]})', c["differenza"], basso, alto))
    return _sezione("Segnale contro ingressi a caso, per regola", grafico_intervalli(righe),
                    "Differenza media per prova con intervallo al 95%; tra parentesi le coppie. Se l'intervallo "
                    "attraversa lo zero, il campione non mostra una differenza misurabile.")


def sezione_uscite(db):
    righe = []
    if _tabella(db, "portafoglio"):
        for lettera, nome in (("A", "A · +5% / −1%"), ("B", "B · +5% o inversione"), ("C", "C · trailing"),
                              ("D", "D · volatilità")):
            n, medio = db.execute("""SELECT COUNT(*), AVG(netto_eur/euro) FROM portafoglio WHERE strategia=?
                AND stato='chiusa' AND euro>0""", (lettera,)).fetchone()
            if n:
                righe.append((e(nome), n, _pct(medio), "—"))
    for tabella, filtro, nome in (("uscita_z", "1=1", "Z · solo tempo, stop 3σ"),
                                  ("uscita_notte", "variante='N0'", "N0 · notte, ingresso al segnale"),
                                  ("uscita_notte", "variante='N15'", "N15 · notte, ingresso a +15 minuti")):
        if not _tabella(db, tabella):
            continue
        medie = dict((r[0], (r[1], r[2])) for r in db.execute(f"""SELECT ruolo, COUNT(*), AVG(r_netto) FROM {tabella}
            WHERE {filtro} AND r_netto IS NOT NULL GROUP BY ruolo"""))
        if "segnale" in medie:
            n, medio = medie["segnale"]
            righe.append((e(nome), n, _pct(medio), _pct(medie.get("controllo", (0, None))[1])))
    if not righe:
        return _sezione("Uscite a confronto", '<p class="vuoto">Nessuna prova chiusa.</p>')
    return _sezione("Uscite a confronto", _righe_tabella(("Uscita", "Prove", "Netto medio", "Controllo"), righe, (1, 2, 3)),
                    "Netto medio per prova dopo i costi stimati. A–D: portafogli da 1000 € per segnale; "
                    "Z e notte: tutte le regole, con la media degli ingressi a caso della stessa seduta.")


def sezione_segnali(db, cieca):
    realistico = _tabella(db, "prezzo_realistico")
    fonte = ("(SELECT fonte FROM prezzo_realistico p WHERE p.segnale_id=s.id AND p.ruolo='segnale' "
             "AND p.lato='ingresso' LIMIT 1)") if realistico else "NULL"
    righe = []
    for r in db.execute(f"""SELECT s.segnale, s.simbolo, s.regola, s.titolo, s.avvisato, s.manuale, s.prova,
            s.entrata, s.uscita, {fonte} AS fonte FROM segnali s ORDER BY s.segnale DESC, s.id DESC LIMIT ?""",
                        (ULTIMI,)):
        quando = datetime.fromtimestamp(r["segnale"]).strftime("%d/%m %H:%M") if r["segnale"] else "—"
        if cieca:
            prova = "conclusa" if r["uscita"] is not None else e(r["prova"] or "")
        else:
            esito = _pct(r["uscita"]/r["entrata"]-1) if r["entrata"] and r["uscita"] else ""
            prova = f'{e(r["prova"] or "")} {esito}'
        righe.append((e(quando), f'<b>{e(r["simbolo"])}</b>', e(r["regola"] or ""), e((r["titolo"] or "")[:90]),
                      "sì" if r["avvisato"] else "registro", e(r["manuale"] or ""), prova, e(r["fonte"] or "—")))
    if not righe:
        return _sezione(f"Ultimi {ULTIMI} segnali", '<p class="vuoto">Nessun segnale.</p>')
    return _sezione(f"Ultimi {ULTIMI} segnali", _righe_tabella(
        ("Quando", "Titolo", "Regola", "Notizia", "Avviso", "Stato", "Prova", "Prezzo IEX"), righe))


def sezione_qualita(db):
    blocchi = []
    if _tabella(db, "prezzo_realistico"):
        fonti = db.execute("""SELECT ruolo, lato, fonte, COUNT(*) FROM prezzo_realistico GROUP BY ruolo, lato, fonte
            ORDER BY ruolo DESC, lato, fonte""").fetchall()
        if fonti:
            blocchi.append("<h2>Prezzi realistici IEX</h2>" + _righe_tabella(
                ("Ruolo", "Lato", "Fonte", "Letture"), [(e(a), e(b), e(c), d) for a, b, c, d in fonti], (3,)))
        attese = db.execute("SELECT stato, modo, COUNT(*) FROM prezzo_attese GROUP BY stato, modo").fetchall()
        if attese:
            blocchi.append("<h2>Letture pianificate</h2>" + _righe_tabella(
                ("Stato", "Modo", "Numero"), [(e(a), e(b), c) for a, b, c in attese], (2,)))
    esiti = []
    for tabella, nome in (("uscita_z", "Uscita Z"), ("uscita_notte", "Overnight")):
        if _tabella(db, tabella):
            esiti += [(nome, e(a), b) for a, b in db.execute(f"SELECT esito, COUNT(*) FROM {tabella} GROUP BY esito")]
    if esiti:
        blocchi.append("<h2>Esiti delle misure</h2>" + _righe_tabella(("Misura", "Esito", "Prove"), esiti, (2,)))
    if _tabella(db, "groq_classifiche_v2"):
        n, errori = db.execute("SELECT COUNT(*), COALESCE(SUM(errore IS NOT NULL),0) FROM groq_classifiche_v2").fetchone()
        coda = db.execute("SELECT COUNT(*) FROM groq_v2_coda WHERE stato='attesa'").fetchone()[0]
        fonti = db.execute("""SELECT fonte_testo, COUNT(*) FROM groq_classifiche_v2 WHERE errore IS NULL
            GROUP BY fonte_testo""").fetchall()
        testo = ", ".join(f"{e(a)} {b}" for a, b in fonti) or "—"
        blocchi.append(f"<h2>LLM v2</h2><p>Classificati {n} · errori {errori} · in coda {coda} · testo: {testo}</p>")
    return _sezione("Qualità dei dati", "".join(blocchi) or '<p class="vuoto">Nessun dato.</p>')


def genera(db, adesso, cieca=False, stato=()):
    """Byte UTF-8 della pagina. stato: righe dell'intestazione (testo di /stato)."""
    data = datetime.fromtimestamp(adesso)
    intestazione = "".join(f'<div class="tenue">{e(r)}</div>' for r in stato)
    parti = [f"""<!DOCTYPE html><html lang="it"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light dark">
<title>TradeBot · {data:%d/%m/%Y %H:%M}</title><style>{STILE}</style></head><body><main>
<h1>TradeBot · dashboard</h1><div class="tenue">Generata il {data:%d/%m/%Y alle %H:%M}</div>{intestazione}"""]
    if cieca:
        parti.append(f'<div class="cieca">{e(NOTA_CIECA)}</div>')
    parti.append(sezione_verifica(db, adesso))
    if not cieca:
        parti += [sezione_conti(db), sezione_confronto(db), sezione_uscite(db)]
    parti += [sezione_segnali(db, cieca), sezione_qualita(db)]
    parti.append("<footer>Simulazioni e misure in solo registro: il bot non invia ordini. "
                 "Le regole d'ingresso e d'uscita sono congelate fino alla fine della verifica.</footer></main></body></html>")
    return "".join(parti).encode("utf-8")
