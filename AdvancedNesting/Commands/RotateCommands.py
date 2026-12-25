# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
import FreeCAD
import FreeCADGui as Gui
from FreeCAD import Vector, Placement, Rotation

class RotateClockwise10Command:
    """Ruota la parte di 10° intorno al suo centro"""

    def GetResources(self):
        return {
            'Pixmap': '',
            'MenuText': 'Ruota +10°',
            'ToolTip': 'Ruota la parte di 10° intorno al suo centro'
        }

    def Activated(self):
        selected = Gui.Selection.getSelection()

        if not selected:
            FreeCAD.Console.PrintWarning("❌ Seleziona una parte!\n")
            return

        part = selected[0]

        # ✅ CORRETTO: Ottieni il centro della parte
        bb = part.Shape.BoundBox
        center = Vector(
            bb.XMin + bb.XLength / 2,
            bb.YMin + bb.YLength / 2,
            0
        )

        # Ottieni rotazione attuale
        curr_rot = part.Placement.Rotation
        curr_angle = curr_rot.Angle if curr_rot.Axis == (0, 0, 1) else 0

        # Aggiungi 10 gradi
        new_angle = (curr_angle + 10) % 360

        # ✅ RUOTA INTORNO AL CENTRO DELLA PARTE
        # 1. Sposta al centro
        # 2. Ruota
        # 3. Sposta indietro
        part.Placement.Base = center
        part.Placement.Rotation = Rotation(0, 0, 1, new_angle)
        part.Placement.Base = part.Placement.Base - center + part.Placement.Base

        FreeCAD.ActiveDocument.recompute()

        FreeCAD.Console.PrintMessage(f"🔄 {part.Name}: +10° → {new_angle:.0f}°\n")

    def IsActive(self):
        sel = Gui.Selection.getSelection()
        return len(sel) > 0

class RotateCounterClockwise10Command:
    """Ruota la parte di -10° intorno al suo centro"""

    def GetResources(self):
        return {
            'Pixmap': '',
            'MenuText': 'Ruota -10°',
            'ToolTip': 'Ruota la parte di -10° intorno al suo centro'
        }

    def Activated(self):
        selected = Gui.Selection.getSelection()

        if not selected:
            FreeCAD.Console.PrintWarning("❌ Seleziona una parte!\n")
            return

        part = selected[0]

        # ✅ CORRETTO: Ottieni il centro della parte
        bb = part.Shape.BoundBox
        center = Vector(
            bb.XMin + bb.XLength / 2,
            bb.YMin + bb.YLength / 2,
            0
        )

        # Ottieni rotazione attuale
        curr_rot = part.Placement.Rotation
        curr_angle = curr_rot.Angle if curr_rot.Axis == (0, 0, 1) else 0

        # Sottrai 10 gradi
        new_angle = (curr_angle - 10) % 360

        # ✅ RUOTA INTORNO AL CENTRO DELLA PARTE
        part.Placement.Base = center
        part.Placement.Rotation = Rotation(0, 0, 1, new_angle)
        part.Placement.Base = part.Placement.Base - center + part.Placement.Base

        FreeCAD.ActiveDocument.recompute()

        FreeCAD.Console.PrintMessage(f"🔄 {part.Name}: -10° → {new_angle:.0f}°\n")

    def IsActive(self):
        sel = Gui.Selection.getSelection()
        return len(sel) > 0

class RotateClockwise90Command:
    """Ruota la parte di 90° intorno al suo centro"""

    def GetResources(self):
        return {
            'Pixmap': '',
            'MenuText': 'Ruota +90°',
            'ToolTip': 'Ruota la parte di 90° intorno al suo centro'
        }

    def Activated(self):
        selected = Gui.Selection.getSelection()

        if not selected:
            FreeCAD.Console.PrintWarning("❌ Seleziona una parte!\n")
            return

        part = selected[0]

        # ✅ CORRETTO: Ottieni il centro della parte
        bb = part.Shape.BoundBox
        center = Vector(
            bb.XMin + bb.XLength / 2,
            bb.YMin + bb.YLength / 2,
            0
        )

        # Ottieni rotazione attuale
        curr_rot = part.Placement.Rotation
        curr_angle = curr_rot.Angle if curr_rot.Axis == (0, 0, 1) else 0

        # Aggiungi 90 gradi
        new_angle = (curr_angle + 90) % 360

        # ✅ RUOTA INTORNO AL CENTRO DELLA PARTE
        part.Placement.Base = center
        part.Placement.Rotation = Rotation(0, 0, 1, new_angle)
        part.Placement.Base = part.Placement.Base - center + part.Placement.Base

        FreeCAD.ActiveDocument.recompute()

        FreeCAD.Console.PrintMessage(f"🔄 {part.Name}: +90° → {new_angle:.0f}°\n")

    def IsActive(self):
        sel = Gui.Selection.getSelection()
        return len(sel) > 0

class ResetRotationCommand:
    """Resetta la rotazione a 0°"""

    def GetResources(self):
        return {
            'Pixmap': '',
            'MenuText': 'Resetta Rotazione',
            'ToolTip': 'Riporta la parte a 0°'
        }

    def Activated(self):
        selected = Gui.Selection.getSelection()

        if not selected:
            FreeCAD.Console.PrintWarning("❌ Seleziona una parte!\n")
            return

        part = selected[0]

        # Resetta a 0°
        part.Placement.Rotation = Rotation(0, 0, 1, 0)

        FreeCAD.ActiveDocument.recompute()

        FreeCAD.Console.PrintMessage(f"🔄 {part.Name}: Resettato a 0°\n")

    def IsActive(self):
        sel = Gui.Selection.getSelection()
        return len(sel) > 0

# ✅ REGISTRA TUTTI
Gui.addCommand('Rotate_Plus10', RotateClockwise10Command())
Gui.addCommand('Rotate_Minus10', RotateCounterClockwise10Command())
Gui.addCommand('Rotate_Plus90', RotateClockwise90Command())
Gui.addCommand('Rotate_Reset', ResetRotationCommand())
