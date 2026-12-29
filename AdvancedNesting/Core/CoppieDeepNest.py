# SPDX-License-Identifier: MIT
"""
Incastro a coppie per DeepNest (opzione).

Per ogni forma senza fori si cerca come unire due copie (a 180° o una dentro
l'altra). Se la coppia rende almeno il 12% più del pezzo solo, DeepNest la
piazza come un pezzo unico; alla fine le due parti tornano separate.
"""
import FreeCAD
import Part
from FreeCAD import Placement, Rotation, Vector
from shapely.affinity import rotate, translate
from shapely.geometry import Polygon
from shapely.ops import unary_union

from AdvancedNesting.Core.PartIdentity import part_key
from AdvancedNesting.Core.TrueShapeNest import DEFLESSIONE, problemi
from AdvancedNesting.Core.Unificato import Motore, GUADAGNO_BLOCCO, VERSI


def _area_ingombro(a, b):
    x0, y0, x1, y1 = unary_union([a, b]).bounds
    return (x1 - x0) * (y1 - y0)


def _stringi(a, b, gap):
    """Il raster è prudente: avvicina b ad a finché il gap è quello chiesto."""
    total_x = total_y = 0.0
    step = 4.0
    while step > 0.004:
        moved = False
        for dx, dy in ((-step, 0), (step, 0), (0, -step), (0, step)):
            c = translate(b, dx, dy)
            if a.distance(c) >= gap - 1e-6 and _area_ingombro(a, c) < _area_ingombro(a, b) - 1e-6:
                b, total_x, total_y, moved = c, total_x + dx, total_y + dy, True
        if not moved:
            step /= 2
    return b, total_x, total_y


def _coppia(motore, first, second, res):
    """(contorno, trasformazioni dei due pezzi, resa) oppure None."""
    rings = motore.singolo(first).rings
    if len(rings) != 1:         # con fori: DeepNest li deve poter riempire
        return None
    found = motore.blocco(first, second, res)
    if found is None:
        return None
    unit = found[0]
    single = Polygon(rings[0]).buffer(0)
    (_, a0, ax, ay), (_, b0, bx, by) = unit.members
    pa = translate(rotate(single, a0, origin=(0, 0)), ax, ay)
    pb = translate(rotate(single, b0, origin=(0, 0)), bx, by)
    gap = unit.gap
    pb, dx, dy = _stringi(pa, pb, gap)
    bx, by = bx + dx, by + dy

    x0, y0, x1, y1 = single.bounds
    gain = 2 * single.area / _area_ingombro(pa, pb) / (single.area / ((x1 - x0) * (y1 - y0)))
    if gain < GUADAGNO_BLOCCO:
        return None
    both = unary_union([pa, pb])
    reach = pa.distance(pb) / 2 + 0.05
    outline = unary_union([both.buffer(reach, join_style=2).buffer(-reach, join_style=2), both])
    if any(len(e.Vertexes) and type(e.Curve).__name__ != 'Line' for e in first.Shape.Edges):
        outline = outline.buffer(DEFLESSIONE, join_style=2)     # le corde stanno dentro le curve
    if outline.geom_type != 'Polygon':
        return None
    outline = Polygon(outline.exterior).simplify(0.01)
    ox, oy = outline.bounds[0], outline.bounds[1]
    points = [(x - ox, y - oy) for x, y in outline.exterior.coords]
    moves = [(a0, ax - ox, ay - oy), (b0, bx - ox, by - oy)]
    return points, moves, gain


def _proxy(doc, points, part, key, number):
    obj = doc.addObject("Part::Feature", "Coppia")
    obj.Label = "%s (coppia %d)" % (part.Label, number)
    obj.Shape = Part.Face(Part.makePolygon([Vector(x, y, 0) for x, y in points]))
    for name, value in (("PartType", "coppia"), ("NestSheetName", ""), ("PartID", key)):
        obj.addProperty("App::PropertyString", name, "Nesting", "")
        setattr(obj, name, value)
    if hasattr(part, "Rotatable"):
        obj.addProperty("App::PropertyBool", "Rotatable", "Nesting", "")
        obj.Rotatable = part.Rotatable
    return obj


def pack(engine, run):
    """`run()` è DeepNest; qui si preparano e poi si sciolgono le coppie."""
    doc = FreeCAD.ActiveDocument
    originals = list(engine.parts)
    saved_gaps = dict(engine.per_piece_gaps)
    for part in originals:
        part.Placement = Placement()
    engine._choose_first_sheet()
    motore = Motore(engine)
    res = max(1.0, max(engine.sw, engine.sh) / 1600.0)

    groups = {}
    for part in originals:
        groups.setdefault((part_key(part), engine._gap_for(part)), []).append(part)

    units, proxies = [], {}
    try:
        for index, ((key, gap), group) in enumerate(groups.items()):
            engine._tick(index, len(groups), "Incastro a coppie: %s" % group[0].Label)
            found = _coppia(motore, group[0], group[1], res) if len(group) > 1 else None
            if found is None:
                units += group
                continue
            points, moves, gain = found
            FreeCAD.Console.PrintMessage(
                "  [COPPIE] %s: %d coppie (rotazione %d°, resa +%d%%)\n"
                % (group[0].Label, len(group) // 2, moves[1][0], round((gain - 1) * 100)))
            for i in range(0, len(group) - 1, 2):
                proxy = _proxy(doc, points, group[i], "coppia-" + key, i // 2 + 1)
                verso = getattr(engine, "pair_orientation", None)
                if verso is not None:
                    proxy.addProperty("App::PropertyString", "FixedAngles", "Nesting", "")
                    proxy.FixedAngles = ",".join(str(a) for a in VERSI[verso])
                proxies[proxy.Name] = (proxy, group[i:i + 2], moves)
                units.append(proxy)
                if abs(gap - engine.gap_between) > 1e-9:
                    engine.per_piece_gaps[part_key(proxy)] = gap
            units += group[len(group) - len(group) % 2:]

        engine.parts = units
        run()

        placed = []
        for unit in units:
            sheet = getattr(unit, "NestSheetName", "")
            if unit.Name not in proxies:
                if sheet:
                    placed.append(unit)
                continue
            proxy, members, moves = proxies[unit.Name]
            for part, (angle, x, y) in zip(members, moves):
                local = Placement(Vector(x, y, 0), Rotation(Vector(0, 0, 1), angle))
                part.Placement = proxy.Placement.multiply(local) if sheet else Placement()
                if not hasattr(part, "NestSheetName"):
                    part.addProperty("App::PropertyString", "NestSheetName", "Nesting", "")
                part.NestSheetName = sheet
                if sheet:
                    placed.append(part)
    finally:
        engine.parts = originals
        engine.per_piece_gaps.clear()
        engine.per_piece_gaps.update(saved_gaps)
        for proxy, _, _ in proxies.values():
            doc.removeObject(proxy.Name)

    left = [p for p in originals if not getattr(p, "NestSheetName", "")]
    engine.statistics["parts_placed"] = len(placed)
    engine.statistics["parts_failed"] = len(left)
    engine.statistics["unplaced_labels"] = [p.Label for p in left]
    engine._calc_stats(placed, engine.statistics.get("sheets_used", 1))

    for sheet in [o for o in doc.Objects if getattr(o, "SheetType", "") == "CuttingSheet"]:
        difetti = problemi(doc, sheet, [p for p in placed if p.NestSheetName == sheet.Label])
        if difetti:
            FreeCAD.Console.PrintError("  [COPPIE] %s: %s\n" % (sheet.Label, difetti[:3]))
    return placed
