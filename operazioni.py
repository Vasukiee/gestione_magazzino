"""Operazioni del gestionale senza grafica: articoli, movimenti, annulli, elenchi ed esportazioni.

Le funzioni ricevono la connessione (letture) o il cursore di una transazione
già aperta dal chiamante (scritture) e non fanno mai commit.
"""
import datetime
import sqlite3
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Optional, Tuple

import sconti
from inventario import (BOX, CARICO, MODIFICA_ANAGRAFICA, NEGOZIO, NOMI_OPERAZIONE,
                        RESO_CLIENTE, SCARICO, TRASFERIMENTO,
                        ArticoloInesistente, OperazioneNonValida, arrotonda, giacenza,
                        nome_articolo, registra_rettifica)
from sconti import Sconto, sconto_in_corso

METODO_ONLINE = 'Online'
NOTA_ORDINE = "Ordine online"               # seguita dal numero, nelle vendite nate da un ordine
NOTA_CARICO_IMPLICITO = "Carico implicito da vendita di articolo nuovo"
NOMI_DEPOSITO = {NEGOZIO: 'Negozio', BOX: 'Box'}

# Filtri di cerca_articoli
TUTTI = 'tutti'
IN_ESAURIMENTO = 'in_esaurimento'
IN_SCONTO = 'in_sconto'
ARCHIVIATI = 'archiviati'
ONLINE = 'online'


class ScortaInsufficiente(Exception):
    """Servono più pezzi di quanti ne risultino: decide l'operatore se forzare.

    disponibile è la giacenza registrata, che può essere negativa. In vendita
    nel_carrello + richiesti è la quantità a cui arriverebbe la riga.
    """

    def __init__(self, codice, deposito, disponibile, richiesti, nel_carrello=0):
        self.codice = codice
        self.deposito = deposito
        self.disponibile = disponibile
        self.richiesti = richiesti
        self.nel_carrello = nel_carrello
        super().__init__(f"{codice}: in {NOMI_DEPOSITO[deposito]} ne risultano {disponibile}, "
                         f"ne servono {nel_carrello + richiesti}.")


@dataclass(frozen=True)
class Articolo:
    codice: str
    descrizione: str
    colore: str
    taglia: str
    prezzo_acquisto: float
    prezzo_vendita: float
    soglia_minima: int
    attivo: bool
    giac_negozio: int
    giac_box: int
    sconto_archiviato: Optional[Sconto]     # anche se scaduto: quello in corso è sconto()
    sconto_fino_al: Optional[datetime.date]

    @property
    def variante(self):
        return ', '.join(filter(None, (self.colore, self.taglia)))

    @property
    def nome(self):
        return nome_articolo(self.descrizione, self.colore, self.taglia)

    @property
    def in_esaurimento(self):
        return self.giac_negozio + self.giac_box <= self.soglia_minima

    def sconto(self, oggi=None):
        """Lo sconto in corso; uno che azzererebbe il prezzo non si applica."""
        sconto = sconto_in_corso(self.sconto_archiviato, self.sconto_fino_al, oggi)
        return sconto if sconto and sconto.applica(self.prezzo_vendita) > 0 else None

    def prezzo(self, oggi=None):
        sconto = self.sconto(oggi)
        return sconto.applica(self.prezzo_vendita) if sconto else self.prezzo_vendita


@dataclass(frozen=True)
class Esito:
    id_movimento: int
    articolo: Articolo                      # riletto dopo il movimento
    prima: Tuple[int, int]                  # (negozio, box)
    dopo: Tuple[int, int]
    ripristinato: bool                      # era archiviato ed è tornato in elenco
    sconto_terminato: Optional[Sconto]      # lo sconto finito con questo carico


