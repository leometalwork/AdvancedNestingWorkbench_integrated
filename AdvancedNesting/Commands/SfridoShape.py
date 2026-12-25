# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""Legge il contorno di uno sfrido sagomato da un file DXF."""
import Part
from AdvancedNesting.Commands.PartCommands import _import_dxf_direct
from AdvancedNesting.Core.SheetShape import poligono


def contorno_da_dxf(path):
    """Ritorna (contorno, fori, larghezza, altezza) con origine in (0, 0)."""
    shape, info = _import_dxf_direct(path)
    if shape is None:
        raise ValueError(info)
    anelli = []
    for gruppo in Part.sortEdges(shape.Edges):
        wire = Part.Wire(gruppo)
        if not wire.isClosed():
            continue
        pts = [(p.x, p.y) for p in wire.discretize(Deflection=0.5)]
        if len(pts) >= 4:
            anelli.append(pts)
    if not anelli:
        raise ValueError("Nessun contorno chiuso nel DXF")
    anelli.sort(key=lambda r: poligono(r).area, reverse=True)
    esterno = poligono(anelli[0])
    fori = [r for r in anelli[1:] if esterno.contains(poligono(r))]
    x0, y0, x1, y1 = esterno.bounds

    def sposta(r):
        return [(round(x - x0, 3), round(y - y0, 3)) for x, y in r]

    return sposta(anelli[0]), [sposta(r) for r in fori], x1 - x0, y1 - y0
