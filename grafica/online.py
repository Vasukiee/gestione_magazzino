"""Vendita online: la pagina degli ordini e le sue finestre.

La pagina esiste solo se la vendita online è attiva. Il campo codice ha un solo
significato in tutte le viste: il codice di un pezzo appena preso per un pacco.
"""
import time
import tkinter as tk

import negozio_online
import ordini_online
from inventario import BOX, NEGOZIO, OperazioneNonValida, ValoreNonValido, euro, parse_quantita
from negozio_online import CODICE, IN_ATTESA, PEZZI, SENZA_CODICE
from operazioni import leggi_articolo, quando
from ordini_online import ANNULLATO, ATTESA, FERMO, GIA_PRESO, NON_RICHIESTO, PRESO, PRONTO, SPEDITO, VARIANTE
from sconti import varianti
from sincronizzazione import ACCESSO, ERRORE, a_rischio

from .componenti import MARGINE, TROPPO_PRESTO, Azione, Campo, Cella, Colonna, Lista, Opzione, Pulsante, Riga, conferma, etichetta
from .finestre import _Modulo
from .gestione import ModificaArticolo
from .pagina import DESTRA, X_CODICE, Pagina
from .stile import (ALLARME, FILETTO, FONDO, GRIGIO, INCHIOSTRO, NEUTRO, accorcia, larghezza, px)

LARGA = DESTRA - MARGINE
PREPARARE, RISOLVERE, CONCLUSI = 'preparare', 'risolvere', 'conclusi'
# Voci di Da risolvere che non sono ordini
SITO, CODICI = ('voce', 'sito'), ('voce', 'codici')
DOVE = {BOX: "nel Box", NEGOZIO: "in Negozio"}
ANNULLATO_SU_SHOPIFY = "Annullato su Shopify"


def _pezzi(n):
    return "1 pezzo" if n == 1 else f"{n} pezzi"


def _importo(ordine):
    return euro(sum(riga.importo for riga in ordine.righe if riga.merce))


def _alcuni(voci, quante=4):
    """'a, b, c e altri 5': un elenco lungo non deve spingere fuori la domanda."""
    altre = len(voci) - quante
    return ', '.join(voci) if altre <= 0 else f"{', '.join(voci[:quante])} e altri {altre}"


def _maiuscola(testo):
    return testo[:1].upper() + testo[1:]


class _Elenco(Lista):
    """Una Lista con dentro anche i titoli dei gruppi, che non si possono scegliere."""

    def _scegli(self, chiave):
        if chiave[0] != 'gruppo':
            super()._scegli(chiave)

    def _sposta_selezione(self, passo):
        """Le frecce saltano i titoli."""
        scelte = [riga.chiave for riga in self._righe if riga.chiave[0] != 'gruppo']
        if self._attivo and scelte:
            i = scelte.index(self.selezionata) + passo if self.selezionata in scelte else 0
            self._scegli(scelte[max(0, min(len(scelte) - 1, i))])
        return 'break'


