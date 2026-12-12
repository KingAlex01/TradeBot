# Mercati e notizie per operazioni manuali

Fai doppio clic su **Avvia bot.cmd**. Il monitor richiede Internet e Python 3.11 o successivo con Tkinter. Alla prima scansione carica notizie e prezzi senza registrazione. Mostra ora locale, ultima barra e problemi di connessione. Per ricevere avvisi tieni aperta la finestra e il PC acceso. Trading 212 resta il luogo dove verifichi disponibilità dello strumento, quotazione, liquidità e decidi se operare.

## Attivare l’analisi Groq gratuita

Accedi alla [console delle chiavi GroqCloud](https://console.groq.com/keys) con un account Free, scegli **Create API Key** e copia la chiave. Nel monitor premi **Groq**, incollala nel campo mascherato e premi **Verifica e salva**. Il monitor prova il modello con dati simulati e, se risponde, salva la chiave protetta per il tuo utente Windows. Puoi rimuoverla dallo stesso pannello.

Quando nasce un segnale, il monitor invia a Groq il titolo della notizia, la fonte del feed, il simbolo, gli orari e i dati disponibili su prezzi e volumi. Dopo un acquisto registrato può analizzare anche nuovi titoli di notizia che citano la società. Gli avvisi ordinari hanno priorità. La scheda **Analisi Groq** conserva i commenti, gli errori e il prezzo indicativo disponibile alla risposta. I commenti ancora attuali arrivano anche nella chat Telegram collegata.

## Copertura

### Quotazioni in diretta

Il monitor apre una connessione WebSocket a Yahoo Finance e sottoscrive i simboli della lista, inclusi quelli scoperti durante la seduta. La scheda **Mercati** aggiorna i prezzi ricevuti ogni mezzo secondo e mostra l'orario locale dello scambio nella colonna **Ora dato**. I diversi strumenti possono ricevere aggiornamenti con frequenze e ritardi diversi. La dicitura **Stream · scambio recente** richiede un orario della fonte entro 15 secondi e l'assenza di un ritardo dichiarato positivo. Per gli strumenti senza aggiornamenti dal flusso sono disponibili le barre della scansione periodica. Durante un’interruzione il programma tenta la riconnessione. [Documentazione del flusso prezzi](https://ranaroussi.github.io/yfinance/reference/yfinance.websocket.html)

Per una posizione registrata manualmente, ciascuno scambio recente può attivare l'avviso +5% o −1% in seduta regolare. Il monitor controlla strumento, valuta, orario d'acquisto e seduta. Il prezzo indicativo può differire dal prezzo eseguibile su Trading 212. L'ingresso e il registro simulato continuano a usare le chiusure di minuto. Se la chat è associata, l'avviso di uscita viene accodato a Telegram.

Il pulsante **Collega Alpaca** aggiunge la diretta delle notizie se le chiavi Paper hanno accesso al feed. Le credenziali inserite restano nella memoria della sessione. Le notizie ricevute compaiono subito nel lettore e il monitor rivaluta i candidati con le barre disponibili. I feed RSS si aggiornano circa ogni minuto. [Documentazione del flusso notizie](https://docs.alpaca.markets/us/docs/streaming-real-time-news)

Su questo PC **Avvia bot.cmd** usa l'ambiente Python del progetto. Per ricrearlo su Windows eseguire `python -m venv .venv` e poi `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`.

### Ricevere gli avvisi su Telegram

Nel monitor internazionale premi **Telegram**. Apri **@BotFather**, crea un bot personale con `/newbot` e incolla il token nel campo mascherato del monitor. Premi **Collega la mia chat**, apri il collegamento e premi **Avvia**. Se Telegram è sul telefono, invia nella chat privata del tuo bot il comando completo mostrato sul PC. Il messaggio di verifica e lo stato **Telegram · @nomebot** confermano il collegamento. Il monitor salva il token con la protezione credenziali dell'utente Windows. Dal pulsante **Telegram** puoi disattivare gli avvisi.

Il PC acceso e il monitor aperto inviano un messaggio quando viene registrato un nuovo segnale. La notifica contiene titolo, fonte tramite link, orari, prezzo indicativo, reazione e scadenza. La lettura dei feed RSS avviene circa ogni minuto e la regola richiede due minuti completati dopo la notizia. Se registri l’acquisto nel monitor, anche l’avviso di uscita arriva in chat. La finestra demo/CSV usa solo gli avvisi locali.

Lo stato sotto il titolo mostra la risposta dell’API. Gli ingressi scaduti o già ignorati vengono saltati. Se Telegram chiede di rallentare, il monitor ritenta entro la validità dell’avviso. Se l’invio si interrompe con esito incerto, controlla la chat: il monitor evita un secondo invio automatico dello stesso evento. [Guida ufficiale Telegram](https://core.telegram.org/bots/tutorial)

**Mercati** segue le azioni e gli indicatori internazionali in `strumenti.csv`. Puoi aggiungere un simbolo riconosciuto da Yahoo Finance, un nome, il tipo e i nomi societari da cercare nei titoli, separati da una barra verticale. Riavvia per rileggere il file. Ogni 15 minuti il monitor aggiunge fino a cinque azioni per ognuna delle classifiche Yahoo Finance small cap in rialzo, maggiori rialzi, maggiori ribassi e più scambiati. Deduplica i simboli. Indici, rendimenti, cambi, future e cripto servono a leggere il contesto.

**Notizie** interroga Federal Reserve, Apple Newsroom, NVIDIA Newsroom, BBC Business, MarketWatch e i feed Yahoo Finance relativi ai gruppi di azioni. Un doppio clic apre l’articolo letto. Il monitor cerca il documento ufficiale nei link dei feed, nel testo disponibile degli articoli e nei titoli corrispondenti delle fonti ufficiali. L’avviso indica editore o dominio, feed e ora del titolo. Quando trova un documento riporta il link e, se disponibile, l’ora di pubblicazione dichiarata dalla fonte. La copertura dipende dai documenti e dai metadati disponibili.

Una scansione riparte circa ogni minuto, dopo la conclusione della precedente. La fonte pubblica Yahoo Finance può limitare le richieste, modificare gli endpoint o diffondere prezzi ritardati. Il pannello **Fonti** mostra le letture riuscite e gli errori. Le barre riportano l'ultimo scambio del minuto, nella valuta o unità di quotazione indicata (ad esempio GBp per pence). Prima di inserire un prezzo dal conto controlla che l'unità coincida.

## Regola del monitor internazionale

1. Cerca un titolo pubblicato negli ultimi 90 minuti che nomini la società e descriva un annuncio, ad esempio una pubblicazione di risultati, un contratto firmato o un’autorizzazione ottenuta. Domande, anteprime e formulazioni ipotetiche riconosciute dal filtro rimangono nel lettore di notizie. Una notizia recente classificata come rischio per la società esclude il candidato. Il filtro linguistico può scartare annunci rilevanti o interpretare male un titolo.
2. Usa la seduta regolare comunicata dalla fonte e solo minuti completati con prezzo valido. Esclude ingressi negli ultimi 15 minuti. L'ultima barra deve essere terminata da al massimo 90 secondi. Un ritardo dichiarato positivo esclude il titolo. Quando il fornitore omette tale informazione, il controllo si basa sull'orario della barra.
3. Richiede un rialzo di almeno l'1% rispetto all'ultima chiusura di minuto prima della notizia. Il volume medio degli ultimi due minuti dopo la pubblicazione deve essere almeno 1,5 volte quello dei dieci minuti consecutivi prima della notizia. Nella stessa scansione ordina i candidati per rapporto di volume decrescente, poi per rialzo. Queste regole sperimentali misurano una concomitanza e non dimostrano che la notizia abbia causato il movimento.
4. **Avvisi: tutti** invia ogni nuovo segnale idoneo. La stessa azione può generare più segnali per notizie distinte. Una rilettura con lo stesso titolo o link viene deduplicata per simbolo e giorno. Dal pulsante puoi impostare un massimo giornaliero oppure inserire **0** per riceverli tutti. Un eventuale limite vale per i prossimi candidati. Quelli esclusi compaiono come **solo registro**, con il conteggio nel riepilogo. Scegli un segnale nel menu e registra entro tre minuti il prezzo ottenuto sul broker oppure premi **Ignora**. Il monitor segue una posizione manuale alla volta.
5. Avvisa al primo prezzo osservato a +5% o −1% rispetto all'acquisto, oppure cinque minuti prima della fine della sessione. La discesa effettiva può superare la soglia. Se riprendi dopo un'interruzione, controlla il conto. Per una posizione USA compatibile, **Collega Alpaca** consente di leggere anche il denaro IEX tramite credenziali Alpaca Paper ogni cinque secondi circa. Accetta solo quotazioni di età massima 15 secondi e monitora anche le barre indicative. Le credenziali inserite restano nella memoria del processo. In alternativa legge le variabili `APCA_API_KEY_ID` e `APCA_API_SECRET_KEY`. IEX copre una singola sede. Il prezzo disponibile su Trading 212 può differire. [Documentazione Alpaca](https://docs.alpaca.markets/us/reference/stocklatestquotes-1)

## Misurare i risultati

### Grafico nelle notifiche Telegram

Dopo la consegna di un ingresso o di una nuova notizia su una posizione seguita, il bot accoda una foto in risposta al messaggio. Gli avvisi operativi hanno priorità. La linea continua mostra fino a 60 chiusure consecutive a un minuto del titolo nella seduta corrente. Le colonne riportano i volumi. La linea verticale «Notizia» indica l’ora di pubblicazione quando cade nel periodo visibile.

Il monitor prende il minimo e il massimo delle 10–20 chiusure precedenti alle ultime due come supporto e resistenza locali. Verifica se l’ultima chiusura è dentro il range, ne è uscita o vi è rientrata, e confronta i volumi. I tre percorsi tratteggiati illustrano tenuta sopra la resistenza, ritorno nel range e discesa sotto il supporto. Gli estremi usano mezza ampiezza del range come distanza illustrativa. L’orizzonte è di dieci minuti, accorciato a fine seduta. Le traiettorie sono ipotesi e non hanno una probabilità stimata.

Una lacuna interrompe la serie utilizzabile. Con meno di dodici chiusure consecutive o un range piatto il grafico mostra solo lo storico. Se i dati recenti della seduta mancano, Telegram segnala il motivo.

Il monitor cerca segnali dall’apertura della seduta regolare, appena le barre soddisfano i criteri. Per ogni grafico reale confermato da Telegram salva scenario, supporto e resistenza. La verifica avviene sulla chiusura della barra di un minuto che **termina cinque minuti prima della fine della seduta** comunicata dal feed, anche nelle sedute abbreviate. I dieci minuti tratteggiati nel grafico restano un esempio di percorso. Il conteggio misura dove chiude il prezzo alla verifica di seduta.

Sopra la resistenza si realizza lo scenario rialzista, sotto il supporto quello ribassista. I due livelli esatti sono compresi nel range. Il risultato arriva in risposta al grafico e riporta il conteggio della giornata (data locale del monitor), lo storico della chat e la percentuale sui casi verificati. Ogni grafico con un’ipotesi conta una volta, anche per titoli già seguiti. Le simulazioni, le astensioni e i dati mancanti sono esclusi dalla percentuale. Il PC acceso con il monitor aperto permette la consegna durante la seduta. Dopo un riavvio il bot riprende le verifiche pendenti. Se la barra richiesta manca, attende fino a cinque minuti prima di registrare il dato come mancante.

La didascalia indica quale scenario è meglio sostenuto e quale livello lo indebolirebbe. Il bot cerca espressioni italiane e inglesi nel titolo della notizia. Per dare prevalenza a un rialzo o a un ribasso richiede un indizio coerente nel titolo, due chiusure oltre lo stesso livello dopo la pubblicazione e un volume medio di almeno 1,5 volte il riferimento. Per il range richiede due chiusure interne, volume al massimo pari alla media e un titolo senza direzione riconosciuta. Con indizi contrastanti, una notizia ipotetica o dati insufficienti si astiene. La linea dello scenario prevalente appare più spessa. Questa regola sperimentale esprime una preferenza qualitativa e non calcola una probabilità storica.

L’avviso Telegram confronta il prezzo al segnale con l’ultima quotazione disponibile poco prima dell’invio. Un doppio clic sulla riga del **Registro** apre il documento della notizia e il riscontro all’ora di accettazione di Telegram. Con Alpaca collegata e un titolo USA compatibile, il monitor cerca lettera e denaro su IEX. In alternativa mostra un recente scambio o una chiusura di minuto Yahoo con l’orario della fonte. L’ora di lettura sul telefono e il prezzo eseguibile su Trading 212 dipendono dal dispositivo e dal broker.

Se c’è una lettera recente all’accettazione, parte anche una simulazione da quel prezzo che cerca un denaro osservato alla soglia o a fine seduta. Una lacuna di oltre 90 secondi interrompe la prova. Il dettaglio mostra il risultato e i prezzi manuali registrati. In **Importo e costi** inserisci separatamente commissioni e costo cambio totali stimati in euro per calcolare il netto a cambio costante. Lo spread è già incluso nella coppia lettera/denaro.

La colonna **Regola** identifica i segnali prodotti dal filtro iniziale e quelli del filtro **Eventi annunciati**. Il riepilogo valuta il secondo gruppo, conta le prove a obiettivo, in perdita lorda, aperte e incomplete. Quando tutte le prove hanno un esito e un costo impostato, mostra la media in euro dopo i costi per candidato simulato. Ogni simulazione usa separatamente il capitale ipotetico, anche quando più titoli sono seguiti in contemporanea. Anche una giornata di copertura parziale conta come un giorno. Le chiusure di minuto ricevute insieme sono esaminate in ordine temporale. Un salto di minuto nella sequenza rende la prova incompleta.

Il **Registro** conserva i dati in `mercati.sqlite3`. La prova virtuale parte dalla prima chiusura osservata di un minuto iniziato dopo l'avviso e usa gli aggiornamenti successivi per soglie e fine seduta. Registra le interruzioni prolungate come esiti incompleti. Il prezzo simulato è indicativo e i movimenti tra due osservazioni possono sfuggire. Il rendimento manuale usa i prezzi di acquisto e vendita dichiarati. Entrambe le percentuali sono lorde nella valuta del titolo.

**Importo e costi** imposta per i prossimi segnali il capitale ipotetico in euro e una stima del costo totale di andata e ritorno. La stima in euro usa il rendimento lordo simulato moltiplicato per il capitale, meno quel costo, a cambio costante e prima delle imposte. Senza una stima dei costi il campo resta vuoto. Il conteggio dei giorni include anche giornate con scansione parziale. Per valutare una seconda entrata considera anche giornate senza segnale, perdite, risultati incompleti e costi effettivi. La strategia non ha un rendimento storico verificato.

## Modalità precedente per la demo e il CSV di Milano

Apri **Demo e CSV Milano**. Questa finestra conserva le regole della prima bozza. Al primo avvio mostra due titoli inventati. Fai clic su **Avanza demo di 5 minuti** fino alle 09:20, poi su **Registra prezzo di acquisto** e accetta il prezzo fittizio. Avanza fino alle 09:30 per ricevere l'avviso di uscita. **Segna posizione chiusa** termina il monitoraggio.

## Quando arriva un avviso

- **Ingresso da valutare.** Il bot memorizza il massimo delle tre barre complete dalle 09:00 alle 09:15. Dalle 09:20 cerca il primo passaggio da una chiusura pari o inferiore a quel massimo a una chiusura superiore. Servono tutte e tre le barre iniziali e la barra immediatamente precedente. Accetta uno spread massimo dello 0,20% rispetto alla lettera e almeno 1.000 € disponibili alla migliore lettera osservata. A parità di orario sceglie lo spread percentuale più stretto, poi il simbolo in ordine alfabetico.
- **Decisione manuale.** Puoi ignorare il segnale o comprare su Trading 212 e inserire qui il prezzo medio effettivo in euro entro la successiva fine barra. Verifica titolo, valuta e quotazione nell'app del broker. Un segnale ignorato o scaduto consuma l'unico ingresso della giornata. Il programma funziona senza credenziali del broker.
- **Uscita da valutare.** Dopo la conferma il bot confronta il prezzo denaro a fine barra con il prezzo inserito. Avvisa a −1% o +2%, oppure dalle 17:25 per la fine della seduta ordinaria. Un movimento che si esaurisce tra due rilevazioni può passare inosservato. La vendita e il suo prezzo dipendono dall'esecuzione manuale. Puoi registrare la chiusura in qualsiasi momento.
- **Come arriva.** Un avviso porta la finestra in primo piano e attiva il suono di sistema. Tieni il PC acceso, con l'app aperta e l'audio attivo. Un avviso di uscita resta visibile fino alla conferma. Se il flusso si interrompe, controlla il prezzo nell'app del broker. Il promemoria orario continua a funzionare a finestra aperta.

## Collegare prezzi propri

**Apri flusso CSV locale** legge il file indicato e lo ricontrolla ogni quattro secondi. Il progetto include la demo e il lettore. Per gli avvisi di mercato serve una fonte che aggiorni quel file con quotazioni intraday effettivamente in tempo reale. Il bot esamina tutti i simboli presenti. La prima versione assume azioni in EUR, sedute ordinarie di Milano e orologio del PC impostato sull'ora italiana. Per sedute abbreviate occorre adattare l'orario prima dell'uso.

Il produttore del CSV deve pubblicare insieme le barre di tutti i titoli per ogni intervallo, sostituendo il file completo in modo atomico. Conservare almeno la seduta corrente. Usare un identificatore coerente per strumento, preferibilmente simbolo e ISIN. La data indica la **fine** della barra, ora italiana senza offset. I prezzi denaro e lettera e la quantità alla lettera devono essere osservati alla chiusura di quella barra. Esempio di formato con dati inventati:

```csv
fine,simbolo,massimo,ultimo,denaro,lettera,qty_lettera
2026-12-10T09:05:00,ALFA-DEMO,20.02,20.00,19.99,20.01,500
```

Le barre arrivate oltre 75 secondi dopo la chiusura sono escluse dagli avvisi di prezzo. La finestra segnala i problemi di lettura. Il file locale `registro.sqlite3` conserva la fonte scelta, i segnali e le conferme anche dopo un riavvio. La demo conserva tutto in memoria.

Le soglie sono ipotesi da provare. La demo illustra l'interazione e il funzionamento degli avvisi. Per valutare il rendimento servono prezzi storici reali, costi e prezzi effettivamente eseguibili.
