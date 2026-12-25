# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
DXFAnalyzer.py
==============
Analisi geometrica avanzata di shape DXF importate in FreeCAD.

Funzionalità:
  1. Calcolo del cerchio circoscritto (circumscribed circle) a partire
     dal punto più distante dal centro del contorno esterno.
     → Previene collisioni durante il nesting anche per shape concave/irregolari.

  2. Classificazione dei fori ospitanti (buchi interni):
     cerchi, rettangoli, quadrati con dimensioni esatte.

  3. Auto-orientamento: calcola l'angolo di rotazione ottimale che
     minimizza l'area del bounding box (orientamento minimo).

Uso:
    from AdvancedNesting.Commands.DXFAnalyzer import DXFShapeAnalyzer
    info = DXFShapeAnalyzer.analyze(part)
    # info.circ_center, info.circ_radius, info.holes, info.best_angle, ...
"""

import FreeCAD
from FreeCAD import Vector, Placement, Rotation
import Part
import math
from dataclasses import dataclass, field
from typing import List, Tuple, Optional


# ─────────────────────────────────────────────────────────────────────────────
#  Data classes
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class HoleInfo:
    """Descrive un foro/cavità interna alla parte."""
    shape_type: str           # 'circle' | 'rect' | 'square'
    center: Tuple[float, float]
    # Per cerchi:
    radius: float = 0.0
    diameter: float = 0.0
    # Per rettangoli/quadrati:
    width: float = 0.0
    height: float = 0.0
    # Angolo del rettangolo rispetto all'asse X (gradi)
    angle_deg: float = 0.0

    def __post_init__(self):
        if self.shape_type == 'circle' and self.diameter == 0.0:
            self.diameter = self.radius * 2.0
        if self.shape_type in ('rect', 'square') and self.radius == 0.0:
            # Raggio iscritto = metà del lato minore
            self.radius = min(self.width, self.height) / 2.0

    def can_fit_circle(self, part_radius: float, clearance: float = 1.0) -> bool:
        if self.shape_type == 'circle':
            return part_radius <= self.radius - clearance
        # Rettangolo: inscrive un cerchio
        return part_radius <= min(self.width, self.height) / 2.0 - clearance

    def can_fit_rect(self, pw: float, ph: float, clearance: float = 1.0) -> bool:
        c2 = clearance * 2.0
        if self.shape_type == 'circle':
            hw, hh = pw / 2.0, ph / 2.0
            return math.sqrt(hw ** 2 + hh ** 2) <= self.radius - clearance
        return pw + c2 <= self.width and ph + c2 <= self.height

    def __repr__(self):
        if self.shape_type == 'circle':
            return (f"HoleInfo(circle  cx={self.center[0]:.1f} cy={self.center[1]:.1f}"
                    f" r={self.radius:.2f} ø={self.diameter:.2f})")
        return (f"HoleInfo({self.shape_type:6s} cx={self.center[0]:.1f}"
                f" cy={self.center[1]:.1f} {self.width:.1f}×{self.height:.1f}"
                f" @{self.angle_deg:.1f}°)")


@dataclass
class ShapeAnalysis:
    """Risultato completo dell'analisi di una shape DXF."""
    part_name: str = ""

    # ── Bounding box del contorno ESTERNO ──────────────────────────────────
    outer_xmin: float = 0.0
    outer_ymin: float = 0.0
    outer_xmax: float = 0.0
    outer_ymax: float = 0.0

    @property
    def bbox_width(self):  return self.outer_xmax - self.outer_xmin
    @property
    def bbox_height(self): return self.outer_ymax - self.outer_ymin
    @property
    def bbox_cx(self):     return (self.outer_xmin + self.outer_xmax) / 2.0
    @property
    def bbox_cy(self):     return (self.outer_ymin + self.outer_ymax) / 2.0

    # ── Cerchio circoscritto ───────────────────────────────────────────────
    # Centro = centro bbox esterno; raggio = distanza al punto più lontano
    circ_center: Tuple[float, float] = (0.0, 0.0)
    circ_radius: float = 0.0          # ← raggio da usare per collision circle

    @property
    def circ_diameter(self): return self.circ_radius * 2.0

    # ── Auto-orientamento (angolo di rotazione ottimale) ───────────────────
    # Angolo (°) che minimizza l'area del bounding box ← ruotare di questo
    best_angle: float = 0.0
    best_bbox_w: float = 0.0
    best_bbox_h: float = 0.0

    # ── Fori/cavità interne ────────────────────────────────────────────────
    holes: List[HoleInfo] = field(default_factory=list)

    @property
    def has_holes(self): return len(self.holes) > 0

    # ── Rotazioni consigliate ──────────────────────────────────────────────
    # Se la forma ha fill_ratio basso (concava/arco) il motore suggerisce
    # di aggiungere 45° e 135° al set di rotazioni standard [0,90,180,270].
    suggested_extra_angles: List[float] = field(default_factory=list)

    @property
    def fill_ratio(self):
        """Rapporto area-reale / area-bbox (0..1). Basso = forma concava."""
        bbox_area = self.bbox_width * self.bbox_height
        return 0.0 if bbox_area < 1e-6 else min(1.0, self.best_bbox_w * self.best_bbox_h / bbox_area)

    def summary(self) -> str:
        lines = [
            f"=== ShapeAnalysis: {self.part_name} ===",
            f"  BBox esterno : {self.bbox_width:.2f} × {self.bbox_height:.2f} mm",
            f"  BBox center  : ({self.bbox_cx:.2f}, {self.bbox_cy:.2f})",
            f"  Cerchio circosr: centro=({self.circ_center[0]:.2f},{self.circ_center[1]:.2f})"
            f"  r={self.circ_radius:.2f} mm  (ø={self.circ_diameter:.2f})",
            f"  Rotazione ottim: {self.best_angle:.1f}° → BBox {self.best_bbox_w:.2f}×{self.best_bbox_h:.2f}",
            f"  Fori interni : {len(self.holes)}",
        ]
        for h in self.holes:
            lines.append(f"    {h}")
        return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
