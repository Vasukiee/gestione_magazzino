# Nuova interfaccia "Postazione"

Stato: approvato il 23/12/2026, con l'aggiunta degli sconti. Bozzetti nella cartella `bozzetti/`.

## Perché

L'interfaccia attuale sembra vecchia ed è facile da usare male. Il negozio riceve gli
aggiornamenti ma non rimanda informazioni: chi sta al banco finora non ha segnalato
problemi, e potrebbe essersene dimenticato. L'errore deve quindi vedersi da solo sullo schermo.

**Obiettivi**

- Si capisce da due metri quale lavoro è in corso (vendere, caricare, rendere, spostare).
- Ogni lettura di codice dà una risposta visibile, sempre nello stesso punto.
- Il gesto prudente è sempre quello più facile.
- Aspetto attuale e sobrio, da strumento di negozio.

**Non obiettivi**

- Altre funzioni nuove oltre agli sconti (grafici, utenti, notifiche, statistiche di vendita).
- Cambiare stampa etichette, backup o modo di aggiornare. Al CSV Storico si aggiungono solo
  colonne in fondo: Prezzo applicato, Sconto articolo, N. vendita, Sconto sul totale, Causale. Il
  database riceve solo colonne facoltative: la versione attuale continua a funzionare anche dopo.
- Supporto dedicato al touch (i pulsanti grandi restano comunque comodi).

**Sarebbe un fallimento se**

- una vendita al banco richiedesse più gesti di oggi;
- il PC del negozio non ripartisse dopo l'aggiornamento;
- sembrasse un modello preconfezionato: sfumature, emoji, riquadri ovunque, frasi motivazionali.

## Vincoli

- Il PC del negozio aggiorna solo il codice (`git pull --ff-only`), **non le librerie**. Si
  possono usare solo `tkinter` e Pillow, che c'è perché lo importa la stampa etichette. Il suo
  modulo `ImageTk` oggi lo importa `ttkbootstrap`; se mancasse, i componenti si disegnano con il
  solo `tkinter`, senza impedire l'avvio.
- Versioni di Python e Tk in negozio non note: sintassi compatibile con Python 3.8.
- Monitor e caratteri del negozio non sono noti. Riferimento 1366x768, minimo 1180x660.
- Il lettore di codici scrive il codice e poi Invio, come una tastiera.
- Restano valide nella sostanza le regole di `CLAUDE.md`. Cambiano due gesti: l'annullamento
  passa dal doppio clic al pulsante Annulla, e "Mostra archiviati" diventa un filtro.

## Alternative considerate

**Aspetto.** Tre bozzetti: *Banco* (elegante, ma i lavori si somigliano), *Registro* (più
carattere, ma il lavoro in corso si nota poco) e *Postazione*. Scelta: **Postazione**.

**Costruzione:**

1. *Ridipingere `main.py` com'è.* Meno righe da cambiare, ma il file contiene insieme grafica
   e operazioni sul database: ogni pagina nuova lo aggroviglierebbe di più.
2. *Rifare la parte grafica in moduli separati e spostare le operazioni in un modulo senza
   grafica.* Più lavoro, ma vendite, annullamenti e carrello diventano provabili con i test.
   **Scelta.**
3. *Passare a Qt o a una pagina web.* Richiede librerie nuove: scartata per il vincolo sopra.

`ttkbootstrap` non viene più usato: la versione installata in negozio non è nota e potrebbe
disegnare i componenti in modo diverso. Provato: con `tkinter.ttk` (tema `clam`) e Pillow gli
otto bozzetti già visti escono identici, punto per punto.

## Struttura della finestra

Dall'alto in basso, uguale in tutte le pagine:

1. **Linguette.** A sinistra i lavori con il loro tasto: F1 Vendita, F2 Carico, F3 Reso,
   F4 Sposta. A destra, più discrete: Articoli, Fornitori, Riepilogo.
2. **Fascia colorata.** Nome del lavoro in grande, una riga che dice dove va la merce, campo
   codice, quantità e i dati propri del lavoro. Campo e quantità non cambiano mai posizione.
3. **Riga di esito.** Che cosa è appena successo, con le giacenze.
4. **Corpo** della pagina.
5. **Piede.** "Sviluppato da Giovanni Poggi" a sinistra, ultimo backup a destra. Se il backup
   fallisce, qui compare in rosso finché uno non riesce. Il thread dei backup comunica solo
   con `root.after`.

