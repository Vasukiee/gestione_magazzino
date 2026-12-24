# Collegamento con un negozio Shopify

Stato: **tappe 1, 2, 3 e 5 pronte**, provate con il negozio simulato, su un ramo separato. Finché non c'è un collegamento vero il negozio non vede
nulla. Per provarle con dati finti: `python prova_online.py`. Il negozio online non esiste ancora: tutto quello che si può
fare senza credenziali si fa prima, il collegamento vero si scrive quando il sito è vicino all'apertura.

## A cosa serve

Vendere online la stessa merce del negozio senza vendere due volte lo stesso pezzo e senza riscrivere
gli ordini a mano.

## Ipotesi di partenza

Sono scelte di progetto, da confermare o cambiare:

- Il sito vende **gli stessi pezzi** di Negozio e Box, non una scorta a parte.
- Il gestionale comanda sulle quantità. Foto, testi e pagine si curano su Shopify.
- Ogni variante su Shopify ha nel campo **SKU il codice esatto del gestionale**, zeri iniziali compresi:
  `0001`, non `1`. Un codice diverso non viene mai corretto da solo.
- Va online solo ciò che si sceglie, con una eventuale **riserva** di pezzi da non mostrare.
- Un ordine prende i pezzi prima dal **Box** e poi dal Negozio, perché la cassa vende solo dal Negozio.

## Regole

1. Quantità online = Negozio + Box − riserva − pezzi degli ordini in sospeso, mai sotto zero.
   Un articolo archiviato, o tolto dalla vendita online, vale zero.
2. Lo stesso ordine ricevuto più volte produce una vendita sola, anche se poi è stata annullata.
3. Se un codice non esiste o i pezzi non bastano, l'ordine resta **in sospeso** con il motivo e non tocca
   il magazzino. Alla cassa la scorta mancante si corregge perché il pezzo è in mano a qualcuno; online
   la stessa correzione inventerebbe merce e nasconderebbe un ordine che non si può spedire.
   Si riprova quando arriva la merce, o quando l'operatore abbina a mano il codice giusto.
4. Si registra il prezzo pagato dal cliente, non quello del catalogo. La spedizione non entra nella
   vendita: il totale è la somma delle righe, altrimenti annullando una riga i conti non tornerebbero.
5. Il movimento porta l'ora in cui l'ordine è stato registrato, così quelli arrivati di notte compaiono
   tra le operazioni del giorno. La data vera resta sull'ordine.

## Tappe

| Tappa | Contenuto | Credenziali |
|-------|-----------|-------------|
| 1 | Tabelle, quantità da mostrare, registrazione degli ordini (`negozio_online.py`) | no |
| 2 | Ciclo di sincronizzazione completo, provato con uno Shopify simulato | no |
| 3 | Interfaccia: articoli online, riserva, ordini in sospeso | no |
| 4 | Collegamento vero, provato prima su un negozio di sviluppo | sì |
| 5 | Annullamenti e modifiche degli ordini | no, fatta con il simulato |
| 6 | Prezzi, sconti e saldi inviati al sito | sì |

Prima di aprire al pubblico servono la 4 e, finché non c'è la 6, prezzi e saldi cambiati a mano anche sul sito.

## Il ciclo di sincronizzazione

`sincronizzazione.py` ripete sempre gli stessi passi:

1. legge le quantità da Shopify;
2. **poi** scarica gli ordini nuovi o modificati e li registra;
3. riprova quelli in sospeso;
4. invia le quantità diverse, dichiarando per ognuna quella letta al punto 1.

Se nel frattempo arriva un ordine, Shopify rifiuta l'invio e si ricomincia, al massimo tre volte; poi ci
pensa il ciclo successivo. Leggere gli ordini prima delle quantità rimetterebbe in vendita i pezzi appena
ordinati. Il ciclo si può interrompere ovunque: ripetendolo, niente viene registrato o inviato due volte.

- Un ordine **non ancora pagato** (bonifico, per esempio) impegna già i pezzi, ma diventa una vendita solo
  quando risulta pagato.
- Gli ordini precedenti al primo collegamento non si registrano, nemmeno se modificati dopo: si presume che la loro merce sia già
  uscita dal conteggio. Conviene collegare il gestionale prima di aprire il sito.
- Un codice che sul sito compare su **due varianti** non viene aggiornato, perché non si sa quale delle due
  è giusta: viene segnalato, come quelli che sul sito mancano.
- Se un ordine non si riesce a registrare per un guasto, non si invia nessuna quantità.

Il PC del negozio si spegne alle 21: gli ordini della notte si recuperano alla riapertura. Per questo il
gestionale interroga Shopify e non aspetta di essere chiamato.

## Le schermate

Descritte in `interfaccia.md`, con i disegni in `bozzetti/`. `Applicazione` le mostra solo se riceve chi parla
con il sito (`negozio`); `main.py` oggi non lo passa.

## La conferma dopo il controllo

