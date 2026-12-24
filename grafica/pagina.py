"""Scheletro comune delle pagine: fascia colorata, riga di esito e corpo."""
import csv
import datetime
import logging
import os
import sqlite3
import tkinter as tk
from tkinter import filedialog, ttk

from inventario import OperazioneNonValida, euro

from .componenti import MARGINE, Campo, Lista, Quantita, Tabella, etichetta
from .stile import ALLARME, BIANCO, FONDO, INCHIOSTRO, RIUSCITO, accorcia, font, larghezza, px

logger = logging.getLogger('gestionale')


def guasto(err):
    """Un errore del database detto all'operatore; il testo originale va nel log."""
    if 'locked' in str(err) or 'busy' in str(err):
        return "Il database è occupato. Aspetta qualche secondo e riprova."
    return f"Errore del database: {err}. Riprova."


DESTRA = 380            # colonna destra, margine compreso: stessa misura nella fascia e nel corpo
X_CODICE = 300


class RigaEsito(tk.Canvas):
    """Che cosa è appena successo, con giacenze o importo a destra."""

    def __init__(self, p, colori):
        super().__init__(p, height=px(78), width=1, bg=colori.velo, highlightthickness=0, bd=0)
        self._colori = colori
        self._dati = ('', '', (), None)
        self.ultimo = ('',)             # gli argomenti di mostra(), per rifare la riga uguale
        self._testo = self._tenue = INCHIOSTRO
        self.bind('<Configure>', lambda e: self._disegna())

    def mostra(self, titolo, sotto='', giacenze=(), tono='normale', importo=None):
        self.ultimo = (titolo, sotto, giacenze, tono, importo)
        fondo = {'errore': ALLARME, 'riuscito': RIUSCITO}.get(tono, self._colori.velo)
        self._testo = BIANCO if tono == 'errore' else INCHIOSTRO
        self._tenue = BIANCO if tono == 'errore' else '#46504B'
        self.configure(bg=fondo)
        self._dati = (titolo, sotto, tuple(giacenze), importo)
        self._disegna()

    def _disegna(self):
        self.delete('all')
        titolo, sotto, giacenze, importo = self._dati
        x, mezzo = self.winfo_width() - px(MARGINE), px(39)
        if importo is not None:
            self.create_text(x, mezzo, text=euro(importo), font=font(36, True), fill=self._testo, anchor='e')
            x -= larghezza(euro(importo), 36, True) + px(24)
        for nome, ora, prima in reversed(giacenze):
            fine = x
            self.create_text(x, mezzo, text=ora, font=font(36, True), fill=self._testo, anchor='e')
            x -= larghezza(str(ora), 36, True) + px(12)
            if prima is None:
                self.create_text(x, mezzo + px(3), text=nome, font=font(15), fill=self._tenue, anchor='e')
            else:
                self.create_text(x, mezzo - px(10), text=nome, font=font(15), fill=self._testo, anchor='e')
                self.create_text(x, mezzo + px(11), text=f"prima {prima}", font=font(14), fill=self._tenue, anchor='e')
            x = min(fine - px(164), x - larghezza(nome, 15) - px(40))
        spazio = max(px(120), x - px(MARGINE))
        self.create_text(px(MARGINE), px(28), text=accorcia(titolo, 23, spazio, True), font=font(23, True),
                         fill=self._testo, anchor='w')
        self.create_text(px(MARGINE), px(57), text=accorcia(sotto, 15, spazio), font=font(15), fill=self._tenue,
                         anchor='w')


