# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
from AdvancedNesting.Core.Undo import undoable
import FreeCAD
import FreeCADGui as Gui
from FreeCAD import Vector, Placement
import Part
import os, sys

# ── Parametri griglia (modificabili a runtime) ────────────────────────────────
# Questi valori vengono letti dal NestingEngine all'avvio del nesting.
# Cambiarli qui NON richiede il riavvio di FreeCAD.
GRID_N_COLS = 3   # numero di colonne prima di andare a capo di riga
GRID_GAP_X  = 20  # mm di spazio tra fogli in orizzontale
GRID_GAP_Y  = 20  # mm di spazio tra fogli in verticale


from AdvancedNesting.Core.SheetSelector import MODI

def _get_panel():
    try:
        from AdvancedNesting.UI.Panels import NestingDock
        dock = NestingDock._instance
        if dock:
            return dock.widget()
    except Exception:
        pass
    return None


def _create_or_update_sheet(doc, width, height, material=""):
    """Crea o aggiorna il foglio 2D (wire rettangolare sul piano XY)."""

    # Rimuovi fogli esistenti
    for o in list(doc.Objects):
        if hasattr(o, 'SheetType') and o.SheetType == "CuttingSheet":
            doc.removeObject(o.Name)

    # Rettangolo 2D sul piano Z=0
    pts = [
        Vector(0,     0,      0),
        Vector(width, 0,      0),
        Vector(width, height, 0),
        Vector(0,     height, 0),
        Vector(0,     0,      0),
    ]
    wire = Part.makePolygon(pts)

    sheet = doc.addObject("Part::Feature", "Foglio")
    sheet.Shape = wire

    # Proprietà custom
    for prop, ptype, desc in [
        ("SheetType",      "App::PropertyString",  "Tipo foglio"),
        ("SheetWidth",     "App::PropertyFloat",   "Larghezza mm"),
        ("SheetHeight",    "App::PropertyFloat",   "Altezza mm"),
        ("SheetMaterial",  "App::PropertyString",  "Materiale"),
        ("SheetThickness", "App::PropertyFloat",   "Spessore mm"),
    ]:
        if not hasattr(sheet, prop):
            sheet.addProperty(ptype, prop, "Sheet", desc)

    sheet.SheetType      = "CuttingSheet"
    sheet.SheetWidth     = width
    sheet.SheetHeight    = height
    sheet.SheetMaterial  = material
    # SheetThickness inizializzato a 0 se non passato
    if not hasattr(sheet, 'SheetThickness') or sheet.SheetThickness == 0:
        sheet.SheetThickness = 0.0

    sheet.ViewObject.LineColor  = (0.0, 0.5, 1.0)   # bordo azzurro
    sheet.ViewObject.LineWidth  = 2.0
    sheet.ViewObject.PointSize  = 1.0

    return sheet


