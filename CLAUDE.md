# CLAUDE.md — Gestione Magazzino

## Project Overview

This is a **desktop warehouse management system** ("gestionale") for a small Italian retail shop. It is a standalone Python/tkinter application with SQLite storage, barcode label printing on a Brother QL-700, self-update from GitHub, and automated daily shutdown via systemd. All UI, variable names, and comments are in Italian.

---

## Repository Structure

```
gestione_magazzino/
├── main.py                       # Guarded entry point: starts the app, or an emergency window with rollback
├── applicazione.py               # Main window: database access, backups, updates, page navigation
├── grafica/                      # GUI: stile, componenti, pagina, lavori, finestre, consultazione, gestione, online
├── operazioni.py                 # GUI-free operations: articles, movements, undo, lists, CSV rows
├── carrello.py                   # GUI-free sales cart and payment registration
├── sconti.py                     # GUI-free discounts: parsing, expiry, variants
├── negozio_online.py             # GUI-free online sales: quantities to publish, orders (no network yet)
├── ordini_online.py              # GUI-free order preparation: pieces taken, missing pieces, cancelled orders
├── sincronizzazione.py           # GUI-free sync cycle between the app and the online shop
├── shopify_simulato.py           # In-memory fake Shopify, for tests and the demo
├── prova_online.py               # Demo of online sales with fake data on a temporary database
├── db.py                         # Shared paths (DB, backup, log) and connetti() factory
├── inventario.py                 # GUI-free stock logic: giacenze, rettifiche, parsing input
├── setup_db.py                   # Database schema creation, migrations and views
├── aggiornamento.py              # Self-update from GitHub (git fast-forward, rollback)
├── riallinea.py                  # Realigns a diverged local copy to GitHub (run by hand)
├── importa_dati.py               # CSV import utilities for initial data loading
├── stampa_etichetta_brother.py   # Brother QL-700 label printing via CUPS (in use)
├── stampa_etichetta_niimbot.py   # Legacy NiimBot B1 Pro integration (no longer used)
├── test_gestionale.py            # Headless tests: parsing, stock, migrations, backup, updates
├── test_operazioni.py            # Headless tests: movements, cart, discounts, undo, exports
├── test_negozio_online.py        # Headless tests: online quantities and orders
├── test_sincronizzazione.py      # Headless tests: sync cycle, network faults, random sequences
├── test_ordini_online.py         # Headless tests: preparing, resolving and cancelling online orders
├── docs/shopify/                 # Shopify sync design and stages (progetto.md)
├── docs/interfaccia/             # Approved interface design (progetto.md) with mockups
├── avvia_gestionale.sh           # Shell launcher (activates venv, starts main.py)
├── Istruzioni.txt                # Setup, printer configuration and calibration notes
├── README.md                     # Project overview for humans
├── AGENTS.md                     # Same guide as this file, for other AI agents
├── .gitignore                    # Python-standard; excludes *.db, .venv, backups
├── ⁄etc⁄systemd⁄system⁄spegnimento-negozio.service   # Shutdown service
└── ⁄etc⁄systemd⁄system⁄spegnimento-negozio.timer     # Daily shutdown at 21:00
```

Note: the two systemd files sit in the repository root. Their names contain the
Unicode "fraction slash" (`⁄`, U+2044), not a real `/`, so they are plain files,
not a directory tree. They are meant to be copied to `/etc/systemd/system/`.

Runtime files (not committed; paths defined in `db.py`, anchored to the project folder):
- `magazzino.db`    — SQLite database (WAL mode)
- `backup/rolling/` — rolling backups, last 16 kept
- `backup/daily/`   — daily backup on application close
- `gestionale.log`  — application log

---

## Technology Stack