| Lavoro | Colore | Testo | Velo dell'esito |
|---|---|---|---|
| Vendita | `#1F5646` | bianco | `#E1ECE7` |
| Carico | `#DBAA3C` | `#1C2321` | `#FAF0D9` |
| Reso | `#6F4460` | bianco | `#F0E7ED` |
| Sposta | `#2C5F8E` | bianco | `#E2ECF5` |
| Pagine di consultazione | `#C9D0CC` | `#1C2321` | `#F3F5F4` |

Testo `#1C2321`, secondario `#535C58`, fondo `#E9ECEA`, tabelle bianche, filetti `#D5DAD7`.
Rosso `#A8261C` solo per i problemi. Contrasto dei testi attivi almeno 4,5:1.
Carattere: il primo disponibile tra Noto Sans, Open Sans, Liberation Sans, DejaVu Sans.

Misure in pixel, moltiplicate per una scala che segue la finestra: 1 fino a 1366x768, poi cresce in
proporzione, a scatti di 0,05, fino a 3. Non scende mai sotto la densità dello schermo divisa per 96
(la maggiore tra `Xft.dpi` e `winfo_fpixels('1i')`). Quando la finestra cambia misura le pagine si
rifanno e ritrovano quello che c'era scritto o scelto. Si può fissare con `GESTIONALE_SCALA`. La
finestra si apre massimizzata.
Lo spazio in più va alle liste e al corpo; la colonna destra resta larga 380.

## Regole comuni ai quattro lavori

- **Si apre su Vendita.** (Oggi si apre su Carico.)
- **Il cursore torna sempre nel campo codice** dopo un'operazione o un clic, tranne mentre si
  scrive in un altro campo o è aperta una finestra.
- **Invio non attiva mai un pulsante**, in nessuna pagina: i pulsanti rispondono a clic e barra
  spaziatrice. Così una lettura fuori posto non incassa e non conferma.
- **Quantità:** pulsanti − e +, oppure scritta a mano; Invio riporta al campo codice. Torna a 1
  dopo ogni lettura, qualunque sia l'esito, e cambiando lavoro. Sono ammesse solo cifre, da 1 a
  9999: il resto viene rifiutato con un messaggio e l'operazione non parte. (Oggi una quantità
  vuota o zero diventa 1 in silenzio, una enorme passa.)
- **Etichetta del campo:** Codice da vendere, da caricare, reso, da spostare.
- **Esito:** Carico, Reso e Sposta mostrano la giacenza nuova e, sopra, "prima N" per il
  deposito cambiato. Vendita mostra la giacenza registrata, che cala solo al pagamento.
- **Errori** (articolo inesistente, database occupato, prezzo mancante): nella riga di esito,
  fondo rosso, finché non si legge un altro codice.
- **Cambiare lavoro non svuota il carrello.** Se contiene pezzi, la linguetta Vendita ne
  riporta il numero.
- **Codice sconosciuto:** in Vendita, Carico e Reso da cliente si apre "Nuovo articolo". In
  Sposta e in Reso a fornitore compare un errore: non può uscire merce mai registrata. (Oggi il
  reso a fornitore crea un articolo con giacenza −1.)
- **Articolo archiviato:** Carico, Reso da cliente e Sposta lo rimettono in elenco e l'esito lo
  dice. Vendita e Reso a fornitore funzionano, con la nota "Articolo archiviato". (Oggi la merce
  entra ma resta fuori da ricerca e riepilogo.)

**Ultime operazioni.** I movimenti di oggi presi dal database (oggi l'elenco vive in memoria e
sparisce alla chiusura): carichi, vendite, resi e spostamenti, dal più recente, massimo 200, con
scorrimento. `data_ora` è in UTC e va convertita in ora locale. Le righe importate dallo storico
senza ora completa sono escluse. Le righe annullate restano, in grigio, con scritto "Annullata".

**Annullare un'operazione.** Ogni riga ha Annulla. La conferma mostra articolo, quantità e
giacenza che risulterà; se scende sotto zero lo dice in rosso, ma non lo impedisce. Annullare
un'operazione forzata non toglie la correzione della giacenza, come oggi: chi l'ha forzata ha
dichiarato che i pezzi c'erano. La conferma mostra comunque il numero finale.

Per una vendita mostra anche il nuovo totale. Oggi l'annullo sottrae il prezzo attuale
dell'articolo, non quello incassato: se nel frattempo il prezzo è cambiato, il totale diventa
sbagliato. Si aggiunge a `movimenti_magazzino` la colonna facoltativa `prezzo_unitario`, con
migrazione e test, scritta a ogni vendita e usata per l'annullo. Per le vendite precedenti
all'aggiornamento la conferma dice che l'importo è stimato. Annullata l'ultima riga valida, il
totale della vendita è zero.

## Pagine

