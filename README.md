# Advanced Nesting Workbench for FreeCAD

> **Note:** the user interface is currently available in Italian only.

**Tested:** automated tests on a FreeCAD 26.3.0 development build (2026-09-16), Linux, virtual display.
Not yet tested on the FreeCAD 26.3 final release or on Windows.

Nesting of 2D parts (DXF import) on sheets: **Bottom-Left Fill** and **DeepNest-style**
(NFP + genetic algorithm) methods, cavity filling, export to DXF/SVG/HTML report.

Author: **Eric Leonardo Riccio** — License: **MIT** (see `LICENSE`).

## Credits
The DeepNest method is inspired by SVGnest and DeepNest; bundled libraries are listed in
`THIRD_PARTY_NOTICES.md`. If you use or fork this workbench, please keep the copyright
notice and the license text, as the MIT license requires.

## Italiano
Workbench per il nesting di parti 2D (import DXF) su lamiere, con metodi Bottom-Left Fill e
DeepNest (NFP + algoritmo genetico). Autore: **Eric Leonardo Riccio**, licenza MIT. I riconoscimenti ai
progetti e alle librerie usate sono in `THIRD_PARTY_NOTICES.md`.

## Installation

**With the FreeCAD Addon Manager** (recommended): *Tools → Addon Manager → Advanced Nesting Workbench*.
The Addon Manager installs the Python dependencies declared in `package.xml`
(`ezdxf`, `numpy`, `shapely`, and optionally `pyclipper`).

**Manually**: copy this folder into FreeCAD's `Mod` directory (for the Snap build:
`~/snap/freecad/common/Mod/AdvancedNestingWorkbench`; elsewhere find it with
`FreeCAD.getUserAppDataDir()` in the Python console), then install the dependencies in
**FreeCAD's own Python environment** (the one used by the console), for example from the
FreeCAD Python console:

```python
import subprocess, sys
subprocess.check_call([sys.executable, "-m", "pip", "install", "ezdxf", "numpy", "shapely", "pyclipper"])
```

If that interpreter has no pip, install the packages with the system `pip3` for the same Python
version into a folder that FreeCAD's Python can see. Restart FreeCAD afterwards; the Report view
lists the packages found and what is missing. The workbench never installs packages by itself and
never modifies `sys.path`.

Without `pyclipper` the *DeepNest* method falls back to *Bottom-Left Fill*; without `ezdxf`
FreeCAD's built-in DXF import/export is used; `numpy` and `shapely` speed up and improve the geometry.

## Installazione (Italiano)

Con l'**Addon Manager** di FreeCAD (consigliato) le dipendenze Python dichiarate in `package.xml`
vengono installate in automatico. Per l'installazione manuale copia la cartella in `Mod` e installa
`ezdxf`, `numpy`, `shapely` (e opzionalmente `pyclipper`) nell'ambiente Python di FreeCAD con pip;
il workbench non installa pacchetti da solo e non modifica `sys.path`.

## Screenshots

![Advanced Nesting Workbench - Vista 1](Screenshot_20261216_084014.png)

![Advanced Nesting Workbench - Vista 2](Screenshot_20260409_232614.png)

## Disclaimer

This software generates cutting layouts. Always check every layout before cutting; the authors are not responsible for material waste or production errors.

## Tests

With FreeCAD closed, run `freecad tests/run_tests.py` from the repository folder.
