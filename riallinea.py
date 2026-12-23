"""Riallinea la copia locale del gestionale alla versione su GitHub.

Serve quando l'aggiornamento automatico si rifiuta di partire perche' la
history locale e quella su GitHub sono divergenti (per esempio dopo una
riscrittura della history). GitHub fa sempre fede: alla fine il branch main
locale e' identico a origin/main, anche se prima era piu' avanti.

Uso:
    python3 riallinea.py             # cartella in cui si trova lo script
    python3 riallinea.py CARTELLA    # un'altra copia del gestionale

Regole di sicurezza:
  - con modifiche locali non committate si ferma senza toccare nulla;
  - mostra cosa cambia e chiede conferma;
  - prima di procedere salva il database in backup/ e il vecchio main in un
    branch backup/main-<data>, da cui si puo' tornare indietro;
  - database e backup non sono tracciati da git, quindi non vengono modificati.

Non importa altri moduli del progetto: deve funzionare anche copiato da solo
su un computer fermo a una versione vecchia.
"""
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime

BRANCH = 'main'
REMOTO = f'origin/{BRANCH}'
TIMEOUT_LOCALE = 15
TIMEOUT_RETE = 45


class RiallineamentoFallito(Exception):
    """Il riallineamento si e' fermato; il messaggio spiega il motivo."""


def _git(cartella, *args, timeout=TIMEOUT_LOCALE):
    """Esegue git nella cartella e ritorna lo stdout; solleva se fallisce."""
    try:
        proc = subprocess.run(('git',) + args, cwd=cartella, capture_output=True,
                              text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RiallineamentoFallito('git non ha risposto in tempo.') from None
    except OSError as err:
        raise RiallineamentoFallito(f'Impossibile eseguire git: {err}') from None
    if proc.returncode != 0:
        raise RiallineamentoFallito(proc.stderr.strip() or f"git {args[0]} e' fallito.")
    return proc.stdout.rstrip()


def _salva_database(cartella, timestamp):
    """Backup online del database. Ritorna il percorso, None se non c'e' database."""
    origine = os.path.join(cartella, 'magazzino.db')
    if not os.path.exists(origine):
        return None
    destinazione = os.path.join(cartella, 'backup', f'pre-riallineamento_{timestamp}.db')
    try:
        os.makedirs(os.path.dirname(destinazione), exist_ok=True)
        with closing(sqlite3.connect(origine, timeout=30)) as src, \
                closing(sqlite3.connect(destinazione)) as dst:
            src.backup(dst)
    except (sqlite3.Error, OSError) as err:
        raise RiallineamentoFallito(f'Backup del database non riuscito: {err}') from None
    return destinazione


def _riepilogo(cartella):
    """Descrive cosa cambia passando dal main locale a quello su GitHub."""
    # --cherry-pick scarta i commit che su GitHub esistono gia' con un altro hash.
    solo_locali = _git(cartella, 'log', '--cherry-pick', '--left-only', '--no-merges',
                       '--date=short', '--pretty=format:  %h  %ad  %s', f'{BRANCH}...{REMOTO}')
    file_diversi = _git(cartella, 'diff', '--stat', BRANCH, REMOTO)
    return (
        'File che cambiano:\n'
        f"{file_diversi or '  nessuno (cambia solo la history)'}\n\n"
        'Commit locali assenti da GitHub, che non saranno piu\' in main:\n'
        f"{solo_locali or '  nessuno'}"
    )


def riallinea(cartella, conferma):
    """Porta il main locale su origin/main e ritorna il messaggio finale.

    conferma(riepilogo) deve ritornare True per procedere. Solleva
    RiallineamentoFallito se non e' possibile farlo in sicurezza.
    """
    branch = _git(cartella, 'rev-parse', '--abbrev-ref', 'HEAD')
    if branch != BRANCH:
        raise RiallineamentoFallito(
            f"Il branch attivo e' '{branch}', non '{BRANCH}': non tocco nulla.")

    _git(cartella, 'fetch', '--quiet', 'origin', timeout=TIMEOUT_RETE)

    locale = _git(cartella, 'rev-parse', BRANCH)
    remoto = _git(cartella, 'rev-parse', REMOTO)
    modifiche = _git(cartella, 'status', '--porcelain', '--untracked-files=no')
    if modifiche:
        raise RiallineamentoFallito(
            'Ci sono modifiche locali non committate, che andrebbero perse:\n'
            f'{modifiche}\nCommittale o annullale, poi riprova.')
    if locale == remoto:
        return "La copia locale e' gia' identica a GitHub: niente da fare."

    if not conferma(_riepilogo(cartella)):
        return 'Annullato: nessuna modifica effettuata.'

    timestamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    copia_db = _salva_database(cartella, timestamp)
    branch_backup = f'backup/{BRANCH}-{timestamp}'
    _git(cartella, 'branch', '--no-track', branch_backup, BRANCH)
    # --keep, a differenza di --hard, si ferma invece di sovrascrivere file locali.
    _git(cartella, 'reset', '--keep', remoto)

    righe = [f'Riallineamento completato: main e\' ora a {remoto[:8]}, come su GitHub.']
    if copia_db:
        righe.append(f'Backup del database: {copia_db}')
    righe.append(f'Per tornare indietro: git reset --keep {branch_backup}')
    return '\n'.join(righe)


def _chiedi_conferma(riepilogo):
    print(riepilogo)
    print('\nChiudi il gestionale prima di continuare.')
    try:
        risposta = input('Riallineare questa copia a GitHub? [s/N] ')
    except EOFError:
        return False
    return risposta.strip().lower() in ('s', 'si', 'sì')


def main():
    if len(sys.argv) > 2 or (len(sys.argv) == 2 and sys.argv[1].startswith('-')):
        print(__doc__)
        return 2
    cartella = sys.argv[1] if len(sys.argv) == 2 else os.path.dirname(os.path.abspath(__file__))
    try:
        print(riallinea(os.path.abspath(cartella), _chiedi_conferma))
    except RiallineamentoFallito as err:
        print(f'Riallineamento non eseguito.\n{err}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
