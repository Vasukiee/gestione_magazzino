"""Colori, caratteri, scala e forme dell'interfaccia.

Le misure del progetto sono pensate per uno schermo a densità normale: px() e
font() le portano alla scala in uso. Prima di tutto va chiamata inizializza().
"""
import ctypes
import functools
import os
import tkinter as tk
from collections import namedtuple
from math import cos, pi, sin
from tkinter import font as tkfont
from tkinter import ttk

try:
    from PIL import Image, ImageDraw, ImageTk
except Exception:                       # manca o è rotto: si disegna con il solo Canvas
    Image = ImageDraw = ImageTk = None

FONDO, BIANCO = '#E9ECEA', '#FFFFFF'
INCHIOSTRO, GRIGIO = '#1C2321', '#535C58'
FILETTO, FILETTO_LISTA = '#D5DAD7', '#E7EAE8'
BORDO, BORDO_TENUE, BORDO_CAMPO = '#8A938F', '#B4BCB8', '#6D7672'
SPENTO, SPENTO_TESTO = '#DDE2DF', '#5C6561'
SPENTO_CAMPO, SPENTO_SCELTO = '#D3DAD6', '#AEB7B2'
SELEZIONE = '#D3DBD7'
ALLARME, ALLARME_VELO = '#A8261C', '#FBECEA'
SCONTO = '#CFE2D9'                      # pulsante di uno sconto già messo
RIUSCITO = '#A9CDBC'                    # riga di esito di una vendita conclusa

# velo: riga di esito; evidenza: righe appena aggiunte nelle liste
Colori = namedtuple('Colori', 'pieno testo velo evidenza tasto')
LAVORI = {
    'Vendita': Colori('#1F5646', BIANCO, '#E1ECE7', '#EFF5F2', 'F1'),
    'Carico': Colori('#DBAA3C', INCHIOSTRO, '#FAF0D9', '#FDF8EC', 'F2'),
    'Reso': Colori('#6F4460', BIANCO, '#F0E7ED', '#F8F3F6', 'F3'),
    'Sposta': Colori('#2C5F8E', BIANCO, '#E2ECF5', '#F1F6FA', 'F4'),
}
NEUTRO = Colori('#C9D0CC', INCHIOSTRO, '#F3F5F4', '#F3F5F4', '')

CARATTERI = ('Noto Sans', 'Open Sans', 'Liberation Sans', 'DejaVu Sans')
MINIMO = (1180, 660)                    # finestra più piccola in cui tutto deve stare
COMODA = (1366, 768)                    # misura dei bozzetti: in una finestra più grande tutto cresce
MASSIMA = 3.0

scala = 1.0
_base, _forzata = 1.0, False            # scala minima, data dalla densità; True se decisa a mano
famiglia = 'TkDefaultFont'
_root = None
_immagini = {}
_tenuti = []                            # etichette mai mostrate, una per carattere misurato


# ------------------------------------------------------------ avvio
def inizializza(root):
    """Sceglie scala e carattere e prepara gli stili ttk. Una volta per finestra principale."""
    global scala, famiglia, _root, _base, Image
    _root = root
    # Caratteri e immagini appartengono alla finestra per cui sono stati creati.
    _immagini.clear()
    _tenuti.clear()
    _carattere.cache_clear()
    larghezza.cache_clear()
    densita_testi = _densita_testi(root)
    scala = _base = _scala(root, densita_testi)
    if densita_testi:
        # Tk converte i pixel in punti con la densità del monitor, ma i punti si disegnano con quella
        # del desktop: se sono diverse, tutte le scritte escono più grandi o più piccole del voluto.
        root.tk.call('tk', 'scaling', densita_testi / 72)
    presenti = set(tkfont.families(root))
    famiglia = next((n for n in CARATTERI if n in presenti),
                    tkfont.nametofont('TkDefaultFont').actual('family'))
    if Image:
        try:
            _foto('prova', (8, 8), lambda d, s: d.rounded_rectangle((0, 0, 8*s, 8*s), 2*s, fill=BIANCO))
        except Exception:               # Pillow troppo vecchio o ImageTk inutilizzabile
            Image = None
    _stili_ttk(root)


