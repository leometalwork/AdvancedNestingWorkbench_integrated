# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
SheetShape.py - Sfridi sagomati (a L, stondati, da DXF). Logica senza FreeCAD.

Il motore ragiona su rettangoli: tutto ciò che nel rettangolo d'ingombro sta
FUORI dalla sagoma diventa un elenco di rettangoli "già occupati".
Coordinate locali del foglio, origine in basso a sinistra.
"""
import math

MAX_DIVISIONI = 50     # per asse, sui contorni curvi/obliqui
PASSO_MIN = 5.0        # mm


class Blocked(tuple):
    """Voce (cx, cy, w, h, gap) di una zona esterna alla sagoma, non un pezzo."""


def poligono(contorno, fori=None):
    from shapely.geometry import Polygon
    p = Polygon(contorno, fori or [])
    return p if p.is_valid else p.buffer(0)


def area(v):
    """Area reale di una voce di magazzino."""
    if v.get("contorno"):
        return poligono(v["contorno"], v.get("fori")).area
    return v["larghezza"] * v["altezza"]


def contorno_a_l(w, h, taglio_w, taglio_h, angolo):
    """Rettangolo w x h a cui manca taglio_w x taglio_h in un angolo (AD, AS, BD, BS)."""
    if not (0 < taglio_w < w and 0 < taglio_h < h):
        raise ValueError("La parte mancante deve essere più piccola dello sfrido")
    pts = [(0, 0), (w - taglio_w, 0), (w - taglio_w, taglio_h), (w, taglio_h),
           (w, h), (0, h)]                                  # manca in basso a destra
    flip_x = angolo in ("AS", "BS")
    flip_y = angolo in ("AD", "AS")
    return [(float(w - x if flip_x else x), float(h - y if flip_y else y))
            for x, y in pts]


def _tagli(valori, lo, hi, passo):
    out = {lo, hi}
    out.update(v for v in valori if lo < v < hi)
    if passo:
        n = int(math.ceil((hi - lo) / passo))
        out.update(lo + i * (hi - lo) / n for i in range(1, n))
    return sorted(out)


def rettangoli_bloccati(contorno, fori, w, h, margine=0.0):
    """
    Rettangoli (x, y, w, h) che coprono tutto ciò che è fuori dalla sagoma
    ristretta di `margine`. Sui bordi curvi/obliqui è prudente (a gradini).
    """
    from shapely.geometry import box
    from shapely.prepared import prep
    forma = poligono(contorno, fori)
    if margine > 0:
        forma = forma.buffer(-margine, join_style=2)
    anelli = [contorno] + list(fori or [])
    retto = all(abs(a[0] - b[0]) < 1e-6 or abs(a[1] - b[1]) < 1e-6
                for r in anelli for a, b in zip(r, list(r[1:]) + [r[0]]))
    passo = None if retto else max(PASSO_MIN, max(w, h) / MAX_DIVISIONI)
    punti = [p for r in anelli for p in r]
    if not forma.is_empty and margine > 0:
        punti += list(forma.envelope.exterior.coords)
        if retto:
            for g in getattr(forma, "geoms", [forma]):
                for r in [g.exterior] + list(g.interiors):
                    punti += list(r.coords)
    xs = _tagli([p[0] for p in punti], 0.0, float(w), passo)
    ys = _tagli([p[1] for p in punti], 0.0, float(h), passo)
    dentro = prep(forma.buffer(1e-6))

    aperti, finiti = {}, []
    for y0, y1 in zip(ys, ys[1:]):
        riga, inizio = set(), None
        for x0, x1 in zip(xs, xs[1:]):
            libero = dentro.covers(box(x0, y0, x1, y1))
            if not libero and inizio is None:
                inizio = x0
            elif libero and inizio is not None:
                riga.add((inizio, x0))
                inizio = None
        if inizio is not None:
            riga.add((inizio, float(w)))
        for k in list(aperti):
            if k not in riga:
                finiti.append((k[0], aperti.pop(k), k[1], y0))
        for k in riga:
            aperti.setdefault(k, y0)
    finiti += [(k[0], y, k[1], float(h)) for k, y in aperti.items()]
    return [(x0, y0, x1 - x0, y1 - y0) for x0, y0, x1, y1 in finiti]
