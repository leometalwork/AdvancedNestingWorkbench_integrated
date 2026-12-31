# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""Identità dei pezzi tramite proprietà, mai tramite il nome."""
import hashlib
import uuid


def _prop(obj, kind, name, value):
    if not hasattr(obj, name):
        obj.addProperty(kind, name, "Nesting", "")
    setattr(obj, name, value)


def part_key(obj):
    """Stesso valore per tutte le copie dello stesso pezzo.

    Per i pezzi importati dipende dal file e dalla geometria (non dal nome
    dell'oggetto): vale anche per importazioni ripetute e documenti già salvati.
    """
    key = getattr(obj, "PartID", "")
    source = getattr(obj, "SourceFile", "")
    if source and not key.startswith("file:"):
        text = "%s|%.1f|%.1f" % (source, obj.Shape.Area, obj.Shape.Length)
        if getattr(obj, "DXFPiece", 0):
            text += "|%d" % obj.DXFPiece
        key = "file:" + hashlib.sha1(text.encode("utf-8"), usedforsecurity=False).hexdigest()
        _prop(obj, "App::PropertyString", "PartID", key)
    elif not key:
        key = uuid.uuid4().hex
        _prop(obj, "App::PropertyString", "PartID", key)
    return key


def share_identity(src, dst):
    _prop(dst, "App::PropertyString", "PartID", part_key(src))


def add_cut(obj, count):
    """Registro dei pezzi già tagliati, salvato nel documento."""
    _prop(obj, "App::PropertyInteger", "CutCount", getattr(obj, "CutCount", 0) + count)


def set_excluded(obj, value):
    _prop(obj, "App::PropertyBool", "NestExcluded", bool(value))


def active_parts(doc):
    return [o for o in doc.Objects
            if hasattr(o, "PartType") and not getattr(o, "NestExcluded", False)]


GRIGIO = (0.82, 0.82, 0.82, 1.0)
BLU_FOGLIO = (0.0, 0.5, 1.0, 1.0)


def is_cut(obj):
    """Pezzo tagliato, ancora visibile in grigio sul suo foglio."""
    return bool(getattr(obj, "CutDone", False))


def _colora(obj, shape, line):
    view = getattr(obj, "ViewObject", None)
    if view is None:
        return
    for name, value in (("ShapeColor", shape), ("LineColor", line), ("PointColor", line)):
        if value is not None and hasattr(view, name):
            setattr(view, name, value)


def mark_cut(obj):
    """Solo dati (annullabili con la transazione): i colori sono in paint_cut."""
    view = getattr(obj, "ViewObject", None)
    if view is not None and hasattr(view, "ShapeColor"):
        _prop(obj, "App::PropertyColor", "CutColor", view.ShapeColor)
        _prop(obj, "App::PropertyColor", "CutLineColor", view.LineColor)
    add_cut(obj, 1)
    set_excluded(obj, True)
    _prop(obj, "App::PropertyBool", "CutDone", True)


def mark_sheet_cut(sheet):
    if not hasattr(sheet, "SheetCut"):
        sheet.addProperty("App::PropertyBool", "SheetCut", "Taglio", "Foglio già tagliato")
    sheet.SheetCut = True


def paint_cut(objs):
    for obj in objs:
        _colora(obj, GRIGIO, GRIGIO)


def purge_cut(doc):
    """Prima di un nuovo nest: toglie pezzi e segni dei tagli precedenti.

    Il conteggio dei tagliati resta su un solo oggetto per tipo di pezzo.
    """
    groups = {}
    for o in doc.Objects:
        if hasattr(o, "PartType"):
            groups.setdefault(part_key(o), []).append(o)
    for group in groups.values():
        cut = [o for o in group if is_cut(o)]
        if not cut:
            continue
        alive = [o for o in group if not is_cut(o)]
        keeper = alive[0] if alive else cut[0]
        total = sum(getattr(o, "CutCount", 0) for o in group)
        label = group[0].Label
        for o in group:
            if getattr(o, "CutCount", 0):
                o.CutCount = 0
        _prop(keeper, "App::PropertyInteger", "CutCount", total)
        if not alive:       # tutto tagliato: resta un esemplare nascosto, per la lista
            keeper.CutDone = False
            keeper.NestSheetName = ""
            _colora(keeper, getattr(keeper, "CutColor", None),
                    getattr(keeper, "CutLineColor", None))
            if getattr(keeper, "ViewObject", None) is not None:
                keeper.ViewObject.Visibility = False
        for o in cut:
            if o != keeper:
                doc.removeObject(o.Name)
        if keeper.Label != label:
            keeper.Label = label
    for o in doc.Objects:
        if getattr(o, "SheetCut", False):
            o.SheetCut = False
            _colora(o, None, BLU_FOGLIO)


