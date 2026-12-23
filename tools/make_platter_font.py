#!/usr/bin/env -S uv run --script
# /// script
# dependencies = ["shapely>=2,<3", "fonttools>=4.50", "brotli"]
# ///
"""Draws Platter, the typeface of the project page: every letter is a path that a disk head could follow.

Each glyph is a list of centre lines. Three fonts come from the same lines:
  Platter        solid letters
  PlatterTracks  the outer two of three parallel tracks
  PlatterHead    only the middle track, to lay over PlatterTracks in another colour

  tools/make_platter_font.py docs/fonts
"""
import math, sys
from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from shapely.geometry import LineString, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

T, X, CAP, ASC, DESC = 130, 500, 720, 760, -240      # stroke, x-height, capitals, ascender, descender
H, XC, CC = T / 2, X - T / 2, CAP - T / 2            # half stroke; centre lines at the top of x-height and capitals
R = 185
Q = (CC - H) / 4                                      # corner radius of S, 3, 5, 8


def arc(cx, cy, r, a, b, n=40):
    return [(cx + r * math.cos(math.radians(a + (b - a) * i / n)), cy + r * math.sin(math.radians(a + (b - a) * i / n))) for i in range(n + 1)]


O = arc(R, 250, R, 0, 360, 96)
arch = lambda x, r=R: [(x, 0), *arc(x + r, XC - r, r, 180, 0), (x + 2 * r, 0)]
cup = lambda top, r=R: [(0, top), *arc(r, H + r, r, 180, 360), (2 * r, top)]
hook = arc(R, 10, R, 0, -130)
s_shape = lambda w, r, top: [(w - 10, top), *arc(r, top - r, r, 90, 270), *arc(w - r, top - 3 * r, r, 90, -90), (10, H)]
small_s, big_s = s_shape(330, 92.5, XC), s_shape(400, Q, CC)
ring = lambda w, r, cy: [*arc(r, cy, r, 90, 270), *arc(w - r, cy, r, -90, 90), (r, cy + r)]
DOT = lambda x, y: ('dot', x, y)

