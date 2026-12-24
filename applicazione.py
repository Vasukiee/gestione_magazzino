"""Applicazione: finestra principale, database, backup, aggiornamenti e navigazione.

Le regole di magazzino stanno in operazioni.py e carrello.py, l'aspetto in grafica/.
"""
import datetime
import glob
import logging
import os
import queue
import signal
import sqlite3
import sys
import threading
import time
import tkinter as tk
from contextlib import closing, contextmanager
from tkinter import font as tkfont

import aggiornamento
import negozio_online
import operazioni
import ordini_online
from carrello import Carrello
from db import (BACKUP_DAILY_DIR, BACKUP_DIR, BACKUP_ROLLING_DIR, DB_PATH,
                DB_TIMEOUT, LOG_PATH, assicura_cartelle, connetti)
from grafica import stile
from grafica.componenti import MARGINE, conferma
from grafica.consultazione import Articoli, Fornitori, Riepilogo
from grafica.gestione import FinestraAggiornamento
from grafica.lavori import Carico, Reso, Sposta, Vendita
from grafica.online import Online
from grafica.stile import (ALLARME, FILETTO, FONDO, GRIGIO, INCHIOSTRO, LAVORI,
                           NEUTRO, font, larghezza, px, tondo)
from inventario import euro
from setup_db import inizializza_database
from sincronizzazione import (ACCESSO, NegozioIrraggiungibile,
                              sincronizza_e_annota, stato_sito)

logger = logging.getLogger('gestionale')

# Quanti backup rolling conservare e ogni quanti secondi farli.
MAX_BACKUP_ROLLING = 16
INTERVALLO_BACKUP = 1800
# Secondi senza tasti prima di proporre un aggiornamento: tra due letture non si interrompe.
PAUSA = 3
# Secondi tra due cicli con il negozio online, e quanto si aspetta dopo una vendita o un carico.
INTERVALLO_SITO, PRESTO = 300, 5
# Secondi senza cicli riusciti prima di dirlo: un'interruzione breve non è un problema.
SITO_FERMO = 1800

PAGINE = (Vendita, Carico, Reso, Sposta, Articoli, Fornitori, Riepilogo)


