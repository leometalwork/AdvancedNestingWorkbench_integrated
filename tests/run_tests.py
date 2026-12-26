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

    def test_same_file_is_one_part_even_without_identity(self):
        from AdvancedNesting.Core.PartIdentity import part_key
        square = [(0, 0), (10, 0), (10, 10), (0, 10)]
        first, second, other = [self.part(n, square) for n in ("bamba", "bamba_2", "x")]
        first.SourceFile = second.SourceFile = "/tmp/bamba.dxf"
        other.SourceFile = "/tmp/other.dxf"
        second.addProperty("App::PropertyString", "PartID", "Nesting", "")
        second.PartID = "random-id-from-earlier-build"
        self.assertEqual(part_key(first), part_key(second))
        self.assertNotEqual(part_key(first), part_key(other))

    def test_confirm_cut_fills_the_cut_list(self):
        from AdvancedNesting.UI.Panels import NestingDock
        from AdvancedNesting.Commands.SheetCommands import _create_or_update_sheet
        self.M.aggiungi_lamiera("Lamiera Fe", 500, 400, 1, 3)
        for name in ("a", "a_2", "a_3"):
            self.part(name, [(0, 0), (60, 0), (60, 30), (0, 30)]).SourceFile = "/tmp/a.dxf"
        _create_or_update_sheet(self.doc, 500, 400)
        self.doc.recompute()
        NestingDock.show()
        panel = NestingDock._instance.widget()
        panel = panel if hasattr(panel, "_run_nesting") else panel.widget()
        panel.sthick.setValue(1)
        panel.smat.setCurrentText("Lamiera Fe")
        panel._run_nesting()
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(4000, loop.quit)
        loop.exec_()
        panel._mag_conferma_taglio()
        self.assertEqual(sum(getattr(p, "CutCount", 0) for p in self.parts()), 3)
        panel._set_parts_filter("tagliati")
        self.assertEqual(panel.table.rowCount(), 1)
        panel._set_parts_filter("da_tagliare")
        self.assertEqual(panel.table.rowCount(), 0)
        panel._set_parts_filter("tutti")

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
