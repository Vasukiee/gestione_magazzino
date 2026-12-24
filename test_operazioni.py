"""Test della logica di vendita, magazzino e sconti (senza grafica).

Si eseguono con:  python -m unittest test_operazioni -v
"""
import contextlib
import datetime
import io
import os
import sqlite3
import time
import unittest
from decimal import Decimal
from unittest import mock

import inventario
import operazioni as op
import sconti
from carrello import Carrello, registra_vendita
from inventario import (BOX, CARICO, MODIFICA_ANAGRAFICA, NEGOZIO, RESO_CLIENTE,
                        RESO_FORNITORE, RETTIFICA_NEGATIVA, RETTIFICA_POSITIVA,
                        SCARICO, TRASFERIMENTO, ValoreNonValido)
from operazioni import (ArticoloInesistente, OperazioneNonValida,
                        ScortaInsufficiente)
from sconti import CAUSALE_PREDEFINITA, Sconto
from setup_db import inizializza_database

OGGI = datetime.date(2026, 12, 23)
IERI = OGGI - datetime.timedelta(days=1)
DOMANI = OGGI + datetime.timedelta(days=1)

# Schema creato dalla versione in uso in negozio prima degli sconti.
SCHEMA_PRECEDENTE = """
CREATE TABLE articoli (codice TEXT PRIMARY KEY, descrizione TEXT NOT NULL, colore TEXT, taglia TEXT,
    prezzo_acquisto REAL, prezzo_vendita REAL, soglia_minima INTEGER DEFAULT 2,
    attivo INTEGER NOT NULL DEFAULT 1);
CREATE TABLE depositi (id INTEGER PRIMARY KEY, nome_deposito TEXT NOT NULL);
CREATE TABLE fornitori (id INTEGER PRIMARY KEY AUTOINCREMENT, ragione_sociale TEXT NOT NULL UNIQUE);
CREATE TABLE transazioni (id INTEGER PRIMARY KEY AUTOINCREMENT, data_ora DATETIME DEFAULT CURRENT_TIMESTAMP,
    totale REAL NOT NULL, metodo_pagamento TEXT);
CREATE TABLE movimenti_magazzino (id INTEGER PRIMARY KEY AUTOINCREMENT, codice TEXT NOT NULL,
    quantita INTEGER NOT NULL, id_deposito_origine INTEGER, id_deposito_destinazione INTEGER,
    tipo INTEGER NOT NULL, data_ora DATETIME DEFAULT CURRENT_TIMESTAMP, id_fornitore INTEGER,
    riferimento_bolla TEXT, id_transazione INTEGER, storico_passivo INTEGER DEFAULT 0,
    nome_fornitore_storico TEXT,
    FOREIGN KEY (codice) REFERENCES articoli (codice),
    FOREIGN KEY (id_deposito_origine) REFERENCES depositi (id),
    FOREIGN KEY (id_deposito_destinazione) REFERENCES depositi (id),
    FOREIGN KEY (id_fornitore) REFERENCES fornitori (id),
    FOREIGN KEY (id_transazione) REFERENCES transazioni (id));
INSERT INTO depositi VALUES (1, 'Negozio'), (2, 'Box');
INSERT INTO articoli VALUES ('0001', 'Maglia', 'Blu', 'M', 5, 12.5, 2, 1);
INSERT INTO transazioni VALUES (1, '2026-01-05 10:00:00', 25.0, 'POS');
INSERT INTO movimenti_magazzino VALUES
    (1, '0001', 10, NULL, 1, 1, '2026-01-05 09:00:00', NULL, 'B1', NULL, 0, NULL),
    (2, '0001', 2, 1, NULL, 2, '2026-01-05 10:00:00', NULL, NULL, 1, 0, NULL);
"""


def inizializza(conn):
    with contextlib.redirect_stdout(io.StringIO()):
        inizializza_database(conn)


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.addCleanup(self.conn.close)
        self.conn.execute("PRAGMA foreign_keys=ON")
        inizializza(self.conn)
        self.cur = self.conn.cursor()
        orologio = mock.patch.object(sconti, 'data_odierna', return_value=OGGI)
        self.orologio = orologio.start()
        self.addCleanup(orologio.stop)
        self.carrello = Carrello()

    def articolo(self, codice, prezzo=10.0, negozio=0, box=0, descrizione='Maglia', colore='Blu', taglia='M'):
        op.crea_articolo(self.cur, codice, descrizione, colore, taglia, 4.0, prezzo)
        for quantita, deposito in ((negozio, NEGOZIO), (box, BOX)):
            if quantita > 0:
                op.registra_movimento(self.cur, CARICO, codice, quantita, destinazione=deposito)
            elif quantita < 0:
                inventario.registra_rettifica(self.cur, codice, deposito, quantita)
        self.conn.commit()
        return self.leggi(codice)

    def leggi(self, codice):
        return op.leggi_articolo(self.conn, codice)

    def giacenze(self, codice):
        return inventario.giacenze(self.conn, codice)

    def movimenti(self, tipo=None):
        """Righe (tipo, codice, quantita, nota), nell'ordine di scrittura."""
        return [r for r in self.conn.execute(
            "SELECT tipo, codice, quantita, riferimento_bolla FROM movimenti_magazzino ORDER BY id")
            if tipo is None or r[0] == tipo]

    def paga(self, metodo='POS'):
        esito = registra_vendita(self.cur, self.carrello, metodo)
        self.conn.commit()
        return esito

    def transazione(self, id_transazione):
        return self.conn.execute(
            "SELECT totale, metodo_pagamento, sconto_percentuale, sconto_importo, sconto_causale "
            "FROM transazioni WHERE id = ?", (id_transazione,)).fetchone()

    def verifica_totale(self, id_transazione):
        """totale = somma di prezzo_unitario x quantità delle righe valide, meno lo sconto."""
        righe = self.conn.execute(
            "SELECT prezzo_unitario, quantita FROM movimenti_magazzino "
            "WHERE id_transazione = ? AND storico_passivo = 0", (id_transazione,)).fetchall()
        somma = sum(Decimal(str(prezzo)) * quantita for prezzo, quantita in righe)
        totale, _, _, sconto, _ = self.transazione(id_transazione)
        self.assertEqual(Decimal(str(totale)), somma - Decimal(str(sconto or 0)))
        return totale


class TestValori(unittest.TestCase):
    def test_punto_delle_migliaia_rifiutato(self):
        for testo, atteso in (('1.500', 'Scrivi 1500 oppure 1,50'), ('€ 12.345', 'Scrivi 12345 oppure 12,34'),
                              ('.500', 'Scrivi 500 oppure 0,50')):
            with self.assertRaises(ValoreNonValido) as contesto:
                inventario.parse_prezzo(testo, 'Prezzo')
            self.assertIn(atteso, str(contesto.exception))

    def test_prezzi_validi(self):
        for testo, atteso in (('12.50', 12.5), ('12,5', 12.5), ('1500', 1500.0), ('1500,00 €', 1500.0),
                              ('0,5', 0.5), (',5', 0.5), ('7.', 7.0), ('2,675', 2.68), ('', 0.0)):
            self.assertEqual(inventario.parse_prezzo(testo), atteso, testo)

    def test_prezzi_non_validi(self):
        for testo in ('1.234,50', '1_000', '1e3', 'nan', 'inf', '٣', '.', '1 500', '9' * 400):
            with self.assertRaises(ValoreNonValido, msg=testo):
                inventario.parse_prezzo(testo)

    def test_quantita_solo_cifre(self):
        self.assertEqual(inventario.parse_quantita(' 0012 '), 12)
        self.assertEqual(inventario.parse_quantita('9999', minimo=1, massimo=9999), 9999)
        for testo in ('', None, '0', '10000', '+3', '1_0', '-1', '²', '٣', '2.0', '1 2'):
            with self.assertRaises(ValoreNonValido, msg=testo):
                inventario.parse_quantita(testo, 'Quantità', 1, 9999)

    def test_importi(self):
        self.assertEqual(inventario.euro(1234.5), '1.234,50 €')
        self.assertEqual(inventario.euro(1234567.891), '1.234.567,89 €')
        self.assertEqual(inventario.euro(None), '0,00 €')
        self.assertEqual(inventario.euro(-0.001), '0,00 €')
        self.assertEqual(inventario.euro(2.675), '2,68 €')
        self.assertEqual(inventario.prezzo_per_campo(1234.5), '1234,50')
        self.assertEqual(inventario.parse_prezzo(inventario.prezzo_per_campo(1234.5)), 1234.5)


