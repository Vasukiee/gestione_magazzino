"""Test della preparazione degli ordini online: pezzi presi, pezzi introvabili, annulli e codici da abbinare.

Si eseguono con:  python -m unittest test_ordini_online -v
"""
import datetime
import random
import unittest
from dataclasses import replace

import negozio_online as online
import operazioni as op
import ordini_online as ordini
from inventario import (BOX, CARICO, NEGOZIO, ArticoloInesistente,
                        OperazioneNonValida)
from operazioni import ScortaInsufficiente
from ordini_online import (ATTESA, CODICE, FERMO, GIA_PRESO, NON_RICHIESTO,
                           PAGAMENTO, PEZZI, PRESO, PRONTO, SCONOSCIUTO,
                           SPEDITO, VARIANTE)
from test_negozio_online import BaseOnline, ordine


class BaseOrdini(BaseOnline):
    def ricevi(self, numero, *righe, **cambi):
        o = replace(ordine(*righe, id_=f'id{numero}', numero=f'#{numero}'),
                    data_ora=f'2026-12-23T{numero % 24:02}:00:00Z', **cambi)
        esito = online.registra_ordine(self.cur, o)
        self.conn.commit()
        return esito

    def da_prendere(self):
        """(numero, codice, deposito, chiesti, presi)"""
        return [(p.numero, p.codice, p.deposito, p.chiesti, p.presi) for p in ordini.pezzi_da_preparare(self.conn)]

    def prendi(self, codice):
        return ordini.prendi(self.cur, codice)

    def conteggi(self):
        c = ordini.conteggi(self.conn)
        return c.da_preparare, c.da_risolvere, c.in_attesa


class TestPreparare(BaseOrdini):
    def test_prima_il_box_poi_i_piu_vecchi(self):
        self.articolo('0001', negozio=5, box=1)
        self.articolo('0002', negozio=5, descrizione='Felpa')
        self.ricevi(1002, ('0002', 1, 10.0))
        self.ricevi(1001, ('0001', 2, 20.0))
        self.assertEqual(self.da_prendere(), [('#1001', '0001', BOX, 1, 0), ('#1001', '0001', NEGOZIO, 1, 0),
                                              ('#1002', '0002', NEGOZIO, 1, 0)])

    def test_centesimi_divisi_restano_una_riga(self):
        self.articolo('0001', negozio=5)
        self.ricevi(1001, ('0001', 3, 100.0))
        self.assertEqual(self.da_prendere(), [('#1001', '0001', NEGOZIO, 3, 0)])

    def test_va_all_ordine_piu_vecchio(self):
        self.articolo('0001', negozio=5)
        self.articolo('0002', negozio=5, descrizione='Felpa')
        self.ricevi(1002, ('0001', 1, 10.0))
        self.ricevi(1001, ('0001', 1, 10.0), ('0002', 1, 10.0))
        esito = self.prendi('0001')
        self.assertEqual((esito.tipo, esito.numero, esito.mancano), (PRESO, '#1001', 1))
        esito = self.prendi('0001')
        self.assertEqual((esito.tipo, esito.numero, esito.mancano), (PRONTO, '#1002', 0))
        self.assertEqual(self.prendi('0002').tipo, PRONTO)
        self.assertEqual(self.da_prendere(), [])
        self.assertEqual(self.conteggi(), (0, 0, 0))

    def test_letture_sbagliate_non_scrivono_niente(self):
        self.articolo('0001', negozio=5, taglia='S')
        self.articolo('0002', negozio=5, taglia='L')
        self.articolo('0003', negozio=5, descrizione='Cintura')
        self.articolo('0004', negozio=5, descrizione='Felpa')
        self.ricevi(1001, ('0001', 1, 10.0), ('0004', 1, 10.0))
        esito = self.prendi('0002')
        self.assertEqual((esito.tipo, esito.numero, esito.atteso.codice), (VARIANTE, '#1001', '0001'))
        self.assertEqual(self.prendi('0003').tipo, NON_RICHIESTO)
        self.assertEqual(self.prendi('1').tipo, SCONOSCIUTO)
        self.assertEqual(self.prendi('0001').tipo, PRESO)
        esito = self.prendi('0001')
        self.assertEqual((esito.tipo, esito.numero, esito.chiesti), (GIA_PRESO, '#1001', 1))
        self.assertEqual([p[4] for p in self.da_prendere()], [1, 0])

    def test_riletto_subito_dopo_l_ultimo_pezzo(self):
        self.articolo('0001', negozio=5)
        self.ricevi(1001, ('0001', 1, 10.0))
        self.assertEqual(self.prendi('0001').tipo, PRONTO)
        self.assertEqual(self.prendi('0001').tipo, GIA_PRESO)

    def test_non_richiesto_ma_c_e_un_codice_da_abbinare(self):
        self.articolo('0001', negozio=5)
        self.ricevi(1001, ('1', 1, 10.0))
        self.assertEqual(self.prendi('0001').da_abbinare, '#1001')

    def test_chiesto_da_un_ordine_fermo(self):
        """Dire che nessuno lo chiede farebbe vendere un pezzo già pagato."""
        self.articolo('0001', negozio=1)
        self.articolo('0002', negozio=5, descrizione='Felpa')
        self.ricevi(1001, ('1', 1, 10.0))
        self.ricevi(1002, ('0001', 2, 20.0))
        self.ricevi(1003, ('0002', 1, 20.0), pagato=False)
        self.assertEqual([(e.tipo, e.numero) for e in map(self.prendi, ('0001', '0002'))], [(FERMO, '#1002'), (ATTESA, '#1003')])

    def test_appena_spedito(self):
        self.articolo('0001', negozio=5)
        self.ricevi(1001, ('0001', 1, 10.0))
        self.ricevi(1001, ('0001', 1, 10.0), evaso=True)
        self.assertEqual((self.prendi('0001').tipo, self.prendi('0001').numero), (SPEDITO, '#1001'))
        with self.assertRaises(OperazioneNonValida):
            ordini.rimetti(self.cur, 'id1001', '0001', NEGOZIO)

    def test_rimetti(self):
        self.articolo('0001', negozio=5)
        self.ricevi(1001, ('0001', 2, 20.0))
        self.prendi('0001')
        self.prendi('0001')
        ordini.rimetti(self.cur, 'id1001', '0001', NEGOZIO)
        self.assertEqual(self.da_prendere(), [('#1001', '0001', NEGOZIO, 2, 1)])
        ordini.rimetti(self.cur, 'id1001', '0001', NEGOZIO)
        with self.assertRaises(OperazioneNonValida):
            ordini.rimetti(self.cur, 'id1001', '0001', NEGOZIO)

    def test_spedito_da_shopify(self):
        """Chi prepara i pacchi può lavorare solo su Shopify: qui non deve restare niente in sospeso."""
        self.articolo('0001', negozio=5)
        self.ricevi(1001, ('0001', 1, 10.0))
        self.assertEqual(ordini.impegni(self.conn, '0001', NEGOZIO), [('#1001', 1)])
        self.ricevi(1001, ('0001', 1, 10.0), evaso=True)
        self.assertEqual((self.da_prendere(), self.conteggi()), ([], (0, 0, 0)))
        self.assertEqual(ordini.impegni(self.conn, '0001', NEGOZIO), [])
        self.assertEqual([(c.ordine.numero, c.come) for c in ordini.conclusi(self.conn)], [('#1001', ordini.SPEDITO)])
        self.assertEqual(self.giacenze('0001'), (4, 0))

    def test_spedito_ma_col_codice_sbagliato(self):
        """La merce è uscita e qui risulta ancora: va risolto lo stesso."""
        self.articolo('0001', negozio=5)
        self.ricevi(1001, ('1', 1, 10.0), evaso=True)
        self.assertEqual(self.conteggi(), (0, 1, 0))
        online.abbina_codice(self.cur, 'id1001', '1', '0001')
        self.assertEqual((self.conteggi(), self.giacenze('0001')), ((0, 0, 0), (4, 0)))

    def test_impegni(self):
        self.articolo('0001', negozio=5)
        self.ricevi(1001, ('0001', 2, 20.0))
        self.ricevi(1002, ('0001', 1, 10.0))
        self.prendi('0001')
        self.assertEqual(ordini.impegni(self.conn, '0001', NEGOZIO), [('#1001', 1), ('#1002', 1)])
        self.assertEqual(ordini.impegni(self.conn, '0001', BOX), [])


