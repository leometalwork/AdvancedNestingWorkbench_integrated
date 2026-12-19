# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
import FreeCAD
import FreeCADGui as Gui
import json
from FreeCAD import Vector, Placement, Rotation
import Part
import math
import os
import sys

# ── Qt (snap-safe: legge da sys.modules, poi fallback diretto) ────────────
import sys as _sys
_wb_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if '__file__' in dir() else None
if _wb_root and _wb_root not in _sys.path:
    _sys.path.insert(0, _wb_root)
from qt_compat import QFileDialog, QApplication


# ── DXFAnalyzer (analisi geometrica avanzata) ─────────────────────────────
def _load_dxf_analyzer():
    try:
        from Commands.DXFAnalyzer import DXFShapeAnalyzer
        return DXFShapeAnalyzer
    except ImportError:
        try:
            from DXFAnalyzer import DXFShapeAnalyzer
            return DXFShapeAnalyzer
        except ImportError:
            return None

DXFShapeAnalyzer = _load_dxf_analyzer()


def _processEvents():
    """Rilascia il thread UI — evita freeze durante operazioni lunghe."""
    try:
        QApplication.processEvents()
    except Exception:
        pass


# ─────────────────────────────────────────────────────────────────────────────
#  IMPORT DXF DIRETTO via ezdxf → shape OCC
#  Bypassa completamente importDXF di FreeCAD (comportamento instabile tra
#  versioni) e costruisce le shape Part direttamente dalle entità ezdxf.
#  Vantaggi:
#   - Nessun filtro layer che scarta LINE con h=0 o CIRCLE piccoli
#   - Funziona uguale su FreeCAD 0.21, 1.0, 1.1 snap
#   - Nessun oggetto temporaneo nel documento da rimuovere dopo
# ─────────────────────────────────────────────────────────────────────────────

# Layer da ignorare SEMPRE (solo annotazioni pure, mai geometria di taglio)
_ANNOTATION_LAYERS = {
    'defpoints', 'dimension', 'dim', 'hatch', 'text', 'mtext',
    'annotation', 'note', 'info', 'construction', 'costruzione',
}

# Tolleranza di saldatura vertici (mm) — vedi _weld_edge_endpoints().
# Sotto la tolleranza tipica di taglio laser/plasma, quindi non altera
# la geometria in modo percepibile o rilevante per il nesting.
_DXF_WELD_TOL = 0.1
_PREF = "User parameter:BaseApp/Preferences/Mod/AdvancedNesting"


def tolleranza_dxf():
    return FreeCAD.ParamGet(_PREF).GetFloat("DXFTol", _DXF_WELD_TOL)


def imposta_tolleranza_dxf(valore):
    FreeCAD.ParamGet(_PREF).SetFloat("DXFTol", float(valore))


def _weld_edge_endpoints(edges, tol=None):
    """
    PERF FIX (profili "quasi chiusi" da export unfold/piega):
    molti DXF descrivono un contorno che dovrebbe essere chiuso con micro-
    discontinuità di pochi millesimi/centesimi di mm tra la fine di un
    segmento e l'inizio del successivo (rumore numerico dell'esportatore).
    Part.sortEdges usa una tolleranza di chiusura molto stretta: non
    incatena questi segmenti in un wire chiuso, quindi più avanti non si
    costruisce nessuna Face, non scatta removeSplitter(), e il pezzo resta
    con TUTTI i micro-segmenti originali (es. 540 archi/1392 entità) invece
    di pochi edge puliti. Questo rende molto più lenta ogni operazione
    successiva (copy, BoundBox, e soprattutto la rasterizzazione usata da
    cavità/head-to-tail/gap-fill nel motore di nesting, che itera edge per
    edge e chiama discretize() su ciascuno).

    Qui saldiamo i vertici degli edge LINEARI che cadono entro `tol` mm
    l'uno dall'altro in un unico punto condiviso, usando un indice a
    griglia spaziale (non un confronto O(n²)). Gli edge circolari/archi
    (ARC, CIRCLE) NON vengono toccati: la loro geometria è già esatta
    (definita da centro+raggio+angoli, non da punti letti dal file) e
    spostarne un estremo ne altererebbe la forma — qui non serve perché il
    problema descritto in changelog riguarda catene di segmenti rettilinei.

    Ritorna una nuova lista di edge (stessa lunghezza logica; gli edge non
    lineari sono passati invariati, gli edge lineari degenerati dopo la
    saldatura vengono scartati).
    """
    if tol is None:
        tol = tolleranza_dxf()
    if tol <= 0:
        return list(edges)
    import math

    grid = {}          # (ix, iy) -> [(Vector, cluster_id), ...]
    welded_point = {}  # cluster_id -> Vector rappresentativo del cluster
    next_id = [0]

    def _cell(pt):
        return (math.floor(pt.x / tol), math.floor(pt.y / tol))

    def _weld(pt):
        cx, cy = _cell(pt)
        for ix in (cx - 1, cx, cx + 1):
            for iy in (cy - 1, cy, cy + 1):
                for other_pt, kid in grid.get((ix, iy), []):
                    if pt.distanceToPoint(other_pt) <= tol:
                        return welded_point[kid]
        kid = next_id[0]
        next_id[0] += 1
        welded_point[kid] = pt
        grid.setdefault((cx, cy), []).append((pt, kid))
        return pt

    # Gli estremi di archi e curve restano fermi: registrati per primi,
    # sono le linee ad agganciarsi a loro.
    for edge in edges:
        try:
            if edge.Curve.__class__.__name__ != 'Line':
                for v in edge.Vertexes:
                    _weld(v.Point)
        except Exception:
            pass

    new_edges = []
    n_moved = 0
    for edge in edges:
        try:
            is_line = (len(edge.Vertexes) == 2 and
                       edge.Curve.__class__.__name__ == 'Line')
        except Exception:
            is_line = False

        if not is_line:
            new_edges.append(edge)
            continue

        try:
            p1 = edge.Vertexes[0].Point
            p2 = edge.Vertexes[1].Point
            wp1 = _weld(p1)
            wp2 = _weld(p2)
            if wp1.distanceToPoint(wp2) <= 1e-6:
                # Saldatura ha collassato l'edge a lunghezza ~0: scartalo
                continue
            if wp1.distanceToPoint(p1) > 1e-9 or wp2.distanceToPoint(p2) > 1e-9:
                n_moved += 1
            new_edges.append(Part.makeLine(wp1, wp2))
        except Exception:
            new_edges.append(edge)

    if n_moved:
        FreeCAD.Console.PrintMessage(
            f"  [dxf-direct] Saldati {n_moved} vertici quasi-coincidenti "
            f"(tolleranza {tol} mm) per favorire la chiusura del contorno\n"
        )
    return new_edges