class TestSconto(unittest.TestCase):
    def test_applica_e_testo(self):
        self.assertEqual(Sconto(percentuale=30).applica(139.0), 97.3)
        self.assertEqual(Sconto(percentuale=15).applica(24.9), 21.17)   # 21,165
        self.assertEqual(Sconto(percentuale=50).applica(0.05), 0.03)    # 0,025
        self.assertEqual(Sconto(importo=5.0).applica(24.9), 19.9)
        self.assertEqual(Sconto(percentuale=30).testo, '30%')
        self.assertEqual(Sconto(importo=5.0).testo, '5,00 €')

    def test_uno_solo_dei_due(self):
        for argomenti in ({}, {'percentuale': 10, 'importo': 1.0}):
            with self.assertRaises(ValueError):
                Sconto(**argomenti)

    def test_da_colonne(self):
        self.assertIsNone(Sconto.da_colonne(None, None))
        self.assertEqual(Sconto.da_colonne(20, None), Sconto(percentuale=20))
        self.assertEqual(Sconto.da_colonne(None, 3.0), Sconto(importo=3.0))
        # Nelle vendite l'importo tolto accompagna anche la percentuale.
        self.assertEqual(Sconto.da_colonne(20, 3.0), Sconto(percentuale=20))

    def test_scadenza_compresa(self):
        sconto = Sconto(percentuale=30)
        self.assertEqual(sconti.sconto_in_corso(sconto, OGGI, OGGI), sconto)
        self.assertEqual(sconti.sconto_in_corso(sconto, None, OGGI), sconto)
        self.assertIsNone(sconti.sconto_in_corso(sconto, IERI, OGGI))
        self.assertIsNone(sconti.sconto_in_corso(None, None, OGGI))

    def test_parse_sconto(self):
        self.assertEqual(sconti.parse_sconto('30', False), Sconto(percentuale=30))
        self.assertEqual(sconti.parse_sconto(' 99% ', False), Sconto(percentuale=99))
        self.assertEqual(sconti.parse_sconto('2,50', True), Sconto(importo=2.5))
        for testo, in_euro in (('0', False), ('100', False), ('12,5', False), ('', False),
                               ('0', True), ('', True), ('-1', True), ('1.500', True)):
            with self.assertRaises(ValoreNonValido, msg=testo):
                sconti.parse_sconto(testo, in_euro)

    def test_parse_scadenza(self):
        casi = {'23/12/2026': OGGI, '23/12': OGGI, '22/12': datetime.date(2027, 12, 22),
                '6/1': datetime.date(2027, 1, 6), '29/02': datetime.date(2028, 2, 29),
                ' 05/03/2027 ': datetime.date(2027, 3, 5)}
        for testo, atteso in casi.items():
            self.assertEqual(sconti.parse_scadenza(testo, OGGI), atteso, testo)
        for testo in ('', '22/12/2026', '31/02', '31/02/2027', '2027-01-06', '6/1/27', 'domani', '0/1'):
            with self.assertRaises(ValoreNonValido, msg=testo):
                sconti.parse_scadenza(testo, OGGI)


class TestScontiArticoli(Base):
    def setUp(self):
        super().setUp()
        self.articolo('M1', 10.0, negozio=2)
        self.articolo('M2', 4.0, negozio=2, colore='Rosso')
        self.articolo('G1', 10.0, negozio=2, descrizione='Giacca')

    def sconta(self, codici, sconto, fino_al=None):
        sconti.imposta_sconto(self.cur, codici, sconto, fino_al)
        self.conn.commit()

    def test_varianti(self):
        self.assertEqual(sconti.varianti(self.conn, 'M1'), ['M1', 'M2'])
        op.archivia(self.cur, 'M2')
        self.assertEqual(sconti.varianti(self.conn, 'M1'), ['M1'])
        self.assertEqual(sconti.varianti(self.conn, 'M2'), ['M1', 'M2'])

    def test_imposta_e_togli_su_tutte_le_varianti(self):
        self.sconta(sconti.varianti(self.conn, 'M1'), Sconto(percentuale=30), OGGI)
        for codice, prezzo in (('M1', 7.0), ('M2', 2.8), ('G1', 10.0)):
            self.assertEqual(self.leggi(codice).prezzo(), prezzo)
        self.assertEqual(self.leggi('M1').sconto_fino_al, OGGI)
        self.assertEqual(self.leggi('M1').prezzo_vendita, 10.0)
        sconti.togli_sconto(self.cur, ['M1', 'M2'])
        self.assertIsNone(self.leggi('M1').sconto_archiviato)
        self.assertIsNone(self.leggi('M1').sconto_fino_al)

    def test_cambiare_tipo_di_sconto_sostituisce_il_precedente(self):
        self.sconta(['M1'], Sconto(percentuale=30), OGGI)
        self.sconta(['M1'], Sconto(importo=2.0))
        articolo = self.leggi('M1')
        self.assertEqual((articolo.sconto_archiviato, articolo.sconto_fino_al), (Sconto(importo=2.0), None))

    def test_rifiutato_se_una_sola_variante_scende_a_zero(self):
        for importo in (4.0, 5.0):
            with self.assertRaises(OperazioneNonValida) as contesto:
                self.sconta(['M1', 'M2'], Sconto(importo=importo))
            self.assertIn('Maglia, Rosso M', str(contesto.exception))
            self.assertIsNone(self.leggi('M1').sconto_archiviato)
        self.sconta(['M1', 'M2'], Sconto(importo=3.99))
        self.assertEqual(self.leggi('M2').prezzo(), 0.01)

    def test_percentuale_che_arrotonda_a_zero(self):
        self.articolo('X', 0.05)
        with self.assertRaises(OperazioneNonValida):
            self.sconta(['X'], Sconto(percentuale=99))

    def test_codice_inesistente(self):
        with self.assertRaises(ArticoloInesistente):
            self.sconta(['M1', 'ZZ'], Sconto(percentuale=10))
        self.assertIsNone(self.leggi('M1').sconto_archiviato)

    def test_scadenza(self):
        self.sconta(['M1'], Sconto(percentuale=30), OGGI)
        articolo = self.leggi('M1')
        self.assertEqual((articolo.prezzo(OGGI), articolo.prezzo(DOMANI)), (7.0, 10.0))
        self.assertIsNone(articolo.sconto(DOMANI))
        self.assertEqual(articolo.sconto_archiviato, Sconto(percentuale=30))

    def test_scadenza_proposta(self):
        self.assertIsNone(sconti.scadenza_proposta(self.conn, OGGI))
        self.sconta(['M1'], Sconto(percentuale=30), IERI)
        self.sconta(['G1'], Sconto(percentuale=30))
        self.assertIsNone(sconti.scadenza_proposta(self.conn, OGGI))
        self.sconta(['M1'], Sconto(percentuale=30), OGGI)
        self.sconta(['M2'], Sconto(percentuale=30), DOMANI)
        self.assertEqual(sconti.scadenza_proposta(self.conn, OGGI), DOMANI)

    def test_esaurimento_finisce_con_il_carico_a_zero(self):
        self.sconta(['M1'], Sconto(percentuale=30))
        esito = op.registra_movimento(self.cur, CARICO, 'M1', 1, destinazione=NEGOZIO)
        self.assertFalse(esito.sconto_terminato)        # merce arrivata prima che finisse
        self.assertEqual(esito.articolo.sconto(), Sconto(percentuale=30))

        op.registra_movimento(self.cur, RESO_FORNITORE, 'M1', 3, origine=NEGOZIO)
        op.registra_movimento(self.cur, RESO_CLIENTE, 'M1', 1, destinazione=NEGOZIO)
        self.assertEqual(self.leggi('M1').prezzo(), 7.0)        # l'ultimo pezzo reso resta scontato

        op.registra_movimento(self.cur, RESO_FORNITORE, 'M1', 1, origine=NEGOZIO)
        esito = op.registra_movimento(self.cur, CARICO, 'M1', 5, destinazione=NEGOZIO)
        self.assertEqual(esito.sconto_terminato, Sconto(percentuale=30))
        self.assertIsNone(esito.articolo.sconto_archiviato)
        self.assertEqual(self.leggi('M1').prezzo(), 10.0)

    def test_esaurimento_conta_anche_il_box_e_la_giacenza_negativa(self):
        self.articolo('B', 10.0, box=1)
        self.articolo('N', 10.0, negozio=-2)
        self.sconta(['B', 'N'], Sconto(importo=1.0))
        self.assertFalse(op.registra_movimento(self.cur, CARICO, 'B', 1, destinazione=NEGOZIO).sconto_terminato)
        self.assertTrue(op.registra_movimento(self.cur, CARICO, 'N', 1, destinazione=NEGOZIO).sconto_terminato)

    def test_sconto_con_data_e_correzione_manuale_non_finiscono(self):
        self.articolo('D', 10.0)
        self.articolo('E', 10.0)
        self.sconta(['D'], Sconto(percentuale=30), DOMANI)
        self.sconta(['E'], Sconto(percentuale=30))
        self.assertFalse(op.registra_movimento(self.cur, CARICO, 'D', 1, destinazione=NEGOZIO).sconto_terminato)
        op.modifica_articolo(self.cur, 'E', 'Maglia', 'Blu', 'M', 4.0, 10.0, giac_negozio=3)
        self.assertEqual(self.leggi('D').prezzo(), 7.0)
        self.assertEqual(self.leggi('E').prezzo(), 7.0)

    def test_modifica_prezzo_sotto_lo_sconto_in_euro(self):
        self.sconta(['M1'], Sconto(importo=5.0))
        with self.assertRaises(OperazioneNonValida):
            op.modifica_articolo(self.cur, 'M1', 'Maglia', 'Blu', 'M', 4.0, 5.0)
        op.modifica_articolo(self.cur, 'M1', 'Maglia', 'Blu', 'M', 4.0, 6.0)
        self.assertEqual(self.leggi('M1').prezzo(), 1.0)
        # Con il prezzo tolto lo sconto non può renderlo negativo.
        op.modifica_articolo(self.cur, 'M1', 'Maglia', 'Blu', 'M', 4.0, 0.0)
        self.assertEqual((self.leggi('M1').prezzo(), self.leggi('M1').sconto()), (0.0, None))
        self.assertEqual(op.cerca_articoli(self.conn, filtro=op.IN_SCONTO), [])
        self.assertEqual(op.conta_articoli(self.conn)[op.IN_SCONTO], 0)


