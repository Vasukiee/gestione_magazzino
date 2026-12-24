# Vendita online: le schermate

Stato: **approvato e costruito il 24/12/2026**. Disegni in `bozzetti/`: da 01 a 10 sono schermate a 1366x768, 11 e 12
sono fogli che raccolgono le varianti. Ordini e quantità sono inventati, ma tornano da un disegno all'altro.

## L'idea

Una sola pagina nuova, **Online**. La scelta degli articoli sta in Articoli, con una finestra sul modello
di Sconto. In cassa non c'è nessun gesto nuovo. Finché la vendita online non è attiva, il gestionale resta
identico a oggi.

## I disegni

| Disegno | Che cosa mostra |
|---|---|
| 01 | Vendita la mattina: con il carrello vuoto un promemoria dice quanti ordini aspettano |
| 02 | In cassa si legge un pezzo già venduto online (superato: vedi la decisione 2) |
| 03 | Online, Da preparare: si prende il pezzo, si legge, e lo schermo dice in quale pacco va |
| 04 | Il pezzo non si trova |
| 05 | Online, Da risolvere: gli ordini fermi, con il motivo e il rimedio |
| 06 | Abbinare un codice sbagliato leggendo il pezzo |
| 07 | Articoli, filtro Online: quanti pezzi mostra il sito |
| 08 | La finestra di un articolo online, con la riserva e il conto delle quantità |
| 09 | Sito non aggiornato perché manca la rete |
| 10 | Online, Conclusi: gli ordini pronti e quelli annullati |
| 11 | Domande di conferma e risposte alla lettura |
| 12 | Prima messa online, avvisi nelle finestre esistenti, barra nella finestra più piccola |

## Le regole

**In cassa**

- Un ordine nuovo non interrompe mai una vendita: cambia solo il numero sulla linguetta, cioè gli ordini da
  preparare più quelli da risolvere. La tacca rossa c'è solo se qualcosa va risolto.
- Annulla su una vendita online porta all'ordine: non si annulla mezza vendita.
- Un ordine che arriva mentre il mouse è su un elenco non sposta le righe; il numero sulla linguetta cambia lo stesso.
- Un pezzo promesso online e non ancora preso si vende lo stesso: vedi la decisione 2.

**Preparare**

- L'elenco è di pezzi, non di ordini: prima quelli nel Box, poi quelli in Negozio. Scorre tutto insieme e
  ogni gruppo dice quanti pezzi restano.
- Una lettura vale un pezzo e va all'ordine più vecchio che lo chiede. Si salva subito. Letto l'ultimo pezzo,
  l'ordine è pronto da solo. "Rimetti" toglie una lettura fatta per sbaglio.
- Un clic su una riga mostra il suo ordine; "Metti nel pacco" compare solo dopo una lettura accettata.
- Una lettura in Da risolvere o in Conclusi vale come in Da preparare: apre quell'elenco e risponde lì.
- Elenco, ordine scelto ed esito restano se la finestra cambia misura o se arriva un altro ordine.

**Il pezzo non si trova**

- La giacenza di quel deposito va a zero. Vale per tutti gli ordini che aspettano quell'articolo da lì: si
  servono dall'altro deposito a partire dal più vecchio, chi resta senza torna da risolvere.
- I pezzi già presi restano presi, anche se l'ordine si ferma e riparte.

**Da risolvere**

- Un ordine in attesa del pagamento si vede in grigio e non entra nel conteggio.
- "Annullato su Shopify" toglie l'ordine a mano, dopo una conferma. Se era già una vendita la annulla e dice
  quali pezzi rimettere a posto. Il pulsante si chiama così perché "Chiudi" si capirebbe come "ho finito".
- Un ordine ridotto o annullato su Shopify si aggiorna da solo. I pezzi che erano già nel pacco compaiono come "Da
  rimettere a posto", finché non si preme "Rimessi a posto".
- "Non è merce" si può premere solo se non è stato letto un articolo.
- Ogni azione ricontrolla l'ordine prima di scrivere: può essere cambiato a finestra aperta.

**Il sito**

- La riserva iniziale è 0.
- Il rosso per la rete arriva dopo 30 minuti, nel piede di ogni pagina; subito se l'accesso è rifiutato.
- Nella scheda di Articoli la riga del sito prende il posto di Soglia minima. Nella finestra più piccola
  Negozio e Box vanno su una riga sola.
- Colonna destra: i pulsanti stanno fermi in fondo; un elenco lungo finisce con "e altri 3".

## Differenze dai disegni

- I gruppi Box e Negozio di Da preparare sono righe dello stesso elenco, così scorre tutto insieme.
- "Annullato su Shopify", per un ordine fermo, dice quale articolo riguarda e non quanti pezzi tornano sul sito.
- Un ordine già pronto rimesso da preparare conserva i pezzi presi e si conclude con il pulsante "È pronto":
  rileggere un pezzo poteva completare l'ordine di un altro cliente.
- "Rimetti" compare anche quando dell'articolo è stato letto solo qualche pezzo.
- Leggendo un pezzo chiesto da un ordine fermo, non pagato o già spedito, la risposta lo dice.
- Rimettere un ordine tolto fa dimenticare i codici abbinati a mano: è il modo per correggerne uno sbagliato.

## Decisioni

Prese con chi gestisce il negozio il 24/12/2026.

1. **I pacchi** li prepara e spedisce il negozio, lavorando soprattutto da Shopify. Leggere i pezzi qui è un aiuto,
   **non un passaggio obbligato**: un ordine che su Shopify risulta spedito o ritirato si conclude da solo.
2. **Sull'ultimo pezzo ha la precedenza il cliente in negozio.** In Vendita i pezzi promessi online e non ancora
   presi si vendono senza domande: l'esito lo dice, l'ordine più recente cede il suo e si serve dal Box, oppure
   torna da risolvere. Un pezzo già letto per un pacco non si tocca. In Sposta e Reso a fornitore la domanda
   resta, perché lì non c'è un cliente che aspetta. Il disegno 02 mostra la scelta di prima.
3. **Chi ordina online riceve la conferma dopo**, quando il negozio ha controllato che il pezzo ci sia. Come farlo
   con Shopify è scritto in `progetto.md`.
4. **La riserva** la sceglie il negozio, articolo per articolo. Gli articoli vanno online un po' alla volta, man mano
   che ci sono foto e schede.
5. **Solo pagamenti immediati**: niente bonifico ordinario né pagamento al ritiro.
6. **Sconti e saldi valgono anche sul sito**: la tappa 6 serve davvero.
7. **Il ritiro in negozio** c'è, ed è il modo preferito. Il pezzo ritirato non va passato da Vendita: l'ordine è già
   una vendita.
