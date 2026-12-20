"""Punteggio da 0 a 100 di un segnale, con le informazioni disponibili al momento dell'avviso.

Serve a scegliere i segnali migliori quando il capitale e' limitato: le notizie arrivano una alla
volta e non si sa se piu' tardi ne arrivera' una migliore, quindi il conto «selettivo» entra solo
sopra una soglia, per non riempire i posti con segnali mediocri. I pesi sono una stima iniziale
ragionata, non ancora misurata: ogni segnale salva punteggio e componenti, cosi' dopo qualche
settimana si potra' verificare quali fattori accompagnano davvero le operazioni migliori.

Componenti (il totale e' limitato tra 0 e 100):
- regola: notizia in seduta o prima dell'apertura 25, evento riconosciuto solo da Groq 18;
- giudizio di Groq: rilevanza alta +25, media +15, bassa +0; direzione positiva +10, negativa -30;
  senza giudizio +12 (valore intermedio);
- documento ufficiale collegato al titolo (sito della societa', SEC, ...): +10;
- rapporto di volume: almeno 3 volte +15, almeno 2 volte +10, altrimenti +5;
- allineamento del trend (punteggio da -4 a +4): 3 punti per livello;
- tempo rimasto nella seduta: almeno 3 ore +5, meno di un'ora -10;
- rialzo gia' fatto dalla notizia oltre il 4%: -10 (resta meno spazio fino all'obiettivo).
"""

BASE_REGOLA = {"Eventi annunciati": 25, "Notizia prima dell'apertura": 25, "Eventi riconosciuti da Groq": 18}


def calcola(regola, rapporto, movimento, contesto=None, groq=None, ufficiale=False, ora=None, fine=None):
    """(punteggio, componenti). groq: dict con direzione e rilevanza, oppure None."""
    parti = []

    def aggiungi(nome, punti):
        parti.append((nome, punti))

    aggiungi(f"regola «{regola}»", BASE_REGOLA.get(regola, 15))
    if groq and groq.get("rilevanza"):
        aggiungi(f'Groq rilevanza {groq["rilevanza"]}', {3: 25, 2: 15}.get(groq["rilevanza"], 0))
        aggiungi(f'Groq direzione {groq.get("direzione")}', {"positiva": 10, "negativa": -30}.get(groq.get("direzione"), 0))
    else:
        aggiungi("Groq: nessun giudizio", 12)
    if ufficiale:
        aggiungi("documento ufficiale", 10)
    rapporto = rapporto or 0
    aggiungi(f"volume {rapporto:.1f}×", 15 if rapporto >= 3 else 10 if rapporto >= 2 else 5)
    allineamento = (contesto or {}).get("punteggio")
    if allineamento is not None:
        aggiungi(f"trend {allineamento:+d}/4", 3*allineamento)
    if ora is not None and fine is not None:
        rimasto = fine-ora
        if rimasto >= 3*3600:
            aggiungi("più di 3 ore di seduta", 5)
        elif rimasto < 3600:
            aggiungi("meno di un'ora di seduta", -10)
    if (movimento or 0) > 0.04:
        aggiungi(f"rialzo già fatto {movimento:+.1%}", -10)
    totale = max(0, min(100, sum(p for _, p in parti)))
    return totale, parti


def testo(totale, parti):
    return f"Punteggio {totale:.0f}/100 (" + ", ".join(f"{n} {p:+d}" for n, p in parti if p) + ")"