**Vendita.** Fascia: totale e numero di pezzi. A sinistra il carrello, con l'ultimo articolo in
cima ed evidenziato, e sotto le ultime operazioni. A destra Contanti, POS e, lontano, Svuota
carrello.

- Leggere di nuovo un articolo già nel carrello ne aumenta la quantità, invece di aggiungere
  una seconda riga.
- Sulla riga: − (minimo 1), + e Togli; Canc toglie la riga selezionata. Il + oltre la giacenza
  pone la domanda della scorta.
- La riga ricorda la quantità e fino a quale quantità è stata accettata la mancanza, **mai** i
  pezzi da correggere. La correzione si calcola nella transazione del pagamento: quantità meno
  giacenza in Negozio in quel momento, se positiva. Se lì manca merce senza consenso, non si
  incassa e compare la domanda. Se la quantità torna entro la giacenza, il consenso decade.
- Un articolo nuovo nato in Vendita viene creato subito, ma il suo carico automatico si scrive
  al pagamento. (Oggi si scrive subito e resta anche se la vendita non si fa.)
- Un articolo con prezzo zero non entra nel carrello: l'esito dice "Prezzo mancante".
- Se il prezzo cambia mentre l'articolo è nel carrello, la riga prende quello nuovo e l'esito lo
  segnala. Un articolo nel carrello non si può archiviare.
- Dopo il pagamento: esito "Vendita registrata, pagata con POS", importo ed elenco degli
  articoli; carrello vuoto; righe nuove evidenziate. Nessuna finestra.
- Con carrello vuoto Contanti e POS sono spenti. Nessun tasto rapido per incassare.
- Il carrello scorre; le ultime operazioni conservano almeno tre righe.

**Carico.** Fascia: fornitore (prima voce "Nessun fornitore") e numero di bolla. Restano
impostati finché non si cambiano, anche cambiando pagina, e l'esito di ogni carico li ripete. Il
fornitore è ricordato per identificativo: se viene eliminato torna "Nessun fornitore". Il carico
va in Negozio, come oggi. Nel campo bolla Invio riporta al codice; se il testo finisce con il
codice di un articolo esistente, viene tolto e l'esito avvisa di rileggerlo.

**Reso.** Fascia: Da cliente / A fornitore. Sotto il titolo si legge "da cliente, torna in
Negozio" o "a fornitore, esce dal Negozio". Entrando nella pagina riparte da cliente.

**Sposta.** Fascia: Box a Negozio / Negozio a Box. Entrando riparte da Box a Negozio.

**Scorta insufficiente** (Vendita, Reso a fornitore, Sposta). La domanda compare nella pagina,
sotto la fascia: "In negozio ne risulta 1, ne hai chiesti 3". Se l'articolo è già nel carrello:
"In negozio ne risultano 2, con questo sarebbero 3 nel carrello", con pulsanti "Lascia 2" e
"Porta a 3 e correggi la giacenza".

- In evidenza **Non aggiungere** (Vendita) o **Non registrare** (altri lavori). Secondario:
  "Aggiungi 3 e correggi la giacenza" o "Registra 3 e correggi la giacenza".
- In Vendita la correzione si scrive al pagamento, negli altri lavori subito: il testo lo dice.
- Finché non si risponde: campo, carrello, pagamenti, Annulla e cambio pagina sono bloccati.
- Esc equivale a Non aggiungere. **Invio non conferma nulla**, perché lo manda il lettore. Un
  codice letto in quel momento viene scartato e la riga avvisa "Codice non letto: prima
  rispondi alla domanda".

**Articoli.** Ricerca su codice, descrizione e colore, come oggi, ma parte da sola 200 ms dopo
l'ultimo tasto; Invio cerca subito e seleziona il testo, così la lettura seguente lo sostituisce.
Filtri con conteggio: Tutti, In esaurimento, Archiviati. Tabella con scorrimento, tacca rossa per
la scorta bassa. A destra la scheda con Modifica, Stampa etichetta e Archivia (o Ripristina).
Doppio clic apre Modifica. Il menu con il tasto destro resta. Archiviare un articolo con giacenza
mostra quanti pezzi usciranno dal riepilogo. L'esito della stampa compare sulla scheda.

**Fornitori.** Elenco a sinistra; a destra nome da aggiungere o modificare, ed Elimina in fondo.
Invio non salva: una lettura per sbaglio creerebbe un fornitore.

**Riepilogo.** Tabella Pezzi / Valore d'acquisto / Valore di vendita per Negozio, Box e Totale,
solo articoli attivi. Esportazioni Giacenze (con casella "Includi archiviati"), Storico e
Anomalie. Backup, aggiornamenti e "Archivia articoli a zero", con lo stato di ciascuno. In
fondo, piccola, la frase completa del piede attuale su valore di mercato e manutenzione.

