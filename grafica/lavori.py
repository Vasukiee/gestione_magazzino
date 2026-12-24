"""I quattro lavori: Vendita, Carico, Reso e Sposta.

Lavoro contiene quello che hanno in comune: lettura del codice, quantità, domanda
sulla scorta ed elenco delle ultime operazioni. Ogni lavoro dice solo che cosa
registra e che cosa racconta nella riga di esito.
"""
import time
import tkinter as tk

from carrello import registra_vendita
from inventario import (BOX, CARICO, NEGOZIO, RESO_CLIENTE, RESO_FORNITORE, SCARICO, TRASFERIMENTO,
                        OperazioneNonValida, ValoreNonValido, codice_in_fondo, euro)
from operazioni import (ScortaInsufficiente, anteprima_annullo, annulla_movimento, fornitori, leggi_articolo, quando,
                        registra_movimento, ultime_operazioni)
from negozio_online import leggi_ordine
from ordini_online import articolo_al_banco, ordine_del_movimento, vendi_al_banco

from .componenti import (MARGINE, TROPPO_PRESTO, Azione, Calma, Campo, Cella, Colonna, Lista, Menu, Pulsante, Riga, Scelta,
                         conferma, etichetta)
from .finestre import OPERAZIONI, FinestraSconto, FinestraScontoTotale, NuovoArticolo, conferma_annullo, pagata
from .pagina import DESTRA, Pagina
from .stile import ALLARME, ALLARME_VELO, BIANCO, GRIGIO, INCHIOSTRO, LAVORI, SCONTO, accorcia, font, larghezza, mescola, px

LAVORO_DI = {CARICO: 'Carico', SCARICO: 'Vendita', RESO_CLIENTE: 'Reso', RESO_FORNITORE: 'Reso', TRASFERIMENTO: 'Sposta'}
IN_DEPOSITO = {NEGOZIO: "In negozio", BOX: "Nel Box"}


def frasi(*parti):
    """Le parti non vuote come frasi di seguito, senza punto finale."""
    return '. '.join(filter(None, parti))


def pezzi(n):
    return "1 pezzo" if n == 1 else f"{n} pezzi"


def ne_risultano(n):
    return "ne risulta 1" if n == 1 else f"ne risultano {n}"


def ci_sono(n):
    """Condizione da rispettare per forzare una giacenza."""
    return "Solo se il pezzo c'è davvero." if n == 1 else f"Solo se i {n} pezzi ci sono davvero."


def con_sconto(sconto):
    """'lo sconto del 30%' oppure 'lo sconto di 5,00 €'"""
    return f"lo sconto {'di' if sconto.percentuale is None else 'del'} {sconto.testo}"


class Operazioni(Lista):
    """Ultime operazioni. La nota si misura dal bordo destro, ma a finestra stretta
    lascia comunque al nome dell'articolo lo spazio per farsi leggere."""

    def __init__(self, p, nota, altezza_riga, su_annulla):
        super().__init__(p, [Colonna('ora', "Ultime operazioni", 24, colore=GRIGIO), Colonna('tipo', '', 96),
                             Colonna('quantita', '', 270, 'e', peso='bold'), Colonna('nome', '', 296),
                             Colonna('nota', '', nota, colore=GRIGIO)],
                         [Azione('annulla', "Annulla", -24, 84, su_annulla)], altezza_riga=altezza_riga)

    def _x(self, posizione, w):
        x = super()._x(posizione, w)
        return max(x, px(500)) if posizione < 0 else x

    def elenca(self, operazioni, nuove, sfondo):
        self.mostra([Riga(op.id, {
            'ora': op.ora, 'tipo': Cella(OPERAZIONI[op.tipo][0], segno=LAVORI[LAVORO_DI[op.tipo]].pieno),
            'quantita': op.quantita, 'nome': op.nome, 'nota': "Annullata" if op.annullata else op.nota,
        }, {'annulla': None} if op.annullata else {}, sfondo if op.id in nuove else None, op.annullata) for op in operazioni])


