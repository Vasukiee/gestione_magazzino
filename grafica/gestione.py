"""Finestre di gestione: modifica di un articolo e aggiornamento del programma."""
from inventario import BOX, NEGOZIO, OperazioneNonValida, ValoreNonValido, euro, parse_prezzo, parse_quantita, prezzo_per_campo
from operazioni import leggi_articolo, modifica_articolo
from ordini_online import fermi_nel_pacco

from .componenti import MARGINE, Campo, Colonna, Finestra, Lista, Riga, etichetta
from .finestre import _Modulo
from .stile import ALLARME, GRIGIO, INCHIOSTRO, NEUTRO, accorcia, px


PEZZI = ('giac_negozio', 'giac_box')


def _pezzi(testo, campo):
    try:
        return parse_quantita(testo, campo, massimo=9999)
    except ValoreNonValido:
        raise ValoreNonValido(campo, testo, f"{campo}: scrivi un numero da 0 a 9999.")


class ModificaArticolo(_Modulo):
    """al_termine(messaggio) parte solo se si è salvato."""

    # chiave, titolo, riga, colonna, colonne occupate, lettura (i testi si prendono come sono)
    CAMPI = (('descrizione', "Descrizione", 0, 0, 3, None), ('colore', "Colore", 0, 4, 1, None),
             ('taglia', "Taglia", 0, 6, 1, None), ('prezzo_acquisto', "Costo", 1, 0, 1, parse_prezzo),
             ('prezzo_vendita', "Prezzo", 1, 2, 1, parse_prezzo), ('giac_negozio', "Pezzi in Negozio", 1, 4, 1, _pezzi),
             ('giac_box', "Pezzi nel Box", 1, 6, 1, _pezzi))

    def __init__(self, app, articolo, al_termine):
        super().__init__(app, "Modifica articolo",
                         f"Codice {articolo.codice}" + ("" if articolo.attivo else ", articolo archiviato"), NEUTRO)
        self._articolo, self._al_termine = articolo, al_termine
        meta = (self.spazio - px(16)) // 2
        self._errore.configure(wraplength=meta)
        for i in range(4):
            self.corpo.columnconfigure(2 * i, weight=1, minsize=(meta - px(16)) // 2)
            self.corpo.columnconfigure(2 * i + 1, minsize=px(16) if i < 3 else 0)
        for riga in (2, 5):                     # il posto per gli errori c'è sempre: i pulsanti non saltano
            self.corpo.rowconfigure(riga, minsize=px(28))
        self._campi, self._iniziali = {}, {}
        for i, (chiave, titolo, riga, colonna, colonne, lettura) in enumerate(self.CAMPI):
            valore = getattr(articolo, chiave)
            self._iniziali[chiave] = prezzo_per_campo(valore) if lettura is parse_prezzo else str(valore)
            etichetta(self.corpo, titolo, 14).grid(row=3 * riga, column=colonna, sticky='w', pady=(0, px(4)))
            campo = self._campi[chiave] = Campo(self.corpo, 100, corpo=20, su_invio=lambda i=i: self._avanti(i),
                                                su_modifica=self.togli_errore)
            campo.imposta(self._iniziali[chiave])
            campo.grid(row=3 * riga + 1, column=colonna, columnspan=colonne, sticky='ew')
        self._nota_pezzi = etichetta(self.corpo, '', 15, colore=GRIGIO, wraplength=meta)
        self._nota_pezzi.configure(text="Se cambi i pezzi, viene registrata una correzione." + self._promessi())
        self._nota_pezzi.grid(row=6, column=4, columnspan=3, sticky='nw')
        if app.in_vendita_online(articolo.codice):
            etichetta(self.corpo, "Sul sito il prezzo non cambia: va modificato su Shopify.", 15, colore=GRIGIO,
                      wraplength=meta).grid(row=6, column=0, columnspan=3, sticky='nw')
        self.pulsanti([("Salva modifiche", 'primario', self._salva), ("Chiudi senza salvare", 'secondario', self.chiudi)])
        self._campi['descrizione'].fuoco()

    def _promessi(self):
        """Chi conta i pezzi sullo scaffale trova anche quelli già venduti online e non ancora presi."""
        testo, codice = '', self._articolo.codice
        ordini = [voce for deposito in (NEGOZIO, BOX) for voce in self.app.impegni(codice, deposito)]
        if ordini:
            numeri, pezzi = ', '.join(dict.fromkeys(numero for numero, _ in ordini)), sum(n for _, n in ordini)
            testo += (f"\n1 è dell'ordine online {numeri}: non contarlo." if pezzi == 1 else
                      f"\n{pezzi} sono di ordini online ({numeri}): non contarli.")
        # Quelli nel pacco di un ordine fermo invece sono ancora in giacenza.
        for numero, deposito, pezzi in self.app.leggi(fermi_nel_pacco, codice) if self.app.negozio else ():
            testo += (f"\n{'1 è' if pezzi == 1 else f'{pezzi} sono'} nel pacco dell'ordine {numero}: "
                      f"{'contalo' if pezzi == 1 else 'contali'} {'nel Box' if deposito == BOX else 'in Negozio'}.")
        return testo

    def _avanti(self, i):
        """Invio gira solo tra i campi: con un codice letto per sbaglio non si salva niente."""
        campi = list(self._campi.values())
        if self.codice_fuori_posto(campi[i], self._iniziali[self.CAMPI[i][0]], **self._posto(*self.CAMPI[i][2:4])):
            return
        campi[(i + 1) % len(campi)].fuoco()

    @staticmethod
    def _posto(riga, colonna):
        """Dove scrivere l'errore: sotto il suo campo. Per l'ultima colonna allineato a destra."""
        ultima = colonna == 6
        return dict(row=3 * riga + 2, column=0 if ultima else colonna, columnspan=7 if ultima else 7 - colonna,
                    sticky='ne' if ultima else 'nw')

    def _valore(self, chiave, titolo, lettura):
        testo = self._campi[chiave].valore
        if lettura is None:
            return testo
        if testo != self._iniziali[chiave]:
            return lettura(testo, titolo)
        # Quello che non è stato toccato resta com'è: una giacenza negativa non impedisce di
        # salvare il resto, un costo con più decimali non viene arrotondato.
        return None if lettura is _pezzi else getattr(self._articolo, chiave)

    def _salva(self):
        self.togli_errore()
        valori = {}
        for chiave, titolo, riga, colonna, _, lettura in self.CAMPI:
            try:
                valori[chiave] = self._valore(chiave, titolo, lettura)
                if chiave == 'descrizione' and not valori[chiave].strip():
                    raise ValoreNonValido(titolo, '', "Scrivi la descrizione.")
            except ValoreNonValido as err:
                self.segnala(str(err), self._campi[chiave], **self._posto(riga, colonna))
                return
        codice, mostrato = self._articolo.codice, self._articolo

        def modifica(cursor):
            # Un ordine online può arrivare a finestra aperta: correggere sul numero vecchio ricreerebbe merce venduta.
            adesso = leggi_articolo(cursor, codice)
            if any(valori[giac] is not None and getattr(adesso, giac) != getattr(mostrato, giac) for giac in PEZZI):
                raise OperazioneNonValida("Nel frattempo è arrivato un ordine online e i pezzi sono cambiati: ricontrollali.")
            modifica_articolo(cursor, codice, **valori)
        if not self.scrivi(modifica, row=7, column=0, columnspan=7)[0]:
            self._rileggi_pezzi()
            return
        self.chiudi()
        messaggio = "Modifiche salvate"
        ripartiti = self.app.riprova_ordini()
        if ripartiti:
            messaggio += (f". Riparte l'ordine online {ripartiti[0]}" if len(ripartiti) == 1 else
                          f". Ripartono gli ordini online {', '.join(ripartiti)}")
        if self.app.dati_cambiati([codice]):
            messaggio += f". Nel carrello ora costa {euro(self.app.carrello.riga(codice).prezzo)}"
        self._al_termine(messaggio)


    def _rileggi_pezzi(self):
        """Mostra le giacenze di adesso, se sono cambiate da quando si è aperta la finestra."""
        prima, self._articolo = self._articolo, self.app.leggi(leggi_articolo, self._articolo.codice)
        for giac in PEZZI:
            if getattr(prima, giac) != getattr(self._articolo, giac):
                self._iniziali[giac] = str(getattr(self._articolo, giac))
                self._campi[giac].imposta(self._iniziali[giac])
        self._nota_pezzi.configure(text="Se cambi i pezzi, viene registrata una correzione." + self._promessi())


class FinestraAggiornamento(Finestra):
    def __init__(self, app, esito):
        novita = [self._novita(riga) for riga in esito.commits]
        super().__init__(app, "Aggiornamento disponibile",
                         f"{len(novita)} novità rispetto alla versione installata" if novita else "Nuova versione pronta", NEUTRO)
        self._al_lavoro = False
        self.corpo.pack_configure(padx=0, pady=(px(10), px(18)))
        if novita:
            # Oltre sei si scorre. Un pixel in più per il filetto dell'ultima.
            lista = Lista(self.corpo, [Colonna('data', '', MARGINE, colore=GRIGIO), Colonna('testo', '', 96, dimensione=16)],
                          testata=0, altezza=40 * min(len(novita), 6) + 1)
            lista.mostra([Riga(i, {'data': data, 'testo': testo}) for i, (data, testo) in enumerate(novita)])
            lista.pack(fill='x')
        self._testo = etichetta(self.corpo, "Prima di aggiornare viene salvato un backup dei dati.\n"
                                            "Poi il programma si chiude e si riapre da solo.", 15, wraplength=self.spazio)
        self._testo.pack(anchor='w', padx=px(MARGINE), pady=(px(14), 0))
        self._nota = etichetta(self.corpo, '', 15, True, wraplength=self.spazio)
        self._aggiorna, self._dopo = self.pulsanti([("Aggiorna e riavvia", 'primario', self._parti),
                                                    ("Più tardi", 'secondario', self.chiudi)])
        if esito.modifiche_locali:
            file = ', '.join(riga.split(None, 1)[-1] for riga in esito.modifiche_locali[:5])
            self._annota("Su questo computer ci sono file del programma modificati, che l'aggiornamento sovrascriverebbe: "
                         f"{file}. Avvisa chi segue il programma.", ALLARME)
        elif not app.carrello.vuoto:
            self._annota("Il carrello non è vuoto e il riavvio lo perderebbe: prima concludi la vendita o svuotalo.", INCHIOSTRO)
        self._aggiorna.configura(attivo=esito.aggiornabile and app.carrello.vuoto)
        self._dopo.focus_set()

    @staticmethod
    def _novita(riga):
        """'a1b2c3d  2026-12-21  Testo' -> ('21/12', 'Testo')"""
        parti = riga.split(None, 2)
        data = parti[1].split('-') if len(parti) == 3 else ()
        return (f"{data[2]}/{data[1]}", parti[2]) if len(data) == 3 else ('', riga.strip())

    def _annota(self, testo, colore):
        self._nota.configure(text=accorcia(' '.join(testo.split()), 15, self.spazio * 3.5, True), fg=colore)
        self._nota.pack(anchor='w', padx=px(MARGINE), pady=(px(12), 0))

    def _parti(self):
        self._al_lavoro = True
        self._nota.pack_forget()
        self._testo.configure(text="Sto salvando i dati e scaricando la nuova versione. Può volerci un minuto:\n"
                                   "non chiudere il programma, si riapre da solo.")
        self._aggiorna.configura(testo="Aggiornamento in corso", attivo=False)
        self._dopo.configura(attivo=False)
        # L'aggiornamento tiene ferma la finestra: prima si lascia il tempo di disegnarla.
        self.after(150, self._applica)

    def _applica(self):
        errore = self._app.applica_aggiornamento()
        # Si arriva qui solo se non è riuscito, altrimenti il programma è già ripartito.
        self._testo.configure(text="L'aggiornamento non è riuscito. Puoi continuare a usare il programma e riprovare più tardi.")
        self._annota(errore, ALLARME)
        # I clic fatti nell'attesa arrivano adesso: i pulsanti si riaccendono dopo averli scartati.
        self.after(300, self._riaccendi)

    def _riaccendi(self):
        self._al_lavoro = False
        self._aggiorna.configura(testo="Riprova", attivo=True)
        self._dopo.configura(attivo=True)
        self._dopo.focus_set()

    def chiudi(self):
        if not self._al_lavoro:
            super().chiudi()