class TestNonSiTrova(BaseOrdini):
    def test_dall_altro_deposito(self):
        self.articolo('0001', negozio=7, box=12)
        self.ricevi(1007, ('0001', 2, 20.0))
        prima = self.giacenze('0001')
        anteprima = ordini.anteprima_non_si_trova(self.conn, '0001', BOX)
        self.assertEqual((anteprima.prima, anteprima.dopo), ((7, 10), (5, 0)))
        self.assertEqual(anteprima.ordini, [('#1007', True)])
        self.assertEqual(self.giacenze('0001'), prima)          # l'anteprima non scrive
        self.assertFalse(self.conn.in_transaction)

        ordini.non_si_trova(self.cur, '0001', BOX)
        self.assertEqual(self.giacenze('0001'), (5, 0))
        self.assertEqual(self.da_prendere(), [('#1007', '0001', NEGOZIO, 2, 0)])

    def test_senza_altri_torna_da_risolvere_e_i_presi_restano(self):
        self.articolo('0001', box=1)
        self.articolo('0002', negozio=1, descrizione='Felpa')
        self.ricevi(1001, ('0001', 1, 10.0), ('0002', 1, 10.0))
        self.prendi('0001')
        self.assertEqual(ordini.non_si_trova(self.cur, '0002', NEGOZIO).ordini, [('#1001', False)])
        self.assertEqual(self.conteggi(), (0, 1, 0))
        op.registra_movimento(self.cur, CARICO, '0002', 1, destinazione=NEGOZIO)
        online.riprova_sospesi(self.cur)
        self.assertEqual(self.da_prendere(), [('#1001', '0001', BOX, 1, 1), ('#1001', '0002', NEGOZIO, 1, 0)])
        self.assertEqual(self.prendi('0002').tipo, PRONTO)
        self.assertEqual((self.giacenze('0001'), self.giacenze('0002')), ((0, 0), (0, 0)))

    def test_trovato_uno_su_due(self):
        self.articolo('0001', negozio=1, box=5)
        self.ricevi(1001, ('0001', 2, 20.0))
        self.prendi('0001')
        ordini.non_si_trova(self.cur, '0001', BOX)
        self.assertEqual(self.da_prendere(), [('#1001', '0001', BOX, 1, 1), ('#1001', '0001', NEGOZIO, 1, 0)])
        self.assertEqual(self.giacenze('0001'), (0, 0))

    def test_vale_per_tutti_e_serve_prima_il_piu_vecchio(self):
        self.articolo('0001', negozio=1, box=10)
        self.ricevi(1002, ('0001', 1, 10.0))
        self.ricevi(1001, ('0001', 1, 10.0))
        self.assertEqual(ordini.non_si_trova(self.cur, '0001', BOX).ordini, [('#1001', True), ('#1002', False)])
        self.assertEqual(self.da_prendere(), [('#1001', '0001', NEGOZIO, 1, 0)])

    def test_il_pezzo_gia_preso_non_passa_a_un_altro_ordine(self):
        """#1002 ne ha uno in mano: #1001, più vecchio ma senza, non glielo può portare via."""
        self.articolo('0001', box=10)
        self.ricevi(1002, ('0001', 2, 20.0))
        self.prendi('0001')
        self.ricevi(1001, ('0001', 1, 10.0))
        ordini.non_si_trova(self.cur, '0001', BOX)
        self.assertEqual(self.conteggi(), (0, 2, 0))
        self.assertEqual(self.giacenze('0001'), (0, 1))         # quello in mano a #1002
        op.registra_movimento(self.cur, CARICO, '0001', 2, destinazione=NEGOZIO)
        online.riprova_sospesi(self.cur)
        self.assertEqual(self.da_prendere(), [('#1002', '0001', BOX, 1, 1), ('#1001', '0001', NEGOZIO, 1, 0),
                                              ('#1002', '0001', NEGOZIO, 1, 0)])

    def test_pezzi_presi_che_cambiano_deposito(self):
        """Corretta la giacenza, un pezzo preso può risultare uscito dall'altro deposito: il totale non cambia."""
        self.articolo('0001', negozio=0, box=3)
        self.articolo('0002', negozio=1, descrizione='Felpa')
        self.ricevi(1001, ('0001', 3, 20.0), ('0002', 1, 10.0))
        self.prendi('0001')
        self.prendi('0001')
        ordini.non_si_trova(self.cur, '0001', BOX)
        op.modifica_articolo(self.cur, '0001', 'Maglia', 'Blu', 'M', 4.0, 10.0, giac_negozio=2, giac_box=1)
        online.riprova_sospesi(self.cur)
        self.assertEqual(self.da_prendere(), [('#1001', '0001', BOX, 1, 1), ('#1001', '0001', NEGOZIO, 2, 1),
                                              ('#1001', '0002', NEGOZIO, 1, 0)])
        self.assertEqual(self.prendi('0001').tipo, PRESO)       # manca ancora la felpa
        self.assertEqual(self.prendi('0002').tipo, PRONTO)

    def test_che_cosa_c_e_gia_nel_pacco(self):
        self.articolo('0001', box=3)
        self.ricevi(1001, ('0001', 2, 20.0))
        self.prendi('0001')
        self.assertEqual(ordini.nel_pacco(self.conn, 'id1001'), [('0001', BOX, 1)])
        self.assertEqual(ordini.fermi_nel_pacco(self.conn, '0001'), [])
        self.assertEqual(ordini.presi_da(self.conn, '0001', BOX), 1)
        ordini.non_si_trova(self.cur, '0001', BOX)
        self.assertEqual(ordini.nel_pacco(self.conn, 'id1001'), [('0001', BOX, 1)])
        self.assertEqual(ordini.fermi_nel_pacco(self.conn, '0001'), [('#1001', BOX, 1)])

    def test_niente_da_cercare(self):
        self.articolo('0001', box=10)
        with self.assertRaises(OperazioneNonValida):
            ordini.non_si_trova(self.cur, '0001', BOX)
        with self.assertRaises(OperazioneNonValida):
            ordini.anteprima_non_si_trova(self.conn, '0001', BOX)
        self.assertEqual(self.giacenze('0001'), (0, 10))


