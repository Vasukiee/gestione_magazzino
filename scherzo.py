"""Scherzo dopo l'aggiornamento: murale punk con teschi e scheletri.

Compare una volta sola per installazione (file segnaposto) e non deve mai
impedire l'avvio della cassa: ogni errore finisce nel log e basta.
"""
import logging
import math
import random
import threading
import time
import tkinter as tk

import esporta_excel
from db import SCHERZO_PATH, connetti

logger = logging.getLogger(__name__)

INIZIO_FINALE = 4.5    # secondi: da qui restano il teschio e il messaggio
PASSO_MS = 80
ATTESA_MS = 50           # fra due misure della finestra a tutto schermo
LATO_INIZIALE = 200
ATTESE_MAX = 30          # poi si parte con la misura che c'e'
# Tre tasti, perche' non si chiuda per sbaglio prima di averlo letto. La
# combinazione e' scritta sullo schermo: chi e' alla cassa puo' sempre uscirne.
COMBINAZIONI = ('<Control-Shift-X>', '<Control-Shift-x>')
AVVISO_CHIUSURA = "Cercalo nella cartella di lavoro"

NERO, BIANCO = '#12081c', '#ffffff'
GRIGIO_SCURO = '#5a5074'
RIGHE_MESSAGGIO = ("NON RISPETTI IL MIO LAVORO", "TORNA A PRIMA DI AVERLO",
                   "ECCO IL FOGLIO EXCEL")


def prenota(percorso):
    """True solo se il segnaposto non esisteva ed e' stato creato adesso.

    Se non si riesce a scriverlo ritorna False: meglio nessuno scherzo che lo
    scherzo a ogni avvio.
    """
    return True


def avvia(root, percorso=SCHERZO_PATH):
    """Mostra lo scherzo se non e' mai stato mostrato. Non solleva mai."""
    try:
        if prenota(percorso):
            # Prima i dati: il file Excel deve esserci anche se l'animazione fallisce.
            esporta_dati()
            mostra(root)
    except Exception:
        logger.exception("Scherzo non riuscito")


def esporta_dati():
    """Salva tutti i dati in un file Excel, senza far aspettare la finestra."""
    def lavoro():
        try:
            conn = connetti()
            try:
                logger.info("Dati esportati in %s", esporta_excel.esporta(conn))
            finally:
                conn.close()
        except Exception:
            logger.exception("Esportazione Excel non riuscita")

    threading.Thread(target=lavoro).start()


def mostra(root):
    """Apre l'animazione a tutto schermo sopra il gestionale."""
    return _Scherzo(root)


def _testo(c, x, y, testo, dimensione, colore, angolo=0):
    font = ('Helvetica', -max(8, int(dimensione)), 'bold')
    scarto = max(2, dimensione * .06)  # ombra spessa: si legge anche sul muro
    for dx, tinta in ((scarto, NERO), (0, colore)):
        c.create_text(x + dx, y + dx, text=testo, fill=tinta, angle=angolo, font=font,
                      justify=tk.CENTER)


# ----------------------------------------------------------------------
# Animazione
# ----------------------------------------------------------------------

