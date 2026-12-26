# Mercati e notizie per operazioni manuali

Fai doppio clic su **Avvia bot.cmd**. Il monitor richiede Internet e Python 3.11 o successivo con Tkinter. Alla prima scansione carica notizie e prezzi senza registrazione. Mostra ora locale, ultima barra e problemi di connessione. Per ricevere avvisi tieni aperta la finestra e il PC acceso. Trading 212 resta il luogo dove verifichi disponibilità dello strumento, quotazione, liquidità e decidi se operare.

## Sempre acceso su un server (senza PC)

Il bot oggi gira su una VM **Google Cloud e2-micro** (regione us-central1, gratuita nella fascia Always Free). I passi qui sotto descrivono Oracle Cloud, ma `installa.sh` funziona su qualsiasi Ubuntu 24.04: con Google si crea la VM e2-micro con Ubuntu 24.04 e disco permanente standard da 30 GB, si aggiunge la chiave SSH nelle impostazioni di sicurezza e si prosegue dal passo 2. Sulle macchine con meno di 2 GB di RAM lo script aggiunge uno swap da 2 GB. La prova gratuita di Google dura 90 giorni: prima della scadenza va attivato l'account completo, altrimenti la VM si ferma.

`servizio.py` esegue lo stesso ciclo del monitor senza finestra: scansioni ogni minuto, regola delle notizie, regola momentum, prove simulate, verifiche, prezzi in diretta, Groq e avvisi Telegram. Al posto dei pulsanti si usano i comandi nella chat del bot:

