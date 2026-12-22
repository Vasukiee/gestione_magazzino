"""Esporta tutti i dati del gestionale in un file Excel (.xlsx).

Il formato e' scritto con la sola libreria standard: l'aggiornamento automatico
non installa nuove dipendenze sul computer del negozio. Il database viene solo
letto.
"""
import os
import re
import zipfile
from datetime import datetime
from xml.sax.saxutils import escape

from db import BASE_DIR

# (nome del foglio, query)
FOGLI = (
    ('Magazzino', """
        SELECT a.codice, a.descrizione, a.colore, a.taglia, a.prezzo_acquisto,
               a.prezzo_vendita, a.soglia_minima, a.attivo,
               g.giac_negozio AS giacenza_negozio, g.giac_box AS giacenza_box
        FROM articoli a LEFT JOIN v_giacenze g ON g.codice = a.codice
        ORDER BY a.codice"""),
    ('Movimenti', """
        SELECT m.*,
               CASE m.tipo WHEN 1 THEN 'Carico' WHEN 2 THEN 'Vendita'
                    WHEN 3 THEN 'Reso cliente' WHEN 4 THEN 'Reso fornitore'
                    WHEN 5 THEN 'Trasferimento' WHEN 6 THEN 'Rettifica +'
                    WHEN 7 THEN 'Rettifica -' WHEN 8 THEN 'Modifica anagrafica'
               END AS operazione,
               o.nome_deposito AS da_deposito, d.nome_deposito AS a_deposito
        FROM movimenti_magazzino m
        LEFT JOIN depositi o ON o.id = m.id_deposito_origine
        LEFT JOIN depositi d ON d.id = m.id_deposito_destinazione
        ORDER BY m.id"""),
    ('Vendite', "SELECT * FROM transazioni ORDER BY id"),
    ('Fornitori', "SELECT * FROM fornitori ORDER BY id"),
    ('Articoli', "SELECT * FROM articoli ORDER BY codice"),
    ('Depositi', "SELECT * FROM depositi ORDER BY id"),
)

_NON_AMMESSI = re.compile('[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]')
_TESTA = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
_PKG = 'http://schemas.openxmlformats.org/package/2006'
_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml'


def _cella(valore):
    if valore is None:
        return '<c/>'
    if isinstance(valore, (int, float)):
        return f'<c><v>{valore}</v></c>'
    # Sempre testo, mai formula: un "=..." in una descrizione resta tale.
    testo = escape(_NON_AMMESSI.sub('', str(valore)))
    return f'<c t="inlineStr"><is><t xml:space="preserve">{testo}</t></is></c>'


def _foglio(intestazioni, righe):
    xml = [f'{_TESTA}<worksheet xmlns="{_NS}">',
           '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" '
           'state="frozen"/></sheetView></sheetViews>',
           f'<cols><col min="1" max="{len(intestazioni)}" width="20" customWidth="1"/></cols>',
           '<sheetData>']
    for riga in (intestazioni, *righe):
        xml.append('<row>' + ''.join(_cella(v) for v in riga) + '</row>')
    xml.append('</sheetData></worksheet>')
    return ''.join(xml)


def esporta(conn, cartella=BASE_DIR):
    """Scrive il file Excel in cartella e ne ritorna il percorso."""
    nome = f"gestionale_dati_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    percorso = os.path.join(cartella, nome)
    provvisorio = percorso + '.tmp'
    numeri = range(1, len(FOGLI) + 1)

    with zipfile.ZipFile(provvisorio, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', (
            f'{_TESTA}<Types xmlns="{_PKG}/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{_MIME}.sheet.main+xml"/>'
            + ''.join(f'<Override PartName="/xl/worksheets/sheet{n}.xml" '
                      f'ContentType="{_MIME}.worksheet+xml"/>' for n in numeri)
            + '</Types>'))
        z.writestr('_rels/.rels', (
            f'{_TESTA}<Relationships xmlns="{_PKG}/relationships">'
            f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>'))
        z.writestr('xl/workbook.xml', (
            f'{_TESTA}<workbook xmlns="{_NS}" xmlns:r="{_REL}"><sheets>'
            + ''.join(f'<sheet name="{titolo}" sheetId="{n}" r:id="rId{n}"/>'
                      for n, (titolo, _) in zip(numeri, FOGLI))
            + '</sheets></workbook>'))
        z.writestr('xl/_rels/workbook.xml.rels', (
            f'{_TESTA}<Relationships xmlns="{_PKG}/relationships">'
            + ''.join(f'<Relationship Id="rId{n}" Type="{_REL}/worksheet" '
                      f'Target="worksheets/sheet{n}.xml"/>' for n in numeri)
            + '</Relationships>'))
        for n, (_, query) in zip(numeri, FOGLI):
            cursore = conn.execute(query)
            intestazioni = [colonna[0] for colonna in cursore.description]
            z.writestr(f'xl/worksheets/sheet{n}.xml', _foglio(intestazioni, cursore.fetchall()))

    os.replace(provvisorio, percorso)
    return percorso