## Sconti

Serve pronto prima del 6 gennaio, inizio dei saldi. Lo sconto si segna **mentre si vende**, un
articolo alla volta, senza ripassare l'archivio. Dalla volta dopo si applica da solo.

**In Vendita.** Ogni riga del carrello ha un pulsante discreto "Sconto", solo contorno. Se c'è uno
sconto diventa "−30%" (o "−5,00 €"), e sotto il prezzo nuovo resta quello pieno, barrato. Il pulsante apre una
finestra:

- **Quanto:** in percentuale (scelta iniziale) o in euro a pezzo, con un selettore %/€. Scelte
  rapide 10, 20, 30, 40, 50 per la percentuale e 1, 2, 3, 5, 10 per gli euro. La percentuale è un
  intero da 1 a 99; l'importo deve lasciare un prezzo maggiore di zero, per ogni taglia e colore
  a cui si applica. Accanto, il prezzo prima e dopo, aggiornato mentre si scrive.
- **Vale:** *fino a esaurimento scorte*, *fino al* (data compresa, `gg/mm/aaaa` o `gg/mm`, non
  passata) oppure *solo questa vendita*.
- **Per:** solo questo articolo (scelta iniziale) oppure tutti i colori e le taglie con la stessa
  descrizione, con il loro numero. Non proposto per "solo questa vendita".
- Tipo, valore, durata e data usati per ultimi sono già compilati; la data, a inizio giornata, è
  quella più lontana tra gli sconti in corso.
- Pulsanti: Applica sconto, Chiudi senza cambiare, e Togli lo sconto se ce n'è già uno.

**Regole**

- Il prezzo pieno dell'articolo non cambia mai: finito lo sconto si torna a quello. Il prezzo
  scontato è arrotondato al centesimo.
- *Fino al:* passata la data lo sconto smette di valere da solo.
- *Esaurimento scorte:* lo sconto finisce quando arriva merce nuova con Negozio e Box a zero;
  l'esito del carico lo dice. Così l'ultimo pezzo reso o una vendita annullata restano scontati,
  mentre il nuovo arrivo ha il prezzo pieno. Se arriva merce prima che finisca, lo sconto resta e
  l'esito lo ricorda.
- Ogni riga di vendita ricorda il prezzo applicato e lo sconto: compaiono in Ultime operazioni
  ("POS, sconto 30%") e nel CSV Storico.
- Vendita già pagata senza sconto per dimenticanza: si annulla la riga e si rivende.
- Riepilogo conta il magazzino a prezzo pieno, come oggi.

**Sconto sul totale.** Per i piccoli sconti di cortesia. Sotto Contanti e POS c'è il pulsante
discreto "Sconto sul totale", spento a carrello vuoto. La finestra chiede quanto (in euro come
scelta iniziale, rapide 1, 2, 3, 5, 10; oppure in percentuale, rapide 5, 10, 15, 20) e la causale,
già compilata con "Sconto cortesia" e modificabile. Mostra il totale prima e dopo.

- Quando c'è, la fascia riporta "Sconto cortesia −5,00 €" vicino al totale da pagare, e il
  pulsante mostra l'importo. Dalla stessa finestra si cambia o si toglie.
- Si somma agli sconti degli articoli. In percentuale si ricalcola se il carrello cambia. In euro
  resta fisso; se il carrello scende tanto da non coprirlo, lo sconto viene tolto e l'esito lo dice.
- Vale per una vendita sola: con il pagamento o svuotando il carrello si azzera.
- `transazioni.totale` è quanto si incassa davvero. Sconto e causale restano nella vendita.
- Annullando una riga, il nuovo totale è la somma delle righe rimaste meno lo sconto: ricalcolato
  se in percentuale, uguale se in euro, mai sotto zero. La conferma lo mostra.
- La causale vuota torna "Sconto cortesia". Lo sconto deve lasciare qualcosa da pagare.

**In Articoli.** Filtro "In sconto" con conteggio; la scheda mostra percentuale e scadenza, con lo
stesso pulsante per metterlo, cambiarlo o toglierlo (senza "solo questa vendita").

## Finestre

Solo quando serve compilare o decidere. Tutte disegnate da noi: quelle standard di Tk su Linux
hanno l'aspetto che vogliamo togliere. Resta quella di sistema per scegliere dove salvare un CSV.

