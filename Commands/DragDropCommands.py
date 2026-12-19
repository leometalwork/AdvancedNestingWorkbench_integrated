# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
DragDropCommands.py
Movimento interattivo dei pezzi sul foglio di nesting.

Funzionalita':
  - Pannello Qt dedicato "Movimento Pezzi"
  - Spostamento con click+trascina nella vista 3D tramite observer
  - Inserimento coordinate X/Y manuali
  - Rotazione con angolo libero
  - Flip orizzontale / verticale
  - Annulla ultima operazione (Undo)
"""

import FreeCAD
import FreeCADGui as Gui
from FreeCAD import Vector, Placement, Rotation  # solo 2D
import math
import os
import sys

# ── Import Qt ─────────────────────────────────────────────────────
_here = os.path.dirname(os.path.abspath(__file__)) if '__file__' in dir() else None
if _here:
    _root = os.path.dirname(_here)
    if _root not in sys.path:
        sys.path.insert(0, _root)

from qt_compat import (
    Qt, QTimer, QColor,
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QDoubleSpinBox, QSpinBox,
    QGroupBox, QFrame, QComboBox, QCheckBox,
    QDockWidget, QSizePolicy,
)

# ── Stile coerente con il pannello principale ─────────────────────
STYLE = """
QWidget { background:#1e1e2e; color:#cdd6f4;
          font-family:'Segoe UI','Ubuntu',sans-serif; font-size:12px; }