class CreateSheetCommand:
    """Crea/aggiorna il foglio di taglio — mostra popup con dimensioni standard"""

    def GetResources(self):
        return {
            'Pixmap':   os.path.join(os.path.dirname(__file__), '..', '..', 'resources', 'icons', 'sheet.svg'),
            'MenuText': 'Crea Foglio',
            'ToolTip':  'Crea il foglio di taglio 2D'
        }

    @undoable("Foglio")
    def Activated(self):
        doc = FreeCAD.ActiveDocument or FreeCAD.newDocument("Nesting")

        # ── Import Qt ────────────────────────────────────────────────────
        _wb = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        from AdvancedNesting.qt_compat import (
            Qt, QDialog, QVBoxLayout, QHBoxLayout, QGridLayout,
            QLabel, QPushButton, QComboBox, QDoubleSpinBox, QGroupBox,
            QWidget, QMessageBox
        )
        import FreeCADGui as Gui

        # ── Legge magazzino per i preset ─────────────────────────────────
        try:
            from AdvancedNesting.Commands.MagazzinoManager import get_stock, MATERIALI, SPESSORI_STANDARD
            stock = get_stock()
        except Exception:
            stock = []
            MATERIALI = ["Lamiera Fe","Acciaio Inox","Alluminio",
                         "Acciaio Zincato","Rame","Ottone","Titanio","Altro"]
            SPESSORI_STANDARD = [0.5,0.8,1.0,1.2,1.5,2.0,2.5,3.0,4.0,5.0,6.0,8.0,10.0,12.0]

        # ── Costruisce voci dropdown ──────────────────────────────────────
        # Prima le voci dal magazzino, poi "Personalizzato"
        preset_labels = []
        preset_data   = []   # (h, l, materiale, spessore)

        for v in stock:
            if v.get("quantita", 0) > 0:
                lab = (f"{v['larghezza']:.0f}×{v['altezza']:.0f}  "
                       f"{v['materiale']}  sp.{v['spessore']:.1f}mm  "
                       f"(qtà:{v['quantita']})")
                preset_labels.append(lab)
                preset_data.append((
                    v["larghezza"], v["altezza"],
                    v["materiale"], v["spessore"]
                ))

        # Aggiungi dimensioni standard se non già presenti
        std_dims = [(2500,1250),(2000,1000),(3000,1500),(4000,2000)]
        for h, l in std_dims:
            lab = f"{h}×{l}  (standard)"
            if lab not in preset_labels:
                preset_labels.append(lab)
                preset_data.append((h, l, "", 0.0))

        preset_labels.append("— Personalizzato —")
        preset_data.append(None)

        # ── Dialog ───────────────────────────────────────────────────────
        try:
            mw = Gui.getMainWindow()
        except Exception:
            mw = None

        dlg = QDialog(mw)
        dlg.setWindowTitle("Nuovo Foglio di Taglio")
        dlg.setMinimumWidth(300)
        dlg.setMaximumWidth(360)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(8)

        # Tendina preset
        lay.addWidget(QLabel("Scegli dimensioni:"))
        cmb = QComboBox()
        for lbl in preset_labels:
            cmb.addItem(lbl)
        lay.addWidget(cmb)

        # Sezione custom (nascosta di default)
        g_custom = QGroupBox("Personalizzato")
        g_custom.setVisible(False)
        cl = QGridLayout(g_custom)
        cl.setSpacing(5)

        cl.addWidget(QLabel("Larghezza (X, mm):"), 0, 0)
        sp_w = QDoubleSpinBox(); sp_w.setRange(10,20000); sp_w.setDecimals(0); sp_w.setValue(2500)
        cl.addWidget(sp_w, 0, 1)

        cl.addWidget(QLabel("Altezza (Y, mm):"), 1, 0)
        sp_h = QDoubleSpinBox(); sp_h.setRange(10,20000); sp_h.setDecimals(0); sp_h.setValue(1250)
        cl.addWidget(sp_h, 1, 1)

        cl.addWidget(QLabel("Orientamento foglio:"), 2, 0)
        cmb_orient = QComboBox(); cmb_orient.addItems(["Landscape — orizzontale", "Portrait — verticale"])
        cl.addWidget(cmb_orient, 2, 1)

        cl.addWidget(QLabel("Materiale:"), 3, 0)
        cmb_mat = QComboBox(); cmb_mat.addItems(MATERIALI); cmb_mat.setEditable(True)
        cl.addWidget(cmb_mat, 3, 1)

        cl.addWidget(QLabel("Spessore:"), 4, 0)
        cmb_sp = QComboBox()
        for s in SPESSORI_STANDARD:
            cmb_sp.addItem(f"{s:.1f}")
        cl.addWidget(cmb_sp, 4, 1)

        lay.addWidget(g_custom)

        # Mostra/nasconde custom al cambio selezione
        def _on_preset_changed(idx):
            is_custom = (preset_data[idx] is None)
            g_custom.setVisible(is_custom)
            dlg.adjustSize()
            if not is_custom:
                h, l, mat, sp = preset_data[idx]
                sp_w.setValue(h); sp_h.setValue(l)
                cmb_orient.setCurrentIndex(0 if h >= l else 1)
                if mat:
                    i = cmb_mat.findText(mat)
                    if i >= 0: cmb_mat.setCurrentIndex(i)
                if sp > 0:
                    i = cmb_sp.findText(f"{sp:.1f}")
                    if i >= 0: cmb_sp.setCurrentIndex(i)

        cmb.currentIndexChanged.connect(_on_preset_changed)

        lay.addWidget(QLabel("Scelta del foglio al momento del nesting:"))
        cmb_choice = QComboBox()
        for key, text in MODI:
            cmb_choice.addItem(text, key)
        current = _get_panel()
        if current is not None and hasattr(current, 'sheet_choice'):
            cmb_choice.setCurrentIndex(current.sheet_choice.currentIndex())
        lay.addWidget(cmb_choice)

        # Bottoni
        btn_row = QHBoxLayout()
        btn_ok  = QPushButton("✅ Crea Foglio")
        btn_no  = QPushButton("Annulla")
        btn_row.addStretch()
        btn_row.addWidget(btn_ok)
        btn_row.addWidget(btn_no)
        lay.addLayout(btn_row)
        btn_no.clicked.connect(dlg.reject)

        result = {"ok": False}

        def _crea():
            idx = cmb.currentIndex()
            if preset_data[idx] is None:
                # custom
                width    = sp_w.value()
                height   = sp_h.value()
                material = cmb_mat.currentText()
                spessore = float(cmb_sp.currentText())
            else:
                width, height, material, spessore = preset_data[idx]
            # L'orientamento riguarda il FOGLIO, non la direzione del nesting.
            # Landscape = lato lungo su X; Portrait = lato lungo su Y.
            if preset_data[idx] is None:
                landscape = cmb_orient.currentIndex() == 0
                if landscape and width < height:
                    width, height = height, width
                elif (not landscape) and width > height:
                    width, height = height, width
            result["height"]   = height
            result["width"]    = width
            result["material"] = material
            result["spessore"] = spessore
            result["choice"]   = cmb_choice.currentIndex()
            result["ok"]       = True
            dlg.accept()

        btn_ok.clicked.connect(_crea)
        dlg.exec_()

        if not result["ok"]:
            return

        height   = result["height"]
        width    = result["width"]
        material = result["material"]
        spessore = result["spessore"]

        # ── Crea il foglio ────────────────────────────────────────────────
        sheet = _create_or_update_sheet(doc, width, height, material)
        if hasattr(sheet, 'SheetThickness'):
            sheet.SheetThickness = spessore
        sheet.addProperty('App::PropertyString', 'SheetChoice', 'Magazzino', '')
        sheet.SheetChoice = MODI[result["choice"]][0]

        doc.recompute()
        Gui.SendMsgToActiveView("ViewTop")
        Gui.SendMsgToActiveView("ViewFit")

        FreeCAD.Console.PrintMessage(
            f"✓ Foglio 2D creato: {height:.0f}×{width:.0f} mm  "
            f"[{material}]  sp.{spessore:.1f}mm\n"
        )

        # ── Aggiorna pannello ─────────────────────────────────────────────
        panel = _get_panel()
        if panel:
            try:
                if hasattr(panel, 'sheet_choice'):
                    panel.sheet_choice.setCurrentIndex(result["choice"])
                if hasattr(panel, 'sw'): panel.sw.setValue(width)
                if hasattr(panel, 'sh'): panel.sh.setValue(height)
                if hasattr(panel, 'smat'):
                    i = panel.smat.findText(material)
                    if i >= 0: panel.smat.setCurrentIndex(i)
                    else: panel.smat.setCurrentText(material)
                if hasattr(panel, 'sthick'): panel.sthick.setValue(spessore)
                panel.refresh()
            except Exception:
                pass

    def IsActive(self):
        return True