class TestCambiatiSuShopify(BaseOrdini):
    """Il negozio lavora da Shopify: toglie un articolo che manca o annulla tutto, e qui si vede da solo."""

    def setUp(self):
        super().setUp()
        self.articolo('0001', negozio=1, box=1)
        self.articolo('0002', negozio=5, descrizione='Felpa')

    def da_riporre(self):
        return [(r.numero, r.codice, r.deposito, r.pezzi) for r in ordini.da_riporre(self.conn)]

    def test_tolto_l_articolo_che_manca(self):
        self.ricevi(1001, ('0002', 1, 10.0), ('0001', 3, 30.0))
        self.assertEqual(self.conteggi(), (0, 1, 0))
        esito = self.ricevi(1001, ('0002', 1, 10.0))
        self.assertEqual((self.conteggi(), self.verifica_totale(esito.id_transazione)), ((1, 0, 0), 10.0))
        self.assertEqual((self.giacenze('0001'), self.giacenze('0002')), ((1, 1), (4, 0)))

    def test_ridotto_dopo_la_vendita(self):
        prima = self.ricevi(1001, ('0001', 2, 20.0), ('0002', 1, 10.0))
        esito = self.ricevi(1001, ('0001', 1, 10.0), ('0002', 1, 10.0))
        self.assertEqual(self.verifica_totale(esito.id_transazione), 20.0)
        self.assertEqual(self.transazione(prima.id_transazione)[0], 0.0)
        self.assertEqual((self.giacenze('0001'), self.giacenze('0002')), ((1, 0), (4, 0)))
        self.assertEqual(self.da_riporre(), [])

    def test_uguale_non_riscrive_niente(self):
        self.ricevi(1001, ('0001', 2, 20.0))
        movimenti = self.movimenti()
        self.ricevi(1001, ('0001', 2, 20.0))
        self.assertEqual(self.movimenti(), movimenti)

    def test_pezzi_di_troppo_nel_pacco(self):
        self.ricevi(1001, ('0001', 2, 20.0), ('0002', 1, 10.0))
        self.prendi('0001')
        self.prendi('0001')
        self.assertEqual(self.prendi('0002').tipo, PRONTO)
        self.ricevi(1001, ('0001', 1, 10.0), ('0002', 1, 10.0))
        self.assertEqual(self.da_riporre(), [('#1001', '0001', NEGOZIO, 1)])
        self.assertEqual(self.conteggi(), (0, 1, 0))            # il pacco resta pronto, ma c'è un pezzo da togliere
        self.assertEqual(ordini.nel_pacco(self.conn, 'id1001'), [('0001', BOX, 1), ('0002', NEGOZIO, 1)])
        ordini.riposti(self.cur, 'id1001')
        self.assertEqual(self.conteggi(), (0, 0, 0))

    def test_aggiunto_un_articolo_a_uno_pronto(self):
        self.ricevi(1001, ('0001', 1, 10.0))
        self.assertEqual(self.prendi('0001').tipo, PRONTO)
        self.ricevi(1001, ('0001', 1, 10.0), ('0002', 1, 10.0))
        self.assertEqual(self.da_prendere(), [('#1001', '0001', BOX, 1, 1), ('#1001', '0002', NEGOZIO, 1, 0)])

    def test_solo_il_prezzo(self):
        self.ricevi(1001, ('0001', 1, 10.0))
        self.prendi('0001')
        esito = self.ricevi(1001, ('0001', 1, 8.0))
        self.assertEqual(self.verifica_totale(esito.id_transazione), 8.0)
        self.assertEqual((self.conteggi(), self.da_riporre()), ((0, 0, 0), []))        # resta pronto

    def test_annullato(self):
        self.ricevi(1001, ('0001', 2, 20.0))
        self.prendi('0001')
        self.annullato(1001)
        self.assertEqual(self.giacenze('0001'), (1, 1))
        self.assertEqual((self.da_riporre(), self.conteggi()), ([('#1001', '0001', BOX, 1)], (0, 1, 0)))
        self.assertEqual([c.come for c in ordini.conclusi(self.conn)], [ordini.ANNULLATO])
        self.annullato(1001)
        self.assertEqual(self.da_riporre(), [('#1001', '0001', BOX, 1)])
        with self.assertRaises(OperazioneNonValida):
            ordini.riapri(self.cur, 'id1001')                   # su Shopify non si torna indietro

    def annullato(self, numero, *righe):
        o = online.OrdineOnline(f'id{numero}', f'#{numero}', '2026-12-23T10:00:00Z', righe, annullato=True)
        return online.registra_ordine(self.cur, o)

    def test_annullato_prima_di_arrivare_qui(self):
        self.assertFalse(self.annullato(1001).nuovo)
        self.assertEqual((ordini.conclusi(self.conn), online.ordini_sospesi(self.conn)), ([], []))

    def test_annullato_mentre_era_fermo(self):
        self.ricevi(1001, ('1', 1, 20.0))
        self.annullato(1001)
        self.assertEqual(self.conteggi(), (0, 0, 0))

    def test_dopo_la_spedizione_non_si_tocca(self):
        """La merce è fuori: se torna, si registra da Reso."""
        self.ricevi(1001, ('0001', 2, 20.0))
        self.ricevi(1001, ('0001', 2, 20.0), evaso=True)
        self.ricevi(1001, ('0001', 1, 10.0), evaso=True)
        self.annullato(1001)
        self.assertEqual(self.giacenze('0001'), (0, 0))
        self.assertEqual([c.come for c in ordini.conclusi(self.conn)], [SPEDITO])

    def test_ridotto_e_spedito_insieme(self):
        self.ricevi(1001, ('0001', 2, 20.0))
        esito = self.ricevi(1001, ('0001', 1, 10.0), evaso=True)
        self.assertEqual((sum(self.giacenze('0001')), self.verifica_totale(esito.id_transazione)), (1, 10.0))

    def test_abbinamento_e_righe_escluse_restano(self):
        self.ricevi(1001, ('1', 2, 20.0), ('', 1, 3.0))
        online.abbina_codice(self.cur, 'id1001', '1', '0002')
        ordini.escludi_riga(self.cur, 'id1001', '2')
        esito = self.ricevi(1001, ('1', 1, 10.0), ('', 1, 3.0))
        self.assertEqual(self.verifica_totale(esito.id_transazione), 10.0)
        self.assertEqual(self.giacenze('0002'), (4, 0))


