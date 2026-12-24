"""Vendita online: quantità da mostrare sul sito e registrazione degli ordini.

Qui non c'è rete: chi parla con Shopify passa i dati già letti e riceve quelli
da inviare. Come in operazioni.py non si fa mai commit.

Un ordine non passa dal carrello: il prezzo è quello già pagato dal cliente e
una scorta mancante non si corregge. Alla cassa il pezzo è in mano a qualcuno,
online la correzione inventerebbe merce che non si può spedire.
"""
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from typing import List, Optional, Tuple

from inventario import (BOX, NEGOZIO, SCARICO, ArticoloInesistente,
                        OperazioneNonValida, arrotonda, giacenze)
from operazioni import (METODO_ONLINE, NOTA_ORDINE, annulla_movimento,
                        leggi_articolo)

IN_ATTESA = "In attesa del pagamento."


@dataclass(frozen=True)
class RigaOrdine:
    id: str
    sku: Optional[str]      # su Shopify può mancare
    descrizione: str        # come appare sul sito, per riconoscere una riga dal codice sbagliato
    quantita: int
    importo: float          # pagato per l'intera riga, sconti compresi
    # Solo nelle righe rilette dal database: il codice com'era sul sito e se la riga è merce da spedire.
    sku_sito: Optional[str] = field(default=None, compare=False)
    merce: bool = field(default=True, compare=False)

    def __post_init__(self):
        if self.quantita < 1 or self.importo < 0:
            raise ValueError(f"Riga d'ordine non valida: {self}")


@dataclass(frozen=True)
class OrdineOnline:
    id: str
    numero: str             # quello che vede il cliente, per esempio #1001
    data_ora: str
    righe: Tuple[RigaOrdine, ...]
    pagato: bool = True     # se no impegna i pezzi, ma non è ancora una vendita
    evaso: bool = False     # su Shopify risulta spedito o ritirato
    annullato: bool = False # annullato su Shopify: le righe possono mancare

    def __post_init__(self):
        if not self.righe and not self.annullato:
            raise ValueError(f"L'ordine {self.numero} non ha righe.")


@dataclass(frozen=True)
class EsitoOrdine:
    id_transazione: Optional[int]
    problema: Optional[str]         # se c'è, l'ordine è in sospeso
    nuovo: bool = False             # mai ricevuto prima


@dataclass(frozen=True)
class OrdineSospeso:
    ordine: OrdineOnline
    problema: str


@dataclass(frozen=True)
class Conto:
    """Perché il sito mostra quei pezzi di un articolo."""
    in_vendita: bool
    negozio: int
    box: int
    riserva: int
    sospesi: List[Tuple[str, int]]  # (numero dell'ordine, pezzi)
    pezzi: int                      # quelli da mostrare
    sul_sito: Optional[int]         # gli ultimi confermati dal sito; None se manca o è doppio


@dataclass(frozen=True)
class Variazione:
    codice: str
    da: int                         # la quantità letta da Shopify
    a: int


# ----------------------------------------------------------------------
# Articoli e quantità
# ----------------------------------------------------------------------

# Le righe di merce degli ordini in sospeso, che impegnano i loro pezzi.
_RIGHE_SOSPESE = ("righe_ordini_online r JOIN ordini_online t ON t.id = r.id_ordine "
                  "WHERE t.id_transazione IS NULL AND t.annullato_il IS NULL AND r.merce = 1")


def metti_online(cursor, codice, riserva=0):
    """riserva: pezzi da non mostrare sul sito. Si cambia richiamando la funzione."""
    if riserva < 0:
        raise ValueError("La riserva non può essere negativa.")
    if leggi_articolo(cursor, codice) is None:
        raise ArticoloInesistente(codice)
    cursor.execute("INSERT OR IGNORE INTO articoli_online (codice) VALUES (?)", (codice,))
    cursor.execute("UPDATE articoli_online SET riserva = ?, in_vendita = 1 WHERE codice = ?", (riserva, codice))