def _import_dxf_direct(dxf_path):
    """
    Legge un file DXF con ezdxf e costruisce un Part.Compound con TUTTE
    le entità geometriche (LINE, CIRCLE, ARC, LWPOLYLINE, POLYLINE, SPLINE, ELLIPSE).
    Scarta solo i layer di annotazione pura (defpoints, dimension, text…).

    Ritorna (compound, n_edges) oppure (None, messaggio_errore).
    """
    try:
        import sys as _s
        _wb = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) \
              if '__file__' in dir() else None
        if _wb:
            for _p in [_wb + '/libs', _wb]:
                if _p not in _s.path:
                    _s.path.insert(0, _p)
        import ezdxf
    except ImportError:
        return None, "ezdxf non disponibile"

    try:
        dxf_doc = ezdxf.readfile(dxf_path)
    except Exception as e:
        return None, f"Errore lettura DXF: {e}"

    msp = dxf_doc.modelspace()
    edges = []
    skipped = []

    for ent in msp:
        layer_lo = ent.dxf.layer.lower()

        # Salta layer di annotazione
        if any(pat in layer_lo for pat in _ANNOTATION_LAYERS):
            skipped.append(ent.dxftype())
            continue

        etype = ent.dxftype()
        try:
            if etype == 'LINE':
                s = ent.dxf.start
                e = ent.dxf.end
                p1 = Vector(s.x, s.y, 0)
                p2 = Vector(e.x, e.y, 0)
                if p1.distanceToPoint(p2) > 1e-6:
                    edges.append(Part.makeLine(p1, p2))

            elif etype == 'CIRCLE':
                c  = ent.dxf.center
                r  = float(ent.dxf.radius)
                if r > 1e-6:
                    edges.append(Part.makeCircle(r, Vector(c.x, c.y, 0)))

            elif etype == 'ARC':
                c   = ent.dxf.center
                r   = float(ent.dxf.radius)
                a1  = float(ent.dxf.start_angle)
                a2  = float(ent.dxf.end_angle)
                if r > 1e-6:
                    # FIX: normalizza angoli DXF → FreeCAD Part.makeCircle
                    # In DXF, un ARC con start==end è un cerchio completo (360°).
                    # Se a2 <= a1 l'arco attraversa lo 0° (es. 270°→90°):
                    # Part.makeCircle richiede a2 > a1, quindi si aggiunge 360°.
                    # Senza questa correzione, un quarto di cerchio come 270°→0°
                    # veniva passato con a1=270, a2=0 e Part.makeCircle lo
                    # interpretava come cerchio intero (0==0 → 360°).
                    a1_norm = a1 % 360.0
                    a2_norm = a2 % 360.0
                    if abs(a1_norm - a2_norm) < 1e-6:
                        # start_angle == end_angle: cerchio completo in DXF
                        edges.append(Part.makeCircle(
                            r, Vector(c.x, c.y, 0),
                            Vector(0, 0, 1)
                        ))
                    else:
                        if a2_norm <= a1_norm:
                            a2_norm += 360.0
                        edges.append(Part.makeCircle(
                            r, Vector(c.x, c.y, 0),
                            Vector(0, 0, 1), a1_norm, a2_norm
                        ))

            elif etype in ('LWPOLYLINE', 'POLYLINE'):
                pts = list(ent.get_points('xy'))
                is_closed = ent.is_closed if hasattr(ent, 'is_closed') else False
                for k in range(len(pts) - 1):
                    p1 = Vector(pts[k][0],   pts[k][1],   0)
                    p2 = Vector(pts[k+1][0], pts[k+1][1], 0)
                    if p1.distanceToPoint(p2) > 1e-6:
                        edges.append(Part.makeLine(p1, p2))
                if is_closed and len(pts) >= 2:
                    p1 = Vector(pts[-1][0], pts[-1][1], 0)
                    p2 = Vector(pts[0][0],  pts[0][1],  0)
                    if p1.distanceToPoint(p2) > 1e-6:
                        edges.append(Part.makeLine(p1, p2))

            elif etype == 'SPLINE':
                # Approssima la spline con segmenti
                try:
                    pts = list(ent.flattening(0.1))
                    for k in range(len(pts) - 1):
                        p1 = Vector(pts[k][0],   pts[k][1],   0)
                        p2 = Vector(pts[k+1][0], pts[k+1][1], 0)
                        if p1.distanceToPoint(p2) > 1e-6:
                            edges.append(Part.makeLine(p1, p2))
                except Exception:
                    pass

            elif etype == 'ELLIPSE':
                # FIX: l'ELLIPSE non era gestita. Un DXF con la sola ellisse
                # (es. "ovale.dxf") risultava vuoto per il parser diretto e
                # ricadeva su importDXF di FreeCAD (percorso piu' lento, senza
                # la costruzione della Face, e causa di blocchi segnalati).
                # Si approssima con segmenti (come la SPLINE): flattening()
                # rispetta anche le ellissi parziali (start/end param).
                # NB: in ezdxf 0.15 Vec3 non supporta lo slicing: si usano .x/.y.
                try:
                    pts = list(ent.flattening(0.1))
                    for k in range(len(pts) - 1):
                        p1 = Vector(pts[k].x,   pts[k].y,   0)
                        p2 = Vector(pts[k+1].x, pts[k+1].y, 0)
                        if p1.distanceToPoint(p2) > 1e-6:
                            edges.append(Part.makeLine(p1, p2))
                except Exception as _el:
                    FreeCAD.Console.PrintWarning(
                        f"  [dxf-direct] ELLIPSE non importata: {_el}\n")

            # Ignora DIMENSION, TEXT, MTEXT, HATCH, INSERT (blocchi) ecc.

        except Exception as _ee:
            FreeCAD.Console.PrintWarning(
                f"  [dxf-direct] Entità {etype} non importata: {_ee}\n"
            )

    if skipped:
        FreeCAD.Console.PrintMessage(
            f"  [dxf-direct] Saltati {len(skipped)} enti annotazione "
            f"({', '.join(set(skipped))})\n"
        )

    if not edges:
        return None, "Nessuna entità geometrica trovata nel DXF"

    # ── COSTRUZIONE FACE REALE (FIX pair/chain-interlock) ──────────────────
    # PairInterlock._outer_face() legge part.Shape.Faces: un Compound di soli
    # Edge (come sotto) ha SEMPRE Faces=[] anche se il contorno è chiuso.
    # Risultato: detect_pair_candidate() ritorna is_pair_ok=False per ogni
    # pezzo e il ramo pair/chain-interlock non parte mai (0 candidati, senza
    # nessun errore visibile) -> tutti i pezzi finiscono nel BLF a bounding
    # box, cioè il piazzamento "a mattoncino" senza rotazioni/incastro.
    # Qui raggruppiamo gli edge in wire chiusi e ne facciamo delle Face vere:
    # la più grande è il contorno esterno, le altre (es. i due fori Ø14 del
    # tuo pezzo a T) diventano tagli sulla Face esterna.
    # Salda i micro-scarti tra segmenti prima di cercare le catene chiuse
    # (vedi docstring di _weld_edge_endpoints). Se qualcosa va storto,
    # si prosegue con gli edge originali (nessuna regressione).
    try:
        edges_for_chains = _weld_edge_endpoints(edges)
        if not edges_for_chains:
            edges_for_chains = edges
    except Exception:
        edges_for_chains = edges

    try:
        chains = Part.sortEdges(edges_for_chains)
    except Exception:
        try:
            chains = Part.__sortEdges__(edges_for_chains)
        except Exception:
            chains = []

    built_faces = []
    for chain in chains:
        try:
            w = Part.Wire(chain)
            if not w.isClosed():
                continue
            built_faces.append(Part.Face(w))
        except Exception:
            continue

    if built_faces:
        built_faces.sort(key=lambda f: f.Area, reverse=True)
        outer = built_faces[0]
        for hole in built_faces[1:]:
            try:
                outer = outer.cut(hole)
            except Exception:
                pass
        # PERF FIX (diagnosi v15.8): alcuni DXF (tipicamente esportati da
        # simulazioni di piega/unfold) descrivono un contorno con centinaia
        # di segmenti minuscoli collineari invece di poche linee/archi puliti
        # (osservato: un pezzo "Unfold" con 1392 entità/540 archi contro le
        # 1-30 entità della stragrande maggioranza degli altri pezzi dello
        # stesso lavoro). Ogni operazione successiva su quel pezzo — copy(),
        # BoundBox, e soprattutto la rasterizzazione usata da cavità/head-to-
        # tail/gap-fill nel motore di nesting — scala con il numero di edge,
        # quindi UN pezzo così fatto può da solo spiegare una parte
        # sproporzionata del tempo totale di un nesting altrimenti piccolo.
        # removeSplitter() fonde gli edge adiacenti che giacciono sulla
        # stessa curva/retta sottostante: stessa geometria e stessa area,
        # molti meno edge. Operazione sicura (nessuna modifica di forma).
        try:
            _n_edges_before = len(outer.Edges)
            outer = outer.removeSplitter()
            _n_edges_after = len(outer.Edges)
            if _n_edges_before - _n_edges_after > 20:
                FreeCAD.Console.PrintMessage(
                    f"  [dxf-direct] Semplificazione contorno: {_n_edges_before} → "
                    f"{_n_edges_after} edge (removeSplitter, stessa geometria)\n"
                )
        except Exception:
            pass
        # Compound di Face (invece che di soli Edge): mantiene tutti gli
        # edge originali disponibili (outer.Edges) MA ora .Faces non è vuoto,
        # quindi detect_pair_candidate/_outer_face funzionano.
        if outer.Faces:
            compound = Part.makeCompound([outer])
        else:
            compound = Part.makeCompound(edges)
        FreeCAD.Console.PrintMessage(
            f"  [dxf-direct] Face ricostruita: {len(built_faces)} contorno/i "
            f"chiuso/i trovati, area netta={outer.Area if outer.Faces else 0:.1f} mm²\n"
        )
    else:
        # Nessun contorno chiuso rilevabile (es. profilo aperto/DXF rovinato):
        # niente pair-interlock, il pezzo verrà comunque piazzato dal BLF.
        # Anche qui, però, proviamo a fondere gli edge collineari/coassiali
        # DENTRO ogni catena trovata da sortEdges (aperta o meno): non serve
        # una Face per usare removeSplitter su un Wire, quindi anche questi
        # pezzi "peggiori" (quelli col problema descritto sopra ma che non
        # arrivano comunque a chiudersi) perdono edge inutili invece di
        # restare con centinaia di micro-segmenti fino alla rasterizzazione.
        simplified_edges = []
        for chain in chains:
            try:
                w = Part.Wire(chain)
                w = w.removeSplitter()
                simplified_edges.extend(w.Edges)
            except Exception:
                simplified_edges.extend(chain)
        if not simplified_edges:
            simplified_edges = edges

        _n_before = len(edges)
        _n_after = len(simplified_edges)
        if _n_before - _n_after > 20:
            FreeCAD.Console.PrintMessage(
                f"  [dxf-direct] Semplificazione profilo aperto: {_n_before} → "
                f"{_n_after} edge (removeSplitter su catene, stessa geometria)\n"
            )

        compound = Part.makeCompound(simplified_edges)
        FreeCAD.Console.PrintWarning(
            "  [dxf-direct] Nessun contorno chiuso trovato: Face non "
            "costruita, il pair-interlock non sarà disponibile per questo "
            "pezzo (resta il piazzamento a bounding-box)\n"
        )

    # ── NORMALIZZAZIONE AUTOMATICA ALL'ORIGINE ────────────────────────────────
    # I file DXF esportati da FreeCAD/LibreCAD/SolidWorks spesso hanno coordinate
    # assolute molto lontane dall'origine (es. X:500..1200, Y:300..900).
    # Questo NON crea problemi visivi ma causa:
    #  1. Il cerchio circoscritto viene calcolato rispetto al centro della bbox,
    #     che può essere molto lontano dal centroide dei vertici → raggio gonfiato.
    #  2. Alcuni software di nesting usano le coordinate assolute per il piazzamento
    #     iniziale → il pezzo "salta" fuori dal foglio.
    # Soluzione: trasla la geometria in modo che il corner basso-sinistra = (0,0).
    # Le dimensioni e le proporzioni rimangono identiche.
    try:
        bb = compound.BoundBox
        dx = -bb.XMin
        dy = -bb.YMin
        if abs(dx) > 1e-3 or abs(dy) > 1e-3:
            compound = compound.copy()
            compound.translate(Vector(dx, dy, 0))
            FreeCAD.Console.PrintMessage(
                f"  [dxf-direct] Normalizzato: spostato di ({dx:.3f}, {dy:.3f}) mm"
                f" → corner basso-sinistra = (0,0)\n"
            )
    except Exception as _ne:
        FreeCAD.Console.PrintWarning(f"  [dxf-direct] Normalizzazione fallita: {_ne}\n")

    FreeCAD.Console.PrintMessage(
        f"  [dxf-direct] Importate {len(edges)} entità geometriche\n"
    )
    return compound, len(edges)