class TestAlCaso(BaseOrdini):
    """Letture, pezzi introvabili, annulli e arrivi mescolati: i conti devono tornare a ogni passo."""
    CODICI = ('0001', '0002', '0003')

    def controlla(self):
        ordinati = {r[0]: r[1] for r in self.conn.execute(
            "SELECT o.id, SUM(r.quantita) FROM ordini_online o JOIN righe_ordini_online r ON r.id_ordine = o.id "
            "WHERE o.id_transazione IS NOT NULL GROUP BY o.id")}
        usciti = {r[0]: r[1] for r in self.conn.execute(
            "SELECT o.id, SUM(m.quantita) FROM ordini_online o JOIN movimenti_magazzino m ON m.id_transazione = o.id_transazione "
            "WHERE m.storico_passivo = 0 GROUP BY o.id")}
        self.assertEqual(usciti, ordinati)                              # chi è una vendita lo è per intero
        for codice in self.CODICI:
            negozio, box = self.giacenze(codice)
            self.assertGreaterEqual(min(negozio, box), 0)
            # I pezzi nel pacco di un ordine fermo devono esserci ancora tutti.
            for deposito, pezzi in ((NEGOZIO, negozio), (BOX, box)):
                in_pacco, = self.conn.execute(
                    "SELECT COALESCE(SUM(p.quantita), 0) FROM pezzi_presi p JOIN ordini_online o ON o.id = p.id_ordine "
                    "WHERE o.id_transazione IS NULL AND p.codice = ? AND p.id_deposito = ?", (codice, deposito)).fetchone()
                self.assertGreaterEqual(pezzi, in_pacco)
        for pezzo in ordini.pezzi_da_preparare(self.conn):
            self.assertLessEqual(pezzo.presi, pezzo.chiesti)
        presi, = self.conn.execute("SELECT COALESCE(SUM(quantita), 0) FROM pezzi_presi").fetchone()
        contati = sum(p.presi for id_, in self.conn.execute("SELECT id FROM ordini_online WHERE id_transazione IS NOT NULL").fetchall()
                      for p in ordini.pezzi_dell_ordine(self.conn, id_))
        fermi, = self.conn.execute("SELECT COALESCE(SUM(p.quantita), 0) FROM pezzi_presi p JOIN ordini_online o "
                                   "ON o.id = p.id_ordine WHERE o.id_transazione IS NULL").fetchone()
        self.assertEqual(presi, contati + fermi)                        # nessun pezzo preso perde il suo posto

    def test_sequenze(self):
        fatti = 0
        for seme in range(120):
            with self.subTest(seme=seme):
                caso = random.Random(seme)
                self.setUp()
                for codice in self.CODICI:
                    self.articolo(codice, negozio=caso.randint(0, 4), box=caso.randint(0, 4), descrizione=codice)
                for passo in range(40):
                    codice, deposito = caso.choice(self.CODICI), caso.choice((NEGOZIO, BOX))
                    scelta = caso.random()
                    if scelta < 0.3:
                        self.ricevi(1000 + passo, *[(c, caso.randint(1, 3), 9.99) for c in caso.sample(self.CODICI, caso.randint(1, 2))])
                    elif scelta < 0.65:
                        fatti += self.prendi(codice).tipo in (PRESO, PRONTO)
                    elif scelta < 0.8:
                        attese = [p for p in ordini.pezzi_da_preparare(self.conn) if p.mancano]
                        if attese:
                            pezzo = caso.choice(attese)
                            self.conn.commit()
                            prevista = ordini.anteprima_non_si_trova(self.conn, pezzo.codice, pezzo.deposito)
                            self.assertEqual(ordini.non_si_trova(self.cur, pezzo.codice, pezzo.deposito), prevista)
                    elif scelta < 0.9:
                        op.registra_movimento(self.cur, CARICO, codice, caso.randint(1, 3), destinazione=deposito)
                        online.riprova_sospesi(self.cur)
                    else:
                        scelti = self.conn.execute("SELECT id, annullato_il FROM ordini_online").fetchall()
                        if scelti:
                            id_, annullato = caso.choice(scelti)
                            (ordini.riapri if annullato else ordini.annulla)(self.cur, id_)
                    self.controlla()
        self.assertGreater(fatti, 500)