@dataclass(frozen=True)
class AnteprimaAnnullo:
    id_movimento: int
    tipo: int
    ora: str
    nome: str
    quantita: int
    metodo: Optional[str]
    deposito: int                           # dove la giacenza cala, altrimenti dove cresce
    giac_prima: int
    giac_dopo: int
    totale_prima: Optional[float] = None    # i totali restano None se non è una vendita
    totale_dopo: Optional[float] = None
    sconto_totale: Optional[float] = None   # euro ancora tolti dal totale dopo l'annullo
    stimato: bool = False
    torna_sconto: Optional[Sconto] = None   # finito con questo carico, si rimette annullandolo


@dataclass(frozen=True)
class Operazione:
    id: int
    ora: str
    tipo: int
    quantita: int
    nome: str
    nota: str
    annullata: bool
    id_transazione: Optional[int]


# ----------------------------------------------------------------------
# Articoli
# ----------------------------------------------------------------------

_SELEZIONE_ARTICOLI = """
    SELECT a.codice, a.descrizione, a.colore, a.taglia, a.prezzo_acquisto, a.prezzo_vendita,
           a.soglia_minima, a.attivo, g.giac_negozio, g.giac_box,
           a.sconto_percentuale, a.sconto_importo, a.sconto_fino_al
    FROM articoli a JOIN v_giacenze g ON g.codice = a.codice
"""

_CONDIZIONI = {
    TUTTI: "a.attivo = 1",
    IN_ESAURIMENTO: "a.attivo = 1 AND g.giac_negozio + g.giac_box <= COALESCE(a.soglia_minima, 0)",
    IN_SCONTO: "a.attivo = 1 AND (a.sconto_percentuale IS NOT NULL OR a.sconto_importo IS NOT NULL) "
               "AND (a.sconto_fino_al IS NULL OR a.sconto_fino_al >= :oggi) "
               "AND COALESCE(a.prezzo_vendita, 0) > COALESCE(a.sconto_importo, 0)",
    ARCHIVIATI: "a.attivo = 0",
    ONLINE: "a.attivo = 1 AND a.codice IN (SELECT codice FROM articoli_online WHERE in_vendita = 1)",
}


def _articolo(riga):
    codice, descrizione, colore, taglia, acquisto, vendita, soglia, attivo, negozio, box, perc, importo, fino_al = riga
    # L'importazione iniziale può aver scritto prezzi con più di due decimali.
    return Articolo(codice, descrizione, colore or '', taglia or '', acquisto or 0.0, arrotonda(vendita or 0), soglia or 0,
                    bool(attivo), negozio, box, Sconto.da_colonne(perc, importo),
                    datetime.date.fromisoformat(fino_al) if fino_al else None)


def leggi_articolo(conn, codice):
    # Il codice è ripetuto per la vista, così SQLite non somma i movimenti di tutto il catalogo.
    riga = conn.execute(_SELEZIONE_ARTICOLI + "WHERE a.codice = ? AND g.codice = ?", (codice, codice)).fetchone()
    return _articolo(riga) if riga else None


def _articolo_esistente(conn, codice):
    articolo = leggi_articolo(conn, codice)
    if articolo is None:
        raise ArticoloInesistente(codice)
    return articolo


def _testi_puliti(*testi):
    """Descrizione, colore e taglia senza spazi ai bordi: le varianti si trovano per descrizione uguale."""
    descrizione, colore, taglia = (testo.strip() for testo in testi)
    if not descrizione:
        raise OperazioneNonValida("La descrizione è obbligatoria.")
    return descrizione, colore, taglia


def crea_articolo(cursor, codice, descrizione, colore, taglia, prezzo_acquisto, prezzo_vendita):
    descrizione, colore, taglia = _testi_puliti(descrizione, colore, taglia)
    try:
        cursor.execute("INSERT INTO articoli (codice, descrizione, colore, taglia, prezzo_acquisto, prezzo_vendita) "
                       "VALUES (?, ?, ?, ?, ?, ?)",
                       (codice, descrizione, colore, taglia, prezzo_acquisto, prezzo_vendita))
    except sqlite3.IntegrityError:
        raise OperazioneNonValida(f"L'articolo {codice} esiste già. Chiudi questa finestra e rileggi il codice.")