Il negozio ha la precedenza sull'ultimo pezzo, quindi un ordine online va confermato solo dopo aver controllato:

1. Su Shopify l'incasso si imposta **manuale**: all'ordine l'importo viene solo bloccato. Con Shopify Payments il
   blocco dura 7 giorni.
2. L'email automatica di Shopify non si può spegnere: il testo va cambiato in "abbiamo ricevuto l'ordine, ti
   confermiamo entro ...".
3. Se il pezzo c'è, il negozio incassa e segna l'ordine pronto per il ritiro o spedito: quella è l'email di conferma.
4. Se il pezzo non c'è, si annulla l'ordine prima di incassare.

**Entro quando** (deciso con chi gestisce il negozio):

- ordine arrivato in un giorno feriale, da lunedì a sabato, entro le 19: entro la mezzanotte;
- ordine arrivato dopo le 19, di domenica o in un festivo: il primo giorno feriale;
- durante le ferie nessuna scadenza: un avviso sul sito dice che le conferme sono rimandate.

Il PC del negozio si spegne alle 21: più tardi si conferma da Shopify, anche dal telefono. Shopify non fa rispettare la
scadenza: è una promessa scritta nell'email. **Ferie oltre i 7 giorni:** il blocco dell'importo scade prima della
riapertura, quindi non basta l'avviso, va anche sospesa la vendita sul sito.

**Se manca un pezzo** si sente il cliente prima di spedire e si concorda:

- vuole il resto: su Shopify si toglie l'articolo che manca, senza rimetterlo in magazzino, e si incassa l'importo
  nuovo. L'incasso parziale si può fare una volta sola (più volte solo con Shopify Plus);
- non lo vuole: si annulla tutto prima di incassare;
- non risponde a due tentativi in due giorni di apertura, una chiamata il primo e un messaggio il secondo: si annulla
  tutto, con un'email di spiegazione e scuse. Il numero di telefono va reso obbligatorio nell'ordine.

Il gestionale segue da solo quello che si fa su Shopify, finché l'ordine non è spedito: tolto l'articolo che manca,
l'ordine si registra con il resto e il nuovo importo; annullato, la merce torna in giacenza. Se qualche pezzo era già
nel pacco, compare in Da risolvere come "Da rimettere a posto". Dopo la spedizione non cambia più niente: la merce
che torna si registra da Reso, e il rimborso resta solo su Shopify.

Annullando un ordine non incassato il pagamento diventa `VOIDED` e Shopify avvisa il cliente con un'email, il cui testo
si può cambiare. Da verificare: quali pagamenti immediati, oltre alla carta, permettono l'incasso manuale.

## Per la tappa 4

Dalla documentazione di Shopify (versione 2026-10):

- `discountedTotalSet` di una riga non comprende gli sconti sull'intero ordine: all'importo originale va
  tolta la somma di `discountAllocations`, o si registrerebbero totali troppo alti.
- La data dell'ordine è `createdAt`, non `processedAt`, che può essere messa nel passato: decide se un ordine
  è precedente al collegamento.
- Si legge e si scrive la quantità `available`, non `on_hand`: solo la prima cala quando arriva un ordine.
- Di `displayFinancialStatus` valgono come pagati `PAID` e `AUTHORIZED`: con l'incasso manuale l'importo è bloccato e
  l'ordine va preparato. `PENDING` e `PARTIALLY_PAID` restano in sospeso; `EXPIRED` e `VOIDED` potrebbero non essere pagati mai e vanno chiusi a mano; i rimborsi
  (`REFUNDED`, `PARTIALLY_REFUNDED`) si trattano nella tappa 5.
- Le righe di un ordine vanno lette con `currentQuantity`, che non conta i pezzi tolti, saltando quelle a zero; un ordine
  con `cancelledAt` è annullato.
- Un ordine è evaso, cioè spedito o ritirato in negozio, quando `displayFulfillmentStatus` è `FULFILLED`: serve per
  concludere da soli gli ordini preparati direttamente su Shopify.
- `inventorySetQuantities` richiede `changeFromQuantity` e una chiave `@idempotent`.
- Senza un permesso apposta si leggono solo gli ordini degli ultimi 60 giorni.
- Una variante di cui Shopify non tiene il conto si venderebbe senza limite: va segnalata.
- Gli ordini vanno richiesti con qualche minuto di margine all'indietro; i ripetuti non fanno danni.

## Da verificare con un negozio vero

- Un ordine è già leggibile nel momento in cui Shopify ne scala la quantità? Se no, un aumento va inviato
  solo quando due cicli di seguito lo confermano. Lo stesso vale per le bozze d'ordine che riservano pezzi.
- Se in un invio una sola quantità è cambiata, Shopify rifiuta tutto o solo quella? Il ciclo regge in
  entrambi i casi, purché il collegamento risponda che l'invio non è riuscito per intero.
- Quali permessi servono per leggere gli ordini senza i dati personali dei clienti?
- Durata e rinnovo delle credenziali.
