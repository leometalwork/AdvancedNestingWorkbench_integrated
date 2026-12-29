# SPDX-License-Identifier: MIT
"""
Motore unificato sulla sagoma reale.

1. Blocchi: due pezzi uguali (testa-coda o incastrati uno nell'altro) vengono
   uniti se insieme occupano meglio del pezzo singolo.
2. Posa: ogni blocco o pezzo va prima dentro un foro, altrimenti nel primo
   posto libero secondo la direzione scelta.
3. Più tentativi (ordine e blocchi diversi) entro un tempo massimo: si tiene
   il migliore. Il documento viene toccato solo alla fine.
"""
import math
import time

import numpy as np
import FreeCAD
from FreeCAD import Placement, Rotation, Vector
import shapely

from AdvancedNesting.Core.PartIdentity import part_key
from AdvancedNesting.Core.SheetSelector import scegli_foglio
from AdvancedNesting.Core.SheetShape import poligono
from AdvancedNesting.Core.TrueShapeNest import (
    Foglio, Forma, _anelli, _sovrapposizioni, problemi)

TEMPO_MASSIMO = 60.0    # s: oltre non si inizia un altro tentativo
GUADAGNO_BLOCCO = 1.12  # un blocco deve rendere almeno il 12% più del pezzo solo
VERSI = {0: (0, 180), 45: (45, 225), 90: (90, 270)}   # orientamento delle coppie


def _ruota(x, y, angle):
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return x * c - y * s, x * s + y * c


class Unita:
    """Uno o due pezzi che si posano insieme."""

    def __init__(self, key, members, rings, gap):
        self.key, self.members, self.rings, self.gap = key, members, rings, gap
        self.part = members[0][0]


def _solidita(forma):
    return forma.area / (forma.w * forma.h) if forma.w and forma.h else 1.0


def _coppia(a, b, res):
    """Posizione di b rispetto ad a con l'ingombro comune più piccolo."""
    hit = _sovrapposizioni(a.pieno, b.largo) > 0.5
    dr = np.arange(hit.shape[0]) - (b.rows - 1)
    dc = np.arange(hit.shape[1]) - (b.cols - 1)
    bx = dc * res + b.pad - a.pad
    by = dr * res + b.pad - a.pad
    width = np.maximum(a.w, bx + b.w) - np.minimum(0.0, bx)
    height = np.maximum(a.h, by + b.h) - np.minimum(0.0, by)
    area = np.where(hit, np.inf, height[:, None] * width[None, :])
    r, c = np.unravel_index(int(area.argmin()), area.shape)
    if not np.isfinite(area[r, c]):
        return None
    return float(area[r, c]), float(bx[c]), float(by[r]), float(width[c]), float(height[r])


