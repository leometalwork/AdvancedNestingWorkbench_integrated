# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
Core/DeepNestEngine.py
=======================
Algoritmo "DeepNest" per Advanced Nesting Workbench.

Porta in Python la tecnica usata dal progetto open-source DeepNest
(https://github.com/Jack000/Deepnest — svgnest.js + placementworker.js +
minkowski.cc):

  1. NFP (No-Fit-Polygon) calcolato con la SOMMA DI MINKOWSKI, la stessa
     tecnica del componente nativo C++ di DeepNest (minkowski.cc), qui
     realizzata con la libreria Clipper via `pyclipper`
     (stesso motore geometrico — Clipper — su cui è basato anche
     l'addon nativo di DeepNest).
  2. Algoritmo GENETICO (selezione, crossover, mutazione) che evolve
     l'ordine di inserimento dei pezzi e la rotazione scelta per
     ciascuno, esattamente come la classe GeneticAlgorithm di
     svgnest.js.
  3. Placement worker: per ogni individuo della popolazione, i pezzi
     vengono piazzati uno alla volta nella regione ammissibile
     (Inner-Fit-Polygon del foglio meno l'unione degli NFP con i pezzi
     già piazzati), scegliendo il punto più in basso-a-sinistra
     disponibile — stessa euristica "gravity" di placementworker.js.

Differenze rispetto al DeepNest originale (dichiarate esplicitamente):
  - Il contenitore è sempre un rettangolo (il foglio), quindi l'IFP
    contro il foglio è calcolato in forma chiusa (esatto per un
    contenitore rettangolare convesso) invece che con un secondo
    Minkowski sum: è più veloce e matematicamente equivalente.
  - Niente NFP con fori nei pezzi (i fori vengono ignorati ai fini
    del nesting, come già faceva l'algoritmo Bottom-to-Left storico
    del workbench).
  - Nessuna esecuzione multi-thread: la GA gira nel thread di FreeCAD,
    quindi popolazione/generazioni di default sono contenute per
    restare interattive.

Se `pyclipper` non è installato, il motore lo segnala e l'algoritmo
"DeepNest" nel menu Metodo NON è utilizzabile finché non viene
installato (dipendenza dichiarata in package.xml, vedi README.md).

Crediti e licenza:
  Questo modulo e' una reimplementazione in Python ispirata ai progetti open-source
  SVGnest e DeepNest (Jack Qiao e collaboratori), distribuiti con licenza MIT. Gli
  avvisi di copyright e i testi di licenza originali sono riportati in
  THIRD_PARTY_NOTICES.md. Copyright (c) 2026 Eric Leonardo Riccio per le parti originali,
  licenza MIT (vedi LICENSE).
"""
import math
import random
import time

from AdvancedNesting.Core.NestingErrors import NestingCancelled

try:
    import pyclipper
    PYCLIPPER_AVAILABLE = True
except ImportError:
    PYCLIPPER_AVAILABLE = False

class _BudgetExceeded(Exception):
    """Tetto di tempo superato durante il piazzamento di un individuo."""


CLIPPER_SCALE = 10000.0  # mm -> unità intere Clipper (0.1 micron di risoluzione)


def _to_clipper(points):
    return [(int(round(x * CLIPPER_SCALE)), int(round(y * CLIPPER_SCALE))) for x, y in points]


def _from_clipper(points):
    return [(x / CLIPPER_SCALE, y / CLIPPER_SCALE) for x, y in points]


def _polygon_bbox(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _polygon_area2(points):
    """Doppia area con segno (>0 = antiorario)."""
    a = 0.0
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return a


def _simplify_polygon(points, tol):
    """
    Semplifica un poligono CHIUSO con Ramer-Douglas-Peucker: nessun punto
    originale si allontana piu' di `tol` mm dal contorno semplificato.
    Mantiene l'orientamento e il sistema di riferimento (i vertici restano
    un sottoinsieme degli originali). Se il risultato fosse degenere (<3
    punti) restituisce il poligono originale.
    """
    n = len(points)
    if tol <= 0 or n <= 8:
        return points

    def dist(p, a, b):
        ax, ay = a
        bx, by = b
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        if L2 < 1e-18:
            return math.hypot(p[0] - ax, p[1] - ay)
        return abs(dx * (ay - p[1]) - dy * (ax - p[0])) / math.sqrt(L2)

    def rdp(chain):
        # iterativo, per catene lunghe
        keep = [False] * len(chain)
        keep[0] = keep[-1] = True
        stack = [(0, len(chain) - 1)]
        while stack:
            i0, i1 = stack.pop()
            a, b = chain[i0], chain[i1]
            dmax, imax = 0.0, -1
            for i in range(i0 + 1, i1):
                d = dist(chain[i], a, b)
                if d > dmax:
                    dmax, imax = d, i
            if imax >= 0 and dmax > tol:
                keep[imax] = True
                stack.append((i0, imax))
                stack.append((imax, i1))
        return [chain[i] for i in range(len(chain)) if keep[i]]

    # Punto di divisione: il piu' lontano dal primo vertice (cosi' le due
    # catene hanno estremi che appartengono sicuramente al contorno).
    p0 = points[0]
    k = max(range(n), key=lambda i: (points[i][0] - p0[0]) ** 2 + (points[i][1] - p0[1]) ** 2)
    if k == 0:
        return points
    c1 = rdp(points[:k + 1])
    c2 = rdp(points[k:] + [points[0]])
    out = c1[:-1] + c2[:-1]
    return out if len(out) >= 3 else points


def _discretize_count(edge, chord_tol, max_pts):
    """
    Numero di punti da usare per discretizzare `edge`.

    FIX PERFORMANCE (v16): la versione precedente applicava la stessa
    formula (lunghezza/chord_tol, fino a max_pts) a QUALSIASI edge,
    incluse le linee rette. Una retta ha curvatura zero: 2 punti (inizio
    e fine) la rappresentano in modo ESATTO, indipendentemente dalla sua
    lunghezza — punti aggiuntivi sono puro spreco. Solo gli edge
    effettivamente curvi (archi, cerchi, ellissi, spline) traggono
    beneficio dalla discretizzazione a passo fisso, perché serve ad
    approssimare la curvatura entro `chord_tol`.
    Per un pezzo con lati dritti lunghi (es. una L da lamiera, lati anche
    di 300-800mm) la formula vecchia produceva fino a max_pts=180 punti
    PER LATO SOLO PERCHÉ LUNGO, gonfiando il poligono da ~6 vertici reali
    a molte centinaia. La somma di Minkowski (NFP) e le operazioni
    booleane di Clipper scalano con il numero di vertici in ingresso:
    questo gonfiamento inutile è la causa principale di calcoli di
    minuti anche per pezzi semplicissimi (2 pezzi a L) nel motore
    DeepNest, del tutto indipendente dalla velocità del PC.
    """
    curve = getattr(edge, 'Curve', None)
    if curve is not None and curve.__class__.__name__ in ('Line', 'LineSegment'):
        return 2
    return max(2, min(int(edge.Length / chord_tol) + 1, max_pts))


def extract_outer_polygon(shape, angle_deg, chord_tol=1.5, max_pts=180):
    """
    Estrae il contorno esterno di una Part.Shape come lista di punti (x, y)
    nello STESSO sistema di riferimento usato da NestingEngine._bbox_outer:
    shape copiata, Placement azzerato, ruotata di angle_deg attorno a Z.

    Ritorna un poligono chiuso semplice (ultimo punto == primo, rimosso
    per convenzione: la lista NON ripete il primo punto in coda).
    """
    import FreeCAD
    from FreeCAD import Vector, Placement

    s = shape.copy()
    s.Placement = Placement()
    if angle_deg:
        s.rotate(Vector(0, 0, 0), Vector(0, 0, 1), angle_deg)

    # Sceglie il wire esterno: quello con bbox di area maggiore.
    wires = list(getattr(s, 'Wires', []) or [])
    outer_wire = None
    if len(wires) > 1:
        best_area = -1.0
        for w in wires:
            bb = w.BoundBox
            a = bb.XLength * bb.YLength
            if a > best_area:
                best_area, outer_wire = a, w
    elif len(wires) == 1:
        outer_wire = wires[0]

    pts = []
    if outer_wire is not None:
        for edge in outer_wire.OrderedEdges:
            n = _discretize_count(edge, chord_tol, max_pts)
            try:
                disc = edge.discretize(n)
            except Exception:
                disc = [edge.Vertexes[0].Point, edge.Vertexes[-1].Point]
            for v in disc:
                pts.append((v.x, v.y))
    else:
        # Fallback: usa tutti gli edge della shape (DXF con edge sciolti)
        for edge in s.Edges:
            n = _discretize_count(edge, chord_tol, max_pts)
            try:
                disc = edge.discretize(n)
            except Exception:
                disc = [edge.Vertexes[0].Point, edge.Vertexes[-1].Point]
            for v in disc:
                pts.append((v.x, v.y))

    # Ripulisce punti duplicati consecutivi
    cleaned = []
    for p in pts:
        if not cleaned or (abs(p[0] - cleaned[-1][0]) > 1e-6 or abs(p[1] - cleaned[-1][1]) > 1e-6):
            cleaned.append(p)
    if len(cleaned) > 1 and cleaned[0] == cleaned[-1]:
        cleaned.pop()

    if len(cleaned) < 3:
        # Degenerato: usa la bbox come poligono rettangolare
        bb = s.BoundBox
        cleaned = [(bb.XMin, bb.YMin), (bb.XMax, bb.YMin),
                   (bb.XMax, bb.YMax), (bb.XMin, bb.YMax)]

    # Orientamento antiorario (convenzione usata sotto per Minkowski sum)
    if _polygon_area2(cleaned) < 0:
        cleaned.reverse()

    return cleaned


class _Placed:
    __slots__ = ('poly', 'sheet', 'dx', 'dy', 'part_idx', 'angle')

    def __init__(self, poly, sheet, dx, dy, part_idx=None, angle=None):
        self.poly = poly   # poligono piazzato (coordinate assolute sul foglio)
        self.sheet = sheet
        self.dx = dx
        self.dy = dy
        self.part_idx = part_idx  # necessari per la cache NFP (vedi _place_all)
        self.angle = angle


def _offset_polygon(points, delta_mm):
    """Offset (dilatazione se delta>0) di un poligono con Clipper."""
    if abs(delta_mm) < 1e-9:
        return [points]
    pco = pyclipper.PyclipperOffset()
    pco.AddPath(_to_clipper(points), pyclipper.JT_MITER, pyclipper.ET_CLOSEDPOLYGON)
    sol = pco.Execute(delta_mm * CLIPPER_SCALE)
    return [_from_clipper(p) for p in sol] if sol else [points]


def _nfp_minkowski(stationary, moving_norm):
    """
    NFP(stazionario, orbitante) via somma di Minkowski (tecnica DeepNest /
    Clipper): NFP = stazionario ⊕ (-orbitante_normalizzato).

    `moving_norm` deve avere il punto di riferimento del pezzo orbitante
    nell'origine (0,0). Il risultato descrive tutte le posizioni valide
    di QUEL punto di riferimento tali per cui l'orbitante tocca (ma non
    interseca) lo stazionario.
    """
    neg = [(-x, -y) for x, y in moving_norm]
    pattern = _to_clipper(neg)
    path = _to_clipper(stationary)
    try:
        solution = pyclipper.MinkowskiSum(pattern, path, True)
    except Exception:
        return []
    if not solution:
        return []
    # Pulisce/unisce i contorni risultanti
    pc = pyclipper.Pyclipper()
    try:
        pc.AddPaths(solution, pyclipper.PT_SUBJECT, True)
        merged = pc.Execute(pyclipper.CT_UNION, pyclipper.PFT_NONZERO, pyclipper.PFT_NONZERO)
    except Exception:
        merged = solution

    result = [_from_clipper(p) for p in merged]

    # FIX sovrapposizione pezzi: per contorni con lati dritti/paralleli
    # (rettangoli, ma anche tratti rettilinei di pezzi reali) Clipper
    # restituisce a volte, insieme al vero NFP, un secondo contorno
    # minuscolo (area ~ gap^2) con orientamento OPPOSTO vicino
    # all'origine — un artefatto numerico della MinkowskiSum, non un
    # vero "buco" nel NFP. Un contorno con orientamento invertito viene
    # interpretato come un foro nel poligono che lo racchiude: quando
    # in _place_all() viene sottratto come area bloccata, quel forellino
    # riapre proprio l'angolo di riferimento (il punto dove si trova
    # già il pezzo stazionario), lasciandolo "ammissibile" per il pezzo
    # successivo — che quindi viene piazzato esattamente sopra al primo,
    # per quanto correttamente ruotato.
    # Questo motore dichiara già esplicitamente di non gestire fori nei
    # NFP ("niente NFP con fori nei pezzi"), quindi la correzione
    # coerente è scartare qualunque contorno con area negativa (orario,
    # cioè un "buco"): si tengono solo i contorni solidi che
    # rappresentano davvero l'area da bloccare.
    result = [p for p in result if _polygon_area2(p) > 0]

    return result


class DeepNestPacker:
    """
    Esegue GA + NFP su una lista di "parti logiche" (id -> lista di varianti
    poligonali per angolo) e restituisce i piazzamenti su uno o più fogli.
    Non dipende da FreeCAD: lavora solo con poligoni e numeri, per essere
    testabile e riusabile.
    """

    def __init__(self, sw, sh, border_margin, gap, angles,
                 population=8, generations=6, log=None,
                 convergence_patience=3, angles_by_group=None,
                 time_budget=None, simplify_tol=0.1,
                 uniform_angles_by_group=None):
        # Angoli disponibili SOLO per gli individui "uniformi" (tutti i pezzi
        # alla stessa rotazione): base a passi di 90 gradi piu' le varianti
        # a +45 gradi. Crossover e mutazione continuano a usare solo
        # angles_by_group (passi di 90), cosi' lo spazio di ricerca casuale
        # non cresce e il costo di calcolo resta contenuto.
        self.uniform_angles_by_group = uniform_angles_by_group or {}
        self.sw = sw
        self.sh = sh
        self.border = border_margin
        self.gap = gap
        self.angles = angles or [0]
        # FIX (angoli suggeriti globali → per-forma): mappa opzionale
        # group_id (= forma unica, vedi NestingEngine._pack_deepnest) →
        # lista di angoli validi SOLO per quella forma (base comune + suoi
        # eventuali SuggestedAngles). Se non fornita (retro-compatibilità,
        # es. chiamate dirette/test), si ricade su self.angles per tutti i
        # gruppi, comportamento identico a prima.
        self.angles_by_group = angles_by_group or {}
        # Tetto di tempo (secondi) per la ricerca genetica: scaduto, il motore
        # restituisce il miglior layout trovato finora. None = nessun tetto.
        self.time_budget = time_budget
        self.population_size = max(4, population)
        self.generations = max(1, generations)
        self.log = log or (lambda msg: None)
        # Numero di generazioni consecutive senza miglioramento dopo le
        # quali la GA si ferma da sola (0 = disabilitato, esegue sempre
        # tutte le `generations`). Con popolazioni piccole (8-12, i valori
        # tipici qui) la convergenza arriva spesso entro 3-4 generazioni:
        # continuare non cambia il risultato, spreca solo tempo.
        self.convergence_patience = convergence_patience
        # Cache NFP: la stessa coppia (parte,angolo)-stazionaria vs
        # (parte,angolo)-orbitante produce sempre lo stesso NFP in forma
        # "locale" (nel sistema di riferimento del pezzo stazionario),
        # indipendentemente da dove quel pezzo è stato piazzato sul
        # foglio o in quale generazione/individuo ci troviamo. Senza
        # questa cache l'NFP viene ricalcolato da zero per ogni pezzo,
        # per ogni individuo, per ogni generazione: è la causa principale
        # dei tempi lunghi (e quindi del "blocco" dell'interfaccia,
        # perché la GA gira nel thread di FreeCAD).
        self._nfp_cache = {}
        # OTTIMIZZAZIONE: per il calcolo degli NFP i contorni vengono
        # semplificati (RDP) entro `simplify_tol` mm. La somma di Minkowski
        # costa circa quanto il PRODOTTO dei vertici delle due forme: i
        # contorni da FreeCAD sono campionati ogni 1.5 mm lungo la curva,
        # molto piu' fitti del necessario. Lo scarto va tutto "verso
        # l'interno" del pezzo, quindi lo stazionario viene espanso di
        # 2*tol in piu' (uno scarto per forma) e il gap impostato resta
        # rispettato. 0 = disattivato (comportamento precedente).
        self.simplify_tol = max(0.0, float(simplify_tol or 0.0))
        self._simp_cache = {}
        # OTTIMIZZAZIONE: firma geometrica per (part_idx, angle), calcolata
        # una sola volta e poi riusata come chiave di cache al posto del
        # part_idx grezzo. Due pezzi FISICAMENTE diversi ma con la STESSA
        # forma (es. 30 copie dello stesso profilo, molto comune in un
        # nesting reale) condividono così lo stesso NFP invece di farlo
        # ricalcolare da capo per ogni coppia — è il guadagno più grande
        # quando ci sono pezzi ripetuti.
        self._shape_sig_cache = {}
        # OTTIMIZZAZIONE: cache dell'intero piazzamento per un dato "gene"
        # (ordine+angoli). Serve perché l'elitismo porta invariati i 2
        # migliori individui alla generazione successiva: senza questa
        # cache verrebbero ripiazzati identicamente da zero ogni volta.
        self._placement_cache = {}
        # Callback di avanzamento (done, total) richiamata PEZZO PER PEZZO
        # dentro _place_all: tiene viva la GUI e permette lo Stop anche
        # quando un singolo individuo richiede decine di secondi.
        self._tick_cb = None
        self._deadline = None
        # True: si tiene solo il primo foglio (magazzino con più misure),
        # quindi conta riempire quello e non il numero totale di fogli.
        self.fill_first = False

    def _pump(self, done=0, total=0):
        cb = self._tick_cb
        if cb is not None:
            try:
                cb(done, total)
            except NestingCancelled:
                raise
            except Exception:
                pass
        if self._deadline is not None and time.time() > self._deadline:
            raise _BudgetExceeded()

    def _angles_for(self, group_id):
        """Angoli utilizzabili per il gruppo (forma) `group_id`.
        Ricade su self.angles se non è stata fornita una mappa per-forma
        (angles_by_group), per compatibilità con chiamate esistenti."""
        return self.angles_by_group.get(group_id, self.angles)

    def _shape_signature(self, part_idx, angle, variants):
        key = (part_idx, angle)
        sig = self._shape_sig_cache.get(key)
        if sig is None:
            poly, _ref = variants[part_idx][angle]
            # arrotondamento a 0.01mm: pezzi geometricamente identici (anche
            # se generati da oggetti FreeCAD diversi) ottengono la stessa
            # firma e quindi condividono la cache NFP.
            pts = [(round(x, 2) + 0.0, round(y, 2) + 0.0) for x, y in poly]
            # FIX VELOCITA': firma CANONICA. Il poligono viene fatto partire dal
            # vertice in basso-a-sinistra (il punto di riferimento), cosi' una
            # forma simmetrica ruotata (rettangolo a 0/180, cerchio a qualunque
            # multiplo di 90) ottiene la STESSA firma e riusa la stessa NFP.
            # Prima la lista partiva da un vertice diverso a ogni angolo: ogni
            # angolo contava come forma nuova e la somma di Minkowski (la parte
            # piu' costosa) veniva rifatta inutilmente, fino a 16 volte.
            if pts:
                k0 = min(range(len(pts)), key=lambda i: (pts[i][1], pts[i][0]))
                pts = pts[k0:] + pts[:k0]
            sig = tuple(pts)
            self._shape_sig_cache[key] = sig
        return sig

    def _simplified(self, part_idx, angle, variants):
        key = (part_idx, angle)
        poly = self._simp_cache.get(key)
        if poly is None:
            poly = _simplify_polygon(variants[part_idx][angle][0], self.simplify_tol)
            self._simp_cache[key] = poly
        return poly

    # ── geometria per singola variante ──────────────────────────────────

    @staticmethod
    def _ref_point(poly):
        """Punto di riferimento: vertice più in basso-a-sinistra (min y, poi min x)."""
        return min(poly, key=lambda p: (p[1], p[0]))

    @staticmethod
    def _normalize(poly, ref):
        rx, ry = ref
        return [(x - rx, y - ry) for x, y in poly]

    def _ifp_rect_for(self, norm_poly):
        """
        Inner-Fit-Polygon del punto di riferimento contro il foglio
        rettangolare (soluzione in forma chiusa, esatta per contenitore
        rettangolare convesso): il punto di riferimento può stare ovunque
        purché l'intera bbox del pezzo normalizzato resti dentro al
        rettangolo [border, sw-border] x [border, sh-border].
        """
        xmin, ymin, xmax, ymax = _polygon_bbox(norm_poly)
        lo_x = self.border - xmin
        hi_x = self.sw - self.border - xmax
        lo_y = self.border - ymin
        hi_y = self.sh - self.border - ymax
        if hi_x < lo_x or hi_y < lo_y:
            return None  # il pezzo non entra nel foglio con nessuna traslazione
        return [(lo_x, lo_y), (hi_x, lo_y), (hi_x, hi_y), (lo_x, hi_y)]

    # ── placement greedy (bottom-left su regione ammissibile NFP) ───────

    def _place_all(self, gene, variants):
        """
        gene: lista di (part_idx, angle) nell'ordine di inserimento.
        variants: dict part_idx -> {angle: (norm_poly, ref_point_originale)}
        Ritorna (placements, sheets_used, fitness) dove placements è una
        lista di dict {part_idx, angle, sheet, dx, dy} nello stesso ordine
        di `gene` (gli eventuali pezzi non piazzati hanno sheet=None).
        """
        sheets_content = [[]]   # lista di liste di _Placed per foglio
        placements = []
        max_y_last_sheet = 0.0
        unplaced = 0
        # OTTIMIZZAZIONE (area libera incrementale): per ogni coppia
        # (foglio, forma in movimento) si conserva la regione ammissibile
        # gia' calcolata e il numero di pezzi gia' sottratti. Al pezzo
        # successivo della stessa forma si sottraggono SOLO gli NFP dei pezzi
        # piazzati nel frattempo, invece di ripartire da zero sottraendo gli
        # NFP di tutti i pezzi del foglio. Il risultato geometrico e'
        # identico; il costo per pezzo non cresce piu' col numero di pezzi
        # gia' posati (fondamentale con 100 copie dello stesso pezzo).
        feas_cache = {}      # (sheet_i, moving_sig) -> [regione, n_pezzi_applicati]
        sheet_extent = {}    # sheet_i -> [max x, max y] dei pezzi piazzati

        _n_gene = len(gene)
        for _i_gene, (part_idx, angle) in enumerate(gene):
            self._pump(_i_gene, _n_gene)
            norm_poly, _ref_orig = variants[part_idx][angle]
            ifp = self._ifp_rect_for(norm_poly)
            placed_ok = False
            # firma geometrica del pezzo in movimento (per la cache NFP)
            moving_sig = self._shape_signature(part_idx, angle, variants)

            if ifp is not None:
                sheet_i = 0
                while sheet_i < len(sheets_content) + 1:
                    if sheet_i == len(sheets_content):
                        sheets_content.append([])  # apre un nuovo foglio

                    content = sheets_content[sheet_i]
                    fkey = (sheet_i, moving_sig)
                    ent = feas_cache.get(fkey)
                    if ent is None:
                        feasible, n_applied = [ifp], 0
                    else:
                        feasible, n_applied = ent
                    # sottrae gli NFP dei SOLI pezzi nuovi del foglio
                    blocked = []
                    for pl in content[n_applied:]:
                        # La chiave di cache usa la FORMA (firma geometrica),
                        # non il part_idx grezzo: N copie identiche
                        # condividono lo stesso NFP.
                        stat_sig = self._shape_signature(pl.part_idx, pl.angle, variants)
                        cache_key = (stat_sig, moving_sig)
                        nfp_local = self._nfp_cache.get(cache_key)
                        if nfp_local is None:
                            # NFP nel sistema LOCALE del pezzo stazionario
                            # (forma normalizzata): riutilizzabile per
                            # qualunque posizione della stessa coppia.
                            stat_norm = self._simplified(pl.part_idx, pl.angle, variants)
                            mov_norm = self._simplified(part_idx, angle, variants)
                            # Il pezzo in movimento NON viene espanso, quindi
                            # lo stazionario va espanso del gap intero (+ 2*tol
                            # di compensazione della semplificazione).
                            stat_expanded = _offset_polygon(
                                stat_norm, self.gap + 2.0 * self.simplify_tol)
                            nfp_local = []
                            for st in stat_expanded:
                                nfp_local.extend(_nfp_minkowski(st, mov_norm))
                            self._nfp_cache[cache_key] = nfp_local
                            self._pump(_i_gene, _n_gene)
                        # Trasla il risultato nella posizione assoluta.
                        for nfp_poly in nfp_local:
                            blocked.append([(x + pl.dx, y + pl.dy) for x, y in nfp_poly])
                    if blocked:
                        feasible = self._difference(feasible, blocked)
                    feas_cache[fkey] = [feasible, len(content)]

                    candidate = self._pick_position(feasible, norm_poly, sheets_content[sheet_i],
                                                    extent=sheet_extent.get(sheet_i))
                    if candidate is not None:
                        dx, dy = candidate
                        abs_poly = [(x + dx, y + dy) for x, y in norm_poly]
                        sheets_content[sheet_i].append(
                            _Placed(abs_poly, sheet_i, dx, dy, part_idx=part_idx, angle=angle))
                        _ex = sheet_extent.setdefault(sheet_i, [0.0, 0.0])
                        _a, _b, _c, _d = _polygon_bbox(abs_poly)
                        if _c > _ex[0]:
                            _ex[0] = _c
                        if _d > _ex[1]:
                            _ex[1] = _d
                        placements.append({
                            'part_idx': part_idx, 'angle': angle,
                            'sheet': sheet_i, 'dx': dx, 'dy': dy,
                        })
                        if sheet_i == len(sheets_content) - 1:
                            _, _, _, ymax_p = _polygon_bbox(abs_poly)
                            max_y_last_sheet = max(max_y_last_sheet, ymax_p)
                        placed_ok = True
                        break
                    sheet_i += 1

            if not placed_ok:
                placements.append({'part_idx': part_idx, 'angle': angle, 'sheet': None,
                                    'dx': 0.0, 'dy': 0.0})
                unplaced += 1

        sheets_used = len(sheets_content)
        # Fitness DeepNest-style: numero di fogli è il fattore dominante,
        # poi altezza utilizzata sull'ultimo foglio, poi penalità forte
        # per pezzi non piazzati.
        fitness = (unplaced * 1e9) + (sheets_used * 1e6) + max_y_last_sheet
        if self.fill_first:
            fuori = sum(abs(_polygon_area2(variants[p['part_idx']][p['angle']][0])) / 2.0
                        for p in placements if p['sheet'] != 0)
            alto = max((_polygon_bbox(pl.poly)[3] for pl in sheets_content[0]), default=0.0)
            fitness = unplaced * 1e15 + fuori * 1e4 + alto
        return placements, sheets_used, fitness

    @staticmethod
    def _difference(subject_polys, clip_polys):
        try:
            pc = pyclipper.Pyclipper()
            pc.AddPaths([_to_clipper(p) for p in subject_polys], pyclipper.PT_SUBJECT, True)
            pc.AddPaths([_to_clipper(p) for p in clip_polys], pyclipper.PT_CLIP, True)
            sol = pc.Execute(pyclipper.CT_DIFFERENCE, pyclipper.PFT_NONZERO, pyclipper.PFT_NONZERO)
            return [_from_clipper(p) for p in sol]
        except Exception:
            return subject_polys

    def _pick_position(self, polys, norm_poly, placed_on_sheet, extent=None):
        """
        Sceglie il punto di appoggio tra i vertici della regione ammissibile.

        Prima regola: minimizza l'AREA del rettangolo che racchiude tutti i
        pezzi gia' piazzati (larghezza x altezza), poi bottom-left. Prima si
        minimizzava l'altezza e poi la larghezza: i pezzi grandi (archi,
        mezzelune) si allargavano in orizzontale invece di incastrarsi uno
        sull'altro, lasciando buchi sparsi e nessuna zona libera utile.
        """
        try:
            _x0, _y0, x1, y1 = _polygon_bbox(norm_poly)
            if extent is not None:
                bx, by = extent
            else:
                bx = by = 0.0
                for pl in placed_on_sheet:
                    _a, _b, c, d = _polygon_bbox(pl.poly)
                    if c > bx:
                        bx = c
                    if d > by:
                        by = d
            best = None
            best_sc = None
            for poly in polys:
                for x, y in poly:
                    sc = (round(max(bx, x + x1) * max(by, y + y1) / 100.0), y, x)
                    if best_sc is None or sc < best_sc:
                        best_sc, best = sc, (x, y)
            return best
        except Exception:
            return self._pick_bottom_left(polys)

    @staticmethod
    def _pick_bottom_left(polys):
        best = None
        for poly in polys:
            for x, y in poly:
                if best is None or (y, x) < (best[1], best[0]):
                    best = (x, y)
        return best

    # ── algoritmo genetico ───────────────────────────────────────────────

    def run(self, part_ids, variants, on_generation=None, on_tick=None):
        """
        part_ids: lista di indici parte (con ripetizioni per quantità multiple).
        variants: dict part_idx -> {angle: (norm_poly, ref_point_originale)}
        on_generation: callback opzionale, richiamata dopo ogni generazione
            (nessun argomento). Serve al chiamante (es. FreeCAD) per
            eseguire QApplication.processEvents() e tenere l'interfaccia
            reattiva durante il calcolo, che gira nello stesso thread.
        Ritorna (best_placements, sheets_used, statistiche).
        """
        if not part_ids:
            return [], 0, {}
        self._tick_cb = on_tick

        def random_gene():
            order = list(part_ids)
            random.shuffle(order)
            return [(p, random.choice(self._angles_for(p))) for p in order]

        def _poly_area(poly):
            return abs(_polygon_area2(poly)) / 2.0

        def _first_variant(p):
            return variants[p][next(iter(variants[p]))][0]

        def _area_key(p):
            return _poly_area(_first_variant(p))

        def _side_key(p):
            x0, y0, x1, y1 = _polygon_bbox(_first_variant(p))
            return max(x1 - x0, y1 - y0)

        def _best_angle(p):
            # angolo con bbox piu' compatta tra quelli ammessi per la forma
            best = None
            for ang in self._angles_for(p):
                if ang not in variants[p]:
                    continue
                x0, y0, x1, y1 = _polygon_bbox(variants[p][ang][0])
                a = (x1 - x0) * (y1 - y0)
                if best is None or a < best[0]:
                    best = (a, ang)
            return best[1] if best else next(iter(variants[p]))

        def seeded_gene(key):
            # Come l'individuo iniziale di DeepNest/SVGnest: pezzi grandi per
            # primi. Senza questo la popolazione era interamente casuale e,
            # con poche generazioni, il risultato dipendeva dalla fortuna.
            return [(p, _best_angle(p)) for p in sorted(part_ids, key=key, reverse=True)]

        def _uniform_pool(p):
            pool = self.uniform_angles_by_group.get(p) or self._angles_for(p)
            return [a for a in pool if a in variants[p]]

        def uniform_gene(theta):
            # Tutti i pezzi alla stessa rotazione theta (per la forma che non
            # ha esattamente quell'angolo si usa il piu' vicino disponibile;
            # i pezzi non ruotabili restano a 0). Permette di confrontare
            # subito disposizioni come "tutti gli archi a 90 gradi in fila",
            # che il seme per bbox minima (parita' 0/90) non provava mai.
            def pick(p):
                pool = _uniform_pool(p)
                if not pool:
                    return next(iter(variants[p]))
                if theta in pool:
                    return theta
                return min(pool, key=lambda a: min((a - theta) % 360, (theta - a) % 360))
            return [(p, pick(p)) for p in sorted(part_ids, key=_area_key, reverse=True)]

        # Prima i semi ragionati, poi le rotazioni uniformi a passi di 90 e
        # infine quelle a 45: se scatta il tetto di tempo, i 45 sono i primi
        # a saltare. I duplicati (es. pezzi non ruotabili) vengono eliminati.
        population, _seen = [], set()
        for g in ([seeded_gene(_area_key), seeded_gene(_side_key)]
                  + [uniform_gene(t) for t in (0, 90, 180, 270, 45, 135, 225, 315)]):
            k = tuple(g)
            if k not in _seen:
                _seen.add(k)
                population.append(g)
        # almeno 2 individui casuali oltre ai semi
        self.population_size = max(self.population_size, len(population) + 2)
        while len(population) < self.population_size:
            population.append(random_gene())
        t_start = time.time()
        best_gene, best_placements, best_sheets, best_fit = None, None, None, float('inf')

        no_improve_streak = 0

        for gen in range(self.generations):
            scored = []
            _budget_hit = False
            for gene in population:
                # OTTIMIZZAZIONE: cache del piazzamento per gene (ordine +
                # angoli). L'elitismo riporta invariati i migliori 1-2
                # individui ad ogni generazione: senza questa cache
                # verrebbero ripiazzati identicamente da zero ogni volta,
                # sprecando una valutazione completa per nulla.
                gene_key = tuple(gene)
                cached = self._placement_cache.get(gene_key)
                if cached is not None:
                    placements, sheets_used, fitness = cached
                else:
                    # Il tetto di tempo vale anche DENTRO un individuo, ma solo
                    # se esiste gia' un layout completo da restituire.
                    self._deadline = (t_start + self.time_budget
                                      if (self.time_budget and best_placements is not None)
                                      else None)
                    try:
                        placements, sheets_used, fitness = self._place_all(gene, variants)
                    except _BudgetExceeded:
                        _budget_hit = True
                        break
                    finally:
                        self._deadline = None
                    self._placement_cache[gene_key] = (placements, sheets_used, fitness)
                scored.append((fitness, gene, placements, sheets_used))
                if (self.time_budget and best_placements is not None
                        and time.time() - t_start > self.time_budget):
                    break
                if fitness < best_fit:
                    best_fit, best_gene = fitness, gene
                    best_placements, best_sheets = placements, sheets_used
                if on_generation is not None:
                    # Chiamata anche dentro il ciclo sugli individui (non
                    # solo a fine generazione): con popolazioni/pezzi
                    # numerosi una singola generazione puo' comunque
                    # richiedere tempo, e vogliamo che la UI resti viva.
                    try:
                        on_generation()
                    except NestingCancelled:
                        # Stop richiesto dall'utente dal popup di avanzamento:
                        # deve propagarsi fino a pack_deepnest() e oltre,
                        # NON va inghiottita come le altre eccezioni difensive.
                        raise
                    except Exception:
                        pass

            if not scored:
                if _budget_hit:
                    self.log(f"  [DeepNest GA] tetto di tempo ({self.time_budget:.0f}s) "
                             f"raggiunto durante la generazione {gen + 1} — uso il miglior layout\n")
                break
            scored.sort(key=lambda t: t[0])
            gen_best = scored[0][0]
            self.log(f"  [DeepNest GA] generazione {gen + 1}/{self.generations} "
                      f"— miglior fitness {gen_best:.1f} "
                      f"({scored[0][3]} fogli)\n")

            # OTTIMIZZAZIONE: arresto anticipato per convergenza. Se il
            # miglior individuo della popolazione non migliora per
            # `convergence_patience` generazioni di fila, ulteriori
            # generazioni non stanno più producendo un layout migliore:
            # si esce subito invece di consumare le generazioni rimaste.
            if gen_best < best_fit - 1e-6:
                no_improve_streak = 0
            else:
                no_improve_streak += 1
            if (self.convergence_patience > 0
                    and gen + 1 < self.generations
                    and no_improve_streak >= self.convergence_patience):
                self.log(f"  [DeepNest GA] fitness stabile da "
                         f"{no_improve_streak} generazioni — arresto anticipato "
                         f"(risparmiate {self.generations - gen - 1} generazioni)\n")
                break

            if self.time_budget and time.time() - t_start > self.time_budget:
                self.log(f"  [DeepNest GA] tetto di tempo ({self.time_budget:.0f}s) "
                         f"raggiunto alla generazione {gen + 1} — uso il miglior layout\n")
                break

            # Elitismo: i migliori 2 passano invariati
            next_pop = [scored[0][1], scored[min(1, len(scored) - 1)][1]]
            elite_pool = [g for _, g, _, _ in scored[:max(2, self.population_size // 2)]]

            while len(next_pop) < self.population_size:
                p1 = random.choice(elite_pool)
                p2 = random.choice(elite_pool)
                child = self._crossover(p1, p2)
                child = self._mutate(child)
                next_pop.append(child)
            population = next_pop

        return best_placements or [], best_sheets or 0, {'fitness': best_fit}

    def _crossover(self, g1, g2):
        """Order crossover che preserva anche le QUANTITA' duplicate.

        FIX: il vecchio OX trattava part_idx come un identificatore unico.
        Nel nesting con Quantity>1 lo stesso group_id compare più volte e il
        figlio poteva perdere istanze o avere una lunghezza inferiore al gene.
        Qui lavoriamo per posizione e per conteggio delle occorrenze.
        """
        n = len(g1)
        if n < 2:
            return list(g1)
        a, b = sorted(random.sample(range(n), 2))
        child = [None] * n
        child[a:b] = g1[a:b]

        # Quante occorrenze di ogni gruppo deve avere il figlio.
        from collections import Counter
        target = Counter(p for p, _ in g1)
        used = Counter(p for p, _ in child[a:b] if p is not None)

        pos = b % n
        for token in list(g2[b:]) + list(g2[:b]):
            p, ang = token
            if used[p] >= target[p]:
                continue
            while child[pos] is not None:
                pos = (pos + 1) % n
            child[pos] = (p, ang)
            used[p] += 1
            pos = (pos + 1) % n

        # Difesa finale: se per qualsiasi motivo resta un buco, riempilo con
        # le occorrenze mancanti rispettando i conteggi del genitore.
        missing = []
        for p, count in target.items():
            missing.extend([p] * max(0, count - used[p]))
        mi = 0
        for i, token in enumerate(child):
            if token is None and mi < len(missing):
                child[i] = (missing[mi], random.choice(self._angles_for(missing[mi])))
                mi += 1
        return child

    def _mutate(self, gene, rate=0.15):
        gene = list(gene)
        for i in range(len(gene)):
            if random.random() < rate:
                p, _ = gene[i]
                gene[i] = (p, random.choice(self._angles_for(p)))
            if random.random() < rate and len(gene) > 1:
                j = random.randrange(len(gene))
                gene[i], gene[j] = gene[j], gene[i]
        return gene
