"""Gli ordini online visti da chi li prepara: pezzi da prendere, ordini fermi e conclusi.

Un ordine registrato è già una vendita (negozio_online.py): qui si segue la merce
fino al pacco. Leggere i pezzi è un aiuto e non un obbligo: un ordine che su
Shopify risulta spedito o ritirato si conclude da solo. Non si fa mai commit.
"""
from dataclasses import dataclass, replace
from typing import List, Optional, Tuple

from carrello import registra_vendita
from inventario import (BOX, NEGOZIO, SCARICO, OperazioneNonValida, giacenza, giacenze,
                        registra_rettifica)
from negozio_online import (CODICE, IN_ATTESA, PAGAMENTO, PEZZI, SENZA_CODICE,
                            OrdineOnline, completa, leggi_ordine, motivi_di,
                            ordini_sospesi, riga_sospesa, ritira, togli)
from operazioni import Articolo, ScortaInsufficiente, leggi_articolo

# Esiti di una lettura
PRESO, PRONTO, VARIANTE, GIA_PRESO = 'preso', 'pronto', 'variante', 'gia preso'
FERMO, ATTESA = 'fermo', 'in attesa'          # lo chiede un ordine in sospeso, o che aspetta solo il pagamento
NON_RICHIESTO, SCONOSCIUTO = 'non richiesto', 'sconosciuto'

# Come si è concluso un ordine; PRONTO è quello di sopra. SPEDITO è anche l'esito di una lettura.
SPEDITO, ANNULLATO = 'spedito', 'annullato'

GIORNI_CONCLUSI = 30
NOTA_INTROVABILE = "Non trovato preparando un ordine online"


@dataclass(frozen=True)
class PezzoDaPrendere:
    id_ordine: str
    numero: str
    data_ora: str
    codice: str
    deposito: int
    chiesti: int
    presi: int

    @property
    def mancano(self):
        return self.chiesti - self.presi


@dataclass(frozen=True)
class EsitoPresa:
    tipo: str
    articolo: Optional[Articolo] = None     # quello letto
    id_ordine: Optional[str] = None
    numero: Optional[str] = None
    mancano: int = 0                        # pezzi che mancano ancora all'ordine
    chiesti: int = 0                        # pezzi dell'articolo chiesti dall'ordine, se già presi
    atteso: Optional[Articolo] = None       # quello giusto, se è stata letta un'altra variante
    da_abbinare: Optional[str] = None       # un ordine fermo a cui l'articolo potrebbe servire


@dataclass(frozen=True)
class EsitoIntrovabile:
    prima: Tuple[int, int]                  # (negozio, box)
    dopo: Tuple[int, int]
    ordini: List[Tuple[str, bool]]          # (numero, si può ancora preparare)


@dataclass(frozen=True)
class Conteggi:
    da_preparare: int
    da_risolvere: int
    in_attesa: int                          # solo del pagamento: non c'è niente da fare
    piu_vecchio: Optional[str]              # data del più vecchio tra quelli da preparare e da risolvere


@dataclass(frozen=True)
class DaRiporre:
    id_ordine: str
    numero: str
    data_ora: str
    annullato: bool                         # altrimenti è stato solo ridotto, e il resto va spedito
    codice: str
    deposito: int
    pezzi: int


@dataclass(frozen=True)
class Concluso:
    ordine: OrdineOnline
    come: str
    quando: str


# ----------------------------------------------------------------------
# Preparare
# ----------------------------------------------------------------------

def _pezzi(conn, condizione, *valori):
    # Una riga pagata con i centesimi divisi sono più movimenti dello stesso articolo: qui torna una sola.
    return [PezzoDaPrendere(*riga) for riga in conn.execute(f"""
        SELECT o.id, o.numero, o.data_ora, m.codice, m.id_deposito_origine, SUM(m.quantita),
               COALESCE((SELECT quantita FROM pezzi_presi p WHERE p.id_ordine = o.id AND p.codice = m.codice
                         AND p.id_deposito = m.id_deposito_origine), 0)
        FROM ordini_online o JOIN movimenti_magazzino m ON m.id_transazione = o.id_transazione
        WHERE m.tipo = {SCARICO} AND m.storico_passivo = 0 AND o.evaso_il IS NULL AND {condizione}
        GROUP BY o.id, m.codice, m.id_deposito_origine
        ORDER BY m.id_deposito_origine = {BOX} DESC, o.data_ora, o.numero, MIN(m.id)
        """, valori)]


def pezzi_da_preparare(conn):
    """Prima quelli nel Box e poi quelli in Negozio, dall'ordine più vecchio. Ci sono anche i già presi."""
    return _pezzi(conn, "o.pronto_il IS NULL")


