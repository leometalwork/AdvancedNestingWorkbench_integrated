# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
Pair Interlock — incastro a coppie di pezzi gemelli (stessa firma geometrica)
usando il CONTORNO REALE (shapely) invece della bounding box.

Si aggancia in _pack_blf() esattamente dove oggi c'e' lo stub di
CrescentNesting.py: stesso contratto di ritorno, stesso punto di chiamata.
E' quindi parte dell'algoritmo BOTTOM-TO-LEFT storico del workbench (BLF),
non del motore "DeepNest" alternativo (Core/DeepNestEngine.py) — anche se
da questa versione usa la STESSA tecnica geometrica di base.

RICERCA DELLA TRASLAZIONE OTTIMALE (_scan_2d_for_best): dato che ogni
incastro reale ammette una zona di traslazioni valide non necessariamente
convessa/monotona (una concavità puo' far passare B da COLLISIONE a TASCA
LIBERA e di nuovo a COLLISIONE), la traslazione migliore viene cercata sul
bordo del No-Fit-Polygon calcolato ESATTAMENTE via somma di Minkowski con
pyclipper (pyclipper.MinkowskiSum — la stessa tecnica del componente C++
nativo di DeepNest, già usata per il motore "DeepNest" alternativo del
workbench in Core/DeepNestEngine.py). Il bordo dell'NFP contiene per
costruzione tutti i punti di contatto validi fra i due contorni, comprese
le tacche strette (es. il tab di un pezzo a T): non è quindi una griglia
campionata che può "saltare" l'incastro migliore fra due punti — è la
geometria esatta del problema. La vecchia ricerca a griglia campionata
(17x17-25x25 punti + raffinamento locale) resta disponibile come fallback
difensivo in _scan_2d_for_best_grid_fallback, usato solo se pyclipper non
è installato o non produce candidati per una coppia di forme particolare.

LIMITAZIONE VOLUTA: solo rotazioni (0/90/180/270 + eventuali angoli extra
in engine.rotation_angles), MAI mirror/specchio — uno specchio richiederebbe
di girare fisicamente il pezzo sull'altro lato del materiale, cosa non
sempre valida in taglio laser/plasma/waterjet. Se in futuro serve, va
aggiunto come opzione esplicita (allow_mirror=True) e gestito a parte
in fase di piazzamento (part.Shape.mirror(...) invece di sola Rotation).