class TestArticoli(Base):
    ZERI = '0001234501813'
    SENZA = '1234501813'

    def test_nomi(self):
        self.assertEqual(self.articolo('A', taglia='M', colore='Verde').nome, 'Maglia, Verde M')
        self.assertEqual(self.leggi('A').variante, 'Verde, M')
        self.assertEqual(self.articolo('B', taglia='', colore='').nome, 'Maglia')
        self.assertEqual(self.articolo('C', taglia='L', colore='').nome, 'Maglia, L')
        self.assertIsNone(self.leggi('ZZ'))

    def test_crea(self):
        self.articolo('A')
        with self.assertRaisesRegex(OperazioneNonValida, 'esiste già'):
            op.crea_articolo(self.cur, 'A', 'Altra', '', '', 0, 0)
        with self.assertRaises(OperazioneNonValida):
            op.crea_articolo(self.cur, 'B', '  ', '', '', 0, 0)
        self.assertEqual(self.leggi('A').descrizione, 'Maglia')
        self.articolo('C', descrizione=' Maglia ', colore=' Blu')
        self.assertEqual(self.leggi('C').nome, 'Maglia, Blu M')
        self.assertEqual(sconti.varianti(self.conn, 'A'), ['A', 'C'])

    def test_zeri_iniziali_in_ogni_azione(self):
        self.articolo(self.ZERI, 10.0, negozio=5)
        self.articolo(self.SENZA, 20.0, negozio=5)
        intatto = self.leggi(self.SENZA)
        op.modifica_articolo(self.cur, self.ZERI, 'Nuova', 'Blu', 'M', 1.0, 11.0, giac_negozio=7, giac_box=1)
        sconti.imposta_sconto(self.cur, [self.ZERI], Sconto(percentuale=10))
        op.registra_movimento(self.cur, TRASFERIMENTO, self.ZERI, 1, NEGOZIO, BOX)
        self.carrello.aggiungi(self.leggi(self.ZERI), 1)
        esito = self.paga()
        op.annulla_movimento(self.cur, esito.id_movimenti[0])
        op.archivia(self.cur, self.ZERI)
        self.assertEqual(self.leggi(self.SENZA), intatto)
        articolo = self.leggi(self.ZERI)
        self.assertEqual((articolo.codice, articolo.attivo, articolo.giac_negozio, articolo.giac_box),
                         (self.ZERI, False, 6, 2))
        self.assertEqual([a.codice for a in op.cerca_articoli(self.conn, filtro=op.ARCHIVIATI)], [self.ZERI])
        op.ripristina(self.cur, self.ZERI)
        self.assertTrue(self.leggi(self.ZERI).attivo)

    def test_archivia_e_ripristina_verificano_la_riga(self):
        for azione in (op.archivia, op.ripristina):
            with self.assertRaises(ArticoloInesistente) as contesto:
                azione(self.cur, self.ZERI)
            self.assertEqual(contesto.exception.codice, self.ZERI)

    def test_modifica_scrive_le_note_di_oggi(self):
        self.articolo('A', 10.0, negozio=3, box=1)
        op.modifica_articolo(self.cur, 'A', 'Felpa', 'Blu', 'L', 4.0, 12.0, giac_negozio=5, giac_box=0)
        self.assertEqual(self.giacenze('A'), (5, 0))
        self.assertEqual(self.movimenti()[2:], [
            (RETTIFICA_POSITIVA, 'A', 2, 'Rettifica manuale da scheda articolo'),
            (RETTIFICA_NEGATIVA, 'A', 1, 'Rettifica manuale da scheda articolo'),
            (MODIFICA_ANAGRAFICA, 'A', 0, 'Modificato manualmente: Desc, Prezzo')])
        self.assertEqual(self.leggi('A').taglia, 'L')

    def test_modifica_non_tocca_giacenze_non_indicate(self):
        self.articolo('A', negozio=-3)
        op.modifica_articolo(self.cur, 'A', 'Maglia', 'Blu', 'XL', 4.0, 10.0)
        self.assertEqual((self.giacenze('A'), len(self.movimenti())), ((-3, 0), 1))
        with self.assertRaises(ArticoloInesistente):
            op.modifica_articolo(self.cur, 'ZZ', 'x', '', '', 0, 0)

    def test_archivia_a_zero(self):
        self.articolo('PIENO', negozio=1)
        self.articolo('BOX', box=1)
        for codice in ('Z1', 'Z2', 'CARRELLO'):
            self.articolo(codice)
        self.assertEqual(op.conta_a_zero(self.conn), 3)
        self.assertEqual(op.conta_a_zero(self.conn, ['CARRELLO']), 2)
        self.assertEqual(op.archivia_a_zero(self.cur, ['CARRELLO']), 2)
        self.assertEqual({a.codice for a in op.cerca_articoli(self.conn)}, {'PIENO', 'BOX', 'CARRELLO'})

    def test_cerca_e_conta(self):
        self.articolo('A', negozio=5, descrizione='Cintura 50%')
        self.articolo('B', negozio=1, colore='Rosso')
        self.articolo('C', negozio=9, descrizione='Abito_lungo')
        self.articolo('D', negozio=9)
        op.archivia(self.cur, 'D')
        sconti.imposta_sconto(self.cur, ['A', 'D'], Sconto(percentuale=10), OGGI)
        sconti.imposta_sconto(self.cur, ['C'], Sconto(importo=1.0), IERI)

        def codici(*argomenti):
            return [a.codice for a in op.cerca_articoli(self.conn, *argomenti, oggi=OGGI)]
        self.assertEqual(codici(), ['C', 'A', 'B'])
        self.assertEqual((codici('50%'), codici('_'), codici(' ross ')), (['A'], ['C'], ['B']))
        self.assertEqual(codici('', op.IN_ESAURIMENTO), ['B'])
        self.assertEqual(codici('', op.IN_SCONTO), ['A'])
        self.assertEqual(codici('', op.ARCHIVIATI), ['D'])
        self.assertEqual(op.conta_articoli(self.conn, OGGI),
                         {op.TUTTI: 3, op.IN_ESAURIMENTO: 1, op.IN_SCONTO: 1, op.ARCHIVIATI: 1, op.ONLINE: 0})
        self.assertTrue(self.leggi('B').in_esaurimento)
        self.assertFalse(self.leggi('A').in_esaurimento)

    def test_riepilogo_a_prezzo_pieno(self):
        self.articolo('A', 10.0, negozio=2, box=1)
        self.articolo('B', 0.1, negozio=3)
        self.articolo('C', 99.0, negozio=9)
        op.archivia(self.cur, 'C')
        sconti.imposta_sconto(self.cur, ['A'], Sconto(percentuale=50))
        self.assertEqual(op.riepilogo(self.conn),
                         {'pezzi': (5, 1), 'acquisto': (20.0, 4.0), 'vendita': (20.3, 10.0)})

    def test_riepilogo_vuoto(self):
        self.assertEqual(op.riepilogo(self.conn),
                         {'pezzi': (0, 0), 'acquisto': (0.0, 0.0), 'vendita': (0.0, 0.0)})


class TestMovimenti(Base):
    def test_carico(self):
        self.articolo('A', negozio=2, box=4)
        fornitore = op.salva_fornitore(self.cur, 'Aurora')
        esito = op.registra_movimento(self.cur, CARICO, 'A', 3, destinazione=NEGOZIO, id_fornitore=fornitore, bolla='77')
        self.assertEqual((esito.prima, esito.dopo), ((2, 4), (5, 4)))
        self.assertEqual((esito.articolo.giac_negozio, esito.ripristinato), (5, False))
        self.assertEqual(self.movimenti()[-1], (CARICO, 'A', 3, '77'))

    def test_scorta_insufficiente_e_forzatura(self):
        self.articolo('A', negozio=-1, box=2)
        for tipo, origine, destinazione, disponibile in ((TRASFERIMENTO, BOX, NEGOZIO, 2),
                                                         (RESO_FORNITORE, NEGOZIO, None, -1)):
            prima = len(self.movimenti())
            with self.assertRaises(ScortaInsufficiente) as contesto:
                op.registra_movimento(self.cur, tipo, 'A', 3, origine, destinazione)
            errore = contesto.exception
            self.assertEqual((errore.codice, errore.deposito, errore.disponibile, errore.richiesti, errore.nel_carrello),
                             ('A', origine, disponibile, 3, 0))
            self.assertEqual(len(self.movimenti()), prima)

        esito = op.registra_movimento(self.cur, TRASFERIMENTO, 'A', 3, BOX, NEGOZIO, forza=True)
        self.assertEqual((esito.prima, esito.dopo), ((-1, 2), (2, 0)))
        self.assertEqual(self.movimenti(RETTIFICA_POSITIVA)[-1],
                         (RETTIFICA_POSITIVA, 'A', 1, 'Allineamento forzato da discrepanza inventario'))

    def test_forzatura_da_giacenza_negativa(self):
        self.articolo('A', negozio=-2)
        esito = op.registra_movimento(self.cur, RESO_FORNITORE, 'A', 3, origine=NEGOZIO, forza=True)
        self.assertEqual(esito.dopo, (0, 0))
        self.assertEqual(self.movimenti(RETTIFICA_POSITIVA)[-1][2], 5)

    def test_archiviato_ripristinato(self):
        self.articolo('A', negozio=5, box=5)
        for tipo, origine, destinazione, atteso in (
                (CARICO, None, NEGOZIO, True), (RESO_CLIENTE, None, NEGOZIO, True),
                (TRASFERIMENTO, BOX, NEGOZIO, True), (RESO_FORNITORE, NEGOZIO, None, False)):
            op.archivia(self.cur, 'A')
            esito = op.registra_movimento(self.cur, tipo, 'A', 1, origine, destinazione)
            self.assertEqual((esito.ripristinato, esito.articolo.attivo), (atteso, atteso), tipo)

    def test_rifiuti(self):
        with self.assertRaises(ArticoloInesistente):
            op.registra_movimento(self.cur, RESO_FORNITORE, 'ZZ', 1, origine=NEGOZIO)
        self.articolo('A')
        for quantita, origine, destinazione in ((0, None, NEGOZIO), (1, None, None), (1, BOX, BOX)):
            with self.assertRaises(ValueError):
                op.registra_movimento(self.cur, TRASFERIMENTO, 'A', quantita, origine, destinazione)


