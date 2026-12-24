"""Test della vendita online: quantità da mostrare e registrazione degli ordini (senza rete).

Si eseguono con:  python -m unittest test_negozio_online -v
"""
import sqlite3
import unittest

import negozio_online as online
import operazioni as op
from inventario import (BOX, CARICO, NEGOZIO, RETTIFICA_NEGATIVA,
                        RETTIFICA_POSITIVA, SCARICO)
from negozio_online import OrdineOnline, RigaOrdine, Variazione
from operazioni import ArticoloInesistente, OperazioneNonValida
from test_operazioni import SCHEMA_PRECEDENTE, Base, inizializza


def ordine(*righe, id_='gid://shopify/Order/1', numero='#1001'):
    """righe: (sku, quantità, importo pagato per l'intera riga)"""
    return OrdineOnline(id_, numero, '2026-12-23T22:15:00Z', tuple(
        RigaOrdine(str(n), sku, 'Maglia sul sito', quantita, importo)
        for n, (sku, quantita, importo) in enumerate(righe, 1)))


class BaseOnline(Base):
    def registra(self, *righe, **dati):
        esito = online.registra_ordine(self.cur, ordine(*righe, **dati))
        self.conn.commit()
        return esito

    def vendite(self):
        """(codice, quantità, deposito di origine, prezzo unitario) delle vendite valide."""
        return self.conn.execute(
            "SELECT codice, quantita, id_deposito_origine, prezzo_unitario FROM movimenti_magazzino "
            "WHERE tipo = ? AND storico_passivo = 0 ORDER BY id", (SCARICO,)).fetchall()

    def disponibile(self, codice):
        return online.disponibili(self.conn)[codice]

    def id_vendite(self):
        return [r[0] for r in self.conn.execute("SELECT id FROM movimenti_magazzino WHERE tipo = ? ORDER BY id", (SCARICO,))]


class TestDisponibili(BaseOnline):
    def test_solo_gli_articoli_scelti(self):
        self.articolo('0001', negozio=2, box=3)
        self.articolo('0002', negozio=9)
        self.assertEqual(online.disponibili(self.conn), {})
        online.metti_online(self.cur, '0001')
        self.assertEqual(online.disponibili(self.conn), {'0001': 5})

    def test_riserva(self):
        self.articolo('0001', negozio=2, box=3)
        online.metti_online(self.cur, '0001', riserva=1)
        self.assertEqual(self.disponibile('0001'), 4)
        online.metti_online(self.cur, '0001', riserva=9)       # si cambia richiamandola
        self.assertEqual(self.disponibile('0001'), 0)

    def test_giacenza_negativa(self):
        self.articolo('0001', negozio=-2)
        online.metti_online(self.cur, '0001')
        self.assertEqual(self.disponibile('0001'), 0)

    def test_archiviato_o_tolto_vale_zero(self):
        """Zero e non assente: altrimenti sul sito resterebbe in vendita l'ultima quantità inviata."""
        for codice in ('0001', '0002'):
            self.articolo(codice, negozio=4)
            online.metti_online(self.cur, codice)
        op.archivia(self.cur, '0001')
        online.togli_online(self.cur, '0002')
        self.assertEqual(online.disponibili(self.conn), {'0001': 0, '0002': 0})
        online.metti_online(self.cur, '0002')
        self.assertEqual(self.disponibile('0002'), 4)

    def test_rifiuti(self):
        self.articolo('0001')
        with self.assertRaises(ArticoloInesistente):
            online.metti_online(self.cur, '1')
        with self.assertRaises(ArticoloInesistente):
            online.togli_online(self.cur, '0001')               # esiste ma non è online
        with self.assertRaises(ValueError):
            online.metti_online(self.cur, '0001', riserva=-1)


class TestQuantitaDaInviare(BaseOnline):
    def test_solo_le_differenze(self):
        for codice, pezzi in (('0001', 5), ('0002', 3), ('0003', 1)):
            self.articolo(codice, negozio=pezzi)
            online.metti_online(self.cur, codice)
        variazioni, assenti = online.quantita_da_inviare(self.conn, {'0001': 7, '0002': 3, 'altro': 8})
        self.assertEqual(variazioni, [Variazione('0001', 7, 5)])
        self.assertEqual(assenti, ['0003'])                     # su Shopify quello SKU non c'è

    def test_zeri_iniziali(self):
        self.articolo('0001', negozio=5)
        online.metti_online(self.cur, '0001')
        self.assertEqual(online.quantita_da_inviare(self.conn, {'1': 5}), ([], ['0001']))

    def test_dopo_un_ordine_registrato_non_c_e_niente_da_inviare(self):
        """Shopify ha già scalato i suoi pezzi: le due quantità devono coincidere."""
        self.articolo('0001', negozio=5)
        online.metti_online(self.cur, '0001')
        self.registra(('0001', 2, 20.0))
        self.assertEqual(online.quantita_da_inviare(self.conn, {'0001': 3}), ([], []))