class Lavoro(Pagina):
    chiede = ''                 # etichetta del campo codice
    niente = ''                 # che cosa non succede se si rinuncia
    nota_a = -646               # posizione della nota nelle ultime operazioni
    altezza_riga = 48
    accetta_nuovi = True        # un codice sconosciuto apre "Nuovo articolo"

    def __init__(self, app):
        super().__init__(app)
        self.lettura(self.chiede, self._letto)
        for tasto in ('<Return>', '<KP_Enter>'):
            self.quantita.entry.bind(tasto, self._quantita_scritta)
        self.domanda = None
        self._abilitata = True
        self._rinuncia = self._codice_perso = None
        self._nuove = ()        # movimenti da evidenziare fino alla prossima lettura
        self._esiti = 0         # quanti esiti mostrati: chi arriva in ritardo capisce se il suo è ancora lì
        self.operazioni = Operazioni(self.centro, self.nota_a, self.altezza_riga, self._annulla)
        self.operazioni.pack(side='top', fill='both', expand=True)

    # -- quello che cambia da un lavoro all'altro
    def invito(self):
        """(titolo, sotto) della riga di esito appena entrati."""
        return "Leggi un codice", ""

    def movimento(self, cursor, codice, quantita, forza=False):
        raise NotImplementedError

    def racconta(self, quantita):
        """(inizio del titolo, sotto) dopo una registrazione."""
        raise NotImplementedError

    def testo_salva(self, quantita):
        raise NotImplementedError

    # -- pagina
    def entra(self):
        self._nuove = ()
        self.codice.imposta('')
        self._abilita(True)
        self.esito(*self.invito())
        super().entra()

    def esci(self):
        self._chiudi_elenco()

    def stato(self):
        return dict(super().stato(), nuove=self._nuove)

    def riprendi(self, stato):
        super().riprendi(stato)
        self._nuove = stato['nuove']

    def aggiorna(self):
        self.operazioni.elenca(self.app.leggi(ultime_operazioni), self._nuove, self.colori.evidenza)

    def esito(self, *argomenti, **opzioni):
        self._esiti += 1
        super().esito(*argomenti, **opzioni)

    def _abilita(self, si, segnaposto=''):
        """Accende o spegne tutta la pagina. Riaccendendola la quantità torna a 1."""
        self._abilitata = si
        self.codice.attivo(si, segnaposto)
        self.quantita.attivo(si)
        self.operazioni.attivo(si)
        if si:
            self.quantita.azzera()

    def _chiudi_elenco(self):
        # Un menu a discesa rimasto aperto terrebbe per sé il mouse.
        presa = self.app.root.grab_current()
        if presa is not None and self.app.finestra is None:
            presa.chiudi()

    # -- lettura
    def _quantita_da_usare(self):
        """La quantità scritta, oppure None dopo averla segnalata. Il campo torna comunque a 1."""
        try:
            return self.quantita.leggi()
        except ValoreNonValido as err:
            self.errore(f"Quantità non valida: {err.valore or 'vuota'}",
                        "Scrivi un numero da 1 a 9999, poi rileggi il codice. Non è stato registrato niente.")
            return None
        finally:
            self.quantita.azzera()

    def _quantita_scritta(self, evento):
        # Controllata subito: spesso è un codice letto con il cursore nel campo sbagliato.
        if not self._abilitata:
            return None
        scritta = self.quantita.valore.strip()
        if self._quantita_da_usare() is not None:
            if len(scritta) > 2 and self.app.leggi(leggi_articolo, scritta):
                self.errore(f"Codice da rileggere: {scritta}", f"Era finito nel campo della quantità. {self.niente}")
            else:
                self.quantita.imposta(scritta)
        self.fuoco()
        return 'break'

    def _letto(self):
        codice = self.codice.valore.strip()
        self.codice.imposta('')
        if not codice:
            return
        self._chiudi_elenco()
        if self._nuove:
            self._nuove = ()
            self.aggiorna()
        quantita = self._quantita_da_usare()
        if quantita is not None:
            riuscito, articolo = self._rileggi(codice)
            if articolo:
                self.registra(articolo, quantita)
            elif riuscito and self.accetta_nuovi:
                self._nuovo_articolo(codice, quantita)
            elif riuscito:
                self.errore(f"Articolo non trovato: {codice}",
                            f"{self.niente} Se è un articolo nuovo, registralo prima da Carico.")
        if not self.app.bloccata:
            self.fuoco()

    def _rileggi(self, codice):
        return self.scrivi(lambda c: leggi_articolo(c, codice))

    def registra(self, articolo, quantita, forza=False):
        try:
            riuscito, esito = self.scrivi(lambda c: self.movimento(c, articolo.codice, quantita, forza))
        except ScortaInsufficiente as err:
            chiesti = "ne hai chiesto 1" if quantita == 1 else f"ne hai chiesti {quantita}"
            deposito = "del Negozio" if err.deposito == NEGOZIO else "del Box"
            self.chiedi(articolo, err, chiesti, ("Non registrare", self.niente),
                        (f"Registra {quantita} e correggi la giacenza",
                         f"{ci_sono(quantita)}\nLa giacenza {deposito} viene corretta subito da {err.disponibile} a {quantita}."),
                        lambda: self.registra(articolo, quantita, True),
                        lambda: self.esito(f"Non registrato: {articolo.nome}", self.niente), quantita)
        else:
            if riuscito:
                self._registrato(esito, quantita)

    def _registrato(self, esito, quantita, stampa=False):
        articolo, dopo = esito.articolo, esito.dopo
        self._nuove = (esito.id_movimento,)
        ripartiti = self.app.riprova_ordini()
        if ripartiti:
            articolo = self.app.leggi(leggi_articolo, articolo.codice)
            dopo = (articolo.giac_negozio, articolo.giac_box)
        cambiati = self.app.dati_cambiati([articolo.codice])
        inizio, sotto = self.racconta(quantita)
        sconto = articolo.sconto() if self.nome == 'Carico' else None
        testo = frasi(self._per_ordini(esito, ripartiti), sotto, not articolo.attivo and "Articolo archiviato",
                      esito.ripristinato and "Era archiviato, è tornato in elenco",
                      esito.sconto_terminato and f"È finito {con_sconto(esito.sconto_terminato)}: torna il prezzo pieno",
                      sconto and f"Resta {con_sconto(sconto)}",
                      cambiati and f"Nel carrello il prezzo ora è {euro(self.app.carrello.riga(articolo.codice).prezzo)}")
        giacenze = [(nome, dopo, prima if prima != dopo else None)
                    for nome, prima, dopo in zip(("Negozio", "Box"), esito.prima, dopo)]
        self.esito(f"{inizio} {quantita}: {articolo.nome}", testo, giacenze)
        if stampa:
            mostrato = self._esiti

            def stampata(riuscita, messaggio):
                if riuscita and self._esiti == mostrato:
                    self.esito(f"{inizio} {quantita}: {articolo.nome}", frasi("Etichetta stampata", testo), giacenze)
                elif not riuscita:
                    self._etichetta_mancata(articolo, messaggio)
            self.app.stampa_etichetta(articolo.codice, stampata)

    def _per_ordini(self, esito, ripartiti):
        """Chi ha in mano la merce appena arrivata deve sapere che una parte è già venduta."""
        arrivati = {deposito: dopo - prima for deposito, prima, dopo in zip((NEGOZIO, BOX), esito.prima, esito.dopo) if dopo > prima}
        attesi = [(numero, n) for deposito in arrivati for numero, n in self.app.impegni(esito.articolo.codice, deposito)
                  if numero in ripartiti]
        if not attesi:
            return ripartiti and f"Riparte l'ordine online {', '.join(ripartiti)}"
        # Gli altri pezzi dell'ordine erano già sullo scaffale: qui si parla di quelli in mano.
        quanti, numeri = min(sum(n for _, n in attesi), sum(arrivati.values())), ', '.join(dict.fromkeys(n for n, _ in attesi))
        return f"{quanti} {'è' if quanti == 1 else 'sono'} per l'ordine online {numeri}: da mettere da parte"

    def _etichetta_mancata(self, articolo, messaggio):
        if self.app.bloccata:           # non si copre una domanda: si aspetta la risposta
            self.after(500, lambda: self._etichetta_mancata(articolo, messaggio))
        else:
            self.app.pagina.errore(f"Etichetta non stampata: {articolo.nome}", f"Il carico è registrato. {messaggio}")

    # -- articolo nuovo
    def _nuovo_articolo(self, codice, quantita):
        def richiusa():
            # Se si è salvato, subito dopo arriva l'esito vero.
            self.esito(f"Non registrato: {codice}", self.niente)
            self._abilita(True)
            self.fuoco()
        self._abilita(False, codice)
        self.quantita.imposta(str(quantita))
        vendita = self.nome == 'Vendita'
        NuovoArticolo(self.app, codice, self.testo_salva(quantita), lambda c: self.movimento(c, codice, quantita),
                      lambda esito, stampa: self._registrato(esito, quantita, stampa), richiusa,
                      per_vendita=vendita, con_etichetta=self.nome == 'Carico')

    # -- domanda sulla scorta
    def chiedi(self, articolo, err, seguito, prudente, forzata, su_si, su_no, quantita=None):
        """Domanda dentro la pagina. prudente e forzata sono (pulsante, spiegazione);
        seguito completa il titolo dopo la giacenza che risulta."""
        altrove, altri = (BOX, articolo.giac_box) if err.deposito == NEGOZIO else (NEGOZIO, articolo.giac_negozio)
        ce_ne = "non ce ne sono" if altri <= 0 else "ce n'è 1" if altri == 1 else f"ce ne sono {altri}"
        self._domanda = (f"{IN_DEPOSITO[err.deposito]} {ne_risultano(err.disponibile)}, {seguito}",
                         f"{articolo.nome}. {IN_DEPOSITO[altrove]} {ce_ne}.")
        # In Vendita la precedenza è del cliente al banco: i pezzi promessi online sono già compresi.
        promessi = () if self.nome == 'Vendita' else self.app.impegni(articolo.codice, err.deposito)
        if promessi:
            # Il pezzo in mano può essere quello di un ordine online non ancora preparato.
            numeri = ', '.join(numero for numero, _ in promessi)
            uno, servono = sum(n for _, n in promessi) == 1, err.richiesti
            self._domanda = (f"Già venduto online: {'è dell' if uno else 'sono degli'}{chr(39) if uno else ' '}"
                             f"{'ordine' if uno else 'ordini'} {numeri}",
                             f"{articolo.nome}. {self._domanda[0]}. {IN_DEPOSITO[altrove]} {ce_ne}.")
            prudente = (prudente[0], f"{prudente[1]} Metti il pezzo da parte per l'ordine {promessi[0][0]} e leggilo in Online.")
            forzata = (forzata[0], f"Solo se ne hai {'un altro' if servono == 1 else servono}, oltre a "
                                   f"{'quello già venduto' if uno else 'quelli già venduti'} online.\n" + forzata[1].split('\n')[-1])
        self.occupata, self._codice_perso = True, False
        self._abilita(False, "In attesa della tua scelta")
        if quantita:
            self.quantita.imposta(str(quantita))
        self.errore(*self._domanda)

        self.domanda = tk.Frame(self.centro, bg=ALLARME_VELO)
        self.domanda.pack(side='top', fill='x', after=self.riga_esito)
        dentro = tk.Frame(self.domanda, bg=ALLARME_VELO)
        dentro.pack(anchor='w', padx=px(MARGINE), pady=(px(24), px(16)))
        dentro.columnconfigure(1, minsize=px(16))
        calma = Calma()

        def accetta():
            if calma.passata():
                self._rispondi(su_si)
        self._rinuncia = lambda: self._rispondi(su_no)
        voci = ((prudente, 'primario', self._rinuncia), (forzata, 'secondario', accetta))
        pulsanti, note = [], []
        for i, ((testo, nota), tipo, comando) in enumerate(voci):
            pulsanti.append(Pulsante(dentro, testo, comando, tipo, larghezza=100, altezza=72, corpo=19))
            pulsanti[i].grid(row=0, column=2 * i, sticky='ew')
            note.append(etichetta(dentro, nota, 15, colore=GRIGIO))
            note[i].grid(row=1, column=2 * i, sticky='nw', pady=(px(12), 0))

        def disponi(evento):
            largo = (min(px(914), evento.width - 2 * px(MARGINE)) - px(16)) // 2
            for i in (0, 1):
                dentro.columnconfigure(2 * i, minsize=largo)
                note[i].configure(wraplength=largo)
        self.domanda.bind('<Configure>', disponi)
        self.aggiorna()
        pulsanti[0].focus_set()

    def _rispondi(self, azione):
        self.occupata = False
        self.domanda.destroy()
        self.domanda = None
        self._abilita(True)
        self.aggiorna()
        self.fuoco()
        azione()

    def tasto_bloccato(self, evento):
        if evento.keysym == 'Escape':
            self._rinuncia()
        elif evento.keysym in ('Return', 'KP_Enter'):
            if self._codice_perso:
                self._codice_perso = False
                self.errore("Codice non letto: prima rispondi alla domanda", '. '.join(self._domanda))
        elif evento.char.strip():
            self._codice_perso = True

    # -- annullo
    def _annulla(self, id_movimento):
        self.fuoco()
        ordine = self.app.negozio and self.app.leggi(ordine_del_movimento, id_movimento)
        if ordine:
            spedito = self.app.leggi(leggi_ordine, ordine[0]).evaso
            conferma(self.app, f"Questa vendita è l'ordine online {ordine[1]}",
                     "È già spedito o ritirato: non si annulla. Se la merce è tornata, registrala da Reso." if spedito else
                     "Si annulla tutto insieme, dalla pagina Online.",
                     [("Ordine", ordine[1])], "Lascia com'è", "Vai all'ordine", lambda: self.app.vai_a_ordine(ordine[0]), self.colori)
            return
        riuscito, anteprima = self.scrivi(lambda c: anteprima_annullo(c, id_movimento))
        if riuscito:
            conferma_annullo(self.app, anteprima, lambda: self._annullata(id_movimento))
        else:
            self.aggiorna()

    def _annullata(self, id_movimento):
        riuscito, a = self.scrivi(lambda c: annulla_movimento(c, id_movimento))
        if riuscito:
            cambiati = self.app.dati_cambiati()
            totale = a.totale_dopo is not None and f"Il totale della vendita ora è {euro(a.totale_dopo)}"
            self.esito(f"Operazione annullata: {a.nome}", frasi(f"{OPERAZIONI[a.tipo][0]} di {pezzi(a.quantita)}", totale,
                             a.torna_sconto and f"Torna {con_sconto(a.torna_sconto)}",
                             cambiati and f"Nel carrello cambia il prezzo di {', '.join(cambiati)}",
                             self.app.carrello.sconto_decaduto() and "Sconto sul totale tolto"),
                       [("Negozio" if a.deposito == NEGOZIO else "Box", a.giac_dopo, a.giac_prima)])
        self.fuoco()


