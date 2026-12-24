"""Componenti dell'interfaccia: pulsanti, campi, liste, tabelle e finestre.

Regole comuni:
- le misure passate ai costruttori sono quelle del progetto: qui dentro diventano px();
- i componenti riempiono lo spazio che ricevono e si ridisegnano se cambia;
- i pulsanti rispondono a clic e barra spaziatrice, mai a Invio, che è il tasto
  mandato dal lettore di codici;
- un clic non sposta il cursore: il campo codice resta pronto per la lettura
  seguente. Ai pulsanti si arriva con Tab, e allora si vede un bordo più marcato;
- i metodi imposta() non chiamano la funzione di avviso, che serve solo per
  quello che fa l'operatore. Le funzioni di avviso di pulsanti, campi e scelte
  non ricevono argomenti; quelle di Lista e Tabella ricevono la chiave.
"""
import time
import tkinter as tk
from collections import namedtuple
from tkinter import ttk

from inventario import ValoreNonValido, parse_quantita

from . import stile
from .stile import (ALLARME, BIANCO, BORDO, BORDO_CAMPO, BORDO_TENUE, FILETTO, FILETTO_LISTA, GRIGIO, INCHIOSTRO,
                    SELEZIONE, SPENTO, SPENTO_CAMPO, SPENTO_SCELTO, SPENTO_TESTO, accorcia, font, larghezza as misura,
                    mescola, px, scuro, segno, tondo)

MARGINE = 24
TROPPO_PRESTO = 0.6         # secondi: prima nessuno può aver letto una domanda


class Calma:
    """Riconosce i clic a raffica: una domanda si apre sotto il mouse e il secondo clic di un
    doppio clic non è una risposta. Ogni clic troppo vicino al precedente fa ripartire l'attesa."""

    def __init__(self):
        self._ultimo = time.monotonic()

    def passata(self):
        prima, self._ultimo = self._ultimo, time.monotonic()
        return self._ultimo - prima > TROPPO_PRESTO


def etichetta(p, testo, n=16, grassetto=False, colore=INCHIOSTRO, **opzioni):
    """Testo semplice sul fondo del contenitore."""
    opzioni.setdefault('justify', 'left')
    return tk.Label(p, text=testo, font=font(n, grassetto), fg=colore, bg=p['bg'], bd=0, padx=0, pady=0, **opzioni)


def _adatta(testo, n, spazio, grassetto=False):
    """(testo, misura) che stanno nello spazio: prima si riduce il carattere, poi si taglia."""
    while n > 13 and misura(testo, n, grassetto) > spazio:
        n -= 1
    return accorcia(testo, n, spazio, grassetto), n


def _tinta(colore, sopra, premuto):
    """Il colore di un pulsante che reagisce al mouse."""
    if not (sopra or premuto):
        return colore
    if scuro(colore):
        return mescola(colore, BIANCO, 0.24 if premuto else 0.12)
    return mescola(colore, INCHIOSTRO, 0.16 if premuto else 0.06)


def _rotella(componente, scorri):
    """Chiama scorri(-1 o 1) a ogni scatto della rotella, su X11 e altrove."""
    def gira(verso):
        scorri(verso)
        return 'break'
    componente.bind('<Button-4>', lambda e: gira(-1))
    componente.bind('<Button-5>', lambda e: gira(1))
    componente.bind('<MouseWheel>', lambda e: gira(-1 if e.delta > 0 else 1))


# ------------------------------------------------------------ basi
class _Tela(tk.Canvas):
    """Canvas che si ridisegna, una volta sola per giro, quando cambia misura o stato."""

    def __init__(self, p, larghezza, altezza):
        super().__init__(p, width=px(larghezza), height=px(altezza), bg=p['bg'], highlightthickness=0, bd=0, takefocus=0)
        self._prenotato = None
        self.bind('<Configure>', lambda e: self._aggiorna())

    def _aggiorna(self):
        if not self._prenotato:
            self._prenotato = self.after_idle(self._ridisegna)

    def _ridisegna(self):
        self._prenotato = None
        self.delete('disegno')
        self._disegna(self.winfo_width(), self.winfo_height())

    def destroy(self):
        if self._prenotato:
            self.after_cancel(self._prenotato)
            self._prenotato = None
        super().destroy()


class _Zone(_Tela):
    """Tela con zone cliccabili: nome -> (x0, y0, x1, y1) in self._zone.

    Il clic vale solo se comincia e finisce sulla stessa zona. La barra
    spaziatrice agisce sulla zona indicata da self._zona_tasto, se c'è.
    """
    _zona_tasto = None

    def __init__(self, p, larghezza, altezza):
        super().__init__(p, larghezza, altezza)
        self._zone = {}
        self._sopra = self._premuta = None
        self._attivo, self._fuoco, self._spazio = True, False, False
        self.bind('<Motion>', self._muovi)
        self.bind('<Enter>', self._muovi)
        self.bind('<Leave>', lambda e: self._passa_su(None))
        self.bind('<ButtonPress-1>', self._premi)
        self.bind('<ButtonRelease-1>', self._rilascia)
        self.bind('<FocusIn>', lambda e: self._cambia_fuoco(True))
        self.bind('<FocusOut>', lambda e: self._cambia_fuoco(False))
        if self._zona_tasto:
            self.configure(takefocus=1)
            self.bind('<KeyPress-space>', lambda e: self._barra_spaziatrice(True))
            self.bind('<KeyRelease-space>', lambda e: self._barra_spaziatrice(False))

    def attivo(self, si):
        self._attivo = bool(si)
        if not si:
            self._sopra = self._premuta = None
            self._spazio = False
            self.configure(cursor='')
        if self._zona_tasto:
            self.configure(takefocus=int(self._attivo))
        self._aggiorna()

    def _trova(self, x, y):
        if self._attivo:
            for nome, (x0, y0, x1, y1) in self._zone.items():
                if x0 <= x < x1 and y0 <= y < y1:
                    return nome
        return None

    def _muovi(self, e):
        self._passa_su(self._trova(e.x, e.y))

    def _passa_su(self, nome):
        if nome != self._sopra:
            prima, self._sopra = self._sopra, nome
            self.configure(cursor='' if nome is None else 'hand2')
            self._ravviva(prima)
            self._ravviva(nome)

    def _premi(self, e):
        self._premuta = self._trova(e.x, e.y)
        self._ravviva(self._premuta)

    def _rilascia(self, e):
        premuta, self._premuta = self._premuta, None
        self._ravviva(premuta)
        if premuta is not None and self._trova(e.x, e.y) == premuta:
            self._tocca(premuta)            # per ultimo: può distruggere il componente

    def _barra_spaziatrice(self, giu):
        era_giu, self._spazio = self._spazio, giu and self._attivo
        self._aggiorna()
        # Al rilascio, e solo se premuta qui: chi si apre dopo non riceve lo stesso tasto.
        if era_giu and not giu and self._attivo:
            self._tocca(self._zona_tasto)
        return 'break'

    def _cambia_fuoco(self, si):
        self._fuoco, self._spazio = si, False
        self._aggiorna()

    def _ravviva(self, nome):
        """Ridisegna una zona che ha cambiato aspetto."""
        if nome is not None:
            self._aggiorna()

    def _premuto(self, nome):
        return self._premuta == nome == self._sopra or (self._spazio and nome == self._zona_tasto)

    def _tocca(self, nome):
        raise NotImplementedError


