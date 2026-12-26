# TradeBot – Pre-registrazione del campione di verifica 2027

**Versione:** 1.0 · **Redatta il:** 26/12/2026 · **Da congelare entro:** 31/01/2027, 23:59 (Europe/Rome)
**Campione di verifica:** prove aperte dal **01/02/2027** in poi.
**Congelamento:** calcolare lo SHA-256 di questo file e inviarlo a se stessi (Telegram o email) prima del 01/02/2027. Ogni modifica successiva richiede una nuova versione, con data e motivo, e vale solo per le prove successive alla modifica.

## P1. Ipotesi primaria

Nel conto **«primi arrivati»** (1/3 del conto per ingresso, massimo 3 posizioni, nessuna sostituzione), con **uscita A** (+5% / −1%, uscita 5 minuti prima della chiusura) e su tutte le prove aperte dalle regole sulle notizie (regole 1, 2 e 3 del resoconto):

- **H0:** μ ≤ 0
- **H1:** μ > 0

dove μ è il valore atteso della differenza appaiata per prova

  d_i = r_segnale,i − media_j( r_controllo,i,j )

calcolata con le regole di prezzo realistiche:
- **ingresso** alla lettera (ask) IEX a t₀ + 120 s, dove t₀ è l'istante di invio dell'avviso su Telegram;
- **uscita** al denaro (bid) IEX all'istante di innesco + 120 s;
- casi limite come nella specifica 3b del piano operativo.

Il controllo è quello già in uso: ingressi ogni 5 minuti sullo stesso titolo e nella stessa seduta, esclusi i 15 minuti attorno alla notizia, con la stessa uscita A e le stesse regole di prezzo realistiche (anche per il controllo t₀ + 120 s). I costi sono identici per segnale e controllo, quindi in d_i si annullano.

## P2. Statistica e test

- **Stimatore:** μ̂ = (1/N) Σ d_i (media per prova).
- **Errore standard:** raggruppato per seduta (CR1): V̂ = G/(G−1) · Σ_g (Σ_{i∈g} (d_i − μ̂))² / N², dove G è il numero di sedute con almeno una prova.
- **Statistica:** Z = μ̂ / √V̂, confrontata con le soglie in P5.
- **Verifica di robustezza** (non decisionale): bootstrap stazionario per seduta, con lunghezza media dei blocchi Politis-White, e test di Wilcoxon sulle medie per seduta.

## P3. Unità di inferenza

La **seduta** (giorno di borsa NYSE). Le prove della stessa seduta non sono indipendenti tra loro. Gli ingressi di controllo non sono mai osservazioni: entrano solo nella media per prova.

## P4. α, potenza, numero di prove

- **α totale = 0,05 unilaterale**, diviso in due parti (Bonferroni):
  - **0,045** al test sequenziale a gruppi (P5);
  - **0,005** all'e-process di monitoraggio continuo (P6).
  Si rifiuta H0 se uno dei due la rifiuta.
