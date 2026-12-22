# Third-party notices / Riconoscimenti

Advanced Nesting Workbench is (c) 2026 Eric Leonardo Riccio, released under the MIT License (see `LICENSE`).
It builds on the work of the projects below. Thank you to their authors.

## Algorithms and projects that inspired the DeepNest engine

`Core/DeepNestEngine.py` re-implements in Python the technique used by the open-source
projects **SVGnest** and **DeepNest** (No-Fit-Polygon via Minkowski sum, genetic algorithm
over insertion order and rotation, gravity-style placement). Their licenses are
reproduced below as acknowledgement.

- SVGnest — https://github.com/Jack000/SVGnest
- DeepNest (original) — https://github.com/Jack000/deepnest
- deepnest-next (community fork) — https://github.com/deepnest-next/deepnest

### SVGnest — MIT License

Text of the `LICENSE.txt` file in https://github.com/Jack000/SVGnest :

```
The MIT License (MIT)

Copyright (c) 2015 Jack Qiao

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### deepnest-next — MIT License

Text of the `LICENSE` file in https://github.com/deepnest-next/deepnest :

```
MIT License

Copyright (c) 2023-2024 Deepnest Contributors
Copyright (c) 2024 deepnest-next Contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

============================ END OF MIT LICENSE ==============================

Please see within the folders or the file headers for individual licenses.

Listed within:

https://github.com/deepnest-next/deepnest/blob/main/LICENSES.md
```

Academic reference cited by SVGnest for the orbital / NFP approach:
E. K. Burke et al., 2006 (irregular packing, bottom-left-fill heuristic).
The Bottom-Left Fill heuristic used by the "Bottom to Left" method is a classic algorithm
from the literature; this workbench contains its own implementation.

## Python packages (not bundled)

This workbench does **not** ship any third-party library. The following packages are
declared as dependencies in `package.xml` and are installed by the FreeCAD Addon Manager
(or by the user with pip), each under its own license:

| Package | License |
|---|---|
| ezdxf | MIT |
| numpy | BSD-3-Clause |
| shapely | BSD-3-Clause |
| pyclipper (optional) | MIT (wraps the Clipper library by Angus Johnson, Boost Software License) |

FreeCAD itself is LGPL-2.1-or-later (https://www.freecad.org).
