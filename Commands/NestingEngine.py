# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
Commands/NestingEngine.py  — wrapper
=====================================
Questo modulo re-esporta NestingEngine da Core/NestingEngine.py.

Mantenuto per compatibilità con i moduli che lo importano come:
    from Commands.NestingEngine import NestingEngine

Non duplicare qui il codice: modificare sempre Core/NestingEngine.py.
"""
import sys
import os

# Assicura che la root del workbench sia in sys.path
_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _root not in sys.path:
    sys.path.insert(0, _root)

from Core.NestingEngine import NestingEngine  # noqa: F401

__all__ = ['NestingEngine']
