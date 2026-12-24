"""Uno Shopify finto, in memoria, per provare la sincronizzazione senza credenziali.

Riproduce ciò che conta per le quantità: scala i pezzi appena arriva un ordine,
anche se non ancora pagato, e rifiuta una scrittura se la quantità non è più
quella dichiarata. Non si usa in negozio.
"""
import datetime
from dataclasses import replace

from negozio_online import OrdineOnline, RigaOrdine
from sincronizzazione import Variante


class Esaurito(Exception):
    """Il sito non lascia ordinare più pezzi di quanti ne mostra."""


class ShopifySimulato:
    def __init__(self, *varianti, inizio=datetime.datetime(2026, 12, 23, 8)):
        """varianti: coppie (sku, pezzi). Lo stesso sku può comparire due volte, come può succedere sul sito."""
        self._varianti = [[sku, pezzi] for sku, pezzi in varianti]
        self._ordini = {}                       # id -> (ordine, ultima modifica)
        self._orologio = inizio                 # in UTC
        # Chiamate con il nome dell'operazione: servono a far succedere qualcosa a metà ciclo o a far cadere la rete.
        self.prima_di = lambda operazione: None
        self.dopo_di = lambda operazione: None

    # ------------------------------------------------------------ quello che fanno i clienti
    def pezzi(self, sku):
        return self._variante(sku)[1]

    def vai_alle(self, ora):
        self._orologio = ora

    def ordina(self, *righe, pagato=True, nomi=()):
        """righe: (sku, quantità, importo pagato). nomi: come si chiamano sul sito. Restituisce l'id dell'ordine."""
        chiesti = {}
        for sku, quantita, _ in righe:
            chiesti[sku] = chiesti.get(sku, 0) + quantita
        if any(quantita > self.pezzi(sku) for sku, quantita in chiesti.items()):
            raise Esaurito()
        for sku, quantita in chiesti.items():
            self._variante(sku)[1] -= quantita
        numero = 1001 + len(self._ordini)
        id_ = f"gid://shopify/Order/{numero}"
        ora = self._avanza()
        self._ordini[id_] = (OrdineOnline(id_, f"#{numero}", ora, tuple(
            RigaOrdine(f"{id_}/{n}", sku, nomi[n] if n < len(nomi) and nomi[n] else f"Articolo {sku}", quantita, importo)
            for n, (sku, quantita, importo) in enumerate(righe)), pagato), ora)
        return id_

    def paga(self, id_ordine):
        self._modifica(id_ordine, pagato=True)

    def spedisci(self, id_ordine):
        """Spedito, o ritirato in negozio: per Shopify è la stessa cosa."""
        self._modifica(id_ordine, evaso=True)

    def annulla(self, id_ordine, rimetti=True):
        """rimetti: i pezzi tornano in vendita sul sito, come propone Shopify."""
        for riga in self._ordini[id_ordine][0].righe:
            self._rimetti(riga.sku, riga.quantita if rimetti else 0)
        self._modifica(id_ordine, righe=(), annullato=True)

    def togli_un_pezzo(self, id_ordine, rimetti=True):
        """Riduce l'ordine di un pezzo della prima riga. False se è l'ultimo: allora si annulla."""
        prima, *altre = self._ordini[id_ordine][0].righe
        if prima.quantita == 1 and not altre:
            return False
        resta = [replace(prima, quantita=prima.quantita - 1,
                         importo=round(prima.importo / prima.quantita * (prima.quantita - 1), 2))] if prima.quantita > 1 else []
        self._rimetti(prima.sku, int(rimetti))
        self._modifica(id_ordine, righe=tuple(resta + altre))
        return True

    def _rimetti(self, sku, pezzi):
        self._variante(sku)[1] += pezzi

    def _modifica(self, id_ordine, **cambi):
        self._ordini[id_ordine] = (replace(self._ordini[id_ordine][0], **cambi), self._avanza())

    # ------------------------------------------------------------ quello che usa il gestionale
    def adesso(self):
        return self._rispondi('adesso', self._avanza)

    def varianti(self):
        return self._rispondi('varianti', lambda: [Variante(sku, pezzi) for sku, pezzi in self._varianti])

    def ordini(self, dal):
        return self._rispondi('ordini', lambda: self._ordini_dal(dal))

    def invia(self, variazioni):
        return self._rispondi('invia', lambda: self._scrivi(variazioni))

    # ------------------------------------------------------------ interno
    def _rispondi(self, operazione, azione):
        self.prima_di(operazione)
        risposta = azione()
        self.dopo_di(operazione)
        return risposta

    def _ordini_dal(self, dal):
        trovati = [(ordine, modifica) for ordine, modifica in self._ordini.values() if modifica >= dal]
        return [ordine for ordine, _ in trovati], max([dal] + [modifica for _, modifica in trovati])

    def _scrivi(self, variazioni):
        if any(self.pezzi(v.codice) != v.da for v in variazioni):
            return False
        for variazione in variazioni:
            self._variante(variazione.codice)[1] = variazione.a
        return True

    def _variante(self, sku):
        return next(variante for variante in self._varianti if variante[0] == sku)

    def _avanza(self):
        self._orologio += datetime.timedelta(seconds=1)
        return self._orologio.strftime('%Y-%m-%dT%H:%M:%SZ')