# ─────────────────────────────────────────────────────────────────────────────
#  FILTRO LAYER DXF — scarta layer di annotazione, tieni solo geometria utile
# ─────────────────────────────────────────────────────────────────────────────
# Pattern di layer da IGNORARE sempre (case-insensitive, match parziale)
_LAYER_IGNORE_PATTERNS = [
    'bend_label', 'bendlabel', 'label', 'dimension', 'dim',
    'hatch', 'text', 'mtext', 'annotation', 'note', 'info',
    'centerline', 'center_line', 'asse', 'quotatura', 'quota',
    'construction', 'costruzione', 'defpoints',
]

def _classify_dxf_objects(doc, new_names):
    """
    Classifica gli oggetti importati da un DXF in:
      - shapes_to_keep : Shape da includere nel compound (geometria utile)
      - to_remove      : nomi da rimuovere dal documento

    Logica:
      1. Raccoglie tutte le shape con la loro BBox
      2. Calcola la BBox più grande (= contorno reale del pezzo)
      3. Scarta layer con nome di annotazione
      4. Scarta layer la cui BBox è < 10% di quella del layer più grande
         su ENTRAMBI gli assi (striscia sottile = etichetta)
    """
    import math

    # Raccogli info per ogni oggetto
    obj_info = []  # (nome, obj, shape, bbox, layer_label)
    for nome in new_names:
        obj = doc.getObject(nome)
        if obj is None:
            continue
        if not hasattr(obj, 'Shape') or not obj.Shape:
            continue
        s = obj.Shape
        if not (s.Edges or s.Faces or s.Wires):
            continue
        bb = s.BoundBox
        w = bb.XLength; h = bb.YLength
        if w < 0.1 and h < 0.1:
            continue
        # Il layer è spesso nel Label dell'oggetto (FreeCAD importa DXF con Label=LayerName)
        layer = getattr(obj, 'Label', nome)
        obj_info.append({'nome': nome, 'obj': obj, 'shape': s,
                         'w': w, 'h': h, 'layer': layer})

    if not obj_info:
        return [], list(new_names)

    # BBox massima (area) tra tutti gli oggetti
    max_area = max(o['w'] * o['h'] for o in obj_info)
    max_w    = max(o['w'] for o in obj_info)
    max_h    = max(o['h'] for o in obj_info)

    shapes_to_keep = []
    to_remove = []

    for o in obj_info:
        layer_lo = o['layer'].lower()
        nome     = o['nome']

        # Regola 1: nome layer contiene pattern di annotazione
        layer_name = o["layer"]
        if any(pat in layer_lo for pat in _LAYER_IGNORE_PATTERNS):
            FreeCAD.Console.PrintMessage(
                f"  [layer-filter] scartato {layer_name!r} (nome annotazione)\n"
            )
            to_remove.append(nome)
            continue

        # Regola 2: striscia sottile su ENTRAMBI gli assi = annotazione lineare.
        # FIX: era (w < soglia OR h < soglia) — sbagliato perché una LINE diritta
        # ha legittimamente una dimensione ≈ 0 (es. linea orizzontale: h≈0).
        # La condizione corretta è AND: solo se è sottile su ENTRAMBE le dimensioni
        # (rispetto al massimo globale) l'oggetto è un'annotazione da scartare.
        # Esenzione aggiuntiva: oggetti con un solo edge non vengono mai scartati
        # da questa regola (sono sicuramente geometria, non etichette composte).
        thin_threshold = 0.05  # 5% della dimensione massima sull'asse
        n_edges = len(o["shape"].Edges)
        is_single_edge = (n_edges == 1)
        if (not is_single_edge and
                o["w"] < max_w * thin_threshold and
                o["h"] < max_h * thin_threshold):
            FreeCAD.Console.PrintMessage(
                f"  [layer-filter] scartato {layer_name!r} "
                f"(striscia {o['w']:.1f}\u00d7{o['h']:.1f} mm)\n"
            )
            to_remove.append(nome)
            continue

        # Regola 3: frammento trascurabile per area.
        # FIX: la soglia 2% era troppo alta e scartava fori/cerchi legittimi.
        # Es: foro r=5mm → bbox 10×10=100mm², contorno 160×160=25600mm² → 0.4% < 2% → SCARTATO.
        # Soluzione: soglia abbassata a 0.1% E protezione con dimensione minima assoluta:
        # qualunque oggetto con w≥3mm E h≥3mm viene sempre conservato come geometria.
        area = o["w"] * o["h"]
        MIN_DIM_ABS = 3.0   # mm: se entrambe le dim ≥ 3mm non è mai un frammento
        is_real_geom = (o["w"] >= MIN_DIM_ABS and o["h"] >= MIN_DIM_ABS)
        if not is_real_geom and max_area > 0 and area < max_area * 0.001:
            FreeCAD.Console.PrintMessage(
                f"  [layer-filter] scartato {layer_name!r} "
                f"(area {area:.0f} mm\u00b2 < 0.1% del max)\n"
            )
            to_remove.append(nome)
            continue

        # OK: geometria utile
        shapes_to_keep.append(o["shape"])
        to_remove.append(nome)  # rimosso dal doc comunque (verra' ricreato come compound)
        FreeCAD.Console.PrintMessage(
            f"  [layer-filter] tenuto  {layer_name!r} "
            f"({o['w']:.1f}\u00d7{o['h']:.1f} mm, {len(o['shape'].Edges)} edges)\n"
        )

    return shapes_to_keep, to_remove