| Layer        | Technology                                                  |
|--------------|-------------------------------------------------------------|
| Language     | Python 3.x                                                  |
| GUI          | `tkinter` drawn on Canvas, Pillow for smooth corners        |
| Database     | `sqlite3` (built-in), WAL, foreign keys on                  |
| Label print  | `python-barcode`, `pillow`, CUPS (`lp`) → Brother QL-700    |
| Updates      | `git` via `subprocess` (`aggiornamento.py`)                 |
| Data I/O     | `csv` (built-in)                                            |
| Concurrency  | `threading` (backup worker, update check, async print jobs) |
| Logging      | `logging` to `gestionale.log`                               |
| Tests        | `unittest` (built-in)                                       |
| System       | `systemd` timer for automated daily shutdown                |

No web framework, no Docker, no CI/CD pipeline.

---

## Development Setup

```bash
# Create and activate virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install python-barcode pillow

# Initialize / migrate the database
python setup_db.py

# Import initial product catalog (requires dati.csv in cwd)
python importa_dati.py

# Import historical data (requires storico_carico.csv, storico_scarico.csv)
python importa_dati.py --storico

# Run the tests (headless, no display needed)
python -m unittest test_gestionale test_operazioni test_negozio_online test_sincronizzazione test_ordini_online

# Launch the application
./avvia_gestionale.sh
# or directly:
python main.py
```

Brother QL-700 printer setup (driver, CUPS queue named `QL700`, calibration) is
described step by step in `Istruzioni.txt`.

---

## Database Schema

Managed by `setup_db.py` (`inizializza_database(conn=None)`). Migrations are applied via dedicated `_migra_*` functions that inspect `PRAGMA table_info` and run `ALTER TABLE` only when a column is missing.

| Table                | Purpose                                | Key columns |
|----------------------|----------------------------------------|-------------|
| `articoli`           | Product catalogue                      | `codice` (PK), `descrizione`, `colore`, `taglia`, `prezzo_acquisto`, `prezzo_vendita`, `soglia_minima`, `attivo`, `sconto_percentuale`, `sconto_importo`, `sconto_fino_al` |
| `depositi`           | Warehouse locations                    | `id` (1=Negozio, 2=Box), `nome_deposito` |
| `fornitori`          | Suppliers                              | `id`, `ragione_sociale` (UNIQUE) |
| `transazioni`        | Payment transactions                   | `id`, `data_ora`, `totale`, `metodo_pagamento`, `sconto_percentuale`, `sconto_importo`, `sconto_causale` |
| `movimenti_magazzino`| All inventory movements                | `id`, `codice`, `quantita`, `tipo`, `id_deposito_origine`, `id_deposito_destinazione`, `data_ora`, `id_fornitore`, `riferimento_bolla`, `id_transazione`, `storico_passivo`, `nome_fornitore_storico`, `prezzo_unitario`, `sconto_percentuale`, `sconto_importo` |
| `articoli_online`    | Articles sold on the website           | `codice` (PK), `riserva`, `in_vendita`, `sul_sito` (last quantity confirmed by the site) |
| `ordini_online`      | Orders received from the website       | `id` (Shopify id), `numero`, `data_ora`, `pagato`, `id_transazione`, `problema`, `pronto_il`, `evaso_il`, `annullato_il`, `annullato_sul_sito` |
| `righe_ordini_online`| Lines of those orders                  | `id_ordine`, `id_riga`, `sku`, `sku_sito`, `merce`, `descrizione`, `quantita`, `importo` |
| `pezzi_presi`        | Pieces of an order already in its parcel | `id_ordine`, `codice`, `id_deposito`, `quantita` |
| `pezzi_da_riporre`   | Pieces left in a parcel after Shopify reduced or cancelled its order | `id_ordine`, `codice`, `id_deposito`, `quantita` |
| `stato_online`       | Sync bookmark and last outcome         | `chiave` (PK), `valore` |

An online order with `id_transazione` NULL is pending: `problema` says why and no stock has moved. `annullato_il` set means it was removed by hand; `evaso_il`, that Shopify reports it shipped or picked up.

