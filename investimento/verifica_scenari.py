"""Verifica prospettica delle ipotesi pubblicate, sulla chiusura del minuto previsto."""
import json
from datetime import datetime

from grafico_mercato import numero
from mercati import positivo


def prepara_verifiche(db):
    db.execute("""CREATE TABLE IF NOT EXISTS verifiche_scenari (
        segnale_id INTEGER, grafico TEXT, chat INTEGER, messaggio INTEGER,
        partenza REAL NOT NULL, termine REAL NOT NULL, supporto REAL NOT NULL,
        resistenza REAL NOT NULL, previsto TEXT, esito TEXT, chiusura REAL,
        PRIMARY KEY(segnale_id,grafico))""")
    db.execute("""CREATE INDEX IF NOT EXISTS verifiche_in_attesa
        ON verifiche_scenari(termine) WHERE esito IS NULL""")


def registra_scenario(db,r,previsione,messaggio,accettato):
    partenza,termine,basso,alto,scelta=previsione
    if accettato>=termine:
        return
    db.execute("""INSERT OR IGNORE INTO verifiche_scenari
        (segnale_id,grafico,chat,messaggio,partenza,termine,supporto,resistenza,previsto,esito)
        VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (r["segnale_id"],r["tipo"],r["chat"],messaggio,partenza,termine,basso,alto,scelta,
         None if scelta else "astenuto"))


def verifica_scenari(db,prezzi,ora):
    righe=db.execute("""SELECT v.*,s.simbolo,s.valuta,s.fine FROM verifiche_scenari v
        JOIN segnali s ON s.id=v.segnale_id WHERE v.esito IS NULL AND v.termine<=?
        ORDER BY v.termine,v.segnale_id,v.grafico""",(ora,)).fetchall()
    with db:
        for r in righe:
            p=prezzi.get(r["simbolo"])
            termine=r["termine"]
            chiusura=None
            if p and p.valuta==r["valuta"] and r["partenza"]<termine<=r["fine"]:
                chiusura=next((v for t,v,_ in p.barre if t+60==termine and positivo(v)),None)
            if chiusura is None:
                if ora<termine+300:
                    continue
                esito="dato mancante"
            elif chiusura>r["resistenza"]:
                esito="Sopra resistenza"
            elif chiusura<r["supporto"]:
                esito="Sotto supporto"
            else:
                esito="Nel range"
            cambiato=db.execute("""UPDATE verifiche_scenari SET esito=?,chiusura=?
                WHERE segnale_id=? AND grafico=? AND esito IS NULL""",
                (esito,chiusura,r["segnale_id"],r["grafico"])).rowcount
            if cambiato:
                db.execute("""INSERT OR IGNORE INTO telegram_coda
                    (segnale_id,tipo,creato,evento_grafico) SELECT ?,?,?,?
                    WHERE EXISTS(SELECT 1 FROM telegram_chat WHERE chat=?)""",
                    (r["segnale_id"],"Verifica "+r["grafico"],ora,
                     json.dumps({"chat":r["chat"],"messaggio":r["messaggio"],"grafico":r["grafico"]}),r["chat"]))


def testo_verifica(db,r,grafico):
    v=db.execute("SELECT * FROM verifiche_scenari WHERE segnale_id=? AND grafico=?",
                 (r["segnale_id"],grafico)).fetchone()
    stats=db.execute("""SELECT COUNT(chiusura),COUNT(CASE WHEN esito=previsto THEN 1 END),
        COUNT(CASE WHEN esito='dato mancante' THEN 1 END),COUNT(CASE WHEN esito='astenuto' THEN 1 END),
        COUNT(CASE WHEN giorno=1 THEN chiusura END),COUNT(CASE WHEN giorno=1 AND esito=previsto THEN 1 END)
        FROM (SELECT *,date(termine,'unixepoch','localtime')=date(?,'unixepoch','localtime') AS giorno
              FROM verifiche_scenari WHERE chat=?)""",(v["termine"],v["chat"])).fetchone()
    totale,corretti,mancanti,astenuti,totale_giorno,corretti_giorno=stats
    orario=datetime.fromtimestamp(v["termine"]).strftime("%d/%m %H:%M")
    inizio=datetime.fromtimestamp(v["partenza"]).strftime("%H:%M")
    testo=[f'Verifica di seduta · {r["simbolo"]} · {orario}',
           f'Grafico iniziale delle {inizio} (ora locale).',
           f'Scenario indicato: {v["previsto"].lower()}.']
    if v["chiusura"] is None:
        testo.append("Chiusura del minuto indisponibile. Verifica esclusa dal conteggio.")
    else:
        verdetto="Centrato" if v["previsto"]==v["esito"] else "Mancato"
        testo.append(f'{verdetto}. Chiusura {numero(v["chiusura"])} {r["valuta"]} · {v["esito"].lower()}.')
    testo.append(f'Livelli iniziali: supporto {numero(v["supporto"])}, resistenza {numero(v["resistenza"])}.')
    percentuale=f' ({corretti/totale:.1%})'.replace(".",",") if totale else ""
    testo.append(f'Giornata: {corretti_giorno}/{totale_giorno} · Storico prechiusura: {corretti}/{totale} centrati{percentuale}.')
    testo.append(f'Dati mancanti: {mancanti} · Senza ipotesi prevalente: {astenuti}.')
    return "\n".join(testo)