# ─────────────────────────────────────────────────────────────────────────────
#  HELPER: unisce tutte le shape in un unico Part::Feature
# ─────────────────────────────────────────────────────────────────────────────
def _merge_shapes_into_part(doc, shapes, part_name):
    """
    Unisce una lista di Shape in un compound e crea un Part::Feature
    con nome part_name. Ritorna l'oggetto creato.
    """
    compound = Part.makeCompound(shapes)
    obj = doc.addObject("Part::Feature", part_name)
    obj.Shape = compound
    return obj


def _tag_as_part(obj, part_type, source_file=""):
    """Aggiunge le proprietà di nesting a un oggetto FreeCAD."""
    props = {
        "PartType":         ("App::PropertyString",  "Tipo parte",                 part_type),
        "Quantity":         ("App::PropertyInteger", "Quantità richiesta",         1),
        "OriginalQuantity": ("App::PropertyInteger", "Quantità originale (totale)",1),
        "Rotatable":        ("App::PropertyBool",    "Può ruotare",                True),
        "CostPerUnit":      ("App::PropertyFloat",   "Costo unitario",             0.0),
        "SourceFile":       ("App::PropertyString",  "File sorgente",              source_file),
        "SuggestedAngles":  ("App::PropertyString",  "Angoli extra suggeriti (es. 45,135)", ""),
    }
    for prop, (ptype, pdesc, pval) in props.items():
        if not hasattr(obj, prop):
            obj.addProperty(ptype, prop, "Part", pdesc)
        setattr(obj, prop, pval)


# ─────────────────────────────────────────────────────────────────────────────
#  IMPORTA DXF  →  una sola parte per file
# ─────────────────────────────────────────────────────────────────────────────
# Se True, il popup "Scelta fogli dal Magazzino" compare dopo l'import anche
# quando nel documento esiste gia' un foglio di taglio.
STOCK_POPUP_EVEN_IF_SHEET_EXISTS = False


