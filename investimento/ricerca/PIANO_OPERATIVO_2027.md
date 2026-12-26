# TradeBot – Piano operativo 2027

*Dal rapporto di ricerca a cose da implementare in Python. Redatto il 26/12/2026.*

**Come leggere le fonti.** Ogni fonte è etichettata così:
- **[PR]** peer-reviewed;
- **[WP]** working paper;
- **[DOC]** documentazione ufficiale di un fornitore;
- **[DIV]** fonte divulgativa o commerciale.

I numeri segnati **(calcolo mio)** sono calcoli di questo piano, non risultati pubblicati.

**Schema del bot.** Le tabelle nuove si agganciano a quelle esistenti, verificate nel codice:
- `segnali(id, segnale, fine, pubblicata, ora_originale, entrata, uscita, …)`, con tempi in epoch;
- `riscontri_avviso(segnale_id, tipo, denaro, lettera, …)`;
- `snapshot_candidati(…, pubblicata, creato, ritardo, …)`;
- `barre_giorno(giorno, simbolo, barre)`, con barre in JSON `[t, p, v]`: **un solo prezzo per minuto, niente massimo e minimo**;
- `groq_classifiche(titolo, simbolo, quando, evento, direzione, rilevanza, tipo)`;
- `controllo_segnali(segnale_id, n, media)`.

---

## 1. Verifiche puntuali

### 1a) Conto multivaluta di Trading 212 per un residente in Italia

