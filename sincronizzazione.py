"""Il ciclo che tiene allineati il gestionale e il negozio online.

Non sa come si parla con Shopify: riceve un oggetto `negozio` con quattro
operazioni, che oggi sono quelle di shopify_simulato.py.

    adesso()            l'ora secondo Shopify
    varianti()          lista di Variante, tutte quelle del sito
    ordini(dal)         (ordini creati o modificati da quell'ora compresa, ora dell'ultima modifica letta);
                        ci sono anche quelli non ancora pagati, che impegnano già i pezzi
    invia(variazioni)   False se una quantità non è più quella letta: in quel caso si rilegge tutto

Le ore sono testi UTC nel formato di Shopify, 2026-12-23T22:15:00Z, e si confrontano così come sono.
Ognuna può sollevare NegozioIrraggiungibile. Il ciclo si può interrompere in
qualsiasi punto e ripetere: niente viene registrato o inviato due volte.
"""
import json
from collections import Counter
from dataclasses import dataclass
from typing import List, Optional, Tuple

from inventario import nome_articolo
from negozio_online import (Variazione, disponibili, quantita_da_inviare,
                            registra_ordine, riprova_sospesi)

TENTATIVI = 3

# Chiavi di stato_online
COLLEGATO_DAL = 'collegato_dal'
ORDINI_LETTI = 'ordini_letti_fino_a'
ULTIMO_CICLO, GUASTO_DAL, GUASTO = 'ultimo_ciclo', 'guasto_dal', 'guasto'
ASSENTI, DOPPI = 'assenti', 'doppi'

# Tipi di guasto. ERRORE è uno sbaglio del programma: aspettare non lo risolve.
RETE, ACCESSO, ERRORE = 'rete', 'accesso', 'errore'


class NegozioIrraggiungibile(Exception):
    """Rete assente o Shopify che non risponde: si riprova al prossimo ciclo."""
    tipo = RETE


class AccessoRifiutato(NegozioIrraggiungibile):
    """Shopify risponde ma non lascia entrare: riprovare non basta."""
    tipo = ACCESSO


@dataclass(frozen=True)
class Variante:
    sku: Optional[str]
    pezzi: int


@dataclass(frozen=True)
class EsitoSincronizzazione:
    allineato: bool                     # False: il sito cambiava di continuo, ci pensa il prossimo ciclo
    nuovi_ordini: int
    inviate: Tuple[Variazione, ...]
    assenti: Tuple[str, ...]            # codici online che sul sito non ci sono
    doppi: Tuple[str, ...]              # codici che sul sito hanno più varianti: non si sa quale aggiornare


@dataclass(frozen=True)
class StatoSito:
    """Com'è andata l'ultima volta. Resta nel database, quindi vale anche dopo una riapertura."""
    ultimo_ciclo: Optional[str]         # ora dell'ultimo riuscito, come le scrive il database
    guasto: Optional[str]               # RETE, ACCESSO, ERRORE o None
    guasto_dal: Optional[str]
    assenti: List[str]
    doppi: List[str]


def sincronizza_e_annota(leggi, scrivi, negozio):
    """Un ciclo, ricordando com'è andato. Un guasto si annota e poi arriva a chi chiama."""
    try:
        esito = sincronizza(leggi, scrivi, negozio)
    except Exception as err:
        tipo = getattr(err, 'tipo', ERRORE)
        scrivi(lambda c: _annota_guasto(c, tipo))
        raise
    scrivi(lambda c: _annota_esito(c, esito))
    return esito


def _annota_guasto(cursor, tipo):
    adesso, = cursor.execute("SELECT CURRENT_TIMESTAMP").fetchone()
    # L'inizio resta quello della prima volta.
    _segna(cursor, {GUASTO: tipo, GUASTO_DAL: _stato(cursor, GUASTO_DAL) or adesso})