def _show_stock_sheet_popup(doc, imported_parts=None):
    """Popup post-import: propone i fogli del Magazzino in base alla necessita'.
    Priorita' assoluta agli sfridi compatibili; l'utente puo' selezionare
    piu' voci e la prima selezionata diventa il foglio principale.
    """
    try:
        from qt_compat import (Qt, QDialog, QVBoxLayout, QHBoxLayout, QLabel,
                               QPushButton, QCheckBox, QSpinBox, QTableWidget,
                               QTableWidgetItem, QHeaderView, QMessageBox, QWidget)
        from Commands.MagazzinoManager import get_stock
    except Exception as e:
        FreeCAD.Console.PrintWarning(f"[Magazzino] popup non disponibile: {e}\\n")
        return

    stock = [v for v in get_stock() if int(v.get('quantita', 0)) > 0]
    if not stock:
        return

    # FIX: il popup partiva ad OGNI import DXF, anche quando un foglio era
    # gia' stato scelto dal Magazzino in precedenza nello stesso documento
    # (StockID gia' impostato da una chiamata precedente di questa stessa
    # funzione). Se il foglio principale e' gia' configurato, non richiedere
    # di nuovo quale foglio usare: si continua ad importare pezzi sullo
    # stesso foglio/piano gia' scelto. Per cambiare foglio, l'utente puo'
    # sempre farlo esplicitamente dal comando "Modifica foglio" o cancellando
    # StockID sul foglio attivo.
    _existing_sheet = next(
        (o for o in doc.Objects if hasattr(o, 'SheetType') and o.SheetType == 'CuttingSheet'),
        None)
    if _existing_sheet is not None and str(getattr(_existing_sheet, 'StockID', '') or '').strip():
        FreeCAD.Console.PrintMessage(
            f"  [Magazzino] Foglio già selezionato in questo documento "
            f"({_existing_sheet.Label}) — nessuna nuova richiesta.\n")
        return

    # FIX: confermare questo popup chiama _create_or_update_sheet(), che
    # CANCELLA tutti i fogli esistenti e ne ricrea uno nuovo: i pezzi gia'
    # piazzati (NestSheetName) restano orfani del foglio. Inoltre chiedere
    # "quale foglio usare" quando un foglio c'e' gia' e' fuori luogo. Quindi,
    # se esiste gia' un foglio di taglio, il popup NON compare (si puo'
    # riattivare mettendo STOCK_POPUP_EVEN_IF_SHEET_EXISTS = True).
    if _existing_sheet is not None and not STOCK_POPUP_EVEN_IF_SHEET_EXISTS:
        FreeCAD.Console.PrintMessage(
            f"  [Magazzino] Foglio già presente ({_existing_sheet.Label}) — "
            f"scelta fogli non richiesta.\n")
        return

    # Necessita' approssimata: area bbox totale / area foglio.
    total_area = 0.0
    if imported_parts:
        for p in imported_parts:
            try:
                bb = p.Shape.BoundBox
                qty = max(1, int(getattr(p, 'Quantity', 1)))
                total_area += bb.XLength * bb.YLength * qty
            except Exception:
                pass

    # Materiale/spessore: se esiste un foglio attivo usalo come filtro morbido.
    active_sheet = next((o for o in doc.Objects if hasattr(o, 'SheetType') and o.SheetType == 'CuttingSheet'), None)
    mat = str(getattr(active_sheet, 'SheetMaterial', '') or '').strip().lower() if active_sheet else ''
    sp = float(getattr(active_sheet, 'SheetThickness', 0.0) or 0.0) if active_sheet else 0.0

    def compatible(v):
        if mat and str(v.get('materiale','')).strip().lower() != mat:
            return False
        if sp > 0 and abs(float(v.get('spessore',0))-sp) > 0.1:
            return False
        return True

    candidates = [v for v in stock if compatible(v)] or list(stock)
    # Sfridio sempre prima. A parita': foglio piu' piccolo che copre il fabbisogno.
    candidates.sort(key=lambda v: (
        0 if v.get('tipo') == 'sfridio' else 1,
        float(v.get('larghezza',0))*float(v.get('altezza',0)),
        -int(v.get('quantita',0))))

    dlg = QDialog(Gui.getMainWindow())
    dlg.setWindowTitle('📦 Scelta fogli dal Magazzino — priorità sfridi')
    dlg.setMinimumWidth(760)
    lay = QVBoxLayout(dlg)
    title = QLabel('<b>Fogli consigliati per il nuovo nesting</b><br>'
                   'Gli <b>sfridi</b> sono messi in cima alla lista. Seleziona i fogli disponibili da usare, '
                   'nell\'ordine di priorità.')
    lay.addWidget(title)
    if total_area > 0:
        lab_need = QLabel(f'Necessità stimata (area bbox): <b>{total_area/1e6:.2f} m²</b>')
        lay.addWidget(lab_need)

    table = QTableWidget(len(candidates), 6)
    table.setHorizontalHeaderLabels(['Usa', 'Tipo', 'Dimensione', 'Materiale', 'Spessore', 'Qtà disponibile'])
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    table.setSelectionBehavior(QTableWidget.SelectRows)
    lay.addWidget(table)

    checks = []
    spins = []
    for r,v in enumerate(candidates):
        cb = QCheckBox()
        cb.setChecked(r == 0)
        table.setCellWidget(r,0,cb); checks.append(cb)
        tipo = '🟨 SFRIDIO' if v.get('tipo') == 'sfridio' else '🟦 LAMIERA'
        table.setItem(r,1,QTableWidgetItem(tipo))
        table.setItem(r,2,QTableWidgetItem(f"{float(v['larghezza']):.0f} × {float(v['altezza']):.0f}"))
        table.setItem(r,3,QTableWidgetItem(str(v.get('materiale',''))))
        table.setItem(r,4,QTableWidgetItem(f"{float(v.get('spessore',0)):.1f} mm"))
        # Quantità solo in lettura: si modifica dal tab Magazzino
        q = QLabel(str(int(v.get('quantita', 0))))
        q.setAlignment(Qt.AlignCenter)
        spins.append(q)
        table.setCellWidget(r,5,q)

    nota = QLabel('ℹ️ Le quantità sono modificabili solo dal <b>Magazzino</b> '
                  '(scheda Magazzino del pannello Nesting).')
    nota.setWordWrap(True)
    nota.setStyleSheet('color: #555; padding: 4px 0;')
    lay.addWidget(nota)

    btns=QHBoxLayout()
    info=QLabel('Ordine: 1) sfridi compatibili  2) sfridi piu piccoli utili  3) lamiere nuove')
    btns.addWidget(info); btns.addStretch()
    ok=QPushButton('✓ Usa selezione e continua'); cancel=QPushButton('Annulla')
    btns.addWidget(ok); btns.addWidget(cancel); lay.addLayout(btns)
    ok.clicked.connect(dlg.accept); cancel.clicked.connect(dlg.reject)

    if dlg.exec_() != QDialog.Accepted:
        return

    plan=[]
    for i,v in enumerate(candidates):
        if checks[i].isChecked() and int(v.get('quantita',0))>0:
            plan.append({
                'id':v.get('id'),'tipo':v.get('tipo'),'larghezza':float(v['larghezza']),
                'altezza':float(v['altezza']),'materiale':v.get('materiale',''),
                'spessore':float(v.get('spessore',0)),'quantita':int(v.get('quantita',0))})
    if not plan:
        return

    # Salva il piano nel documento: NestingCommands lo usa al prossimo Run.
    try:
        obj = doc.getObject('NestingPlan')
        if obj is None:
            obj = doc.addObject('App::FeaturePython','NestingPlan')
        if not hasattr(obj, 'NestingSheetPlan'):
            obj.addProperty('App::PropertyString','NestingSheetPlan','Nesting','Piano fogli selezionato dal magazzino')
        obj.NestingSheetPlan=json.dumps(plan, ensure_ascii=False)
    except Exception:
        pass

    # Selezione primaria: aggiorna/crea il foglio principale.
    first=plan[0]
    try:
        from Commands.SheetCommands import _create_or_update_sheet
        sh=_create_or_update_sheet(doc, first['larghezza'], first['altezza'], first.get('materiale',''))
        sh.SheetThickness=first.get('spessore',0.0)
        if not hasattr(sh,'StockID'):
            sh.addProperty('App::PropertyString','StockID','Magazzino','ID voce magazzino')
        sh.StockID=first.get('id','') or ''
        if not hasattr(sh,'StockType'):
            sh.addProperty('App::PropertyString','StockType','Magazzino','Tipo voce: sfridio/lamiera')
        sh.StockType=first.get('tipo','') or ''
        doc.recompute()
        Gui.SendMsgToActiveView('ViewFit')
        FreeCAD.Console.PrintMessage(
            f"  [Magazzino] Piano selezionato: {len(plan)} voci, priorita' {first.get('tipo')} {first['larghezza']:.0f}×{first['altezza']:.0f}.\\n")
    except Exception as e:
        FreeCAD.Console.PrintWarning(f"[Magazzino] creazione foglio principale fallita: {e}\\n")


def _proponi_chiusura(dxf_path, parent, scelta):
    """
    Se il DXF ha contorni aperti chiede di chiuderli. Ritorna il file da
    importare: la copia chiusa oppure l'originale. `scelta` conserva la
    risposta "vale per tutti" durante un import multiplo.
    """
    try:
        from Commands.DXFCloseGaps import analizza, salva_chiuso, GAP_MASSIMO
        from qt_compat import QMessageBox, QCheckBox

        doc, aperture, liberi = analizza(
            dxf_path, tolleranza_dxf(), _ANNOTATION_LAYERS)
        nome = os.path.basename(dxf_path)
        if liberi:
            FreeCAD.Console.PrintWarning(
                f"  [chiusura] {nome}: {liberi} estremi liberi senza un vicino "
                f"entro {GAP_MASSIMO} mm, da controllare nel CAD\n")
        if not aperture:
            return dxf_path

        chiudi = scelta.get('chiudi')
        if chiudi is None:
            box = QMessageBox(parent)
            box.setWindowTitle("Contorno aperto")
            box.setIcon(QMessageBox.Question)
            elenco = "\n".join(
                f"• apertura di {d:.2f} mm in X={a[2][0]:.1f}  Y={a[2][1]:.1f}"
                for d, a, _ in aperture[:8])
            if len(aperture) > 8:
                elenco += f"\n… e altre {len(aperture) - 8}"
            box.setText(f"{nome} ha un contorno aperto:\n\n{elenco}\n\nChiuderlo?")
            box.setInformativeText(
                "Il file originale non viene modificato: la copia chiusa "
                "viene salvata nella cartella dxf_chiusi.")
            si = box.addButton("Chiudi contorno", QMessageBox.YesRole)
            box.addButton("Lascia aperto", QMessageBox.NoRole)
            box.setDefaultButton(si)
            tutti = QCheckBox("Vale per tutti i file di questa importazione")
            box.setCheckBox(tutti)
            box.exec_()
            chiudi = box.clickedButton() == si
            if tutti.isChecked():
                scelta['chiudi'] = chiudi
        if not chiudi:
            return dxf_path

        nuovo = salva_chiuso(doc, aperture, dxf_path, FreeCAD.getUserAppDataDir())
        FreeCAD.Console.PrintMessage(
            f"  [chiusura] {len(aperture)} aperture chiuse → {nuovo}\n")
        return nuovo
    except Exception as e:
        FreeCAD.Console.PrintWarning(f"  [chiusura] non riuscita: {e}\n")
        return dxf_path


