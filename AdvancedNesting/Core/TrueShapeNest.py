# SPDX-License-Identifier: MIT
"""
Sagoma reale su griglia: riempimento dei fori dopo DeepNest e controllo finale.

Il raster è prudente: un pezzo spostato non è mai più vicino del gap richiesto
agli altri (può esserlo un po' meno, di circa due celle).
"""
import math

import numpy as np
import shapely
from shapely.geometry import Polygon, box
from shapely.strtree import STRtree
from FreeCAD import Placement, Rotation, Vector
import Part

from AdvancedNesting.Core.PartIdentity import part_key

DEFLESSIONE = 0.1       # mm, scostamento massimo nella lettura delle curve


def _fft_size(n):
    while True:
        m = n
        for f in (2, 3, 5):
            while m % f == 0:
                m //= f
        if m == 1:
            return n
        n += 1


def _sovrapposizioni(q, m):
    """Per ogni spostamento di `m` rispetto a `q`: numero di celle in comune."""
    h, w = q.shape[0] + m.shape[0] - 1, q.shape[1] + m.shape[1] - 1
    size = (_fft_size(h), _fft_size(w))
    out = np.fft.irfft2(np.fft.rfft2(q, size) * np.fft.rfft2(m[::-1, ::-1], size), size)
    return out[:h, :w]


def _anelli(part):
    """Contorni chiusi del pezzo (coordinate senza Placement)."""
    shape = part.Shape.copy()
    shape.Placement = Placement()
    rings = []
    for chain in Part.sortEdges(shape.Edges):
        wire = Part.Wire(chain)
        if wire.isClosed():
            pts = [(p.x, p.y) for p in wire.discretize(Deflection=DEFLESSIONE)]
            if len(pts) >= 3:
                rings.append(pts)
    if not rings:       # contorno aperto: si usa l'ingombro
        b = shape.BoundBox
        rings = [[(b.XMin, b.YMin), (b.XMax, b.YMin), (b.XMax, b.YMax), (b.XMin, b.YMax)]]
    return rings


def _maschera(geom, x0, y0, res, rows, cols):
    """Celle toccate (anche in parte) dalla geometria."""
    xs = x0 + (np.arange(cols) + 0.5) * res
    ys = y0 + (np.arange(rows) + 0.5) * res
    gx, gy = np.meshgrid(xs, ys)
    grown = geom.buffer(res * 0.7072 + DEFLESSIONE, quad_segs=4)
    return shapely.contains_xy(grown, gx, gy)


class Forma:
    """Un tipo di pezzo a un dato angolo."""

    def __init__(self, rings, angle, gap, border, res, extra):
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        turned = [[(x * c - y * s, x * s + y * c) for x, y in r] for r in rings]
        self.minx = min(x for r in turned for x, _ in r)
        self.miny = min(y for r in turned for _, y in r)
        turned = [[(x - self.minx, y - self.miny) for x, y in r] for r in turned]
        self.w = max(x for r in turned for x, _ in r)
        self.h = max(y for r in turned for _, y in r)

        solid = Polygon()
        for ring in sorted(turned, key=lambda r: -Polygon(r).area):
            solid = solid.symmetric_difference(Polygon(ring).buffer(0))
        self.area = solid.area

        # il margine fa coincidere il primo posto utile esattamente col bordo
        frac = border % res
        self.pad = math.ceil((max(gap, extra) + 2 * res - frac) / res) * res + frac
        self.cols = int(math.ceil((self.w + 2 * self.pad) / res))
        self.rows = int(math.ceil((self.h + 2 * self.pad) / res))

        def mask(geom):
            return _maschera(geom, -self.pad, -self.pad, res, self.rows, self.cols)

        self.pieno = mask(solid)
        self.largo = mask(solid.buffer(gap, quad_segs=8)) if gap else self.pieno
        polys = getattr(solid, "geoms", [solid])
        holes = shapely.union_all([Polygon(i) for p in polys for i in p.interiors])
        self.fori = None
        if not holes.is_empty:
            xs = -self.pad + (np.arange(self.cols) + 0.5) * res
            ys = -self.pad + (np.arange(self.rows) + 0.5) * res
            inside = shapely.contains_xy(holes, *np.meshgrid(xs, ys))
            if inside.any():
                self.fori = inside


