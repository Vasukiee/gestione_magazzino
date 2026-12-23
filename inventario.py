"""Logica di magazzino indipendente dalla GUI.

Tutto cio' che riguarda giacenze, rettifiche e parsing dei valori inseriti
dall'operatore vive qui, senza dipendenze da tkinter: e' il livello che i
test possono esercitare in modo headless.
"""
import re
from decimal import ROUND_HALF_UP, Decimal

NEGOZIO = 1
BOX = 2

# Tipi di movimento
CARICO = 1
SCARICO = 2
RESO_CLIENTE = 3
RESO_FORNITORE = 4
TRASFERIMENTO = 5
RETTIFICA_POSITIVA = 6
RETTIFICA_NEGATIVA = 7
MODIFICA_ANAGRAFICA = 8

NOMI_OPERAZIONE = {
    CARICO: 'Carico',
    SCARICO: 'Scarico',
    RESO_CLIENTE: 'Reso Cliente',
    RESO_FORNITORE: 'Reso Fornitore',
    TRASFERIMENTO: 'Trasferimento Interno',
    RETTIFICA_POSITIVA: 'Rettifica Positiva',
    RETTIFICA_NEGATIVA: 'Rettifica Negativa',
    MODIFICA_ANAGRAFICA: 'Modifica Anagrafica',
}


class ValoreNonValido(ValueError):
    """Input dell'operatore che non e' interpretabile: va segnalato, non silenziato."""

    def __init__(self, campo, valore, messaggio=None):
        self.campo = campo
        self.valore = valore
        super().__init__(messaggio or f"'{valore}' non è un valore valido per il campo {campo}.")


class OperazioneNonValida(Exception):
    """Operazione rifiutata: str() è il testo da mostrare all'operatore."""


class ArticoloInesistente(OperazioneNonValida):
    def __init__(self, codice):
        self.codice = codice
        super().__init__(f"L'articolo {codice} non esiste.")


def nome_articolo(descrizione, colore, taglia):
    """'Giacca lana, Verde M'"""
    variante = ' '.join(filter(None, (colore, taglia)))
    return f"{descrizione}, {variante}" if variante else descrizione


def arrotonda(valore):
    """Importo al centesimo. Decimal(str()) perché round(2.675, 2) darebbe 2.67."""
    return float(Decimal(str(valore)).quantize(Decimal('0.01'), ROUND_HALF_UP))


def euro(valore):
    """1234.5 -> '1.234,50 €'"""
    testo = f"{arrotonda(valore or 0) + 0.0:,.2f}"
    return testo.replace(',', ' ').replace('.', ',').replace(' ', '.') + ' €'


def prezzo_per_campo(valore):
    """1234.5 -> '1234,50', come si riscrive in un campo modificabile."""
    return f"{arrotonda(valore or 0) + 0.0:.2f}".replace('.', ',')


def parse_prezzo(testo, campo="prezzo"):
    """Converte il testo di un campo prezzo in float.

    Vuoto -> 0.0. Qualsiasi altra cosa non interpretabile solleva
    ValoreNonValido: prima un prezzo scritto male diventava silenziosamente
    0.00 e l'articolo veniva venduto gratis.
    """
    if testo is None:
        return 0.0
    # Il simbolo di valuta si toglie solo ai bordi: '12€50' deve essere
    # rifiutato, non interpretato come 1250.
    pulito = str(testo).strip().strip('€').strip()
    if not pulito:
        return 0.0
    # '1.500' può voler dire 1500 oppure 1,50: decide chi scrive.
    ambiguo = re.fullmatch(r'([0-9]*)\.([0-9]{3})', pulito)
    if ambiguo:
        intero, decimali = ambiguo.groups()
        raise ValoreNonValido(
            campo, testo, f"{campo}: scritto così è ambiguo. "
                          f"Scrivi {int(intero + decimali)} oppure {int(intero or 0)},{decimali[:2]}.")
    # float() da solo accetterebbe anche '1e3', '1_000' e 'nan'. Al massimo cinque cifre intere:
    # oltre è quasi certamente un codice a barre letto nel campo sbagliato.
    # Lo stesso per i decimali: '59,90' più un codice letto in coda non è 59,91.
    if not re.fullmatch(r'[0-9]{1,5}([.,][0-9]{0,4})?|[.,][0-9]{1,4}', pulito):
        raise ValoreNonValido(campo, testo, f"{campo} non valido. Scrivilo così: 59,90")
    return arrotonda(pulito.replace(',', '.'))


def parse_quantita(testo, campo="quantita", minimo=0, massimo=None):
    """Converte il testo di un campo quantita in int: sono ammesse solo cifre."""
    pulito = str(testo).strip()
    # Più cifre del massimo, anche se sono zeri iniziali: è un codice letto nel campo sbagliato.
    if not re.fullmatch(r'[0-9]+', pulito) or (massimo is not None and len(pulito) > len(str(massimo))):
        raise ValoreNonValido(campo, testo)
    valore = int(pulito)
    if valore < minimo or (massimo is not None and valore > massimo):
        raise ValoreNonValido(campo, testo)
    return valore


def codice_in_fondo(testo):
    """Le cifre in fondo a un testo, se sono tante da sembrare un codice letto lì per sbaglio."""
    trovato = re.search(r'[0-9]{8,}$', testo.strip())
    return trovato.group() if trovato else ''


def giacenza(conn, codice, deposito):
    """Giacenza di un articolo in un singolo deposito, letta dalla vista."""
    colonna = 'giac_negozio' if deposito == NEGOZIO else 'giac_box'
    riga = conn.execute(
        f"SELECT {colonna} FROM v_giacenze WHERE codice = ?", (codice,)
    ).fetchone()
    return riga[0] if riga else 0


def giacenze(conn, codice):
    """Coppia (negozio, box) per un articolo."""
    riga = conn.execute(
        "SELECT giac_negozio, giac_box FROM v_giacenze WHERE codice = ?", (codice,)
    ).fetchone()
    return (riga[0], riga[1]) if riga else (0, 0)


def registra_rettifica(cursor, codice, deposito, delta, nota=None):
    """Scrive il movimento di rettifica che porta la giacenza del delta richiesto.

    delta > 0 -> rettifica positiva (tipo 6), delta < 0 -> negativa (tipo 7).
    Non fa commit: deve stare nella transazione del chiamante.
    """
    if delta == 0:
        return None
    if delta > 0:
        cursor.execute(
            "INSERT INTO movimenti_magazzino (codice, quantita, id_deposito_destinazione, tipo, riferimento_bolla) "
            "VALUES (?, ?, ?, ?, ?)",
            (codice, delta, deposito, RETTIFICA_POSITIVA, nota),
        )
    else:
        cursor.execute(
            "INSERT INTO movimenti_magazzino (codice, quantita, id_deposito_origine, tipo, riferimento_bolla) "
            "VALUES (?, ?, ?, ?, ?)",
            (codice, abs(delta), deposito, RETTIFICA_NEGATIVA, nota),
        )
    return cursor.lastrowid


def quantita_in_carrello(carrello, codice):
    """Pezzi dello stesso articolo gia' nel carrello ma non ancora scaricati."""
    return sum(riga['qta'] for riga in carrello if riga['codice'] == codice)
