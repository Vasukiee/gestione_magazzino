"""Test del ciclo di sincronizzazione con uno Shopify simulato.

Si eseguono con:  python -m unittest test_sincronizzazione -v
"""
import random
import unittest

import negozio_online as online
import operazioni as op
import ordini_online as ordini
from inventario import BOX, CARICO, NEGOZIO, SCARICO, TRASFERIMENTO
from negozio_online import Variazione
from shopify_simulato import Esaurito, ShopifySimulato
from sincronizzazione import (ACCESSO, ERRORE, RETE, AccessoRifiutato,
                              NegozioIrraggiungibile, a_rischio, sincronizza,
                              sincronizza_e_annota, stato_sito)
from test_operazioni import Base


class BaseCiclo(Base):
    def leggi_db(self, funzione, *argomenti):
        return funzione(self.conn, *argomenti)

    def scrivi(self, azione):
        """Come Applicazione.scrivi: una transazione, annullata se qualcosa va storto."""
        try:
            risultato = azione(self.cur)
            self.conn.commit()
            return risultato
        except BaseException:
            self.conn.rollback()
            raise

    def prepara(self, **pezzi):
        """a0001=5 crea l'articolo 0001 con 5 pezzi in Negozio, lo mette online e allinea il sito."""
        codici = [nome[1:] for nome in pezzi]
        for codice, quantita in zip(codici, pezzi.values()):
            self.articolo(codice, negozio=quantita)
            self.scrivi(lambda c: online.metti_online(c, codice))
        self.sito = ShopifySimulato(*[(codice, 0) for codice in codici])
        self.sincronizza()

    def sincronizza(self):
        return sincronizza(self.leggi_db, self.scrivi, self.sito)

    def sospesi(self):
        return [s.problema for s in online.ordini_sospesi(self.conn)]

    def carica(self, codice, quantita, deposito=NEGOZIO):
        self.scrivi(lambda c: op.registra_movimento(c, CARICO, codice, quantita, destinazione=deposito))

    def vendi_in_cassa(self, codice, quantita=1):
        self.carrello.svuota()
        self.carrello.aggiungi(self.leggi(codice), quantita)
        self.paga()