class EditSheetCommand:
    def GetResources(self):
        return {'Pixmap': '', 'MenuText': 'Modifica Foglio',
                'ToolTip': 'Modifica i parametri del foglio'}

    @undoable("Foglio")
    def Activated(self):
        doc = FreeCAD.ActiveDocument
        if not doc:
            return
        sheets = [o for o in doc.Objects
                  if hasattr(o, 'SheetType') and o.SheetType == "CuttingSheet"]
        if not sheets:
            FreeCAD.Console.PrintWarning("Nessun foglio trovato\n")
            return
        s = sheets[0]
        FreeCAD.Console.PrintMessage(
            f"Foglio: {getattr(s,'SheetWidth',0):.0f} x "
            f"{getattr(s,'SheetHeight',0):.0f} mm\n"
            "Modifica le dimensioni nel pannello e premi 'Crea Foglio'\n"
        )

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


class DeleteSheetCommand:
    def GetResources(self):
        return {'Pixmap': '', 'MenuText': 'Elimina Foglio',
                'ToolTip': 'Rimuovi il foglio corrente'}

    @undoable("Foglio")
    def Activated(self):
        doc = FreeCAD.ActiveDocument
        if not doc:
            return
        sel = Gui.Selection.getSelection()
        target = None
        if sel and hasattr(sel[0], 'SheetType'):
            target = sel[0]
        else:
            sheets = [o for o in doc.Objects
                      if hasattr(o, 'SheetType') and o.SheetType == "CuttingSheet"]
            if sheets:
                target = sheets[0]
        if target:
            doc.removeObject(target.Name)
            doc.recompute()
            FreeCAD.Console.PrintMessage(f"✓ Foglio eliminato\n")

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