class Pagina(tk.Frame):
    """Una pagina vive per tutta la sessione: entra() e esci() la mostrano e la nascondono.

    Chi la estende costruisce la fascia con lettura() e self.destra, e il corpo in
    self.centro (sotto la riga di esito) e, se con_laterale, in self.laterale.
    """
    nome = ''
    sotto = ''
    colori = None
    con_esito = True
    con_laterale = False
    occupata = False            # una domanda aperta nella pagina: blocca tasti e cambio di pagina
    _codice_perduto = False     # letto mentre era aperta la finestra di salvataggio

    def __init__(self, app):
        super().__init__(app.area, bg=FONDO)
        self.app = app
        self.codice = self.quantita = None
        self.fascia = tk.Frame(self, bg=self.colori.pieno, height=px(120))
        self.fascia.pack(side='top', fill='x')
        self.fascia.pack_propagate(False)
        self._titolo = etichetta(self.fascia, '', 46, True, self.colori.testo)
        self._titolo.place(x=px(MARGINE), y=px(50), anchor='w')
        self._sotto = etichetta(self.fascia, '', 16, colore=self.colori.testo)
        self._sotto.place(x=px(MARGINE) + 1, y=px(90), anchor='w')
        self.destra = tk.Frame(self.fascia, bg=self.colori.pieno)
        self.fascia.bind('<Configure>', self._disponi)
        self.laterale = None
        if self.con_laterale:
            self.laterale = tk.Frame(self, bg=FONDO, width=px(DESTRA + MARGINE))
            self.laterale.pack(side='right', fill='y')
            self.laterale.pack_propagate(False)
        self.centro = tk.Frame(self, bg=BIANCO)
        self.centro.pack(side='left', fill='both', expand=True)
        self.riga_esito = RigaEsito(self.centro, self.colori) if self.con_esito else None
        if self.riga_esito:
            self.riga_esito.pack(side='top', fill='x')
        self.intesta(self.nome, self.sotto)

    # -- fascia
    def intesta(self, titolo, sotto):
        misura = 46
        while misura > 20 and larghezza(titolo, misura, True) > px(X_CODICE - MARGINE - 16):
            misura -= 2
        self._titolo.configure(text=titolo, font=font(misura, True))
        self._sotto.configure(text=sotto)

    def lettura(self, testo, su_invio, su_modifica=None, con_quantita=True):
        """Il campo codice, nella stessa posizione in tutte le pagine, e la quantità."""
        self.etichetta_codice = etichetta(self.fascia, testo, 14, colore=self.colori.testo)
        self.etichetta_codice.place(x=px(X_CODICE), y=px(22), anchor='w')
        self.codice = Campo(self.fascia, 462, su_invio=su_invio, su_modifica=su_modifica)
        if con_quantita:
            self._etichetta_quantita = etichetta(self.fascia, "Quantità", 14, colore=self.colori.testo)
            self.quantita = Quantita(self.fascia, su_invio=self.fuoco)

    def _disponi(self, evento):
        inizio = evento.width - px(DESTRA)
        # Quello che si aggancia a self.destra parte dove comincia la colonna destra del corpo.
        self.destra.place(x=inizio, y=0, width=px(DESTRA), height=px(120))
        if self.quantita:
            self._etichetta_quantita.place(x=inizio - px(208), y=px(22), anchor='w')
            self.quantita.place(x=inizio - px(208), y=px(38), width=px(184), height=px(56))
        if self.codice:
            fine = inizio - px(224 if self.quantita else 24)
            self.codice.place(x=px(X_CODICE), y=px(38), width=min(px(620), fine - px(X_CODICE)), height=px(56))

    # -- comportamento
    def entra(self):
        self.aggiorna()
        self.fuoco()

    def esci(self):
        pass

    def stato(self):
        """Quello che l'operatore ha scritto o scelto, da ritrovare quando le pagine si rifanno."""
        return {'codice': self.codice and self.codice.valore, 'quantita': self.quantita and self.quantita.valore,
                'esito': self.riga_esito and self.riga_esito.ultimo}

    def riprendi(self, stato):
        if self.codice:
            self.codice.imposta(stato['codice'])
        if self.quantita:
            self.quantita.imposta(stato['quantita'])
        if self.riga_esito:
            self.riga_esito.mostra(*stato['esito'])

    def aggiorna(self):
        """Rilegge dal database quello che la pagina mostra."""

    def fuoco(self):
        if self.codice:
            self.codice.fuoco()

    def clic(self, evento):
        """Dopo un clic qualsiasi, tranne che in un campo, il cursore torna al suo posto."""
        if (not self.app.bloccata and not self.app.menu_aperto
                and not isinstance(evento.widget, (tk.Entry, Campo))):
            self.fuoco()

    def mouse_su_un_elenco(self):
        """Il mouse è su righe con pulsanti: se si spostassero, il clic cadrebbe su un'altra."""
        sotto = self.winfo_containing(*self.winfo_pointerxy())
        return isinstance(sotto, (Lista, ttk.Treeview)) or isinstance(getattr(sotto, 'master', None), (Lista, Tabella))

    def tasto_bloccato(self, evento):
        """Tasto premuto mentre la pagina è occupata, cioè con la finestra di salvataggio aperta."""
        if evento.keysym in ('Return', 'KP_Enter') and self._codice_perduto:
            self._codice_perduto = False
            self.errore("Codice non letto", "Prima chiudi la finestra di salvataggio, poi rileggilo.")
        elif evento.char.isprintable() and evento.char.strip():
            self._codice_perduto = True

    def esito(self, titolo, sotto='', giacenze=(), tono='normale', importo=None):
        """giacenze: (deposito, adesso, prima oppure None). tono: normale, riuscito, errore."""
        self.riga_esito.mostra(titolo, sotto, giacenze, tono, importo)

    def errore(self, titolo, sotto=''):
        """Le pagine senza riga di esito mostrano gli errori a modo loro."""
        self.esito(titolo, sotto, tono='errore')

    def avvisa(self, titolo, sotto=''):
        """Una notizia qualunque. Le pagine senza riga di esito la mostrano a modo loro."""
        self.esito(titolo, sotto)

    def esporta_csv(self, nome, file, intestazioni, righe):
        """Chiede dove salvare e scrive il file, poi dice com'è andata."""
        if not righe:
            self.avvisa(f"{nome}: non c'è niente da esportare")
            return
        # La finestra di sistema tiene vivo il programma: intanto la pagina va considerata occupata.
        self.occupata = True
        try:
            percorso = filedialog.asksaveasfilename(parent=self.app.root, defaultextension='.csv',
                                                    initialfile=f"{file}_{datetime.date.today():%Y%m%d}.csv")
        finally:
            self.occupata = False
        self.fuoco()
        if not percorso:
            return
        try:
            with open(percorso, 'w', newline='', encoding='utf-8') as f:
                scrittore = csv.writer(f, delimiter=';')
                scrittore.writerow(intestazioni)
                scrittore.writerows(righe)
        except OSError as err:
            self.errore(f"{nome}: esportazione non riuscita", str(err))
        else:
            quante = "1 riga" if len(righe) == 1 else f"{len(righe)} righe"
            self.avvisa(f"{nome}: {quante} in {os.path.basename(percorso)}", os.path.dirname(percorso))

    def scrivi(self, azione):
        """Esegue azione(cursor) in una transazione. Ritorna (riuscito, risultato); gli errori
        finiscono nella pagina. ScortaInsufficiente passa a chi chiama, che deve porre la domanda."""
        try:
            return True, self.app.scrivi(azione)
        except OperazioneNonValida as err:
            self.errore(str(err), "Non è stato registrato niente.")
        except sqlite3.Error as err:
            logger.exception("Errore del database")
            self.errore("Operazione non registrata", guasto(err))
        return False, None