class TestPrecedenzaAlBanco(BaseOrdini):
    """Il cliente in negozio con il pezzo in mano viene prima di chi ha ordinato online."""

    def al_banco(self, codice):
        return ordini.articolo_al_banco(self.conn, codice)

    def vendi(self, codice, quantita=1, forza=False):
        self.carrello.svuota()
        self.carrello.aggiungi(self.al_banco(codice), quantita, forza)
        vendita, ceduti = ordini.vendi_al_banco(self.cur, self.carrello, 'POS')
        self.conn.commit()
        return ceduti

    def test_ultimo_pezzo(self):
        self.articolo('0001', negozio=1)
        self.ricevi(1001, ('0001', 1, 10.0))
        self.assertEqual((self.giacenze('0001')[0], self.al_banco('0001').giac_negozio), (0, 1))
        self.assertEqual(self.vendi('0001'), [('#1001', False)])
        self.assertEqual((self.giacenze('0001'), self.conteggi()), ((0, 0), (0, 1, 0)))
        self.assertEqual([m for m in self.movimenti() if m[0] in (6, 7)], [])       # nessuna merce inventata

    def test_l_ordine_si_serve_dal_box(self):
        self.articolo('0001', negozio=1)
        self.ricevi(1001, ('0001', 1, 10.0))
        op.registra_movimento(self.cur, CARICO, '0001', 1, destinazione=BOX)
        self.assertEqual(self.vendi('0001'), [('#1001', True)])
        self.assertEqual(self.da_prendere(), [('#1001', '0001', BOX, 1, 0)])

    def test_cede_solo_chi_serve_e_prima_l_ultimo_arrivato(self):
        self.articolo('0001', negozio=3)
        self.ricevi(1001, ('0001', 1, 10.0))
        self.ricevi(1002, ('0001', 1, 10.0))
        self.assertEqual(self.vendi('0001'), [])                    # il terzo pezzo era libero
        self.assertEqual(self.vendi('0001'), [('#1002', False)])
        self.assertEqual(self.da_prendere(), [('#1001', '0001', NEGOZIO, 1, 0)])

    def test_quello_gia_nel_pacco_non_si_tocca(self):
        self.articolo('0001', negozio=2)
        self.ricevi(1001, ('0001', 2, 20.0))
        self.prendi('0001')
        self.assertEqual(self.al_banco('0001').giac_negozio, 1)
        self.assertEqual(self.vendi('0001'), [('#1001', False)])
        self.assertEqual(ordini.nel_pacco(self.conn, 'id1001'), [('0001', NEGOZIO, 1)])
        self.assertEqual((self.giacenze('0001')[0], self.al_banco('0001').giac_negozio), (1, 0))
        with self.assertRaises(ScortaInsufficiente):
            self.vendi('0001')
        self.vendi('0001', forza=True)                              # ce n'era un altro non registrato
        self.assertEqual(self.giacenze('0001')[0], 1)               # quello nel pacco c'è ancora

    def test_ordine_arrivato_con_il_pezzo_nel_carrello(self):
        self.articolo('0001', negozio=1)
        self.carrello.aggiungi(self.al_banco('0001'), 1)
        self.ricevi(1001, ('0001', 1, 10.0))
        _, ceduti = ordini.vendi_al_banco(self.cur, self.carrello, 'POS')
        self.assertEqual(ceduti, [('#1001', False)])

    def test_senza_ordini_e_la_vendita_di_sempre(self):
        self.articolo('0001', negozio=2)
        self.assertEqual(self.al_banco('0001'), self.leggi('0001'))
        self.assertEqual(self.vendi('0001', 2), [])
        self.assertIsNone(ordini.articolo_al_banco(self.conn, '1'))