class ImportDXFCommand:
    """Importa uno o più DXF (selezione multipla o intera directory)"""

    def GetResources(self):
        return {
            'Pixmap':   '',
            'MenuText': 'Importa DXF',
            'ToolTip':  'Importa DXF — singolo, selezione multipla o directory intera'
        }

    def Activated(self, quantity=1):
        """
        Mostra un dialogo con tre modalità:
          1. File singolo   (come prima)
          2. File multipli  (selezione multipla nella stessa dialog)
          3. Directory      (importa tutti i .dxf in una cartella)
        """
        from qt_compat import (QDialog, QVBoxLayout, QHBoxLayout, QLabel,
                                QPushButton, QFileDialog, QSpinBox,
                                QDialogButtonBox, QGroupBox, QCheckBox)
        import os

        mw = Gui.getMainWindow()

        # ── Dialogo scelta modalità ──────────────────────────────────────────
        dlg = QDialog(mw)
        dlg.setWindowTitle("Importa DXF")
        dlg.setMinimumWidth(340)
        vbox = QVBoxLayout(dlg)

        lbl = QLabel("Scegli come importare i file DXF:")
        lbl.setStyleSheet("font-weight: bold; margin-bottom: 6px;")
        vbox.addWidget(lbl)

        grp = QGroupBox("Modalità di import")
        gbox = QVBoxLayout(grp)

        btn_single = QPushButton("📄  File singolo")
        btn_multi  = QPushButton("📋  File multipli (selezione multipla)")
        btn_dir    = QPushButton("📁  Directory intera (tutti i .dxf)")

        for b in (btn_single, btn_multi, btn_dir):
            b.setMinimumHeight(36)
            gbox.addWidget(b)

        vbox.addWidget(grp)

        # Quantità copie per ogni file
        hqty = QHBoxLayout()
        hqty.addWidget(QLabel("Copie per file:"))
        spin = QSpinBox()
        spin.setRange(1, 999)
        spin.setValue(quantity)
        spin.setFixedWidth(70)
        hqty.addWidget(spin)
        hqty.addStretch()
        vbox.addLayout(hqty)

        btn_cancel = QPushButton("Annulla")
        vbox.addWidget(btn_cancel)

        dxf_files = []
        chosen_qty = [quantity]

        def pick_single():
            from Core.Prefs import get_last_dir, set_last_dir
            f, _ = QFileDialog.getOpenFileName(
                mw, "Seleziona file DXF",
                get_last_dir("ImportDir"),
                "File DXF (*.dxf);;Tutti i file (*.*)")
            if f:
                dxf_files.append(f)
                set_last_dir("ImportDir", f)
            chosen_qty[0] = spin.value()
            dlg.accept()

        def pick_multi():
            from Core.Prefs import get_last_dir, set_last_dir
            files, _ = QFileDialog.getOpenFileNames(
                mw, "Seleziona file DXF (selezione multipla)",
                get_last_dir("ImportDir"),
                "File DXF (*.dxf);;Tutti i file (*.*)")
            if files:
                set_last_dir("ImportDir", files[0])
            dxf_files.extend(files)
            chosen_qty[0] = spin.value()
            dlg.accept()

        def pick_dir():
            from Core.Prefs import get_last_dir, set_last_dir
            d = QFileDialog.getExistingDirectory(
                mw, "Seleziona directory con file DXF",
                get_last_dir("ImportDir"))
            if d:
                set_last_dir("ImportDir", d)
                found = sorted([
                    os.path.join(d, f) for f in os.listdir(d)
                    if f.lower().endswith('.dxf')
                ])
                dxf_files.extend(found)
                FreeCAD.Console.PrintMessage(
                    f"  [DIR] Trovati {len(found)} file .dxf in {d}\n")
            chosen_qty[0] = spin.value()
            dlg.accept()

        btn_single.clicked.connect(pick_single)
        btn_multi.clicked.connect(pick_multi)
        btn_dir.clicked.connect(pick_dir)
        btn_cancel.clicked.connect(dlg.reject)

        if dlg.exec_() != QDialog.Accepted or not dxf_files:
            FreeCAD.Console.PrintMessage("Operazione annullata\n\n")
            return

        qty_per_file = chosen_qty[0]

        # ── Importa ogni file ────────────────────────────────────────────────
        doc = FreeCAD.ActiveDocument or FreeCAD.newDocument("Nesting")
        totale_creati = 0
        totale_file   = len(dxf_files)
        scelta_chiusura = {}

        for fi, dxf_file in enumerate(dxf_files):
            FreeCAD.Console.PrintMessage("\n" + "="*60 + "\n")
            FreeCAD.Console.PrintMessage("IMPORTA FILE DXF\n")
            FreeCAD.Console.PrintMessage("="*60 + "\n")
            FreeCAD.Console.PrintMessage(
                f"File ({fi+1}/{totale_file}): {dxf_file}\n")
            FreeCAD.Console.PrintMessage(
                f"Quantità da importare: {qty_per_file}\n")

            nome_file = os.path.splitext(os.path.basename(dxf_file))[0]
            # Sanitizza il nome (rimuovi caratteri non validi per FreeCAD)
            import re
            nome_file = re.sub(r'[^A-Za-z0-9_]', '_', nome_file)
            nome_file = nome_file.strip('_') or 'parte'

            # Contorni aperti: proponi di chiuderli (una volta per file)
            dxf_file = _proponi_chiusura(dxf_file, mw, scelta_chiusura)

            try:
                hue = (hash(nome_file) % 360) / 360.0
                r, g, b = _hue_to_rgb(hue)
                parti_create = []

                # PERF FIX (quantità > 1): prima di questa modifica, OGNI
                # copia richiesta ri-eseguiva _import_dxf_direct() da zero
                # (ri-legge il file con ezdxf, ricostruisce la Face, ripete
                # la saldatura vertici/semplificazione contorno) pur essendo
                # geometria identica in ogni copia. Con 10 copie di uno
                # stesso pezzo, questo significava 10 parsing DXF completi
                # invece di 1 — inutile, dato che le copie successive sono
                # solo cloni dello stesso compound. Qui il parsing avviene
                # una volta sola (i==0) e le copie successive clonano il
                # risultato con compound.copy() (economico, nessuna nuova
                # lettura di file né ricostruzione geometrica).
                _cached_compound = None
                _cached_analysis = None

                for i in range(qty_per_file):
                    FreeCAD.Console.PrintMessage(
                        f"  [{i+1}/{qty_per_file}] Import diretto ezdxf...\n")

                    if _cached_compound is not None:
                        compound, info = _cached_compound.copy(), 0
                    else:
                        compound, info = _import_dxf_direct(dxf_file)

                    if compound is None:
                        FreeCAD.Console.PrintWarning(
                            f"  Import diretto fallito ({info}), provo importDXF...\n")
                        try:
                            import importDXF
                            nomi_prima = set(o.Name for o in doc.Objects)
                            _p  = FreeCAD.ParamGet(
                                "User parameter:BaseApp/Preferences/Mod/Draft")
                            _pd = FreeCAD.ParamGet(
                                "User parameter:BaseApp/Preferences/Mod/Draft/DXF")
                            _orig   = {"dxfUseDraftVisGroups":
                                           _p.GetBool("dxfUseDraftVisGroups", True),
                                       "dxfCreateDraft":
                                           _p.GetBool("dxfCreateDraft", True)}
                            _orig_pd = {"groupLayers":
                                            _pd.GetBool("groupLayers", True),
                                        "importAnnotations":
                                            _pd.GetBool("importAnnotations", True)}
                            try:
                                _p.SetBool("dxfUseDraftVisGroups", False)
                                _p.SetBool("dxfCreateDraft",       False)
                                _pd.SetBool("groupLayers",       False)
                                _pd.SetBool("importAnnotations", False)
                                importDXF.insert(dxf_file, doc.Name)
                            finally:
                                _p.SetBool("dxfUseDraftVisGroups",
                                           _orig["dxfUseDraftVisGroups"])
                                _p.SetBool("dxfCreateDraft",
                                           _orig["dxfCreateDraft"])
                                _pd.SetBool("groupLayers",
                                            _orig_pd["groupLayers"])
                                _pd.SetBool("importAnnotations",
                                            _orig_pd["importAnnotations"])
                            doc.recompute()
                            nomi_dopo  = set(o.Name for o in doc.Objects)
                            nuovi_nomi = nomi_dopo - nomi_prima
                            shapes, da_rimuovere = _classify_dxf_objects(
                                doc, nuovi_nomi)
                            for nome in nuovi_nomi:
                                if nome not in da_rimuovere:
                                    da_rimuovere.append(nome)
                            for nome in da_rimuovere:
                                try: doc.removeObject(nome)
                                except Exception: pass
                            if not shapes:
                                FreeCAD.Console.PrintError(
                                    f"  [copia {i+1}] Nessuna geometria utile\n")
                                continue
                            compound = Part.makeCompound(shapes)
                        except Exception as _fe:
                            FreeCAD.Console.PrintError(
                                f"  Fallback importDXF fallito: {_fe}\n")
                            continue

                    if _cached_compound is None:
                        # Prima copia riuscita (via import diretto o
                        # fallback importDXF): memorizzala per le prossime.
                        _cached_compound = compound.copy()

                    # Crea Part::Feature
                    esistenti = [o for o in doc.Objects
                                 if o.Label.startswith(nome_file)]
                    idx = len(esistenti) + 1
                    part_name = nome_file if idx == 1 else f"{nome_file}_{idx}"

                    parte = doc.addObject("Part::Feature", part_name)
                    parte.Shape = compound
                    _tag_as_part(parte, f"DXF_{nome_file}", dxf_file)
                    parte.ViewObject.ShapeColor = (r, g, b, 1.0)

                    # Analisi geometrica
                    # PERF FIX (stesso principio del compound sopra):
                    # l'analisi è puramente geometrica (cerchio circoscritto,
                    # fori, angolo ottimale) — per copie con geometria
                    # identica il risultato è sempre lo stesso, quindi la
                    # calcoliamo una sola volta e la riusiamo. Continuiamo a
                    # taggare/stampare/ruotare OGNI copia individualmente
                    # (sono economici), solo l'analisi pesante (ricerca su
                    # 24 rotazioni + rilevamento fori) non viene ripetuta.
                    if DXFShapeAnalyzer is not None:
                        try:
                            if _cached_analysis is not None:
                                analysis = _cached_analysis
                            else:
                                _processEvents()
                                analysis = DXFShapeAnalyzer.analyze(parte)
                                _processEvents()
                                _cached_analysis = analysis
                            DXFShapeAnalyzer.tag_part_with_analysis(parte, analysis)
                            FreeCAD.Console.PrintMessage(
                                f"  ◉ Cerchio circosr: r={analysis.circ_radius:.2f} mm"
                                f"  (ø={analysis.circ_diameter:.2f} mm)\n")
                            FreeCAD.Console.PrintMessage(
                                f"  ↻ Angolo ottimale: {analysis.best_angle:.0f}°"
                                f"  BBox {analysis.best_bbox_w:.1f}×"
                                f"{analysis.best_bbox_h:.1f} mm\n")
                            if analysis.holes:
                                FreeCAD.Console.PrintMessage(
                                    f"  ⬤ Fori interni: {len(analysis.holes)}\n")
                                for h in analysis.holes:
                                    FreeCAD.Console.PrintMessage(f"      {h}\n")
                            else:
                                FreeCAD.Console.PrintMessage(
                                    "  ⬤ Fori interni: nessuno\n")
                            if hasattr(parte, 'SuggestedAngles'):
                                if analysis.suggested_extra_angles:
                                    angles_str = ",".join(
                                        str(int(a)) for a in analysis.suggested_extra_angles)
                                    parte.SuggestedAngles = angles_str
                                else:
                                    # PERF FIX: sentinella "NONE" per marcare il pezzo come
                                    # "già analizzato in fase di import, nessun angolo extra
                                    # utile". Senza questo, SuggestedAngles resta "" per le
                                    # forme semplici (la maggioranza), e NestingCommands.py
                                    # (STEP 2) confonde "" con "mai analizzato", rifacendo da
                                    # zero l'intera ricerca dell'orientamento ottimale
                                    # (24 rotazioni OCC) ad OGNI avvio del nest, per OGNI
                                    # pezzo semplice — la causa del freeze in "preparazione"
                                    # con tanti pezzi piccoli.
                                    parte.SuggestedAngles = "NONE"
                            orig_area = analysis.bbox_width * analysis.bbox_height
                            opt_area  = analysis.best_bbox_w * analysis.best_bbox_h
                            is_concave = (getattr(analysis, 'fill_ratio', 1.0) < 0.75)
                            if analysis.best_angle != 0 \
                                    and opt_area < orig_area * 0.95 \
                                    and not is_concave:
                                _apply_rotation_around_outer_center(parte, analysis)
                                FreeCAD.Console.PrintMessage(
                                    f"  ✓ Auto-orientato a {analysis.best_angle:.0f}°"
                                    f" (riduzione BBox "
                                    f"{(1-opt_area/orig_area)*100:.1f}%)\n")
                            elif is_concave:
                                FreeCAD.Console.PrintMessage(
                                    f"  — Forma concava (fill {analysis.fill_ratio:.0%}):"
                                    " orientamento delegato al NestingEngine\n")
                            else:
                                FreeCAD.Console.PrintMessage(
                                    "  — Orientamento non modificato (guadagno < 5%)\n")
                        except Exception as ae:
                            FreeCAD.Console.PrintWarning(f"  ⚠ Analisi DXF: {ae}\n")

                    parti_create.append(part_name)
                    totale_creati += 1
                    FreeCAD.Console.PrintMessage(
                        f"  ✓ [{i+1}/{qty_per_file}] Parte creata: {part_name}\n")

                FreeCAD.Console.PrintMessage(
                    f"\n✓ Totale parti create: {len(parti_create)}/{qty_per_file}\n")
                FreeCAD.Console.PrintMessage("="*60 + "\n\n")

            except Exception as e:
                FreeCAD.Console.PrintError(
                    f"Errore import {os.path.basename(dxf_file)}: {e}\n\n")
                import traceback
                FreeCAD.Console.PrintError(traceback.format_exc())

        doc.recompute()
        Gui.SendMsgToActiveView("ViewFit")

        # SUBITO DOPO L'IMPORT: scelta guidata dei fogli dal Magazzino.
        # Usa sfridi prima delle lamiere nuove e salva il piano per il nesting.
        try:
            imported_objs = [o for o in doc.Objects if hasattr(o, 'PartType')]
            _show_stock_sheet_popup(doc, imported_objs)
        except Exception as _mp:
            FreeCAD.Console.PrintWarning(f"[Magazzino] popup post-import: {_mp}\n")

        if totale_file > 1:
            FreeCAD.Console.PrintMessage(
                f"\n{'='*60}\n"
                f"✓ IMPORT COMPLETATO: {totale_creati} parti da {totale_file} file\n"
                f"{'='*60}\n\n")

    def IsActive(self):
        return True


