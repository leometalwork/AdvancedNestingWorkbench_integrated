# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
# Advanced Nesting Workbench - Commands Module

# DXFAnalyzer: analisi geometrica avanzata (cerchio circoscritto, fori, auto-orientamento)
try:
    from AdvancedNesting.Commands.DXFAnalyzer import DXFShapeAnalyzer, ShapeAnalysis, HoleInfo
except ImportError:
    try:
        from AdvancedNesting.Commands.DXFAnalyzer import DXFShapeAnalyzer, ShapeAnalysis, HoleInfo
    except ImportError:
        pass