#  Analyzer
# ─────────────────────────────────────────────────────────────────────────────

class DXFShapeAnalyzer:
    """
    Analizzatore geometrico per parti DXF importate come FreeCAD Part::Feature.

    Metodo principale:
        DXFShapeAnalyzer.analyze(part, rotation_step=5) -> ShapeAnalysis
    """

    # ── Chiusura automatica contorni aperti ───────────────────────────────

    @staticmethod
    def _close_open_wire(shape, gap_tolerance_mm: float = 2.0):
        """
        Tenta di chiudere un contorno DXF aperto aggiungendo i segmenti mancanti.

        Molti DXF esportati da CAM/laser mancano di uno o più segmenti di
        chiusura (es. la mezzaluna manca della linea orizzontale a y=0).
        Senza chiusura, Part.Wire non forma una Face e tutta l'analisi
        geometrica lavora su un compound di edge aperti.

        Strategia:
          1. Costruisce una lista ordinata di tutti gli edge della shape.
          2. Tenta Part.Wire(edges) → se il wire è già chiuso, restituisce shape.
          3. Se il gap tra fine-wire e inizio-wire è < gap_tolerance_mm,
             aggiunge una Part.LineSegment di chiusura e restituisce la shape
             con il wire chiuso.
          4. Se il gap è troppo grande o la chiusura fallisce, restituisce
             la shape originale senza modifiche (fail-safe).

        Restituisce la shape (modificata o originale).
        """
        try:
            import Part as _Part
            edges = list(shape.Edges)
            if not edges:
                return shape

            # Tenta di costruire il wire — se riesce e il wire è chiuso, fine
            try:
                wire = _Part.Wire(edges)
                if wire.isClosed():
                    return shape   # già chiuso, niente da fare
                # Wire aperto: calcola il gap
                verts = wire.OrderedVertexes
                if not verts or len(verts) < 2:
                    return shape
                start = verts[0].Point
                end   = verts[-1].Point
                gap   = start.distanceToPoint(end)
                if gap < gap_tolerance_mm:
                    # Gap piccolo: aggiungi linea di chiusura
                    closing = _Part.LineSegment(end, start).toShape()
                    closed_wire = _Part.Wire(edges + [closing])
                    if closed_wire.isClosed():
                        # Crea una nuova compound con il wire chiuso
                        import FreeCAD as _FC
                        new_shape = shape.copy()
                        try:
                            face = _Part.Face(closed_wire)
                            return face
                        except Exception:
                            return _Part.Compound([closed_wire])
                    return shape
                # Gap grande (es. mezzaluna con linea orizzontale mancante):
                # trova i vertici "liberi" (senza coppia) e connettili
                # raccogliendo tutti i vertici di fine/inizio edge
                endpoints = []
                for e in edges:
                    try:
                        endpoints.append(e.firstVertex().Point)
                        endpoints.append(e.lastVertex().Point)
                    except Exception:
                        pass
                # Raggruppa i vertici vicini (distanza < gap_tolerance)
                free_verts = []
                used = [False] * len(endpoints)
                for i, p in enumerate(endpoints):
                    if used[i]:
                        continue
                    paired = False
                    for j in range(i + 1, len(endpoints)):
                        if not used[j] and p.distanceToPoint(endpoints[j]) < gap_tolerance_mm:
                            used[i] = used[j] = True
                            paired = True
                            break
                    if not paired:
                        free_verts.append(p)
                # Se ci sono esattamente 2 vertici liberi → aggiungi la linea di chiusura
                if len(free_verts) == 2:
                    closing = _Part.LineSegment(free_verts[0], free_verts[1]).toShape()
                    try:
                        closed_wire = _Part.Wire(edges + [closing])
                        if closed_wire.isClosed():
                            try:
                                return _Part.Face(closed_wire)
                            except Exception:
                                return _Part.Compound([closed_wire])
                    except Exception:
                        pass
            except Exception:
                pass
            return shape
        except Exception:
            return shape

    # ── Punto-campionamento sul contorno ──────────────────────────────────

    @staticmethod
    def _sample_edge_points(edge, n: int = 8) -> List[Tuple[float, float]]:
        """
        Campiona punti uniformi lungo un edge.

        FIX FREEZE: default ridotto da 20 a 8. Le linee rette vengono
        gestite con un fast-path (solo i 2 estremi) evitando N chiamate
        a valueAt() nel thread UI.
        """
        pts = []
        try:
            length = edge.Length
            if length < 1e-9:
                return pts
            # Fast-path: linea retta → solo gli estremi
            curve = getattr(edge, 'Curve', None)
            if curve is not None and type(curve).__name__ in ('Line', 'LineSegment'):
                for v in edge.Vertexes:
                    pts.append((v.X, v.Y))
                return pts
            for i in range(n + 1):
                t = i / n
                p = edge.valueAt(edge.FirstParameter +
                                 t * (edge.LastParameter - edge.FirstParameter))
                pts.append((p.x, p.y))
        except Exception:
            try:
                for v in edge.Vertexes:
                    pts.append((v.X, v.Y))
            except Exception:
                pass
        return pts

    # ── Classificazione edge ──────────────────────────────────────────────

    @staticmethod
    def _is_full_circle_edge(edge) -> Optional[Tuple[float, float, float]]:
        """
        Ritorna (cx, cy, r) se l'edge è un cerchio chiuso completo, None altrimenti.
        """
        try:
            curve = getattr(edge, 'Curve', None)
            if curve is None:
                return None
            if not (hasattr(curve, 'Radius') and hasattr(curve, 'Center')):
                return None
            r = float(curve.Radius)
            expected = 2.0 * math.pi * r
            if abs(edge.Length - expected) / max(expected, 1e-9) > 0.001:
                return None  # arco parziale
            return float(curve.Center.x), float(curve.Center.y), r
        except Exception:
            return None

    # ── Contorno esterno ──────────────────────────────────────────────────

    @classmethod
    def _outer_bbox_and_points(cls, shape) \
            -> Tuple[Tuple[float, float, float, float], List[Tuple[float, float]]]:
        """
        Restituisce (xmin,ymin,xmax,ymax) del contorno esterno
        e la lista di punti campionati su di esso.
        """
        # ── Wire multipli (topologia boolean) ─────────────────────────────
        if hasattr(shape, 'Wires') and len(shape.Wires) > 1:
            best_area, best_wire = -1.0, None
            for w in shape.Wires:
                bb = w.BoundBox
                a = bb.XLength * bb.YLength
                if a > best_area:
                    best_area, best_wire = a, w
            if best_wire:
                pts = []
                for e in best_wire.Edges:
                    pts.extend(cls._sample_edge_points(e, 32))
                if pts:
                    xs = [p[0] for p in pts]
                    ys = [p[1] for p in pts]
                    return (min(xs), min(ys), max(xs), max(ys)), pts

        # ── Edge separati (DXF tipico) ────────────────────────────────────
        # FIX: i cerchi completi vengono campionati e inclusi in outer_pts
        # insieme a linee/archi. La distinzione foro/contorno è responsabilità
        # di _detect_holes (che usa la posizione relativa), non di questo
        # metodo che deve solo calcolare il bbox esterno corretto.
        outer_pts = []
        circle_pts = []   # conservato per il fallback "solo cerchi"

        for edge in shape.Edges:
            circ = cls._is_full_circle_edge(edge)
            if circ:
                ccx, ccy, cr = circ
                # Campiona punti sulla circonferenza → contribuiscono al bbox
                circ_sampled = [
                    (ccx + cr * math.cos(a * math.pi / 180),
                     ccy + cr * math.sin(a * math.pi / 180))
                    for a in range(0, 360, 15)   # 24 punti per cerchio
                ]
                outer_pts.extend(circ_sampled)
                circle_pts.append(circ)
                continue
            # Linea, arco, spline → contorno esterno
            outer_pts.extend(cls._sample_edge_points(edge, 32))

        if outer_pts:
            xs = [p[0] for p in outer_pts]
            ys = [p[1] for p in outer_pts]
            return (min(xs), min(ys), max(xs), max(ys)), outer_pts

        # Solo cerchi: il più grande è il contorno esterno
        if circle_pts:
            circle_pts.sort(key=lambda c: c[2], reverse=True)
            ccx, ccy, cr = circle_pts[0]
            pts = [(ccx + cr * math.cos(a * math.pi / 180),
                    ccy + cr * math.sin(a * math.pi / 180))
                   for a in range(0, 360, 5)]
            return (ccx - cr, ccy - cr, ccx + cr, ccy + cr), pts

        # Fallback globale
        bb = shape.BoundBox
        ccx = (bb.XMin + bb.XMax) / 2.0
        ccy = (bb.YMin + bb.YMax) / 2.0
        pts = [(bb.XMin, bb.YMin), (bb.XMax, bb.YMin), (bb.XMax, bb.YMax), (bb.XMin, bb.YMax)]
        return (bb.XMin, bb.YMin, bb.XMax, bb.YMax), pts

    # ── Cerchio circoscritto ──────────────────────────────────────────────


    @staticmethod
    def _ritter_mec(pts):
        """
        Algoritmo di Ritter: approssimazione del cerchio circoscritto minimo (MEC).
        Garantisce che TUTTI i punti siano contenuti nel cerchio restituito.
        """
        if not pts:
            return 0.0, 0.0, 0.0
        px, py = pts[0]
        max_d2, qx, qy = 0.0, px, py
        for x, y in pts:
            d2 = (x - px) ** 2 + (y - py) ** 2
            if d2 > max_d2:
                max_d2, qx, qy = d2, x, y
        max_d2, rx, ry = 0.0, qx, qy
        for x, y in pts:
            d2 = (x - qx) ** 2 + (y - qy) ** 2
            if d2 > max_d2:
                max_d2, rx, ry = d2, x, y
        cx = (qx + rx) / 2.0
        cy = (qy + ry) / 2.0
        cr = math.sqrt((rx - qx) ** 2 + (ry - qy) ** 2) / 2.0
        for x, y in pts:
            d = math.sqrt((x - cx) ** 2 + (y - cy) ** 2)
            if d > cr + 1e-9:
                cr_new = (cr + d) / 2.0
                ratio = (d - cr) / (2.0 * d)
                cx += (x - cx) * ratio
                cy += (y - cy) * ratio
                cr = cr_new
        return cx, cy, cr

    @classmethod
    def _circumscribed_circle(cls, shape) \
            -> Tuple[Tuple[float, float], float]:
        """
        Calcola il cerchio circoscritto minimo (MEC) garantendo zero collisioni.

        FIX v13.5: algoritmo Ritter MEC invece della media aritmetica dei punti
        campionati. La media produceva centroidi sbagliati per forme concave
        (mezzaluna: centro (545,804) invece di (675,675), raggio sotto-stimato
        del 28%) causando collisioni durante il nesting.
        """
        (xmin, ymin, xmax, ymax), pts = cls._outer_bbox_and_points(shape)

        if not pts:
            ccx = (xmin + xmax) / 2.0
            ccy = (ymin + ymax) / 2.0
            cr = math.sqrt((xmax - xmin) ** 2 + (ymax - ymin) ** 2) / 2.0
            return (ccx, ccy), cr

        ccx, ccy, cr = cls._ritter_mec(pts)

        # Sanity check: il raggio non deve superare la diagonale bbox / 2
        cr_bbox_max = math.sqrt((xmax - xmin) ** 2 + (ymax - ymin) ** 2) / 2.0
        if cr > cr_bbox_max * 1.1:
            ccx = (xmin + xmax) / 2.0
            ccy = (ymin + ymax) / 2.0
            cr = cr_bbox_max

        return (ccx, ccy), cr

    # ── Fori/cavità ──────────────────────────────────────────────────────

    @classmethod
    def _detect_holes(cls, shape, outer_bbox) -> List[HoleInfo]:
        """
        Rileva i fori interni: cerchi chiusi e wire rettangolari
        contenuti all'interno del contorno esterno.
        """
        holes: List[HoleInfo] = []
        xmin, ymin, xmax, ymax = outer_bbox
        margin = 1.0  # mm di tolleranza dal bordo

        # ── Cerchi chiusi (fori circolari) ────────────────────────────────
        for edge in shape.Edges:
            circ = cls._is_full_circle_edge(edge)
            if circ is None:
                continue
            ecx, ecy, er = circ
            # Deve essere interamente dentro il contorno esterno
            if (ecx - er >= xmin + margin and ecx + er <= xmax - margin and
                    ecy - er >= ymin + margin and ecy + er <= ymax - margin):
                holes.append(HoleInfo(
                    shape_type='circle',
                    center=(ecx, ecy),
                    radius=er,
                ))

        # ── Wire rettangolari (fori quadrati/rettangolari) ─────────────────
        if hasattr(shape, 'Wires') and len(shape.Wires) > 1:
            # Wire multipli → quelli con area minore del wire più grande sono fori
            wires_area = []
            for w in shape.Wires:
                bb = w.BoundBox
                wires_area.append((bb.XLength * bb.YLength, w))
            wires_area.sort(key=lambda x: x[0], reverse=True)
            # Il wire con area massima è il contorno esterno
            for _, w in wires_area[1:]:
                bb = w.BoundBox
                wb = bb.XLength
                hb = bb.YLength
                if wb < 3 or hb < 3:
                    continue
                wcx = (bb.XMin + bb.XMax) / 2.0
                wcy = (bb.YMin + bb.YMax) / 2.0
                # Controlla interno
                if not (bb.XMin >= xmin + margin and bb.XMax <= xmax - margin and
                        bb.YMin >= ymin + margin and bb.YMax <= ymax - margin):
                    continue
                ratio = min(wb, hb) / max(wb, hb)
                stype = 'square' if ratio > 0.85 else 'rect'
                holes.append(HoleInfo(
                    shape_type=stype,
                    center=(wcx, wcy),
                    width=wb,
                    height=hb,
                ))

        return holes

    # ── Auto-orientamento ────────────────────────────────────────────────

    @classmethod
    def _best_orientation(cls, shape, step_deg: int = 5) \
            -> Tuple[float, float, float]:
        """
        Cerca l'angolo di rotazione (0 … 180°, step_deg) che minimizza
        l'area del bounding box del contorno esterno.

        Restituisce (angolo_ottimale, w_min, h_min).
        """
        (xmin, ymin, xmax, ymax), pts = cls._outer_bbox_and_points(shape)
        if not pts or len(pts) < 3:
            return 0.0, xmax - xmin, ymax - ymin

        best_angle = 0.0
        best_area = float('inf')
        best_w = xmax - xmin
        best_h = ymax - ymin

        # Carica QApplication una sola volta per processEvents
        _QApp = None
        import sys as _sys2
        for _m in ("PySide2.QtWidgets", "PySide6.QtWidgets"):
            if _m in _sys2.modules:
                _QApp = getattr(_sys2.modules[_m], "QApplication", None)
                if _QApp:
                    break

        # Limita i punti campionati per evitare slowdown su forme grandi:
        # oltre 600 punti il guadagno di precisione è trascurabile.
        MAX_PTS = 600
        if len(pts) > MAX_PTS:
            step = len(pts) // MAX_PTS
            pts = pts[::step]

        # Esamina angoli da 0 a 179°.
        # Include sempre 45° e 135° che sono ottimali per forme diagonali
        # come mezzalune, archi, parallelogrammi — indipendentemente dallo step.
        mandatory_angles = {45, 135}
        angles_to_test = sorted(
            set(range(0, 180, step_deg)) | mandatory_angles
        )

        for deg in angles_to_test:
            # Ogni 15° rilascia l'UI per evitare il freeze
            if _QApp and deg % 15 == 0 and deg > 0:
                _QApp.processEvents()
            rad = math.radians(deg)
            cos_a, sin_a = math.cos(rad), math.sin(rad)
            rx = [p[0] * cos_a - p[1] * sin_a for p in pts]
            ry = [p[0] * sin_a + p[1] * cos_a for p in pts]
            w = max(rx) - min(rx)
            h = max(ry) - min(ry)
            area = w * h
            if area < best_area:
                best_area = area
                best_angle = float(deg)
                best_w = w
                best_h = h

        return best_angle, best_w, best_h

    # ── Entry point pubblico ──────────────────────────────────────────────

    @classmethod
    def analyze(cls, part, rotation_step: int = 10) -> ShapeAnalysis:
        """
        Analizza una Part::Feature FreeCAD e restituisce un oggetto ShapeAnalysis.

        Parametri:
            part           : oggetto FreeCAD con attributo .Shape
            rotation_step  : passo in gradi per la ricerca dell'orientamento ottimale

        Ritorna:
            ShapeAnalysis con:
              - circ_center, circ_radius  → cerchio circoscritto (collision safe)
              - best_angle                → rotazione ottimale (min bbox)
              - holes                     → lista fori classificati
        """
        result = ShapeAnalysis(part_name=getattr(part, 'Label', '???'))

        try:
            shape = part.Shape.copy()
            shape.Placement = Placement()   # reset al sistema locale

            # 0. Chiudi automaticamente il contorno se aperto (es. mezzaluna DXF
            #    con linea di chiusura mancante). Fail-safe: se fallisce usa shape originale.
            shape = cls._close_open_wire(shape)

            # 1. Contorno esterno + bbox
            (xmin, ymin, xmax, ymax), _ = cls._outer_bbox_and_points(shape)
            result.outer_xmin = xmin
            result.outer_ymin = ymin
            result.outer_xmax = xmax
            result.outer_ymax = ymax

            # 2. Cerchio circoscritto
            (ccx, ccy), cr = cls._circumscribed_circle(shape)
            result.circ_center = (ccx, ccy)
            result.circ_radius = cr

            # 3. Auto-orientamento
            best_a, best_w, best_h = cls._best_orientation(shape, rotation_step)
            result.best_angle = best_a
            result.best_bbox_w = best_w
            result.best_bbox_h = best_h

            # 4. Fori/cavità
            result.holes = cls._detect_holes(shape, (xmin, ymin, xmax, ymax))

            # 5. Rotazioni extra consigliate per forme concave/arco
            # FIX v14.4: soglia alzata da 0.55 a 0.85 per includere i quarti di cerchio.
            # Un quarto di cerchio ha un fill ratio di circa 78.5% (pi/4).
            # La soglia 0.75 era ancora troppo bassa per alcuni quarti di cerchio
            # con piccoli margini o tolleranze. Alzandola a 0.85 garantiamo che
            # queste forme ricevano i SuggestedAngles e vengano trattate come
            # concave, attivando la collision detection circolare.
            bbox_0_area = result.bbox_width * result.bbox_height
            best_area   = result.best_bbox_w * result.best_bbox_h
            if bbox_0_area > 1e-6 and best_area / bbox_0_area < 0.85:
                result.suggested_extra_angles = [45.0, 135.0]
                FreeCAD.Console.PrintMessage(
                    f"  [DXFAnalyzer] {result.part_name}: forma concava "
                    f"(fill {best_area/bbox_0_area*100:.0f}%) — consigliato "
                    f"aggiungere rotazioni 45° e 135° per migliorare il nesting.\n"
                )

        except Exception as e:
            FreeCAD.Console.PrintWarning(
                f"  ⚠ DXFShapeAnalyzer.analyze({result.part_name}): {e}\n"
            )
            import traceback
            FreeCAD.Console.PrintWarning(traceback.format_exc())

        return result

    # ── Aggiunta proprietà alla parte FreeCAD ────────────────────────────

    @classmethod
    def tag_part_with_analysis(cls, part, analysis: ShapeAnalysis):
        """
        Scrive i risultati dell'analisi come proprietà custom della parte FreeCAD.
        Visibili nel pannello Proprietà.
        """
        props = {
            "FillRatio":    ("App::PropertyFloat",  "Fill ratio sagoma (1=convessa, <0.75=concava)",
                             analysis.fill_ratio),
            "CircRadius":   ("App::PropertyFloat",  "Raggio cerchio circoscritto (mm)",
                             analysis.circ_radius),
            "CircDiameter": ("App::PropertyFloat",  "Diametro cerchio circoscritto (mm)",
                             analysis.circ_diameter),
            "CircCenterX":  ("App::PropertyFloat",  "Centro circoscritto X",
                             analysis.circ_center[0]),
            "CircCenterY":  ("App::PropertyFloat",  "Centro circoscritto Y",
                             analysis.circ_center[1]),
            "BestAngle":    ("App::PropertyFloat",  "Angolo ottimale nesting (°)",
                             analysis.best_angle),
            "HoleCount":    ("App::PropertyInteger", "Numero fori interni",
                             len(analysis.holes)),
            "HoleSummary":  ("App::PropertyString", "Riepilogo fori",
                             "; ".join(
                                 f"{h.shape_type} r={h.radius:.1f}" if h.shape_type == 'circle'
                                 else f"{h.shape_type} {h.width:.1f}x{h.height:.1f}"
                                 for h in analysis.holes
                             )),
        }
        for prop, (ptype, pdesc, pval) in props.items():
            if not hasattr(part, prop):
                part.addProperty(ptype, prop, "DXFAnalysis", pdesc)
            setattr(part, prop, pval)

    # ── Aggiunta cerchio visibile (helper) ───────────────────────────────

    @classmethod
    def add_circumscribed_circle_visual(cls, doc, part, analysis: ShapeAnalysis,
                                        color=(1.0, 0.3, 0.0)):
        """
        Aggiunge un oggetto cerchio circoscritto visibile nel documento FreeCAD,
        utile per ispezione visuale prima del nesting.
        """
        try:
            cx, cy = analysis.circ_center
            r = analysis.circ_radius

            # Offset della parte nel documento
            pl = part.Placement
            world_cx = cx + pl.Base.x
            world_cy = cy + pl.Base.y

            circle_shape = Part.makeCircle(r, Vector(world_cx, world_cy, 0),
                                           Vector(0, 0, 1))
            circ_name = f"CircumCircle_{part.Name}"
            old = doc.getObject(circ_name)
            if old:
                try: doc.removeObject(circ_name)
                except: pass

            obj = doc.addObject("Part::Feature", circ_name)
            obj.Shape = Part.Wire([circle_shape])
            obj.ViewObject.LineColor = color
            obj.ViewObject.LineWidth = 1.5
            obj.ViewObject.Selectable = False
            return obj
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"  ⚠ add_circumscribed_circle_visual: {e}\n")
            return None
