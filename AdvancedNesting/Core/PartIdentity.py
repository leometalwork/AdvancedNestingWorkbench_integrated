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
        key = "file:" + hashlib.sha1(text.encode("utf-8")).hexdigest()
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


def keys_for_labels(doc, labels):
    wanted = set(labels)
    return [part_key(o) for o in doc.Objects
            if hasattr(o, "PartType") and o.Label in wanted]


def reset_layout(doc, gap=20.0):
    """Rimuove le copie generate e dispone i pezzi in griglia senza sovrapporli."""
    from FreeCAD import Placement, Vector, Rotation
    for o in [o for o in doc.Objects if getattr(o, "NestCopy", False)]:
        doc.removeObject(o.Name)
    parts = [o for o in doc.Objects if hasattr(o, "PartType")]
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


# ── Stato dei pezzi nella lista (funzioni pure, provabili senza FreeCAD) ─────
def part_state(key, attivi, tagliati, unplaced, attesa, piazzati):
    """Stato di un tipo di pezzo nella lista pezzi.

    attivi    {chiave: copie ancora da tagliare}   (copie non escluse)
    tagliati  {chiave: pezzi gia' tagliati}         (registro CutCount)
    unplaced  chiavi non piazzate dal motore
    attesa    chiavi piazzate su un foglio che non e' in magazzino
    piazzati  chiavi con almeno una copia piazzata su un foglio
    """
    if attivi.get(key, 0) == 0:
        return "tagliato" if tagliati.get(key) else "escluso"
    if key in unplaced:
        return "da_tagliare"
    if key in attesa:
        return "attesa"
    return "piazzato" if key in piazzati else "neutro"


def in_filter(filtro, key, attivi, tagliati):
    """True se il tipo di pezzo va mostrato con il filtro scelto."""
    if filtro == "tagliati":
        return bool(tagliati.get(key))
    if filtro == "da_tagliare":
        return attivi.get(key, 0) > 0
    return True