View `v_giacenze` (created by `_crea_viste`) exposes `codice`, `giac_negozio`, `giac_box`. Use it instead of re-writing the stock formula in new queries.

Discount columns are all nullable. `sconto_fino_al` is `AAAA-MM-GG`; NULL together with a discount means "until sold out". On a sale row, `prezzo_unitario` is the price actually charged and `sconto_importo` is euros per piece; on a load row the discount columns hold the "until sold out" discount that the load ended, so that undoing it can restore it. `transazioni.sconto_importo` is what was really taken off the total.

Movement `tipo` values (constants in `inventario.py`):
- `1` — `CARICO` (inbound/purchase)
- `2` — `SCARICO` (sale)
- `3` — `RESO_CLIENTE` (customer return)
- `4` — `RESO_FORNITORE` (supplier return)
- `5` — `TRASFERIMENTO` (internal transfer Negozio ↔ Box)
- `6` — `RETTIFICA_POSITIVA`
- `7` — `RETTIFICA_NEGATIVA`
- `8` — `MODIFICA_ANAGRAFICA`

Stock calculation for a warehouse X:
```
giacenza = SUM(quantita WHERE id_deposito_destinazione=X) - SUM(quantita WHERE id_deposito_origine=X)
```
Only rows with `storico_passivo=0` count towards stock. `storico_passivo=1` marks historical import rows and cancelled movements.

---

## Application Architecture

Logic lives in the root modules and never imports `tkinter`; the GUI lives in `grafica/` and `applicazione.py`. The shop PC updates only the code, never the libraries: **do not add dependencies** and keep to Python 3.8 syntax.

### Logic modules

- `db.py` — `DB_PATH`, `BACKUP_*_DIR`, `LOG_PATH` and `connetti()`, which opens a connection with WAL, `busy_timeout` and `foreign_keys=ON`. Every module must get its connection and paths from here.
- `inventario.py` — constants, `giacenza()`, `giacenze()`, `registra_rettifica()`, `parse_prezzo()` / `parse_quantita()` (raise `ValoreNonValido` instead of silently returning 0), `euro()`, `codice_in_fondo()`.
- `operazioni.py` — `leggi_articolo()`, `registra_movimento()`, `anteprima_annullo()`, `annulla_movimento()`, `ultime_operazioni()`, search, suppliers and CSV rows. Raises `ScortaInsufficiente` when stock is short and the operator has not agreed to correct it.
- `carrello.py` — `Carrello` (in memory) and `registra_vendita()`. Stock moves only at payment. Row prices are fixed when the row changes, so the total shown is the total recorded.
- `sconti.py` — `Sconto` (percent or euros), `parse_sconto()`, `parse_scadenza()`, `imposta_sconto()`, `varianti()`.
- `negozio_online.py` — `disponibili()`, `quantita_da_inviare()`, `registra_ordine()`, `riprova_sospesi()`, `abbina_codice()`. No network. Orders do not go through `Carrello`: the price is the one already paid, and missing stock leaves the order pending instead of being corrected. Until it ships, an order follows the changes and the cancellation made on Shopify. See `docs/shopify/progetto.md`.
- `ordini_online.py` — `prendi()` (one reading, one piece), `non_si_trova()`, `annulla()`, `riapri()`, `conteggi()`, `impegni()`, `vendi_al_banco()`. The customer in the shop has precedence: selling a piece promised online takes it from the most recent order. Reading pieces is optional: an order shipped from Shopify closes by itself.
- `sincronizzazione.py` — `sincronizza(leggi, scrivi, negozio)`: one full cycle, safe to interrupt anywhere and repeat. `negozio` is any object with `adesso()`, `varianti()`, `ordini(dal)`, `invia(variazioni)`; today only `shopify_simulato.ShopifySimulato`. Quantities must be read **before** orders, or pieces just ordered go back on sale.
- `aggiornamento.py` — `controlla()`, `applica()`, `rollback(commit)`, `versione_precedente()`. Updates only via `git pull --ff-only`; refuses with uncommitted local changes or divergent history; every git command has a timeout.