class Motore:
    def __init__(self, engine):
        self.e = engine
        self.border = float(engine.border_margin)
        self.gap = float(engine.gap_between)
        gaps = [engine._gap_for(p) for p in engine.parts] + [self.gap]
        self.max_gap = max(gaps)
        self.custom = max(gaps) - min(gaps) > 1e-9
        self.anelli, self.forme, self.size_options = {}, {}, {}
        self.by_column = engine.scan_direction == 'horizontal'
        self.ultimo_tick = 0.0
        self.verso = None           # None = scelto coppia per coppia

    def forma(self, unit, angle, res):
        key = (unit.key, angle, res)
        if key not in self.forme:
            self.forme[key] = Forma(unit.rings, angle, unit.gap, self.border, res, self.max_gap)
        return key, self.forme[key]

    def singolo(self, part):
        k = part_key(part)
        if k not in self.anelli:
            self.anelli[k] = _anelli(part)
        g = self.e._gap_for(part)
        return Unita((k, g), [(part, 0, 0.0, 0.0)], self.anelli[k], g)

    def blocco(self, a, b, res):
        """Miglior modo di unire due pezzi uguali, oppure None."""
        ua, ub = self.singolo(a), self.singolo(b)
        fa = self.forma(ua, 0, res)[1]
        angles = self.e._angles_for(a)
        best = None
        for angle in (180, 0):
            if angle not in angles:
                continue
            fb = self.forma(ub, angle, res)[1]
            found = _coppia(fa, fb, res)
            if found and (best is None or found[0] < best[0][0]):
                best = (found, angle, fb)
        if best is None:
            return None
        (area, bx, by, w, h), angle, fb = best
        gain = 2 * fa.area / area / _solidita(fa)
        if gain < GUADAGNO_BLOCCO:
            return None
        if max(w, h) > max(self.e.sw, self.e.sh) - 2 * self.border or \
                min(w, h) > min(self.e.sw, self.e.sh) - 2 * self.border:
            return None
        ta = (-fa.minx, -fa.miny)
        tb = (bx - fb.minx, by - fb.miny)
        rings = []
        for turn, (tx, ty) in ((0, ta), (angle, tb)):
            for ring in ua.rings:
                rings.append([(x + tx, y + ty) for x, y in (_ruota(*p, turn) for p in ring)])
        key = ("coppia",) + ua.key
        return Unita(key, [(a, 0) + ta, (b, angle) + tb], rings, ua.gap), gain

    def unita(self, parts, blocchi, res):
        groups = {}
        for p in parts:
            groups.setdefault((part_key(p), self.e._gap_for(p)), []).append(p)
        units, found = [], []
        for group in groups.values():
            made = self.blocco(group[0], group[1], res) if blocchi and len(group) > 1 else None
            if made is None:
                units += [self.singolo(p) for p in group]
                continue
            unit, gain = made
            found.append((group[0].Label, unit.members[1][1], gain))
            for i in range(0, len(group) - 1, 2):
                units.append(Unita(unit.key, [(group[i],) + unit.members[0][1:],
                                              (group[i + 1],) + unit.members[1][1:]],
                                   unit.rings, unit.gap))
            if len(group) % 2:
                units.append(self.singolo(group[-1]))
        return units, found

    # ── un tentativo completo, solo in memoria ──────────────────────────────

    def nuovo_foglio(self, sheets, remaining):
        e = self.e
        size, stock = (e.sw, e.sh), e._first_stock
        if sheets:
            options = []
            for unit in remaining:
                for member in unit.members:
                    p = member[0]
                    if p.Name not in self.size_options:
                        self.size_options[p.Name] = e._size_options(p)
                    options.append(self.size_options[p.Name])
            choice = scegli_foglio(options, e._stock, sheets, e._plan, (e.sw, e.sh),
                                   self.border, self.gap, e.sheet_choice)
            if choice is None:
                return None
            size, stock = (choice[0], choice[1]), choice[2]
        w, h = size
        res = max(1.0, max(w, h) / 1600.0)
        info = {'width': w, 'height': h, 'stock': stock, 'rects': [],
                'x_off': 0.0, 'y_off': 0.0,
                'stock_id': stock['id'] if stock else ('' if sheets else e._first_stock_id)}
        foglio = Foglio(info, res, self.border)
        if stock and stock.get('contorno'):
            usable = poligono(stock['contorno'], stock.get('fori')).buffer(
                -max(0.0, self.border - self.gap))
            xs = (np.arange(int(math.ceil(w / res))) + 0.5) * res
            ys = (np.arange(int(math.ceil(h / res))) + 0.5) * res
            foglio.items.append((0, 0, ~shapely.contains_xy(usable, *np.meshgrid(xs, ys)),
                                 None, None))
        return foglio

    def prova(self, foglio, unit):
        best = None
        angles = self.e._angles_for(unit.part)
        if self.verso is not None and len(unit.members) > 1:
            angles = VERSI[self.verso]
        for angle in angles:
            key, f = self.forma(unit, angle, foglio.res)
            found = foglio.cerca(key, f, self.custom, self.by_column)
            if found is None:
                continue
            rows, cols, r0, c0, in_hole = found
            row, col = int(rows[0] + r0), int(cols[0] + c0)
            x, y = col * foglio.res + f.pad, row * foglio.res + f.pad
            far, near = (x + f.w, y) if self.by_column else (y + f.h, x)
            score = (not in_hole, round(far, 1), round(near, 1))
            if best is None or score < best[0]:
                best = (score, angle, f, row, col)
        return best

    def tentativo(self, units, order, label):
        measure = {
            'area': lambda f: f.area,
            'lato': lambda f: max(f.w, f.h),
            'altezza': lambda f: min(f.w, f.h),
        }[order]
        res = max(1.0, max(self.e.sw, self.e.sh) / 1600.0)
        queue = sorted(units, key=lambda u: (-measure(self.forma(u, 0, res)[1]), str(u.key)))
        fogli, sheets, placed, unplaced, dead = [], [], [], [], set()
        total, n = len(queue), 0
        while n < len(queue):
            unit = queue[n]
            n += 1
            if time.time() - self.ultimo_tick > 0.2:    # ridisegnare costa; Stop resta pronto
                self.e._tick(n, len(queue), f"{label}: {n}/{len(queue)}")
                self.ultimo_tick = time.time()
            best = target = None
            for i, foglio in enumerate(fogli):
                if (i, unit.key) in dead:
                    continue
                found = self.prova(foglio, unit)
                if found is None:
                    dead.add((i, unit.key))
                elif best is None or (not found[0][0] and best[0][0]):
                    best, target = found, i
            if best is None:
                new = self.nuovo_foglio(sheets, queue[n - 1:])
                found = self.prova(new, unit) if new else None
                if found:
                    fogli.append(new)
                    sheets.append(new.info)
                    best, target = found, len(fogli) - 1
            if best is None:
                if len(unit.members) > 1:       # il blocco non entra: pezzi sciolti
                    queue[n:n] = [self.singolo(m[0]) for m in unit.members]
                else:
                    unplaced.append(unit.part)
                continue
            _, angle, f, row, col = best
            foglio = fogli[target]
            foglio.items.append((row, col, f.pieno, f.largo, f.fori))
            placed.append((unit, target, angle, f, row, col))
        return placed, unplaced, fogli

    def voto(self, result):
        placed, unplaced, fogli = result
        last = len(fogli) - 1
        extent = 0.0
        for unit, i, _, f, row, col in placed:
            if i == last:
                res = fogli[i].res
                far = col * res + f.pad + f.w if self.by_column else row * res + f.pad + f.h
                extent = max(extent, far)
        area = sum(f.W * f.H for f in fogli)
        return (len(unplaced), round(area), len(fogli), round(extent / 10.0),
                round(self.gradini(result)), round(extent))

    def gradini(self, result):
        """Irregolarità del fronte sull'ultimo foglio (mm di salti), 0 = piatto."""
        placed, _, fogli = result
        if not fogli:
            return 0.0
        last, foglio = len(fogli) - 1, fogli[-1]
        res = foglio.res
        cross = foglio.H if self.by_column else foglio.W
        profile = np.zeros(int(math.ceil((cross - 2 * self.border) / res)) + 1)
        for _, i, _, f, row, col in placed:
            if i != last:
                continue
            y, x = row * res + f.pad, col * res + f.pad
            start, size, far = (y, f.h, x + f.w) if self.by_column else (x, f.w, y + f.h)
            a = max(0, int((start - self.border) / res))
            b = max(a + 1, int((start + size - self.border) / res))
            profile[a:b] = np.maximum(profile[a:b], far)
        return float(np.abs(np.diff(profile)).sum())