def _apply_rotation_around_outer_center(part, analysis):
    """
    Applica l'angolo ottimale calcolato da DXFShapeAnalyzer alla parte,
    ruotando attorno al centro del contorno esterno.
    Usa la stessa logica di RotatePartCommand per coerenza.
    """
    angle = analysis.best_angle
    if angle == 0:
        return
    from FreeCAD import Vector, Placement, Rotation as FCRotation
    cx, cy = analysis.circ_center   # centroide del contorno esterno
    centro = Vector(cx, cy, 0)
    rot_aggiuntiva = FCRotation(Vector(0, 0, 1), angle)
    pos_attuale = part.Placement.Base
    rot_attuale  = part.Placement.Rotation
    nuova_rot    = rot_aggiuntiva.multiply(rot_attuale)
    delta        = pos_attuale - centro
    nuovo_delta  = rot_aggiuntiva.multVec(delta)
    nuova_pos    = centro + nuovo_delta
    part.Placement = Placement(nuova_pos, nuova_rot)


def _hue_to_rgb(hue):
    """Converte hue (0-1) in RGB con saturazione e luminosità fisse."""
    import colorsys
    r, g, b = colorsys.hsv_to_rgb(hue, 0.7, 0.85)
    return r, g, b


# ─────────────────────────────────────────────────────────────────────────────
#  AGGIUNGI PARTE GEOMETRICA
# ─────────────────────────────────────────────────────────────────────────────
class AddPartCommand:
    """Aggiunge una parte geometrica predefinita"""

    def GetResources(self):
        return {
            'Pixmap':   '',
            'MenuText': 'Aggiungi Parte',
            'ToolTip':  'Crea una parte geometrica per il nesting'
        }

    def Activated(self):
        doc = FreeCAD.ActiveDocument or FreeCAD.newDocument("Nesting")

        # Conta parti esistenti per numerazione automatica
        n = len([o for o in doc.Objects if hasattr(o, 'PartType')]) + 1
        part_name = f"Parte_{n:03d}"

        width, height = 50.0, 30.0

        # Crea rettangolo centrato sull'origine
        pts = [
            Vector(-width/2, -height/2, 0),
            Vector( width/2, -height/2, 0),
            Vector( width/2,  height/2, 0),
            Vector(-width/2,  height/2, 0),
            Vector(-width/2, -height/2, 0),
        ]
        wire  = Part.makePolygon(pts)
        shape = Part.Face(wire)

        part = doc.addObject("Part::Feature", part_name)
        part.Shape = shape

        colors = [
            (0.2, 0.4, 0.8), (0.2, 0.8, 0.4), (0.8, 0.4, 0.2),
            (0.8, 0.2, 0.4), (0.8, 0.8, 0.2), (0.2, 0.8, 0.8),
        ]
        c = colors[(n - 1) % len(colors)]
        part.ViewObject.ShapeColor = (c[0], c[1], c[2], 1.0)

        _tag_as_part(part, "Rettangolo")

        doc.recompute()
        Gui.SendMsgToActiveView("ViewFit")
        FreeCAD.Console.PrintMessage(f"✓ Parte creata: {part_name} ({width}x{height}mm)\n")

    def IsActive(self):
        return True


