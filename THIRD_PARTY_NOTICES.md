# Third-party notices / Riconoscimenti

Advanced Nesting Workbench is (c) 2026 Eric Leonardo Riccio, released under the MIT License (see `LICENSE`).
It builds on the work of the projects below. Thank you to their authors.

## Algorithms and projects that inspired the DeepNest engine

`Core/DeepNestEngine.py` re-implements in Python the technique used by the open-source
projects **SVGnest** and **DeepNest** (No-Fit-Polygon via Minkowski sum, genetic algorithm
over insertion order and rotation, gravity-style placement):

- SVGnest — https://github.com/Jack000/SVGnest — MIT License
  (the source header of `svgnest.js` states "Licensed under the MIT license").
- DeepNest — https://github.com/Jack000/Deepnest (original) and community forks such as
  https://github.com/deepnest-next/deepnest, whose main license is MIT.

> TODO before publishing: open the `LICENSE` file of each repository above and copy its
> copyright line EXACTLY into the blocks below. Do not publish with the placeholders.

```
MIT License

Copyright (c) [COPY THE EXACT COPYRIGHT LINE FROM THE SVGnest LICENSE FILE]

[...full MIT permission and warranty text, identical to the original LICENSE file...]
```

```
MIT License

Copyright (c) [COPY THE EXACT COPYRIGHT LINE FROM THE DeepNest LICENSE FILE]

[...full MIT permission and warranty text, identical to the original LICENSE file...]
```

Academic reference cited by SVGnest for the orbital / NFP approach:
E. K. Burke et al., 2006 (irregular packing, bottom-left-fill heuristic).
The Bottom-Left Fill heuristic used by the "Bottom to Left" method is a classic algorithm
from the literature; this workbench contains its own implementation.

## Libraries bundled in `libs/` (licenses kept in each `*.dist-info` folder)

| Library | Version | License | Copyright |
|---|---|---|---|
| ezdxf | 0.15.1 | MIT | (c) 2020 Manfred Moitzi |
| pyclipper | 1.4.0 | MIT | (c) 2015 Gregor Ratajc, Lukas Treyer, Maxime Chalton |
| pyparsing | 3.1.4 | MIT | see `libs/pyparsing-3.1.4.dist-info/LICENSE` |

pyclipper wraps the **Clipper** polygon library by Angus Johnson; see the license files shipped
inside `libs/pyclipper-1.4.0.dist-info/licenses/`.

## Libraries used but NOT bundled (provided by the FreeCAD environment)

- numpy — BSD-3-Clause
- shapely — BSD-3-Clause
- FreeCAD — LGPL-2.1-or-later (https://www.freecad.org)