Dipendenze: shapely (gia' in requirements.txt del workbench), pyclipper
(gia' vendorizzato in libs/pyclipper per il motore DeepNest — vedi
Core/DeepNestEngine.py e InitGui.py:_ensure_pyclipper()).
"""
import math
import time

try:
    import FreeCAD
except ImportError:          # uso fuori da FreeCAD (test)
    FreeCAD = None

try:
    # FIX (timer/UI "scattoso" durante la ricerca pair-interlock): questo
    # modulo poteva girare per diversi secondi (fino al budget di 12s, vedi
    # _PAIR_BUDGET_SEC più sotto) facendo solo calcoli Shapely/pyclipper,
    # senza MAI cedere il controllo al ciclo eventi di Qt. Il risultato
    # visibile è quello segnalato: il cronometro della UI non avanza in modo
    # naturale ma "salta" a scatti, perché il thread principale resta
    # bloccato per intervalli di tempo prima di tornare a ridisegnare.
    # Riusiamo la stessa funzione già usata da Core/NestingEngine.py (pump
    # temporizzato a ~12.5 Hz, nessun overhead da chiamate continue).
    from Core.NestingEngine import _pump_gui_events
except Exception:
    def _pump_gui_events(force=False):
        pass

try:
    from shapely.geometry import Polygon
    from shapely.affinity import rotate as _shp_rotate, translate as _shp_translate
    SHAPELY_AVAILABLE = True
except Exception:
    SHAPELY_AVAILABLE = False

try:
    import pyclipper
    PYCLIPPER_AVAILABLE = True
except Exception:
    PYCLIPPER_AVAILABLE = False

# Cache generica del modulo. Contiene sia i vecchi usi (nessuno attualmente)
# sia — da questa versione — i risultati NFP (No-Fit-Polygon) per coppia di
# firme geometriche (stazionario, orbitante, gap): vedi _nfp_candidate_translations().
# Svuotata da clear_cache() a inizio di ogni nesting (vedi NestingEngine._pack_blf).
_CACHE = {}
# Budget massimo per una passata di interlock: deve restare un acceleratore,
# mai trasformarsi in una fase che blocca il BLF per minuti.
_PAIR_DEADLINE = None
_PAIR_BUDGET_SEC = 12.0

def _pair_budget_expired():
    return _PAIR_DEADLINE is not None and time.monotonic() >= _PAIR_DEADLINE


def clear_cache():
    _CACHE.clear()


# ── NFP via somma di Minkowski (pyclipper) ──────────────────────────────────
# Stessa tecnica di Core/DeepNestEngine.py (che la usa per il metodo "DeepNest"
# nel menu Metodo): invece di campionare una griglia di traslazioni e testare
# ciascuna per collisione, calcoliamo direttamente ed ESATTAMENTE il bordo
# dell'insieme di tutte le traslazioni valide (il No-Fit-Polygon). Ogni punto
# su quel bordo è una configurazione di CONTATTO fra i due pezzi: dato che
# l'obiettivo qui è minimizzare l'ingombro (bbox) della coppia unita, il
# minimo si trova sempre su uno di questi punti di contatto (allontanare i
# pezzi non può mai ridurre l'ingombro). Questo rende la ricerca sia più
# precisa — non può "saltare" una tasca stretta come il tab di un pezzo a T,
# perché il bordo dell'NFP segue esattamente il profilo della tasca — sia più
# veloce, perché il numero di candidati è legato alla complessità del
# contorno (poche decine/centinaia di punti) invece che a una griglia
# uniforme su tutto il piano di traslazione (17x17-25x25 = 289-625 punti,
# quasi tutti sprecati in zone del piano lontane da qualunque contatto utile).
CLIPPER_SCALE = 10000.0  # mm -> unità intere Clipper (0.1 micron di risoluzione)

# Tolleranza di accettazione per i candidati NFP: il bordo dell'NFP è
# ricostruito passando per la quantizzazione a interi di Clipper (risoluzione
# 0.1 micron) più l'approssimazione poligonale dell'offset arrotondato usato
# per rappresentare il gap (vedi _offset_points). Il risultato è che un punto
# "sul bordo" può risultare, ricalcolando la distanza reale in shapely, di
# qualche micron più vicino del gap richiesto invece che esattamente uguale.
# Una tolleranza rigorosa (1e-7 mm, quella usata per il piazzamento fisico
# finale) scarterebbe questi punti per un errore centinaia di volte più
# piccolo della precisione di taglio di laser/plasma/waterjet. 1e-3 mm (1
# micron) è ampiamente sotto qualunque tolleranza di lavorazione reale.
_NFP_EPS = 1e-3


def _to_clipper(points):
    return [(int(round(x * CLIPPER_SCALE)), int(round(y * CLIPPER_SCALE))) for x, y in points]


def _from_clipper(points):
    return [(x / CLIPPER_SCALE, y / CLIPPER_SCALE) for x, y in points]


def _ring_area2(points):
    """Doppia area con segno di un anello poligonale (>0 = antiorario)."""
    a = 0.0
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return a


def _poly_to_points(poly):
    """Punti del contorno esterno di uno shapely Polygon (senza il punto di
    chiusura ripetuto in coda, come si aspetta pyclipper)."""
    coords = list(poly.exterior.coords)
    if len(coords) > 1 and coords[0] == coords[-1]:
        coords = coords[:-1]
    return [(float(x), float(y)) for x, y in coords]


def _poly_to_points_list(geom):
    """
    Come _poly_to_points, ma tollerante verso MultiPolygon: la union di una
    CATENA di pezzi già piazzati con gap (chain_poly, usata come "stazionario"
    in _best_append_to_chain) è quasi sempre una MultiPolygon, non una
    Polygon — i pezzi sono separati dal gap, non si toccano, quindi
    shapely.union() restituisce componenti disgiunte invece di un unico
    contorno. Ritorna una lista di contorni (uno per ciascun pezzo/isola
    della catena), su cui poi si calcola l'NFP separatamente per ciascuno
    (esattamente come Core/DeepNestEngine._place_all fa per ogni pezzo già
    piazzato sul foglio, unendo poi tutti gli NFP risultanti).
    """
    if geom.is_empty:
        return []
    geom_type = geom.geom_type
    if geom_type == 'Polygon':
        return [_poly_to_points(geom)]
    if geom_type == 'MultiPolygon':
        return [_poly_to_points(g) for g in geom.geoms if not g.is_empty]
    if geom_type == 'GeometryCollection':
        out = []
        for g in geom.geoms:
            if g.geom_type == 'Polygon' and not g.is_empty:
                out.append(_poly_to_points(g))
        return out
    return []


def _offset_points(points, delta):
    """Offset (dilatazione se delta>0) di un contorno con Clipper.

    Join ARROTONDATO (non a spigolo/miter): è essenziale per una tasca
    stretta come il tab a T. Un offset a spigolo (miter) sui vertici
    concavi di una tasca stretta può sovra- o sotto-stimare lo spazio
    realmente disponibile per il gap richiesto, proprio nella zona più
    delicata per l'incastro. Un join arrotondato approssima la vera
    distanza euclidea (un cerchio di raggio `delta` intorno a ogni punto
    del contorno), che è la definizione corretta di "gap" usata anche da
    _valid_noncolliding() (a.distance(b) >= gap).
    """
    if abs(delta) < 1e-9:
        return [points]
    pco = pyclipper.PyclipperOffset()
    pco.ArcTolerance = 0.01 * CLIPPER_SCALE  # ~0.01 mm di tolleranza sull'arco
    pco.AddPath(_to_clipper(points), pyclipper.JT_ROUND, pyclipper.ET_CLOSEDPOLYGON)
    sol = pco.Execute(delta * CLIPPER_SCALE)
    return [_from_clipper(p) for p in sol] if sol else [points]


def _nfp_points(stationary_points, moving_points):
    """
    NFP(stazionario, orbitante) via somma di Minkowski: NFP = stazionario ⊕
    (-orbitante). Il bordo del risultato descrive tutte le traslazioni
    (dx, dy) applicabili a `moving_points`, nel suo riferimento originale
    (nessuna normalizzazione a un vertice richiesta: la somma di Minkowski
    è lineare rispetto alla traslazione), tali per cui il pezzo orbitante
    tocca ma non interseca lo stazionario.

    Stessa funzione (a meno del nome) di Core/DeepNestEngine._nfp_minkowski:
    scarta i contorni con orientamento invertito (area con segno negativa),
    che sono artefatti numerici di Clipper su lati dritti/paralleli e non
    veri "buchi" nell'NFP — coerente con la scelta, già dichiarata nel
    motore DeepNest, di non gestire fori nei pezzi.
    """
    neg = [(-x, -y) for x, y in moving_points]
    try:
        solution = pyclipper.MinkowskiSum(_to_clipper(neg), _to_clipper(stationary_points), True)
    except Exception:
        return []
    if not solution:
        return []
    try:
        pc = pyclipper.Pyclipper()
        pc.AddPaths(solution, pyclipper.PT_SUBJECT, True)
        merged = pc.Execute(pyclipper.CT_UNION, pyclipper.PFT_NONZERO, pyclipper.PFT_NONZERO)
    except Exception:
        merged = solution
    result = [_from_clipper(p) for p in merged]
    result = [p for p in result if _ring_area2(p) > 0]
    return result


def _nfp_candidate_translations(a, b, gap):
    """
    Genera le traslazioni candidate (dx, dy) di `b` rispetto ad `a` usando
    il No-Fit-Polygon esatto, al posto della griglia campionata.

    Per ogni SEGMENTO del bordo dell'NFP vengono presi non solo i due
    vertici ma anche 3 punti intermedi (25/50/75%): l'ingombro della union
    lungo un lato dell'NFP è, in generale, il prodotto di due funzioni
    lineari della posizione lungo il lato (larghezza e altezza della bbox
    variano linearmente), quindi il suo minimo può cadere all'INTERNO del
    segmento e non solo ai suoi estremi. Il raffinamento locale successivo
    (in _scan_2d_for_best) restringe ulteriormente attorno ai migliori
    candidati qui trovati.

    `a` può essere una Polygon (coppia seed) O UNA MultiPolygon: la union di
    una catena di pezzi separati dal gap (non si toccano) è quasi sempre una
    MultiPolygon — vedi _poly_to_points_list. In tal caso l'NFP viene
    calcolato separatamente contro CIASCUNA componente disgiunta e i punti
    candidati risultanti vengono uniti: un punto di contatto contro
    QUALSIASI pezzo della catena è un candidato valido, la non-collisione
    con TUTTI gli altri pezzi resta comunque verificata a valle in
    _scan_2d_for_best (che controlla sempre contro `a` per intero).

    Risultato cachato per firma geometrica (stazionario, orbitante, gap):
    la stessa coppia di forme — molto comune quando ci sono più copie
    identiche di un pezzo, come già sfruttato dalla cache NFP di
    Core/DeepNestEngine.py — non viene ricalcolata.
    """
    a_parts = _poly_to_points_list(a)
    if not a_parts:
        return []
    if b.geom_type != 'Polygon':
        # Difensivo: il pezzo orbitante deve essere un contorno singolo. Se
        # per qualche motivo (rotazione + pulizia geometrica di un contorno
        # già degenere) risultasse una MultiPolygon, si usa la componente
        # di area maggiore invece di far fallire la ricerca dell'incastro.
        b_parts = [g for g in getattr(b, 'geoms', []) if not g.is_empty]
        if not b_parts:
            return []
        b = max(b_parts, key=lambda g: g.area)
    b_pts = _poly_to_points(b)

    # Firma arrotondata a 0.01 mm: forme geometricamente identiche (anche se
    # provenienti da istanze diverse, es. N copie dello stesso pezzo, o da
    # una catena con lo stesso set di componenti) condividono la stessa
    # voce di cache. Ordinata perché l'ordine delle componenti di una
    # MultiPolygon non è geometricamente significativo.
    stat_sig = tuple(sorted(
        tuple((round(x, 2), round(y, 2)) for x, y in pts) for pts in a_parts
    ))
    mov_sig = tuple((round(x, 2), round(y, 2)) for x, y in b_pts)
    cache_key = ('nfp', stat_sig, mov_sig, round(float(gap), 3))
    cached = _CACHE.get(cache_key)
    if cached is not None:
        return cached

    rings = []
    for a_pts in a_parts:
        stat_expanded = _offset_points(a_pts, gap) if gap > 1e-9 else [a_pts]
        for st in stat_expanded:
            rings.extend(_nfp_points(st, b_pts))

    candidates = []
    seen = set()
    for ring in rings:
        n = len(ring)
        if n < 2:
            continue
        for i in range(n):
            x0, y0 = ring[i]
            x1, y1 = ring[(i + 1) % n]
            for t in (0.0, 0.25, 0.5, 0.75):
                px = x0 + (x1 - x0) * t
                py = y0 + (y1 - y0) * t
                key = (round(px, 4), round(py, 4))
                if key in seen:
                    continue
                seen.add(key)
                candidates.append((px, py))

    _CACHE[cache_key] = candidates
    return candidates


# ── 1. Estrazione contorno reale + firma geometrica ────────────────────────

def _discretize_wire(wire, deflection=0.3):
    pts = []
    for edge in wire.Edges:
        try:
            for p in edge.discretize(Deflection=deflection):
                pts.append((p.x, p.y))
        except Exception:
            pass
    return pts


def _outer_face(part):
    faces = list(getattr(part.Shape, "Faces", []) or [])
    if not faces:
        return None
    return max(faces, key=lambda f: float(getattr(f, "Area", 0.0)))


def _part_signature(part, face=None):
    """Firma per riconoscere pezzi 'gemelli' (stessa forma, anche ruotata)."""
    face = face or _outer_face(part)
    if face is None:
        return None
    bb = face.BoundBox
    # ordina i due lati della bbox cosi' la firma non dipende dall'orientamento
    side_a, side_b = sorted([round(bb.XLength, 1), round(bb.YLength, 1)])
    perim = round(sum(e.Length for e in face.OuterWire.Edges), 1)
    area = round(face.Area, 1)
    return (area, side_a, side_b, perim)


def detect_pair_candidate(part):
    """
    Rileva una sagoma concava candidata al pair-interlock.

    PERFORMANCE: il risultato e la polygonizzazione della sagoma vengono
    memorizzati per la durata del nesting. Questa funzione puo' essere
    chiamata piu' volte per lo stesso pezzo durante la preparazione; evitare
    di ridiscretizzare ogni volta il DXF riduce molto il costo iniziale.

    Il vecchio test usava solo ``area / area_bbox < 0.80``: era troppo
    restrittivo e scartava molte forme realmente incastrabili (in particolare
    forme diagonali o con una concavita
    stretta). Qui usiamo la concavita reale rispetto al convex-hull.
    Questa funzione e' usata SOLO dal percorso Bottom-Left.
    """
    try:
        # Firma leggera della Shape: se il documento sostituisce la geometria
        # mantenendo lo stesso Name, la cache viene invalidata.
        try:
            bb = part.Shape.BoundBox
            fp = (round(bb.XLength, 3), round(bb.YLength, 3),
                  round(bb.ZLength, 3), round(getattr(part.Shape, "Volume", 0.0), 3))
        except Exception:
            fp = None
        cache_key = ('pairinfo', getattr(part, 'Name', id(part)), fp)
        cached = _CACHE.get(cache_key)
        if cached is not None:
            return cached

        face = _outer_face(part)
        if face is None:
            result = {"is_pair_ok": False, "is_crescent": False}
            _CACHE[cache_key] = result
            return result

        poly_key = ('partpoly', getattr(part, 'Name', id(part)), fp)
        poly = _CACHE.get(poly_key)
        if poly is None:
            poly = _polygon_from_part(part)
            if poly is not None:
                _CACHE[poly_key] = poly
        if poly is None or poly.is_empty:
            result = {"is_pair_ok": False, "is_crescent": False}
            _CACHE[cache_key] = result
            return result

        hull_area = float(poly.convex_hull.area)
        poly_area = float(poly.area)
        concavity = (poly_area / hull_area) if hull_area > 1e-9 else 1.0

        # < 0.97 significa che esiste una concavita' reale.
        # "is_crescent" e' invece volutamente piu' restrittivo: la
        # mezzaluna e' il pezzo che INNESCA l'interlock; il partner puo'
        # essere anche convesso.
        ok = bool(concavity < 0.97)
        is_crescent = bool(
            concavity < 0.72 and
            len(getattr(face, "Wires", [])) <= 1
        )
        result = {
            "is_crescent": is_crescent,
            "is_pair_ok": ok,
            "ratio": concavity,
            "sig": _part_signature(part, face),
        }
        _CACHE[cache_key] = result
        return result
    except Exception:
        return {"is_crescent": False, "is_pair_ok": False}


def _polygon_from_part(part, deflection=0.3):
    face = _outer_face(part)
    if face is None:
        return None
    pts = _discretize_wire(face.OuterWire, deflection)
    if len(pts) < 3:
        return None
    poly = Polygon(pts)
    if not poly.is_valid:
        poly = poly.buffer(0)
    return poly


def _normalize(poly):
    minx, miny, _, _ = poly.bounds
    return _shp_translate(poly, xoff=-minx, yoff=-miny)


def _bbox_wh(poly):
    minx, miny, maxx, maxy = poly.bounds
    return (maxx - minx), (maxy - miny)


# ── 2. Ricerca traslazione lungo un asse (binary search su distanza reale) ─

def _search_offset(poly_a, poly_b, gap, axis='x', steps=40):
    minxa, minya, maxxa, maxya = poly_a.bounds
    minxb, minyb, maxxb, maxyb = poly_b.bounds
    wb, hb = maxxb - minxb, maxyb - minyb

    far_shift = ((maxxa - minxb) + wb) if axis == 'x' else ((maxya - minyb) + hb)

    def place(d):
        if axis == 'x':
            return _shp_translate(poly_b, xoff=far_shift - d)
        return _shp_translate(poly_b, yoff=far_shift - d)

    lo, hi = 0.0, far_shift
    best = place(lo)
    if poly_a.distance(best) < gap:
        return best

    for _ in range(steps):
        mid = (lo + hi) / 2.0
        cand = place(mid)
        if poly_a.distance(cand) < gap:
            hi = mid
        else:
            lo = mid
            best = cand
    return best


# ── 3. Candidati di rotazione (SOLO rotazione, niente mirror) ──────────────

_ROT_CANDIDATES = (0.0, 90.0, 180.0, 270.0)


def _valid_noncolliding(a, b, gap):
    """True se b non interseca a e mantiene almeno `gap` mm."""
    try:
        if a.intersects(b):
            return False
        return float(a.distance(b)) + 1e-7 >= float(gap)
    except Exception:
        return False


def _axis_shift_candidate(b, shift, axis, sign, far):
    if axis == 'x':
        return _shp_translate(b, xoff=sign * (far - shift))
    return _shp_translate(b, yoff=sign * (far - shift))


def _scan_axis_for_best(a, b, gap, axis, sign, samples=96):
    """Cerca *tutti* gli intervalli validi lungo un asse.

    La vecchia implementazione assumeva che la collisione fosse monotona:
    appena B entrava in contatto con A interrompeva la ricerca con binary
    search. Per una concavità questo è falso: entrando nella tasca possiamo
    passare da COLLISIONE -> CAVITÀ LIBERA -> COLLISIONE. Qui campioniamo
    l'intero intervallo e poi raffiniamo localmente i migliori punti.
    """
    wa, ha = _bbox_wh(a)
    wb, hb = _bbox_wh(b)
    far = (wa + wb + max(gap, 0.0)) if axis == 'x' else (ha + hb + max(gap, 0.0))
    if far <= 1e-9:
        return None

    samples = max(24, int(samples))
    best = None
    valid = []
    for i in range(samples + 1):
        d = far * i / samples
        cand = _axis_shift_candidate(b, d, axis, sign, far)
        if not _valid_noncolliding(a, cand, gap):
            continue
        try:
            u = a.union(cand)
            if u.is_empty:
                continue
            if not u.is_valid:
                u = u.buffer(0)
            if u.is_empty:
                continue
            w, h = _bbox_wh(u)
            area = w * h
            item = (area, d, cand, u, w, h)
            valid.append(item)
            if best is None or area < best[0]:
                best = item
        except Exception:
            continue

    if best is None:
        return None

    # Raffinamento deterministico attorno ai migliori campioni. Non assumiamo
    # monotonia nemmeno qui: raffiniamo i pochi minimi locali migliori.
    valid.sort(key=lambda t: t[0])
    seeds = valid[:min(4, len(valid))]
    step = far / samples
    for _, d0, _, _, _, _ in seeds:
        lo = max(0.0, d0 - step)
        hi = min(far, d0 + step)
        for _ in range(20):
            m1 = lo + (hi - lo) / 3.0
            m2 = hi - (hi - lo) / 3.0
            c1 = _axis_shift_candidate(b, m1, axis, sign, far)
            c2 = _axis_shift_candidate(b, m2, axis, sign, far)
            ok1 = _valid_noncolliding(a, c1, gap)
            ok2 = _valid_noncolliding(a, c2, gap)
            vals = []
            for d, c, ok in ((m1, c1, ok1), (m2, c2, ok2)):
                if not ok:
                    continue
                try:
                    u = a.union(c)
                    if not u.is_valid:
                        u = u.buffer(0)
                    if u.is_empty:
                        continue
                    w, h = _bbox_wh(u)
                    vals.append((w * h, d, c, u, w, h))
                except Exception:
                    pass
            if vals:
                cand_best = min(vals, key=lambda t: t[0])
                if best is None or cand_best[0] < best[0]:
                    best = cand_best
                # Mantieni entrambe le metà: per un minimo locale stretto
                # vogliamo conservare la regione che ha almeno un punto valido.
                if ok1 and ok2:
                    if vals[0][0] <= vals[-1][0]:
                        hi = m2
                    else:
                        lo = m1
                elif ok1:
                    hi = m2
                elif ok2:
                    lo = m1
                else:
                    break
            else:
                break

    return best


def _scan_2d_for_best_grid_fallback(a, b, gap, coarse=25, refine_radius=1):
    """Ricerca 2D della miglior traslazione non collidente — GRIGLIA CAMPIONATA.

    STORICO: questa era l'implementazione principale di _scan_2d_for_best.
    Da questa versione è stata sostituita da una ricerca esatta basata sul
    No-Fit-Polygon (vedi la nuova _scan_2d_for_best sotto), che usa questa
    funzione SOLO come fallback difensivo quando pyclipper non è disponibile
    o quando l'NFP non produce candidati validi (caso limite/errore Clipper):
    meglio un incastro approssimato che nessun incastro.

    Un vero incastro testa-coda non è necessariamente ottenibile traslando B
    solo lungo X oppure solo lungo Y. La versione precedente perdeva proprio
    queste configurazioni. Cerchiamo quindi l'intero rettangolo di traslazioni
    in cui le bbox possono sovrapporsi, poi raffiniamo i migliori punti.
    """
    wa, ha = _bbox_wh(a)
    wb, hb = _bbox_wh(b)
    if min(wa, ha, wb, hb) <= 0:
        return None

    # Bbox di A = [0,wa]×[0,ha]; per avere una qualunque interazione utile,
    # l'offset di B può andare da -wb a +wa (idem su Y).
    xlo, xhi = -wb, wa
    ylo, yhi = -hb, ha
    nx = max(17, int(coarse))
    ny = max(17, int(coarse))
    best = None
    candidates = []

    def evaluate(dx, dy):
        bpos = _shp_translate(b, xoff=dx, yoff=dy)
        if not _valid_noncolliding(a, bpos, gap):
            return None
        try:
            u = a.union(bpos)
            if u.is_empty:
                return None
            if not u.is_valid:
                u = u.buffer(0)
            if u.is_empty:
                return None
            w, h = _bbox_wh(u)
            return (w * h, dx, dy, bpos, u, w, h)
        except Exception:
            return None

    for ix in range(nx + 1):
        dx = xlo + (xhi - xlo) * ix / nx
        for iy in range(ny + 1):
            dy = ylo + (yhi - ylo) * iy / ny
            hit = evaluate(dx, dy)
            if hit is not None:
                candidates.append(hit)
                if best is None or hit[0] < best[0]:
                    best = hit

    if best is None:
        return None

    # Raffina i migliori minimi locali su una griglia molto più stretta. Non
    # facciamo una ricerca ternaria perché l'ingombro rispetto a dx/dy non è
    # unimodale in presenza di più tasche/concavità.
    candidates.sort(key=lambda t: t[0])
    coarse_dx = (xhi - xlo) / nx
    coarse_dy = (yhi - ylo) / ny
    for seed in candidates[:min(12, len(candidates))]:
        _, dx0, dy0, _, _, _, _ = seed
        rx = coarse_dx * max(1, refine_radius)
        ry = coarse_dy * max(1, refine_radius)
        for ix in range(-6, 7):
            dx = dx0 + rx * ix / 6.0
            if dx < xlo or dx > xhi:
                continue
            for iy in range(-6, 7):
                dy = dy0 + ry * iy / 6.0
                if dy < ylo or dy > yhi:
                    continue
                hit = evaluate(dx, dy)
                if hit is not None and (best is None or hit[0] < best[0] - 1e-7):
                    best = hit

    return best


def _scan_2d_for_best(a, b, gap, coarse=25, refine_radius=1):
    """Ricerca 2D della miglior traslazione non collidente — NFP ESATTO.

    FIX (bug del pezzo a T): la vecchia implementazione (ora rinominata
    _scan_2d_for_best_grid_fallback) campionava una griglia uniforme
    17x17-25x25 sull'intero rettangolo di traslazioni possibili. Essendo
    una griglia, poteva MANCARE l'incastro ottimale vero quando questo
    cadeva fra due punti campionati — in particolare su tacche/tab stretti,
    dove la fascia di traslazioni valide che realizza il contatto più
    profondo è sottile e può non intersecare nessuna riga/colonna della
    griglia, oppure venire campionata solo di striscio, con un ingombro
    finale peggiore del vero ottimo.

    ORA i candidati vengono generati dal bordo del No-Fit-Polygon esatto
    (somma di Minkowski via pyclipper.MinkowskiSum — la stessa tecnica del
    componente C++ nativo di DeepNest, già usata in Core/DeepNestEngine.py
    per il metodo "DeepNest"). Il bordo dell'NFP contiene per costruzione
    TUTTI i punti di contatto validi fra A e B, comprese le concavità come
    il tab del pezzo a T: non è una griglia che può "saltare" la tasca, è
    la geometria esatta del problema. L'obiettivo di scoring resta
    identico a prima (minimizzare l'area della bbox della union): cambia
    solo l'insieme di candidati da valutare, che ora è esatto invece che
    campionato — e tipicamente anche più piccolo (decine/poche centinaia
    di punti legati al contorno, invece di centinaia di punti su tutto il
    piano), quindi più veloce oltre che più preciso. La cache NFP per
    firma geometrica (vedi _nfp_candidate_translations) fa sì che coppie
    di forme già viste (comune con pezzi ripetuti) non vengano ricalcolate.

    Ricade sulla vecchia scansione a griglia SOLO come rete di sicurezza
    (pyclipper assente, o nessun candidato NFP prodotto per un motivo
    geometrico imprevisto): il nesting non deve mai bloccarsi per questo.
    """
    wa, ha = _bbox_wh(a)
    wb, hb = _bbox_wh(b)
    if min(wa, ha, wb, hb) <= 0:
        return None

    if not PYCLIPPER_AVAILABLE:
        return _scan_2d_for_best_grid_fallback(a, b, gap, coarse, refine_radius)

    candidates = _nfp_candidate_translations(a, b, gap)
    if not candidates:
        # Rete di sicurezza: NFP non disponibile per questa coppia (es.
        # geometria degenere che manda in errore Clipper) — non rinunciare
        # all'incastro, usa la vecchia ricerca a griglia.
        return _scan_2d_for_best_grid_fallback(a, b, gap, coarse, refine_radius)

    def _valid_with_tol(cand):
        # Tolleranza NFP_EPS invece di quella "rigorosa" di
        # _valid_noncolliding: vedi il commento su _NFP_EPS in testa al
        # modulo. Il rifiuto con tolleranza stretta scarterebbe candidati
        # geometricamente corretti solo per la quantizzazione Clipper.
        try:
            if a.intersects(cand):
                return False
            return float(a.distance(cand)) + _NFP_EPS >= float(gap)
        except Exception:
            return False

    best = None
    scored = []
    for dx, dy in candidates:
        _pump_gui_events()
        if _pair_budget_expired():
            break
        bpos = _shp_translate(b, xoff=dx, yoff=dy)
        if not _valid_with_tol(bpos):
            continue
        try:
            u = a.union(bpos)
            if u.is_empty:
                continue
            if not u.is_valid:
                u = u.buffer(0)
            if u.is_empty:
                continue
            w, h = _bbox_wh(u)
            area = w * h
        except Exception:
            continue
        item = (area, dx, dy, bpos, u, w, h)
        scored.append(item)
        if best is None or area < best[0]:
            best = item

    if best is None:
        return _scan_2d_for_best_grid_fallback(a, b, gap, coarse, refine_radius)

    # Micro-raffinamento locale (sub-millimetrico) attorno ai migliori
    # candidati NFP: compensa la quantizzazione a 0.1 micron di Clipper e
    # l'arrotondamento a 4 decimali usato per deduplicare i punti dell'NFP
    # in _nfp_candidate_translations. Non è un raffinamento su griglia
    # ampia come nel vecchio fallback: qui si parte già da un punto
    # praticamente ottimale, quindi bastano pochi micro-passi.
    scored.sort(key=lambda t: t[0])
    for _, dx0, dy0, _, _, _, _ in scored[:min(6, len(scored))]:
        for ddx in (-0.05, -0.02, 0.0, 0.02, 0.05):
            for ddy in (-0.05, -0.02, 0.0, 0.02, 0.05):
                if ddx == 0.0 and ddy == 0.0:
                    continue
                dx, dy = dx0 + ddx, dy0 + ddy
                bpos = _shp_translate(b, xoff=dx, yoff=dy)
                if not _valid_with_tol(bpos):
                    continue
                try:
                    u = a.union(bpos)
                    if not u.is_valid:
                        u = u.buffer(0)
                    if u.is_empty:
                        continue
                    w, h = _bbox_wh(u)
                    area = w * h
                except Exception:
                    continue
                if area < best[0] - 1e-9:
                    best = (area, dx, dy, bpos, u, w, h)

    return best


def _score_union(union, base_area):
    w, h = _bbox_wh(union)
    area = w * h
    saving = 1.0 - area / max(base_area, 1e-9)
    return area, saving, w, h


def _best_layout_for_pair(poly_a_single, poly_b_single, gap, extra_angles=()):
    """Trova il miglior vero incastro A+B su tutto il percorso di traslazione.

    Importante: una concavità può richiedere che B attraversi una prima zona di
    collisione teorica e poi torni in una zona libera della tasca; quindi non
    usiamo più una binary-search monotona. Proviamo 0/90/180/270 + gli angoli
    extra e cerchiamo il minimo ingombro reale della UNION.
    """
    a = _normalize(poly_a_single)
    wa, ha = _bbox_wh(a)
    b0 = poly_b_single
    bnorm0 = _normalize(b0)
    separate_area = max(wa * ha + _bbox_wh(bnorm0)[0] * _bbox_wh(bnorm0)[1], 1e-9)

    angles = sorted(set(_ROT_CANDIDATES) | {float(x) for x in (extra_angles or [])})
    best = None
    for ang in angles:
        # FIX (budget non rispettato): _scan_2d_for_best controlla il budget
        # SOLO dentro il proprio loop sui candidati NFP già generati, ma la
        # generazione stessa (Minkowski sum via pyclipper, costosa su
        # poligoni con centinaia/migliaia di vertici — es. contorni con
        # molti archi) veniva ripetuta per OGNI angolo extra senza mai
        # controllare se il budget di 12s fosse già scaduto. Con molti
        # `extra_angles` (suggeriti per pezzi concavi/ad arco) questo poteva
        # da solo costare minuti per una singola coppia. Ora si esce dal
        # loop angoli non appena il budget scade, tenendo il miglior
        # risultato trovato finora (comportamento identico a prima quando
        # il budget non scade, come nella stragrande maggioranza dei casi).
        _pump_gui_events()
        if _pair_budget_expired():
            break
        try:
            b_rot = _shp_rotate(b0, ang, origin='centroid') if abs(ang) > 1e-9 else b0
            b = _normalize(b_rot)
            hit = _scan_2d_for_best(a, b, gap)
            if hit is None:
                continue
            area, saving, w, h = hit[0], 1.0 - hit[0] / separate_area, hit[5], hit[6]
            if best is None or area < best['area'] - 1e-7:
                best = {
                    'angle': ang, 'axis': '2d', 'sign': 0,
                    'area': area, 'saving': saving,
                    'w': w, 'h': h,
                    'poly_a': a, 'poly_b': hit[3],
                    'union': hit[4],
                    'single_area': separate_area,
                }
        except Exception:
            continue

    if best is None or best.get('saving', 0.0) < 0.02:
        return None
    return best


# ── 4. Punto di aggancio nel BLF — stesso contratto di try_crescent_nesting ─

def _best_append_to_chain(chain_poly, poly_b_single, gap, extra_angles=()):
    """Inserisce B nella migliore tasca disponibile della catena.

    La ricerca è la stessa del seed, ma con la UNION della catena come host.
    Questo è il punto che consente il vero head-to-tail N-pezzi: il candidato
    può entrare in una concavità profonda anche quando attraversa un primo
    contatto teorico lungo l'asse.
    """
    if chain_poly is None or poly_b_single is None:
        return None

    a = chain_poly
    base_w, base_h = _bbox_wh(a)
    bw0, bh0 = _bbox_wh(_normalize(poly_b_single))
    separate_area = max(base_w * base_h + bw0 * bh0, 1e-9)
    angles = sorted(set(_ROT_CANDIDATES) | {float(x) for x in (extra_angles or [])})
    best = None

    for ang in angles:
        # Stesso fix di _best_layout_for_pair: non aspettare di essere già
        # dentro _scan_2d_for_best per accorgersi che il budget è scaduto.
        _pump_gui_events()
        if _pair_budget_expired():
            break
        try:
            b_rot = (_shp_rotate(poly_b_single, ang, origin='centroid')
                     if abs(ang) > 1e-9 else poly_b_single)
            b = _normalize(b_rot)
            hit = _scan_2d_for_best(a, b, gap)
            if hit is None:
                continue
            area, saving, w, h = hit[0], 1.0 - hit[0] / separate_area, hit[5], hit[6]
            if (best is None or area < best['area'] - 1e-7 or
                    (abs(area - best['area']) <= 1e-7 and saving > best['saving'])):
                best = {
                    'angle': ang,
                    'axis': '2d',
                    'sign': 0,
                    'area': area,
                    'saving': saving,
                    'w': w,
                    'h': h,
                    'poly_b': hit[3],
                    'union': hit[4],
                }
        except Exception:
            continue

    return best


def _normalize_layout_polys(items):
    """Normalizza una lista di poligoni mantenendo gli stessi offset relativi."""
    if not items:
        return items
    minx = min(poly.bounds[0] for _, poly, _ in items)
    miny = min(poly.bounds[1] for _, poly, _ in items)
    if abs(minx) < 1e-9 and abs(miny) < 1e-9:
        return items
    return [(part, _shp_translate(poly, xoff=-minx, yoff=-miny), angle)
            for part, poly, angle in items]


def try_pair_interlock(engine, parts, sheets, col_offset_x=0.0, gap=None):
    """Costruisce una catena N pezzi testa-coda per il Bottom-to-Left.

    Contratto di ritorno:
      (n_placed, leftover_parts, w_col, best_angle)

    La prima coppia viene scelta globalmente come nella v2. Dopo il seed,
    pero', i candidati successivi vengono valutati contro la UNION dell'intera
    catena gia' costruita. La catena viene chiusa solo quando nessun altro
    pezzo puo' essere aggiunto o quando supera l'area utile del foglio.
    DeepNest e gli altri percorsi non vengono toccati.
    """
    if not SHAPELY_AVAILABLE or len(parts) < 2:
        return 0, list(parts), 0.0, 0

    global _PAIR_DEADLINE
    _PAIR_DEADLINE = time.monotonic() + _PAIR_BUDGET_SEC

    # Gap effettivo globale: se il chiamante lo passa, ha precedenza assoluta.
    # In caso contrario leggiamo sempre il valore corrente dell'engine.
    # Non usare valori hard-coded: il Gap pezzi della UI deve incidere sia
    # sulla ricerca geometrica sia sul piazzamento finale.
    g = float(gap if gap is not None else getattr(engine, 'gap_between', 2.0) or 0.0)
    if g < 0.0:
        g = 0.0
    try:
        FreeCAD.Console.PrintMessage(
            f"  [PAIR-INTERLOCK] gap richiesto={g:.3f} mm | candidati={len(parts)}\n"
        )
    except Exception:
        pass
    # FIX (angoli suggeriti globali → per-coppia): `engine.rotation_angles`
    # è ora SOLO la base comune (0/90/180/270 [+45/135 manuale]); i
    # `SuggestedAngles` per-pezzo (mezzelune/T/archi) non vengono più fusi
    # lì dentro (vedi NestingEngine._angles_for). Per il pair-interlock,
    # che valuta esplicitamente DUE pezzi alla volta, l'insieme di angoli
    # corretto da provare per quella coppia è l'unione dei loro rispettivi
    # angoli propri — calcolata più sotto per ogni coppia/append, non una
    # lista fissa calcolata una volta sola qui.
    def _angles_for_parts(*ps):
        merged = set(getattr(engine, 'rotation_angles', []) or [])
        for q in ps:
            merged |= set(engine._angles_for(q))
        return tuple(sorted(merged))

    candidates = []
    for p in parts:
        info = detect_pair_candidate(p)
        # Il partner puo' essere anche convesso. Non limitiamo quindi la lista
        # ai soli pezzi concavi: il test NFP reale decide se l'incastro esiste.
        try:
            w, h = engine._bbox(p, 0)
            try:
                bb = p.Shape.BoundBox
                fp = (round(bb.XLength, 3), round(bb.YLength, 3),
                      round(bb.ZLength, 3), round(getattr(p.Shape, "Volume", 0.0), 3))
            except Exception:
                fp = None
            poly = _CACHE.get(('partpoly', getattr(p, 'Name', id(p)), fp))
            if poly is None:
                poly = _polygon_from_part(p)
                if poly is not None:
                    _CACHE[('partpoly', getattr(p, 'Name', id(p)), fp)] = poly
            if poly is None:
                continue
            candidates.append((p, info, float(w or 0), float(h or 0), poly))
        except Exception:
            pass

    crescent_count = sum(1 for _, info, _, _, _ in candidates
                         if info.get('is_crescent'))
    # FIX T/L: il fast-path precedente usava SOLO le mezzelune come seed.
    # Questo faceva sparire dal pair-interlock le vere sagome concave a T/L:
    # erano riconosciute da is_pair_ok, ma non potevano mai avviare la ricerca.
    # Manteniamo la mezzaluna come categoria prioritaria, ma consentiamo anche
    # le altre concavita' reali come seed. Il numero di coppie resta limitato
    # dal budget/max_tests, quindi non trasformiamo il BLF in un O(N^2) completo.
    interlock_seed_entries = [
        c for c in candidates
        if c[1].get('is_pair_ok') or c[1].get('is_crescent')
    ]
    seed_count = len(interlock_seed_entries)

    if len(candidates) < 2 or seed_count == 0:
        try:
            FreeCAD.Console.PrintMessage(
                f"  [PAIR-INTERLOCK] sagome={len(candidates)} | "
                f"mezzelune={crescent_count} | concave-seed={seed_count} "
                f"— nessuna coppia da provare\n"
            )
        except Exception:
            pass
        return 0, list(parts), 0.0, 0

    try:
        FreeCAD.Console.PrintMessage(
            f"  [PAIR-INTERLOCK] sagome={len(candidates)} | "
            f"mezzelune={crescent_count} | concave-seed={seed_count} "
            f"— partner convessi/concavi ammessi; geometria reale\n"
        )
    except Exception:
        pass

    candidates.sort(key=lambda x: x[2] * x[3], reverse=True)

    # ── 1) SEED: migliore coppia globale ──────────────────────────────────
    tested = 0
    # NON filtrare più le coppie in base a ±15% sulle dimensioni.
    #
    # BUG reale della versione precedente:
    # una mezzaluna larga ~960×360 mm e un pezzo concavo/T ~983×600 mm
    # sono perfettamente candidati all'incastro mostrato in UI, ma il filtro
    # confrontava separatamente larghezza e altezza e scartava la coppia
    # perché |360-600|/600 = 40%. L'incastro reale NON richiede affatto che
    # le BBOX abbiano la stessa altezza: una sagoma può entrare nella
    # concavità dell'altra proprio quando le BBOX si sovrappongono.
    #
    # La geometria reale (NFP + controllo di collisione) è già il filtro
    # corretto. Manteniamo comunque un limite globale per evitare O(N²)
    # incontrollato con lotti enormi.
    # PERFORMANCE: il pair-interlock e' un acceleratore specializzato per le
    # mezzelune, non un secondo nesting completo. Con lotti grandi il vecchio
    # scan poteva rivalutare centinaia di coppie molto costose. Manteniamo tutte
    # le mezzelune, ma limitiamo i partner a un insieme geometrico plausibile e
    # a un massimo fisso di test per questa passata.
    crescent_entries = [c for c in candidates if c[1].get('is_crescent')]
    seed_entries = [c for c in candidates
                    if c[1].get('is_pair_ok') or c[1].get('is_crescent')]
    nonseed_entries = [c for c in candidates
                       if not (c[1].get('is_pair_ok') or c[1].get('is_crescent'))]
    # Partner pool: prima i pezzi concavi/interlockabili, poi i convessi.
    # Cosi' T/L <-> T/L e T/L <-> pezzo convesso vengono trovati presto.
    partner_pool = seed_entries + nonseed_entries
    # Budget invariato come ordine di grandezza: con piu' seed non esplodiamo.
    max_tests = min(12, max(6, len(seed_entries) * 3))
    best_pair = None
    for i, (a_part, _ai, aw, ah, poly_a) in enumerate(seed_entries):
        _pump_gui_events()
        if _pair_budget_expired():
            break
        # Il seed puo' essere una mezzaluna oppure una vera sagoma concava
        # (T/L, dogbone, ecc.). Il partner viene scelto dal pool ordinato
        # per area. Questo evita di testare due volte A+B/B+A.
        if not (_ai.get('is_pair_ok') or _ai.get('is_crescent')):
            continue
        awf, ahf = float(aw or 0.0), float(ah or 0.0)
        ranked_partners = []
        for b_part, _bi, bw, bh, poly_b in partner_pool:
            if b_part is a_part:
                continue
            bwf, bhf = float(bw or 0.0), float(bh or 0.0)
            # Punteggio economico: favorisce sagome con almeno una dimensione
            # simile alla mezzaluna. Non e' un filtro di compatibilita': serve
            # solo a mettere i candidati promettenti davanti agli altri.
            short_a, long_a = sorted((awf, ahf))
            short_b, long_b = sorted((bwf, bhf))
            score = abs(short_a - short_b) / max(short_a, short_b, 1e-9) + \
                    abs(long_a - long_b) / max(long_a, long_b, 1e-9)
            ranked_partners.append((score, b_part, _bi, bw, bh, poly_b))
        ranked_partners.sort(key=lambda x: x[0])
        for _, b_part, _bi, bw, bh, poly_b in ranked_partners[:8]:
            _pump_gui_events()
            if _pair_budget_expired():
                break
            # Il seed deve contenere almeno una sagoma realmente
            # interlockabile (concava); il partner puo' essere qualunque
            # sagoma. Questo riabilita esplicitamente T/L.
            if not (_ai.get('is_pair_ok') or _ai.get('is_crescent')):
                continue
            tested += 1
            if tested > max_tests:
                break
            # Per due pezzi il requisito reale è il massimo dei due gap.
            # Questo rende coerenti Gap globale e CustomGap del pezzo.
            pair_gap = max(g,
                           float(engine._gap_for(a_part) or 0.0),
                           float(engine._gap_for(b_part) or 0.0))
            layout = _best_layout_for_pair(poly_a, poly_b, pair_gap,
                                            extra_angles=_angles_for_parts(a_part, b_part))
            if layout is None:
                continue
            if best_pair is None or layout['saving'] > best_pair[2]['saving']:
                best_pair = (a_part, b_part, layout)
        if tested > max_tests:
            break

    if best_pair is None:
        try:
            FreeCAD.Console.PrintMessage(
                f"  [PAIR-INTERLOCK] budget {_PAIR_BUDGET_SEC:.1f}s — ricerca abbreviata se necessario\n" if _pair_budget_expired() else ""
            )
            FreeCAD.Console.PrintMessage(
                f"  [PAIR-INTERLOCK] nessun incastro reale trovato "
                f"dopo {tested} coppie\n"
            )
        except Exception:
            pass
        return 0, list(parts), 0.0, 0

    a_part, b_part, seed = best_pair
    try:
        FreeCAD.Console.PrintMessage(
            f"  [PAIR-INTERLOCK] seed scelto: {a_part.Label} + {b_part.Label} "
            f"| saving={seed['saving']*100:.1f}% | bbox={seed['w']:.1f}×{seed['h']:.1f} "
            f"| ang={seed['angle']:.1f}°\n"
        )
    except Exception:
        pass
    chain_items = [
        (a_part, seed['poly_a'], 0.0),
        (b_part, seed['poly_b'], seed['angle']),
    ]
    chain_items = _normalize_layout_polys(chain_items)
    # FIX: il calcolo di chain_poly da chain_items[0][1].exterior.coords è
    # stato rimosso — il risultato veniva comunque scartato subito dopo
    # (sovrascritto dalla union sulla riga seguente) e falliva con
    # AttributeError quando il poligono normalizzato risultava una
    # MultiPolygon invece di una Polygon semplice, interrompendo l'intero
    # tentativo di incastro a mezzaluna/puzzle.
    # Riusa la union gia' calcolata, traslandola con lo stesso offset di
    # normalizzazione applicato ai poligoni dei pezzi.
    chain_poly = seed['poly_a'].union(seed['poly_b'])
    if not chain_poly.is_valid:
        chain_poly = chain_poly.buffer(0)
    minx, miny, _, _ = chain_poly.bounds
    chain_poly = _shp_translate(chain_poly, xoff=-minx, yoff=-miny)

    # Le coordinate dei primi pezzi devono seguire esattamente la stessa
    # normalizzazione della union.
    chain_items = _normalize_layout_polys(chain_items)

    used = {a_part, b_part}
    # La compatibilità del terzo pezzo va confrontata con il SEED, non con
    # la bbox crescente della catena. Il vecchio filtro faceva fermare una
    # catena di copie identiche quando la bbox diventava 2x/3x più grande.
    seed_sw, seed_sh = engine._bbox(a_part, 0)
    seed_short, seed_long = sorted([float(seed_sw or 0.0), float(seed_sh or 0.0)])
    remaining = [p for p in parts if p not in used]
    best_angle = seed['angle']
    max_chain_steps = min(len(parts), 32)

    # ── 2) APPEND: costruisce davvero la catena N ─────────────────────────
    for _step in range(2, max_chain_steps):
        cw, ch = _bbox_wh(chain_poly)
        if cw > engine.sw - 2 * engine.border_margin + 1e-6:
            break
        if ch > engine.sh - 2 * engine.border_margin + 1e-6:
            break

        best_next = None
        # Nei lotti grandi il tentativo di appendere ogni pezzo alla catena
        # trasformava il pair-interlock in un secondo O(N^2). Proviamo prima
        # i candidati piu' promettenti per dimensione, senza escludere le
        # mezzelune gia' individuate.
        _ranked_remaining = sorted(remaining, key=lambda p: abs(
            (float(engine._bbox(p, 0)[0] or 0.0) * float(engine._bbox(p, 0)[1] or 0.0)) -
            (float(cw) * float(ch))
        ))[:8]
        for p in _ranked_remaining:
            try:
                bw, bh = engine._bbox(p, 0)
                if not bw or not bh:
                    continue
                # Nessun filtro dimensionale rigido: una mezzaluna puo'
                # incastrarsi in una sagoma molto piu' alta/larga. La geometria
                # reale/NFP decide la compatibilita'.
                poly_b = _polygon_from_part(p)
                chain_gap = max(g,
                                *(float(engine._gap_for(q) or 0.0)
                                  for q, _, _ in chain_items),
                                float(engine._gap_for(p) or 0.0))
                chain_extra_angles = _angles_for_parts(
                    p, *(q for q, _, _ in chain_items))
                layout = _best_append_to_chain(chain_poly, poly_b, chain_gap,
                                                extra_angles=chain_extra_angles)
                if layout is None:
                    continue
                append_base = max(cw * ch + bw * bh, 1e-9)
                append_saving = 1.0 - layout['area'] / append_base
                if append_saving < 0.02:
                    continue

                uw, uh = layout['w'], layout['h']
                if (uw > engine.sw - 2 * engine.border_margin + 1e-6 or
                        uh > engine.sh - 2 * engine.border_margin + 1e-6):
                    continue

                if (best_next is None or
                        layout['area'] < best_next[1]['area']):
                    best_next = (p, layout)
            except Exception:
                continue

        if best_next is None:
            break

        p, layout = best_next
        # Il nuovo poligono e la union sono nello stesso riferimento della
        # catena corrente. Ora normalizziamo tutto il gruppo una sola volta.
        new_items = chain_items + [(p, layout['poly_b'], layout['angle'])]
        new_items = _normalize_layout_polys(new_items)
        chain_items = new_items
        chain_poly = layout['union']
        minx, miny, _, _ = chain_poly.bounds
        chain_poly = _shp_translate(chain_poly, xoff=-minx, yoff=-miny)
        used.add(p)
        remaining = [q for q in remaining if q is not p]
        best_angle = layout['angle']

    try:
        _final_angles = _angles_for_parts(*(q for q, _, _ in chain_items))
        FreeCAD.Console.PrintMessage(
            f"  [PAIR-INTERLOCK] catena={len(chain_items)} pezzi | bbox={_bbox_wh(chain_poly)[0]:.1f}x{_bbox_wh(chain_poly)[1]:.1f} | angoli provati={sorted(set(_ROT_CANDIDATES) | set(_final_angles))} | ultimo angolo={best_angle:.1f}°\n"
        )
    except Exception:
        pass

    # ── 3) PIAZZAMENTO FISICO DELLA CATENA COMPLETA ──────────────────────
    if len(chain_items) < 2:
        return 0, list(parts), 0.0, 0

    sheet = sheets[0]
    x0 = sheet['x_off'] + engine.border_margin + col_offset_x
    y0 = sheet['y_off'] + engine.border_margin

    # Se la colonna proposta collide con pezzi gia' presenti sul foglio,
    # sposta l'intera catena verso destra quanto basta. Non la sovrappone mai.
    cw, ch = _bbox_wh(chain_poly)
    col_x = x0 - sheet['x_off'] - engine.border_margin
    max_x = engine.sw - 2 * engine.border_margin - cw
    if col_x > max_x + 1e-6:
        return 0, list(parts), 0.0, 0

    # Cerca il primo offset X libero per la catena, usando le bbox gia'
    # registrate. Il movimento e' solo orizzontale: la catena resta compatta.
    shift_x = 0.0
    existing = sheet.get('rects', []) or []
    for _ in range(256):
        collision = False
        for _part, poly, _angle in chain_items:
            px0, py0, px1, py1 = poly.bounds
            cx = x0 + (px0 + px1) / 2.0 + shift_x
            cy = y0 + (py0 + py1) / 2.0
            pw = px1 - px0
            ph = py1 - py0
            # Anche qui il gap configurato deve essere effettivo: non lasciare
            # che il fallback del singolo pezzo riporti accidentalmente il valore
            # predefinito quando l'utente ha impostato un gap globale maggiore.
            effective_place_gap = max(g, float(engine._gap_for(_part) or 0.0))
            if engine._collides(cx, cy, pw, ph, existing,
                                 gap=effective_place_gap):
                collision = True
                break
        if not collision:
            break
        shift_x += max(1.0, g)
        if col_x + shift_x + cw > max_x + 1e-6:
            return 0, list(parts), 0.0, 0
    else:
        return 0, list(parts), 0.0, 0

    for part, poly, angle in chain_items:
        minxb, minyb, maxxb, maxyb = poly.bounds
        cx = x0 + shift_x + (minxb + maxxb) / 2.0
        cy = y0 + (minyb + maxyb) / 2.0
        engine._place_part(part, cx, cy, angle, sheet.get('label'))
        pw, ph = engine._bbox(part, angle)
        if not pw or not ph:
            pw, ph = maxxb - minxb, maxyb - minyb
        effective_gap = max(g, float(engine._gap_for(part) or 0.0))
        sheet['rects'].append(
            (cx, cy, pw, ph, effective_gap)
        )

    placed_ids = {id(p) for p, _, _ in chain_items}
    leftover = [p for p in parts if id(p) not in placed_ids]
    return len(chain_items), leftover, cw, best_angle

