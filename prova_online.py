"""Prova la vendita online con dati finti e uno Shopify simulato.

    python prova_online.py

Lavora su un database temporaneo, che sparisce alla chiusura: quello vero non
viene mai aperto, non si stampa e non si aggiorna niente. Ogni due minuti
qualcuno compra sul sito finto.
"""
import datetime
import os
import random
import sqlite3
import tempfile
import tkinter as tk

import db

ARTICOLI = (    # codice, descrizione, colore, taglia, costo, prezzo, Negozio, Box, pezzi sul sito finto o che cosa non va
    ('8001234501813', "Calze lunghe", "Bordeaux", "L", 2, 6.5, 7, 12, 19),
    ('0001234500259', "Camicia lino", "Blu", "S", 18, 49, 6, 3, 9),
    ('8001234500296', "Camicia lino", "Blu", "L", 18, 49, 0, 1, 1),
    ('8001234500333', "Camicia lino", "Panna", "M", 18, 49, 12, 1, 'manca'),
    ('8001234502146', "Cappello feltro", "Nero", "U", 14, 39, 1, 5, 'doppio'),
    ('8001234502072', "Cappello feltro", "Verde", "U", 14, 39, 0, 2, 3),
    ('8001234501554', "Cintura pelle", "Marrone", "95", 11, 32, 11, 5, None),
    ('8001234500777', "Felpa cappuccio", "Nero", "L", 17, 45, 3, 2, None),
    ('8001234500703', "Felpa cappuccio", "Panna", "M", 17, 45, 5, 2, None),
    ('8001234501036', "Giacca lana", "Verde", "M", 52, 139, 4, 3, None),
    ('8001234500111', "Maglia girocollo cotone", "Nero", "S", 9, 24.9, 1, 0, 1),
    ('8001234500074', "Maglia girocollo cotone", "Panna", "XL", 9, 24.9, 0, 2, None),
    ('8001234500518', "Pantalone chino", "Nero", "XL", 21, 59, 7, 0, None),
    ('8001234500555', "Pantalone chino", "Sabbia", "M", 21, 59, 2, 8, 10),
    ('8001234501258', "Sciarpa cashmere", "Bordeaux", "U", 22, 65, 2, 0, 'manca'),
    ('8001234501628', "Vestito midi", "Blu", "S", 27, 79, 1, 1, 2),
    ('8001234501739', "Vestito midi", "Nero", "M", 27, 79, 2, 0, 2),
    ('8001234501591', "Vestito midi", "Panna", "XL", 27, 79, 1, 0, 1),
)
ORDINI = (      # ore fa, pagato, righe (codice, quantità, importo, nome sul sito se il codice è sbagliato)
    (10.5, True, (('0001234500259', 1, 49, ''), ('8001234500111', 1, 24.9, ''))),
    (9.6, True, (('8001234500338', 1, 49, "Camicia lino panna, M"),)),
    (8.2, True, (('8001234500555', 1, 59, ''),)),
    (1, True, (('8001234501591', 1, 79, ''),)),
    (0.8, True, (('8001234501813', 2, 13, ''),)),
    (0.7, True, (('8001234502072', 3, 117, ''),)),
    (0.5, False, (('0001234500259', 1, 49, ''),)),
)


def prepara_cartella(cartella):
    """Da chiamare prima di importare applicazione: da qui in poi il database vero non esiste."""
    db.DB_PATH = os.path.join(cartella, 'prova.db')
    db.BACKUP_DIR = os.path.join(cartella, 'backup')
    db.BACKUP_ROLLING_DIR = os.path.join(db.BACKUP_DIR, 'rolling')
    db.BACKUP_DAILY_DIR = os.path.join(db.BACKUP_DIR, 'daily')
    db.LOG_PATH = os.path.join(cartella, 'prova.log')
    db.assicura_cartelle()


def riempi(conn):
    """Articoli nel database. Restituisce lo Shopify simulato, con i suoi ordini."""
    import negozio_online
    import operazioni
    from inventario import BOX, CARICO, NEGOZIO
    from shopify_simulato import ShopifySimulato
    cursore, varianti = conn.cursor(), [('8001234500338', 5)]
    for codice, descrizione, colore, taglia, costo, prezzo, negozio, box, sito in ARTICOLI:
        operazioni.crea_articolo(cursore, codice, descrizione, colore, taglia, costo, prezzo)
        for deposito, pezzi in ((NEGOZIO, negozio), (BOX, box)):
            if pezzi:
                operazioni.registra_movimento(cursore, CARICO, codice, pezzi, destinazione=deposito, bolla='1182')
        if sito is not None:
            negozio_online.metti_online(cursore, codice)
        if sito == 'doppio':
            varianti += [(codice, 3), (codice, 3)]
        elif isinstance(sito, int):
            varianti.append((codice, sito))
    # La merce c'era già da ieri: oggi in Ultime operazioni si vede solo quello che succede.
    cursore.execute("UPDATE movimenti_magazzino SET data_ora = datetime('now', '-1 day')")
    conn.commit()
    adesso = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    sito = ShopifySimulato(*varianti, inizio=adesso - datetime.timedelta(hours=11))
    collegato = sito.adesso()
    cursore.execute("INSERT INTO stato_online VALUES ('collegato_dal', ?), ('ordini_letti_fino_a', ?)", (collegato, collegato))
    conn.commit()
    for ore, pagato, righe in ORDINI:
        sito.vai_alle(adesso - datetime.timedelta(hours=ore))
        sito.ordina(*[riga[:3] for riga in righe], pagato=pagato, nomi=[riga[3] for riga in righe])
    sito.vai_alle(adesso)
    return sito


def crea(cartella):
    prepara_cartella(cartella)
    import aggiornamento
    from applicazione import Applicazione
    from setup_db import inizializza_database

    class Prova(Applicazione):
        """Come quella vera, ma senza stampante e senza aggiornamenti."""

        def stampa_etichetta(self, codice, al_termine):
            self.root.after(500, lambda: al_termine(False, "In questa prova non si stampa"))

        def controlla_aggiornamenti(self, al_termine=None, proponi=False):
            self.stato_aggiornamento = "In questa prova non ci si aggiorna"
            self.esito_aggiornamento = aggiornamento.EsitoControllo(aggiornamento.NON_DISPONIBILE, self.stato_aggiornamento)
            if al_termine:
                self.root.after(300, lambda: al_termine(self.esito_aggiornamento))

    conn = sqlite3.connect(db.DB_PATH)
    inizializza_database(conn)
    sito = riempi(conn)
    conn.close()
    root = tk.Tk(className='Prova')
    app = Prova(root, sito)
    root.title("PROVA CON DATI FINTI - Gestione Magazzino")
    return app, sito


def qualcuno_compra(app, sito):
    """Un cliente finto ogni due minuti, se trova qualcosa."""
    from shopify_simulato import Esaurito
    codice, prezzo = random.choice([(a[0], a[5]) for a in ARTICOLI if isinstance(a[8], int)])
    try:
        sito.ordina((codice, 1, prezzo))
        app.sincronizza()
    except Esaurito:
        pass
    app.root.after(120000, lambda: qualcuno_compra(app, sito))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='prova_online_') as temporanea:
        applicazione_di_prova, negozio_finto = crea(temporanea)
        applicazione_di_prova.root.after(120000, lambda: qualcuno_compra(applicazione_di_prova, negozio_finto))
        applicazione_di_prova.avvia()
        applicazione_di_prova.root.mainloop()
