# Changelog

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