| Domanda | Risposta | Fonte |
|---|---|---|
| Quale società serve l'Italia | **Trading 212 Markets Ltd** (Cipro, CySEC). L'Italia è nell'elenco di questa società, non in quello di Trading 212 EU GmbH | [DOC] [Trading 212 – What are the supported countries?](https://helpcentre.trading212.com/hc/en-us/articles/12933782261917-What-are-the-supported-countries), letto il 26/12/2026 |
| Il conto Invest è multivaluta e tiene USD | Sì: il conto Invest è multivaluta; la pagina italiana elenca USD tra le valute. Il centro assistenza avverte però che **le valute disponibili possono variare con il Paese di residenza**: va controllato nell'app | [DOC] [Trading 212 – Account multivaluta (IT)](https://www.trading212.com/it/multi-currency); [DOC] [What is a multi-currency account?](https://helpcentre.trading212.com/hc/en-us/articles/11669719976093-What-is-a-multi-currency-account), 26/12/2026 |
| Quanto costa convertire EUR in USD | **0,15%** sulla conversione, al tasso interbancario in tempo reale, anche nel fine settimana; mai più dello 0,15%. Su 1000 € sono 1,50 € a conversione (calcolo mio). Limite di 100 conversioni ogni 24 ore | Stesse due fonti |
| Si evita lo 0,15% comprando e vendendo in USD | **Sì.** Scegliendo nell'ordine la valuta dello strumento non si paga la commissione di cambio, né all'acquisto né alla vendita. Si può impostare l'USD come valuta predefinita degli ordini. Un ordine usa una sola valuta | Stesse due fonti; [DOC] [Can I choose the currency in which to buy/sell assets?](https://helpcentre.trading212.com/hc/en-us/articles/34159237080861-Can-I-choose-the-currency-in-which-to-buy-sell-assets-for-Invest-accounts) |
| Eccezioni | I Pie usano solo la valuta principale e pagano lo 0,15%. Dividendi e operazioni societarie arrivano nella valuta principale e sono esenti dalla commissione. Valore del conto ed estratti sono nella valuta principale | [DOC] [What is a multi-currency account?](https://helpcentre.trading212.com/hc/en-us/articles/11669719976093-What-is-a-multi-currency-account) |

**Conseguenza per i costi (calcolo mio).** Con i dollari già sul conto, il costo di un'operazione completa scende da circa 40 bps a circa 10 bps di spread stimato. Restano due voci: lo 0,15% una tantum all'ingresso e all'eventuale uscita del capitale, e il **rischio di cambio EUR/USD** sui dollari fermi, che il conto simulato oggi non modella.

Nel bot vanno aggiunti due parametri: `fx_per_lato` (0,0015 → 0 se si opera in USD) e `fx_esposizione` (valore in EUR dei dollari fermi). Il campione di verifica resta però confrontabile: d_i è una differenza appaiata e non contiene i costi.

### 1b) Interessi sui contanti in EUR per un cliente italiano e tassazione

| Domanda | Risposta | Fonte |
|---|---|---|
| Tasso EUR per Trading 212 Markets Ltd | **Fonte primaria non raggiungibile:** la pagina «Terms and Fees» non si è aperta. Secondo una fonte divulgativa, Markets Ltd ha portato il tasso EUR **dal 2,50% al 2,75%** dopo l'aumento BCE del 23/12/2026; il tetto di 100.000 € vale per EU GmbH, non per Markets Ltd. Un'altra fonte divulgativa riportava il 2,50% al 02/12/2026 | [DIV] [EU Personal Finance](https://www.eupersonalfinance.eu/articles/trading-212-eur-interest), 23/12/2026; [DIV] [Investing in the Web](https://investingintheweb.com/brokers/trading-212-interest-on-cash/), 14/12/2026 |
| Come verificarlo | Il tasso effettivo è nella scheda «Interest on cash» dell'app. Il tasso pubblicato vale per i nuovi clienti; per quelli esistenti può essere diverso | [DOC] [Trading 212 – interest on cash](https://www.trading212.com/interest-on-cash); [DOC] [Help Centre](https://helpcentre.trading212.com/hc/en-us/articles/15475153380637-How-can-I-start-earning-interest-on-my-cash) |
| Dove sono i contanti | In fondi monetari qualificati (QMMF) e banche. La quota nei QMMF è un investimento, non un deposito, e può perdere valore | [DOC] [Trading 212 – interest on cash](https://www.trading212.com/interest-on-cash) |
| Tassazione in Italia | Gli interessi sono **redditi di capitale di fonte estera**, nel **quadro RM** con imposta del **26%**, convertiti in euro. Trading 212 non è sostituto d'imposta: si dichiarano anche se sono pochi euro. Il conto va nel **quadro RW**, con **IVAFE dello 0,2%** l'anno | [DIV] [Tasse Trading – Trading 212](https://www.tassetrading.it/trading212/), servizio professionale, aggiornata a novembre 2026. L'Agenzia delle Entrate conferma che nel quadro RM vanno i redditi di capitale percepiti all'estero: [DOC] [Agenzia Entrate – Quadro RM](https://infoprecompilata.agenziaentrate.gov.it/portale/quadro-rm1). L'aliquota del 26% non l'ho letta su una fonte normativa primaria |

**Per il conto H (calcolo mio).** Usare il 2,75% lordo dal 23/12/2026, cioè circa 2,0% netto dopo il 26%, finché non si legge il tasso nell'app. Va ricordato che, se si tengono i dollari sul conto per evitare il cambio, i contanti in USD maturano il tasso USD. Che l'USD dia diritto a interessi per un cliente di Markets Ltd **non l'ho verificato**: il centro assistenza dice che l'idoneità agli interessi può essere diversa da quella a detenere la valuta.

### 1c) Ritardi di Benzinga (Alpaca News) e dei feed RSS

| Domanda | Risposta | Fonte |
|---|---|---|
| Ritardo misurato di Benzinga rispetto al comunicato originale | **Non trovato.** Nessuno studio né misura pubblicata | — |
| Cosa dice la documentazione | Il campo di pubblicazione di Benzinga indica quando **Benzinga** ha pubblicato la notizia, non quando è uscito il comunicato. Non esiste un campo con l'ora originale. Un comunicato serale può arrivare la mattina dopo con un titolo che inizia con «Reported Earlier». Nell'esempio della documentazione: comunicato alle 00:46 UTC, notizia Benzinga alle 07:03:56 UTC. È un caso singolo, non una misura | [DOC] [Massive – What does Massive's Benzinga News feed contain?](https://massive.com/knowledge-base/article/what-does-massives-benzinga-news-feed-contain), 06/12/2026 |
| Campi disponibili su Alpaca | `created_at` e `updated_at`, in formato RFC-3339 | [DOC] [Alpaca – Real-time News](https://docs.alpaca.markets/us/docs/streaming-real-time-news) |
| Ritardo misurato dei feed RSS di PR Newswire, MarketWatch e Yahoo | **Non trovato** | — |
| Dato vicino, non RSS | Su EDGAR, tra accettazione e pubblicazione sul sito SEC passano in media 40 secondi (mediana 36) | [WP] [Rogers, Skinner, Zechman – Run EDGAR Run](https://www.wsj.com/public/resources/documents/1029sechft.pdf) |

Il ritardo non c'è in letteratura e quindi va misurato. La specifica è in 3e. La tabella `segnali` ha già `ora_originale` e `pubblicata`, che sono la base della misura.

---
## 2. Documento di pre-registrazione

Il testo completo, pronto da congelare, è nel file separato **`PREREGISTRAZIONE_2027.md`**, salvato nella stessa cartella. Qui ci sono i punti principali e le fonti dei metodi.

- **Ipotesi primaria.** Conto «primi arrivati», uscita A, ingresso alla lettera IEX a t₀+120 s, uscita al denaro a innesco+120 s. H1: media di d_i = r_segnale − media(r_controllo) > 0.
- **Unità:** la seduta. **Test:** Z con errore standard raggruppato per seduta.
- **α = 0,05 unilaterale:** 0,045 al test sequenziale a gruppi, spesa O'Brien-Fleming secondo Lan-DeMets ([PR] [Lan & DeMets 1983](https://eclass.uoa.gr/modules/document/file.php/MATH301/PracticalSession3/Lan_DeMets_1983.pdf)); 0,005 all'e-process ([PR] [Waudby-Smith & Ramdas, JRSS-B](https://arxiv.org/abs/2010.09686); [PR] [Ramdas et al., Statistical Science 2023](https://arxiv.org/abs/2210.01948)).
- **Numero di prove.** Potenza 80% per δ = +0,20 punti con σ_d = 0,92% → circa 161 prove (calcolo mio). Il piano prevede **N_max = 200**, con un solo ricalcolo in cieco a 50 prove, dentro [200, 300].
- **Analisi** a t = 0,50 / 0,75 / 1,00. Soglie su Z: **2,605 / 2,071 / 1,766** (calcolo mio, Monte Carlo 4·10⁶). Futilità non vincolante a 0,75 se μ̂ ≤ 0. Scadenza: 31/12/2027.
- **Famiglie secondarie.**
  - Uscite A–F più Z contro il controllo: Romano-Wolf StepM ([PR] [Romano & Wolf 2005](https://www.econometricsociety.org/publications/econometrica/browse/2005/07/01/stepwise-multiple-testing-formalized-data-snooping)), con Holm come verifica.
  - «La migliore batte A»: Hansen SPA ([PR] [Hansen 2005](https://www.tandfonline.com/doi/abs/10.1198/073500105000000063)).
  - Selettivo contro primi arrivati: un test singolo.
  - Conti G–J contro ETF: Holm, solo descrittivi.
  - Esplorative: BH-FDR q = 0,10 e Deflated Sharpe ([PR] [Bailey & López de Prado 2014](https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf)).
- **«Nessuna conclusione».** Nessun rifiuto all'analisi finale, con un IC al 90% che contiene sia 0 sia +0,10 punti. Non si estende il campione: serve una nuova pre-registrazione.

**Perché un'ipotesi primaria sola.** Ogni prova in più consumata dopo aver visto i dati non è più fuori campione ([PR] [Harvey & Liu 2015](https://people.duke.edu/~charvey/Research/Published_Papers/P120_Backtesting.PDF)). Per lo stesso motivo il Deflated Sharpe ha bisogno del numero di prove effettivamente tentate ([PR] [Bailey & López de Prado 2014](https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf)). Il registro delle prove (tabella `registro_prove` in 3f) serve a questo.

---
## 3. Misure da aggiungere ora (solo registro)

Regole comuni a tutte le misure:
- tempi in **epoch REAL in UTC**, come nel resto del database;
- ogni misura ha un campo `flag` con i casi limite, da non lasciare mai vuoto (stringa vuota = nessun problema);
- **nessuna misura cambia un avviso o una regola** fino alla fine del campione di verifica.

Le barre salvate hanno un solo prezzo per minuto. Gli stop di queste misure si controllano quindi sulla **chiusura della barra di 1 minuto**: è più vicino a un'uscita manuale di uno stop sul singolo scambio. L'idea che confermare lo stop su una chiusura riduca le uscite per rumore viene da una sintesi divulgativa di Lo e Remorov ([DIV] [Paperswithbacktest](https://paperswithbacktest.com/strategies/stop-loss-strategies-with-serial-correlation-regime-switching-and-transactions-costs)). Lì riguarda dati giornalieri, quindi qui è un'ipotesi.

### 3a) Uscita Z: solo a tempo, con stop d'emergenza sulla volatilità della seduta residua

**Definizione.**
1. Ingresso come in 3b, al prezzo P_e e all'istante t_e.
2. Uscita a **T_fine − 5 min** (T_fine = chiusura della seduta dal calendario NYSE, comprese le mezze sedute), al denaro IEX come in 3b.
3. Nessun obiettivo di guadagno.
4. **Stimatore della volatilità a 1 minuto**, fissato all'ingresso e mai aggiornato:
   - prendo le barre della seduta da 09:30 ET a t_e, con timestamp t_j e prezzo p_j;
   - per ogni coppia di barre consecutive disponibili, g_j = (t_j − t_{j−1}) / 60 minuti e r_j = ln(p_j / p_{j−1}) / √g_j (normalizzo i salti dovuti a minuti mancanti); scarto le coppie con g_j > 10;
   - salto i primi 5 minuti di seduta (asta d'apertura e salto overnight);
   - **σ̂₁ = √( (1/n) Σ r_j² )** se n ≥ 20, con fonte `rv`;
   - se n < 20: σ̂₁ = (ATR14 / chiusura precedente) / √390, con fonte `atr`. Include il movimento notturno, quindi è prudente.
5. **Volatilità della seduta residua:** M = minuti da t_e a T_fine − 5, σ_res = σ̂₁ · √M.
6. **Stop d'emergenza:** L = P_e · exp(−k · σ_res), con **k = 3**. La distanza dello stop è comunque:
   - almeno **2 × costo dell'operazione completa** (0,80% con i costi attuali, 0,20% con i dollari sul conto). È la regola di Krueger, che chiede un rischio iniziale almeno doppio del costo ([DIV] [Krueger 2026](https://www.mql5.com/en/blogs/post/776235));
   - al massimo il 15% (calcolo mio, per evitare valori assurdi).
7. **Innesco:** la prima chiusura di barra ≤ L. L'uscita è al denaro a t_innesco + 120 s.

**Perché.** Senza vantaggio d'ingresso, nessuna combinazione di obiettivo e stop crea rendimento ([PR] [Kaminski & Lo 2014](https://dspace.mit.edu/bitstream/handle/1721.1/114876/Lo_When%20Do%20Stop-Loss.pdf)). Z misura quanto valgono gli ingressi da soli, e A–F vanno confrontate con Z.

**Tabella SQLite.**
```sql
CREATE TABLE IF NOT EXISTS uscita_z (
  segnale_id   INTEGER NOT NULL,           -- segnali.id
  ruolo        TEXT    NOT NULL CHECK (ruolo IN ('segnale','controllo')),
  t_ingresso   REAL    NOT NULL,           -- per il controllo: istante dell'ingresso di controllo
  p_ingresso   REAL,
  sigma_1m     REAL,  sigma_fonte TEXT CHECK (sigma_fonte IN ('rv','atr')), n_ret INTEGER,
  minuti_resid INTEGER, sigma_res REAL, k REAL DEFAULT 3.0,
  stop_livello REAL,  stop_dist REAL,      -- frazione, es. 0.126
  esito        TEXT CHECK (esito IN ('tempo','stop','sospensione','buco_dati')),
  t_innesco    REAL,  t_uscita REAL, p_uscita REAL,
  r_lordo      REAL,  r_netto REAL,
  flag         TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (segnale_id, ruolo, t_ingresso));
```

**Casi limite.**
- **Barra mancante all'uscita:** uso l'ultima chiusura con età ≤ 5 minuti, altrimenti l'ultimo scambio dal WebSocket (flag `uscita_ws`); se manca tutto, la prova è `buco_dati`.
- **Mezza seduta** (per esempio venerdì dopo il Ringraziamento): T_fine dal calendario, mai fisso alle 16:00.
- **Sospensione** delle contrattazioni: niente quote per più di 5 minuti durante la tenuta. L'uscita è alla prima quota valida dopo la riapertura (flag `halt`).
- **σ̂₁ = 0** (titolo fermo): uso il fallback `atr`.

**Esempio (calcolo mio).** P_e = 50,00 $, σ̂₁ = 0,25% (circa 4,9% al giorno), ingresso alle 10:30 ET, M = 325 min:
σ_res = 0,25% · √325 = 4,51%; L = 50 · e^(−0,135) = **43,68 $**, cioè il 12,6% sotto.
Su un titolo calmo (σ̂₁ = 0,08%, M = 60) la distanza 3σ sarebbe 1,84%: sopra il minimo dello 0,80%, quindi resta 1,84%.

### 3b) Ingresso realistico alla lettera IEX a t+2 minuti

**Definizione.**
- t₀ = istante di **invio** dell'avviso su Telegram (non quello di rilevazione); t* = t₀ + 120 s.
- **Quota valida:** l'ultima quota IEX con timestamp ≤ t* e:
  - età t* − ts_quota ≤ **15 s**;
  - denaro > 0, lettera ≥ denaro;
  - spread relativo ≤ 2% (soglia mia di sanità).
- **Prezzo d'ingresso** = lettera della quota valida (fonte `ask`).
- **Se non c'è una quota valida:**
  1. prima quota valida in (t*, t* + 30 s] → fonte `ask_avanti`;
  2. altrimenti chiusura della barra di 1 minuto che contiene t*, più metà dello spread mediano IEX delle ultime 30 quote valide del titolo, o 10 bps se non ce ne sono → fonte `barra_spread`;
  3. altrimenti **non eseguibile** (criterio di esclusione P7.1).
- **Uscite:** stesse regole al **denaro**, con t* = innesco + 120 s.
- **Controllo:** stessa regola, con t₀ = istante dell'ingresso di controllo.

**Da dove prendere le quote.** Il piano gratuito di Alpaca dà il tempo reale solo da IEX, con al massimo 30 simboli in streaming; i dati storici sono disponibili esclusi gli ultimi 15 minuti ([DOC] [Alpaca – About Market Data API](https://docs.alpaca.markets/us/docs/about-market-data-api)). Le quote dei segnali si salvano dal vivo: alla consegna dell'avviso il bot si iscrive al simbolo. Quelle del controllo si scaricano a fine seduta dallo storico IEX, una richiesta per finestra [t* − 15 s, t* + 30 s], dentro il limite di 200 chiamate al minuto.

IEX pesa circa il 4–5% del volume USA ([DOC] [IEX](https://www.iex.io/article/iex-market-share-growth)), mentre Trading 212 esegue sul prezzo della borsa di riferimento ([DOC] [Order Execution Policy](https://www.trading212.com/legal-documentation/cy/common/Order-Execution-Policy_EN.pdf)). La lettera IEX è quindi un'approssimazione, e lo slippage reale va misurato a parte (indicatore 4 della dashboard).

**Tabella SQLite.**
```sql
CREATE TABLE IF NOT EXISTS prezzo_realistico (
  segnale_id INTEGER NOT NULL,
  ruolo      TEXT NOT NULL CHECK (ruolo IN ('segnale','controllo')),
  lato       TEXT NOT NULL CHECK (lato IN ('ingresso','uscita')),
  uscita     TEXT NOT NULL DEFAULT 'A',     -- codice uscita A..F, Z
  t0 REAL NOT NULL, t_obiettivo REAL NOT NULL,
  ts_quota REAL, eta_s REAL, denaro REAL, lettera REAL, spread_rel REAL,
  prezzo REAL,
  fonte TEXT CHECK (fonte IN ('ask','bid','ask_avanti','bid_avanti','barra_spread','non_eseguibile')),
  chiusura_barra REAL,                       -- per confronto con il prezzo simulato attuale
  flag TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (segnale_id, ruolo, lato, uscita, t0));
CREATE INDEX IF NOT EXISTS ix_pr_fonte ON prezzo_realistico(fonte);
```

**Esempio (numeri ipotetici).** Avviso alle 14:42:10 ET, t* = 14:44:10. Quota alle 14:44:02 (età 8 s): denaro 20,10, lettera 20,14 → ingresso **20,14 $**. La chiusura del minuto 14:43 era 20,08: l'ingresso realistico costa **29,9 bps** in più di quello simulato oggi (calcolo mio). Se la quota avesse avuto 18 s, avrei cercato fino alle 14:44:40; senza quote, 20,08 + metà spread mediano.

### 3c) Punteggio di freschezza o ristampa della notizia

**Basi in letteratura.**
- Tetlock definisce la **staleness** come la similarità di Jaccard media della notizia con le **10 precedenti sulla stessa società**, su parole singole e su coppie di parole, dopo aver tolto parole comuni e numeri e ridotto le parole alla radice ([PR] [Tetlock 2011, RFS](https://business.columbia.edu/sites/default/files-efs/pubfiles/3099/Tetlock%20Fit%20to%20Reprint%2010%2010.pdf)). Lui lavora su articoli interi (almeno 50 parole, mediana di staleness 9,6%), quindi **le sue soglie assolute non valgono per i titoli**: si usano i decili della distribuzione del bot.
- Lopez-Lira e Tang tolgono i titoli successivi con similarità > **0,6** per la stessa società nello stesso giorno (Damerau-Levenshtein ristretta), e usano il filtro di novità RavenPack a **90 giorni** ([WP] [Lopez-Lira & Tang 2026](https://arxiv.org/html/2304.07619v6)).

**Definizione (adatta a 1 GB di RAM, solo libreria standard e numpy).**
1. **Normalizzazione del titolo:**
   - tolgo nome della società, ticker e tag di borsa (stessa lista dell'anonimizzazione al punto 5);
   - minuscole; tolgo la punteggiatura;
   - numeri con unità ridotti a una forma unica (`$2.1 billion` e `$2.1B` → `2.1b`);
   - tolgo una lista di parole comuni e di nomi di fonti (reuters, benzinga, prnewswire…);
   - stemming leggero solo sui suffissi `-s, -es, -ed, -ing, -ly`. È un'approssimazione mia dello stemmer di Tetlock.
2. **Insiemi:** U = parole uniche, B = coppie di parole adiacenti.
3. **Stale1, Stale2** = media della Jaccard (su U e su B) con le ultime **10** notizie dello stesso ticker; se ce ne sono meno di 10, media su quelle disponibili e flag `k<10`.
4. **dup_giorno** = 1 se il rapporto `difflib.SequenceMatcher` con un titolo dello stesso ticker e della stessa data ET è > **0,6**. È un'approssimazione della Damerau-Levenshtein, flag `approx_dl`.
5. **novita_90** = 1 se negli ultimi 90 giorni non c'è un titolo dello stesso ticker con Jaccard su B ≥ 0,5. La soglia 0,5 è mia e va dichiarata come tale.
6. **Doppioni tra fonti senza ticker** (RSS): MinHash con 64 funzioni hash sulle coppie di parole e LSH a 16 bande × 4 righe. Il costo è 64 × 8 byte = 512 byte per titolo: circa 5 MB per 10.000 titoli (calcolo mio).

**Uso.** Solo registro, analizzato per decili nella famiglia S4. Le soglie dei decili si fissano sul campione di sviluppo e si congelano.

```sql
CREATE TABLE IF NOT EXISTS freschezza (
  titolo_chiave TEXT NOT NULL,            -- classifica.chiave_titolo(titolo)
  simbolo       TEXT NOT NULL,
  t_fonte REAL, t_ricevuto REAL, fonte TEXT,
  norm TEXT, n_parole INTEGER,
  stale1 REAL, stale2 REAL, k_prec INTEGER,
  dup_giorno INTEGER, sim_giorno_max REAL,
  novita_90 INTEGER, giorni_da_simile REAL,
  minhash BLOB,                           -- 64 x uint64
  aggiornata INTEGER DEFAULT 0,           -- 1 se updated_at > created_at
  flag TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (titolo_chiave, simbolo));
```

**Casi limite.**
- Titolo con meno di 4 parole dopo la normalizzazione → punteggi NULL, flag `corto`.
- Più ticker nello stesso titolo → una riga per ticker.
- Notizia aggiornata (`updated_at` > `created_at`) → si tiene la prima versione per la staleness e si segna `aggiornata`.
- Finestre temporali calcolate su `t_fonte`; se manca, su `t_ricevuto` con flag.

**Esempio (calcolo mio).** Dopo la normalizzazione:
- A = «win 2.1b navy contract drone system»
- B = «win 2.1b navy drone system contract»

Jaccard su U = 6/6 = **1,00**; su B = 3/7 = **0,43**; rapporto difflib = **0,74** (> 0,6 → `dup_giorno` = 1).
Con C = «navy drone program review delay»: Jaccard su U = 0,22, su B = 0,00.

### 3d) Autocorrelazione dei rendimenti a 1, 5 e 15 minuti nelle 2 ore dopo il segnale

**Perché.** Uno stop aggiunge valore solo se i rendimenti persistono (autocorrelazione positiva); se tornano indietro, toglie valore ([PR] [Kaminski & Lo 2014](https://dspace.mit.edu/bitstream/handle/1721.1/114876/Lo_When%20Do%20Stop-Loss.pdf)).

**Definizione.**
- **Finestra:** [t_e, min(t_e + 120 min, T_fine − 5 min)].
- **Griglia** a passo h ∈ {1, 5, 15} minuti, rendimenti non sovrapposti r_k = ln(P_k / P_{k−1}).
- **Prezzo:** il **punto medio della quota IEX** se c'è una quota con età ≤ 15 s; altrimenti la chiusura della barra, con flag. Le chiusure da scambi creano un'autocorrelazione negativa artificiale (bid-ask bounce), già documentata come causa dell'inversione di brevissimo periodo ([PR] [Heston, Korajczyk, Sadka 2010](https://arxiv.org/pdf/1005.3535)).
- **Punto mancante:** uso l'ultimo prezzo disponibile con età ≤ 2 minuti; altrimenti il rendimento è NULL e le coppie che lo contengono si scartano.
- **Stimatore aggregato** su tutte le prove (senza togliere la media, che a questi orizzonti è circa zero; togliere la media per prova con 8 punti introdurrebbe una distorsione di circa −1/n):
  ρ̂(h) = Σ_i Σ_k r_{i,k} · r_{i,k−1} / Σ_i Σ_k r_{i,k}²
- **Intervallo:** bootstrap per seduta. Ricampiono le sedute e ricalcolo il rapporto delle somme; 2000 repliche, percentili 2,5–97,5.
- **Stesso calcolo sugli ingressi di controllo**: si confronta ρ̂_segnale − ρ̂_controllo.
- Punti per prova: 120 per h = 1, 24 per h = 5, 8 per h = 15. A 15 minuti la misura è molto rumorosa: serve **almeno 100 prove**.

```sql
CREATE TABLE IF NOT EXISTS autocorr_prova (
  segnale_id INTEGER NOT NULL, ruolo TEXT NOT NULL, t_ingresso REAL NOT NULL,
  h_min INTEGER NOT NULL CHECK (h_min IN (1,5,15)),
  n_coppie INTEGER, somma_prod REAL, somma_quad REAL,   -- bastano per l'aggregato
  quota_mid_frac REAL,                                  -- frazione di punti da quote
  flag TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (segnale_id, ruolo, t_ingresso, h_min));
```
Si salvano solo le somme: la finestra si ricostruisce da `barre_giorno` e dalle quote.

**Esempio (numeri ipotetici).** 80 prove, h = 5: Σ prodotti = −0,00021, Σ quadrati = 0,00190 → ρ̂ = **−0,11**, con IC bootstrap ipotetico [−0,19, −0,03]. Lettura secondo Kaminski & Lo: non c'è persistenza, quindi gli stop stretti tolgono valore. È un'informazione per dopo la verifica, non un permesso di cambiare A adesso.

### 3e) Ritardo delle notizie (consigliata, colma il punto 1c)

- `ritardo_fonte` = t_ricevuto − t_originale. t_originale si prende nell'ordine:
  1. ora di accettazione EDGAR (`acceptanceDateTime`) per gli 8-K;
  2. ora del comunicato sul sito del distributore (PR Newswire, GlobeNewswire, Business Wire);
  3. `created_at` di Alpaca.
- `ritardo_bot` = invio dell'avviso − t_ricevuto.
- Si riportano mediana e 90° percentile per fonte. È l'indicatore 7 della dashboard.
- Il campo `segnali.ora_originale` esiste già: va solo riempito con regole esplicite e un campo `fonte_ora_originale`.

### 3f) Registro delle prove (necessario per il Deflated Sharpe)

```sql
CREATE TABLE IF NOT EXISTS registro_prove (
  id INTEGER PRIMARY KEY, creato REAL NOT NULL, famiglia TEXT NOT NULL,   -- P, S1..S4
  ipotesi TEXT NOT NULL, parametri TEXT NOT NULL,                         -- JSON
  campione TEXT NOT NULL CHECK (campione IN ('sviluppo','verifica')),
  n INTEGER, sedute INTEGER, stat REAL, p_grezzo REAL, p_corretto REAL, note TEXT);
```
Solo aggiunte: niente UPDATE e niente DELETE, da far rispettare con un trigger che li blocca.

---
## 4. Protocollo statistico in pseudocodice Python (solo numpy e scipy)

I dati sono organizzati per seduta:
- `d` = vettore delle differenze per prova;
- `sid` = indice di seduta 0..G−1 per ogni prova;
- per le famiglie, `X[s, k]` = somma per seduta della misura k e `cnt[s]` = numero di prove nella seduta.

```python
import numpy as np
from scipy import stats

def per_seduta(valori, sid, G):
    # valori: (N,) o (N,K) -> somme per seduta (G,) o (G,K)
    if valori.ndim == 1:
        return np.bincount(sid, weights=valori, minlength=G)
    return np.stack([np.bincount(sid, weights=valori[:, k], minlength=G)
                     for k in range(valori.shape[1])], axis=1)
```

### 4.1 Bootstrap stazionario per seduta e lunghezza dei blocchi

Il bootstrap stazionario usa blocchi di lunghezza geometrica con media b ([PR] [Politis & Romano 1994](https://www.tandfonline.com/doi/abs/10.1080/01621459.1994.10476870)). La lunghezza b si sceglie con il metodo automatico di Politis e White ([PR] [Politis & White 2004](http://public.econ.duke.edu/~ap172/Politis_White_2004.pdf)), con la correzione D_SB = 2·ĝ(0)² ([PR] [Patton, Politis, White 2009](https://public.econ.duke.edu/~ap172/Patton_Politis_White_2009.pdf)). Si applica alla serie delle **medie per seduta**, in ordine di calendario.

```python
def lunghezza_blocco_pw(x):
    x = np.asarray(x, float) - np.mean(x); n = len(x)
    Kn = max(5, int(np.sqrt(np.log10(n))))
    mmax = int(np.ceil(np.sqrt(n))) + Kn
    acov = np.array([x[:n-k] @ x[k:] / n for k in range(mmax + 1)])
    rho = acov / acov[0]
    soglia = 2.0 * np.sqrt(np.log10(n) / n)
    m = mmax - Kn
    for mm in range(0, mmax - Kn + 1):              # primo ritardo seguito da Kn valori non significativi
        if np.all(np.abs(rho[mm+1:mm+Kn+1]) < soglia):
            m = mm; break
    M = min(2 * m, mmax)
    if M == 0:
        return 1.0                                  # nessuna dipendenza: bootstrap per seduta i.i.d.
    k = np.arange(-M, M + 1)
    u = np.abs(k) / M
    lam = np.where(u <= 0.5, 1.0, np.where(u <= 1.0, 2.0 * (1.0 - u), 0.0))  # flat-top
    ac = acov[np.abs(k)]
    g0 = np.sum(lam * ac); G_ = np.sum(lam * np.abs(k) * ac)
    b = (2.0 * G_**2 / (2.0 * g0**2)) ** (1/3) * n ** (1/3)
    return float(np.clip(b, 1.0, n / 4))

def indici_stazionari(G, b, rng):
    p = 1.0 / b
    idx = np.empty(G, int); idx[0] = rng.integers(G)
    salti = rng.random(G) < p; nuovi = rng.integers(G, size=G)
    for t in range(1, G):
        idx[t] = nuovi[t] if salti[t] else (idx[t-1] + 1) % G
    return idx
```
Uso minimo: **≥ 40 sedute** (regola mia). Sotto, la stima di b è inaffidabile: usare b = 1 e dichiararlo. Prima di usarla, controllare il risultato su dati simulati AR(1) di cui si conosce la dipendenza.

### 4.2 Test t con errori raggruppati per seduta

Riferimento: [PR] [Cameron & Miller 2015, J. Human Resources](https://cameron.econ.ucdavis.edu/research/Cameron_Miller_JHR_2015_February.pdf). Con pochi gruppi l'errore standard raggruppato è distorto verso il basso.

```python
def t_raggruppato(d, sid):
    G = sid.max() + 1; N = len(d)
    mu = d.mean(); S = per_seduta(d - mu, sid, G)
    V = G / (G - 1) * np.sum(S**2) / N**2           # CR1 per una media
    se = np.sqrt(V); t = mu / se
    p_uni = 1 - stats.t.cdf(t, df=G - 1)             # H1: mu > 0
    return mu, se, t, p_uni
```
Uso minimo: **≥ 30 sedute e ≥ 50 prove** (regola mia, ispirata alla discussione sui pochi gruppi di Cameron & Miller). Sotto, solo statistiche descrittive.

### 4.3 Holm e Romano-Wolf StepM sulla famiglia delle uscite

`X[s, k]` = somma per seduta di d_i(k) = r_segnale(k) − media del controllo(k), per k ∈ {A, B, C, D, E, F, Z}.

```python
def holm(p, alpha=0.05):
    p = np.asarray(p); o = np.argsort(p); m = len(p)
    rif = np.zeros(m, bool)
    for j, i in enumerate(o):
        if p[i] <= alpha / (m - j): rif[i] = True
        else: break
    return rif

def stepm_romano_wolf(X, cnt, B=2000, alpha=0.05, seed=0):
    rng = np.random.default_rng(seed); G, K = X.shape; N = cnt.sum()
    mu = X.sum(0) / N
    def se_cl(Xs, cs):                               # errore standard raggruppato per colonna
        m = Xs.sum(0) / cs.sum(); res = Xs - np.outer(cs, m)
        g = len(cs); return np.sqrt(g/(g-1) * (res**2).sum(0)) / cs.sum()
    se = se_cl(X, cnt); t_oss = mu / se
    b = lunghezza_blocco_pw(X.sum(1) / np.maximum(cnt, 1))
    T = np.empty((B, K))
    for r in range(B):
        idx = indici_stazionari(G, b, rng)
        Xs, cs = X[idx], cnt[idx]
        T[r] = (Xs.sum(0) / cs.sum() - mu) / se_cl(Xs, cs)   # statistiche centrate e studentizzate
    attivi = np.ones(K, bool); rif = np.zeros(K, bool)
    while attivi.any():
        c = np.quantile(T[:, attivi].max(1), 1 - alpha)
        nuovi = attivi & (t_oss > c)
        if not nuovi.any(): break
        rif |= nuovi; attivi &= ~nuovi
    return rif, t_oss
```
Uso minimo: **≥ 60 sedute** (regola mia: il quantile del massimo di statistiche studentizzate è instabile con poche sedute). Holm si può calcolare con i p-value di 4.2 da 30 sedute in su.

### 4.4 Hansen SPA: «la migliore uscita batte A»

`F[s, k]` = somma per seduta di r_i(k) − r_i(A) sugli **stessi ingressi**, per k ∈ {B, C, D, E, F, Z}. Uso la versione consistente (SPA_c) ([PR] [Hansen 2005](https://www.tandfonline.com/doi/abs/10.1198/073500105000000063)).

```python
def spa_hansen(F, cnt, B=2000, seed=1):
    rng = np.random.default_rng(seed); G, K = F.shape; N = cnt.sum()
    fbar = F.sum(0) / N
    res = F - np.outer(cnt, fbar)
    se = np.sqrt(G/(G-1) * (res**2).sum(0)) / N
    T_oss = max(0.0, np.max(fbar / se))
    soglia = -np.sqrt(2 * np.log(np.log(G)))         # ricentratura SPA_c
    mu_c = np.where(fbar / se >= soglia, fbar, 0.0)
    b = lunghezza_blocco_pw(F.sum(1) / np.maximum(cnt, 1))
    Tb = np.empty(B)
    for r in range(B):
        idx = indici_stazionari(G, b, rng)
        fb = F[idx].sum(0) / cnt[idx].sum()
        Tb[r] = max(0.0, np.max((fb - fbar + mu_c) / se))
    return T_oss, np.mean(Tb >= T_oss)               # p-value
```
Uso minimo: **≥ 60 sedute** (regola mia). Se il p-value è basso, la conclusione è solo che **almeno una** uscita batte A. Quale lo dice StepM sulla stessa matrice F.

### 4.5 Deflated Sharpe Ratio con il numero di prove tentate

Formula di [PR] [Bailey & López de Prado 2014](https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf). Lo Sharpe è **per prova**, non annualizzato. Il numero di prove indipendenti si ricava dalla correlazione media tra le varianti, come suggerisce lo stesso articolo.

```python
def dsr(r_migliore, sr_varianti, rho_medio):
    # r_migliore: rendimenti netti per prova della variante scelta
    # sr_varianti: Sharpe per prova di TUTTE le varianti del registro_prove della stessa famiglia
    T = len(r_migliore); sr = r_migliore.mean() / r_migliore.std(ddof=1)
    g3 = stats.skew(r_migliore); g4 = stats.kurtosis(r_migliore, fisher=False)
    M = len(sr_varianti); N_eff = rho_medio + (1 - rho_medio) * M
    gam = 0.5772156649
    V = np.var(sr_varianti, ddof=1) if M > 1 else 1.0 / T
    sr0 = np.sqrt(V) * ((1 - gam) * stats.norm.ppf(1 - 1/N_eff)
                        + gam * stats.norm.ppf(1 - 1/(N_eff * np.e)))
    z = (sr - sr0) * np.sqrt(T - 1) / np.sqrt(1 - g3 * sr + (g4 - 1) / 4 * sr**2)
    return stats.norm.cdf(z), sr0, N_eff
```
Uso minimo: **≥ 100 prove** e N_eff ≥ 2 (regola mia: asimmetria e curtosi sono instabili sotto). Esempio (calcolo mio): con V[SR] = 1/T, Sharpe per prova 0,15, T = 200, asimmetria −0,5 e curtosi 6:
- con 12 varianti indipendenti, DSR = 0,67;
- con 5, DSR = 0,81.

In nessuno dei due casi si supera 0,95.

### 4.6 e-process per il monitoraggio continuo

Il metodo è la scommessa su osservazioni limitate ([PR] [Waudby-Smith & Ramdas, JRSS-B 2024](https://arxiv.org/abs/2010.09686)). Si usa con l'ipotesi X_s ≥ −c (P6 della pre-registrazione).

```python
class EProcess:
    def __init__(self, c=0.10, alpha=0.005, rodaggio=10, s0=0.01):
        self.lmax = 1.0 / (2 * c); self.soglia = 1 / alpha
        self.W = 1.0; self.n = 0; self.somma = 0.0; self.somma2 = 0.0
        self.rodaggio = rodaggio; self.s0 = s0; self.valido = True
    def aggiorna(self, x):                       # x = media d_i della seduta (frazione)
        if x < -1.0 / (2 * self.lmax): self.valido = False
        if self.n < self.rodaggio: lam = 0.0      # nessuna scommessa nelle prime sedute
        else:
            m = self.somma / (self.n + 1)          # media ristretta verso 0
            v = (self.s0**2 + self.somma2 - self.n * m**2) / (self.n + 1)
            lam = float(np.clip(m / (v + m**2), 0.0, self.lmax))
        self.W *= (1.0 + lam * x)                 # lam usa solo il passato: martingala valida
        self.n += 1; self.somma += x; self.somma2 += x * x
        return self.W, self.W >= self.soglia and self.valido
```
È valido a ogni istante, quindi si può aggiornare ogni sera, ma ha poca potenza entro 200 prove (P6). Nella dashboard, accanto a W, si mostra la **sequenza di confidenza asintotica** della media per seduta, valida anche guardando ogni giorno ([WP] [Waudby-Smith et al., arXiv 2103.06476](https://arxiv.org/abs/2103.06476), Teorema 2.2). Con t = sedute, σ̂ = deviazione standard delle medie per seduta e ρ scelto per l'ottimo a t* = 100:

```python
def cs_asintotica(media, sd, t, alpha=0.05, t_star=100):
    rho2 = (-2*np.log(alpha) + np.log(-2*np.log(alpha) + 1)) / t_star
    a = t * sd**2 * rho2 + 1
    mezza = np.sqrt(2 * a / (t**2 * rho2) * np.log(np.sqrt(a) / alpha))
    return media - mezza, media + mezza
```
La formula va controllata sul PDF prima dell'implementazione: nella pagina letta le formule non si vedevano. Uso minimo: **≥ 30 sedute**, perché è asintotica. Per confronto (calcolo mio, σ̂ = 1 punto): a 100 sedute la semi-ampiezza è 0,30 contro 0,20 di un IC classico. È il prezzo del poter guardare sempre.

### 4.7 Potenza da ricalcolare a ogni report

```python
def icc_anova(d, sid):
    G = sid.max() + 1; cnt = np.bincount(sid, minlength=G); N = len(d)
    medie = per_seduta(d, sid, G) / cnt; m0 = (N - (cnt**2).sum() / N) / (G - 1)
    msb = (cnt * (medie - d.mean())**2).sum() / (G - 1)
    msw = ((d - medie[sid])**2).sum() / (N - G)
    return max(0.0, (msb - msw) / (msb + (m0 - 1) * msw))

def potenza_report(d, sid, delta=0.002, alpha=0.045, infl_gs=1.026, beta=0.20):
    G = sid.max() + 1; N = len(d); sd = d.std(ddof=1)
    deff = 1 + (N / G - 1) * icc_anova(d, sid)
    z_a, z_b = stats.norm.ppf(1 - alpha), stats.norm.ppf(1 - beta)
    n_richiesto = ((z_a + z_b) * sd / delta)**2 * deff * infl_gs
    mde_ora = (z_a + z_b) * sd * np.sqrt(deff / N)        # effetto minimo rilevabile oggi
    return dict(sd=sd, deff=deff, n_richiesto=int(np.ceil(n_richiesto)), mde_ora=mde_ora)
```
**delta resta sempre 0,002**: mai la media osservata, perché la «potenza osservata» non contiene informazione nuova. Uso minimo: **≥ 30 prove** per sd e **≥ 20 sedute** per l'ICC; sotto, si usa l'ICC ipotizzato di 0,3.

### Soglie minime di applicazione (riepilogo)

| Metodo | Minimo per usarlo | Sotto il minimo |
|---|---|---|
| t raggruppato per seduta | 30 sedute, 50 prove | Solo descrittive |
| Bootstrap stazionario con b di Politis-White | 40 sedute | b = 1 dichiarato |
| Holm | Come il test di base (30 sedute) | — |
| Romano-Wolf StepM | 60 sedute | Solo Holm |
| Hansen SPA | 60 sedute | Non calcolare |
| Deflated Sharpe | 100 prove, N_eff ≥ 2 | Non calcolare |
| e-process | Valido da 1 seduta (scommesse da 10) | — |
| Sequenza di confidenza asintotica | 30 sedute | «In raccolta» |
| Potenza / effetto minimo rilevabile | 30 prove, 20 sedute | ICC ipotizzato 0,3 |

Tutte le soglie minime sono mie: nessuna fonte letta fissa questi numeri. Il test sequenziale primario si guarda solo alle analisi intermedie di P5.

---
## 5. Prompt per l'LLM di classificazione (Groq, modelli open da 8 a 70 miliardi di parametri)

**Basi.**
- L'anonimizzazione riduce il look-ahead e l'effetto distrazione del nome della società ([WP] [Glasserman & Lin 2023](https://arxiv.org/abs/2309.17322)). Chen, Kelly e Xiu anonimizzano ogni input prima dell'inferenza ([WP] [Chen, Kelly, Xiu 2026](https://arxiv.org/html/2612.17923v1)).
- Le domande più utili riguardano flussi di cassa, revisione delle aspettative e stato dell'informazione: nuova, conferma, revisione, voce, rumore ([WP] [Chen, Kelly, Xiu 2026](https://arxiv.org/html/2612.17923v1)).
- I modelli piccoli prevedono la deriva molto peggio di GPT-4 ([WP] [Lopez-Lira & Tang 2026](https://arxiv.org/html/2304.07619v6)): la qualità va misurata, non presunta.
- I titoli che legano una piccola società a un tema caldo sono un segnale di allarme, soprattutto se poi la società emette azioni ([WP] [Bandyopadhyay, Mai, Pukthuanthong](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=4418236)).

Il prompt è in inglese, perché i titoli sono in inglese e i modelli open rendono meglio così.

### 5.1 Anonimizzazione (prima della chiamata)

```python
import re
def anonimizza(titolo, ticker, nomi_societa, altri_ticker):
    t = titolo
    for nome in sorted(nomi_societa, key=len, reverse=True):     # "Rocket Lab USA", "Rocket Lab"
        t = re.sub(re.escape(nome), "the Company", t, flags=re.I)
    t = re.sub(r"\((?:NASDAQ|NYSE|NYSE American|OTC|AMEX)\s*:\s*[A-Z.]{1,6}\)", "", t, flags=re.I)
    t = re.sub(r"\$?\b" + re.escape(ticker) + r"\b", "the Company", t)
    for x in altri_ticker:                                     # altri simboli citati
        t = re.sub(r"\$?\b" + re.escape(x) + r"\b", "another company", t)
    return re.sub(r"\s{2,}", " ", t).strip()
```
I numeri restano (importi, percentuali); le date esplicite si sostituiscono con «[date]». Nomi di persone: nessun riconoscimento automatico, troppo pesante per 1 GB di RAM; si accetta il residuo.

### 5.2 Prompt di sistema

```text
You classify ONE financial news headline about a single listed company. The company
name and ticker are replaced by "the Company". Use ONLY the headline text. Do not use
outside knowledge about any company, person, or past event. If the headline is a
question, a preview, an opinion, a list of movers, or hypothetical, say so.
Return ONLY a JSON object that matches the schema. No prose, no markdown.

Definitions:
- information_status: new = first report of a concrete fact; confirmation = repeats or
  confirms something already expected or announced; revision = changes a previous figure
  or plan; rumor = unconfirmed report, sources say, considering, in talks; noise = no
  firm-specific fact (commentary, stock movers, price action, opinion).
- cash_flow_link: direct = the fact changes revenue, costs, cash or share count now or
  in a stated period; indirect = plausible but not stated; none.
- expectation_revision: up / down = the headline itself states a change versus guidance,
  consensus, prior figure or plan; none; unclear.
- promotion_flags: theme_hype = ties the Company to a hot theme (AI, quantum, crypto,
  defense, space) without a quantified fact; vague_partnership = MOU, collaboration,
  "exploring", no amount; no_quantification = no amount, no counterparty, no date;
  paid_release_style = promotional wording ("revolutionary", "game-changing");
  pre_announcement = "to announce", "will present", "upcoming".
- dilution_flag: true if the headline mentions an offering, ATM program, shelf,
  convertible notes, warrants, private placement, reverse split.
```

### 5.3 Messaggio utente

```text
Headline: "{titolo_anonimizzato}"
Source: {fonte}            # benzinga | prnewswire | globenewswire | edgar_8k | rss_other
Published (UTC): {ora}
```

### 5.4 Schema JSON rigido

```json
{
  "type": "object",
  "additionalProperties": false,
  "required": ["is_event","event_type","information_status","direction","relevance",
               "cash_flow_link","expectation_revision","promotion_flags","dilution_flag",
               "hypothetical_or_question","rationale"],
  "properties": {
    "is_event": {"type": "boolean"},
    "event_type": {"enum": ["earnings","guidance","contract_award","product_launch",
      "regulatory_approval","clinical_trial","mna_target","mna_acquirer","partnership",
      "offering_dilution","buyback","dividend","insider_trade","analyst_rating",
      "legal_regulatory_risk","management_change","conference_presentation","other","none"]},
    "information_status": {"enum": ["new","confirmation","revision","rumor","noise"]},
    "direction": {"enum": ["positive","negative","neutral","unclear"]},
    "relevance": {"type": "integer", "minimum": 1, "maximum": 3},
    "cash_flow_link": {"enum": ["direct","indirect","none"]},
    "expectation_revision": {"enum": ["up","down","none","unclear"]},
    "promotion_flags": {"type": "array", "uniqueItems": true, "maxItems": 5,
      "items": {"enum": ["theme_hype","vague_partnership","no_quantification",
                         "paid_release_style","pre_announcement"]}},
    "dilution_flag": {"type": "boolean"},
    "hypothetical_or_question": {"type": "boolean"},
    "rationale": {"type": "string", "maxLength": 160}
  }
}
```

### 5.5 Validazione lato bot (senza nuove dipendenze)

Impostazioni della chiamata: temperatura 0, richiesta di un oggetto JSON (la modalità JSON di Groq si attiva con `response_format`; che lo schema venga fatto rispettare dal server **non l'ho verificato**, quindi la validazione resta nel bot).

Controlli in Python con `json.loads`:
- chiavi richieste presenti, nessuna chiave in più;
- valori dentro gli elenchi ammessi;
- `relevance` intero tra 1 e 3.

In caso di errore: un solo nuovo tentativo con il messaggio «Your previous output was invalid JSON for the schema. Return only the JSON.». Se fallisce ancora: `errore = 'schema'` e nessuna etichetta.

Salvare in una tabella nuova `groq_classifiche_v2` (stesse chiavi di `groq_classifiche` più i campi nuovi e `modello`, `prompt_hash`). La versione v1 resta in produzione fino alla fine del campione di verifica.

**Punteggio derivato (solo registro).**
- s_v2 = +1 se `is_event` e `direction` = positive e `information_status` ∈ {new, revision} e `relevance` ≥ 2 e nessun `promotion_flags` e `dilution_flag` = false;
- −1 se `direction` = negative o `dilution_flag` = true;
- 0 altrimenti.

### 5.6 Confronto con il prompt attuale senza toccare il campione di verifica

**Dati.**
- Solo titoli del **campione di sviluppo**: tutti quelli salvati in `snapshot_candidati` fino al 31/01/2027, scartati compresi. Si riclassificano con v2 e si mantengono le etichette v1 già presenti.
- Il cutoff di addestramento dichiarato dei modelli va controllato sulla scheda del modello. I titoli di dicembre 2026 e gennaio 2027 dovrebbero essere tutti successivi, quindi senza look-ahead; va verificato e annotato.

**Test 1 – Accordo (McNemar esatto).**
- Etichetta binaria y = «evento positivo ammissibile» (v1: `evento` = 1, `direzione` positiva, `rilevanza` ≥ 2; v2: s_v2 = +1).
- b = casi in cui v1 = 1 e v2 = 0; c = casi in cui v1 = 0 e v2 = 1.
- p = 2 · BinomCDF(min(b, c); b + c; 0,5). In scipy: `stats.binomtest(b, b+c, 0.5).pvalue`.
- Riportare anche kappa di Cohen e la tabella 2×2.
- Minimo **b + c ≥ 25** (regola mia), altrimenti solo la tabella.

**Test 2 – Contenuto informativo.**
- Per ogni coppia (titolo, ticker) uscita in seduta: R = rendimento dal prezzo medio IEX a +15 min alla chiusura della seduta, meno lo stesso rendimento di SPY nella stessa finestra.
- Regressioni con errori raggruppati per seduta: R ~ s_v1, R ~ s_v2, R ~ s_v1 + s_v2.
- Ordine temporale: stima sulla prima metà delle sedute di sviluppo, verifica sulla seconda; criterio = errore quadratico fuori campione contro il modello costante.
- Minimo **≥ 300 titoli e ≥ 30 sedute** (regola mia). Con meno, solo descrittivo.

**Decisione.**
- Nessun cambio di prompt in produzione prima della fine del campione di verifica.
- Durante la verifica v2 gira in parallelo. La sua analisi sui titoli della verifica è esplorativa (S4, FDR) e prepara una **nuova** pre-registrazione.

---
## 6. Calendario gennaio–luglio 2027

**Ritmo atteso (calcolo mio).**
- Il calendario NYSE 2027 usato qui va verificato sul sito della borsa. Chiusure considerate: 1/1, 18/1, 15/2, 26/3 (Venerdì santo), 31/5, 18/6 (Juneteenth anticipato), 5/7.
- **Sedute** da febbraio a luglio: 19 + 22 + 22 + 20 + 21 + 21 = **125**.
- **Campione di sviluppo** dal 18/12/2026 al 29/01/2027: **28 sedute**, cioè 28–56 prove con 1–2 segnali al giorno.

**Quando si arriva a 100, 150, 200 e 300 prove valide** (dal 01/02/2027):

| Ritmo | Prove valide | 100 | 150 | 200 | 300 |
|---|---|---|---|---|---|
| 1 al giorno | 100% | 24/06/2027 | 03/09/2027 | 15/11/2027 | 07/04/2028 |
| 1 al giorno | 85% | 21/07/2027 | 13/10/2027 | 06/01/2028 | 26/06/2028 |
| 1,5 al giorno | 100% | 06/05/2027 | 24/06/2027 | 12/08/2027 | 15/11/2027 |
| 1,5 al giorno | 85% | 24/05/2027 | 21/07/2027 | 15/09/2027 | 06/01/2028 |
| 2 al giorno | 100% | 13/04/2027 | 18/05/2027 | 24/06/2027 | 03/09/2027 |
| 2 al giorno | 85% | 26/04/2027 | 08/06/2027 | 21/07/2027 | 13/10/2027 |

L'85% considera prove escluse per dati mancanti o posti pieni. Con 1 segnale al giorno, a fine luglio c'è al massimo la prima analisi intermedia. Il campione di 200 si chiude solo con circa 2 segnali al giorno. Con 1 al giorno la scadenza del 31/12/2027 arriva prima delle 200 prove (P5).

| Mese | Cosa fare | Decisioni ammesse | Decisioni vietate |
|---|---|---|---|
| **Gennaio** | Implementare 3b, 3a, 3f, 3e, 3c, 3d (ordine nella tabella finale). Modulo statistico con test su dati simulati (§4). Rigioco delle nuove misure sul campione di sviluppo. Confermare nell'app la valuta USD e il tasso di interesse. Ricalcolare σ_d sulle prove **sulle notizie** di sviluppo e aggiornare P4. **Congelare** la pre-registrazione (SHA-256 inviato a se stessi) entro il 31/01 | Scegliere se operare in USD e cambiare di conseguenza i parametri di costo. Correggere errori. Aggiornare σ_d, δ e N_max di partenza **prima** del congelamento | Cambiare soglie d'ingresso o uscite in base al rigioco |
| **1 febbraio** | Report previsto sul campione di sviluppo: solo descrittivo, nessun test che decida qualcosa. Inizia il campione di verifica | — | Usare i risultati di sviluppo come conferma |
| **Febbraio** | Dashboard quotidiana (§7). Controllo settimanale della qualità dei dati (prove `non_eseguibile`, quote vecchie, barre mancanti) | Correggere errori di misura scoperti senza guardare i rendimenti, registrati con data | Guardare μ̂ fuori dalla dashboard; analizzare S1–S4 |
| **Marzo** | Report mensile: conteggi, qualità dei dati, slippage, costi, latenze. **Ricalcolo di N_max in cieco** appena si arriva a 50 prove (probabile tra marzo e aprile) | Fissare N_max nel registro | Ricalcolare N_max dopo aver visto la media; farlo più di una volta |
| **Aprile** | Con 2 segnali al giorno, **prima analisi intermedia** (t = 0,5, intorno al 13–26/04) | Fermarsi per efficacia se Z ≥ 2,605 (oppure W ≥ 200) | Fermarsi per futilità alla prima intermedia; cambiare regole |
| **Maggio** | Con 2 al giorno, **seconda intermedia** (t = 0,75, intorno al 18/05–08/06). Con 1,5 al giorno, prima intermedia | Efficacia se Z ≥ 2,071. Futilità non vincolante se μ̂ ≤ 0 | Aggiungere ipotesi alla primaria |
| **Giugno** | Con 1 al giorno, prima intermedia (24/06 o più tardi). Con 2 al giorno, possibile **finale** (24/06–21/07) | All'analisi finale, classificare l'esito secondo P9 | Prolungare oltre N_max «per vedere» |
| **Luglio** | Se la finale è fatta: analisi delle famiglie S1–S4 con le correzioni dichiarate; scrittura della nuova pre-registrazione per il campione successivo (prompt v2, stop sulla volatilità, ingresso a +15 minuti…) | Scegliere le ipotesi del prossimo campione | Mettere in produzione la variante migliore della S1 senza un nuovo campione |

**Regola generale.** Alle analisi intermedie si guarda solo Z della famiglia primaria e lo si confronta con la soglia. Le famiglie S1–S4 si aprono solo dopo l'analisi finale, o dopo un arresto per efficacia o futilità.

---

## 7. Dashboard Telegram: 8 numeri al giorno

Principi:
- si mostrano solo quantità **valide anche guardandole ogni giorno**, oppure di processo (dati, costi, latenze);
- nessuna classifica tra varianti;
- nessun risultato di giornata.

| # | Indicatore | Formula | Come si mostra | Cosa NON mostrare |
|---|---|---|---|---|
| 1 | Avanzamento | n prove valide / N_max; sedute; data prevista = oggi + (N_max − n) / ritmo delle ultime 20 sedute | `Prove 37/200 (18%) · 26 sedute · fine prevista ~24/06` | Countdown delle analisi intermedie con il valore di Z |
| 2 | Differenza con il controllo | Sequenza di confidenza al 95% sulle medie per seduta (§4.6), solo da 30 sedute | `Diff. vs controllo: CS95 [-0,41; +0,52] pp` oppure `in raccolta (<30 sedute)` | IC classico giornaliero, p-value, la sola stima puntuale |
| 3 | Evidenza continua | W dell'e-process (§4.6) | `e-value 1,3 (soglia 200)` | Interpretazioni come «quasi significativo» |
| 4 | Slippage reale | Mediana e scarto interquartile (bps) di (prezzo eseguito a mano − lettera simulata a t+2 min) / lettera, sulle operazioni registrate | `Slippage reale: med +12 bps (IQR 4–25), n=9` | Slippage della singola operazione di oggi |
| 5 | Costo effettivo | Media (bps) di spread effettivo + cambio pagato, dagli estratti conto, per operazione completa | `Costo medio: 11 bps (cambio 0)` | Costo «teorico» al posto di quello reale |
| 6 | Qualità dei dati | Quota di prove con ingresso `barra_spread` o `non_eseguibile`; quota di minuti mancanti nelle 2 ore dopo i segnali | `Dati: fallback 6%, non eseg. 2%, barre mancanti 3%` | — (sempre visibile: è il controllo che decide se il campione regge) |
| 7 | Ritardo delle notizie | Mediana e 90° percentile (s) di t_ricevuto − t_originale, per fonte (3e) | `Notizie: EDGAR med 48s/p90 95s · Benzinga med 70s` | Ritardi di singole notizie |
| 8 | Latenza umana | Mediana (s) da invio dell'avviso ad acquisto registrato; quota di avvisi eseguiti entro 3 min | `Tu: med 105 s, entro 3 min 82%` | Rendimento delle operazioni eseguite a mano |

**Esempio di messaggio.** I numeri sono ipotetici: i ritardi notizie sono inventati, gli altri tornano tra loro (prove 37/200 = 18,5%).
```text
TradeBot · verifica 2027 · 12/03
1 Prove 37/200 (18%) · 26 sedute · fine ~24/06
2 Diff. vs controllo: in raccolta (<30 sedute)
3 e-value 1,3 (soglia 200)
4 Slippage reale: med +12 bps (IQR 4–25), n=9
5 Costo medio: 11 bps (cambio 0)
6 Dati: fallback 6% · non eseg. 2% · barre manc. 3%
7 Notizie: EDGAR med 48s · Benzinga med 70s
8 Tu: med 105 s · entro 3 min 82%
Regole congelate. Nessuna decisione fino all'analisi a 100 prove.
```

**Mai nel messaggio quotidiano:**
- risultato del giorno o della settimana;
- quota di vincite;
- confronto tra uscite A–F o tra conti;
- «miglior segnale del giorno»;
- valore del conto contro l'ETF;
- potenza osservata.

Il confronto dei conti G–J con l'ETF resta nel report mensile, come dato descrittivo.

---

## Tabella finale: cosa implementare, in che ordine, con quale sforzo

Le ore sono una mia stima per chi conosce già il codice del bot.

| Ordine | Cosa | Perché ora | Sforzo (ore) | Dipende da |
|---|---|---|---|---|
| 1 | Verificare nell'app valute USD e tasso di interesse; decidere se operare in USD; parametri `fx_per_lato` e `fx_esposizione` | Riduce il costo da circa 40 a circa 10 bps; va deciso prima del congelamento | 1–2 | — |
| 2 | **3b** prezzo realistico (quote IEX dal vivo per i segnali, storico per il controllo, fallback, tabella `prezzo_realistico`) | È nella definizione dell'ipotesi primaria | 6–8 | — |
| 3 | **3f** `registro_prove` con trigger che blocca UPDATE e DELETE | Serve dal primo giorno per il Deflated Sharpe e le correzioni | 1 | — |
| 4 | Modulo statistico §4 (t raggruppato, bootstrap, Holm, StepM, SPA, DSR, e-process, sequenza di confidenza, potenza) con test su dati simulati: AR(1) per la lunghezza dei blocchi, H0 vera per l'α empirico | Le analisi intermedie dipendono da questo | 10–14 | 2 |
| 5 | **3a** uscita Z per segnale e controllo | Riferimento per tutta la famiglia S1 | 3–4 | 2 |
| 6 | **3e** ritardi delle notizie (`ora_originale` con fonte) | Colma il punto 1c, dashboard 7 | 2–3 | — |
| 7 | Pre-registrazione: aggiornare σ_d con le prove sulle notizie di sviluppo, congelare, SHA-256 | Scadenza 31/01/2027 | 1 | 1, 2, 4 |
| 8 | Dashboard Telegram §7 | Monitoraggio senza tentazioni | 3–4 | 2, 4, 6 |
| 9 | **3c** freschezza (normalizzazione, Jaccard, difflib, MinHash/LSH) | Solo registro, analisi in S4 | 5–7 | — |
| 10 | **3d** autocorrelazione con prezzo medio della quota e bootstrap per seduta | Diagnostica per gli stop, minimo 100 prove | 3–4 | 2, 4 |
| 11 | Prompt v2 in parallelo (`groq_classifiche_v2`), anonimizzazione, validazione dello schema; confronto McNemar e regressione sui dati di sviluppo | Prepara il campione successivo | 6–8 | — |

**Totale stimato: 41–56 ore.** Le voci 1–8 servono prima del 01/02/2027; le voci 9–11 possono partire a febbraio, sempre in solo registro.