- **Effetto di riferimento** per la potenza: δ = +0,20 punti percentuali per prova. È fissato prima di vedere i dati e non va mai sostituito con μ̂.
- **σ_d di partenza:** 0,92% per prova, stimata dalle 62 prove di momentum del 17/12/2026.
- **Effetto disegno per seduta:** 1,15 (1,5 prove per seduta, correlazione intra-seduta 0,3: valori ipotizzati).
- **Calcolo** (dell'autore del piano): campione fisso unilaterale 136 prove; con le soglie sequenziali ×1,026; con l'effetto disegno ×1,15 → **circa 161 prove**.
- **N pianificato = 200 prove valide.** Con σ_d = 0,92% la potenza è circa 87%; con σ_d = 1,2% circa 68%; con σ_d = 1,5% circa 51% (simulazione Monte Carlo dell'autore del piano).
- **Ricalcolo di N in cieco** (una sola volta, a 50 prove), usando solo la deviazione standard e mai la media:
  N_max = clip( ⌈161 · (s_d / 0,92)²⌉ , 200 , 300 ).
  Il valore va annotato nel registro prima della prima analisi intermedia.

## P5. Analisi intermedie e spesa dell'α

Spesa di tipo O'Brien-Fleming secondo Lan-DeMets, con α* = 0,045:

  α(t) = 2 · (1 − Φ( z_{1−α*/2} / √t ))

dove t = n prove valide / N_max.

| Analisi | Informazione t | α speso cumulato | Soglia su Z (rifiuto se Z ≥) | p nominale |
|---|---|---|---|---|
| 1ª intermedia | 0,50 | 0,0046 | 2,605 | 0,0046 |
| 2ª intermedia | 0,75 | 0,0206 | 2,071 | 0,0192 |
| Finale | 1,00 | 0,0450 | 1,766 | 0,0387 |

*Le soglie valgono per N_max = 200. Le ha calcolate l'autore del piano con 4 milioni di simulazioni. Se N_max cambia o un'analisi cade a un t diverso, le soglie vanno ricalcolate con la stessa funzione di spesa.*

- **Futilità non vincolante** alla 2ª intermedia: se μ̂ ≤ 0 si raccomanda di fermarsi. Non cambia l'α.
- **Scadenza di calendario:** 31/12/2027. Se arriva prima di N_max, l'analisi finale si fa al t raggiunto e si spende tutto l'α residuo.

## P6. Monitoraggio continuo (e-process)

- **Osservazioni:** X_s = media di d_i nella seduta s. Si ipotizza X_s ≥ −c con **c = 0,10**: −1% di stop, fino a −2% di slippage su un gap, fino a +5% di media del controllo, più un margine.
- **Ricchezza:** W_s = Π_{u≤s} (1 + λ_u · X_u), con λ_u ∈ [0, 1/(2c)] = [0, 5] scelto solo sulle sedute precedenti (P2 del piano, punto 4.6).
- **Rifiuto** di H0 se W_s ≥ 1/0,005 = 200, in qualunque momento.
- Se capita un X_s < −c, l'e-process si dichiara non valido da quel punto e resta solo il test sequenziale.
- **Potenza attesa:** bassa entro 200 prove. Con μ = 0,20% e σ della seduta 0,8% servono circa 576 sedute (calcolo dell'autore del piano). La sua funzione è fare da monitor valido, non da test principale.

## P7. Criteri di esclusione (decisi prima, mai sugli esiti)

1. Ingresso «non eseguibile»: manca una quota valida e manca la barra (specifica 3b). La prova si esclude e si conta.
2. Meno di 6 ingressi di controllo validi nella seduta.
3. Sedute con un guasto dati documentato nel registro (per esempio feed IEX fermo per più di 10 minuti), deciso senza guardare i rendimenti.
4. Se in un mese più del 15% delle prove è escluso per i motivi 1–3, il conteggio di quel mese si sospende finché la causa non è corretta.

## P8. Famiglie secondarie (non cambiano la decisione primaria)

| Famiglia | Ipotesi | Statistica | Correzione |
|---|---|---|---|
| S1 – Uscite | Per ogni uscita k ∈ {A, B, C, D, E, F, Z, N0, N15}: media di d_i(k) > 0. N0 e N15 = uscita alla chiusura della seduta NYSE successiva, senza stop, con ingresso al segnale (N0) o a +15 minuti (N15) | Differenza appaiata con il controllo con la stessa uscita (per N15 il controllo di N0) | Romano-Wolf StepM, FWER 0,05, bootstrap stazionario per seduta; Holm come verifica |
| S1b – Uscite contro A | «La migliore tra B, C, D, E, F, Z, N0, N15 batte A» | r_i(k) − r_i(A) sugli stessi ingressi | Hansen SPA (versione consistente), α = 0,05 |
| S2 – Selezione | Il conto selettivo (punteggio ≥ 65) batte «primi arrivati» con uscita A | Risultato giornaliero appaiato per seduta | Test singolo a una coda, α = 0,05; riportare anche rendimento per operazione e capitale fermo |
| S3 – Conti G–J | G, H, I, J contro ETF fermo (VWCE) | Rendimento giornaliero appaiato conto − ETF | Holm sui 4 confronti; dichiarati in anticipo **solo descrittivi** (orizzonte insufficiente) |
| S3b – Conti K e «notte» | Conto K (tutto sulla prima, poi divide) e versioni «notte» in ombra di ogni conto, contro il conto d'origine | Rendimento giornaliero appaiato | **Solo descrittivi**, nessuna correzione: aggiunti il 26/12/2026, prima del congelamento |
| S4 – Esplorative | Griglia di soglie, freschezza delle notizie, prompt v2, autocorrelazione, filtri di contesto | Varie | Benjamini-Hochberg FDR q = 0,10; Deflated Sharpe Ratio sulla configurazione migliore; risultato = **ipotesi da verificare su un campione nuovo** |

## P9. Esiti possibili e cosa conta come «nessuna conclusione»

| Esito | Condizione | Conseguenza |
|---|---|---|
| Vantaggio di tempismo dimostrato | Z ≥ soglia a un'analisi, oppure W ≥ 200 | Si passa alla verifica economica |
| Vantaggio economico | Oltre al punto precedente, limite inferiore unilaterale al 95% del rendimento **netto** medio per prova del conto (costi reali registrati) > 0 | Unica condizione per valutare denaro reale |
| Nessun vantaggio rilevante | Analisi finale senza rifiuto **e** limite superiore dell'IC bilaterale al 90% di μ < +0,10 punti | Si abbandona la regola nella forma attuale |
| Futilità | μ̂ ≤ 0 alla 2ª intermedia | Raccomandato fermarsi |
| **Nessuna conclusione** | Analisi finale senza rifiuto **e** IC al 90% che contiene sia +0,10 sia 0 | Non si estende il campione: serve una nuova pre-registrazione con un campione nuovo |

## P10. Cose vietate durante il campione di verifica

Cambiare soglie, uscite, punteggio, universo, prompt di produzione o regole del conto. Aggiungere confronti alla famiglia primaria. Usare i risultati delle famiglie S1–S4 per modificare le regole prima della fine.

**Permesso:** correggere errori di misura, solo se la correzione si decide senza guardare i rendimenti e si registra con data.