class TestAnnullare(BaseOrdini):
    def test_ordine_fermo(self):
        self.articolo('0001', negozio=1)
        online.metti_online(self.cur, '0001')
        self.ricevi(1001, ('0001', 2, 20.0))
        ordini.annulla(self.cur, 'id1001')
        self.assertEqual((self.conteggi(), self.disponibile('0001')), ((0, 0, 0), 1))
        op.registra_movimento(self.cur, CARICO, '0001', 5, destinazione=NEGOZIO)
        online.riprova_sospesi(self.cur)
        self.ricevi(1001, ('0001', 2, 20.0))
        self.assertEqual(self.vendite(), [])

    def test_ordine_gia_venduto(self):
        self.articolo('0001', negozio=1, box=1)
        self.articolo('0002', negozio=1, descrizione='Felpa')
        esito = self.ricevi(1001, ('0001', 2, 20.0), ('0002', 1, 15.0))
        self.prendi('0001')
        ordini.annulla(self.cur, 'id1001')
        self.assertEqual((self.giacenze('0001'), self.giacenze('0002')), ((1, 1), (1, 0)))
        self.assertEqual(self.transazione(esito.id_transazione)[0], 0.0)
        self.assertEqual([c.come for c in ordini.conclusi(self.conn)], [ordini.ANNULLATO])
        self.ricevi(1001, ('0001', 2, 20.0), ('0002', 1, 15.0))
        self.assertEqual(self.vendite(), [])
        with self.assertRaises(OperazioneNonValida):
            ordini.annulla(self.cur, 'id1001')

    def test_riaperto(self):
        self.articolo('0001', negozio=1)
        self.ricevi(1001, ('0001', 1, 12.0))
        self.prendi('0001')
        ordini.annulla(self.cur, 'id1001')
        self.assertIsNone(ordini.riapri(self.cur, 'id1001').problema)
        self.assertEqual(self.vendite(), [('0001', 1, NEGOZIO, 12.0)])
        self.assertEqual(self.da_prendere(), [('#1001', '0001', NEGOZIO, 1, 0)])

    def test_pronto_per_sbaglio(self):
        self.articolo('0001', negozio=1)
        self.ricevi(1001, ('0001', 1, 12.0))
        self.prendi('0001')
        ordini.riapri(self.cur, 'id1001')
        self.assertEqual(self.da_prendere(), [('#1001', '0001', NEGOZIO, 1, 1)])
        self.assertEqual(len(self.vendite()), 1)
        ordini.concludi(self.cur, 'id1001')
        self.assertEqual(self.da_prendere(), [])

    def test_riaperto_non_si_confonde_con_un_altro(self):
        """Rileggere un pezzo già nel pacco non può completare l'ordine di un altro: si conclude a mano."""
        self.articolo('0001', negozio=5)
        self.articolo('0002', negozio=5, descrizione='Felpa')
        self.ricevi(1001, ('0001', 1, 12.0))
        self.prendi('0001')
        ordini.riapri(self.cur, 'id1001')
        self.assertEqual(self.prendi('0001').tipo, GIA_PRESO)
        self.ricevi(1002, ('0002', 1, 12.0))
        with self.assertRaises(OperazioneNonValida):
            ordini.concludi(self.cur, 'id1002')             # gli manca un pezzo

    def test_spedito_o_pagato_mentre_si_rispondeva(self):
        self.articolo('0001', negozio=5)
        self.ricevi(1001, ('0001', 1, 12.0))
        self.ricevi(1002, ('0001', 1, 12.0), pagato=False)
        visti = [online.leggi_ordine(self.conn, id_) for id_ in ('id1001', 'id1002')]
        self.ricevi(1001, ('0001', 1, 12.0), evaso=True)
        self.ricevi(1002, ('0001', 1, 12.0))
        for visto in visti:
            with self.assertRaises(OperazioneNonValida):
                ordini.annulla(self.cur, visto.id, visto)
        with self.assertRaises(OperazioneNonValida):
            ordini.annulla(self.cur, 'id1001')
        self.assertEqual(self.giacenze('0001'), (3, 0))

    def test_rimesso_si_puo_abbinare_di_nuovo(self):
        self.articolo('0001', negozio=5)
        self.articolo('0002', negozio=5, descrizione='Felpa')
        self.ricevi(1001, ('1', 1, 12.0), ('2', 1, 3.0), ('0002', 1, 5.0))
        ordini.escludi_riga(self.cur, 'id1001', '2')
        online.abbina_codice(self.cur, 'id1001', '1', '0002')       # quello sbagliato
        ordini.annulla(self.cur, 'id1001')
        self.assertIsNotNone(ordini.riapri(self.cur, 'id1001').problema)
        self.assertEqual([m.riga.id for m in ordini.motivi(self.conn, 'id1001')], ['1', '2'])
        self.assertEqual((self.giacenze('0001'), self.giacenze('0002')), ((5, 0), (5, 0)))

    def test_annullato_a_meta_con_la_versione_precedente(self):
        """Lì Annulla vale una riga sola: l'ordine non deve sparire né restare a metà."""
        self.articolo('0001', negozio=5)
        self.articolo('0002', negozio=5, descrizione='Felpa')
        self.ricevi(1001, ('0001', 1, 12.0), ('0002', 1, 5.0))
        self.ricevi(1002, ('0001', 1, 12.0))
        op.annulla_movimento(self.cur, self.id_vendite()[0])
        ordini.ripara(self.cur)
        self.assertEqual([(c.ordine.numero, c.come) for c in ordini.conclusi(self.conn)], [('#1001', ordini.ANNULLATO)])
        self.assertEqual((self.giacenze('0001'), self.giacenze('0002')), ((4, 0), (5, 0)))
        self.assertIsNone(ordini.riapri(self.cur, 'id1001').problema)
        self.assertEqual(self.giacenze('0002'), (4, 0))

    def test_annullato_non_pagato_e_poi_pagato(self):
        self.articolo('0001', negozio=1)
        self.ricevi(1001, ('0001', 1, 12.0), pagato=False)
        self.assertEqual(self.conteggi(), (0, 0, 1))
        ordini.annulla(self.cur, 'id1001')
        self.ricevi(1001, ('0001', 1, 12.0), pagato=False)
        self.assertEqual(self.conteggi(), (0, 0, 0))
        self.ricevi(1001, ('0001', 1, 12.0))
        self.assertEqual(self.conteggi(), (1, 0, 0))

    def test_dal_movimento_all_ordine(self):
        self.articolo('0001', negozio=3)
        self.ricevi(1001, ('0001', 1, 12.0))
        self.assertEqual(ordini.ordine_del_movimento(self.conn, self.id_vendite()[0]), ('id1001', '#1001'))
        self.carrello.aggiungi(self.leggi('0001'), 1)
        self.paga()
        self.assertIsNone(ordini.ordine_del_movimento(self.conn, self.id_vendite()[-1]))