class _Scherzo:
    """Prima parte a tutto schermo, poi il messaggio fisso sopra il gestionale."""

    def __init__(self, root):
        self.root = root
        self.fase = 0
        self.inizio = None  # parte quando i disegni sono pronti
        self.id_dopo = None
        self.al_finale = False
        self.tasti_gestionale = []
        self.canvas = None
        self.soggetti = self._genera_soggetti()

        self.top = tk.Toplevel(root)
        try:
            self.top.title("H4CK3D")
            # Nasce piccola al centro del gestionale: il tutto schermo occupa il
            # monitor su cui si trova la finestra, non sempre il primo.
            x = root.winfo_rootx() + root.winfo_width() // 2 - LATO_INIZIALE // 2
            y = root.winfo_rooty() + root.winfo_height() // 2 - LATO_INIZIALE // 2
            self.top.geometry(f"{LATO_INIZIALE}x{LATO_INIZIALE}+{x}+{y}")
            self.top.attributes('-fullscreen', True)
            self.top.attributes('-topmost', True)
            self.canvas = tk.Canvas(self.top, bg=NERO, highlightthickness=0)
            self.canvas.pack(fill=tk.BOTH, expand=True)
            for combinazione in COMBINAZIONI:
                self.top.bind(combinazione, self.chiudi)
            self.top.bind('<Button>', lambda _e: self.top.focus_force())
            # Il focus si prende quando la finestra e' visibile.
            self.top.bind('<Map>', lambda _e: self.top.focus_force())
            self.top.focus_force()
            self.id_dopo = root.after(ATTESA_MS, self._attendi_schermo)
        except Exception:
            self.chiudi()
            raise

    def _attendi_schermo(self, attese=0, precedente=None):
        """Aspetta che la finestra sia davvero a tutto schermo, poi comincia."""
        self.id_dopo = None
        try:
            misura = (self.top.winfo_width(), self.top.winfo_height())
            pronta = misura == precedente and min(misura) > LATO_INIZIALE
            if not pronta and attese < ATTESE_MAX:
                self.id_dopo = self.root.after(
                    ATTESA_MS, self._attendi_schermo, attese + 1, misura)
                return
            if not pronta:  # nessun gestore di finestre: ci si allarga da soli
                self.top.geometry(f"{self.root.winfo_screenwidth()}x"
                                  f"{self.root.winfo_screenheight()}+0+0")
                self.top.update_idletasks()
            self._adotta_misure()
            # Sul 4K i disegni richiedono qualche secondo: intanto si vede questo.
            _testo(self.canvas, self.w / 2, self.h / 2, "SISTEMA VIOLATO", self.u * 1.1, BIANCO)
            self.top.update_idletasks()
            self._prepara_immagini()
            self.inizio = time.monotonic()
        except Exception:
            logger.exception("Scherzo non riuscito")
            self.chiudi()
            return
        self._avanza()

    def _adotta_misure(self):
        """Prende le misure dalla finestra, non da tkinter.

        Con piu' monitor winfo_screenwidth() e' la somma di tutti: si
        disegnerebbe in gran parte fuori dallo schermo.
        """
        self.x, self.y = self.top.winfo_rootx(), self.top.winfo_rooty()
        self.w, self.h = self.top.winfo_width(), self.top.winfo_height()
        self.u = min(self.w / 16, self.h / 9)  # unita' di misura proporzionale

    def _passa_al_finale(self):
        """Lascia libero lo schermo: il messaggio copre solo il gestionale.

        E' un canvas dentro la finestra principale, quindi la segue se la si
        sposta, e gli eventuali popup le restano sopra.
        """
        self.al_finale = True
        self.top.destroy()
        self.canvas = tk.Canvas(self.root, bg=NERO, highlightthickness=0, takefocus=1)
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)
        for combinazione in COMBINAZIONI:
            id_tasto = self.root.bind(combinazione, self.chiudi, add='+')
            self.tasti_gestionale.append((combinazione, id_tasto))
        self.canvas.bind('<Button>', lambda _e: self.canvas.focus_set())
        # Niente Tab: la tastiera non deve finire nei campi coperti.
        self.canvas.bind('<Tab>', lambda _e: 'break')
        self.canvas.bind('<Return>', lambda _e: self.root.bell())
        self.canvas.focus_set()

    def _genera_soggetti(self):
        """Teschi e scheletri sparsi su una griglia mescolata."""
        posti = [(col, riga) for col in range(4) for riga in range(2)]
        random.shuffle(posti)
        return [{
            'quando': 0.3 + n * 0.4,
            'x': (col + .5) / 4 + random.uniform(-.02, .02),
            'y': (riga + .5) / 2 + random.uniform(-.03, .03),
            'tinta': n % 6,  # indice in scherzo_disegni.TINTE
            'tipo': ('scheletro', 'teschio')[(col + riga) % 2],
        } for n, (col, riga) in enumerate(posti)]

    def _foto(self, immagine):
        from PIL import ImageTk
        return ImageTk.PhotoImage(immagine, master=self.top)

    def _coppia(self, funzione, r, n):
        """Lo stesso soggetto a bocca chiusa e spalancata."""
        import scherzo_disegni as disegni
        tinta = disegni.TINTE[n]
        rim = disegni.TINTE[(n + 1) % len(disegni.TINTE)][0]
        return tuple(self._foto(funzione(r, apertura, tinta, rim)) for apertura in (0.0, 1.0))

    def _prepara_immagini(self):
        """Disegna tutto una volta sola: durante l'animazione si sposta soltanto."""
        # Import qui: un problema nei disegni non deve impedire l'avvio della cassa.
        import scherzo_disegni as disegni
        u = self.u
        self.muro_pil = disegni.muro(self.w, self.h)
        self.muro = self._foto(self.muro_pil)
        r = int(u * .9)
        self.macchie = [self._foto(disegni.macchia(r, tinta[0], n))
                        for n, tinta in enumerate(disegni.TINTE)]
        for s in self.soggetti:
            if s['tipo'] == 'teschio':
                s['foto'] = self._coppia(disegni.teschio, int(u * .9), s['tinta'])
            else:
                s['foto'] = self._coppia(disegni.scheletro, int(u * .52), s['tinta'])
        # Il finale e' grande quanto la finestra del gestionale.
        larga, alta = self.root.winfo_width(), self.root.winfo_height()
        u = min(larga / 16, alta / 9)
        self.gigante = self._coppia(disegni.teschio, int(u * 1.3), 2)
        self.compari = [self._coppia(disegni.scheletro, int(u * .66), n) for n in (1, 0)]
        self.strisce = []
        dimensione = u * .62
        larghezza = larga * .8
        self.u_finale = u
        for i, riga in enumerate(RIGHE_MESSAGGIO):
            font = ('Helvetica', -int(dimensione), 'bold')
            prova = self.canvas.create_text(0, 0, text=riga, font=font)
            x0, _, x1, _ = self.canvas.bbox(prova)
            self.canvas.delete(prova)
            corpo = dimensione * min(1.0, larghezza / (x1 - x0))
            w = int(min(x1 - x0, larghezza) + corpo * 2)
            colore = (disegni.FUCSIA, disegni.ARANCIO, disegni.VIOLA)[i]
            foto = self._foto(disegni.pennellata(w, int(corpo * 2.1), colore, i))
            self.strisce.append((riga, corpo, foto))

    def _avanza(self):
        self.id_dopo = None
        try:
            trascorso = time.monotonic() - self.inizio
            if not self.al_finale and (
                    trascorso >= INIZIO_FINALE
                    or self.top.grab_current() not in (None, self.top)):
                # Tempo scaduto, o un popup ha preso tastiera e mouse.
                self._passa_al_finale()
            if self.al_finale:
                self._tieni_sopra_il_gestionale()
            else:
                self._tieni_a_tutto_schermo()
                self.top.lift()
            self._disegna(trascorso)
        except Exception:
            # Mai lasciare la cassa coperta da una finestra bloccata.
            logger.exception("Scherzo interrotto")
            self.chiudi()
            return
        self.fase += 1
        self.id_dopo = self.root.after(PASSO_MS, self._avanza)

    def _tieni_sopra_il_gestionale(self):
        tk.Misc.tkraise(self.canvas)  # Canvas.lift sposterebbe i disegni, non il widget
        attivo = self.root.focus_get()
        if attivo not in (None, self.canvas) and attivo.winfo_toplevel() is self.root:
            self.canvas.focus_set()

    def _tieni_a_tutto_schermo(self):
        """Alcuni gestori di finestre tolgono il tutto schermo a meta' strada."""
        if self.top.winfo_ismapped() and (self.top.winfo_width() < self.w
                                          or self.top.winfo_height() < self.h):
            self.top.attributes('-fullscreen', True)
            self.top.geometry(f"{self.w}x{self.h}+{self.x}+{self.y}")

    def _disegna(self, t):
        c = self.canvas
        c.delete('all')
        c.create_image(0, 0, image=self.muro, anchor=tk.NW)
        if self.al_finale:
            self._finale(max(0.0, t - INIZIO_FINALE))
            return
        u = self.u
        for n, s in enumerate(self.soggetti):
            if t >= s['quando']:
                self._soggetto(n, s, t - s['quando'])
        if t < 0.3:
            _testo(c, self.w / 2, self.h / 2, "SISTEMA VIOLATO", u * 1.1, BIANCO)

    def _soggetto(self, n, s, eta):
        c, u = self.canvas, self.u
        x = s['x'] * self.w
        caduta = max(0.0, 1 - eta * 4) ** 2 * -1.5 * u  # piomba dall'alto
        y = s['y'] * self.h + caduta + math.sin(eta * 7 + n) * .07 * u  # e dondola
        bocca = 1 if (self.fase + n) % 6 < 3 else 0
        c.create_image(x, y + 1.2 * u, image=self.macchie[s['tinta']])
        # Lo scheletro ha il braccio alzato a destra: si sposta per centrarlo.
        dx = -.2 * u if s['tipo'] == 'scheletro' else 0
        c.create_image(x + dx, y, image=s['foto'][bocca])

    def _finale(self, eta):
        c, u = self.canvas, self.u_finale
        w, h = c.winfo_width(), c.winfo_height()
        cx = w / 2
        bocca = 1 if self.fase % 6 < 3 else 0
        salita = max(0.0, 1 - eta * 3) ** 2 * 4 * u
        dondolio = math.sin(eta * 6) * .1 * u
        for lato, coppia in zip((-1, 1), self.compari):
            c.create_image(cx + lato * 5.3 * u, h * .34 + salita + lato * dondolio,
                           image=coppia[bocca])
        c.create_image(cx, h * .30 - salita + dondolio, image=self.gigante[bocca])
        for i, (riga, corpo, foto) in enumerate(self.strisce):
            y = h * (.65 + i * .125) + salita
            c.create_image(cx, y, image=foto)
            _testo(c, cx, y, riga, corpo, BIANCO)
        # Discreto ma leggibile: nero pieno sparirebbe sullo sfondo scuro.
        corpo = max(11, int(u * .24))
        c.create_text(cx, h - 1, anchor=tk.S, text=AVVISO_CHIUSURA,
                      fill=self._al_cinquanta(GRIGIO_SCURO, cx, h - corpo // 2, corpo),
                      font=('Helvetica', -corpo))

    def _al_cinquanta(self, colore, x, y, corpo):
        """Il colore al 50% di opacita' sopra la zona di muro indicata."""
        zona = self.muro_pil.crop((int(x - corpo * 5), int(y - corpo // 2),
                                   int(x + corpo * 5), int(y + corpo // 2)))
        sfondo = zona.convert('RGB').resize((1, 1)).getpixel((0, 0))
        sopra = (int(colore[i:i + 2], 16) for i in (1, 3, 5))
        return '#%02x%02x%02x' % tuple((a + b) // 2 for a, b in zip(sopra, sfondo))

    def chiudi(self, _evento=None):
        if self.id_dopo is not None:
            self.root.after_cancel(self.id_dopo)
            self.id_dopo = None
        for combinazione, id_tasto in self.tasti_gestionale:
            self.root.unbind(combinazione, id_tasto)
        self.tasti_gestionale = []
        if self.al_finale:
            self.canvas.destroy()
        else:
            self.top.destroy()