def togli_online(cursor, codice):
    # La riga resta: sul sito va inviato zero, altrimenti rimarrebbe in vendita l'ultima quantità.
    cursor.execute("UPDATE articoli_online SET in_vendita = 0 WHERE codice = ?", (codice,))
    if cursor.rowcount != 1:
        raise ArticoloInesistente(codice)


def metti_online_insieme(cursor, codici, riserva):
    """Salta gli articoli archiviati. Restituisce quanti ne ha messi."""
    messi = 0
    for codice in codici:
        articolo = leggi_articolo(cursor, codice)
        if articolo is None or articolo.attivo:         # se non esiste lo dice metti_online
            metti_online(cursor, codice, riserva)
            messi += 1
    return messi


def togli_online_insieme(cursor, codici):
    """Salta quelli mai messi online. Restituisce quanti ne ha tolti."""
    tolti = 0
    for codice in codici:
        cursor.execute("UPDATE articoli_online SET in_vendita = 0 WHERE codice = ? AND in_vendita = 1", (codice,))
        tolti += cursor.rowcount
    return tolti


def conto(conn, codice):
    articolo = leggi_articolo(conn, codice)
    riserva, in_vendita, sul_sito = conn.execute(
        "SELECT riserva, in_vendita, sul_sito FROM articoli_online WHERE codice = ?", (codice,)).fetchone() or (0, 0, None)
    sospesi = conn.execute(f"SELECT t.numero, SUM(r.quantita) FROM {_RIGHE_SOSPESE} AND r.sku = ? "
                           "GROUP BY t.id ORDER BY t.data_ora", (codice,)).fetchall()
    in_vendita = bool(in_vendita and articolo.attivo)
    pezzi = articolo.giac_negozio + articolo.giac_box - riserva - sum(quanti for _, quanti in sospesi)
    return Conto(in_vendita, articolo.giac_negozio, articolo.giac_box, riserva, sospesi,
                 max(pezzi, 0) if in_vendita else 0, sul_sito)


def disponibili(conn):
    """codice -> pezzi da mostrare sul sito, per tutti gli articoli messi online."""
    return dict(conn.execute(f"""
        SELECT o.codice,
               CASE WHEN o.in_vendita = 1 AND a.attivo = 1
                    THEN MAX(g.giac_negozio + g.giac_box - o.riserva - COALESCE(s.pezzi, 0), 0) ELSE 0 END
        FROM articoli_online o
                 JOIN articoli a ON a.codice = o.codice
                 JOIN v_giacenze g ON g.codice = o.codice
                 LEFT JOIN (SELECT r.sku, SUM(r.quantita) AS pezzi FROM {_RIGHE_SOSPESE} GROUP BY r.sku) s
                           ON s.sku = o.codice
        ORDER BY o.codice
        """))


def quantita_da_inviare(conn, su_shopify):
    """Confronta con le quantità lette da Shopify (codice -> pezzi).

    Restituisce le variazioni da inviare e i codici in vendita online che Shopify non conosce.
    """
    attese = disponibili(conn)
    in_vendita = {codice for codice, in conn.execute(
        "SELECT o.codice FROM articoli_online o JOIN articoli a ON a.codice = o.codice "
        "WHERE o.in_vendita = 1 AND a.attivo = 1")}
    variazioni = [Variazione(codice, su_shopify[codice], pezzi) for codice, pezzi in attese.items()
                  if codice in su_shopify and su_shopify[codice] != pezzi]
    # Un articolo tolto dalla vendita può mancare: è quello che si voleva.
    return variazioni, [codice for codice in attese if codice in in_vendita and codice not in su_shopify]


# ----------------------------------------------------------------------
# Ordini
# ----------------------------------------------------------------------

# Motivi per cui un ordine è fermo
PAGAMENTO, SENZA_CODICE, CODICE, PEZZI = 'pagamento', 'senza codice', 'codice', 'pezzi'