class Linguette(tk.Canvas):
    """I quattro lavori a sinistra, con il loro tasto; a destra le pagine di consultazione."""

    def __init__(self, app):
        super().__init__(app.root, height=px(60), bg=FONDO, highlightthickness=0, bd=0)
        self._app = app
        self._zone = []
        self._sopra = None
        self.bind('<Configure>', lambda e: self.disegna())
        self.bind('<Button-1>', lambda e: self._clic(e.x))
        self.bind('<Motion>', lambda e: self._passa(e.x))
        self.bind('<Leave>', lambda e: self._passa(-1))

    def _nome(self, x):
        return next((nome for da, a, nome in self._zone if da <= x < a), None)

    def _clic(self, x):
        nome = self._nome(x)
        if nome:
            self._app.vai(nome)

    def _passa(self, x):
        nome = self._nome(x)
        if nome != self._sopra:
            self._sopra = nome
            self.configure(cursor='hand2' if nome else '')
            self.disegna()

    def disegna(self):
        self.delete('all')
        self._zone = []
        attiva = self._app.pagina.nome if self._app.pagina else None
        alta, x = px(60), px(MARGINE)
        for nome, colori in LAVORI.items():
            pezzi = self._app.carrello.pezzi if nome == 'Vendita' else 0
            testo = f"{nome} ({pezzi})" if pezzi else nome
            w, qui = max(px(164), px(78) + larghezza(testo, 22, True)), nome == attiva
            if qui:
                tondo(self, x, px(6), w, alta - px(6), colori.pieno, raggio=6, sotto=False)
            else:
                tondo(self, x, px(8), w, alta - px(16), '#FFFFFF' if nome == self._sopra else '#F8FAF9', '#C2C9C5')
            tondo(self, x + px(14), px(17), px(34), px(26), colori.testo if qui else colori.pieno, raggio=3)
            self.create_text(x + px(31), px(30), text=colori.tasto, font=font(14, True),
                             fill=colori.pieno if qui else colori.testo)
            self.create_text(x + px(60), px(30), text=testo, font=font(22, True), anchor='w',
                             fill=colori.testo if qui else INCHIOSTRO)
            self._zone.append((x, x + w, nome))
            x += w + px(10)
        ordini, voci = self._app.ordini, []
        aperti = ordini.da_preparare + ordini.da_risolvere
        for nome in ('Riepilogo', 'Fornitori', 'Articoli') + (('Online',) if self._app.negozio else ()):
            testo = f"{nome} ({aperti})" if nome == 'Online' and aperti else nome
            tacca = px(14) if nome == 'Online' and ordini.da_risolvere else 0
            voci.append((nome, testo, tacca, larghezza(testo, 16, True) + tacca))
        # Nella finestra stretta i margini calano prima che le due serie si tocchino.
        libero = self.winfo_width() - px(MARGINE) - x - sum(voce[3] for voce in voci)
        margine = max(px(12), min(px(36), libero // len(voci)))
        x = self.winfo_width() - px(MARGINE) + min(px(8), margine // 2)
        for nome, testo, tacca, w in voci:
            qui, w = nome == attiva, w + margine
            x -= w
            if qui:
                tondo(self, x, px(6), w, alta - px(6), NEUTRO.pieno, raggio=6, sotto=False)
            if tacca:
                sinistra = x + (w - larghezza(testo, 16, True) - tacca) // 2
                self.create_rectangle(sinistra, px(24), sinistra + px(5), px(38), fill=ALLARME, outline='')
            self.create_text(x + (w + tacca) // 2, px(30), text=testo, font=font(16, qui),
                             fill=INCHIOSTRO if qui or nome == self._sopra or testo != nome else GRIGIO)
            self._zone.append((x, x + w, nome))


class Applicazione:
    def __init__(self, root, negozio=None):
        """negozio: chi parla con il sito, come vuole sincronizzazione.py. Senza, della vendita online non si vede niente."""
        self.root, self.negozio = root, negozio
        root.title("Gestione Magazzino")
        root.configure(bg=FONDO)
        root.report_callback_exception = self._errore_imprevisto
        stile.inizializza(root)
        self._misura_finestra()
        # La finestra si apre per prima, così le pagine nascono già della misura giusta.
        root.update()
        stile.adatta(root.winfo_width(), root.winfo_height())

        assicura_cartelle()
        self.conn = connetti(check_same_thread=False)
        # Ogni accesso al database passa da questo lock.
        self.db_lock = threading.RLock()
        self.carrello = Carrello()
        self.finestra = None
        self.pagina = None
        self.esito_aggiornamento = None
        self.stato_aggiornamento = "Controllo non ancora eseguito"
        self.stato_backup, self.backup_fallito = self._ultimo_backup_su_disco(), False
        self._da_eseguire = queue.Queue()
        self._ferma_backup = threading.Event()
        self._in_chiusura, self._domanda_chiusura = False, None
        self._ultimo_tasto, self._caratteri_persi = 0, False
        self._in_corso, self._ridimensiona = 0, None
        self.ciclo_in_corso = self._premuto = False
        self._ciclo_ancora, self._prossimo_ciclo, self._da_rinfrescare = False, None, None
        self._ora_ciclo = 0         # quando scatta il ciclo in attesa
        if negozio:
            self.scrivi(ordini_online.ripara)
        self._apertura = datetime.datetime.now(datetime.timezone.utc)
        self._leggi_sito()
        self._costruisci()

        for nome, colori in LAVORI.items():
            root.bind(f'<{colori.tasto}>', lambda e, nome=nome: self.vai(nome))
        root.bind('<Key>', self._tasto)
        root.bind('<ButtonPress-1>', lambda e: self._mouse(True))
        root.bind('<ButtonRelease-1>', lambda e: (self._mouse(False), self.pagina.clic(e)))
        root.bind('<Configure>', self._misura_cambiata)
        root.protocol('WM_DELETE_WINDOW', self.chiedi_chiusura)
        self.vai('Vendita')

    def _costruisci(self):
        # Menu e finestra di salvataggio di sistema seguono lo stesso carattere e la stessa scala.
        for nome in ('TkDefaultFont', 'TkTextFont', 'TkMenuFont', 'TkHeadingFont'):
            tkfont.nametofont(nome, root=self.root).configure(family=stile.famiglia, size=-px(15))
        self.linguette = Linguette(self)
        self.linguette.pack(side='top', fill='x')
        self._costruisci_piede()
        self.area = tk.Frame(self.root, bg=FONDO)
        self.area.pack(side='top', fill='both', expand=True)
        self._pagine = {classe.nome: classe(self) for classe in PAGINE + ((Online,) if self.negozio else ())}

    def _misura_cambiata(self, evento):
        if evento.widget is self.root:
            if self._ridimensiona:
                self.root.after_cancel(self._ridimensiona)
            self._ridimensiona = self.root.after(250, self._adatta)

    def _adatta(self):
        """Finito di ridimensionare la finestra, rifà tutto alla scala giusta."""
        self._ridimensiona = None
        if self.bloccata or self.menu_aperto or self._in_corso:
            # Una domanda, una finestra o una stampa appartengono alle pagine di adesso: si aspetta.
            self._ridimensiona = self.root.after(500, self._adatta)
        elif stile.adatta(self.root.winfo_width(), self.root.winfo_height()):
            self._ricostruisci()

    def _ricostruisci(self):
        """Pagine nuove con dentro quello che c'era. Il carrello sta nell'applicazione e non si tocca."""
        attiva, stati = self.pagina.nome, {nome: pagina.stato() for nome, pagina in self._pagine.items()}
        self.pagina.esci()
        for parte in (self.linguette, self._piede, self.area):
            parte.destroy()
        self._costruisci()
        for nome, pagina in self._pagine.items():
            pagina.riprendi(stati[nome])
        self.pagina = self._pagine[attiva]
        self.pagina.pack(fill='both', expand=True)
        self.linguette.disegna()
        self.pagina.aggiorna()
        self.pagina.fuoco()

    def _misura_finestra(self):
        root = self.root
        w = min(px(1366), root.winfo_screenwidth())
        h = min(px(768), root.winfo_screenheight())
        root.geometry(f"{w}x{h}")
        root.minsize(min(px(stile.MINIMO[0]), w), min(px(stile.MINIMO[1]), h))
        try:
            root.attributes('-zoomed', True)
        except tk.TclError:             # esiste solo su X11
            pass

    def _costruisci_piede(self):
        piede = self._piede = tk.Frame(self.root, bg=FONDO, height=px(28))
        piede.pack(side='bottom', fill='x')
        piede.pack_propagate(False)
        tk.Frame(piede, bg=FILETTO, height=1).pack(side='top', fill='x')
        tk.Label(piede, text="Sviluppato da Giovanni Poggi", font=font(12), fg=GRIGIO, bg=FONDO).pack(
            side='left', padx=px(MARGINE))
        self._piede_backup = tk.Label(piede, font=font(12), bg=FONDO)
        self._piede_backup.pack(side='right', padx=px(MARGINE))
        self._piede_sito = tk.Label(piede, font=font(12, True), fg=ALLARME, bg=FONDO)
        self._piede_sito.pack(side='right')
        self._mostra_backup()
        self._mostra_sito()

    def avvia(self):
        """Parte solo a finestra pronta: da qui in poi lavorano anche i thread."""
        signal.signal(signal.SIGTERM, lambda *_: self.chiudi())
        threading.Thread(target=self._backup_periodico, daemon=True).start()
        self._svuota_coda()
        self.controlla_aggiornamenti(proponi=True)
        if self.negozio:
            self.sincronizza()

    # ------------------------------------------------------------ navigazione
    @property
    def bloccata(self):
        return self.finestra is not None or bool(self.pagina and self.pagina.occupata)

    @property
    def menu_aperto(self):
        # Senza grab_current(), che non riconosce i menu di Tk.
        return bool(self.root.tk.call('grab', 'current'))

    def vai(self, nome):
        if self.bloccata or (self.pagina and self.pagina.nome == nome):
            return
        if self.pagina:
            self.pagina.esci()
            self.pagina.pack_forget()
        self.pagina = self._pagine[nome]
        self.pagina.pack(fill='both', expand=True)
        self._leggi_sito()
        self.linguette.disegna()
        self.pagina.entra()

    def dati_cambiati(self, codici=None):
        """Dopo una scrittura: riallinea carrello, linguette e pagina.

        codici limita le righe del carrello da rileggere. Ritorna i nomi degli
        articoli nel carrello che hanno cambiato prezzo.
        """
        cambiati = []
        for riga in list(self.carrello.righe):
            if codici is None or riga.codice in codici:
                articolo = self.articolo_al_banco(riga.codice)
                if self.carrello.aggiorna(articolo):
                    cambiati.append(articolo.nome)
        self._leggi_sito()
        self.linguette.disegna()
        self.pagina.aggiorna()
        if self.negozio and (codici is None or codici):
            if self.ciclo_in_corso:
                self._ciclo_ancora = True       # quello in corso può aver già letto le giacenze di prima
            else:
                self._programma_ciclo(PRESTO)
        return cambiati

    def _tasto(self, evento):
        """Un codice letto con il cursore fuori posto finisce comunque nel campo codice."""
        self._ultimo_tasto = time.monotonic()
        finestra, pagina = self.finestra, self.pagina
        if finestra is None and pagina.occupata:
            pagina.tasto_bloccato(evento)
            return
        if isinstance(evento.widget, tk.Entry) and str(evento.widget['state']) == 'normal':
            return
        con_ctrl_o_alt = evento.state & 0x000C
        scrive = not con_ctrl_o_alt and evento.char.isprintable() and bool(evento.char.strip())
        campo = finestra.codice if finestra else pagina.codice
        if campo:
            if scrive:
                entrata = campo.entry
                campo.fuoco()
                if entrata.selection_present():
                    entrata.delete('sel.first', 'sel.last')
                entrata.insert('end', evento.char)
        elif scrive:
            self._caratteri_persi = True
        elif evento.keysym in ('Return', 'KP_Enter') and self._caratteri_persi:
            # Qui un codice non può arrivare a nessuno: va detto, o si crede letto.
            self._caratteri_persi = False
            if finestra:
                finestra.lettura_persa()
            else:
                pagina.errore("Codice non letto", "Per venderlo premi F1, poi rileggilo.")

    def _errore_imprevisto(self, tipo, valore, traccia):
        logger.error("Errore imprevisto", exc_info=(tipo, valore, traccia))
        if self.pagina and not self._in_chiusura:
            try:
                self.pagina.errore("Qualcosa non ha funzionato",
                                   f"{valore}. I dettagli sono in {os.path.basename(LOG_PATH)}.")
            except Exception:
                logger.exception("Impossibile mostrare l'errore")

    # ------------------------------------------------------------ database
    @contextmanager
    def _transazione(self):
        """Commit solo se il blocco finisce senza eccezioni, altrimenti niente resta scritto."""
        with self.db_lock:
            cursore = self.conn.cursor()
            try:
                yield cursore
                self.conn.commit()
            except BaseException:
                self.conn.rollback()
                raise

    def leggi(self, funzione, *argomenti):
        """funzione(conn, *argomenti)"""
        with self.db_lock:
            return funzione(self.conn, *argomenti)

    def scrivi(self, azione):
        """azione(cursor) come una sola transazione; le eccezioni arrivano a chi chiama."""
        with self._transazione() as cursore:
            return azione(cursore)

    # ------------------------------------------------------------ lavori in sottofondo
    def in_sottofondo(self, lavoro, al_termine, di_pagina=True):
        """lavoro() gira in un thread; al_termine(risultato) torna sul thread grafico.
        di_pagina: al_termine usa la pagina che l'ha chiesto, che fino ad allora non va rifatta."""
        def finito(risultato):
            self._in_corso -= di_pagina
            al_termine(risultato)

        def esegui():
            risultato = lavoro()
            self.sul_thread_grafico(lambda: finito(risultato))
        self._in_corso += di_pagina
        threading.Thread(target=esegui, daemon=True).start()

    def sul_thread_grafico(self, funzione):
        # Tk non va toccato dagli altri thread, nemmeno con after: si passa da una coda.
        self._da_eseguire.put(funzione)

    def _svuota_coda(self):
        # Il giro regolare serve anche a Python per accorgersi di un SIGTERM a finestra ferma.
        self.root.after(100, self._svuota_coda)
        while not self._da_eseguire.empty():
            self._da_eseguire.get()()

    # ------------------------------------------------------------ vendita online
    def _leggi_sito(self):
        """Quello che linguette, piede e pagine mostrano degli ordini e del sito."""
        if self.negozio:
            self.ordini, self.stato_sito = self.leggi(ordini_online.conteggi), self.leggi(stato_sito)
        else:
            self.ordini, self.stato_sito = ordini_online.Conteggi(0, 0, 0, None), None

    @property
    def sito_fermo(self):
        """Il sito non riceve le quantità da troppo tempo. Conta il tempo a programma aperto, non la notte."""
        if not self.negozio:
            return False
        if self.stato_sito.guasto == ACCESSO:
            return True
        ultimo = self._apertura
        if self.stato_sito.ultimo_ciclo:
            ultimo = max(ultimo, datetime.datetime.strptime(self.stato_sito.ultimo_ciclo, '%Y-%m-%d %H:%M:%S').replace(
                tzinfo=datetime.timezone.utc))
        return (datetime.datetime.now(datetime.timezone.utc) - ultimo).total_seconds() > SITO_FERMO

    def _mostra_sito(self):
        testo = ''
        if self.sito_fermo:
            ultimo = self.stato_sito.ultimo_ciclo
            testo = f"Sito non aggiornato da {operazioni.quando(ultimo)}" if ultimo else "Sito non aggiornato"
        self._piede_sito.configure(text=testo.replace(' da oggi alle', ' dalle').replace(' da il ', ' dal '))

    def in_vendita_online(self, codice):
        return bool(self.negozio) and self.leggi(negozio_online.conto, codice).in_vendita

    def articolo_al_banco(self, codice):
        """L'articolo come lo vede chi vende: con i pezzi promessi online, su cui il negozio ha la precedenza."""
        return self.leggi(ordini_online.articolo_al_banco if self.negozio else operazioni.leggi_articolo, codice)

    def impegni(self, codice, deposito):
        """(numero, pezzi) degli ordini online che devono ancora prendere questo articolo da quel deposito."""
        return self.leggi(ordini_online.impegni, codice, deposito) if self.negozio else []

    def riprova_ordini(self):
        """È arrivata merce o è stata corretta: i numeri degli ordini fermi che adesso ripartono."""
        if not self.negozio:
            return []
        # Dal database e non da self.ordini, che può essere di prima dell'ultimo ciclo.
        fermi = {sospeso.ordine.id: sospeso.ordine.numero for sospeso in self.leggi(negozio_online.ordini_sospesi)}
        if not fermi:
            return []
        try:
            self.scrivi(negozio_online.riprova_sospesi)
        except sqlite3.Error:
            logger.exception("Ordini online non riprovati")     # lo rifà il prossimo ciclo
            return []
        restano = {sospeso.ordine.id for sospeso in self.leggi(negozio_online.ordini_sospesi)}
        return [numero for id_, numero in fermi.items() if id_ not in restano]

    def vai_a_ordine(self, id_ordine):
        self.vai('Online')
        self.pagina.mostra_ordine(id_ordine)

    def _programma_ciclo(self, secondi):
        """Uno solo in attesa: dopo una raffica di vendite se ne fa uno. Quello già previsto non si rimanda mai."""
        ora = time.monotonic() + secondi
        if self._prossimo_ciclo:
            if self._ora_ciclo <= ora:
                return
            self.root.after_cancel(self._prossimo_ciclo)
        self._ora_ciclo, self._prossimo_ciclo = ora, self.root.after(int(secondi * 1000), self.sincronizza)

    def sincronizza(self):
        """Un ciclo in sottofondo, mai due insieme."""
        if self.ciclo_in_corso:
            self._ciclo_ancora = True
            return
        if self._prossimo_ciclo:
            self.root.after_cancel(self._prossimo_ciclo)
            self._prossimo_ciclo = None
        self.ciclo_in_corso = True

        def ciclo():
            try:
                sincronizza_e_annota(self.leggi, self.scrivi, self.negozio)
            except NegozioIrraggiungibile as err:
                logger.info("Sito non raggiunto: %s", err)
            except Exception:
                if not self._in_chiusura:
                    logger.exception("Sincronizzazione con il sito fallita")

        def finito(_):
            self.ciclo_in_corso = False
            self._programma_ciclo(PRESTO if self._ciclo_ancora else INTERVALLO_SITO)
            self._ciclo_ancora = False
            self._rinfresca()
        self.in_sottofondo(ciclo, finito, di_pagina=False)

    def _mouse(self, premuto):
        self._premuto = premuto

    def _rinfresca(self):
        """Mostra quello che è arrivato dal sito. Numeri e avvisi subito, la pagina solo quando non sposta niente
        sotto le mani: il mouse può restare fermo su un elenco per ore."""
        if self._da_rinfrescare:
            self.root.after_cancel(self._da_rinfrescare)
            self._da_rinfrescare = None
        self._leggi_sito()
        self._mostra_sito()
        self.linguette.disegna()
        if self.bloccata or self.menu_aperto or self._premuto or self.pagina.mouse_su_un_elenco():
            self._da_rinfrescare = self.root.after(1000, self._rinfresca)
            return
        self.pagina.aggiorna()

    # ------------------------------------------------------------ backup
    @staticmethod
    def esegui_backup(destinazione):
        """Copia coerente con l'API di backup di SQLite, sostituita in modo atomico.

        Usa una connessione dedicata: in WAL vede i dati committati e non si
        scontra con una transazione aperta dalla cassa.
        """
        temporaneo = destinazione + '.tmp'
        with closing(sqlite3.connect(DB_PATH, timeout=DB_TIMEOUT)) as sorgente, \
                closing(sqlite3.connect(temporaneo)) as copia:
            sorgente.backup(copia)
        os.replace(temporaneo, destinazione)
        return destinazione

    def _backup_rolling(self):
        """Ritorna l'errore, o None se il backup è riuscito."""
        try:
            adesso = datetime.datetime.now().strftime("%Y%m%d_%H%M")
            self.esegui_backup(os.path.join(BACKUP_ROLLING_DIR, f'backup_{adesso}.db'))
            copie = sorted(glob.glob(os.path.join(BACKUP_ROLLING_DIR, 'backup_*.db')), key=os.path.getmtime)
            for vecchia in copie[:-MAX_BACKUP_ROLLING]:
                os.remove(vecchia)
            return None
        except (sqlite3.Error, OSError) as err:
            logger.exception("Backup fallito")
            return err

    def _backup_periodico(self):
        while not self._ferma_backup.wait(INTERVALLO_BACKUP):
            errore = self._backup_rolling()
            self.sul_thread_grafico(lambda errore=errore: self._backup_finito(errore))

    def backup_adesso(self, al_termine):
        """al_termine(errore oppure None)"""
        def finito(errore):
            self._backup_finito(errore)
            al_termine(errore)
        self.in_sottofondo(self._backup_rolling, finito)

    def _backup_finito(self, errore):
        self.backup_fallito = errore is not None
        if errore:
            self.stato_backup = f"Backup non riuscito alle {datetime.datetime.now():%H:%M}: {errore}"
        else:
            self.stato_backup = f"Ultimo backup alle {datetime.datetime.now():%H:%M}"
        self._mostra_backup()
        if self.pagina.nome == 'Riepilogo':
            self.pagina.aggiorna()

    def _mostra_backup(self):
        self._piede_backup.configure(text=self.stato_backup, fg=ALLARME if self.backup_fallito else GRIGIO)

    @staticmethod
    def _ultimo_backup_su_disco():
        copie = [f for cartella in (BACKUP_DIR, BACKUP_ROLLING_DIR, BACKUP_DAILY_DIR)
                 for f in glob.glob(os.path.join(cartella, '*.db'))]
        if not copie:
            return "Nessun backup ancora"
        quando = datetime.datetime.fromtimestamp(max(map(os.path.getmtime, copie)))
        giorni = (datetime.date.today() - quando.date()).days
        giorno = {0: '', 1: 'ieri '}.get(giorni, f"{quando:%d/%m/%Y} ")
        return f"Ultimo backup {giorno}alle {quando:%H:%M}"

    # ------------------------------------------------------------ aggiornamenti
    def controlla_aggiornamenti(self, al_termine=None, proponi=False):
        """In sottofondo: la rete non deve bloccare la cassa. al_termine(EsitoControllo)."""
        self.stato_aggiornamento = "Controllo in corso"

        def finito(esito):
            self.esito_aggiornamento = esito
            self.stato_aggiornamento = {
                aggiornamento.AGGIORNATO: "Il programma è all'ultima versione",
                aggiornamento.DISPONIBILE: "È disponibile una nuova versione",
                aggiornamento.AVANTI: "Questa copia ha modifiche non ancora pubblicate",
                aggiornamento.DIVERGENTE: "Versione divergente: serve riallinea.py",
                aggiornamento.NON_DISPONIBILE: "Aggiornamento automatico non disponibile",
            }.get(esito.stato, "Controllo non riuscito, forse manca la rete")
            logger.info("Controllo aggiornamenti: %s - %s", esito.stato, esito.messaggio)
            if self.pagina.nome == 'Riepilogo':
                self.pagina.aggiorna()
            if al_termine:
                al_termine(esito)
            if proponi and esito.stato == aggiornamento.DISPONIBILE:
                self._proponi_aggiornamento()
        self.in_sottofondo(aggiornamento.controlla, finito, di_pagina=al_termine is not None)

    def _proponi_aggiornamento(self):
        """Aspetta un momento libero: mai sopra una vendita o una domanda."""
        if self.esito_aggiornamento.stato != aggiornamento.DISPONIBILE:
            return                      # un controllo fatto nel frattempo ha cambiato le cose
        if self.bloccata or not self.carrello.vuoto or self._in_uso() or self.pagina.nome == 'Online':
            self.root.after(2000, self._proponi_aggiornamento)
        else:
            FinestraAggiornamento(self, self.esito_aggiornamento)

    def _in_uso(self):
        """Si leggono codici, si scrive in un campo o c'è un menu aperto."""
        if time.monotonic() - self._ultimo_tasto < PAUSA or self.menu_aperto:
            return True
        qui, codice = self.root.focus_lastfor(), self.pagina.codice
        return bool(codice and codice.valore) or (isinstance(qui, tk.Entry) and bool(qui.get()))

    def applica_aggiornamento(self):
        """Backup, aggiornamento e riavvio. Ritorna il messaggio d'errore se non riesce."""
        try:
            adesso = datetime.datetime.now().strftime("%Y%m%d_%H%M")
            self.esegui_backup(os.path.join(BACKUP_DAILY_DIR, f'pre_aggiornamento_{adesso}.db'))
        except (sqlite3.Error, OSError) as err:
            logger.exception("Backup prima dell'aggiornamento fallito")
            return f"Il backup non è riuscito, quindi non ho aggiornato: {err}"
        riuscito, messaggio, _ = aggiornamento.applica()
        logger.info("Aggiornamento applicato=%s: %s", riuscito, messaggio)
        if not riuscito:
            return messaggio
        self._spegni()
        os.execv(sys.executable, [sys.executable] + sys.argv)

    # ------------------------------------------------------------ etichette
    def stampa_etichetta(self, codice, al_termine):
        """al_termine(riuscito, messaggio)"""
        def stampa():
            try:
                from stampa_etichetta_brother import stampa_etichetta_articolo
                return stampa_etichetta_articolo(codice)
            except Exception as err:
                logger.exception("Stampa dell'etichetta fallita")
                return False, str(err)
        self.in_sottofondo(stampa, lambda risultato: al_termine(*risultato))

    # ------------------------------------------------------------ chiusura
    def chiedi_chiusura(self):
        """La X della finestra. Lo spegnimento serale passa invece da chiudi(), senza domande."""
        if self.carrello.vuoto:
            self.chiudi()
        elif not (self._domanda_chiusura and self._domanda_chiusura.winfo_exists()):
            self._domanda_chiusura = conferma(
                self, "Chiudere il programma?", "Il carrello non viene conservato.",
                [("Pezzi non pagati", str(self.carrello.pezzi)), ("Totale", euro(self.carrello.totale))],
                "Non chiudere", "Chiudi il programma", self.chiudi, self.pagina.colori)

    def chiudi(self):
        if self._in_chiusura:
            return
        self._in_chiusura = True
        try:
            self.esegui_backup(os.path.join(BACKUP_DIR, 'latest_backup.db'))
            self.esegui_backup(os.path.join(BACKUP_DAILY_DIR, f'backup_{datetime.date.today():%Y%m%d}.db'))
        except (sqlite3.Error, OSError):
            logger.exception("Backup di chiusura fallito")
        self._spegni()

    def _spegni(self):
        self._in_chiusura = True
        self._ferma_backup.set()
        with self.db_lock:
            self.conn.close()
        self.root.destroy()


def crea(negozio=None):
    """Prepara database e finestra. Se qualcosa fallisce non lascia finestre a metà."""
    inizializza_database()
    root = tk.Tk(className='Gestionale')
    try:
        return Applicazione(root, negozio)
    except BaseException:
        root.destroy()
        raise
