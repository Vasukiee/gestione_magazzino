"""Disegni dello scherzo, fatti con Pillow: tratti morbidi, sfumature, spray.

Nessuna dipendenza da tkinter: ogni funzione ritorna un'immagine RGBA. Si
disegna al doppio della misura e si rimpicciolisce, cosi' i bordi non sono
scalettati.
"""
import math
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter

SS = 2  # fattore di sovracampionamento

INCHIOSTRO = (18, 8, 28, 255)
OSSO_CHIARO, OSSO_SCURO = (255, 246, 222), (214, 150, 150)
FUCSIA, CIANO, GIALLO = (255, 31, 130), (0, 214, 255), (255, 232, 40)
ARANCIO, VIOLA, LIME = (255, 122, 30), (150, 60, 255), (120, 255, 70)

# Coppie (punta, radice) per creste, giubbotti e spray.
TINTE = ((FUCSIA, VIOLA), (CIANO, LIME), (GIALLO, ARANCIO),
         (LIME, CIANO), (ARANCIO, FUCSIA), (VIOLA, CIANO))


def _spline(punti, chiusa=True, passi=12):
    """Curva morbida (Catmull-Rom) che passa per tutti i punti."""
    n = len(punti)
    curva = []
    for i in range(n if chiusa else n - 1):
        p0, p1, p2, p3 = (punti[j % n] if chiusa else punti[max(0, min(n - 1, j))]
                          for j in (i - 1, i, i + 1, i + 2))
        for k in range(passi):
            t = k / passi
            curva.append(tuple(
                .5 * (2 * p1[a] + (p2[a] - p0[a]) * t
                      + (2 * p0[a] - 5 * p1[a] + 4 * p2[a] - p3[a]) * t * t
                      + (3 * p1[a] - p0[a] - 3 * p2[a] + p3[a]) * t ** 3)
                for a in (0, 1)))
    if not chiusa:
        curva.append(punti[-1])
    return curva


def _sfumatura(misura, alto, basso):
    """Immagine con sfumatura verticale dal colore alto al colore basso."""
    rampa = Image.linear_gradient('L').resize(misura)
    return Image.composite(Image.new('RGBA', misura, basso[:3] + (255,)),
                           Image.new('RGBA', misura, alto[:3] + (255,)), rampa)