class TestCiclo(BaseCiclo):
    def test_primo_allineamento(self):
        self.articolo('0001', negozio=2, box=3)
        self.scrivi(lambda c: online.metti_online(c, '0001'))
        self.sito = ShopifySimulato(('0001', 0), ('altro', 7))
        esito = self.sincronizza()
        self.assertTrue(esito.allineato)
        self.assertEqual(esito.inviate, (Variazione('0001', 0, 5),))
        self.assertEqual((self.sito.pezzi('0001'), self.sito.pezzi('altro')), (5, 7))
        self.assertEqual(self.sincronizza().inviate, ())

    def test_ordini_precedenti_al_primo_collegamento(self):
        """Quella merce è già uscita dal conteggio del magazzino: non va scalata un'altra volta."""
        self.articolo('0001', negozio=5)
        self.scrivi(lambda c: online.metti_online(c, '0001'))
        self.sito = ShopifySimulato(('0001', 9))
        self.sito.ordina(('0001', 2, 20.0))
        self.assertEqual(self.sincronizza().nuovi_ordini, 0)
        self.assertEqual((self.giacenze('0001'), self.sito.pezzi('0001')), ((5, 0), 5))

    def test_ordine_precedente_modificato_dopo(self):
        """Spedirlo lo fa ricomparire tra quelli modificati, ma resta un ordine vecchio."""
        self.articolo('0001', negozio=5)
        self.scrivi(lambda c: online.metti_online(c, '0001'))
        self.sito = ShopifySimulato(('0001', 9))
        vecchio = self.sito.ordina(('0001', 2, 20.0))
        self.sincronizza()
        self.sito.paga(vecchio)
        self.assertEqual(self.sincronizza().nuovi_ordini, 0)
        self.assertEqual((self.giacenze('0001'), self.sospesi()), ((5, 0), []))

    def test_vendita_in_negozio(self):
        self.prepara(a0001=5)
        self.vendi_in_cassa('0001', 2)
        self.sincronizza()
        self.assertEqual(self.sito.pezzi('0001'), 3)

    def test_ordine_online(self):
        self.prepara(a0001=5)
        self.sito.ordina(('0001', 2, 18.0))
        esito = self.sincronizza()
        self.assertEqual((esito.nuovi_ordini, esito.inviate), (1, ()))
        self.assertEqual(self.giacenze('0001'), (3, 0))
        self.assertEqual(self.sincronizza().nuovi_ordini, 0)
        self.assertEqual(len(self.movimenti(SCARICO)), 1)

    def test_ordine_dopo_la_lettura_degli_ordini(self):
        """Il caso peggiore: senza il controllo il sito tornerebbe a vendere i pezzi appena ordinati."""
        self.prepara(a0001=5)
        self.vendi_in_cassa('0001')
        self.una_volta('invia', lambda: self.sito.ordina(('0001', 2, 20.0)))
        self.assertTrue(self.sincronizza().allineato)
        self.assertEqual((self.giacenze('0001'), self.sito.pezzi('0001')), ((2, 0), 2))

    def test_ordine_tra_le_due_letture(self):
        self.prepara(a0001=5)
        self.una_volta('ordini', lambda: self.sito.ordina(('0001', 2, 20.0)))
        self.assertTrue(self.sincronizza().allineato)
        self.assertEqual((self.giacenze('0001'), self.sito.pezzi('0001')), ((3, 0), 3))

    def una_volta(self, operazione, azione):
        def aggancio(corrente):
            if corrente == operazione:
                self.sito.prima_di = lambda _: None
                azione()
        self.sito.prima_di = aggancio

    def test_ordini_continui(self):
        """Rinuncia dopo qualche tentativo, senza sovrascrivere: ci pensa il ciclo dopo."""
        self.prepara(a0001=50)
        self.vendi_in_cassa('0001')
        self.sito.prima_di = lambda operazione: operazione == 'invia' and self.sito.ordina(('0001', 1, 10.0))
        self.assertFalse(self.sincronizza().allineato)
        self.sito.prima_di = lambda _: None
        self.assertTrue(self.sincronizza().allineato)
        self.assertEqual(self.giacenze('0001')[0], self.sito.pezzi('0001'))

    def test_in_attesa_di_pagamento(self):
        """Il pezzo è già impegnato, ma la vendita si registra solo quando arrivano i soldi."""
        self.prepara(a0001=5)
        id_ordine = self.sito.ordina(('0001', 2, 20.0), pagato=False)
        self.sincronizza()
        self.assertEqual(self.sospesi(), ["In attesa del pagamento."])
        self.assertEqual((self.giacenze('0001'), self.sito.pezzi('0001')), ((5, 0), 3))
        self.sito.paga(id_ordine)
        self.sincronizza()
        self.assertEqual(self.sospesi(), [])
        self.assertEqual((self.giacenze('0001'), self.sito.pezzi('0001')), ((3, 0), 3))

    def test_ultimo_pezzo_venduto_due_volte(self):
        self.prepara(a0001=1)
        self.sito.ordina(('0001', 1, 10.0))
        self.vendi_in_cassa('0001')
        self.sincronizza()
        self.assertEqual(self.sospesi(), ["Maglia, Blu M (0001): serve 1 pezzo, ne risultano 0."])
        self.assertEqual((self.giacenze('0001'), self.sito.pezzi('0001')), ((0, 0), 0))
        self.carica('0001', 3)
        self.sincronizza()
        self.assertEqual(self.sospesi(), [])
        self.assertEqual((self.giacenze('0001'), self.sito.pezzi('0001')), ((2, 0), 2))

    def test_codici_da_sistemare_sul_sito(self):
        for codice in ('0001', '0002', '0003'):
            self.articolo(codice, negozio=4)
            self.scrivi(lambda c: online.metti_online(c, codice))
        self.sito = ShopifySimulato(('0001', 0), ('0002', 1), ('0002', 1), (None, 6), (None, 6))
        esito = self.sincronizza()
        self.assertEqual((esito.assenti, esito.doppi), (('0003',), ('0002',)))
        self.assertEqual([v.codice for v in esito.inviate], ['0001'])       # gli altri si allineano comunque


class TestGuasti(BaseCiclo):
    def cade(self, momento, operazione):
        def aggancio(corrente):
            if corrente == operazione:
                raise NegozioIrraggiungibile("rete assente")
        setattr(self.sito, momento, aggancio)

    def test_in_ogni_punto(self):
        for momento in ('prima_di', 'dopo_di'):
            for operazione in ('varianti', 'ordini', 'invia'):
                with self.subTest(momento=momento, operazione=operazione):
                    codice = f"{momento}{operazione}"
                    self.prepara(**{'a' + codice: 5})
                    self.sito.ordina((codice, 1, 10.0))
                    self.vendi_in_cassa(codice)
                    self.cade(momento, operazione)
                    with self.assertRaises(NegozioIrraggiungibile):
                        self.sincronizza()
                    setattr(self.sito, momento, lambda _: None)
                    self.assertTrue(self.sincronizza().allineato)
                    self.assertEqual((self.giacenze(codice), self.sito.pezzi(codice)), ((3, 0), 3))
                    self.scrivi(lambda c: c.execute("DELETE FROM articoli_online"))
                    self.scrivi(lambda c: c.execute("DELETE FROM stato_online"))
                    self.scrivi(lambda c: c.execute("DELETE FROM righe_ordini_online"))
                    self.scrivi(lambda c: c.execute("DELETE FROM ordini_online"))

    def test_caduta_al_primo_collegamento(self):
        """Un ordine arrivato dopo il primo tentativo non va scambiato per uno vecchio."""
        self.articolo('0001', negozio=5)
        self.scrivi(lambda c: online.metti_online(c, '0001'))
        self.sito = ShopifySimulato(('0001', 5))
        self.cade('prima_di', 'varianti')
        with self.assertRaises(NegozioIrraggiungibile):
            self.sincronizza()
        self.sito.ordina(('0001', 1, 10.0))
        self.sito.prima_di = lambda _: None
        self.sincronizza()
        self.assertEqual((self.giacenze('0001'), self.sito.pezzi('0001')), ((4, 0), 4))


