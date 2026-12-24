"""Finestre aperte dai lavori: nuovo articolo, sconti e conferma di un annullo.

Invio non salva e non conferma mai: è il tasto mandato dal lettore di codici.
"""
import logging
import sqlite3
import tkinter as tk

from inventario import (CARICO, NEGOZIO, RESO_CLIENTE, RESO_FORNITORE, SCARICO, TRASFERIMENTO, OperazioneNonValida,
                        ValoreNonValido, codice_in_fondo, euro, parse_prezzo, prezzo_per_campo)
from negozio_online import METODO_ONLINE
from operazioni import crea_articolo
from sconti import (Sconto, data_odierna, imposta_sconto, parse_scadenza, parse_sconto,
                    scadenza_proposta, sconto_in_corso, togli_sconto, varianti)

from .componenti import Campo, Casella, Finestra, Opzione, Pulsante, Scelta, conferma, etichetta
from .pagina import guasto
from .stile import ALLARME, GRIGIO, INCHIOSTRO, font, px

logger = logging.getLogger('gestionale')

# tipo -> (nome negli elenchi, domanda prima di annullare)
OPERAZIONI = {
    CARICO: ("Carico", "Annullare questo carico?"),
    SCARICO: ("Vendita", "Annullare questa riga della vendita?"),
    RESO_CLIENTE: ("Reso cliente", "Annullare questo reso da cliente?"),
    RESO_FORNITORE: ("Reso fornitore", "Annullare questo reso a fornitore?"),
    TRASFERIMENTO: ("Spostamento", "Annullare questo spostamento?"),
}


def pagata(metodo):
    return {'Contanti': "pagata in contanti", METODO_ONLINE: "pagata online"}.get(metodo, f"pagata con {metodo}")


def conferma_annullo(app, anteprima, su_si):
    nome, domanda = OPERAZIONI[anteprima.tipo]
    sotto = f"{nome} delle {anteprima.ora}"
    righe = [("Articolo", anteprima.nome), ("Quantità", str(anteprima.quantita))]
    if anteprima.totale_dopo is not None:
        if anteprima.metodo:
            sotto += ", " + pagata(anteprima.metodo)
        nota = f"prima {euro(anteprima.totale_prima)}"
        if anteprima.sconto_totale:
            nota += f", compreso lo sconto di {euro(anteprima.sconto_totale)}"
        if anteprima.stimato:
            nota += ", stimato con il prezzo di oggi"
        righe.append(("Totale della vendita", euro(anteprima.totale_dopo), nota))
    dove = "Giacenza in Negozio" if anteprima.deposito == NEGOZIO else "Giacenza nel Box"
    righe.append((dove, str(anteprima.giac_dopo), f"prima {anteprima.giac_prima}"))
    avviso = "La giacenza scende sotto zero." if anteprima.giac_dopo < 0 else None
    testo_si = "Annulla la riga" if anteprima.tipo == SCARICO else "Annulla l'operazione"
    return conferma(app, domanda, sotto, righe, "Non annullare", testo_si, su_si, app.pagina.colori, avviso)


class _Modulo(Finestra):
    """Finestra da compilare. Mostra da sé i propri errori: la riga di esito può essere coperta."""

    def __init__(self, app, titolo, sotto, colori):
        super().__init__(app, titolo, sotto, colori)
        self.app = app
        self._segnalato = None
        self._errore = etichetta(self.corpo, '', 14, True, ALLARME, wraplength=self.spazio)

    def segnala(self, testo, campo=None, **posto):
        """Un errore alla volta; posto è la posizione nella griglia del corpo."""
        self.togli_errore()
        self._errore.configure(text=testo)
        self._errore.grid(**{'sticky': 'nw', 'pady': (px(5), 0), **posto})
        if campo:
            self._segnalato = campo
            campo.errore(True)
            campo.fuoco()

    def togli_errore(self):
        if self._segnalato:
            self._segnalato.errore(False)
            self._segnalato = None
        self._errore.grid_forget()

    def codice_fuori_posto(self, campo, prima='', **posto):
        """True se nel campo è finito un codice letto per sbaglio, dopo averlo detto. Se non c'è
        altro si rimette quello che c'era prima; attaccato a un testo non si sa dove comincia."""
        codice = codice_in_fondo(campo.valore)
        if codice == campo.valore.strip() != '':
            campo.imposta(prima)
            self.segnala(f"Codice letto nel posto sbagliato: {codice}", campo, **posto)
        elif codice:
            self.segnala("Qui è finito anche un codice letto per sbaglio: cancellalo.", campo, **posto)
        return bool(codice)

    def scrivi(self, azione, **posto):
        """Come Pagina.scrivi, ma l'errore resta nella finestra insieme ai valori già scritti."""
        try:
            return True, self.app.scrivi(azione)
        except OperazioneNonValida as err:
            self.segnala(str(err), **posto)
        except sqlite3.Error as err:
            logger.exception("Errore del database")
            self.segnala(f"Non è stato salvato niente. {guasto(err)}", **posto)
        return False, None


