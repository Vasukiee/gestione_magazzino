"""Carrello di vendita e registrazione del pagamento.

Il carrello vive in memoria. Gli articoli che riceve sono appena riletti dal
database; il prezzo di ogni riga si fissa quando la riga cambia e non si
ricalcola leggendolo, così il totale mostrato è quello registrato.
"""
from dataclasses import dataclass
from decimal import Decimal
from typing import List, Optional

from inventario import (CARICO, NEGOZIO, SCARICO, OperazioneNonValida, arrotonda,
                        giacenza, registra_rettifica)
from operazioni import NOTA_CARICO_IMPLICITO, Articolo, ScortaInsufficiente
from sconti import CAUSALE_PREDEFINITA, Sconto


@dataclass
class RigaCarrello:
    articolo: Articolo
    quantita: int
    consenso: int = 0                           # quantità fino a cui è stata accettata la mancanza
    nuovo: bool = False                         # creato durante la vendita: si carica al pagamento
    sconto_vendita: Optional[Sconto] = None     # solo per questa vendita, prevale su quello dell'articolo
    sconto: Optional[Sconto] = None             # quello applicato
    prezzo: float = 0.0

    @property
    def codice(self):
        return self.articolo.codice

    @property
    def prezzo_pieno(self):
        return self.articolo.prezzo_vendita

    @property
    def importo(self):
        return arrotonda(Decimal(str(self.prezzo)) * self.quantita)

    def fissa(self, articolo):
        """Prende dati e prezzo dell'articolo appena riletto."""
        self.articolo = articolo
        if self.nuovo and articolo.giac_negozio > 0:
            # Nel frattempo è stato caricato davvero: ora la giacenza conta come per tutti gli altri.
            self.nuovo, self.consenso = False, 0
        if self.sconto_vendita and self.sconto_vendita.applica(self.prezzo_pieno) <= 0:
            self.sconto_vendita = None
        self.sconto = self.sconto_vendita or articolo.sconto()
        self.prezzo = self.sconto.applica(self.prezzo_pieno) if self.sconto else self.prezzo_pieno
        if self.quantita <= articolo.giac_negozio:
            self.consenso = 0


class Carrello:
    def __init__(self):
        self.svuota()

    def svuota(self):
        self.righe = []         # l'ultima letta per prima
        self._decaduto = False
        self._azzera_sconto()

    def _azzera_sconto(self):
        self.sconto_totale = None
        self.causale = CAUSALE_PREDEFINITA

    @property
    def vuoto(self):
        return not self.righe

    @property
    def pezzi(self):
        return sum(riga.quantita for riga in self.righe)

    @property
    def somma(self):
        """Totale delle righe, prima dello sconto sul totale."""
        return arrotonda(sum(Decimal(str(riga.importo)) for riga in self.righe))

    @property
    def totale(self):
        return self.sconto_totale.applica(self.somma) if self.sconto_totale else self.somma

    @property
    def sconto_importo(self):
        return arrotonda(self.somma - self.totale)

    def riga(self, codice):
        return next((riga for riga in self.righe if riga.codice == codice), None)

    def aggiungi(self, articolo, quantita, forza=False, nuovo=False):
        """nuovo: articolo appena creato, la merce che manca si carica al pagamento."""
        riga = self.riga(articolo.codice)
        gia = riga.quantita if riga else 0
        riga = self._porta_a(articolo, gia + quantita, forza or nuovo)
        riga.nuovo = riga.nuovo or nuovo
        self.righe.remove(riga)
        self.righe.insert(0, riga)
        return riga

    def imposta_quantita(self, articolo, quantita, forza=False):
        if self.riga(articolo.codice) is None:
            raise OperazioneNonValida("Questo articolo non è nel carrello.")
        return self._porta_a(articolo, quantita, forza)

    def _porta_a(self, articolo, quantita, forza):
        riga = self.riga(articolo.codice)
        gia, consenso = (riga.quantita, riga.consenso) if riga else (0, 0)
        if quantita < 1:
            raise ValueError("La quantità minima è 1.")
        if articolo.prezzo() <= 0:
            raise OperazioneNonValida("Prezzo mancante")
        # Ridurre è sempre permesso: se la merce manca, la domanda torna al pagamento.
        if not forza and gia < quantita and quantita > max(articolo.giac_negozio, consenso):
            raise ScortaInsufficiente(articolo.codice, NEGOZIO, articolo.giac_negozio, quantita - gia, gia)
        if riga is None:
            riga = RigaCarrello(articolo, quantita)
            self.righe.insert(0, riga)
        riga.quantita = quantita
        if forza:
            riga.consenso = max(consenso, quantita)
        riga.fissa(articolo)
        self._verifica_sconto()
        return riga

    def togli(self, codice):
        self.righe = [riga for riga in self.righe if riga.codice != codice]
        self._verifica_sconto()

    def aggiorna(self, articolo):
        """Da chiamare quando l'articolo può essere cambiato. True se cambia il prezzo della riga."""
        riga = self.riga(articolo.codice)
        if riga is None:
            return False
        prezzo = riga.prezzo
        riga.fissa(articolo)
        self._verifica_sconto()
        return riga.prezzo != prezzo

    def sconto_solo_vendita(self, codice, sconto):
        """None lo toglie e fa tornare lo sconto dell'articolo, se c'è."""
        riga = self.riga(codice)
        if riga is None:
            raise OperazioneNonValida("Questo articolo non è nel carrello.")
        if sconto and sconto.applica(riga.prezzo_pieno) <= 0:
            raise OperazioneNonValida("Con questo sconto il prezzo scenderebbe a zero.")
        riga.sconto_vendita = sconto
        riga.fissa(riga.articolo)
        self._verifica_sconto()

    def imposta_sconto_totale(self, sconto, causale=''):
        """None lo toglie; una causale vuota diventa quella predefinita."""
        if sconto and self.vuoto:
            raise OperazioneNonValida("Il carrello è vuoto.")
        if sconto and sconto.applica(self.somma) <= 0:
            raise OperazioneNonValida("Lo sconto deve essere minore del totale.")
        self._decaduto = False
        self._azzera_sconto()
        if sconto:
            self.sconto_totale = sconto
            self.causale = causale.strip() or CAUSALE_PREDEFINITA

    def _verifica_sconto(self):
        """Lo sconto in euro decade se il carrello non lo copre; nessuno dei due passa alla vendita dopo."""
        if self.sconto_totale and (self.vuoto or self.totale <= 0):
            self._decaduto = not self.vuoto
            self._azzera_sconto()

    def sconto_decaduto(self):
        """True una volta sola, se lo sconto sul totale è stato tolto perché non più coperto."""
        decaduto, self._decaduto = self._decaduto, False
        return decaduto