@dataclass(frozen=True)
class Motivo:
    tipo: str
    testo: str
    riga: Optional[RigaOrdine] = None       # per i codici da abbinare
    codice: Optional[str] = None            # per i pezzi mancanti
    servono: int = 0
    risultano: int = 0


def registra_ordine(cursor, ordine):
    """Registra un ordine come vendita, oppure lo tiene in sospeso con il motivo.

    Si può richiamare con lo stesso ordine: non si vende due volte, e uno in
    sospeso si riprova con le righe già salvate, che possono avere un codice abbinato a mano.
    Finché non è spedito, segue le modifiche e l'annullamento fatti su Shopify. Dopo no: la merce
    è fuori, e se torna si registra da Reso.
    """
    prima = cursor.execute("SELECT evaso_il IS NOT NULL, annullato_il IS NOT NULL FROM ordini_online WHERE id = ?",
                           (ordine.id,)).fetchone()
    if prima is None and ordine.annullato:
        return EsitoOrdine(None, None)          # nato e annullato tra un ciclo e l'altro: non c'è niente da fare
    if prima and not prima[0]:
        if ordine.annullato:
            if not prima[1]:
                _da_riporre(cursor, ordine.id, Counter())
                togli(cursor, ordine.id)
            cursor.execute("UPDATE ordini_online SET annullato_sul_sito = 1 WHERE id = ?", (ordine.id,))
            return EsitoOrdine(None, None)
        _segui_modifiche(cursor, ordine, tolto=prima[1])
    cursor.execute("INSERT OR IGNORE INTO ordini_online (id, numero, data_ora, pagato) VALUES (?, ?, ?, 0)",
                   (ordine.id, ordine.numero, ordine.data_ora))
    nuovo = cursor.rowcount == 1
    if nuovo:
        for riga in ordine.righe:
            _salva_riga(cursor, ordine.id, riga)
    if ordine.pagato:
        # Tolto a mano perché non pagato, e invece i soldi sono arrivati: torna da spedire.
        cursor.execute("UPDATE ordini_online SET pagato = 1, annullato_il = NULL WHERE id = ? AND pagato = 0", (ordine.id,))
    if ordine.evaso:
        cursor.execute("UPDATE ordini_online SET evaso_il = CURRENT_TIMESTAMP WHERE id = ? AND evaso_il IS NULL", (ordine.id,))
    return completa(cursor, ordine.id, nuovo)


def _segui_modifiche(cursor, ordine, tolto):
    """Porta le righe salvate a quelle di adesso. Gli abbinamenti fatti a mano e le righe escluse restano."""
    salvate = {riga.id: riga for riga in leggi_ordine(cursor, ordine.id).righe}
    nuove = {riga.id: riga for riga in ordine.righe}
    if {k: (r.quantita, arrotonda(r.importo)) for k, r in salvate.items()} == \
            {k: (r.quantita, arrotonda(r.importo)) for k, r in nuove.items()}:
        return
    if not tolto:
        ritira(cursor, ordine.id)
    for id_riga in salvate.keys() - nuove.keys():
        cursor.execute("DELETE FROM righe_ordini_online WHERE id_ordine = ? AND id_riga = ?", (ordine.id, id_riga))
    for id_riga, riga in nuove.items():
        if id_riga in salvate:
            cursor.execute("UPDATE righe_ordini_online SET quantita = ?, importo = ? WHERE id_ordine = ? AND id_riga = ?",
                           (riga.quantita, riga.importo, ordine.id, id_riga))
        else:
            _salva_riga(cursor, ordine.id, riga)
    if tolto:
        return
    richiesti = Counter()
    for riga in leggi_ordine(cursor, ordine.id).righe:
        if riga.merce:
            richiesti[riga.sku] += riga.quantita
    _da_riporre(cursor, ordine.id, richiesti)
    completa(cursor, ordine.id)
    # Un pacco pronto lo resta solo se dentro c'è già tutto quello che serve adesso.
    presi, = cursor.execute("SELECT COALESCE(SUM(quantita), 0) FROM pezzi_presi WHERE id_ordine = ?", (ordine.id,)).fetchone()
    if presi < sum(richiesti.values()):
        cursor.execute("UPDATE ordini_online SET pronto_il = NULL WHERE id = ?", (ordine.id,))