class Foglio:
    def __init__(self, info, res, border):
        self.info = info
        self.res, self.border = res, border
        self.W, self.H = info['width'], info['height']
        self.items = []     # (riga, colonna, pieno, largo, fori)
        self.mappe = {}     # chiave forma -> [vietate, nei_fori, pezzi già contati]

    def limiti(self, f):
        """Spostamenti (riga, colonna) con il pezzo dentro i bordi."""
        def span(size, part):
            lo = int(round((self.border - f.pad) / self.res))
            hi = int(math.floor((size - self.border - part - f.pad) / self.res + 1e-6))
            return lo, hi
        return span(self.H, f.h), span(self.W, f.w)

    def cerca(self, key, f, custom, by_column=False):
        """(riga, colonna, dentro_un_foro) oppure None."""
        (r0, r1), (c0, c1) = self.limiti(f)
        if r1 < r0 or c1 < c0:
            return None
        shape = (r1 - r0 + 1, c1 - c0 + 1)
        entry = self.mappe.get(key)
        if entry is None:
            entry = self.mappe[key] = [np.zeros(shape, bool), np.zeros(shape, bool), 0]
        bad, hole, done = entry

        def stampa(target, hit, row, col, mh, mw):
            # hit[a, b] corrisponde allo spostamento (row + a - mh + 1, col + b - mw + 1)
            top, left = row - mh + 1 - r0, col - mw + 1 - c0
            a0, b0 = max(0, -top), max(0, -left)
            a1 = min(hit.shape[0], shape[0] - top)
            b1 = min(hit.shape[1], shape[1] - left)
            if a1 > a0 and b1 > b0:
                target[top + a0:top + a1, left + b0:left + b1] |= hit[a0:a1, b0:b1]

        for row, col, pieno, largo, fori in self.items[done:]:
            hit = _sovrapposizioni(pieno, f.largo) > 0.5
            if custom and largo is not None:        # gap proprio del pezzo già posato
                hit |= _sovrapposizioni(largo, f.pieno) > 0.5
            stampa(bad, hit, row, col, f.rows, f.cols)
            if fori is not None:
                fits = _sovrapposizioni(fori, f.pieno) > f.pieno.sum() - 0.5
                stampa(hole, fits, row, col, f.rows, f.cols)
        entry[2] = len(self.items)

        for target, in_hole in ((hole & ~bad, True), (~bad, False)):
            if not target.any():
                continue
            if by_column:       # prima la colonna più a sinistra
                col = int(target.any(axis=0).argmax())
                row = int(target[:, col].argmax())
            else:               # prima la riga più in basso
                row = int(target.any(axis=1).argmax())
                col = int(target[row].argmax())
            return np.array([row]), np.array([col]), r0, c0, in_hole
        return None


def _sagoma(part):
    """Il pezzo com'è posato ora (coordinate del documento), fori compresi."""
    shape = part.Placement
    pts = []
    for ring in _anelli(part):
        moved = [shape.multVec(Vector(x, y, 0)) for x, y in ring]
        pts.append([(v.x, v.y) for v in moved])
    solid = Polygon()
    for ring in sorted(pts, key=lambda r: -Polygon(r).area):
        solid = solid.symmetric_difference(Polygon(ring).buffer(0))
    return solid


def _voce(solid, x_off, y_off, gap, res):
    """Voce di Foglio.items per un pezzo già posato."""
    minx, miny, maxx, maxy = solid.bounds
    col = int(math.floor((minx - x_off - gap) / res)) - 2
    row = int(math.floor((miny - y_off - gap) / res)) - 2
    cols = int(math.ceil((maxx - x_off + gap) / res)) + 2 - col
    rows = int(math.ceil((maxy - y_off + gap) / res)) + 2 - row
    x0, y0 = x_off + col * res, y_off + row * res
    pieno = _maschera(solid, x0, y0, res, rows, cols)
    largo = _maschera(solid.buffer(gap, quad_segs=8), x0, y0, res, rows, cols)
    holes = shapely.union_all([Polygon(i) for p in getattr(solid, "geoms", [solid])
                               for i in p.interiors])
    fori = None
    if not holes.is_empty:
        xs = x0 + (np.arange(cols) + 0.5) * res
        ys = y0 + (np.arange(rows) + 0.5) * res
        fori = shapely.contains_xy(holes, *np.meshgrid(xs, ys))
    return (row, col, pieno, largo, fori)


