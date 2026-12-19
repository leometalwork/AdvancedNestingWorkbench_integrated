# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
import FreeCAD
import FreeCADGui as Gui
from FreeCAD import Console

class SimpleDialog:
    """Dialog semplice basato su input/output console"""

    @staticmethod
    def get_sheet_params():
        """Chiede parametri foglio via console"""
        Console.PrintMessage("\n" + "="*50 + "\n")
        Console.PrintMessage("📋 CREA FOGLIO DI TAGLIO\n")
        Console.PrintMessage("="*50 + "\n")

        width = 210
        height = 297
        thickness = 2
        material = "Acciaio"
        name = "Sheet"

        Console.PrintMessage(f"Dimensioni standard: {width}x{height}x{thickness}mm\n")
        Console.PrintMessage(f"Materiale: {material}\n")
        Console.PrintMessage(f"Nome: {name}\n")
        Console.PrintMessage("="*50 + "\n\n")

        return width, height, thickness, material, name

    @staticmethod
    def get_part_params():
        """Chiede parametri parte via console"""
        Console.PrintMessage("\n" + "="*50 + "\n")
        Console.PrintMessage("🔧 CREA PARTE\n")
        Console.PrintMessage("="*50 + "\n")
        Console.PrintMessage("Forme disponibili: Rettangolo, Cerchio, Triangolo, Esagono\n")

        shape_type = "Rettangolo"
        width = 50
        height = 30
        quantity = 1
        name = "Part"

        Console.PrintMessage(f"Tipo: {shape_type}\n")
        Console.PrintMessage(f"Dimensioni: {width}x{height}mm\n")
        Console.PrintMessage(f"Quantità: {quantity}\n")
        Console.PrintMessage(f"Nome: {name}\n")
        Console.PrintMessage("="*50 + "\n\n")

        return shape_type, width, height, name, quantity

    @staticmethod
    def get_rotation_angle():
        """Chiede angolo rotazione"""
        return 90

    @staticmethod
    def show_message(title, message):
        """Mostra messaggio nel console"""
        Console.PrintMessage(f"\n[{title}]\n{message}\n")