def _annota_esito(cursor, esito):
    adesso, = cursor.execute("SELECT CURRENT_TIMESTAMP").fetchone()
    _segna(cursor, {GUASTO: None, GUASTO_DAL: None, ASSENTI: json.dumps(esito.assenti), DOPPI: json.dumps(esito.doppi)})
    if esito.allineato:
        _segna(cursor, {ULTIMO_CICLO: adesso})


def stato_sito(conn):
    return StatoSito(_stato(conn, ULTIMO_CICLO), _stato(conn, GUASTO), _stato(conn, GUASTO_DAL),
                     json.loads(_stato(conn, ASSENTI) or '[]'), json.loads(_stato(conn, DOPPI) or '[]'))


def a_rischio(conn):
    """(nome, pezzi che il sito mostra ancora, pezzi rimasti) degli articoli che si possono vendere due volte."""
    rimasti = disponibili(conn)
    return [(nome_articolo(*nome), sul_sito, rimasti[codice]) for codice, sul_sito, *nome in conn.execute(
        "SELECT o.codice, o.sul_sito, a.descrizione, a.colore, a.taglia FROM articoli_online o "
        "JOIN articoli a ON a.codice = o.codice WHERE o.sul_sito IS NOT NULL ORDER BY a.descrizione, o.codice")
        if sul_sito > rimasti[codice]]


def sincronizza(leggi, scrivi, negozio):
    """leggi e scrivi sono quelli di Applicazione: il database non resta bloccato mentre si aspetta la rete."""
    nuovi = 0
    for _ in range(TENTATIVI):
        dal = leggi(_stato, ORDINI_LETTI)
        if dal is None:
            # Primo collegamento: gli ordini di prima sono già usciti dal conteggio del magazzino.
            # L'ora va salvata prima di leggere le quantità, o un ordine arrivato subito dopo si perderebbe.
            dal = negozio.adesso()
            scrivi(lambda c: _segna(c, {COLLEGATO_DAL: dal, ORDINI_LETTI: dal}))

        # L'ordine conta. Prima le quantità e poi gli ordini: se un ordine arriva nel mezzo, la quantità
        # letta è vecchia e Shopify rifiuta l'invio. Al contrario si rimetterebbero in vendita i suoi pezzi.
        varianti = negozio.varianti()
        ordini, fino_a = negozio.ordini(dal)
        collegato_dal = leggi(_stato, COLLEGATO_DAL)
        for ordine in ordini:
            if ordine.data_ora < collegato_dal:
                continue        # vecchio, ma modificato dopo: per esempio spedito
            nuovi += scrivi(lambda c: registra_ordine(c, ordine)).nuovo
        scrivi(riprova_sospesi)
        scrivi(lambda c: _segna(c, {ORDINI_LETTI: fino_a}))

        quante = Counter(variante.sku for variante in varianti if variante.sku)
        lette = {v.sku: v.pezzi for v in varianti if quante[v.sku] == 1}
        variazioni, mancanti = leggi(quantita_da_inviare, lette)
        assenti = tuple(codice for codice in mancanti if not quante[codice])
        doppi = tuple(codice for codice in mancanti if quante[codice])
        if not variazioni or negozio.invia(variazioni):
            lette.update((variazione.codice, variazione.a) for variazione in variazioni)
            scrivi(lambda c: _segna_sul_sito(c, lette))
            return EsitoSincronizzazione(True, nuovi, tuple(variazioni), assenti, doppi)
    return EsitoSincronizzazione(False, nuovi, (), assenti, doppi)


def _segna_sul_sito(cursor, quantita):
    codici = [codice for codice, in cursor.execute("SELECT codice FROM articoli_online").fetchall()]
    cursor.executemany("UPDATE articoli_online SET sul_sito = ? WHERE codice = ?",
                       [(quantita.get(codice), codice) for codice in codici])


def _stato(conn, chiave):
    riga = conn.execute("SELECT valore FROM stato_online WHERE chiave = ?", (chiave,)).fetchone()
    return riga and riga[0]


def _segna(cursor, valori):
    cursor.executemany("INSERT OR REPLACE INTO stato_online (chiave, valore) VALUES (?, ?)", valori.items())