class TestStatoSito(BaseCiclo):
    def annota(self):
        return sincronizza_e_annota(self.leggi_db, self.scrivi, self.sito)

    def test_guasto_e_ripresa(self):
        self.prepara(a0001=5, a0002=3)
        self.annota()
        self.assertIsNotNone(stato_sito(self.conn).ultimo_ciclo)
        self.assertEqual(a_rischio(self.conn), [])
        self.vendi_in_cassa('0001', 2)

        def cade(errore):
            def aggancio(_):
                raise errore("no")
            return aggancio
        self.sito.prima_di = cade(NegozioIrraggiungibile)
        with self.assertRaises(NegozioIrraggiungibile):
            self.annota()
        stato = stato_sito(self.conn)
        self.assertEqual(stato.guasto, RETE)
        self.assertEqual(a_rischio(self.conn), [("Maglia, Blu M", 5, 3)])
        self.scrivi(lambda c: c.execute("UPDATE stato_online SET valore = '2026-01-01 08:00:00' WHERE chiave = 'guasto_dal'"))
        self.sito.prima_di = cade(AccessoRifiutato)
        with self.assertRaises(NegozioIrraggiungibile):
            self.annota()
        stato = stato_sito(self.conn)
        self.assertEqual((stato.guasto, stato.guasto_dal), (ACCESSO, '2026-01-01 08:00:00'))

        self.sito.prima_di = lambda _: None
        self.annota()
        stato = stato_sito(self.conn)
        self.assertEqual((stato.guasto, stato.guasto_dal), (None, None))
        self.assertEqual(a_rischio(self.conn), [])
        self.assertEqual(online.conto(self.conn, '0001').sul_sito, 3)

    def test_errore_del_programma(self):
        """Non è la rete: aspettare non serve, e va detto in un altro modo."""
        self.prepara(a0001=5)

        def rotto(_):
            raise ValueError("campo inatteso")
        self.sito.prima_di = rotto
        with self.assertRaises(ValueError):
            self.annota()
        self.assertEqual(stato_sito(self.conn).guasto, ERRORE)

    def test_codici_da_correggere(self):
        for codice in ('0001', '0002', '0003'):
            self.articolo(codice, negozio=4)
            self.scrivi(lambda c: online.metti_online(c, codice))
        self.sito = ShopifySimulato(('0002', 1), ('0002', 1), ('0003', 4))
        self.annota()
        stato = stato_sito(self.conn)
        self.assertEqual((stato.assenti, stato.doppi), (['0001'], ['0002']))
        self.assertIsNone(online.conto(self.conn, '0001').sul_sito)
        self.scrivi(lambda c: online.togli_online(c, '0001'))       # tolto apposta: non è più un errore
        self.annota()
        self.assertEqual(stato_sito(self.conn).assenti, [])

    def test_spedito_da_shopify(self):
        self.prepara(a0001=5)
        id_ordine = self.sito.ordina(('0001', 1, 10.0))
        self.annota()
        self.assertEqual(ordini.conteggi(self.conn).da_preparare, 1)
        self.sito.spedisci(id_ordine)
        self.annota()
        self.assertEqual(ordini.conteggi(self.conn).da_preparare, 0)
        self.assertEqual((self.giacenze('0001'), self.sito.pezzi('0001')), ((4, 0), 4))