class NuovoArticolo(_Modulo):
    """azione(cursor) continua nella transazione che crea l'articolo; al_termine(risultato,
    stampa) riceve quello che restituisce. al_chiusura() parte comunque, prima di al_termine."""

    # nome, titolo, riga, colonna, colonne occupate
    CAMPI = (('descrizione', "Descrizione", 0, 0, 3), ('colore', "Colore", 0, 4, 1), ('taglia', "Taglia", 0, 6, 1),
             ('costo', "Costo", 1, 0, 1), ('prezzo', "Prezzo", 1, 2, 1))

    def __init__(self, app, codice, testo_salva, azione, al_termine, al_chiusura, per_vendita=False, con_etichetta=False):
        super().__init__(app, "Nuovo articolo", f"Il codice {codice} è nuovo: non è ancora in archivio.", app.pagina.colori)
        self._codice, self._azione, self._al_termine, self._al_chiusura = codice, azione, al_termine, al_chiusura
        self._per_vendita = per_vendita
        for i in range(4):
            self.corpo.columnconfigure(2 * i, minsize=(self.spazio - 3 * px(16)) // 4)
            self.corpo.columnconfigure(2 * i + 1, minsize=px(16) if i < 3 else 0)
        for riga in (2, 5):                     # il posto per gli errori c'è sempre: i pulsanti non saltano
            self.corpo.rowconfigure(riga, minsize=px(28))
        self._campi, self._posti = {}, {}
        for nome, titolo, riga, colonna, colonne in self.CAMPI:
            etichetta(self.corpo, titolo, 14).grid(row=3 * riga, column=colonna, sticky='w', pady=(0, px(4)))
            campo = Campo(self.corpo, 100, corpo=20, su_invio=lambda i=len(self._campi): self._avanti(i),
                          su_modifica=self.togli_errore)
            campo.grid(row=3 * riga + 1, column=colonna, columnspan=colonne, sticky='ew')
            self._campi[nome] = campo
            self._posti[nome] = dict(row=3 * riga + 2, column=colonna, columnspan=7 - colonna)
        self._stampa = tk.BooleanVar(self, False)
        if con_etichetta:
            Casella(self.corpo, "Stampa l'etichetta", self._stampa).grid(row=4, column=4, columnspan=3, sticky='w')
        self._salva_ora, _ = self.pulsanti([(testo_salva, 'primario', self._salva),
                                            ("Chiudi senza salvare", 'secondario', self.chiudi)])
        self._campi['descrizione'].fuoco()

    def _avanti(self, i):
        nome = list(self._campi)[i]
        if self.codice_fuori_posto(self._campi[nome], **self._posti[nome]):
            return
        seguenti = list(self._campi.values())[i + 1:]
        if seguenti:
            seguenti[0].fuoco()
        else:
            self._salva_ora.focus_set()

    def _salva(self):
        self.togli_errore()
        valori = {nome: campo.valore.strip() for nome, campo in self._campi.items()}

        def rifiuta(nome, testo):
            self.segnala(testo, self._campi[nome], **self._posti[nome])
        if not valori['descrizione']:
            return rifiuta('descrizione', "Scrivi la descrizione.")
        for nome, titolo in (('costo', "Costo"), ('prezzo', "Prezzo")):
            try:
                valori[nome] = parse_prezzo(valori[nome], titolo)
            except ValoreNonValido as err:
                return rifiuta(nome, str(err))
        if self._per_vendita and not valori['prezzo']:
            return rifiuta('prezzo', "Per venderlo serve il prezzo. Scrivilo così: 59,90")

        def azione(cursor):
            crea_articolo(cursor, self._codice, valori['descrizione'], valori['colore'], valori['taglia'],
                          valori['costo'], valori['prezzo'])
            return self._azione(cursor)
        riuscito, risultato = self.scrivi(azione, row=5, column=0, columnspan=7)
        if riuscito:
            stampa = self._stampa.get()
            self.chiudi()
            self._al_termine(risultato, stampa)

    def chiudi(self):
        super().chiudi()
        self._al_chiusura()


class _ModuloSconto(_Modulo):
    """Quanto togliere, in percentuale o in euro, con il prezzo prima e dopo."""

    def _costruisci_quanto(self, percentuali, euro_rapidi, titolo_prezzo, prezzo, sconto, in_euro=False):
        self._rapidi, self._prezzo = (percentuali, euro_rapidi), prezzo
        riga = tk.Frame(self.corpo, bg=self.corpo['bg'])
        riga.grid(row=0, column=0, sticky='w')
        etichetta(riga, "Sconto", 14).grid(row=0, column=0, sticky='w', pady=(0, px(4)))
        etichetta(riga, titolo_prezzo, 14).grid(row=0, column=1, sticky='w', padx=(px(46), 0), pady=(0, px(4)))
        quanto = tk.Frame(riga, bg=riga['bg'])
        quanto.grid(row=1, column=0, sticky='w')
        # Posto fisso anche quando le scelte rapide sono una di meno.
        riga.columnconfigure(0, minsize=px(540))
        self._tipo = Scelta(quanto, ('%', '€'), self._cambia_tipo, int(in_euro), larghezza=112, corpo=17)
        self._tipo.pack(side='left', padx=(0, px(12)))
        self._valore = Campo(quanto, 104, corpo=22, su_invio=self._leggi_sconto, su_modifica=self._valore_cambiato)
        self._valore.pack(side='left', padx=(0, px(4)))
        self._pulsanti_rapidi = [Pulsante(quanto, '', lambda i=i: self._scegli_rapido(i), larghezza=52, altezza=56, corpo=15)
                                 for i in range(5)]
        prezzi = tk.Frame(riga, bg=riga['bg'])
        prezzi.grid(row=1, column=1, sticky='w', padx=(px(46), 0))
        self._pieno = etichetta(prezzi, '', colore=GRIGIO)
        self._pieno.configure(font=font(17, barrato=True))
        self._scontato = etichetta(prezzi, '', 30, True)
        self._pieno.pack(side='left')
        self._scontato.pack(side='left')
        self.corpo.rowconfigure(1, minsize=px(22))
        if sconto:
            self._valore.imposta(prezzo_per_campo(sconto.importo) if in_euro else str(sconto.percentuale))
        self._mostra_rapidi()
        self._valore_cambiato()
        self._valore.fuoco()

    def _in_euro(self):
        return self._tipo.indice == 1

    def _cambia_tipo(self):
        self._valore.imposta('')
        self._mostra_rapidi()
        self._valore_cambiato()
        self._valore.fuoco()

    def _mostra_rapidi(self):
        rapidi = self._rapidi[self._tipo.indice]
        for i, pulsante in enumerate(self._pulsanti_rapidi):
            pulsante.pack_forget()
            if i < len(rapidi):
                pulsante.configura(testo=str(rapidi[i]))
                pulsante.pack(side='left', padx=(px(8), 0))

    def _scegli_rapido(self, i):
        self._valore.imposta(str(self._rapidi[self._tipo.indice][i]))
        self._valore_cambiato()
        self._valore.fuoco()

    def _valore_cambiato(self):
        self.togli_errore()
        try:
            sconto = parse_sconto(self._valore.valore, self._in_euro())
        except ValoreNonValido:
            sconto = None
        for numero, pulsante in zip(self._rapidi[self._tipo.indice], self._pulsanti_rapidi):
            scelto = sconto is not None and numero == (sconto.importo if self._in_euro() else sconto.percentuale)
            pulsante.configura(pieno=INCHIOSTRO if scelto else None)
        dopo = sconto.applica(self._prezzo) if sconto else 0
        self._pieno.configure(text=euro(self._prezzo) if dopo > 0 else '')
        self._scontato.configure(text=euro(dopo if dopo > 0 else self._prezzo))
        self._scontato.pack_configure(padx=(px(14) if dopo > 0 else 0, 0))

    def _leggi_sconto(self):
        """Lo sconto scritto, oppure None dopo aver segnalato che cosa non va."""
        try:
            sconto = parse_sconto(self._valore.valore, self._in_euro())
            if self._prezzo and sconto.applica(self._prezzo) <= 0:
                raise ValoreNonValido("Sconto", self._valore.valore,
                                      f"Lo sconto deve lasciare qualcosa da pagare: meno di {euro(self._prezzo)}.")
        except ValoreNonValido as err:
            self.segnala(str(err), self._valore, row=1, column=0)
            return None
        return sconto

    def _pulsanti_sconto(self, presente):
        voci = [("Applica sconto", 'primario', self._applica), ("Chiudi senza cambiare", 'secondario', self.chiudi)]
        if presente:
            voci.insert(1, ("Togli lo sconto", 'secondario', self._togli))
        self.pulsanti(voci)


class FinestraSconto(_ModuloSconto):
    """Sconto su un articolo o su tutte le sue varianti. al_termine(messaggio) parte a modifica salvata.
    in_vendita: aperta dalla riga del carrello, può valere anche solo per la vendita in corso."""

    ESAURIMENTO, DATA, VENDITA = 'esaurimento', 'data', 'vendita'
    _usati = None           # sconto, durata e data scelti per ultimi in questa sessione

    def __init__(self, app, articolo, al_termine, in_vendita=False):
        dettaglio = f"{articolo.variante}. " if articolo.variante else ''
        super().__init__(app, f"Sconto su {articolo.descrizione}",
                         dettaglio + "Il prezzo pieno resta in archivio e torna a fine sconto."
                         + (" Sul sito il prezzo non cambia: va modificato su Shopify."
                            if app.in_vendita_online(articolo.codice) else ''), app.pagina.colori)
        self._articolo, self._al_termine = articolo, al_termine
        self._riga = app.carrello.riga(articolo.codice) if in_vendita else None
        self._varianti = app.leggi(varianti, articolo.codice)
        proposta = app.leggi(scadenza_proposta)
        sconto, durata, data = FinestraSconto._usati or (None, self.DATA if proposta else self.ESAURIMENTO, None)
        presente = self._riga.sconto if self._riga else articolo.sconto()
        if self._solo_riga():
            sconto, durata = presente, self.VENDITA
        elif presente:
            data = articolo.sconto_fino_al
            sconto, durata = presente, self.DATA if data else self.ESAURIMENTO
        if durata == self.VENDITA and not self._riga:
            durata = self.ESAURIMENTO
        data = data if data and data >= data_odierna() else proposta

        self._costruisci_quanto((10, 20, 30, 40, 50), (1, 2, 3, 5, 10), "Prezzo", articolo.prezzo_vendita,
                                sconto, bool(sconto and sconto.importo))
        self._durata, self._tutti = tk.StringVar(self, durata), tk.BooleanVar(self, False)
        self._costruisci_durata(f"{data:%d/%m/%Y}" if data else '')
        # Si può togliere anche uno sconto che non si applica perché azzererebbe il prezzo.
        self._pulsanti_sconto(presente or sconto_in_corso(articolo.sconto_archiviato, articolo.sconto_fino_al))

    def _solo_riga(self):
        return bool(self._riga and self._riga.sconto_vendita)

    def _costruisci_durata(self, data):
        scelte = tk.Frame(self.corpo, bg=self.corpo['bg'])
        scelte.grid(row=2, column=0, sticky='w')
        scelte.columnconfigure(1, minsize=px(462 - 116))
        for riga in (1, 2, 3) if self._riga else (1, 2):
            scelte.rowconfigure(riga, minsize=px(46))
        etichetta(scelte, "Vale", 14).grid(row=0, column=0, sticky='w')
        Opzione(scelte, "Fino a esaurimento scorte", self._durata, self.ESAURIMENTO, self._durata_cambiata).grid(
            row=1, column=0, columnspan=2, sticky='w')
        Opzione(scelte, "Fino al", self._durata, self.DATA, self._durata_cambiata).grid(row=2, column=0, sticky='w')
        self._data = Campo(scelte, 150, corpo=18, su_invio=self._leggi_data, su_modifica=self._data_toccata)
        self._data.imposta(data)
        self._data.grid(row=2, column=1, sticky='w')
        for parte in (self._data, self._data.entry):
            parte.bind('<ButtonPress-1>', lambda e: self._data_toccata(), add='+')
        if self._riga:
            Opzione(scelte, "Solo questa vendita", self._durata, self.VENDITA, self._durata_cambiata).grid(
                row=3, column=0, columnspan=2, sticky='w')
        etichetta(scelte, "Per", 14).grid(row=0, column=2, sticky='w')
        solo = f"Solo {self._articolo.variante}" if self._articolo.variante else "Solo questo articolo"
        Opzione(scelte, solo, self._tutti, False).grid(row=1, column=2, sticky='w')
        self._per_tutti = Opzione(scelte, f"Tutti i colori e le taglie ({len(self._varianti)})", self._tutti, True)
        if len(self._varianti) > 1:
            self._per_tutti.grid(row=2, column=2, sticky='w')
        self._per_tutti.attivo(self._durata.get() != self.VENDITA)

    def _durata_cambiata(self):
        self.togli_errore()
        solo_vendita = self._durata.get() == self.VENDITA
        if solo_vendita:
            self._tutti.set(False)
        self._per_tutti.attivo(not solo_vendita)
        (self._data if self._durata.get() == self.DATA else self._valore).fuoco()

    def _data_toccata(self):
        self.togli_errore()
        self._durata.set(self.DATA)
        self._per_tutti.attivo(True)

    def _leggi_data(self):
        try:
            return parse_scadenza(self._data.valore)
        except ValoreNonValido as err:
            self.segnala(str(err), self._data, row=3, column=0)
            return None

    def _codici(self):
        return self._varianti if self._tutti.get() else [self._articolo.codice]

    def _applica(self):
        self.togli_errore()
        durata, data, codici = self._durata.get(), None, self._codici()
        sconto = self._leggi_sconto()
        if sconto is None:
            return
        if durata == self.DATA:
            data = self._leggi_data()
            if data is None:
                return
        if durata == self.VENDITA:
            self.app.carrello.sconto_solo_vendita(self._articolo.codice, sconto)
        else:
            if not self.scrivi(lambda c: imposta_sconto(c, codici, sconto, data), row=3, column=0)[0]:
                return
            self._libera_righe(codici)
        FinestraSconto._usati = (sconto, durata, data)
        quando = {self.ESAURIMENTO: "fino a esaurimento scorte", self.VENDITA: "solo per questa vendita"}.get(
            durata) or f"fino al {data:%d/%m/%Y}"
        self._concludi(codici, f"Sconto {sconto.testo} {quando}")

    def _togli(self):
        self.togli_errore()
        codici = self._codici()
        solo_riga = self._solo_riga() and not self._tutti.get()
        if not solo_riga and not self.scrivi(lambda c: togli_sconto(c, codici), row=3, column=0)[0]:
            return
        self._libera_righe(codici)
        resta = self._riga.sconto if solo_riga else None
        self._concludi(codici, f"Torna lo sconto dell'articolo, {resta.testo}" if resta else "Sconto tolto")

    def _libera_righe(self, codici):
        # Lo sconto della sola vendita prevale: se restasse, la scelta appena fatta non si vedrebbe.
        for codice in codici:
            if self._riga and self.app.carrello.riga(codice):
                self.app.carrello.sconto_solo_vendita(codice, None)

    def _concludi(self, codici, messaggio):
        self.chiudi()
        if len(codici) > 1:
            messaggio += f", {len(codici)} articoli"
        if self.app.dati_cambiati(codici) and not self._riga:
            messaggio += ". Cambia anche il prezzo nel carrello"
        self._al_termine(messaggio)


class FinestraScontoTotale(_ModuloSconto):
    """Sconto di cortesia su tutta la vendita in corso. al_termine(messaggio) parte a modifica fatta."""

    def __init__(self, app, al_termine):
        super().__init__(app, "Sconto sul totale", "Vale solo per questa vendita e si somma agli sconti degli articoli.",
                         app.pagina.colori)
        self._al_termine = al_termine
        carrello = app.carrello
        presente = carrello.sconto_totale
        self._costruisci_quanto((5, 10, 15, 20), (1, 2, 3, 5, 10), "Da pagare", carrello.somma, presente,
                                presente is None or presente.importo is not None)
        etichetta(self.corpo, "Causale", 14).grid(row=2, column=0, sticky='w', pady=(0, px(4)))
        self._causale = Campo(self.corpo, 100, corpo=20, su_invio=self._causale_scritta, su_modifica=self.togli_errore)
        self._causale.imposta(carrello.causale)
        self._causale.grid(row=3, column=0, sticky='ew')
        self.corpo.columnconfigure(0, weight=1)
        self._pulsanti_sconto(presente)

    def _causale_scritta(self):
        if not self.codice_fuori_posto(self._causale, row=4, column=0):
            self._valore.fuoco()

    def _applica(self):
        sconto = self._leggi_sconto()
        if sconto:
            self._concludi(sconto, "Sconto sul totale applicato")

    def _togli(self):
        self._concludi(None, "Sconto sul totale tolto")

    def _concludi(self, sconto, messaggio):
        self.app.carrello.imposta_sconto_totale(sconto, self._causale.valore)
        self.chiudi()
        self._al_termine(messaggio)
