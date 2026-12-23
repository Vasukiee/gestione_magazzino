"""Sconti: calcolo, lettura dei valori scritti dall'operatore e archivio per articolo.

Qui non si fa commit: chi chiama decide la transazione.
"""
import datetime
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from inventario import (ArticoloInesistente, OperazioneNonValida, ValoreNonValido,
                        arrotonda, euro, nome_articolo, parse_prezzo,
                        parse_quantita)

CAUSALE_PREDEFINITA = 'Sconto cortesia'


def data_odierna():
    """Oggi secondo l'orologio del negozio: date('now') di SQLite sarebbe in UTC."""
    return datetime.date.today()


@dataclass(frozen=True)
class Sconto:
    """In percentuale oppure in euro, mai entrambi."""
    percentuale: Optional[int] = None
    importo: Optional[float] = None

    def __post_init__(self):
        if (self.percentuale is None) == (self.importo is None):
            raise ValueError("Serve la percentuale oppure l'importo.")

    @staticmethod
    def da_colonne(percentuale, importo):
        if percentuale:
            return Sconto(percentuale=percentuale)
        return Sconto(importo=importo) if importo else None

    def applica(self, prezzo):
        prezzo = Decimal(str(prezzo))
        if self.percentuale is not None:
            return arrotonda(prezzo * (100 - self.percentuale) / 100)
        return arrotonda(prezzo - Decimal(str(self.importo)))

    @property
    def testo(self):
        return euro(self.importo) if self.percentuale is None else f"{self.percentuale}%"


def sconto_in_corso(sconto, fino_al, oggi=None):
    """Lo sconto se vale ancora (la data di scadenza è compresa), altrimenti None."""
    if sconto is None or (fino_al is not None and fino_al < (oggi or data_odierna())):
        return None
    return sconto


def parse_sconto(testo, in_euro):
    if in_euro:
        importo = parse_prezzo(testo, "Sconto")
        if importo <= 0:
            raise ValoreNonValido("Sconto", testo, "Scrivi uno sconto maggiore di zero.")
        return Sconto(importo=importo)
    try:
        return Sconto(percentuale=parse_quantita(testo.strip().rstrip('%'), "Sconto", 1, 99))
    except ValoreNonValido:
        raise ValoreNonValido("Sconto", testo, "Scrivi una percentuale intera da 1 a 99.")


def parse_scadenza(testo, oggi=None):
    """'gg/mm/aaaa' oppure 'gg/mm'; senza anno vale la prossima volta che cade."""
    oggi = oggi or data_odierna()
    parti = re.fullmatch(r'([0-9]{1,2})/([0-9]{1,2})(?:/([0-9]{4}))?', testo.strip())
    if parti:
        giorno, mese, anno = parti.groups()
        # Otto anni bastano per trovare un 29 febbraio.
        for possibile in [int(anno)] if anno else range(oggi.year, oggi.year + 9):
            try:
                data = datetime.date(possibile, int(mese), int(giorno))
            except ValueError:
                continue
            if data >= oggi:
                return data
            if anno:
                raise ValoreNonValido("Fino al", testo, "Questa data è già passata.")
    raise ValoreNonValido("Fino al", testo, "Scrivi la data come 31/01 oppure 31/01/2027.")


def varianti(conn, codice):
    """Codici in elenco con la stessa descrizione, più quello indicato."""
    return [riga[0] for riga in conn.execute("""
        SELECT codice FROM articoli
        WHERE codice = ? OR (attivo = 1 AND descrizione = (SELECT descrizione FROM articoli WHERE codice = ?))
        ORDER BY codice
        """, (codice, codice))]


def imposta_sconto(cursor, codici, sconto, fino_al=None):
    """fino_al (date) è l'ultimo giorno valido; None significa fino a esaurimento scorte."""
    for codice in codici:
        riga = cursor.execute("SELECT descrizione, colore, taglia, prezzo_vendita FROM articoli WHERE codice = ?",
                              (codice,)).fetchone()
        if riga is None:
            raise ArticoloInesistente(codice)
        # Un articolo senza prezzo non si vende comunque: non deve fermare le altre taglie.
        if riga[3] and sconto.applica(riga[3]) <= 0:
            raise OperazioneNonValida(
                f"Con questo sconto il prezzo scenderebbe a zero: {nome_articolo(*riga[:3])}, {euro(riga[3])}.")
    cursor.executemany(
        "UPDATE articoli SET sconto_percentuale = ?, sconto_importo = ?, sconto_fino_al = ? WHERE codice = ?",
        [(sconto.percentuale, sconto.importo, fino_al and fino_al.isoformat(), codice) for codice in codici])


def togli_sconto(cursor, codici):
    cursor.executemany(
        "UPDATE articoli SET sconto_percentuale = NULL, sconto_importo = NULL, sconto_fino_al = NULL WHERE codice = ?",
        [(codice,) for codice in codici])


def scadenza_proposta(conn, oggi=None):
    """La data più lontana tra gli sconti in corso."""
    data = conn.execute("SELECT MAX(sconto_fino_al) FROM articoli WHERE attivo = 1 AND sconto_fino_al >= ?",
                        ((oggi or data_odierna()).isoformat(),)).fetchone()[0]
    return data and datetime.date.fromisoformat(data)