class TestOrdini(BaseOnline):
    def test_registrato_come_vendita(self):
        self.articolo('0001', prezzo=10.0, negozio=5)
        esito = self.registra(('0001', 2, 17.0))                # sul sito costava meno
        self.assertIsNone(esito.problema)
        self.assertEqual(self.vendite(), [('0001', 2, NEGOZIO, 8.5)])
        self.assertEqual(self.transazione(esito.id_transazione), (17.0, 'Online', None, None, None))
        self.assertEqual(self.verifica_totale(esito.id_transazione), 17.0)
        self.assertEqual(self.movimenti(SCARICO)[0][3], 'Ordine online #1001')

    def test_due_volte_una_sola_vendita(self):
        self.articolo('0001', negozio=5)
        primo = self.registra(('0001', 2, 20.0))
        secondo = self.registra(('0001', 2, 20.0))
        self.assertEqual((primo.nuovo, secondo.nuovo), (True, False))
        self.assertEqual(primo.id_transazione, secondo.id_transazione)
        self.assertEqual(self.giacenze('0001'), (3, 0))

    def test_annullato_non_rinasce(self):
        self.articolo('0001', negozio=5)
        self.registra(('0001', 2, 20.0))
        op.annulla_movimento(self.cur, self.id_vendite()[0])
        self.registra(('0001', 2, 20.0))
        online.riprova_sospesi(self.cur)
        self.assertEqual(self.vendite(), [])
        self.assertEqual(self.giacenze('0001'), (5, 0))

    def test_prima_dal_box(self):
        self.articolo('0001', negozio=5, box=2)
        self.registra(('0001', 3, 30.0))
        self.assertEqual(self.vendite(), [('0001', 2, BOX, 10.0), ('0001', 1, NEGOZIO, 10.0)])
        self.assertEqual(self.giacenze('0001'), (4, 0))

    def test_stesso_codice_su_due_righe(self):
        """La seconda riga non può riprendere dal Box i pezzi già presi dalla prima."""
        self.articolo('0001', negozio=2, box=1)
        self.registra(('0001', 1, 10.0), ('0001', 2, 18.0))
        self.assertEqual(self.vendite(), [('0001', 1, BOX, 10.0), ('0001', 2, NEGOZIO, 9.0)])

    def test_box_negativo_non_aggiunge_pezzi(self):
        self.articolo('0001', negozio=2, box=-3)
        self.registra(('0001', 2, 20.0))
        self.assertEqual(self.vendite(), [('0001', 2, NEGOZIO, 10.0)])

    def test_importo_non_divisibile(self):
        self.articolo('0001', negozio=5, box=1)
        esito = self.registra(('0001', 3, 100.0))
        self.assertEqual(self.verifica_totale(esito.id_transazione), 100.0)
        self.assertEqual(sum(v[1] for v in self.vendite()), 3)
        self.assertEqual({v[3] for v in self.vendite()}, {33.33, 33.34})

    def test_omaggio(self):
        self.articolo('0001', negozio=1)
        esito = self.registra(('0001', 1, 0.0))
        self.assertIsNone(esito.problema)
        self.assertEqual(self.vendite(), [('0001', 1, NEGOZIO, 0.0)])

    def test_annullo_di_una_riga(self):
        self.articolo('0001', negozio=5)
        self.articolo('0002', negozio=5)
        esito = self.registra(('0001', 1, 7.5), ('0002', 2, 30.0))
        op.annulla_movimento(self.cur, self.id_vendite()[0])
        self.assertEqual(self.verifica_totale(esito.id_transazione), 30.0)

    def test_vendibile_anche_se_archiviato_o_mai_messo_online(self):
        """Il cliente ha già pagato: conta che la merce ci sia."""
        self.articolo('0001', negozio=1)
        op.archivia(self.cur, '0001')
        self.assertIsNone(self.registra(('0001', 1, 10.0)).problema)
        self.assertFalse(self.leggi('0001').attivo)

    def test_dati_senza_senso(self):
        for riga in (('0001', 0, 10.0), ('0001', -1, 10.0), ('0001', 1, -0.01)):
            with self.subTest(riga=riga), self.assertRaises(ValueError):
                ordine(riga)
        with self.assertRaises(ValueError):
            ordine()