G = {   # glyph: (centre lines, lowest and highest point, advance or None)
    'a': ([O, [(370, 0), (370, X)]], 0, X), 'b': ([O, [(0, 0), (0, ASC)]], 0, ASC),
    'c': ([arc(R, 250, R, 42, 318)], 0, X), 'd': ([O, [(370, 0), (370, ASC)]], 0, ASC),
    'e': ([[(0, 250), (370, 250), *arc(R, 250, R, 0, 312)]], 0, X),
    'f': ([[(80, 0), *arc(190, ASC - H - 110, 110, 180, 90), (250, ASC - H)], [(-20, XC), (240, XC)]], 0, ASC),
    'g': ([O, [(370, X), *hook]], DESC, X), 'h': ([[(0, 0), (0, ASC)], arch(0)], 0, ASC),
    'i': ([[(0, 0), (0, X)], DOT(0, ASC - H)], 0, ASC), 'j': ([[(110, X), *arc(0, -65, 110, 0, -90), (-40, -175)], DOT(110, ASC - H)], DESC, ASC),
    'k': ([[(0, 0), (0, ASC)], ('below', X, [(0, 170), (400, 570)]), [(130, 300), (400, -60)]], 0, ASC), 'l': ([[(0, 0), (0, ASC)]], 0, ASC),
    'm': ([[(0, 0), (0, X)], arch(0, 150), arch(300, 150)], 0, X), 'n': ([[(0, 0), (0, X)], arch(0)], 0, X),
    'o': ([O], 0, X), 'p': ([O, [(0, DESC), (0, X)]], DESC, X), 'q': ([O, [(370, DESC), (370, X)]], DESC, X),
    'r': ([[(0, 0), (0, X)], [(0, 0), *arc(150, XC - 150, 150, 180, 90), (215, XC)]], 0, X), 's': ([small_s], 0, X),
    't': ([[(80, 660), *arc(190, H + 110, 110, 180, 270), (250, H)], [(-20, XC), (240, XC)]], 0, 660),
    'u': ([cup(X), [(370, 0), (370, X)]], 0, X), 'v': ([[(-30, 560), (185, 10), (400, 560)]], 0, X),
    'w': ([cup(X, 150), [(x + 300, y) for x, y in cup(X, 150)]], 0, X),
    'x': ([[(-30, -60), (370, 560)], [(-30, 560), (370, -60)]], 0, X), 'y': ([cup(X), [(370, X), *hook]], DESC, X),
    'z': ([[(0, XC), (360, XC)], [(-20, -30), (380, 530)], [(0, H), (360, H)]], 0, X),
    'A': ([[(0, 0), *arc(205, CC - 205, 205, 180, 0), (410, 0)], [(0, 235), (410, 235)]], 0, CAP),
    'F': ([[(360, CC), (0, CC), (0, 0)], [(0, 350), (310, 350)]], 0, CAP),
    'G': ([[*arc(205, CC - 205, 205, 40, 180), *arc(205, H + 205, 205, 180, 360), (410, 340), (220, 340)]], 0, CAP),
    'H': ([[(0, 0), (0, CAP)], [(410, 0), (410, CAP)], [(0, 360), (410, 360)]], 0, CAP),
    'I': ([[(0, 0), (0, CAP)]], 0, CAP), 'K': ([[(0, 0), (0, CAP)], [(0, 230), (450, 790)], [(140, 400), (450, -60)]], 0, CAP),
    'M': ([[(0, 0), (0, CAP)], [(0, 0), *arc(155, CC - 155, 155, 180, 0), (310, 0)], [(310, 0), *arc(465, CC - 155, 155, 180, 0), (620, 0)]], 0, CAP),
    'N': ([[(0, 0), (0, CAP)], [(0, 0), *arc(205, CC - 205, 205, 180, 0), (410, 0)]], 0, CAP),
    'S': ([big_s], 0, CAP), 'T': ([[(0, CC), (440, CC)], [(220, 0), (220, CC)]], 0, CAP),
    'W': ([cup(CAP, 160), [(x + 320, y) for x, y in cup(CAP, 160)]], 0, CAP),
    '0': ([[*arc(R, CC - R, R, 0, 180), *arc(R, H + R, R, 180, 360), (370, CC - R)]], 0, CAP),
    '1': ([[(40, CC), (200, CC), (200, 0)]], 0, CAP), '2': ([[*arc(R, CC - R, R, 165, -45), (10, H + 10), (10, H), (370, H)]], 0, CAP),
    '3': ([[(10, CC), *arc(370 - Q, CC - Q, Q, 90, -90), (110, 360)], [(110, 360), *arc(370 - Q, H + Q, Q, 90, -90), (10, H)]], 0, CAP),
    '4': ([[(0, 800), (0, 230), (400, 230)], [(270, 0), (270, 470)]], 0, CAP),
    '5': ([[(350, CC), (0, CC), (0, 420), (185, 420), *arc(370 - 177.5, H + 177.5, 177.5, 90, -90), (0, H)]], 0, CAP),
    '6': ([O, [(0, 250), *arc(R, CC - R, R, 180, 55)]], 0, CAP), '7': ([[(0, CC), (360, CC), (90, -60)]], 0, CAP),
    '8': ([ring(370, Q, CC - Q), ring(370, Q, H + Q)], 0, CAP),
    '9': ([[(x, CAP - y) for x, y in O], [(370, 470), *arc(R, H + R, R, 0, -125)]], 0, CAP),
    '.': ([DOT(0, H)], 0, X), ',': ([[(0, T), (0, 30), (-70, -100)]], -110, X), ':': ([DOT(0, H), DOT(0, XC)], 0, X),
    '?': ([[*arc(170, CC - 170, 170, 165, -60), (170, 290), (170, 200)], DOT(170, H)], 0, CAP), '-': ([[(0, 250), (240, 250)]], 0, X),
}
DIGITS = '0123456789'


