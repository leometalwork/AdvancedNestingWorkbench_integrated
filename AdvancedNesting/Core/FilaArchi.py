# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""Archi uguali incastrati uno nell'altro in un'unica fila orizzontale."""
import math

import FreeCAD
from shapely.affinity import translate
from shapely.geometry import Polygon

from AdvancedNesting.Core.DeepNestEngine import extract_outer_polygon
from AdvancedNesting.Core.PartIdentity import part_key

MIN_PEZZI = 3


def _passo(points, width, gap):
    """Passo minimo in X al quale le copie non si toccano, oppure None."""
    base = Polygon(points).buffer(0)
    # margine per la discretizzazione delle curve
    free = lambda dx: all(base.distance(translate(base, k * dx)) >= gap + 0.1
                          for k in range(1, int(width // dx) + 2))
    step = max(width / 200.0, 1.0)
    dx = step
    while dx < width:
        if free(dx):
            low = dx - step
            for _ in range(12):
                mid = (low + dx) / 2.0
                low, dx = (low, mid) if mid > 0 and free(mid) else (mid, dx)
            return dx
        dx += step
    return None


def famiglie(engine, parts):
    """[(pezzi, angolo, larghezza, altezza, passo)] per i gruppi da mettere in fila."""
    cached = getattr(engine, "_famiglie", None)
    if cached is not None:
        return cached
    groups = {}
    for part in parts:
        groups.setdefault(part_key(part), []).append(part)
    result = []
    for group in groups.values():
        if len(group) < MIN_PEZZI:
            continue
        shape = group[0].Shape
        best = None
        for angle in engine._angles_for(group[0]):
            points = [(x, y) for x, y in extract_outer_polygon(shape, angle)]
            if len(points) < 8:
                continue
            xs, ys = [p[0] for p in points], [p[1] for p in points]
            w, h = engine._bbox(group[0], angle)
            # solo pezzi concavi (archi): area piccola rispetto all'ingombro
            if not w or Polygon(points).buffer(0).area > 0.6 * w * h:
                break
            step = _passo(points, max(xs) - min(xs), engine._gap_for(group[0]))
            if step and step <= 0.6 * w and (best is None or step < best[3]):
                best = (angle, w, h, step)
        if best:
            result.append((group,) + best)
    engine._famiglie = result
    return result


def piazza_fila(engine, sheets, parts):
    """Mette le file sul primo foglio. Ritorna i pezzi piazzati."""
    if not sheets or any(sheets[0]['rects']):
        return []   # foglio sagomato o già occupato: decide il nesting normale
    sheet = sheets[0]
    width, height = engine._sheet_size(sheet)
    border = engine.border_margin
    y, placed = border, []
    for group, angle, w, h, step in famiglie(engine, parts):
        if w > width - 2 * border or y + h > height - border:
            continue
        count = min(len(group), int(math.floor((width - 2 * border - w) / step)) + 1)
        for i, part in enumerate(group[:count]):
            cx, cy = sheet['x_off'] + border + i * step + w / 2.0, sheet['y_off'] + y + h / 2.0
            engine._place_part(part, cx, cy, angle, sheet_label=sheet.get('label'))
            sheet['rects'].append(engine._make_placed_entry(part, cx, cy, w, h, angle))
            placed.append(part)
        FreeCAD.Console.PrintMessage(
            f"  [FILA] {count} × {group[0].Label}: passo {step:.1f} mm, angolo {angle}°\n")
        y += h + engine._gap_for(group[0])
    return placed