def _da_riporre(cursor, id_ordine, richiesti):
    """I pezzi già nel pacco che l'ordine non chiede più: chi l'ha preparato li deve togliere."""
    presi = cursor.execute("SELECT codice, id_deposito, quantita FROM pezzi_presi WHERE id_ordine = ? "
                           f"ORDER BY id_deposito = {BOX}", (id_ordine,)).fetchall()
    troppi = Counter()
    for codice, _, quantita in presi:
        troppi[codice] += quantita
    troppi -= richiesti                         # Counter tiene solo quelli sopra zero
    for codice, deposito, quantita in presi:
        n = min(quantita, troppi[codice])
        if n:
            troppi[codice] -= n
            cursor.execute("UPDATE pezzi_presi SET quantita = quantita - ? WHERE id_ordine = ? AND codice = ? AND id_deposito = ?",
                           (n, id_ordine, codice, deposito))
            cursor.execute("INSERT OR IGNORE INTO pezzi_da_riporre (id_ordine, codice, id_deposito, quantita) VALUES (?, ?, ?, 0)",
                           (id_ordine, codice, deposito))
            cursor.execute("UPDATE pezzi_da_riporre SET quantita = quantita + ? "
                           "WHERE id_ordine = ? AND codice = ? AND id_deposito = ?", (n, id_ordine, codice, deposito))


