# SPDX-License-Identifier: MIT
"""Test del workbench dentro FreeCAD:  freecad tests/run_tests.py

Usa cartelle temporanee per il magazzino: i dati veri non vengono toccati.
"""
import os
import sys
import tempfile
import unittest

import FreeCAD
import FreeCADGui as Gui
import Part
from PySide import QtCore, QtWidgets

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(ROOT)   # solo per i test
V = FreeCAD.Vector
TMP = tempfile.mkdtemp(prefix="anw_test_")


def out(text):
    sys.__stdout__.write(text.encode("ascii", "replace").decode() + "\n")
    sys.__stdout__.flush()


class Stream:
    def write(self, text):
        out(text.rstrip("\n"))

    def flush(self):
        pass


def close_dialogs():
    box = QtWidgets.QApplication.activeModalWidget()
    if isinstance(box, QtWidgets.QMessageBox):
        yes = box.button(QtWidgets.QMessageBox.Yes)
        yes.click() if yes else box.accept()
    elif box is not None and box.windowTitle() == "Importa DXF":
        for button in box.findChildren(QtWidgets.QPushButton):
            if "File singolo" in button.text():
                button.click()
    elif box is not None:
        box.reject()


class AddonTest(unittest.TestCase):
    def setUp(self):
        from AdvancedNesting.Commands import MagazzinoManager as M
        M._data_dir = lambda: os.path.join(TMP, self.id())
        M._OLD_JSON_PATH = os.path.join(TMP, "none.json")
        self.M = M
        self.doc = FreeCAD.newDocument("Test")
        self.doc.UndoMode = 1

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def parts(self):
        return [o for o in self.doc.Objects if hasattr(o, "PartType")]

    def part(self, name, points):
        from AdvancedNesting.Commands.PartCommands import _tag_as_part
        obj = self.doc.addObject("Part::Feature", name)
        obj.Shape = Part.Face(Part.makePolygon([V(x, y, 0) for x, y in points + points[:1]]))
        _tag_as_part(obj, "test")
        return obj

    def dxf(self, name, units=4):
        import ezdxf
        drawing = ezdxf.new()
        drawing.header["$INSUNITS"] = units
        space = drawing.modelspace()
        space.add_lwpolyline([(0, 0), (4, 0), (4, 2), (0, 2)], close=True)
        space.add_circle((1, 1), 0.25)
        path = os.path.join(TMP, name + ".dxf")
        drawing.saveas(path)
        return path

    def test_stock_starts_empty_and_survives_a_broken_file(self):
        self.assertEqual(self.M.get_stock(), [])
        with open(self.M._json_path(), "w") as handle:
            handle.write("{broken")
        with self.assertRaises(self.M.MagazzinoError):
            self.M.aggiungi_lamiera("Rame", 100, 100, 1, 1)
        with open(self.M._json_path()) as handle:
            self.assertEqual(handle.read(), "{broken")

    def test_import_units_and_hole(self):
        from AdvancedNesting.Commands.PartCommands import _import_dxf_direct
        shape, _ = _import_dxf_direct(self.dxf("inch", units=1))
        self.assertAlmostEqual(shape.BoundBox.XLength, 101.6, 2)
        self.assertEqual(len(shape.Faces[0].Wires), 2)

    def test_import_command_and_undo(self):
        path = self.dxf("piastra")
        QtWidgets.QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (path, ""))
        Gui.runCommand("AdvancedNesting_Part_ImportDXF", 0)
        self.assertEqual(len(self.parts()), 1)
        self.doc.undo()
        self.assertEqual(len(self.parts()), 0)

    def test_quantity_names_and_undo(self):
        from AdvancedNesting.UI.Panels import _apply_quantity
        first = self.part("bracket_1", [(0, 0), (10, 0), (10, 10)])
        self.part("bracket_2", [(0, 0), (20, 0), (20, 10)])
        _apply_quantity(self.doc, first, 3)
        self.assertEqual(len(self.parts()), 4)
        self.doc.undo()
        self.assertEqual(len(self.parts()), 2)

    def test_nesting_no_overlap_export_and_undo(self):
        import ezdxf
        from ezdxf import bbox
        from AdvancedNesting.Commands.NestingCommands import _run
        from AdvancedNesting.Commands.ExportCommands import _export_via_sketch
        from AdvancedNesting.Commands.SheetCommands import _create_or_update_sheet
        from AdvancedNesting.Core.PartIdentity import find_overlaps
        shape = [(0, 0), (150, 0), (150, 50), (50, 50), (50, 200), (0, 200)]
        for algorithm in (0, 1):
            for part in self.parts():
                self.doc.removeObject(part.Name)
            self.part("staffa_quadrata", shape)
            self.part("plate_qty2", [(150 - x, y) for x, y in shape])
            _create_or_update_sheet(self.doc, 500, 400)
            self.doc.recompute()
            before = [p.Placement.Base for p in self.parts()]
            _run(self.doc, algorithm, 2.0, 10, 4, True)
            self.assertEqual(len(self.parts()), 2)
            self.assertEqual(find_overlaps(self.doc), [])
            sheet = [o for o in self.doc.Objects if hasattr(o, "SheetType")][0]
            path = os.path.join(TMP, "out%d.dxf" % algorithm)
            ok, info = _export_via_sketch(self.doc, sheet, path,
                                          {"include_border": False, "include_copies": True})
            self.assertTrue(ok, info)
            box = bbox.extents(ezdxf.readfile(path).modelspace())
            boxes = [p.Shape.BoundBox for p in self.parts()]
            self.assertAlmostEqual(box.extmin.x, min(b.XMin for b in boxes) - sheet.SheetXOffset, 2)
            self.assertAlmostEqual(box.extmax.y, max(b.YMax for b in boxes) - sheet.SheetYOffset, 2)
        self.doc.undo()
        self.assertEqual(len(before), len(self.parts()))

    def test_panel_nesting_and_undo(self):
        from AdvancedNesting.UI.Panels import NestingDock
        from AdvancedNesting.Commands.SheetCommands import _create_or_update_sheet
        for index in (0, 1):
            self.part("p%d" % index, [(0, 0), (60, 0), (60, 30), (0, 30)])
        _create_or_update_sheet(self.doc, 500, 400)
        self.doc.recompute()
        start = [tuple(p.Placement.Base) for p in self.parts()]
        NestingDock.show()
        panel = NestingDock._instance.widget()
        panel = panel if hasattr(panel, "_run_nesting") else panel.widget()
        panel._run_nesting()
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(4000, loop.quit)
        loop.exec_()
        self.assertTrue(panel.run.isEnabled())
        self.assertTrue(all(getattr(p, "NestSheetName", "") for p in self.parts()))
        self.doc.undo()
        self.assertEqual([tuple(p.Placement.Base) for p in self.parts()], start)

    def panel_nest(self, panel, start):
        start()
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(5000, loop.quit)
        loop.exec_()
        self.assertTrue(panel.run.isEnabled())

    def panel(self):
        from AdvancedNesting.UI.Panels import NestingDock
        NestingDock.show()
        return NestingDock._instance.widget()

    def test_part_list_shows_names(self):
        from AdvancedNesting.Commands.PartCommands import _tag_as_part
        panel = self.panel()
        obj = self.part("flangia_2", [(0, 0), (10, 0), (10, 10)])
        obj.SourceFile = "/x/flangia_2.dxf"     # come un pezzo importato
        panel.refresh()
        self.assertEqual(panel.table.item(0, 2).text(), "flangia_2")

    def test_cut_choose_sheets_and_new_nest(self):
        from AdvancedNesting.Commands import ExportCommands as E, MicroJointDialog as J
        from AdvancedNesting.Commands.SheetCommands import _create_or_update_sheet
        from AdvancedNesting.Core.PartIdentity import summary, active_parts, share_identity
        panel = self.panel()
        voce = self.M.aggiungi_lamiera(panel.smat.currentText(), 1000, 500,
                                       panel.sthick.value() or 1, 4)
        for i in range(10):
            self.part("quadro_%d" % (i + 1), [(0, 0), (450, 0), (450, 450), (0, 450)])
            share_identity(self.parts()[0], self.parts()[-1])
        _create_or_update_sheet(self.doc, 1000, 500)
        self.doc.recompute()
        self.panel_nest(panel, panel._run_nesting)

        def stock():
            return self.M.trova_per_id(voce["id"])["quantita"]

        def state():
            s = summary(self.doc)
            return tuple(s[k] for k in ("richiesti", "tagliati", "attesa", "non_piazzati", "rimasti"))

        # solo proposta
        self.assertEqual((stock(), state()), (4, (10, 0, 10, 0, 10)))
        self.assertEqual([o.Quantity for o in self.parts()], [1] * 10)

        folder = tempfile.mkdtemp(dir=TMP)
        choice = {"sheets": ["Foglio_02", "Foglio_04"], "accept": True}

        def run_dialog(dlg):
            if not choice["accept"]:
                return 0
            dlg.edit_folder.setText(folder)
            if dlg.list_sheets.count() == 5:    # 5 fogli, 4 lamiere
                for i in range(5):
                    dlg.list_sheets.item(i).setCheckState(QtCore.Qt.Checked)
                self.assertTrue(dlg.btn_ok.isEnabled())   # chiede Sì/No all'esportazione
                for i in range(5):
                    dlg.list_sheets.item(i).setCheckState(QtCore.Qt.Unchecked)
            for i in range(dlg.list_sheets.count()):
                item = dlg.list_sheets.item(i)
                if item.data(QtCore.Qt.UserRole).Label in choice["sheets"]:
                    item.setCheckState(QtCore.Qt.Checked)
            self.assertTrue(dlg.btn_ok.isEnabled())
            dlg._do_export()
            return dlg.result()

        E.ExportDXFDialog.exec = E.ExportDXFDialog.exec_ = run_dialog
        J.chiedi_micro_joint = lambda *a: {"enabled": False}
        for name in ("information", "warning", "critical"):
            setattr(QtWidgets.QMessageBox, name, staticmethod(lambda *a, **k: None))
        QtWidgets.QMessageBox.question = staticmethod(lambda *a, **k: QtWidgets.QMessageBox.Yes)

        def unchanged():
            self.assertEqual((stock(), state()), (4, (10, 0, 10, 0, 10)))
            self.assertEqual(os.listdir(folder), [])
            self.assertFalse(any(o.Name.startswith("_tmp") for o in self.doc.Objects))

        choice["accept"] = False            # annullato
        panel._mag_conferma_taglio()
        unchanged()
        choice["accept"] = True
        J_ok, J.chiedi_micro_joint = J.chiedi_micro_joint, lambda *a: None
        panel._mag_conferma_taglio()        # annullato alla seconda finestra
        unchanged()
        J.chiedi_micro_joint = J_ok

        # fallisce il secondo DXF
        sketch, ez, occ = E._export_via_sketch, E._export_dxf_ezdxf, E._export_dxf_occ
        calls = []

        def second_fails(*a, **k):
            calls.append(1)
            return sketch(*a, **k) if len(calls) == 1 else (False, "simulato")

        E._export_via_sketch = second_fails
        E._export_dxf_ezdxf = E._export_dxf_occ = lambda *a, **k: (False, "simulato")
        panel._mag_conferma_taglio()
        E._export_via_sketch, E._export_dxf_ezdxf, E._export_dxf_occ = sketch, ez, occ
        unchanged()

        # fallisce il salvataggio del magazzino dopo i DXF
        save, self.M._save = self.M._save, lambda data: (_ for _ in ()).throw(OSError("disco"))
        panel._mag_conferma_taglio()
        self.M._save = save
        unchanged()

        panel._mag_conferma_taglio()
        self.assertEqual(sorted(os.listdir(folder)),
                         ["nesting_Foglio_02.dxf", "nesting_Foglio_04.dxf"])
        self.assertEqual((stock(), state()), (2, (10, 4, 6, 0, 6)))
        cut = [o for o in self.parts() if getattr(o, "CutDone", False)]
        self.assertEqual(sorted({o.NestSheetName for o in cut}), ["Foglio_02", "Foglio_04"])
        self.assertAlmostEqual(cut[0].ViewObject.ShapeColor[0], 0.82, 2)
        import ezdxf
        for name in os.listdir(folder):
            self.assertTrue(len(ezdxf.readfile(os.path.join(folder, name)).modelspace()) >= 8)

        choice["sheets"], folder = ["Foglio_03"], tempfile.mkdtemp(dir=TMP)
        panel._mag_conferma_taglio()        # secondo taglio dalla stessa proposta
        self.assertEqual((stock(), state()), (1, (10, 6, 4, 0, 4)))

        self.panel_nest(panel, panel._new_nest)
        self.assertEqual((stock(), state()), (1, (10, 6, 4, 0, 4)))
        self.assertEqual(len(active_parts(self.doc)), 4)
        self.assertEqual(len(self.parts()), 4)
        sheets = [o for o in self.doc.Objects if hasattr(o, "SheetType")]
        self.assertEqual(len(sheets), 2)
        self.assertFalse(getattr(sheets[0], "SheetCut", False))
        self.assertEqual(panel.table.item(0, 2).text(), "quadro_1")
        self.assertEqual(panel.summary_table.item(1, 1).text(), "6")

        choice["sheets"], folder = [sheets[0].Label], tempfile.mkdtemp(dir=TMP)
        panel._mag_conferma_taglio()
        self.assertEqual((stock(), state()), (0, (10, 8, 2, 0, 2)))

    def test_micro_joints_keep_open_lines(self):
        from AdvancedNesting.Core import MicroJoint as J
        face = Part.Face(Part.makePolygon([V(0, 0, 0), V(100, 0, 0), V(100, 50, 0),
                                           V(0, 50, 0), V(0, 0, 0)]))
        line = Part.makeLine(V(20, 25, 0), V(80, 25, 0))
        cut = J.applica(Part.makeCompound([face, line]), dict(J.DEFAULT, per_type={}))
        self.assertTrue(any(abs(e.Length - 60) < 1e-6 for e in cut.Edges))

    def test_new_copies_never_reread_the_dxf(self):
        from AdvancedNesting.UI.Panels import _apply_quantity
        master = self.part("piastra", [(0, 0), (30, 0), (30, 10)])
        master.SourceFile = self.dxf("altro")     # sul disco c'e' un'altra forma
        master.addProperty("App::PropertyInteger", "DXFPiece", "Nesting", "")
        master.DXFPiece = 2
        _apply_quantity(self.doc, master, 3)
        for part in self.parts():
            self.assertAlmostEqual(part.Shape.BoundBox.XLength, 30, 6)
            self.assertEqual(part.DXFPiece, 2)

    def test_curves_are_accurate_in_metres(self):
        import ezdxf
        from AdvancedNesting.Commands.PartCommands import _import_dxf_direct
        for kind in ("ellipse", "spline"):
            drawing = ezdxf.new()
            drawing.header["$INSUNITS"] = 6
            space = drawing.modelspace()
            if kind == "ellipse":
                space.add_ellipse((0, 0), major_axis=(0.05, 0), ratio=1)
            else:
                spline = space.add_spline()
                spline.apply_construction_tool(
                    ezdxf.math.rational_bspline_from_arc(radius=0.05))
            path = os.path.join(TMP, kind + ".dxf")
            drawing.saveas(path)
            shape, info = _import_dxf_direct(path)
            self.assertIsNotNone(shape, info)
            centre = shape.BoundBox.Center      # l'import puo' spostare la forma
            worst = max(abs(50 - ((e.Vertexes[0].Point + e.Vertexes[-1].Point) * 0.5
                                  - centre).Length) for e in shape.Edges)
            self.assertLess(worst, 0.15, kind)

    def test_gap_check_uses_exact_layer_names(self):
        import ezdxf
        from AdvancedNesting.Commands import DXFCloseGaps as G
        drawing = ezdxf.new()
        for a, b in (((0, 0), (10, 0)), ((10.5, 0), (20, 0))):
            drawing.modelspace().add_line(a, b, dxfattribs={"layer": "cut_info"})
        openings = G._trova_aperture(drawing.modelspace(), 0.01, {"info"})[0]
        self.assertEqual(len(openings), 1)

    def test_toolbar_commands_have_icons(self):
        from PySide import QtGui
        for bar in ("Setup", "Gestione", "Algoritmi", "Esporta"):
            found = Gui.activeWorkbench().getToolbarItems()["Nesting - " + bar]
            for name in found:
                path = Gui.Command.get(name).getInfo()["pixmap"]
                self.assertTrue(os.path.isfile(path), name)
                self.assertFalse(QtGui.QIcon(path).pixmap(32, 32).isNull(), name)

    def test_add_to_nest_keeps_custom_gap(self):
        from AdvancedNesting.Commands.SheetCommands import _create_or_update_sheet
        square = [(0, 0), (100, 0), (100, 100), (0, 100)]
        self.part("base", square)
        _create_or_update_sheet(self.doc, 1000, 500)
        self.doc.recompute()
        panel = self.panel()
        self.panel_nest(panel, panel._run_nesting)
        new = self.part("nuovo_2", square)
        new.addProperty("App::PropertyFloat", "CustomGap", "Nesting", "")
        new.CustomGap = 40.0
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(new)
        self.panel_nest(panel, panel._add_selected_to_nest)
        self.assertTrue(new.NestSheetName)
        other = self.parts()[0]
        distance = new.Shape.distToShape(other.Shape)[0]
        out("DISTANZA %.2f" % distance)
        self.assertGreaterEqual(distance, 39.9)
        self.doc.undo()                 # un solo Annulla toglie l'aggiunta
        self.assertFalse(getattr(new, "NestSheetName", ""))

    def test_new_names_svg_folder_and_stock_refresh(self):
        from AdvancedNesting.Commands import ExportCommands as E, MicroJointDialog as J
        from AdvancedNesting.Commands.SheetCommands import _create_or_update_sheet
        from AdvancedNesting.Core.Prefs import get_last_dir, set_last_dir
        import xml.dom.minidom
        panel = self.panel()
        self.part("quadro", [(0, 0), (100, 0), (100, 100), (0, 100)])
        _create_or_update_sheet(self.doc, 1000, 500)
        self.doc.recompute()
        self.panel_nest(panel, panel._run_nesting)
        voce = self.M.aggiungi_lamiera(panel.smat.currentText(), 1000, 500,
                                       panel.sthick.value() or 1, 1)
        panel._mag_refresh()
        self.assertIn("1/1", panel.mag_banner.text())

        folder = tempfile.mkdtemp(dir=TMP)
        set_last_dir("ExportDir", folder)
        self.assertEqual(get_last_dir("ExportDir"), folder)
        old = os.path.join(folder, "nesting_Foglio_01.dxf")
        with open(old, "w") as handle:
            handle.write("vecchio")

        def run_dialog(dlg):
            self.assertEqual(dlg.edit_folder.text(), folder)
            item = dlg.list_sheets.item(0)
            self.assertIn("nesting_Foglio_01_2", item.text())
            item.setCheckState(QtCore.Qt.Checked)
            dlg.btn_svg.click()
            return dlg.result()

        E.ExportDXFDialog.exec = E.ExportDXFDialog.exec_ = run_dialog
        J.chiedi_micro_joint = lambda *a: {"enabled": False}
        QtWidgets.QMessageBox.information = staticmethod(lambda *a, **k: None)
        panel._mag_conferma_taglio()
        self.assertEqual(sorted(os.listdir(folder)),
                         ["nesting_Foglio_01.dxf", "nesting_Foglio_01_2.svg"])
        with open(old) as handle:
            self.assertEqual(handle.read(), "vecchio")
        svg = xml.dom.minidom.parse(os.path.join(folder, "nesting_Foglio_01_2.svg"))
        self.assertEqual(svg.documentElement.getAttribute("width"), "1000.0mm")
        self.assertEqual(len(svg.getElementsByTagName("path")), 8)   # bordo + pezzo
        self.assertEqual(self.M.trova_per_id(voce["id"])["quantita"], 0)

    def test_identical_arcs_make_one_row_and_orientation_is_used(self):
        import math
        from AdvancedNesting.Commands.NestingEngine import NestingEngine
        from AdvancedNesting.Commands.SheetCommands import _create_or_update_sheet
        from AdvancedNesting.Core.PartIdentity import active_parts, find_overlaps

        def point(radius, angle):
            return V(radius * math.sin(angle), radius * math.cos(angle), 0)

        half = math.radians(50)
        for index in range(6):
            arc = self.part("arco_%d" % index, [(0, 0), (1, 0), (1, 1)])
            arc.Shape = Part.Face(Part.Wire([
                Part.Arc(point(500, -half), point(500, 0), point(500, half)).toShape(),
                Part.makeLine(point(500, half), point(430, half)),
                Part.Arc(point(430, half), point(430, 0), point(430, -half)).toShape(),
                Part.makeLine(point(430, -half), point(500, -half))]))
            arc.SourceFile = "/tmp/arco.dxf"
        sheet = _create_or_update_sheet(self.doc, 2500, 1250)
        sheet.addProperty("App::PropertyString", "SheetOrientation", "M", "")
        sheet.SheetOrientation = "portrait"
        self.doc.recompute()
        parts = active_parts(self.doc)
        engine = NestingEngine(sheet, parts, gap_between=2, border_margin=2,
                               rotation_angles=[0, 90, 180, 270])
        engine.archi_in_fila = True
        engine.pack_deepnest()
        self.doc.recompute()
        made = [o for o in self.doc.Objects if hasattr(o, "SheetXOffset")][0]
        self.assertEqual((made.SheetWidth, made.SheetHeight), (1250, 2500))
        self.assertEqual(len({round(p.Shape.BoundBox.YMin) for p in parts}), 1)
        self.assertEqual(find_overlaps(self.doc), [])

    def test_fill_holes_is_safe_and_takes_from_the_top(self):
        from AdvancedNesting.Core.NestingEngine import NestingEngine
        from AdvancedNesting.Core.TrueShapeNest import problemi
        from AdvancedNesting.Commands.ExportCommands import _difetti
        from AdvancedNesting.Commands.SheetCommands import _create_or_update_sheet
        sheet = _create_or_update_sheet(self.doc, 1000, 500)
        sheet.addProperty("App::PropertyFloat", "SheetXOffset", "Sheet", "")
        self.doc.recompute()

        def rect(name, x, y, w, h, label):
            obj = self.part(name, [(0, 0), (w, 0), (w, h), (0, h)])
            obj.Placement.Base = FreeCAD.Vector(x, y, 0)
            obj.addProperty("App::PropertyString", "NestSheetName", "Nesting", "")
            obj.NestSheetName = label
            return obj

        big = rect("grande", 2, 2, 996, 450, sheet.Label)
        small = [rect("p%02d" % i, 1202 + (i % 12) * 76, 2 + (i // 12) * 21, 74, 19, "Ultimo")
                 for i in range(60)]
        from AdvancedNesting.Core.PartIdentity import share_identity
        for obj in small[1:]:
            share_identity(small[0], obj)
        self.doc.recompute()
        engine = NestingEngine(sheet, small, gap_between=2.0, border_margin=2.0)
        meta = [{"x_off": sheet.SheetXOffset, "y_off": 0.0, "label": sheet.Label,
                 "width": 1000.0, "height": 500.0, "sheet_obj": sheet}]
        moved, left = engine._deepnest_fill_holes(meta, [big], list(small))
        self.assertTrue(moved and left)
        self.assertEqual(problemi(self.doc, sheet, [big] + moved), [])
        self.assertLessEqual(max(p.Shape.BoundBox.YMax for p in moved), 498.01)
        # resta un blocco continuo in basso
        self.assertGreaterEqual(min(small.index(p) for p in moved), len(left) - 12)

        self.assertEqual(_difetti(self.doc, sheet), [])
        moved[0].Placement.Base = moved[1].Placement.Base
        moved[0].Placement.Rotation = moved[1].Placement.Rotation
        self.doc.recompute()
        self.assertIn("si sovrappone", _difetti(self.doc, sheet)[0])

    def test_defective_sheet_cannot_be_cut(self):
        from AdvancedNesting.Commands import ExportCommands as E, MicroJointDialog as J
        from AdvancedNesting.Commands.SheetCommands import _create_or_update_sheet
        panel = self.panel()
        for i in range(2):
            self.part("q%d" % i, [(0, 0), (100, 0), (100, 100), (0, 100)])
        _create_or_update_sheet(self.doc, 1000, 500)
        self.doc.recompute()
        self.panel_nest(panel, panel._run_nesting)
        voce = self.M.aggiungi_lamiera(panel.smat.currentText(), 1000, 500,
                                       panel.sthick.value() or 1, 1)
        first, second = self.parts()
        second.Placement = first.Placement          # sovrapposti di proposito
        self.doc.recompute()
        folder = tempfile.mkdtemp(dir=TMP)

        def run_dialog(dlg):
            dlg.edit_folder.setText(folder)
            dlg.list_sheets.item(0).setCheckState(QtCore.Qt.Checked)
            dlg._do_export()
            return dlg.result()

        E.ExportDXFDialog.exec = E.ExportDXFDialog.exec_ = run_dialog
        J.chiedi_micro_joint = lambda *a: {"enabled": False}
        for name in ("information", "warning", "critical"):
            setattr(QtWidgets.QMessageBox, name, staticmethod(lambda *a, **k: None))
        panel._mag_conferma_taglio()
        self.assertEqual(os.listdir(folder), [])
        self.assertEqual(self.M.trova_per_id(voce["id"])["quantita"], 1)
        self.assertFalse(any(getattr(o, "CutDone", False) for o in self.parts()))

    def test_separate_outlines_become_separate_parts(self):
        import ezdxf
        from AdvancedNesting.Commands import PartCommands as PC
        from AdvancedNesting.Core.PartIdentity import part_key
        drawing = ezdxf.new("R2010")
        drawing.header["$INSUNITS"] = 4
        msp = drawing.modelspace()
        msp.add_lwpolyline([(0, 0), (100, 0), (100, 50), (0, 50)], close=True)
        msp.add_line((10, 25), (90, 25))                                        # incisione
        msp.add_circle((20, 40), 3)                                             # foro
        msp.add_lwpolyline([(200, 0), (220, 0), (220, 20), (200, 20)], close=True)
        msp.add_line((300, 0), (320, 0))                                        # fuori da tutto
        path = os.path.join(tempfile.mkdtemp(dir=TMP), "due.dxf")
        drawing.saveas(path)
        PC.import_notes.clear()
        first, _ = PC._import_dxf_direct(path)
        second, _ = PC._import_dxf_direct(path, 1)
        self.assertEqual(PC.piece_count[path], 2)
        self.assertAlmostEqual(first.BoundBox.XLength, 100, 3)
        self.assertAlmostEqual(second.BoundBox.XLength, 20, 3)
        self.assertEqual(len(first.Edges), 6)       # contorno, incisione, foro
        self.assertEqual(len(second.Edges), 4)
        self.assertTrue(any("NON importate" in n for n in PC.import_notes))
        keys = []
        for piece, shape in enumerate((first, second)):
            obj = self.doc.addObject("Part::Feature", "due")
            obj.Shape = shape
            PC._tag_as_part(obj, "DXF_due", path)
            if piece:
                obj.addProperty("App::PropertyInteger", "DXFPiece", "Nesting", "")
                obj.DXFPiece = piece
            keys.append(part_key(obj))
        self.assertNotEqual(*keys)

    def unified(self, direction="horizontal", gaps=None, size=(1000, 500)):
        import AdvancedNesting.Core.NestingEngine as core
        from AdvancedNesting.Core.NestingEngine import NestingEngine
        from AdvancedNesting.Core.TrueShapeNest import problemi
        from AdvancedNesting.Commands.SheetCommands import _create_or_update_sheet
        # nel display virtuale dei test ridisegnare può richiedere minuti
        self.addCleanup(setattr, core, "_pump_gui_events", core._pump_gui_events)
        core._pump_gui_events = lambda *args, **kwargs: None
        sheet = _create_or_update_sheet(self.doc, *size)
        self.doc.recompute()
        parts = self.parts()
        engine = NestingEngine(sheet, parts, gap_between=2.0, border_margin=2.0,
                               scan_direction=direction, per_piece_gaps=gaps or {})
        engine.pack_unified()
        self.doc.recompute()
        for obj in self.doc.Objects:
            if getattr(obj, "SheetType", "") == "CuttingSheet" and hasattr(obj, "SheetXOffset"):
                on = [p for p in parts if p.NestSheetName == obj.Label]
                self.assertEqual(problemi(self.doc, obj, on), [])
                for i, a in enumerate(on):
                    for b in on[i + 1:]:
                        if a.Shape.BoundBox.intersect(b.Shape.BoundBox):
                            self.assertGreaterEqual(a.Shape.distToShape(b.Shape)[0], 1.9)
        return engine

    def test_unified_fills_holes_and_follows_direction(self):
        import Part
        frame = self.part("telaio", [(0, 0), (300, 0), (300, 300), (0, 300)])
        hole = Part.makePolygon([FreeCAD.Vector(x, y, 0) for x, y in
                                 [(50, 50), (250, 50), (250, 250), (50, 250), (50, 50)]])
        frame.Shape = Part.Compound(list(frame.Shape.Edges) + list(hole.Edges))
        small = [self.part("s%d" % i, [(0, 0), (60, 0), (60, 60), (0, 60)]) for i in range(30)]
        engine = self.unified("horizontal")
        self.assertEqual(engine.statistics["parts_placed"], 31)
        inside = frame.Shape.BoundBox
        in_hole = [p for p in small if inside.XMin < p.Shape.BoundBox.Center.x < inside.XMax
                   and inside.YMin < p.Shape.BoundBox.Center.y < inside.YMax]
        self.assertGreaterEqual(len(in_hole), 4)
        left = max(p.Shape.BoundBox.XMax for p in self.parts())
        self.unified("vertical")
        self.assertGreater(max(p.Shape.BoundBox.XMax for p in self.parts()), left)

    def test_unified_pairs_head_to_tail_and_keeps_custom_gap(self):
        from AdvancedNesting.Core.PartIdentity import share_identity, part_key
        from AdvancedNesting.Core.Unificato import Motore
        from AdvancedNesting.Core.NestingEngine import NestingEngine
        from AdvancedNesting.Commands.SheetCommands import _create_or_update_sheet
        tri = [self.part("t%d" % i, [(0, 0), (200, 0), (0, 150)]) for i in range(9)]
        for obj in tri[1:]:
            share_identity(tri[0], obj)
        engine = NestingEngine(_create_or_update_sheet(self.doc, 1000, 500), tri,
                               gap_between=2.0, border_margin=2.0)
        unit, gain = Motore(engine).blocco(tri[0], tri[1], 1.0)
        self.assertEqual(unit.members[1][1], 180)
        self.assertGreater(gain, 1.5)
        lone = self.part("largo", [(0, 0), (80, 0), (80, 80), (0, 80)])
        lone.addProperty("App::PropertyFloat", "CustomGap", "Nesting", "")
        lone.CustomGap = 30.0
        engine = self.unified(gaps={part_key(lone): 30.0})
        self.assertEqual(engine.statistics["parts_placed"], 10)
        for obj in tri:
            self.assertGreaterEqual(lone.Shape.distToShape(obj.Shape)[0], 29.9)

    def test_unified_from_panel_and_too_big_part(self):
        from AdvancedNesting.Commands.SheetCommands import _create_or_update_sheet
        panel = self.panel()
        self.part("ok", [(0, 0), (100, 0), (100, 100), (0, 100)])
        big = self.part("enorme", [(0, 0), (3000, 0), (3000, 3000), (0, 3000)])
        _create_or_update_sheet(self.doc, 1000, 500)
        self.doc.recompute()
        previous = panel.algo.currentIndex()
        panel.algo.setCurrentIndex(3)
        try:
            self.panel_nest(panel, panel._run_nesting)
        finally:
            panel.algo.setCurrentIndex(previous)
        first = [p for p in self.parts() if p.Label == "ok"][0]
        self.assertTrue(first.NestSheetName)
        self.assertFalse(big.NestSheetName)
        self.assertLess(big.Shape.BoundBox.YMax, 0)

    def test_deepnest_pair_interlock_from_panel(self):
        import Part
        from AdvancedNesting.Commands.SheetCommands import _create_or_update_sheet
        from AdvancedNesting.Core.PartIdentity import share_identity
        from AdvancedNesting.Core.TrueShapeNest import problemi
        panel = self.panel()
        points = [(0, 0), (100, 0), (100, 100), (49, 100), (49, 49), (0, 49)]
        parts = [self.part("t%d" % i, points) for i in range(9)]
        for obj in parts:
            obj.Shape = Part.Face(Part.Wire(obj.Shape.Edges))
        for obj in parts[1:]:
            share_identity(parts[0], obj)
        _create_or_update_sheet(self.doc, 1000, 500)
        self.doc.recompute()
        previous = panel.algo.currentIndex()
        panel.algo.setCurrentIndex(1)
        panel.chk_coppie.setChecked(True)
        try:
            self.panel_nest(panel, panel._run_nesting)
        finally:
            panel.algo.setCurrentIndex(previous)
            panel.chk_coppie.setChecked(False)
        self.assertEqual([o.Name for o in self.doc.Objects if o.Name.startswith("Coppia")], [])
        self.assertEqual(len(self.parts()), 9)
        self.assertTrue(all(o.NestSheetName for o in parts))
        sheets = [o for o in self.doc.Objects if hasattr(o, "SheetXOffset")]
        for sheet in sheets:
            self.assertEqual(problemi(self.doc, sheet,
                                      [o for o in parts if o.NestSheetName == sheet.Label]), [])
        turns = [round(o.Placement.Rotation.toEuler()[0]) % 360 for o in parts[:8]]
        for a, b in zip(turns[::2], turns[1::2]):
            self.assertEqual((a - b) % 360, 180)
        for i, a in enumerate(parts):
            for b in parts[i + 1:]:
                self.assertGreaterEqual(a.Shape.distToShape(b.Shape)[0], 1.99)

    def test_guided_window_and_status_lights(self):
        from AdvancedNesting.UI import ParamsWizard as W
        from AdvancedNesting.qt_compat import QDialog
        panel = self.panel()
        saved = (panel.algo.currentIndex(), panel.chk_coppie.isChecked(), panel.chk_diag_rot.isChecked())
        self.assertTrue(W.ParamsWizardDialog(panel).chk_coppie.isChecked())   # acceso di default
        original = W.ParamsWizardDialog.exec_

        def choose(dlg):
            self.assertEqual(dlg.algo.count(), panel.algo.count())
            dlg.algo.setCurrentIndex(3)
            dlg.chk_coppie.setChecked(False)
            dlg.chk_diag_rot.setChecked(True)
            dlg._finish()
            return QDialog.Accepted

        W.ParamsWizardDialog.exec_ = choose
        try:
            panel._open_params_wizard()
            self.assertEqual(panel.algo.currentIndex(), 3)
            self.assertFalse(panel.chk_coppie.isChecked())
            states = {name: on for name, on, _ in panel._light_states()}
            self.assertEqual((states["Rotazioni 45°/135°"], states["Interlock"]), (True, False))
            self.assertIn("disattivo", panel.lbl_lights.text())
            panel.chk_coppie.setChecked(True)
            self.assertNotIn("disattivo", panel.lbl_lights.text().split("<br>")[2])
        finally:
            W.ParamsWizardDialog.exec_ = original
            panel.algo.setCurrentIndex(saved[0])
            panel.chk_coppie.setChecked(saved[1])
            panel.chk_diag_rot.setChecked(saved[2])

    def test_pair_orientation_is_respected(self):
        import Part
        from AdvancedNesting.Core.NestingEngine import NestingEngine
        import AdvancedNesting.Core.NestingEngine as core
        from AdvancedNesting.Commands.SheetCommands import _create_or_update_sheet
        from AdvancedNesting.Core.PartIdentity import share_identity
        from AdvancedNesting.Core.TrueShapeNest import problemi
        self.addCleanup(setattr, core, "_pump_gui_events", core._pump_gui_events)
        core._pump_gui_events = lambda *args, **kwargs: None
        points = [(0, 0), (100, 0), (100, 100), (49, 100), (49, 49), (0, 49)]
        parts = [self.part("t%d" % i, points) for i in range(12)]
        for obj in parts:
            obj.Shape = Part.Face(Part.Wire(obj.Shape.Edges))
        for obj in parts[1:]:
            share_identity(parts[0], obj)
        sheet = _create_or_update_sheet(self.doc, 1000, 600)
        self.doc.recompute()
        turns = {}
        for method in ("pack_unified", "pack_deepnest"):
            for verso in (0, 90, 45):
                engine = NestingEngine(sheet, parts, gap_between=2.0, border_margin=2.0)
                engine.pair_interlock, engine.pair_orientation = True, verso
                getattr(engine, method)()
                self.doc.recompute()
                got = {round(p.Placement.Rotation.toEuler()[0]) % 180 for p in parts}
                # il secondo pezzo della coppia è girato di 180°: modulo 180 coincide
                self.assertEqual(got, {verso}, (method, verso))
                for obj in [o for o in self.doc.Objects if hasattr(o, "SheetXOffset")]:
                    self.assertEqual(problemi(self.doc, obj,
                                              [p for p in parts if p.NestSheetName == obj.Label]), [])
                sheet = [o for o in self.doc.Objects if hasattr(o, "SheetType")][0]

    def test_statistics(self):
        from AdvancedNesting.Commands.SheetCommands import _create_or_update_sheet
        from AdvancedNesting.Core.Statistics import NestingStatistics
        sheet = _create_or_update_sheet(self.doc, 100, 100)
        part = self.part("a", [(0, 0), (10, 0), (10, 10), (0, 10)])
        self.assertAlmostEqual(NestingStatistics([sheet], [part]).calculate()["efficiency"], 1.0)


def main():
    code = 1
    try:
        timer = QtCore.QTimer()
        timer.timeout.connect(close_dialogs)
        timer.start(200)
        scope = {}
        with open(os.path.join(ROOT, "InitGui.py"), encoding="utf-8") as handle:
            exec(compile(handle.read(), "InitGui.py", "exec"), scope, scope)
        if "AdvancedNestingWorkbench" not in Gui.listWorkbenches():
            Gui.addWorkbench(scope["AdvancedNestingWorkbench"]())
        Gui.activateWorkbench("AdvancedNestingWorkbench")
        suite = unittest.TestLoader().loadTestsFromTestCase(AddonTest)
        result = unittest.TextTestRunner(stream=Stream(), verbosity=2).run(suite)
        code = 0 if result.wasSuccessful() else 1
    except Exception:
        import traceback
        out(traceback.format_exc())
    out("RESULT %d" % code)
    os._exit(code)


QtCore.QTimer.singleShot(1500, main)