class _Tela:
    """Foglio trasparente con coordinate in unita' r attorno a un'origine."""

    def __init__(self, larghezza, altezza, ox, oy, r):
        self.r = r * SS
        self.ox, self.oy = ox * self.r, oy * self.r
        self.img = Image.new('RGBA', (int(larghezza * self.r), int(altezza * self.r)))

    def p(self, punto):
        return self.ox + punto[0] * self.r, self.oy + punto[1] * self.r

    def forma(self, punti, alto, basso=None, bordo=.035, chiusa_morbida=True, luce=None):
        """Sagoma morbida sfumata, con contorno a inchiostro ed eventuale controluce."""
        coord = [self.p(q) for q in punti]
        curva = _spline(coord) if chiusa_morbida else coord
        xs, ys = [x for x, _ in curva], [y for _, y in curva]
        # Si lavora solo sul rettangolo della sagoma: molto piu' veloce.
        ox, oy = int(min(xs)) - 2, int(min(ys)) - 2
        misura = (int(max(xs)) - ox + 3, int(max(ys)) - oy + 3)
        locale = [(x - ox, y - oy) for x, y in curva]
        maschera = Image.new('L', misura)
        ImageDraw.Draw(maschera).polygon(locale, fill=255)
        pieno = _sfumatura(misura, alto, basso or alto)
        if luce:  # riflesso colorato sul lato destro
            scarto = int(.13 * self.r)
            spostata = Image.new('L', misura)
            spostata.paste(maschera, (-scarto, -scarto // 2))
            orlo = ImageChops.subtract(maschera, spostata)
            orlo = orlo.filter(ImageFilter.GaussianBlur(self.r * .035))
            pieno.paste(Image.new('RGBA', misura, luce + (255,)), (0, 0), orlo)
        pieno.putalpha(maschera)
        self._posa(pieno, ox, oy)
        if bordo:
            d = ImageDraw.Draw(self.img)
            d.line(curva + curva[:2], fill=INCHIOSTRO, width=max(1, int(bordo * self.r)),
                   joint='curve')

    def _posa(self, pezzo, x, y):
        """alpha_composite che accetta anche pezzi che sporgono dal foglio."""
        self.img.alpha_composite(pezzo, (max(0, x), max(0, y)), (max(0, -x), max(0, -y)))

    def tratto(self, punti, r0, r1, colore, bordo=.025, nodi=False):
        """Pennellata (o osso) lungo una curva, con spessore variabile."""
        curva = _spline([self.p(q) for q in punti], chiusa=False, passi=40)
        n = len(curva) - 1
        d = ImageDraw.Draw(self.img)
        for extra, tinta in ((bordo, INCHIOSTRO), (0, colore + (255,))):
            for i, (x, y) in enumerate(curva):
                t = i / n
                raggio = r0 + (r1 - r0) * t
                if nodi:  # le ossa sono piu' grosse alle estremita'
                    raggio *= .72 + .55 * abs(2 * t - 1) ** 3
                g = (raggio + extra) * self.r
                d.ellipse((x - g, y - g, x + g, y + g), fill=tinta)

    def bagliore(self, centro, raggio, colore):
        x, y = self.p(centro)
        g = raggio * self.r
        lato = int(g * 10)
        alone = Image.new('RGBA', (lato, lato))
        m = lato / 2
        ImageDraw.Draw(alone).ellipse((m - 2 * g, m - 2 * g, m + 2 * g, m + 2 * g),
                                      fill=colore + (190,))
        self._posa(alone.filter(ImageFilter.GaussianBlur(g)), int(x - m), int(y - m))
        d = ImageDraw.Draw(self.img)
        d.ellipse((x - g, y - g, x + g, y + g), fill=colore + (255,))
        d.ellipse((x - g * .45, y - g * .65, x + g * .1, y - g * .1), fill=(255, 255, 255, 255))

    def finita(self):
        return self.img.resize((self.img.width // SS, self.img.height // SS), Image.LANCZOS)


def _cresta(t, tinta):
    """Ciocche ricurve, ognuna sfumata dalla radice alla punta."""
    punta, radice = tinta
    ciocche = (((-.66, -.66), (-1.1, -1.3), (-1.32, -1.52)), ((-.45, -.82), (-.7, -1.62), (-.66, -2.0)),
               ((-.18, -.92), (-.24, -1.8), (.02, -2.22)), ((.14, -.92), (.3, -1.72), (.68, -2.04)),
               ((.42, -.82), (.74, -1.46), (1.2, -1.62)))
    for base, meta, cima in ciocche:
        t.forma(((base[0] - .2, base[1] + .12), (meta[0] - .12, meta[1]), cima,
                 (meta[0] + .17, meta[1] + .16), (base[0] + .24, base[1] + .06)), punta, radice)


def _disegna_teschio(t, apertura, tinta, rim):
    """Teschio punk nelle coordinate di t: raggio 1, centro (0, 0)."""
    _cresta(t, tinta)
    g = .34 * apertura
    if apertura:  # interno della bocca
        t.forma(((-.52, .6), (0, .66), (.52, .6), (.44, .9 + g), (0, 1.02 + g), (-.44, .9 + g)),
                (60, 8, 40), (150, 20, 70))
        t.forma(((-.22, .86 + g * .6), (0, .8 + g * .6), (.24, .88 + g * .6), (0, 1.0 + g)),
                (255, 70, 120), bordo=0)
    t.forma(((-.6, .5 + g), (-.42, .76 + g), (0, .86 + g), (.42, .76 + g), (.6, .48 + g),
             (.6, .9 + g), (.36, 1.18 + g), (0, 1.24 + g), (-.36, 1.18 + g), (-.6, .92 + g)),
            OSSO_CHIARO, OSSO_SCURO, luce=rim)
    for i in range(-3, 3):  # denti di sotto
        x, y = i * .135 + .067, .84 - abs(i + .5) * .025 + g
        t.forma(((x - .06, y - .1), (x, y - .13), (x + .06, y - .1), (x + .05, y + .05),
                 (x - .05, y + .05)), OSSO_CHIARO, OSSO_SCURO, bordo=.022)
    t.forma(((0, -1.02), (.58, -.92), (.95, -.55), (1.0, -.08), (.82, .2), (.84, .42),
             (.56, .5), (.46, .7), (0, .74), (-.46, .7), (-.56, .5), (-.84, .42), (-.82, .2),
             (-1.0, -.08), (-.95, -.55), (-.58, -.92)), OSSO_CHIARO, OSSO_SCURO, bordo=.05, luce=rim)
    for i in range(-3, 4):  # denti di sopra
        x, y = i * .13, .7 - abs(i) * .022
        t.forma(((x - .058, y - .06), (x + .058, y - .06), (x + .048, y + .1), (x, y + .15),
                 (x - .048, y + .1)), OSSO_CHIARO, OSSO_SCURO, bordo=.022)
    # Orbite: una sgranata, l'altra strizzata con aria di scherno.
    t.forma(((-.8, -.3), (-.45, -.22), (-.14, -.06), (-.2, .24), (-.48, .34), (-.74, .18)),
            (30, 6, 46), (96, 20, 92))
    t.forma(((.14, -.04), (.46, -.26), (.82, -.34), (.76, .02), (.52, .2), (.24, .2)),
            (30, 6, 46), (96, 20, 92))
    t.bagliore((-.44, .06), .11, tinta[0])
    t.bagliore((.49, -.02), .07, tinta[0])
    t.tratto(((-.88, -.48), (-.5, -.42), (-.12, -.18)), .035, .075, INCHIOSTRO[:3], bordo=0)
    t.tratto(((.1, -.18), (.45, -.46), (.9, -.56)), .075, .03, INCHIOSTRO[:3], bordo=0)
    t.forma(((0, .2), (.1, .3), (.17, .46), (.06, .5), (0, .42), (-.06, .5), (-.17, .46),
             (-.1, .3)), (30, 6, 46), bordo=0)
    t.tratto(((.34, -.96), (.2, -.76), (.3, -.68), (.18, -.52), (.26, -.44)), .022, .006,
             INCHIOSTRO[:3], bordo=0)


def teschio(r, apertura=0.0, tinta=TINTE[0], rim=CIANO):
    """Immagine del teschio; il centro del cranio e' al centro orizzontale."""
    t = _Tela(3.0, 4.0, 1.5, 2.35, r)
    _disegna_teschio(t, apertura, tinta, rim)
    return t.finita()


def scheletro(r, apertura=0.0, tinta=TINTE[0], rim=CIANO):
    """Busto in giubbotto che fa le corna. r e' il raggio del cranio."""
    t = _Tela(7.2, 8.0, 3.2, 2.35, r)
    punta, radice = tinta
    scuro = tuple(c // 4 for c in radice)
    t.forma(((-.7, 1.1), (-1.8, 1.6), (-2.25, 2.7), (-2.1, 4.2), (-1.9, 5.6), (0, 5.75),
             (1.7, 5.6), (1.95, 3.6), (2.0, 2.2), (1.5, 1.5), (.7, 1.1)), radice, scuro, .07, luce=punta)
    t.forma(((-.6, 1.2), (.6, 1.2), (.75, 2.9), (.3, 5.2), (-.3, 5.2), (-.75, 2.9)),
            (26, 8, 40), (10, 4, 18))
    for i in range(9):  # colonna
        y = 1.2 + i * .42
        t.tratto(((-.09, y), (.09, y + .02)), .14, .14, OSSO_CHIARO)
    for i in range(5):  # costole ricurve
        y, largo = 1.65 + i * .46, .72 - abs(i - 1.3) * .07
        for lato in (-1, 1):
            t.tratto(((lato * .1, y), (lato * largo * .7, y - .14), (lato * largo, y + .14),
                      (lato * largo * .6, y + .4)), .1, .05, OSSO_CHIARO)
    for lato in (-1, 1):  # risvolti e borchie
        t.forma(((lato * .5, 1.0), (lato * 1.3, 1.2), (lato * .85, 1.9), (lato * 1.1, 2.15),
                 (lato * .62, 3.2), (lato * .66, 2.0)), punta, radice, .05)
        for i in range(4):
            x, y = lato * (.98 + i * .25), 1.52 + i * .14
            t.tratto(((x, y), (x + lato * .06, y - .2)), .085, .01, (225, 235, 255))
    # Braccio lungo il fianco
    t.tratto(((-1.7, 1.9), (-2.45, 2.9), (-2.6, 4.2)), .5, .3, radice)
    t.tratto(((-2.6, 4.25), (-2.63, 4.7)), .13, .11, OSSO_CHIARO, nodi=True)
    for i in range(4):
        x = -2.9 + i * .18
        t.tratto(((-2.62, 4.7), (x - .05, 5.05), (x + .08, 5.35)), .085, .045, OSSO_CHIARO, nodi=True)
    # Braccio alzato con le corna
    t.tratto(((1.6, 1.9), (2.55, 3.0), (3.15, 3.25)), .55, .42, radice)
    t.tratto(((3.15, 3.25), (3.05, 2.5), (2.75, 1.75)), .42, .3, radice)
    t.tratto(((2.75, 1.8), (2.65, 1.3)), .15, .13, OSSO_CHIARO, nodi=True)
    for x1, x2 in ((2.25, 2.02), (3.05, 3.38)):  # indice e mignolo
        t.tratto(((2.65, 1.28), (x1, .75)), .14, .12, OSSO_CHIARO, nodi=True)
        t.tratto(((x1, .75), ((x1 + x2) / 2, .28)), .12, .1, OSSO_CHIARO, nodi=True)
        t.tratto(((( x1 + x2) / 2, .28), (x2, -.18)), .1, .07, OSSO_CHIARO, nodi=True)
    for x in (2.55, 2.84):  # medio e anulare piegati
        t.tratto(((2.65, 1.28), (x, .68)), .13, .12, OSSO_CHIARO, nodi=True)
        t.tratto(((x, .68), (x - .04, 1.02)), .12, .09, OSSO_CHIARO, nodi=True)
    t.tratto(((2.6, 1.34), (2.1, 1.08), (2.55, .9), (2.85, .95)), .13, .08, OSSO_CHIARO)
    _disegna_teschio(t, apertura, tinta, rim)
    return t.finita()


def _spray(img, x, y, r, colore, caso, colature=True):
    """Nuvola di vernice spray: alone sfumato, schizzi e colature."""
    lato = int(r * 4)
    strato = Image.new('RGBA', (lato, int(r * 6)))
    d = ImageDraw.Draw(strato)
    c = lato / 2
    for _ in range(9):
        a, q, g = caso.uniform(0, 6.3), caso.uniform(0, .6) * r, caso.uniform(.45, .85) * r
        px, py = c + q * math.cos(a), c + q * math.sin(a)
        d.ellipse((px - g, py - g, px + g, py + g), fill=colore + (150,))
    strato = strato.filter(ImageFilter.GaussianBlur(r * .2))
    d = ImageDraw.Draw(strato)
    for _ in range(260):
        a, q = caso.uniform(0, 6.3), r * (.5 + abs(caso.gauss(0, .5)))
        g = max(1, r * caso.uniform(.006, .035))
        px, py = c + q * math.cos(a), c + q * math.sin(a)
        d.ellipse((px - g, py - g, px + g, py + g), fill=colore + (230,))
    if colature:
        for _ in range(4):
            px, py = c + caso.uniform(-.7, .7) * r, c + caso.uniform(0, .5) * r
            fine, g = py + caso.uniform(.7, 2.6) * r, r * caso.uniform(.025, .06)
            d.line((px, py, px, fine), fill=colore + (220,), width=max(1, int(g * 2)))
            d.ellipse((px - g * 1.6, fine - g, px + g * 1.6, fine + g * 2), fill=colore + (220,))
    img.alpha_composite(strato, (int(x - c), int(y - c)))


def muro(w, h, seme=7):
    """Sfondo: un muro scuro pieno di vernice di tutti i colori."""
    caso = random.Random(seme)
    mw, mh = w // 2, h // 2  # a meta' misura: e' sfumato e costa molto meno
    img = _sfumatura((mw, mh), (34, 10, 62), (8, 10, 34))
    colori = (FUCSIA, CIANO, GIALLO, ARANCIO, VIOLA, LIME)
    for i in range(16):
        x = (i % 6 + caso.uniform(.1, .9)) * mw / 6
        _spray(img, max(mw * .02, x), caso.uniform(0, mh * .9), mh * caso.uniform(.07, .15),
               colori[i % 6], caso)
    velo = Image.new('RGBA', (mw, mh), (10, 4, 24, 105))  # smorza: i soggetti devono staccare
    img.alpha_composite(velo)
    return img.resize((w, h), Image.LANCZOS)


def macchia(r, colore, seme):
    """Macchia di spray da mettere dietro a un soggetto. Misura 4r x 6r."""
    img = Image.new('RGBA', (int(r * 4), int(r * 6)))
    _spray(img, r * 2, r * 2, r, colore, random.Random(seme))
    return img


def pennellata(w, h, colore, seme):
    """Striscia di vernice dai bordi irregolari, per le scritte."""
    caso = random.Random(seme)
    W, H = w * SS, h * SS
    img = Image.new('RGBA', (W, H))
    d = ImageDraw.Draw(img)
    for i in range(70):  # setole
        y = H * (.16 + .68 * i / 69)
        rientro = abs(i - 35) / 35 * W * .015
        x0 = rientro + caso.uniform(0, W * .035)
        x1 = W - rientro - caso.uniform(0, W * .035)
        g = H * caso.uniform(.025, .05)
        curva = _spline(((x0, y + caso.uniform(-3, 3)), ((x0 + x1) / 2, y + caso.uniform(-6, 6)),
                         (x1, y + caso.uniform(-3, 3))), chiusa=False, passi=20)
        d.line(curva, fill=colore + (255,), width=int(g * 2), joint='curve')
    for _ in range(90):
        x = caso.choice((caso.uniform(0, W * .06), caso.uniform(W * .94, W)))
        y, g = caso.uniform(H * .05, H * .95), caso.uniform(1, H * .025)
        d.ellipse((x - g, y - g, x + g, y + g), fill=colore + (255,))
    return img.resize((w, h), Image.LANCZOS)
