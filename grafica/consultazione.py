"""Pagine di consultazione: Articoli, Fornitori e Riepilogo."""
import tkinter as tk

import aggiornamento
import negozio_online
import operazioni
from inventario import codice_in_fondo, euro

from .componenti import MARGINE, Campo, Casella, Pulsante, Tabella, conferma, etichetta
from .finestre import FinestraSconto
from .gestione import FinestraAggiornamento, ModificaArticolo
from .online import FinestraVenditaOnline
from .pagina import DESTRA, X_CODICE, Pagina
from .stile import (ALLARME, BIANCO, FILETTO, FONDO, GRIGIO, INCHIOSTRO, NEUTRO, SCONTO, SELEZIONE, accorcia, font,
                    larghezza, px)

LARGA = DESTRA - MARGINE        # spazio utile della colonna destra
BASSA = 540                     # sotto questa altezza del corpo le righe si stringono

FRASE_PIEDE = ("Sviluppato da Giovanni Poggi  ·  valore di mercato stimato di un software equivalente: "
               "8.000–16.000 €  ·  manutenzione annuale media: 1.500–2.500 €")


def _pezzi(n):
    return "1 pezzo" if n == 1 else f"{n} pezzi"


class _Avviso(tk.Frame):
    """Che cosa è appena successo, per le pagine senza riga di esito. Rosso solo per i problemi."""

    def __init__(self, p, larghezza):
        super().__init__(p)
        self._spazio = px(larghezza - 24)
        self._titolo = etichetta(self, '', 16, True, wraplength=self._spazio)
        self._titolo.pack(anchor='w', padx=px(12), pady=px(7))
        self._sotto = etichetta(self, '', 14, wraplength=self._spazio)

    def mostra(self, titolo, sotto='', problema=False):
        fondo, colore = (ALLARME, BIANCO) if problema else (BIANCO, INCHIOSTRO)
        self.configure(bg=fondo)
        # Al massimo due righe ciascuno: il margine tiene conto degli a capo tra le parole.
        self._titolo.configure(text=accorcia(titolo, 16, self._spazio * 1.7, True), bg=fondo, fg=colore)
        self._sotto.configure(text=accorcia(' '.join(sotto.split()), 14, self._spazio * 1.7), bg=fondo, fg=colore)
        self._titolo.pack_configure(pady=(px(7), 0 if sotto else px(7)))
        if sotto:
            self._sotto.pack(anchor='w', padx=px(12), pady=(0, px(7)))
        else:
            self._sotto.pack_forget()


class _Consultazione(Pagina):
    colori = NEUTRO
    con_esito = False
    con_laterale = True

    def avvisa(self, titolo, sotto='', problema=False):
        self.avviso.mostra(titolo, sotto, problema)
        self._colloca_avviso()

    def errore(self, titolo, sotto=''):
        self.avvisa(titolo, sotto, problema=True)

    def zitto(self):
        self.avviso.place_forget()

    def _colloca_avviso(self):
        self.avviso.place(x=0, rely=1, y=-px(6), anchor='sw', width=px(LARGA))

    def esci(self):
        self.zitto()