class Vendita(Lavoro):
    nome, sotto, chiede = 'Vendita', "esce dal Negozio", "Codice da vendere"
    niente = "Il carrello resta com'è."
    colori = LAVORI[nome]
    con_laterale = True
    nota_a, altezza_riga = -372, 40

    def __init__(self, app):
        super().__init__(app)
        # Per primo: le scritte piccole devono restare sopra il suo riquadro, più alto delle cifre.
        self._totale = etichetta(self.destra, '', 60, True)
        self._totale.place(x=px(DESTRA - MARGINE), y=px(68), anchor='e')
        self._pezzi = etichetta(self.destra, '', 14, colore=self.colori.testo)
        self._pezzi.place(x=0, y=px(22), anchor='w')
        self._cortesia = etichetta(self.destra, '', 14, True, self.colori.testo)
        self._cortesia.place(x=px(DESTRA - MARGINE), y=px(22), anchor='e')

        self.righe = Lista(self.centro, [
            Colonna('nome', "Carrello", 24, dimensione=18, peso='bold'),
            Colonna('quantita', "Quantità", -466, 'center', 18, 'bold'),
            Colonna('prezzo', "Prezzo", -318, 'e', 18, colore=GRIGIO),
            Colonna('importo', "Importo", -208, 'e', 18, 'bold'),
        ], [
            Azione('meno', '−', -487, 34, lambda codice: self._cambia(codice, -1), 34),
            Azione('piu', '+', -411, 34, lambda codice: self._cambia(codice, 1), 34),
            Azione('sconto', "Sconto", -108, 84, self._sconta, 36, True),
            Azione('togli', "Togli", -24, 76, self._togli, 36),
        ], altezza_riga=58, testata=36, selezionabile=True, colori=self.colori)
        self.righe.bind('<Delete>', self._canc)
        self.codice.entry.bind('<Delete>', self._canc)
        self._disposti = None
        self._tolta = -TROPPO_PRESTO        # quando è stata tolta l'ultima riga
        self.centro.bind('<Configure>', lambda e: self._disponi_elenchi())

        self._cassa = [Pulsante(self.laterale, metodo, lambda metodo=metodo: self._paga(metodo), 'lavoro', DESTRA - MARGINE,
                                88, 26, self.colori) for metodo in ('Contanti', 'POS')]
        self._cassa[0].pack(side='top', pady=(px(20), px(12)))
        self._cassa[1].pack(side='top', pady=(0, px(16)))
        self._sconto_totale = Pulsante(self.laterale, "Sconto sul totale", self._sconta_totale, 'discreto', DESTRA - MARGINE,
                                       colori=self.colori)
        self._sconto_totale.pack(side='top')
        self._svuota = Pulsante(self.laterale, "Svuota carrello", self._chiedi_svuota, 'discreto', DESTRA - MARGINE)
        self._promemoria = tk.Frame(self.laterale, bg=self.laterale['bg'])
        etichetta(self._promemoria, "Ordini online", 18, True).pack(anchor='w')
        conti = tk.Frame(self._promemoria, bg=self.laterale['bg'])
        conti.pack(anchor='w', pady=(px(4), 0))
        self._da_preparare = etichetta(conti, '')
        self._tacca = tk.Frame(conti, bg=ALLARME, width=px(5), height=px(14))
        self._da_risolvere = etichetta(conti, '')
        self._piu_vecchio = etichetta(self._promemoria, '', 15, colore=GRIGIO)
        self._piu_vecchio.pack(anchor='w', pady=(px(2), px(10)))
        Pulsante(self._promemoria, "Apri gli ordini", lambda: self.app.vai('Online'), larghezza=DESTRA - MARGINE).pack()

    # -- pagina
    def invito(self):
        carrello = self.app.carrello
        if carrello.vuoto:
            return "Leggi un codice", "Il carrello è vuoto"
        return (f"Nel carrello: {pezzi(carrello.pezzi)}",
                frasi(self._sconto_decaduto(), "Leggi un altro codice oppure scegli il pagamento"))

    def testo_salva(self, quantita):
        return "Salva e aggiungi al carrello"

    def aggiorna(self):
        super().aggiorna()
        self._mostra_carrello()

    def _abilita(self, si, segnaposto=''):
        super()._abilita(si, segnaposto)
        self._mostra_carrello()

    def _mostra_carrello(self):
        carrello, attiva = self.app.carrello, self._abilitata
        # Durante una domanda le righe si leggono soltanto: i loro pulsanti spariscono.
        ferme = dict.fromkeys(('meno', 'piu', 'sconto', 'togli')) if self.occupata else None
        righe = []
        for i, riga in enumerate(carrello.righe):
            prezzo, azioni = euro(riga.prezzo), {}
            if riga.quantita == 1:
                azioni['meno'] = False
            if riga.sconto:
                azioni['sconto'] = (f"−{riga.sconto.testo}", SCONTO)
                prezzo = Cella(prezzo, euro(riga.prezzo_pieno), True, INCHIOSTRO)
            righe.append(Riga(riga.codice, {
                'nome': Cella(riga.articolo.descrizione, riga.articolo.variante), 'quantita': riga.quantita,
                'prezzo': prezzo, 'importo': euro(riga.importo),
            }, ferme or azioni, self.colori.evidenza if i == 0 and not ferme else None, bool(ferme)))
        self.righe.mostra(righe)
        self.righe.attivo(attiva)
        self._disponi_elenchi()

        pieno = not carrello.vuoto
        self._pezzi.configure(text=f"Totale di {pezzi(carrello.pezzi)}" if pieno else "Totale")
        importo, misura = euro(carrello.totale), 60 if pieno else 40
        while larghezza(importo, misura, True) > px(DESTRA - MARGINE):
            misura -= 2
        self._totale.configure(text=importo, font=font(misura, True),
                               fg=self.colori.testo if pieno else mescola(self.colori.pieno, BIANCO, 0.55))
        meno = f"−{euro(carrello.sconto_importo)}" if carrello.sconto_totale else ''
        self._mostra_cortesia(carrello.causale, meno)
        for pulsante in self._cassa:
            pulsante.configura(attivo=attiva and pieno)
        self._sconto_totale.configura(testo=f"Sconto sul totale  {meno}".strip(), pieno=SCONTO if meno else None,
                                      attivo=attiva and pieno)
        self._svuota.configura(attivo=attiva)
        if pieno:
            self._svuota.pack(side='bottom', pady=px(20))
        else:
            self._svuota.pack_forget()
        self._mostra_promemoria(not pieno and attiva)

    def _mostra_promemoria(self, si):
        """Gli ordini online che aspettano, solo a carrello vuoto: mai accanto a un pagamento in corso."""
        ordini = self.app.ordini
        self._promemoria.pack_forget()
        if not si or not ordini.da_preparare + ordini.da_risolvere:
            return
        for parte in (self._da_preparare, self._tacca, self._da_risolvere):
            parte.pack_forget()
        if ordini.da_preparare:
            self._da_preparare.configure(text=f"{ordini.da_preparare} da preparare")
            self._da_preparare.pack(side='left', padx=(0, px(22)))
        if ordini.da_risolvere:
            self._da_risolvere.configure(text=f"{ordini.da_risolvere} da risolvere")
            self._tacca.pack(side='left', padx=(0, px(8)))
            self._da_risolvere.pack(side='left')
        self._piu_vecchio.configure(text=f"Il più vecchio è di {quando(ordini.piu_vecchio)}".replace('di il ', 'del '))
        self._promemoria.pack(side='top', padx=px(MARGINE), pady=(px(24), 0), anchor='w')

    def _mostra_cortesia(self, causale, meno):
        spazio = px(DESTRA - MARGINE - 20) - larghezza(self._pezzi['text'], 14) - larghezza(f" {meno}", 14, True)
        self._cortesia.configure(text=f"{accorcia(causale, 14, spazio, True)} {meno}" if meno else '')

    def _disponi_elenchi(self):
        """Il carrello prende lo spazio che gli serve, ma sotto restano almeno tre operazioni."""
        vuoto = self.app.carrello.vuoto
        solo_carrello = self.occupata and not vuoto
        libera = self.centro.winfo_height() - self.riga_esito.winfo_reqheight() - px(44 + 3 * 40)
        self.righe.configure(height=max(px(36 + 58), min(self.righe.altezza_piena, libera)))
        if self._disposti != (vuoto, solo_carrello):
            self._disposti = (vuoto, solo_carrello)
            self.righe.pack_forget()
            self.operazioni.pack_forget()
            if not vuoto:
                self.righe.pack(side='top', fill='both' if solo_carrello else 'x', expand=solo_carrello)
            if not solo_carrello:
                self.operazioni.pack(side='top', fill='both', expand=True)

    # -- carrello
    def movimento(self, cursor, codice, quantita, forza=False):
        # La merce si muove solo al pagamento: per un articolo appena creato basta rileggerlo.
        return leggi_articolo(cursor, codice)

    def _registrato(self, articolo, quantita, stampa=False):
        self.registra(articolo, quantita, nuovo=True)

    def registra(self, articolo, quantita, forza=False, nuovo=False):
        carrello = self.app.carrello
        riga = carrello.riga(articolo.codice)
        gia, prezzo = (riga.quantita, riga.prezzo) if riga else (0, None)
        # Di un articolo nato in questa vendita non c'è una giacenza da correggere.
        nuovo = nuovo or bool(riga and riga.nuovo)
        self.righe.seleziona(None)
        try:
            riga = carrello.aggiungi(articolo, quantita, forza, nuovo)
        except ScortaInsufficiente as err:
            self._chiedi_scorta(articolo, err, lambda: self.registra(articolo, quantita, True))
        except OperazioneNonValida as err:
            self._rifiutato(err, articolo)
        else:
            quanti = "1 pezzo aggiunto al carrello" if quantita == 1 else f"{quantita} pezzi aggiunti al carrello"
            self._racconta_riga(riga, f"{quanti}, ora sono {riga.quantita}" if gia else quanti, prezzo)

    def _cambia(self, codice, passo, forza=False):
        self.fuoco()
        riuscito, articolo = self._rileggi(codice)
        riga = self.app.carrello.riga(codice)
        if not riuscito or riga is None:
            return
        prezzo = riga.prezzo
        try:
            self.app.carrello.imposta_quantita(articolo, riga.quantita + passo, forza or riga.nuovo)
        except ScortaInsufficiente as err:
            self._chiedi_scorta(articolo, err, lambda: self._cambia(codice, passo, True))
        except OperazioneNonValida as err:
            self._rifiutato(err, articolo)
        else:
            self._racconta_riga(riga, f"{pezzi(riga.quantita)} nel carrello", prezzo)

    def _rileggi(self, codice):
        return self.scrivi(lambda c: articolo_al_banco(c, codice)) if self.app.negozio else super()._rileggi(codice)

    def _tolti_online(self, riga):
        """Avviso se la vendita usa pezzi promessi a un ordine online: il negozio ha la precedenza."""
        promessi = self.app.impegni(riga.codice, NEGOZIO)
        if not promessi or riga.quantita <= riga.articolo.giac_negozio - sum(n for _, n in promessi):
            return ''
        return f"Era per l'ordine online {promessi[-1][0]}"

    def _rifiutato(self, err, articolo):
        self.errore(f"{err}: {articolo.nome}", "Scrivi il prezzo da Articoli, poi rileggi il codice.")

    def _racconta_riga(self, riga, inizio, prezzo_prima):
        articolo = riga.articolo
        prezzo = euro(riga.prezzo) + (" l'uno" if riga.quantita > 1 else '')
        if riga.sconto:
            prezzo += f" con {con_sconto(riga.sconto)}"
        self._cambiato(articolo.nome, frasi(
            self._tolti_online(riga), f"{inizio}, {prezzo}",
            prezzo_prima not in (None, riga.prezzo) and f"Il prezzo è cambiato, prima era {euro(prezzo_prima)}",
            not articolo.attivo and "Articolo archiviato",
            riga.consenso and not riga.nuovo and "La giacenza si corregge al pagamento"),
            [("Negozio", articolo.giac_negozio, None), ("Box", articolo.giac_box, None)])

    def _cambiato(self, titolo, sotto, giacenze=()):
        """Da chiamare dopo ogni modifica del carrello: ridisegna e racconta."""
        self.app.dati_cambiati([])
        self.esito(titolo, frasi(self._sconto_decaduto(), sotto), giacenze)

    def _sconto_decaduto(self):
        return self.app.carrello.sconto_decaduto() and "Sconto sul totale tolto: il carrello non lo copre più"

    def _chiedi_scorta(self, articolo, err, su_si):
        chiesti, gia = err.richiesti, err.nel_carrello
        arrivo = gia + chiesti
        if gia:
            seguito = f"con {'questo' if chiesti == 1 else 'questi'} sarebbero {arrivo} nel carrello"
            no, si = f"Lascia {gia}", f"Porta a {arrivo} e correggi la giacenza"
        else:
            seguito = "ne hai chiesto 1" if chiesti == 1 else f"ne hai chiesti {chiesti}"
            no, si = "Non aggiungere", f"Aggiungi {chiesti} e correggi la giacenza"
        self.chiedi(articolo, err, seguito, (no, self.niente),
                    (si, f"{ci_sono(arrivo)}\nLa giacenza viene corretta da {err.disponibile} a {arrivo} al pagamento."),
                    su_si, lambda: self.esito(f"Non aggiunto: {articolo.nome}", "Il carrello è rimasto com'era"), chiesti)

    def _appena_tolta(self):
        """Tolta una riga l'elenco sale: il secondo clic di un doppio clic cade su quella seguente."""
        return time.monotonic() - self._tolta < TROPPO_PRESTO

    def _annulla(self, id_movimento):
        if not self._appena_tolta():
            super()._annulla(id_movimento)

    def _togli(self, codice):
        self.fuoco()
        if self._appena_tolta():
            return
        self._tolta = time.monotonic()
        carrello = self.app.carrello
        nome = carrello.riga(codice).articolo.nome
        carrello.togli(codice)
        self._cambiato(f"Tolto dal carrello: {nome}",
                       "Il carrello è vuoto" if carrello.vuoto else f"Nel carrello: {pezzi(carrello.pezzi)}")

    def _canc(self, evento):
        """Nel campo codice Canc serve anche a scrivere: vale per il carrello solo se il campo è vuoto."""
        if self.righe.selezionata is not None and self._abilitata and not self.codice.valore:
            self._togli(self.righe.selezionata)
            return 'break'

    def _chiedi_svuota(self):
        def svuota():
            carrello.svuota()
            self._cambiato("Carrello svuotato", "Non è stato venduto niente")
        self.fuoco()
        carrello = self.app.carrello
        conferma(self.app, "Svuotare il carrello?", "Gli articoli tornano a disposizione, non viene venduto niente.",
                 [("Pezzi", str(carrello.pezzi)), ("Totale", euro(carrello.totale))],
                 "Non svuotare", "Svuota il carrello", svuota, self.colori)

    # -- sconti
    def _sconta(self, codice):
        def fatto(messaggio):
            riga = self.app.carrello.riga(codice)
            prezzo = f"{euro(riga.prezzo)} invece di {euro(riga.prezzo_pieno)}" if riga.sconto else euro(riga.prezzo)
            self._cambiato(messaggio, f"{riga.articolo.nome}: {prezzo}")
        self.fuoco()
        FinestraSconto(self.app, self.app.carrello.riga(codice).articolo, fatto, in_vendita=True)

    def _sconta_totale(self):
        def fatto(messaggio):
            carrello = self.app.carrello
            self._cambiato(messaggio, frasi(carrello.sconto_totale and f"{carrello.causale} −{euro(carrello.sconto_importo)}",
                                            f"Da pagare {euro(carrello.totale)}"))
        self.fuoco()
        FinestraScontoTotale(self.app, fatto)

    # -- pagamento
    def _paga(self, metodo):
        self.fuoco()
        carrello = self.app.carrello
        if carrello.vuoto or self.app.bloccata:
            return
        scritto = self.codice.valore.strip()
        if scritto:
            self.errore(f"Codice non ancora letto: {scritto}", "Premi Invio per aggiungerlo oppure cancellalo, poi incassa.")
            self.codice.entry.select_range(0, 'end')        # la prossima lettura lo sostituisce
            return
        try:
            riuscito, esito = self.scrivi(lambda c: vendi_al_banco(c, carrello, metodo) if self.app.negozio else
                                          (registra_vendita(c, carrello, metodo), ()))
        except ScortaInsufficiente as err:
            self._chiedi_al_pagamento(err, metodo)
            return
        if riuscito:
            vendita, ceduti = esito
            sconto = carrello.sconto_totale and f", {carrello.causale} −{euro(carrello.sconto_importo)}"
            carrello.svuota()
            self.quantita.azzera()
            self._nuove = vendita.id_movimenti
            self.app.dati_cambiati()
            self.esito(f"Vendita registrata, {pagata(metodo)}",
                       self._racconta_ceduti(ceduti) + f"{pezzi(vendita.pezzi)}{sconto or ''}: {', '.join(vendita.nomi)}", tono='riuscito', importo=vendita.totale)

    @staticmethod
    def _racconta_ceduti(ceduti):
        """Che ne è degli ordini online a cui si è tolto un pezzo. Prima quelli da avvisare."""
        senza, dal_box = ([n for n, si_prepara in ceduti if si_prepara == come] for come in (False, True))
        return ''.join((f"Ordine online {', '.join(senza)} senza pezzi: guarda in Online. " if senza else '',
                        f"Ordine online {', '.join(dal_box)}: ora si prende nel Box. " if dal_box else ''))

    def _chiedi_al_pagamento(self, err, metodo):
        """La merce è calata mentre era nel carrello: si incassa solo se l'operatore conferma i pezzi."""
        def incassa():
            # Solo il consenso: rileggere l'articolo potrebbe cambiare il totale già detto al cliente.
            riga.consenso = riga.quantita
            self._paga(metodo)
        riga, totale = self.app.carrello.riga(err.codice), euro(self.app.carrello.totale)
        articolo = self._rileggi(err.codice)[1] or riga.articolo
        self.chiedi(articolo, err, f"ne stai vendendo {err.richiesti}", ("Non incassare", self.niente),
                    (f"Incassa {totale} e correggi la giacenza",
                     f"{ci_sono(err.richiesti)}\nLa giacenza viene corretta da {err.disponibile} a {err.richiesti}."),
                    incassa, lambda: self.esito("Vendita non registrata", "Il carrello è rimasto com'era"))


