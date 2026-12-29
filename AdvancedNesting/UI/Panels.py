# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
Panels.py - Pannello di controllo principale per AdvancedNestingWorkbench
Redesign: Tema Chiaro Moderno, Tab "Lista Pezzi" con Anteprima Reale.
"""

from AdvancedNesting.Core import Undo
from AdvancedNesting.Core.Undo import undoable
from AdvancedNesting.Core.PartIdentity import (
    part_key, share_identity, set_excluded, add_cut, active_parts, keys_for_labels,
    reset_layout, report_overlaps)
import FreeCAD
import FreeCADGui as Gui
import json
import os
import sys
import math
import time

_wb = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from AdvancedNesting.qt_compat import (
    Qt, QTimer, QSize, QPointF, QRectF,
    QColor, QFont, QIcon, QPainter, QPen, QBrush, QPixmap, QImage, QPolygonF,
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QSpinBox, QDoubleSpinBox,
    QTableWidget, QTableWidgetItem, QHeaderView,
    QGroupBox, QProgressBar, QComboBox, QCheckBox,
    QFrame, QScrollArea, QSizePolicy, QToolButton,
    QAbstractItemView, QMessageBox, QDockWidget, QTabWidget, QMenu,
    QApplication, QDialog, QLineEdit,
)

from AdvancedNesting.UI.ProgressDialog import NestProgressDialog, ConsoleMirror
from AdvancedNesting.Core.NestingErrors import NestingCancelled

# TEMA CAD/CAM - compatto, piatto, accento blu, barra strumenti scura
STYLE = """
QWidget { background-color: #eceff3; color: #1f2933; font-size: 10px; font-family: 'Segoe UI', 'Noto Sans', 'DejaVu Sans', sans-serif; }
QToolTip { background-color: #2f3640; color: #ffffff; border: 1px solid #5b6b80; padding: 3px; }

QGroupBox { border: 1px solid #c5ccd6; border-radius: 2px; margin-top: 12px; padding-top: 8px; font-weight: bold; color: #3b4654; background-color: #ffffff; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; color: #0b5cad; }

QPushButton { background-color: #f6f8fa; color: #1f2933; border: 1px solid #b7c0cc; border-radius: 2px; padding: 3px 8px; font-size: 10px; }
QPushButton:hover { background-color: #e6f1fb; border-color: #3b82c4; }
QPushButton:pressed { background-color: #cfe3f6; }
QPushButton:checked { background-color: #d6e6f8; border-color: #3b82c4; color: #0b4f8a; font-weight: bold; }
QPushButton:disabled { background-color: #eef0f3; color: #9aa5b1; border-color: #d3d8df; }

/* ── Riga 1: barra strumenti chiara (stile CAD/CAM) ── */
QFrame#topBar { background-color: #f4f6f9; border: none; border-bottom: 2px solid #0b78d1; }
QFrame#topBar QPushButton, QFrame#topBar QToolButton { background-color: transparent; color: #26323f; border: 1px solid transparent; border-radius: 2px; padding: 2px 8px; font-size: 10px; font-weight: 600; }
QFrame#topBar QPushButton:hover, QFrame#topBar QToolButton:hover { background-color: #dcebf9; border-color: #8fb8e0; }
QFrame#topBar QPushButton:pressed, QFrame#topBar QToolButton:pressed { background-color: #bcd8f2; border-color: #0b78d1; }
QFrame#topBar QPushButton:disabled { color: #a3adb8; background-color: transparent; border-color: transparent; }
QFrame#topBar QToolButton::menu-indicator { image: none; }
QFrame#topBar QFrame#tbSep { background-color: #c5ccd6; border: none; min-width: 1px; max-width: 1px; }
QFrame#topBar QLabel { background-color: transparent; }
QLabel#lblTime { font-family: 'Consolas', 'DejaVu Sans Mono', monospace; font-weight: bold; font-size: 10px; color: #0b5cad; background-color: #ffffff; border: 1px solid #b7c0cc; border-radius: 2px; padding: 1px 8px; }

/* ── Riga 2: pulsante di avvio ── */
QFrame#runBar { background-color: #e3e8ee; border: none; border-bottom: 1px solid #c5ccd6; }
QPushButton#btnRun { background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #34a85f, stop:1 #238448); color: #ffffff; border: 1px solid #1b6b3c; border-radius: 3px; font-weight: bold; font-size: 12px; min-height: 30px; padding: 4px 14px; }
QPushButton#btnRun:hover { background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #3fbc6f, stop:1 #2a9553); border-color: #1b6b3c; }
QPushButton#btnRun:pressed { background-color: #1b6b3c; }
QPushButton#btnRun:disabled { background-color: #c9d1d9; color: #f4f6f8; border-color: #b7c0cc; }

QTableWidget { background-color: #ffffff; alternate-background-color: #f5f8fb; gridline-color: #e4e8ee; border: 1px solid #c5ccd6; border-radius: 0px; font-size: 10px; selection-background-color: #cfe3f7; selection-color: #0b2f55; }
QHeaderView::section { background-color: #dfe5ec; color: #2b3541; border: none; border-right: 1px solid #c5ccd6; border-bottom: 1px solid #aab4c0; padding: 3px; font-weight: bold; font-size: 10px; }
QProgressBar { background-color: #dfe5ec; border-radius: 0px; text-align: center; height: 12px; border: 1px solid #b7c0cc; font-size: 9px; }
QProgressBar::chunk { background-color: #0b78d1; }
QSpinBox, QDoubleSpinBox, QComboBox, QLineEdit { background-color: #ffffff; color: #1f2933; border: 1px solid #b7c0cc; border-radius: 2px; padding: 2px; font-size: 10px; }
QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QLineEdit:focus { border-color: #0b78d1; }
QTabWidget::pane { border: 1px solid #c5ccd6; top: -1px; background-color: #ffffff; border-radius: 0px; }
QTabBar::tab { background: #dfe5ec; color: #4a5666; padding: 5px 12px; border: 1px solid #c5ccd6; border-bottom: none; border-top: 2px solid transparent; margin-right: 1px; font-size: 10px; }
QTabBar::tab:hover:!selected { background: #eaf1f8; }
QTabBar::tab:selected { background: #ffffff; border-top: 2px solid #0b78d1; color: #0b5cad; font-weight: bold; }
QScrollArea { border: none; background-color: transparent; }
"""

# ─────────────────────────────────────────────────────────────────────────────
#  FUNZIONE PER GENERARE ANTEPRIMA SHAPE (CON CACHE)
# ─────────────────────────────────────────────────────────────────────────────
_PREVIEW_CACHE = {}

def _get_preview_pixmap(obj, size=64):
    """
    Genera una QPixmap con la proiezione 2D della shape.

    FIX: usa QPainter/QPen/QBrush/QPolygonF importati da qt_compat
    (in precedenza mancavano → anteprima sempre vuota in FreeCAD snap).
    Gestisce compound con molti edge campionando con limite di punti.
    """
    cache_key = (obj.Name, size)
    if cache_key in _PREVIEW_CACHE:
        return _PREVIEW_CACHE[cache_key]

    try:
        if not hasattr(obj, 'Shape') or not obj.Shape:
            return None

        shape = obj.Shape
        bb    = shape.BoundBox
        w_real = bb.XMax - bb.XMin
        h_real = bb.YMax - bb.YMin
        if w_real <= 0 or h_real <= 0:
            return None

        margin    = 4
        draw_size = size - 2 * margin
        scale     = min(draw_size / w_real, draw_size / h_real)

        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.transparent)

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)

        try:
            c = obj.ViewObject.ShapeColor
            color = QColor(int(c[0]*255), int(c[1]*255), int(c[2]*255))
        except Exception:
            color = QColor(80, 130, 200)

        pen = QPen(color.darker(150), 1.2)
        painter.setPen(pen)
        painter.setBrush(QBrush(color))

        # Raccoglie i wire da disegnare — usa Edges diretti se non ci sono Wires
        wires = list(shape.Wires) if shape.Wires else []
        edges_to_draw = list(shape.Edges) if not wires else []

        def _to_screen(px_world, py_world):
            sx = margin + (px_world - bb.XMin) * scale
            sy = size - (margin + (py_world - bb.YMin) * scale)
            return QPointF(sx, sy)

        def _edge_points(edge, max_pts=12):
            """Campiona i punti di un edge — gestisce cerchi chiusi e archi."""
            try:
                cname = type(edge.Curve).__name__ if hasattr(edge, 'Curve') else ''
                if cname in ('Line', 'LineSegment'):
                    return [edge.Vertexes[0].Point, edge.Vertexes[-1].Point]
                # Cerchio/arco/spline: usa discretize
                pts = edge.discretize(Number=min(max_pts, 12))
                if pts:
                    return pts
                # Fallback: punti calcolati sul cerchio manualmente
                if cname == 'Circle':
                    import math
                    c = edge.Curve
                    cx, cy = c.Center.x, c.Center.y
                    r = c.Radius
                    # full circle o arco parziale
                    p1 = edge.FirstParameter
                    p2 = edge.LastParameter
                    n = 12
                    step = (p2 - p1) / n
                    class _Pt:
                        def __init__(self, x, y): self.x = x; self.y = y
                    return [_Pt(cx + r * math.cos(p1 + i * step),
                                cy + r * math.sin(p1 + i * step)) for i in range(n + 1)]
                return [v.Point for v in edge.Vertexes]
            except Exception:
                try:
                    return [v.Point for v in edge.Vertexes]
                except Exception:
                    return []

        # ── Disegna i wire come poligoni chiusi ──────────────────────────────
        for wire in wires:
            pts = []
            for edge in wire.Edges:
                for p in _edge_points(edge):
                    pts.append(_to_screen(p.x, p.y))
            if len(pts) >= 2:
                painter.drawPolygon(QPolygonF(pts))

        # ── Edge isolati (DXF senza topologia wire) ──────────────────────────
        # Strategia: raggruppa gli edge in catene chiuse (contorni) per
        # disegnarli come poligoni invece di segmenti isolati.
        if edges_to_draw:
            # Separa cerchi completi (edge chiusi) da edge aperti
            closed_edges = []
            open_edges = []
            for edge in edges_to_draw:
                try:
                    if edge.Closed:
                        closed_edges.append(edge)
                    else:
                        open_edges.append(edge)
                except Exception:
                    open_edges.append(edge)

            # Cerchi chiusi: disegna come poligono chiuso
            for edge in closed_edges:
                pts = [_to_screen(p.x, p.y) for p in _edge_points(edge)]
                if len(pts) >= 3:
                    painter.drawPolygon(QPolygonF(pts))

            # Edge aperti: raggruppa in catene per connettività (tolleranza 0.5 mm in screen)
            # Costruisce una lista di catene: ogni catena è lista di QPointF
            tol = max(0.5, scale * 0.5)  # tolleranza adattiva
            chains = []  # list of [QPointF, ...]

            for edge in open_edges:
                raw = _edge_points(edge)
                if not raw:
                    continue
                spts = [_to_screen(p.x, p.y) for p in raw]

                def _dist(a, b):
                    return ((a.x() - b.x()) ** 2 + (a.y() - b.y()) ** 2) ** 0.5

                appended = False
                for chain in chains:
                    if _dist(chain[-1], spts[0]) < tol:
                        chain.extend(spts[1:])
                        appended = True
                        break
                    elif _dist(chain[-1], spts[-1]) < tol:
                        chain.extend(reversed(spts[:-1]))
                        appended = True
                        break
                    elif _dist(chain[0], spts[-1]) < tol:
                        chain[:0] = spts[:-1]
                        appended = True
                        break
                    elif _dist(chain[0], spts[0]) < tol:
                        chain[:0] = list(reversed(spts[1:]))
                        appended = True
                        break
                if not appended:
                    chains.append(list(spts))

            # Disegna le catene: chiuse come poligoni, aperte come polilinee
            for chain in chains:
                if len(chain) < 2:
                    continue
                if _dist(chain[0], chain[-1]) < tol * 2:
                    # catena chiusa → poligono
                    painter.drawPolygon(QPolygonF(chain))
                else:
                    # catena aperta → polilinea
                    for k in range(len(chain) - 1):
                        painter.drawLine(chain[k], chain[k + 1])

        painter.end()
        _PREVIEW_CACHE[cache_key] = pixmap
        return pixmap

    except Exception as e:
        FreeCAD.Console.PrintWarning(f"Anteprima: {e}\n")
        return None

# ─────────────────────────────────────────────────────────────────────────────
#  HELPER: base_name e siblings
# ─────────────────────────────────────────────────────────────────────────────
def _base_name(label):
    """Solo per il nome mostrato e per quello delle nuove copie."""
    parts = label.rsplit("_", 1)
    if len(parts) == 2 and parts[1].isdigit():
        return parts[0]
    return label

def _siblings(doc, key):
    return [o for o in doc.Objects
            if hasattr(o, 'PartType') and part_key(o) == key]

# ─────────────────────────────────────────────────────────────────────────────
#  LOGICA CENTRALE: adegua copie reali nel documento
# ─────────────────────────────────────────────────────────────────────────────
@undoable("Quantità pezzo")
def _apply_quantity(doc, master, new_qty):
    try:
        if doc.getObject(master.Name) is None:
            return      # il pezzo e' stato eliminato: niente ricreazione
    except Exception:
        return
    key   = part_key(master)
    # i pezzi già tagliati (grigi) non si toccano
    group = [o for o in _siblings(doc, key) if not is_cut(o)]
    if not group:
        return          # nessun esemplare modificabile: non ricreare
    if is_cut(master):
        master = group[0]
    base  = _base_name(master.Label)
    have  = sum(1 for o in group if not getattr(o, 'NestExcluded', False))
    if new_qty == have: return
    if new_qty == 0:
        # Conserva un esemplare, escluso dal nesting
        for obj in group:
            if obj.Name != master.Name:
                doc.removeObject(obj.Name)
        set_excluded(master, True)
        doc.recompute()
        return
    if getattr(master, 'NestExcluded', False):
        set_excluded(master, False)
        try: master.ViewObject.Visibility = True
        except Exception: pass
        have += 1
    if new_qty > have:
        src = str(getattr(master, 'SourceFile', '') or '')
        has_dxf = bool(src and os.path.isfile(src) and src.lower().endswith('.dxf'))
        try: color = master.ViewObject.ShapeColor
        except Exception: color = (0.4, 0.6, 0.9, 1.0)

        # Pre-load the DXF shape once using the direct ezdxf path (fast, non-blocking)
        # so we don't re-parse the file for every copy.
        cached_dxf_shape = None
        if has_dxf:
            try:
                from AdvancedNesting.Commands.PartCommands import _import_dxf_direct
            except ImportError:
                try:
                    from AdvancedNesting.Commands.PartCommands import _import_dxf_direct
                except ImportError:
                    _import_dxf_direct = None
            if _import_dxf_direct is not None:
                compound, info = _import_dxf_direct(src, getattr(master, 'DXFPiece', 0))
                if compound is not None:
                    cached_dxf_shape = compound
                else:
                    FreeCAD.Console.PrintWarning(
                        f"[qty] Import diretto fallito ({info}), uso copia shape\n"
                    )
            # If direct import failed, fall back to copying master shape
            if cached_dxf_shape is None:
                has_dxf = False  # force shape copy path below

        for _ in range(new_qty - have):
            existing = {o.Label for o in doc.Objects}
            idx = 2
            while f"{base}_{idx}" in existing: idx += 1
            new_label = f"{base}_{idx}"
            try:
                if has_dxf and cached_dxf_shape is not None:
                    import Part
                    # Each copy gets its own independent shape (copy)
                    shape = cached_dxf_shape.copy()
                else:
                    shape = master.Shape.copy()
                new_obj = doc.addObject("Part::Feature", new_label)
                new_obj.Shape = shape
                new_obj.Label = new_label
                share_identity(master, new_obj)
                for prop in ["PartType", "Rotatable", "CostPerUnit", "SourceFile"]:
                    try:
                        if not hasattr(new_obj, prop):
                            ptype = str(master.getTypeIdOfProperty(prop))
                            pdesc = str(master.getDocumentationOfProperty(prop))
                            new_obj.addProperty(ptype, prop, "Part", pdesc)
                        setattr(new_obj, prop, getattr(master, prop))
                    except Exception: pass
                if not hasattr(new_obj, 'Quantity'):
                    new_obj.addProperty("App::PropertyInteger", "Quantity", "Part", "Quantità")
                new_obj.Quantity = 1
                try: new_obj.ViewObject.ShapeColor = color
                except Exception: pass
            except Exception as e: FreeCAD.Console.PrintError(f"Error {new_label}: {e}\n")
    else:
        to_remove = have - new_qty
        by_label = sorted((o for o in group if not getattr(o, 'NestExcluded', False)),
                          key=lambda o: o.Label, reverse=True)
        removed = 0
        for obj in by_label:
            if removed >= to_remove: break
            if obj.Name == master.Name: continue
            try:
                doc.removeObject(obj.Name)
                removed += 1
            except Exception: pass
    # Single recompute at the end (not inside the loop) to avoid UI blocking
    doc.recompute()

# ─────────────────────────────────────────────────────────────────────────────
#  PANNELLO
# ─────────────────────────────────────────────────────────────────────────────
from AdvancedNesting.Core.SheetSelector import MODI
from AdvancedNesting.Core.PartIdentity import (
    is_cut, mark_cut, mark_sheet_cut, paint_cut, summary)

RIEPILOGO = [("richiesti", "Richiesti"), ("tagliati", "Già tagliati"),
             ("attesa", "In attesa di foglio"), ("non_piazzati", "Non piazzati"),
             ("rimasti", "Rimasti da tagliare")]
from AdvancedNesting.Commands.PartCommands import tolleranza_dxf, imposta_tolleranza_dxf

class NestingPanel(QWidget):
    def __init__(self, parent=None):
        super(NestingPanel, self).__init__(parent)
        self.setStyleSheet(STYLE)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._row_spinboxes = {}
        # FIX pezzo che riappare: le caselle (quantita', gap) vengono create
        # una volta per numero di riga e prima si "ricordavano" il pezzo che
        # la riga mostrava alla creazione. Dopo un'eliminazione le righe
        # scorrono e la casella agiva sul pezzo SBAGLIATO (o su uno gia'
        # eliminato, ricreandolo). Ora a ogni refresh si registra il pezzo
        # attuale di ogni riga e la casella lo legge al momento della modifica.
        self._row_masters = {}
        self._row_gap_spinboxes = {}   # {row_index → QDoubleSpinBox per CustomGap}
        self._qty_busy = False  # re-entrancy guard for quantity changes
        self._build_ui()
        self.refresh()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.safe_refresh)
        self._timer.start(3000)

    # pannello nascosto (altro workbench): niente aggiornamenti periodici
    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        self._timer.start(3000)
        self._refresh_lights()
        super().showEvent(event)

    def _build_ui(self):
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(3, 3, 3, 3)
        self.main_layout.setSpacing(3)

        # --- RIGA 1: BARRA STRUMENTI (stile CAD/CAM) ---
        top_frame = QFrame()
        top_frame.setObjectName("topBar")
        top_frame.setFixedHeight(32)
        top_frame.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        top_lay = QHBoxLayout(top_frame)
        top_lay.setContentsMargins(6, 3, 6, 3)
        top_lay.setSpacing(4)

        def _sep():
            f = QFrame()
            f.setObjectName("tbSep")
            f.setFrameShape(QFrame.NoFrame)
            f.setFixedSize(1, 18)
            return f

        # Menu a scomparsa (Dropdown) per opzioni aggiuntive
        self.btn_menu = QToolButton()
        self.btn_menu.setText("☰ Azioni ▾")
        self.btn_menu.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self)
        act_import = menu.addAction("Importa DXF")
        act_import.triggered.connect(self._import_dxf)
        act_clear = menu.addAction("Svuota Parti")
        act_clear.triggered.connect(self._clear_parts)
        menu.addSeparator()
        act_sheet = menu.addAction("Nuovo Foglio")
        act_sheet.triggered.connect(self._create_sheet)
        self.btn_menu.setMenu(menu)
        self.btn_menu.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        top_lay.addWidget(self.btn_menu)
        top_lay.addWidget(_sep())

        # Quick access buttons
        btn_import_fast = QPushButton("⤓ Import DXF")
        btn_import_fast.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_import_fast.setToolTip("Importa velocemente un file DXF")
        btn_import_fast.clicked.connect(self._import_dxf)
        top_lay.addWidget(btn_import_fast)

        # Nesting incrementale: aggiunge SOLO il pezzo selezionato al nest
        # esistente, senza ripetere il calcolo dei pezzi gia' posizionati.
        self.btn_add_nest = QPushButton("＋ Aggiungi")
        self.btn_add_nest.setObjectName("btnAddNest")
        self.btn_add_nest.setToolTip(
            "Aggiunge il pezzo selezionato al nest esistente senza ricalcolarlo tutto"
        )
        self.btn_add_nest.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.btn_add_nest.clicked.connect(self._add_selected_to_nest)
        self.btn_add_nest.setEnabled(False)
        top_lay.addWidget(self.btn_add_nest)

        top_lay.addStretch(1)

        # Tempo dell'ultimo calcolo / calcolo corrente (display tipo "LCD")
        self.lbl_nest_time = QLabel("Tempo: --")
        self.lbl_nest_time.setObjectName("lblTime")
        self.lbl_nest_time.setMinimumWidth(90)
        self.lbl_nest_time.setAlignment(Qt.AlignCenter)
        self.lbl_nest_time.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        top_lay.addWidget(self.lbl_nest_time)
        self._topbar_import = btn_import_fast

        self.main_layout.addWidget(top_frame)

        # --- RIGA 2: PULSANTE DI AVVIO (riga separata, a tutta larghezza) ---
        run_frame = QFrame()
        run_frame.setObjectName("runBar")
        run_frame.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        run_lay = QHBoxLayout(run_frame)
        run_lay.setContentsMargins(6, 6, 6, 6)
        run_lay.setSpacing(0)

        self.run = QPushButton("▶  AVVIA NEST")
        self.run.setObjectName("btnRun")
        self.run.setToolTip("Calcola il nesting di tutti i pezzi sul foglio attivo")
        self.run.setCursor(Qt.PointingHandCursor)
        self.run.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.run.clicked.connect(self._run_nesting)
        run_lay.addWidget(self.run)

        self.btn_new = QPushButton("⟳ NUOVO NEST")
        self.btn_new.setToolTip(
            "Cancella i piazzamenti precedenti e ricalcola solo i pezzi rimasti")
        self.btn_new.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        self.btn_new.clicked.connect(self._new_nest)
        run_lay.addWidget(self.btn_new)

        self.main_layout.addWidget(run_frame)

        # --- AREA CENTRALE (TABS) ---
        self.tabs = QTabWidget()
        
        # Tab 1: Parametri Nesting
        self.tab_nest = QWidget()
        nest_lay = QVBoxLayout(self.tab_nest)
        nest_lay.setContentsMargins(8, 8, 8, 8)
        nest_lay.setSpacing(6)

        # ── Foglio ──────────────────────────────────────────────
        g_sheet = QGroupBox("Foglio di Taglio")
        sl = QGridLayout(g_sheet)
        sl.setSpacing(5)

        sl.addWidget(QLabel("Larghezza × Altezza (mm):"), 0, 0)
        dim_row = QHBoxLayout()
        self.sw = QDoubleSpinBox(); self.sw.setRange(1, 100000); self.sw.setValue(2500)
        self.sw.setDecimals(0); self.sw.setFixedWidth(72)
        self.sw.setToolTip("Larghezza foglio, asse X")
        dim_row.addWidget(self.sw)
        dim_row.addWidget(QLabel("×"))
        self.sh = QDoubleSpinBox(); self.sh.setRange(1, 100000); self.sh.setValue(1250)
        self.sh.setDecimals(0); self.sh.setFixedWidth(72)
        self.sh.setToolTip("Altezza foglio, asse Y")
        dim_row.addWidget(self.sh)
        dim_row.addStretch()
        sl.addLayout(dim_row, 0, 1)

        sl.addWidget(QLabel("Orientamento foglio:"), 1, 0)
        self.sheet_orient = QComboBox()
        self.sheet_orient.addItems(["Landscape — orizzontale", "Portrait — verticale", "Automatico — come il foglio"])
        # Landscape/Portrait descrive SOLO il foglio fisico (X/Y).
        # La direzione del nesting resta separata in self.scan_dir.
        self.sheet_orient.setCurrentIndex(2)
        self.sheet_orient.setToolTip("Orientamento della lamiera: cambia larghezza/altezza del FOGLIO. Non modifica la direzione del nesting.")
        self.sheet_orient.currentIndexChanged.connect(self._on_sheet_orientation_changed)
        sl.addWidget(self.sheet_orient, 1, 1)

        sl.addWidget(QLabel("Materiale:"), 2, 0)
        self.smat = QComboBox()
        self.smat.addItems(["Lamiera Fe","Acciaio Inox","Alluminio",
                            "Acciaio Zincato","Rame","Ottone","Titanio","Altro"])
        self.smat.setEditable(True)
        sl.addWidget(self.smat, 2, 1)

        sl.addWidget(QLabel("Spessore (mm):"), 3, 0)
        self.sthick = QDoubleSpinBox(); self.sthick.setRange(0, 100)
        self.sthick.setDecimals(1); self.sthick.setValue(0.0)
        self.sthick.setToolTip("Spessore lamiera — usato dal Magazzino")
        self.sthick.setFixedWidth(72)
        sl.addWidget(self.sthick, 3, 1)

        sl.addWidget(QLabel("Scelta foglio:"), 4, 0)
        self.sheet_choice = QComboBox()
        for key, text in MODI:
            self.sheet_choice.addItem(text, key)
        self.sheet_choice.setToolTip(
            "Automatica: il foglio più piccolo del magazzino che contiene tutto.\n"
            "Manuale: parte sempre dal foglio impostato qui sopra.")
        sl.addWidget(self.sheet_choice, 4, 1)

        sl.addWidget(QLabel("Chiusura DXF aperti (mm):"), 5, 0)
        self.dxf_tol = QDoubleSpinBox(); self.dxf_tol.setRange(0.0, 2.0)
        self.dxf_tol.setDecimals(2); self.dxf_tol.setSingleStep(0.05)
        self.dxf_tol.setValue(tolleranza_dxf())
        self.dxf_tol.setToolTip("All'importazione unisce gli estremi delle linee più vicini di così.")
        self.dxf_tol.valueChanged.connect(imposta_tolleranza_dxf)
        sl.addWidget(self.dxf_tol, 5, 1)

        nest_lay.addWidget(g_sheet)

        # ── Distanze ────────────────────────────────────────────
        g_dist = QGroupBox("Distanze (mm)")
        dl = QGridLayout(g_dist)
        dl.setSpacing(5)
        dl.addWidget(QLabel("Bordo:"), 0, 0)
        self.spin_border = QDoubleSpinBox(); self.spin_border.setRange(0, 100)
        self.spin_border.setValue(2.0); self.spin_border.setFixedWidth(60)
        dl.addWidget(self.spin_border, 0, 1)
        dl.addWidget(QLabel("Gap pezzi:"), 0, 2)
        self.spin_gap = QDoubleSpinBox(); self.spin_gap.setRange(0, 100)
        self.spin_gap.setValue(2.0); self.spin_gap.setFixedWidth(60)
        self.spin_gap.setToolTip(
            "Gap globale tra tutti i pezzi (mm).\n"
            "Per impostare un gap diverso su un singolo pezzo,\n"
            "usa la colonna 'Gap mm' nella tab Lista Pezzi."
        )
        dl.addWidget(self.spin_gap, 0, 3)

        dl.addWidget(QLabel("Foro minimo sfruttabile:"), 1, 0)
        self.spin_min_hole = QDoubleSpinBox(); self.spin_min_hole.setRange(0, 500)
        self.spin_min_hole.setValue(60.0); self.spin_min_hole.setFixedWidth(60)
        self.spin_min_hole.setSuffix(" mm")
        self.spin_min_hole.setToolTip(
            "Diametro equivalente sotto il quale un foro/cavità reale viene "
            "trattato come materiale pieno (nessun pezzo verrà infilato "
            "dentro, e non verrà considerato una cavità da riempire).\n"
            "Utile per rondelle/pezzi con fori piccoli non sfruttabili: "
            "evita ricerche e confronti geometrici inutili su quei fori.\n"
            "Imposta 0 per disabilitare (tratta sempre i fori reali come "
            "cavità sfruttabili, comportamento precedente)."
        )
        dl.addWidget(self.spin_min_hole, 1, 1)
        nest_lay.addWidget(g_dist)

        # ── Algoritmo ────────────────────────────────────────────
        g_algo = QGroupBox("Algoritmo")
        al = QGridLayout(g_algo)
        al.setSpacing(4)

        al.addWidget(QLabel("Metodo:"), 0, 0)
        self.algo = QComboBox()
        self.algo.addItems(["Bottom to Left", "DeepNest veloce (NFP + genetico)",
                            "DeepNest intensivo (archi in fila)",
                            "Unificato — sagoma reale (nuovo)"])
        self.algo.setCurrentIndex(0)
        self.algo.setToolTip(
            "Bottom to Left: BLF classico veloce, su bounding box.\n"
            "DeepNest: piazzamento su contorno reale (poligono, non bbox) "
            "con No-Fit-Polygon calcolato via somma di Minkowski (Clipper/"
            "pyclipper) e algoritmo genetico che evolve ordine e rotazione "
            "dei pezzi. Più lento ma incastra meglio le forme irregolari.\n"
            "Richiede la libreria 'pyclipper' (installata automaticamente "
            "al primo avvio se manca)."
        )
        al.addWidget(self.algo, 0, 1)

        al.addWidget(QLabel("Direzione:"), 1, 0)
        self.scan_dir = QComboBox()
        self.scan_dir.addItems(["↔ In larghezza (orizzontale)", "↕ In lunghezza (verticale)"])
        self.scan_dir.setCurrentIndex(1)  # Default: verticale (in lunghezza)
        self.scan_dir.setToolTip(
            "Orizzontale: riempie righe da sinistra a destra.\n"
            "Verticale: riempie colonne dal basso in alto (default).\n"
            "Usa Verticale per fogli stretti e alti."
        )
        al.addWidget(self.scan_dir, 1, 1)

        self.chk_diag_rot = QCheckBox("Rotazioni 45°/135°")
        self.chk_diag_rot.setToolTip(
            "Abilita le rotazioni diagonali (45° e 135°) per forme concave\n"
            "(mezzalune, archi, profili a C/L).\n"
            "Aumenta il tempo di calcolo ma permette di piazzare forme\n"
            "che altrimenti non entrano nel foglio."
        )
        al.addWidget(self.chk_diag_rot, 2, 0, 1, 2)

        self.chk_coppie = QCheckBox("Interlock attivo")
        self.chk_coppie.setChecked(True)
        self.chk_coppie.setToolTip(
            "Incastra due pezzi uguali (testa-coda o uno dentro l'altro).\n"
            "Disattivalo se il risultato non ti convince.")
        al.addWidget(self.chk_coppie, 4, 0, 1, 2)
        self.cmb_verso = QComboBox()
        self.cmb_verso.addItems(["Automatico", "0°", "45°", "90°"])
        al.addWidget(self.cmb_verso, 5, 0, 1, 2)

        self.chk_custom_rot_step = QCheckBox("Passo di rotazione personalizzato:")
        self.chk_custom_rot_step.setToolTip(
            "Invece del set fisso di angoli (0/90/180/270, +45/135 se "
            "abilitato sopra), genera automaticamente tutti gli angoli da "
            "0° a 360° con il passo indicato accanto (es. passo 30° → "
            "0,30,60,...,330). Più il passo è fine, più il piazzamento può "
            "essere preciso su forme irregolari, ma aumenta il tempo di "
            "calcolo (ogni angolo in più richiede una rasterizzazione)."
        )
        al.addWidget(self.chk_custom_rot_step, 3, 0)

        self.spin_rot_step = QDoubleSpinBox()
        self.spin_rot_step.setRange(1, 180)
        self.spin_rot_step.setValue(90.0)
        self.spin_rot_step.setSuffix("°")
        self.spin_rot_step.setFixedWidth(70)
        self.spin_rot_step.setEnabled(False)
        self.spin_rot_step.setToolTip(
            "Passo in gradi tra un angolo di prova e il successivo "
            "(editabile: digita direttamente il valore che vuoi, non solo "
            "i preset 45/90)."
        )
        al.addWidget(self.spin_rot_step, 3, 1)
        self.chk_custom_rot_step.toggled.connect(self.spin_rot_step.setEnabled)
        # Il passo personalizzato sostituisce il set fisso: se attivo, la
        # checkbox 45°/135° diventa ridondante (il passo la comprende già
        # se <= 45°) — la disabilitiamo solo visivamente per chiarezza,
        # senza toccarne lo stato salvato.
        self.chk_custom_rot_step.toggled.connect(
            lambda on: self.chk_diag_rot.setEnabled(not on))

        nest_lay.addWidget(g_algo)

        # ── Parametri come POPUP a step ──────────────────────────────────
        # Su richiesta: il tab "Parametri" qui sopra resta come fallback/
        # riferimento (i widget servono ancora al resto del codice: sono
        # letti da _get_engine_params, SheetCommands, ecc.) ma di default è
        # NASCOSTO. Il flusso normale è: premi Invio (o il pulsante) → si
        # apre un popup che chiede le informazioni UNO STEP alla volta
        # (foglio → materiale/spessore → distanze → algoritmo), Invio
        # conferma ogni step e passa al successivo, sull'ultimo step Invio
        # chiude il popup applicando i valori a questi stessi widget.
        for _grp in (g_sheet, g_dist, g_algo):
            _grp.setVisible(False)

        self.lbl_params_summary = QLabel()
        self.lbl_params_summary.setWordWrap(True)
        self.lbl_params_summary.setStyleSheet(
            "color:#495057; padding:4px; background:#f1f3f5; border-radius:4px;")
        nest_lay.addWidget(self.lbl_params_summary)
        self.lbl_lights = QLabel()
        self.lbl_lights.setStyleSheet("padding:4px; font-size:13px;")
        nest_lay.addWidget(self.lbl_lights)

        self.btn_open_params_wizard = QPushButton("⚙ Parametri… (Invio)")
        self.btn_open_params_wizard.setToolTip(
            "Apre i parametri di nesting in un popup, uno step alla volta:\n"
            "1) Dimensioni foglio  2) Materiale/spessore  3) Distanze  "
            "4) Algoritmo.\nPremi Invio per confermare uno step e passare "
            "al successivo.")
        self.btn_open_params_wizard.setDefault(True)
        self.btn_open_params_wizard.setAutoDefault(True)
        self.btn_open_params_wizard.clicked.connect(self._open_params_wizard)
        nest_lay.addWidget(self.btn_open_params_wizard)

        self._load_saved_params()
        self._refresh_params_summary()
        self._connect_param_autosave()

        self.bar = QProgressBar()
        self.bar.setValue(0)
        nest_lay.addWidget(self.bar)
        nest_lay.addStretch()

        self.tabs.addTab(self.tab_nest, "Impostazioni-Nest")

        # Tab 2: Lista Pezzi (New)
        self.tab_parts = QWidget()
        parts_lay = QVBoxLayout(self.tab_parts)
        parts_lay.setContentsMargins(5, 5, 5, 5)
        parts_lay.setSpacing(4)

        # Filtro stato pezzi
        filter_bar = QHBoxLayout()
        filter_bar.setSpacing(4)
        self._parts_filter = "tutti"
        self._unplaced_labels = set()  # pezzi non tagliati dall'ultimo nest

        self._btn_filter_tutti    = QPushButton("Tutti")
        self._btn_filter_tagliati = QPushButton("✅ Tagliati")
        self._btn_filter_da_tagliare = QPushButton("⏳ Da tagliare")
        for btn in [self._btn_filter_tutti, self._btn_filter_tagliati, self._btn_filter_da_tagliare]:
            btn.setCheckable(True)
            btn.setMinimumHeight(22)
            filter_bar.addWidget(btn)
        self._btn_filter_tutti.setChecked(True)
        self._btn_filter_tutti.clicked.connect(lambda: self._set_parts_filter("tutti"))
        self._btn_filter_tagliati.clicked.connect(lambda: self._set_parts_filter("tagliati"))
        self._btn_filter_da_tagliare.clicked.connect(lambda: self._set_parts_filter("da_tagliare"))
        parts_lay.addLayout(filter_bar)

        # Label contatore
        self._parts_count_lbl = QLabel("")
        self._parts_count_lbl.setStyleSheet("font-size:10px; color:#666;")
        parts_lay.addWidget(self._parts_count_lbl)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["", "Anteprima", "Nome Pezzo", "Qtà", "Gap mm"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 20)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
        self.table.setColumnWidth(1, 60)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Fixed)
        self.table.setColumnWidth(3, 50)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Fixed)
        self.table.setColumnWidth(4, 52)
        self.table.horizontalHeader().setToolTip(
            "Gap mm: distanza specifica per questo pezzo.\n"
            "-1 = usa il gap globale (impostato nelle Impostazioni-Nest)."
        )
        self.table.setIconSize(QSize(55, 55))
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setShowGrid(False)
        parts_lay.addWidget(self.table)

        self.tabs.addTab(self.tab_parts, "Lista Pezzi")

        # Tab 3: Magazzino Lamiere
        self.tab_mag = QWidget()
        self._build_magazzino_tab(self.tab_mag)
        self.tabs.addTab(self.tab_mag, "📦 Magazzino")

        self.main_layout.addWidget(self.tabs)

        # --- BARRA DI SCORRIMENTO (Bottom Area) ---
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.scroll_area.setMaximumHeight(20) # Solo per mostrare la barra in basso
        self.main_layout.addWidget(self.scroll_area)

    # ── Impostazioni persistenti (diventano i valori di base) ───────
    def _param_widgets(self):
        return {
            'sw': self.sw, 'sh': self.sh, 'sthick': self.sthick,
            'spin_border': self.spin_border, 'spin_gap': self.spin_gap,
            'spin_min_hole': self.spin_min_hole, 'spin_rot_step': self.spin_rot_step,
        }

    def _collect_params(self):
        d = {k: w.value() for k, w in self._param_widgets().items()}
        d.update({
            'sheet_orient': self.sheet_orient.currentIndex(),
            'smat': self.smat.currentText(),
            'sheet_choice': self.sheet_choice.currentIndex(),
            'algo': self.algo.currentIndex(),
            'scan_dir': self.scan_dir.currentIndex(),
            'diag_rot': self.chk_diag_rot.isChecked(),
            'custom_rot': self.chk_custom_rot_step.isChecked(),
            'interlock': self.chk_coppie.isChecked(),
            'verso': self.cmb_verso.currentIndex(),
        })
        return d

    def _load_saved_params(self):
        """Applica le impostazioni salvate. Al primo avvio usa i valori
        ricavati dall'ultimo log (foglio 500x250, bordo 2, gap 2)."""
        from AdvancedNesting.Core.Prefs import load_panel_settings
        d = load_panel_settings() or {
            'sw': 250, 'sh': 500, 'sheet_orient': 2,   # Automatico
            'spin_border': 2.0, 'spin_gap': 2.0,
            'algo': 1,                                  # DeepNest (NFP + genetico)
            'scan_dir': 1,                              # Direzione in verticale
        }
        try:
            for k, w in self._param_widgets().items():
                if k in d: w.setValue(float(d[k]))
            if 'sheet_orient' in d: self.sheet_orient.setCurrentIndex(int(d['sheet_orient']))
            if 'smat' in d: self.smat.setCurrentText(str(d['smat']))
            if 'sheet_choice' in d: self.sheet_choice.setCurrentIndex(int(d['sheet_choice']))
            if 'algo' in d: self.algo.setCurrentIndex(int(d['algo']))
            if 'scan_dir' in d: self.scan_dir.setCurrentIndex(int(d['scan_dir']))
            if 'diag_rot' in d: self.chk_diag_rot.setChecked(bool(d['diag_rot']))
            if 'custom_rot' in d: self.chk_custom_rot_step.setChecked(bool(d['custom_rot']))
            if 'interlock' in d: self.chk_coppie.setChecked(bool(d['interlock']))
            if 'verso' in d: self.cmb_verso.setCurrentIndex(int(d['verso']))
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"[Prefs] caricamento impostazioni: {e}\n")

    def _save_params(self, *_):
        from AdvancedNesting.Core.Prefs import save_panel_settings
        try:
            save_panel_settings(self._collect_params())
        except Exception:
            pass

    def _connect_param_autosave(self):
        for w in self._param_widgets().values():
            w.valueChanged.connect(self._save_params)
        for c in (self.sheet_orient, self.sheet_choice, self.algo, self.scan_dir):
            c.currentIndexChanged.connect(self._save_params)
        self.smat.currentTextChanged.connect(self._save_params)
        self.chk_diag_rot.toggled.connect(self._save_params)
        self.chk_coppie.toggled.connect(self._save_params)
        self.cmb_verso.currentIndexChanged.connect(self._save_params)
        self.cmb_verso.currentIndexChanged.connect(self._refresh_lights)
        for box in (self.chk_diag_rot, self.chk_coppie):
            box.toggled.connect(self._refresh_lights)
        self.algo.currentIndexChanged.connect(self._refresh_lights)
        self.chk_custom_rot_step.toggled.connect(self._save_params)
        self._save_params()   # fissa subito i valori correnti come base

    def _on_sheet_orientation_changed(self, idx):
        """Cambia l'orientamento FISICO del foglio, senza toccare scan_dir."""
        try:
            w = float(self.sw.value()); h = float(self.sh.value())
            landscape = (idx == 0)
            if idx == 2:
                pass
            elif landscape and w < h:
                self.sw.setValue(h); self.sh.setValue(w)
            elif (not landscape) and w > h:
                self.sw.setValue(h); self.sh.setValue(w)
            self._refresh_params_summary()
        except Exception:
            pass

    def _light_states(self):
        """(nome, acceso, nota) per le lucine della scheda Impostazioni."""
        try:
            workbench = Gui.activeWorkbench().name() == "AdvancedNestingWorkbench"
        except Exception:
            workbench = False
        return [
            ("Advanced Nesting", workbench, ""),
            ("Rotazioni 45°/135°", self.chk_diag_rot.isChecked(), ""),
            ("Interlock", self.chk_coppie.isChecked(),
             f" (coppie: {self.cmb_verso.currentText()})" if self.chk_coppie.isChecked() else ""),
        ]

    def _refresh_lights(self, *_):
        if not hasattr(self, 'lbl_lights'):
            return
        rows = []
        for name, on, note in self._light_states():
            color, state = ("#2f9e44", "attivo") if on else ("#e03131", "disattivo")
            rows.append(f'<span style="color:{color}; font-size:18px">●</span> {name}: <b>{state}</b>{note}')
        self.lbl_lights.setText("<br>".join(rows))

    def _refresh_params_summary(self):
        self._refresh_lights()
        """Aggiorna la riga di riepilogo mostrata sopra al pulsante del
        popup parametri, cosi' si vede a colpo d'occhio l'impostazione
        attuale senza dover riaprire il wizard."""
        try:
            algo_txt = self.algo.currentText()
            scan_txt = "verticale" if self.scan_dir.currentIndex() == 1 else "orizzontale"
            self.lbl_params_summary.setText(
                f"Foglio {self.sw.value():.0f}×{self.sh.value():.0f} mm ({self.sheet_orient.currentText().split(" —")[0]}) — "
                f"{self.smat.currentText()} {self.sthick.value():.1f} mm  |  "
                f"Bordo {self.spin_border.value():.1f}  Gap {self.spin_gap.value():.1f}  |  "
                f"{algo_txt} ({scan_txt})"
            )
        except Exception:
            self.lbl_params_summary.setText("Parametri non ancora impostati.")

    def _open_params_wizard(self):
        """Apre il popup a step per i parametri (foglio → materiale/spessore
        → distanze → algoritmo). Invio conferma ogni step; sull'ultimo step
        Invio chiude il popup e applica i valori ai widget del pannello."""
        try:
            from AdvancedNesting.UI.ParamsWizard import open_params_wizard
            result = open_params_wizard(self)
            if result is not None:
                self._refresh_params_summary()
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"[ParamsWizard] apertura popup: {e}\n")

    def keyPressEvent(self, event):
        # Invio sul pannello (quando il tab "Impostazioni-Nest" è quello attivo e
        # nessun altro widget ha già consumato l'evento) apre il popup a
        # step, come richiesto — invece di dover navigare i controlli
        # inline uno per uno.
        try:
            if (event.key() in (Qt.Key_Return, Qt.Key_Enter) and
                    self.tabs.currentWidget() is self.tab_nest):
                self._open_params_wizard()
                return
        except Exception:
            pass
        super().keyPressEvent(event)

    def resizeEvent(self, event):
        """Adatta i testi dei pulsanti alla larghezza reale del dock."""
        try:
            w = self.width()
            if w < 380:
                self.btn_menu.setText("☰ ▾")
                self._topbar_import.setText("⤓ DXF")
                self.btn_add_nest.setText("＋ Pezzo")
                self.run.setText("▶  AVVIA")
            else:
                self.btn_menu.setText("☰ Azioni ▾")
                self._topbar_import.setText("⤓ Import DXF")
                self.btn_add_nest.setText("＋ Aggiungi")
                self.run.setText("▶  AVVIA NEST")
        except Exception:
            pass
        super(NestingPanel, self).resizeEvent(event)

    def _show_report_view(self):
        """Mostra la finestra Report view di FreeCAD e non la sostituisce."""
        try:
            mw = Gui.getMainWindow()
            docks = mw.findChildren(QDockWidget)
            for dock in docks:
                title = str(dock.windowTitle() or '').strip().lower()
                name = str(dock.objectName() or '').strip().lower()
                if ('report' in title or 'report' in name or
                        name in ('reportview', 'report view')):
                    dock.setVisible(True)
                    dock.show()
                    dock.raise_()
                    return True
            # Fallback per build di FreeCAD che registra il Report view come
            # comando standard ma non lo espone tra i dock trovabili.
            try:
                Gui.runCommand('Std_ViewReport', 0)
                return True
            except Exception:
                pass
        except Exception as e:
            try:
                FreeCAD.Console.PrintWarning(f"[Nesting] Report view non disponibile: {e}\n")
            except Exception:
                pass
        return False

    def safe_refresh(self):
        try:
            # Skip auto-refresh if a quantity change is already in progress
            if self._qty_busy or not self.isVisible() or not self.run.isEnabled(): return
            if FreeCAD.ActiveDocument: self.refresh()
        except Exception: pass

    def _set_parts_filter(self, filtro):
        """Cambia il filtro della lista pezzi e aggiorna i bottoni."""
        self._parts_filter = filtro
        self._btn_filter_tutti.setChecked(filtro == "tutti")
        self._btn_filter_tagliati.setChecked(filtro == "tagliati")
        self._btn_filter_da_tagliare.setChecked(filtro == "da_tagliare")
        self.refresh()

    def segna_pezzi_non_tagliati(self, unplaced_labels):
        """Chiamato dopo il nesting per aggiornare i pezzi non tagliati."""
        self._unplaced_labels = set(unplaced_labels or [])
        self.refresh()

    def refresh(self):
        try:
            doc = FreeCAD.ActiveDocument
            if not doc: return
            all_parts = [o for o in doc.Objects if hasattr(o, 'PartType')]
            seen = {}; masters = []
            for p in all_parts:
                b = part_key(p)
                if b not in seen: seen[b] = p; masters.append(p)

            filtro   = getattr(self, '_parts_filter', 'tutti')
            unplaced = getattr(self, '_unplaced_labels', set())
            # lista_attesa: Labels dei pezzi su fogli senza materiale
            lista_attesa = set(getattr(self, '_lista_attesa', []))

            def _stato(master):
                """
                Ritorna lo stato del pezzo-tipo:
                  'da_tagliare' = non piazzato dal motore (unplaced_labels)
                  'attesa'      = piazzato su foglio senza materiale (lista_attesa)
                  'tagliato'    = piazzato su foglio coperto dallo stock
                  'neutro'      = pre-nest, nessuna informazione
                """
                # Controlla se almeno una copia e' in unplaced
                base = part_key(master)
                # FIX Bug 2: match esatto sul base_name normalizzato,
                # non sottostringa bidirezionale (causava falsi positivi).
                if base in unplaced:
                    return 'da_tagliare'
                # Controlla se almeno una copia e' in lista attesa
                for obj in doc.Objects:
                    if hasattr(obj, 'PartType') and part_key(obj) == base:
                        if obj.Label in lista_attesa:
                            return 'attesa'
                # "tagliato" lo decide solo un taglio confermato (vedi sotto)
                return 'neutro'

            tagliati = {}
            for p in all_parts:
                k = part_key(p)
                tagliati[k] = tagliati.get(k, 0) + getattr(p, 'CutCount', 0)
            stato_nesting = _stato

            def _stato(master):
                k = part_key(master)
                if tagliati.get(k) and all(getattr(o, 'NestExcluded', False)
                                           for o in _siblings(doc, k)):
                    return 'tagliato'
                return stato_nesting(master)

            # Applica filtro
            if filtro == "tagliati":
                masters = [m for m in masters
                           if tagliati.get(part_key(m)) or _stato(m) == 'tagliato']
            elif filtro == "da_tagliare":
                masters = [m for m in masters if _stato(m) != 'tagliato']

            # Contatore header
            tutti_masters = list(seen.values())
            n_attesa  = sum(1 for m in tutti_masters if _stato(m) == 'attesa')
            n_da_tag  = sum(1 for m in tutti_masters if _stato(m) == 'da_tagliare')
            lbl_txt = f"{len(masters)} pezzi"
            if n_attesa > 0:
                lbl_txt += f"  |  ⏳ {n_attesa} in attesa"
            if n_da_tag > 0:
                lbl_txt += f"  |  ❌ {n_da_tag} non piazzati"
            self._parts_count_lbl.setText(lbl_txt)

            # FIX Bug 6: non azzerare _row_spinboxes ma aggiornare solo
            # le chiavi fuori range, evitando race condition durante _qty_busy.
            new_count = len(masters)
            if self.table.rowCount() != new_count:
                self.table.setRowCount(new_count)
                for k in list(self._row_spinboxes.keys()):
                    if k >= new_count:
                        del self._row_spinboxes[k]
                for k in list(self._row_masters.keys()):
                    if k >= new_count:
                        del self._row_masters[k]
                for k in list(self._row_gap_spinboxes.keys()):
                    if k >= new_count:
                        del self._row_gap_spinboxes[k]
            for r in range(len(masters)):
                self.table.setRowHeight(r, 64)
            self._update_summary(doc)

            for i, master in enumerate(masters):
                self._row_masters[i] = master
                base  = part_key(master)
                count = sum(1 for o in _siblings(doc, base)
                            if not getattr(o, 'NestExcluded', False))
                st    = _stato(master)

                # Col 0: indicatore stato
                icona   = {"tagliato": "✅", "attesa": "⏳", "da_tagliare": "❌"}.get(st, "")
                tooltip = {"tagliato": "Tagliato", "attesa": "In attesa (foglio mancante)",
                           "da_tagliare": "Non piazzato dal motore"}.get(st, "")
                if tagliati.get(base):
                    icona = f"{icona} ✂{tagliati[base]}".strip()
                    tooltip = f"{tooltip} · già tagliati: {tagliati[base]}".strip(" ·")
                stato_lbl = QLabel(icona)
                stato_lbl.setAlignment(Qt.AlignCenter)
                stato_lbl.setToolTip(tooltip)
                self.table.setCellWidget(i, 0, stato_lbl)

                # Col 1: Anteprima
                icon_label = QLabel()
                pix = _get_preview_pixmap(master, 55)
                if pix:
                    icon_label.setPixmap(pix)
                else:
                    try:
                        color = master.ViewObject.ShapeColor
                        pix = QPixmap(50, 50)
                        pix.fill(QColor(int(color[0]*255), int(color[1]*255), int(color[2]*255)))
                        icon_label.setPixmap(pix)
                    except: pass
                icon_label.setAlignment(Qt.AlignCenter)
                self.table.setCellWidget(i, 1, icon_label)

                # Colore riga
                bg = {"tagliato": QColor("#e8f5e9"),   # verde
                      "attesa":   QColor("#fff8e1"),   # giallo
                      "da_tagliare": QColor("#fde8e8") # rosso chiaro
                      }.get(st, QColor("#ffffff"))

                # Col 2: Nome
                # base e' la chiave interna (hash): a video va il nome
                it_name = QTableWidgetItem(master.Label)
                it_name.setFlags(it_name.flags() & ~Qt.ItemIsEditable)
                it_name.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
                it_name.setBackground(bg)
                self.table.setItem(i, 2, it_name)

                # Col 3: Quantità
                if i not in self._row_spinboxes:
                    spin = QSpinBox()
                    spin.setRange(0, 999)
                    spin.setAlignment(Qt.AlignCenter)
                    spin.valueChanged.connect(lambda val, r=i: self._on_row_qty_changed(r, val))
                    self.table.setCellWidget(i, 3, spin)
                    self._row_spinboxes[i] = spin

                spin = self._row_spinboxes[i]
                spin.blockSignals(True)
                spin.setValue(count)
                spin.blockSignals(False)

                # Col 4: Gap per singolo pezzo
                # Legge CustomGap corrente dall'oggetto (se presente)
                current_gap = -1.0
                try:
                    cg = getattr(master, 'CustomGap', -1.0)
                    if cg is not None and float(cg) >= 0:
                        current_gap = float(cg)
                except Exception:
                    pass

                if i not in self._row_gap_spinboxes:
                    gap_spin = QDoubleSpinBox()
                    gap_spin.setRange(-1.0, 100.0)
                    gap_spin.setDecimals(1)
                    gap_spin.setSingleStep(0.5)
                    gap_spin.setAlignment(Qt.AlignCenter)
                    gap_spin.setToolTip(
                        "Gap specifico per questo pezzo (mm).\n"
                        "-1 = usa il gap globale delle Impostazioni-Nest."
                    )
                    gap_spin.setSpecialValueText("glob.")  # mostra "glob." invece di -1.0
                    gap_spin.valueChanged.connect(
                        lambda val, r=i: self._on_row_gap_changed(r, val)
                    )
                    self.table.setCellWidget(i, 4, gap_spin)
                    self._row_gap_spinboxes[i] = gap_spin

                gap_spin = self._row_gap_spinboxes[i]
                gap_spin.blockSignals(True)
                gap_spin.setValue(current_gap)
                gap_spin.blockSignals(False)

        except Exception as e: FreeCAD.Console.PrintWarning(f"Refresh error: {e}\n")

    def _live_master(self, row):
        """Pezzo attuale della riga `row`, solo se esiste ancora nel documento."""
        m = self._row_masters.get(row)
        if m is None:
            return None
        try:
            doc = FreeCAD.ActiveDocument
            if doc is None or doc.getObject(m.Name) is None:
                return None
            return m
        except Exception:
            return None

    def _on_row_qty_changed(self, row, new_qty):
        m = self._live_master(row)
        if m is None:
            # La riga non corrisponde piu' a un pezzo esistente: nessuna
            # modifica, si riallinea solo la lista.
            self.refresh()
            return
        self._on_qty_changed(m, new_qty)

    def _on_row_gap_changed(self, row, val):
        m = self._live_master(row)
        if m is None:
            self.refresh()
            return
        self._on_gap_changed(m, part_key(m), val)

    def _on_qty_changed(self, master, new_qty):
        # Re-entrancy guard: prevents recursive calls triggered by
        # doc.recompute() or timer-based safe_refresh during the operation.
        if self._qty_busy:
            return
        self._qty_busy = True
        # Pause the auto-refresh timer while we work so it cannot fire
        # mid-operation and trigger another refresh/signal cycle.
        self._timer.stop()
        try:
            doc = FreeCAD.ActiveDocument
            if not doc: return
            _apply_quantity(doc, master, new_qty)
            self.refresh()
        except Exception as e:
            FreeCAD.Console.PrintError(f"Qty error: {e}\n")
        finally:
            self._qty_busy = False
            self._timer.start(3000)

    @undoable("Gap pezzo")
    def _on_gap_changed(self, master, base_name, val):
        """Salva il CustomGap su tutti gli oggetti del tipo base_name."""
        try:
            doc = FreeCAD.ActiveDocument
            if not doc:
                return
            for obj in doc.Objects:
                if not hasattr(obj, 'PartType'):
                    continue
                if part_key(obj) != base_name:
                    continue
                try:
                    if not hasattr(obj, 'CustomGap'):
                        obj.addProperty('App::PropertyFloat', 'CustomGap', 'Nesting',
                                        'Gap specifico per questo tipo di pezzo (-1 = usa gap globale)')
                    obj.CustomGap = val
                except Exception as e:
                    FreeCAD.Console.PrintWarning(f"  [GapSingolo] {obj.Label}: {e}\n")
            lbl = "glob." if val < 0 else f"{val:.1f} mm"
            FreeCAD.Console.PrintMessage(f"  [GapSingolo] '{base_name}': {lbl}\n")
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"  [GapSingolo] {e}\n")

    def _create_sheet(self):
        try: Gui.runCommand('AdvancedNesting_Sheet_Create', 0)
        except: pass

    def _import_dxf(self):
        try:
            from AdvancedNesting.Commands.PartCommands import ImportDXFCommand
            cmd = ImportDXFCommand()
            cmd.Activated()
            self.refresh()
        except Exception as e: FreeCAD.Console.PrintError(f"Import error: {e}\n")

    @undoable("Svuota parti")
    def _clear_parts(self):
        try:
            doc = FreeCAD.ActiveDocument
            if not doc: return
            from AdvancedNesting.qt_compat import QMessageBox
            if QMessageBox.question(self, "Svuota parti", "Eliminare tutti i pezzi dal documento?",
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
            for p in [o for o in doc.Objects if hasattr(o, 'PartType')]:
                doc.removeObject(p.Name)
            _PREVIEW_CACHE.clear()
            doc.recompute()
            self.refresh()
        except: pass

    # ─────────────────────────────────────────────────────────────────────
    #  MAGAZZINO TAB
    # ─────────────────────────────────────────────────────────────────────

    def _build_magazzino_tab(self, parent):
        """Costruisce il tab Magazzino compatto."""
        lay = QVBoxLayout(parent)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)

        # ── Barra pulsanti ───────────────────────────────────────────────
        # Riga 1: pulsanti principali (aggiungi)
        btn_bar = QHBoxLayout()
        btn_bar.setSpacing(4)

        btn_add = QPushButton("➕ Lamiera")
        btn_add.setToolTip("Aggiungi lamiera nuova")
        btn_add.setMinimumHeight(24)
        btn_add.clicked.connect(self._mag_aggiungi_lamiera)

        btn_sfr = QPushButton("✂️ Sfridio")
        btn_sfr.setToolTip("Aggiungi sfridio manuale")
        btn_sfr.setMinimumHeight(24)
        btn_sfr.clicked.connect(lambda: self._mag_aggiungi_sfridio())

        btn_bar.addWidget(btn_add)
        btn_bar.addWidget(btn_sfr)
        lay.addLayout(btn_bar)

        # Riga 2: pulsanti utilitari (icone)
        util_bar = QHBoxLayout()
        util_bar.setSpacing(3)

        btn_cerca = QPushButton("🔍 Verifica")
        btn_cerca.setToolTip("Verifica foglio attivo nel magazzino")
        btn_cerca.setMinimumHeight(22)
        btn_cerca.clicked.connect(self._mag_verifica_foglio_attivo)

        btn_del = QPushButton("🗑 Rimuovi")
        btn_del.setToolTip("Rimuovi voce selezionata")
        btn_del.setMinimumHeight(22)
        btn_del.clicked.connect(self._mag_rimuovi)

        btn_ref = QPushButton("🔄")
        btn_ref.setToolTip("Aggiorna")
        btn_ref.setFixedWidth(30)
        btn_ref.setMinimumHeight(22)
        btn_ref.clicked.connect(self._mag_refresh)

        util_bar.addWidget(btn_cerca)
        util_bar.addWidget(btn_del)
        util_bar.addStretch()
        util_bar.addWidget(btn_ref)
        lay.addLayout(util_bar)

        # ── Tabella stock compatta ───────────────────────────────────────
        self.mag_table = QTableWidget(0, 5)
        self.mag_table.setHorizontalHeaderLabels(["", "Materiale", "H × L", "Sp.", "Qtà"])
        hh = self.mag_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Fixed);  self.mag_table.setColumnWidth(0, 16)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.Fixed);  self.mag_table.setColumnWidth(2, 85)
        hh.setSectionResizeMode(3, QHeaderView.Fixed);  self.mag_table.setColumnWidth(3, 34)
        hh.setSectionResizeMode(4, QHeaderView.Fixed);  self.mag_table.setColumnWidth(4, 30)
        self.mag_table.verticalHeader().hide()
        self.mag_table.verticalHeader().setDefaultSectionSize(20)
        self.mag_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.mag_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.mag_table.setAlternatingRowColors(True)
        self.mag_table.setMaximumHeight(120)
        lay.addWidget(self.mag_table)

        # ── Analisi Stock compatta ───────────────────────────────────────
        g_analisi = QGroupBox("Analisi Stock")
        g_analisi.setStyleSheet("QGroupBox { font-weight:bold; font-size:10px; margin-top:8px; } QGroupBox::title { top:-2px; }")
        g_lay = QGridLayout(g_analisi)
        g_lay.setSpacing(2)
        g_lay.setContentsMargins(6, 10, 6, 4)

        def _lbl(txt, bold=False):
            l = QLabel(txt)
            s = "font-size:10px;"
            if bold: s += "font-weight:bold;"
            l.setStyleSheet(s)
            return l

        g_lay.addWidget(_lbl("Foglio:"),     0, 0)
        self.mag_lbl_foglio = _lbl("—")
        g_lay.addWidget(self.mag_lbl_foglio, 0, 1, 1, 3)

        g_lay.addWidget(_lbl("Stock:"),      1, 0)
        self.mag_lbl_stock_tipo = _lbl("—")
        g_lay.addWidget(self.mag_lbl_stock_tipo, 1, 1, 1, 3)

        g_lay.addWidget(_lbl("Pezzi:"),      2, 0)
        self.mag_lbl_pezzi_tot = _lbl("—", bold=True)
        g_lay.addWidget(self.mag_lbl_pezzi_tot, 2, 1)
        g_lay.addWidget(_lbl("Nec.:"),       2, 2)
        self.mag_lbl_fogli_nec = _lbl("—", bold=True)
        g_lay.addWidget(self.mag_lbl_fogli_nec, 2, 3)

        g_lay.addWidget(_lbl("In mag.:"),    3, 0)
        self.mag_lbl_fogli_stock = _lbl("—", bold=True)
        g_lay.addWidget(self.mag_lbl_fogli_stock, 3, 1)

        lay.addWidget(g_analisi)

        self.summary_table = QTableWidget(len(RIEPILOGO), 2)
        self.summary_table.setHorizontalHeaderLabels(["Stato", "Pezzi"])
        self.summary_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.summary_table.verticalHeader().hide()
        self.summary_table.verticalHeader().setDefaultSectionSize(20)
        self.summary_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.summary_table.setFixedHeight(130)
        for r, (_, testo) in enumerate(RIEPILOGO):
            self.summary_table.setItem(r, 0, QTableWidgetItem(testo))
            self.summary_table.setItem(r, 1, QTableWidgetItem("0"))
        lay.addWidget(self.summary_table)
        lay.addStretch()

        # ── Banner risultato (una sola riga) ─────────────────────────────
        self.mag_banner = QLabel("")
        self.mag_banner.setAlignment(Qt.AlignCenter)
        self.mag_banner.setWordWrap(True)
        self.mag_banner.setMinimumHeight(36)
        self.mag_banner.setStyleSheet(
            "QLabel { border-radius:4px; padding:6px 8px; font-weight:bold; font-size:10px; }"
        )
        self.mag_banner.hide()
        lay.addWidget(self.mag_banner)

        # ── Pulsanti azione post-nesting ─────────────────────────────────
        act_bar = QHBoxLayout()
        act_bar.setSpacing(4)
        self.btn_scarico = QPushButton("✅ Conferma Taglio")
        self.btn_scarico.setToolTip("Scala il magazzino dei fogli usati nell'ultimo nesting")
        self.btn_scarico.clicked.connect(self._mag_conferma_taglio)
        self.btn_scarico.setEnabled(False)

        self.btn_sfr_auto = QPushButton("✂️ Aggiungi Sfridio")
        self.btn_sfr_auto.setToolTip("Aggiunge al magazzino lo sfridio stimato dall'ultimo nesting")
        self.btn_sfr_auto.clicked.connect(self._mag_aggiungi_sfridio_auto)
        self.btn_sfr_auto.setEnabled(False)

        act_bar.addWidget(self.btn_scarico)
        act_bar.addWidget(self.btn_sfr_auto)
        lay.addLayout(act_bar)

        # Stato interno per i dati dell'ultimo nesting
        self._last_nesting_stats    = None
        self._last_nesting_voce_id  = None
        self._last_sfridio_proposto = None

        self._mag_refresh()

    def _update_summary(self, doc):
        values = summary(doc)
        for r, (key, _) in enumerate(RIEPILOGO):
            self.summary_table.item(r, 1).setText(str(values[key]))

    def _fogli_proposta(self, doc):
        """Fogli del nesting non ancora tagliati, con almeno un pezzo."""
        pieni = {getattr(o, 'NestSheetName', '') for o in active_parts(doc)}
        return [{
            'nome': o.Label,
            'larghezza': float(getattr(o, 'SheetWidth', 0)),
            'altezza':   float(getattr(o, 'SheetHeight', 0)),
            'spessore':  float(getattr(o, 'SheetThickness', 0.0) or 0.0),
            'materiale': str(getattr(o, 'SheetMaterial', '') or ''),
            'stock_id':  str(getattr(o, 'StockID', '') or ''),
        } for o in doc.Objects
            if getattr(o, 'SheetType', '') == 'CuttingSheet' and hasattr(o, 'SheetXOffset')
            and not getattr(o, 'SheetCut', False) and o.Label in pieni]

    def _mag_refresh(self):
        """Ricarica la tabella dal file JSON."""
        try:
            from AdvancedNesting.Commands.MagazzinoManager import get_stock
            stock = get_stock()
            self.mag_table.setRowCount(0)
            for voce in stock:
                r = self.mag_table.rowCount()
                self.mag_table.insertRow(r)
                self.mag_table.setRowHeight(r, 20)

                tipo = voce.get("tipo", "lamiera")
                dot = QTableWidgetItem("🟦" if tipo == "lamiera" else "🟨")
                dot.setToolTip("Lamiera" if tipo == "lamiera" else "Sfridio")
                dot.setTextAlignment(Qt.AlignCenter)
                self.mag_table.setItem(r, 0, dot)

                self.mag_table.setItem(r, 1, QTableWidgetItem(voce.get("materiale", "")))

                dim = f"{voce.get('larghezza',0):.0f}×{voce.get('altezza',0):.0f}"
                it_dim = QTableWidgetItem(dim)
                it_dim.setTextAlignment(Qt.AlignCenter)
                self.mag_table.setItem(r, 2, it_dim)

                it_sp = QTableWidgetItem(f"{voce.get('spessore',0):.1f}")
                it_sp.setTextAlignment(Qt.AlignCenter)
                self.mag_table.setItem(r, 3, it_sp)

                qty_item = QTableWidgetItem(str(voce.get("quantita", 0)))
                qty_item.setTextAlignment(Qt.AlignCenter)
                if voce.get("quantita", 0) == 0:
                    qty_item.setForeground(QColor("#dc3545"))
                self.mag_table.setItem(r, 4, qty_item)

                self.mag_table.item(r, 0).setData(Qt.UserRole, voce["id"])
            # stock cambiato: anche l'analisi del nesting va ricalcolata
            if self._last_nesting_stats is not None:
                self.aggiorna_analisi_magazzino(self._last_nesting_stats)
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"[Magazzino] Refresh errore: {e}\n")

    def _mag_selected_id(self):
        """Restituisce l'id della voce selezionata nella tabella o None."""
        rows = self.mag_table.selectedItems()
        if not rows:
            return None
        row = self.mag_table.currentRow()
        item = self.mag_table.item(row, 0)
        return item.data(Qt.UserRole) if item else None

    def _mag_aggiungi_lamiera(self):
        """Apre dialog per aggiungere una lamiera nuova."""
        self._mag_open_dialog(tipo="lamiera")

    def _mag_aggiungi_sfridio(self, larghezza=None, altezza=None,
                               materiale=None, spessore=None):
        """Apre dialog per aggiungere uno sfridio (con valori pre-compilati opzionali)."""
        self._mag_open_dialog(tipo="sfridio",
                              pre_l=larghezza, pre_h=altezza,
                              pre_mat=materiale, pre_sp=spessore)

    def _mag_open_dialog(self, tipo="lamiera", pre_l=None, pre_h=None,
                         pre_mat=None, pre_sp=None):
        """Dialog unificato per inserimento lamiera / sfridio."""
        from AdvancedNesting.Commands.MagazzinoManager import (
            MATERIALI, SPESSORI_STANDARD, DIMENSIONI_STANDARD,
            aggiungi_lamiera, aggiungi_sfridio
        )

        dlg = QDialog(self)
        dlg.setWindowTitle(
            "Aggiungi Lamiera" if tipo == "lamiera" else "Aggiungi Sfridio"
        )
        dlg.setMinimumWidth(320)
        dlg_lay = QVBoxLayout(dlg)

        form = QWidget()
        fl = QGridLayout(form)
        fl.setSpacing(8)

        # Materiale
        fl.addWidget(QLabel("Materiale:"), 0, 0)
        cmb_mat = QComboBox()
        cmb_mat.addItems(MATERIALI)
        if pre_mat and pre_mat in MATERIALI:
            cmb_mat.setCurrentText(pre_mat)
        fl.addWidget(cmb_mat, 0, 1)

        # Dimensioni
        fl.addWidget(QLabel("Altezza (mm):"), 1, 0)
        spin_l = QDoubleSpinBox()
        spin_l.setRange(10, 20000); spin_l.setDecimals(0)
        spin_l.setValue(pre_l if pre_l else 2500)
        spin_l.setToolTip("Prima dimensione (es: 2500)")
        fl.addWidget(spin_l, 1, 1)

        fl.addWidget(QLabel("Larghezza (mm):"), 2, 0)
        spin_h = QDoubleSpinBox()
        spin_h.setRange(10, 20000); spin_h.setDecimals(0)
        spin_h.setValue(pre_h if pre_h else 1250)
        spin_h.setToolTip("Seconda dimensione (es: 1250)")
        fl.addWidget(spin_h, 2, 1)

        # Preset dimensioni standard
        fl.addWidget(QLabel("Preset dim.:"), 3, 0)
        cmb_dim = QComboBox()
        cmb_dim.addItem("— Personalizzato —")
        for lw, lh in DIMENSIONI_STANDARD:
            cmb_dim.addItem(f"{lw} × {lh}")
        def _apply_preset(idx):
            if idx > 0:
                lw, lh = DIMENSIONI_STANDARD[idx - 1]
                spin_l.setValue(lw); spin_h.setValue(lh)
        cmb_dim.currentIndexChanged.connect(_apply_preset)
        fl.addWidget(cmb_dim, 3, 1)

        # Spessore
        fl.addWidget(QLabel("Spessore (mm):"), 4, 0)
        cmb_sp = QComboBox()
        for s in SPESSORI_STANDARD:
            cmb_sp.addItem(f"{s:.1f}")
        if pre_sp is not None:
            sp_str = f"{pre_sp:.1f}"
            idx_sp = cmb_sp.findText(sp_str)
            if idx_sp >= 0:
                cmb_sp.setCurrentIndex(idx_sp)
        fl.addWidget(cmb_sp, 4, 1)

        # Quantità
        fl.addWidget(QLabel("Quantità:"), 5, 0)
        spin_qty = QSpinBox()
        spin_qty.setRange(1, 9999)
        spin_qty.setValue(1)
        fl.addWidget(spin_qty, 5, 1)

        # Note
        fl.addWidget(QLabel("Note:"), 6, 0)
        if QLineEdit:
            le_note = QLineEdit()
            if tipo == "sfridio":
                le_note.setPlaceholderText("es: sfridio da progetto X")
        else:
            le_note = QComboBox()  # fallback
        fl.addWidget(le_note, 6, 1)

        # Forma dello sfrido
        forma = {'contorno': None, 'fori': None}
        if tipo == "sfridio":
            fl.addWidget(QLabel("Forma:"), 7, 0)
            cmb_forma = QComboBox()
            cmb_forma.addItems(["Rettangolo", "A L", "Sagomato da DXF"])
            fl.addWidget(cmb_forma, 7, 1)
            box_l = QWidget(); gl = QGridLayout(box_l)
            gl.addWidget(QLabel("Parte mancante, lato X (mm):"), 0, 0)
            cut_x = QDoubleSpinBox(); cut_x.setRange(1, 20000); cut_x.setDecimals(0)
            cut_x.setValue(500); gl.addWidget(cut_x, 0, 1)
            gl.addWidget(QLabel("Parte mancante, lato Y (mm):"), 1, 0)
            cut_y = QDoubleSpinBox(); cut_y.setRange(1, 20000); cut_y.setDecimals(0)
            cut_y.setValue(500); gl.addWidget(cut_y, 1, 1)
            gl.addWidget(QLabel("Angolo mancante:"), 2, 0)
            cmb_ang = QComboBox()
            for code, text in [("AD", "In alto a destra"), ("AS", "In alto a sinistra"),
                               ("BD", "In basso a destra"), ("BS", "In basso a sinistra")]:
                cmb_ang.addItem(text, code)
            gl.addWidget(cmb_ang, 2, 1)
            gl.addWidget(QLabel("X = prima misura, Y = seconda misura"), 3, 0, 1, 2)
            fl.addWidget(box_l, 8, 0, 1, 2)
            btn_dxf = QPushButton("Scegli DXF…")
            fl.addWidget(btn_dxf, 9, 0, 1, 2)
            box_l.setVisible(False); btn_dxf.setVisible(False)

            def _forma(idx):
                box_l.setVisible(idx == 1); btn_dxf.setVisible(idx == 2)
                for wdg in (spin_l, spin_h, cmb_dim):
                    wdg.setEnabled(idx != 2)
                dlg.adjustSize()
            cmb_forma.currentIndexChanged.connect(_forma)

            def _scegli_dxf():
                from AdvancedNesting.qt_compat import QFileDialog
                path, _ = QFileDialog.getOpenFileName(dlg, "Contorno sfrido", "", "DXF (*.dxf)")
                if not path:
                    return
                try:
                    from AdvancedNesting.Commands.SfridoShape import contorno_da_dxf
                    contorno, fori, w, h = contorno_da_dxf(path)
                    forma.update(contorno=contorno, fori=fori)
                    spin_l.setValue(w); spin_h.setValue(h)
                    btn_dxf.setText(f"{os.path.basename(path)}  —  {w:.0f}×{h:.0f}, fori: {len(fori)}")
                except Exception as e:
                    QMessageBox.warning(dlg, "DXF", str(e))
            btn_dxf.clicked.connect(_scegli_dxf)

        dlg_lay.addWidget(form)

        # Bottoni OK / Annulla
        btn_box = QWidget()
        bb_lay = QHBoxLayout(btn_box)
        btn_ok = QPushButton("✅ Salva")
        btn_no = QPushButton("Annulla")
        bb_lay.addStretch()
        bb_lay.addWidget(btn_ok)
        bb_lay.addWidget(btn_no)
        btn_no.clicked.connect(dlg.reject)
        dlg_lay.addWidget(btn_box)

        def _salva():
            mat  = cmb_mat.currentText()
            lw   = spin_l.value()
            lh   = spin_h.value()
            sp   = float(cmb_sp.currentText())
            qty  = spin_qty.value()
            note = le_note.text() if hasattr(le_note, 'text') else ""
            try:
                if tipo == "lamiera":
                    aggiungi_lamiera(mat, lw, lh, sp, qty, note)
                else:
                    doc = FreeCAD.ActiveDocument
                    proj = os.path.basename(doc.FileName) if doc and doc.FileName else ""
                    contorno, fori = None, None
                    if cmb_forma.currentIndex() == 1:
                        from AdvancedNesting.Core.SheetShape import contorno_a_l
                        contorno = contorno_a_l(lw, lh, cut_x.value(), cut_y.value(),
                                                cmb_ang.currentData())
                        note = note or "sfrido a L"
                    elif cmb_forma.currentIndex() == 2:
                        if not forma['contorno']:
                            raise ValueError("Scegli prima il file DXF")
                        contorno, fori = forma['contorno'], forma['fori']
                        xs = [p[0] for p in contorno]; ys = [p[1] for p in contorno]
                        lw, lh = max(xs), max(ys)   # misure esatte del contorno
                        note = note or "sfrido sagomato"
                    aggiungi_sfridio(mat, lw, lh, sp, qty, note,
                                     contorno=contorno, fori=fori,
                                     progetto=proj,
                                     foglio_originale=f"{lw:.0f}x{lh:.0f}")
                self._mag_refresh()
                dlg.accept()

                # ── Proponi nuovo nest se ci sono pezzi da tagliare ──────
                if tipo == "lamiera":
                    unplaced = getattr(self, '_unplaced_labels', set())
                    if unplaced:
                        ret = QMessageBox.question(
                            self, "Pezzi da tagliare",
                            f"Hai aggiunto {qty} foglio/i al magazzino.\n"
                            f"Ci sono ancora {len(unplaced)} pezzi da tagliare:\n"
                            f"{chr(10).join(list(unplaced)[:5])}{'...' if len(unplaced) > 5 else ''}\n\n"
                            f"Vuoi avviare un nuovo nesting con i pezzi rimasti?",
                            QMessageBox.Yes | QMessageBox.No
                        )
                        if ret == QMessageBox.Yes:
                            # Passa al tab lista pezzi e seleziona il filtro da tagliare
                            self.tabs.setCurrentWidget(self.tab_parts)
                            self._set_parts_filter("da_tagliare")
                            QMessageBox.information(
                                self, "Pronto",
                                "Verifica i pezzi da tagliare nella lista, poi premi AVVIA NEST."
                            )
            except Exception as e:
                QMessageBox.warning(dlg, "Errore", str(e))

        btn_ok.clicked.connect(_salva)
        dlg.exec_()

    def _mag_rimuovi(self):
        """Rimuove la voce selezionata dopo conferma."""
        from AdvancedNesting.Commands.MagazzinoManager import rimuovi_voce
        vid = self._mag_selected_id()
        if not vid:
            QMessageBox.information(self, "Magazzino", "Seleziona una voce da rimuovere.")
            return
        row = self.mag_table.currentRow()
        mat  = self.mag_table.item(row, 1).text() if self.mag_table.item(row, 1) else "?"
        dim  = self.mag_table.item(row, 2).text() if self.mag_table.item(row, 2) else "?"
        ret = QMessageBox.question(
            self, "Rimuovi voce",
            f"Rimuovere dal magazzino:\n{mat}  {dim}?",
            QMessageBox.Yes | QMessageBox.No
        )
        if ret == QMessageBox.Yes:
            rimuovi_voce(vid)
            self._mag_refresh()

    # ─────────────────────────────────────────────────────────────────────
    #  AGGIORNAMENTO ANALISI (chiamato da NestingCommands dopo il nesting)
    # ─────────────────────────────────────────────────────────────────────

    def aggiorna_analisi_magazzino(self, statistics):
        """
        Aggiorna la sezione analisi nel tab Magazzino dopo un nesting.
        Ogni foglio usato viene confrontato con la SUA voce di magazzino,
        perché un nesting può combinare sfridi e lamiere di misure diverse.
        """
        try:
            from AdvancedNesting.Commands.MagazzinoManager import bilancio_fogli, trova_per_id

            doc = FreeCAD.ActiveDocument
            if not doc:
                return None

            sheets = [o for o in doc.Objects
                      if hasattr(o, 'SheetType') and o.SheetType == "CuttingSheet"]
            if not sheets:
                return None

            pezzi_per_foglio = {}
            for obj in active_parts(doc):
                ns = getattr(obj, 'NestSheetName', '')
                if ns:
                    pezzi_per_foglio.setdefault(ns, []).append(obj)

            fogli = self._fogli_proposta(doc)
            per_nome = {o.Label: o for o in sheets}
            usati = [per_nome[f['nome']] for f in fogli]
            scarico, coperti, mancanti = bilancio_fogli(fogli)

            def conta(elenco):
                gruppi = {}
                for f in elenco:
                    k = f"{f['larghezza']:.0f}×{f['altezza']:.0f}"
                    gruppi[k] = gruppi.get(k, 0) + 1
                return "  +  ".join(f"{n}× {k}" for k, n in gruppi.items())

            voci = [v for v in (trova_per_id(i) for i in scarico) if v]
            fogli_nec   = len(fogli)
            totale      = len(active_parts(doc))
            tagliabili  = sum(len(p) for n, p in pezzi_per_foglio.items() if n in coperti)
            piazzati    = sum(len(pezzi_per_foglio[f['nome']]) for f in fogli)
            non_piazzati = totale - piazzati
            in_attesa   = piazzati - tagliabili
            self._lista_attesa = [o.Label for n, p in pezzi_per_foglio.items()
                                  if n not in coperti for o in p]

            self.mag_lbl_foglio.setText(conta(fogli) or "—")
            self.mag_lbl_fogli_nec.setText(str(fogli_nec))
            self.mag_lbl_pezzi_tot.setText(str(totale))
            self.mag_lbl_stock_tipo.setText(", ".join(
                f"{'Sfrido' if v['tipo'] == 'sfridio' else 'Lamiera'} "
                f"{v['larghezza']:.0f}×{v['altezza']:.0f}" for v in voci)
                or "⚠️ Nessun foglio in magazzino")
            self.mag_lbl_fogli_stock.setText(str(sum(v['quantita'] for v in voci)))

            self._last_scarico = scarico
            self._last_fogli_coperti = coperti
            self._last_nesting_voce_id = voci[0]['id'] if voci else None
            self._last_nesting_stats = dict(statistics)

            righe = []
            if mancanti:
                righe.append(f"🔴  Fogli non in magazzino: {conta(mancanti)}")
            righe.append(f"✅ Tagliabili con lo stock: {tagliabili}/{totale} pezzi")
            if in_attesa:
                righe.append(f"⏳ Lista attesa: {in_attesa} pezzi (foglio mancante)")
            if non_piazzati:
                righe.append(f"❌ Non piazzati: {non_piazzati} pezzi")
            tutto_ok = not (mancanti or non_piazzati)
            if tutto_ok:
                righe.insert(0, "✅  STOCK SUFFICIENTE")
            self.mag_banner.show()
            self.mag_banner.setText("\n".join(righe))
            colori = ("#d1e7dd", "#0f5132") if tutto_ok else ("#f8d7da", "#842029")
            self.mag_banner.setStyleSheet(
                f"QLabel {{ background:{colori[0]}; color:{colori[1]}; "
                f"border-radius:6px; padding:6px; font-weight:bold; }}")

            self.btn_scarico.setEnabled(bool(fogli))
            self._update_summary(doc)

            # Sfrido proposto: parte libera sopra i pezzi dell'ultimo foglio usato
            self._last_sfridio_proposto = None
            if usati and not getattr(usati[-1], 'SheetContour', ''):
                ultimo = usati[-1]
                alto = max(o.Shape.BoundBox.YMax for o in pezzi_per_foglio[ultimo.Label])
                libero = (ultimo.SheetHeight
                          - (alto - float(getattr(ultimo, 'SheetYOffset', 0.0))))
                from AdvancedNesting.Commands.MagazzinoManager import SOGLIA_SFRIDIO_MIN_MM
                if libero >= SOGLIA_SFRIDIO_MIN_MM:
                    self._last_sfridio_proposto = {
                        'valido': True, 'larghezza': float(ultimo.SheetWidth),
                        'altezza': float(int(libero))}
            sfr = self._last_sfridio_proposto
            self.btn_sfr_auto.setEnabled(sfr is not None)
            self.btn_sfr_auto.setText(
                f"✂️ Aggiungi Sfridio {sfr['larghezza']:.0f}×{sfr['altezza']:.0f} mm"
                if sfr else "✂️ Aggiungi Sfridio Rilevato")

            self.tabs.setCurrentWidget(self.tab_mag)
            return voci[0] if voci else None

        except Exception as e:
            FreeCAD.Console.PrintWarning(f"[Magazzino] Analisi errore: {e}\n")
        return None

    def _mag_conferma_taglio(self):
        """Scelta dei fogli → un DXF per foglio → solo allora si registra il taglio."""
        from AdvancedNesting.Commands.MagazzinoManager import bilancio_fogli, trova_per_id
        from AdvancedNesting.Commands.ExportCommands import ExportDXFCommand
        doc = FreeCAD.ActiveDocument
        if not doc:
            return
        try:
            fogli = self._fogli_proposta(doc)
            if not fogli:
                QMessageBox.information(self, "Magazzino", "Nessun foglio da tagliare: esegui un nesting.")
                return

            def mancanti(nomi):
                return [f['nome'] for f in bilancio_fogli(
                    [f for f in fogli if f['nome'] in nomi])[2]]

            info = {}
            for f in fogli:
                voce_id = next(iter(bilancio_fogli([f])[0]), None)
                voce = trova_per_id(voce_id) if voce_id else None
                pezzi = sum(getattr(o, 'NestSheetName', '') == f['nome'] for o in active_parts(doc))
                info[f['nome']] = f"{pezzi} pezzi, " + (
                    f"in magazzino: {voce['quantita']}" if voce else "non disponibile in magazzino")

            esito, autorizzati = {}, set()    # fuori magazzino, confermati

            def registra(nomi):
                esito.update(self._registra_taglio(doc, fogli, nomi, autorizzati))

            if not ExportDXFCommand().Activated(
                    taglio={'info': info, 'mancanti': mancanti,
                            'autorizzati': autorizzati, 'registra': registra}):
                return
        except Exception as exc:
            FreeCAD.Console.PrintError(f"[Taglio] {exc}\n")
            QMessageBox.warning(self, "Taglio non registrato",
                                f"Magazzino e pezzi non sono stati modificati.\n{exc}")
            return
        self._mag_refresh()
        self.aggiorna_analisi_magazzino(self._last_nesting_stats or {})
        self.refresh()
        QMessageBox.information(
            self, "Taglio confermato",
            f"Esportati {esito['fogli']} fogli, registrati {esito['pezzi']} pezzi come tagliati.")

    def _registra_taglio(self, doc, fogli, nomi, autorizzati=()):
        """Scala lo stock e segna tagliati i pezzi dei soli fogli esportati."""
        from AdvancedNesting.Commands.MagazzinoManager import bilancio_fogli, scala_scorte
        scarico, _, mancanti = bilancio_fogli([f for f in fogli if f['nome'] in nomi])
        if any(f['nome'] not in autorizzati for f in mancanti):
            raise RuntimeError("Stock cambiato durante l'esportazione.")
        pezzi = [o for o in active_parts(doc) if getattr(o, 'NestSheetName', '') in nomi]
        lamiere = [o for o in doc.Objects
                   if getattr(o, 'SheetType', '') == 'CuttingSheet' and o.Label in nomi]
        Undo.begin("Conferma taglio")
        ok = False
        try:
            for obj in pezzi:
                mark_cut(obj)
            for sheet in lamiere:
                mark_sheet_cut(sheet)
            scala_scorte(scarico)     # ultimo passo: un solo salvataggio
            ok = True
        finally:
            Undo.end(ok)
        paint_cut(pezzi + lamiere)
        # Annulla riporterebbe i pezzi ma non lo stock: un taglio non si annulla.
        doc.clearUndos()
        return {'fogli': len(lamiere), 'pezzi': len(pezzi)}

    def _mag_aggiungi_sfridio_auto(self):
        """Propone il dialog sfridio pre-compilato con i dati dell'ultimo nesting."""
        if not self._last_sfridio_proposto:
            return
        stats = self._last_nesting_stats or {}
        self._mag_aggiungi_sfridio(
            larghezza=self._last_sfridio_proposto["larghezza"],
            altezza=self._last_sfridio_proposto["altezza"],
            materiale=stats.get("sheet_mat", ""),
            spessore=stats.get("sheet_sp", 0.0),
        )

    def _mag_verifica_foglio_attivo(self):
        """
        Verifica manualmente la corrispondenza tra il foglio attivo
        (dimensioni nel tab Parametri) e il magazzino.
        Utile per diagnosticare perché non viene trovata la corrispondenza.
        """
        from AdvancedNesting.Commands.MagazzinoManager import trova_corrispondenza, get_stock

        # Legge dimensioni dal tab Parametri (sempre aggiornate)
        sw  = self.sw.value()
        sh  = self.sh.value()
        sp  = self.sthick.value()
        mat = self.smat.currentText().strip()

        # Aggiorna le label foglio
        desc = f"{sw:.0f} × {sh:.0f} mm"
        if sp > 0:  desc += f"  sp.{sp:.1f}mm"
        if mat:     desc += f"  [{mat}]"
        self.mag_lbl_foglio.setText(desc)

        stock = get_stock()
        if not stock:
            self.mag_lbl_stock_tipo.setText("⚠️ Magazzino vuoto")
            self.mag_lbl_fogli_stock.setText("0")
            self.mag_banner.show()
            self.mag_banner.setText(
                "Il magazzino è vuoto.\nAggiungi lamiere con il pulsante ➕"
            )
            self.mag_banner.setStyleSheet(
                "QLabel { background:#fff3cd; color:#856404; border-radius:6px; padding:6px; font-weight:bold; }"
            )
            return

        voce = trova_corrispondenza(sw, sh, sp, mat)

        self.mag_banner.show()
        if voce:
            tipo_str = "🟦 Lamiera" if voce["tipo"] == "lamiera" else "🟨 Sfridio"
            self.mag_lbl_stock_tipo.setText(f"{tipo_str}  —  {voce['materiale']}  sp.{voce['spessore']:.1f}mm")
            self.mag_lbl_fogli_stock.setText(str(voce["quantita"]))
            self._last_nesting_voce_id = voce["id"]
            self.mag_banner.setText(
                f"✅  Corrispondenza trovata!\n"
                f"{voce['materiale']}  {voce['larghezza']:.0f}×{voce['altezza']:.0f}  "
                f"sp.{voce['spessore']:.1f}mm  —  Qtà: {voce['quantita']}"
            )
            self.mag_banner.setStyleSheet(
                "QLabel { background:#d1e7dd; color:#0f5132; border-radius:6px; padding:6px; font-weight:bold; }"
            )
        else:
            self.mag_lbl_stock_tipo.setText(f"⚠️ Nessuna corrispondenza per: {desc}")
            self.mag_lbl_fogli_stock.setText("0")
            # Mostra cosa c'è in magazzino per aiutare l'utente
            suggerimenti = "\n".join(
                f"  • {v['materiale']}  {v['larghezza']:.0f}×{v['altezza']:.0f}  sp.{v['spessore']:.1f}mm  (qtà:{v['quantita']})"
                for v in stock[:5]
            )
            self.mag_banner.setText(
                f"⚠️  Nessuna corrispondenza per: {desc}\n\n"
                f"Nel magazzino ci sono:\n{suggerimenti}"
            )
            self.mag_banner.setStyleSheet(
                "QLabel { background:#fff3cd; color:#856404; border-radius:6px; padding:6px; font-weight:bold; }"
            )

    def _format_elapsed(self, seconds):
        seconds = max(0.0, float(seconds or 0.0))
        if seconds < 60.0:
            return f"{seconds:.2f} s"
        m = int(seconds // 60)
        sec = seconds - m * 60
        return f"{m} min {sec:05.2f} s"

    def _start_nest_timer(self):
        self._nest_started_at = time.perf_counter()
        if not hasattr(self, '_nest_elapsed_timer'):
            self._nest_elapsed_timer = QTimer(self)
            self._nest_elapsed_timer.timeout.connect(self._refresh_nest_timer)
        self._nest_elapsed_timer.start(100)
        self._refresh_nest_timer()

    def _refresh_nest_timer(self):
        started = getattr(self, '_nest_started_at', None)
        if started is not None:
            self.lbl_nest_time.setText("Tempo: " + self._format_elapsed(time.perf_counter() - started))

    def _stop_nest_timer(self):
        started = getattr(self, '_nest_started_at', None)
        elapsed = (time.perf_counter() - started) if started is not None else 0.0
        try:
            if hasattr(self, '_nest_elapsed_timer'):
                self._nest_elapsed_timer.stop()
        except Exception:
            pass
        self.lbl_nest_time.setText("Tempo: " + self._format_elapsed(elapsed))
        self._last_nesting_elapsed = elapsed
        return elapsed

    def _has_existing_nest(self):
        """True se nel documento esiste almeno un pezzo gia' assegnato a un foglio."""
        doc = FreeCAD.ActiveDocument
        if not doc:
            return False
        for obj in doc.Objects:
            if not hasattr(obj, 'PartType'):
                continue
            try:
                if getattr(obj, 'NestSheetName', '').strip():
                    return True
            except Exception:
                pass
        return False

    def _add_selected_to_nest(self):
        """Inserimento incrementale: calcola solo il pezzo selezionato."""
        doc = FreeCAD.ActiveDocument
        if not doc:
            QMessageBox.warning(self, "Aggiungi al Nest", "Nessun documento FreeCAD attivo.")
            return

        sel = list(Gui.Selection.getSelection())
        parts = [o for o in sel if hasattr(o, 'PartType') and hasattr(o, 'Shape')]
        if len(parts) != 1:
            QMessageBox.information(
                self, "Aggiungi al Nest",
                "Seleziona un solo pezzo NON ancora inserito nel nest e premi di nuovo il pulsante."
            )
            return

        if any(getattr(o, 'SheetCut', False) for o in doc.Objects):
            QMessageBox.information(self, "Aggiungi al Nest",
                                    "Ci sono fogli già tagliati: premi NUOVO NEST.")
            return

        new_part = parts[0]
        try:
            if getattr(new_part, 'NestSheetName', '').strip():
                QMessageBox.information(
                    self, "Aggiungi al Nest",
                    f"Il pezzo '{new_part.Label}' è già presente nel nest."
                )
                return
        except Exception:
            pass

        if not self._has_existing_nest():
            QMessageBox.information(
                self, "Aggiungi al Nest",
                "Non c'è ancora un nest salvato. Esegui prima 'AVVIA NEST'."
            )
            return

        self.btn_add_nest.setEnabled(False)
        self.run.setEnabled(False)
        self.bar.setValue(5)
        self._show_report_view()
        QApplication.processEvents()
        # Timer interno usato solo per misurare; nessun aggiornamento live.
        self._start_nest_timer()

        # Esecuzione differita, come per il nesting completo, per permettere
        # alla finestra di comparire prima del calcolo.
        self._incremental_part = new_part
        QTimer.singleShot(100, self._exec_incremental_nest)

    def _exec_incremental_nest(self):
        """Ricostruisce SOLO la mappa di occupazione esistente e inserisce un pezzo."""
        dlg = None
        try:
            from AdvancedNesting.Commands.NestingEngine import NestingEngine
            from FreeCAD import Placement, Vector, Rotation

            doc = FreeCAD.ActiveDocument
            new_part = getattr(self, '_incremental_part', None)
            if doc is None or new_part is None:
                raise RuntimeError("Pezzo da aggiungere non disponibile.")

            sheets = [o for o in doc.Objects if hasattr(o, 'SheetType')]
            if not sheets:
                raise RuntimeError("Nessun foglio di nesting trovato.")

            border = float(self.spin_border.value())
            gap = float(self.spin_gap.value())
            scan_dir = 'vertical' if getattr(self, 'scan_dir', None) and self.scan_dir.currentIndex() == 1 else 'horizontal'

            # Parametri gap per pezzo, identici al nesting completo.
            per_piece_gaps = {}
            for obj in doc.Objects:
                if not hasattr(obj, 'PartType'):
                    continue
                try:
                    cg = float(getattr(obj, 'CustomGap', -1.0))
                    if cg >= 0:
                        per_piece_gaps[part_key(obj)] = cg   # come nel nesting completo
                except Exception:
                    pass

            angles = self._compute_rotation_angles(single_part=new_part)

            engine = NestingEngine(
                sheets[0], [new_part], gap_between=gap,
                border_margin=border, rotation_angles=angles,
                per_piece_gaps=per_piece_gaps, scan_direction=scan_dir,
                progress_callback=None,
                cancel_check=None,
                min_fillable_hole_mm=(
                    self.spin_min_hole.value()
                    if hasattr(self, 'spin_min_hole') else None)
            )

            # Ricostruisce esclusivamente la struttura 'rects' dai pezzi già
            # posizionati. NON richiama il nesting su questi pezzi.
            shared = []
            for si, sheet_obj in enumerate(sheets):
                x_off = float(getattr(sheet_obj, 'SheetXOffset', 0.0))
                y_off = float(getattr(sheet_obj, 'SheetYOffset', 0.0))
                width, height = engine._read_sheet_size(sheet_obj)
                engine._res_w = max(engine._res_w, width)
                engine._res_h = max(engine._res_h, height)
                rects = []
                label = getattr(sheet_obj, 'Label', f'Foglio{si+1}')
                for obj in doc.Objects:
                    if obj is new_part or not hasattr(obj, 'PartType'):
                        continue
                    try:
                        ns = getattr(obj, 'NestSheetName', '')
                        if not ns or ns != label:
                            continue
                        bb = obj.Shape.BoundBox
                        w, h = float(bb.XLength), float(bb.YLength)
                        if w <= 0 or h <= 0:
                            continue
                        cx = float(bb.XMin + bb.XLength / 2.0 - x_off)
                        cy = float(bb.YMin + bb.YLength / 2.0 - y_off)
                        ang = engine._placement_rotation_deg(obj)
                        rects.append(engine._make_placed_entry(obj, cx, cy, w, h, ang))
                        engine._placed_obj_by_key[(round(cx, 0), round(cy, 0))] = obj
                    except Exception as e:
                        FreeCAD.Console.PrintWarning(
                            f"  [Incremental] Impossibile leggere {getattr(obj,'Label','?')}: {e}\n"
                        )
                shared.append({'x_off': x_off, 'y_off': y_off, 'rects': rects,
                               'label': label, 'sheet_obj': sheet_obj,
                               'width': width, 'height': height,
                               'stock_id': str(getattr(sheet_obj, 'StockID', '') or '')})

            for s, sheet_obj in zip(shared, sheets):
                raw = getattr(sheet_obj, 'SheetContour', '')
                if raw:
                    contorno, fori = json.loads(raw)
                    blocked = engine._blocked_entries(
                        contorno, fori, s['width'], s['height'], s['x_off'], s['y_off'])
                    s['rects'].extend(blocked)
                    s['blocked'] = blocked
                    s['shape'] = (contorno, fori)
            engine._shared_sheets = shared
            engine._last_sheets = shared
            FreeCAD.Console.PrintMessage(
                f"\n[INCREMENTAL NEST] Inserimento solo di: {new_part.Label}\n"
                f"  Pezzi già presenti mantenuti: {sum(len(s['rects']) for s in shared)}\n"
            )

            self._show_report_view()
            engine.pack_bottom_left()
            doc.recompute()
            self.bar.setValue(100)
            FreeCAD.Console.PrintMessage(
                f"[INCREMENTAL NEST] ✔ {new_part.Label} aggiunto al Nest\n"
            )
            try:
                self.aggiorna_analisi_magazzino(engine.statistics)
            except Exception:
                pass

        except NestingCancelled:
            FreeCAD.Console.PrintWarning("[Incremental Nest] Interrotto dall'utente\n")
            self.bar.setValue(0)
        except Exception as e:
            FreeCAD.Console.PrintError(f"[Incremental Nest] {e}\n")
            QMessageBox.warning(self, "Aggiungi al Nest", str(e))
        finally:
            elapsed = self._stop_nest_timer()
            try:
                FreeCAD.Console.PrintMessage(
                    f"[Nesting] TEMPO TOTALE AGGIUNTA AL NEST: {self._format_elapsed(elapsed)}\n"
                )
            except Exception:
                pass
            self._show_report_view()
            self.run.setEnabled(True)
            self.btn_add_nest.setEnabled(self._has_existing_nest())
            self._incremental_part = None

    def _compute_rotation_angles(self, doc=None, single_part=None):
        """
        Genera la lista di angoli di prova in base ai controlli UI:
          - passo personalizzato (chk_custom_rot_step + spin_rot_step): se
            attivo, sostituisce interamente il set fisso con 0,step,2*step,...
            fino a 360° (esclusa).
          - altrimenti: set fisso 0/90/180/270 (+45/135 se chk_diag_rot).

        Angoli suggeriti per-pezzo (proprietà SuggestedAngles, calcolati dal
        DXFAnalyzer per forme concave come mezzelune/T/archi):
          - se `single_part` è dato (nesting incrementale di UN solo pezzo),
            i suoi eventuali SuggestedAngles vengono aggiunti qui: non c'è
            fusione con altre forme perché c'è un solo pezzo in gioco.
          - se invece si passa `doc` (nesting dell'intero piano, più pezzi/
            forme), qui NON vengono più fusi gli angoli suggeriti di TUTTI
            i pezzi in un'unica lista globale (bug corretto: con più forme
            diverse ogni pezzo veniva testato anche sugli angoli suggeriti
            per forme completamente diverse dalla sua, moltiplicando 2-4x
            il lavoro di ricerca del motore senza beneficio). La lista
            restituita in questo caso è solo la base comune: è
            NestingEngine._angles_for(part) che, per OGNI pezzo, la somma
            ai SOLI SuggestedAngles di quel pezzo, leggendoli direttamente
            dalla proprietà dell'oggetto.
        """
        use_custom = (hasattr(self, 'chk_custom_rot_step') and
                      self.chk_custom_rot_step.isChecked())
        if use_custom:
            try:
                step = float(self.spin_rot_step.value())
            except Exception:
                step = 90.0
            step = max(1.0, min(180.0, step))
            n = max(1, int(round(360.0 / step)))
            angles = sorted({round((i * 360.0 / n), 3) for i in range(n)})
        else:
            angles = [0, 90, 180, 270]
            if hasattr(self, 'chk_diag_rot') and self.chk_diag_rot.isChecked():
                angles = [0, 45, 90, 135, 180, 270]

        if single_part is not None:
            try:
                sa = getattr(single_part, 'SuggestedAngles', '')
                if sa and sa != 'NONE':
                    for tok in sa.split(','):
                        try:
                            a = float(tok.strip())
                            if a not in angles:
                                angles.append(a)
                        except Exception:
                            pass
                angles.sort()
            except Exception:
                pass
        return angles

    def _new_nest(self):
        doc = FreeCAD.ActiveDocument
        if not doc:
            return
        if active_parts(doc):
            self._run_nesting()
            return
        # niente da ricalcolare: si pulisce soltanto
        Undo.begin("Nuovo Nest")
        ok = False
        try:
            reset_layout(doc)
            ok = True
        finally:
            Undo.end(ok)
        self._lista_attesa, self._unplaced_labels = [], set()
        self.btn_scarico.setEnabled(False)
        self.mag_banner.hide()
        self.refresh()
        QMessageBox.information(self, "Nuovo Nest", "Non ci sono pezzi rimasti da tagliare.")

    def _run_nesting(self):
        doc = FreeCAD.ActiveDocument
        if doc and not active_parts(doc):
            QMessageBox.information(self, "Avvio Nest", "Non ci sono pezzi da tagliare.")
            return
        self.btn_new.setEnabled(False)
        self.run.setEnabled(False)
        self.bar.setValue(5)

        # Mantieni il Report view nativo di FreeCAD come log principale.
        # Niente popup/ConsoleMirror: il tempo viene mostrato SOLO alla fine.
        self._show_report_view()
        QApplication.processEvents()
        self._start_nest_timer()
        # ── Prima annulla il vecchio nest ────────────────────────────────────
        # Replica esattamente la logica di ClearNestCommand:
        #   1. Rimuove tutte le copie create dal nesting precedente
        #   2. Rimette le parti originali in griglia (Placement reset)
        # Senza il punto 2 le originali restano dove le ha messe il nesting
        # precedente e il nuovo nest parte da posizioni sbagliate.
        try:
            from FreeCAD import Placement, Vector, Rotation
            doc = FreeCAD.ActiveDocument
            if doc:
                Undo.begin("Nesting")
                for obj in doc.Objects:
                    if hasattr(obj, 'PartType') and hasattr(obj, 'NestSheetName'):
                        obj.NestSheetName = ''
                self._last_fogli_coperti = set()
                self.mag_banner.hide()
                self._lista_attesa = []
                self._unplaced_labels = set()
                self.btn_scarico.setEnabled(False)
                n = reset_layout(doc)
                FreeCAD.Console.PrintMessage(f"  [AutoReset] {n} parti disposte in griglia\n")
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"  [AutoReset] {e}\n")
        self.bar.setValue(20)
        QTimer.singleShot(100, self._exec_nest)

    def _exec_nest(self):
        dlg = mirror = None
        ok = True
        _prep_t0 = time.monotonic() if 'time' in globals() else None
        try:
            idx = self.algo.currentIndex()
            doc = FreeCAD.ActiveDocument
            border = self.spin_border.value()
            gap = self.spin_gap.value()
            sheets = [o for o in doc.Objects if hasattr(o, 'SheetType')]
            parts = active_parts(doc)

            # ── AUTO-CREAZIONE FOGLIO STANDARD (1250x2500) ───────────────
            # Se non esiste NESSUN foglio (né creato a mano né da un nest
            # precedente), lo crea automaticamente con le misure standard
            # cosi' il tasto "Avvio Nest" funziona anche senza passare
            # prima da "Crea Foglio". Se un foglio esiste gia' (a mano o
            # no), non viene toccato: si usa quello esistente.
            if not sheets:
                try:
                    from AdvancedNesting.Commands.SheetCommands import _create_or_update_sheet
                    STD_WIDTH, STD_HEIGHT = 2500.0, 1250.0
                    auto_sheet = _create_or_update_sheet(doc, STD_WIDTH, STD_HEIGHT)
                    doc.recompute()
                    FreeCAD.Console.PrintMessage(
                        f"  [Foglio] Nessun foglio presente — creato automaticamente "
                        f"{STD_WIDTH:.0f}x{STD_HEIGHT:.0f} mm ({auto_sheet.Label})\n"
                    )
                    sheets = [o for o in doc.Objects if hasattr(o, 'SheetType')]
                except Exception as e:
                    FreeCAD.Console.PrintWarning(
                        f"  [Foglio] Creazione automatica fallita: {e}\n"
                    )
                    QMessageBox.warning(self, "Errore", "Nessun foglio trovato.")
                    return

            if not parts:
                QMessageBox.warning(self, "Errore", "Nessun pezzo trovato.")
                return

            # Aggiorna spessore e materiale sul foglio attivo
            try:
                sh_obj = sheets[0]
                if hasattr(sh_obj, 'SheetThickness'):
                    sh_obj.SheetThickness = self.sthick.value()
                if hasattr(sh_obj, 'SheetMaterial'):
                    sh_obj.SheetMaterial = self.smat.currentText()
                if not hasattr(sh_obj, 'SheetChoice'):
                    sh_obj.addProperty('App::PropertyString', 'SheetChoice', 'Magazzino', '')
                sh_obj.SheetChoice = self.sheet_choice.currentData()
                if not hasattr(sh_obj, 'SheetOrientation'):
                    sh_obj.addProperty('App::PropertyString', 'SheetOrientation', 'Magazzino', '')
                sh_obj.SheetOrientation = ('landscape', 'portrait', '')[
                    self.sheet_orient.currentIndex()]
            except Exception:
                pass

            scan_dir = 'vertical' if getattr(self, 'scan_dir', None) and self.scan_dir.currentIndex() == 1 else 'horizontal'

            # ── Gap per singolo pezzo ────────────────────────────────────
            # Raccoglie CustomGap per base_name se definito, altrimenti usa gap globale
            per_piece_gaps = {}
            try:
                for obj in doc.Objects:
                    if not hasattr(obj, 'PartType'):
                        continue
                    cg = getattr(obj, 'CustomGap', -1.0)
                    if cg >= 0:
                        base = part_key(obj)
                        per_piece_gaps[base] = cg
                if per_piece_gaps:
                    FreeCAD.Console.PrintMessage(
                        f"  [GapSingolo] Gap personalizzati: {per_piece_gaps}\n"
                    )
            except Exception:
                pass

            # ── Angoli da suggeriti ─────────────────────────────────────
            angles = self._compute_rotation_angles(doc=doc)
            if _prep_t0 is not None:
                FreeCAD.Console.PrintMessage(
                    f"  [Preparazione UI] reset + parametri + preparazione: {time.monotonic()-_prep_t0:.2f}s\n")

            # Popup originale "Esecuzione in corso": deve comparire subito
            # dopo AVVIA NEST e seguire realmente il calcolo.
            dlg = None
            mirror = None
            try:
                mw = Gui.getMainWindow()
                dlg = NestProgressDialog(mw, title="Nesting in corso…")
                mirror = ConsoleMirror(dlg)
                mirror.install()
                dlg.show()
                QApplication.processEvents()
            except Exception as pe:
                FreeCAD.Console.PrintWarning(f"[Nesting] Popup non disponibile: {pe}\n")
                dlg = None
                mirror = None

            from AdvancedNesting.Commands.NestingEngine import NestingEngine
            engine = NestingEngine(sheets[0], parts, gap_between=gap,
                                   border_margin=border,
                                   rotation_angles=angles,
                                   per_piece_gaps=per_piece_gaps,
                                   scan_direction=scan_dir,
                                   progress_callback=(dlg.set_progress if dlg else None),
                                   cancel_check=((lambda: dlg.cancel_requested) if dlg else None),
                                   min_fillable_hole_mm=(
                                       self.spin_min_hole.value()
                                       if hasattr(self, 'spin_min_hole') else None))
            engine.archi_in_fila = idx == 2
            engine.pair_interlock = self.chk_coppie.isChecked()
            engine.pair_orientation = (None, 0, 45, 90)[self.cmb_verso.currentIndex()]
            engine.uniform_45_seeds = self.chk_diag_rot.isChecked()
            if idx == 3:
                engine.pack_unified()
            elif idx in (1, 2):
                # DeepNest — NFP via somma di Minkowski (pyclipper) + GA.
                # Ripiega su Bottom-Left Fill da solo se pyclipper manca
                # (vedi pack_deepnest()).
                engine.pack_deepnest()
            else:
                # Bottom-Left Fill (BLF)
                engine.pack_bottom_left()

            self.bar.setValue(100)
            doc.recompute()
            report_overlaps(doc)
            if dlg:
                dlg.mark_finished(True, "✔ Nesting completato")
                try:
                    dlg.append_log("\n⏱ Calcolo completato. Tempo totale disponibile nel riepilogo finale.\n")
                except Exception:
                    pass

            # ── Aggiorna analisi magazzino ──────────────────────────────
            try:
                stats = engine.statistics if engine else {}
                # FIX Bug 1: non sovrascrivere parts_placed con il totale
                # quando il motore e' CavitaV2 (engine=None) — le statistiche
                # vere non sono disponibili, usiamo il conteggio reale ma
                # senza gonfiare parts_placed con i pezzi non piazzati.
                if not engine:
                    all_parts_doc = [o for o in doc.Objects if hasattr(o, 'PartType')]
                    stats.setdefault('parts_placed', len(all_parts_doc))
                    stats.setdefault('parts_failed', 0)
                    stats.setdefault('unplaced_labels', [])
                voce = self.aggiorna_analisi_magazzino(stats)

                # ── Calcola lista_attesa e unplaced ──────────────────────
                # Lista attesa: pezzi piazzati su fogli senza materiale
                coperti = getattr(self, '_last_fogli_coperti', set())
                lista_attesa = [
                    obj.Label for obj in doc.Objects
                    if hasattr(obj, 'PartType')
                    and getattr(obj, 'NestSheetName', '')
                    and obj.NestSheetName not in coperti]

                # Non piazzati affatto dal motore
                unplaced_motore = stats.get("unplaced_labels", [])
                da_tagliare = keys_for_labels(doc, unplaced_motore)

                # FIX Bug 3: tieni _lista_attesa e _unplaced_labels separati.
                # Unirli causava tutti i pezzi in attesa a comparire come
                # non-piazzati (icona rosso invece di giallo).
                self._lista_attesa   = lista_attesa
                self._da_tagliare    = da_tagliare
                self._unplaced_labels = set(da_tagliare)
                # NON chiamare segna_pezzi_non_tagliati con l'unione:
                # refresh() legge _lista_attesa e _unplaced_labels separatamente.

                if lista_attesa:
                    FreeCAD.Console.PrintWarning(
                        f"[Nesting] {len(lista_attesa)} pezzi in LISTA ATTESA "
                        f"(foglio non presente in magazzino)\n"
                    )
                if da_tagliare:
                    FreeCAD.Console.PrintWarning(
                        f"[Nesting] {len(da_tagliare)} pezzi non piazzati: {unplaced_motore}\n"
                    )
            except Exception as me:
                FreeCAD.Console.PrintWarning(f"[Magazzino] {me}\n")
        except NestingCancelled:
            ok = False
            FreeCAD.Console.PrintWarning("[Nesting] Interrotto dall'utente\n")
            self.bar.setValue(0)
            self.bar.setFormat("Interrotto")
            if dlg:
                dlg.mark_finished(False, "⏹ Interrotto dall'utente")
        except Exception as e:
            FreeCAD.Console.PrintError(f"[Nesting] {e}\n")
            ok = False
            if dlg:
                dlg.mark_finished(False, f"✖ Errore durante il nesting: {e}")
            QMessageBox.warning(self, "Errore", str(e))
        finally:
            Undo.end(ok)
            if mirror:
                try:
                    mirror.uninstall()
                except Exception:
                    pass
            self.run.setEnabled(True)
            self.btn_new.setEnabled(True)
            if FreeCAD.ActiveDocument:
                self.btn_scarico.setEnabled(bool(self._fogli_proposta(FreeCAD.ActiveDocument)))
            elapsed = self._stop_nest_timer()
            # Output finale: una sola riga nella Console/Report view nativa.
            try:
                msg_time = f"\n[Nesting] TEMPO TOTALE NESTING: {self._format_elapsed(elapsed)}\n"
                FreeCAD.Console.PrintMessage(msg_time)
                if dlg:
                    dlg.append_log(msg_time)
            except Exception:
                pass
            self._show_report_view()
            self.btn_add_nest.setEnabled(self._has_existing_nest())
            self.refresh()

class NestingDock:
    _instance = None
    @classmethod
    def show(cls):
        try:
            mw = Gui.getMainWindow()
            if cls._instance is None:
                dock = QDockWidget("Advanced Nesting", mw)
                dock.setObjectName("AdvancedNestingDockV11")
                panel = NestingPanel()
                dock.setWidget(panel)
                dock.setMinimumWidth(320)
                dock.setMaximumWidth(420)
                mw.addDockWidget(Qt.RightDockWidgetArea, dock)
                cls._instance = dock
            cls._instance.show()
        except: pass

class ShowPanelCommand:
    def GetResources(self): return {'MenuText': 'Apri Pannello Nesting'}
    def Activated(self): NestingDock.show()
    def IsActive(self): return True

Gui.addCommand('AdvancedNesting_Nesting_ShowPanel', ShowPanelCommand())