@dataclass(frozen=True)
class EsitoVendita:
    id_transazione: int
    totale: float
    pezzi: int
    id_movimenti: List[int]     # nell'ordine di lettura, come nomi
    nomi: List[str]             # 'Giacca lana' oppure '3 Calze lunghe'


def registra_vendita(cursor, carrello, metodo):
    """Scrive la vendita nella transazione del chiamante. Il carrello non viene svuotato."""
    if carrello.vuoto:
        raise OperazioneNonValida("Il carrello è vuoto.")
    righe = carrello.righe[::-1]
    # Prima tutti i controlli: se manca il consenso non si scrive niente.
    mancanti = {}
    for riga in righe:
        if riga.prezzo <= 0:
            raise OperazioneNonValida(f"Prezzo mancante: {riga.articolo.nome}")
        disponibile = giacenza(cursor, riga.codice, NEGOZIO)
        if riga.quantita > max(disponibile, riga.consenso):
            raise ScortaInsufficiente(riga.codice, NEGOZIO, disponibile, riga.quantita)
        mancanti[riga.codice] = max(riga.quantita - disponibile, 0)

    sconto = carrello.sconto_totale
    totale = carrello.totale
    cursor.execute("INSERT INTO transazioni (totale, metodo_pagamento, sconto_percentuale, sconto_importo, "
                   "sconto_causale) VALUES (?, ?, ?, ?, ?)",
                   (totale, metodo, sconto and sconto.percentuale, sconto and carrello.sconto_importo,
                    sconto and carrello.causale))
    id_transazione = cursor.lastrowid

    id_movimenti = []
    for riga in righe:
        mancano = mancanti[riga.codice]
        if mancano and riga.nuovo:
            # Scritto qui e non con registra_movimento, che lo prenderebbe per un
            # nuovo arrivo e farebbe finire lo sconto "fino a esaurimento".
            cursor.execute("INSERT INTO movimenti_magazzino (codice, quantita, id_deposito_destinazione, tipo, "
                           "riferimento_bolla) VALUES (?, ?, ?, ?, ?)",
                           (riga.codice, mancano, NEGOZIO, CARICO, NOTA_CARICO_IMPLICITO))
        else:
            registra_rettifica(cursor, riga.codice, NEGOZIO, mancano, "Allineamento forzato per vendita sottoscorta")
        cursor.execute("INSERT INTO movimenti_magazzino (codice, quantita, id_deposito_origine, tipo, id_transazione, "
                       "prezzo_unitario, sconto_percentuale, sconto_importo) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (riga.codice, riga.quantita, NEGOZIO, SCARICO, id_transazione, riga.prezzo,
                        riga.sconto and riga.sconto.percentuale, riga.sconto and riga.sconto.importo))
        id_movimenti.append(cursor.lastrowid)
    nomi = [riga.articolo.descrizione if riga.quantita == 1 else f"{riga.quantita} {riga.articolo.descrizione}"
            for riga in righe]
    return EsitoVendita(id_transazione, totale, carrello.pezzi, id_movimenti, nomi)
