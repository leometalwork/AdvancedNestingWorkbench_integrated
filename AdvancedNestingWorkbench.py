# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
Advanced Nesting Workbench - Versione 1.0
Workbench professionale per nesting automatico in FreeCAD
Simile a Nest-Professor e Metallix

Autore: Leo Metalwork
Licenza: GPL v2
"""

import importlib
import sys as _sys

def _invalidate_pycache():
    """
    Rimuove i moduli ANW dalla cache di importazione Python
    ad ogni avvio del workbench, così FreeCAD rilegge sempre
    il .py aggiornato invece del .pyc obsoleto.
    """
    prefixes = ('Core.', 'Commands.', 'UI.', 'Core/', 'Commands/', 'UI/')
    to_remove = [k for k in list(_sys.modules.keys())
                 if any(k.startswith(p) for p in prefixes)
                 or k in ('Core', 'Commands', 'UI')]
    for k in to_remove:
        _sys.modules.pop(k, None)

_invalidate_pycache()



import FreeCAD
import FreeCADGui as Gui

__version__ = "1.0.0"
__author__ = "Leo Metalwork"
__license__ = "GPL v2"

def get_workbench_info():
    """Restituisce informazioni sulla workbench"""
    return {
        'name': 'Advanced Nesting',
        'version': __version__,
        'author': __author__,
        'description': 'Workbench professionale per nesting automatico',
        'features': [
            'Gestione fogli di taglio',
            'Gestione parti automatica',
            'Nesting Bottom-Left Fill',
            'Nesting con Algoritmo Genetico',
            'Rotazione automatica parti',
            'Export DXF, PDF, SVG',
            'Report dettagliati',
            'Statistiche in tempo reale'
        ]
    }

FreeCAD.Console.PrintMessage(f"""
╔════════════════════════════════════════════════════════════════╗
║         Advanced Nesting Workbench v{__version__}                    ║
║       Workbench Nesting Professionale per FreeCAD              ║
║                                                                ║
║  Funzionalità:                                                 ║
║  ✓ Nesting automatico (Bottom-Left Fill)                       ║
║  ✓ Algoritmo Genetico per ottimizzazione                      ║
║  ✓ Gestione fogli e parti completa                            ║
║  ✓ Export in DXF, PDF, SVG                                    ║
║  ✓ Report statistici dettagliati                              ║
║  ✓ Rotazione e scala parti                                    ║
║                                                                ║
║  Pronto all'uso!                                              ║
╚════════════════════════════════════════════════════════════════╝
\n""")