class TestCarrello(Base):
    def setUp(self):
        super().setUp()
        self.a = self.articolo('A', 10.0, negozio=2)
        self.b = self.articolo('B', 6.5, negozio=9)

    def test_righe_unite_e_ultima_in_cima(self):
        self.carrello.aggiungi(self.a, 1)
        self.carrello.aggiungi(self.b, 3)
        riga = self.carrello.aggiungi(self.a, 1)
        self.assertEqual([(r.codice, r.quantita) for r in self.carrello.righe], [('A', 2), ('B', 3)])
        self.assertEqual((riga.importo, self.carrello.pezzi, self.carrello.totale), (20.0, 5, 39.5))
        self.carrello.imposta_quantita(self.b, 1)
        self.assertEqual([r.codice for r in self.carrello.righe], ['A', 'B'])
        self.carrello.togli('A')
        self.assertIsNone(self.carrello.riga('A'))
        self.assertFalse(self.carrello.vuoto)
        self.carrello.svuota()
        self.assertTrue(self.carrello.vuoto)

    def test_scorta(self):
        self.carrello.aggiungi(self.a, 2)
        with self.assertRaises(ScortaInsufficiente) as contesto:
            self.carrello.aggiungi(self.a, 1)
        errore = contesto.exception
        self.assertEqual((errore.disponibile, errore.richiesti, errore.nel_carrello), (2, 1, 2))
        with self.assertRaises(ScortaInsufficiente) as contesto:
            self.carrello.imposta_quantita(self.a, 4)
        self.assertEqual((contesto.exception.richiesti, contesto.exception.nel_carrello), (2, 2))
        self.assertEqual(self.carrello.riga('A').quantita, 2)

    def test_consenso(self):
        riga = self.carrello.aggiungi(self.a, 4, forza=True)
        self.assertEqual(riga.consenso, 4)
        self.carrello.imposta_quantita(self.a, 3)
        self.carrello.imposta_quantita(self.a, 4)       # già accettata
        with self.assertRaises(ScortaInsufficiente):
            self.carrello.imposta_quantita(self.a, 5)
        self.carrello.imposta_quantita(self.a, 2)       # entro la giacenza: decade
        self.assertEqual(riga.consenso, 0)
        with self.assertRaises(ScortaInsufficiente):
            self.carrello.imposta_quantita(self.a, 3)

    def test_ridurre_non_pone_domande(self):
        self.carrello.aggiungi(self.b, 9)
        op.registra_movimento(self.cur, TRASFERIMENTO, 'B', 8, NEGOZIO, BOX)
        self.assertEqual(self.carrello.imposta_quantita(self.leggi('B'), 8).quantita, 8)

    def test_quantita_minima(self):
        with self.assertRaises(ValueError):
            self.carrello.aggiungi(self.a, 0)
        self.carrello.aggiungi(self.a, 1)
        with self.assertRaises(ValueError):
            self.carrello.imposta_quantita(self.a, 0)

    def test_prezzo_mancante(self):
        with self.assertRaisesRegex(OperazioneNonValida, 'Prezzo mancante'):
            self.carrello.aggiungi(self.articolo('Z', 0.0, negozio=1), 1)
        self.assertTrue(self.carrello.vuoto)

    def test_prezzo_cambiato(self):
        self.carrello.aggiungi(self.a, 2)
        self.assertFalse(self.carrello.aggiorna(self.leggi('A')))
        op.modifica_articolo(self.cur, 'A', 'Maglia', 'Blu', 'M', 4.0, 12.0)
        self.assertTrue(self.carrello.aggiorna(self.leggi('A')))
        self.assertEqual(self.carrello.totale, 24.0)
        self.assertFalse(self.carrello.aggiorna(self.b))        # non è nel carrello

    def test_prezzo_azzerato_non_si_incassa(self):
        self.carrello.aggiungi(self.a, 1)
        op.modifica_articolo(self.cur, 'A', 'Maglia', 'Blu', 'M', 4.0, 0.0)
        self.assertTrue(self.carrello.aggiorna(self.leggi('A')))
        with self.assertRaisesRegex(OperazioneNonValida, 'Prezzo mancante'):
            self.paga()
        self.assertEqual(self.movimenti(SCARICO), [])

    def test_solo_questa_vendita(self):
        sconti.imposta_sconto(self.cur, ['A'], Sconto(percentuale=10))
        riga = self.carrello.aggiungi(self.leggi('A'), 1)
        self.assertEqual((riga.prezzo, riga.prezzo_pieno, riga.sconto.testo), (9.0, 10.0, '10%'))
        self.carrello.sconto_solo_vendita('A', Sconto(percentuale=50))
        self.assertEqual((riga.prezzo, riga.sconto), (5.0, Sconto(percentuale=50)))
        self.carrello.aggiorna(self.leggi('A'))
        self.carrello.aggiungi(self.leggi('A'), 1)
        self.assertEqual((riga.prezzo, riga.quantita), (5.0, 2))
        self.carrello.sconto_solo_vendita('A', None)
        self.assertEqual(riga.prezzo, 9.0)
        # Resta fuori dall'archivio.
        self.assertEqual(self.leggi('A').sconto_archiviato, Sconto(percentuale=10))

    def test_solo_questa_vendita_non_coperto(self):
        riga = self.carrello.aggiungi(self.a, 1)
        with self.assertRaises(OperazioneNonValida):
            self.carrello.sconto_solo_vendita('A', Sconto(importo=10.0))
        self.assertIsNone(riga.sconto)
        self.carrello.sconto_solo_vendita('A', Sconto(importo=9.0))
        op.modifica_articolo(self.cur, 'A', 'Maglia', 'Blu', 'M', 4.0, 8.0)
        self.assertTrue(self.carrello.aggiorna(self.leggi('A')))
        self.assertEqual((riga.prezzo, riga.sconto), (8.0, None))

    def test_mezzanotte_non_cambia_il_totale_mostrato(self):
        sconti.imposta_sconto(self.cur, ['A'], Sconto(percentuale=30), OGGI)
        riga = self.carrello.aggiungi(self.leggi('A'), 1)
        self.orologio.return_value = DOMANI
        self.assertEqual((riga.prezzo, riga.sconto.testo, self.carrello.totale), (7.0, '30%', 7.0))
        esito = self.paga()
        self.assertEqual(self.verifica_totale(esito.id_transazione), 7.0)
        self.assertEqual(self.conn.execute(
            "SELECT prezzo_unitario, sconto_percentuale FROM movimenti_magazzino WHERE id = ?",
            (esito.id_movimenti[0],)).fetchone(), (7.0, 30))
        self.carrello.svuota()
        self.assertEqual(self.carrello.aggiungi(self.leggi('A'), 1).prezzo, 10.0)


