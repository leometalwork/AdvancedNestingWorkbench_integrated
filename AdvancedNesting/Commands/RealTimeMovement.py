# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
 
import FreeCAD
import FreeCADGui as Gui
from FreeCAD import Vector, Placement, Rotation

class RealTimeNesting:
    """Gestore Real-Time per movimento e rotazione"""

    def __init__(self):
        self.selected_part = None
        self.mode = None  # 'move' o 'rotate'
        self.start_pos = None
        self.start_mouse = None
        self.original_placement = None

        # Registra evento mouse
        try:
            Gui.Selection.addObserver(self)
        except:
            pass

    def addSelection(self, doc, obj, subelm):
        """Seleziona un pezzo"""
        self.selected_part = obj

    def enable_move_mode(self):
        """Attiva modalità movimento"""
        if not self.selected_part:
            return

        self.mode = 'move'
        self.original_placement = self.selected_part.Placement
        FreeCAD.Console.PrintMessage(f"🖱️ SPOSTA: {self.selected_part.Name}\n")
        FreeCAD.Console.PrintMessage("   Trascina con il mouse\n")

    def enable_rotate_mode(self):
        """Attiva modalità rotazione"""
        if not self.selected_part:
            return

        self.mode = 'rotate'
        self.original_placement = self.selected_part.Placement
        FreeCAD.Console.PrintMessage(f"🎡 RUOTA: {self.selected_part.Name}\n")
        FreeCAD.Console.PrintMessage("   Trascina a destra/sinistra\n")

    def move_delta(self, dx, dy):
        """Sposta il pezzo di dx, dy"""
        if not self.selected_part or self.mode != 'move':
            return

        new_pos = Vector(
            self.original_placement.Base.x + dx,
            self.original_placement.Base.y + dy,
            0
        )

        self.selected_part.Placement.Base = new_pos
        FreeCAD.ActiveDocument.recompute()

    def rotate_delta(self, dx):
        """Ruota il pezzo di dx gradi"""
        if not self.selected_part or self.mode != 'rotate':
            return

        angle = dx / 2  # 2 pixel = 1 grado
        curr_rot = self.original_placement.Rotation
        curr_angle = curr_rot.Angle if curr_rot.Axis == (0, 0, 1) else 0

        new_angle = (curr_angle + angle) % 360

        self.selected_part.Placement.Rotation = Rotation(0, 0, 1, new_angle)
        FreeCAD.ActiveDocument.recompute()

# Istanza globale
nesting_rt = RealTimeNesting()
