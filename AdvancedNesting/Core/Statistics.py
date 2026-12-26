# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
import FreeCAD
from datetime import datetime

class NestingStatistics:
    """Calcola statistiche dettagliate di nesting"""

    def __init__(self, sheets, parts):
        self.sheets = sheets
        self.parts = parts
        self.stats = {}

    def calculate(self):
        """Calcola tutte le statistiche"""

        total_sheet_area = sum(s.SheetWidth * s.SheetHeight for s in self.sheets)
        total_parts_area = 0

        for part in self.parts:
            # FIX v14.4: usa l'area reale della sagoma se possibile, altrimenti bbox.
            # L'area della BoundBox sovrastima enormemente l'efficienza per forme
            # concave o ruotate (es. mezzaluna), portando a valori > 100%.
            try:
                # Area della proiezione 2D (XY)
                area = part.Shape.Area
                # Se è una Part::Feature con spessore, Area è la superficie totale.
                # Per il nesting 2D ci serve l'area della faccia o della sezione.
                if hasattr(part.Shape, 'Faces') and len(part.Shape.Faces) > 0:
                    # Somma l'area di tutte le facce parallele al piano XY
                    area = sum(f.Area for f in part.Shape.Faces if abs(f.CenterOfMass.z) < 1e-6)
                    if area <= 0: # Fallback se le facce non sono a Z=0
                        area = max(f.Area for f in part.Shape.Faces) / 2.0
                total_parts_area += area
            except Exception:
                bb = part.Shape.BoundBox
                total_parts_area += bb.XLength * bb.YLength

        efficiency = (total_parts_area / total_sheet_area * 100) if total_sheet_area > 0 else 0

        self.stats = {
            'timestamp': datetime.now(),
            'total_sheets': len(self.sheets),
            'total_parts': len(self.parts),
            'total_sheet_area': total_sheet_area,
            'total_parts_area': total_parts_area,
            'waste_area': total_sheet_area - total_parts_area,
            'efficiency': efficiency,
            'waste_percentage': 100 - efficiency,
        }

        return self.stats

    def print_report(self):
        """Stampa il report nel console"""
        if not self.stats:
            self.calculate()

        FreeCAD.Console.PrintMessage("\n" + "="*70 + "\n")
        FreeCAD.Console.PrintMessage("                    📊 STATISTICHE NESTING\n")
        FreeCAD.Console.PrintMessage("="*70 + "\n")
        FreeCAD.Console.PrintMessage(f"Data: {self.stats['timestamp'].strftime('%d/%m/%Y %H:%M:%S')}\n\n")

        FreeCAD.Console.PrintMessage(f"📋 Fogli: {self.stats['total_sheets']}\n")
        FreeCAD.Console.PrintMessage(f"🔧 Parti: {self.stats['total_parts']}\n\n")

        FreeCAD.Console.PrintMessage(f"📐 Area fogli: {self.stats['total_sheet_area']:.0f} mm² ({self.stats['total_sheet_area']/1000000:.4f} m²)\n")
        FreeCAD.Console.PrintMessage(f"📐 Area parti: {self.stats['total_parts_area']:.0f} mm² ({self.stats['total_parts_area']/1000000:.4f} m²)\n")
        FreeCAD.Console.PrintMessage(f"📐 Area scarto: {self.stats['waste_area']:.0f} mm² ({self.stats['waste_area']/1000000:.4f} m²)\n\n")

        FreeCAD.Console.PrintMessage(f"✅ Efficienza: {self.stats['efficiency']:.2f}%\n")
        FreeCAD.Console.PrintMessage(f"⚠️  Scarto: {self.stats['waste_percentage']:.2f}%\n")

        FreeCAD.Console.PrintMessage("="*70 + "\n\n")