def shape(lines, low, high, wide, thin):
    """The strokes at one width; the parts between `thin` and `wide` stay"""
    def at(w):
        parts = []
        for line in lines:
            if line[0] == 'below':                    # a stroke cut off at its own height
                parts.append(LineString(line[2]).buffer(w / 2, cap_style='flat').intersection(box(-400, -400, 1400, line[1])))
            elif line[0] == 'dot':
                parts.append(box(line[1] - w / 2, line[2] - w / 2, line[1] + w / 2, line[2] + w / 2))
            else:
                closed = math.dist(line[0], line[-1]) < 1
                parts.append(LineString(line).buffer(w / 2, cap_style='round' if closed else 'flat', join_style='mitre', mitre_limit=4))
        return unary_union(parts)
    g = at(wide)
    if thin:
        g = g.difference(at(thin))
    return g.intersection(box(-400, low, 1400, high))


def build(name, bands, folder):
    glyphs, metrics = {}, {}
    for char, (lines, low, high) in G.items():
        full = shape(lines, low, high, T, 0).bounds
        left = 45 - full[0]
        width = full[2] - full[0] + 90
        if char in DIGITS:                            # all digits as wide as a zero, so the clock does not jump
            left += (590 - width) / 2
            width = 590
        pen = TTGlyphPen(None)
        area = unary_union([shape(lines, low, high, a, b) for a, b in bands]).simplify(.6)
        for poly in getattr(area, 'geoms', [area]):
            if poly.is_empty:
                continue
            poly = orient(poly, -1)
            for loop in (poly.exterior, *poly.interiors):
                points = [(round(x + left), round(y)) for x, y in loop.coords[:-1]]
                pen.moveTo(points[0]); [pen.lineTo(p) for p in points[1:]]; pen.closePath()
        glyphs[f'uni{ord(char):04X}'], metrics[f'uni{ord(char):04X}'] = pen.glyph(), (round(width), 0)
    empty = TTGlyphPen(None).glyph()
    glyphs = {'.notdef': empty, 'space': empty, **glyphs}
    metrics = {'.notdef': (500, 0), 'space': (250, 0), **metrics}
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(list(glyphs))
    fb.setupCharacterMap({32: 'space', 160: 'space', **{ord(c): f'uni{ord(c):04X}' for c in G}})
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics({k: (w, fb.font['glyf'][k].xMin if hasattr(fb.font['glyf'][k], 'xMin') else 0) for k, (w, _) in metrics.items()})
    fb.setupHorizontalHeader(ascent=800, descent=-250)
    fb.setupNameTable({'familyName': name, 'styleName': 'Regular', 'copyright': 'Copyright 2026 Leland Dutcher', 'licenseDescription': 'SIL Open Font License 1.1'})
    fb.setupOS2(sTypoAscender=800, sTypoDescender=-250, usWinAscent=800, usWinDescent=250, sxHeight=X, sCapHeight=CAP)
    fb.setupPost()
    u = lambda c: f'uni{ord(c):04X}'
    kern = {'Tr': -70, 'Th': 0, 'To': -70, 'r,': -60, 'f,': -30, 'fr': -10, 'ro': -20, 'rc': -20, 're': -20, 'ra': -20, 'rd': -20, 'rn': 0, 'ty': -10, 'yo': -10, 'ow': -10, 'wo': -10, 'k.': 0}
    addOpenTypeFeaturesFromString(fb.font, 'feature kern {' + ''.join(f'pos {u(a)} {u(b)} {v};' for (a, b), v in kern.items() if v) + '} kern;')
    fb.font.flavor = 'woff2'
    fb.save(f'{folder}/{name}.woff2')


if __name__ == '__main__':
    folder = sys.argv[1]
    build('Platter', [(T, 0)], folder)
    build('PlatterTracks', [(T, 76)], folder)
    build('PlatterHead', [(38, 0)], folder)