class TestRisolvere(BaseOrdini):
    def test_motivi(self):
        self.articolo('0001', negozio=1, box=1)
        self.ricevi(1001, ('0001', 3, 30.0), ('1', 1, 5.0), pagato=False)
        motivi = ordini.motivi(self.conn, 'id1001')
        self.assertEqual([m.tipo for m in motivi], [PAGAMENTO, CODICE, PEZZI])
        self.assertEqual((motivi[2].codice, motivi[2].servono, motivi[2].risultano), ('0001', 3, 2))
        self.assertEqual((motivi[1].riga.id, motivi[1].riga.sku), ('2', '1'))
        self.assertEqual(self.conteggi(), (0, 1, 0))

    def test_riga_che_non_e_merce(self):
        self.articolo('0001', negozio=1)
        self.ricevi(1001, ('0001', 1, 10.0), ('', 1, 2.0))
        with self.assertRaises(OperazioneNonValida):
            ordini.escludi_riga(self.cur, 'id1001', '1')            # è un articolo vero
        esito = ordini.escludi_riga(self.cur, 'id1001', '2')
        self.assertIsNone(esito.problema)
        self.assertEqual(self.verifica_totale(esito.id_transazione), 10.0)
        self.assertEqual(self.da_prendere(), [('#1001', '0001', NEGOZIO, 1, 0)])

    def test_non_si_esclude_l_unica_riga(self):
        self.ricevi(1001, ('', 1, 2.0))
        with self.assertRaises(OperazioneNonValida):
            ordini.escludi_riga(self.cur, 'id1001', '1')

    def test_il_codice_del_sito_si_conserva(self):
        self.articolo('0001')
        self.ricevi(1001, ('1', 1, 10.0))
        online.abbina_codice(self.cur, 'id1001', '1', '0001')
        riga, = online.ordini_sospesi(self.conn)[0].ordine.righe
        self.assertEqual((riga.sku, riga.sku_sito), ('0001', '1'))

    def test_non_si_abbina_una_riga_a_posto(self):
        self.articolo('0001')
        self.articolo('0002')
        self.ricevi(1001, ('0001', 1, 10.0))
        with self.assertRaises(OperazioneNonValida):
            online.abbina_codice(self.cur, 'id1001', '1', '0002')

    def test_il_piu_vecchio(self):
        self.articolo('0001', negozio=5)
        self.ricevi(1002, ('0001', 1, 10.0))
        self.ricevi(1001, ('1', 1, 10.0))
        self.ricevi(1000, ('0001', 1, 10.0), pagato=False)          # non aspetta noi
        self.assertEqual(ordini.conteggi(self.conn).piu_vecchio, '2026-12-23T17:00:00Z')