def pezzi_dell_ordine(conn, id_ordine):
    return _pezzi(conn, "o.id = ?", id_ordine)


def impegni(conn, codice, deposito):
    """(numero, pezzi) degli ordini che devono ancora prendere questo articolo da quel deposito."""
    return [(p.numero, p.mancano) for p in _pezzi(conn, "o.pronto_il IS NULL AND m.codice = ? AND m.id_deposito_origine = ?",
                                                  codice, deposito) if p.mancano > 0]


def prendi(cursor, codice):
    """Una lettura vale un pezzo e va all'ordine più vecchio che lo chiede."""
    articolo = leggi_articolo(cursor, codice)
    if articolo is None:
        return EsitoPresa(SCONOSCIUTO)
    pezzi = sorted(pezzi_da_preparare(cursor), key=lambda p: (p.data_ora, p.numero))
    pezzo = next((p for p in pezzi if p.codice == codice and p.mancano > 0), None)
    if pezzo:
        cursor.execute("INSERT OR IGNORE INTO pezzi_presi (id_ordine, codice, id_deposito, quantita) VALUES (?, ?, ?, 0)",
                       (pezzo.id_ordine, codice, pezzo.deposito))
        cursor.execute("UPDATE pezzi_presi SET quantita = quantita + 1 WHERE id_ordine = ? AND codice = ? AND id_deposito = ?",
                       (pezzo.id_ordine, codice, pezzo.deposito))
        mancano = sum(p.mancano for p in pezzi if p.id_ordine == pezzo.id_ordine) - 1
        if not mancano:
            concludi(cursor, pezzo.id_ordine)
        return EsitoPresa(PRESO if mancano else PRONTO, articolo, pezzo.id_ordine, pezzo.numero, mancano)

    # Un ordine appena pronto conta ancora: il lettore può aver letto due volte l'ultimo pezzo.
    recenti = pezzi + _pezzi(cursor, "o.pronto_il >= datetime('now', '-12 hours') AND m.codice = ?", codice)
    pezzo = next((p for p in recenti if p.codice == codice), None)
    if pezzo:
        chiesti = sum(p.chiesti for p in recenti if (p.id_ordine, p.codice) == (pezzo.id_ordine, codice))
        return EsitoPresa(GIA_PRESO, articolo, pezzo.id_ordine, pezzo.numero, chiesti=chiesti)
    for pezzo in pezzi:
        atteso = leggi_articolo(cursor, pezzo.codice)
        if pezzo.mancano and atteso.descrizione == articolo.descrizione:
            return EsitoPresa(VARIANTE, articolo, pezzo.id_ordine, pezzo.numero, atteso=atteso)
    # Un ordine in sospeso o già spedito lo chiede lo stesso: dire di no farebbe vendere un pezzo già pagato.
    sospesi = sorted(ordini_sospesi(cursor), key=lambda s: s.problema == IN_ATTESA)
    for sospeso in sospesi:
        if any(riga.merce and riga.sku == codice for riga in sospeso.ordine.righe):
            return EsitoPresa(ATTESA if sospeso.problema == IN_ATTESA else FERMO, articolo, sospeso.ordine.id, sospeso.ordine.numero)
    spedito = cursor.execute(
        "SELECT o.id, o.numero FROM ordini_online o JOIN righe_ordini_online r ON r.id_ordine = o.id "
        "WHERE r.sku = ? AND r.merce = 1 AND o.annullato_il IS NULL AND o.evaso_il >= datetime('now', '-12 hours') "
        "ORDER BY o.evaso_il DESC", (codice,)).fetchone()
    if spedito:
        return EsitoPresa(SPEDITO, articolo, *spedito)
    da_abbinare = next((s.ordine.numero for s in sospesi
                        if any(m.tipo in (CODICE, SENZA_CODICE) for m in motivi_di(cursor, s.ordine))), None)
    return EsitoPresa(NON_RICHIESTO, articolo, da_abbinare=da_abbinare)


def concludi(cursor, id_ordine):
    """L'ordine è pronto. Succede da solo con l'ultima lettura; a mano serve per uno riaperto con tutti i pezzi presi."""
    pezzi = pezzi_dell_ordine(cursor, id_ordine)
    if not pezzi or any(pezzo.mancano > 0 for pezzo in pezzi):
        raise OperazioneNonValida("A questo ordine mancano ancora dei pezzi.")
    cursor.execute("UPDATE ordini_online SET pronto_il = CURRENT_TIMESTAMP WHERE id = ?", (id_ordine,))