Logic functions take `conn` or `cursor` and never commit.

### GUI

- `main.py` — imports the minimum; if the app cannot start it opens an emergency window that can go back to the previous version.
- `applicazione.py` — `Applicazione`: `leggi()`, `scrivi()`, `vai()`, `dati_cambiati()`, backups, updates, label printing, shutdown. Pages receive it as `app`.
- `grafica/stile.py` — colours, fonts, scale. Sizes are design units: always go through `px()` and `font()`.
- `grafica/componenti.py` — buttons, fields, lists, tables, `Finestra` (in-window dialog) and `conferma()`.
- `grafica/pagina.py` — `Pagina`, the common page skeleton (coloured band, result line, body).
- `grafica/online.py` — `Online` and its dialogs. It exists only if `Applicazione` receives a `negozio`; `main.py` does not pass one yet, so the shop sees nothing of it. Try it with `python prova_online.py`.
- `grafica/lavori.py` — `Vendita`, `Carico`, `Reso`, `Sposta`. `grafica/consultazione.py` — `Articoli`, `Fornitori`, `Riepilogo`. `grafica/finestre.py` and `grafica/gestione.py` — dialogs.

### Rules of the interface

The barcode reader is a keyboard: it types the code and then Enter. Therefore:

1. **Enter never presses a button**, saves or confirms. Buttons answer to click and space bar.
2. After every click the cursor goes back to the code field; characters typed elsewhere are sent there.
3. **Every reading gets a visible answer.** If a dialog or question is open the code is discarded, and the interface says so.
4. A question opens under the mouse: answers that change data go through `Calma`, which ignores clicks closer than 0.6 s to the previous one.
5. Codes are text. Never read them back from a table widget: Tk turns `0001` into `1`.
6. The scale follows the window (`stile.adatta()`): after a resize every page is destroyed and rebuilt. Whatever the operator typed or chose must be in `Pagina.stato()` / `riprendi()`, or it is lost.
7. What arrives from the website is shown by `Applicazione._rinfresca()`, which waits while a dialog is open or the mouse is on a list, so that no button moves under a click.
8. Red is only for problems. Texts are in Italian, with real accents, and say what happened and what to do.

### Method Naming Conventions

Names are in Italian. `_*` is private; `su_*` parameters are callbacks for what the operator does, `al_termine` for completed work.

---

## Common Code Patterns

### Database writes
From a page, so that errors end up on the page itself:
```python
riuscito, esito = self.scrivi(lambda c: registra_movimento(c, CARICO, codice, quantita, destinazione=NEGOZIO))
if riuscito:
    self.app.dati_cambiati([codice])
```
`scrivi()` is one transaction: commit at the end, rollback on any exception. Never call `conn.commit()` by hand. `ScortaInsufficiente` reaches the caller, which must ask the operator.

### Database reads
```python
articolo = self.app.leggi(leggi_articolo, codice)      # funzione(conn, *argomenti), under the lock
```

### Parsing operator input
```python
try:
    prezzo = parse_prezzo(campo.valore, "Prezzo")
except ValoreNonValido as err:
    self.segnala(str(err), campo, row=5, column=2)
    return
```

### Async operations (printing / backups / updates)
```python
self.app.in_sottofondo(lavoro, al_termine)      # al_termine(risultato) runs on the GUI thread
```
Never touch tkinter from a worker thread, not even with `after`: use `in_sottofondo()` or `sul_thread_grafico()`.

### Schema Migration
```python
def _migra_nuova_colonna(cursor):
    cursor.execute("PRAGMA table_info(articoli)")
    colonne = [col[1] for col in cursor.fetchall()]
    if 'nuova_col' not in colonne:
        cursor.execute("ALTER TABLE articoli ADD COLUMN nuova_col TEXT DEFAULT ''")
```
Add the call to the migration list in `inizializza_database()` and a test in `TestMigrazioni`.