class Carico(Lavoro):
    nome, sotto, chiede = 'Carico', "entra in Negozio", "Codice da caricare"
    niente = "Non viene caricato niente."
    colori = LAVORI[nome]

    def __init__(self, app):
        super().__init__(app)
        self._id_fornitore, self._fornitori = None, []
        self._bolla_dubbia, self._ultima_bolla = None, ''
        etichetta(self.destra, "Fornitore", 14, colore=self.colori.testo).place(x=0, y=px(22), anchor='w')
        self._menu = Menu(self.destra, [], self._fornitore_scelto)
        self._menu.place(x=0, y=px(38), width=px(208), height=px(56))
        etichetta(self.destra, "N. bolla", 14, colore=self.colori.testo).place(x=px(220), y=px(22), anchor='w')
        self._bolla = Campo(self.destra, 136, corpo=20, su_invio=self._bolla_scritta)
        self._bolla.place(x=px(220), y=px(38), width=px(136), height=px(56))
        self._bolla.entry.bind('<KeyRelease>', self._bolla_toccata)

    def aggiorna(self):
        super().aggiorna()
        self._fornitori = [(None, "Nessun fornitore")] + self.app.leggi(fornitori)
        chiavi = [chiave for chiave, _ in self._fornitori]
        if self._id_fornitore not in chiavi:            # eliminato nel frattempo
            self._id_fornitore = None
        self._menu.imposta_voci([nome for _, nome in self._fornitori], chiavi.index(self._id_fornitore))

    def _abilita(self, si, segnaposto=''):
        super()._abilita(si, segnaposto)
        self._menu.attivo(si)
        self._bolla.attivo(si)

    def entra(self):
        self.aggiorna()             # l'invito nomina il fornitore: prima va controllato che ci sia ancora
        super().entra()

    def stato(self):
        return dict(super().stato(), fornitore=self._id_fornitore,
                    bolla=(self._bolla.valore, self._bolla_dubbia, self._ultima_bolla))

    def riprendi(self, stato):
        super().riprendi(stato)
        self._id_fornitore = stato['fornitore']
        bolla, self._bolla_dubbia, self._ultima_bolla = stato['bolla']
        self._bolla.imposta(bolla)

    def invito(self):
        return "Leggi un codice", self._provenienza()

    def _provenienza(self):
        bolla = self._bolla.valore.strip()
        return dict(self._fornitori)[self._id_fornitore] + (f", bolla {bolla}" if bolla else '')

    def _fornitore_scelto(self):
        self._id_fornitore = self._fornitori[self._menu.indice][0]
        self.fuoco()

    def _bolla_toccata(self, evento):
        # Cancellata apposta: una lettura caduta qui non deve rimettere il numero di prima.
        if not self._bolla.valore.strip():
            self._ultima_bolla = ''

    def _bolla_scritta(self):
        testo = self._bolla.valore.strip()
        # Dal più lungo: un codice letto qui per sbaglio si attacca in fondo al numero.
        codice = next((testo[i:] for i in range(len(testo)) if self.app.leggi(leggi_articolo, testo[i:])), None)
        if codice:
            # Una lettura con il numero selezionato lo sostituisce: si rimette quello di prima.
            self._bolla.imposta(testo[:-len(codice)].strip() or self._ultima_bolla)
            self.errore(f"Codice da rileggere: {codice}", f"Era finito nel campo della bolla, che ora è {self._bolla.valore or 'vuoto'}. {self.niente}")
        elif codice_in_fondo(testo) and testo != self._bolla_dubbia:
            # Forse un codice non ancora in archivio: si accetta solo se l'operatore insiste.
            self._bolla_dubbia = testo
            self.errore(f"Controlla la bolla: {testo}", "Sembra contenere un codice. Correggila, oppure premi Invio se è giusta così.")
            self._bolla.fuoco()
            return
        else:
            self._ultima_bolla = testo
            self.esito(f"Bolla {testo}" if testo else "Nessuna bolla", "Vale per i prossimi carichi")
        self.fuoco()

    def movimento(self, cursor, codice, quantita, forza=False):
        self._ultima_bolla = self._bolla.valore.strip()
        return registra_movimento(cursor, CARICO, codice, quantita, destinazione=NEGOZIO, id_fornitore=self._id_fornitore,
                                  bolla=self._ultima_bolla or None)

    def racconta(self, quantita):
        return "Caricato" if quantita == 1 else "Caricati", self._provenienza()

    def testo_salva(self, quantita):
        return f"Salva e carica {pezzi(quantita)}"