def adatta(larga, alta):
    """Porta la scala alla misura della finestra. True se è cambiata: allora le pagine vanno rifatte."""
    global scala
    # A scatti: per pochi pixel di differenza non vale la pena.
    cresce = int(min(larga / COMODA[0], alta / COMODA[1]) * 20 + 0.001) / 20
    nuova = _base if _forzata else max(_base, min(cresce, MASSIMA))
    if nuova == scala:
        return False
    scala = nuova
    _immagini.clear()
    _tenuti.clear()
    _carattere.cache_clear()
    larghezza.cache_clear()
    _stili_ttk(_root)
    return True


def _densita_testi(root):
    """La densità scelta nel desktop (Xft.dpi), con cui vengono disegnati i caratteri. None se non c'è."""
    try:
        x11 = ctypes.CDLL('libX11.so.6')
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XGetDefault.restype = ctypes.c_char_p
        x11.XGetDefault.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        schermo = x11.XOpenDisplay(root.winfo_screen().encode())
        if not schermo:
            return None
        try:
            densita = float(x11.XGetDefault(schermo, b'Xft', b'dpi') or 0)
        finally:
            x11.XCloseDisplay(schermo)
        return densita if 48 <= densita <= 480 else None
    except (OSError, AttributeError, ValueError):
        return None


def _scala(root, densita_testi):
    global _forzata
    _forzata = False
    try:
        forzata = float(os.environ.get('GESTIONALE_SCALA', '').replace(',', '.'))
        if 0.5 <= forzata <= 4:
            _forzata = True
            return forzata
    except ValueError:
        pass
    densita = max(root.winfo_fpixels('1i'), densita_testi or 0)
    entra = min(root.winfo_screenwidth() / MINIMO[0], root.winfo_screenheight() / MINIMO[1])
    return max(1.0, min(round(densita / 96, 2), MASSIMA, entra))


def _stili_ttk(root):
    stili = ttk.Style(root)
    stili.theme_use('clam')
    stili.configure('Tabella.Treeview', background=BIANCO, fieldbackground=BIANCO, foreground=INCHIOSTRO,
                    borderwidth=0, relief='flat')
    stili.map('Tabella.Treeview', background=[('selected', SELEZIONE)], foreground=[('selected', INCHIOSTRO)])
    stili.layout('Tabella.Treeview', [('Treeview.treearea', {'sticky': 'nswe'})])
    stili.layout('Tabella.Treeview.Item', [('Treeitem.padding', {'sticky': 'nswe', 'children': [
        ('Treeitem.image', {'side': 'left', 'sticky': ''})]})])
    # Tk aggiunge da sé 4 pixel per lato: così i testi partono sotto il loro titolo.
    stili.configure('Tabella.Treeview.Cell', padding=(max(0, px(4) - 4), 0))
    stili.configure('Tabella.Treeview.Heading', background=BIANCO, foreground=GRIGIO, font=font(14),
                    relief='flat', borderwidth=0, padding=(px(4), px(9)))
    stili.map('Tabella.Treeview.Heading', background=[('active', BIANCO)], relief=[('active', 'flat')])


# ------------------------------------------------------------ misure e testi
def px(n):
    return int(round(n * scala))


def font(n, grassetto=False, barrato=False):
    # Misura negativa: pixel, non punti. Così conta solo la nostra scala.
    return (famiglia, -px(n), 'bold' if grassetto else 'normal') + (('overstrike',) if barrato else ())


@functools.lru_cache(maxsize=None)
def _carattere(n, grassetto):
    # Non font=font(...): passando dai punti interi Tk darebbe una misura diversa da quella disegnata.
    carattere = tkfont.Font(root=_root, family=famiglia, size=-px(n), weight='bold' if grassetto else 'normal')
    # Se nessun componente lo usa, Tk lo riapre a ogni misura: con migliaia di articoli sono molti secondi.
    _tenuti.append(tk.Label(_root, font=carattere))
    return carattere


@functools.lru_cache(maxsize=4096)
def larghezza(testo, n, grassetto=False):
    """Pixel occupati sullo schermo da un testo scritto con font(n, grassetto)."""
    return _carattere(n, grassetto).measure(testo)


def accorcia(testo, n, massima, grassetto=False):
    """Il testo, tagliato con i puntini se supera `massima` pixel sullo schermo."""
    if larghezza(testo, n, grassetto) <= massima:
        return testo
    minimo, massimo = 0, len(testo)
    while minimo < massimo:
        mezzo = (minimo + massimo + 1) // 2
        if larghezza(testo[:mezzo].rstrip() + '…', n, grassetto) <= massima:
            minimo = mezzo
        else:
            massimo = mezzo - 1
    return testo[:minimo].rstrip() + '…'


