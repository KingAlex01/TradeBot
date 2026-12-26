# Prompt per Amazon Quick (Research)

Allega `RESOCONTO_BOT.md` alla richiesta, poi incolla il testo qui sotto.

---

## Ruolo e contesto

Agisci come ricercatore quantitativo con esperienza in microstruttura dei mercati, studi di evento sulle notizie e valutazione statistica delle strategie di trading. Ti allego il resoconto tecnico del mio bot, **TradeBot**: leggilo per intero prima di cominciare e adatta ogni conclusione a quel sistema.

In breve: il bot genera segnali **intraday, solo al rialzo, su azioni USA**, guidati soprattutto da **notizie societarie** (titoli via Alpaca News, RSS, SEC 8-K, classificati da un LLM). Le condizioni sono un rialzo dopo la notizia e un picco di volume. Non invia ordini: l'esecuzione è **manuale su Trading 212**, con 1–3 minuti di ritardo. Il conto simulato è di **1000 €**, con 1/3 del conto per posizione e al massimo 3 posizioni. I costi stimati sono 0,10% di spread più 0,15% di cambio per lato. I dati sono gratuiti: barre di 1 minuto Yahoo e quotazioni IEX. Le regole sono congelate fino al **1° febbraio 2027**: questa ricerca serve a decidere **cosa provare dopo**, non a cambiare subito le regole.

## Obiettivo

Fai una ricerca approfondita sugli algoritmi e sui metodi statistici usati nel trading che sono **pertinenti a questo bot**. Usa la letteratura accademica (SSRN, arXiv, Journal of Finance, JFE, RFS, Journal of Financial Markets), libri di riferimento e documentazione tecnica seria. Lo scopo è capire:
1. se e dove il bot può avere un vantaggio realistico;
2. quali modifiche hanno le prove migliori;
3. come misurarle senza ingannarci.

## Aree da coprire, in ordine di priorità