# ------------------------------------------------------------ articoli
class Articoli(_Consultazione):
    nome = 'Articoli'
    FILTRI = {operazioni.TUTTI: "Tutti", operazioni.IN_ESAURIMENTO: "In esaurimento",
              operazioni.IN_SCONTO: "In sconto", operazioni.ARCHIVIATI: "Archiviati", operazioni.ONLINE: "Online"}
    # chiave, titolo, larghezza comoda, testo che deve starci comunque, ancora
    COLONNE = (('codice', "Codice", 146, '0' * 13, 'w'), ('descrizione', "Descrizione", 216, '', 'w'),
               ('colore', "Colore", 104, 'Bordeaux', 'w'), ('taglia', "Taglia", 66, 'XXL', 'w'),
               ('costo', "Costo", 100, '1.234,50 €', 'e'), ('prezzo', "Prezzo", 104, '1.234,50 €', 'e'),
               ('negozio', "Negozio", 90, '9999', 'e'), ('box', "Box", 66, '9999', 'e'))

    def __init__(self, app):
        super().__init__(app)
        self._filtro, self._scelto, self._attesa, self._stampa = operazioni.TUTTI, None, None, False
        self._conteggi = {}
        self.lettura("Cerca per nome, colore o codice", self._invio, self._scritto, con_quantita=False)
        # Il testo resta selezionato, pronto da sostituire, anche se si seleziona altrove.
        self.codice.entry.configure(exportselection=False)
        self._mostra = etichetta(self.fascia, "Mostra", 14)
        self._filtri = {filtro: Pulsante(self.fascia, testo, lambda f=filtro: self._filtra(f),
                                         tacca=filtro == operazioni.IN_ESAURIMENTO) for filtro, testo in self.FILTRI.items()
                        if filtro != operazioni.ONLINE or app.negozio}

        self.tabella = Tabella(self.centro, [(c[0], c[1], c[2], c[4]) for c in self.COLONNE], self._selezionato,
                               self._modifica, self._menu, elastica='descrizione')
        self.tabella.pack(fill='both', expand=True)
        self.tabella.bind('<Configure>', self._stringi)
        self._vuoto = etichetta(self.centro, '', 17, colore=GRIGIO, wraplength=px(520), justify='center')

        self.scheda = tk.Canvas(self.laterale, bg=FONDO, highlightthickness=0, bd=0, width=1, height=1)
        self.scheda.pack(fill='both', expand=True, padx=(px(MARGINE), 0))
        self.scheda.bind('<Configure>', lambda e: self._disegna_scheda())
        self._pulsanti = [Pulsante(self.scheda, testo, lambda azione=azione: azione(self._scelto), tipo, corpo=corpo)
                          for testo, azione, tipo, corpo in (
                              ("Modifica", self._modifica, 'primario', 17), ("Stampa etichetta", self._etichetta, 'secondario', 16),
                              ("Archivia", self._archivia_o_ripristina, 'secondario', 16), ("Sconto", self._sconto, 'discreto', 15),
                              ("Metti online", self._online, 'discreto', 15))]
        self.avviso = _Avviso(self.scheda, LARGA)

    def _disponi(self, evento):
        super()._disponi(evento)
        self._disponi_filtri()

    def _disponi_filtri(self):
        """Stanno su una riga se al campo resta spazio, altrimenti su due."""
        fine, vuoto, tasti = self.fascia.winfo_width() - px(MARGINE), px(8), list(self._filtri.values())
        # La tacca rossa vuole il suo posto accanto al testo.
        larghi = [larghezza(self._testo_filtro(filtro), 16, True) + px(60 if filtro == operazioni.IN_ESAURIMENTO else 36)
                  for filtro in self._filtri]
        inizio = fine - sum(larghi) - (len(tasti) - 1) * vuoto
        righe = [tasti]
        if inizio - px(16 + X_CODICE) < px(300):
            meta = (len(tasti) + 1) // 2
            righe = [tasti[:meta], tasti[meta:]]
            larghi = [max(larghi[i::meta]) for i in range(meta)]
            inizio = fine - sum(larghi) - (meta - 1) * vuoto
        for i, riga in enumerate(righe):
            x = inizio
            for tasto, largo in zip(riga, larghi):
                y, alto = (38, 56) if len(righe) == 1 else (15 + 48 * i, 42)
                tasto.place(x=x, y=px(y), width=largo, height=px(alto))
                x += largo + vuoto
        if len(righe) == 1:
            self._mostra.place(x=inizio, y=px(22), anchor='w')
        else:
            self._mostra.place_forget()
        self.codice.place_configure(width=min(px(620), inizio - px(16 + X_CODICE)))

    def _testo_filtro(self, filtro):
        return f"{self.FILTRI[filtro]} ({self._conteggi.get(filtro, 0)})"

    def _stringi(self, evento):
        """Nella finestra piccola le colonne scendono al minimo, che dipende dal carattere in uso."""
        for chiave, titolo, comoda, campione, _ in self.COLONNE:
            # Misurato da Tk con lo stesso carattere della tabella: un codice senza l'ultima cifra ingannerebbe.
            testo, testata = (self.tk.call('font', 'measure', font(n), t) for n, t in ((15, campione), (14, titolo)))
            minima = max(testo + px(19), testata + px(10))
            self.tabella.albero.column(chiave, width=max(px(comoda), minima) if evento.width >= px(930) else minima)

    # -- ricerca
    def fuoco(self):
        """Il testo cercato si seleziona: la lettura seguente lo sostituisce."""
        super().fuoco()
        self.codice.entry.select_range(0, 'end')
        self.codice.entry.icursor('end')

    def esci(self):
        super().esci()
        self._ferma_attesa()

    def stato(self):
        return dict(super().stato(), filtro=self._filtro, scelto=self._scelto)

    def riprendi(self, stato):
        super().riprendi(stato)
        self._filtro, self._scelto = stato['filtro'], stato['scelto']

    def _ferma_attesa(self):
        if self._attesa:
            self.after_cancel(self._attesa)
            self._attesa = None

    def _scritto(self):
        self._ferma_attesa()
        self._attesa = self.after(200, self._cerca)

    def _invio(self):
        self._cerca()
        self.fuoco()

    def _filtra(self, filtro):
        self._filtro = filtro
        self._colora_filtri()
        self._cerca()
        self.fuoco()

    def _cerca(self):
        """Ricerca chiesta dall'operatore: la scheda mostra solo un articolo che è tra i risultati."""
        self.zitto()
        trovati = self._elenca()
        codici = {articolo.codice for articolo in trovati}
        letto = self.codice.valore.strip()
        if letto in codici:
            self._scelto = letto
        elif len(trovati) == 1:
            self._scelto = trovati[0].codice
        elif self._scelto not in codici:
            self._scelto = None
        self._mostra_scelto()

    def aggiorna(self):
        """Dopo un cambiamento: articolo scelto e punto dell'elenco restano gli stessi."""
        self._conteggi = self.app.leggi(operazioni.conta_articoli)
        for filtro, tasto in self._filtri.items():
            tasto.configura(testo=self._testo_filtro(filtro))
        self._colora_filtri()
        self._disponi_filtri()
        if self._attesa:                    # si sta scrivendo: vale la ricerca nuova, scheda compresa
            self._cerca()
            return
        punto = self.tabella.albero.yview()[0]
        self._elenca()
        self.tabella.albero.yview_moveto(punto)
        self._mostra_scelto()

    def _colora_filtri(self):
        for filtro, tasto in self._filtri.items():
            tasto.configura(pieno=INCHIOSTRO if filtro == self._filtro else None)

    def _elenca(self):
        self._ferma_attesa()
        testo = self.codice.valore.strip()
        trovati = self.app.leggi(operazioni.cerca_articoli, testo, self._filtro)
        sul_sito = self._sul_sito() if self._filtro == operazioni.ONLINE else None
        # Nel filtro Online il costo lascia il posto ai pezzi che mostra il sito, prima gli articoli da correggere.
        self.tabella.albero.heading('costo', text="Costo" if sul_sito is None else "Sul sito")
        if sul_sito:
            trovati.sort(key=lambda a: isinstance(sul_sito[a.codice], int))
        self.tabella.mostra([(a.codice, (a.codice, a.descrizione, a.colore, a.taglia,
                                         euro(a.prezzo_acquisto) if sul_sito is None else sul_sito[a.codice],
                                         euro(a.prezzo_vendita), a.giac_negozio, a.giac_box),
                              a.attivo and a.in_esaurimento) for a in trovati])
        self.intesta(self.nome, f"{len(trovati)} in elenco")
        if trovati:
            self._vuoto.place_forget()
        else:
            self._vuoto.configure(text=self._perche_vuoto(testo))
            self._vuoto.place(relx=0.5, y=px(120), anchor='n')
        return trovati

    def _sul_sito(self):
        """codice -> pezzi mostrati dal sito, oppure che cosa non va."""
        sito = self.app.stato_sito
        return {**self.app.leggi(negozio_online.disponibili), **dict.fromkeys(sito.assenti, "manca"),
                **dict.fromkeys(sito.doppi, "doppio")}

    def _perche_vuoto(self, testo):
        if not testo:
            if self._filtro == operazioni.ONLINE:
                return "Nessun articolo è in vendita sul sito.\nPer metterne uno sceglilo da Tutti e premi Metti online."
            return "Nessun articolo in questo elenco."
        articolo = self.app.leggi(operazioni.leggi_articolo, testo)
        if articolo is None:
            return f"Nessun articolo trovato con «{testo}»."
        dove = "in Tutti" if articolo.attivo else "tra gli Archiviati"
        return f"{articolo.nome} non è in questo elenco: lo trovi {dove}."

    # -- scheda
    def _selezionato(self, codice):
        # None arriva quando la riga esce dall'elenco: decide _cerca se la scheda va vuotata.
        if codice is not None and codice != self._scelto:
            self.zitto()
            self._scelto = codice
            self._mostra_scelto()

    def _mostra_scelto(self):
        if self.tabella.selezionata != self._scelto:
            self.tabella.seleziona(self._scelto)
        self._disegna_scheda()

    def _disegna_scheda(self):
        """La scheda si rilegge sempre dal database, mai dalla riga della tabella."""
        tela = self.scheda
        tela.delete('all')
        articolo = self._scelto and self.app.leggi(operazioni.leggi_articolo, self._scelto)
        if not articolo:
            tela.create_text(0, px(22), text="Scegli un articolo dall'elenco,\noppure leggi il suo codice.", font=font(16),
                             fill=GRIGIO, anchor='nw')
            for tasto in self._pulsanti:
                tasto.place_forget()
            return
        bassa, fine = tela.winfo_height() < px(BASSA), px(LARGA)

        lungo = larghezza(articolo.descrizione, 24, True) > fine
        misura = 18 if lungo else 24
        nome = tela.create_text(0, px(12 if bassa else 18), text=accorcia(articolo.descrizione, misura, fine * 1.7, True), width=fine,
                                font=font(misura, True), fill=INCHIOSTRO, anchor='nw')
        y = tela.bbox(nome)[3] + px(3 if bassa else 6)
        taglia = f"taglia {articolo.taglia}" if articolo.taglia else ''
        for testo, corpo, colore in ((', '.join(filter(None, (articolo.colore, taglia))), 17, INCHIOSTRO),
                                     (articolo.codice, 15, GRIGIO)):
            if testo:
                tela.create_text(0, y, text=accorcia(testo, corpo, fine), font=font(corpo), fill=colore, anchor='nw')
                y += px(corpo + (7 if bassa else 10))
        stato, colore = '', INCHIOSTRO
        if not articolo.attivo:
            stato = "Articolo archiviato"
        elif articolo.in_esaurimento:
            stato, colore = "In esaurimento", ALLARME
        if bassa:                           # accanto al codice, per lasciare posto all'avviso in fondo
            tela.create_text(fine, y - px(22), text=stato, font=font(15, True), fill=colore, anchor='ne')
        y += px(4 if bassa else 8)

        # Righe e pulsanti lasciano sempre in fondo il posto per l'avviso, che non deve coprirli.
        alta, sconto = px(27 if bassa else 31), articolo.sconto()
        righe = [("Prezzo di vendita", euro(articolo.prezzo())), ("Nessuno sconto", ''), ("Costo", euro(articolo.prezzo_acquisto)),
                 ("Negozio", articolo.giac_negozio), ("Box", articolo.giac_box)]
        online, colore_sito = None, GRIGIO
        if self.app.negozio:
            # Prende il posto della soglia; nella finestra bassa i due depositi stanno su una riga sola.
            online, colore_sito = self._riga_online(articolo)
            if bassa:
                righe[3:] = [("Negozio e Box", f"{articolo.giac_negozio} e {articolo.giac_box}")]
            righe.append((online, ''))
        elif not bassa:
            righe.append(("Soglia minima", articolo.soglia_minima))
        if sconto:
            scadenza = articolo.sconto_fino_al
            righe[1] = (f"Sconto fino al {scadenza:%d/%m/%Y}" if scadenza else "Sconto fino a esaurimento", '')
        modifica, stampa, archivia, tasto_sconto, tasto_online = self._pulsanti
        if not online:
            tasto_online.place_forget()
        for nome, valore in righe:
            h = alta if valore != '' else px(36 if bassa else 38)
            tela.create_line(0, y, fine, y, fill=FILETTO)
            segnala = nome == online and colore_sito == ALLARME
            tela.create_text(0, y + h // 2, text=nome, font=font(16, segnala), fill=ALLARME if segnala else GRIGIO, anchor='w')
            if valore == '':
                largo = px(116 if online else 104)
                (tasto_online if nome == online else tasto_sconto).place(x=fine - largo, y=y + (h - px(32)) // 2, width=largo,
                                                                         height=px(32))
            else:
                tela.create_text(fine, y + h // 2, text=valore, font=font(17, True), fill=INCHIOSTRO, anchor='e')
            if sconto and nome == "Prezzo di vendita":
                tela.create_text(fine - larghezza(valore, 17, True) - px(10), y + h // 2, text=euro(articolo.prezzo_vendita),
                                 font=font(14, barrato=True), fill=GRIGIO, anchor='e')
            y += h
        tela.create_line(0, y, fine, y, fill=FILETTO)
        tasto_sconto.configura(testo=f"−{sconto.testo}" if sconto else "Sconto", pieno=SCONTO if sconto else None)

        y += px(8)
        if not bassa:
            if articolo.attivo and stato:
                stato += f": {_pezzi(articolo.giac_negozio + articolo.giac_box)} in tutto"
            tela.create_text(0, y, text=stato, font=font(16, True), fill=colore, anchor='nw')
            y += px(32)

        alto, vuoto = px(44 if bassa else 47), px(8)
        modifica.place(x=0, y=y, width=fine, height=alto)
        meta = (fine - vuoto) // 2
        stampa.place(x=0, y=y + alto + vuoto, width=meta, height=alto)
        archivia.place(x=fine - meta, y=y + alto + vuoto, width=meta, height=alto)
        stampa.configura(attivo=not self._stampa)
        archivia.configura(testo="Archivia" if articolo.attivo else "Ripristina")

    def _riga_online(self, articolo):
        """(testo, colore) della riga del sito; prepara anche il suo pulsante."""
        conto, sito = self.app.leggi(negozio_online.conto, articolo.codice), self.app.stato_sito
        self._pulsanti[-1].configura(testo="Cambia" if conto.in_vendita else "Metti online", attivo=articolo.attivo,
                                     pieno=SCONTO if conto.in_vendita and conto.sul_sito is not None else None)
        if not conto.in_vendita:
            return "Non in vendita sul sito", GRIGIO
        if articolo.codice in sito.assenti:
            return "Manca sul sito", ALLARME
        if articolo.codice in sito.doppi:
            return "Doppio sul sito", ALLARME
        return f"Sul sito: {conto.pezzi}" + ('' if conto.sul_sito == conto.pezzi else ", da inviare"), GRIGIO

    # -- azioni: ricevono il codice come testo
    def _menu(self, codice, evento):
        self.fuoco()
        articolo = self.app.leggi(operazioni.leggi_articolo, codice)
        menu = tk.Menu(self, tearoff=0, bg=BIANCO, fg=INCHIOSTRO, activebackground=SELEZIONE, activeforeground=INCHIOSTRO,
                       bd=1, relief='solid', activeborderwidth=px(4))
        for testo, azione in (("Modifica", self._modifica), ("Sconto", self._sconto), ("Stampa etichetta", self._etichetta),
                              ("Archivia" if articolo.attivo else "Ripristina", self._archivia_o_ripristina),
                              *([("Vendita online", self._online)] if self.app.negozio and articolo.attivo else [])):
            menu.add_command(label=testo, command=lambda azione=azione: azione(codice))
        # Una lettura a menu aperto non deve scegliere una voce, ma nemmeno sparire in silenzio.
        letti = []

        def invio(evento):
            if letti:
                menu.event_generate('<Escape>')        # unpost() lascerebbe al menu mouse e tastiera
                self.errore("Codice non letto", "C'era un menu aperto. Rileggilo adesso.")
                self.fuoco()
            return 'break'
        menu.bind('<Key>', lambda e: letti.append(e.char) if e.char.isprintable() and e.char.strip() else None)
        for tasto in ('<Return>', '<KP_Enter>'):
            menu.bind(tasto, invio)
        # Un poco discosto dal mouse: rilasciando il tasto non si sceglie la prima voce.
        menu.tk_popup(evento.x_root + px(4), evento.y_root + px(4))

    def _articolo(self, codice):
        self.zitto()
        self.fuoco()            # chiudendo la finestra che segue, il cursore torna qui
        return self.app.leggi(operazioni.leggi_articolo, codice)

    def _fatto(self, messaggio):
        self.avvisa(messaggio)
        self.fuoco()

    def _modifica(self, codice):
        ModificaArticolo(self.app, self._articolo(codice), self._fatto)

    def _sconto(self, codice):
        FinestraSconto(self.app, self._articolo(codice), self._fatto)

    def _online(self, codice):
        FinestraVenditaOnline(self.app, self._articolo(codice), self._fatto)

    def _etichetta(self, codice):
        nome = self._articolo(codice).nome
        if self._stampa:
            self.errore("Etichetta non stampata", f"Aspetta che finisca la stampa in corso. {nome}")
            self.fuoco()
            return

        def finita(riuscita, messaggio):
            self._stampa = False
            self._pulsanti[1].configura(attivo=True)
            if riuscita:
                self.avvisa("Etichetta inviata alla stampante", nome)
            else:
                # Il motivo per primo: se il testo è lungo si taglia il nome.
                self.errore("Etichetta non stampata", f"{messaggio.rstrip('. ')}. {nome}")
        self._stampa = True
        self._pulsanti[1].configura(attivo=False)
        self.avvisa("Stampa dell'etichetta in corso", nome)
        self.app.stampa_etichetta(codice, finita)
        self.fuoco()

    def _archivia_o_ripristina(self, codice):
        articolo = self._articolo(codice)
        if not articolo.attivo:
            self._cambia_stato(articolo, operazioni.ripristina, "Tornato in elenco")
        elif self.app.carrello.riga(codice):
            self.errore("Articolo nel carrello", "Prima concludi la vendita o toglilo dal carrello.")
            self.fuoco()
        else:
            pezzi = articolo.giac_negozio + articolo.giac_box
            conferma(self.app, "Archiviare questo articolo?",
                     "Esce dall'elenco e dal riepilogo. I suoi movimenti restano nello storico.",
                     [("Articolo", articolo.nome), ("Codice", codice),
                      ("Escono dal riepilogo", _pezzi(pezzi), f"{articolo.giac_negozio} in Negozio, {articolo.giac_box} nel Box")],
                     "Non archiviare", "Archivia",
                     lambda: self._cambia_stato(articolo, operazioni.archivia, "Archiviato"), NEUTRO,
                     nota="Sul sito questo articolo risulterà esaurito." if self.app.in_vendita_online(codice) else None)

    def _cambia_stato(self, articolo, operazione, esito):
        riuscito, _ = self.scrivi(lambda cursore: operazione(cursore, articolo.codice))
        if riuscito:
            self.app.dati_cambiati([articolo.codice])
            self.avvisa(esito, articolo.nome)
        self.fuoco()


# ------------------------------------------------------------ fornitori
class Fornitori(_Consultazione):
    nome = 'Fornitori'

    def __init__(self, app):
        super().__init__(app)
        self._scelto = None                 # id del fornitore da modificare, None per uno nuovo
        Pulsante(self.destra, "Nuovo fornitore", self._nuovo).place(x=0, y=px(38), width=px(LARGA), height=px(56))
        self.tabella = Tabella(self.centro, [('nome', "Nome", 300, 'w')], self._selezionato, altezza_riga=40, corpo=17)
        self.tabella.pack(fill='both', expand=True)

        lato = tk.Frame(self.laterale, bg=FONDO)
        lato.pack(fill='both', expand=True, padx=(px(MARGINE), 0))
        self._modulo = etichetta(lato, '', 23, True)
        self._modulo.place(x=0, y=px(34), anchor='w')
        etichetta(lato, "Nome", 14).place(x=0, y=px(72), anchor='w')
        self.campo = Campo(lato, LARGA, corpo=20, su_invio=self._invio, su_modifica=lambda: self.campo.errore(False))
        self.campo.place(x=0, y=px(88), width=px(LARGA), height=px(56))
        self._salva = Pulsante(lato, '', self._salva_fornitore, 'primario', corpo=17)
        self._salva.place(x=0, y=px(160), width=px(LARGA), height=px(52))
        self._nota = etichetta(lato, "Nei carichi già registrati il nome resta.", 15, colore=GRIGIO, wraplength=px(LARGA))
        self._elimina = Pulsante(lato, "Elimina fornitore", self._chiedi_elimina, 'discreto')
        self.avviso = _Avviso(lato, LARGA)
        self._apri(None)

    def _colloca_avviso(self):
        self.avviso.place(x=0, y=px(228), width=px(LARGA))

    def fuoco(self):
        self.campo.fuoco()

    def esci(self):
        super().esci()
        self._apri(None)

    def stato(self):
        return dict(super().stato(), scelto=self._scelto, nome=self.campo.valore)

    def riprendi(self, stato):
        super().riprendi(stato)
        self.aggiorna()
        if stato['scelto'] is not None:
            self._apri(stato['scelto'])
            self.tabella.seleziona(stato['scelto'])
        self.campo.imposta(stato['nome'])

    def _invio(self):
        """Invio non salva mai: una lettura per sbaglio creerebbe un fornitore."""
        codice = codice_in_fondo(self.campo.valore)
        if codice:
            nome = '' if self._scelto is None else self._nomi[self._scelto]
            self.campo.imposta(nome if self.campo.valore.startswith(nome) and nome
                               else self.campo.valore.strip()[:-len(codice)].strip())
            self.errore(f"Codice non letto: {codice}", "Per venderlo premi F1, poi rileggilo.")

    def aggiorna(self):
        self._nomi = dict(self.app.leggi(operazioni.fornitori))
        self.tabella.mostra([(id_, (nome,)) for id_, nome in self._nomi.items()])
        self.intesta(self.nome, f"{len(self._nomi)} in elenco")

    def _selezionato(self, id_fornitore):
        if id_fornitore is not None and id_fornitore != self._scelto:
            self._apri(id_fornitore)

    def _nuovo(self):
        self._apri(None)
        self.fuoco()

    def _apri(self, id_fornitore):
        self.zitto()
        self._scelto = id_fornitore
        nuovo = id_fornitore is None
        self._modulo.configure(text="Nuovo fornitore" if nuovo else "Modifica fornitore")
        self._salva.configura(testo="Aggiungi" if nuovo else "Salva")
        self.campo.imposta('' if nuovo else self._nomi[id_fornitore])
        self.campo.errore(False)
        if nuovo:
            self.tabella.seleziona(None)
            self._nota.place_forget()
            self._elimina.place_forget()
        else:
            self._nota.place(x=0, rely=1, y=-px(80), anchor='sw')
            self._elimina.place(x=0, rely=1, y=-px(20), anchor='sw', width=px(LARGA), height=px(48))

    def _salva_fornitore(self):
        nome, scelto = self.campo.valore.strip(), self._scelto
        riuscito, _ = self.scrivi(lambda cursore: operazioni.salva_fornitore(cursore, nome, scelto))
        if riuscito:
            self.app.dati_cambiati([])
            if scelto is None:
                self._apri(None)
            else:
                self.campo.imposta(nome)
            self.avvisa("Fornitore aggiunto" if scelto is None else "Nome salvato", nome)
        self.campo.errore(not riuscito)
        self.fuoco()

    def _chiedi_elimina(self):
        self.zitto()
        id_fornitore, nome = self._scelto, self._nomi[self._scelto]
        carichi = self.app.leggi(operazioni.movimenti_fornitore, id_fornitore)

        def elimina():
            riuscito, _ = self.scrivi(lambda cursore: operazioni.elimina_fornitore(cursore, id_fornitore))
            if riuscito:
                self._apri(None)
                self.app.dati_cambiati([])
                self.avvisa("Fornitore eliminato", nome)
            self.fuoco()
        conferma(self.app, "Eliminare questo fornitore?", "Non si potrà più scegliere nei carichi.",
                 [("Fornitore", nome), ("Movimenti registrati", str(carichi), "il nome resta" if carichi else '')],
                 "Non eliminare", "Elimina fornitore", elimina, NEUTRO)


# ------------------------------------------------------------ riepilogo
class Riepilogo(_Consultazione):
    nome = 'Riepilogo'
    sotto = "articoli attivi, valori di oggi"

    def __init__(self, app):
        super().__init__(app)
        self._dati, self._a_zero = None, 0
        self._salvando = self._controllando = False
        self._archiviati = tk.BooleanVar(self, False)
        self.bind('<Configure>', self._allarga)
        self.tela = tk.Canvas(self.centro, bg=BIANCO, highlightthickness=0, bd=0, width=1, height=1)
        self.tela.pack(fill='both', expand=True)
        self.tela.bind('<Configure>', lambda e: self._disegna())
        self._esporta = [Pulsante(self.tela, "Esporta", comando) for comando in (
            lambda: self._esporta_csv("Giacenze", 'inventario_giacenze', operazioni.righe_giacenze, self._archiviati.get()),
            lambda: self._esporta_csv("Storico", 'storico', operazioni.righe_storico),
            lambda: self._esporta_csv("Anomalie", 'report_anomalie', operazioni.righe_anomalie))]
        self._casella = Casella(self.tela, "Includi archiviati", self._archiviati, corpo=15)
        self.lato = tk.Canvas(self.laterale, bg=FONDO, highlightthickness=0, bd=0, width=1, height=1)
        self.lato.pack(fill='both', expand=True)
        self.lato.bind('<Configure>', lambda e: self._disegna_lato())
        self._comandi = [Pulsante(self.lato, testo, comando) for testo, comando in (
            ("Backup adesso", self._backup), ("Controlla aggiornamenti", self._controlla),
            ("Archivia articoli a zero", self._chiedi_archivia))]
        self.avviso = _Avviso(self.fascia, 560)

    def _colloca_avviso(self):
        self.avviso.place(x=px(X_CODICE), rely=0.5, anchor='w', width=px(560))

    def _allarga(self, evento):
        self.laterale.configure(width=max(px(DESTRA + MARGINE), min(px(520), evento.width - px(846))))

    def fuoco(self):
        # Qui non si scrive: una lettura non deve finire nel campo di un'altra pagina.
        self.focus_set()

    def stato(self):
        return dict(super().stato(), archiviati=self._archiviati.get())

    def riprendi(self, stato):
        super().riprendi(stato)
        self._archiviati.set(stato['archiviati'])

    def aggiorna(self):
        self._dati = self.app.leggi(operazioni.riepilogo)
        self._a_zero = self.app.leggi(operazioni.conta_a_zero, self._nel_carrello())
        self._disegna()
        self._disegna_lato()

    def _nel_carrello(self):
        return {riga.codice for riga in self.app.carrello.righe}

    def _disegna(self):
        if not self._dati:
            return
        tela, x0 = self.tela, px(MARGINE)
        tela.delete('all')
        w, h = tela.winfo_width(), tela.winfo_height()
        bassa, x1 = h < px(BASSA), w - px(MARGINE)
        colonne = (x0 + (x1 - x0) * 51 // 100, x0 + (x1 - x0) * 75 // 100, x1)

        y = px(24 if bassa else 34)
        tela.create_text(x0, y, text="Merce in giacenza", font=font(18, True), fill=INCHIOSTRO, anchor='w')
        for x, nome in zip(colonne, ("Negozio", "Box", "Totale")):
            tela.create_text(x, y, text=nome, font=font(15), fill=GRIGIO, anchor='e')
        y += px(18 if bassa else 24)
        alta = px(40 if bassa else 56)
        for nome, chiave, formato in (("Pezzi", 'pezzi', lambda n: f"{n:,}".replace(',', '.')),
                                      ("Valore d'acquisto", 'acquisto', euro), ("Valore di vendita", 'vendita', euro)):
            tela.create_line(x0, y, x1, y, fill=FILETTO)
            tela.create_text(x0, y + alta // 2, text=nome, font=font(17), fill=INCHIOSTRO, anchor='w')
            valori = self._dati[chiave]
            for x, valore in zip(colonne, valori + (sum(valori),)):
                tela.create_text(x, y + alta // 2, text=formato(valore), font=font(19, x == x1), fill=INCHIOSTRO, anchor='e')
            y += alta
        tela.create_line(x0, y, x1, y, fill=FILETTO)

        y += px(30 if bassa else 48)
        tela.create_text(x0, y, text="Esporta in CSV", font=font(18, True), fill=INCHIOSTRO, anchor='w')
        y += px(18 if bassa else 24)
        alta, largo, alto = px(50 if bassa else 64), px(130), px(40 if bassa else 44)
        for (nome, spiega), tasto in zip((("Giacenze", "Articoli con prezzi e quantità"),
                                          ("Storico", "Tutti i movimenti, con fornitore e bolla"),
                                          ("Anomalie", "Rettifiche di giacenza e modifiche agli articoli")), self._esporta):
            mezzo = y + alta // 2
            tela.create_line(x0, y, x1, y, fill=FILETTO)
            tela.create_text(x0, mezzo, text=nome, font=font(17), fill=INCHIOSTRO, anchor='w')
            tela.create_text(px(136), mezzo, text=spiega, font=font(15), fill=GRIGIO, anchor='w')
            tasto.place(x=x1 - largo, y=mezzo - alto // 2, width=largo, height=alto)
            if tasto is self._esporta[0]:
                self._casella.place(x=x1 - largo - px(20), y=mezzo, anchor='e')
            y += alta
        tela.create_line(x0, y, x1, y, fill=FILETTO)
        frase = FRASE_PIEDE
        if larghezza(frase, 12) > x1 - x0:
            frase = frase.replace("  ·  manutenzione", "\nmanutenzione")
        tela.create_text(x0, h - px(12), text=frase, font=font(12), fill=GRIGIO, anchor='sw')

    def _disegna_lato(self):
        tela, x = self.lato, px(MARGINE)
        tela.delete('all')
        fine = tela.winfo_width() - px(MARGINE)
        bassa = tela.winfo_height() < px(BASSA)
        a_zero = {0: "Nessun articolo è a zero", 1: "1 articolo senza pezzi né in Negozio né nel Box"}.get(
            self._a_zero, f"{self._a_zero} articoli senza pezzi né in Negozio né nel Box")
        sezioni = (("Backup", self.app.stato_backup, "Si ripete ogni 30 minuti e alla chiusura.", self.app.backup_fallito),
                   ("Aggiornamenti", self.app.stato_aggiornamento, "Controllo automatico a ogni avvio.", False),
                   ("Articoli a zero", a_zero, "Archiviandoli lo storico resta.", False))
        passo = min(px(162), (tela.winfo_height() + px(4)) // 3)
        for i, ((titolo, stato, spiega, problema), tasto) in enumerate(zip(sezioni, self._comandi)):
            y = i * passo
            if i:
                tela.create_line(x, y + px(0 if bassa else 14), fine, y + px(0 if bassa else 14), fill=FILETTO)
            tela.create_text(x, y + px(20 if bassa else 34), text=titolo, font=font(18, True), fill=INCHIOSTRO, anchor='w')
            y += px(34 if bassa else 52)
            # Uno stato lungo prende anche la riga della spiegazione.
            lungo = larghezza(stato, 16) > fine - x
            tela.create_text(x, y, text=accorcia(stato, 16, (fine - x) * 1.7), font=font(16), width=fine - x,
                             fill=ALLARME if problema else INCHIOSTRO, anchor='nw')
            if not lungo:
                tela.create_text(x, y + px(24), text=spiega, font=font(15), fill=GRIGIO, anchor='nw')
            tasto.place(x=x, y=y + px(50 if bassa else 58), width=px(250), height=px(44 if bassa else 48))
        backup, controlla, archivia = self._comandi
        backup.configura(attivo=not self._salvando)
        controlla.configura(attivo=not self._controllando and self.app.esito_aggiornamento is not None)
        archivia.configura(attivo=self._a_zero > 0)

    # -- azioni
    def _esporta_csv(self, nome, file, funzione, *argomenti):
        self.zitto()
        self.esporta_csv(nome, file, *self.app.leggi(funzione, *argomenti))

    def _backup(self):
        def finito(errore):
            self._salvando = False
            self._disegna_lato()
            if errore:
                self.errore("Backup non riuscito", str(errore))
            else:
                self.avvisa("Backup riuscito")
        self._salvando = True
        self.avvisa("Backup in corso")
        self._disegna_lato()
        self.app.backup_adesso(finito)
        self.fuoco()

    def _controlla(self):
        def finito(esito):
            self._controllando = False
            self._disegna_lato()
            if esito.stato == aggiornamento.DISPONIBILE:
                self.zitto()
                # Nel frattempo si può essere passati a vendere: lo stato resta scritto qui.
                if self.app.pagina is self and not self.app.bloccata:
                    FinestraAggiornamento(self.app, esito)
            elif esito.stato in (aggiornamento.AGGIORNATO, aggiornamento.AVANTI):
                self.avvisa(self.app.stato_aggiornamento)
            else:
                self.errore(self.app.stato_aggiornamento, esito.messaggio.split('\n\n')[-1])
        self._controllando = True
        self.avvisa("Controllo degli aggiornamenti in corso")
        self.app.controlla_aggiornamenti(finito)
        self._disegna_lato()
        self.fuoco()

    def _chiedi_archivia(self):
        self.zitto()
        conferma(self.app, "Archiviare gli articoli a zero?",
                 "Escono dall'elenco, ma i loro movimenti restano nello storico.",
                 [("Articoli da archiviare", str(self._a_zero), "quelli nel carrello non vengono toccati")],
                 "Non archiviare", "Archivia articoli a zero", self._archivia_a_zero, NEUTRO)

    def _archivia_a_zero(self):
        riuscito, quanti = self.scrivi(lambda cursore: operazioni.archivia_a_zero(cursore, self._nel_carrello()))
        if riuscito:
            self.app.dati_cambiati([])
            self.avvisa("Archiviato 1 articolo" if quanti == 1 else f"Archiviati {quanti} articoli")
        self.fuoco()