class Online(Pagina):
    nome = 'Online'
    colori = NEUTRO
    con_laterale = True
    VISTE = {PREPARARE: "Da preparare", RISOLVERE: "Da risolvere", CONCLUSI: "Conclusi"}

    def __init__(self, app):
        super().__init__(app)
        self._vista, self._scelto = PREPARARE, None     # la chiave della riga, o l'id di un ordine in Da preparare
        self._letto = self._codice_letto = None         # ordine e articolo dell'ultima lettura accettata
        self._prima_riga = True                         # entrando in una vista si sceglie da sola la prima riga
        self._toccato = -TROPPO_PRESTO                  # quando si è rimesso qualcosa
        self._riposo = True                             # la riga di esito dice solo com'è l'elenco
        self.lettura("Codice del pezzo preso", self._leggi_pezzo, con_quantita=False)
        self._mostra = etichetta(self.fascia, "Mostra", 14)
        self._tasti = {vista: Pulsante(self.fascia, testo, lambda vista=vista: self._cambia_vista(vista),
                                       tacca=vista == RISOLVERE) for vista, testo in self.VISTE.items()}
        nome = Colonna('nome', "Pezzi da prendere", 24, dimensione=17, peso='bold')
        ordine = Colonna('ordine', "Ordine", 24, dimensione=17, peso='bold')
        self._elenchi = {
            PREPARARE: _Elenco(self.centro, [nome, Colonna('ordine', "Ordine", -440, dimensione=17),
                                             Colonna('pezzi', "Pezzi", -276, 'e', 17, 'bold')],
                               [Azione('trova', "Non si trova", -24, 124, self._non_si_trova, 36),
                                Azione('rimetti', "Rimetti", -156, 92, self._rimetti, 36)],
                               altezza_riga=54, selezionabile=True, su_selezione=self._selezionato),
            RISOLVERE: _Elenco(self.centro, [ordine, Colonna('articolo', "Articolo", 190, dimensione=17),
                                             Colonna('stato', "Che cosa manca", -352, dimensione=16)],
                               altezza_riga=60, selezionabile=True, su_selezione=self._selezionato),
            CONCLUSI: _Elenco(self.centro, [ordine, Colonna('articolo', "Articoli", 190, dimensione=17),
                                            Colonna('stato', "Com'è finito", -352, dimensione=16)],
                              altezza_riga=60, selezionabile=True, su_selezione=self._selezionato),
        }
        self._vuoto = etichetta(self.centro, '', 17, colore=GRIGIO, wraplength=px(620), justify='center')
        self._lato = None
        self.laterale.bind('<Configure>', self._lato_cambiato)
        self._alto_lato = 0
        self._righe = {}                                # chiave della riga -> quello che mostra

    # -- fascia
    def _disponi(self, evento):
        super()._disponi(evento)
        self._disponi_tasti()

    def _disponi_tasti(self):
        fine, vuoto = self.fascia.winfo_width() - px(MARGINE), px(8)
        larghi = [larghezza(self._testo_tasto(vista), 16, True) + px(60 if vista == RISOLVERE else 36) for vista in self._tasti]
        inizio = x = fine - sum(larghi) - 2 * vuoto
        for tasto, largo in zip(self._tasti.values(), larghi):
            tasto.place(x=x, y=px(38), width=largo, height=px(56))
            x += largo + vuoto
        self._mostra.place(x=inizio, y=px(22), anchor='w')
        self.codice.place_configure(width=min(px(620), inizio - px(16 + X_CODICE)))

    def _testo_tasto(self, vista):
        conteggi = self.app.ordini
        numero = {PREPARARE: conteggi.da_preparare, RISOLVERE: conteggi.da_risolvere}.get(vista)
        return self.VISTE[vista] + (f" ({numero})" if numero is not None else '')

    # -- pagina
    def entra(self):
        self.codice.imposta('')
        self._letto = self._scelto = None
        self._riposo = self._prima_riga = True
        if self.app.ordini.da_risolvere and not self.app.ordini.da_preparare:
            self._vista = RISOLVERE
        elif self._vista == CONCLUSI or not self.app.ordini.da_risolvere:
            self._vista = PREPARARE
        super().entra()

    def stato(self):
        return dict(super().stato(), vista=self._vista, scelto=self._scelto, letto=self._letto, riposo=self._riposo)

    def riprendi(self, stato):
        super().riprendi(stato)
        self._vista, self._scelto, self._letto = stato['vista'], stato['scelto'], stato['letto']
        self._riposo = stato['riposo']

    def mostra_ordine(self, id_ordine):
        """Apre la vista in cui si trova un ordine e lo sceglie."""
        pezzi = {p.id_ordine for p in self.app.leggi(ordini_online.pezzi_da_preparare)}
        sospesi = {s.ordine.id for s in self.app.leggi(negozio_online.ordini_sospesi)}
        self._vista = PREPARARE if id_ordine in pezzi else RISOLVERE if id_ordine in sospesi else CONCLUSI
        self._scelto, self._letto, self._riposo = self._chiave(id_ordine), None, True
        self.aggiorna()

    def _chiave(self, id_ordine):
        return id_ordine if self._vista == PREPARARE else ('ordine', id_ordine)

    def _cambia_vista(self, vista):
        self._vista, self._scelto, self._letto, self._riposo, self._prima_riga = vista, None, None, True, True
        self.aggiorna()
        self.fuoco()

    def esito(self, *argomenti, **opzioni):
        self._riposo = False
        super().esito(*argomenti, **opzioni)

    def aggiorna(self):
        stato = self.app.stato_sito
        self.intesta(self.nome, "sito non aggiornato" if self.app.sito_fermo else
                     f"sito aggiornato {quando(stato.ultimo_ciclo).replace('oggi ', '')}" if stato.ultimo_ciclo else
                     "sito da collegare")
        for vista, tasto in self._tasti.items():
            tasto.configura(testo=self._testo_tasto(vista), pieno=INCHIOSTRO if vista == self._vista else None)
        self._disponi_tasti()
        for vista, elenco in self._elenchi.items():
            if vista != self._vista:
                elenco.pack_forget()
        elenco = self._elenchi[self._vista]
        righe = {PREPARARE: self._righe_preparare, RISOLVERE: self._righe_risolvere, CONCLUSI: self._righe_conclusi}[self._vista]()
        elenco.mostra(righe)
        elenco.pack(side='top', fill='both', expand=True)
        self._scegli_riga(elenco)
        if self._riposo:
            super().esito(*self._a_riposo())
        self._vuoto.configure(text=self._perche_vuoto())
        if righe:
            self._vuoto.place_forget()
        else:
            self._vuoto.place(relx=0.5, y=px(78 + 120), anchor='n')
            self._vuoto.lift()
        self._mostra_lato()

    def _scegli_riga(self, elenco):
        """Tiene la scelta di prima. Se l'ordine scelto sparisce non se ne sceglie un altro: il pulsante sotto
        il mouse passerebbe a lui."""
        if self._vista == PREPARARE:
            presenti = {pezzo.id_ordine for chiave, pezzo in self._righe.items() if chiave[0] != 'gruppo'}
            if self._scelto not in presenti and self._scelto != self._letto:
                self._scelto = None
            tenuta = elenco.selezionata
            sue = [chiave for chiave in self._righe if chiave[0] == self._scelto]
            if self._codice_letto:                      # la riga in vista è quella del pezzo appena letto
                elenco.seleziona(next((chiave for chiave in sue if chiave[1] == self._codice_letto), None))
                self._codice_letto = None
            elif tenuta is None or tenuta[0] != self._scelto:
                elenco.seleziona(next(iter(sue), None))
            return
        if self._scelto not in self._righe:
            self._scelto = next(iter(self._righe), None) if self._prima_riga else None
        self._prima_riga = False
        if elenco.selezionata != self._scelto:          # riselezionarla riporterebbe indietro chi ha fatto scorrere
            elenco.seleziona(self._scelto)

    def _a_riposo(self):
        if self._vista == PREPARARE:
            if not self._righe:
                return "Nessun ordine da preparare", "Quando ne arriva uno compare qui."
            restano = sum(pezzo.mancano for chiave, pezzo in self._righe.items() if chiave[0] != 'gruppo')
            return f"{_pezzi(restano)} da prendere", "Prendi un pezzo e leggi il suo codice: qui vedrai in quale pacco va."
        if self._vista == RISOLVERE:
            n = self.app.ordini.da_risolvere
            titolo = {0: "Nessun ordine da risolvere", 1: "1 ordine da risolvere"}.get(n, f"{n} ordini da risolvere")
            return titolo, "Scegli una riga dall'elenco. Per preparare i pacchi leggi il pezzo preso."
        n = len(self._righe)
        titolo = {0: "Nessun ordine concluso", 1: "1 ordine concluso"}.get(n, f"{n} ordini conclusi")
        return titolo, f"Quelli degli ultimi {ordini_online.GIORNI_CONCLUSI} giorni, dal più recente."

    def _perche_vuoto(self):
        return {PREPARARE: "Nessun ordine da preparare.", RISOLVERE: "Non c'è niente da risolvere.",
                CONCLUSI: "Nessun ordine concluso."}[self._vista]

    # -- righe degli elenchi
    def _righe_preparare(self):
        self._righe, righe = {}, []
        pezzi = self.app.leggi(ordini_online.pezzi_da_preparare)
        gruppi = [(deposito, [p for p in pezzi if p.deposito == deposito]) for deposito in (BOX, NEGOZIO)]
        # Finito il giro in un deposito, l'altro sale in cima.
        for deposito, suoi in sorted(gruppi, key=lambda g: not any(p.mancano for p in g[1])):
            if not suoi:
                continue
            restano = sum(p.mancano for p in suoi)
            chiave = ('gruppo', deposito)
            self._righe[chiave] = None
            righe.append(Riga(chiave, {'nome': f"Da prendere {DOVE[deposito]} ({restano})"}, {'trova': None, 'rimetti': None}, NEUTRO.velo))
            for pezzo in suoi:
                articolo = self.app.leggi(leggi_articolo, pezzo.codice)
                chiave = (pezzo.id_ordine, pezzo.codice, pezzo.deposito)
                self._righe[chiave] = pezzo
                variante = ', '.join(filter(None, (articolo.variante, '' if articolo.attivo else "articolo archiviato")))
                quanti = Cella(str(pezzo.mancano), f"{pezzo.presi} preso" if pezzo.presi == 1 else f"{pezzo.presi} presi"
                               if pezzo.presi else '') if pezzo.mancano else "Preso"
                righe.append(Riga(chiave, {'nome': Cella(articolo.descrizione, variante), 'ordine': pezzo.numero, 'pezzi': quanti},
                                  {**({} if pezzo.mancano else {'trova': None}), **({} if pezzo.presi else {'rimetti': None})},
                                  None, not pezzo.mancano))
        return righe

    def _righe_risolvere(self):
        self._righe, righe = {}, []

        def aggiungi(chiave, dato, ordine, articolo, stato, problema=True):
            self._righe[chiave] = dato
            righe.append(Riga(chiave, {'ordine': ordine, 'articolo': articolo, 'stato': Cella(
                stato, colore=ALLARME if problema else GRIGIO, segno=ALLARME if problema else None)}))
        sito = self.app.stato_sito
        if self.app.sito_fermo:
            aggiungi(SITO, None, "Sito", "Sito non aggiornato", {ACCESSO: "Accesso rifiutato", ERRORE: "Errore nel collegamento"}.get(sito.guasto, "Manca la rete"))
        riporre = {}
        for pezzo in self.app.leggi(ordini_online.da_riporre):
            riporre.setdefault(pezzo.id_ordine, []).append(pezzo)
        for id_ordine, pezzi in riporre.items():
            primo, altri = pezzi[0], len(pezzi) - 1
            nome = self.app.leggi(leggi_articolo, primo.codice).nome
            aggiungi(('riporre', id_ordine), pezzi, Cella(primo.numero, quando(primo.data_ora).replace(' alle', '')),
                     nome + ('' if not altri else " e un altro" if altri == 1 else f" e altri {altri}"), "Da rimettere a posto")
        attese = []
        for sospeso in self.app.leggi(negozio_online.ordini_sospesi):
            ordine = sospeso.ordine
            if sospeso.problema == IN_ATTESA:
                attese.append(ordine)
                continue
            motivi = [m for m in self.app.leggi(ordini_online.motivi, ordine.id) if m.tipo in (SENZA_CODICE, CODICE, PEZZI)]
            stato = "Codice da abbinare" if any(m.riga for m in motivi) else "Pezzi mancanti"
            aggiungi(('ordine', ordine.id), (ordine, motivi), Cella(ordine.numero, quando(ordine.data_ora).replace(' alle', '')),
                     self._articoli(ordine, motivi[0] if motivi else None), stato)
        for ordine in attese:
            aggiungi(('ordine', ordine.id), (ordine, []), Cella(ordine.numero, quando(ordine.data_ora).replace(' alle', '')),
                     self._articoli(ordine), "In attesa del pagamento", False)
        quanti = len(sito.assenti) + len(sito.doppi)
        if quanti:
            aggiungi(CODICI, None, "Codici", "1 articolo da correggere sul sito" if quanti == 1 else
                     f"{quanti} articoli da correggere sul sito", "Avvisa chi cura il sito", False)
        return righe

    def _righe_conclusi(self):
        self._righe, righe = {}, []
        for concluso in self.app.leggi(ordini_online.conclusi):
            ordine = concluso.ordine
            chiave = ('ordine', ordine.id)
            self._righe[chiave] = concluso
            righe.append(Riga(chiave, {
                'ordine': Cella(ordine.numero, quando(ordine.data_ora).replace(' alle', '')), 'articolo': self._articoli(ordine),
                'stato': Cella(self._come(concluso), colore=GRIGIO)}))
        return righe

    @staticmethod
    def _come(concluso):
        come = {PRONTO: "Pronto", SPEDITO: "Spedito o ritirato", ANNULLATO: ANNULLATO_SU_SHOPIFY}[concluso.come]
        return come if concluso.come == ANNULLATO else f"{come} {quando(concluso.quando)}"

    def _nome_riga(self, riga):
        articolo = self.app.leggi(leggi_articolo, riga.sku)
        return articolo.nome if articolo else riga.descrizione

    def _articoli(self, ordine, motivo=None):
        """Il nome del primo articolo, o di quello che ferma l'ordine, e quanti altri ce ne sono."""
        righe = [riga for riga in ordine.righe if riga.merce]
        prima = next((r for r in righe if motivo and (r == motivo.riga or motivo.codice and r.sku == motivo.codice)), righe[0])
        altri = len(righe) - 1
        return self._nome_riga(prima) + ('' if not altri else " e un altro" if altri == 1 else f" e altri {altri}")

    # -- lettura
    def _leggi_pezzo(self):
        codice = self.codice.valore.strip()
        self.codice.imposta('')
        if not codice:
            return
        riuscito, esito = self.scrivi(lambda c: ordini_online.prendi(c, codice))
        if riuscito:
            self._vista = PREPARARE
            accettata = esito.tipo in (PRESO, PRONTO)
            self._letto, self._codice_letto = (esito.id_ordine, codice) if accettata else (None, None)
            if esito.id_ordine:
                self._scelto = esito.id_ordine
            self._racconta(codice, esito)
            self.app.dati_cambiati([])
        self.fuoco()

    def _racconta(self, codice, esito):
        numero = esito.numero or ''
        vendita = '' if self.app.carrello.vuoto else " Hai anche una vendita in corso: premi F1 per riprenderla."
        nudo = numero.lstrip('#')
        if esito.tipo == PRESO:
            manca = "manca ancora 1 pezzo" if esito.mancano == 1 else f"mancano ancora {esito.mancano} pezzi"
            self.esito(f"Preso: {esito.articolo.nome}", f"Ordine {numero}, {manca}. Scrivi {nudo} sul pacco.{vendita}")
        elif esito.tipo == PRONTO:
            self.esito(f"Ordine {numero} pronto", f"{esito.articolo.nome}. Il pacco {nudo} è completo: mettilo da parte.{vendita}",
                       tono='riuscito')
        elif esito.tipo == VARIANTE:
            self.errore(f"Taglia o colore sbagliato: {esito.articolo.nome}",
                        f"L'ordine {numero} vuole {esito.atteso.variante or esito.atteso.nome}. Rimettilo a posto e prendi l'altro.")
        elif esito.tipo == GIA_PRESO:
            gia = "e l'hai già letto" if esito.chiesti == 1 else "e li hai già letti"
            self.errore(f"Già preso: {esito.articolo.nome}", f"L'ordine {numero} ne chiede {esito.chiesti} {gia}.")
        elif esito.tipo == FERMO:
            self.errore(f"È per l'ordine {numero}, che è fermo", f"{esito.articolo.nome}. Mettilo da parte, non venderlo. "
                        "Che cosa manca è scritto in Da risolvere.")
        elif esito.tipo == ATTESA:
            self.errore(f"L'ordine {numero} non è ancora pagato", f"{esito.articolo.nome}. Rimettilo a posto: si prepara quando arrivano i soldi.")
        elif esito.tipo == SPEDITO:
            self.errore(f"L'ordine {numero} risulta già spedito", f"{esito.articolo.nome}. Se questo è un altro pezzo, rimettilo a posto.")
        elif esito.tipo == NON_RICHIESTO:
            self.errore(f"Nessun ordine chiede {esito.articolo.nome}",
                        "Per venderlo premi F1, poi rileggilo." + (
                            f" Se invece è per l'ordine {esito.da_abbinare}, aprilo in Da risolvere." if esito.da_abbinare else ''))
        else:
            self.errore(f"Codice sconosciuto: {codice}", "Non è nel gestionale e nessun ordine lo chiede.")

    def _selezionato(self, chiave):
        self._scelto = chiave[0] if self._vista == PREPARARE else chiave
        if self._scelto != self._letto:
            self._letto = None
        self._mostra_lato()

    # -- colonna destra
    def _lato_cambiato(self, evento):
        if evento.widget is self.laterale and evento.height != self._alto_lato:
            self._alto_lato = evento.height
            if self._lato:
                self._mostra_lato()

    def _mostra_lato(self):
        """Si rifà ogni volta. I pulsanti stanno in fondo e si sistemano per primi: se manca spazio si taglia il testo."""
        if self._lato:
            self._lato.destroy()
        self._lato = tk.Frame(self.laterale, bg=FONDO)
        self._lato.place(x=px(MARGINE), y=0, width=px(LARGA), relheight=1)
        self._piede = tk.Frame(self._lato, bg=FONDO)
        self._piede.pack(side='bottom', fill='x', pady=(px(8), px(20)))
        self._sopra = tk.Frame(self._lato, bg=FONDO)
        self._sopra.pack(side='top', fill='both', expand=True)
        if self._vista == PREPARARE:
            if self._scelto:
                self._lato_preparare(self._scelto)
        elif self._scelto == SITO:
            self._lato_sito()
        elif self._scelto == CODICI:
            self._lato_codici()
        elif self._scelto and self._scelto[0] == 'riporre':
            self._lato_riporre(self._righe[self._scelto])
        elif self._scelto and self._vista == RISOLVERE:
            self._lato_risolvere(*self._righe[self._scelto])
        elif self._scelto:
            self._lato_concluso(self._righe[self._scelto])

    def _scritta(self, testo, n=15, grassetto=False, colore=INCHIOSTRO, sopra=0, sotto=0):
        scritta = etichetta(self._sopra, testo, n, grassetto, colore, wraplength=px(LARGA))
        scritta.pack(anchor='w', pady=(px(sopra), px(sotto)))
        return scritta

    def _filetto(self, sopra=8, sotto=8):
        tk.Frame(self._sopra, bg=FILETTO, height=1).pack(fill='x', pady=(px(sopra), px(sotto)))

    def _doppia(self, sinistra, destra, n=15, grassetto=False, colore=INCHIOSTRO, colore_destra=GRIGIO):
        riga = tk.Frame(self._sopra, bg=FONDO)
        riga.pack(fill='x', pady=(px(1), 0))
        spazio = px(LARGA) - larghezza(destra, 15, True) - px(12)
        etichetta(riga, accorcia(sinistra, n, spazio, grassetto), n, grassetto, colore).pack(side='left')
        etichetta(riga, destra, 15, colore_destra == ALLARME, colore_destra).pack(side='right')

    def _tasto(self, testo, comando, tipo='secondario', dove=None):
        tasto = Pulsante(dove or self._piede, testo, comando, tipo, LARGA, 48 if tipo != 'primario' else 52, 17 if tipo == 'primario' else 16)
        tasto.pack(side='top', fill='x', pady=(px(10), 0))
        return tasto

    def _quanti_ci_stanno(self, occupato, ciascuno):
        """Quante voci entrano nella colonna, tolto lo spazio già occupato."""
        return max(1, (self.laterale.winfo_height() - px(occupato)) // px(ciascuno))

    def _elenca(self, voci, posto, disegna, nome):
        """Le prime voci che ci stanno, poi quante altre ce ne sono."""
        mostrate = voci[:posto]
        for voce in mostrate:
            disegna(voce)
        altre = len(voci) - len(mostrate)
        if altre:
            self._scritta(f"e un altro {nome[0]}" if altre == 1 else f"e altri {altre} {nome[1]}", colore=GRIGIO)

    def _ricevuto(self, ordine, colore=INCHIOSTRO):
        pagato = "pagato" if ordine.pagato else "da pagare"
        self._scritta(f"Ricevuto {quando(ordine.data_ora)}, {pagato} {_importo(ordine)}", colore=colore)

    def _lato_preparare(self, id_ordine):
        ordine = self.app.leggi(negozio_online.leggi_ordine, id_ordine)
        pezzi = self.app.leggi(ordini_online.pezzi_dell_ordine, id_ordine)
        chiesti, presi = sum(p.chiesti for p in pezzi), sum(p.presi for p in pezzi)
        if self._letto == id_ordine:
            self._scritta("Metti nel pacco", 18, True, sopra=16)
            riga = tk.Frame(self._sopra, bg=FONDO)
            riga.pack(fill='x')
            quanti = f"{presi} su {chiesti}"
            misura = 64
            while misura > 24 and larghezza(ordine.numero, misura, True) > px(LARGA - 12) - larghezza(quanti, 17):
                misura -= 4
            etichetta(riga, ordine.numero, misura, True).pack(side='left')
            etichetta(riga, quanti, 17).pack(side='right', anchor='s', pady=(0, px(12)))
        else:
            self._scritta(f"Ordine {ordine.numero}", 24, True, sopra=14)
            self._scritta(f"{presi} su {_pezzi(chiesti)}" if presi else _pezzi(chiesti), 16)
        self._filetto()

        def disegna(pezzo):
            articolo = self.app.leggi(leggi_articolo, pezzo.codice)
            self._scritta(accorcia(articolo.nome, 17, px(LARGA), pezzo.mancano > 0), 17, pezzo.mancano > 0,
                          INCHIOSTRO if pezzo.mancano else GRIGIO)
            if not pezzo.mancano:
                stato = "Preso" if pezzo.chiesti == 1 else f"Presi {pezzo.chiesti}"
            else:
                stato = ("Manca, è " if pezzo.mancano == 1 else f"Mancano {pezzo.mancano}, ") + DOVE[pezzo.deposito]
            self._doppia(stato, pezzo.codice, 15, pezzo.mancano > 0, INCHIOSTRO if pezzo.mancano else GRIGIO)
            self._filetto()
        self._elenca(sorted(pezzi, key=lambda p: not p.mancano), self._quanti_ci_stanno(280, 74), disegna, ("articolo", "articoli"))
        if presi < chiesti:
            self._scritta("Letto l'ultimo pezzo, l'ordine è pronto da solo.")
        elif self._letto != id_ordine:                  # rimesso da preparare con dentro tutto
            self._scritta("I pezzi ci sono tutti. Controlla il pacco, poi premi È pronto.")
            self._tasto("È pronto", lambda: self._concludi(ordine), 'primario')
        self._ricevuto(ordine, GRIGIO)
        self._scritta("Indirizzo e spedizione sono su Shopify.", colore=GRIGIO)
        self._tasto(ANNULLATO_SU_SHOPIFY, lambda: self._chiedi_annullo(id_ordine), 'discreto')

    def _lato_riporre(self, pezzi):
        primo = pezzi[0]
        self._scritta(f"Ordine {primo.numero}", 24, True, sopra=14)
        self._scritta("È stato annullato su Shopify, ma il pacco era già cominciato. Disfalo e rimetti a posto:" if primo.annullato else
                      "È stato ridotto su Shopify. Togli dal pacco questi pezzi e rimettili a posto; il resto va spedito:")
        self._filetto()

        def disegna(pezzo):
            self._scritta(accorcia(self.app.leggi(leggi_articolo, pezzo.codice).nome, 17, px(LARGA), True), 17, True)
            self._doppia(f"{_pezzi(pezzo.pezzi)} {DOVE[pezzo.deposito]}", pezzo.codice)
            self._filetto()
        self._elenca(pezzi, self._quanti_ci_stanno(290, 68), disegna, ("articolo", "articoli"))
        self._scritta("In giacenza ci sono già.", colore=GRIGIO)
        self._tasto("Rimessi a posto", lambda: self._riposti(primo), 'primario')

    def _riposti(self, pezzo):
        self.fuoco()
        if self._troppo_presto():
            return
        riuscito, _ = self.scrivi(lambda c: ordini_online.riposti(c, pezzo.id_ordine))
        if riuscito:
            self._toccato = time.monotonic()
            self._scelto = None
            self.esito(f"Pezzi dell'ordine {pezzo.numero} rimessi a posto",
                       "L'ordine è tra i Conclusi." if pezzo.annullato else "Il resto del pacco va spedito.")
        self.app.dati_cambiati([])

    def _lato_risolvere(self, ordine, motivi):
        self._scritta(f"Ordine {ordine.numero}", 24, True, sopra=14)
        self._ricevuto(ordine)
        self._filetto()
        if ordine.evaso:
            self._scritta("Su Shopify risulta già spedito, ma qui la merce non è ancora scalata: finché non lo risolvi "
                          "il sito può venderla di nuovo.", sotto=6)
        if not motivi:
            self._scritta(self._articoli(ordine), 17, True, sotto=6)
            self._scritta("Quando risulta pagato passa da solo tra quelli da preparare.")
            self._scritta("Se è scaduto, annullalo su Shopify: qui si toglie da solo e i pezzi tornano sul sito.", sopra=6)

        pacco = self.app.leggi(ordini_online.nel_pacco, ordine.id)

        def disegna(motivo):
            if motivo.riga:
                self._scritta(accorcia(motivo.riga.descrizione, 17, px(LARGA), True), 17, True)
                codice = f"codice del sito {motivo.riga.sku_sito}" if motivo.riga.sku_sito else "sul sito non ha un codice"
                self._scritta(accorcia(codice, 15, px(LARGA)), colore=GRIGIO)
                self._scritta("Il codice non esiste nel gestionale" if motivo.tipo == CODICE else "Su Shopify manca il codice",
                              16, True, ALLARME)
            else:
                self._scritta(accorcia(self.app.leggi(leggi_articolo, motivo.codice).nome, 17, px(LARGA), True), 17, True)
                self._scritta(motivo.codice, colore=GRIGIO)
                serve = "Ne serve 1" if motivo.servono == 1 else f"Ne servono {motivo.servono}"
                risulta = "ne risulta 1" if motivo.risultano == 1 else f"ne risultano {motivo.risultano}"
                self._scritta(f"{serve}, {risulta}", 16, True, ALLARME)
                nel_pacco = sum(n for codice, _, n in pacco if codice == motivo.codice)
                if nel_pacco:
                    self._scritta("1 è già nel pacco" if nel_pacco == 1 else f"{nel_pacco} sono già nel pacco", grassetto=True)
            self._filetto()
        self._elenca(motivi, self._quanti_ci_stanno(330, 92), disegna, ("problema", "problemi"))
        if motivi:
            primo = motivi[0]
            if primo.riga:
                self._tasto("Abbina l'articolo", lambda: self._abbina(ordine, primo.riga), 'primario', self._sopra)
            else:
                self._tasto("Correggi i pezzi", lambda: self._correggi(primo.codice), 'primario', self._sopra)
                self._scritta("Se ne hai altri, correggi i pezzi. Se devono arrivare, basta caricarli: l'ordine riparte da solo.", sopra=10)
                if not ordine.evaso:
                    self._scritta("Se non arrivano, senti il cliente. Poi su Shopify togli l'articolo o annulla l'ordine: "
                                  "qui si aggiorna da solo.", sopra=6)
        self._tasto(ANNULLATO_SU_SHOPIFY, lambda: self._chiedi_annullo(ordine.id), 'discreto')

    def _lato_concluso(self, concluso):
        ordine = concluso.ordine
        self._scritta(f"Ordine {ordine.numero}", 24, True, sopra=14)
        self._scritta(_maiuscola(self._come(concluso)))
        self._filetto()

        def disegna(riga):
            self._scritta(accorcia(self._nome_riga(riga), 17, px(LARGA), True), 17, True)
            self._doppia(_pezzi(riga.quantita), riga.sku)
            self._filetto()
        self._elenca([riga for riga in ordine.righe if riga.merce], self._quanti_ci_stanno(330, 68), disegna, ("articolo", "articoli"))
        self._ricevuto(ordine, GRIGIO)
        if concluso.come == PRONTO:
            self._scritta("Se lo rimetti da preparare, i pezzi già letti restano presi.", colore=GRIGIO, sopra=6)
            self._tasto("Rimetti da preparare", lambda: self._riapri(ordine))
            self._tasto(ANNULLATO_SU_SHOPIFY, lambda: self._chiedi_annullo(ordine.id), 'discreto')
        elif concluso.come == ANNULLATO and not ordine.annullato:
            self._scritta("Se l'hai tolto per sbaglio, rimettilo. I codici abbinati a mano andranno scelti di nuovo.",
                          colore=GRIGIO, sopra=6)
            self._tasto("Rimetti l'ordine", lambda: self._riapri(ordine))

    def _lato_codici(self):
        sito = self.app.stato_sito
        voci = [(codice, "manca") for codice in sito.assenti] + [(codice, "doppio") for codice in sito.doppi]
        self._scritta("Codici da correggere sul sito", 20, True, sopra=16, sotto=6)

        def disegna(voce):
            codice, stato = voce
            articolo = self.app.leggi(leggi_articolo, codice)
            self._doppia(articolo.nome, stato, 16, colore_destra=ALLARME)
            self._scritta(codice, 14, colore=GRIGIO)
            self._filetto(4, 4)
        self._elenca(voci, self._quanti_ci_stanno(270, 56), disegna, ("articolo", "articoli"))
        self._scritta("Finché non sono a posto il sito non riceve le loro quantità. Manda l'elenco a chi cura il sito: "
                      "il codice va nel campo SKU, zeri compresi.", colore=GRIGIO, sopra=6)

        def esporta():
            righe = [(codice, *self._dati_articolo(codice), "Manca sul sito" if stato == "manca" else "Su più varianti del sito")
                     for codice, stato in voci]
            self.esporta_csv("Codici da correggere", 'codici_da_correggere',
                             ["Codice (SKU)", "Descrizione", "Colore", "Taglia", "Problema"], righe)
        self._tasto("Esporta l'elenco", esporta)

    def _dati_articolo(self, codice):
        articolo = self.app.leggi(leggi_articolo, codice)
        return articolo.descrizione, articolo.colore, articolo.taglia

    def _lato_sito(self):
        sito, rifiutato = self.app.stato_sito, self.app.stato_sito.guasto == ACCESSO
        self._scritta("Sito non aggiornato", 24, True, sopra=14)
        if sito.ultimo_ciclo:
            self._scritta(f"Ultimo aggiornamento {quando(sito.ultimo_ciclo)}", sotto=8)
        self._scritta("Shopify rifiuta il collegamento. Avvisa chi segue il programma: riprovare non basta." if rifiutato else
                      "C'è un errore nel collegamento, non nella rete. Avvisa chi segue il programma: aspettare non basta. "
                      "Il sito continua a vendere con le quantità di allora; la cassa funziona lo stesso." if sito.guasto == ERRORE else
                      "Manca la rete, o Shopify non risponde. Il sito continua a vendere con le quantità di allora. "
                      "La cassa funziona lo stesso e il sito si riallinea da solo quando la rete torna.")
        rischio = self.app.leggi(a_rischio)
        if rischio:
            self._filetto()
            self._scritta("Possono essere venduti due volte", 16, True, ALLARME, sotto=4)

            def disegna(voce):
                nome, mostra, restano = voce
                self._scritta(accorcia(nome, 15, px(LARGA)), grassetto=True)
                self._scritta(f"il sito ne mostra {mostra}, " + ("ne resta 1" if restano == 1 else f"ne restano {restano}"))
                self._filetto(4, 4)
            self._elenca(rischio, self._quanti_ci_stanno(400, 54), disegna, ("articolo", "articoli"))
            self._scritta("Se dura, chiedi a chi cura il sito di metterli a zero.", colore=GRIGIO)
        in_corso = self.app.ciclo_in_corso
        self._tasto("Provo a collegarmi" if in_corso else "Riprova adesso", self._riprova_sito, 'primario').attivo(not in_corso)

    def _riprova_sito(self):
        self.app.sincronizza()
        self._mostra_lato()
        self.fuoco()

    # -- azioni
    def _troppo_presto(self):
        """Rimesso qualcosa, nello stesso punto compare il pulsante contrario: il secondo clic non vale."""
        return time.monotonic() - self._toccato < TROPPO_PRESTO

    def _rimetti(self, chiave):
        self.fuoco()
        pezzo = self._righe.get(chiave)
        if pezzo is None or self._troppo_presto():
            return
        riuscito, _ = self.scrivi(lambda c: ordini_online.rimetti(c, *chiave))
        if riuscito:
            self._toccato = time.monotonic()
            self._letto, self._scelto = None, pezzo.id_ordine
            self.esito(f"Da prendere di nuovo: {self.app.leggi(leggi_articolo, pezzo.codice).nome}",
                       f"Ordine {pezzo.numero}. Rileggilo quando lo metti nel pacco.")
        self.app.dati_cambiati([])

    def _concludi(self, ordine):
        riuscito, _ = self.scrivi(lambda c: ordini_online.concludi(c, ordine.id))
        if riuscito:
            self._scelto = None
            self.esito(f"Ordine {ordine.numero} pronto", "Il pacco è completo: mettilo da parte.", tono='riuscito')
        self.app.dati_cambiati([])
        self.fuoco()

    def _non_si_trova(self, chiave):
        self.fuoco()
        pezzo = self._righe.get(chiave)
        if pezzo is None or self._troppo_presto():
            return
        articolo = self.app.leggi(leggi_articolo, pezzo.codice)
        try:
            prova = self.app.leggi(ordini_online.anteprima_non_si_trova, pezzo.codice, pezzo.deposito)
        except OperazioneNonValida as err:          # nel frattempo l'ordine è cambiato
            self.errore(str(err), "Non è stato registrato niente.")
            self.app.dati_cambiati([])
            return
        qui, altrove = ((1, 0) if pezzo.deposito == BOX else (0, 1))
        altro = NEGOZIO if pezzo.deposito == BOX else BOX
        dove = DOVE[pezzo.deposito]
        cambia = prova.prima[altrove] - prova.dopo[altrove]
        righe = [("Articolo", articolo.nome),
                 (f"Giacenza {dove}", str(prova.dopo[qui]), f"prima {prova.prima[qui]}"),
                 (f"Giacenza {DOVE[altro]}", str(prova.dopo[altrove]),
                  f"prima {prova.prima[altrove]}, ne {'viene preso' if cambia == 1 else 'vengono presi'} {cambia} da lì" if cambia
                  else "non bastano per l'ordine" if not all(ok for _, ok in prova.ordini) else '')]
        fermi = [numero for numero, si_prepara in prova.ordini if not si_prepara]
        partono = [numero for numero, si_prepara in prova.ordini if si_prepara and numero != pezzo.numero]
        if partono:
            righe.append(("Riguarda anche", _alcuni(partono), f"si prendono {DOVE[altro]}"))
        if fermi:
            righe.append(("Da risolvere", _alcuni(fermi), "si fermano finché non arrivano altri pezzi" if len(fermi) > 1 else
                          "si ferma finché non arrivano altri pezzi"))
        nota = (f"Rispondi che non ce ne sono solo se {dove} non ne resta nemmeno uno: la giacenza va a zero. "
                "I pezzi già letti restano presi: tieni il pacco da parte.")
        if self.app.leggi(ordini_online.presi_da, pezzo.codice, altro):
            nota += (f" Attenzione: ne hai già letto uno segnato {DOVE[altro]}. Se l'avevi preso {dove}, "
                     f"quello che manca è {DOVE[altro]}.")
        aspetta = "ne aspetta 1, doveva" if pezzo.mancano == 1 else f"ne aspetta {pezzo.mancano}, dovevano"
        conferma(self.app, "Il pezzo non si trova?", f"L'ordine {pezzo.numero} {aspetta} essere {dove}.", righe,
                 "Continua a cercare", f"{_maiuscola(dove)} non ce ne sono", lambda: self._introvabile(pezzo, articolo), NEUTRO, nota=nota)

    def _introvabile(self, pezzo, articolo):
        riuscito, esito = self.scrivi(lambda c: ordini_online.non_si_trova(c, pezzo.codice, pezzo.deposito))
        if riuscito:
            fermi = [numero for numero, si_prepara in esito.ordini if not si_prepara]
            altro = DOVE[NEGOZIO if pezzo.deposito == BOX else BOX]
            self._letto = None
            self.esito(f"Giacenza azzerata: {articolo.nome}",
                       f"Da risolvere: {_alcuni(fermi)}." if fermi else f"Ora si prende {altro}.",
                       [(nome, dopo, prima if prima != dopo else None)
                        for nome, prima, dopo in zip(("Negozio", "Box"), esito.prima, esito.dopo)])
            self.app.dati_cambiati([pezzo.codice])
        self.fuoco()

    def _dopo_risolto(self, ordine, esito, sotto=''):
        """Racconta che ne è stato di un ordine fermo, dopo un tentativo di sbloccarlo."""
        if esito.problema is None:
            # Riletto: può essere stato spedito a finestra aperta. Allora non c'è più niente da prendere.
            spedito = self.app.leggi(negozio_online.leggi_ordine, ordine.id).evaso
            self.esito(f"Ordine {ordine.numero} registrato",
                       "Era già spedito: è tra i Conclusi." if spedito else ' '.join(filter(None, ("Ora è da preparare.", sotto))),
                       tono='riuscito')
        elif esito.problema == IN_ATTESA:
            self.esito(f"Ordine {ordine.numero}: aspetta solo il pagamento", sotto)
        else:
            self.esito(f"Ancora fermo: ordine {ordine.numero}", esito.problema)

    def _correggi(self, codice):
        def salvato(messaggio):
            self.esito(messaggio, self.app.leggi(leggi_articolo, codice).nome)
            self.fuoco()
        self.fuoco()
        ModificaArticolo(self.app, self.app.leggi(leggi_articolo, codice), salvato)

    def _abbina(self, ordine, riga):
        self.fuoco()

        def fatto(esito, sotto):
            self._dopo_risolto(ordine, esito, sotto)
            self.app.dati_cambiati()
            resta = next((m.riga for m in self.app.leggi(ordini_online.motivi, ordine.id) if m.riga), None) if esito.problema else None
            if resta:
                self._abbina(ordine, resta)
            else:
                self.fuoco()
        FinestraAbbina(self.app, ordine, riga, fatto)

    def _chiedi_annullo(self, id_ordine):
        self.fuoco()
        if self._troppo_presto():
            return
        ordine = self.app.leggi(negozio_online.leggi_ordine, id_ordine)
        pezzi = self.app.leggi(ordini_online.pezzi_dell_ordine, id_ordine)
        righe = [("Pagato dal cliente", _importo(ordine) if ordine.pagato else "non ancora")]
        if pezzi:
            quanti = {d: sum(p.chiesti for p in pezzi if p.deposito == d) for d in (BOX, NEGOZIO)}
            righe.append(("Tornano in giacenza", _pezzi(sum(quanti.values())),
                          ', '.join(f"{n} {DOVE[d]}" for d, n in quanti.items() if n)))
        else:
            righe.append(("Articolo", self._articoli(ordine)))
        presi = [f"{self.app.leggi(leggi_articolo, codice).nome} {DOVE[deposito]}" + (f" ({n})" if n > 1 else '')
                 for codice, deposito, n in self.app.leggi(ordini_online.nel_pacco, id_ordine)]
        if presi:
            righe.append(("Da rimettere a posto", _alcuni(presi)))
        resta = "No, resta da preparare" if self._vista == PREPARARE else "No, lascialo com'è" if self._vista == CONCLUSI else "No, resta da risolvere"
        conferma(self.app, f"L'ordine {ordine.numero} è stato annullato su Shopify?",
                 ("La sua vendita viene annullata." if pezzi else "Non diventa una vendita.") + " Il rimborso si fa su Shopify.",
                 righe, resta, "Sì, toglilo dall'elenco", lambda: self._annulla(ordine), NEUTRO,
                 "Il cliente ha pagato: toglilo solo se è già annullato." if ordine.pagato else None)

    def _annulla(self, ordine):
        riuscito, _ = self.scrivi(lambda c: ordini_online.annulla(c, ordine.id, ordine))
        if riuscito:
            self._letto = self._scelto = None
            self.esito(f"Ordine {ordine.numero} tolto", "Se è un errore lo ritrovi in Conclusi.")
        self.app.dati_cambiati()                        # anche se rifiutato: l'ordine non è più quello mostrato
        self.fuoco()

    def _riapri(self, ordine):
        if self._troppo_presto():
            return
        riuscito, esito = self.scrivi(lambda c: ordini_online.riapri(c, ordine.id))
        if riuscito:
            self._toccato = time.monotonic()
            spedito = self.app.leggi(negozio_online.leggi_ordine, ordine.id).evaso
            self._vista = RISOLVERE if esito.problema else CONCLUSI if spedito else PREPARARE
            self._scelto, self._letto = self._chiave(ordine.id), None
            self.esito(f"Ordine {ordine.numero} rimesso", esito.problema or (
                "Era già spedito: è tra i Conclusi." if spedito else "È di nuovo da preparare."))
            self.app.dati_cambiati()
        self.fuoco()


# ------------------------------------------------------------ finestre
class FinestraAbbina(_Modulo):
    """A quale articolo corrisponde una riga dal codice sbagliato. al_termine(esito, che cosa fare adesso)."""

    def __init__(self, app, ordine, riga, al_termine):
        super().__init__(app, "Quale articolo è?",
                         f"Ordine {ordine.numero}. Prendi il pezzo e leggi il suo codice. Vale solo per questo ordine.", NEUTRO)
        self._ordine, self._riga, self._al_termine, self._articolo = ordine, riga, al_termine, None
        self._altre_righe = sum(altra.merce for altra in ordine.righe) > 1
        self.corpo.pack_configure(pady=(px(12), px(12)))
        for colonna, largo in enumerate((186, 324, 354)):
            self.corpo.columnconfigure(colonna, minsize=px(largo) if colonna < 2 else 0)
        self.corpo.columnconfigure(2, weight=1)
        etichetta(self.corpo, "Codice del pezzo", 14).grid(row=0, column=0, columnspan=3, sticky='w', pady=(0, px(4)))
        self._campo = Campo(self.corpo, 420, 52, su_invio=self._cerca, su_modifica=self._cambiato)
        self._campo.grid(row=1, column=0, columnspan=3, sticky='w')
        self.codice = self._campo               # una lettura fatta con il cursore su un pulsante arriva comunque qui
        self.corpo.rowconfigure(2, minsize=px(26))
        etichetta(self.corpo, "Sul sito", 15, colore=GRIGIO).grid(row=3, column=1, sticky='w')
        etichetta(self.corpo, "Nel gestionale", 15, colore=GRIGIO).grid(row=3, column=2, sticky='w')
        sul_sito = (riga.descrizione, euro(riga.importo / riga.quantita), riga.sku_sito or "manca",
                    "ne serve 1" if riga.quantita == 1 else f"ne servono {riga.quantita}")
        self._qui = []
        for i, (nome, valore) in enumerate(zip(("Articolo", "Prezzo", "Codice", "Pezzi"), sul_sito)):
            tk.Frame(self.corpo, bg=FILETTO, height=1).grid(row=4 + 2 * i, column=0, columnspan=3, sticky='ew')
            etichetta(self.corpo, nome, 16, colore=GRIGIO).grid(row=5 + 2 * i, column=0, sticky='w', pady=px(4))
            etichetta(self.corpo, accorcia(valore, 17, px(310)), 17).grid(row=5 + 2 * i, column=1, sticky='w')
            self._qui.append(etichetta(self.corpo, '', 17, True))
            self._qui[i].grid(row=5 + 2 * i, column=2, sticky='w')
        tk.Frame(self.corpo, bg=FILETTO, height=1).grid(row=12, column=0, columnspan=3, sticky='ew')
        self._nota = etichetta(self.corpo, '', 15, wraplength=self.spazio)
        self._nota.grid(row=13, column=0, columnspan=3, sticky='w', pady=(px(8), 0))
        self.corpo.rowconfigure(13, minsize=px(52))
        self._abbina, self._non_merce, _ = self.pulsanti([
            ("Abbina", 'primario', self._salva), ("Non è merce (mancia, buono)", 'secondario', self._escludi),
            ("Chiudi senza abbinare", 'secondario', self.chiudi)])
        self._mostra()
        self._campo.fuoco()

    def _cambiato(self):
        self.togli_errore()
        if self._articolo:
            self._articolo = None
            self._mostra()

    def _cerca(self):
        """Invio riempie solo il confronto. Il testo resta selezionato: la lettura seguente lo sostituisce."""
        codice = self._campo.valore.strip()
        self.togli_errore()
        self._articolo = self.app.leggi(leggi_articolo, codice) if codice else None
        if codice and self._articolo is None:
            self.segnala(f"Articolo non trovato: {codice}. Se è nuovo, registralo prima da Carico.", self._campo,
                         row=2, column=0, columnspan=3)
        self._mostra()
        self._campo.fuoco()
        self._campo.entry.select_range(0, 'end')

    def _mostra(self):
        a, riga = self._articolo, self._riga
        valori = (a.nome, euro(a.prezzo()), a.codice, f"{a.giac_negozio} in Negozio, {a.giac_box} nel Box") if a else ('',) * 4
        for scritta, valore in zip(self._qui, valori):
            scritta.configure(text=accorcia(valore, 17, self.spazio - px(520), True))
        if not a:
            nota = "Leggi il pezzo per confrontarlo." + (
                " Se la riga non è un articolo, come una mancia, premi Non è merce." if self._altre_righe else '')
        elif a.giac_negozio + a.giac_box < riga.quantita:
            nota = f"L'ordine resterà fermo: i pezzi non bastano. {self._avviso_prezzo()}"
        elif self._ordine.evaso:
            nota = (f"{self._avviso_prezzo()}Il pacco risulta già spedito: qui si scala solo la giacenza.\n"
                    "Avvisa chi cura il sito: il codice va corretto anche lì, o al prossimo ordine succederà di nuovo.")
        else:
            nota = (f"{self._avviso_prezzo()}Poi rimetti a posto il pezzo: Da preparare dirà se prenderlo nel Box o in Negozio.\n"
                    "Avvisa chi cura il sito: il codice va corretto anche lì, o al prossimo ordine succederà di nuovo.")
        self._nota.configure(text=nota)
        self._abbina.configura(attivo=a is not None)
        self._non_merce.configura(attivo=a is None and self._altre_righe)

    def _avviso_prezzo(self):
        unitario = self._riga.importo / self._riga.quantita
        return '' if abs(unitario - self._articolo.prezzo()) < 0.01 else "Il prezzo è diverso: controlla che sia lo stesso articolo. "

    def _salva(self):
        articolo = self._articolo
        if articolo is None:
            return
        riuscito, esito = self.scrivi(lambda c: negozio_online.abbina_codice(c, self._ordine.id, self._riga.id, articolo.codice),
                                      row=2, column=0, columnspan=3)
        if riuscito:
            self.chiudi()
            self._al_termine(esito, "Rimetti a posto il pezzo: l'elenco dice da dove prenderlo.")

    def _escludi(self):
        ordine, riga, al_termine = self._ordine, self._riga, self._al_termine
        app = self.app
        self.chiudi()

        def togli():
            riuscito, esito = app.pagina.scrivi(lambda c: ordini_online.escludi_riga(c, ordine.id, riga.id))
            if riuscito:
                al_termine(esito, f"{riga.descrizione} resta fuori dalla vendita.")
        conferma(app, f"Togliere questa riga dall'ordine {ordine.numero}?", "Non verrà preparata né spedita.",
                 [("Riga", riga.descrizione), ("Importo", euro(riga.importo), "resta fuori dalla vendita")],
                 "Non togliere", "Togli la riga", togli, NEUTRO)


class FinestraVenditaOnline(_Modulo):
    """Mette un articolo sul sito, da solo o con tutte le sue varianti, e ne cambia la riserva. al_termine(messaggio)."""
    RAPIDE = (0, 1, 2, 3)

    def __init__(self, app, articolo, al_termine):
        dettaglio = f"{articolo.variante}. " if articolo.variante else ''
        super().__init__(app, f"Vendita online di {articolo.descrizione}",
                         dettaglio + "Foto, testi e prezzo del sito si cambiano su Shopify.", NEUTRO)
        self._articolo, self._al_termine = articolo, al_termine
        self._varianti = [codice for codice in app.leggi(varianti, articolo.codice) if app.leggi(leggi_articolo, codice).attivo]
        self._conti = {codice: app.leggi(negozio_online.conto, codice) for codice in self._varianti}
        conto = self._conti[articolo.codice]
        self.corpo.columnconfigure(0, minsize=px(462))
        self.corpo.columnconfigure(1, weight=1)
        etichetta(self.corpo, "Pezzi da tenere per il negozio", 14).grid(row=0, column=0, sticky='w', pady=(0, px(4)))
        self._titolo_mostra = etichetta(self.corpo, '', 14)
        self._titolo_mostra.grid(row=0, column=1, sticky='w', pady=(0, px(4)))
        quanti = tk.Frame(self.corpo, bg=self.corpo['bg'])
        quanti.grid(row=1, column=0, sticky='w')
        self._riserva = Campo(quanti, 104, corpo=22, su_invio=self._letta, su_modifica=self._cambiata)
        self._riserva.pack(side='left', padx=(0, px(4)))
        self._rapidi = [Pulsante(quanti, str(n), lambda n=n: self._scegli(n), larghezza=52, altezza=56, corpo=15) for n in self.RAPIDE]
        for pulsante in self._rapidi:
            pulsante.pack(side='left', padx=(px(8), 0))
        self._sito = etichetta(self.corpo, '', 40, True)
        self._sito.grid(row=1, column=1, sticky='w')
        self.corpo.rowconfigure(2, minsize=px(48))
        self._conto = etichetta(self.corpo, '', 15, colore=GRIGIO, wraplength=self.spazio - px(470))
        self._conto.grid(row=2, column=1, sticky='nw')
        self._tutti = tk.BooleanVar(self, not conto.in_vendita and len(self._varianti) > 1)
        scelte = tk.Frame(self.corpo, bg=self.corpo['bg'])
        if len(self._varianti) > 1:
            scelte.grid(row=3, column=0, columnspan=2, sticky='w')
            etichetta(scelte, "Per", 14).pack(anchor='w', pady=(0, px(4)))
            Opzione(scelte, f"Solo {articolo.variante}" if articolo.variante else "Solo questo articolo", self._tutti, False,
                    self._cambiata).pack(anchor='w', pady=(0, px(8)))
            Opzione(scelte, f"Tutti i colori e le taglie ({len(self._varianti)})", self._tutti, True, self._cambiata).pack(anchor='w')
        tk.Frame(self.corpo, bg=FILETTO, height=1).grid(row=4, column=0, columnspan=2, sticky='ew', pady=(px(12), px(10)))
        self._codice = etichetta(self.corpo, '', 15, colore=GRIGIO, wraplength=self.spazio)
        self._codice.grid(row=5, column=0, columnspan=2, sticky='w')
        voci = [("Salva" if conto.in_vendita else "Metti in vendita sul sito", 'primario', self._salva),
                ("Chiudi senza cambiare", 'secondario', self.chiudi)]
        if conto.in_vendita:
            voci.insert(1, ("Togli dal sito", 'secondario', self._togli))
        self._in_vendita, self._valida = conto.in_vendita, str(conto.riserva)
        self._scritta, self._battuta = self._valida, 0
        self.pulsanti(voci)
        self._riserva.imposta(self._valida)
        self._cambiata()
        self._pronta()

    def _codici(self):
        return self._varianti if self._tutti.get() else [self._articolo.codice]

    def _pronta(self):
        """Il numero resta selezionato: una lettura caduta qui lo sostituisce, invece di attaccarsi in fondo."""
        self._riserva.fuoco()
        self._riserva.entry.select_range(0, 'end')

    def _letta(self):
        """Invio non salva: controlla e basta."""
        fuori_posto = self.codice_fuori_posto(self._riserva, self._valida, row=2, column=0)
        self._scritta = self._riserva.valore
        if fuori_posto or self._valore() is not None:
            self._pronta()
        self._cambiata_ora()

    def _valore(self):
        try:
            return parse_quantita(self._riserva.valore, "Pezzi da tenere", massimo=9999)
        except ValoreNonValido:
            self.segnala("Scrivi un numero da 0 a 9999.", self._riserva, row=2, column=0)
            return None

    def _scegli(self, n):
        self._riserva.imposta(str(n))
        self._cambiata()
        self._pronta()

    def _cambiata(self):
        self.togli_errore()
        # Il lettore scrive tutto in un attimo: dopo una pausa, quello che c'era prima è il numero da rimettere.
        adesso = time.monotonic()
        if adesso - self._battuta > 0.3:
            self._valida = self._scritta
        self._battuta, self._scritta = adesso, self._riserva.valore
        self._cambiata_ora()

    def _cambiata_ora(self):
        try:
            riserva = parse_quantita(self._riserva.valore, massimo=9999)
        except ValoreNonValido:
            riserva = None
        for n, pulsante in zip(self.RAPIDE, self._rapidi):
            pulsante.configura(pieno=INCHIOSTRO if n == riserva else None)
        conti, piu = [self._conti[codice] for codice in self._codici()], len(self._codici()) > 1
        self._titolo_mostra.configure(text="Il sito ne mostra" if self._in_vendita else "Il sito ne mostrerà")
        if riserva is None:
            self._sito.configure(text='')
            self._conto.configure(text='')
            return
        somma = sum(max(c.negozio + c.box - riserva - sum(n for _, n in c.sospesi), 0) for c in conti)
        self._sito.configure(text=str(somma))
        parti = [f"{sum(c.negozio for c in conti)} in Negozio", f"+ {sum(c.box for c in conti)} nel Box"]
        if riserva:
            parti.append(f"− {riserva} da tenere" + (" per ogni colore e taglia" if piu else ''))
        parti += [f"− {n} per l'ordine {numero}" for c in conti for numero, n in c.sospesi][:3]
        self._conto.configure(text=' '.join(parti))
        self._codice.configure(text="Sul sito ogni colore e taglia deve avere il suo codice nel campo SKU." if piu else
                               f"Da dare a chi cura il sito, codice del prodotto (SKU): {self._articolo.codice}")

    def _salva(self):
        riserva = self._valore()
        if riserva is None:
            return
        codici = self._codici()
        riuscito, messi = self.scrivi(lambda c: negozio_online.metti_online_insieme(c, codici, riserva), row=2, column=0)
        if riuscito:
            messaggio = "Vendita online salvata" if self._in_vendita else "Messo online"
            self._concludi(codici, messaggio if messi == 1 else f"Online {messi} articoli")

    def _togli(self):
        codici = self._codici()
        riuscito, tolti = self.scrivi(lambda c: negozio_online.togli_online_insieme(c, codici), row=2, column=0)
        if riuscito:
            self._concludi(codici, "Tolto dal sito" if tolti == 1 else f"Tolti dal sito {tolti} articoli")

    def _concludi(self, codici, messaggio):
        self.chiudi()
        self.app.dati_cambiati(codici)
        self._al_termine(f"{messaggio}. Il sito si aggiorna entro pochi minuti")