def nel_pacco(conn, id_ordine):
    """(codice, deposito, pezzi) già letti per un ordine, anche se nel frattempo si è fermato."""
    return conn.execute("SELECT codice, id_deposito, quantita FROM pezzi_presi WHERE id_ordine = ? AND quantita > 0 "
                        "ORDER BY rowid", (id_ordine,)).fetchall()


def fermi_nel_pacco(conn, codice):
    """(numero, deposito, pezzi) nei pacchi di ordini fermi: non essendo vendite, contano ancora in giacenza."""
    return conn.execute("SELECT o.numero, p.id_deposito, p.quantita FROM pezzi_presi p JOIN ordini_online o ON o.id = p.id_ordine "
                        "WHERE o.id_transazione IS NULL AND p.codice = ? AND p.quantita > 0 ORDER BY o.data_ora",
                        (codice,)).fetchall()


def presi_da(conn, codice, deposito):
    """Pezzi letti di recente e segnati come usciti da un deposito: il programma lo suppone, chi li ha presi lo sa."""
    return conn.execute("SELECT COALESCE(SUM(p.quantita), 0) FROM pezzi_presi p JOIN ordini_online o ON o.id = p.id_ordine "
                        "WHERE p.codice = ? AND p.id_deposito = ? AND o.evaso_il IS NULL "
                        "AND (o.pronto_il IS NULL OR o.pronto_il >= datetime('now', '-12 hours'))",
                        (codice, deposito)).fetchone()[0]


def rimetti(cursor, id_ordine, codice, deposito):
    """Toglie l'ultima lettura: il pezzo torna da prendere."""
    if leggi_ordine(cursor, id_ordine).evaso:
        raise OperazioneNonValida("Su Shopify questo ordine risulta già spedito.")
    cursor.execute("UPDATE pezzi_presi SET quantita = quantita - 1 "
                   "WHERE id_ordine = ? AND codice = ? AND id_deposito = ? AND quantita > 0", (id_ordine, codice, deposito))
    if cursor.rowcount != 1:
        raise OperazioneNonValida("Questo pezzo non risulta preso.")
    cursor.execute("UPDATE ordini_online SET pronto_il = NULL WHERE id = ?", (id_ordine,))


# ----------------------------------------------------------------------
# Al banco
# ----------------------------------------------------------------------

def _in_pacchi_fermi(conn, codice):
    """Pezzi del Negozio già nel pacco di un ordine fermo: contano in giacenza, ma sullo scaffale non ci sono."""
    return sum(pezzi for _, deposito, pezzi in fermi_nel_pacco(conn, codice) if deposito == NEGOZIO)


def articolo_al_banco(conn, codice):
    """L'articolo con i pezzi che chi vende ha davvero davanti, compresi quelli promessi online e non ancora presi."""
    articolo = leggi_articolo(conn, codice)
    promessi = sum(pezzi for _, pezzi in impegni(conn, codice, NEGOZIO))
    differenza = promessi - _in_pacchi_fermi(conn, codice)
    return replace(articolo, giac_negozio=articolo.giac_negozio + differenza) if articolo and differenza else articolo


def vendi_al_banco(cursor, carrello, metodo):
    """registra_vendita, dando la precedenza al cliente in negozio.

    Se servono i pezzi di un ordine online non ancora presi, li cede l'ultimo arrivato, che poi si serve
    dal Box o torna in sospeso. Restituisce la vendita e gli ordini toccati: (numero, si può ancora preparare).
    """
    ritirati = {}
    for riga in carrello.righe:
        for pezzo in sorted(_pezzi(cursor, "o.pronto_il IS NULL AND m.codice = ? AND m.id_deposito_origine = ?",
                                   riga.codice, NEGOZIO), key=lambda p: (p.data_ora, p.numero), reverse=True):
            if giacenza(cursor, riga.codice, NEGOZIO) - _in_pacchi_fermi(cursor, riga.codice) >= riga.quantita:
                break
            if pezzo.mancano > 0:
                ritira(cursor, pezzo.id_ordine)
                ritirati[pezzo.id_ordine] = pezzo
        in_pacchi = _in_pacchi_fermi(cursor, riga.codice)
        liberi = giacenza(cursor, riga.codice, NEGOZIO) - in_pacchi
        if in_pacchi and riga.quantita > liberi:
            if riga.quantita > riga.consenso and not riga.nuovo:
                raise ScortaInsufficiente(riga.codice, NEGOZIO, liberi, riga.quantita)
            # Chi vende dice che ce n'è un altro: quello nel pacco deve restare in giacenza.
            registra_rettifica(cursor, riga.codice, NEGOZIO, min(in_pacchi, riga.quantita - liberi),
                               "Allineamento forzato per vendita sottoscorta")
    vendita = registra_vendita(cursor, carrello, metodo)
    return vendita, [(pezzo.numero, completa(cursor, id_ordine).problema is None)
                     for id_ordine, pezzo in sorted(ritirati.items(), key=lambda voce: voce[1].data_ora)]