class ListSheetsCommand:
    def GetResources(self):
        return {'Pixmap': '', 'MenuText': 'Elenco Fogli',
                'ToolTip': 'Visualizza i fogli disponibili'}

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        if not doc:
            return
        sheets = [o for o in doc.Objects
                  if hasattr(o, 'SheetType') and o.SheetType == "CuttingSheet"]
        FreeCAD.Console.PrintMessage("\n=== FOGLI DI TAGLIO ===\n")
        if not sheets:
            FreeCAD.Console.PrintMessage("Nessun foglio trovato\n")
        for s in sheets:
            w = getattr(s, 'SheetWidth',  0)
            h = getattr(s, 'SheetHeight', 0)
            m = getattr(s, 'SheetMaterial', '')
            FreeCAD.Console.PrintMessage(
                f"  {s.Label}: {w:.0f} x {h:.0f} mm  [{m}]\n"
            )
        FreeCAD.Console.PrintMessage("=======================\n\n")

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


Gui.addCommand('AdvancedNesting_Sheet_Create', CreateSheetCommand())
Gui.addCommand('AdvancedNesting_Sheet_Edit',   EditSheetCommand())
Gui.addCommand('AdvancedNesting_Sheet_Delete', DeleteSheetCommand())
Gui.addCommand('AdvancedNesting_Sheet_List',   ListSheetsCommand())