class LavoroDoppio(Lavoro):
    """Un lavoro con due versi, da scegliere nella fascia. Entrando riparte dal primo."""
    scegli = ''                 # etichetta della scelta
    voci = ()
    intestazioni = ()           # (titolo, sotto) della fascia per ciascun verso

    def __init__(self, app):
        super().__init__(app)
        etichetta(self.destra, self.scegli, 14, colore=self.colori.testo).place(x=0, y=px(22), anchor='w')
        self._scelta = Scelta(self.destra, self.voci, self._cambia_verso, colori=self.colori)
        self._scelta.place(x=0, y=px(38), width=px(356), height=px(56))

    @property
    def primo_verso(self):
        return self._scelta.indice == 0

    def entra(self):
        self._scelta.imposta(0)
        self._cambia_verso()
        super().entra()

    def _abilita(self, si, segnaposto=''):
        super()._abilita(si, segnaposto)
        self._scelta.attivo(si)

    def stato(self):
        return dict(super().stato(), verso=self._scelta.indice)

    def riprendi(self, stato):
        super().riprendi(stato)
        self._scelta.imposta(stato['verso'])
        self.intesta(*self.intestazioni[stato['verso']])

    def _cambia_verso(self):
        self.intesta(*self.intestazioni[self._scelta.indice])
        self.fuoco()


