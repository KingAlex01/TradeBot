# TradeBot: resoconto tecnico (aggiornato al 26/12/2026)

Documento di contesto per una ricerca esterna. Descrive cosa fa il bot oggi, con quali dati, quali regole e quali risultati ha misurato finora. Il manuale d'uso completo è in `LEGGIMI.md`.

## 1. Scopo e vincoli

- **Cos'è.** Un sistema di **segnali** per un investitore privato italiano. Il bot **non invia ordini**: manda avvisi su Telegram e la persona decide se comprare a mano su **Trading 212**, che non ha un'API per le quotazioni né per gli ordini.
- **Capitale.** Simulazione di un conto da **1000 €** che si reinveste. Orizzonte principale: **intraday** (si esce entro la fine della seduta), con un conto di prova che tiene fino a 10 sedute.
- **Latenza umana.** Tra il segnale e l'acquisto manuale passano da 1 a 3 minuti. La finestra per registrare l'acquisto è di 3 minuti.
- **Costi stimati.** 0,10% di spread per operazione completa, più 0,15% di cambio valuta per lato sui titoli non in euro. I portafogli virtuali e i conti sono **dopo** questi costi e prima delle imposte. Le statistiche per regola, il backtest e il rigioco riportano invece rendimenti **lordi**; il confronto con il controllo è indifferente ai costi, perché segnale e controllo li pagano uguali.
- **Infrastruttura.** Python 3.11, SQLite, una VM gratuita da 1 GB di RAM (Google Cloud e2-micro), sempre accesa. Scansione circa ogni minuto.
- **Fase di misura.** Dal 18/12/2026 le regole sono **congelate** fino al report del **1° febbraio 2027**, per accumulare dati confrontabili. Le idee nuove vanno preparate come ipotesi da provare dopo quella data.

## 2. Dati

| Dato | Fonte | Limiti noti |
|---|---|---|
| Barre di 1 minuto, storico giornaliero 12 mesi | Yahoo Finance (pubblico, non ufficiale) | Minuti mancanti anche sui titoli liquidi; **Europa e Asia in ritardo di ~15 minuti**, quindi in pratica i segnali nascono solo sui titoli **USA** (15:30–22:00 ora italiana) |
| Scambi in diretta | WebSocket Yahoo | Frequenza variabile per strumento |
| Denaro/lettera USA | Alpaca Paper, feed IEX | Una sola sede, non il prezzo consolidato |
| Notizie | Alpaca News (tempo reale, con ticker associati), RSS (Fed, PR Newswire, MarketWatch, BBC, newsroom aziendali, Yahoo) | RSS letti circa ogni minuto; si usa solo il **titolo**, non il testo |
| Depositi 8-K | SEC EDGAR (da attivare) | Il titolo viene costruito dagli Item dichiarati |
| Classificazione notizie | LLM su Groq (gratuito) | Evento sì/no, direzione, rilevanza 1–3, tipo di evento |

**Universo.** Circa 25 azioni fisse (USA: AAPL, MSFT, NVDA, AMD, TSLA, PLTR, RKLB, IONQ, SOFI; più titoli di Milano, Europa e Asia che oggi non generano segnali per il ritardo), indici, VIX, tassi, cambi, materie prime, cripto. Si aggiungono da sole: fino a 5 azioni per ciascuna classifica Yahoo (small cap in rialzo, maggiori rialzi e ribassi, più scambiati) ogni 15 minuti, e fino a 20 titoli USA citati in notizie di evento recenti, seguiti per 3 ore.

**Filtro di qualità** su ogni segnale: prezzo ≥ 3 nella valuta del titolo, controvalore medio giornaliero (20 giorni) ≥ 5 milioni.

## 3. Regole d'ingresso

Tutte solo **al rialzo** (nessuna vendita allo scoperto), solo seduta regolare, nessun ingresso negli ultimi 15 minuti, ultima barra chiusa da ≤ 90 secondi.