QGroupBox { border:1px solid #45475a; border-radius:6px; margin-top:10px;
            padding-top:8px; font-weight:bold; color:#89b4fa; }
QGroupBox::title { subcontrol-origin:margin; left:10px; padding:0 6px; }
QPushButton { background:#313244; color:#cdd6f4; border:1px solid #45475a;
              border-radius:5px; padding:5px 10px; min-height:26px; }
QPushButton:hover { background:#45475a; border-color:#89b4fa; color:#89b4fa; }
QPushButton:pressed { background:#1e66f5; color:#fff; }
QPushButton#btnAction { background:#1e66f5; color:#fff; border:none; min-height:30px; font-weight:bold; }
QPushButton#btnAction:hover { background:#4d88f7; }
QPushButton#btnWarn { background:#df8e1d; color:#1e1e2e; border:none; min-height:28px; }
QPushButton#btnDanger { background:#d20f39; color:#fff; border:none; min-height:28px; }
QDoubleSpinBox, QSpinBox { background:#313244; color:#cdd6f4;
    border:1px solid #45475a; border-radius:4px; padding:3px 6px; min-height:24px; }
QDoubleSpinBox:focus, QSpinBox:focus { border-color:#89b4fa; }
QLabel#sel { color:#a6e3a1; font-weight:bold; font-size:13px; }
QLabel#hint { color:#6c7086; font-size:10px; }
QFrame#sep { background:#313244; max-height:1px; }
QCheckBox { color:#cdd6f4; spacing:5px; }
QCheckBox::indicator { width:13px; height:13px; border-radius:3px;
    border:1px solid #45475a; background:#313244; }
QCheckBox::indicator:checked { background:#1e66f5; border-color:#1e66f5; }
"""


# ─────────────────────────────────────────────────────────────────
#  OBSERVER SELEZIONE — aggiorna il pannello quando cambia selezione
# ─────────────────────────────────────────────────────────────────
class _SelectionObserver:
    def __init__(self, panel):
        self._panel = panel

    def addSelection(self, doc, obj, sub, pos):
        QTimer.singleShot(50, self._panel._on_selection_changed)

    def removeSelection(self, doc, obj, sub):
        QTimer.singleShot(50, self._panel._on_selection_changed)

    def clearSelection(self, doc):
        QTimer.singleShot(50, self._panel._on_selection_changed)

    def setPreselection(self, doc, obj, sub): pass
    def removePreselection(self, doc, obj, sub): pass


# ─────────────────────────────────────────────────────────────────
#  PANNELLO MOVIMENTO
# ─────────────────────────────────────────────────────────────────
class MovementPanel(QWidget):
    """Pannello interattivo per spostamento, rotazione e flip dei pezzi"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(STYLE)
        self.setMinimumWidth(280)
        self._part       = None       # parte selezionata corrente
        self._undo_stack = []         # stack placement per undo
        self._observer      = _SelectionObserver(self)
        self._mouse_active  = False
        self._drag_start    = None   # (mouse_x, mouse_y, part_x, part_y)
        self._coin_cb       = None   # callback Coin3D
        Gui.Selection.addObserver(self._observer)
        self._build_ui()
        self._on_selection_changed()

    # ── COSTRUZIONE UI ────────────────────────────────────────────
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # Intestazione
        hdr = QFrame()
        hdr.setStyleSheet("QFrame{background:#181825;border-radius:6px;}")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(10, 6, 10, 6)
        ico = QLabel("✥")
        ico.setStyleSheet("font-size:22px;color:#89b4fa;")
        title = QLabel("Movimento Pezzi")
        title.setStyleSheet("font-size:14px;font-weight:bold;color:#89b4fa;")
        hl.addWidget(ico)
        hl.addWidget(title)
        hl.addStretch()
        root.addWidget(hdr)

        # Pezzo selezionato
        self.lbl_sel = QLabel("Nessun pezzo selezionato")
        self.lbl_sel.setObjectName("sel")
        self.lbl_sel.setAlignment(Qt.AlignCenter)
        self.lbl_sel.setWordWrap(True)
        root.addWidget(self.lbl_sel)

        hint = QLabel("Clicca un pezzo nella vista 3D per selezionarlo")
        hint.setObjectName("hint")
        hint.setAlignment(Qt.AlignCenter)
        hint.setWordWrap(True)
        root.addWidget(hint)

        sep = QFrame(); sep.setObjectName("sep")
        root.addWidget(sep)

        # ── Drag & Rotate con mouse ───────────────────────────────
        grp_mouse = QGroupBox("🖱  Drag & Rotate con Mouse")
        grp_mouse.setStyleSheet(
            "QGroupBox { border:2px solid #1e66f5; color:#89b4fa; }"
        )
        gm = QVBoxLayout(grp_mouse)
        gm.setSpacing(6)

        self.btn_drag = QPushButton("▷  Attiva Drag & Rotate")
        self.btn_drag.setObjectName("btnAction")
        self.btn_drag.setCheckable(True)
        self.btn_drag.setMinimumHeight(34)
        self.btn_drag.clicked.connect(self._toggle_mouse_mode)
        gm.addWidget(self.btn_drag)

        lbl_mouse = QLabel(
            "Attiva → clicca un pezzo → trascina\n"
            "Rotella = ruota 1°  |  Shift+rotella = 10°"
        )
        lbl_mouse.setObjectName("hint")
        lbl_mouse.setWordWrap(True)
        gm.addWidget(lbl_mouse)

        root.addWidget(grp_mouse)

        # ── Posizione manuale ──────────────────────────────────────
        grp_pos = QGroupBox("📍  Posizione")
        gp = QGridLayout(grp_pos)
        gp.setSpacing(6)

        gp.addWidget(QLabel("X (mm):"), 0, 0)
        self.spin_x = QDoubleSpinBox()
        self.spin_x.setRange(-99999, 99999)
        self.spin_x.setDecimals(1)
        self.spin_x.setSingleStep(1.0)
        gp.addWidget(self.spin_x, 0, 1)

        gp.addWidget(QLabel("Y (mm):"), 1, 0)
        self.spin_y = QDoubleSpinBox()
        self.spin_y.setRange(-99999, 99999)
        self.spin_y.setDecimals(1)
        self.spin_y.setSingleStep(1.0)
        gp.addWidget(self.spin_y, 1, 1)

        btn_apply_pos = QPushButton("✔  Applica Posizione")
        btn_apply_pos.setObjectName("btnAction")
        btn_apply_pos.clicked.connect(self._apply_position)
        gp.addWidget(btn_apply_pos, 2, 0, 1, 2)

        # Step movimento
        gp.addWidget(QLabel("Step (mm):"), 3, 0)
        self.spin_step = QDoubleSpinBox()
        self.spin_step.setRange(0.1, 100)
        self.spin_step.setValue(10.0)
        self.spin_step.setDecimals(1)
        gp.addWidget(self.spin_step, 3, 1)

        # Frecce
        arrow_w = QWidget()
        al = QGridLayout(arrow_w)
        al.setSpacing(3)

        btn_up    = QPushButton("▲")
        btn_down  = QPushButton("▼")
        btn_left  = QPushButton("◀")
        btn_right = QPushButton("▶")
        btn_ctr   = QPushButton("⊙")
        btn_ctr.setToolTip("Centra sul foglio")

        for b in (btn_up, btn_down, btn_left, btn_right, btn_ctr):
            b.setFixedSize(36, 36)

        al.addWidget(btn_up,    0, 1)
        al.addWidget(btn_left,  1, 0)
        al.addWidget(btn_ctr,   1, 1)
        al.addWidget(btn_right, 1, 2)
        al.addWidget(btn_down,  2, 1)

        btn_up.clicked.connect(   lambda: self._nudge(0,  1))
        btn_down.clicked.connect( lambda: self._nudge(0, -1))
        btn_left.clicked.connect( lambda: self._nudge(-1, 0))
        btn_right.clicked.connect(lambda: self._nudge( 1, 0))
        btn_ctr.clicked.connect(self._center_on_sheet)

        gp.addWidget(arrow_w, 4, 0, 1, 2, Qt.AlignCenter)
        root.addWidget(grp_pos)

        # ── Rotazione ─────────────────────────────────────────────
        grp_rot = QGroupBox("🔄  Rotazione")
        gr = QGridLayout(grp_rot)
        gr.setSpacing(6)

        gr.addWidget(QLabel("Angolo (°):"), 0, 0)
        self.spin_angle = QDoubleSpinBox()
        self.spin_angle.setRange(0, 359.9)
        self.spin_angle.setDecimals(1)
        self.spin_angle.setSingleStep(1.0)
        self.spin_angle.setWrapping(True)
        gr.addWidget(self.spin_angle, 0, 1)

        btn_apply_rot = QPushButton("✔  Applica Rotazione")
        btn_apply_rot.setObjectName("btnAction")
        btn_apply_rot.clicked.connect(self._apply_rotation)
        gr.addWidget(btn_apply_rot, 1, 0, 1, 2)

        # Pulsanti rapidi
        rq = QHBoxLayout()
        for label, angle in [("-90°", -90), ("+90°", 90), ("180°", 180)]:
            b = QPushButton(label)
            b.clicked.connect(lambda _, a=angle: self._rotate_by(a))
            rq.addWidget(b)
        gr.addLayout(rq, 2, 0, 1, 2)

        root.addWidget(grp_rot)

        # ── Flip ──────────────────────────────────────────────────
        grp_flip = QGroupBox("⇄  Specchio / Flip")
        gf = QHBoxLayout(grp_flip)
        gf.setSpacing(6)

        btn_flip_h = QPushButton("↔  Orizzontale")
        btn_flip_h.clicked.connect(self._flip_h)
        btn_flip_v = QPushButton("↕  Verticale")
        btn_flip_v.clicked.connect(self._flip_v)
        gf.addWidget(btn_flip_h)
        gf.addWidget(btn_flip_v)
        root.addWidget(grp_flip)

        # ── Undo / snap ───────────────────────────────────────────
        grp_util = QGroupBox("🛠  Utilità")
        gu = QGridLayout(grp_util)
        gu.setSpacing(6)

        btn_undo = QPushButton("↩  Annulla ultima")
        btn_undo.setObjectName("btnWarn")
        btn_undo.clicked.connect(self._undo)
        gu.addWidget(btn_undo, 0, 0, 1, 2)

        gu.addWidget(QLabel("Snap griglia (mm):"), 1, 0)
        self.spin_snap = QDoubleSpinBox()
        self.spin_snap.setRange(0, 100)
        self.spin_snap.setValue(10.0)
        self.spin_snap.setDecimals(1)
        gu.addWidget(self.spin_snap, 1, 1)

        self.chk_snap = QCheckBox("Snap attivo")
        self.chk_snap.setChecked(False)
        gu.addWidget(self.chk_snap, 2, 0, 1, 2)

        btn_snap_now = QPushButton("📐  Allinea alla griglia ora")
        btn_snap_now.clicked.connect(self._snap_to_grid)
        gu.addWidget(btn_snap_now, 3, 0, 1, 2)

        root.addWidget(grp_util)

        root.addStretch()

        # Status
        self.lbl_status = QLabel("—")
        self.lbl_status.setObjectName("hint")
        self.lbl_status.setAlignment(Qt.AlignCenter)
        root.addWidget(self.lbl_status)

    # ── SELEZIONE ────────────────────────────────────────────────
    def _on_selection_changed(self):
        sel = Gui.Selection.getSelection()
        parts = [o for o in sel if hasattr(o, 'PartType')]
        if parts:
            self._part = parts[0]
            pos = self._part.Placement.Base
            rot = self._part.Placement.Rotation
            angle = math.degrees(rot.Angle) if rot.Axis.z > 0 else -math.degrees(rot.Angle)
            self.lbl_sel.setText(f"✔  {self._part.Label}")
            self.spin_x.blockSignals(True)
            self.spin_y.blockSignals(True)
            self.spin_angle.blockSignals(True)
            self.spin_x.setValue(round(pos.x, 1))
            self.spin_y.setValue(round(pos.y, 1))
            self.spin_angle.setValue(round(angle % 360, 1))
            self.spin_x.blockSignals(False)
            self.spin_y.blockSignals(False)
            self.spin_angle.blockSignals(False)
            self._set_status(f"Pos: ({pos.x:.1f}, {pos.y:.1f})  Rot: {angle % 360:.1f}°")
        else:
            self._part = None
            self.lbl_sel.setText("Nessun pezzo selezionato")
            self._set_status("—")

    def _set_status(self, msg):
        self.lbl_status.setText(msg)

    # ── HELPER GEOMETRIA ─────────────────────────────────────────
    def _save_undo(self):
        if self._part:
            self._undo_stack.append((self._part, Placement(self._part.Placement)))
            if len(self._undo_stack) > 20:
                self._undo_stack.pop(0)

    def _commit(self):
        if FreeCAD.ActiveDocument:
            FreeCAD.ActiveDocument.recompute()
        self._on_selection_changed()


    # ── AZIONI ───────────────────────────────────────────────────
    def _apply_position(self):
        if not self._part:
            return
        self._save_undo()
        x = self.spin_x.value()
        y = self.spin_y.value()
        if self.chk_snap.isChecked():
            s = self.spin_snap.value()
            if s > 0:
                x = round(x / s) * s
                y = round(y / s) * s
        self._part.Placement = Placement(
            Vector(x, y, 0),
            self._part.Placement.Rotation
        )
        self._commit()
        self._set_status(f"Spostato in ({x:.1f}, {y:.1f})")

    def _nudge(self, dx, dy):
        if not self._part:
            return
        self._save_undo()
        step = self.spin_step.value()
        pos  = self._part.Placement.Base
        new_x = pos.x + dx * step
        new_y = pos.y + dy * step
        if self.chk_snap.isChecked():
            s = self.spin_snap.value()
            if s > 0:
                new_x = round(new_x / s) * s
                new_y = round(new_y / s) * s
        self._part.Placement = Placement(
            Vector(new_x, new_y, 0),
            self._part.Placement.Rotation
        )
        self._commit()

    def _center_on_sheet(self):
        """Centra il pezzo al centro del foglio."""
        if not self._part:
            return
        doc = FreeCAD.ActiveDocument
        if not doc:
            return
        sheets = [o for o in doc.Objects
                  if hasattr(o, 'SheetType') and o.SheetType == "CuttingSheet"]
        if not sheets:
            self._set_status("Nessun foglio trovato")
            return
        s  = sheets[0]
        sw = getattr(s, 'SheetWidth',  1000)
        sh = getattr(s, 'SheetHeight', 1000)
        bb = self._part.Shape.BoundBox
        self._save_undo()
        new_x = (sw - bb.XLength) / 2.0
        new_y = (sh - bb.YLength) / 2.0
        self._part.Placement = Placement(
            Vector(new_x, new_y, 0),
            self._part.Placement.Rotation
        )
        self._commit()
        self._set_status(f"Centrato sul foglio ({new_x:.1f}, {new_y:.1f})")

    def _apply_rotation(self):
        if not self._part:
            return
        self._save_undo()
        angle   = self.spin_angle.value()
        wcx, wcy = self._world_center(self._part)
        old_pos = self._part.Placement.Base
        old_rot = self._part.Placement.Rotation
        new_rot = Rotation(Vector(0, 0, 1), angle)
        inv_old = old_rot.inverted()
        lc      = inv_old.multVec(Vector(wcx - old_pos.x, wcy - old_pos.y, 0))
        rlc     = new_rot.multVec(lc)
        self._part.Placement = Placement(
            Vector(wcx - rlc.x, wcy - rlc.y, 0), new_rot
        )
        self._commit()
        self._set_status(f"Ruotato a {angle:.1f}°")

    def _world_center(self, part):
        """Centro del bounding box nel sistema mondo (dopo Placement)."""
        bb = part.Shape.BoundBox
        return (bb.XMin + bb.XMax) / 2.0, (bb.YMin + bb.YMax) / 2.0

    def _rotate_by(self, delta_deg):
        """Ruota il pezzo di delta_deg attorno al suo centro mondo, asse Z."""
        if not self._part:
            return
        # Centro nel sistema mondo PRIMA della rotazione
        wcx, wcy = self._world_center(self._part)

        add     = Rotation(Vector(0, 0, 1), delta_deg)
        old_pos = self._part.Placement.Base
        old_rot = self._part.Placement.Rotation

        # Nuova rotazione composta
        new_rot = add.multiply(old_rot)

        # Il centro mondo deve rimanere in (wcx, wcy) dopo la rotazione.
        # Placement applica: P_world = R * P_local + T
        # Il centro locale è la sua posizione nel sistema locale.
        # Dobbiamo trovare T tale che R_new * P_local_center + T = (wcx, wcy).
        # P_local_center = R_old^-1 * (world_center - old_T)
        inv_old_rot = old_rot.inverted()
        local_center = inv_old_rot.multVec(
            Vector(wcx - old_pos.x, wcy - old_pos.y, 0)
        )
        rotated_lc = new_rot.multVec(local_center)
        new_pos = Vector(wcx - rotated_lc.x, wcy - rotated_lc.y, 0)

        self._part.Placement = Placement(new_pos, new_rot)
        FreeCAD.ActiveDocument.recompute()

        # Aggiorna spinbox
        a = math.degrees(new_rot.Angle) * (1 if new_rot.Axis.z >= 0 else -1)
        self.spin_angle.blockSignals(True)
        self.spin_angle.setValue(round(a % 360, 1))
        self.spin_angle.blockSignals(False)
        self._set_status(f"Ruotato di {delta_deg:+.0f}°  centro ({wcx:.1f},{wcy:.1f})")

    def _flip_h(self):
        """Flip orizzontale: scala -1 su X attorno al centro."""
        if not self._part:
            return
        self._save_undo()
        bb  = self._part.Shape.BoundBox
        cx  = (bb.XMin + bb.XMax) / 2.0
        # Flip = sposta il pezzo: nuovo_x = 2*cx - x
        pos = self._part.Placement.Base
        new_x = 2 * cx - pos.x - bb.XLength
        self._part.Placement = Placement(
            Vector(new_x, pos.y, 0),
            self._part.Placement.Rotation
        )
        self._commit()
        self._set_status("Flip orizzontale applicato")

    def _flip_v(self):
        """Flip verticale: scala -1 su Y attorno al centro."""
        if not self._part:
            return
        self._save_undo()
        bb  = self._part.Shape.BoundBox
        cy  = (bb.YMin + bb.YMax) / 2.0
        pos = self._part.Placement.Base
        new_y = 2 * cy - pos.y - bb.YLength
        self._part.Placement = Placement(
            Vector(pos.x, new_y, 0),
            self._part.Placement.Rotation
        )
        self._commit()
        self._set_status("Flip verticale applicato")

    def _snap_to_grid(self):
        if not self._part:
            return
        s = self.spin_snap.value()
        if s <= 0:
            return
        self._save_undo()
        pos   = self._part.Placement.Base
        new_x = round(pos.x / s) * s
        new_y = round(pos.y / s) * s
        self._part.Placement = Placement(
            Vector(new_x, new_y, 0),
            self._part.Placement.Rotation
        )
        self._commit()
        self._set_status(f"Snap griglia ({s:.0f}mm): ({new_x:.1f}, {new_y:.1f})")

    def _undo(self):
        if not self._undo_stack:
            self._set_status("Niente da annullare")
            return
        part, placement = self._undo_stack.pop()
        try:
            part.Placement = placement
            self._commit()
            self._set_status("Ultima operazione annullata")
        except Exception:
            self._set_status("Impossibile annullare")


    # ── MOUSE DRAG & ROTATE ──────────────────────────────────────
    def _toggle_mouse_mode(self, checked):
        if checked:
            self._activate_mouse()
        else:
            self._deactivate_mouse()

    def _activate_mouse(self):
        """Registra callback Coin3D per intercettare eventi mouse nella vista."""
        try:
            from pivy import coin
            view = Gui.ActiveDocument.ActiveView
            self._coin_cb = view.addEventCallbackPivy(
                coin.SoEvent.getClassTypeId(), self._on_coin_event
            )
            self._mouse_active   = True
            # stati: 'idle' | 'selected' | 'moving'
            self._ms             = 'idle'
            self._drag_last_world = None
            self.btn_drag.setText("■  Disattiva")
            self._set_status("► Clicca un pezzo per selezionarlo")
        except Exception as e:
            self.btn_drag.setChecked(False)
            self._set_status(f"Errore: {e}")

    def _deactivate_mouse(self):
        try:
            if self._coin_cb:
                from pivy import coin
                view = Gui.ActiveDocument.ActiveView
                view.removeEventCallbackPivy(
                    coin.SoEvent.getClassTypeId(), self._coin_cb
                )
                self._coin_cb = None
        except Exception:
            pass
        self._mouse_active  = False
        self._drag_start    = None
        self.btn_drag.setChecked(False)
        self.btn_drag.setText("▷  Attiva Drag & Rotate")
        self._set_status("Mouse disattivato")

    def _hit_test(self, wx, wy):
        doc = FreeCAD.ActiveDocument
        if not doc:
            return None
        for o in doc.Objects:
            if not hasattr(o, 'PartType'):
                continue
            try:
                bb = o.Shape.BoundBox
                if bb.XMin <= wx <= bb.XMax and bb.YMin <= wy <= bb.YMax:
                    return o
            except Exception:
                pass
        return None

    def _ui_select(self, part):
        self._part = part
        pos   = part.Placement.Base
        rot   = part.Placement.Rotation
        angle = math.degrees(rot.Angle) * (1 if rot.Axis.z >= 0 else -1)
        for sp, v in ((self.spin_x, pos.x), (self.spin_y, pos.y),
                      (self.spin_angle, angle % 360)):
            sp.blockSignals(True); sp.setValue(round(v, 1)); sp.blockSignals(False)
        self.lbl_sel.setText(f"✔  {part.Label}")
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(part)

    def _on_coin_event(self, cb):
        """
        Macchina a stati semplice:
          idle     → click SX su pezzo  → selected  (salva undo)
          selected → trascina           → moving
          selected → rotella            → ruota (rimane selected)
          selected → click SX vuoto     → idle  (deseleziona)
          selected → click SX su pezzo  → fissa qui, seleziona nuovo
          moving   → rilascio SX        → selected  (pezzo fissato dove è)
        """
        try:
            from pivy import coin
            event = cb.getEvent()

            # ── ROTELLA MOUSE (SoMouseWheelEvent — metodo corretto in FreeCAD) ──
            # In FreeCAD/Coin3D la rotella arriva come SoMouseWheelEvent,
            # NON come BUTTON4/BUTTON5 di SoMouseButtonEvent.
            try:
                wheel_type = coin.SoMouseWheelEvent.getClassTypeId()
                if event.isOfType(wheel_type):
                    if self._part and self._ms in ('selected', 'moving'):
                        delta = event.getDelta()   # positivo = su, negativo = giù
                        direction = 1 if delta > 0 else -1
                        self._rotate_by_wheel(direction)
                        cb.setHandled()
                    return
            except AttributeError:
                # SoMouseWheelEvent non disponibile in questa versione di pivy:
                # fallback su BUTTON4/BUTTON5 (versioni vecchie di Coin3D)
                pass

            # ── TASTO MOUSE ───────────────────────────────────
            if event.isOfType(coin.SoMouseButtonEvent.getClassTypeId()):
                btn   = event.getButton()
                state = event.getState()
                is_dn = state == coin.SoMouseButtonEvent.DOWN

                # Fallback rotella per versioni vecchie di Coin3D (BUTTON4/5)
                if btn == coin.SoMouseButtonEvent.BUTTON4 and is_dn:
                    if self._part and self._ms in ('selected', 'moving'):
                        self._rotate_by_wheel(1)
                        cb.setHandled()
                    return
                if btn == coin.SoMouseButtonEvent.BUTTON5 and is_dn:
                    if self._part and self._ms in ('selected', 'moving'):
                        self._rotate_by_wheel(-1)
                        cb.setHandled()
                    return

                if btn != coin.SoMouseButtonEvent.BUTTON1:
                    return

                pos  = event.getPosition()
                view = Gui.ActiveDocument.ActiveView
                pt3d = view.getPoint(int(pos[0]), int(pos[1]))

                if is_dn:
                    hit = self._hit_test(pt3d.x, pt3d.y)

                    if self._ms == 'idle':
                        if hit:
                            self._save_undo()
                            self._ui_select(hit)
                            self._ms = 'selected'
                            self._drag_last_world = (pt3d.x, pt3d.y)
                            self._set_status(
                                f"Selezionato: {hit.Label}  "
                                f"— trascina o usa rotella"
                            )
                            cb.setHandled()

                    elif self._ms in ('selected', 'moving'):
                        if hit and hit is not self._part:
                            # Click su pezzo diverso: fissa quello corrente,
                            # seleziona il nuovo
                            self._save_undo()
                            self._ui_select(hit)
                            self._ms = 'selected'
                            self._drag_last_world = (pt3d.x, pt3d.y)
                            self._set_status(f"Selezionato: {hit.Label}")
                        else:
                            # Click su spazio vuoto o stesso pezzo: FISSA e torna idle
                            FreeCAD.ActiveDocument.recompute()
                            p = self._part
                            self._ms = 'idle'
                            self._drag_last_world = None
                            self._set_status(
                                f"✔ {p.Label} fissato  "
                                f"({p.Placement.Base.x:.1f}, "
                                f"{p.Placement.Base.y:.1f})"
                            )
                            self.lbl_sel.setText(f"✔  {p.Label}  [fissato]")
                        cb.setHandled()

                else:  # BUTTON1 UP
                    if self._ms == 'moving':
                        # Fine trascinamento: fissa qui, torna a selected
                        self._ms = 'selected'
                        self._drag_last_world = None
                        FreeCAD.ActiveDocument.recompute()
                        self._set_status(
                            f"Fissato qui — trascina ancora o click per liberare"
                        )
                return

            # ── MOVIMENTO MOUSE ───────────────────────────────
            if event.isOfType(coin.SoLocation2Event.getClassTypeId()):
                if self._ms not in ('selected', 'moving') or not self._part:
                    return

                pos  = event.getPosition()
                view = Gui.ActiveDocument.ActiveView
                pt3d = view.getPoint(int(pos[0]), int(pos[1]))
                wx, wy = pt3d.x, pt3d.y

                if self._drag_last_world is None:
                    self._drag_last_world = (wx, wy)
                    return

                dx = wx - self._drag_last_world[0]
                dy = wy - self._drag_last_world[1]

                if abs(dx) < 0.3 and abs(dy) < 0.3:
                    return

                self._ms = 'moving'
                self._drag_last_world = (wx, wy)

                cur     = self._part.Placement.Base
                new_pos = Vector(cur.x + dx, cur.y + dy, 0)

                self.spin_x.blockSignals(True)
                self.spin_y.blockSignals(True)
                self.spin_x.setValue(round(new_pos.x, 1))
                self.spin_y.setValue(round(new_pos.y, 1))
                self.spin_x.blockSignals(False)
                self.spin_y.blockSignals(False)

                self._part.Placement = Placement(
                    new_pos, self._part.Placement.Rotation
                )
                FreeCAD.ActiveDocument.recompute()
                self._set_status(
                    f"↔ {self._part.Label}  "
                    f"({new_pos.x:.1f}, {new_pos.y:.1f})"
                )
                cb.setHandled()

        except Exception:
            pass

    def _rotate_by_wheel(self, direction):
        """Rotella: 1° per scatto, Shift+rotella = 10°."""
        if not self._part:
            return
        try:
            import sys as _sys_dd2
            _QApp = None
            for _m in ("PySide2.QtWidgets", "PySide6.QtWidgets"):
                if _m in _sys_dd2.modules:
                    _QApp = getattr(_sys_dd2.modules[_m], "QApplication", None)
                    if _QApp:
                        break
            step = 10.0 if (_QApp and _QApp.queryKeyboardModifiers() & Qt.ShiftModifier) else 1.0
        except Exception:
            step = 1.0
        self._rotate_by(direction * step)

    def closeEvent(self, event):
        self._deactivate_mouse()
        try:
            Gui.Selection.removeObserver(self._observer)
        except Exception:
            pass
        super().closeEvent(event)


# ─────────────────────────────────────────────────────────────────
#  DOCK WIDGET
# ─────────────────────────────────────────────────────────────────
class MovementDock:
    _instance = None

    @classmethod
    def show(cls):
        mw = Gui.getMainWindow()
        if not mw:
            return
        if cls._instance is not None:
            try:
                cls._instance.show()
                cls._instance.raise_()
                return
            except RuntimeError:
                cls._instance = None

        dock  = QDockWidget("Movimento Pezzi", mw)
        dock.setObjectName("MovementDock")
        dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        dock.setMinimumWidth(290)
        panel = MovementPanel()
        dock.setWidget(panel)
        mw.addDockWidget(Qt.RightDockWidgetArea, dock)
        dock.show()
        cls._instance = dock

    @classmethod
    def close(cls):
        if cls._instance:
            try:
                cls._instance.close()
            except RuntimeError:
                pass
            cls._instance = None


# ─────────────────────────────────────────────────────────────────
#  COMANDI FREECAD
# ─────────────────────────────────────────────────────────────────
class ShowMovementPanelCommand:
    def GetResources(self):
        return {'Pixmap': '', 'MenuText': 'Pannello Movimento',
                'ToolTip': 'Apre il pannello per spostare e ruotare i pezzi'}

    def Activated(self):
        MovementDock.show()

    def IsActive(self):
        return True


class MovePartCommand:
    def GetResources(self):
        return {'Pixmap': '', 'MenuText': 'Sposta Pezzo',
                'ToolTip': 'Apre il pannello movimento'}

    def Activated(self):
        MovementDock.show()

    def IsActive(self):
        return True


class SnapToGridCommand:
    def GetResources(self):
        return {'Pixmap': '', 'MenuText': 'Allinea Griglia',
                'ToolTip': 'Allinea il pezzo selezionato alla griglia 10mm'}

    def Activated(self):
        sel = Gui.Selection.getSelection()
        parts = [o for o in sel if hasattr(o, 'PartType')]
        if not parts:
            FreeCAD.Console.PrintWarning("Seleziona una parte\n")
            return
        part = parts[0]
        pos  = part.Placement.Base
        s    = 10.0
        part.Placement = Placement(
            Vector(round(pos.x / s) * s, round(pos.y / s) * s, 0),
            part.Placement.Rotation
        )
        FreeCAD.ActiveDocument.recompute()
        FreeCAD.Console.PrintMessage(f"Snap griglia: {part.Label}\n")

    def IsActive(self):
        return bool(Gui.Selection.getSelection())


class LockUnlockCommand:
    def GetResources(self):
        return {'Pixmap': '', 'MenuText': 'Blocca/Sblocca',
                'ToolTip': 'Blocca la parte per evitare modifiche accidentali'}

    def Activated(self):
        sel = Gui.Selection.getSelection()
        if not sel:
            return
        part = sel[0]
        if not hasattr(part, 'Locked'):
            part.addProperty("App::PropertyBool", "Locked", "Status", "")
        part.Locked = not part.Locked
        stato = "BLOCCATA" if part.Locked else "SBLOCCATA"
        FreeCAD.Console.PrintMessage(f"{part.Label}: {stato}\n")

    def IsActive(self):
        return bool(Gui.Selection.getSelection())


# ─────────────────────────────────────────────────────────────────
Gui.addCommand('Move_Part',          MovePartCommand())
Gui.addCommand('Show_Movement',      ShowMovementPanelCommand())
Gui.addCommand('Snap_Grid',          SnapToGridCommand())
Gui.addCommand('Lock_Part',          LockUnlockCommand())