class TestSequenzeCasuali(BaseCiclo):
    """Clienti, cassa, arrivi e guasti in ordine casuale, anche nel mezzo di un ciclo."""
    CODICI = ('0001', '0002', '0003')

    def gioca(self, seme, con_cassa):
        caso = random.Random(seme)
        self.setUp()
        self.prepara(a0001=3, a0002=1, a0003=6)
        da_pagare, da_spedire, ordinati, caricati, venduti = [], [], [], [10], [0]

        def ordina():
            righe = [(codice, caso.randint(1, 2), caso.choice((0.0, 9.99, 20.0)))
                     for codice in caso.sample(self.CODICI, caso.randint(1, 2))]
            pagato = caso.random() < 0.7
            try:
                id_ordine = self.sito.ordina(*righe, pagato=pagato)
            except Esaurito:
                return
            ordinati.append(sum(riga[1] for riga in righe))
            (da_spedire if pagato else da_pagare).append(id_ordine)

        def paga_un_ordine():
            if da_pagare:
                self.sito.paga(da_pagare.pop(caso.randrange(len(da_pagare))))

        def arrivo():
            pezzi = caso.randint(1, 3)
            self.carica(caso.choice(self.CODICI), pezzi, caso.choice((NEGOZIO, BOX)))
            caricati.append(pezzi)

        def sposta():
            codice = caso.choice(self.CODICI)
            negozio, _ = self.giacenze(codice)
            if negozio > 0:
                self.scrivi(lambda c: op.registra_movimento(c, TRASFERIMENTO, codice, 1, NEGOZIO, BOX))

        def prepara_un_pezzo():
            self.scrivi(lambda c: ordini.prendi(c, caso.choice(self.CODICI)))

        def spedisci():
            if da_spedire:
                self.sito.spedisci(da_spedire.pop(caso.randrange(len(da_spedire))))

        def cambia_ordine():
            """Da Shopify si annulla un ordine non ancora spedito, o se ne toglie un pezzo."""
            aperti = da_pagare + da_spedire
            if not aperti:
                return
            id_ordine, rimetti = caso.choice(aperti), caso.random() < 0.7
            if caso.random() < 0.5 or not self.sito.togli_un_pezzo(id_ordine, rimetti):
                self.sito.annulla(id_ordine, rimetti)
                for elenco in (da_pagare, da_spedire):
                    if id_ordine in elenco:
                        elenco.remove(id_ordine)

        def cassa():
            codice = caso.choice(self.CODICI)
            if self.giacenze(codice)[0] > 0:
                self.vendi_in_cassa(codice)
                venduti.append(1)

        eventi = [ordina, ordina, paga_un_ordine, arrivo, sposta, prepara_un_pezzo, spedisci, cambia_ordine] + [cassa, cassa] * con_cassa

        def in_mezzo(_):
            if caso.random() < 0.25:
                caso.choice(eventi)()
            if caso.random() < 0.08:
                raise NegozioIrraggiungibile("rete assente")

        for _ in range(40):
            if caso.random() < 0.6:
                caso.choice(eventi)()
                continue
            self.sito.prima_di = self.sito.dopo_di = in_mezzo
            try:
                self.sincronizza()
            except NegozioIrraggiungibile:
                pass
            self.sito.prima_di = self.sito.dopo_di = lambda _: None
            if not con_cassa:
                # Se vende solo il sito, i pezzi devono bastare sempre.
                self.assertEqual([p for p in self.sospesi() if "ne risulta" in p], [])

        for id_ordine in da_pagare:
            self.sito.paga(id_ordine)
        self.assertTrue(self.sincronizza().allineato)
        attese = online.disponibili(self.conn)
        self.assertEqual({codice: self.sito.pezzi(codice) for codice in self.CODICI}, attese)
        validi = {o.id: sum(r.quantita for r in o.righe) for o, _ in self.sito._ordini.values() if not o.annullato}
        ricevuti = dict(self.conn.execute(
            "SELECT o.id, SUM(r.quantita) FROM ordini_online o JOIN righe_ordini_online r ON r.id_ordine = o.id "
            "WHERE o.annullato_il IS NULL GROUP BY o.id"))
        self.assertEqual(ricevuti, validi)                      # nessuno perso, nessuno doppio, nessuno vecchio
        in_sospeso = sum(r.quantita for s in online.ordini_sospesi(self.conn) for r in s.ordine.righe)
        rimasti = sum(sum(self.giacenze(codice)) for codice in self.CODICI)
        self.assertEqual(rimasti, sum(caricati) - sum(venduti) - (sum(validi.values()) - in_sospeso))
        if not con_cassa:
            self.assertEqual(in_sospeso, 0)
        return len(ordinati)

    def test_solo_sito(self):
        ordini = 0
        for seme in range(150):
            with self.subTest(seme=seme):
                ordini += self.gioca(seme, con_cassa=False)
        self.assertGreater(ordini, 500)         # la prova non deve svuotarsi senza che ce ne accorgiamo

    def test_sito_e_cassa(self):
        for seme in range(150):
            with self.subTest(seme=seme):
                self.gioca(seme, con_cassa=True)


if __name__ == '__main__':
    unittest.main()
