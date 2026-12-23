# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
import FreeCAD
import FreeCADGui as Gui
import os
import sys
import importlib
import locator
_wb_dir = os.path.dirname(locator.__file__)

# ── FIX "name '_wb_dir' is not defined" ──────────────────────────────────────
# FreeCAD esegue InitGui.py con exec() usando dizionari globals/locals
# SEPARATI: le variabili definite a livello di modulo finiscono nei "locals" e
# NON sono visibili da funzioni, metodi e corpo delle classi (che cercano nei
# "globals"). Qui tutto cio' che serve fuori dal livello di modulo viene
# pubblicato esplicitamente nei veri globals con _anw_publish().
def _anw_publish(**kw):
    globals().update(kw)

_anw_publish(FreeCAD=FreeCAD, Gui=Gui, os=os, sys=sys, importlib=importlib)


def _anw_find_wb_dir():
    """Cartella del workbench: indipendente da variabili di modulo."""
    import os
    import FreeCAD
    # La cartella puo' chiamarsi in qualsiasi modo (es. AdvancedNestingWorkbench_integrated
    # quando la installa l'Addon Manager o un git clone): locator.py sta nella cartella
    # del workbench e FreeCAD l'ha gia' messa in sys.path.
    try:
        import locator
        d = os.path.dirname(os.path.abspath(locator.__file__))
        if os.path.isfile(os.path.join(d, "InitGui.py")):
            return d
    except Exception:
        pass
    name = "AdvancedNestingWorkbench"
    cands = []
    try:
        cands.append(os.path.dirname(os.path.abspath(__file__)))
    except NameError:
        pass
    cands.append(os.path.join(FreeCAD.getUserAppDataDir(), "Mod", name))
    cands.append(os.path.join(FreeCAD.getResourceDir(), "Mod", name))
    for c in cands:
        if os.path.isfile(os.path.join(c, "InitGui.py")):
            return c
    for c in cands:
        if os.path.isdir(c):
            return c
    return cands[-1]


_anw_publish(_anw_find_wb_dir=_anw_find_wb_dir)

# ── Invalida cache moduli ANW ad ogni avvio ──────────────────────────────────
# Garantisce che FreeCAD rilegga i .py aggiornati invece dei .pyc obsoleti.
import sys as _sys
_anw_prefixes = ('Core.', 'Commands.', 'UI.', 'Core/', 'Commands/', 'UI/')
_anw_to_remove = [_k for _k in list(_sys.modules.keys())
                  if any(_k.startswith(_p) for _p in _anw_prefixes)
                  or _k in ('Core', 'Commands', 'UI')]
for _k in _anw_to_remove:
    _sys.modules.pop(_k, None)
del _anw_prefixes, _anw_to_remove


# ── Dipendenze Python ────────────────────────────────────────────────────────
# Il workbench NON installa pacchetti e NON modifica sys.path. Le dipendenze
# sono dichiarate in package.xml e le installa l'Addon Manager (oppure l'utente
# con pip, vedi README.md). Qui si fa solo una diagnosi che spiega cosa manca.
def _anw_check_dependencies():
    import importlib.util
    import importlib.metadata as _md
    # (pacchetto, cosa succede se manca)
    deps = (
        ("ezdxf", "direct DXF import/export unavailable (FreeCAD importDXF / OCC writer are used instead)"),
        ("numpy", "nesting still works but uses slower pure-Python code"),
        ("shapely", "some geometry features fall back to bounding boxes"),
        ("pyclipper", "the DeepNest method falls back to Bottom-Left Fill"),
    )
    found, missing = [], []
    for name, consequence in deps:
        try:
            if importlib.util.find_spec(name) is None:
                raise ImportError(name)
            try:
                ver = _md.version(name)
            except Exception:
                ver = "?"
            found.append("%s %s" % (name, ver))
        except Exception:
            missing.append((name, consequence))
    FreeCAD.Console.PrintMessage(
        "[AdvancedNesting] Python %s | %s\n" % (sys.version.split()[0], ", ".join(found) or "no optional packages found"))
    if missing:
        FreeCAD.Console.PrintWarning(
            "[AdvancedNesting] Missing Python package(s): %s.\n"
            "  Install them from the Addon Manager (Tools > Addon Manager > Advanced Nesting Workbench),\n"
            "  or manually with pip in FreeCAD's Python environment (see README.md).\n" %
            ", ".join(n for n, _ in missing))
        for n, c in missing:
            FreeCAD.Console.PrintWarning("    - %s: %s\n" % (n, c))


try:
    _anw_check_dependencies()
except Exception as _e:
    FreeCAD.Console.PrintWarning("[AdvancedNesting] dependency check failed: %s\n" % _e)

# ── Trova la cartella del workbench ──────────────────────────────────────────
_wb_name = "AdvancedNestingWorkbench"
_wb_dir = _anw_find_wb_dir()

if os.path.isdir(_wb_dir) and _wb_dir not in sys.path:
    sys.path.insert(0, _wb_dir)

# ── Logo del workbench (SVG in resources/) ───────────────────────────────────
_anw_icon = os.path.join(_wb_dir, "resources", "AdvancedNesting.svg")
if not os.path.isfile(_anw_icon):
    _anw_icon = ""
_anw_publish(_wb_name=_wb_name, _wb_dir=_wb_dir, _anw_icon=_anw_icon)

class AdvancedNestingWorkbench(Gui.Workbench):
    """Workbench Nesting Professionale v3.0 - UI Redesign"""

    MenuText = "Advanced Nesting"
    ToolTip  = "Nesting automatico 2D professionale"
    Icon     = _anw_icon

    def Initialize(self):
        # Carica moduli
        try:
            import Commands.SheetCommands as _sc
            import Commands.PartCommands as _pc
            import Commands.NestingCommands as _nc
            import Commands.ExportCommands as _ec
            import UI.Panels as _panels
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"Errore caricamento moduli: {e}\n")

        # ── Toolbar Riorganizzata ──────────────────────────────────
        self.appendToolbar("Nesting - Setup",
                           ["Nesting_ShowPanel", "Sheet_Create", "Sheet_GridConfig", "Part_ImportDXF"])
        
        self.appendToolbar("Nesting - Gestione",
                           ["Part_Add", "Part_Delete", "Nesting_Clear"])

        self.appendToolbar("Nesting - Algoritmi",
                           ["Nesting_Auto", "Nesting_Statistics"])
        
        self.appendToolbar("Nesting - Esporta",
                           ["Export_DXF", "Export_SVG", "Export_Report"])

        # ── Menu Riorganizzato ───────────────────────────────────
        self.appendMenu("Nesting", [
            "Nesting_ShowPanel",
            "Separator",
            "Sheet_Create",
            "Sheet_GridConfig",
            "Separator",
            "Part_ImportDXF",
            "Part_Add",
            "Part_Delete",
            "Separator",
            "Nesting_Clear",
            "Separator",
            "Nesting_Auto",
            "Nesting_Statistics",
            "Separator",
            "Export_DXF",
            "Export_SVG",
            "Export_Report",
        ])

        FreeCAD.Console.PrintMessage("Advanced Nesting Workbench v3.0 caricato\n")

    def Activated(self):
        try:
            from UI.Panels import NestingDock
            NestingDock.show()
        except Exception:
            pass

    def GetClassName(self):
        return "Gui::PythonWorkbench"

Gui.addWorkbench(AdvancedNestingWorkbench())
