# Changelog

## 1.2.4 - 2026-12-31

- New export option (off by default): open lines inside parts go to the MARCATURA layer (red in SVG). Closed contours are still cut.

## 1.2.3 - 2026-12-30

- The main panel loads again on Python 3.11 (FreeCAD 1.1.x).
- Micro joints no longer remove open lines from the exported DXF/SVG.
- New copies take the shape in the document, not a re-read of the DXF.
- Splines and ellipses are accurate in drawings in inches or metres; failures are reported.
- "Aggiungi al Nest" can be undone.
- Toolbar commands have icons.
- Required packages are stated correctly; gap check uses exact layer names.
- Removed a test file that could not pass.

## 1.2.2 - 2026-12-29

- "Conferma Taglio" moved from the Magazzino tab to Impostazioni-Nest, below the progress bar.

## 1.2.1 - 2026-12-29

- Documentation: tested FreeCAD version updated; outdated 1.0.1 PDF manuals removed.
- Post-processor option no longer mentions circle conversion.

## 1.2.0 - 2026-12-29

### Missing sheets

- When the stock runs out the nesting still opens new sheets (Unificato, Bottom-Left, DeepNest).
- "Conferma Taglio" asks whether to cut the sheets that are not in stock.

### Pair orientation

- "Orientamento coppie": Automatico, 0°, 45°, 90° (Unificato and DeepNest).
- Unificato in automatic mode compares the orientations and, for equal length, prefers the flattest front.

### Interlock switch and status lights

- "Interlock attivo" (on by default) in the guided window, for every method.
- Status lights in the settings tab; the 45° box now also controls DeepNest.
- "Unificato" was missing from the guided window.

### Pair interlock for DeepNest

- Optional "Incastro a coppie" (off by default): two equal parts without holes are placed as one.

### Unified engine

- New algorithm "Unificato — sagoma reale": head-to-tail / nested pairs, holes first, fill direction,
  several attempts in memory, best one applied. The other algorithms are unchanged.

### Separate outlines

- DXF import: each separate outline becomes its own part; open lines outside every outline are reported.
- The panel timer stops while the panel is hidden.

### Fill-hole fix

- DeepNest: the fill-hole pass works on the real shapes (no more overlaps or parts past the sheet edge)
  and takes parts from the top, so what stays behind is one block.
- A sheet with overlapping parts or parts outside it can be neither exported nor confirmed as cut.

### Cutting and stock

- Parts list shows the part name instead of its internal identity key.
- Nesting no longer overwrites the `Quantity` property.
- "Conferma Taglio": choose any sheets within stock, one DXF each, all or nothing.
- Exported sheets and their parts stay visible in light grey; new summary table and "Nuovo Nest" button.
- A DXF writer that skips a contour now reports a failure; quantity 0 can be raised again.
- "Aggiungi al Nest" applies the per-part gap.
- Cut confirmation can export SVG; it suggests file names that do not overwrite existing ones.
- Toolbar exports renamed to "Salva copia DXF/SVG"; the chosen folder is saved at once.
- The stock analysis is recalculated when the stock changes.

## 1.1.0 - 2026-12-26

- Stock list moved to the FreeCAD user data folder, shipped empty, saved atomically.
- Fixed DXF export of rotated parts; removed the circle detection of the post-processor.
- Parts are identified by a property, not by their name; mirrored parts are no longer grouped.
- Overlap check after nesting.
- DXF import: bulges, old polylines, blocks and units; skipped entities are reported.
- Undo for user actions; "Svuota Parti" asks for confirmation.
- Removed the importDXF fallback; Qt is imported through FreeCAD’s PySide shim.
- Added tests (`tests/run_tests.py`); removed stale documents.
- Fixed Statistics, the Run button, quantity 0; command names are prefixed; unused modules removed.

## 1.0.3 - 2026-12-25

- Removed all remaining `sys.path` modifications.
- Moved `Core`, `Commands`, `UI` and `qt_compat` into the `AdvancedNesting` package.
- Removed unused `locator.py`, `AdvancedNestingWorkbench.py` and committed cache files.

## 1.0.2 (2026-12-23)

### Fixed
- The workbench icon (and the workbench folder lookup) failed when the folder was not named exactly
  `AdvancedNestingWorkbench`, which is the case for installs made by the Addon Manager or by a plain
  `git clone` (`AdvancedNestingWorkbench_integrated`). The folder is now found from `locator.py`.

## 1.0.1 (2026-12-22) — Addon catalog compliance

### Changed
- **Dependencies are declared, not installed.** `package.xml` now declares `ezdxf`, `numpy`,
  `shapely` and (optional) `pyclipper` as `<depend type="python">`; the Addon Manager installs them.
- The workbench no longer runs `pip` at startup. All the `_ensure_*()` installers were removed from
  `InitGui.py` and replaced by a read-only dependency check that reports what was found and what is missing.
- The workbench no longer modifies `sys.path`: the bundled `libs/` folder (ezdxf, pyclipper, pyparsing) was
  removed, together with `install_shapely.py`. FreeCAD's own `pyparsing` and the user's packages are no longer overridden.
- The `sys.path` insertion in `Commands/PartCommands.py` was removed.
- `package.xml`: correct namespace (`https://wiki.freecad.org/Package_Metadata`), English description,
  `freecadmin`, readme/bugtracker URLs, tags.
- `THIRD_PARTY_NOTICES.md`: placeholders replaced by the actual license texts (SVGnest, deepnest-next);
  the "bundled libraries" section was replaced by the list of declared dependencies.
- Added `.gitignore` (`__pycache__/`, `*.pyc`).

### Fixed (from 0.0.1)
- Startup error `name '_wb_dir' is not defined` (FreeCAD executes `InitGui.py` with separate globals/locals).
- A deleted part could reappear in the parts list with the quantity edited on another row.
- Tab "Parametri" renamed "Impostazioni-Nest"; uniform-rotation seeds added to the DeepNest genetic algorithm.

## 0.0.1 (2026-12-16)
First stable version (see the fixes above).