def modifica_articolo(cursor, codice, descrizione, colore, taglia, prezzo_acquisto, prezzo_vendita,
                      giac_negozio=None, giac_box=None):
    """Una giacenza None non viene toccata; le altre registrano una rettifica solo se diverse."""
    descrizione, colore, taglia = _testi_puliti(descrizione, colore, taglia)
    corrente = _articolo_esistente(cursor, codice)
    prezzo_cambiato = arrotonda(prezzo_vendita) != corrente.prezzo_vendita
    sconto = sconto_in_corso(corrente.sconto_archiviato, corrente.sconto_fino_al)
    if prezzo_cambiato and prezzo_vendita > 0 and sconto and sconto.applica(prezzo_vendita) <= 0:
        raise OperazioneNonValida(f"Con lo sconto in corso di {sconto.testo} il prezzo scenderebbe a zero: "
                                  "prima togli lo sconto.")
    cursor.execute("UPDATE articoli SET descrizione = ?, colore = ?, taglia = ?, prezzo_acquisto = ?, "
                   "prezzo_vendita = ? WHERE codice = ?",
                   (descrizione, colore, taglia, prezzo_acquisto, prezzo_vendita, codice))
    for deposito, nuova, attuale in ((NEGOZIO, giac_negozio, corrente.giac_negozio), (BOX, giac_box, corrente.giac_box)):
        if nuova is not None:
            registra_rettifica(cursor, codice, deposito, nuova - attuale, "Rettifica manuale da scheda articolo")
    variazioni = [nome for nome, cambiata in (("Desc", descrizione != corrente.descrizione),
                                              ("Prezzo", prezzo_cambiato)) if cambiata]
    if variazioni:
        cursor.execute("INSERT INTO movimenti_magazzino (codice, quantita, tipo, riferimento_bolla) VALUES (?, 0, ?, ?)",
                       (codice, MODIFICA_ANAGRAFICA, "Modificato manualmente: " + ", ".join(variazioni)))


def _imposta_attivo(cursor, codice, attivo):
    cursor.execute("UPDATE articoli SET attivo = ? WHERE codice = ?", (attivo, codice))
    if cursor.rowcount != 1:
        raise ArticoloInesistente(codice)


def archivia(cursor, codice):
    _imposta_attivo(cursor, codice, 0)


def ripristina(cursor, codice):
    _imposta_attivo(cursor, codice, 1)


def _codici_a_zero(conn, esclusi):
    righe = conn.execute(_SELEZIONE_ARTICOLI + "WHERE a.attivo = 1 AND g.giac_negozio = 0 AND g.giac_box = 0").fetchall()
    return [riga[0] for riga in righe if riga[0] not in esclusi]


def conta_a_zero(conn, esclusi=()):
    return len(_codici_a_zero(conn, esclusi))


def archivia_a_zero(cursor, esclusi=()):
    codici = _codici_a_zero(cursor, esclusi)
    for codice in codici:
        archivia(cursor, codice)
    return len(codici)


def cerca_articoli(conn, testo='', filtro=TUTTI, oggi=None):
    """Cerca nel codice, nella descrizione e nel colore."""
    # % e _ sono metacaratteri LIKE: senza escape "50%" troverebbe mezzo catalogo.
    termine = testo.strip().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    righe = conn.execute(_SELEZIONE_ARTICOLI + f"""
        WHERE {_CONDIZIONI[filtro]}
          AND (a.codice LIKE :termine ESCAPE '\\' OR a.descrizione LIKE :termine ESCAPE '\\'
               OR a.colore LIKE :termine ESCAPE '\\')
        ORDER BY a.descrizione, a.codice
        """, {'termine': f"%{termine}%", 'oggi': _iso(oggi)})
    return [_articolo(riga) for riga in righe]