class Reso(LavoroDoppio):
    nome, chiede = 'Reso', "Codice reso"
    niente = "Non viene reso niente."
    colori = LAVORI[nome]
    scegli, voci = "Tipo di reso", ("Da cliente", "A fornitore")
    intestazioni = ((nome, "da cliente, torna in Negozio"), (nome, "a fornitore, esce dal Negozio"))

    @property
    def accetta_nuovi(self):
        return self.primo_verso

    def movimento(self, cursor, codice, quantita, forza=False):
        if self.primo_verso:
            return registra_movimento(cursor, RESO_CLIENTE, codice, quantita, destinazione=NEGOZIO)
        return registra_movimento(cursor, RESO_FORNITORE, codice, quantita, origine=NEGOZIO, forza=forza)

    def racconta(self, quantita):
        return "Reso", ("restituito" if quantita == 1 else "restituiti") + (" da cliente" if self.primo_verso else " al fornitore")

    def testo_salva(self, quantita):
        return "Salva e registra il reso"


class Sposta(LavoroDoppio):
    nome, chiede = 'Sposta', "Codice da spostare"
    niente = "Non viene spostato niente."
    colori = LAVORI[nome]
    accetta_nuovi = False
    scegli, voci = "Direzione", ("Box a Negozio", "Negozio a Box")
    intestazioni = ((nome, "da Box a Negozio"), (nome, "da Negozio a Box"))

    def movimento(self, cursor, codice, quantita, forza=False):
        origine, destinazione = (BOX, NEGOZIO) if self.primo_verso else (NEGOZIO, BOX)
        return registra_movimento(cursor, TRASFERIMENTO, codice, quantita, origine, destinazione, forza=forza)

    def racconta(self, quantita):
        return "Spostato" if quantita == 1 else "Spostati", self.intestazioni[self._scelta.indice][1]
