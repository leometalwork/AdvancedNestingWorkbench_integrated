# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
# Advanced Nesting Workbench - Commands Module

# DXFAnalyzer: analisi geometrica avanzata (cerchio circoscritto, fori, auto-orientamento)
try:
    from Commands.DXFAnalyzer import DXFShapeAnalyzer, ShapeAnalysis, HoleInfo
except ImportError:
    try:
        from DXFAnalyzer import DXFShapeAnalyzer, ShapeAnalysis, HoleInfo
    except ImportError:
        pass