def summary(doc):
    """Riepilogo pezzi, ricavato solo dal documento (vale anche dopo la riapertura)."""
    parts = [o for o in doc.Objects if hasattr(o, "PartType")]
    active = active_parts(doc)
    cut = sum(getattr(o, "CutCount", 0) for o in parts)
    waiting = sum(1 for o in active if getattr(o, "NestSheetName", ""))
    return {"richiesti": cut + len(active), "tagliati": cut, "attesa": waiting,
            "non_piazzati": len(active) - waiting, "rimasti": len(active)}


def keys_for_labels(doc, labels):
    wanted = set(labels)
    return [part_key(o) for o in doc.Objects
            if hasattr(o, "PartType") and o.Label in wanted]


def reset_layout(doc, gap=20.0):
    """Rimuove le copie generate e dispone i pezzi in griglia senza sovrapporli."""
    from FreeCAD import Placement, Vector, Rotation
    purge_cut(doc)
    for o in [o for o in doc.Objects if getattr(o, "NestCopy", False)]:
        doc.removeObject(o.Name)
    parts = [o for o in doc.Objects if hasattr(o, "PartType")
             and not (getattr(o, "NestExcluded", False) and getattr(o, "CutCount", 0))]
    for part in parts:
        if getattr(part, "NestSheetName", ""):
            part.NestSheetName = ""
    x = y = row_h = 0.0
    for i, part in enumerate(parts):
        part.Placement = Placement(Vector(0, 0, 0), Rotation(0, 0, 0))
        bb = part.Shape.BoundBox
        if i and i % 5 == 0:
            x, y, row_h = 0.0, y + row_h + gap, 0.0
        part.Placement = Placement(Vector(x - bb.XMin, y - bb.YMin, 0), Rotation(0, 0, 0))
        x += bb.XLength + gap
        row_h = max(row_h, bb.YLength)
    doc.recompute()
    return len(parts)


def find_overlaps(doc, tolerance=0.5):
    """Coppie di pezzi piazzati sullo stesso foglio con aree sovrapposte (mm²)."""
    placed = [o for o in active_parts(doc) if getattr(o, "NestSheetName", "")]
    boxes = [o.Shape.BoundBox for o in placed]
    found = []
    for i, a in enumerate(placed):
        for j in range(i + 1, len(placed)):
            b, p, q = placed[j], boxes[i], boxes[j]
            if (a.NestSheetName != b.NestSheetName
                    or p.XMax <= q.XMin or q.XMax <= p.XMin
                    or p.YMax <= q.YMin or q.YMax <= p.YMin):
                continue
            area = sum(f.common(g).Area for f in a.Shape.Faces for g in b.Shape.Faces)
            if area > tolerance:
                found.append((a.Label, b.Label, area))
    return found


def report_overlaps(doc):
    import FreeCAD
    found = find_overlaps(doc)
    for a, b, area in found:
        FreeCAD.Console.PrintError(f"[Nesting] SOVRAPPOSIZIONE {a} / {b}: {area:.1f} mm2\n")
    if found:
        try:
            from AdvancedNesting.qt_compat import QtWidgets
            QtWidgets.QMessageBox.warning(
                None, "Pezzi sovrapposti",
                f"{len(found)} coppie di pezzi si sovrappongono. Non tagliare questo nesting: "
                "vedi la vista Report.")
        except Exception:
            pass
    return found