1. **Eventi annunciati (notizia in seduta).** Un titolo degli ultimi 90 minuti nomina la società e descrive un fatto concreto (risultati, contratto firmato, autorizzazione…), riconosciuto da un filtro a parole chiave. Domande, anteprime e frasi ipotetiche sono escluse; una notizia di rischio recente esclude il titolo. Condizioni di prezzo: **rialzo ≥ 1%** rispetto all'ultima chiusura di minuto prima della notizia e **volume medio dei 2 minuti dopo ≥ 1,5 volte** quello dei 10 minuti prima. Più candidati insieme: ordine per rapporto di volume, poi per rialzo.
2. **Eventi riconosciuti dall'LLM.** Come la 1, per i titoli che il filtro a parole non riconosce ma che l'LLM giudica evento positivo con rilevanza almeno media.
3. **Notizia prima dell'apertura.** Evento nelle 18 ore prima dell'apertura senza notizie di rischio; apertura **≥ 2%** sopra la chiusura precedente; tra il 6° e il 60° minuto una chiusura sopra il massimo dei primi 5 minuti; volume della seduta ≥ 2 volte la media di 20 giorni a quell'ora.
4. **Momentum senza notizia** (oggi **solo registro**, nessun avviso). Su titoli senza notizie negli ultimi 90 minuti: *gap confermato* (gap ≥ 3%, rottura del massimo dei primi 5 minuti tra il 6° e il 60°, volume ≥ 2× la media a quell'ora), *range d'apertura* (rottura del massimo dei primi 15 minuti nelle prime 2 ore, volume delle ultime 2 barre ≥ 1,5× le 10 precedenti), *nuovo massimo* (dopo 30 minuti, volume 2×, +0,5% in 12 minuti). Massimo un segnale per titolo al giorno.

## 4. Contesto calcolato (registrato, non usato per decidere)

- **Trend intraday**: chiusura contro VWAP (approssimato), EMA 9 contro EMA 21, pendenza dell'EMA 21.
- **Trend giornaliero**: prezzo contro media a 50 giorni e 50 contro 200 (20/50 con poco storico).
- **Clima di mercato**: indice di riferimento aperto, in rialzo e con trend intraday al rialzo; un VIX in salita del 5% lo peggiora di un gradino.
- **Forza relativa** contro l'indice di riferimento.
- Somma dei quattro elementi da −4 a +4: concorde al rialzo (≥ +3), al ribasso (≤ −3), mista.
- **Volume relativo** contro la media di 20 giorni, in proporzione all'ora.

## 5. Punteggio dei segnali (0–100, pesi non ancora misurati)

Regola (25, oppure 18 per gli eventi riconosciuti solo dall'LLM); giudizio LLM (rilevanza alta +25, media +15; direzione positiva +10, negativa −30; senza giudizio +12); documento ufficiale +10; rapporto di volume (≥ 3× +15, ≥ 2× +10, altrimenti +5); trend +3 per livello; ≥ 3 ore di seduta rimaste +5, < 1 ora −10; rialzo già oltre il 4% −10. Ogni segnale salva punteggio e componenti, per verificare in seguito quali predicono il risultato.

## 6. Uscite confrontate in parallelo sugli stessi ingressi

Prezzo d'ingresso simulato: chiusura del primo minuto dopo il segnale. Obiettivo e stop si controllano anche sugli scambi in diretta tra un minuto e l'altro. Tutte escono 5 minuti prima della fine della seduta, tranne F.

| Codice | Regola |
|---|---|
| A | +5% / −1% (regola attuale) |
| B | +5%, oppure inversione del trend intraday dopo almeno 5 minuti; stop di sicurezza −2% |
| C | Trailing: stop iniziale −1,5%; dopo +2% sale al pareggio, poi segue il massimo a 1,5% |
| D | Volatilità: obiettivo 2σ e stop 1σ della volatilità a 30 minuti |
| E | +5% / −2,5% (conto di prova dal 24/12) |
| F | Più giorni, fino a 10 sedute: stop −3%; dopo +3% pareggio, poi trailing al 3% (conto di prova) |

Nel rigioco offline si provano anche +2%/−1%, +3%/−1,5% e 3σ/1,5σ.

## 7. Gestione del capitale (conto unico)

- Ogni ingresso usa **1/3 del valore del conto**; massimo **3 posizioni**; un segnale con i posti pieni viene saltato; nessuna sostituzione; mai due posizioni sullo stesso titolo; solo regole sulle notizie.
- **Limiti giornalieri:** a −2% niente nuovi ingressi fino al giorno dopo; a +5% chiude tutto e si ferma.
- Due versioni per ogni regola d'uscita: **primi arrivati** (ordine di arrivo) e **selettivo** (solo punteggio ≥ 65).
- **Conti di prova (dal 24/12):** G = 2 posizioni da metà conto; H = interessi del 2,5% annuo sui contanti; I = contanti fermi parcheggiati ogni mattina nell'ETF VWCE (Xetra) e venduti quando serve; J = come I ma riacquisto settimanale; **ETF fermo** = 1000 € in VWCE come riferimento da battere.

## 8. Come misuriamo

- **Controllo**: per ogni prova conclusa, ingressi ogni 5 minuti sullo stesso titolo e nella stessa seduta (esclusi i 15 minuti attorno alla notizia), con le stesse uscite. Confronto a coppie segnale contro media del controllo.
- **Statistiche**: rendimento medio e mediano con IC al 95%, quota di vincite con intervallo di Wilson, profit factor, drawdown massimo, perdite consecutive, uscite per tipo. Sotto 100 prove il campione è dichiarato insufficiente.
- **Raggruppamenti**: per regola, per lettura del trend, per regola d'uscita.
- **Slippage reale**: dai prezzi registrati a mano, contro prezzo al segnale, lettera alla consegna dell'avviso ed entrata simulata.
- **Dati salvati per il rigioco**: ogni evento che nomina uno strumento, anche se scartato (con il motivo), e le barre di minuto dell'intera seduta. Strumenti offline: `backtest.py` (momentum su 8 sedute) e `rigioca.py` (griglia di soglie: rialzo 0,5–3%, volume 1,2–3×).
- Report automatici: serale, settimanale, mensile (il 1° del mese, con il confronto con ingressi casuali negli stessi titoli e giorni).

## 9. Risultati finora (campioni piccoli)

- **Momentum, backtest su 8 sedute fino al 17/12/2026, 25 azioni:** 74 segnali, 62 prove concluse, rendimento lordo medio **−0,14%**, cioè 0,25 punti **sotto il controllo** (IC 95% da −0,48 a −0,02). Per questo il momentum resta solo registro.
- **Confronto delle uscite, 69 prove fino al 18/12:** solo +2%/−1% è in pari con il controllo (+0,03 punti); le altre sono sotto. Molte varianti provate su poco campione: nessuna base per cambiare.
- **Obiettivo +5%:** raggiunto da 1 segnale su 80. Il miglior segnale del giorno, scelto col senno di poi, rendeva in media +2,2%.
- **Analisi del 20/12 su 89 segnali:** dividere il conto in 3–5 posizioni senza sostituzioni dava i risultati più stabili; sostituire le posizioni era la politica peggiore (costi doppi).
- **Caso del 23/12:** un titolo è uscito a −1,16% e ha chiuso la seduta a +2,7%: lo stop a −1% sembra stretto rispetto al rumore.
- **Segnali dal vivo:** pochi, 1–2 al giorno, solo titoli USA.
- [Incolla qui l'output di `/statistiche` e `/conto` al momento dell'invio.]

## 10. Domande aperte

1. Le regole sulle notizie hanno un vantaggio sul controllo, dopo i costi e con 1–3 minuti di ritardo umano?
2. Quale uscita è più adatta: stop stretto, stop basato sulla volatilità, trailing o tenuta su più giorni?
3. Quali componenti del punteggio predicono davvero il risultato, e con quanti dati si può stimarlo senza sovradattare?
4. Il contesto di mercato (trend, VIX, forza relativa) va usato come filtro?
5. Quante prove servono per dire che una regola funziona, visto quante varianti stiamo confrontando?
6. Conviene una fonte di prezzi europei in tempo reale (circa 30 €/mese) per allargare l'universo?
7. Come rendere utili i contanti fermi senza peggiorare il rischio?