class TestRevisione(Base):
    """Casi trovati provando a far sbagliare i conti."""

    def test_variante_senza_prezzo_non_ferma_lo_sconto_delle_altre(self):
        self.articolo('A', 20.0, taglia='M')
        self.articolo('B', 0.0, taglia='L')
        sconti.imposta_sconto(self.cur, sconti.varianti(self.conn, 'A'), Sconto(percentuale=30))
        self.assertEqual(self.leggi('A').prezzo(), 14.0)

    def test_sconto_resta_se_un_deposito_ha_ancora_pezzi(self):
        self.articolo('A', 20.0, negozio=-2, box=2)
        sconti.imposta_sconto(self.cur, ['A'], Sconto(percentuale=30))
        esito = op.registra_movimento(self.cur, CARICO, 'A', 1, destinazione=NEGOZIO)
        self.assertIsNone(esito.sconto_terminato)
        self.assertEqual(self.leggi('A').prezzo(), 14.0)

    def test_scadenza_proposta(self):
        self.articolo('A')
        self.articolo('B')
        sconti.imposta_sconto(self.cur, ['A'], Sconto(percentuale=30), OGGI)
        sconti.imposta_sconto(self.cur, ['B'], Sconto(percentuale=30), OGGI + datetime.timedelta(days=300))
        op.archivia(self.cur, 'B')
        self.assertEqual(sconti.scadenza_proposta(self.conn), OGGI)

    def test_articolo_nuovo_letto_due_volte_resta_un_carico(self):
        nuovo = self.articolo('N')
        self.carrello.aggiungi(nuovo, 1, nuovo=True)
        self.carrello.aggiungi(nuovo, 1, forza=True)
        self.paga()
        self.assertEqual([r[2] for r in self.movimenti(CARICO)], [2])
        self.assertEqual(self.movimenti(inventario.RETTIFICA_POSITIVA), [])

    def test_codice_letto_nel_prezzo(self):
        self.assertEqual(inventario.parse_prezzo('99999,99'), 99999.99)
        for codice in ('123456', '80012345', '8001234501813'):
            with self.assertRaises(inventario.ValoreNonValido):
                inventario.parse_prezzo(codice)
        with self.assertRaises(inventario.ValoreNonValido) as contesto:     # in coda a un prezzo già scritto
            inventario.parse_prezzo('59,908001234501813', 'Prezzo')
        self.assertEqual(str(contesto.exception), "Prezzo non valido. Scrivilo così: 59,90")

    def test_codice_letto_nella_quantita(self):
        for codice in ('0000000000017', '00017', '8001234501813'):
            with self.assertRaises(inventario.ValoreNonValido, msg=codice):
                inventario.parse_quantita(codice, 'quantità', 1, 9999)

    def test_codice_in_fondo(self):
        for testo, atteso in (('8001234501813', '8001234501813'), ('Gilet 80012345 ', '80012345'),
                              ('1182', ''), ('Gilet', ''), ('80012345 bis', ''), ('', '')):
            self.assertEqual(inventario.codice_in_fondo(testo), atteso, testo)

    def test_articolo_nuovo_caricato_davvero_torna_normale(self):
        """Dopo un carico vero la giacenza conta: oltre serve il consenso, anche per i pezzi già letti."""
        self.carrello.aggiungi(self.articolo('N'), 1, nuovo=True)
        op.registra_movimento(self.cur, CARICO, 'N', 2, destinazione=NEGOZIO)
        self.carrello.aggiorna(self.leggi('N'))
        self.assertFalse(self.carrello.riga('N').nuovo)
        with self.assertRaises(ScortaInsufficiente):
            self.carrello.aggiungi(self.leggi('N'), 9)

        self.carrello.aggiungi(self.articolo('P'), 5, nuovo=True)
        op.registra_movimento(self.cur, CARICO, 'P', 2, destinazione=NEGOZIO)
        self.carrello.aggiorna(self.leggi('P'))
        with self.assertRaises(ScortaInsufficiente):
            self.paga()

    def scontato_e_caricato(self, sconto=Sconto(percentuale=20)):
        """Uno sconto fino a esaurimento finito con un carico: ritorna l'id del carico."""
        self.articolo('A', 40.0)
        sconti.imposta_sconto(self.cur, ['A'], sconto)
        esito = op.registra_movimento(self.cur, CARICO, 'A', 3, destinazione=NEGOZIO)
        self.assertEqual((esito.sconto_terminato, self.leggi('A').sconto_archiviato), (sconto, None))
        return esito.id_movimento

    def test_annullare_il_carico_rimette_lo_sconto_finito(self):
        for sconto in (Sconto(percentuale=20), Sconto(importo=5.0)):
            with self.subTest(sconto=sconto):
                self.setUp()
                annullo = op.annulla_movimento(self.cur, self.scontato_e_caricato(sconto))
                self.assertEqual(annullo.torna_sconto, sconto)
                self.assertEqual((self.leggi('A').sconto_archiviato, self.leggi('A').sconto_fino_al), (sconto, None))

    def test_annullare_il_carico_non_tocca_uno_sconto_messo_dopo(self):
        carico = self.scontato_e_caricato()
        sconti.imposta_sconto(self.cur, ['A'], Sconto(percentuale=50))
        self.assertIsNone(op.annulla_movimento(self.cur, carico).torna_sconto)
        self.assertEqual(self.leggi('A').sconto(), Sconto(percentuale=50))

    def test_annullare_il_carico_con_altra_merce_nuova_non_rimette_lo_sconto(self):
        """Lo sconto torna solo quando di merce nuova non ne resta, in qualunque ordine si annulli."""
        sconto = Sconto(percentuale=20)
        for vendi in (0, 4):
            with self.subTest(vendi=vendi):
                self.setUp()
                primo = self.scontato_e_caricato()
                secondo = op.registra_movimento(self.cur, CARICO, 'A', 1, destinazione=NEGOZIO).id_movimento
                if vendi:
                    self.carrello.aggiungi(self.leggi('A'), vendi)
                    self.paga()
                self.assertIsNone(op.annulla_movimento(self.cur, primo).torna_sconto)
                self.assertIsNone(self.leggi('A').sconto())
                self.assertEqual(op.annulla_movimento(self.cur, secondo).torna_sconto, sconto)
                self.assertEqual(self.leggi('A').sconto(), sconto)

    def test_annullare_il_carico_dopo_un_reso_rimette_lo_sconto(self):
        carico = self.scontato_e_caricato()
        op.registra_movimento(self.cur, RESO_CLIENTE, 'A', 1, destinazione=NEGOZIO)
        self.assertEqual(op.annulla_movimento(self.cur, carico).torna_sconto, Sconto(percentuale=20))
        self.assertEqual(self.leggi('A').prezzo(), 32.0)

    def test_annullare_il_carico_non_rimette_uno_sconto_che_azzera_il_prezzo(self):
        carico = self.scontato_e_caricato(Sconto(importo=5.0))
        op.modifica_articolo(self.cur, 'A', 'Maglia', 'Blu', 'M', 1.0, 4.0)
        self.assertIsNone(op.annulla_movimento(self.cur, carico).torna_sconto)
        self.assertIsNone(self.leggi('A').sconto_archiviato)

    def test_a_zero_solo_se_lo_sono_entrambi_i_depositi(self):
        self.articolo('A', negozio=-3, box=3)
        self.articolo('Z')
        self.assertEqual(op.conta_a_zero(self.conn), 1)
        op.archivia_a_zero(self.cur)
        self.assertTrue(self.leggi('A').attivo)

    def test_lo_sconto_finito_non_compare_nello_storico_del_carico(self):
        self.scontato_e_caricato()
        intestazioni, righe = op.righe_storico(self.conn)
        self.assertEqual([r[intestazioni.index("Sconto articolo")] for r in righe], [''] * len(righe))


class TestScontoTotale(Base):
    def setUp(self):
        super().setUp()
        self.carrello.aggiungi(self.articolo('A', 10.0, negozio=9), 2)
        self.carrello.aggiungi(self.articolo('B', 6.5, negozio=9), 1)

    def test_in_euro(self):
        self.carrello.imposta_sconto_totale(Sconto(importo=5.0))
        c = self.carrello
        self.assertEqual((c.somma, c.sconto_importo, c.totale, c.causale), (26.5, 5.0, 21.5, 'Sconto cortesia'))
        self.assertEqual(c.sconto_totale, Sconto(importo=5.0))
        c.aggiungi(self.leggi('B'), 1)
        self.assertEqual((c.sconto_importo, c.totale), (5.0, 28.0))
        c.imposta_sconto_totale(None)
        self.assertEqual((c.sconto_totale, c.sconto_importo, c.totale), (None, 0.0, 33.0))

    def test_in_percentuale_si_ricalcola(self):
        self.carrello.imposta_sconto_totale(Sconto(percentuale=10), '  Cliente abituale ')
        self.assertEqual((self.carrello.sconto_importo, self.carrello.totale), (2.65, 23.85))
        self.carrello.togli('B')
        self.assertEqual((self.carrello.sconto_importo, self.carrello.totale), (2.0, 18.0))
        self.assertEqual(self.carrello.causale, 'Cliente abituale')

    def test_deve_restare_qualcosa_da_pagare(self):
        with self.assertRaisesRegex(OperazioneNonValida, 'minore del totale'):
            self.carrello.imposta_sconto_totale(Sconto(importo=26.5))
        self.carrello.imposta_sconto_totale(Sconto(importo=20.0))
        self.carrello.togli('B')
        self.assertIsNone(self.carrello.sconto_totale)
        # Mettere un altro sconto cancella l'avviso non ancora letto.
        self.carrello.imposta_sconto_totale(Sconto(importo=1.0))
        self.assertFalse(self.carrello.sconto_decaduto())

    def test_causale_vuota(self):
        self.carrello.imposta_sconto_totale(Sconto(percentuale=10), 'Altro')
        self.carrello.imposta_sconto_totale(Sconto(percentuale=10), '   ')
        self.assertEqual(self.carrello.causale, CAUSALE_PREDEFINITA)

    def test_si_somma_agli_sconti_degli_articoli(self):
        self.carrello.sconto_solo_vendita('A', Sconto(percentuale=50))
        self.carrello.imposta_sconto_totale(Sconto(importo=1.5))
        esito = self.paga()
        self.assertEqual((esito.totale, self.carrello.totale), (15.0, 15.0))
        self.assertEqual(self.verifica_totale(esito.id_transazione), 15.0)

    def test_in_euro_decade_se_non_coperto(self):
        self.carrello.imposta_sconto_totale(Sconto(importo=10.0), 'Altro')
        self.assertFalse(self.carrello.sconto_decaduto())
        self.carrello.togli('A')
        self.assertEqual((self.carrello.sconto_totale, self.carrello.totale), (None, 6.5))
        self.assertEqual(self.carrello.causale, CAUSALE_PREDEFINITA)
        self.assertTrue(self.carrello.sconto_decaduto())
        self.assertFalse(self.carrello.sconto_decaduto())
        self.carrello.aggiungi(self.leggi('A'), 2)
        self.assertEqual(self.carrello.totale, 26.5)

    def test_decade_anche_per_quantita_prezzo_e_sconto_di_riga(self):
        def sconto_e_modifica(modifica):
            carrello = Carrello()
            carrello.aggiungi(self.leggi('A'), 2)
            carrello.imposta_sconto_totale(Sconto(importo=15.0))
            modifica(carrello)
            return carrello.sconto_decaduto()
        self.assertTrue(sconto_e_modifica(lambda c: c.imposta_quantita(self.leggi('A'), 1)))
        self.assertTrue(sconto_e_modifica(lambda c: c.sconto_solo_vendita('A', Sconto(percentuale=50))))
        op.modifica_articolo(self.cur, 'A', 'Maglia', 'Blu', 'M', 4.0, 5.0)
        economico = self.leggi('A')
        op.modifica_articolo(self.cur, 'A', 'Maglia', 'Blu', 'M', 4.0, 10.0)
        self.assertTrue(sconto_e_modifica(lambda c: c.aggiorna(economico)))

    def test_oltre_il_totale_o_a_carrello_vuoto(self):
        with self.assertRaises(OperazioneNonValida):
            self.carrello.imposta_sconto_totale(Sconto(importo=26.51))
        with self.assertRaises(OperazioneNonValida):
            Carrello().imposta_sconto_totale(Sconto(percentuale=10))

    def test_non_passa_al_cliente_successivo(self):
        for svuota in (self.carrello.svuota, lambda: [self.carrello.togli(c) for c in 'AB']):
            self.carrello.aggiungi(self.leggi('A'), 1)
            self.carrello.imposta_sconto_totale(Sconto(percentuale=10), 'Altro')
            svuota()
            self.carrello.aggiungi(self.leggi('A'), 1)
            self.carrello.aggiungi(self.leggi('B'), 1)
            self.assertEqual((self.carrello.sconto_totale, self.carrello.totale), (None, 16.5))
            self.assertFalse(self.carrello.sconto_decaduto())


