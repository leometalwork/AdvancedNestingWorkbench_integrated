# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
ExportCommands.py  -  v3.1 (corretto)
====================================
Esportazione DXF per Advanced Nesting Workbench.

Questa versione introduce:
 - logging più robusto (stampa traceback nella Console di FreeCAD)
 - controllo dell'esistenza del file dopo ogni export e fallback esplicito
 - tentativo di ricostruzione wire dagli edges (approssimazione curve)
 - miglior gestione dei casi in cui Draft.importDXF o importDXF non scrivono il file
 - preserva il percorso preferito: Draft -> Sketch -> importDXF
"""

import FreeCAD
import FreeCADGui as Gui
import os
import sys
import math
import traceback
import shutil
import tempfile
from datetime import datetime

from AdvancedNesting.Core import Undo


from AdvancedNesting.qt_compat import (
    Qt, QApplication,
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QLineEdit, QComboBox,
    QListWidget, QListWidgetItem, QCheckBox,
    QGroupBox, QFileDialog, QMessageBox,
    QFrame, QSpinBox,
)

STYLE = """
QDialog, QWidget {
    background: #1e1e2e; color: #cdd6f4;
    font-family: 'Segoe UI', 'Ubuntu', sans-serif; font-size: 12px;
}
QGroupBox {
    border: 1px solid #45475a; border-radius: 6px;
    margin-top: 10px; padding-top: 8px;
    font-weight: bold; color: #89b4fa;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 6px; }
QPushButton {
    background: #313244; color: #cdd6f4;
    border: 1px solid #45475a; border-radius: 5px;
    padding: 5px 14px; min-height: 28px;
}
QPushButton:hover  { background: #45475a; border-color: #89b4fa; color: #89b4fa; }
QPushButton#btnOk {
    background: #1e66f5; color: #fff;
    border: none; font-weight: bold; min-height: 34px;
}
QPushButton#btnOk:hover { background: #4d88f7; }
QLineEdit, QComboBox {
    background: #313244; color: #cdd6f4;
    border: 1px solid #45475a; border-radius: 4px;
    padding: 4px 8px; min-height: 24px;
}
QLineEdit:focus, QComboBox:focus { border-color: #89b4fa; }
QListWidget {
    background: #181825; border: 1px solid #45475a;
    border-radius: 4px; color: #cdd6f4;
}
QListWidget::item { padding: 6px 8px; }
QListWidget::item:selected { background: #1e66f5; color: #fff; }
QListWidget::item:hover    { background: #313244; }
QCheckBox { color: #cdd6f4; spacing: 6px; }
QCheckBox::indicator {
    width: 14px; height: 14px; border-radius: 3px;
    border: 1px solid #45475a; background: #313244;
}
QCheckBox::indicator:checked { background: #1e66f5; border-color: #1e66f5; }
QFrame#sep { background: #313244; max-height: 1px; }
"""

# ----------------------------
# HELPERS: diagnostica e wire-repair
# ----------------------------
def _log_exc(prefix=""):
    FreeCAD.Console.PrintError(f"{prefix}{traceback.format_exc()}\n")

def _approximate_edge_as_lines(edge, steps=16):
    pts = []
    try:
        t0, t1 = edge.FirstParameter, edge.LastParameter
        for i in range(steps + 1):
            t = t0 + (t1 - t0) * i / steps
            p = edge.valueAt(t)
            pts.append(p)
    except Exception:
        try:
            a = edge.Vertexes[0].Point
            b = edge.Vertexes[-1].Point
            pts = [a, b]
        except Exception:
            pts = []
    return pts

def _order_edges_greedy(edges, tol=1e-3):
    """
    Prova ad ordinare/invertire gli edges per costruire una wire continua.
    Restituisce la lista di edges ordinata (eventualmente reversed()) o None se fallisce.
    Tol default 1e-3 mm per tollerare piccoli gap.
    """
    if not edges:
        return []
    unused = list(edges)
    ordered = []
    try:
        unused.sort(key=lambda e: getattr(e, 'Length', 0), reverse=True)
    except Exception:
        pass
    ordered.append(unused.pop(0))

    def first_pt(e):
        return e.Vertexes[0].Point
    def last_pt(e):
        return e.Vertexes[-1].Point
    def dist(a, b):
        return (a - b).Length

    while unused:
        last = last_pt(ordered[-1])
        found_index = None
        found_reversed = False
        for idx, cand in enumerate(unused):
            a = first_pt(cand)
            b = last_pt(cand)
            da = dist(last, a)
            db = dist(last, b)
            if da <= tol:
                found_index = idx
                found_reversed = False
                break
            if db <= tol:
                found_index = idx
                found_reversed = True
                break
        if found_index is None:
            # fallback: scegli candidato con distanza minima se non troppo grande
            dmin = None
            idx_min = None
            rev = False
            for idx, cand in enumerate(unused):
                a = first_pt(cand)
                b = last_pt(cand)
                da = dist(last, a)
                db = dist(last, b)
                dcur = min(da, db)
                if dmin is None or dcur < dmin:
                    dmin = dcur
                    idx_min = idx
                    rev = (db < da)
            if dmin is None or dmin > 1e-2:
                return None
            found_index = idx_min
            found_reversed = rev

        cand = unused.pop(found_index)
        if found_reversed:
            try:
                cand = cand.reversed()
            except Exception:
                pass
        ordered.append(cand)
    return ordered

def _build_ordered_wire_from_shape(shape, tol=1e-3, sample_steps=24):
    """
    Tenta di creare un Part.Wire a partire da shape.Edges:
    - approssima curve non-lineari come segmenti
    - tenta ad ordinare/invertire edges con _order_edges_greedy
    Restituisce Part.Wire o None.
    """
    try:
        import Part
    except Exception:
        return None
    try:
        if len(shape.Wires) > 0:
            return shape.Wires[0]
    except Exception:
        pass

    small_edges = []
    for e in shape.Edges:
        ctype = type(getattr(e, 'Curve', None)).__name__ if getattr(e, 'Curve', None) is not None else ""
        if ctype == 'Line':
            small_edges.append(e)
        else:
            pts = _approximate_edge_as_lines(e, steps=sample_steps)
            for i in range(len(pts) - 1):
                try:
                    seg = Part.LineSegment(pts[i], pts[i + 1]).toShape()
                    small_edges.append(seg)
                except Exception:
                    pass

    if not small_edges:
        return None

    ordered = _order_edges_greedy(small_edges, tol=tol)
    if not ordered:
        return None
    try:
        wire = Part.Wire(ordered)
        return wire
    except Exception:
        try:
            wire = Part.Wire(ordered)
            return wire
        except Exception:
            return None

# ----------------------------
# RACCOLTA OGGETTI PER FOGLIO (stessa logica originale)
# ----------------------------
def _objects_for_sheet(doc, sheet, include_sheet_border=True, include_copies=True):
    """
    Raccoglie foglio + pezzi da esportare per UN foglio specifico.
    Ritorna: (objs, x_off, y_off)
    """
    try:
        doc.recompute()
    except Exception:
        pass

    objs = []
    if include_sheet_border:
        objs.append(sheet)

    x_off = float(getattr(sheet, 'SheetXOffset', 0) or 0)
    y_off = float(getattr(sheet, 'SheetYOffset', 0) or 0)

    candidates = []
    for o in doc.Objects:
        if o.Name == sheet.Name:
            continue
        if hasattr(o, 'SheetType'):
            continue
        if not (hasattr(o, 'Shape') and o.Shape):
            continue
        if not include_copies and getattr(o, 'NestCopy', False):
            continue
        # i pezzi tagliati si possono riesportare solo dal loro foglio
        if (getattr(o, 'NestExcluded', False)
                and not (getattr(sheet, 'SheetCut', False) and getattr(o, 'CutDone', False))):
            continue
        if o.Name.startswith('CircumCircle_'):
            continue
        if '_tmp_' in o.Name:
            continue
        candidates.append(o)

    if not candidates:
        FreeCAD.Console.PrintWarning("  [Export] Nessun pezzo nel documento.\n")
        return objs, x_off, y_off

    sw = float(getattr(sheet, 'SheetWidth',  0) or 0)
    sh = float(getattr(sheet, 'SheetHeight', 0) or 0)

    if (sw == 0 or sh == 0) and hasattr(sheet, 'Shape') and sheet.Shape:
        try:
            bb = sheet.Shape.BoundBox
            if bb.isValid():
                sw = bb.XMax - bb.XMin
                sh = bb.YMax - bb.YMin
        except Exception:
            pass

    # ── Strategia 1: NestSheetName (tag diretto scritto da _place_part) ──────
    sheet_label = sheet.Label
    by_name = [o for o in candidates if getattr(o, 'NestSheetName', None) == sheet_label]
    if by_name:
        FreeCAD.Console.PrintMessage(
            f"  [Export] Strategia 1 (NestSheetName): {len(by_name)} pezzi "
            f"per foglio '{sheet_label}'\n"
        )
        objs.extend(by_name)
        return objs, x_off, y_off

    # ── Strategia 2: GridCol / GridRow ────────────────────────────────────────
    sheet_col = getattr(sheet, 'GridCol', None)
    sheet_row = getattr(sheet, 'GridRow', None)
    if sheet_col is not None and sheet_row is not None:
        by_grid = [o for o in candidates
                   if getattr(o, 'GridCol', None) == sheet_col
                   and getattr(o, 'GridRow', None) == sheet_row]
        if by_grid:
            FreeCAD.Console.PrintMessage(
                f"  [Export] Strategia 2 (GridCol/Row): {len(by_grid)} pezzi "
                f"per foglio '{sheet_label}' (col={sheet_col}, row={sheet_row})\n"
            )
            objs.extend(by_grid)
            return objs, x_off, y_off

    # ── Strategia 3: BBox spaziale con margine ridotto (1 mm) ─────────────────
    if sw > 0 and sh > 0:
        margin = 1.0  # ridotto da 50 mm → 1 mm per evitare overlap tra fogli adiacenti
        x_min = x_off - margin
        x_max = x_off + sw + margin
        y_min = y_off - margin
        y_max = y_off + sh + margin

        inside = []
        for o in candidates:
            try:
                bb_local = o.Shape.BoundBox
                cx = (bb_local.XMin + bb_local.XMax) / 2.0
                cy = (bb_local.YMin + bb_local.YMax) / 2.0
                if x_min <= cx <= x_max and y_min <= cy <= y_max:
                    inside.append(o)
            except Exception:
                pass

        if inside:
            FreeCAD.Console.PrintMessage(
                f"  [Export] Strategia 3 (BBox): {len(inside)} pezzi nel foglio "
                f"({sw:.0f}x{sh:.0f}mm, x_off={x_off:.0f}, y_off={y_off:.0f})\n"
            )
            objs.extend(inside)
            return objs, x_off, y_off

    # ── Nessuna strategia ha trovato pezzi: warning esplicito, NO fallback cieco ──
    FreeCAD.Console.PrintWarning(
        f"  [Export] ATTENZIONE: nessun pezzo trovato per foglio '{sheet_label}' "
        f"({sw:.0f}x{sh:.0f}mm, x_off={x_off:.0f}, y_off={y_off:.0f}). "
        f"Foglio esportato vuoto (solo bordo).\n"
    )
    return objs, x_off, y_off

# ----------------------------
# WRITER ezdxf con diagnostica
# ----------------------------
def _export_dxf_ezdxf(objs, filepath, sheet_obj=None, export_cavities=True, x_off=0.0, y_off=0.0):
    try:
        import ezdxf
    except Exception as e:
        return False, f"ezdxf non installato: {e}"

    try:
        doc_dxf = ezdxf.new(dxfversion='R2010')
        doc_dxf.header['$INSUNITS'] = 4  # mm
        if sheet_obj is not None:
            try:
                _sw = float(getattr(sheet_obj, 'SheetWidth',  0) or 0)
                _sh = float(getattr(sheet_obj, 'SheetHeight', 0) or 0)
                if _sw > 0 and _sh > 0:
                    doc_dxf.header['$LIMMIN'] = (0.0, 0.0)
                    doc_dxf.header['$LIMMAX'] = (_sw, _sh)
                    doc_dxf.header['$EXTMIN'] = (-1.0, -1.0, 0.0)
                    doc_dxf.header['$EXTMAX'] = (_sw + 1.0, _sh + 1.0, 0.0)
            except Exception:
                pass
        msp = doc_dxf.modelspace()
        n_ent = 0
        falliti = []

        def _write_world_edge(edge, layer, color):
            nonlocal n_ent
            try:
                curve = edge.Curve
                ctype = type(curve).__name__
                if ctype == 'Line':
                    p1 = edge.Vertexes[0].Point
                    p2 = edge.Vertexes[-1].Point
                    msp.add_line((p1.x - x_off, p1.y - y_off), (p2.x - x_off, p2.y - y_off), dxfattribs={'layer': layer, 'color': color})
                elif ctype == 'Circle':
                    c = curve.Center
                    r = curve.Radius
                    if abs(edge.Length - 2 * math.pi * r) < 1e-3:
                        msp.add_circle((c.x - x_off, c.y - y_off), r, dxfattribs={'layer': layer, 'color': color})
                    else:
                        p1 = edge.Vertexes[0].Point
                        p2 = edge.Vertexes[-1].Point
                        a1 = math.degrees(math.atan2(p1.y - c.y, p1.x - c.x)) % 360
                        a2 = math.degrees(math.atan2(p2.y - c.y, p2.x - c.x)) % 360
                        msp.add_arc((c.x - x_off, c.y - y_off), r, a1, a2, dxfattribs={'layer': layer, 'color': color})
                else:
                    # scostamento massimo 0,01 mm dalla curva vera
                    pts = [(p.x - x_off, p.y - y_off) for p in edge.discretize(Deflection=0.01)]
                    msp.add_lwpolyline(pts, dxfattribs={'layer': layer, 'color': color})
                n_ent += 1
            except Exception:
                falliti.append(1)
                _log_exc("[ezdxf write edge] ")

        for o in objs:
            try:
                is_sheet = sheet_obj and o.Name == sheet_obj.Name
                layer = "SHEET_BORDER" if is_sheet else "PARTS"
                color = 3 if is_sheet else 7
                # o.Shape è già in coordinate mondo (Placement incluso)
                shape_world = o.Shape

                # se shape non ha wires ma ha edges, proviamo a riparare
                try:
                    if len(shape_world.Wires) == 0 and len(shape_world.Edges) > 0:
                        wire_possible = _build_ordered_wire_from_shape(shape_world, tol=1e-3, sample_steps=24)
                        if wire_possible:
                            shape_world = wire_possible
                except Exception:
                    _log_exc("[ezdxf build wire] ")

                for e in shape_world.Edges:
                    _write_world_edge(e, layer, color)

                # Nota: rilevamento cavità (Cavità V2) rimosso — algoritmo dismesso.
            except Exception:
                falliti.append(1)
                _log_exc("[ezdxf shape loop] ")

        if falliti:
            return False, f"{len(falliti)} contorni non scritti"
        try:
            doc_dxf.saveas(filepath)
        except Exception:
            _log_exc("[ezdxf save] ")
            return False, "Impossibile salvare file con ezdxf"

        return True, n_ent
    except Exception:
        _log_exc("[ezdxf top] ")
        return False, "Errore interno ezdxf"

# ----------------------------
# WRITER OCC R12 con diagnostica
# ----------------------------
def _export_dxf_occ(objs, filepath, sheet_obj=None, x_off=0.0, y_off=0.0):
    try:
        lines = []
        _occ_sw, _occ_sh = 0.0, 0.0
        if sheet_obj is not None:
            try:
                _occ_sw = float(getattr(sheet_obj, 'SheetWidth',  0) or 0)
                _occ_sh = float(getattr(sheet_obj, 'SheetHeight', 0) or 0)
            except Exception:
                pass
        _lim_block = []
        if _occ_sw > 0 and _occ_sh > 0:
            _lim_block = [
                "  9", "$LIMMIN",
                " 10", "0.000000", " 20", "0.000000",
                "  9", "$LIMMAX",
                " 10", f"{_occ_sw:.6f}", " 20", f"{_occ_sh:.6f}",
                "  9", "$EXTMIN",
                " 10", "-1.000000", " 20", "-1.000000", " 30", "0.000000",
                "  9", "$EXTMAX",
                " 10", f"{_occ_sw+1:.6f}", " 20", f"{_occ_sh+1:.6f}", " 30", "0.000000",
            ]
        lines += [
            "  0", "SECTION",
            "  2", "HEADER",
            "  9", "$ACADVER",
            "  1", "AC1009",
            "  9", "$INSUNITS",
            " 70", "4",
        ] + _lim_block + [
            "  0", "ENDSEC",
            "  0", "SECTION",
            "  2", "TABLES",
            "  0", "TABLE",
            "  2", "LAYER",
            " 70", "3",
            "  0", "LAYER",
            "  2", "0",
            " 70", "0",
            " 62", "7",
            "  6", "CONTINUOUS",
            "  0", "LAYER",
            "  2", "SHEET_BORDER",
            " 70", "0",
            " 62", "3",
            "  6", "CONTINUOUS",
            "  0", "LAYER",
            "  2", "PARTS",
            " 70", "0",
            " 62", "7",
            "  6", "CONTINUOUS",
            "  0", "ENDTABLE",
            "  0", "ENDSEC",
            "  0", "SECTION",
            "  2", "ENTITIES",
        ]

        def fmt(v):
            return f"{v:.6f}"

        def add_line(x1, y1, x2, y2, layer):
            nonlocal lines
            lines += [
                "  0", "LINE",
                "  8", layer,
                " 10", fmt(x1 - x_off), " 20", fmt(y1 - y_off),
                " 11", fmt(x2 - x_off), " 21", fmt(y2 - y_off),
            ]

        def add_circle(cx, cy, r, layer):
            nonlocal lines
            lines += [
                "  0", "CIRCLE",
                "  8", layer,
                " 10", fmt(cx - x_off), " 20", fmt(cy - y_off),
                " 40", fmt(r),
            ]

        def add_arc(cx, cy, r, a1, a2, layer):
            nonlocal lines
            lines += [
                "  0", "ARC",
                "  8", layer,
                " 10", fmt(cx - x_off), " 20", fmt(cy - y_off),
                " 40", fmt(r),
                " 50", fmt(a1),
                " 51", fmt(a2),
            ]

        falliti = []

        def write_shape(shape, layer):
            for edge in shape.Edges:
                try:
                    curve = edge.Curve
                    ctype = type(curve).__name__
                    if ctype == 'Line':
                        p1 = edge.Vertexes[0].Point
                        p2 = edge.Vertexes[-1].Point
                        add_line(p1.x, p1.y, p2.x, p2.y, layer)
                    elif ctype == 'Circle':
                        c = curve.Center
                        r = curve.Radius
                        full = abs(edge.Length - 2 * math.pi * r) < 1e-3
                        if full:
                            add_circle(c.x, c.y, r, layer)
                        else:
                            p1 = edge.Vertexes[0].Point
                            p2 = edge.Vertexes[-1].Point
                            a1 = math.degrees(math.atan2(p1.y - c.y, p1.x - c.x)) % 360
                            a2 = math.degrees(math.atan2(p2.y - c.y, p2.x - c.x)) % 360
                            add_arc(c.x, c.y, r, a1, a2, layer)
                    else:
                        steps = 48
                        t0, t1 = edge.FirstParameter, edge.LastParameter
                        pts = []
                        for k in range(steps + 1):
                            p = edge.valueAt(t0 + k * (t1 - t0) / steps)
                            pts.append((p.x, p.y))
                        for i in range(len(pts) - 1):
                            add_line(pts[i][0], pts[i][1], pts[i+1][0], pts[i+1][1], layer)
                except Exception:
                    falliti.append(1)
                    _log_exc("[OCC write edge] ")

        n_written = 0
        for obj in objs:
            try:
                if not hasattr(obj, 'Shape') or not obj.Shape:
                    continue
                is_sheet = sheet_obj and obj.Name == sheet_obj.Name
                layer = "SHEET_BORDER" if is_sheet else "PARTS"
                shape_world = obj.Shape   # già in coordinate mondo

                try:
                    if len(shape_world.Wires) == 0 and len(shape_world.Edges) > 0:
                        wire_possible = _build_ordered_wire_from_shape(shape_world, tol=1e-3, sample_steps=24)
                        if wire_possible:
                            shape_world = wire_possible
                except Exception:
                    _log_exc("[OCC build wire] ")

                write_shape(shape_world, layer)
                n_written += 1
            except Exception:
                falliti.append(1)
                _log_exc("[OCC shape loop] ")
        lines += ["  0", "ENDSEC", "  0", "EOF"]
        if falliti:
            return False, f"{len(falliti)} contorni non scritti"
        if n_written == 0:
            return False, "Nessuna shape valida da esportare"
        try:
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write('\n'.join(lines) + '\n')
            return True, n_written
        except Exception as e:
            _log_exc("[OCC save] ")
            return False, str(e)
    except Exception:
        _log_exc("[OCC top] ")
        return False, "Errore writer OCC"

# ----------------------------
# EXPORT VIA DRAFT → SKETCH → DXF
# ----------------------------
def _export_via_sketch(doc, sheet, fpath, opts):
    try:
        import Draft
    except Exception as e:
        return False, f"Modulo Draft non disponibile: {e}"
    try:
        import importDXF
    except Exception as e:
        return False, f"Modulo importDXF non disponibile: {e}"

    try:
        pezzi, x_off_sketch, y_off_sketch = _objects_for_sheet(doc, sheet, include_sheet_border=False, include_copies=opts.get('include_copies', True))
        if not pezzi:
            return False, "Nessun pezzo trovato sul foglio"

        FreeCAD.Console.PrintMessage(f"  [Sketch] Converto {len(pezzi)} pezzi in Sketch...\n")
        try:
            doc.recompute()
        except Exception:
            pass

        # FIX v3.2: dopo il nesting, il Placement di ogni pezzo è impostato da
        # _place_part e rappresenta la traslazione/rotazione nesting nella griglia
        # mondo. Non è più un "residuo" dell'import DXF.
        # Per ottenere le coordinate locali al foglio corrente:
        #   1. Applica il Placement della shape → coordinate mondo (posizione nesting)
        #   2. Sottrai (x_off_sketch, y_off_sketch) → coordinate locali 0-based al foglio
        # Questo è coerente con _export_dxf_ezdxf e _export_dxf_occ che usano
        # shape.transformGeometry(obj.Placement.toMatrix()) prima di sottrarre l'offset.
        tmp_norm_objs = []
        try:
            for p in pezzi:
                try:
                    # Shape include già il Placement: basta una traslazione rigida
                    shape_norm = p.Shape.copy()
                    shape_norm.translate(FreeCAD.Vector(-x_off_sketch, -y_off_sketch, 0))
                    tmp_feat = doc.addObject("Part::Feature", f"_tmp_norm_{p.Name}_")
                    tmp_feat.Shape = shape_norm
                    tmp_norm_objs.append(tmp_feat)
                except Exception:
                    _log_exc(f"[Sketch norm {p.Name}] ")
                    tmp_norm_objs.append(p)
            doc.recompute()
            sketch_input = tmp_norm_objs
        except Exception:
            _log_exc("[Sketch norm setup] ")
            sketch_input = pezzi

        sketch = Draft.make_sketch(sketch_input, autoconstraints=False)
        doc.recompute()

        # Pulizia temporanei
        for tmp_obj in tmp_norm_objs:
            if tmp_obj.Name.startswith('_tmp_norm_'):
                try:
                    doc.removeObject(tmp_obj.Name)
                except Exception:
                    pass
        try:
            doc.recompute()
        except Exception:
            pass

        if sketch is None:
            return False, "Draft.make_sketch ha restituito None"

        FreeCAD.Console.PrintMessage(f"  [Sketch] Sketch creato: {sketch.Name}\n")
        export_objs = [sketch]
        border = None
        if opts.get('include_border') and hasattr(sheet, 'Shape') and sheet.Shape:
            try:
                import Part
                border = doc.addObject("Part::Feature", "_tmp_sheet_border_")
                # Il bordo ha coordinate assolute (es. X=2520..4960 per Foglio_02).
                # Normalizziamo sottraendo sia x_off che y_off → bordo sempre a (0,0).
                border_shape = sheet.Shape.copy()
                border_shape.translate(FreeCAD.Vector(-x_off_sketch, -y_off_sketch, 0))
                border.Shape = border_shape
                doc.recompute()
                export_objs.insert(0, border)
                FreeCAD.Console.PrintMessage("  [Sketch] Bordo foglio aggiunto.\n")
            except Exception:
                _log_exc("[Sketch border] ")
                border = None

        try:
            if hasattr(importDXF, "exportOptions"):
                options = importDXF.exportOptions(fpath)
                importDXF.export(export_objs, fpath, options)
            else:
                importDXF.export(export_objs, fpath)
        except Exception:
            _log_exc("[Sketch importDXF.export] ")
            for tmp_obj in [o for o in [sketch, border] if o is not None]:
                try:
                    doc.removeObject(tmp_obj.Name)
                except Exception:
                    pass
            try:
                doc.recompute()
            except Exception:
                pass
            return False, "importDXF.export ha sollevato eccezione (vedi Console)"

        if not os.path.exists(fpath):
            for tmp_obj in [o for o in [sketch, border] if o is not None]:
                try:
                    doc.removeObject(tmp_obj.Name)
                except Exception:
                    pass
            try:
                doc.recompute()
            except Exception:
                pass
            return False, "importDXF.export non ha creato il file destinazione"

        FreeCAD.Console.PrintMessage(f"  [Sketch] Esportato: {os.path.basename(fpath)}\n")
        for tmp_obj in [o for o in [sketch, border] if o is not None]:
            try:
                doc.removeObject(tmp_obj.Name)
            except Exception:
                pass
        try:
            doc.recompute()
        except Exception:
            pass
        return True, f"{len(pezzi)} pezzi via Draft→Sketch→DXF"
    except Exception:
        _log_exc("[_export_via_sketch top] ")
        return False, "Errore _export_via_sketch"

# ----------------------------
# EXPORT CON MICRO JOINT
# ----------------------------
def _tipo_pezzo(label):
    base, _, num = label.rpartition("_")
    return base if base and num.isdigit() else label

def _export_con_microjoint(doc, sheet, fpath, opts, cfg):
    """Scrive il DXF da copie temporanee interrotte; i pezzi originali non cambiano."""
    from AdvancedNesting.Core.MicroJoint import applica
    objs, x_off, y_off = _objects_for_sheet(
        doc, sheet, include_sheet_border=opts['include_border'],
        include_copies=opts['include_copies'])
    temp, out, senza = [], [], []
    try:
        for o in objs:
            if o.Name == sheet.Name:
                out.append(o)
                continue
            try:
                shape = applica(o.Shape, cfg, _tipo_pezzo(o.Label))
            except Exception:
                _log_exc(f"[MicroJoint {o.Label}] ")
                shape = None
            if shape is None:
                senza.append(o.Label)
                out.append(o)
                continue
            t = doc.addObject("Part::Feature", "_tmp_mj_")
            t.Shape = shape
            temp.append(t)
            out.append(t)
        border = sheet if opts['include_border'] else None
        ok, info = _export_dxf_ezdxf(out, fpath, sheet_obj=border, x_off=x_off, y_off=y_off)
        if not ok:
            ok, info = _export_dxf_occ(out, fpath, sheet_obj=border, x_off=x_off, y_off=y_off)
        if senza:
            FreeCAD.Console.PrintWarning(
                f"  [MicroJoint] {len(senza)} pezzi SENZA micro joint "
                f"(contorno aperto o non leggibile): {', '.join(senza[:8])}\n")
        return ok, info, senza
    finally:
        for t in temp:
            doc.removeObject(t.Name)

def _pubblica(staging, targets, registra):
    """Sposta i DXF a destinazione e registra il taglio; se qualcosa fallisce ripristina."""
    done = []
    try:
        for label, target in targets:
            name = os.path.basename(target)
            backup = None
            if os.path.exists(target):
                backup = os.path.join(staging, name + ".bak")
                os.replace(target, backup)
            done.append((target, backup))
            os.replace(os.path.join(staging, name), target)
        registra([label for label, _ in targets])
    except Exception:
        for target, backup in reversed(done):
            if os.path.exists(target):
                os.remove(target)
            if backup:
                os.replace(backup, target)
        raise

def _nome_libero(folder, prefix, label, estensioni=(".dxf", ".svg")):
    """Primo nome (senza estensione) che non sovrascrive file esistenti."""
    base = name = f"{prefix}_{label}"
    n = 2
    while any(os.path.exists(os.path.join(folder, name + e)) for e in estensioni):
        name = f"{base}_{n}"
        n += 1
    return name


def _linee_interne(objs, sheet_name):
    """Linee aperte che non fanno parte di nessun contorno (pieghe, incisioni)."""
    import Part
    out = []
    for o in objs:
        if o.Name == sheet_name:
            continue
        del_faccia = [e for f in o.Shape.Faces for e in f.Edges]
        libere = [e for e in o.Shape.Edges if not any(e.isSame(x) for x in del_faccia)]
        for catena in Part.sortEdges(libere):
            if not Part.Wire(catena).isClosed():     # i contorni chiusi si tagliano
                out.extend(catena)
    return out


def _segna_marcature(doc, sheet, fpath, opts):
    """Sposta sul layer MARCATURA (rosso) le linee interne di un DXF gia' scritto."""
    import ezdxf
    import Part
    objs, x0, y0 = _objects_for_sheet(
        doc, sheet, include_sheet_border=False,
        include_copies=opts.get('include_copies', True))
    linee = _linee_interne(objs, sheet.Name)
    if not linee:
        return 0
    marcature = Part.makeCompound(linee)
    dxf = ezdxf.readfile(fpath)
    if 'MARCATURA' not in dxf.layers:
        dxf.layers.add('MARCATURA', color=1)
    n = 0
    for e in dxf.modelspace():
        kind = e.dxftype()
        if kind == 'LINE':
            p = (e.dxf.start + e.dxf.end) / 2
        elif kind == 'ARC':
            a = e.dxf.start_angle
            meta = a + ((e.dxf.end_angle - a) % 360) / 2
            p = next(iter(e.vertices([meta])))
        elif kind == 'LWPOLYLINE':
            punti = list(e.get_points('xy'))
            p = punti[len(punti) // 2]
        else:
            continue
        punto = Part.Vertex(FreeCAD.Vector(p[0] + x0, p[1] + y0, marcature.BoundBox.ZMin))
        if marcature.distToShape(punto)[0] < 0.02:
            e.dxf.layer = 'MARCATURA'
            e.dxf.color = 256     # colore del layer
            n += 1
    if not n:
        raise RuntimeError("linee di marcatura non riconosciute nel DXF")
    dxf.saveas(fpath)
    return n


def _export_svg(doc, sheet, fpath, opts, joint=None):
    """SVG in millimetri, origine sul foglio. Un contorno illeggibile = errore."""
    from AdvancedNesting.Core.MicroJoint import applica
    try:
        objs, x0, y0 = _objects_for_sheet(
            doc, sheet, include_sheet_border=opts.get('include_border', True),
            include_copies=opts.get('include_copies', True))
        w, h = float(sheet.SheetWidth), float(sheet.SheetHeight)
        out, senza, pezzi = [], [], 0

        def xy(p):
            return f"{p.x - x0:.4f},{h - (p.y - y0):.4f}"     # in SVG la Y va in giu'

        marcature = None
        if opts.get('marks'):
            import Part
            linee = _linee_interne(objs, sheet.Name)
            marcature = Part.makeCompound(linee) if linee else None

        for o in objs:
            border = o.Name == sheet.Name
            shape = o.Shape
            if not border:
                pezzi += 1
                if joint and joint['enabled']:
                    cut = applica(shape, joint, _tipo_pezzo(o.Label))
                    if cut is None:
                        senza.append(o.Label)
                    else:
                        shape = cut
            color = "#00a000" if border else "#000000"
            for e in shape.Edges:
                kind = type(e.Curve).__name__
                stroke = color
                if marcature and not border:
                    meta = e.valueAt((e.FirstParameter + e.LastParameter) / 2)
                    if marcature.distToShape(Part.Vertex(meta))[0] < 0.02:
                        stroke = "#ff0000"
                if kind == 'Circle' and e.isClosed():
                    cx, cy = xy(e.Curve.Center).split(",")
                    out.append(f'<circle cx="{cx}" cy="{cy}" r="{e.Curve.Radius:.4f}" stroke="{stroke}"/>')
                    continue
                pts = ([v.Point for v in (e.Vertexes[0], e.Vertexes[-1])] if kind == 'Line'
                       else e.discretize(Deflection=0.01))
                out.append(f'<path d="M {" L ".join(xy(p) for p in pts)}" stroke="{stroke}"/>')
        if not pezzi:
            return False, "Nessun pezzo trovato sul foglio", senza
        with open(fpath, "w", encoding="utf-8") as f:
            f.write(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" '
                    f'viewBox="0 0 {w} {h}" fill="none" stroke-width="0.2">\n'
                    + "\n".join(out) + "\n</svg>\n")
        return True, pezzi, senza
    except Exception as exc:
        _log_exc("[SVG export] ")
        return False, str(exc), []

def _difetti(doc, sheet):
    """Sovrapposizioni o pezzi fuori dal foglio."""
    from AdvancedNesting.Core.TrueShapeNest import problemi
    cut = getattr(sheet, 'SheetCut', False)
    parts = [o for o in doc.Objects
             if hasattr(o, 'PartType') and getattr(o, 'NestSheetName', '') == sheet.Label
             and (cut or not getattr(o, 'NestExcluded', False))]
    return problemi(doc, sheet, parts)

# ----------------------------
# DIALOG EXPORT DXF (UI conservata)
# ----------------------------
class ExportDXFDialog(QDialog):
    def __init__(self, sheets, parent=None, taglio=None):
        super().__init__(parent)
        self.taglio = taglio
        self.sheets = sheets
        self.result_list = []
        self.setStyleSheet(STYLE)
        self.setWindowTitle("Salva copia DXF — senza scarico magazzino")
        self.setMinimumWidth(500)
        self._build_ui()
        self._populate_sheets()
        if taglio:
            self._setup_taglio()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(10)
        root.setContentsMargins(14, 14, 14, 14)

        self.lbl_title = lbl = QLabel("Salva una copia dei fogli (magazzino e pezzi non cambiano)")
        lbl.setStyleSheet("font-size:14px;font-weight:bold;color:#89b4fa;")
        root.addWidget(lbl)
        sep = QFrame(); sep.setObjectName("sep"); root.addWidget(sep)

        grp = QGroupBox("Fogli da esportare")
        gl = QVBoxLayout(grp)
        self.chk_all = QCheckBox("Esporta TUTTI i fogli")
        self.chk_all.setChecked(True)
        try:
            self.chk_all.stateChanged.connect(self._toggle_all)
        except AttributeError:
            self.chk_all.checkStateChanged.connect(self._toggle_all)
        gl.addWidget(self.chk_all)
        self.list_sheets = QListWidget()
        try:
            self.list_sheets.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
        except AttributeError:
            self.list_sheets.setSelectionMode(QListWidget.MultiSelection)
        self.list_sheets.setMinimumHeight(110)
        self.list_sheets.setEnabled(False)
        gl.addWidget(self.list_sheets)
        root.addWidget(grp)

        grp2 = QGroupBox("Destinazione")
        gd = QGridLayout(grp2)
        gd.addWidget(QLabel("Cartella:"), 0, 0)
        from AdvancedNesting.Core.Prefs import get_last_dir
        self.edit_folder = QLineEdit(get_last_dir("ExportDir"))
        gd.addWidget(self.edit_folder, 0, 1)
        btn_b = QPushButton("…"); btn_b.setFixedWidth(34)
        btn_b.clicked.connect(self._browse_folder)
        gd.addWidget(btn_b, 0, 2)
        gd.addWidget(QLabel("Prefisso:"), 1, 0)
        self.edit_prefix = QLineEdit("nesting")
        gd.addWidget(self.edit_prefix, 1, 1, 1, 2)
        hint = QLabel("File generati: <prefisso>_<NomeFoglio>.dxf")
        hint.setStyleSheet("color:#6c7086;font-size:10px;")
        gd.addWidget(hint, 2, 0, 1, 3)
        root.addWidget(grp2)

        grp3 = QGroupBox("Opzioni")
        go = QVBoxLayout(grp3)

        self.chk_via_sketch = QCheckBox(
            "Converti via Draft -> Sketch -> DXF  (consigliato — stesso motore di File > Esporta)"
        )
        self.chk_via_sketch.setChecked(True)
        self.chk_via_sketch.setStyleSheet("color:#a6e3a1; padding:4px 0; font-weight:bold;")
        go.addWidget(self.chk_via_sketch)

        lbl_hint = QLabel(
            "   Usa lo stesso flusso del menu File > Esporta DXF. "
            "Garantisce coordinate corrette per shape importate da DXF."
        )
        lbl_hint.setStyleSheet("color:#6c7086; font-size:10px; padding-left:22px;")
        go.addWidget(lbl_hint)

        sep2 = QFrame(); sep2.setObjectName("sep"); go.addWidget(sep2)

        self.chk_border   = QCheckBox("Includi bordo foglio (layer SHEET_BORDER)")
        self.chk_border.setChecked(True)
        self.chk_copies   = QCheckBox("Includi copie duplicate (_q2, _q3...)")
        self.chk_copies.setChecked(True)
        self.chk_cavities = QCheckBox("Esporta cerchi cavita' su layer CAVITIES")
        self.chk_cavities.setChecked(True)
        self.chk_ezdxf    = QCheckBox("Usa ezdxf come fallback (se Draft->Sketch non disponibile)")
        self.chk_ezdxf.setChecked(True)
        self.chk_ezdxf.setEnabled(False)

        self.chk_postprocess = QCheckBox("Applica Post-Processor (Fix LINE)")
        self.chk_postprocess.setChecked(True)
        self.chk_postprocess.setToolTip("Converte le SPLINE degeneri in LINE")

        self.chk_marks = QCheckBox("Linee interne su layer MARCATURA (marcare, non tagliare)")
        self.chk_marks.setToolTip(
            "Le linee aperte dentro i pezzi vanno sul layer MARCATURA, in rosso.\n"
            "I cerchi e gli altri contorni chiusi restano tagli.")

        go.addWidget(self.chk_marks)
        go.addWidget(self.chk_border)
        go.addWidget(self.chk_copies)
        go.addWidget(self.chk_cavities)
        go.addWidget(self.chk_ezdxf)
        go.addWidget(self.chk_postprocess)

        try:
            self.chk_via_sketch.stateChanged.connect(self._toggle_sketch_mode)
        except AttributeError:
            self.chk_via_sketch.checkStateChanged.connect(self._toggle_sketch_mode)

        root.addWidget(grp3)

        row = QHBoxLayout()
        btn_c = QPushButton("Annulla"); btn_c.clicked.connect(self.reject)
        self.btn_ok = QPushButton("  Salva copia DXF  ")
        self.btn_ok.setObjectName("btnOk")
        self.btn_ok.clicked.connect(self._do_export)
        row.addStretch(); row.addWidget(btn_c); row.addWidget(self.btn_ok)
        self.btn_svg = None
        if self.taglio:
            self.btn_svg = QPushButton("  Esporta SVG  ")
            self.btn_svg.setObjectName("btnOk")
            self.btn_svg.clicked.connect(lambda: self._do_export("svg"))
            row.addWidget(self.btn_svg)
            self.btn_ok.setText("  Esporta DXF  ")
        root.addLayout(row)

    def _populate_sheets(self):
        for s in self.sheets:
            w = getattr(s, 'SheetWidth', 0)
            h = getattr(s, 'SheetHeight', 0)
            item = QListWidgetItem(f"  {s.Label}   ({w:.0f} x {h:.0f} mm)")
            try:
                item.setData(Qt.ItemDataRole.UserRole, s)
            except AttributeError:
                item.setData(Qt.UserRole, s)
            self.list_sheets.addItem(item)

    def _setup_taglio(self):
        """Conferma taglio: fogli spuntabili, limitati dalle scorte."""
        self.setWindowTitle("Conferma taglio — scegli i fogli")
        self.chk_all.setChecked(False)
        self.chk_all.hide()
        self.chk_copies.setChecked(True)
        self.chk_copies.setEnabled(False)
        self.list_sheets.setEnabled(True)
        self.list_sheets.setSelectionMode(QListWidget.NoSelection)
        for i in range(self.list_sheets.count()):
            item = self.list_sheets.item(i)
            sheet = item.data(Qt.UserRole)
            info = self.taglio['info'][sheet.Label]
            item.setData(Qt.UserRole + 1, f"{item.text().strip()}  —  {info}")
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
        self.lbl_stock = QLabel()
        self.lbl_stock.setWordWrap(True)
        self.list_sheets.parentWidget().layout().addWidget(self.lbl_stock)
        self.lbl_title.setText("Conferma taglio: scegli i fogli e il formato")
        self.list_sheets.itemChanged.connect(self._check_stock)
        self.edit_folder.textChanged.connect(self._suggest_names)
        self.edit_prefix.textChanged.connect(self._suggest_names)
        self._suggest_names()
        self._check_stock()

    def _file_name(self, label):
        folder = self.edit_folder.text().strip()
        prefix = self.edit_prefix.text().strip() or "nesting"
        return _nome_libero(folder, prefix, label)

    def _suggest_names(self, *_):
        prefix = self.edit_prefix.text().strip() or "nesting"
        for i in range(self.list_sheets.count()):
            item = self.list_sheets.item(i)
            label = item.data(Qt.UserRole).Label
            name = self._file_name(label)
            note = "" if name == f"{prefix}_{label}" else "  (nome nuovo: esiste già)"
            item.setText(f"{item.data(Qt.UserRole + 1)}\n      file: {name}{note}")

    def checked_sheets(self):
        items = [self.list_sheets.item(i) for i in range(self.list_sheets.count())]
        return [i.data(Qt.UserRole) for i in items if i.checkState() == Qt.Checked]

    def _check_stock(self, *_):
        names = [s.Label for s in self.checked_sheets()]
        missing = self.taglio['mancanti'](names)
        for button in (self.btn_ok, self.btn_svg):
            button.setEnabled(bool(names))
        self.lbl_stock.setText(
            "Non in magazzino: " + ", ".join(missing) + ". Ti chiederò se tagliarli."
            if missing else f"Fogli selezionati: {len(names)}")

    def _toggle_all(self, state):
        try:
            enabled = (state != Qt.CheckState.Checked)
        except AttributeError:
            enabled = (state != Qt.Checked)
        self.list_sheets.setEnabled(enabled)

    def _toggle_sketch_mode(self, state):
        try:
            via = (state == Qt.CheckState.Checked)
        except AttributeError:
            via = (state == Qt.Checked)
        self.chk_ezdxf.setEnabled(not via)
        self.chk_cavities.setEnabled(not via)

    def _browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Cartella destinazione", self.edit_folder.text())
        if folder:
            self.edit_folder.setText(folder)
            from AdvancedNesting.Core.Prefs import set_last_dir
            set_last_dir("ExportDir", folder)

    def _do_export(self, formato="dxf"):
        formato = "svg" if formato == "svg" else "dxf"     # clicked passa un bool
        folder = self.edit_folder.text().strip()
        if not os.path.isdir(folder):
            QMessageBox.warning(self, "Errore", f"Cartella non valida:\n{folder}")
            return
        from AdvancedNesting.Core.Prefs import set_last_dir
        set_last_dir("ExportDir", folder)
        prefix = self.edit_prefix.text().strip() or "nesting"
        if self.taglio:
            selected = self.checked_sheets()
            if not selected:
                return
            missing = self.taglio['mancanti']([s.Label for s in selected])
            self.taglio['autorizzati'].clear()
            if missing:
                risposta = QMessageBox.question(
                    self, "Fogli non in magazzino",
                    "Questi fogli non sono in magazzino:\n" + ", ".join(missing)
                    + "\n\nVuoi tagliarli lo stesso?\n\n"
                    "Sì: li esporta e li segna tagliati (le scorte non scendono sotto zero).\n"
                    "No: restano in attesa, esporta solo gli altri.",
                    QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                    QMessageBox.No)
                if risposta == QMessageBox.Yes:
                    self.taglio['autorizzati'].update(missing)
                elif risposta == QMessageBox.No:
                    selected = [s for s in selected if s.Label not in missing]
                else:
                    return
                if not selected:
                    return
        elif self.chk_all.isChecked():
            selected = self.sheets
        else:
            selected = []
            for i in range(self.list_sheets.count()):
                item = self.list_sheets.item(i)
                if item.isSelected():
                    try:
                        selected.append(item.data(Qt.ItemDataRole.UserRole))
                    except AttributeError:
                        selected.append(item.data(Qt.UserRole))
            if not selected:
                QMessageBox.warning(self, "Attenzione", "Seleziona almeno un foglio.")
                return
        opts = {
            'formato':         formato,
            'via_sketch':      self.chk_via_sketch.isChecked(),
            'include_border':  self.chk_border.isChecked(),
            'include_copies':  self.chk_copies.isChecked(),
            'export_cavities': self.chk_cavities.isChecked(),
            'use_ezdxf':       self.chk_ezdxf.isChecked(),
            'postprocess':     self.chk_postprocess.isChecked(),
            'marks':           self.chk_marks.isChecked(),
        }
        self.result_list = [
            (s, os.path.join(folder, f"{self._file_name(s.Label)}.{formato}"), opts)
            for s in selected
        ]
        self.accept()

# ----------------------------
# COMANDI EXPORT
# ----------------------------
class ExportDXFCommand:
    def GetResources(self):
        return {
            'Pixmap':   os.path.join(os.path.dirname(__file__), '..', '..', 'resources', 'icons', 'export_dxf.svg'),
            'MenuText': 'Salva copia DXF',
            'ToolTip':  'Salva i fogli in DXF senza confermare il taglio: magazzino e pezzi non cambiano',
            'Accel':    'Ctrl+Shift+E',
        }

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None

    def Activated(self, taglio=None):
        """taglio = {'info', 'mancanti', 'autorizzati', 'registra'}: esportazione tutto-o-niente."""
        doc = FreeCAD.ActiveDocument
        if not doc:
            return

        sheets_all = [o for o in doc.Objects if hasattr(o, 'SheetType') and o.SheetType == "CuttingSheet"]
        if not sheets_all:
            QMessageBox.information(Gui.getMainWindow(), "Nessun foglio",
                                    "Nessun foglio di nesting trovato.\nEsegui prima il nesting per creare i fogli.")
            return

        # Separa fogli nesting (generati da NestingEngine, hanno SheetXOffset) 
        # dal foglio template (creato da SheetCommands, non ha SheetXOffset).
        # Se esistono fogli nesting, usa solo quelli per l'export.
        # Se esistono solo template (nesting non ancora eseguito), usa tutti.
        nesting_sheets = [o for o in sheets_all if hasattr(o, 'SheetXOffset')]
        sheets = nesting_sheets if nesting_sheets else sheets_all
        if taglio is not None:
            sheets = [s for s in nesting_sheets if s.Label in taglio['info']]
            if not sheets:
                return False
        FreeCAD.Console.PrintMessage(
            f"  [Export] {len(sheets)} fogli nesting trovati"
            f" ({len(sheets_all)} totali incluso template)\n"
        )

        dlg = ExportDXFDialog(sheets, Gui.getMainWindow(), taglio)
        try:
            accepted = dlg.exec()
        except AttributeError:
            accepted = dlg.exec_()

        try:
            from AdvancedNesting.qt_compat import QDialog as _D
            accepted = (accepted == _D.DialogCode.Accepted)
        except Exception:
            accepted = bool(accepted)
        if not accepted:
            return False

        from AdvancedNesting.Commands.MicroJointDialog import chiedi_micro_joint
        tipi = {_tipo_pezzo(o.Label) for o in doc.Objects if hasattr(o, 'PartType')}
        joint = chiedi_micro_joint(tipi, Gui.getMainWindow())
        if joint is None:
            return False

        FreeCAD.Console.PrintMessage("\n" + "="*60 + "\n")
        FreeCAD.Console.PrintMessage("  ESPORTAZIONE DXF\n")
        FreeCAD.Console.PrintMessage("="*60 + "\n")

        jobs, staging = dlg.result_list, None
        if taglio is not None:
            folder = os.path.dirname(jobs[0][1])
            existing = [os.path.basename(p) for _, p, _ in jobs if os.path.exists(p)]
            if existing and QMessageBox.question(
                    Gui.getMainWindow(), "File già presenti",
                    "Sovrascrivere questi file?\n" + "\n".join(existing),
                    QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
                return False
            # Si scrive in una cartella provvisoria; gli oggetti temporanei
            # creati nel documento spariscono annullando la transazione.
            staging = tempfile.mkdtemp(prefix=".taglio_", dir=folder)
            targets = [(s.Label, p) for s, p, _ in jobs]
            jobs = [(s, os.path.join(staging, os.path.basename(p)), o) for s, p, o in jobs]
            Undo.begin("Esportazione DXF")
        try:
            ok = self._export_jobs(doc, jobs, joint, taglio is not None)
        except Exception:
            if staging:
                shutil.rmtree(staging, ignore_errors=True)
            raise
        finally:
            if staging:
                Undo.end(False)
        if staging is None:
            return ok
        try:
            if not ok:
                return False
            _pubblica(staging, targets, taglio['registra'])
            return True
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def _export_jobs(self, doc, jobs, joint, per_taglio):
        exported, errors, lines = 0, 0, []

        for sheet, fpath, opts in jobs:
            FreeCAD.Console.PrintMessage(f"\n  Foglio: {sheet.Label}\n")

            ok = False
            info = ""

            senza_joint = []
            svg = opts['formato'] == 'svg'
            difetti = _difetti(doc, sheet)
            if difetti:
                ok, info = False, "foglio difettoso, ripeti il Nest: " + "; ".join(difetti[:3])
                senza_joint = []

            elif svg:
                ok, info, senza_joint = _export_svg(doc, sheet, fpath, opts, joint)

            elif joint['enabled']:
                ok, info, senza_joint = _export_con_microjoint(doc, sheet, fpath, opts, joint)

            # Percorso principale: Draft -> Sketch -> DXF
            elif opts.get('via_sketch'):
                FreeCAD.Console.PrintMessage("  [Sketch] Modalita' Draft->Sketch->DXF\n")
                ok, info = _export_via_sketch(doc, sheet, fpath, opts)
                if not ok:
                    FreeCAD.Console.PrintWarning(f"  [Sketch] Fallback al writer diretto ({info})\n")

            if not ok and not difetti and not svg and not joint['enabled']:
                objs, sheet_x_off, sheet_y_off = _objects_for_sheet(doc, sheet, include_sheet_border=opts['include_border'], include_copies=opts['include_copies'])
                n_pezzi = sum(1 for o in objs if not hasattr(o, 'SheetType'))
                FreeCAD.Console.PrintMessage(f"  Oggetti da esportare: {n_pezzi} pezzi{' + bordo foglio' if opts['include_border'] else ''}\n")
                if n_pezzi == 0 and not opts['include_border']:
                    FreeCAD.Console.PrintWarning(f"  {sheet.Label}: nessun oggetto, saltato\n")
                    errors += 1
                    lines.append(f"ERRORE {sheet.Label}: nessun pezzo")
                    continue

                if opts.get('use_ezdxf', True):
                    ok, info = _export_dxf_ezdxf(objs, fpath, sheet_obj=sheet if opts['include_border'] else None, export_cavities=opts['export_cavities'], x_off=sheet_x_off, y_off=sheet_y_off)
                    if ok and not os.path.exists(fpath):
                        FreeCAD.Console.PrintWarning(f"  ezdxf ha terminato ma non ha creato {fpath}\n")
                        ok = False
                        info = "ezdxf non ha scritto il file"
                    if not ok:
                        FreeCAD.Console.PrintWarning(f"  ezdxf non disponibile o errore ({info}), uso writer OCC...\n")

                if not ok:
                    ok, info = _export_dxf_occ(objs, fpath, sheet_obj=sheet if opts['include_border'] else None, x_off=sheet_x_off, y_off=sheet_y_off)
                    if ok and not os.path.exists(fpath):
                        FreeCAD.Console.PrintWarning(f"  writer OCC ha terminato ma non ha creato {fpath}\n")
                        ok = False
                        info = "writer OCC non ha scritto il file"

            if senza_joint:
                lines.append(f"ATTENZIONE  {sheet.Label}: {len(senza_joint)} pezzi senza micro joint")

            if ok and not svg and opts.get('postprocess', True) and not joint['enabled']:
                # --- Integrazione Post-Processor ---
                try:
                    from AdvancedNesting.Commands.dxf_nest_postprocessor import postprocess_dxf
                    FreeCAD.Console.PrintMessage(f"  [PostProcess] Avvio correzione DXF...\n")
                    # Sovrascriviamo lo stesso file
                    stats, log_pp = postprocess_dxf(fpath, fpath, verbose=False)
                    fixed = stats.get('spline_to_line', 0) + stats.get('spline_to_circle', 0)
                    if fixed > 0:
                        FreeCAD.Console.PrintMessage(f"  [PostProcess] Corrette {fixed} entita' (LINE: {stats.get('spline_to_line')}, CIRCLE: {stats.get('spline_to_circle')})\n")
                    else:
                        FreeCAD.Console.PrintMessage(f"  [PostProcess] Nessuna correzione necessaria.\n")
                except Exception as e_pp:
                    FreeCAD.Console.PrintWarning(f"  [PostProcess] Errore durante il post-processing: {e_pp}\n")
                    if per_taglio:
                        ok = False
                        info = str(e_pp)
                # -----------------------------------

            if ok and not svg and opts.get('marks'):
                try:
                    n = _segna_marcature(doc, sheet, fpath, opts)
                    FreeCAD.Console.PrintMessage(f"  [Marcatura] {n} linee sul layer MARCATURA\n")
                except Exception as exc:
                    ok, info = False, f"marcatura non applicata: {exc}"

            if ok and per_taglio:
                ok = os.path.isfile(fpath) and os.path.getsize(fpath) > 0
                if not ok:
                    info = "File assente o vuoto"
            if ok:
                FreeCAD.Console.PrintMessage(f"  OK: {fpath}\n")
                exported += 1
                lines.append(f"OK  {sheet.Label}  ->  {os.path.basename(fpath)}")
            else:
                FreeCAD.Console.PrintError(f"  ERRORE: {info}\n")
                errors += 1
                lines.append(f"ERRORE  {sheet.Label}  ->  {info}")

        FreeCAD.Console.PrintMessage(f"\n  Risultato: {exported} OK, {errors} errori\n" + "="*60 + "\n\n")
        summary = "\n".join(lines)
        if errors == 0 and not per_taglio:
            QMessageBox.information(Gui.getMainWindow(), f"Copia DXF: {exported} fogli", f"Esportazione completata!\n\n{summary}")
        elif errors:
            if per_taglio:
                summary += "\n\nNessuna modifica a magazzino, pezzi e file."
            QMessageBox.warning(Gui.getMainWindow(), f"Esportazione: {exported} OK / {errors} errori", f"Alcuni fogli non esportati:\n\n{summary}\n\nControlla la Console FreeCAD.")
        return errors == 0 and exported == len(jobs) and exported > 0


class ExportSVGCommand:
    def GetResources(self):
        return {'Pixmap': os.path.join(os.path.dirname(__file__), '..', '..', 'resources', 'icons', 'export_svg.svg'), 'MenuText': 'Salva copia SVG',
                'ToolTip': 'Salva i fogli in SVG senza confermare il taglio: magazzino e pezzi non cambiano'}
    def IsActive(self):
        return FreeCAD.ActiveDocument is not None
    def Activated(self):
        doc = FreeCAD.ActiveDocument
        if not doc:
            return
        sheets = [o for o in doc.Objects if hasattr(o, 'SheetType') and o.SheetType == "CuttingSheet"]
        if not sheets:
            FreeCAD.Console.PrintWarning("Nessun foglio trovato\n")
            return
        from AdvancedNesting.Core.Prefs import get_last_dir, set_last_dir
        folder = QFileDialog.getExistingDirectory(Gui.getMainWindow(), "Cartella SVG", get_last_dir("ExportDir"))
        if not folder:
            return
        set_last_dir("ExportDir", folder)
        exported = 0
        for sheet in [s for s in sheets if hasattr(s, 'SheetXOffset')]:
            fpath = os.path.join(folder, _nome_libero(folder, "nesting", sheet.Label, (".svg",)) + ".svg")
            difetti = _difetti(doc, sheet)
            if difetti:
                QMessageBox.warning(Gui.getMainWindow(), "Foglio non salvato",
                                    f"{sheet.Label}: ripeti il Nest.\n" + "\n".join(difetti[:3]))
                continue
            ok, info, _ = _export_svg(doc, sheet, fpath, {})
            if ok:
                FreeCAD.Console.PrintMessage(f"  OK: {os.path.basename(fpath)}\n")
                exported += 1
            else:
                FreeCAD.Console.PrintWarning(f"  {sheet.Label}: {info}\n")
        QMessageBox.information(Gui.getMainWindow(), "Copia SVG",
                                f"Salvati {exported} fogli in:\n{folder}")

class ExportReportCommand:
    def GetResources(self):
        return {'Pixmap': os.path.join(os.path.dirname(__file__), '..', '..', 'resources', 'icons', 'report.svg'), 'MenuText': 'Genera Report HTML', 'ToolTip': "Report HTML con statistiche"}
    def IsActive(self):
        return FreeCAD.ActiveDocument is not None
    def Activated(self):
        doc = FreeCAD.ActiveDocument
        if not doc:
            return
        mw = Gui.getMainWindow()
        from AdvancedNesting.Core.Prefs import get_last_dir, set_last_dir
        fpath, _ = QFileDialog.getSaveFileName(
            mw, "Salva Report HTML",
            os.path.join(get_last_dir("ExportDir"), f"{doc.Name}_report.html"),
            "HTML (*.html)")
        if not fpath:
            return
        set_last_dir("ExportDir", fpath)

        sheets = [o for o in doc.Objects if hasattr(o, 'SheetType') and o.SheetType == "CuttingSheet"]
        parts  = [o for o in doc.Objects if hasattr(o, 'PartType')]
        now    = datetime.now().strftime('%d/%m/%Y %H:%M')

        total_area = sum(getattr(s, 'SheetWidth', 0) * getattr(s, 'SheetHeight', 0) for s in sheets)
        parts_area = 0
        for p in parts:
            try:
                bb = p.Shape.BoundBox
                parts_area += bb.XLength * bb.YLength
            except Exception:
                pass
        eff   = (parts_area / total_area * 100) if total_area else 0
        waste = max(0, total_area - parts_area)

        s_rows = ""
        for s in sheets:
            w  = getattr(s, 'SheetWidth', 0)
            h  = getattr(s, 'SheetHeight', 0)
            sw = getattr(s, 'SheetWidth', 0)
            pz, _xo, _yo = _objects_for_sheet(doc, s, include_sheet_border=False)
            nc = sum(getattr(o, 'CavityCount', 0) for o in pz)
            s_rows += (f"<tr><td>{s.Label}</td><td>{w:.0f}x{h:.0f}</td>"
                       f"<td>{w*h/1e6:.4f}</td><td>{getattr(s,'SheetMaterial','')}</td>"
                       f"<td>{len(pz)}</td><td>{nc}</td></tr>")

        p_rows = ""
        for p in parts:
            try:
                bb  = p.Shape.BoundBox
                pos = p.Placement.Base
                nc  = getattr(p, 'CavityCount', 0)
                nr  = getattr(p, 'CavityRadius', 0)
                cs  = f"{nc} ({nr*2:.1f}mm)" if nc else "-"
                p_rows += (f"<tr><td>{p.Label}</td>"
                           f"<td>{bb.XLength:.1f}x{bb.YLength:.1f}</td>"
                           f"<td>{bb.XLength*bb.YLength:.0f}</td>"
                           f"<td>({pos.x:.0f},{pos.y:.0f})</td>"
                           f"<td>{cs}</td></tr>")
            except Exception:
                pass

        html = f"""<!DOCTYPE html><html lang="it"><head>
<meta charset="UTF-8"><title>Report Nesting</title>
<style>
body{{font-family:sans-serif;background:#f0f2f5;padding:20px;color:#1e1e2e}}
.card{{background:#fff;border-radius:8px;padding:20px;margin-bottom:16px;
       box-shadow:0 2px 8px rgba(0,0,0,.08)}}
h1{{color:#1e66f5}} h2{{color:#313244;margin:16px 0 8px}}
.stats{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:12px 0}}
.stat{{background:#f5f7ff;border-radius:6px;padding:12px;text-align:center}}
.v{{font-size:20px;font-weight:bold;color:#1e66f5}} .l{{font-size:11px;color:#6c7086}}
.good .v{{color:#40a02b}} .warn .v{{color:#df8e1d}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
th{{background:#1e66f5;color:#fff;padding:8px 10px;text-align:left}}
td{{padding:7px 10px;border-bottom:1px solid #e8e8e8}}
tr:hover td{{background:#f5f7ff}}
</style></head><body>
<div class="card">
  <h1>Report Nesting - {doc.Name}</h1>
  <p style="color:#6c7086;font-size:12px">Generato {now} - Advanced Nesting Workbench</p>
  <div class="stats">
    <div class="stat"><div class="v">{len(sheets)}</div><div class="l">Fogli</div></div>
    <div class="stat"><div class="v">{len(parts)}</div><div class="l">Pezzi</div></div>
    <div class="stat good"><div class="v">{eff:.1f}%</div><div class="l">Efficienza</div></div>
    <div class="stat warn"><div class="v">{waste/1e6:.4f}m2</div><div class="l">Scarto</div></div>
  </div>
</div>
<div class="card">
  <h2>Fogli di taglio</h2>
  <table><tr><th>Nome</th><th>Dim (mm)</th><th>Area m2</th>
  <th>Materiale</th><th>Pezzi</th><th>Cavita'</th></tr>
  {s_rows}</table>
</div>
<div class="card">
  <h2>Pezzi</h2>
  <table><tr><th>Nome</th><th>Dim (mm)</th><th>Area mm2</th>
  <th>Posizione</th><th>Cavita'</th></tr>
  {p_rows}</table>
</div>
</body></html>"""

        try:
            with open(fpath, 'w', encoding='utf-8') as f:
                f.write(html)
            FreeCAD.Console.PrintMessage(f"Report: {fpath}\n")
            QMessageBox.information(mw, "Report generato", f"Report salvato:\n{fpath}")
        except Exception as e:
            FreeCAD.Console.PrintError(f"Errore report: {e}\n")

# ----------------------------
# REGISTRAZIONE COMANDI
# ----------------------------
try:
    Gui.addCommand('AdvancedNesting_Export_DXF',    ExportDXFCommand())
    Gui.addCommand('AdvancedNesting_Export_SVG',    ExportSVGCommand())
    Gui.addCommand('AdvancedNesting_Export_Report', ExportReportCommand())
except Exception:
    _log_exc("[register commands] ")