def conta_articoli(conn, oggi=None):
    """Numero di articoli per ciascun filtro."""
    somme = ', '.join(f"COALESCE(SUM({condizione}), 0)" for condizione in _CONDIZIONI.values())
    riga = conn.execute(f"SELECT {somme} FROM articoli a JOIN v_giacenze g ON g.codice = a.codice",
                        {'oggi': _iso(oggi)}).fetchone()
    return dict(zip(_CONDIZIONI, riga))


def _iso(oggi):
    return (oggi or sconti.data_odierna()).isoformat()


# ----------------------------------------------------------------------
# Movimenti e annulli
# ----------------------------------------------------------------------

def registra_movimento(cursor, tipo, codice, quantita, origine=None, destinazione=None,
                       id_fornitore=None, bolla=None, forza=False):
    """Carichi, resi e spostamenti. Le vendite passano da carrello.registra_vendita."""
    if quantita < 1 or origine == destinazione:
        raise ValueError("Servono almeno un pezzo e due depositi diversi, oppure uno solo.")
    articolo = _articolo_esistente(cursor, codice)
    prima = (articolo.giac_negozio, articolo.giac_box)

    if origine is not None:
        disponibile = prima[0] if origine == NEGOZIO else prima[1]
        if quantita > disponibile:
            if not forza:
                raise ScortaInsufficiente(codice, origine, disponibile, quantita)
            registra_rettifica(cursor, codice, origine, quantita - disponibile,
                               "Allineamento forzato da discrepanza inventario")

    cursor.execute("INSERT INTO movimenti_magazzino (codice, quantita, id_deposito_origine, id_deposito_destinazione, "
                   "tipo, id_fornitore, riferimento_bolla) VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (codice, quantita, origine, destinazione, tipo, id_fornitore, bolla))
    id_movimento = cursor.lastrowid

    ripristinato = not articolo.attivo and tipo in (CARICO, RESO_CLIENTE, TRASFERIMENTO)
    if ripristinato:
        ripristina(cursor, codice)
    # Uno sconto "fino a esaurimento" finisce quando arriva merce nuova a scorte finite.
    sconto_terminato = None
    if tipo == CARICO and articolo.sconto_fino_al is None and max(prima) <= 0:
        sconto_terminato = articolo.sconto_archiviato
        sconti.togli_sconto(cursor, [codice])
        if sconto_terminato:
            # Resta scritto nel carico, così annullandolo si può rimettere.
            cursor.execute("UPDATE movimenti_magazzino SET sconto_percentuale = ?, sconto_importo = ? WHERE id = ?",
                           (sconto_terminato.percentuale, sconto_terminato.importo, id_movimento))

    articolo = leggi_articolo(cursor, codice)
    return Esito(id_movimento, articolo, prima, (articolo.giac_negozio, articolo.giac_box),
                 ripristinato, sconto_terminato)


def anteprima_annullo(conn, id_movimento):
    riga = conn.execute("""
        SELECT m.tipo, m.data_ora, m.quantita, m.id_deposito_origine, m.id_deposito_destinazione, m.storico_passivo,
               m.id_transazione, m.codice, a.descrizione, a.colore, a.taglia, a.prezzo_vendita,
               t.metodo_pagamento, m.sconto_percentuale, m.sconto_importo
        FROM movimenti_magazzino m
                 JOIN articoli a ON a.codice = m.codice
                 LEFT JOIN transazioni t ON t.id = m.id_transazione
        WHERE m.id = ? AND m.tipo BETWEEN 1 AND 5
        """, (id_movimento,)).fetchone()
    if riga is None:
        raise OperazioneNonValida("Questa operazione non esiste più.")
    (tipo, data_ora, quantita, origine, destinazione, annullata, id_transazione, codice,
     descrizione, colore, taglia, prezzo_attuale, metodo, percentuale, sconto_importo) = riga
    if annullata:
        raise OperazioneNonValida("Questa operazione è già annullata.")

    deposito = destinazione or origine
    giac_prima = giacenza(conn, codice, deposito)
    totali = ()
    if id_transazione is not None:
        totali = _totali_dopo_annullo(conn, id_transazione, id_movimento, (prezzo_attuale or 0) * quantita)
    giac_dopo = giac_prima - quantita if destinazione else giac_prima + quantita
    torna_sconto = None
    if tipo == CARICO and _carico_seguente(conn, id_movimento, codice) is None:
        # Come se la merce nuova non fosse mai arrivata; uno sconto messo dopo però resta.
        finito = Sconto.da_colonne(percentuale, sconto_importo)
        if finito and leggi_articolo(conn, codice).sconto_archiviato is None and finito.applica(prezzo_attuale or 0) > 0:
            torna_sconto = finito
    anteprima = AnteprimaAnnullo(id_movimento, tipo, _ora_locale(data_ora), nome_articolo(descrizione, colore, taglia),
                                 quantita, metodo, deposito, giac_prima, giac_dopo, *totali)
    return replace(anteprima, torna_sconto=torna_sconto)


def _carico_seguente(conn, id_movimento, codice):
    """Il primo carico vero e valido arrivato dopo questo, o None."""
    riga = conn.execute("SELECT MIN(id) FROM movimenti_magazzino WHERE id > ? AND codice = ? AND tipo = ? "
                        "AND storico_passivo = 0 AND COALESCE(riferimento_bolla, '') <> ?",
                        (id_movimento, codice, CARICO, NOTA_CARICO_IMPLICITO)).fetchone()
    return riga[0]


def _totali_dopo_annullo(conn, id_transazione, id_movimento, importo_stimato):
    """(totale_prima, totale_dopo, sconto_totale, stimato) senza la riga indicata."""
    totale, percentuale, sconto_importo = conn.execute(
        "SELECT totale, sconto_percentuale, sconto_importo FROM transazioni WHERE id = ?", (id_transazione,)).fetchone()
    rimaste = conn.execute(
        "SELECT prezzo_unitario, quantita FROM movimenti_magazzino "
        "WHERE id_transazione = ? AND tipo = ? AND storico_passivo = 0 AND id <> ?",
        (id_transazione, SCARICO, id_movimento)).fetchall()
    if not rimaste:
        return totale, 0.0, 0.0, False
    if any(prezzo is None for prezzo, _ in rimaste):
        # Vendita della versione precedente, senza prezzo incassato: vale quello attuale.
        return totale, max(arrotonda(totale - importo_stimato), 0.0), 0.0, True
    somma = arrotonda(sum(Decimal(str(prezzo)) * quantita for prezzo, quantita in rimaste))
    sconto = Sconto.da_colonne(percentuale, sconto_importo)
    totale_dopo = max(sconto.applica(somma), 0.0) if sconto else somma
    return totale, totale_dopo, arrotonda(somma - totale_dopo), False


def annulla_movimento(cursor, id_movimento):
    anteprima = anteprima_annullo(cursor, id_movimento)
    # Nessuna DELETE: la riga smette di contare nelle giacenze ma resta nello storico.
    cursor.execute("UPDATE movimenti_magazzino SET storico_passivo = 1 WHERE id = ?", (id_movimento,))
    if anteprima.totale_dopo is not None:
        cursor.execute("UPDATE transazioni SET totale = ?, "
                       "sconto_importo = CASE WHEN sconto_importo IS NULL THEN NULL ELSE ? END "
                       "WHERE id = (SELECT id_transazione FROM movimenti_magazzino WHERE id = ?)",
                       (anteprima.totale_dopo, anteprima.sconto_totale, id_movimento))
    if anteprima.torna_sconto:
        cursor.execute("UPDATE articoli SET sconto_percentuale = ?, sconto_importo = ?, sconto_fino_al = NULL "
                       "WHERE codice = (SELECT codice FROM movimenti_magazzino WHERE id = ?)",
                       (anteprima.torna_sconto.percentuale, anteprima.torna_sconto.importo, id_movimento))
    elif anteprima.tipo == CARICO:
        # È arrivata altra merce: lo sconto finito passa a quel carico, e torna se si annulla anche quello.
        codice, percentuale, importo = cursor.execute(
            "SELECT codice, sconto_percentuale, sconto_importo FROM movimenti_magazzino WHERE id = ?",
            (id_movimento,)).fetchone()
        cursor.execute("UPDATE movimenti_magazzino SET sconto_percentuale = ?, sconto_importo = ? "
                       "WHERE id = ? AND sconto_percentuale IS NULL AND sconto_importo IS NULL",
                       (percentuale, importo, _carico_seguente(cursor, id_movimento, codice)))
    return anteprima


# ----------------------------------------------------------------------
# Elenchi
# ----------------------------------------------------------------------

_FORMATO_DB = '%Y-%m-%d %H:%M:%S'


def _ora_locale(data_ora):
    """'HH:MM' locale; data_ora nel database è in UTC."""
    utc = datetime.datetime.strptime(data_ora, _FORMATO_DB).replace(tzinfo=datetime.timezone.utc)
    return utc.astimezone().strftime('%H:%M')


def quando(testo, oggi=None):
    """'oggi alle 09:15', 'ieri alle 22:14' o 'il 20/12 alle 15:30'. Accetta l'ora del database e quella di Shopify."""
    utc = datetime.datetime.strptime(testo.replace('T', ' ').rstrip('Z')[:19], _FORMATO_DB)
    locale = utc.replace(tzinfo=datetime.timezone.utc).astimezone()
    giorni = ((oggi or sconti.data_odierna()) - locale.date()).days
    giorno = {0: 'oggi', 1: 'ieri'}.get(giorni, f"il {locale:%d/%m}")
    return f"{giorno} alle {locale:%H:%M}"


def _mezzanotte_utc(giorno):
    locale = datetime.datetime.combine(giorno, datetime.time())
    return locale.astimezone(datetime.timezone.utc).strftime(_FORMATO_DB)


def ultime_operazioni(conn, limite=200, oggi=None):
    """Le operazioni del giorno (ora locale), dalla più recente, annullate comprese."""
    oggi = oggi or sconti.data_odierna()
    # Il GLOB scarta le righe dello storico importate senza un'ora completa.
    righe = conn.execute("""
        SELECT m.id, m.data_ora, m.tipo, m.quantita, a.descrizione, a.colore, a.taglia, m.storico_passivo,
               m.id_transazione, m.id_deposito_origine, m.id_deposito_destinazione, m.riferimento_bolla,
               COALESCE(f.ragione_sociale, m.nome_fornitore_storico), t.metodo_pagamento,
               m.sconto_percentuale, m.sconto_importo
        FROM movimenti_magazzino m
                 JOIN articoli a ON a.codice = m.codice
                 LEFT JOIN fornitori f ON f.id = m.id_fornitore
                 LEFT JOIN transazioni t ON t.id = m.id_transazione
        WHERE m.data_ora >= ? AND m.data_ora < ? AND m.tipo BETWEEN 1 AND 5
          AND m.data_ora GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9]'
        ORDER BY m.data_ora DESC, m.id DESC LIMIT ?
        """, (_mezzanotte_utc(oggi), _mezzanotte_utc(oggi + datetime.timedelta(days=1)), limite)).fetchall()
    return [Operazione(id_, _ora_locale(data_ora), tipo, quantita, nome_articolo(descrizione, colore, taglia),
                       _nota(tipo, origine, destinazione, bolla, fornitore, metodo, Sconto.da_colonne(perc, importo)),
                       bool(annullata), id_transazione)
            for (id_, data_ora, tipo, quantita, descrizione, colore, taglia, annullata, id_transazione,
                 origine, destinazione, bolla, fornitore, metodo, perc, importo) in righe]


def _nota(tipo, origine, destinazione, bolla, fornitore, metodo, sconto):
    if tipo == TRASFERIMENTO:
        return f"da {NOMI_DEPOSITO[origine]} a {NOMI_DEPOSITO[destinazione]}"
    if tipo == SCARICO:
        if metodo == METODO_ONLINE and bolla and bolla.startswith(NOTA_ORDINE):
            metodo += f", ordine{bolla[len(NOTA_ORDINE):]}"
        parti = (metodo, sconto and f"sconto {sconto.testo}")
    elif bolla == NOTA_CARICO_IMPLICITO:
        parti = (bolla,)
    else:
        parti = (fornitore, bolla and f"bolla {bolla}")
    return ', '.join(filter(None, parti))


def riepilogo(conn):
    """Pezzi e valori a prezzo pieno degli articoli in elenco: chiave -> (negozio, box)."""
    riga = conn.execute("""
        SELECT SUM(g.giac_negozio), SUM(g.giac_box),
               SUM(g.giac_negozio * COALESCE(a.prezzo_acquisto, 0)), SUM(g.giac_box * COALESCE(a.prezzo_acquisto, 0)),
               SUM(g.giac_negozio * COALESCE(a.prezzo_vendita, 0)), SUM(g.giac_box * COALESCE(a.prezzo_vendita, 0))
        FROM articoli a JOIN v_giacenze g ON g.codice = a.codice
        WHERE a.attivo = 1
        """).fetchone()
    valori = [valore or 0 for valore in riga]
    return {'pezzi': tuple(valori[:2]),
            'acquisto': tuple(map(arrotonda, valori[2:4])),
            'vendita': tuple(map(arrotonda, valori[4:]))}


# ----------------------------------------------------------------------
# Esportazioni CSV: (intestazioni, righe)
# ----------------------------------------------------------------------

def righe_storico(conn):
    righe = conn.execute("""
        SELECT m.data_ora, m.tipo, m.codice, a.descrizione, a.colore, a.taglia, a.prezzo_acquisto, a.prezzo_vendita,
               COALESCE(d_orig.nome_deposito, '-'), COALESCE(d_dest.nome_deposito, '-'), m.quantita,
               COALESCE(f.ragione_sociale, m.nome_fornitore_storico, ''), COALESCE(m.riferimento_bolla, ''),
               CASE WHEN m.storico_passivo = 1 THEN 'Si' ELSE 'No' END,
               COALESCE(m.prezzo_unitario, ''), m.sconto_percentuale, m.sconto_importo,
               COALESCE(m.id_transazione, ''), COALESCE(t.sconto_importo, ''), COALESCE(t.sconto_causale, '')
        FROM movimenti_magazzino m
                 LEFT JOIN articoli a ON m.codice = a.codice
                 LEFT JOIN depositi d_orig ON m.id_deposito_origine = d_orig.id
                 LEFT JOIN depositi d_dest ON m.id_deposito_destinazione = d_dest.id
                 LEFT JOIN fornitori f ON m.id_fornitore = f.id
                 LEFT JOIN transazioni t ON m.id_transazione = t.id
        ORDER BY m.data_ora DESC, m.id DESC
        """).fetchall()

    def completa(riga):
        # Su un carico è lo sconto finito con quell'arrivo, non uno applicato.
        sconto = Sconto.da_colonne(riga[15], riga[16]) if riga[1] == SCARICO else None
        return (riga[0], NOMI_OPERAZIONE.get(riga[1], 'Altro')) + riga[2:15] + (sconto.testo if sconto else '',) + riga[17:]

    return (["Data Ora", "Operazione", "Codice", "Descrizione", "Colore", "Taglia", "Costo", "Prezzo", "Origine",
             "Destinazione", "Quantità", "Fornitore", "Note / Bolla", "Annullato",
             "Prezzo applicato", "Sconto articolo", "N. vendita", "Sconto sul totale", "Causale"],
            [completa(riga) for riga in righe])


def righe_giacenze(conn, includi_archiviati=False):
    filtro = "" if includi_archiviati else "WHERE a.attivo = 1"
    righe = conn.execute(f"""
        SELECT a.codice, a.descrizione, a.colore, a.taglia, a.prezzo_acquisto, a.prezzo_vendita,
               g.giac_negozio, g.giac_box, g.giac_negozio + g.giac_box, CASE WHEN a.attivo = 1 THEN 'No' ELSE 'Si' END
        FROM articoli a JOIN v_giacenze g ON g.codice = a.codice
        {filtro} ORDER BY a.descrizione, a.codice
        """).fetchall()
    return (["Codice", "Descrizione", "Colore", "Taglia", "Costo Acquisto", "Prezzo Vendita", "Giacenza Negozio",
             "Giacenza Box", "Giacenza Totale", "Archiviato"], righe)


def righe_anomalie(conn):
    """Rettifiche e modifiche dell'anagrafica."""
    righe = conn.execute("""
        SELECT m.data_ora, m.tipo, m.codice, a.descrizione, a.colore, a.taglia,
               COALESCE(d_orig.nome_deposito, '-'), COALESCE(d_dest.nome_deposito, '-'), m.quantita,
               COALESCE(m.riferimento_bolla, ''), CASE WHEN m.storico_passivo = 1 THEN 'Si' ELSE 'No' END
        FROM movimenti_magazzino m
                 LEFT JOIN articoli a ON m.codice = a.codice
                 LEFT JOIN depositi d_orig ON m.id_deposito_origine = d_orig.id
                 LEFT JOIN depositi d_dest ON m.id_deposito_destinazione = d_dest.id
        WHERE m.tipo IN (6, 7, 8)
        ORDER BY m.data_ora DESC, m.id DESC
        """).fetchall()
    return (["Data Ora", "Operazione", "Codice", "Descrizione", "Colore", "Taglia", "Deposito Origine",
             "Deposito Destinazione", "Quantità", "Note Aggiuntive", "Annullato"],
            [(riga[0], NOMI_OPERAZIONE[riga[1]]) + riga[2:] for riga in righe])


# ----------------------------------------------------------------------
# Fornitori
# ----------------------------------------------------------------------

def fornitori(conn):
    return conn.execute("SELECT id, ragione_sociale FROM fornitori ORDER BY ragione_sociale").fetchall()


def movimenti_fornitore(conn, id_fornitore):
    return conn.execute("SELECT COUNT(*) FROM movimenti_magazzino WHERE id_fornitore = ?", (id_fornitore,)).fetchone()[0]


def salva_fornitore(cursor, nome, id_fornitore=None):
    """Aggiunge un fornitore, o rinomina quello indicato. Restituisce il suo id."""
    nome = nome.strip()
    if not nome:
        raise OperazioneNonValida("Scrivi il nome del fornitore.")
    try:
        if id_fornitore is None:
            cursor.execute("INSERT INTO fornitori (ragione_sociale) VALUES (?)", (nome,))
            return cursor.lastrowid
        cursor.execute("UPDATE fornitori SET ragione_sociale = ? WHERE id = ?", (nome, id_fornitore))
    except sqlite3.IntegrityError:
        raise OperazioneNonValida(f"Esiste già un fornitore con il nome {nome}.")
    if cursor.rowcount != 1:
        raise OperazioneNonValida("Questo fornitore non esiste più.")
    return id_fornitore


def elimina_fornitore(cursor, id_fornitore):
    # Il nome passa nello storico e il riferimento si sgancia: con le chiavi
    # esterne attive la DELETE fallirebbe finché un movimento punta al fornitore.
    cursor.execute("UPDATE movimenti_magazzino SET id_fornitore = NULL, nome_fornitore_storico = "
                   "(SELECT ragione_sociale FROM fornitori WHERE id = ?) WHERE id_fornitore = ?",
                   (id_fornitore, id_fornitore))
    cursor.execute("DELETE FROM fornitori WHERE id = ?", (id_fornitore,))
    if cursor.rowcount != 1:
        raise OperazioneNonValida("Questo fornitore non esiste più.")