**1. Notizie e reazione dei prezzi in giornata**
- Quanto velocemente il prezzo incorpora una notizia societaria (risultati, contratti, autorizzazioni FDA, fusioni, Item dell'8-K)? Che cosa resta da guadagnare con **1–3 minuti di ritardo** e un'esecuzione al dettaglio?
- Dopo un rialzo iniziale con volume, nelle ore successive prevale il **seguito o l'inversione**? Come cambia per capitalizzazione, tipo di notizia, notizie già note o nuove (novelty, staleness) e ora del giorno?
- La deriva dopo i risultati (post-earnings announcement drift) e quella dopo altri eventi: dura ancora oggi, su che orizzonte e con quale ampiezza?
- Le notizie prima dell'apertura e i gap: quando un gap con notizia prosegue e quando si richiude?
- Il ruolo del volume anomalo come conferma: quali soglie e misure usa la letteratura?

**2. Classificazione delle notizie con modelli linguistici**
- Quali prove ci sono che LLM, FinBERT o dizionari (Loughran-McDonald) prevedano i rendimenti dal **solo titolo**? Quale orizzonte e quanto vantaggio dopo i costi?
- Quali tipi di evento hanno il maggiore effetto medio? Come si distinguono annunci concreti da anteprime, voci e comunicati promozionali (frequenti sulle small cap)?
- Rischi da conoscere: look-ahead bias nei modelli addestrati dopo i fatti, duplicati, ritardi delle fonti.

**3. Momentum intraday senza notizia**
- Opening range breakout, gap and go, nuovi massimi con volume relativo, "stocks in play": che cosa dicono gli studi recenti (ad esempio Zarattini, Aziz e Barbon sull'opening range breakout; Gao, Han, Li e Zhou sul momentum intraday di mercato) e in quali condizioni funzionano?
- Il mio backtest dà −0,25 punti rispetto al controllo su 62 prove. Che cosa manca di solito a una regola come la mia: filtri su volume relativo, universo, orario?

**4. Regole d'uscita**
- Che cosa dicono le ricerche sugli stop-loss (ad esempio Kaminski e Lo, "When do stop-loss rules stop losses?"), sui trailing stop, sugli stop basati sulla volatilità o ATR, sulle uscite a tempo e sulla triple-barrier di López de Prado?
- Uno stop a −1% su azioni volatili è sotto il rumore intraday? Come si calibra lo stop sulla volatilità del singolo titolo?
- Tenere la posizione la notte dopo un segnale da notizia: quali rischi e quali rendimenti attesi (gap notturni, rendimento overnight contro intraday)?

**5. Valutazione statistica (la parte più importante)**
- **Quante operazioni servono** per distinguere un vantaggio di +0,2–0,5% per operazione da zero, data la varianza dei rendimenti intraday? Calcola la potenza statistica con formule ed esempi numerici.
- **Test multipli e data snooping:** confronto molte varianti di soglie e uscite. Come correggere: White Reality Check, Hansen SPA, Deflated Sharpe Ratio, probabilità di sovradattamento del backtest (CSCV), Bonferroni o Holm, false discovery rate?
- **Gruppi di controllo:** il mio controllo sono ingressi ogni 5 minuti sullo stesso titolo nello stesso giorno. È un buon disegno? Esistono alternative migliori (ingressi casuali, abbinamento per volatilità e orario, permutazioni)?
- Bootstrap per dati dipendenti (block bootstrap), intervalli per il profit factor, test appaiati, analisi sequenziale (SPRT) per decidere prima senza gonfiare gli errori.
- Walk-forward, separazione tra campione di sviluppo e di verifica, errori tipici: survivorship, look-ahead, simulare il prezzo di chiusura di minuto invece del prezzo eseguibile.

**6. Punteggio e selezione dei segnali**
- Meta-labeling (López de Prado): un secondo modello che decide se seguire un segnale. È adatto con **200–300 esiti**?
- Modelli adatti a pochi dati (regressione logistica regolarizzata, alberi poco profondi, modelli bayesiani gerarchici) e la verifica della calibrazione.
- Con capitale limitato e segnali che arrivano uno alla volta, conviene una soglia fissa di punteggio, una soglia che cambia nel corso della giornata (problemi di arresto ottimale, "secretary problem") o semplicemente il primo arrivato?

**7. Gestione del capitale e del rischio**
- Kelly frazionario e frazione fissa con un vantaggio incerto: come si stima la frazione quando l'edge non è ancora dimostrato?
- Effetto dei limiti giornalieri (−2% stop, +5% blocco) sul rendimento atteso e sulla varianza: aiutano o tagliano le code positive?
- Numero ottimale di posizioni contemporanee con correlazioni intraday elevate.
- Parcheggiare i contanti fermi in un ETF globale (VWCE) contro tenerli in contanti remunerati: costi, rischio e vantaggio atteso su un conto da 1000 €.

**8. Contesto di mercato e regimi**
- Filtri come VIX, trend dell'indice, forza relativa, ampiezza del mercato: migliorano davvero le strategie sulle notizie e sul momentum intraday, o sono sovradattamento?

**9. Dati ed esecuzione**
- Distorsioni dovute a barre di 1 minuto con lacune (Yahoo), quotazioni IEX di una sola sede e prezzi europei ritardati.
- Stima realistica dello slippage per ordini al dettaglio a mercato su titoli che si muovono su una notizia. Il payment for order flow e l'esecuzione di Trading 212 contano?
- Fonti gratuite o economiche di notizie e prezzi in tempo reale, inclusa l'Europa, aggiornate a fine 2026.

## Regole per la ricerca

- **Cita ogni affermazione** con autori, anno, titolo e link (DOI, SSRN o arXiv). Non inventare fonti: se non trovi una prova, scrivilo.
- Distingui tra **studi peer-reviewed**, working paper e articoli divulgativi o di trader. Indica campione, periodo e mercato di ogni studio. Segnala quando un risultato riguarda solo il passato, perché molte anomalie si riducono dopo la pubblicazione.
- Riporta le **dimensioni degli effetti** in numeri (punti base per operazione, Sharpe, quota di vincite) e confrontale con i miei costi (circa 0,4% per operazione completa sui titoli USA, cambio compreso).
- Sii scettico: se la conclusione più probabile è che una regola non abbia vantaggio per un operatore al dettaglio con esecuzione manuale, dillo chiaramente.
- Considera i vincoli: nessun ordine automatico, 1–3 minuti di ritardo, 1000 € di capitale, solo posizioni al rialzo, dati gratuiti, VM da 1 GB, Python.

## Formato della risposta

Scrivi in **italiano** e lascia in inglese i termini tecnici più comuni.

1. **Sintesi** (massimo una pagina): le 5 conclusioni più importanti per TradeBot.
2. **Per ogni area:** cosa dice la letteratura, quanto sono solide le prove, se e come si applica al mio bot (compatibile, da adattare o non applicabile) e perché.
3. **Tabella delle ipotesi da provare dopo il 1° febbraio 2027**, ordinate per rapporto tra beneficio atteso e sforzo. Colonne: ipotesi, modifica concreta con i parametri, fonte, dati necessari, test statistico, numero minimo di operazioni, rischio di sovradattamento.
4. **Protocollo di valutazione consigliato:** come confrontare in modo onesto le regole e i conti paralleli che ho già (uscite A–F, conti «primi arrivati» e «selettivo», conti G–J contro l'ETF fermo), con le correzioni per i test multipli.
5. **Cose da smettere di fare o da non provare**, con le motivazioni.
6. **Bibliografia** con link.