# ─────────────────────────────────────────────────────────────────────────────
#  MODIFICA PARTE
# ─────────────────────────────────────────────────────────────────────────────
class EditPartCommand:
    def GetResources(self):
        return {
            'Pixmap':   '',
            'MenuText': 'Modifica Parte',
            'ToolTip':  'Modifica le proprietà di una parte'
        }

    def Activated(self):
        sel = Gui.Selection.getSelection()
        if not sel or not hasattr(sel[0], 'PartType'):
            FreeCAD.Console.PrintWarning("Seleziona una parte\n")
            return
        part = sel[0]
        FreeCAD.Console.PrintMessage(f"Modifica {part.Label} nelle Proprietà\n")

    def IsActive(self):
        sel = Gui.Selection.getSelection()
        return bool(sel) and hasattr(sel[0], 'PartType')


# ─────────────────────────────────────────────────────────────────────────────
#  ELIMINA PARTE
# ─────────────────────────────────────────────────────────────────────────────
class DeletePartCommand:
    def GetResources(self):
        return {
            'Pixmap':   '',
            'MenuText': 'Elimina Parte',
            'ToolTip':  'Rimuovi una parte dal documento'
        }

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        if not doc:
            return
        sel = Gui.Selection.getSelection()
        if sel and hasattr(sel[0], 'PartType'):
            label = sel[0].Label
            doc.removeObject(sel[0].Name)
            doc.recompute()
            FreeCAD.Console.PrintMessage(f"✓ Parte '{label}' eliminata\n")

    def IsActive(self):
        sel = Gui.Selection.getSelection()
        return bool(sel) and hasattr(sel[0], 'PartType')


# ─────────────────────────────────────────────────────────────────────────────
#  RUOTA PARTE — sul centro geometrico, asse Z
# ─────────────────────────────────────────────────────────────────────────────
class RotatePartCommand:
    """Ruota la parte di 90° attorno al suo centro geometrico (asse Z)"""

    def GetResources(self):
        return {
            'Pixmap':   '',
            'MenuText': 'Ruota Parte 90°',
            'ToolTip':  'Ruota la parte di 90° attorno al centro (asse Z)'
        }

    def Activated(self):
        sel = Gui.Selection.getSelection()
        if not sel:
            FreeCAD.Console.PrintWarning("Seleziona una parte\n")
            return

        doc = FreeCAD.ActiveDocument

        for part in sel:
            if not hasattr(part, 'Shape') or not part.Shape:
                continue

            # 1. Calcola il centro del bounding box nel sistema globale
            bb  = part.Shape.BoundBox
            cx  = (bb.XMin + bb.XMax) / 2.0
            cy  = (bb.YMin + bb.YMax) / 2.0
            cz  = (bb.ZMin + bb.ZMax) / 2.0
            centro = Vector(cx, cy, cz)

            # 2. Rotazione di 90° attorno all'asse Z
            rot_aggiuntiva = Rotation(Vector(0, 0, 1), 90)

            # 3. Nuovo placement:
            #    - sposta il centro all'origine
            #    - applica la rotazione
            #    - riporta il centro alla posizione originale
            pos_attuale = part.Placement.Base
            rot_attuale = part.Placement.Rotation

            # Rotazione composta: prima quella attuale, poi la nuova
            nuova_rot = rot_aggiuntiva.multiply(rot_attuale)

            # Il nuovo centro dopo la rotazione deve coincidere con quello vecchio.
            # Vettore dal centro al punto di origine attuale:
            delta = pos_attuale - centro
            # Ruota quel delta con la rotazione aggiuntiva:
            nuovo_delta = rot_aggiuntiva.multVec(delta)
            nuova_pos   = centro + nuovo_delta

            part.Placement = Placement(nuova_pos, nuova_rot)

            FreeCAD.Console.PrintMessage(
                f"✓ {part.Label} ruotato 90° attorno a centro "
                f"({cx:.1f}, {cy:.1f})\n"
            )

        doc.recompute()

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


# ─────────────────────────────────────────────────────────────────────────────
#  REGISTRA COMANDI
# ─────────────────────────────────────────────────────────────────────────────
Gui.addCommand('Part_ImportDXF', ImportDXFCommand())
Gui.addCommand('Part_Add',       AddPartCommand())
Gui.addCommand('Part_Edit',      EditPartCommand())
Gui.addCommand('Part_Delete',    DeletePartCommand())
Gui.addCommand('Part_Rotate',    RotatePartCommand())