class TestVendita(Base):
    def test_totale_mostrato_e_registrato(self):
        # Importi che in virgola mobile non tornano (0,1 + 0,2 e simili).
        for numero, prezzo in enumerate((0.1, 0.2, 24.9, 1.15)):
            self.carrello.aggiungi(self.articolo(f'P{numero}', prezzo, negozio=9), 3)
        sconti.imposta_sconto(self.cur, ['P2'], Sconto(percentuale=15))
        self.carrello.aggiorna(self.leggi('P2'))
        self.carrello.imposta_sconto_totale(Sconto(percentuale=7), 'Fiera')
        mostrato = self.carrello.totale
        esito = self.paga('Contanti')
        self.assertEqual((esito.totale, esito.pezzi, len(esito.id_movimenti)), (mostrato, 12, 4))
        self.assertEqual(self.verifica_totale(esito.id_transazione), mostrato)
        self.assertEqual(self.transazione(esito.id_transazione),
                         (mostrato, 'Contanti', 7, self.carrello.sconto_importo, 'Fiera'))
        self.assertFalse(self.carrello.vuoto)       # lo svuota chi chiama, dopo il commit

    def test_prezzo_importato_con_piu_di_due_decimali(self):
        self.articolo('A', 1.0, negozio=9)
        self.conn.execute("UPDATE articoli SET prezzo_vendita = 3.333")
        self.carrello.aggiungi(self.leggi('A'), 3)
        self.carrello.aggiungi(self.articolo('B', 6.5, negozio=9), 1)
        self.assertEqual(self.carrello.totale, 16.49)
        esito = self.paga()
        self.assertEqual(self.verifica_totale(esito.id_transazione), 16.49)
        op.annulla_movimento(self.cur, esito.id_movimenti[1])
        self.assertEqual(self.verifica_totale(esito.id_transazione), 9.99)

    def test_nomi_in_ordine_di_lettura(self):
        self.carrello.aggiungi(self.articolo('G', negozio=1, descrizione='Giacca'), 1)
        self.carrello.aggiungi(self.articolo('C', negozio=3, descrizione='Calze'), 3)
        self.assertEqual(self.paga().nomi, ['Giacca', '3 Calze'])

    def test_senza_sconti_le_colonne_restano_vuote(self):
        self.carrello.aggiungi(self.articolo('A', 10.0, negozio=1), 1)
        esito = self.paga()
        self.assertEqual(self.transazione(esito.id_transazione), (10.0, 'POS', None, None, None))
        self.assertEqual(self.conn.execute(
            "SELECT prezzo_unitario, sconto_percentuale, sconto_importo FROM movimenti_magazzino WHERE id = ?",
            (esito.id_movimenti[0],)).fetchone(), (10.0, None, None))

    def test_carrello_vuoto(self):
        with self.assertRaises(OperazioneNonValida):
            self.paga()

    def test_forzata_poi_ridotta(self):
        a = self.articolo('A', negozio=2)
        self.carrello.aggiungi(a, 5, forza=True)
        self.carrello.imposta_quantita(a, 3)
        self.paga()
        self.assertEqual(self.giacenze('A'), (0, 0))
        self.assertEqual(self.movimenti(RETTIFICA_POSITIVA),
                         [(RETTIFICA_POSITIVA, 'A', 1, 'Allineamento forzato per vendita sottoscorta')])

    def test_forzata_poi_entro_la_giacenza(self):
        a = self.articolo('A', negozio=2)
        self.carrello.aggiungi(a, 5, forza=True)
        self.carrello.imposta_quantita(a, 1)
        self.paga()
        self.assertEqual((self.giacenze('A'), self.movimenti(RETTIFICA_POSITIVA)), ((1, 0), []))

    def test_forzata_e_poi_caricata(self):
        self.carrello.aggiungi(self.articolo('A', negozio=1), 3, forza=True)
        op.registra_movimento(self.cur, CARICO, 'A', 10, destinazione=NEGOZIO)
        self.carrello.aggiorna(self.leggi('A'))
        self.assertEqual(self.carrello.riga('A').consenso, 0)
        self.paga()
        self.assertEqual((self.giacenze('A'), self.movimenti(RETTIFICA_POSITIVA)), ((8, 0), []))

    def test_merce_spostata_mentre_e_nel_carrello(self):
        self.carrello.aggiungi(self.articolo('A', negozio=3), 3)
        op.registra_movimento(self.cur, TRASFERIMENTO, 'A', 2, NEGOZIO, BOX)
        self.conn.commit()
        with self.assertRaises(ScortaInsufficiente) as contesto:
            registra_vendita(self.cur, self.carrello, 'POS')
        errore = contesto.exception
        self.assertEqual((errore.codice, errore.disponibile, errore.richiesti, errore.nel_carrello), ('A', 1, 3, 0))
        self.assertFalse(self.conn.in_transaction)      # nulla è stato scritto
        self.carrello.imposta_quantita(self.leggi('A'), 3, forza=True)
        self.paga()
        self.assertEqual(self.giacenze('A'), (0, 2))
        self.assertEqual(self.movimenti(RETTIFICA_POSITIVA)[0][2], 2)

    def test_consenso_dato_e_giacenza_scesa_ancora(self):
        self.carrello.aggiungi(self.articolo('A', negozio=3), 5, forza=True)
        op.registra_movimento(self.cur, TRASFERIMENTO, 'A', 3, NEGOZIO, BOX)
        self.paga()
        self.assertEqual((self.giacenze('A'), self.movimenti(RETTIFICA_POSITIVA)[0][2]), ((0, 3), 5))

    def test_giacenza_negativa(self):
        self.carrello.aggiungi(self.articolo('A', negozio=-2), 1, forza=True)
        self.paga()
        self.assertEqual((self.giacenze('A'), self.movimenti(RETTIFICA_POSITIVA)[0][2]), ((0, 0), 3))

    def test_articolo_nuovo(self):
        self.carrello.aggiungi(self.articolo('N'), 2, nuovo=True)
        self.assertEqual(self.movimenti(), [])
        esito = self.paga()
        self.assertEqual(self.movimenti(), [
            (CARICO, 'N', 2, 'Carico implicito da vendita di articolo nuovo'), (SCARICO, 'N', 2, None)])
        self.assertEqual((self.giacenze('N'), esito.pezzi), ((0, 0), 2))

    def test_articolo_nuovo_tolto_dal_carrello(self):
        self.carrello.aggiungi(self.articolo('N'), 2, nuovo=True)
        self.carrello.togli('N')
        self.assertEqual((self.movimenti(), self.giacenze('N')), ([], (0, 0)))
        self.assertIsNotNone(self.leggi('N'))

    def test_articolo_nuovo_caricato_nel_frattempo(self):
        self.carrello.aggiungi(self.articolo('N'), 2, nuovo=True)
        op.registra_movimento(self.cur, CARICO, 'N', 5, destinazione=NEGOZIO)
        self.paga()
        self.assertEqual((self.giacenze('N'), len(self.movimenti(CARICO))), ((3, 0), 1))

    def test_articolo_nuovo_scontato_fino_a_esaurimento(self):
        """Il carico automatico non è un nuovo arrivo: lo sconto appena messo resta."""
        self.articolo('N')
        sconti.imposta_sconto(self.cur, ['N'], Sconto(percentuale=30))
        self.carrello.aggiungi(self.leggi('N'), 1, nuovo=True)
        self.paga()
        self.assertEqual(self.leggi('N').sconto(), Sconto(percentuale=30))

    def test_archiviato_si_vende_e_resta_archiviato(self):
        self.articolo('A', negozio=2)
        op.archivia(self.cur, 'A')
        self.carrello.aggiungi(self.leggi('A'), 1)
        self.paga()
        self.assertEqual((self.leggi('A').attivo, self.giacenze('A')), (False, (1, 0)))

    def test_vendita_fallita_non_lascia_scritture(self):
        for codice in ('A', 'B', 'C'):
            self.carrello.aggiungi(self.articolo(codice), 1, forza=True, nuovo=codice == 'B')
        prima = list(self.conn.iterdump())
        # Il database cede alla terza riga, quando le altre sono già scritte.
        self.conn.execute("CREATE TEMP TRIGGER guasto BEFORE INSERT ON movimenti_magazzino "
                          "WHEN NEW.codice = 'C' AND NEW.tipo = 2 BEGIN SELECT RAISE(ABORT, 'guasto'); END")
        self.conn.commit()
        with self.assertRaises(sqlite3.Error):
            registra_vendita(self.cur, self.carrello, 'POS')
        self.assertTrue(self.conn.in_transaction)
        self.conn.rollback()
        self.conn.execute("DROP TRIGGER guasto")
        self.assertEqual(list(self.conn.iterdump()), prima)
        self.assertEqual(self.carrello.pezzi, 3)


