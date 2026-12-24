# Gestione Magazzino

Gestionale da banco per un piccolo negozio al dettaglio: cassa, carichi e scarichi,
resi, trasferimenti tra negozio e box, sconti, ricerca e anagrafica fornitori. Applicazione desktop in Python/tkinter con database SQLite locale.

## Funzionalità

- **Quattro lavori**, ognuno con il suo colore e il suo tasto: *Vendita* (F1), *Carico* (F2),
  *Reso* (F3) e *Sposta* (F4). Si legge il codice con il lettore, o lo si scrive e si preme
  Invio: l'operazione è fatta e la riga sotto dice che cosa è successo.
- **Sconti**: su un articolo o su tutte le sue taglie e colori, in percentuale o in euro,
  fino a una data, fino a esaurimento scorte o solo per la vendita in corso. Più uno sconto
  sul totale, con causale modificabile.
- **Due depositi**: giacenze separate per *Negozio* e *Box*. Se i pezzi non bastano il
  programma chiede prima di correggere la giacenza.
- **Annullo**: ogni operazione del giorno si annulla dal suo pulsante; resta nello storico.
- **Articoli e fornitori**: ricerca, filtri (in esaurimento, in sconto, archiviati),
  modifica, archiviazione e ripristino.
- **Riepilogo**: pezzi e valore del magazzino a prezzo di acquisto e di vendita.
- **Esportazione CSV**: storico movimenti, giacenze e report anomalie.
- **Etichette barcode**: stampa Code128 su Brother QL-700 tramite CUPS.
- **Backup automatici**: un backup ogni 30 minuti (ne vengono conservati 16) e uno
  giornaliero alla chiusura.
- **Aggiornamento da GitHub**: all'avvio il gestionale controlla se ci sono novità e,
  su conferma, si aggiorna facendo prima un backup del database. Se una versione nuova
  non parte, una finestra permette di tornare alla precedente.
- **Spegnimento serale**: un timer systemd spegne il computer del negozio alle 21:00.

## Requisiti

- Linux con Python 3.8 o successivo e tkinter
- `git` (per gli aggiornamenti automatici)
- CUPS e driver Brother QL-700 (solo per la stampa etichette)

## Installazione

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install python-barcode pillow
python setup_db.py
```

Per caricare il catalogo iniziale da `dati.csv` e lo storico da
`storico_carico.csv` / `storico_scarico.csv`:

```bash
python importa_dati.py
python importa_dati.py --storico
```

## Avvio

```bash
./avvia_gestionale.sh
```

Testi e pulsanti crescono e si riducono insieme alla finestra. Per tenerli di una misura fissa, per esempio `GESTIONALE_SCALA=1.25 ./avvia_gestionale.sh`.

## Riallineamento a GitHub

Se l'aggiornamento automatico non parte perché la copia locale e GitHub sono
divergenti, chiudere il gestionale e lanciare:

```bash
python3 riallinea.py
```

Lo script mostra cosa cambia, chiede conferma, salva il database e la vecchia versione,
poi rende la copia locale identica a GitHub. Se sul computer lo script non c'è ancora,
dalla cartella del gestionale:

```bash
git fetch origin
git show origin/main:riallinea.py > /tmp/riallinea.py
python3 /tmp/riallinea.py .
```

## Test

```bash
python -m unittest test_gestionale test_operazioni test_negozio_online test_sincronizzazione test_ordini_online
```

I test girano senza display su un database in memoria.

## Documentazione

- `Istruzioni.txt` — configurazione della stampante Brother, del timer di spegnimento
  e calibrazione delle etichette.
- `docs/interfaccia/` — progetto dell'interfaccia, con i bozzetti.
- `CLAUDE.md` / `AGENTS.md` — descrizione tecnica del codice (struttura, schema del
  database, convenzioni) usata anche dagli assistenti AI che collaborano al progetto.

## Autore

Sviluppato da Giovanni Poggi.