def _salva_riga(cursor, id_ordine, riga):
    cursor.execute("INSERT INTO righe_ordini_online (id_ordine, id_riga, sku, sku_sito, descrizione, quantita, importo) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (id_ordine, riga.id, riga.sku or '', riga.sku or '', riga.descrizione, riga.quantita, riga.importo))


def ritira(cursor, id_ordine):
    """Annulla la vendita di un ordine, che torna in sospeso."""
    for id_movimento, in cursor.execute(
            "SELECT m.id FROM movimenti_magazzino m JOIN ordini_online o ON o.id_transazione = m.id_transazione "
            "WHERE o.id = ? AND m.tipo = ? AND m.storico_passivo = 0", (id_ordine, SCARICO)).fetchall():
        annulla_movimento(cursor, id_movimento)
    cursor.execute("UPDATE ordini_online SET id_transazione = NULL WHERE id = ?", (id_ordine,))


def togli(cursor, id_ordine):
    """L'ordine non si fa più: la merce torna in giacenza."""
    ritira(cursor, id_ordine)
    cursor.execute("DELETE FROM pezzi_presi WHERE id_ordine = ?", (id_ordine,))
    cursor.execute("UPDATE ordini_online SET annullato_il = CURRENT_TIMESTAMP, pronto_il = NULL, problema = NULL WHERE id = ?",
                   (id_ordine,))


def riprova_sospesi(cursor):
    """Da chiamare quando può essere arrivata merce. Restituisce gli esiti, dal più vecchio."""
    return [completa(cursor, sospeso.ordine.id) for sospeso in ordini_sospesi(cursor)]


def abbina_codice(cursor, id_ordine, id_riga, codice):
    """L'operatore indica a quale articolo corrisponde una riga in sospeso, poi si riprova."""
    if leggi_articolo(cursor, codice) is None:
        raise ArticoloInesistente(codice)
    riga = riga_sospesa(cursor, id_ordine, id_riga)
    if leggi_articolo(cursor, riga.sku_sito) is not None:
        raise OperazioneNonValida("Questa riga ha già il suo articolo.")
    cursor.execute("UPDATE righe_ordini_online SET sku = ? WHERE id_ordine = ? AND id_riga = ?", (codice, id_ordine, id_riga))
    return completa(cursor, id_ordine)


def riga_sospesa(conn, id_ordine, id_riga):
    """La riga, se il suo ordine è ancora in sospeso: a finestra aperta può essere cambiato."""
    for sospeso in ordini_sospesi(conn):
        for riga in sospeso.ordine.righe:
            if (sospeso.ordine.id, riga.id) == (id_ordine, id_riga):
                return riga
    raise OperazioneNonValida("Questo ordine non è più in sospeso.")


def ordini_sospesi(conn):
    righe = conn.execute("SELECT id, problema FROM ordini_online WHERE id_transazione IS NULL AND annullato_il IS NULL "
                         "ORDER BY data_ora, numero").fetchall()
    return [OrdineSospeso(leggi_ordine(conn, id_), problema) for id_, problema in righe]


def leggi_ordine(conn, id_ordine):
    riga = conn.execute("SELECT id, numero, data_ora, pagato, evaso_il, annullato_sul_sito FROM ordini_online WHERE id = ?",
                        (id_ordine,)).fetchone()
    if riga is None:
        raise OperazioneNonValida("Questo ordine non esiste più.")
    id_, numero, data_ora, pagato, evaso_il, annullato = riga
    righe = tuple(RigaOrdine(*dati, merce=bool(merce)) for *dati, merce in conn.execute(
        "SELECT id_riga, sku, descrizione, quantita, importo, sku_sito, merce FROM righe_ordini_online "
        "WHERE id_ordine = ? ORDER BY rowid", (id_ordine,)))
    return OrdineOnline(id_, numero, data_ora, righe, bool(pagato), evaso_il is not None, bool(annullato))


def completa(cursor, id_ordine, nuovo=False):
    """Fa diventare vendita un ordine in sospeso, se non c'è più niente che lo ferma."""
    id_transazione, annullato = cursor.execute("SELECT id_transazione, annullato_il FROM ordini_online WHERE id = ?",
                                               (id_ordine,)).fetchone()
    if id_transazione is not None or annullato:
        return EsitoOrdine(id_transazione, None, nuovo)
    ordine = leggi_ordine(cursor, id_ordine)
    # Prima tutti i controlli: un ordine si registra intero o non si tocca il magazzino.
    problema = ' '.join(motivo.testo for motivo in motivi_di(cursor, ordine)) or None
    if problema is None:
        id_transazione = _vendi(cursor, ordine)
    cursor.execute("UPDATE ordini_online SET id_transazione = ?, problema = ? WHERE id = ?",
                   (id_transazione, problema, id_ordine))
    return EsitoOrdine(id_transazione, problema, nuovo)


def motivi_di(conn, ordine):
    """Che cosa ferma un ordine in sospeso, riga per riga."""
    motivi = [] if ordine.pagato else [Motivo(PAGAMENTO, IN_ATTESA)]
    richiesti = Counter()
    for riga in ordine.righe:
        if not riga.merce:
            continue
        if not riga.sku:
            motivi.append(Motivo(SENZA_CODICE, f"{riga.descrizione}: su Shopify manca il codice (SKU).", riga))
        elif leggi_articolo(conn, riga.sku) is None:
            motivi.append(Motivo(CODICE, f"{riga.descrizione}: il codice {riga.sku} non esiste nel gestionale.", riga))
        else:
            richiesti[riga.sku] += riga.quantita
    for codice, pezzi in richiesti.items():
        risultano = sum(_prelevabili(conn, codice, ordine.id).values())
        if pezzi > risultano:
            servono = "serve 1 pezzo" if pezzi == 1 else f"servono {pezzi} pezzi"
            ne = "ne risulta" if risultano == 1 else "ne risultano"
            motivi.append(Motivo(PEZZI, f"{leggi_articolo(conn, codice).nome} ({codice}): {servono}, {ne} {risultano}.",
                                 codice=codice, servono=pezzi, risultano=risultano))
    return motivi


def _presi(conn, codice, id_ordine, propri):
    """deposito -> pezzi già nel pacco: di questo ordine, oppure degli altri ancora in sospeso."""
    return Counter(dict(conn.execute(
        "SELECT p.id_deposito, SUM(p.quantita) FROM pezzi_presi p JOIN ordini_online t ON t.id = p.id_ordine "
        f"WHERE t.id_transazione IS NULL AND p.codice = ? AND p.id_ordine {'=' if propri else '<>'} ? "
        "GROUP BY p.id_deposito", (codice, id_ordine))))


def _prelevabili(conn, codice, id_ordine):
    """deposito -> pezzi che l'ordine può prendere: non quelli già nel pacco di un altro ordine fermo."""
    negozio, box = giacenze(conn, codice)
    altrui = _presi(conn, codice, id_ordine, propri=False)
    return {BOX: max(box - altrui[BOX], 0), NEGOZIO: max(negozio - altrui[NEGOZIO], 0)}


def _assegna(conn, codice, id_ordine, quantita):
    """Da quale deposito esce ogni pezzo: prima quelli già presi, poi il Box, perché la cassa vende solo dal Negozio."""
    restano, propri = _prelevabili(conn, codice, id_ordine), _presi(conn, codice, id_ordine, propri=True)
    depositi = []
    for limite in (propri, restano):
        for deposito in (BOX, NEGOZIO):
            pezzi = min(limite[deposito], restano[deposito], quantita - len(depositi))
            depositi += [deposito] * pezzi
            restano[deposito] -= pezzi
    return depositi


def _riallinea_presi(cursor, id_ordine, codice, assegnati):
    """Se la giacenza è stata corretta, un pezzo già nel pacco può ora risultare uscito dall'altro deposito."""
    presi = _presi(cursor, codice, id_ordine, propri=True)
    totale = sum(presi.values())
    if all(presi[deposito] <= assegnati[deposito] for deposito in (BOX, NEGOZIO)):
        return
    cursor.execute("DELETE FROM pezzi_presi WHERE id_ordine = ? AND codice = ?", (id_ordine, codice))
    dal_box = max(min(presi[BOX], assegnati[BOX]), totale - assegnati[NEGOZIO])
    cursor.executemany("INSERT INTO pezzi_presi (id_ordine, codice, id_deposito, quantita) VALUES (?, ?, ?, ?)",
                       [(id_ordine, codice, deposito, n) for deposito, n in ((BOX, dal_box), (NEGOZIO, totale - dal_box)) if n])


def _vendi(cursor, ordine):
    righe = [riga for riga in ordine.righe if riga.merce]
    richiesti = Counter()
    for riga in righe:
        richiesti[riga.sku] += riga.quantita
    assegnati = {codice: _assegna(cursor, codice, ordine.id, pezzi) for codice, pezzi in richiesti.items()}
    totale = arrotonda(sum(Decimal(str(riga.importo)) for riga in righe))
    cursor.execute("INSERT INTO transazioni (totale, metodo_pagamento) VALUES (?, ?)", (totale, METODO_ONLINE))
    id_transazione = cursor.lastrowid
    for codice, depositi in assegnati.items():
        _riallinea_presi(cursor, ordine.id, codice, Counter(depositi))
    for riga in righe:
        depositi = [assegnati[riga.sku].pop(0) for _ in range(riga.quantita)]
        for (deposito, prezzo), quantita in Counter(zip(depositi, _prezzi(riga))).items():
            cursor.execute("INSERT INTO movimenti_magazzino (codice, quantita, id_deposito_origine, tipo, "
                           "riferimento_bolla, id_transazione, prezzo_unitario) VALUES (?, ?, ?, ?, ?, ?, ?)",
                           (riga.sku, quantita, deposito, SCARICO, f"{NOTA_ORDINE} {ordine.numero}", id_transazione, prezzo))
    return id_transazione


def _prezzi(riga):
    """Il prezzo di ogni pezzo. 100 € in tre: 33,34 + 33,33 + 33,33, così la somma resta esatta."""
    base, resto = divmod(int(Decimal(str(arrotonda(riga.importo))) * 100), riga.quantita)
    return [arrotonda(Decimal(base + (n < resto)) / 100) for n in range(riga.quantita)]