class TestAnnullo(Base):
    def vendi(self, *righe):
        for codice, prezzo, quantita in righe:
            self.carrello.aggiungi(self.leggi(codice) or self.articolo(codice, prezzo, negozio=9), quantita)
        esito = self.paga()
        self.carrello.svuota()
        return esito

    def annulla(self, id_movimento):
        anteprima = op.anteprima_annullo(self.conn, id_movimento)
        fatto = op.annulla_movimento(self.cur, id_movimento)
        self.conn.commit()
        self.assertEqual(anteprima, fatto)
        return fatto

    def test_prezzo_cambiato_dopo_la_vendita(self):
        esito = self.vendi(('A', 10.0, 2), ('B', 6.5, 1))
        op.modifica_articolo(self.cur, 'A', 'Maglia', 'Blu', 'M', 4.0, 99.0)
        annullo = self.annulla(esito.id_movimenti[0])
        self.assertEqual((annullo.totale_prima, annullo.totale_dopo, annullo.stimato), (26.5, 6.5, False))
        self.assertEqual((annullo.deposito, annullo.giac_prima, annullo.giac_dopo), (NEGOZIO, 7, 9))
        self.assertEqual((annullo.tipo, annullo.nome, annullo.quantita, annullo.metodo),
                         (SCARICO, 'Maglia, Blu M', 2, 'POS'))
        self.assertEqual(self.verifica_totale(esito.id_transazione), 6.5)
        self.assertEqual(self.giacenze('A'), (9, 0))

    def test_tutte_le_righe_danno_zero(self):
        esito = self.vendi(('A', 0.1, 3), ('B', 0.7, 1), ('C', 1.15, 2))
        for id_movimento in esito.id_movimenti:
            self.annulla(id_movimento)
            self.verifica_totale(esito.id_transazione)
        self.assertEqual(self.transazione(esito.id_transazione)[0], 0)

    def test_vendite_senza_prezzo_unitario(self):
        """Righe scritte dalla versione precedente: l'importo è stimato."""
        self.articolo('A', 12.0, negozio=9)
        self.articolo('B', 5.0, negozio=9)
        self.cur.execute("INSERT INTO transazioni (totale, metodo_pagamento) VALUES (25.0, 'POS')")
        transazione = self.cur.lastrowid
        righe = []
        for codice, quantita in (('A', 2), ('B', 1)):
            self.cur.execute("INSERT INTO movimenti_magazzino (codice, quantita, id_deposito_origine, tipo, id_transazione) "
                             "VALUES (?, ?, 1, 2, ?)", (codice, quantita, transazione))
            righe.append(self.cur.lastrowid)
        annullo = self.annulla(righe[0])
        self.assertEqual((annullo.totale_dopo, annullo.stimato), (1.0, True))
        annullo = self.annulla(righe[1])
        self.assertEqual((annullo.totale_dopo, annullo.stimato), (0.0, False))
        self.assertEqual(self.transazione(transazione)[0], 0)

    def test_stima_mai_sotto_zero(self):
        self.articolo('A', 50.0, negozio=9)
        self.cur.execute("INSERT INTO transazioni (totale, metodo_pagamento) VALUES (25.0, 'POS')")
        transazione = self.cur.lastrowid
        for _ in range(2):
            self.cur.execute("INSERT INTO movimenti_magazzino (codice, quantita, id_deposito_origine, tipo, id_transazione) "
                             "VALUES ('A', 1, 1, 2, ?)", (transazione,))
        self.assertEqual(self.annulla(self.cur.lastrowid).totale_dopo, 0.0)

    def test_riga_scontata(self):
        self.articolo('A', 10.0, negozio=3)
        sconti.imposta_sconto(self.cur, ['A'], Sconto(percentuale=30))
        esito = self.vendi(('A', None, 3), ('B', 6.5, 1))
        self.assertEqual(self.annulla(esito.id_movimenti[0]).totale_dopo, 6.5)
        self.assertEqual(self.leggi('A').prezzo(), 7.0)     # resta scontato

    def test_sconto_percentuale_sul_totale(self):
        self.carrello.aggiungi(self.articolo('A', 10.0, negozio=9), 2)
        self.carrello.imposta_sconto_totale(Sconto(percentuale=10), 'Fiera')
        esito = self.vendi(('B', 6.5, 1))
        annullo = self.annulla(esito.id_movimenti[0])
        self.assertEqual((annullo.totale_prima, annullo.totale_dopo, annullo.sconto_totale), (23.85, 5.85, 0.65))
        self.assertEqual(self.transazione(esito.id_transazione), (5.85, 'POS', 10, 0.65, 'Fiera'))
        self.verifica_totale(esito.id_transazione)
        self.assertEqual(self.annulla(esito.id_movimenti[1]).totale_dopo, 0.0)
        self.verifica_totale(esito.id_transazione)

    def test_sconto_in_euro_sul_totale(self):
        self.carrello.aggiungi(self.articolo('A', 10.0, negozio=9), 1)
        self.carrello.aggiungi(self.articolo('B', 8.0, negozio=9), 1)
        self.carrello.imposta_sconto_totale(Sconto(importo=5.0))
        esito = self.vendi(('C', 3.0, 1))
        a, b, c = esito.id_movimenti
        attesi = ((a, 6.0, 5.0), (b, 0.0, 3.0), (c, 0.0, 0.0))      # la seconda non copre più i 5 €
        for id_movimento, totale, sconto in attesi:
            annullo = self.annulla(id_movimento)
            self.assertEqual((annullo.totale_dopo, annullo.sconto_totale), (totale, sconto))
            self.assertEqual(self.verifica_totale(esito.id_transazione), totale)

    def test_deposito_che_cala(self):
        self.articolo('A', negozio=1, box=5)
        carico = self.conn.execute("SELECT MIN(id) FROM movimenti_magazzino").fetchone()[0]
        spostamento = op.registra_movimento(self.cur, TRASFERIMENTO, 'A', 2, BOX, NEGOZIO).id_movimento
        reso = op.registra_movimento(self.cur, RESO_FORNITORE, 'A', 3, NEGOZIO).id_movimento
        annullo = op.anteprima_annullo(self.conn, spostamento)
        self.assertEqual((annullo.deposito, annullo.giac_prima, annullo.giac_dopo), (NEGOZIO, 0, -2))
        self.assertIsNone(annullo.totale_prima)
        self.assertIsNone(annullo.totale_dopo)
        annullo = op.anteprima_annullo(self.conn, reso)
        self.assertEqual((annullo.deposito, annullo.giac_prima, annullo.giac_dopo), (NEGOZIO, 0, 3))
        self.annulla(carico)        # sotto zero si può
        self.assertEqual(self.giacenze('A'), (-1, 3))

    def test_forzata_conserva_la_correzione(self):
        self.carrello.aggiungi(self.articolo('A', negozio=1), 3, forza=True)
        esito = self.paga()
        self.assertEqual(self.annulla(esito.id_movimenti[0]).giac_dopo, 3)
        self.assertEqual(self.giacenze('A'), (3, 0))

    def test_due_volte_o_inesistente(self):
        esito = self.vendi(('A', 10.0, 1))
        self.annulla(esito.id_movimenti[0])
        with self.assertRaisesRegex(OperazioneNonValida, 'già annullata'):
            op.annulla_movimento(self.cur, esito.id_movimenti[0])
        with self.assertRaises(OperazioneNonValida):
            op.anteprima_annullo(self.conn, 9999)