# ------------------------------------------------------------ colori
def _rgb(colore):
    return [int(colore[i:i + 2], 16) for i in (1, 3, 5)]


def mescola(colore, altro, quota):
    """`colore` spostato verso `altro`: quota 0 lo lascia com'è, 1 dà l'altro."""
    return '#' + ''.join('%02X' % round(a + (b - a) * quota) for a, b in zip(_rgb(colore), _rgb(altro)))


def scuro(colore):
    r, g, b = _rgb(colore)
    return r * 0.3 + g * 0.59 + b * 0.11 < 128


# ------------------------------------------------------------ forme
def _foto(chiave, misura, disegna):
    """Immagine disegnata quattro volte più grande e rimpicciolita, per avere bordi lisci."""
    if chiave not in _immagini:
        s = 4
        grande = Image.new('RGBA', (misura[0] * s, misura[1] * s), (0, 0, 0, 0))
        disegna(ImageDraw.Draw(grande), s)
        _immagini[chiave] = ImageTk.PhotoImage(grande.resize(misura, Image.LANCZOS), master=_root)
    return _immagini[chiave]


def tondo(tela, x, y, w, h, riempi, bordo=None, raggio=5, spessore=1, sotto=True, tag=()):
    """Disegna su un Canvas un rettangolo con gli angoli smussati.

    x, y, w, h sono pixel dello schermo; raggio e spessore misure di progetto.
    Con sotto=False gli angoli in basso restano vivi, come nelle linguette.
    """
    x, y, w, h = int(x), int(y), int(w), int(h)
    r, sp = px(raggio), max(1, px(spessore)) if bordo else 0
    if w <= 2 * sp or h <= 2 * sp:
        return
    r = min(r, w // 2, h // 2)
    if Image:
        def disegna(d, s):
            d.rounded_rectangle((0, 0, w*s - 1, h*s - 1 if sotto else (h + r)*s), r*s, fill=bordo or riempi)
            if bordo:
                d.rounded_rectangle((sp*s, sp*s, (w - sp)*s - 1, (h - sp)*s - 1 if sotto else (h + r)*s),
                                    max(0, r - sp)*s, fill=riempi)
        foto = _foto((w, h, riempi, bordo, r, sp, sotto), (w, h), disegna)
        tela.create_image(x, y, image=foto, anchor='nw', tags=tag)
        return
    tela.create_polygon(_contorno(x, y, w, h, r, sotto), fill=bordo or riempi, tags=tag)
    if bordo:
        tela.create_polygon(_contorno(x + sp, y + sp, w - 2*sp, h - (2*sp if sotto else sp), max(0, r - sp), sotto),
                            fill=riempi, tags=tag)


def _contorno(x, y, w, h, r, sotto):
    punti = []
    for cx, cy, inizio in ((x + w - r, y + r, -0.5), (x + w - r, y + h - r, 0), (x + r, y + h - r, 0.5), (x + r, y + r, 1)):
        if not sotto and inizio in (0, 0.5):
            punti += [x + w if inizio == 0 else x, y + h]
            continue
        for passo in range(7):
            angolo = (inizio + passo / 12) * pi
            punti += [cx + r * cos(angolo), cy + r * sin(angolo)]
    return punti


_SEGNI = {'spunta': ((.25, .52), (.42, .69), (.75, .33)), 'freccia': ((.22, .38), (.5, .66), (.78, .38))}


def segno(tela, nome, x, y, lato, colore, tag=()):
    """Disegna 'spunta' o 'freccia' (verso il basso) in un quadrato di `lato` pixel."""
    punti, spesso = _SEGNI[nome], lato * 0.1
    if Image:
        foto = _foto((nome, lato, colore), (lato, lato), lambda d, s: d.line(
            [(a * lato * s, b * lato * s) for a, b in punti], fill=colore, width=int(spesso * s), joint='curve'))
        tela.create_image(x, y, image=foto, anchor='nw', tags=tag)
    else:
        tela.create_line([(x + a * lato, y + b * lato) for a, b in punti], fill=colore, width=spesso, tags=tag)


def tacca():
    """Immagine della tacca rossa che segna le righe di una tabella."""
    if 'tacca' not in _immagini:
        foto = tk.PhotoImage(master=_root, width=px(18), height=px(18))
        foto.put(ALLARME, to=(px(8), px(2), px(13), px(16)))
        _immagini['tacca'] = foto
    return _immagini['tacca']