def pack(engine):
    doc = FreeCAD.ActiveDocument
    if not engine.parts:
        engine.statistics['unplaced_labels'] = []
        return []
    for part in engine.parts:
        part.Placement = Placement()
    engine._choose_first_sheet()
    motore = Motore(engine)
    res = max(1.0, max(engine.sw, engine.sh) / 1600.0)

    varianti = {}
    varianti[False] = motore.unita(engine.parts, False, res)
    varianti[True] = motore.unita(engine.parts, True, res)
    blocchi = varianti[True][1] if getattr(engine, 'pair_interlock', True) else []
    for label, angle, gain in blocchi:
        FreeCAD.Console.PrintMessage(
            f"  [Unificato] blocco a coppie per {label} (rotazione {angle}°, resa +{(gain - 1) * 100:.0f}%)\n")
    scelto = getattr(engine, 'pair_orientation', None)
    if not blocchi:
        modi = [(False, None)]
    elif scelto is not None:            # verso chiesto dall'utente
        modi = [(True, scelto)]
    else:
        modi = [(True, None), (True, 0), (True, 90), (True, 45), (False, None)]
        if 45 not in engine.rotation_angles:
            modi.remove((True, 45))
    piano = [(c, v, o) for o in ('area', 'lato', 'altezza') for c, v in modi]

    best, best_score, start, longest = None, None, time.time(), 0.0
    for n, (coppie, verso, ordine) in enumerate(piano):
        if best and time.time() - start + longest > TEMPO_MASSIMO:
            break
        t = time.time()
        name = f"ordine per {ordine}"
        if coppie:
            name += f", coppie {'miste' if verso is None else str(verso) + '°'}"
        motore.verso = verso
        result = motore.tentativo(varianti[coppie][0], ordine, f"Tentativo {n + 1} ({name})")
        longest = max(longest, time.time() - t)
        score = motore.voto(result)
        FreeCAD.Console.PrintMessage(
            f"  [Unificato] tentativo {n + 1}, {name}: {score[2]} fogli, "
            f"{score[0]} non piazzati, ultimo foglio fino a {score[5]} mm ({time.time() - t:.0f} s)\n")
        if best is None or score < best_score:
            best, best_score, winner = result, score, name
    FreeCAD.Console.PrintMessage(f"  [Unificato] scelto: {winner}\n")
    return _applica(engine, doc, best)