---

## Label Printing Module (`stampa_etichetta_brother.py`)

Prints Code128 barcodes on a Brother QL-700 (62 mm DK continuous roll, 62×29 mm label) through the CUPS queue `QL700`. `applicazione.py` imports `stampa_etichetta_articolo` from here.

```bash
python stampa_etichetta_brother.py CODICE   # print one label
python stampa_etichetta_brother.py test     # diagnostic rectangle
```

Key constants at the top of the file:
- `NOME_STAMPANTE` — CUPS queue name (`QL700`; do not use the A4 queue `Stampante`)
- `CUPS_PAGE_SIZE` — must be a format listed by `lpoptions -p QL700 -l` (custom PageSize is rejected)
- `LABEL_H_MM`, `MARGIN_TOP_MM`, `BARCODE_H_MM`, `TEXT_H_MM` — the only values to touch for calibration
- `DEBUG_SAVE_IMAGE` — set to `True` to save generated images to `/tmp/` without printing

`stampa_etichetta_niimbot.py` is kept for reference only; the NiimBot printer is no longer in use.

---

## Testing

```bash
python -m unittest test_gestionale test_operazioni test_negozio_online test_sincronizzazione test_ordini_online
```

All files run headless (no display, no GUI import) on in-memory databases and temporary git repositories. Run them before every commit; keep new business logic in the root modules so it can be tested here.

The GUI is tested by hand or on an invisible display, always on a temporary database: set `db.DB_PATH` and the backup folders before importing `applicazione`. Never use the real `magazzino.db`. For labels, `DEBUG_SAVE_IMAGE = True` lets you inspect the output without a printer.

---

## Git Conventions

- AI work happens on the `claude/...` branch assigned to the session, merged through a pull request
- Commit messages are written in Italian, plain imperative or past-participle style (e.g., `"Aggiunto sistema di backup"`)
- No conventional-commits format (no `feat:`, `fix:` prefixes)
- `*.db`, `.venv/`, `backup/`, `.claude/` are in `.gitignore` — never commit them
- The shop machine updates itself by fast-forwarding `main`: never rewrite history on `main`

---

## Key Business Rules

1. **Dual warehouse**: Inventory is tracked separately for *Negozio* (shop floor, id=1) and *Box* (storage, id=2).
2. **Minimum stock threshold**: `soglia_minima` defaults to 2 units; the app warns when stock falls below it.
3. **Movement undo**: the *Annulla* button of a row cancels it, after confirmation, by setting `storico_passivo = 1` (no DELETE). The total of the linked sale is recomputed from the prices actually charged.
4. **Soft delete**: articles are archived (`attivo = 0`), never physically deleted, so their history and reports stay consistent. "Mostra archiviati" and "Ripristina" bring them back.
5. **Historical data**: Rows with `storico_passivo=1` represent pre-system imports or cancelled movements and are excluded from stock.
6. **Supplier name snapshot**: `nome_fornitore_storico` preserves the supplier name in movement rows even if the supplier record is later deleted.
7. **Invalid input is rejected**: a price or quantity that cannot be parsed stops the operation; it is never silently turned into 0.
8. **Rolling backups**: Every 30 minutes during operation (`INTERVALLO_BACKUP = 1800`); the last 16 are kept (`MAX_BACKUP_ROLLING`). A final daily backup is saved on clean application exit. Backups use the SQLite online backup API, never a file copy of the open database.
9. **Self-update**: at startup the app checks GitHub in the background; updating requires confirmation, takes a database backup first and restarts the app.
10. **Discounts**: the full price stays in the catalogue. An article discount ends on its date, or, if "until sold out", when new goods arrive with no stock left. A discount on the total applies only to the sale in progress.
11. **Automatic shutdown**: A systemd timer triggers a system poweroff at 21:00 daily — this is intentional store-closing automation.