class TestSospesi(BaseOnline):
    def assertNienteScritto(self):
        self.assertEqual([m for m in self.movimenti() if m[0] != CARICO], [])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM transazioni").fetchone()[0], 0)

    def test_scorta_insufficiente(self):
        self.articolo('0001', negozio=1, box=1)
        self.articolo('0002', negozio=5)
        for codice in ('0001', '0002'):
            online.metti_online(self.cur, codice)
        esito = self.registra(('0002', 2, 20.0), ('0001', 3, 30.0))
        self.assertIsNone(esito.id_transazione)
        self.assertEqual(esito.problema, "Maglia, Blu M (0001): servono 3 pezzi, ne risultano 2.")
        self.assertNienteScritto()                              # nemmeno la riga che andava bene
        self.assertEqual(online.disponibili(self.conn), {'0001': 0, '0002': 3})

        op.registra_movimento(self.cur, CARICO, '0001', 1, destinazione=NEGOZIO)
        self.assertEqual([e.problema for e in online.riprova_sospesi(self.cur)], [None])
        self.assertEqual(self.giacenze('0001'), (0, 0))
        self.assertEqual(self.giacenze('0002'), (3, 0))
        self.assertEqual(online.ordini_sospesi(self.conn), [])
        self.assertEqual(self.movimenti(RETTIFICA_POSITIVA) + self.movimenti(RETTIFICA_NEGATIVA), [])

    def test_stesso_codice_su_due_righe(self):
        self.articolo('0001', negozio=3)
        esito = self.registra(('0001', 2, 20.0), ('0001', 2, 20.0))
        self.assertEqual(esito.problema, "Maglia, Blu M (0001): servono 4 pezzi, ne risultano 3.")
        self.assertNienteScritto()

    def test_codice_sconosciuto_mai_corretto(self):
        self.articolo('0001', negozio=5)
        self.articolo('0002', negozio=5)
        online.metti_online(self.cur, '0002')
        esito = self.registra(('1', 1, 10.0), ('0002', 1, 10.0))
        self.assertEqual(esito.problema, "Maglia sul sito: il codice 1 non esiste nel gestionale.")
        self.assertNienteScritto()
        self.assertEqual(self.disponibile('0002'), 4)

    def test_senza_codice(self):
        for n, sku in enumerate(('', None)):
            with self.subTest(sku=sku):
                self.assertEqual(self.registra((sku, 1, 10.0), id_=str(n)).problema,
                                 "Maglia sul sito: su Shopify manca il codice (SKU).")

    def test_elenco(self):
        self.registra(('1', 1, 10.0), ('', 2, 5.0))
        sospeso, = online.ordini_sospesi(self.conn)
        self.assertEqual(sospeso.ordine, ordine(('1', 1, 10.0), ('', 2, 5.0)))
        self.assertIn("il codice 1 non esiste", sospeso.problema)
        self.assertIn("manca il codice", sospeso.problema)

    def test_abbina_e_registra(self):
        self.articolo('0001', negozio=5)
        self.registra(('1', 1, 10.0))
        id_ordine = ordine(('1', 1, 10.0)).id
        with self.assertRaises(ArticoloInesistente):
            online.abbina_codice(self.cur, id_ordine, '1', '01')
        esito = online.abbina_codice(self.cur, id_ordine, '1', '0001')
        self.assertIsNone(esito.problema)
        self.assertEqual(self.vendite(), [('0001', 1, NEGOZIO, 10.0)])
        with self.assertRaises(OperazioneNonValida):            # ormai è una vendita
            online.abbina_codice(self.cur, id_ordine, '1', '0001')

    def test_riscaricare_un_sospeso_non_perde_l_abbinamento(self):
        self.articolo('0001')
        self.registra(('1', 1, 10.0))
        online.abbina_codice(self.cur, ordine(('1', 1, 10.0)).id, '1', '0001')
        esito = self.registra(('1', 1, 10.0))
        self.assertEqual(esito.problema, "Maglia, Blu M (0001): serve 1 pezzo, ne risultano 0.")

    def test_un_sospeso_non_ferma_gli_altri(self):
        self.articolo('0001', negozio=1)
        self.registra(('1', 1, 10.0))
        self.assertIsNone(self.registra(('0001', 1, 10.0), id_='gid://shopify/Order/2', numero='#1002').problema)


class TestMigrazioneOnline(unittest.TestCase):
    def test_da_schema_precedente_due_volte(self):
        conn = sqlite3.connect(':memory:')
        self.addCleanup(conn.close)
        conn.executescript(SCHEMA_PRECEDENTE)
        inizializza(conn)
        online.metti_online(conn.cursor(), '0001', riserva=1)
        inizializza(conn)
        self.assertEqual(online.disponibili(conn), {'0001': 7})


if __name__ == '__main__':
    unittest.main()