def riempi(engine, sheets_meta, placed, candidates):
    """
    Sposta `candidates` negli spazi liberi (prima nei fori) di `sheets_meta`.
    Li prende a partire dagli ultimi posati in alto, così ciò che resta sul
    foglio di partenza è un blocco continuo. Ritorna (spostati, rimasti).
    """
    if not sheets_meta or not candidates:
        return [], list(candidates)
    border = float(engine.border_margin)
    gaps = [engine._gap_for(p) for p in list(placed) + list(candidates)]
    custom = max(gaps) - min(gaps) > 1e-9
    fogli = []
    for meta in sheets_meta:
        w, h = meta.get('width', engine.sw), meta.get('height', engine.sh)
        res = max(1.0, max(w, h) / 1600.0)
        foglio = Foglio(dict(meta, width=w, height=h), res, border)
        for part in placed:
            if getattr(part, 'NestSheetName', '') == meta['label']:
                foglio.items.append(_voce(_sagoma(part), meta.get('x_off', 0.0),
                                          meta.get('y_off', 0.0), engine._gap_for(part), res))
        fogli.append(foglio)

    anelli, forme, piene = {}, {}, set()
    moved, left = [], []
    da_provare = sorted(candidates, reverse=True,
                        key=lambda p: (round(p.Shape.BoundBox.YMax, 1), p.Shape.BoundBox.XMax))
    for n, part in enumerate(da_provare):
        engine._tick(n, len(da_provare), f"Riempimento fori: {part.Label}")
        kind = (part_key(part), engine._gap_for(part))
        best = None
        for i, foglio in enumerate(fogli):
            if (i, kind) in piene:
                continue
            found_here = False
            for angle in engine._angles_for(part):
                key = kind + (angle, foglio.res)
                if key not in forme:
                    if kind[0] not in anelli:
                        anelli[kind[0]] = _anelli(part)
                    forme[key] = Forma(anelli[kind[0]], angle, kind[1], border,
                                       foglio.res, max(gaps))
                f = forme[key]
                found = foglio.cerca(key, f, custom)
                if found is None:
                    continue
                found_here = True
                rows, cols, r0, c0, in_hole = found
                j = np.lexsort((cols, rows))[0]
                score = (not in_hole, i, int(rows[j]) * foglio.res + f.h, int(cols[j]))
                if best is None or score < best[0]:
                    best = (score, i, angle, f, int(rows[j] + r0), int(cols[j] + c0))
            if not found_here:
                piene.add((i, kind))        # un foglio non si svuota mai
        if best is None:
            left.append(part)
            continue
        _, i, angle, f, row, col = best
        foglio = fogli[i]
        info = foglio.info
        x, y = col * foglio.res + f.pad, row * foglio.res + f.pad
        part.Placement = Placement(
            Vector(info.get('x_off', 0.0) + x - f.minx, info.get('y_off', 0.0) + y - f.miny, 0),
            Rotation(Vector(0, 0, 1), angle))
        part.NestSheetName = info['label']
        foglio.items.append((row, col, f.pieno, f.largo, f.fori))
        moved.append(part)
    return moved, left


def problemi(doc, sheet, parts):
    """Controllo esatto di un foglio: lista di difetti che impediscono il taglio."""
    if not hasattr(sheet, 'SheetXOffset'):
        return []
    x, y = float(sheet.SheetXOffset), float(getattr(sheet, 'SheetYOffset', 0.0))
    usable = box(x, y, x + float(sheet.SheetWidth), y + float(sheet.SheetHeight)).buffer(0.2)
    shapes = [_sagoma(p) for p in parts]
    found = [f"{p.Label} esce dal foglio" for p, g in zip(parts, shapes) if not usable.contains(g)]
    if shapes:
        tree = STRtree(shapes)
        for i, g in enumerate(shapes):
            for j in tree.query(g):
                if j > i and g.intersection(shapes[j]).area > 0.5:
                    found.append(f"{parts[i].Label} si sovrappone a {parts[j].Label}")
    return found
