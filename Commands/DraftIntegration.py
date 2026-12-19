# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
import FreeCAD
import FreeCADGui as Gui
from FreeCAD import Vector, Placement, Rotation
import Draft

class DraftMoveCommand:
    """Sposta il pezzo usando Draft Move"""

    def GetResources(self):
        return {
            'Pixmap': '',
            'MenuText': 'Sposta (Draft)',
            'ToolTip': 'Sposta il pezzo selezionato come in Draft'
        }

    def Activated(self):
        selected = Gui.Selection.getSelection()

        if not selected:
            FreeCAD.Console.PrintWarning("❌ Seleziona un pezzo prima!\n")
            return

        part = selected[0]

        FreeCAD.Console.PrintMessage(f"🎨 DRAFT MOVE: {part.Name}\n\n")
        FreeCAD.Console.PrintMessage("1️⃣  Clicca il PUNTO INIZIALE (su vista 3D)\n")
        FreeCAD.Console.PrintMessage("2️⃣  Clicca il PUNTO FINALE\n")
        FreeCAD.Console.PrintMessage("3️⃣  Il pezzo si sposta\n\n")

        try:
            Draft.move([part], copy=False)
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"⚠️ {e}\n")
            FreeCAD.Console.PrintMessage("Alternativa: Modifica 'Position' in Proprietà\n")

    def IsActive(self):
        sel = Gui.Selection.getSelection()
        return len(sel) > 0

class DraftRotateCommand:
    """Ruota il pezzo usando Draft Rotate"""

    def GetResources(self):
        return {
            'Pixmap': '',
            'MenuText': 'Ruota (Draft)',
            'ToolTip': 'Ruota il pezzo selezionato come in Draft'
        }

    def Activated(self):
        selected = Gui.Selection.getSelection()

        if not selected:
            FreeCAD.Console.PrintWarning("❌ Seleziona un pezzo prima!\n")
            return

        part = selected[0]

        FreeCAD.Console.PrintMessage(f"🎨 DRAFT ROTATE: {part.Name}\n\n")
        FreeCAD.Console.PrintMessage("1️⃣  Clicca il CENTRO DI ROTAZIONE\n")
        FreeCAD.Console.PrintMessage("2️⃣  Digita l'ANGOLO (es: 45)\n")
        FreeCAD.Console.PrintMessage("3️⃣  Il pezzo ruota\n\n")

        try:
            Draft.rotate([part], copy=False)
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"⚠️ {e}\n")
            FreeCAD.Console.PrintMessage("Usa il pulsante 'Ruota +10°' invece\n")

    def IsActive(self):
        sel = Gui.Selection.getSelection()
        return len(sel) > 0

class DraftCloneCommand:
    """Clona il pezzo per replica veloce"""

    def GetResources(self):
        return {
            'Pixmap': '',
            'MenuText': 'Clone (Draft)',
            'ToolTip': 'Crea un clone del pezzo - utile per il nesting'
        }

    def Activated(self):
        selected = Gui.Selection.getSelection()

        if not selected:
            FreeCAD.Console.PrintWarning("❌ Seleziona un pezzo prima!\n")
            return

        part = selected[0]
        doc = FreeCAD.ActiveDocument

        try:
            clone = Draft.clone([part])

            clone[0].Placement.Base = Vector(
                part.Placement.Base.x + 30,
                part.Placement.Base.y,
                0
            )

            FreeCAD.Console.PrintMessage(f"✓ Clone creato: {clone[0].Name}\n")
            FreeCAD.Console.PrintMessage("  Sposta il clone dove vuoi\n")
            FreeCAD.ActiveDocument.recompute()

        except Exception as e:
            FreeCAD.Console.PrintWarning(f"❌ Errore: {e}\n")

    def IsActive(self):
        sel = Gui.Selection.getSelection()
        return len(sel) > 0

class QuickPositionCommand:
    """Posiziona velocemente il pezzo inserendo coordinate"""

    def GetResources(self):
        return {
            'Pixmap': '',
            'MenuText': 'Posiziona (Coordinate)',
            'ToolTip': 'Inserisci X,Y per posizionare il pezzo'
        }

    def Activated(self):
        selected = Gui.Selection.getSelection()

        if not selected:
            FreeCAD.Console.PrintWarning("❌ Seleziona un pezzo prima!\n")
            return

        part = selected[0]

        try:
            import tkinter as tk
            from tkinter import simpledialog

            root = tk.Tk()
            root.withdraw()
            root.attributes('-topmost', True)

            x = simpledialog.askfloat(
                "Coordinata X",
                f"Inserisci X (attuale: {part.Placement.Base.x:.0f}):",
                initialvalue=part.Placement.Base.x,
                parent=root
            )

            if x is None:
                root.destroy()
                return

            y = simpledialog.askfloat(
                "Coordinata Y",
                f"Inserisci Y (attuale: {part.Placement.Base.y:.0f}):",
                initialvalue=part.Placement.Base.y,
                parent=root
            )

            root.destroy()

            if y is not None:
                part.Placement.Base = Vector(x, y, 0)
                FreeCAD.ActiveDocument.recompute()

                FreeCAD.Console.PrintMessage(f"✓ {part.Name}: ({x:.0f}, {y:.0f})\n")

        except Exception as e:
            FreeCAD.Console.PrintWarning(f"❌ {e}\n")

    def IsActive(self):
        sel = Gui.Selection.getSelection()
        return len(sel) > 0

class QuickRotateCommand:
    """Ruota il pezzo inserendo l'angolo"""

    def GetResources(self):
        return {
            'Pixmap': '',
            'MenuText': 'Ruota (Angolo)',
            'ToolTip': 'Inserisci angolo per ruotare il pezzo'
        }

    def Activated(self):
        selected = Gui.Selection.getSelection()

        if not selected:
            FreeCAD.Console.PrintWarning("❌ Seleziona un pezzo prima!\n")
            return

        part = selected[0]

        try:
            import tkinter as tk
            from tkinter import simpledialog

            root = tk.Tk()
            root.withdraw()
            root.attributes('-topmost', True)

            angle = simpledialog.askfloat(
                "Angolo di Rotazione",
                "Inserisci angolo (0-360):",
                initialvalue=0,
                minvalue=0,
                maxvalue=360,
                parent=root
            )

            root.destroy()

            if angle is not None:
                part.Placement.Rotation = Rotation(0, 0, 1, angle)
                FreeCAD.ActiveDocument.recompute()

                FreeCAD.Console.PrintMessage(f"✓ {part.Name}: Ruotato a {angle:.0f}°\n")

        except Exception as e:
            FreeCAD.Console.PrintWarning(f"❌ {e}\n")

    def IsActive(self):
        sel = Gui.Selection.getSelection()
        return len(sel) > 0

# ✅ REGISTRA TUTTI
Gui.addCommand('Draft_Move', DraftMoveCommand())
Gui.addCommand('Draft_Rotate', DraftRotateCommand())
Gui.addCommand('Draft_Clone', DraftCloneCommand())
Gui.addCommand('Quick_Position', QuickPositionCommand())
Gui.addCommand('Quick_Rotate', QuickRotateCommand())