# ----------------------------------------------------------------------
# Il pezzo non si trova
# ----------------------------------------------------------------------

def non_si_trova(cursor, codice, deposito):
    """In quel deposito non ce ne sono: la sua giacenza va a zero e chi li aspettava si serve dall'altro.

    Vale per tutti gli ordini che li aspettano da lì, dal più vecchio. Chi resta senza
    torna in sospeso. I pezzi già presi restano dove sono: nel pacco.
    """
    fermi = [p for p in pezzi_da_preparare(cursor) if (p.codice, p.deposito) == (codice, deposito) and p.mancano > 0]
    if not fermi:
        raise OperazioneNonValida("Nessun ordine aspetta più questo pezzo.")
    prima = giacenze(cursor, codice)
    for pezzo in fermi:
        ritira(cursor, pezzo.id_ordine)
    # Annullate quelle uscite, in giacenza devono restare solo i pezzi che sono già in un pacco.
    presi = cursor.execute("SELECT COALESCE(SUM(p.quantita), 0) FROM pezzi_presi p JOIN ordini_online t ON t.id = p.id_ordine "
                           "WHERE t.id_transazione IS NULL AND p.codice = ? AND p.id_deposito = ?", (codice, deposito)).fetchone()[0]
    negozio, box = giacenze(cursor, codice)
    registra_rettifica(cursor, codice, deposito, presi - (negozio if deposito == NEGOZIO else box), NOTA_INTROVABILE)
    esiti = [(pezzo.numero, completa(cursor, pezzo.id_ordine).problema is None) for pezzo in fermi]
    return EsitoIntrovabile(prima, giacenze(cursor, codice), esiti)


def anteprima_non_si_trova(conn, codice, deposito):
    """Che cosa succederebbe: si prova davvero e si torna indietro."""
    conn.execute("SAVEPOINT anteprima")
    try:
        return non_si_trova(conn.cursor(), codice, deposito)
    finally:
        conn.execute("ROLLBACK TO anteprima")
        conn.execute("RELEASE anteprima")


# ----------------------------------------------------------------------
# Risolvere, annullare, riaprire
# ----------------------------------------------------------------------

def motivi(conn, id_ordine):
    return motivi_di(conn, leggi_ordine(conn, id_ordine))


def escludi_riga(cursor, id_ordine, id_riga):
    """Una mancia o un buono: non si prepara, non scala pezzi e resta fuori dal totale della vendita."""
    riga = riga_sospesa(cursor, id_ordine, id_riga)
    if leggi_articolo(cursor, riga.sku) is not None:
        raise OperazioneNonValida("Questa riga è un articolo del gestionale: non si può togliere.")
    if sum(altra.merce for altra in leggi_ordine(cursor, id_ordine).righe) <= 1:
        raise OperazioneNonValida("È l'unica riga dell'ordine. Se è stato annullato, toglilo dall'elenco.")
    cursor.execute("UPDATE righe_ordini_online SET merce = 0 WHERE id_ordine = ? AND id_riga = ?", (id_ordine, id_riga))
    return completa(cursor, id_ordine)


def annulla(cursor, id_ordine, visto=None):
    """L'ordine è stato annullato su Shopify. Se era già una vendita la annulla, e la merce torna in giacenza.

    visto è l'ordine com'era quando si è posta la domanda: se intanto è stato pagato o spedito non si tocca niente.
    """
    ordine = leggi_ordine(cursor, id_ordine)
    id_transazione, annullato = cursor.execute("SELECT id_transazione, annullato_il FROM ordini_online WHERE id = ?",
                                               (id_ordine,)).fetchone()
    if annullato:
        raise OperazioneNonValida("Questo ordine è già stato tolto.")
    if ordine.evaso and (id_transazione is not None or visto and not visto.evaso):
        raise OperazioneNonValida("Su Shopify questo ordine risulta già spedito: non è stato tolto.")
    if visto and ordine.pagato and not visto.pagato:
        raise OperazioneNonValida("Nel frattempo l'ordine è stato pagato: non è stato tolto.")
    togli(cursor, id_ordine)