class TestUltimeOperazioni(Base):
    def setUp(self):
        super().setUp()
        self.addCleanup(self._fuso, os.environ.get('TZ'))
        self._fuso('CET-1CEST,M3.5.0,M10.5.0/3')
        self.articolo('A')

    @staticmethod
    def _fuso(valore):
        if valore is None:
            os.environ.pop('TZ', None)
        else:
            os.environ['TZ'] = valore
        time.tzset()

    def scrivi(self, data_ora, tipo=CARICO, passivo=0, bolla=None):
        self.cur.execute("INSERT INTO movimenti_magazzino (codice, quantita, id_deposito_destinazione, tipo, data_ora, "
                         "storico_passivo, riferimento_bolla) VALUES ('A', 1, 1, ?, ?, ?, ?)",
                         (tipo, data_ora, passivo, bolla))
        return self.cur.lastrowid

    def ore(self, oggi):
        return [o.ora for o in op.ultime_operazioni(self.conn, oggi=oggi)]

    def test_giorno_locale_in_inverno(self):
        for data_ora in ('2026-12-22 22:59:59', '2026-12-22 23:00:00', '2026-12-23 17:42:10',
                         '2026-12-23 22:59:59', '2026-12-23 23:00:00'):
            self.scrivi(data_ora)
        self.assertEqual(self.ore(OGGI), ['23:59', '18:42', '00:00'])
        self.assertEqual(self.ore(IERI), ['23:59'])
        self.assertEqual(self.ore(DOMANI), ['00:00'])

    def test_giorno_del_cambio_ora(self):
        """Il 25 ottobre 2026 dura 25 ore: da 22:00 UTC del 24 a 23:00 UTC del 25."""
        for data_ora in ('2026-10-24 21:59:59', '2026-10-24 22:00:00', '2026-10-25 22:59:59', '2026-10-25 23:00:00'):
            self.scrivi(data_ora)
        self.assertEqual(self.ore(datetime.date(2026, 10, 25)), ['23:59', '00:00'])

    def test_fuso_a_ovest(self):
        self._fuso('EST5')
        self.scrivi('2026-12-24 03:00:00')
        self.assertEqual((self.ore(OGGI), self.ore(DOMANI)), (['22:00'], []))

    def test_righe_escluse(self):
        self.scrivi('2026-12-23', passivo=1)
        self.scrivi('23/12/2026', passivo=1)
        self.scrivi('2026-12-22T23:30:00', passivo=1)
        for tipo in (RETTIFICA_POSITIVA, RETTIFICA_NEGATIVA, MODIFICA_ANAGRAFICA):
            self.scrivi('2026-12-23 10:00:00', tipo)
        self.assertEqual(self.ore(OGGI), [])

    def test_ordine_e_limite(self):
        ids = [self.scrivi('2026-12-23 10:00:00') for _ in range(3)] + [self.scrivi('2026-12-23 09:00:00')]
        self.assertEqual([o.id for o in op.ultime_operazioni(self.conn, oggi=OGGI)], [ids[2], ids[1], ids[0], ids[3]])
        self.assertEqual([o.id for o in op.ultime_operazioni(self.conn, 1, OGGI)], [ids[2]])

    def test_note(self):
        fornitore = op.salva_fornitore(self.cur, 'Aurora')
        op.registra_movimento(self.cur, CARICO, 'A', 9, destinazione=NEGOZIO, id_fornitore=fornitore, bolla='1182')
        op.registra_movimento(self.cur, CARICO, 'A', 9, destinazione=NEGOZIO, bolla='1183')
        op.registra_movimento(self.cur, CARICO, 'A', 9, destinazione=NEGOZIO, id_fornitore=fornitore)
        op.elimina_fornitore(self.cur, fornitore)
        op.registra_movimento(self.cur, RESO_CLIENTE, 'A', 1, destinazione=NEGOZIO)
        op.registra_movimento(self.cur, TRASFERIMENTO, 'A', 2, NEGOZIO, BOX)
        self.carrello.aggiungi(self.leggi('A'), 1)
        self.paga()
        for sconto in (Sconto(percentuale=30), Sconto(importo=5.0)):
            self.carrello.sconto_solo_vendita('A', sconto)
            esito = self.paga('Contanti')
        self.carrello.svuota()
        self.carrello.aggiungi(self.articolo('N'), 1, nuovo=True)
        self.paga()
        op.annulla_movimento(self.cur, esito.id_movimenti[0])
        self.conn.execute("UPDATE movimenti_magazzino SET data_ora = '2026-12-23 10:00:00'")
        operazioni = op.ultime_operazioni(self.conn, oggi=OGGI)
        self.assertEqual([o.nota for o in operazioni], [
            'POS', 'Carico implicito da vendita di articolo nuovo', 'Contanti, sconto 5,00 €',
            'Contanti, sconto 30%', 'POS', 'da Negozio a Box', '', 'Aurora', 'bolla 1183', 'Aurora, bolla 1182'])
        self.assertEqual([o.annullata for o in operazioni].index(True), 2)
        self.assertEqual((operazioni[2].id_transazione, operazioni[2].nome), (esito.id_transazione, 'Maglia, Blu M'))

    def test_oggi_vero(self):
        """Una riga appena scritta compare senza indicare la data."""
        self.orologio.side_effect = datetime.date.today
        op.registra_movimento(self.cur, CARICO, 'A', 1, destinazione=NEGOZIO)
        self.assertEqual(len(op.ultime_operazioni(self.conn)), 1)

    def test_ora_nella_conferma_di_annullo(self):
        self.assertEqual(op.anteprima_annullo(self.conn, self.scrivi('2026-12-22 23:05:00')).ora, '00:05')


class TestEsportazioni(Base):
    COLONNE_STORICO = ["Data Ora", "Operazione", "Codice", "Descrizione", "Colore", "Taglia", "Costo", "Prezzo",
                       "Origine", "Destinazione", "Quantità", "Fornitore", "Note / Bolla", "Annullato"]

    def test_storico(self):
        self.articolo('0001', 10.0, negozio=9)
        self.carrello.aggiungi(self.leggi('0001'), 2)
        self.carrello.sconto_solo_vendita('0001', Sconto(percentuale=30))
        self.carrello.imposta_sconto_totale(Sconto(importo=1.0), 'Fiera')
        esito = self.paga()
        intestazioni, righe = op.righe_storico(self.conn)
        self.assertEqual(intestazioni, self.COLONNE_STORICO + [
            "Prezzo applicato", "Sconto articolo", "N. vendita", "Sconto sul totale", "Causale"])
        vendita, carico = righe
        self.assertEqual(vendita[1:], ('Scarico', '0001', 'Maglia', 'Blu', 'M', 4.0, 10.0, 'Negozio', '-', 2, '', '',
                                       'No', 7.0, '30%', esito.id_transazione, 1.0, 'Fiera'))
        self.assertEqual(carico[1:], ('Carico', '0001', 'Maglia', 'Blu', 'M', 4.0, 10.0, '-', 'Negozio', 9, '', '',
                                      'No', '', '', '', '', ''))

    def test_giacenze(self):
        self.articolo('A', 10.0, negozio=2, box=1)
        self.articolo('B', 10.0)
        op.archivia(self.cur, 'B')
        intestazioni, righe = op.righe_giacenze(self.conn)
        self.assertEqual(intestazioni, ["Codice", "Descrizione", "Colore", "Taglia", "Costo Acquisto", "Prezzo Vendita",
                                        "Giacenza Negozio", "Giacenza Box", "Giacenza Totale", "Archiviato"])
        self.assertEqual(righe, [('A', 'Maglia', 'Blu', 'M', 4.0, 10.0, 2, 1, 3, 'No')])
        self.assertEqual([(r[0], r[-1]) for r in op.righe_giacenze(self.conn, True)[1]], [('A', 'No'), ('B', 'Si')])

    def test_anomalie(self):
        self.articolo('A', 10.0, negozio=2)
        op.modifica_articolo(self.cur, 'A', 'Maglia', 'Blu', 'M', 4.0, 10.0, giac_negozio=1)
        intestazioni, righe = op.righe_anomalie(self.conn)
        self.assertEqual(intestazioni, ["Data Ora", "Operazione", "Codice", "Descrizione", "Colore", "Taglia",
                                        "Deposito Origine", "Deposito Destinazione", "Quantità", "Note Aggiuntive",
                                        "Annullato"])
        self.assertEqual([r[1:] for r in righe], [('Rettifica Negativa', 'A', 'Maglia', 'Blu', 'M', 'Negozio', '-', 1,
                                                   'Rettifica manuale da scheda articolo', 'No')])


class TestFornitori(Base):
    def test_salva_ed_elimina(self):
        aurora = op.salva_fornitore(self.cur, ' Aurora ')
        self.assertIn((aurora, 'Aurora'), op.fornitori(self.conn))
        for argomenti in (('Aurora',), ('  ',), ('Altro', 9999)):
            with self.assertRaises(OperazioneNonValida):
                op.salva_fornitore(self.cur, *argomenti)
        self.assertEqual(op.salva_fornitore(self.cur, 'Aurora Srl', aurora), aurora)
        self.articolo('A')
        op.registra_movimento(self.cur, CARICO, 'A', 1, destinazione=NEGOZIO, id_fornitore=aurora)
        self.assertEqual(op.movimenti_fornitore(self.conn, aurora), 1)
        op.elimina_fornitore(self.cur, aurora)
        self.assertNotIn(aurora, [f[0] for f in op.fornitori(self.conn)])
        self.assertEqual(self.conn.execute("SELECT id_fornitore, nome_fornitore_storico FROM movimenti_magazzino").fetchall(),
                         [(None, 'Aurora Srl')])
        with self.assertRaises(OperazioneNonValida):
            op.elimina_fornitore(self.cur, aurora)


class TestMigrazioneSconti(unittest.TestCase):
    def test_da_schema_precedente_due_volte(self):
        conn = sqlite3.connect(':memory:')
        self.addCleanup(conn.close)
        conn.executescript(SCHEMA_PRECEDENTE)
        prima = {t: conn.execute(f"SELECT * FROM {t}").fetchall()
                 for t in ('articoli', 'transazioni', 'movimenti_magazzino')}
        inizializza(conn)
        schema = conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
        inizializza(conn)
        self.assertEqual(conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall(), schema)
        attese = {
            'articoli': ['sconto_percentuale', 'sconto_importo', 'sconto_fino_al'],
            'movimenti_magazzino': ['prezzo_unitario', 'sconto_percentuale', 'sconto_importo'],
            'transazioni': ['sconto_percentuale', 'sconto_importo', 'sconto_causale'],
        }
        for tabella, colonne in attese.items():
            info = conn.execute(f"PRAGMA table_info({tabella})").fetchall()
            self.assertEqual([c[1] for c in info[-3:]], colonne)
            self.assertTrue(all(c[3] == 0 and c[4] is None for c in info[-3:]))      # facoltative
            self.assertEqual(conn.execute(f"SELECT * FROM {tabella}").fetchall(),
                             [riga + (None,) * 3 for riga in prima[tabella]])

        # Le scritture della versione precedente continuano a funzionare.
        conn.execute("INSERT INTO articoli (codice, descrizione, colore, taglia, prezzo_acquisto, prezzo_vendita) "
                     "VALUES ('2', 'Felpa', '', '', 1, 2)")
        conn.execute("INSERT INTO transazioni (totale, metodo_pagamento) VALUES (2, 'POS')")
        conn.execute("INSERT INTO movimenti_magazzino (codice, quantita, id_deposito_origine, id_deposito_destinazione, "
                     "tipo, id_transazione) VALUES ('2', 1, 1, NULL, 2, 2)")
        self.assertEqual(op.leggi_articolo(conn, '0001').giac_negozio, 8)
        annullo = op.annulla_movimento(conn.cursor(), 2)
        self.assertEqual((annullo.totale_prima, annullo.totale_dopo), (25.0, 0.0))


if __name__ == '__main__':
    unittest.main()