def _applica(engine, doc, result):
    placed, unplaced, fogli = result
    sheets = []
    for number, foglio in enumerate(fogli, 1):
        info = foglio.info
        info['x_off'], info['y_off'] = engine._next_origin(sheets)
        obj = engine._make_sheet(doc, number, info['x_off'], info['y_off'],
                                 size=(info['width'], info['height']), stock=info['stock'])
        info['label'], info['sheet_obj'] = obj.Label, obj
        sheets.append(info)

    done = []
    for unit, i, angle, f, row, col in placed:
        info, res = sheets[i], fogli[i].res
        x = info['x_off'] + col * res + f.pad - f.minx
        y = info['y_off'] + row * res + f.pad - f.miny
        for part, turn, tx, ty in unit.members:
            rx, ry = _ruota(tx, ty, angle)
            part.Placement = Placement(Vector(x + rx, y + ry, 0),
                                       Rotation(Vector(0, 0, 1), (angle + turn) % 360))
            if not hasattr(part, 'NestSheetName'):
                part.addProperty('App::PropertyString', 'NestSheetName', 'Nesting', '')
            part.NestSheetName = info['label']
            done.append(part)

    x = 0.0
    for part in unplaced:           # fuori dai fogli, sotto
        if not hasattr(part, 'NestSheetName'):
            part.addProperty('App::PropertyString', 'NestSheetName', 'Nesting', '')
        part.NestSheetName = ''
        box = part.Shape.BoundBox
        part.Placement = Placement(Vector(x - box.XMin, -box.YMax - 50, 0), Rotation())
        x += box.XLength + 10

    for info in sheets:
        difetti = problemi(doc, info['sheet_obj'],
                           [p for p in done if p.NestSheetName == info['label']])
        if difetti:
            FreeCAD.Console.PrintError(f"  [Unificato] {info['label']}: {difetti[:3]}\n")

    engine._shared_sheets = engine._last_sheets = engine._stat_sheets = sheets
    engine.statistics['parts_placed'] = len(done)
    engine.statistics['parts_failed'] = len(unplaced)
    engine.statistics['unplaced_labels'] = [p.Label for p in unplaced]
    engine.statistics['sheets_used'] = max(1, len(sheets))
    engine._calc_stats(done, max(1, len(sheets)))
    return done