# ------------------------------------------------------------ pulsanti e scelte
class Pulsante(_Zone):
    """tipo: 'primario' (scuro), 'lavoro' (nel colore di `colori`), 'secondario'
    (bianco con bordo) o 'discreto' (solo contorno). Senza larghezza segue il testo.
    Con tacca=True porta la tacca rossa della scorta bassa.
    """
    _zona_tasto = 'tutto'

    def __init__(self, p, testo, comando, tipo='secondario', larghezza=None, altezza=48, corpo=16, colori=None,
                 tacca=False):
        super().__init__(p, larghezza or 0, altezza)
        if not larghezza:
            self.configure(width=misura(testo, corpo, True) + px(64 if tacca else 40))
        self._testo, self._comando, self._tipo = testo, comando, tipo
        self._corpo, self._colori, self._tacca = corpo, colori, tacca
        self._pieno = self._testo_colore = None

    def configura(self, **cambi):
        """testo, attivo, pieno e testo_colore. Un colore `pieno` mette il pulsante in
        evidenza (scelta attiva, sconto presente); None lo riporta all'aspetto del suo tipo."""
        if 'attivo' in cambi:
            self.attivo(cambi.pop('attivo'))
        for nome, valore in cambi.items():
            if nome not in ('testo', 'pieno', 'testo_colore'):
                raise TypeError(nome)
            setattr(self, '_' + nome, valore)
        self._aggiorna()

    def _tocca(self, nome):
        self._comando()

    def _colori_ora(self):
        """(riempimento, testo, bordo, grassetto)"""
        if not self._attivo:
            if self._pieno:
                return SPENTO_SCELTO, INCHIOSTRO, None, True
            return SPENTO, SPENTO_TESTO, None, self._tipo in ('primario', 'lavoro')
        if self._pieno:
            bordo = self._colori.pieno if self._colori else mescola(self._pieno, INCHIOSTRO, 0.6)
            return self._pieno, BIANCO if scuro(self._pieno) else INCHIOSTRO, bordo, True
        if self._tipo == 'primario':
            return INCHIOSTRO, BIANCO, None, True
        if self._tipo == 'lavoro':
            return self._colori.pieno, self._colori.testo, None, True
        return self['bg'] if self._tipo == 'discreto' else BIANCO, INCHIOSTRO, BORDO, False

    def _disegna(self, w, h):
        self._zone = {'tutto': (0, 0, w, h)}
        riempi, colore, bordo, grassetto = self._colori_ora()
        colore = self._testo_colore if self._testo_colore and self._attivo else colore
        riempi = _tinta(riempi, self._sopra, self._premuto('tutto'))
        fuoco = self._fuoco and self._attivo
        if fuoco and (not bordo or scuro(riempi)):      # sullo scuro il bordo si vede solo dentro
            tondo(self, 0, 0, w, h, riempi, tag='disegno')
            d = px(3)
            tondo(self, d, d, w - 2*d, h - 2*d, riempi, colore, 3, 2, tag='disegno')
        else:
            tondo(self, 0, 0, w, h, riempi, INCHIOSTRO if fuoco else bordo, spessore=3 if fuoco else 1, tag='disegno')
        segnato = px(24) if self._tacca else 0
        testo, corpo = _adatta(self._testo, self._corpo, w - px(12) - segnato, grassetto)
        x = (w - misura(testo, corpo, grassetto) - segnato) // 2
        if segnato:
            self.create_rectangle(x, h//2 - px(7), x + px(5), h//2 + px(7), fill=ALLARME, outline='', tags='disegno')
        self.create_text(x + segnato, h // 2, text=testo, font=font(corpo, grassetto), fill=colore, anchor='w', tags='disegno')


class Scelta(_Zone):
    """Due o più alternative affiancate. Con `colori` prende quelli della fascia.
    Da tastiera: frecce, oppure barra spaziatrice per passare alla successiva."""
    _zona_tasto = 'seguente'

    def __init__(self, p, voci, su_cambio=None, indice=0, larghezza=356, altezza=56, corpo=15, colori=None):
        super().__init__(p, larghezza, altezza)
        self._voci, self._su_cambio, self._indice, self._corpo = list(voci), su_cambio, indice, corpo
        self._chiaro, self._forte = (colori.pieno, colori.testo) if colori else (BIANCO, INCHIOSTRO)
        self.bind('<Left>', lambda e: self._scegli(self._indice - 1))
        self.bind('<Right>', lambda e: self._scegli(self._indice + 1))

    @property
    def indice(self):
        return self._indice

    def imposta(self, i):
        self._indice = i
        self._aggiorna()

    def _tocca(self, nome):
        self._scegli((self._indice + 1) % len(self._voci) if nome == 'seguente' else nome)

    def _scegli(self, i):
        if self._attivo and 0 <= i < len(self._voci) and i != self._indice:
            self.imposta(i)
            if self._su_cambio:
                self._su_cambio()

    def _disegna(self, w, h):
        chiaro, forte = self._chiaro, self._forte
        if not self._attivo:
            forte = SPENTO_CAMPO if scuro(chiaro) else SPENTO_SCELTO
        tondo(self, 0, 0, w, h, chiaro, forte, spessore=2, tag='disegno')
        self._zone = {}
        for i, voce in enumerate(self._voci):
            x0, x1 = w * i // len(self._voci), w * (i + 1) // len(self._voci)
            self._zone[i] = (x0, 0, x1, h)
            scelta = i == self._indice
            if scelta:
                tondo(self, x0, 0, x1 - x0, h, forte, tag='disegno')
                if self._fuoco and self._attivo:
                    d = px(4)
                    tondo(self, x0 + d, d, x1 - x0 - 2*d, h - 2*d, forte, chiaro, 3, 2, tag='disegno')
            elif self._sopra == i:
                d = px(2)
                tondo(self, x0 + d, d, x1 - x0 - 2*d, h - 2*d, _tinta(chiaro, True, self._premuto(i)), raggio=3, tag='disegno')
            if scelta:
                colore = chiaro if self._attivo or scuro(chiaro) else INCHIOSTRO
            else:
                colore = forte if self._attivo or scuro(chiaro) else SPENTO_TESTO
            testo, corpo = _adatta(voce, self._corpo, x1 - x0 - px(12), scelta)
            self.create_text((x0 + x1) // 2, h // 2, text=testo, font=font(corpo, scelta), fill=colore, tags='disegno')


class _Voce(_Zone):
    """Base di Opzione e Casella: un segno e il suo testo, legati a una variabile di Tk."""
    _zona_tasto = 'tutto'
    _rientro = 36

    def __init__(self, p, testo, variabile, comando, corpo):
        super().__init__(p, 0, 36)
        self.configure(width=px(self._rientro + 8) + misura(testo, corpo, True))
        self._testo, self._variabile, self._comando, self._corpo = testo, variabile, comando, corpo
        self._traccia = variabile.trace_add('write', lambda *_: self._aggiorna())

    def destroy(self):
        if self._traccia:
            self._variabile.trace_remove('write', self._traccia)
            self._traccia = None
        super().destroy()

    def _tocca(self, nome):
        self._cambia()
        if self._comando:
            self._comando()

    def _disegna(self, w, h):
        self._zone = {'tutto': (0, 0, w, h)}
        scelta, lato = self._scelta(), px(26)
        self._disegna_segno(scelta, (h - lato) // 2, lato, _tinta(BIANCO, self._sopra, self._premuto('tutto')))
        x = px(self._rientro)
        grassetto = scelta and self._grassetto
        if self._fuoco and self._attivo:
            tondo(self, x - px(6), px(2), misura(self._testo, self._corpo, grassetto) + px(12), h - 2*px(2),
                  self['bg'], INCHIOSTRO, 4, 2, tag='disegno')
        self.create_text(x, h // 2, text=self._testo, font=font(self._corpo, grassetto), anchor='w', tags='disegno',
                         fill=INCHIOSTRO if self._attivo else SPENTO_TESTO)


class Opzione(_Voce):
    """Scelta rotonda: attiva quando `variabile` contiene `valore`."""
    _grassetto = True

    def __init__(self, p, testo, variabile, valore, comando=None, corpo=16):
        self._valore = valore
        super().__init__(p, testo, variabile, comando, corpo)

    def _scelta(self):
        return self._variabile.get() == self._valore

    def _cambia(self):
        self._variabile.set(self._valore)

    def _disegna_segno(self, scelta, y, lato, riempi):
        forte = INCHIOSTRO if self._attivo else SPENTO_SCELTO
        tondo(self, 0, y, lato, lato, riempi, forte if scelta else BORDO_CAMPO if self._attivo else SPENTO_SCELTO,
              13, 2 if scelta else 1, tag='disegno')
        if scelta:
            d = px(7)
            tondo(self, d, y + d, lato - 2*d, lato - 2*d, forte, raggio=13, tag='disegno')


class Casella(_Voce):
    """Casella quadrata legata a una BooleanVar."""
    _grassetto, _rientro = False, 38

    def __init__(self, p, testo, variabile, comando=None, corpo=16):
        super().__init__(p, testo, variabile, comando, corpo)

    def _scelta(self):
        return bool(self._variabile.get())

    def _cambia(self):
        self._variabile.set(not self._variabile.get())

    def _disegna_segno(self, scelta, y, lato, riempi):
        if scelta:
            tondo(self, 0, y, lato, lato, INCHIOSTRO if self._attivo else SPENTO_SCELTO, raggio=4, tag='disegno')
            segno(self, 'spunta', 0, y, lato, BIANCO, tag='disegno')
        else:
            tondo(self, 0, y, lato, lato, riempi, BORDO_CAMPO if self._attivo else SPENTO_SCELTO, 4, tag='disegno')


# ------------------------------------------------------------ campi
def _entrata(p, variabile, corpo, grassetto=False, **opzioni):
    return tk.Entry(p, textvariable=variabile, font=font(corpo, grassetto), bd=0, relief='flat', bg=BIANCO, fg=INCHIOSTRO,
                    highlightthickness=0, insertwidth=max(2, px(2)), insertbackground=INCHIOSTRO,
                    disabledbackground=SPENTO_CAMPO, disabledforeground=GRIGIO,
                    selectbackground=INCHIOSTRO, selectforeground=BIANCO, **opzioni)


class _ConEntrata(_Zone):
    """Base di Campo e Quantita: cornice disegnata con dentro un tk.Entry vero (self.entry)."""

    def __init__(self, p, larghezza, altezza, corpo, su_invio, su_modifica=None, **opzioni):
        super().__init__(p, larghezza, altezza)
        self._su_invio, self._su_modifica, self._imposto = su_invio, su_modifica, False
        self._var = tk.StringVar(self)
        self._var.trace_add('write', self._modificato)
        self.entry = _entrata(self, self._var, corpo, **opzioni)
        self._riquadro = self.create_window(0, 0, window=self.entry, anchor='w')
        for tasto in ('<Return>', '<KP_Enter>'):
            self.entry.bind(tasto, self._invio)
        self.entry.bind('<FocusIn>', lambda e: self._cambia_fuoco(True))
        self.entry.bind('<FocusOut>', lambda e: self._cambia_fuoco(False))

    @property
    def valore(self):
        return self._var.get()

    def imposta(self, testo):
        self._imposto = True
        self._var.set(testo)
        self._imposto = False
        self.entry.icursor('end')
        self.entry.xview_moveto(1)

    def fuoco(self):
        self.entry.focus_set()

    def attivo(self, si):
        super().attivo(si)
        self.entry.configure(state='normal' if si else 'disabled')

    def _modificato(self, *_):
        if self._su_modifica and not self._imposto:
            self._su_modifica()

    def _invio(self, e):
        # Da spento l'Invio prosegue: la pagina deve accorgersi della lettura persa.
        if self._su_invio and self._attivo:
            self._su_invio()
            return 'break'


class Campo(_ConEntrata):
    """Campo di testo. su_modifica parte a ogni cambiamento fatto dall'operatore."""

    def __init__(self, p, larghezza, altezza=56, corpo=26, su_invio=None, su_modifica=None):
        super().__init__(p, larghezza, altezza, corpo, su_invio, su_modifica)
        self._errore, self._segnaposto = False, ''
        self.bind('<ButtonPress-1>', lambda e: self._attivo and self.fuoco())

    def errore(self, si):
        self._errore = bool(si)
        self._aggiorna()

    def attivo(self, si, segnaposto=''):
        """Da spento può mostrare un segnaposto; il valore scritto resta e ricompare."""
        self._segnaposto = '' if si else segnaposto
        super().attivo(si)

    def _disegna(self, w, h):
        if self._errore:
            bordo, spesso = ALLARME, 3
        elif self._fuoco and self._attivo:
            bordo, spesso = INCHIOSTRO, 3
        else:
            bordo, spesso = BORDO_CAMPO, 1
        tondo(self, 0, 0, w, h, BIANCO if self._attivo else SPENTO_CAMPO, bordo, spessore=spesso, tag='disegno')
        self.coords(self._riquadro, px(14), h // 2)
        self.itemconfigure(self._riquadro, width=max(1, w - px(28)), height=max(1, h - px(12)),
                           state='hidden' if self._segnaposto else 'normal')
        if self._segnaposto:
            self.create_text(px(15), h // 2, text=accorcia(self._segnaposto, 17, w - px(28)), font=font(17), fill=GRIGIO,
                             anchor='w', tags='disegno')


class Quantita(_ConEntrata):
    """Numero di pezzi con − e +. Invio chiama su_invio, di solito per tornare al codice."""

    def __init__(self, p, su_invio=None, larghezza=184, altezza=56):
        super().__init__(p, larghezza, altezza, 26, su_invio, grassetto=True, justify='center', exportselection=False)
        self.entry.bind('<FocusIn>', lambda e: self.entry.select_range(0, 'end'), add='+')
        self.azzera()

    def leggi(self):
        return parse_quantita(self.valore, 'quantità', minimo=1, massimo=9999)

    def azzera(self):
        self.imposta('1')

    def _modificato(self, *_):
        lungo = len(self.valore) > 3
        self.entry.configure(font=font(21 if lungo else 26, True))

    def _tocca(self, nome):
        try:
            pezzi = self.leggi() + (1 if nome == '+' else -1)
        except ValoreNonValido:
            pezzi = 1
        self.imposta(str(max(1, min(pezzi, 9999))))
        if self._fuoco:
            self.entry.select_range(0, 'end')

    def _disegna(self, w, h):
        lato, fuoco = px(56), self._fuoco and self._attivo
        tondo(self, 0, 0, w, h, BIANCO if self._attivo else SPENTO_CAMPO, INCHIOSTRO if fuoco else BORDO_CAMPO,
              spessore=3 if fuoco else 1, tag='disegno')
        self._zone = {'−': (0, 0, lato, h), '+': (w - lato, 0, w, h)}
        d = px(3)
        for nome, (x0, _, x1, _) in self._zone.items():
            if self._sopra == nome:
                tondo(self, x0 + d, d, x1 - x0 - 2*d, h - 2*d, _tinta(BIANCO, True, self._premuto(nome)), raggio=3, tag='disegno')
            self.create_text((x0 + x1) // 2, h // 2 - px(1), text=nome, font=font(26),
                             fill=INCHIOSTRO if self._attivo else BORDO, tags='disegno')
        for x in (lato, w - lato):
            self.create_line(x, px(3) if fuoco else 1, x, h - (px(3) if fuoco else 1), fill='#9AA39F', tags='disegno')
        self.coords(self._riquadro, lato + px(3), h // 2)
        self.itemconfigure(self._riquadro, width=max(1, w - 2*lato - 2*px(3)), height=max(1, h - px(12)))


# ------------------------------------------------------------ scorrimento, liste e tabelle
class _Barra(_Tela):
    """Barra di scorrimento sottile. Se tutto è già visibile non disegna niente."""
    LARGA = 14

    def __init__(self, p, su_scorri):
        super().__init__(p, self.LARGA, 0)
        self._su_scorri, self._da, self._a, self._presa = su_scorri, 0.0, 1.0, None
        self.bind('<ButtonPress-1>', self._premi)
        self.bind('<B1-Motion>', self._trascina)
        self.bind('<ButtonRelease-1>', lambda e: self._lascia())

    @property
    def serve(self):
        return self._a - self._da < 0.9999

    def set(self, da, a):
        da, a = float(da), float(a)
        if (da, a) != (self._da, self._a):
            self._da, self._a = da, a
            self._aggiorna()

    def _pollice(self):
        """(inizio, lunghezza) in pixel."""
        h, visibile = self.winfo_height(), self._a - self._da
        lungo = min(h, max(px(36), int(h * visibile)))
        return int((h - lungo) * self._da / (1 - visibile)), lungo

    def _disegna(self, w, h):
        if self.serve:
            y, lungo = self._pollice()
            self.create_rectangle(px(3), y, px(10), y + lungo, fill=BORDO if self._presa is not None else BORDO_TENUE,
                                  outline='', tags='disegno')

    def _premi(self, e):
        if not self.serve:
            return
        y, lungo = self._pollice()
        if y <= e.y < y + lungo:
            self._presa = e.y - y
            self._aggiorna()
        else:                               # fuori dal pollice: una pagina alla volta
            pagina = self._a - self._da
            self._su_scorri(max(0.0, min(1 - pagina, self._da + (pagina if e.y > y else -pagina))))

    def _trascina(self, e):
        if self._presa is not None and self.serve:
            corsa = self.winfo_height() - self._pollice()[1]
            if corsa > 0:
                visibile = self._a - self._da
                self._su_scorri(max(0.0, min(1.0, (e.y - self._presa) / corsa)) * (1 - visibile))

    def _lascia(self):
        self._presa = None
        self._aggiorna()


Colonna = namedtuple('Colonna', 'chiave titolo posizione ancora dimensione peso colore',
                     defaults=('w', 15, 'normal', INCHIOSTRO))
Azione = namedtuple('Azione', 'nome testo posizione larghezza comando altezza tenue', defaults=(32, False))
Cella = namedtuple('Cella', 'testo sotto barrato colore segno', defaults=('', False, None, None))
Riga = namedtuple('Riga', 'chiave celle azioni sfondo spenta', defaults=({}, None, False))


class Lista(_Zone):
    """Elenco disegnato su un solo Canvas: si disegnano solo le righe visibili.

    colonne: Colonna(chiave, titolo, posizione, ancora='w', dimensione=15, peso='normal', colore)
        Va bene anche una tupla. posizione è in misure di progetto, dal bordo
        sinistro; se negativa, dal bordo destro. ancora ('w', 'center', 'e') dice
        quale punto del testo sta lì. I testi 'w' si accorciano prima di toccare
        quello che segue. Il titolo della prima colonna fa da titolo dell'elenco.
    azioni: Azione(nome, testo, posizione, larghezza, comando, altezza=32, tenue=False)
        Un pulsante su ogni riga. posizione come sopra: se negativa indica il bordo
        destro del pulsante, altrimenti il sinistro. comando(chiave) al clic.
    mostra(righe): Riga(chiave, celle, azioni={}, sfondo=None, spenta=False)
        chiave   qualsiasi valore, diverso per ogni riga: torna com'è a comando e selezionata
        celle    {chiave colonna: testo oppure Cella(testo, sotto='', barrato=False,
                 colore=None, segno=None)}. sotto è la seconda riga, piccola e grigia,
                 barrata se barrato; segno è il colore del quadratino prima del testo
        azioni   solo le differenze: {nome: None nascosta | False spenta | 'testo'
                 | ('testo', colore di fondo)}. Il bordo del pulsante colorato
                 viene da `colori`
        sfondo   colore della riga; spenta la scrive in grigio

    Con selezionabile=True un clic sceglie la riga e, arrivando con Tab, anche le
    frecce; su_selezione(chiave) avvisa di quello che sceglie l'operatore.
    """

    _filetti = True

    def __init__(self, p, colonne, azioni=(), altezza_riga=40, testata=44, larghezza=300, altezza=100,
                 selezionabile=False, su_selezione=None, colori=None):
        super().__init__(p, larghezza, altezza)
        self.configure(bg=BIANCO)
        self._colonne = [Colonna(*c) for c in colonne]
        self._azioni = [Azione(*a) for a in azioni]
        self._alta, self._testata, self._colori = px(altezza_riga), px(testata), colori
        self._su_selezione = su_selezione
        self._righe, self._scorsa, self.selezionata, self._aspetto = [], 0, None, {}
        self._barra = _Barra(self, self._vai_a)
        _rotella(self, lambda verso: self._scorri(verso * 2 * self._alta))
        _rotella(self._barra, lambda verso: self._scorri(verso * 2 * self._alta))
        self._selezionabile = selezionabile
        if selezionabile:
            self.configure(takefocus=1)
            for tasto, passo in (('<Up>', -1), ('<Down>', 1), ('<Prior>', -8), ('<Next>', 8)):
                self.bind(tasto, lambda e, passo=passo: self._sposta_selezione(passo))

    # -- dati
    def mostra(self, righe):
        """Sostituisce le righe. Selezione e scorrimento restano, ma se in cima c'è una
        riga nuova si torna all'inizio, perché si veda."""
        prima = self._righe[0].chiave if self._righe else None
        self._righe = [Riga(*r) for r in righe]
        if not self._righe or self._righe[0].chiave != prima:
            self._scorsa = 0
        if self._indice(self.selezionata) is None:
            self.selezionata = None
        self._aggiorna()

    def seleziona(self, chiave):
        self.selezionata = chiave if self._indice(chiave) is not None else None
        i = self._indice(self.selezionata)
        if i is not None and self.winfo_height() > 1:
            visibile = self.winfo_height() - self._testata
            self._scorsa = max(min(self._scorsa, i * self._alta), (i + 1) * self._alta - visibile)
        self._aggiorna()

    @property
    def altezza_piena(self):
        """Pixel dello schermo che servono per vedere tutte le righe senza scorrere."""
        return self._testata + len(self._righe) * self._alta + 1

    def _indice(self, chiave):
        return next((i for i, r in enumerate(self._righe) if r.chiave == chiave), None)

    # -- scorrimento e selezione
    def _scorri(self, pixel):
        self._scorsa += pixel               # i limiti li rimette _disegna
        self._ridisegna_subito()

    def _vai_a(self, frazione):
        self._scorsa = int(round(frazione * len(self._righe) * self._alta))
        self._ridisegna_subito()

    def _ridisegna_subito(self):
        self._sopra = None                  # sotto il mouse ora c'è un'altra riga
        self._limita(self.winfo_height())
        self._aggiorna()

    def _limita(self, h):
        self._scorsa = max(0, min(self._scorsa, len(self._righe) * self._alta - (h - self._testata)))

    def _riga_a(self, y):
        i = (y - self._testata + self._scorsa) // self._alta
        return self._righe[i] if y >= self._testata and 0 <= i < len(self._righe) else None

    def _premi(self, e):
        super()._premi(e)
        riga = self._riga_a(e.y)
        if self._selezionabile and self._attivo and self._premuta is None and riga:
            self._scegli(riga.chiave)

    def _sposta_selezione(self, passo):
        if self._attivo and self._righe:
            i = self._indice(self.selezionata)
            i = 0 if i is None else max(0, min(len(self._righe) - 1, i + passo))
            self._scegli(self._righe[i].chiave)
        return 'break'

    def _scegli(self, chiave):
        cambiata = chiave != self.selezionata
        self.seleziona(chiave)
        if cambiata and self._su_selezione:
            self._su_selezione(chiave)

    def _tocca(self, zona):
        chiave, nome = zona
        azione = next(a for a in self._azioni if a.nome == nome)
        if self._indice(chiave) is not None:
            azione.comando(chiave)

    # -- disegno
    def _x(self, posizione, w):
        return px(posizione) if posizione >= 0 else w - px(-posizione)

    def _disegna(self, w, h):
        self._limita(h)
        self._zone, self._aspetto = {}, {}
        primo = self._scorsa // self._alta
        for i in range(primo, min(len(self._righe), (self._scorsa + h - self._testata) // self._alta + 1)):
            self._disegna_riga(self._righe[i], self._testata + i * self._alta - self._scorsa, w)
        if self._testata:
            self._disegna_testata(w)
        totale, visibile = len(self._righe) * self._alta, h - self._testata
        if totale > visibile > 0:
            self._barra.set(self._scorsa / totale, (self._scorsa + visibile) / totale)
            self._barra.place(relx=1, x=0, y=self._testata + 1, anchor='ne', height=visibile - 1)
        else:
            self._barra.place_forget()

    def _disegna_testata(self, w):
        tag, y = ('disegno', 'testata'), self._testata
        self.create_rectangle(0, 0, w, y, fill=BIANCO, outline='', tags=tag)
        for i, c in enumerate(self._colonne):
            if c.titolo:
                self.create_text(self._x(c.posizione, w), y // 2 + px(1), text=c.titolo, font=font(14 if i else 16, not i),
                                 fill=GRIGIO if i else INCHIOSTRO, anchor=c.ancora, tags=tag)
        self.create_line(0, y, w, y, fill=FILETTO, tags=tag)

    def _disegna_riga(self, riga, y, w):
        alta, mezzo, margine = self._alta, y + self._alta // 2, px(MARGINE)
        scelta = self._selezionabile and riga.chiave == self.selezionata
        sfondo = SELEZIONE if scelta else riga.sfondo or BIANCO
        if sfondo != BIANCO:
            self.create_rectangle(0, y, w, y + alta, fill=sfondo, outline='', tags='disegno')
        if self._filetti:
            self.create_line(margine, y + alta, w - margine, y + alta, fill=FILETTO_LISTA, tags='disegno')
        if scelta and self._fuoco:
            sp = px(2)
            self.create_rectangle(sp // 2, y + sp // 2 + 1, w - sp // 2 - 1, y + alta - sp // 2, outline=INCHIOSTRO, width=sp,
                                  tags='disegno')
        ostacoli = [w - margine]
        for a in self._azioni:
            x = self._disegna_azione(riga, a, w, mezzo, sfondo)
            if x is not None:
                ostacoli.append(x)
        celle = []
        for c in self._colonne:
            cella = riga.celle.get(c.chiave, '')
            cella = cella if isinstance(cella, Cella) else Cella(str(cella))
            x, largo = self._x(c.posizione, w), 0
            if c.ancora != 'w':
                largo = max(misura(cella.testo, c.dimensione, c.peso == 'bold'), misura(cella.sotto, 14))
            if cella.testo or cella.sotto:
                ostacoli.append(x - (largo if c.ancora == 'e' else largo // 2))
            celle.append((c, cella, x))
        for c, cella, x in celle:
            self._disegna_cella(riga, c, cella, x, mezzo, min([o for o in ostacoli if o > x] or [w]) - x - px(10))

    def _disegna_cella(self, riga, c, cella, x, mezzo, spazio):
        if not (cella.testo or cella.sotto):
            return
        testo, sotto, grassetto = cella.testo, cella.sotto, c.peso == 'bold'
        if cella.segno:
            d = px(5)
            self.create_rectangle(x, mezzo - d, x + 2*d, mezzo + d, fill=BORDO_TENUE if riga.spenta else cella.segno,
                                  outline='', tags='disegno')
            x, spazio = x + px(20), spazio - px(20)
        if c.ancora == 'w':
            testo = accorcia(testo, c.dimensione, spazio, grassetto)
            sotto = accorcia(sotto, 15, spazio)
        colore = SPENTO_TESTO if riga.spenta else cella.colore or c.colore
        self.create_text(x, mezzo - (px(10) if sotto else 0), text=testo, font=font(c.dimensione, grassetto), fill=colore,
                         anchor=c.ancora, tags='disegno')
        if sotto:
            self.create_text(x, mezzo + px(13), text=sotto, font=font(14 if cella.barrato else 15, barrato=cella.barrato),
                             fill=SPENTO_TESTO if riga.spenta else GRIGIO, anchor=c.ancora, tags='disegno')

    def _disegna_azione(self, riga, a, w, mezzo, sfondo):
        """Prepara e disegna un pulsante di riga. Restituisce il suo bordo sinistro, se si vede."""
        come = riga.azioni.get(a.nome, a.testo)
        if come is None:
            return None
        attiva = self._attivo and come is not False
        testo, pieno = come if isinstance(come, tuple) else (a.testo if come is False else come, None)
        largo, alto, x = px(a.larghezza), px(a.altezza), self._x(a.posizione, w)
        x -= largo if a.posizione < 0 else 0
        y, zona = mezzo - alto // 2, (riga.chiave, a.nome)
        self._aspetto[zona] = ('azione%d' % len(self._aspetto), x, y, largo, alto, testo, pieno, a.tenue, attiva, sfondo)
        # La testata copre le righe che le passano sotto: lì non si deve poter premere.
        if attiva and y + alto > self._testata:
            self._zone[zona] = (x, max(y, self._testata), x + largo, y + alto)
        self._dipingi_azione(zona)
        return x

    def _dipingi_azione(self, zona):
        nome, x, y, w, h, testo, pieno, tenue, attiva, sfondo = self._aspetto[zona]
        tag = ('disegno', nome)
        if not attiva:
            riempi, colore, bordo = SPENTO, SPENTO_TESTO, None
        elif pieno:
            riempi, colore = pieno, BIANCO if scuro(pieno) else INCHIOSTRO
            bordo = self._colori.pieno if self._colori else mescola(pieno, INCHIOSTRO, 0.6)
        else:
            riempi, colore, bordo = (sfondo, GRIGIO, BORDO_TENUE) if tenue else (BIANCO, INCHIOSTRO, BORDO)
        riempi = _tinta(riempi, self._sopra == zona, self._premuto(zona)) if attiva else riempi
        tondo(self, x, y, w, h, riempi, bordo, 4, tag=tag)
        testo, corpo = _adatta(testo, 18 if len(testo) == 1 else 15, w - px(8), bool(pieno))
        self.create_text(x + w // 2, y + h // 2, text=testo, font=font(corpo, bool(pieno)), fill=colore, tags=tag)

    def _ravviva(self, zona):
        # Al passaggio del mouse cambia un pulsante solo: niente ridisegno di tutto l'elenco.
        if zona in self._aspetto and not self._prenotato:
            self.delete(self._aspetto[zona][0])
            self._dipingi_azione(zona)
            if self._testata:
                self.tag_raise('testata')


class Tabella(tk.Frame):
    """Tabella con scorrimento, basata su ttk.Treeview (self.albero).

    colonne: (chiave, titolo, larghezza, ancora). La colonna `elastica` (la prima, se non
    indicata) prende lo spazio che avanza o che manca.
    mostra(righe): (chiave, valori) oppure (chiave, valori, tacca rossa sì o no).
    su_selezione(chiave o None), su_doppio_clic(chiave), su_tasto_destro(chiave, evento).

    Tk trasforma i testi che sembrano numeri ('0001' diventa 1): qui non si rilegge
    mai niente dalla tabella, le chiavi si ritrovano per posizione.
    """

    def __init__(self, p, colonne, su_selezione=None, su_doppio_clic=None, su_tasto_destro=None, altezza_riga=29, corpo=15,
                 elastica=None):
        super().__init__(p, bg=BIANCO, bd=0, highlightthickness=px(2), highlightbackground=BIANCO)
        self._su_selezione, self._chiavi, self._notificata = su_selezione, {}, None
        self._colonne, self._corpo, self._righe, self._spazi, self._attesa = colonne, corpo, [], None, None
        nome = 'R%dC%d.Tabella.Treeview' % (altezza_riga, corpo)
        ttk.Style(self).configure(nome, rowheight=px(altezza_riga), font=font(corpo))
        self._barra = _Barra(self, lambda frazione: self.albero.yview_moveto(frazione))
        self._barra.pack(side='right', fill='y', pady=(px(40), 0))
        self.albero = albero = ttk.Treeview(self, columns=[c[0] for c in colonne], style=nome, selectmode='browse',
                                            yscrollcommand=self._barra.set, height=1)
        albero.pack(side='left', fill='both', expand=True)
        albero.column('#0', width=px(18), minwidth=px(18), stretch=False)
        for chiave, titolo, largo, ancora in colonne:
            si_adatta = chiave == (elastica or colonne[0][0])
            albero.heading(chiave, text=titolo, anchor=ancora)
            albero.column(chiave, width=px(largo), minwidth=px(min(largo, 80)), anchor=ancora, stretch=si_adatta)
        _rotella(albero, lambda verso: albero.yview_scroll(verso * 3, 'units'))
        _rotella(self._barra, lambda verso: albero.yview_scroll(verso * 3, 'units'))
        albero.bind('<Configure>', lambda e: self._ricontrolla())
        albero.bind('<<TreeviewSelect>>', lambda e: self._avvisa())
        albero.bind('<Button-1>', self._premi)
        albero.bind('<FocusIn>', lambda e: self._mostra_fuoco(True))
        albero.bind('<FocusOut>', lambda e: self._mostra_fuoco(False))
        for tasto in ('<Up>', '<Down>'):
            albero.bind(tasto, self._prima_freccia)
        if su_doppio_clic:
            albero.bind('<Double-1>', lambda e: self._su_riga(e, su_doppio_clic))
        if su_tasto_destro:
            albero.bind('<Button-3>', lambda e: self._su_riga(e, lambda chiave: su_tasto_destro(chiave, e)))

    @property
    def selezionata(self):
        scelte = self.albero.selection()
        return self._chiavi.get(scelte[0]) if scelte else None

    def mostra(self, righe):
        """Sostituisce le righe; la selezione resta se la sua chiave c'è ancora."""
        tenuta = self.selezionata
        self.albero.delete(*self._chiavi)
        self._chiavi, self._righe, self._spazi = {}, list(righe), self._misura_colonne()
        for i, (chiave, valori, *segnata) in enumerate(self._righe):
            nome = 'r%d' % i
            self._chiavi[nome] = chiave
            self.albero.insert('', 'end', iid=nome, values=self._accorciati(valori),
                               image=stile.tacca() if segnata and segnata[0] else '')
        self.seleziona(tenuta)

    # Tk taglia i testi lunghi a metà lettera: i puntini si mettono qui, e si rifanno se cambia la larghezza.
    def _misura_colonne(self):
        return [self.albero.column(c[0], 'width') - 2 * max(4, px(4)) for c in self._colonne]

    def _accorciati(self, valori):
        largo = misura('W', self._corpo)
        return tuple(testo if ancora == 'e' or len(str(testo)) * largo <= spazio else accorcia(str(testo), self._corpo, spazio)
                     for testo, (_, _, _, ancora), spazio in zip(valori, self._colonne, self._spazi))

    def _ricontrolla(self):
        if not self._attesa:
            self._attesa = self.after_idle(self._riscrivi)

    def _riscrivi(self):
        self._attesa = None
        spazi = self._misura_colonne()
        if spazi != self._spazi:
            self._spazi = spazi
            for nome, riga in zip(self._chiavi, self._righe):
                self.albero.item(nome, values=self._accorciati(riga[1]))

    def destroy(self):
        if self._attesa:
            self.after_cancel(self._attesa)
            self._attesa = None
        super().destroy()

    def seleziona(self, chiave):
        """Sceglie la riga con questa chiave e la porta in vista; None toglie la selezione."""
        nome = next((n for n, c in self._chiavi.items() if c == chiave), None) if chiave is not None else None
        self.albero.selection_set(nome or ())
        if nome:
            self.albero.focus(nome)
            self.albero.see(nome)
        # Tk non sempre avvisa quando la riga scelta sparisce.
        self.albero.event_generate('<<TreeviewSelect>>', when='tail')

    def _avvisa(self):
        chiave = self.selezionata
        if chiave != self._notificata:
            self._notificata = chiave
            if self._su_selezione:
                self._su_selezione(chiave)

    def _premi(self, e):
        # Al posto del comportamento di Tk, che sposterebbe il cursore sulla tabella.
        nome = self.albero.identify_row(e.y)
        if nome and self.albero.identify_region(e.x, e.y) in ('cell', 'tree'):
            self.seleziona(self._chiavi[nome])
        return 'break'

    def _prima_freccia(self, e):
        """Tk muove la selezione solo se c'è già una riga scelta: la prima freccia sceglie la prima."""
        if self.selezionata is None and self._chiavi:
            self.seleziona(next(iter(self._chiavi.values())))
            return 'break'

    def _su_riga(self, e, azione):
        nome = self.albero.identify_row(e.y)
        if nome and self.albero.identify_region(e.x, e.y) in ('cell', 'tree'):
            self.seleziona(self._chiavi[nome])
            azione(self._chiavi[nome])
        return 'break'

    def _mostra_fuoco(self, si):
        self.configure(highlightbackground=INCHIOSTRO if si else BIANCO)


# ------------------------------------------------------------ sopra la pagina
class _Strato(tk.Frame):
    """Riquadro sopra la pagina: finché è aperto tiene per sé mouse e tastiera.

    Esc lo chiude e Tab gira solo al suo interno. Chiudendo, il cursore torna dov'era.
    I tasti si legano alla finestra principale, perché il fuoco è su un figlio, e
    alla chiusura si rimette il comando che c'era: quello della pagina.
    """
    _aperti = []

    def __init__(self, principale):
        super().__init__(principale, bg=INCHIOSTRO)
        self._principale = principale
        # Come nome e non con grab_current(), che non riconosce i menu e le finestre di Tk.
        self._fuoco_prima, self._presa_prima = principale.focus_lastfor(), str(principale.tk.call('grab', 'current', principale))
        self._tasti = []
        for tasto, azione in (('<Escape>', self._esc), ('<Tab>', lambda e: self._gira('tk_focusNext')),
                              ('<Shift-Tab>', lambda e: self._gira('tk_focusPrev')),
                              ('<ISO_Left_Tab>', lambda e: self._gira('tk_focusPrev'))):
            try:
                prima = principale.bind(tasto)
                self._tasti.append((tasto, prima, principale.bind(tasto, azione)))
            except tk.TclError:             # ISO_Left_Tab esiste solo su X11
                pass
        _Strato._aperti.append(self)
        # Subito visibile ma fuori dallo schermo: il fuoco passa qui senza aspettare la misura definitiva.
        self.place(x=-20000, y=0)
        self.update_idletasks()
        self.grab_set()
        self.focus_set()

    def _esc(self, e):
        self.chiudi()
        return 'break'

    def _gira(self, verso):
        qui, visti = self.focus_get() or self, set()
        while qui is not None and qui not in visti:     # può non esserci niente su cui fermarsi
            visti.add(qui)
            qui = getattr(qui, verso)()
            if str(qui).startswith(str(self) + '.'):
                self.tk.call('tk::TabToWindow', qui)
                break
        return 'break'

    def chiudi(self):
        if self not in _Strato._aperti:
            return
        while _Strato._aperti[-1] is not self:
            _Strato._aperti[-1].chiudi()
        for tasto, prima, comando in self._tasti:
            self._principale.bind(tasto, prima)
            self._principale.deletecommand(comando)
        self.grab_release()
        self.destroy()
        if self._presa_prima and self._principale.getboolean(self._principale.tk.call('winfo', 'exists', self._presa_prima)):
            self._principale.tk.call('grab', 'set', self._presa_prima)
        if self._fuoco_prima and self._fuoco_prima.winfo_exists():
            self._fuoco_prima.focus_set()

    def destroy(self):
        if self in _Strato._aperti:
            _Strato._aperti.remove(self)
        super().destroy()


class Menu(_Zone):
    """Elenco a discesa. Si apre con clic, barra spaziatrice o freccia giù; dentro si
    sceglie con clic o barra spaziatrice. La rotella non cambia mai la voce."""
    _zona_tasto = 'tutto'

    def __init__(self, p, voci, su_cambio=None, indice=0, larghezza=208, altezza=56, corpo=16):
        super().__init__(p, larghezza, altezza)
        self._voci, self._su_cambio, self._indice, self._corpo = list(voci), su_cambio, indice, corpo
        self.bind('<Down>', lambda e: self._attivo and self._tocca('tutto'))

    @property
    def indice(self):
        return self._indice

    def imposta(self, i):
        self._indice = i
        self._aggiorna()

    def imposta_voci(self, voci, indice=0):
        self._voci = list(voci)
        self.imposta(indice)

    def _tocca(self, nome):
        if self._voci:
            _Discesa(self, self._voci, self._indice, self._corpo, self._scegli)

    def _scegli(self, i):
        if i != self._indice:
            self.imposta(i)
            if self._su_cambio:
                self._su_cambio()

    def _disegna(self, w, h):
        self._zone = {'tutto': (0, 0, w, h)}
        fuoco = self._fuoco and self._attivo
        riempi = _tinta(BIANCO, self._sopra, self._premuto('tutto')) if self._attivo else SPENTO_CAMPO
        tondo(self, 0, 0, w, h, riempi, INCHIOSTRO if fuoco else BORDO_CAMPO, spessore=3 if fuoco else 1, tag='disegno')
        colore, lato = INCHIOSTRO if self._attivo else GRIGIO, px(16)
        testo = self._voci[self._indice] if 0 <= self._indice < len(self._voci) else ''
        self.create_text(px(14), h // 2, text=accorcia(testo, self._corpo, w - px(46)), font=font(self._corpo), fill=colore,
                         anchor='w', tags='disegno')
        segno(self, 'freccia', w - px(14) - lato, (h - lato) // 2, lato, colore, tag='disegno')


class _Discesa(_Strato):
    """Le voci di un Menu, aperte sotto di lui."""

    def __init__(self, menu, voci, indice, corpo, su_scelta):
        super().__init__(menu.winfo_toplevel())
        self._su_scelta = su_scelta
        cima, alta = self._principale, 40
        largo = max(menu.winfo_width(), min(px(460), max(misura(v, corpo) for v in voci) + px(52)))
        largo = min(largo, cima.winfo_width() - 2*px(8))
        x = max(px(8), min(menu.winfo_rootx() - cima.winfo_rootx(), cima.winfo_width() - px(8) - largo))
        y = menu.winfo_rooty() - cima.winfo_rooty() + menu.winfo_height() + px(4)
        visibili = max(3, min(len(voci), 9, (cima.winfo_height() - y - px(8)) // px(alta)))
        visibili = min(visibili, len(voci))
        self.lista = Lista(self, [Colonna('voce', '', 14, dimensione=corpo)], altezza_riga=alta, testata=0, selezionabile=True)
        self.lista._filetti = False
        self.lista.pack(fill='both', expand=True, padx=px(1), pady=px(1))
        self.lista.mostra([Riga(i, {'voce': v}) for i, v in enumerate(voci)])
        self.place(x=x, y=y, width=largo, height=visibili * px(alta) + 2*px(1) + 1)
        self.update_idletasks()
        self.lista.seleziona(indice)
        self.lista.focus_set()
        self.lista.bind('<ButtonRelease-1>', self._rilascia, add='+')
        self.lista.bind('<KeyRelease-space>', lambda e: self._prendi())
        self.bind('<Button-1>', lambda e: self.chiudi())       # la presa porta qui anche i clic fuori

    def _rilascia(self, e):
        if self.lista._riga_a(e.y):
            self._prendi()

    def _prendi(self):
        scelta = self.lista.selezionata
        self.chiudi()
        if scelta is not None:
            self._su_scelta(scelta)


class Finestra(_Strato):
    """Riquadro sopra la pagina, con la testata nei colori del lavoro.

    Il contenuto va in .corpo, i pulsanti con .pulsanti(); l'altezza si adatta. Il
    fuoco iniziale lo decide chi la crea. Di `app` usa solo root e finestra.
    codice è il campo a cui mandare una lettura fatta con il cursore altrove, se la finestra ne ha uno.
    """
    codice = None

    def __init__(self, app, titolo, sotto, colori, larghezza=914):
        self._app, self._larga = app, larghezza
        self._calma, self._persa = Calma(), None
        super().__init__(app.root)
        self._finestra_prima, app.finestra = app.finestra, self
        interno = tk.Frame(self, bg=BIANCO)
        interno.pack(fill='both', expand=True, padx=px(2), pady=px(2))
        testata = tk.Frame(interno, bg=colori.pieno)
        testata.pack(side='top', fill='x')
        self.spazio = self._larghezza() - 2 * px(2) - 2 * px(MARGINE)
        etichetta(testata, accorcia(titolo, 23, self.spazio - px(4), True), 23, True, colori.testo).pack(
            anchor='w', padx=px(MARGINE), pady=(px(11), px(14) if not sotto else 0))
        if sotto:
            etichetta(testata, sotto, 15, colore=colori.testo, wraplength=self.spazio).pack(
                anchor='w', padx=px(MARGINE), pady=(px(3), px(11)))
        # I pulsanti si sistemano per primi: se manca spazio si taglia il contenuto, non loro.
        self._sotto = tk.Frame(interno, bg=BIANCO)
        self._sotto.pack(side='bottom', fill='x', padx=px(MARGINE), pady=(0, px(MARGINE)))
        self.corpo = tk.Frame(interno, bg=BIANCO)
        self.corpo.pack(side='top', fill='both', expand=True, padx=px(MARGINE), pady=(px(20), px(18)))
        self.place(width=self._larghezza())
        # Aggiunta ai tag della finestra principale, così arriva qui anche il suo cambio di misura.
        app.root.bindtags(app.root.bindtags() + (str(self),))
        self.bind('<Configure>', self._ricolloca)
        self._attesa = self.after_idle(self._colloca)

    def _larghezza(self):
        return min(px(self._larga), self._principale.winfo_width() - 2 * px(MARGINE))

    def _colloca(self):
        """Sotto la riga di esito, come nel progetto; più su se in basso non ci sta."""
        self._attesa = None
        self.update_idletasks()
        spazio = self._principale.winfo_height()
        sopra, piede = px(20), px(40)
        serve, alta = self.winfo_reqheight(), spazio - sopra - piede
        # Senza un'altezza imposta segue il contenuto: la si fissa solo quando non ci starebbe.
        self.place(x=px(MARGINE), y=max(sopra, min(px(270), spazio - piede - serve)), width=self._larghezza(),
                   height=alta if serve > alta else '')

    def _ricolloca(self, *_):
        if not self._attesa:
            self._attesa = self.after_idle(self._colloca)

    def lettura_persa(self):
        """Un codice letto a finestra aperta non arriva a nessuno: qui almeno si dice."""
        if not self._persa:
            # Sotto i pulsanti, così non si spostano.
            self._persa = etichetta(self._sotto, "Codice non letto: prima chiudi questa finestra, poi rileggilo.", 15, True,
                                    ALLARME, wraplength=self.spazio)
            self._persa.grid(row=1, column=0, columnspan=9, sticky='w', pady=(px(12), 0))

    def _con_calma(self, comando):
        return lambda: self._calma.passata() and comando()

    def pulsanti(self, voci):
        """voci: (testo, tipo, comando), da sinistra; restituisce i Pulsanti creati. Quelli che
        fanno qualcosa ignorano i clic a raffica, quelli che chiudono e basta no."""
        creati = []
        for i, (testo, tipo, comando) in enumerate(voci):
            comando = comando if comando == self.chiudi else self._con_calma(comando)
            pulsante = Pulsante(self._sotto, testo, comando, tipo, larghezza=100, altezza=56, corpo=17)
            pulsante.grid(row=0, column=2*i, sticky='ew')
            self._sotto.columnconfigure(2*i, weight=1, uniform='pulsanti')
            self._sotto.columnconfigure(2*i + 1, minsize=px(16) if i < len(voci) - 1 else 0)
            creati.append(pulsante)
        return creati

    def destroy(self):
        if self._attesa:
            self.after_cancel(self._attesa)
            self._attesa = None
        radice = self._principale
        radice.bindtags([t for t in radice.bindtags() if t != str(self)])
        if self._app.finestra is self:
            self._app.finestra = self._finestra_prima
        super().destroy()


def conferma(app, titolo, sotto, righe, testo_no, testo_si, su_si, colori, avviso=None, nota=None):
    """Chiede conferma mostrando i dati: righe di (nome, valore) o (nome, valore, nota).
    avviso è un problema, scritto in rosso; nota una spiegazione.
    Il cursore parte sulla scelta prudente; su_si() viene chiamata a finestra già chiusa."""
    finestra = Finestra(app, titolo, sotto, colori)
    corpo = finestra.corpo
    corpo.pack_configure(pady=(px(12), px(18)))
    corpo.columnconfigure(1, weight=1)
    for i, (nome, valore, *dettaglio) in enumerate(righe):
        etichetta(corpo, nome, 16, colore=GRIGIO).grid(row=2*i, column=0, sticky='nw', pady=px(8))
        dati = tk.Frame(corpo, bg=BIANCO)
        dati.grid(row=2*i, column=1, sticky='w', pady=px(8))
        etichetta(dati, valore, 17, True, wraplength=finestra.spazio - px(400 if dettaglio and dettaglio[0] else 216)).pack(side='left')
        if dettaglio and dettaglio[0]:
            libero = finestra.spazio - px(230) - min(misura(valore, 17, True), finestra.spazio - px(400))
            etichetta(dati, dettaglio[0], 15, colore=GRIGIO, wraplength=libero).pack(side='left', padx=(px(14), 0))
        tk.Frame(corpo, bg=FILETTO, height=1).grid(row=2*i + 1, column=0, columnspan=2, sticky='ew')
    corpo.columnconfigure(0, minsize=px(216))
    if avviso:
        etichetta(corpo, avviso, 16, True, ALLARME, wraplength=finestra.spazio).grid(
            row=2*len(righe), column=0, columnspan=2, sticky='w', pady=(px(14), 0))
    if nota:
        etichetta(corpo, nota, 15, wraplength=finestra.spazio).grid(
            row=2*len(righe) + 1, column=0, columnspan=2, sticky='w', pady=(px(12), 0))

    def conferma_data():
        finestra.chiudi()
        su_si()
    finestra.pulsanti([(testo_no, 'primario', finestra.chiudi), (testo_si, 'secondario', conferma_data)])[0].focus_set()
    return finestra