def riapri(cursor, id_ordine):
    """Rimette al lavoro un ordine pronto o tolto per sbaglio. I pezzi di uno pronto restano presi.

    Di uno tolto si dimenticano gli abbinamenti fatti a mano: è l'unico modo per correggerne uno sbagliato.
    """
    if leggi_ordine(cursor, id_ordine).annullato:
        raise OperazioneNonValida("Questo ordine è stato annullato su Shopify: non si può rimettere.")
    cursor.execute("UPDATE righe_ordini_online SET sku = sku_sito, merce = 1 WHERE id_ordine = ? "
                   "AND NOT EXISTS (SELECT 1 FROM articoli WHERE codice = sku_sito) "
                   "AND id_ordine IN (SELECT id FROM ordini_online WHERE annullato_il IS NOT NULL)", (id_ordine,))
    cursor.execute("UPDATE ordini_online SET annullato_il = NULL, pronto_il = NULL WHERE id = ?", (id_ordine,))
    return completa(cursor, id_ordine)


def ripara(cursor):
    """Toglie gli ordini la cui vendita è stata annullata, tutta o in parte, dalla versione precedente del programma.

    Lì Annulla vale una riga sola. Così tornano visibili, tra i conclusi, e da lì si possono rimettere.
    """
    for id_ordine, in cursor.execute(f"""
            SELECT o.id FROM ordini_online o
            WHERE o.id_transazione IS NOT NULL AND o.evaso_il IS NULL
              AND (SELECT COALESCE(SUM(quantita), 0) FROM movimenti_magazzino m
                   WHERE m.id_transazione = o.id_transazione AND m.tipo = {SCARICO} AND m.storico_passivo = 0)
               <> (SELECT SUM(quantita) FROM righe_ordini_online r WHERE r.id_ordine = o.id AND r.merce = 1)
            """).fetchall():
        togli(cursor, id_ordine)


def da_riporre(conn):
    """Pezzi rimasti in un pacco dopo che l'ordine è stato ridotto o annullato su Shopify."""
    return [DaRiporre(id_, numero, data_ora, bool(annullato), *pezzo) for id_, numero, data_ora, annullato, *pezzo in conn.execute(
        "SELECT o.id, o.numero, o.data_ora, o.annullato_sul_sito, p.codice, p.id_deposito, p.quantita "
        "FROM pezzi_da_riporre p JOIN ordini_online o ON o.id = p.id_ordine ORDER BY o.data_ora, p.rowid")]


def riposti(cursor, id_ordine):
    """I pezzi sono tornati al loro posto. In giacenza c'erano già."""
    cursor.execute("DELETE FROM pezzi_da_riporre WHERE id_ordine = ?", (id_ordine,))


def ordine_del_movimento(conn, id_movimento):
    """(id, numero) dell'ordine online da cui è nata una vendita, o None."""
    return conn.execute("SELECT o.id, o.numero FROM ordini_online o JOIN movimenti_magazzino m "
                        "ON m.id_transazione = o.id_transazione WHERE m.id = ?", (id_movimento,)).fetchone()


# ----------------------------------------------------------------------
# Elenchi
# ----------------------------------------------------------------------

def conteggi(conn):
    preparare = {p.id_ordine: p.data_ora for p in pezzi_da_preparare(conn)}
    sospesi = conn.execute("SELECT data_ora, problema FROM ordini_online "
                           "WHERE id_transazione IS NULL AND annullato_il IS NULL").fetchall()
    risolvere = [data for data, problema in sospesi if problema != IN_ATTESA]
    riporre = {r.id_ordine: r.data_ora for r in da_riporre(conn)}
    return Conteggi(len(preparare), len(risolvere) + len(riporre), len(sospesi) - len(risolvere),
                    min([*preparare.values(), *risolvere, *riporre.values()], default=None))


def conclusi(conn, giorni=GIORNI_CONCLUSI):
    """Pronti, spediti e annullati negli ultimi giorni, dal più recente."""
    righe = conn.execute(f"""
        SELECT id, CASE WHEN annullato_il IS NOT NULL THEN '{ANNULLATO}' WHEN evaso_il IS NOT NULL THEN '{SPEDITO}'
                        ELSE '{PRONTO}' END, COALESCE(annullato_il, evaso_il, pronto_il) AS quando
        FROM ordini_online
        WHERE (annullato_il IS NOT NULL OR (id_transazione IS NOT NULL AND (evaso_il IS NOT NULL OR pronto_il IS NOT NULL)))
          AND quando >= datetime('now', ?)
        ORDER BY quando DESC, data_ora DESC
        """, (f'-{int(giorni)} days',)).fetchall()
    return [Concluso(leggi_ordine(conn, id_), come, quando) for id_, come, quando in righe]