| Comando | Effetto |
|---|---|
| `/menu` | **dashboard con i pulsanti**: un solo messaggio che si aggiorna sul posto, con stato, segnali (e «Ignora» con conferma), conti, portafogli, statistiche a pagine, riepilogo, trend/notizie/grafico dei titoli del giorno e impostazioni (momentum, limite di avvisi). Acquisti e vendite restano `/compra` e `/vendi`, perché serve il prezzo eseguito |
| `/stato` | ultima scansione, flussi, posizione aperta e impostazioni |
| `/segnali` | segnali di oggi con il loro numero |
| `/compra 12,34 [numero]` | registra l'acquisto fatto sul broker, entro 3 minuti dal segnale |
| `/vendi 12,80` | registra la vendita della posizione aperta |
| `/ignora [numero]` | ignora un segnale da valutare |
| `/trend NVDA` | lettura del trend di uno strumento |
| `/statistiche` | riepilogo delle prove |
| `/momentum on` / `off` | avvisi momentum attivi o solo registro |
| `/limite 5` | massimo di avvisi al giorno (0 = tutti) |
| `/riepilogo` | riepilogo della giornata |
| `/portafoglio` | saldo dei portafogli virtuali |
| `/conto` | conto unico da 1000 € che si reinveste: «primi arrivati», «selettivo» e conti di prova (con l'ETF di riferimento) |
| `/grafico NVDA` | grafico della seduta con la linea dell'ultima notizia (durante la seduta) |
| `/notizie NVDA` | ultimi titoli dello strumento, con tema e giudizio di Groq |

**Allarmi e report automatici.** Il servizio scrive in chat da solo quando:
- per 10 minuti non arriva una scansione riuscita, oppure per 5 scansioni di fila almeno metà delle fonti è in errore. Arriva un solo messaggio per episodio, più uno quando tutto torna regolare;
- sono le 22:30 di un giorno feriale: riepilogo della giornata con segnali per regola, prove concluse, notizie scartate e posizione aperta;
- è sabato alle 10:00: report settimanale con le statistiche complete;
- è domenica alle 10:00: **backup del database** come file compresso nella chat (fino a 45 MB). Per ripristinarlo si decomprime e si sostituisce `tradebot-dati/mercati.sqlite3` a servizio fermo;
- il flusso dei prezzi in diretta resta scollegato per 10 minuti con il mercato USA aperto, oppure (con le chiavi Alpaca) le notizie non sono in diretta da 10 minuti.

Ogni cambio di stato dei flussi è scritto anche nel log («flusso Prezzi · …», «flusso Notizie · …»).

Gli invii programmati sono annotati nel database, così un riavvio non li ripete. Il ciclo di scansione è uno solo (`motore.py`) e lo usano sia il servizio sia la finestra del PC, quindi una modifica alle regole vale per entrambi.

**Notizie Alpaca in tempo reale.** Con le chiavi di un conto **Alpaca Paper** (gratuito) il bot riceve le notizie appena pubblicate, invece di leggere i feed RSS circa ogni minuto, e i prezzi denaro e lettera IEX per le posizioni USA. Il conto Paper non usa denaro vero e il bot non invia ordini. Per attivarle:
1. registrati su [alpaca.markets](https://alpaca.markets) e apri la dashboard del conto **Paper Trading**;
2. nella sezione **API Keys** genera una chiave e copia **Key ID** e **Secret Key** (il segreto si vede una sola volta);
3. sul server incollale in `~/tradebot-dati/tradebot.env` nelle righe `APCA_API_KEY_ID=` e `APCA_API_SECRET_KEY=`;
4. riavvia con `sudo systemctl restart tradebot`. `servizio.py --controlla` verifica che le chiavi siano accettate.

**Depositi SEC 8-K.** Le società USA depositano i fatti rilevanti (risultati, contratti, acquisizioni, dimissioni, fallimenti) con il modulo 8-K, spesso prima che le agenzie li riprendano. La SEC chiede ai programmi automatici un identificativo con nome e indirizzo di contatto e rifiuta gli altri. Per questo la fonte resta spenta finché non imposti `SEC_USER_AGENT` in `tradebot.env`, ad esempio `SEC_USER_AGENT=TradeBot nome@esempio.it`. Ogni deposito diventa un titolo in inglese costruito dagli Item dichiarati, così valgono le stesse regole: Item 2.02 vale come risultati, 1.01 e 2.01 come accordi; bankruptcy, delisting, impairment, non-reliance e dilution valgono come rischio. Il ticker arriva dalla tabella ufficiale CIK → ticker della SEC, letta una volta al giorno.

Il servizio accetta comandi solo dalla chat associata e non invia ordini al broker. Le chiavi arrivano da variabili d'ambiente (`TELEGRAM_TOKEN`, facoltative `GROQ_API_KEY`, `APCA_API_KEY_ID`, `APCA_API_SECRET_KEY`) e non vengono salvate nel database. Il database del server è separato da quello del PC.

### 1. Creare la macchina virtuale

1. Registrati su [cloud.oracle.com](https://cloud.oracle.com). Oracle chiede una carta per la verifica, ma le risorse Always Free non vengono addebitate. Scegli bene la **home region**: non si cambia dopo la registrazione e la disponibilità delle macchine Ampere varia da regione a regione.
2. Vai su **Compute → Instances → Create instance**.
   - **Image**: Canonical Ubuntu 24.04.
   - **Shape**: Ampere `VM.Standard.A1.Flex` con 1 OCPU e 6 GB bastano. Se compare «Out of capacity», riprova più tardi oppure usa `VM.Standard.E2.1.Micro`, anch'essa Always Free.
   - **Networking**: lascia la rete predefinita con indirizzo IP pubblico. Non serve aprire porte oltre a SSH: il bot si collega solo verso l'esterno.
   - **SSH keys**: scegli «Generate a key pair» e scarica la chiave privata.
3. Annota l'**IP pubblico** dell'istanza.

Secondo le regole di Oracle, un'istanza Always Free molto poco usata può essere recuperata dopo un periodo di inattività. Il bot consuma poca CPU. Per evitarlo puoi passare l'account a Pay As You Go: le risorse Always Free restano gratuite. Verifica le condizioni attuali nella documentazione Oracle.

### 2. Installare il bot

Da PowerShell sul PC (sostituisci percorso della chiave e IP):

```powershell
ssh -i C:\percorso\chiave.key ubuntu@IP_PUBBLICO
```

Poi, sulla macchina virtuale:

```bash
git clone https://github.com/KingAlex01/TradeBot.git
bash TradeBot/investimento/deploy/installa.sh
```

Lo script installa Python e le librerie e imposta il fuso orario su Europe/Rome. Crea la cartella dati `~/tradebot-dati` (database, log, backup, chiavi) e registra il servizio `tradebot` con riavvio automatico. Aggiunge anche un backup giornaliero del database alle 23:30, conservato per 14 giorni. Il codice deve essere già su GitHub. Il repository è pubblico, quindi non va mai pubblicato `tradebot.env`, che `.gitignore` esclude.

### 3. Chiavi, verifica e collegamento a Telegram

```bash
nano ~/tradebot-dati/tradebot.env          # incolla TELEGRAM_TOKEN=..., Ctrl+O per salvare, Ctrl+X per uscire
cd ~/TradeBot/investimento
set -a; . ~/tradebot-dati/tradebot.env; set +a
export TRADEBOT_DB=~/tradebot-dati/mercati.sqlite3
.venv/bin/python servizio.py --controlla   # Yahoo, Telegram, librerie
.venv/bin/python servizio.py --collega     # apri il link mostrato e premi Avvia
sudo systemctl start tradebot
```

Puoi usare lo stesso bot Telegram del PC. **Non tenere acceso anche il monitor sul PC con Telegram collegato**, altrimenti ricevi gli avvisi due volte. In alternativa crea un secondo bot con @BotFather per il server.

### 4. Uso quotidiano

- `journalctl -u tradebot -f` mostra il log in diretta. Lo stesso log è in `~/tradebot-dati/servizio.log`.
- `sudo systemctl restart tradebot` riavvia, `sudo systemctl stop tradebot` ferma.
- `bash ~/TradeBot/investimento/deploy/aggiorna.sh` scarica l'ultima versione da GitHub, aggiorna le librerie e riavvia.
- Per scaricare il database sul PC, da PowerShell: `scp -i C:\percorso\chiave.key ubuntu@IP_PUBBLICO:tradebot-dati/mercati.sqlite3 .`
- `python servizio.py --scansione` esegue una sola scansione e stampa il riepilogo. Funziona anche sul PC, per provare.

Yahoo Finance è una fonte pubblica non ufficiale e può limitare le richieste dagli indirizzi dei data center. Se `--controlla` o il log mostrano errori ripetuti di Yahoo, la fonte dei prezzi va sostituita.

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

**Notizie** interroga Federal Reserve, Apple Newsroom, NVIDIA Newsroom, BBC Business, MarketWatch, PR Newswire e i feed Yahoo Finance relativi ai gruppi di azioni. Un doppio clic apre l’articolo letto. Una notizia è collegata a un'azione se il titolo ne cita un nome (colonna alias di `strumenti.csv`) oppure se titolo o testo del feed ne citano il ticker nella forma «(NASDAQ: XYZ)», «NYSE: XYZ», «(BIT: ENI)» o «$XYZ». Con **Collega Alpaca** valgono anche i simboli che Alpaca associa a ogni notizia. Il ticker conta molto per le azioni scoperte dalle classifiche Yahoo, che hanno solo un alias ricavato dal nome. Il confronto usa il ticker senza suffisso di borsa: `ENI.MI` diventa `ENI`, quindi una sigla uguale su borse diverse può dare un collegamento sbagliato. Il monitor cerca il documento ufficiale nei link dei feed, nel testo disponibile degli articoli e nei titoli corrispondenti delle fonti ufficiali. L’avviso indica editore o dominio, feed e ora del titolo. Quando trova un documento riporta il link e, se disponibile, l’ora di pubblicazione dichiarata dalla fonte. La copertura dipende dai documenti e dai metadati disponibili.

Una scansione riparte circa ogni minuto, dopo la conclusione della precedente. La fonte pubblica Yahoo Finance può limitare le richieste, modificare gli endpoint o diffondere prezzi ritardati. Il pannello **Fonti** mostra le letture riuscite e gli errori. Le barre riportano l'ultimo scambio del minuto, nella valuta o unità di quotazione indicata (ad esempio GBp per pence). Prima di inserire un prezzo dal conto controlla che l'unità coincida.

### Lettura del trend

Per ogni azione il monitor calcola una lettura del trend (`trend.py`) usando i dati che scarica già. Nella scheda **Mercati** compaiono tre colonne:

- **Intraday**: ↑, ↓ o →. Confronta l'ultima chiusura con il VWAP della seduta, la media esponenziale a 9 minuti con quella a 21 e la pendenza della media a 21. La freccia ↑ o ↓ richiede che siano tutti concordi. Il VWAP è approssimato con la chiusura di ogni minuto. Servono almeno 21 minuti di seduta.
- **Giornaliero**: il trend di fondo calcolato sulle chiusure giornaliere degli ultimi 12 mesi, esclusa la seduta in corso. È al rialzo se il prezzo sta sopra la media a 50 giorni e questa sopra la media a 200, al ribasso nel caso opposto. Con meno storico usa le medie a 20 e 50 giorni. Lo storico viene letto una volta al giorno. Dopo un errore il monitor riprova dopo 30 minuti e lo segnala nella scheda **Fonti**.
- **Forza relativa**: variazione della seduta del titolo meno quella del suo indice di riferimento, in punti percentuali. L'indice è FTSE MIB per Milano, Euro Stoxx 50 per le altre borse europee e Londra, Nikkei, Hang Seng, Bovespa, ASX o Sensex per le altre borse, S&P 500 per gli USA.

Il **clima di mercato** è favorevole quando l'indice di riferimento è aperto, ha un trend intraday al rialzo ed è in rialzo sulla seduta. È sfavorevole nel caso opposto. Un rialzo del VIX di almeno il 5% nella seduta lo abbassa di un gradino. Il **volume relativo** confronta il volume della seduta con la media di 20 giorni, in proporzione al tempo trascorso. Gli scambi si concentrano di solito all'apertura, quindi nei primi minuti il valore risulta alto.

I quattro elementi (intraday, giornaliero, clima, forza relativa oltre ±0,5 punti) valgono +1, −1 o 0. La somma va da −4 a +4. Con almeno +3 la lettura è **concorde al rialzo**, con −3 o meno **concorde al ribasso**, altrimenti **mista**. La lettura compare nel pannello del segnale, nel dettaglio del **Registro** e nell'avviso Telegram. Viene salvata nella colonna `contesto` di `segnali` e di `snapshot_candidati`. La scheda **Statistiche** raggruppa le prove per lettura. La regola d'ingresso non la usa: prima bisogna misurare quali letture accompagnano davvero le prove migliori. Le soglie sono ipotesi da verificare.

### Regola «Momentum senza notizia»

Una seconda regola (`momentum.py`) cerca rotture di prezzo con volume sulle azioni che negli ultimi 90 minuti non compaiono in alcun titolo riconosciuto. Le azioni nominate in un titolo restano alla regola delle notizie. Usa le chiusure di minuto della seduta regolare, solo al rialzo, con gli stessi controlli di freschezza e senza ingressi negli ultimi 15 minuti. Gli schemi sono tre, in ordine di priorità:

- **Gap confermato**: la prima chiusura è almeno il 3% sopra la chiusura precedente. Tra il 6° e il 60° minuto una chiusura supera il massimo dei primi 5 minuti, con il volume della seduta almeno doppio della media di 20 giorni a quest'ora. Serve lo storico giornaliero.
- **Range d'apertura**: entro le prime due ore una chiusura supera il massimo dei primi 15 minuti. Il volume medio delle ultime due barre deve essere almeno 1,5 volte quello delle 10 precedenti.
- **Nuovo massimo**: dopo 30 minuti una chiusura supera tutte le precedenti della seduta, con volume doppio delle 10 barre precedenti e un rialzo di almeno lo 0,5% in 12 minuti.

La rottura è valida se è avvenuta in una delle ultime due barre e il prezzo è rimasto sopra il livello. Ogni schema richiede consecutive solo le barre che usa. Il monitor registra al massimo un segnale momentum per azione al giorno, con la lettura del trend, una prova simulata con le stesse uscite (+5%, −1%, fine seduta) e lo snapshot delle barre.

Il pulsante **Momentum** sceglie se questi segnali arrivano come avvisi (anche su Telegram) o restano **solo registro**. Il valore predefinito è **solo registro**, perché il primo backtest non ha mostrato un vantaggio (vedi sotto). Con gli avvisi attivi vale anche il massimo giornaliero di **Avvisi**. La scheda **Statistiche** mostra una sezione separata per questa regola, con lo stesso confronto con ingressi a orari fissi.

**Backtest.** `python backtest.py` scarica le barre di 1 minuto delle ultime 8 sedute e lo storico giornaliero delle azioni di `strumenti.csv`. Poi rigioca minuto per minuto la funzione del monitor e confronta ogni segnale con ingressi ogni 5 minuti nella stessa seduta. Con `--simboli NVDA,AAPL` puoi limitare l'elenco, con `--csv file.csv` salvi i singoli segnali. Yahoo salta a volte un minuto anche sui titoli liquidi, quindi il backtest tollera lacune fino a 3 minuti, per il segnale e il controllo allo stesso modo. Il filtro «senza notizia» non viene rigiocato perché lo storico dei titoli non è disponibile. Al primo lancio (8 sedute fino al 17/12/2026, 25 azioni) i segnali sono stati 74 e le prove concluse 62. Rendimento lordo medio −0,14%, cioè 0,25 punti sotto il controllo (IC 95% da −0,48 a −0,02). Il campione è piccolo, ma questa versione della regola non mostra un vantaggio.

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

### Portafogli virtuali

Ogni segnale apre un'operazione finta da **1000 €** al prezzo d'ingresso della prova (chiusura del primo minuto dopo il segnale). La stessa operazione è gestita in parallelo da quattro regole d'uscita (`uscite.py`), così dopo qualche settimana si vede quale funziona meglio sugli stessi ingressi:

- **A · +5% / −1%**: la regola attuale;
- **B · +5% o inversione**: esce a +5% oppure quando il trend intraday si gira al ribasso (prezzo sotto il VWAP, media a 9 minuti sotto quella a 21, media a 21 in calo), non prima di 5 minuti dall'ingresso, con un limite di sicurezza a −2%;
- **C · trailing**: limite iniziale −1,5%. Dopo +2% il limite sale al prezzo d'ingresso, poi segue il massimo a 1,5% di distanza. Nessun obiettivo fisso;
- **D · volatilità**: obiettivo e limite a 2 e 1 volte la volatilità del titolo su 30 minuti.

Tutte escono cinque minuti prima della fine della seduta. Obiettivo e soglia si controllano anche sugli **scambi in diretta** dello stream, tra una chiusura di minuto e l'altra: l'operazione si chiude al prezzo del primo scambio che li tocca, come farebbe un ordine, e il motivo riporta «(scambio)». Inversione, attivazione del trailing e fine seduta restano sulle chiusure di minuto. Il risultato è in euro **dopo i costi stimati**: 0,10% di spread per operazione completa più, per i titoli non in euro, 0,15% di cambio valuta per lato, a cambio costante durante la seduta.

Le operazioni dei segnali avvisati formano il gruppo **avvisi**, che è il saldo che conta. Quelle dei segnali solo registrati (momentum, oltre il limite) formano il gruppo **registro**, che serve ad avere più dati.

Cosa arriva su Telegram:
- un messaggio per ogni chiusura del gruppo avvisi;
- il saldo del giorno nel riepilogo serale;
- `/portafoglio` mostra oggi, mese e totale;
- **il primo del mese alle 9:00** arriva il report del mese precedente, con il grafico del saldo cumulato di ogni regola e il confronto con ingressi a caso negli stessi titoli e giorni.

Lo stesso riepilogo è nella scheda **Statistiche**. Sono numeri simulati: il prezzo eseguibile su Trading 212 può essere diverso.

### Filtro di qualità

Prima di registrare un segnale, di qualsiasi regola, il monitor controlla due cose (`qualita.py`):
- l'ultimo prezzo deve essere almeno **3** nella valuta del titolo;
- il controvalore medio giornaliero (volume medio di 20 giorni per prezzo) deve essere almeno **5 milioni**. Senza storico giornaliero, il controvalore si stima dalla seduta in corso in proporzione al tempo trascorso.

Sui titoli da pochi centesimi o poco scambiati lo spread è ampio, le barre hanno buchi e i risultati simulati non sono credibili. I segnali esclusi compaiono nel log una volta al giorno per titolo («segnale escluso dal filtro di qualità …»).

### Regola «Notizia prima dell'apertura»

Molte notizie (trimestrali, accordi, autorizzazioni) escono prima dell'apertura o dopo la chiusura, e la regola delle notizie in seduta le ignora. Questa regola (`apertura.py`) le valuta all'apertura successiva. Servono:
- un titolo di evento societario uscito nelle 18 ore prima dell'apertura, senza notizie di rischio nello stesso periodo;
- un'apertura almeno il 2% sopra la chiusura precedente;
- tra il 6° e il 60° minuto, una chiusura sopra il massimo dei primi 5 minuti;
- un volume della seduta almeno doppio della media di 20 giorni per quell'ora.

I segnali arrivano come avvisi, con il nome della regola nel messaggio, ed entrano nei portafogli virtuali. Le statistiche sono separate.

### Classificazione delle notizie con Groq

Con la chiave Groq, a ogni scansione i titoli nuovi che nominano un'azione seguita (fino a 15 per richiesta, una richiesta alla volta) vengono classificati da Groq (`classifica.py`): evento concreto o no, direzione per il titolo, rilevanza da 1 a 3, tipo di evento. Il giudizio resta nella tabella `groq_classifiche` e compare negli avvisi d'ingresso e in `/notizie`.

Un titolo che il filtro a parole chiave non riconosce, ma che Groq giudica evento **positivo** con rilevanza almeno media, diventa candidato della regola **«Eventi riconosciuti da Groq»**. Valgono le stesse soglie di prezzo e volume della regola delle notizie, con statistiche separate.

Dopo un errore o una quota esaurita la classificazione riprende dopo 10 minuti. Le risposte fuori schema vengono scartate, e i titoli arrivano al modello come dati da classificare, non come istruzioni.

### Conto unico e punteggio dei segnali

I portafogli virtuali mettono 1000 € su **ogni** segnale: misurano le regole, ma impegnano anche migliaia di euro insieme. Il **conto unico** (`conto.py`) simula invece un capitale vero di **1000 € che si reinveste**:
- ogni ingresso usa **un terzo del valore attuale del conto** (contanti più posizioni ai prezzi correnti): con il conto a 1020 €, la posizione successiva è di 340 €;
- al massimo **3 posizioni** aperte; un segnale che arriva con i posti pieni viene **saltato**, e nessuna posizione viene chiusa per fare posto a un'altra;
- solo i segnali avvisati delle regole sulle notizie, mai il momentum, e niente due posizioni sullo stesso titolo;
- se nella giornata il conto perde il **2%**, niente nuovi ingressi fino al giorno dopo; se guadagna il **5%**, chiude tutte le posizioni al prezzo corrente e si ferma per la giornata;
- ingressi, uscite, scambi in diretta e costi sono quelli dei portafogli. Ci sono 4 conti, uno per regola d'uscita.

La scelta si basa su un'analisi del 20/12/2026 su 89 segnali del backtest e sul giorno reale del 18/12. Dividere il conto in 3-5 posizioni senza cambi dava i risultati più stabili e i cali minori. Cambiare posizione era la politica peggiore, per i costi doppi e le uscite in momenti qualunque. Una sola posizione dipendeva da quale segnale arrivava per primo.

**Punteggio.** Ogni segnale delle regole sulle notizie riceve un punteggio da 0 a 100 (`punteggio.py`), salvato e mostrato nell'avviso. Si basa su:
- regola;
- giudizio di Groq (rilevanza e direzione);
- documento ufficiale;
- rapporto di volume;
- allineamento del trend;
- tempo rimasto nella seduta (togliendo punti se il rialzo è già oltre il 4%).

I pesi sono una stima iniziale da verificare con i dati.

Ogni regola d'uscita ha due versioni del conto:
- **primi arrivati**: entra nell'ordine di arrivo, finché ci sono posti;
- **selettivo**: entra solo con punteggio almeno **65**, così i posti non si riempiono di segnali mediocri, perché non si sa se più tardi ne arriveranno di migliori. Se più segnali arrivano insieme, passa prima il punteggio più alto.

Cosa arriva su Telegram: `/conto` mostra i valori, il riepilogo serale include i conti, e il primo del mese arriva il loro report con il grafico (linee tratteggiate per i selettivi). Un messaggio arriva anche quando un conto si ferma per un limite giornaliero. Nel rigioco del 18/12 il conto «primi arrivati» ha riempito i posti con SOFI, NVDA e AAPL e ha saltato RKLB (punteggio 89); il «selettivo» ha saltato SOFI (59) e preso RKLB. Un giorno solo non basta a dire quale versione renda di più.

### Conti di prova dal 24/12/2026

I conti sopra restano identici fino al report di febbraio, così il confronto non si rompe. Accanto partono, da 1000 € ciascuno, sette conti di prova sugli stessi segnali dei «primi arrivati». Servono a rispondere a tre domande nate dai primi giorni:

- **lo stop a −1% è troppo stretto?** Il 23/12 Seabridge è uscita a −1,16% e ha chiuso la seduta a +2,7%. Il conto **E** usa +5% / −2,5%;
- **conviene tenere i titoli più di un giorno?** Le ricerche sulla deriva dopo i risultati trovano il seguito su più giorni, non in giornata. Il conto **F** tiene la posizione anche di notte, fino a 10 sedute. Parte con un limite a −3%; dopo +3% il limite sale al prezzo d'ingresso e poi segue il massimo a 3% di distanza. Un'apertura sotto il limite chiude al primo prezzo della seduta. Il bot continua a leggere i prezzi dei titoli ancora aperti;
- **i soldi fermi possono rendere?** Con 1-2 segnali al giorno, per gran parte della seduta il conto è in contanti. Per questo ci sono quattro conti:
  - **G** usa 2 posizioni da metà conto invece di 3 da un terzo;
  - **H** è come A, più gli interessi sui contanti al 2,5% annuo, il tasso indicativo di Trading 212 (verifica quello attuale nell'app);
  - **I** è come A, ma ogni mattina all'apertura di Xetra mette nell'ETF i contanti oltre la riserva di un posto. Quando arriva un segnale e mancano contanti vende l'ETF che serve, se Xetra è aperta (9:00–17:30). Dopo la chiusura usa solo i contanti rimasti, altrimenti il segnale salta;
  - **J** è come I, ma ricompra l'ETF solo il primo giorno di borsa della settimana.

**ETF fermo** è il riferimento da battere: 1000 € nell'ETF, senza fare altro.

L'ETF è **Vanguard FTSE All-World UCITS ad accumulazione** su Xetra (`VWCE.DE`, in euro): circa 3.700 società di tutto il mondo in un solo strumento, acquistabile su Trading 212 senza commissioni. Il costo stimato è 0,05% di spread per lato. Il simbolo è in `strumenti.csv` con tipo `etf`, quindi non genera segnali.

Correzione del 24/12: con la regola **D · volatilità**, un ingresso nei primi 15 minuti della seduta non aveva abbastanza barre per misurare la volatilità e l'operazione si chiudeva subito come incompleta (Anthropic il 23/12). Ora i livelli si fissano appena le barre bastano e, fino ad allora, vale solo la fine seduta.

### Perché i segnali sono pochi e universo dinamico

Yahoo Finance fornisce i prezzi delle borse europee e asiatiche con circa **15 minuti di ritardo**. Il monitor scarta i dati in ritardo, quindi su quei titoli la regola delle notizie e il momentum non scattano mai dal vivo. Restano attivi i titoli USA, dalle 15:30 alle 22:00 ora italiana. Per i titoli europei serve una fonte di prezzi in tempo reale. Le opzioni trovate a dicembre 2026, da verificare prima di pagare:
- **EODHD** «All-World Extended», circa 30 €/mese: WebSocket in tempo reale per Milano, Xetra, Parigi, Amsterdam e Londra, ma tramite Cboe Europe. Il prezzo è vicino a quello della borsa principale, il volume no, e non ci sono le aste. Le API REST per l'Europa restano in ritardo;
- **Interactive Brokers**: dati europei aggregati gratuiti per i clienti non professionali, ma serve un conto con almeno 500 USD e il gateway di IBKR sempre acceso;
- **Twelve Data**: da 99 $/mese più un'aggiunta per Cboe Europe.

Finnhub, Alpha Vantage, FMP e Polygon non danno l'Europa in tempo reale, e Trading 212 non ha un'API per le quotazioni.

Le altre cause sono tre: molte notizie (trimestrali, accordi) escono prima dell'apertura o dopo la chiusura, mentre la regola chiede la notizia in seduta; il filtro riconosce come evento solo una parte dei titoli; i titoli USA seguiti erano pochi.

Per allargare il campo, il monitor aggiunge da solo alla scansione i **titoli USA citati in notizie di evento recenti** che non segue ancora: simboli forniti da Alpaca, «(NASDAQ: XYZ)», «$XYZ». Ogni titolo resta seguito per 3 ore, al massimo 20 alla volta. Un simbolo che Yahoo non riconosce viene escluso per il resto della giornata. Il log riporta «universo dinamico · aggiunti …».

### Rigioco delle notizie e regole di uscita

`python rigioca.py` riprende ogni notizia salvata negli snapshot che ha la seduta completa in `barre_giorno`. La ripassa minuto per minuto con la stessa funzione del monitor, provando una griglia di soglie: rialzo minimo dallo 0,5% al 3%, volume da 1,2 a 3 volte. Per ogni combinazione mostra segnali, prove concluse, rendimento medio, quota di vincite e differenza dal controllo (ingressi ogni 5 minuti nella stessa seduta, lontani dalla notizia). Con `--uscite` confronta anche le regole di uscita; con `--db` legge un altro database, per esempio quello scaricato dal server con `scp`.

Le regole di uscita confrontate (`uscite.py`) sono sette: le quattro dei portafogli più due fisse e una a volatilità più ampia. La prova storica dei segnali usa sempre la prima:
- **+5% / −1%** (attuale);
- **+2% / −1%** e **+3% / −1,5%**;
- **volatilità 2σ / 1σ** e **3σ / 1,5σ**: obiettivo e soglia in multipli della volatilità del titolo su 30 minuti, stimata dalle 14 barre prima dell'ingresso. Un titolo calmo ha soglie strette, uno nervoso larghe;
- **+5% o inversione** e **trailing**: le regole B e C dei portafogli virtuali.

In tutti i casi si esce cinque minuti prima della fine della seduta. Anche `backtest.py` mostra ora le cinque uscite per la regola momentum. Al primo confronto (8 sedute fino al 18/12/2026, 69 prove) solo **+2% / −1%** risulta in pari con il controllo (+0,03 punti); le altre restano sotto. Su un campione così piccolo e con molte varianti provate non è una base sufficiente per cambiare la regola: un'uscita diversa va confermata dal vivo, settimane dopo.

### Scheda Statistiche, snapshot e slippage

La scheda **Statistiche** si aggiorna ogni 10 secondi e legge solo dal database. Mostra, per le prove della regola **Eventi annunciati**: numero di prove concluse e incomplete, giorni osservati, rendimento lordo medio e mediano con intervallo al 95%, quota di vincite con intervallo di Wilson, guadagno e perdita medi, profit factor e uscite per tipo. Con i costi impostati in **Importo e costi** aggiunge media e totale netti in euro, massimo drawdown e massime perdite consecutive. Il «ritmo su 21 giorni» è un dato storico del campione, non una previsione. Sotto 100 prove il campione è indicato come insufficiente.

Il monitor salva ogni evento che nomina uno strumento, anche se non diventa un segnale: nella tabella `snapshot_candidati` restano candidati registrati, **solo registro** e **scartati** (con il motivo: rialzo, volume o entrambi sotto soglia). La tabella `barre_giorno` conserva le barre di minuto della seduta di ogni strumento con uno snapshot, aggiornate ogni cinque minuti e salvate per intero a seduta conclusa. Servono a rigiocare le regole offline. I dati non vengono mai cancellati: il database cresce di poche centinaia di KB al giorno.

A seduta conclusa il monitor calcola, per ogni prova conclusa, un controllo: ingressi ogni cinque minuti sullo stesso strumento e nella stessa seduta, esclusa la finestra di un quarto d'ora attorno alla notizia, con le stesse uscite (+5%, −1%, fine seduta). La scheda confronta, coppia per coppia, il segnale con la media di questi ingressi. Se l'intervallo comprende lo zero, il campione non mostra una differenza misurabile.

Lo **slippage reale** usa i prezzi che registri a mano. Confronta l'acquisto con il prezzo al segnale, la lettera alla consegna e l'entrata simulata, la vendita con il denaro all'avviso di uscita, e misura i secondi dal segnale e dalla consegna Telegram all'acquisto. Un valore positivo è un'esecuzione peggiore. Se il costo implicito supera i costi impostati, il netto è ottimistico. Il dettaglio di ogni segnale (doppio clic nel **Registro**) riporta le stesse misure per quell'operazione. Gli errori delle misure finiscono in `monitor.log`, senza fermare le scansioni.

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
