"""Avvio del gestionale.

Se il programma non riesce a partire, di solito dopo un aggiornamento difettoso,
mostra una finestra essenziale da cui si può tornare alla versione precedente.
Per questo qui si importa il minimo e tutto il resto si carica sotto controllo.
"""
import logging
import os
import sys

from db import BACKUP_DIR, BASE_DIR, DB_PATH, LOG_PATH

logger = logging.getLogger('gestionale')


def configura_logging():
    """Log su file: in un programma con finestre nessuno legge un print()."""
    logging.basicConfig(filename=LOG_PATH, level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')


def riavvia():
    os.execv(sys.executable, [sys.executable] + sys.argv)


def torna_indietro(commit):
    """Salva il database e rimette la versione indicata. Ritorna l'errore, o '' se è andata bene."""
    import datetime
    import sqlite3
    from contextlib import closing

    import aggiornamento
    try:
        if os.path.exists(DB_PATH):
            os.makedirs(BACKUP_DIR, exist_ok=True)
            copia = os.path.join(BACKUP_DIR, f'pre-ripristino_{datetime.datetime.now():%Y%m%d-%H%M%S}.db')
            with closing(sqlite3.connect(DB_PATH, timeout=30)) as da, closing(sqlite3.connect(copia)) as a:
                da.backup(a)
    except (sqlite3.Error, OSError) as err:
        logger.exception("Backup prima del ripristino fallito")
        return f"Il backup dei dati non è riuscito: {err}"
    riuscito, messaggio = aggiornamento.rollback(commit)
    logger.info("Ritorno alla versione %s: %s", commit[:8], messaggio)
    return '' if riuscito else messaggio


def finestra_di_emergenza(errore):
    """Solo tkinter, senza i moduli del gestionale: potrebbero essere loro a essere rotti."""
    import tkinter as tk
    try:
        import aggiornamento
        precedente = aggiornamento.versione_precedente()
    except Exception:
        logger.exception("Versione precedente non disponibile")
        precedente = ''

    root = tk.Tk()
    root.title("Gestione Magazzino")
    root.configure(bg='white', padx=32, pady=28)
    carattere = 'Noto Sans'
    testo = ("I dati sono al sicuro. Prova a riaprire il programma; se non basta, "
             "torna alla versione precedente." if precedente else
             "I dati sono al sicuro. Prova a riaprire il programma. Se non basta, avvisa chi lo segue.")
    tk.Label(root, text="Il gestionale non è riuscito a partire", font=(carattere, -24, 'bold'),
             bg='white').pack(anchor='w')
    messaggio = tk.Label(root, text=testo, font=(carattere, -17), bg='white', justify='left', wraplength=560)
    messaggio.pack(anchor='w', pady=(10, 6))
    tk.Label(root, text=f"{type(errore).__name__}: {errore}\nDettagli in {os.path.join(BASE_DIR, LOG_PATH)}",
             font=(carattere, -14), fg='#535C58', bg='white', justify='left', wraplength=560).pack(anchor='w', pady=(0, 20))

    def ripristina():
        problema = torna_indietro(precedente)
        if problema:
            messaggio.configure(text=problema, fg='#A8261C')
            return
        root.destroy()
        riavvia()

    def riprova():
        root.destroy()
        riavvia()

    voci = [("Riapri il programma", riprova), ("Chiudi", root.destroy)]
    if precedente:
        voci.insert(1, ("Torna alla versione precedente", ripristina))
    riga = tk.Frame(root, bg='white')
    riga.pack(anchor='w')
    for nome, comando in voci:
        tk.Button(riga, text=nome, command=comando, font=(carattere, -16), padx=16, pady=8).pack(side='left', padx=(0, 12))
    root.mainloop()


def main():
    configura_logging()
    try:
        from applicazione import crea
        app = crea()
        app.avvia()
    except Exception as err:
        logger.exception("Avvio fallito")
        finestra_di_emergenza(err)
        return 1
    app.root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
