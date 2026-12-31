# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
MicroJoint.py - Interruzioni sul contorno dei pezzi, SOLO nel DXF esportato.

Nel DXF l'interruzione misura larghezza + kerf, così il ponte reale dopo il
taglio è quello richiesto.
"""
import json
import math

import FreeCAD
import Part

PREF = "User parameter:BaseApp/Preferences/Mod/AdvancedNesting"
DEFAULT = {"enabled": False, "n_outer": 2, "holes": True, "hole_min": 50.0,
           "n_hole": 2, "width": 0.2, "kerf": 0.1,
           "per_type": {}}   # nome pezzo -> numero sul perimetro (0 = nessuno)


def carica():
    cfg = dict(DEFAULT, per_type={})
    try:
        cfg.update(json.loads(FreeCAD.ParamGet(PREF).GetString("MicroJoint", "{}")))
    except Exception:
        pass
    return cfg


def salva(cfg):
    FreeCAD.ParamGet(PREF).SetString("MicroJoint", json.dumps(cfg))


def _anelli(shape):
    """Contorni del pezzo come liste di edge in ordine: [esterno, foro, foro...]."""
    if shape.Faces:
        wires = [w for f in shape.Faces for w in f.Wires]
    else:
        wires = [Part.Wire(g) for g in Part.sortEdges(shape.Edges)]
    wires.sort(key=lambda w: w.BoundBox.DiagonalLength, reverse=True)
    return wires


def _tratti(wire):
    """[(edge, inizio, lunghezza, invertito)] lungo il contorno."""
    edges = Part.__sortEdges__(wire.Edges)
    out, s, fine = [], 0.0, None
    for i, e in enumerate(edges):
        a = e.valueAt(e.getParameterByLength(0.0))
        b = e.valueAt(e.getParameterByLength(e.Length))
        if fine is None and len(edges) > 1:
            nxt = edges[1]
            estremi = [nxt.valueAt(nxt.FirstParameter), nxt.valueAt(nxt.LastParameter)]
            inv = min(a.distanceToPoint(p) for p in estremi) < \
                min(b.distanceToPoint(p) for p in estremi)
        elif fine is None:
            inv = False
        else:
            inv = fine.distanceToPoint(b) < fine.distanceToPoint(a)
        fine = a if inv else b
        out.append((e, s, e.Length, inv))
        s += e.Length
    return out, s


def _punto_e_tangente(edge, lunghezza, invertito):
    d = edge.Length - lunghezza if invertito else lunghezza
    p = edge.getParameterByLength(min(max(d, 0.0), edge.Length))
    t = edge.tangentAt(p)
    return (t.negative() if invertito else t), p


def _spigoli(tratti, totale):
    """Ascisse dove il contorno cambia direzione di oltre 20 gradi."""
    out = []
    for i, (e, s, ln, inv) in enumerate(tratti):
        pe, ps, pln, pinv = tratti[i - 1]
        t_prima = _punto_e_tangente(pe, pln, pinv)[0]
        t_dopo = _punto_e_tangente(e, 0.0, inv)[0]
        if math.degrees(t_prima.getAngle(t_dopo)) > 20:
            out.append(s % totale)
    return out


def posizioni(tratti, totale, n, gap):
    """n punti equidistanti, sfasati per cadere su tratti dritti/dolci."""
    spigoli = _spigoli(tratti, totale)
    margine = max(gap * 2, min(5.0, totale / 40.0))
    passi = 180

    def curvatura(s):
        for e, a, ln, inv in tratti:
            if a <= s <= a + ln:
                p = _punto_e_tangente(e, s - a, inv)[1]
                try:
                    return abs(e.curvatureAt(p))
                except Exception:
                    return 0.0
        return 0.0

    def costo(s):
        vicino = any(min(abs(s - c), totale - abs(s - c)) < margine for c in spigoli)
        return (1000.0 if vicino else 0.0) + curvatura(s) * 100.0

    best = None
    for i in range(passi):
        f = (totale / n) * (i + 0.5) / passi
        c = sum(costo(f + k * totale / n) for k in range(n))
        if best is None or c < best[0] - 1e-9:
            best = (c, f)
    return [best[1] + k * totale / n for k in range(n)]


def _pezzo(edge, d0, d1):
    """Porzione dell'edge tra le lunghezze d0 e d1 (nel verso dell'edge)."""
    p0, p1 = edge.getParameterByLength(d0), edge.getParameterByLength(d1)
    a, b = edge.valueAt(p0), edge.valueAt(p1)
    nome = type(edge.Curve).__name__
    if nome == "Line":
        return Part.makeLine(a, b)
    if nome == "Circle":
        if abs((d1 - d0) - 2 * math.pi * edge.Curve.Radius) < 1e-6:
            return edge
        m = edge.valueAt(edge.getParameterByLength((d0 + d1) / 2.0))
        arco = Part.ArcOfCircle(a, m, b)
        if arco.Axis.z < 0:            # il DXF vuole archi antiorari
            arco = Part.ArcOfCircle(b, m, a)
        return arco.toShape()
    return edge.Curve.toShape(min(p0, p1), max(p0, p1))


def _taglia(wire, n, gap):
    """Edge del contorno con n interruzioni larghe `gap`."""
    tratti, totale = _tratti(wire)
    n = min(n, int(totale / (gap * 10)))   # pezzo minuscolo: meno ponti
    buchi = []
    if n > 0:
        for s in posizioni(tratti, totale, n, gap):
            a, b = (s - gap / 2.0) % totale, (s + gap / 2.0) % totale
            buchi += [(a, b)] if a < b else [(a, totale), (0.0, b)]
    out = []
    for e, s, ln, inv in tratti:
        liberi = [(0.0, ln)]
        for a, b in buchi:
            a, b = a - s, b - s
            liberi = [seg for x, y in liberi
                      for seg in ((x, min(y, a)), (max(x, b), y))
                      if seg[1] - seg[0] > 1e-6]
        for x, y in liberi:
            out.append(_pezzo(e, ln - y, ln - x) if inv else _pezzo(e, x, y))
    return out


def applica(shape, cfg, nome=""):
    """
    Shape con le interruzioni, o None se il pezzo non ha contorni chiusi.
    Perimetro esterno: cfg['n_outer'] (o il valore del tipo di pezzo).
    Fori: solo se il lato più lungo raggiunge cfg['hole_min'].
    """
    wires = _anelli(shape)
    if not wires or not wires[0].isClosed():
        return None
    gap = float(cfg["width"]) + float(cfg["kerf"])
    proprio = cfg.get("per_type", {}).get(nome)
    n_outer = cfg["n_outer"] if proprio is None else proprio
    edges = []
    for i, w in enumerate(wires):
        if not w.isClosed():
            edges += w.Edges
            continue
        if i == 0:
            n = n_outer
        else:
            grande = max(w.BoundBox.XLength, w.BoundBox.YLength) >= cfg["hole_min"]
            n = cfg["n_hole"] if (cfg["holes"] and grande and proprio != 0) else 0
        edges += _taglia(w, int(n), gap)
    if shape.Faces:     # linee aperte (asole, incisioni): vanno esportate intere
        usati = [e for f in shape.Faces for e in f.Edges]
        edges += [e for e in shape.Edges if not any(e.isSame(u) for u in usati)]
    return Part.makeCompound(edges)