class TestArticoliOnline(BaseOrdini):
    def test_conto(self):
        self.articolo('0001', negozio=6, box=2)
        online.metti_online(self.cur, '0001', riserva=1)
        self.ricevi(1009, ('0001', 1, 10.0), pagato=False)
        conto = online.conto(self.conn, '0001')
        self.assertEqual((conto.negozio, conto.box, conto.riserva, conto.pezzi), (6, 2, 1, 6))
        self.assertEqual(conto.sospesi, [('#1009', 1)])
        self.assertTrue(conto.in_vendita)

    def test_conto_e_disponibili_concordano(self):
        casi = ((3, 2, 0, True), (-1, 3, 0, True), (1, 0, 5, True), (-2, 0, 0, True), (4, 4, 1, False))
        for i, (negozio, box, riserva, attivo) in enumerate(casi):
            codice = f'000{i}'
            self.articolo(codice, negozio=negozio, box=box)
            online.metti_online(self.cur, codice, riserva)
            if not attivo:
                op.archivia(self.cur, codice)
            self.assertEqual(online.conto(self.conn, codice).pezzi, self.disponibile(codice))

    def test_mai_messo_online(self):
        self.articolo('0001', negozio=6)
        conto = online.conto(self.conn, '0001')
        self.assertEqual((conto.in_vendita, conto.pezzi), (False, 0))

    def test_piu_articoli_insieme(self):
        for codice in ('0001', '0002', '0003'):
            self.articolo(codice, negozio=2)
        op.archivia(self.cur, '0002')
        self.assertEqual(online.metti_online_insieme(self.cur, ['0001', '0002', '0003'], 1), 2)
        self.assertEqual(online.disponibili(self.conn), {'0001': 1, '0003': 1})
        self.assertEqual(online.togli_online_insieme(self.cur, ['0001', '0002']), 1)
        self.assertEqual(online.disponibili(self.conn), {'0001': 0, '0003': 1})
        with self.assertRaises(ArticoloInesistente):
            online.metti_online_insieme(self.cur, ['0001', '9'], 0)

    def test_filtro_in_articoli(self):
        for codice in ('0001', '0002'):
            self.articolo(codice)
            online.metti_online(self.cur, codice)
        online.togli_online(self.cur, '0002')
        self.assertEqual([a.codice for a in op.cerca_articoli(self.conn, '', op.ONLINE)], ['0001'])
        self.assertEqual(op.conta_articoli(self.conn)[op.ONLINE], 1)


class TestQuando(unittest.TestCase):
    def test_formati_e_giorni(self):
        adesso = datetime.datetime(2026, 12, 24, 9, tzinfo=datetime.timezone.utc)
        locale = adesso.astimezone().strftime('%H:%M')
        oggi = adesso.astimezone().date()
        self.assertEqual(op.quando('2026-12-24T09:00:00Z', oggi), f'oggi alle {locale}')
        self.assertEqual(op.quando('2026-12-24 09:00:00', oggi), f'oggi alle {locale}')
        self.assertEqual(op.quando('2026-12-23T09:00:00Z', oggi), f'ieri alle {locale}')
        self.assertEqual(op.quando('2026-12-20T09:00:00Z', oggi), f'il 20/12 alle {locale}')


if __name__ == '__main__':
    unittest.main()