- **Nuovo articolo:** descrizione, colore, taglia, costo, prezzo e, solo in Carico, la casella
  Stampa etichetta (spenta all'inizio; l'esito della stampa va nella riga di esito). Aperto da
  Vendita, il prezzo è obbligatorio.
- **Modifica articolo:** gli stessi campi più Pezzi in Negozio e Pezzi nel Box, che registrano
  una correzione solo se cambiati. Una giacenza già negativa non impedisce di salvare il resto.
- In entrambe Invio passa al campo successivo e non salva mai: oggi un codice letto con la
  finestra aperta finisce nella descrizione e salva. Un valore non valido è segnalato accanto
  al suo campo.
- **Conferme** (annulla operazione, archivia, elimina fornitore, archivia a zero, svuota
  carrello): cursore sulla scelta prudente, Esc annulla, Invio non conferma.
- **Aggiornamento disponibile:** all'avvio come oggi, stesso backup preventivo. Se il carrello
  contiene pezzi o è aperta una domanda o una finestra, aspetta; con pezzi nel carrello
  "Aggiorna e riavvia" è spento, perché il riavvio li perderebbe.

## Testi e numeri

- Importi `1.234,50 €`, allineati a destra, cifre a larghezza fissa. Nei campi modificabili
  senza punto delle migliaia (`1234,50`). Un prezzo come `1.500` oggi viene salvato come 1,50 €:
  va rifiutato con "Scrivi 1500 oppure 1,50". `12.50` resta valido.
- Parole uguali ovunque: Vendita, Carico, Reso, Sposta, Negozio, Box, Togli, Annulla.
- Frasi brevi e concrete. Lettere accentate vere, non apostrofi.

## Difetto da correggere insieme

La tabella di ricerca trasforma il codice `0001234501813` in `1234501813`. Modifica dà errore,
Archivia e Ripristina non fanno nulla senza avvisare o colpiscono un altro articolo, la stampa
produce **un'etichetta con il codice sbagliato**. Il codice va tenuto come testo, senza rileggerlo
dalla tabella; Archivia e Ripristina verificano di aver modificato una riga.

Da dire al negozio: ricontrollare e ristampare le etichette dei codici che iniziano per zero.

## Se la nuova versione non parte

`main.py` attiva il log per primo e carica il resto sotto controllo. Se l'avvio fallisce, scrive
l'errore in `gestionale.log` e mostra una finestra essenziale con "Torna alla versione
precedente". Il commit precedente è `ORIG_HEAD`, che git aggiorna a ogni `pull` (provato), quindi
vale anche per il primo passaggio, fatto dalla versione attuale. Prima si salva il database.
Limite: tornati alla versione attuale, l'avviso riproporrà quella guasta finché non se ne
pubblica una corretta; va rimandato con "Più tardi".

## Come si costruisce

- `operazioni.py` (senza grafica, con test): carrello, vendita, movimenti, annullamento,
  creazione e modifica articoli, ricerca, ultime operazioni, riepilogo, dati dei CSV. Riceve
  connessione o cursore, non fa commit. Si appoggia a `inventario.py`, che resta per giacenze,
  rettifiche e lettura dei valori.
- `grafica/`: `stile.py` (colori, caratteri, scala, immagini), `componenti.py` (pulsante,
  campo, quantità, liste, finestre), un file per pagina.
- `main.py`: avvio protetto. `applicazione.py`: connessione, transazioni, backup, aggiornamenti,
  navigazione.
- Nella stessa modifica si aggiornano README, Istruzioni e le guide tecniche.
- Pulsanti e campi devono reagire a passaggio del mouse, pressione e tastiera.

**Verifiche**

- Test automatici su `operazioni.py`: codici con zero iniziale, righe unite, correzione
  ricalcolata al pagamento (quantità ridotta, carico o spostamento nel frattempo, giacenza
  negativa), articolo nuovo tolto dal carrello, annullo con prezzo cambiato, articolo
  archiviato, ora locale, prezzo `1.500`, sconti (scadenza, esaurimento, varianti, solo questa
  vendita, annullo di riga scontata).
- Schermate reali di ogni pagina a 1180x660, 1366x768 e 1920x1080, e con densità
  1,25 e doppia.
- Prova da tastiera di ogni flusso con codice + Invio, anche con domande e finestre aperte.
- Avvio senza `ttkbootstrap`, aggiornamento dalla versione attuale alla nuova, avvio con un
  modulo rotto di proposito e ritorno indietro.
- Prova dal vivo di chi sviluppa prima dell'unione su `main`: da lì il negozio la riceve.

## Lasciato a chi costruisce

Nomi interni, suddivisione dei componenti, spaziature minori, testi di dettaglio coerenti con
quelli sopra, ordine dei lavori.