class GridConfigCommand:
    """Mostra e modifica la configurazione della griglia fogli."""

    def GetResources(self):
        return {
            'Pixmap':   os.path.join(os.path.dirname(__file__), '..', '..', 'resources', 'icons', 'grid.svg'),
            'MenuText': 'Configura Griglia Fogli',
            'ToolTip':  (
                'Imposta quante colonne usare nella griglia e il gap tra i fogli.\n'
                'Ogni foglio occupa una cella (col, row) con coordinate deterministiche:\n'
                '  x_origin = col × (SHEET_W + GAP_X)\n'
                '  y_origin = row × (SHEET_H + GAP_Y)'
            )
        }

    @undoable("Foglio")
    def Activated(self):
        import sys, os
        _here = os.path.dirname(os.path.abspath(__file__))
        _root = os.path.dirname(_here)
        from AdvancedNesting.qt_compat import (
            QDialog, QVBoxLayout, QHBoxLayout, QGridLayout,
            QLabel, QPushButton, QSpinBox, QDoubleSpinBox,
        )
        import AdvancedNesting.Commands.SheetCommands as _sc

        dlg = QDialog(Gui.getMainWindow())
        dlg.setWindowTitle("Configurazione Griglia Fogli")
        dlg.setMinimumWidth(360)
        root = QVBoxLayout(dlg)
        root.setSpacing(10)
        root.setContentsMargins(14, 14, 14, 14)

        lbl = QLabel(
            "<b>Griglia fogli</b><br>"
            "<small>Ogni foglio occupa una cella (col, row).<br>"
            "Le coordinate sono sempre deterministiche:<br>"
            "x = col × (larghezza + gap_x) &nbsp;&nbsp; "
            "y = row × (altezza + gap_y)</small>"
        )
        lbl.setWordWrap(True)
        root.addWidget(lbl)

        grid = QGridLayout()
        grid.setSpacing(8)

        grid.addWidget(QLabel("Colonne (N_COLS):"), 0, 0)
        spin_cols = QSpinBox()
        spin_cols.setRange(1, 20)
        spin_cols.setValue(_sc.GRID_N_COLS)
        spin_cols.setToolTip("Numero di fogli per riga prima di andare a capo")
        grid.addWidget(spin_cols, 0, 1)

        grid.addWidget(QLabel("Gap orizzontale (mm):"), 1, 0)
        spin_gx = QDoubleSpinBox()
        spin_gx.setRange(0, 500)
        spin_gx.setDecimals(1)
        spin_gx.setSingleStep(5)
        spin_gx.setValue(_sc.GRID_GAP_X)
        spin_gx.setToolTip("Spazio in mm tra i fogli sulla X")
        grid.addWidget(spin_gx, 1, 1)

        grid.addWidget(QLabel("Gap verticale (mm):"), 2, 0)
        spin_gy = QDoubleSpinBox()
        spin_gy.setRange(0, 500)
        spin_gy.setDecimals(1)
        spin_gy.setSingleStep(5)
        spin_gy.setValue(_sc.GRID_GAP_Y)
        spin_gy.setToolTip("Spazio in mm tra i fogli sulla Y")
        grid.addWidget(spin_gy, 2, 1)

        root.addLayout(grid)

        # Preview formula
        preview = QLabel()
        preview.setStyleSheet("color: #888; font-size: 11px;")
        preview.setWordWrap(True)
        root.addWidget(preview)

        def _update_preview():
            nc = spin_cols.value()
            gx = spin_gx.value()
            gy = spin_gy.value()
            preview.setText(
                f"Esempio con 6 fogli ({nc} col):\n"
                + "\n".join(
                    f"  Foglio {i+1:02d} → col={i%nc} row={i//nc}"
                    f"  x={i%nc * (2440+gx):.0f}  y={i//nc * (1220+gy):.0f}"
                    for i in range(min(6, 2 * nc))
                )
            )

        spin_cols.valueChanged.connect(lambda _: _update_preview())
        spin_gx.valueChanged.connect(lambda _: _update_preview())
        spin_gy.valueChanged.connect(lambda _: _update_preview())
        _update_preview()

        row = QHBoxLayout()
        btn_c = QPushButton("Annulla")
        btn_c.clicked.connect(dlg.reject)
        btn_ok = QPushButton("Applica")
        btn_ok.clicked.connect(dlg.accept)
        row.addStretch()
        row.addWidget(btn_c)
        row.addWidget(btn_ok)
        root.addLayout(row)

        try:
            accepted = dlg.exec()
        except AttributeError:
            accepted = dlg.exec_()

        try:
            from AdvancedNesting.qt_compat import QDialog as _D
            accepted = (accepted == _D.DialogCode.Accepted)
        except Exception:
            accepted = bool(accepted)

        if accepted:
            _sc.GRID_N_COLS = spin_cols.value()
            _sc.GRID_GAP_X  = spin_gx.value()
            _sc.GRID_GAP_Y  = spin_gy.value()

            # Propaga anche al NestingEngine (aggiorna i default di classe)
            try:
                from AdvancedNesting.Commands.NestingEngine import NestingEngine
                NestingEngine.GRID_N_COLS = _sc.GRID_N_COLS
                NestingEngine.GRID_GAP_X  = _sc.GRID_GAP_X
                NestingEngine.GRID_GAP_Y  = _sc.GRID_GAP_Y
                NestingEngine.SHEET_SPACING = _sc.GRID_GAP_X
            except Exception as e:
                FreeCAD.Console.PrintWarning(f"[GridConfig] NestingEngine non aggiornato: {e}\n")

            FreeCAD.Console.PrintMessage(
                f"✓ Griglia aggiornata: {_sc.GRID_N_COLS} col, "
                f"gap X={_sc.GRID_GAP_X:.0f} mm, gap Y={_sc.GRID_GAP_Y:.0f} mm\n"
            )

    def IsActive(self):
        return True


Gui.addCommand('AdvancedNesting_Sheet_GridConfig', GridConfigCommand())
