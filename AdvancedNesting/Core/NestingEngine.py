# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
import FreeCAD
from FreeCAD import Vector, Placement, Rotation
import Part
import json
import math
import sys
import time
import os as _os
_root = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))

from AdvancedNesting.Core.NestingErrors import NestingCancelled


_GUI_PUMP_INTERVAL = 0.10
_gui_last_pump = 0.0

from AdvancedNesting.Core.SheetSelector import (scegli_foglio, compatibile, entra,
                                 basta_per_tutto, scegli_primo_foglio,
                                 AUTO, MANUALE)
from AdvancedNesting.Core.SheetSelector import componi_fogli, MANUALE
from AdvancedNesting.Core.SheetShape import Blocked, rettangoli_bloccati, poligono


def _pump_gui_events(force=False):
    """Mantiene la GUI responsiva senza chiamare processEvents() ad ogni iterazione.

    Il motore può eseguire migliaia di test candidati per un singolo pezzo.
    Chiamare Qt processEvents() continuamente introduce overhead e re-entrancy.
    Il pump è quindi temporizzato (~12.5 Hz), ma può essere forzato nei punti
    in cui serve una risposta immediata.
    """
    global _gui_last_pump
    try:
        now = time.monotonic()
        if not force and (now - _gui_last_pump) < _GUI_PUMP_INTERVAL:
            return
        _gui_last_pump = now
        from AdvancedNesting.qt_compat import QApplication
        app = QApplication.instance()
        if app is not None:
            app.processEvents()
    except Exception:
        pass

class NestingEngine:
    """
    Motore di nesting 2D — Griglia Uniforme + BLF a scansione completa.
    Versione 15.8 — BLF performance + FILL-HOLE reale + DeepNest FAST

    CHANGELOG v14.3:
      GAP-FILL INTER-PEZZO con rasterizzazione reale:
        Problema: dopo il BLF i pezzi grandi occupano il foglio ma lasciano
        vuoti irregolari (triangoli, zone a L, ecc.) tra i loro contorni REALI.
        Il motore registra solo bbox rettangolari → tutto lo spazio interno alla
        bbox ma esterno alla sagoma reale viene marcato occupato, anche se fisicamente
        è materiale libero in cui potrebbero entrare pezzi più piccoli.

        Soluzione implementata (_pack_gap_fill):
          - _build_real_occupancy(): costruisce la griglia di occupazione
            usando _rasterize_shape() per ogni pezzo già piazzato.
            Solo le celle effettivamente coperte da materiale reale vengono
            marcate occupate (+ gap di sicurezza attorno).
          - _find_fit_in_occupancy(): scansione BL-first nello spazio libero
            della griglia, testando cella per cella la sagoma del candidato.
          - _update_occupancy(): dopo il posizionamento, aggiorna la griglia
            marcando le celle del nuovo pezzo + gap.
          - Nel _pack_blf: dopo il loop principale, raccoglie i pezzi
            "falliti" e ri-tenta con _pack_gap_fill su tutti i fogli,
            sfruttando lo spazio inter-pezzo reale.

    CHANGELOG v14.1:
      HEAD-TO-TAIL NESTING per pezzi grandi e concavi:
        Problema: un pezzo come piano-lavoro (1889×1155 mm) entra in un foglio
        2440×1220 mm ma non lascia spazio per un secondo pezzo identico in 0°.
        Il BLF apriva un secondo foglio inutilmente, ignorando che la sagoma
        concava del pezzo lascia «tasche» in cui un secondo pezzo ruotato a 180°
        si incastra perfettamente (tecnica head-to-tail usata nei software
        professionali come Metallix/Nest-Professor).

        Soluzione implementata:
          - _htt_occupancy_grid(): griglia di occupazione a risoluzione HTT_GRID_MM
          - _htt_fits(): test di fit della bbox nella griglia libera
          - _try_head_to_tail(): scansione BL-first per trovare la posizione ottimale
            e piazzamento con angle=180°
          - Nel _pack_blf: prima di aprire un nuovo foglio, tenta il head-to-tail
            su tutti i fogli esistenti

    Algoritmi disponibili:
      pack_fast()        → griglia regolare uniforme (ordinata, omogenea)
      pack_bottom_left() → BLF con scansione completa (compatto)
      pack_fill_holes()  → BLF + fill secondario

    Parametri:
      border_margin  : distanza minima dal bordo del foglio (mm)
      gap_between    : distanza minima tra i pezzi (mm)
    """

    # ── Griglia fissa ─────────────────────────────────────────────────────────
    # Ogni foglio occupa una cella (col, row) nella griglia.
    # Coordinate origine del foglio i:
    #   x_origin = col * (SHEET_W + GRID_GAP_X)
    #   y_origin = row * (SHEET_H + GRID_GAP_Y)
    # Questo garantisce che le coordinate siano sempre deterministiche,
    # l'export DXF sottrae semplicemente x_origin e y_origin per ogni foglio
    # e ottiene coordinate locali corrette (bug "Foglio02 contiene tutti" risolto).
    GRID_N_COLS = 3       # quante colonne prima di andare a capo
    GRID_GAP_X  = 20      # mm di spazio tra fogli sulla X (ex SHEET_SPACING)
    GRID_GAP_Y  = 20      # mm di spazio tra fogli sulla Y
    # Compatibilità: SHEET_SPACING usato da codice esterno punta al gap X
    SHEET_SPACING = GRID_GAP_X

    # ── Modalità veloce approssimata per BLF con quantità molto alte ────────
    # Oltre questo numero di combinazioni X×Y possibili per un singolo pezzo,
    # _find_blf() passa dalla ricerca esaustiva (tutti i bordi contro tutti)
    # a una ricerca limitata al vicinato spaziale: vedi i commenti dentro
    # _find_blf per il perché e il trade-off (leggermente meno denso nei
    # casi limite, ma niente più tempi che esplodono al quadrato).
    BLF_FAST_MODE_THRESHOLD = 200_000
    # Raggio (in celle dell'indice spaziale) entro cui cercare pezzi vicini
    # per gli incastri stretti in modalità veloce.
    BLF_FAST_MODE_NEIGHBOR_CELLS = 2
    # Numero massimo di pezzi vicini considerati per pezzo in modalità
    # veloce (i più vicini per distanza, se ce ne sono di più nel raggio).
    BLF_FAST_MODE_MAX_NEIGHBORS = 12

    # ── PROFILING (diagnosi velocità, v15.6) ────────────────────────────
    # Quando True, pack_bottom_left()/pack_deepnest() girano sotto cProfile
    # e stampano in Console un report delle 25 funzioni più costose (tempo
    # cumulativo) a fine calcolo. Overhead tipico di cProfile: 2-4x più
    # lento del normale — usalo per capire DOVE va il tempo, poi rimettilo
    # a False per i run di produzione. Puoi anche disattivarlo al volo con:
    #   NestingEngine.PROFILE_ENABLED = False
    PROFILE_ENABLED = False
    PROFILE_TOP_N = 25

    def __init__(self, sheet, parts, margin=2.0, gap_between=None,
                 border_margin=None, rotation_angles=None, skip_expand=False,
                 grid_n_cols=None, grid_gap_x=None, grid_gap_y=None,
                 scan_direction='horizontal',
                 per_piece_gaps=None, progress_callback=None, cancel_check=None,
                 min_fillable_hole_mm=None):
        # FIX (BLF direzione scansione): scan_direction veniva accettato dal
        # costruttore ma non era mai salvato su self, quindi _find_blf
        # scansionava sempre in ordine y-poi-x (verticale) a prescindere dal
        # valore scelto in UI. 'horizontal' = scansiona x-poi-y (riempie
        # per righe, avanzando verso destra prima di salire);
        # 'vertical' = scansiona y-poi-x (riempie per colonne, comportamento
        # storico). Qualsiasi valore non riconosciuto ricade su 'horizontal'.
        self.scan_direction = scan_direction if scan_direction in ('horizontal', 'vertical') else 'horizontal'
        # ── Popup "Esecuzione in corso" ──────────────────────────────────
        # progress_callback(current, total, message): opzionale, chiamato
        #   periodicamente durante il packing per aggiornare la barra di
        #   avanzamento del popup. Non deve mai sollevare eccezioni (tranne
        #   NestingCancelled, vedi sotto), quindi il motore lo richiama
        #   sempre dentro un try/except difensivo.
        # cancel_check() -> bool: opzionale, chiamato negli stessi punti;
        #   se ritorna True il motore solleva NestingCancelled per
        #   interrompere il nesting in un punto sicuro (fine iterazione).
        self._progress_cb  = progress_callback
        self._cancel_check = cancel_check
        self.border_margin  = border_margin if border_margin is not None else margin
        self.gap_between    = gap_between   if gap_between   is not None else margin
        # Soglia foro-pieno personalizzabile da UI/costruttore; se non
        # fornita resta il default di classe (MIN_FILLABLE_HOLE_MM = 60mm).
        if min_fillable_hole_mm is not None:
            try:
                self.MIN_FILLABLE_HOLE_MM = max(0.0, float(min_fillable_hole_mm))
            except Exception:
                pass
        # self.margin per compatibilità con CavityEngine e chiamate esterne
        self.margin         = self.gap_between
        self.rotation_angles = rotation_angles or [0, 90, 180, 270]
        # Gap per singolo tipo di pezzo: {base_name → gap_mm}
        # Se un pezzo non è nel dizionario, si usa self.gap_between
        self.per_piece_gaps = per_piece_gaps or {}
        # Parametri griglia (override dal costruttore o default di classe)
        self.grid_n_cols = grid_n_cols if grid_n_cols is not None else self.GRID_N_COLS
        self.grid_gap_x  = grid_gap_x  if grid_gap_x  is not None else self.GRID_GAP_X
        self.grid_gap_y  = grid_gap_y  if grid_gap_y  is not None else self.GRID_GAP_Y

        self.sw, self.sh = self._read_sheet_size(sheet)
        self.sw = float(getattr(sheet, 'RequestedWidth', 0) or self.sw)
        self.sh = float(getattr(sheet, 'RequestedHeight', 0) or self.sh)
        self.sheet_template = sheet
        # Dimensioni del foglio più grande aperto (per la risoluzione raster)
        self._res_w, self._res_h = self.sw, self.sh
        self._load_stock(sheet)

        # Se i parametri griglia non sono stati passati esplicitamente,
        # prova a leggerli dal modulo SheetCommands (aggiornati dalla UI GridConfig).
        if grid_n_cols is None or grid_gap_x is None or grid_gap_y is None:
            try:
                import sys, os
                _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                from AdvancedNesting.Commands.SheetCommands import GRID_N_COLS as _sc_cols, \
                    GRID_GAP_X as _sc_gx, GRID_GAP_Y as _sc_gy
                if grid_n_cols is None:
                    self.grid_n_cols = _sc_cols
                if grid_gap_x is None:
                    self.grid_gap_x = _sc_gx
                if grid_gap_y is None:
                    self.grid_gap_y = _sc_gy
            except Exception:
                pass  # fallback già impostato sopra dai default di classe

        FreeCAD.Console.PrintMessage(
            f"\n  [NestingEngine v15.5] Foglio: {self.sw:.0f} x {self.sh:.0f} mm"
            f"  | bordo: {self.border_margin} mm"
            f"  | gap pezzi: {self.gap_between} mm"
            f"  | griglia: {self.grid_n_cols} col, gap ({self.grid_gap_x:.0f},{self.grid_gap_y:.0f}) mm\n"
        )
        # DIAGNOSTICA: la rasterizzazione dei contorni reali (usata da
        # CAVITÀ/GAP-FILL/FILL-HOLE/head-to-tail) ha un fallback Python puro
        # 10-50x più lento se numpy non è installato nell'ambiente Python di
        # FreeCAD — su contorni con molti archi/dettagli questo da solo
        # spiega fasi che durano minuti invece di secondi.
        try:
            import numpy as _np_check  # noqa: F401
            FreeCAD.Console.PrintMessage(
                f"  [DIAG] numpy disponibile ({_np_check.__version__}) — "
                f"rasterizzazione vettorizzata attiva.\n")
        except ImportError:
            FreeCAD.Console.PrintWarning(
                "  [DIAG] numpy NON disponibile — la rasterizzazione userà il "
                "fallback Python puro (molto più lento su contorni complessi). "
                "Installa con: pip3 install numpy --user "
                "(o il comando pip del tuo ambiente FreeCAD/snap).\n")

        # Cache bbox a livello di classe: persiste tra istanze successive
        # (es. più run di nest nella stessa sessione FreeCAD)
        if not hasattr(NestingEngine, '_class_bbox_cache'):
            NestingEngine._class_bbox_cache = {}
        self._bbox_cache = NestingEngine._class_bbox_cache
        self.parts = [p for p in parts if self._is_valid(p)]
        self.statistics = {
            'parts_placed': 0, 'parts_failed': 0,
            'sheets_used': 1,  'efficiency': 0.0, 'waste': 0.0,
        }
        # Rects già occupate prima del BLF (es. PURE_HOST già piazzati)
        self.pre_placed_rects = []

        # ── PERF FIX (v15.6): cache oggetti-documento e rasterizzazioni ────
        # _build_real_occupancy scansionava TUTTO doc.Objects e faceva
        # Shape.copy() + calcolo geometrico per ogni oggetto, ad OGNI
        # pezzo piazzato (cache invalidata a ogni cambio di n_rects). Con
        # N pezzi questo costava O(N²) chiamate pesanti al kernel OCC.
        # Ora ogni oggetto del documento viene processato una sola volta
        # per l'intera durata del nesting (cache per Name), e ogni forma
        # rasterizzata viene riusata invece di essere ricalcolata da zero
        # ogni volta che si ricostruisce la griglia di occupazione.
        self._rasterize_cache      = {}   # (Name, rot_key, angle, res_key) → risultato
        # PERF+CORRETTEZZA (v15.7): al posto di indovinare l'oggetto FreeCAD
        # reale da una entry piazzata scansionando doc.Objects e confrontando
        # posizioni (fragile e costoso per i pezzi "puzzle" che vengono
        # riposizionati/ruotati più volte), registriamo l'oggetto DIRETTAMENTE
        # nel momento in cui viene piazzato in via definitiva (_make_placed_entry
        # è l'unico punto di passaggio per tutte le forme di piazzamento).
        # Nessuna scansione, nessuna Shape.copy() superflua, nessun rischio di
        # chiave stantia.
        self._placed_obj_by_key    = {}   # (round(cx,0),round(cy,0)) → part

    # ── helpers ──────────────────────────────────────────────────────────────

    def _load_stock(self, sheet):
        """Legge magazzino e piano fogli PRIMA che il foglio template sia rimosso."""
        self.sheet_material  = str(getattr(sheet, 'SheetMaterial', '') or '')
        self.sheet_thickness = float(getattr(sheet, 'SheetThickness', 0.0) or 0.0)
        self._first_stock_id = str(
            getattr(sheet, 'RequestedStockID', getattr(sheet, 'StockID', '')) or '')
        self._requested = (self.sw, self.sh, self._first_stock_id)
        self._first_stock = None
        self._first_chosen = False
        self.sheet_choice = str(getattr(sheet, 'SheetChoice', '') or AUTO)
        self._stock, self._plan = [], []
        try:
            from AdvancedNesting.Commands.MagazzinoManager import get_stock
            self._stock = [v for v in get_stock() if compatibile(
                v, self.sheet_material, self.sheet_thickness)]
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"  [Magazzino] stock non leggibile: {e}\n")
        try:
            obj = FreeCAD.ActiveDocument.getObject('NestingPlan')
            raw = getattr(obj, 'NestingSheetPlan', '') if obj else ''
            self._plan = json.loads(raw) if raw else []
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"  [Magazzino] piano fogli non leggibile: {e}\n")
        if self.sheet_choice != MANUALE:
            self._plan = []   # il piano del popup vale solo in modalità manuale
        for v in self._stock:
            if (v['id'] == self._first_stock_id and v.get('contorno')
                    and abs(v['larghezza'] - self.sw) <= 1.0
                    and abs(v['altezza'] - self.sh) <= 1.0):
                self._first_stock = v

    def _blocked_entries(self, contorno, fori, w, h, x_off, y_off):
        """Zone fuori sagoma, nel formato delle voci occupate (coordinate assolute)."""
        margin = max(0.0, self.border_margin - self.gap_between)
        return [Blocked((x_off + x + bw / 2.0, y_off + y + bh / 2.0, bw, bh,
                         self.gap_between))
                for x, y, bw, bh in rettangoli_bloccati(contorno, fori, w, h, margin)]

    def _remove_outside(self, sheets, all_placed):
        """Controllo finale: nessun pezzo può uscire dalla sagoma dello sfrido."""
        from shapely.geometry import box
        out = []
        for s in sheets:
            if not s.get('shape'):
                continue
            forma = poligono(*s['shape']).buffer(0.5)
            for p in all_placed:
                if getattr(p, 'NestSheetName', '') != s['label']:
                    continue
                pts = []
                for wire in p.Shape.Wires:
                    pts += [(v.x - s['x_off'], v.y - s['y_off'])
                            for v in wire.discretize(Deflection=0.5)]
                from shapely.geometry import MultiPoint, Polygon
                ring = max((w for w in p.Shape.Wires if w.isClosed()),
                           key=lambda w: w.BoundBox.DiagonalLength, default=None)
                if ring is not None:
                    geo = Polygon([(v.x - s['x_off'], v.y - s['y_off'])
                                   for v in ring.discretize(Deflection=0.5)]).buffer(0)
                else:
                    geo = MultiPoint(pts)
                if not forma.covers(geo):
                    out.append(p)
        for i, p in enumerate(out):
            FreeCAD.Console.PrintWarning(
                f"  [Sagoma] {p.Label} usciva dallo sfrido: tolto dal nest\n")
            p.NestSheetName = ''
            bb = p.Shape.BoundBox
            p.Placement.Base = p.Placement.Base.add(
                Vector(i * (bb.XLength + 10) - bb.XMin, -bb.YMax - 50, 0))
            all_placed.remove(p)
        return out

    def _choose_first_sheet(self):
        """In modalità automatica sceglie il Foglio 1 in base a tutto il lavoro."""
        if self._first_chosen:
            return
        self._first_chosen = True
        choice = scegli_primo_foglio(
            [self._size_options(p) for p in self.parts], self._stock,
            self.border_margin, self.gap_between, self.sheet_choice)
        if not choice:
            return
        w, h, stock, why = choice
        FreeCAD.Console.PrintMessage(
            f"  [Scelta foglio] {self.sw:.0f}×{self.sh:.0f} → {w:.0f}×{h:.0f}: {why}\n")
        self.sw, self.sh = self._res_w, self._res_h = w, h
        self._first_stock, self._first_stock_id = stock, stock['id']

    def _sheet_size(self, s):
        return s.get('width', self.sw), s.get('height', self.sh)

    def _size_options(self, part):
        out = []
        for angle in self._angles_for(part):
            w, h = self._bbox(part, angle)
            if w and h:
                out.append((w, h))
        return out

    def _next_origin(self, sheets):
        """Posizione in griglia del prossimo foglio, anche con misure diverse."""
        n, cols = len(sheets), self.grid_n_cols
        if n % cols:
            prev = sheets[-1]
            return (prev['x_off'] + self._sheet_size(prev)[0] + self.grid_gap_x,
                    prev['y_off'])
        if not sheets:
            return 0.0, 0.0
        return 0.0, max(s['y_off'] + self._sheet_size(s)[1] for s in sheets) + self.grid_gap_y

    def _gap_for(self, part):
        """Ritorna il gap da usare per questo pezzo.
        Se il pezzo ha un CustomGap nel dizionario per_piece_gaps, lo usa.
        Altrimenti usa il gap globale self.gap_between.
        """
        if self.per_piece_gaps:
            try:
                # Cerca per base_name (es. "flangia" → corrisponde a "flangia_2")
                base = part.Label.rsplit('_', 1)
                base_name = base[0] if len(base) == 2 and base[1].isdigit() else part.Label
                if base_name in self.per_piece_gaps:
                    return self.per_piece_gaps[base_name]
                # Cerca anche per Label esatto
                if part.Label in self.per_piece_gaps:
                    return self.per_piece_gaps[part.Label]
            except Exception:
                pass
        return self.gap_between

    # FIX (angoli suggeriti globali → per-pezzo): in precedenza tutti gli
    # `suggested_extra_angles` calcolati dal DXFAnalyzer per QUALSIASI pezzo
    # del piano venivano fusi in un'unica lista globale (self.rotation_angles)
    # e usati IDENTICI per ogni pezzo in tutte le fasi del motore. Con più
    # forme diverse nello stesso nesting (es. una mezzaluna + un cerchio +
    # una piastra forata), ogni pezzo veniva testato anche sugli angoli
    # extra pensati per forme completamente diverse dalla sua (inutili per
    # lui, es. 37°/53° suggeriti dagli archi della mezzaluna testati anche
    # sul cerchio), moltiplicando per 2-4x il lavoro di ricerca (BLF, cavità,
    # gap-fill, head-to-tail, DeepNest) senza alcun beneficio.
    # Ora ogni pezzo usa: base comune (self.rotation_angles, cioè
    # 0/90/180/270 [+45/135 se abilitato manualmente in UI]) + SOLO i propri
    # angoli suggeriti, letti dalla proprietà per-pezzo `SuggestedAngles`
    # (già scritta per-oggetto da PartCommands/NestingCommands). Nessuna
    # fusione con gli angoli suggeriti da altri pezzi/forme.
    def _angles_for(self, part):
        """Angoli di prova per QUESTO pezzo: base comune + propri suggeriti."""
        angles = list(self.rotation_angles)
        try:
            sa = getattr(part, 'SuggestedAngles', '')
            if sa and sa != 'NONE':
                for tok in sa.split(','):
                    tok = tok.strip()
                    if not tok:
                        continue
                    a = float(tok)
                    if a == int(a):
                        a = int(a)
                    if a not in angles:
                        angles.append(a)
        except Exception:
            pass
        return angles

    @staticmethod
    def _is_valid(p):
        try:
            _ = p.Name; _ = p.Shape
            return True
        except Exception:
            return False

    def _read_sheet_size(self, sheet):
        if hasattr(sheet, 'SheetWidth') and hasattr(sheet, 'SheetHeight'):
            return float(sheet.SheetWidth), float(sheet.SheetHeight)
        bb = sheet.Shape.BoundBox
        return bb.XLength, bb.YLength

    def _grid_origin(self, sheet_idx):
        """Calcola l'origine (x_off, y_off) del foglio numero sheet_idx (1-based).

        La griglia dispone i fogli in N colonne:
            col = (sheet_idx - 1) % grid_n_cols
            row = (sheet_idx - 1) // grid_n_cols
            x_origin = col * (SHEET_W + GRID_GAP_X)
            y_origin = row * (SHEET_H + GRID_GAP_Y)

        Proprietà garantite:
          - ogni foglio occupa una cella unica e precisa
          - l'export DXF sottrae x_origin/y_origin per ottenere coord locali
          - aggiungere un foglio = incrementare sheet_idx: zero calcoli extra
        """
        col = (sheet_idx - 1) % self.grid_n_cols
        row = (sheet_idx - 1) // self.grid_n_cols
        x_origin = col * (self.sw + self.grid_gap_x)
        y_origin = row * (self.sh + self.grid_gap_y)
        return x_origin, y_origin

    def _bbox(self, part, angle=0):
        """
        Ingombro reale del pezzo = BoundBox del CONTORNO ESTERNO (edge non-circolari).
        I cerchi interni (fori, cavità) non influenzano mai questa misura.

        FIX (cache-staleness): la cache è a livello di classe e persiste tra
        run successivi nella stessa sessione FreeCAD (vedi __init__). Se un
        pezzo viene eliminato e reimportato con lo stesso Name ma geometria
        diversa (es. DXF sostituito con una versione più grande), la vecchia
        chiave (Name, angle) restituiva la bbox del pezzo ORIGINARIO,
        provocando piazzamenti troppo ravvicinati e sovrapposizioni visive
        (il motore "pensa" che il pezzo sia più piccolo di quanto sia).
        Si aggiunge alla chiave un fingerprint leggero della shape corrente
        (diagonale + area netta della BoundBox), così un Name riciclato con
        geometria diversa non fa più match con una entry stantia.
        """
        try:
            bb_raw = part.Shape.BoundBox
            fingerprint = (
                round(bb_raw.DiagonalLength, 3),
                round(bb_raw.XLength, 3),
                round(bb_raw.YLength, 3),
            )
        except Exception:
            fingerprint = None
        key = (part.Name, angle, fingerprint)
        if key in self._bbox_cache:
            return self._bbox_cache[key]
        result = self._bbox_outer(part, angle)
        self._bbox_cache[key] = result
        return result

    @staticmethod
    def _outer_contour_bbox(shape):
        """
        Restituisce (xmin, ymin, xmax, ymax) del contorno esterno della shape.
        SEMPRE normalizzato a (0, 0, w, h) — indipendente dalle coordinate assolute DXF.

        FIX v13.2 — NORMALIZZAZIONE COORDINATE DXF ASSOLUTE:
        I file DXF importati in FreeCAD mantengono le coordinate ASSOLUTE del file
        nella geometria OCC, anche dopo shape.Placement = Placement().
        Esempio: plata.dxf con edge a X:505..665 -> _outer_contour_bbox restituiva
        (505, 311, 665, 471). Il CENTRO era quindi (585, 391) invece di (80, 80).
        _place_part calcolava Placement sbagliato -> bbox gonfiato nell'export (450x450
        invece di 160x160), e _build_placed_rects registrava centri errati nel
        pre_placed -> collision detection falliva -> sovrapposizioni.

        FIX: restituisce sempre (0, 0, larghezza, altezza). Le dimensioni (w,h) e
        il centro relativo (w/2, h/2) sono invarianti alla posizione DXF assoluta.
        """
        # Wire multipli — topologia completa
        if hasattr(shape, 'Wires') and len(shape.Wires) > 1:
            best_area, best_bb = -1.0, None
            for w in shape.Wires:
                bb = w.BoundBox
                a = bb.XLength * bb.YLength
                if a > best_area:
                    best_area, best_bb = a, bb
            if best_bb:
                # Normalizza: porta xmin,ymin a zero -> restituisce solo dimensioni
                return 0.0, 0.0, best_bb.XLength, best_bb.YLength

        # Edge separati (tipico DXF importato come LINE + CIRCLE distinti)
        non_circle = []
        circles    = []
        for edge in shape.Edges:
            curve = getattr(edge, 'Curve', None)
            if curve is None:
                continue
            if hasattr(curve, 'Radius') and hasattr(curve, 'Center'):
                r = float(curve.Radius)
                expected = 2.0 * math.pi * r
                if abs(edge.Length - expected) / max(expected, 1e-9) < 0.001:
                    # Cerchio chiuso completo: potenziale foro interno
                    circles.append((r, edge.BoundBox))
                    continue
            # Linea, arco parziale, spline: usa discretize() per bbox reale
            # edge.BoundBox per ARC include il quadrante completo → bbox sbagliata
            try:
                n_pts = max(4, min(int(edge.Length / 3.0) + 2, 128))
                disc  = edge.discretize(n_pts)
                xs = [p.x for p in disc]; ys = [p.y for p in disc]
                non_circle.append((min(xs), min(ys), max(xs), max(ys)))
            except Exception:
                eb = edge.BoundBox
                non_circle.append((eb.XMin, eb.YMin, eb.XMax, eb.YMax))

        if non_circle:
            try:
                raw_xmin = min(p[0] for p in non_circle)
                raw_ymin = min(p[1] for p in non_circle)
                raw_xmax = max(p[2] for p in non_circle)
                raw_ymax = max(p[3] for p in non_circle)
                return 0.0, 0.0, raw_xmax - raw_xmin, raw_ymax - raw_ymin
            except (ValueError, IndexError):
                pass

        if circles:
            try:
                circles.sort(key=lambda c: c[0], reverse=True)
                bb = circles[0][1]
                return 0.0, 0.0, bb.XLength, bb.YLength
            except (ValueError, IndexError):
                pass

        # Fallback
        try:
            bb = shape.BoundBox
            return 0.0, 0.0, bb.XLength, bb.YLength
        except Exception:
            return 0.0, 0.0, 0.0, 0.0

    @staticmethod
    def _placement_rotation_deg(part):
        """
        Legge l'angolo di rotazione attorno all'asse Z dal Placement corrente
        dell'oggetto FreeCAD. Restituisce gradi (float), 0.0 se nessuna rotazione.

        FIX v13.5 — ROTAZIONE PLACEMENT:
        Quando DXFAnalyzer auto-orienta una parte (es. mezzaluna a 135°),
        la rotazione viene salvata in part.Placement.Rotation, NON nelle
        coordinate OCC locali dei vertici della shape.
        shape.copy() restituisce sempre i vertici nelle coordinate LOCALI
        originali (angolo 0). Azzerare Placement con shape.Placement=Placement()
        faceva quindi perdere l'informazione di orientamento → _bbox_outer
        calcolava la BBox NON ruotata, il BLF vedeva dimensioni sbagliate
        e scartava la parte come «troppo grande» oppure la piazzava con
        l'orientamento errato (y_min negativo, fuori foglio).
        """
        try:
            rot = part.Placement.Rotation
            axis = rot.Axis
            # Rotazione significativa attorno a Z?
            if abs(axis.z) > 0.9:
                angle_rad = float(rot.Angle)
                sign = 1.0 if axis.z > 0 else -1.0
                return (math.degrees(angle_rad) * sign) % 360.0
        except Exception:
            pass
        return 0.0

    def _bbox_outer(self, part, angle):
        """Calcola (w, h) del contorno esterno, con eventuale rotazione.

        FIX v13.5: tiene conto della rotazione già applicata dal Placement
        dell'oggetto (es. auto-orient di DXFAnalyzer) sommandola all'angolo
        addizionale richiesto dal BLF. In questo modo la bbox calcolata
        corrisponde all'orientamento reale del pezzo nel documento.

        Esempio: mezzaluna auto-orientata a 135° — _bbox_outer(part, angle=0)
        ruota la shape di 135° prima di calcolare la bbox, ottenendo
        1909×466 mm invece di 1350×1350 mm (bbox non ruotata).
        """
        try:
            shape = part.Shape.copy()
            shape.Placement = Placement()
            # Angolo totale = rotazione corrente del Placement + angolo addizionale BLF
            current_rot = self._placement_rotation_deg(part)
            total_angle = (current_rot + angle) % 360.0
            if total_angle != 0.0:
                shape.rotate(Vector(0, 0, 0), Vector(0, 0, 1), total_angle)
            xmin, ymin, xmax, ymax = self._outer_contour_bbox(shape)
            w = xmax - xmin
            h = ymax - ymin
            if w < 1 or h < 1:
                return self._bbox_from_shape(part, angle)
            return w, h
        except Exception:
            return self._bbox_from_shape(part, angle)

    def _bbox_from_shape(self, part, angle):
        """Fallback: BoundBox totale della shape (include rotazione Placement)."""
        try:
            shape = part.Shape.copy()
            shape.Placement = Placement()
            current_rot = self._placement_rotation_deg(part)
            total_angle = (current_rot + angle) % 360.0
            if total_angle != 0.0:
                shape.rotate(Vector(0, 0, 0), Vector(0, 0, 1), total_angle)
            bb = shape.BoundBox
            return bb.XLength, bb.YLength
        except Exception:
            return None, None

    @staticmethod
    def _outer_contour_center_abs(shape):
        """
        Restituisce (ocx, ocy) — il centro ASSOLUTO del contorno esterno,
        nelle coordinate OCC locali della shape (Placement azzerato).

        FIX v13.2: _outer_contour_bbox ora ritorna sempre (0,0,w,h) normalizzato,
        quindi non puo' essere usato per ottenere il centro assoluto DXF.
        Questo metodo ritorna il centro REALE che serve a _place_part per calcolare
        il Placement corretto:
          Placement.Base = (cx_target - ocx_assoluto, cy_target - ocy_assoluto)
        """
        # Wire multipli
        if hasattr(shape, 'Wires') and len(shape.Wires) > 1:
            best_area, best_bb = -1.0, None
            for w in shape.Wires:
                bb = w.BoundBox
                a = bb.XLength * bb.YLength
                if a > best_area:
                    best_area, best_bb = a, bb
            if best_bb:
                return (best_bb.XMin + best_bb.XMax) / 2.0, (best_bb.YMin + best_bb.YMax) / 2.0

        non_circle = []
        circles    = []
        for edge in shape.Edges:
            curve = getattr(edge, 'Curve', None)
            if curve is None:
                continue
            if hasattr(curve, 'Radius') and hasattr(curve, 'Center'):
                r = float(curve.Radius)
                expected = 2.0 * math.pi * r
                if abs(edge.Length - expected) < 1e-3:
                    circles.append((r, edge.BoundBox))
                    continue
            eb = edge.BoundBox
            non_circle.append((eb.XMin, eb.YMin, eb.XMax, eb.YMax))

        if non_circle:
            xmin = min(p[0] for p in non_circle)
            ymin = min(p[1] for p in non_circle)
            xmax = max(p[2] for p in non_circle)
            ymax = max(p[3] for p in non_circle)
            return (xmin + xmax) / 2.0, (ymin + ymax) / 2.0

        if circles:
            circles.sort(key=lambda c: c[0], reverse=True)
            bb = circles[0][1]
            return (bb.XMin + bb.XMax) / 2.0, (bb.YMin + bb.YMax) / 2.0

        bb = shape.BoundBox
        return (bb.XMin + bb.XMax) / 2.0, (bb.YMin + bb.YMax) / 2.0

    def _place_part(self, part, cx, cy, angle, sheet_label=None):
        """
        Posiziona il pezzo con la sua bbox centrata in (cx, cy) e rotazione angle.

        FIX v14.5b — GAP ERRATO:
        La versione v14.5 usava (bb.XMin+bb.XMax)/2 come centro della bbox,
        ma per forme non simmetriche rispetto all'origine OCC (es. mezzaluna
        con Placement=(0,0,Rot=135°) la cui bbox è centrata in (-1152, 197)),
        questo dava una traslazione sbagliata → la forma veniva spostata lontano
        dalla posizione attesa → gap enorme tra i pezzi (70mm invece di 2mm).

        SOLUZIONE CORRETTA: usa bb.XMin e bb.YMin per calcolare la traslazione
        che porta il corner basso-sinistra della bbox in (cx-w/2, cy-h/2):
          tx = cx - w/2 - bb.XMin  → xmin_mondo = cx - w/2
          ty = cy - h/2 - bb.YMin  → ymin_mondo = cy - h/2
        Questo è coerente con _bbox_outer che restituisce (0,0,w,h): il BLF
        calcola cx = xmin + w/2 e cy = ymin + h/2 dove ymin = border_margin.
        """
        try:
            rot = Rotation(Vector(0, 0, 1), angle)
            # Applica la rotazione con Base=0 per leggere la bbox OCC reale
            part.Placement = Placement(Vector(0, 0, 0), rot)
            bb = part.Shape.BoundBox
            w = bb.XLength
            h = bb.YLength
            # Traslazione che porta il corner BL della bbox in (cx-w/2, cy-h/2)
            tx = cx - w / 2.0 - bb.XMin
            ty = cy - h / 2.0 - bb.YMin
            part.Placement = Placement(Vector(tx, ty, 0), rot)

            # Verifica post-placement (tolleranza 0.5 mm)
            bb2 = part.Shape.BoundBox
            real_cx = bb2.XMin + bb2.XLength / 2.0
            real_cy = bb2.YMin + bb2.YLength / 2.0
            dx = cx - real_cx
            dy = cy - real_cy
            if abs(dx) > 0.5 or abs(dy) > 0.5:
                cur = part.Placement
                part.Placement = Placement(
                    Vector(cur.Base.x + dx, cur.Base.y + dy, 0), cur.Rotation
                )
                FreeCAD.Console.PrintMessage(
                    f"    [place correction] {part.Label}: dx={dx:.3f} dy={dy:.3f}\n"
                )

            # FIX v13.4: tag NestSheetName — usato da _objects_for_sheet (strategia 1)
            if sheet_label is not None:
                try:
                    if not hasattr(part, 'NestSheetName'):
                        part.addProperty(
                            'App::PropertyString', 'NestSheetName', 'Nesting',
                            'Foglio di nesting assegnato'
                        )
                    part.NestSheetName = sheet_label
                except Exception as e_tag:
                    FreeCAD.Console.PrintWarning(
                        f"  [place] NestSheetName tag su {part.Label}: {e_tag}\n"
                    )

            # PERF+CORRETTEZZA (v15.7): registra l'oggetto reale in
            # corrispondenza della posizione (cx,cy) richiesta — la STESSA
            # usata da chi costruisce l'entry in sheet['rects'] (sia
            # _make_placed_entry che i moduli esterni come PairInterlock,
            # che piazzano i pezzi in stile "puzzle" chiamando _place_part
            # ma costruendo l'entry autonomamente). _place_part è l'unico
            # punto per cui passa OGNI piazzamento definitivo del motore,
            # quindi è la sede corretta per questa registrazione: niente
            # scansione di doc.Objects, niente Shape.copy() superflua,
            # niente chiave stantia se il pezzo viene poi ripiazzato altrove
            # (la nuova posizione sovrascrive semplicemente quella vecchia).
            self._placed_obj_by_key[(round(cx, 0), round(cy, 0))] = part
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"  [place] {part.Label}: {e}\n")

    def _make_sheet(self, doc, sheet_idx, x_off, y_off=0.0, size=None, stock=None):
        w, h = size if size else (self.sw, self.sh)
        col = (sheet_idx - 1) % self.grid_n_cols
        row = (sheet_idx - 1) // self.grid_n_cols
        pts = [Vector(x_off, y_off, 0), Vector(x_off+w, y_off, 0),
               Vector(x_off+w, y_off+h, 0), Vector(x_off, y_off+h, 0), Vector(x_off, y_off, 0)]
        wire = Part.makePolygon(pts)
        shaped = stock if stock and stock.get('contorno') else None
        if shaped:
            rings = [shaped['contorno']] + list(shaped.get('fori') or [])
            wires = [Part.makePolygon(
                [Vector(x_off + x, y_off + y, 0) for x, y in list(r) + [r[0]]])
                for r in rings]
            wire = wires[0] if len(wires) == 1 else Part.makeCompound(wires)
        name = f"Foglio_{sheet_idx:02d}"

        # FIX v13.7: legge le proprietà del template UNA VOLTA SOLA e le mette in cache
        # sull'istanza (_cached_template_props). In questo modo sopravvivono anche dopo
        # che il template originale viene rimosso dal documento (sheet_idx == 1).
        # La lettura avviene PRIMA di qualsiasi doc.removeObject().
        if not hasattr(self, '_cached_template_props'):
            self._cached_template_props = {}
            template = getattr(self, 'sheet_template', None)
            if template is not None:
                try:
                    if hasattr(template, 'PropertiesList'):
                        for prop in template.PropertiesList:
                            pg = template.getGroupOfProperty(prop)
                            if pg == "Sheet":
                                # getTypeOfProperty può restituire lista o stringa.
                                # Normalizziamo sempre a stringa per evitare IndexError su lista vuota.
                                # getTypeIdOfProperty restituisce la stringa tipo ('App::PropertyFloat' ecc.)
                                # getTypeOfProperty restituisce i FLAG (int/lista) — NON il tipo!
                                raw_type = template.getTypeIdOfProperty(prop)
                                ptype_str = str(raw_type) if raw_type else "App::PropertyString"
                                self._cached_template_props[prop] = {
                                    'type': ptype_str,
                                    'desc': template.getDocumentationOfProperty(prop),
                                    'value': getattr(template, prop)
                                }
                except Exception as e:
                    FreeCAD.Console.PrintWarning(f"  [make_sheet] errore lettura proprietà template: {e}\n")

        # FIX v13.5: quando si crea il primo foglio numerato (Foglio_01), rimuove
        # TUTTI i fogli CuttingSheet esistenti (incluso il foglio template "Foglio"
        # creato da SheetCommands._create_or_update_sheet) che altrimenti resterebbero
        # nel documento insieme a Foglio_01 causando duplicati nell'esportazione DXF.
        # (L'ExportDXFCommand usa hasattr(o,'SheetXOffset') per filtrare, ma è più
        # robusto non avere il template fantasma nel documento.)
        if sheet_idx == 1:
            for existing in list(doc.Objects):
                if hasattr(existing, 'SheetType') and existing.SheetType == "CuttingSheet":
                    if existing.Name != name:
                        try:
                            doc.removeObject(existing.Name)
                        except Exception:
                            pass

        old = doc.getObject(name)
        if old:
            try: doc.removeObject(name)
            except: pass
        obj = doc.addObject("Part::Feature", name)
        obj.Shape = wire

        # Usa la cache delle proprietà del template (già letta prima delle rimozioni)
        template_properties = self._cached_template_props

        # Apply stored properties to the new object
        for prop, data in template_properties.items():
            if not hasattr(obj, prop):
                obj.addProperty(data['type'],  # già normalizzato a stringa in _cached_template_props
                                prop, "Sheet", data['desc'])
            try:
                setattr(obj, prop, data['value'])
            except Exception as e:
                FreeCAD.Console.PrintWarning(f"  [make_sheet] copia proprietà template: {e}\n")

        # Proprietà minime garantite (sovrascrivono il template per il foglio specifico)
        # SheetXOffset e SheetYOffset sono le origini ASSOLUTE della cella nella griglia.
        # L'export DXF le sottrae per ottenere coordinate locali corrette.
        # GridCol / GridRow identificano la cella senza ambiguità.
        for prop, ptype, val in [
            ("SheetType",    "App::PropertyString", "CuttingSheet"),
            ("SheetWidth",   "App::PropertyFloat",  w),
            ("SheetHeight",  "App::PropertyFloat",  h),
            ("SheetXOffset", "App::PropertyFloat",  x_off),
            ("SheetYOffset", "App::PropertyFloat",  y_off),
            ("GridCol",      "App::PropertyInteger", col),
            ("GridRow",      "App::PropertyInteger", row),
        ]:
            if not hasattr(obj, prop):
                obj.addProperty(ptype, prop, "Sheet", "")
            setattr(obj, prop, val)

        # Voce di magazzino consumata da questo foglio (usata da "Conferma Taglio")
        stock_id = stock['id'] if stock else (self._first_stock_id if sheet_idx == 1 else '')
        if stock:
            for prop, ptype, val in [
                ("SheetMaterial",  "App::PropertyString", stock.get('materiale', '')),
                ("SheetThickness", "App::PropertyFloat",  float(stock.get('spessore', 0.0))),
            ]:
                if not hasattr(obj, prop):
                    obj.addProperty(ptype, prop, "Sheet", "")
                setattr(obj, prop, val)
        if not hasattr(obj, 'StockID'):
            obj.addProperty("App::PropertyString", "StockID", "Magazzino", "ID voce magazzino")
        obj.StockID = stock_id
        if not hasattr(obj, 'SheetContour'):
            obj.addProperty("App::PropertyString", "SheetContour", "Magazzino", "")
        obj.SheetContour = json.dumps(
            [shaped['contorno'], shaped.get('fori') or []]) if shaped else ''
        for prop, ptype, val in [
            ("RequestedWidth",   "App::PropertyFloat",  self._requested[0]),
            ("RequestedHeight",  "App::PropertyFloat",  self._requested[1]),
            ("RequestedStockID", "App::PropertyString", self._requested[2]),
            ("SheetChoice",      "App::PropertyString", self.sheet_choice),
        ]:
            if not hasattr(obj, prop):
                obj.addProperty(ptype, prop, "Magazzino", "")
            setattr(obj, prop, val)

        # Stile visivo uguale al primo foglio
        try:
            obj.ViewObject.LineColor = (0.0, 0.5, 1.0)
            obj.ViewObject.LineWidth = 2.0
        except Exception:
            pass

        # If this is the first sheet, update the sheet_template reference
        # to point to the newly created object, as the original might have been deleted.
        if sheet_idx == 1:
            self.sheet_template = obj

        return obj

    # ── collision / fit ───────────────────────────────────────────────────────

    @staticmethod
    def _is_pure_circle(part):
        """
        Ritorna (True, cx, cy, r) se il pezzo è un cerchio puro (solo edge circolari).
        Ritorna (False, 0, 0, 0) altrimenti.
        Usato per collision detection circolare precisa — evita di trattare un
        cerchio come un bounding box quadrato.
        """
        try:
            shape = part.Shape.copy()
            shape.Placement = Placement()
            circles = []
            for edge in shape.Edges:
                curve = getattr(edge, 'Curve', None)
                if curve is None:
                    return False, 0, 0, 0
                if hasattr(curve, 'Radius') and hasattr(curve, 'Center'):
                    r = float(curve.Radius)
                    exp = 2.0 * math.pi * r
                    if abs(edge.Length - exp) / max(exp, 1e-9) < 0.01:
                        circles.append((float(curve.Center.x), float(curve.Center.y), r))
                        continue
                return False, 0, 0, 0
            if len(circles) == 1:
                cx, cy, r = circles[0]
                return True, cx, cy, r
            if len(circles) > 1:
                circles.sort(key=lambda c: c[2], reverse=True)
                cx, cy, r = circles[0]
                return True, cx, cy, r
        except Exception:
            pass
        return False, 0, 0, 0

    @staticmethod
    def _get_circumscribed_radius(part):
        """
        Restituisce il raggio circoscritto SOLO se la shape e' genuinamente
        concava: cioe' se il raggio e' >15% piu' grande della meta' diagonale
        del bbox del contorno ESTERNO (escludendo cerchi-fori interni).

        FIX: usa il bbox del solo contorno esterno (linee/archi/spline),
        escludendo i cerchi chiusi (fori). In precedenza si usava
        part.Shape.BoundBox che include i fori: se i fori sono piccoli e vicini
        al bordo la bbox risulta molto ridotta, half_diag si sottostima, e il
        check cr > half_diag*1.15 scatta anche per forme convesse → zone di
        esclusione enormi → pezzi piccoli non trovano mai lo spazio libero.
        """
        try:
            if hasattr(part, 'CircRadius') and float(part.CircRadius) > 0:
                cr = float(part.CircRadius)
                cx_p = float(part.CircCenterX) if hasattr(part, 'CircCenterX') else None
                cy_p = float(part.CircCenterY) if hasattr(part, 'CircCenterY') else None
                try:
                    shape = part.Shape.copy()
                    shape.Placement = Placement()
                    non_circle_edges = []
                    for edge in shape.Edges:
                        curve = getattr(edge, 'Curve', None)
                        if curve is None:
                            non_circle_edges.append(edge)
                            continue
                        if hasattr(curve, 'Radius'):
                            r_e = float(curve.Radius)
                            exp = 2.0 * math.pi * r_e
                            if abs(edge.Length - exp) / max(exp, 1e-9) < 0.01:
                                continue
                        non_circle_edges.append(edge)
                    if non_circle_edges:
                        xmin = min(e.BoundBox.XMin for e in non_circle_edges)
                        xmax = max(e.BoundBox.XMax for e in non_circle_edges)
                        ymin = min(e.BoundBox.YMin for e in non_circle_edges)
                        ymax = max(e.BoundBox.YMax for e in non_circle_edges)
                        xl = xmax - xmin
                        yl = ymax - ymin
                    else:
                        bb = part.Shape.BoundBox
                        xl, yl = bb.XLength, bb.YLength
                    half_diag = math.sqrt(xl ** 2 + yl ** 2) / 2.0
                except Exception:
                    half_diag = cr
                if cr > half_diag * 1.15:
                    return cr, cx_p, cy_p
        except Exception:
            pass
        return None, None, None

    def _make_placed_entry(self, part, cx, cy, w, h, angle):
        """
        Costruisce la tupla da inserire in placed_rects dopo il posizionamento.

        Priorita':
          1. Shape genuinamente concava (CircRadius >> diag/2) -> 'circumscribed'
          2. Cerchio puro geometrico -> 'circle'
          3. Default: bbox rettangolare (corretto per forme convesse regolari)

        FIX (coerenza gap-per-pezzo): l'entry porta ora anche il Gap mm
        proprio del pezzo (ultimo elemento della tupla), cosi' _collides()
        può rispettare il gap del pezzo GIA' PIAZZATO invece di applicare
        solo quello del pezzo che si sta cercando di posizionare in quel
        momento (anomalia: due pezzi con Gap mm diversi ottenevano una
        spaziatura che dipendeva da quale dei due veniva piazzato per
        ultimo, anziche' dal massimo dei due gap richiesti).
        """
        own_gap = self._gap_for(part)

        circ_r, _, _ = self._get_circumscribed_radius(part)
        if circ_r is not None:
            return (cx, cy, w, h, 'circumscribed', circ_r, own_gap)

        is_c, _, _, cr = self._is_pure_circle(part)
        if is_c and angle == 0:
            return (cx, cy, w, h, 'circle', cr, own_gap)

        return (cx, cy, w, h, own_gap)

    def _collides(self, cx, cy, w, h, placed_rects, incoming_r=None, gap=None):

        """
        True se il pezzo da posizionare (cx,cy,w,h) sovrappone qualcosa in placed_rects.

        placed_rects entries supportate:
          (rcx, rcy, rw, rh)                                  → piazzato: bbox rett. (legacy, senza gap proprio)
          (rcx, rcy, rw, rh, own_gap)                         → piazzato: bbox rett.
          (rcx, rcy, rw, rh, 'circle', r)                     → piazzato: cerchio puro (legacy)
          (rcx, rcy, rw, rh, 'circle', r, own_gap)            → piazzato: cerchio puro
          (rcx, rcy, rw, rh, 'circumscribed', r)              → piazzato: cerchio circoscritto (legacy)
          (rcx, rcy, rw, rh, 'circumscribed', r, own_gap)     → piazzato: cerchio circoscritto

        incoming_r (opzionale): se il pezzo ENTRANTE ha anch'esso un cerchio
        circoscritto, lo si passa qui per collision circle-vs-circle precisa.
        gap (opzionale): sovrascrive self.gap_between per questo pezzo specifico
        (il gap del pezzo ENTRANTE/candidato).

        FIX (coerenza gap-per-pezzo): la distanza minima rispettata verso
        ciascun pezzo già piazzato è ora max(gap_candidato, gap_pezzo_piazzato)
        invece del solo gap del candidato. Prima, due pezzi con Gap mm
        diversi ottenevano una spaziatura che dipendeva da QUALE dei due
        veniva piazzato per ultimo (asimmetrico e non deterministico); ora
        il gap effettivo è sempre il massimo richiesto dai due, a
        prescindere dall'ordine di piazzamento.
        """
        g_cand = gap if gap is not None else self.gap_between
        hw  = w / 2.0
        hh  = h / 2.0
        for entry in placed_rects:
            rcx, rcy, rw, rh = entry[0], entry[1], entry[2], entry[3]
            tag = None
            placed_r = None
            own_gap = None
            if len(entry) >= 6 and isinstance(entry[4], str):
                tag = entry[4]
                placed_r = entry[5]
                if len(entry) > 6:
                    own_gap = entry[6]
            elif len(entry) == 5 and isinstance(entry[4], (int, float)):
                own_gap = entry[4]
            g = max(g_cand, own_gap) if own_gap is not None else g_cand

            if tag in ('circle', 'circumscribed'):
                if incoming_r is not None:
                    # Cerchio vs cerchio: basta distanza tra centri
                    dist = math.sqrt((cx - rcx) ** 2 + (cy - rcy) ** 2)
                    if dist < incoming_r + placed_r + g - 1e-6:
                        return True
                else:
                    # Bbox entrante vs cerchio piazzato
                    dx = max(0.0, abs(cx - rcx) - hw)
                    dy = max(0.0, abs(cy - rcy) - hh)
                    if math.sqrt(dx * dx + dy * dy) < placed_r + g - 1e-6:
                        return True
            else:
                if incoming_r is not None:
                    # Cerchio entrante vs bbox piazzato
                    dx = max(0.0, abs(cx - rcx) - rw / 2.0)
                    dy = max(0.0, abs(cy - rcy) - rh / 2.0)
                    if math.sqrt(dx * dx + dy * dy) < incoming_r + g - 1e-6:
                        return True
                else:
                    overlap_x = abs(cx - rcx) < (w + rw) / 2.0 + g - 1e-6
                    overlap_y = abs(cy - rcy) < (h + rh) / 2.0 + g - 1e-6
                    if overlap_x and overlap_y:
                        return True
        return False

    def _in_sheet(self, cx, cy, w, h, x_off, y_off=0.0):
        """True se il rettangolo sta dentro il foglio (rispettando border_margin)."""
        bm = self.border_margin
        hw, hh = w / 2.0, h / 2.0
        return (cx - hw >= x_off + bm - 1e-6 and
                cy - hh >= y_off + bm - 1e-6 and
                cx + hw <= x_off + self.sw - bm + 1e-6 and
                cy + hh <= y_off + self.sh - bm + 1e-6)

    # ── algoritmo griglia uniforme ────────────────────────────────────────────

    def _grid_positions(self, w, h, x_off, y_off=0.0):
        """
        Genera tutte le posizioni valide in griglia regolare per un pezzo (w x h).
        FIX BUG #5: ordinate per riga (y crescente poi x crescente) → BL-first.
        L'ordine precedente (x poi y = colonne first) causava un riempimento
        non ottimale con pezzi misti e potenziali sovrapposizioni nelle griglie
        individuali di pezzi di dimensioni diverse.
        """
        bm = self.border_margin
        g  = self.gap_between
        hw, hh = w / 2.0, h / 2.0

        y = y_off + bm + hh
        while y + hh <= y_off + self.sh - bm + 1e-6:
            x = x_off + bm + hw
            while x + hw <= x_off + self.sw - bm + 1e-6:
                yield (x, y)
                x += w + g
            y += h + g

    # ── Head-to-tail nesting (v14.1) ─────────────────────────────────────────
    #
    # PROBLEMA: pezzi con sagoma concava (es. piano-lavoro a forma di L, 1889×1155 mm
    # su foglio 2440×1220 mm) entrano da soli nel foglio ma la loro BBOX copre quasi
    # tutta la superficie. Il BLF apre un secondo foglio inutilmente, ignorando che
    # la cavità concava lascia «tasche» in cui un secondo pezzo ruotato 180° si
    # incastra perfettamente (tecnica head-to-tail usata in Metallix/Nest-Professor).
    #
    # SOLUZIONE — rasterizzazione della sagoma reale:
    # Al contrario di una griglia bbox (insufficiente perché le due bbox si
    # sovrappongono deliberatamente), qui si rasterizza la SAGOMA REALE del pezzo
    # su una griglia a HTT_GRID_MM mm/cella. Una cella è occupata solo se
    # il materiale reale la copre — le zone vuote della concavità rimangono libere.
    # Il secondo pezzo (ruotato 180°) viene anch'esso rasterizzato e si cerca una
    # traslazione tale che le celle piene dei due pezzi non si sovrappongano mai.
    #
    # Algoritmo:
    #   1. Rasterizza pezzo 1 già piazzato → occupancy_grid (True = materiale)
    #   2. Rasterizza pezzo 2 a 180° → shape_grid (True = materiale)
    #   3. Scansione BL-first: per ogni offset (dx, dy) verifica che
    #      shape_grid traslata non collida con occupancy_grid
    #   4. Al primo offset valido: piazza il pezzo con angle=180°

    HTT_GRID_MM_BASE = 8.0   # risoluzione minima desiderata (mm/cella)
    HTT_MAX_CELLS    = 80_000  # max celle griglia foglio — oltre si scala la risoluzione

    # Qualunque foro/cavità reale con diametro equivalente sotto questa soglia
    # viene trattato come materiale pieno (nessun pezzo ci verrà infilato
    # dentro, né verrà considerato una cavità da riempire). Oltre a essere
    # realistico (un foro di 40-50mm raramente ospita un pezzo utile), evita
    # tutto il costo — ricerca CAVITÀ, esclusione da COMPACT-FAST, ecc. —
    # generato da fori piccoli su pezzi come rondelle/"shaiba". Modificabile
    # a runtime: engine.MIN_FILLABLE_HOLE_MM = <valore in mm>.
    MIN_FILLABLE_HOLE_MM = 60.0

    @property
    def HTT_GRID_MM(self):
        """Risoluzione adattiva: scala automaticamente per non superare HTT_MAX_CELLS.
        Evita freeze su pezzi grandi (es. mezzaluna r=1250mm su foglio 2500x1250)."""
        res = self.HTT_GRID_MM_BASE
        fc = int(math.ceil(self._res_w / res)) + 2
        fr = int(math.ceil(self._res_h / res)) + 2
        if fc * fr > self.HTT_MAX_CELLS:
            scale = math.sqrt(fc * fr / self.HTT_MAX_CELLS)
            res = res * scale
        return res

    def _fill_small_holes(self, grid, cols, rows, res):
        """
        Individua le regioni di cella "vuota" (False) racchiuse interamente
        da materiale (non raggiungibili dal bordo della griglia = fori reali,
        non lo spazio esterno alla sagoma) e le riempie (True) se il loro
        diametro equivalente è sotto MIN_FILLABLE_HOLE_MM.

        Un foro piccolo (es. 47mm su una rondella) non è una cavità utile da
        sfruttare per altri pezzi: trattarlo come pieno evita sia di offrirlo
        come host a _try_fit_in_cavity, sia — per il pezzo stesso, quando ci
        finisce dentro un altro — tutte le complicazioni viste (COMPACT-FAST
        lento, scansioni sprecate). Complessità O(righe×colonne), trascurabile
        alle risoluzioni di griglia usate qui.
        """
        thr = getattr(self, 'MIN_FILLABLE_HOLE_MM', 0.0)
        if thr <= 0.0 or not grid or cols <= 0 or rows <= 0:
            return grid
        try:
            from collections import deque
            free = [[not grid[r][c] for c in range(cols)] for r in range(rows)]
            reached = [[False] * cols for _ in range(rows)]
            dq = deque()

            def _seed(r, c):
                if 0 <= r < rows and 0 <= c < cols and free[r][c] and not reached[r][c]:
                    reached[r][c] = True
                    dq.append((r, c))

            for c in range(cols):
                _seed(0, c)
                _seed(rows - 1, c)
            for r in range(rows):
                _seed(r, 0)
                _seed(r, cols - 1)
            while dq:
                r, c = dq.popleft()
                for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    _seed(r + dr, c + dc)

            # Celle libere MAI raggiunte dal bordo = fori reali racchiusi.
            labeled = [[0] * cols for _ in range(rows)]
            next_label = 0
            cell_area = res * res
            for r in range(rows):
                for c in range(cols):
                    if free[r][c] and not reached[r][c] and labeled[r][c] == 0:
                        _pump_gui_events()
                        if self._cancel_check is not None:
                            try:
                                if self._cancel_check():
                                    raise NestingCancelled()
                            except NestingCancelled:
                                raise
                            except Exception:
                                pass
                        next_label += 1
                        comp = [(r, c)]
                        labeled[r][c] = next_label
                        qi = 0
                        while qi < len(comp):
                            cr, cc = comp[qi]
                            qi += 1
                            for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                                nr, nc = cr + dr, cc + dc
                                if (0 <= nr < rows and 0 <= nc < cols and
                                        free[nr][nc] and not reached[nr][nc] and
                                        labeled[nr][nc] == 0):
                                    labeled[nr][nc] = next_label
                                    comp.append((nr, nc))
                        area_mm2 = len(comp) * cell_area
                        equiv_diam = 2.0 * math.sqrt(area_mm2 / math.pi)
                        if equiv_diam < thr:
                            for (rr, cc) in comp:
                                grid[rr][cc] = True
            return grid
        except NestingCancelled:
            raise
        except Exception:
            return grid

    def _rasterize_shape(self, part, angle, res):
        """
        Rasterizza la sagoma reale del pezzo su una griglia booleana.
        Restituisce (grid, cols, rows, w_real, h_real):
          - grid[row][col] = True se quella cella contiene materiale
          - cols, rows: dimensioni della griglia
          - w_real, h_real: bbox reale della shape (mm)

        Strategia: discretizza TUTTI i loop del contorno, inclusi i cerchi
        chiusi che rappresentano fori interni. Per ogni cella verifica il
        centro con ray-casting even/odd su tutti i loop: le cavità risultano
        quindi realmente libere e possono essere riempite da pezzi più piccoli.
        """
        # PERF FIX (v15.6): la rasterizzazione (shape.copy + discretize +
        # ray-casting) è pesante; una stessa forma+angolo+placement viene
        # richiesta più volte (ogni volta che _build_real_occupancy viene
        # ricostruita per un nuovo pezzo). La cachiamo per nome oggetto +
        # rotazione corrente del Placement + angolo richiesto + risoluzione:
        # se il pezzo viene ri-piazzato con una rotazione diversa la chiave
        # cambia automaticamente e non si legge un risultato stantio.
        try:
            current_rot_probe = self._placement_rotation_deg(part)
        except Exception:
            current_rot_probe = 0.0
        _cache_key = (getattr(part, 'Name', id(part)),
                      round(current_rot_probe, 3), round(angle, 3), round(res, 4))
        _cached = self._rasterize_cache.get(_cache_key)
        if _cached is not None:
            return _cached

        try:
            shape = part.Shape.copy()
            # FIX v15.5: legge la rotazione Placement PRIMA di azzerarla,
            # poi applica total_angle = placement_rot + angolo richiesto.
            # Senza questo fix, una mezzaluna con Placement=135° veniva
            # rasterizzata a 0°+angle invece di 135°+angle → head-to-tail falliva.
            current_rot = current_rot_probe
            shape.Placement = Placement()
            total_angle = (current_rot + angle) % 360.0
            if total_angle != 0.0:
                shape.rotate(Vector(0, 0, 0), Vector(0, 0, 1), total_angle)

            # Raccoglie i LOOP reali delle facce 2D.
            # FIX FILL-HOLE: usare shape.Edges su una solida estrusa può
            # contare due volte lo stesso contorno (faccia superiore + inferiore)
            # e annullare il parity test. Usiamo invece i Wires della faccia
            # planare principale: outer wire + inner wires (fori/cavità).
            loops = []
            try:
                faces = list(getattr(shape, 'Faces', []) or [])
                if faces:
                    # Per una lamiera scegliamo la faccia di area maggiore.
                    face = max(faces, key=lambda f: float(getattr(f, 'Area', 0.0)))
                    loops = list(getattr(face, 'Wires', []) or [])
            except Exception:
                loops = []
            if not loops:
                try:
                    loops = list(getattr(shape, 'Wires', []) or [])
                except Exception:
                    loops = []

            # Fallback finale per DXF composti da edge senza Face/Wire.
            if not loops:
                loops = [[e] for e in (getattr(shape, 'Edges', []) or [])]

            segments = []
            for wire in loops:
                # FIX: il fallback "DXF composto da edge senza Face/Wire"
                # (poco sopra) costruisce loops come [[edge], [edge], ...],
                # cioè liste Python, non oggetti Part.Wire. Una lista non ha
                # l'attributo 'OrderedEdges', ma getattr(..., default) NON
                # solleva mai un'eccezione se l'attributo manca: restituisce
                # semplicemente il default ([]). Il ramo `except` che
                # gestiva correttamente le liste non scattava quindi MAI,
                # e ogni "loop" fallback (incluso il cerchio del foro)
                # veniva silenziosamente scartato: il pezzo risultava
                # rasterizzato come un rettangolo pieno, senza foro.
                if isinstance(wire, (list, tuple)):
                    edges = list(wire)
                else:
                    edges = list(getattr(wire, 'OrderedEdges', None) or [])
                    if not edges:
                        edges = list(getattr(wire, 'Edges', None) or [])
                for edge in edges:
                    try:
                        npts = max(4, min(int(edge.Length / max(res, 0.1)) + 2, 96))
                        pts = edge.discretize(npts)
                        for i in range(len(pts) - 1):
                            segments.append(((pts[i].x, pts[i].y),
                                             (pts[i+1].x, pts[i+1].y)))
                    except Exception:
                        try:
                            vs = edge.Vertexes
                            if len(vs) >= 2:
                                segments.append(((vs[0].Point.x, vs[0].Point.y),
                                                 (vs[-1].Point.x, vs[-1].Point.y)))
                        except Exception:
                            pass

            if not segments:
                # Fallback: usa bbox intera
                w, h = self._bbox(part, angle)
                cols = max(1, int(math.ceil(w / res)))
                rows = max(1, int(math.ceil(h / res)))
                _result = [[True]*cols for _ in range(rows)], cols, rows, w, h
                self._rasterize_cache[_cache_key] = _result
                return _result

            # BBox del contorno
            all_x = [p[0] for seg in segments for p in seg]
            all_y = [p[1] for seg in segments for p in seg]
            xmin, xmax = min(all_x), max(all_x)
            ymin, ymax = min(all_y), max(all_y)
            w_real = xmax - xmin
            h_real = ymax - ymin

            cols = max(1, int(math.ceil(w_real / res)) + 1)
            rows = max(1, int(math.ceil(h_real / res)) + 1)
            grid = [[False]*cols for _ in range(rows)]

            # Ray-casting vettorizzato: usa numpy se disponibile per 10-50x speedup
            try:
                import numpy as np
                # Converti segmenti in array numpy
                segs = np.array(segments, dtype=float)  # (N, 2, 2)
                x1s, y1s = segs[:, 0, 0], segs[:, 0, 1]
                x2s, y2s = segs[:, 1, 0], segs[:, 1, 1]
                dy_segs = y2s - y1s
                dx_segs = x2s - x1s

                py_arr = ymin + (np.arange(rows) + 0.5) * res
                px_arr = xmin + (np.arange(cols) + 0.5) * res

                grid_np = np.zeros((rows, cols), dtype=bool)
                for ri in range(rows):
                    # PERF/UI FIX: questo era l'unico ciclo pesante del motore
                    # SENZA alcun pump della GUI né controllo Stop — su un
                    # contorno complesso (molti archi/segmenti, tipico di DXF
                    # dettagliati) una singola chiamata a _rasterize_shape può
                    # durare a lungo da sola, e per tutta la sua durata la
                    # finestra restava totalmente congelata (niente repaint,
                    # Stop incluso), anche con i _tick() aggiunti nei cicli
                    # più esterni (FILL-HOLE/GAP-FILL/ricerca fit), che non
                    # vengono mai raggiunti finché questa chiamata non torna.
                    _pump_gui_events()
                    if self._cancel_check is not None:
                        try:
                            if self._cancel_check():
                                raise NestingCancelled()
                        except NestingCancelled:
                            raise
                        except Exception:
                            pass
                    py = py_arr[ri]
                    # Segmenti che attraversano la riga py
                    mask = ((np.minimum(y1s, y2s) <= py) &
                            (py < np.maximum(y1s, y2s)) &
                            (np.abs(dy_segs) > 1e-9))
                    if not np.any(mask):
                        continue
                    xi_arr = x1s[mask] + (py - y1s[mask]) * dx_segs[mask] / dy_segs[mask]
                    # Per ogni cella: conta segmenti con xi > px
                    crosses = np.sum(xi_arr[:, None] > px_arr[None, :], axis=0)
                    grid_np[ri] = (crosses % 2 == 1)
                grid = grid_np.tolist()
            except ImportError:
                # Fallback Python puro (più lento)
                for ri in range(rows):
                    _pump_gui_events()
                    if self._cancel_check is not None:
                        try:
                            if self._cancel_check():
                                raise NestingCancelled()
                        except NestingCancelled:
                            raise
                        except Exception:
                            pass
                    py = ymin + (ri + 0.5) * res
                    for ci in range(cols):
                        px = xmin + (ci + 0.5) * res
                        crosses = 0
                        for (x1, y1), (x2, y2) in segments:
                            if min(y1, y2) <= py < max(y1, y2):
                                if abs(y2 - y1) > 1e-9:
                                    xi = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
                                    if xi > px:
                                        crosses += 1
                        grid[ri][ci] = (crosses % 2 == 1)

            grid = self._fill_small_holes(grid, cols, rows, res)
            _result = grid, cols, rows, w_real, h_real
            self._rasterize_cache[_cache_key] = _result
            return _result

        except NestingCancelled:
            # FIX: senza questo except dedicato, il broad "except Exception"
            # sotto intercettava anche lo Stop richiesto durante la
            # rasterizzazione e lo trasformava in un silenzioso fallback a
            # bbox piena — l'utente premeva Stop e il nesting proseguiva.
            raise
        except Exception:
            # Fallback robusto: bbox piena
            w, h = self._bbox(part, angle)
            if not w or not h:
                _result = None, 0, 0, 0, 0
                self._rasterize_cache[_cache_key] = _result
                return _result
            cols = max(1, int(math.ceil(w / res)))
            rows = max(1, int(math.ceil(h / res)))
            _result = [[True]*cols for _ in range(rows)], cols, rows, w, h
            self._rasterize_cache[_cache_key] = _result
            return _result

    def _try_head_to_tail(self, part, sheets, sheet_i=0):
        """
        Tenta di piazzare `part` ruotato di 180° nello stesso foglio sheet_i
        usando la rasterizzazione della sagoma reale (no-fit polygon approssimato).

        FIX v14.1 — HEAD-TO-TAIL con sagoma reale:
        Rasterizza sia il pezzo da piazzare (a 180°) sia l'occupazione corrente
        del foglio (ricavata dai pezzi già piazzati rasterizzati individualmente).
        Scansiona BL-first le posizioni valide dove la sagoma del nuovo pezzo
        non collide con nessuna sagoma esistente NÉ con i bordi del foglio.

        Restituisce True e piazza il pezzo se riesce, False altrimenti.
        """
        FreeCAD.Console.PrintMessage(
            f"  [HTT] Tentativo head-to-tail 180° per {part.Label} sul foglio {sheet_i+1}...\n"
        )

        res   = self.HTT_GRID_MM   # adattiva via property
        bm    = self.border_margin
        g     = self._gap_for(part)   # rispetta il Gap mm per-pezzo, non solo quello globale
        s     = sheets[sheet_i]
        x_off = s['x_off']
        y_off = s.get('y_off', 0.0)

        # PERF FIX: questa funzione ricostruiva da zero, ad OGNI chiamata,
        # l'intera griglia di occupazione del foglio (bordo + rasterizzazione
        # + dilatazione per il gap di ciascun pezzo già piazzato), in puro
        # Python, senza nessuna cache. Con molti pezzi che richiedono
        # head-to-tail (forme concave come T, dogbone, forme con fori) il
        # costo cresce O(pezzi_già_piazzati) per chiamata e O(pezzi²) in
        # totale su tutto il nesting — la causa dei minuti di "preparazione"
        # con lotti di 30-50+ pezzi. _build_real_occupancy() fa lo stesso
        # identico lavoro ma è già cachata per (risoluzione, n. rects): se lo
        # stato del foglio non è cambiato da un'altra chiamata precedente
        # (gap-fill/cavità/head-to-tail su un altro pezzo), il costo diventa
        # O(1) invece di O(n). Nota: usa il gap GLOBALE per il margine del
        # foglio (come già fa il resto del motore) invece del gap del
        # candidato — differenza trascurabile in pratica.
        occupied_cached, f_cols, f_rows = self._build_real_occupancy(s, res)
        # Copia mutabile: questa funzione non deve alterare la griglia cachata
        # (il candidato non è ancora piazzato, la scansione è solo esplorativa).
        occupied = [row[:] for row in occupied_cached]

        # Rasterizza il pezzo da piazzare (ruotato 180°)
        p_grid, p_cols, p_rows, pw, ph = self._rasterize_shape(part, 180, res)
        if p_grid is None or p_cols == 0:
            FreeCAD.Console.PrintMessage("  [HTT] Rasterizzazione fallita, skip.\n")
            return False

        # Verifica che la bbox a 180° entri nel foglio
        sw, sh = self._sheet_size(s)
        if (pw > sw - 2*bm or ph > sh - 2*bm):
            FreeCAD.Console.PrintMessage(
                f"  [HTT] {pw:.0f}×{ph:.0f} non entra nel foglio {sw:.0f}×{sh:.0f}\n"
            )
            return False

        # FIX (coerenza gap-per-pezzo): gonfia anche la sagoma del CANDIDATO
        # per il proprio Gap mm (`g`, già letto sopra) prima di cercare il
        # fit, cosi' la spaziatura finale rispetta sia il gap del vicino
        # (già incluso in `occupied`) sia quello del pezzo che si sta
        # piazzando — prima veniva rispettato solo quello del vicino.
        p_grid_pad, p_cols_pad, p_rows_pad, pad = self._dilate_grid_by_gap(
            p_grid, p_cols, p_rows, g, res)
        pw_pad = pw + 2 * pad * res
        ph_pad = ph + 2 * pad * res

        # Scansione BL-first: cerca offset (oc, or) tale che p_grid traslato non collida
        # con la griglia di occupazione, dentro i margini del foglio.
        # FIX v16: prima era un quadruplo ciclo Python puro qui duplicato a mano
        # (mai vettorizzato, indipendentemente da numpy). Ora riusa
        # _find_fit_in_occupancy(), che ha il collision-check vettorizzato con
        # numpy quando disponibile (10-100x più veloce sulla stessa identica
        # logica di margini/bordo).
        pos = self._find_fit_in_occupancy(
            occupied, p_grid_pad, p_cols_pad, p_rows_pad, pw_pad, ph_pad, f_cols, f_rows,
            size=(sw, sh))
        if pos is not None:
            best_oc_pad, best_or_pad = pos
        else:
            best_oc_pad, best_or_pad = None, None

        if best_oc_pad is None:
            FreeCAD.Console.PrintMessage("  [HTT] Nessun fit trovato.\n")
            return False

        # Corner BL della sagoma reale (non paddata): +pad celle su
        # entrambi gli assi rispetto al corner della sagoma paddata
        # (padding simmetrico attorno alla sagoma originale).
        best_oc = best_oc_pad + pad
        best_or = best_or_pad + pad

        # Converti corner BL in centro pezzo (coordinate assolute)
        lx_bl = best_oc * res
        ly_bl = best_or * res
        cx = x_off + lx_bl + pw / 2.0
        cy = y_off + ly_bl + ph / 2.0

        self._place_part(part, cx, cy, 180,
                         sheet_label=s.get('label'))
        w180, h180 = self._bbox(part, 180)
        entry = self._make_placed_entry(part, cx, cy, w180 or pw, h180 or ph, 180)
        s['rects'].append(entry)
        FreeCAD.Console.PrintMessage(
            f"  ✓ {part.Label} → foglio {sheet_i+1} [head-to-tail 180°]"
            f" ({cx:.0f},{cy:.0f}) {pw:.0f}×{ph:.0f}\n"
        )
        return True

    # ── Gap-fill inter-pezzo (v14.3) ─────────────────────────────────────────
    #
    # Dopo che il BLF ha posizionato tutti i pezzi grandi, rimangono spazi
    # irregolari tra i contorni REALI dei pezzi. Il normale collision check a
    # bbox non vede questi vuoti perché marca l'intero rettangolo come occupato.
    # Qui usiamo la rasterizzazione reale per trovare e sfruttare questi spazi.

    def _mark_entry_into_occupancy(self, sheet, entry, occupied, f_cols, f_rows, res):
        """Marca UN SOLO pezzo già piazzato (rasterizzazione reale + gap, o
        bbox di fallback) nella griglia `occupied`, mutandola in place.
        Estratto da _build_real_occupancy per poter essere richiamato sia
        nella costruzione completa sia in quella incrementale (vedi sotto).
        """
        rcx, rcy, rw, rh = entry[0], entry[1], entry[2], entry[3]
        x_off = sheet['x_off']
        y_off = sheet.get('y_off', 0.0)
        lx = rcx - x_off
        ly = rcy - y_off

        doc_objects_by_center = self._placed_obj_by_key
        placed_obj = doc_objects_by_center.get((round(rcx, 0), round(rcy, 0)))
        real_rasterized = False

        if placed_obj is not None:
            try:
                e_grid, e_cols, e_rows, ew, eh = self._rasterize_shape(
                    placed_obj, 0, res)
                if e_grid and e_cols > 0:
                    oc  = max(0, int((lx - ew / 2) / res))
                    or0 = max(0, int((ly - eh / 2) / res))
                    g_piece = self._gap_for(placed_obj)
                    g_cells = max(1, int(math.ceil(g_piece / res)))
                    for ri in range(e_rows):
                        _pump_gui_events()
                        for ci in range(e_cols):
                            if e_grid[ri][ci]:
                                for dri in range(-g_cells, g_cells + 1):
                                    for dci in range(-g_cells, g_cells + 1):
                                        fi = or0 + ri + dri
                                        fj = oc  + ci + dci
                                        if 0 <= fi < f_rows and 0 <= fj < f_cols:
                                            occupied[fi][fj] = True
                    real_rasterized = True
            except Exception:
                pass

        if not real_rasterized:
            g = self.gap_between
            g_fallback = self._gap_for(placed_obj) if placed_obj is not None else g
            if isinstance(entry, Blocked):
                g_fallback = g + res
            hw = rw / 2.0 + g_fallback
            hh = rh / 2.0 + g_fallback
            c0 = max(0, int((lx - hw) / res))
            c1 = min(f_cols - 1, int(math.ceil((lx + hw) / res)))
            r0 = max(0, int((ly - hh) / res))
            r1 = min(f_rows - 1, int(math.ceil((ly + hh) / res)))
            for ri in range(r0, r1 + 1):
                for ci in range(c0, c1 + 1):
                    occupied[ri][ci] = True

    def _build_real_occupancy(self, sheet, res):
        """
        Costruisce la griglia booleana di occupazione per un foglio,
        usando la sagoma REALE di ciascun pezzo già piazzato (non la bbox).

        CACHE INCREMENTALE (perf fix): sheet['rects'] cresce SOLO per
        append durante il piazzamento (mai rimozioni/riordini prima della
        fase COMPACT finale, che avviene dopo l'ultima chiamata utile a
        questa funzione). Quindi, se la cache esiste già con la stessa
        risoluzione e un numero di rects INFERIORE a quello attuale, non
        serve ricostruire tutto da zero: si marcano nella STESSA griglia
        solo i pezzi aggiunti dall'ultima chiamata.
        PRIMA di questa fix, ogni chiamata con un pezzo in più ripartiva
        da zero (bordo + rasterizzazione+dilatazione di TUTTI i pezzi già
        piazzati), rendendo il costo totale su un intero nesting O(n²) nel
        numero di pezzi — con lotti di 30-50+ pezzi (specie forme concave
        che passano spesso da qui via head-to-tail/cavità/gap-fill) questo
        da solo spiegava minuti di attesa. Ora ogni pezzo viene rasterizzato
        e marcato nella griglia UNA SOLA VOLTA in tutto il run: costo totale
        O(n).

        Restituisce (occupied, f_cols, f_rows):
          occupied[ri][ci] = True se la cella è occupata (materiale o bordo+gap)
        """
        rects = sheet['rects']
        cache = sheet.get('_occ_cache')

        if cache is not None and cache.get('res') == res:
            n_cached = cache.get('n_rects', 0)
            if n_cached == len(rects):
                return cache['occupied'], cache['f_cols'], cache['f_rows']
            if n_cached < len(rects):
                occupied = cache['occupied']
                f_cols   = cache['f_cols']
                f_rows   = cache['f_rows']
                for entry in rects[n_cached:]:
                    self._mark_entry_into_occupancy(
                        sheet, entry, occupied, f_cols, f_rows, res)
                cache['n_rects'] = len(rects)
                return occupied, f_cols, f_rows
            # n_cached > len(rects): i rects sono stati resettati/rimossi
            # (caso anomalo) — cade nel ricalcolo completo sotto.

        bm   = self.border_margin
        g    = self.gap_between   # gap globale: usato per i bordi del foglio
        bm_g = bm + g
        sw, sh = self._sheet_size(sheet)
        f_cols = int(math.ceil(sw / res)) + 2
        f_rows = int(math.ceil(sh / res)) + 2
        occupied = [[False] * f_cols for _ in range(f_rows)]

        # Marca bordi (border_margin + gap)
        for ri in range(f_rows):
            _pump_gui_events()
            for ci in range(f_cols):
                px = ci * res
                py = ri * res
                if (px < bm_g or py < bm_g or
                        px > sw - bm_g or py > sh - bm_g):
                    occupied[ri][ci] = True

        for entry in rects:
            self._mark_entry_into_occupancy(
                sheet, entry, occupied, f_cols, f_rows, res)

        # Salva in cache per riuso
        sheet['_occ_cache'] = {
            'res': res, 'n_rects': len(rects),
            'occupied': occupied, 'f_cols': f_cols, 'f_rows': f_rows,
        }
        return occupied, f_cols, f_rows

    @staticmethod
    def _first_free_fit(occupied, p_grid, oc_min, oc_max, or_min, or_max):
        """
        Primo (or_, oc) in ordine bottom-left (prima or_ poi oc) in cui p_grid
        non si sovrappone a nessuna cella occupata, cercando in
        [or_min..or_max] x [oc_min..oc_max]. Cross-correlazione via FFT: una
        sola operazione numpy al posto di migliaia di confronti a finestra
        scorrevole (risultato identico, ~15x piu' veloce). Solleva ImportError
        se numpy manca: il chiamante ripiega sul ciclo classico.
        """
        import numpy as np
        occ = np.asarray(occupied, dtype=np.float64)
        p = np.asarray(p_grid, dtype=np.float64)
        F_r, F_c = occ.shape
        p_r, p_c = p.shape
        s = (F_r + p_r, F_c + p_c)
        corr = np.fft.irfft2(np.fft.rfft2(occ, s) * np.conj(np.fft.rfft2(p, s)), s)
        sub = corr[or_min:or_max + 1, oc_min:oc_max + 1]
        flat = np.flatnonzero(sub < 0.5)
        if flat.size == 0:
            return None
        i = int(flat[0])
        w = sub.shape[1]
        return oc_min + (i % w), or_min + (i // w)

    def _find_fit_in_occupancy_bounded(self, occupied, p_grid, p_cols, p_rows,
                                       f_cols, f_rows, oc_min, oc_max, or_min, or_max):
        """
        Come _find_fit_in_occupancy ma con limiti di scansione ESPLICITI
        invece che calcolati dai margini dell'intero foglio.

        Usato da _try_fit_in_cavity per restringere la ricerca alla sola
        bbox di un pezzo già piazzato: senza questo limite, la ricerca
        "prima cella libera in basso a sinistra" trova quasi sempre spazio
        aperto generico altrove sul foglio (più in basso/sinistra della
        cavità stessa) invece del foro che si vuole davvero riempire.
        """
        oc_min = max(0, oc_min)
        or_min = max(0, or_min)
        oc_max = min(f_cols - p_cols, oc_max)
        or_max = min(f_rows - p_rows, or_max)

        if oc_max < oc_min or or_max < or_min:
            return None

        try:
            return self._first_free_fit(occupied, p_grid, oc_min, oc_max, or_min, or_max)
        except ImportError:
            pass
        except Exception:
            pass  # anomalia FFT: si ripiega sul ciclo classico

        try:
            import numpy as np
            occ_np = np.array(occupied, dtype=bool)
            p_np   = np.array(p_grid,   dtype=bool)

            for or_ in range(or_min, or_max + 1):
                # PERF/UI FIX: senza questo pump, una scansione lunga (foglio
                # grande + risoluzione fine) blocca la GUI e il tasto "Stop"
                # per l'intera durata della chiamata — il popup sembra
                # "bloccato" durante il riempimento cavità. _pump_gui_events
                # è già limitato in frequenza (~12.5 Hz), quindi chiamarlo
                # per ogni riga non introduce overhead sensibile.
                _pump_gui_events()
                for oc in range(oc_min, oc_max + 1):
                    sub = occ_np[or_:or_ + p_rows, oc:oc + p_cols]
                    if sub.shape == p_np.shape:
                        if not np.any(sub & p_np):
                            return oc, or_
            return None

        except ImportError:
            for or_ in range(or_min, or_max + 1):
                _pump_gui_events()
                for oc in range(oc_min, oc_max + 1):
                    collision = False
                    for ri in range(p_rows):
                        if collision:
                            break
                        for ci in range(p_cols):
                            if p_grid[ri][ci]:
                                fi = or_ + ri
                                fj = oc  + ci
                                if fi < f_rows and fj < f_cols and occupied[fi][fj]:
                                    collision = True
                                    break
                    if not collision:
                        return oc, or_
            return None

    def _find_fit_in_occupancy(self, occupied, p_grid, p_cols, p_rows,
                               pw, ph, f_cols, f_rows, size=None):
        """
        Cerca BL-first la prima posizione in cui p_grid entra nella griglia
        di occupazione senza collisioni e dentro i margini del foglio.
        Usa numpy 2D per collision check vettorizzato (10-100x più veloce).
        Restituisce (oc, or_) in celle, oppure None.
        """
        bm  = self.border_margin
        res = self.HTT_GRID_MM
        sw, sh = size if size else (self.sw, self.sh)

        # Limiti cella validi (margini foglio)
        oc_min  = max(0, int(math.ceil(bm / res)))
        or_min  = max(0, int(math.ceil(bm / res)))
        oc_max  = min(f_cols - p_cols,
                      int((sw - bm - pw) / res) + 1)
        or_max  = min(f_rows - p_rows,
                      int((sh - bm - ph) / res) + 1)

        if oc_max < oc_min or or_max < or_min:
            return None

        try:
            return self._first_free_fit(occupied, p_grid, oc_min, oc_max, or_min, or_max)
        except ImportError:
            pass
        except Exception:
            pass  # anomalia FFT: si ripiega sul ciclo classico

        try:
            import numpy as np
            occ_np  = np.array(occupied, dtype=bool)
            p_np    = np.array(p_grid,   dtype=bool)

            for or_ in range(or_min, or_max + 1):
                # PERF/UI FIX: vedi nota gemella in _find_fit_in_occupancy_bounded.
                _pump_gui_events()
                for oc in range(oc_min, oc_max + 1):
                    sub = occ_np[or_:or_ + p_rows, oc:oc + p_cols]
                    if sub.shape == p_np.shape:
                        if not np.any(sub & p_np):
                            return oc, or_
            return None

        except ImportError:
            # Fallback Python puro
            for or_ in range(or_min, or_max + 1):
                _pump_gui_events()
                for oc in range(oc_min, oc_max + 1):
                    collision = False
                    for ri in range(p_rows):
                        if collision:
                            break
                        for ci in range(p_cols):
                            if p_grid[ri][ci]:
                                fi = or_ + ri
                                fj = oc  + ci
                                if fi < f_rows and fj < f_cols and occupied[fi][fj]:
                                    collision = True
                                    break
                    if not collision:
                        return oc, or_
            return None

    def _update_occupancy(self, occupied, p_grid, p_cols, p_rows, oc, or_,
                          f_cols, f_rows, sheet=None, part=None):
        """
        Aggiorna la griglia marcando le celle del pezzo appena inserito + gap.
        Invalida la cache del foglio se fornita (sheet).
        Se `part` è fornito, usa il suo Gap mm per-pezzo (CustomGap) invece
        del gap globale.
        """
        if sheet is not None:
            sheet.pop('_occ_cache', None)  # forza ricalcolo alla prossima chiamata
        g      = self._gap_for(part) if part is not None else self.gap_between
        res    = self.HTT_GRID_MM
        g_cells = max(1, int(math.ceil(g / res)))
        for ri in range(p_rows):
            for ci in range(p_cols):
                if p_grid[ri][ci]:
                    for dri in range(-g_cells, g_cells + 1):
                        for dci in range(-g_cells, g_cells + 1):
                            fi = or_ + ri + dri
                            fj = oc  + ci + dci
                            if 0 <= fi < f_rows and 0 <= fj < f_cols:
                                occupied[fi][fj] = True

    def _dilate_grid_by_gap(self, grid, cols, rows, gap_mm, res):
        """
        FIX (gap-per-pezzo, coerenza): gonfia una griglia rasterizzata
        (True = materiale) di `gap_mm` mm su tutti i lati, mantenendo il
        centro della sagoma invariato (padding simmetrico).

        Usata per dare al pezzo CANDIDATO lo stesso trattamento già
        riservato ai pezzi già piazzati (che vengono "gonfiati" nella
        griglia di occupazione dal proprio Gap mm per-pezzo in
        _build_real_occupancy / _try_head_to_tail). Prima di questa
        fix, in fase di RICERCA del fit (cavità/head-to-tail) solo il
        gap del pezzo già piazzato veniva rispettato: il gap proprio
        del pezzo entrante non aggiungeva alcun margine, quindi due
        pezzi con gap diversi ottenevano una spaziatura che dipendeva
        da quale dei due era già a terra — non dal massimo richiesto
        dai due. Dilatando ENTRAMBI i lati per il proprio gap si ottiene
        una spaziatura finale pari alla SOMMA dei due gap (>= al max
        richiesto da entrambi): sempre sicura, mai in difetto.

        Ritorna (new_grid, new_cols, new_rows, pad_cells).
        """
        pad = max(0, int(math.ceil((gap_mm or 0.0) / res)))
        if pad <= 0 or not grid or cols <= 0 or rows <= 0:
            return grid, cols, rows, 0
        new_cols = cols + 2 * pad
        new_rows = rows + 2 * pad
        new_grid = [[False] * new_cols for _ in range(new_rows)]
        # Per ogni cella piena della sagoma originale, marca il quadrato di
        # lato (2*pad+1) centrato sulla sua posizione traslata di +pad
        # (la traslazione di +pad su entrambi gli assi è ciò che rende il
        # padding simmetrico, quindi il centro geometrico non si sposta).
        for ri in range(rows):
            row = grid[ri]
            for ci in range(cols):
                if row[ci]:
                    base_r = ri + pad
                    base_c = ci + pad
                    for dr in range(-pad, pad + 1):
                        for dc in range(-pad, pad + 1):
                            nr = base_r + dr
                            nc = base_c + dc
                            if 0 <= nr < new_rows and 0 <= nc < new_cols:
                                new_grid[nr][nc] = True
        return new_grid, new_cols, new_rows, pad

    def _try_fit_in_cavity(self, part, sheets, max_area_ratio=0.5):
        """
        FIX (v15.7, corretto dopo test reale): tenta di piazzare `part`
        dentro una cavità/foro REALE di un pezzo già piazzato — SOLO
        dentro la bbox di quel pezzo, non su tutto il foglio.

        BUG DELLA PRIMA VERSIONE: cercava "prima cella libera in basso a
        sinistra" su TUTTO il foglio. Nel test reale (pz22 + tondo_180) il
        pezzo veniva etichettato "[CAVITÀ]" ma finiva in realtà nello
        spazio aperto a destra del pezzo grande, non nel suo foro —
        perché quello spazio aperto era "più in basso a sinistra" del
        foro stesso, quindi vinceva sempre la scansione generica.

        FIX: per ogni pezzo già piazzato (host), la ricerca è ora
        ristretta alla bbox di QUEL pezzo. Solo così una posizione
        trovata è garantita stare dentro il suo perimetro (quindi, se
        libera nella griglia reale, dentro un suo foro/cavità reale).
        """
        try:
            my_w, my_h = self._bbox(part, 0)
        except Exception:
            return None
        if not my_w or not my_h:
            return None

        biggest_area = 0.0
        for s in sheets:
            for entry in s['rects']:
                if not isinstance(entry, Blocked):
                    biggest_area = max(biggest_area, entry[2] * entry[3])
        if biggest_area <= 0.0:
            return None
        if (my_w * my_h) > max_area_ratio * biggest_area:
            return None

        res = self.HTT_GRID_MM
        for si, s in enumerate(sheets):
            if not s['rects']:
                continue
            try:
                occupied, f_cols, f_rows = self._build_real_occupancy(s, res)
            except Exception:
                continue

            # PERF FIX: alcuni pezzi (es. rondelle/"shaiba" con un foro >60%
            # della propria area) hanno una cavità reale enorme rispetto al
            # proprio ingombro. Senza questo pre-filtro, OGNI candidato più
            # piccolo del bbox host scatenava comunque la scansione
            # sliding-window completa in _find_fit_in_occupancy_bounded, anche
            # quando la cavità è già stata riempita da un pezzo precedente o
            # quando ovviamente non basta — moltiplicando il costo per il
            # numero di pezzi ancora da piazzare. Un conteggio numpy delle
            # celle libere nella sola bbox host (una somma, non uno sliding
            # window) scarta i candidati impossibili in tempo trascurabile.
            try:
                import numpy as _np_ofc
                _occ_np_host = _np_ofc.asarray(occupied, dtype=bool)
            except Exception:
                _occ_np_host = None

            x_off = s['x_off']
            y_off = s.get('y_off', 0.0)

            # Gap proprio del pezzo CANDIDATO. _build_real_occupancy ha già
            # gonfiato la griglia `occupied` per il gap dei pezzi già
            # piazzati (host); qui gonfiamo anche la sagoma del candidato
            # per il PROPRIO gap, cosi' la ricerca del fit rispetta ENTRAMBI
            # i gap invece di ignorare quello del pezzo entrante (anomalia
            # segnalata: due pezzi con Gap mm diversi ottenevano una
            # spaziatura dipendente da quale gap veniva considerato,
            # anziche' sommare le rispettive esigenze).
            own_gap = self._gap_for(part)

            for angle in self._angles_for(part):
                try:
                    p_grid, p_cols, p_rows, pw, ph = self._rasterize_shape(
                        part, angle, res)
                except Exception:
                    continue
                if not p_grid or not pw or not ph:
                    continue

                p_grid_pad, p_cols_pad, p_rows_pad, pad = self._dilate_grid_by_gap(
                    p_grid, p_cols, p_rows, own_gap, res)
                pw_pad = pw + 2 * pad * res
                ph_pad = ph + 2 * pad * res

                # Prova, per ogni pezzo host già piazzato su questo foglio,
                # a cercare un fit SOLO dentro la sua bbox (= dentro di lui,
                # non in giro per il foglio).
                for entry in s['rects']:
                    h_cx, h_cy, h_w, h_h = entry[0], entry[1], entry[2], entry[3]
                    if not h_w or not h_h or isinstance(entry, Blocked):
                        continue
                    # Il pezzo host deve essere sensibilmente più grande
                    # del candidato (gap incluso), altrimenti non può avere
                    # una cavità abbastanza grande da contenerlo.
                    if pw_pad >= h_w or ph_pad >= h_h:
                        continue

                    host_xmin = (h_cx - h_w / 2.0) - x_off
                    host_xmax = (h_cx + h_w / 2.0) - x_off
                    host_ymin = (h_cy - h_h / 2.0) - y_off
                    host_ymax = (h_cy + h_h / 2.0) - y_off

                    oc_min = int(math.floor(host_xmin / res))
                    or_min = int(math.floor(host_ymin / res))
                    oc_max = int(math.ceil((host_xmax - pw_pad) / res))
                    or_max = int(math.ceil((host_ymax - ph_pad) / res))

                    # Pre-filtro veloce: conta le celle libere nell'intera
                    # bbox host (non uno sliding window) e scarta subito il
                    # candidato se non bastano nemmeno per la sua sola area,
                    # prima della scansione vera e propria.
                    _ocm = max(0, min(f_cols, oc_min))
                    _orm = max(0, min(f_rows, or_min))
                    _ocM = max(0, min(f_cols, oc_max + p_cols_pad))
                    _orM = max(0, min(f_rows, or_max + p_rows_pad))
                    if _ocM <= _ocm or _orM <= _orm:
                        continue
                    if _occ_np_host is not None:
                        _free_cells = int(_np_ofc.count_nonzero(
                            ~_occ_np_host[_orm:_orM, _ocm:_ocM]))
                    else:
                        _free_cells = sum(
                            1 for _r in occupied[_orm:_orM]
                            for _v in _r[_ocm:_ocM] if not _v)
                    if _free_cells < p_cols_pad * p_rows_pad:
                        continue

                    pos = self._find_fit_in_occupancy_bounded(
                        occupied, p_grid_pad, p_cols_pad, p_rows_pad, f_cols, f_rows,
                        oc_min, oc_max, or_min, or_max)
                    if pos is None:
                        continue

                    # (oc,or_) e' il corner BL della sagoma PADDATA. Il corner
                    # BL della sagoma reale (non paddata) e' spostato di
                    # +pad celle su entrambi gli assi (padding simmetrico).
                    oc_pad, or_pad = pos
                    oc  = oc_pad + pad
                    or_ = or_pad + pad
                    cx = x_off + oc * res + pw / 2.0
                    cy = y_off + or_ * res + ph / 2.0
                    self._update_occupancy(occupied, p_grid, p_cols, p_rows,
                                           oc, or_, f_cols, f_rows, part=part)
                    return si, cx, cy, angle

        return None

    def _pack_gap_fill(self, sheets, failed_parts):
        """
        FASE GAP-FILL (v14.3): ri-tenta i pezzi non piazzati dal BLF
        sfruttando lo spazio inter-pezzo REALE (sagoma rasterizzata).

        Per ogni foglio:
          1. Costruisce griglia occupazione reale (_build_real_occupancy)
          2. Per ogni pezzo fallito (dal più grande al più piccolo) e per
             ogni rotazione, cerca fit BL-first nella griglia libera.
          3. Se trovato: piazza il pezzo, aggiorna la griglia, rimuove dalla lista.

        Restituisce la lista dei pezzi ancora non piazzati dopo il gap-fill.
        """
        FreeCAD.Console.PrintMessage(
            f"\n[GAP-FILL v14.3] Tentativo su {len(failed_parts)} pezzi"
            f" non piazzati in {len(sheets)} fogli...\n"
        )
        res = self.HTT_GRID_MM
        still_failed = list(failed_parts)

        for si, s in enumerate(sheets):
            if not still_failed:
                break

            FreeCAD.Console.PrintMessage(
                f"  [GAP-FILL] Foglio {si + 1} — candidati: {len(still_failed)}\n"
            )
            occupied, f_cols, f_rows = self._build_real_occupancy(s, res)
            x_off = s['x_off']
            y_off = s.get('y_off', 0.0)
            label = s.get('label')

            newly_placed = []
            # Ordine: area decrescente (pezzi più grandi prima, riempiono meglio)
            candidates = sorted(
                still_failed,
                key=lambda p: (self._bbox(p, 0)[0] or 0) * (self._bbox(p, 0)[1] or 0),
                reverse=True
            )

            # PERF/UI FIX: come per FILL-HOLE, anche GAP-FILL girava senza
            # mai chiamare self._tick() — nessun aggiornamento del popup e
            # nessun controllo "Stop" per tutta la fase.
            _gf_total = max(1, len(candidates))
            for _gf_idx, part in enumerate(candidates, start=1):
                self._tick(_gf_idx, _gf_total,
                           f"Riempimento cavità (gap-fill) — foglio {si+1}, {part.Label}")
                placed = False
                for angle in self._angles_for(part):
                    p_grid, p_cols, p_rows, pw, ph = self._rasterize_shape(
                        part, angle, res)
                    if p_grid is None or p_cols == 0:
                        continue
                    sw, sh = self._sheet_size(s)
                    if (pw > sw - 2 * self.border_margin or
                            ph > sh - 2 * self.border_margin):
                        continue

                    # PERF FIX: pre-filtro veloce sull'area libera totale del
                    # foglio prima della scansione sliding-window completa —
                    # su pezzi con grande cavità reale (es. rondelle) molti
                    # candidati venivano comunque scansionati per intero anche
                    # quando lo spazio libero rimasto non può bastare.
                    try:
                        import numpy as _np_gf
                        _free_gf = int(_np_gf.count_nonzero(
                            ~_np_gf.asarray(occupied, dtype=bool)))
                        if _free_gf < p_cols * p_rows:
                            continue
                    except Exception:
                        pass

                    pos = self._find_fit_in_occupancy(
                        occupied, p_grid, p_cols, p_rows, pw, ph, f_cols, f_rows,
                        size=(sw, sh))
                    if pos is not None:
                        oc, or_ = pos
                        cx = x_off + oc * res + pw / 2.0
                        cy = y_off + or_ * res + ph / 2.0
                        self._place_part(part, cx, cy, angle, sheet_label=label)
                        w_real, h_real = self._bbox(part, angle)
                        entry = self._make_placed_entry(
                            part, cx, cy, w_real or pw, h_real or ph, angle)
                        s['rects'].append(entry)
                        self._update_occupancy(
                            occupied, p_grid, p_cols, p_rows, oc, or_, f_cols, f_rows,
                            part=part)
                        FreeCAD.Console.PrintMessage(
                            f"  ✓ GAP-FILL {part.Label} → foglio {si + 1}"
                            f" ({cx:.0f},{cy:.0f}) {pw:.0f}×{ph:.0f} ang={angle}°\n"
                        )
                        newly_placed.append(part)
                        placed = True
                        break

                if not placed:
                    FreeCAD.Console.PrintMessage(
                        f"  · GAP-FILL {part.Label}: nessun fit su foglio {si + 1}\n"
                    )

            for p in newly_placed:
                if p in still_failed:
                    still_failed.remove(p)

        placed_count = len(failed_parts) - len(still_failed)
        FreeCAD.Console.PrintMessage(
            f"  [GAP-FILL] Completato: {placed_count} pezzi recuperati"
            f", {len(still_failed)} ancora non piazzati.\n"
        )
        return still_failed

    def _tick(self, current=None, total=None, message=None):
        """
        Da chiamare nei punti sicuri dei loop lunghi (un'iterazione
        completa, nessuna struttura dati a metà aggiornamento):
          1. aggiorna il popup di avanzamento, se presente
          2. tiene viva la GUI (processEvents) — SUBITO dopo aver scritto
             il nuovo testo, non prima: altrimenti quello che l'utente
             vede resta sempre il messaggio del giro precedente (il testo
             nuovo è scritto ma il repaint che lo mostra avviene solo al
             prossimo giro). Con passaggi lenti/pezzo il popup sembra
             fermo su uno stato vecchio anche se il motore è già andato
             avanti.
          3. interrompe il nesting con NestingCancelled se l'utente
             ha premuto "Stop" sul popup
        """
        if self._progress_cb is not None and current is not None and total:
            try:
                self._progress_cb(current, total, message or "")
            except NestingCancelled:
                raise
            except Exception:
                pass
        _pump_gui_events()
        if self._cancel_check is not None:
            try:
                should_stop = self._cancel_check()
            except Exception:
                should_stop = False
            if should_stop:
                raise NestingCancelled()

    def pack_bottom_left(self):
        """Bottom-Left Fill: riempie il foglio corrente al massimo prima di aprirne uno nuovo."""
        FreeCAD.Console.PrintMessage("\n[NESTING - Bottom-Left Fill]\n")
        return self._run_profiled(self._pack_blf)

    def _run_profiled(self, fn, *args, **kwargs):
        """Esegue fn sotto cProfile se PROFILE_ENABLED, stampando poi il
        report delle funzioni più costose. Se disabilitato, chiama fn
        direttamente senza overhead."""
        if not self.PROFILE_ENABLED:
            return fn(*args, **kwargs)
        import cProfile
        pr = cProfile.Profile()
        pr.enable()
        try:
            return fn(*args, **kwargs)
        finally:
            pr.disable()
            self._print_profile_report(pr)

    def _print_profile_report(self, pr):
        try:
            import pstats, io
            buf = io.StringIO()
            ps = pstats.Stats(pr, stream=buf).sort_stats('cumulative')
            ps.print_stats(self.PROFILE_TOP_N)
            FreeCAD.Console.PrintMessage(
                "\n" + "=" * 70 + "\n"
                f"[PROFILE] Le {self.PROFILE_TOP_N} funzioni più costose "
                "(ordinate per tempo cumulativo — 'tottime' = tempo speso "
                "SOLO in quella funzione, escluse le chiamate ad altre):\n"
                + "=" * 70 + "\n"
            )
            FreeCAD.Console.PrintMessage(buf.getvalue())
            FreeCAD.Console.PrintMessage(
                "=" * 70 +
                "\n[PROFILE] Per disattivare: NestingEngine.PROFILE_ENABLED = False\n"
                "(il profiling stesso rallenta il calcolo di 2-4x: usalo solo "
                "per diagnosi, non lasciarlo attivo in produzione)\n\n"
            )
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"[PROFILE] report non disponibile: {e}\n")

    def _pack_blf(self):
        """
        Algoritmo Bottom-Left Fill corretto.

        Regole:
        1. I pezzi sono ordinati per area decrescente (grandi prima).
        2. Per ogni pezzo si scansiona il foglio corrente (x_off=0 del foglio)
           in y crescente poi x crescente, con passo = min(w,h)/4.
           Si cerca la posizione più in basso a sinistra libera.
        3. Solo se il foglio corrente non ha spazio si apre un nuovo foglio.
        4. Il nuovo foglio riparte dalla stessa logica.
        5. Le posizioni già occupate su tutti i fogli sono tracciate
           separatamente per foglio.

        FIX FOGLI MULTIPLI (v13.4):
        Se self._shared_sheets è già popolato (da una chiamata _blf_sheet()
        precedente nella stessa esecuzione), il BLF riprende dai fogli
        esistenti invece di ricrearli da zero. In questo modo i pezzi di
        FASE 5 (DUAL) e FASE 6 (residui) trovano i fogli-2/3/... già
        parzialmente occupati e rispettano i pezzi precedenti.
        """
        doc = FreeCAD.ActiveDocument
        FreeCAD.Console.PrintMessage(f"  [BLF] Gap globale attivo: {self.gap_between:.3f} mm\n")

        # Ordina: area decrescente (pezzi grandi prima)
        sorted_parts = sorted(
            self.parts,
            key=lambda p: (self._bbox(p, 0)[0] or 0) * (self._bbox(p, 0)[1] or 0),
            reverse=True
        )

        # FIX FOGLI MULTIPLI: riusa la struttura condivisa se disponibile,
        # altrimenti crea una struttura locale nuova.
        if getattr(self, '_shared_sheets', None) is not None:
            sheets = self._shared_sheets
            FreeCAD.Console.PrintMessage(
                f"  [BLF] Riprendo da struttura condivisa: {len(sheets)} fogli esistenti\n"
            )
        else:
            sheets = []

        def _new_sheet(remaining=None):
            """
            Apre un foglio. Senza `remaining` crea il primo (quello scelto
            dall'utente); altrimenti sceglie da magazzino in base ai pezzi che
            restano. Ritorna l'indice, o None se nessun foglio ospita il pezzo.
            """
            idx = len(sheets) + 1
            size, stock, why = (self.sw, self.sh), self._first_stock, ""
            if remaining:
                choice = scegli_foglio(
                    [self._size_options(p) for p in remaining], self._stock,
                    sheets, self._plan, (self.sw, self.sh),
                    self.border_margin, self.gap_between, self.sheet_choice)
                if choice is None:
                    return None
                size, stock, why = (choice[0], choice[1]), choice[2], choice[3]
            x_off, y_off = self._next_origin(sheets)
            sheet_obj = self._make_sheet(doc, idx, x_off, y_off, size=size, stock=stock)
            # Il primo foglio eredita i pezzi già piazzati (PURE_HOST)
            init_rects = list(self.pre_placed_rects) if idx == 1 else []
            sheets.append({'x_off': x_off, 'y_off': y_off, 'rects': init_rects,
                           'width': size[0], 'height': size[1],
                           'stock_id': stock['id'] if stock else (
                               self._first_stock_id if idx == 1 else ''),
                           'label': sheet_obj.Label, 'sheet_obj': sheet_obj})
            if stock and stock.get('contorno'):
                blocked = self._blocked_entries(
                    stock['contorno'], stock.get('fori'), size[0], size[1], x_off, y_off)
                sheets[-1]['rects'].extend(blocked)
                sheets[-1]['blocked'] = blocked
                sheets[-1]['shape'] = (stock['contorno'], stock.get('fori'))
            self._res_w = max(self._res_w, size[0])
            self._res_h = max(self._res_h, size[1])
            FreeCAD.Console.PrintMessage(
                f"  [Griglia] Foglio {idx}: {size[0]:.0f}×{size[1]:.0f}"
                + (f" — {why}" if why else "") + "\n"
            )
            return idx - 1  # indice in sheets[]

        def _sheet_area_used(sheet_i):
            """Stima rapida dell'area occupata nel foglio (somma bbox pezzi)."""
            s = sheets[sheet_i]
            total = 0.0
            for entry in s['rects']:
                rw, rh = entry[2], entry[3]
                total += rw * rh
            return total

        def _sheet_area(sheet_i):
            sw, sh = self._sheet_size(sheets[sheet_i])
            return (sw - 2 * self.border_margin) * (sh - 2 * self.border_margin)

        def _fits_sheet(w, h, sheet_i):
            sw, sh = self._sheet_size(sheets[sheet_i])
            return (w <= sw - 2 * self.border_margin and
                    h <= sh - 2 * self.border_margin)


        # ── INDICE SPAZIALE INCREMENTALE (performance) ───────────────────────
        # Un dizionario per foglio, tenuto vivo per l'intera durata di questa
        # _pack_blf(): invece di ricostruirlo da zero ad ogni chiamata di
        # _find_blf() (ogni pezzo × ogni angolo × ogni foglio), si indicizzano
        # SOLO i rects aggiunti dall'ultima chiamata (rects cresce per solo
        # append durante il loop di piazzamento — nessuna rimozione/riordino
        # avviene prima della fase COMPACT finale, che gira dopo l'ultima
        # chiamata a _find_blf di questa esecuzione).
        # La dimensione di cella viene fissata alla prima costruzione per
        # quel foglio (mediana dei pezzi presenti in quel momento) e non
        # viene più ricalcolata: è solo un'euristica di bucket-size, non
        # influisce sulla correttezza della query (che resta conservativa).
        _spatial_cache = {}

        def _get_spatial_index(s, rects, g):
            """Ritorna (index, cell, query_pad) aggiornando SOLO le voci nuove."""
            key = id(s)
            cache = _spatial_cache.get(key)
            if cache is None:
                dims = sorted(
                    max(float(e[2]), float(e[3]))
                    for e in rects
                    if len(e) >= 4 and float(e[2]) > 0.0 and float(e[3]) > 0.0
                )
                if not dims:
                    return None, None, 0.0
                cache = {
                    'cell': max(1e-6, dims[len(dims) // 2]),
                    'index': {},
                    'n_indexed': 0,
                    'max_half': 0.0,
                    'max_gap': 0.0,
                }
                _spatial_cache[key] = cache

            n = len(rects)
            if n > cache['n_indexed']:
                cell = cache['cell']
                idx_map = cache['index']
                for i in range(cache['n_indexed'], n):
                    e = rects[i]
                    try:
                        ex, ey = float(e[0]), float(e[1])
                        ew, eh = float(e[2]), float(e[3])
                    except Exception:
                        continue
                    gk = (math.floor(ex / cell), math.floor(ey / cell))
                    idx_map.setdefault(gk, []).append(i)
                    half = max(ew, eh) * 0.5
                    if half > cache['max_half']:
                        cache['max_half'] = half
                    if len(e) > 6 and isinstance(e[6], (int, float)):
                        eg = max(0.0, float(e[6]))
                        if eg > cache['max_gap']:
                            cache['max_gap'] = eg
                cache['n_indexed'] = n

            query_pad = cache['max_half'] + max(float(g or 0.0), cache['max_gap'])
            return cache['index'], cache['cell'], query_pad

        # Memoria delle ricerche per pezzi di identico ingombro. I fogli si
        # riempiono soltanto: una posizione già scartata resta occupata.
        #   valore None  = nessun posto su quel foglio
        #   valore (x,y) = ultima posizione trovata (si riparte da lì)
        blf_memo = {}

        def _find_blf(w, h, sheet_i, incoming_r=None, part=None):
            """
            Cerca la posizione Bottom-Left per un pezzo nel foglio `sheet_i`.

            FIX GAP REALE:
            il valore Gap non viene usato come semplice passo della scansione.
            Le coordinate candidate vengono generate direttamente sui bordi
            degli ingombri già presenti, aggiungendo il gap effettivo del
            pezzo. Quindi 2 mm, 5 mm, 20 mm ecc. modificano realmente la
            posizione finale quando la geometria lo richiede.
            """
            s     = sheets[sheet_i]
            x_off = s['x_off']
            y_off = s.get('y_off', 0.0)
            rects = s['rects']
            bm    = self.border_margin
            g     = self._gap_for(part) if part is not None else self.gap_between
            g     = max(0.0, float(g or 0.0))
            hw, hh = w / 2.0, h / 2.0
            _search_started = time.monotonic()
            _last_heartbeat = _search_started

            # Pre-check: foglio completamente vuoto.
            xmin = x_off + bm + hw
            sw, sh = self._sheet_size(s)
            xmax = x_off + sw - bm - hw
            ymin = y_off + bm + hh
            ymax = y_off + sh - bm - hh
            if xmin > xmax + 1e-6 or ymin > ymax + 1e-6:
                return None
            if not rects:
                return (xmin, ymin)

            axis = 1 if self.scan_direction == 'vertical' else 0
            memo_key = (sheet_i, round(w, 2), round(h, 2), g,
                        None if incoming_r is None else round(incoming_r, 2))
            start = None
            if memo_key in blf_memo:
                if blf_memo[memo_key] is None:
                    return None
                start = blf_memo[memo_key][axis] - 1e-6

            # Candidate contacts. Inizializzazione esplicita: necessaria per
            # fogli con pezzi singoli/non accoppiati.
            x_candidates = {xmin, xmax}
            y_candidates = {ymin, ymax}

            # Candidate contacts. Il gap entra direttamente nella posizione:
            # il nuovo bbox può stare subito prima/dopo ogni bbox già piazzata,
            # oppure sul bordo del foglio.
            #
            # INDICE SPAZIALE INCREMENTALE (performance):
            # _collides() storico scansiona tutti i rects per OGNI candidato.
            # L'indice a celle è mantenuto per l'intera _pack_blf() in
            # _spatial_cache (vedi sopra) e aggiornato con le SOLE voci nuove
            # da un'iterazione all'altra, invece di essere ricostruito da zero
            # ad ogni chiamata. La query resta conservativa (finestra basata
            # su massima semi-dimensione + massimo gap visti finora), quindi
            # non può perdere collisioni.
            try:
                spatial_index, spatial_cell, spatial_query_pad = _get_spatial_index(s, rects, g)
            except Exception:
                # Qualsiasi anomalia nei dati legacy non deve alterare il
                # comportamento: si torna alla scansione completa.
                spatial_index, spatial_cell, spatial_query_pad = None, None, 0.0

            def _candidate_rects(cx, cy):
                if spatial_index is None or spatial_cell is None:
                    return rects
                # incoming_r può essere maggiore della semidimensione della
                # bbox; usiamo il massimo per mantenere la query conservativa.
                reach_x = max(hw, float(incoming_r or 0.0)) + spatial_query_pad
                reach_y = max(hh, float(incoming_r or 0.0)) + spatial_query_pad
                cxl = math.floor((cx - reach_x) / spatial_cell)
                cxr = math.floor((cx + reach_x) / spatial_cell)
                cyl = math.floor((cy - reach_y) / spatial_cell)
                cyr = math.floor((cy + reach_y) / spatial_cell)
                seen = set()
                result = []
                for gx in range(cxl, cxr + 1):
                    for gy in range(cyl, cyr + 1):
                        for idx in spatial_index.get((gx, gy), ()):
                            if idx not in seen:
                                seen.add(idx)
                                result.append(rects[idx])
                return result

            rect_edges = []
            for entry in rects:
                try:
                    rcx = float(entry[0]); rcy = float(entry[1])
                    rw  = float(entry[2]); rh  = float(entry[3])
                except Exception:
                    # Mantiene l'allineamento indice-per-indice con `rects`
                    # (da cui dipende spatial_index in modalità veloce):
                    # un buco qui, non uno spostamento di tutto ciò che segue.
                    rect_edges.append(None)
                    continue
                rxl = rcx - rw / 2.0
                rxr = rcx + rw / 2.0
                ryb = rcy - rh / 2.0
                ryt = rcy + rh / 2.0
                # Tutte le configurazioni di contatto bbox-wise utili a BLF.
                cxl, cxh = rxl - hw - g, rxr + hw + g
                cyl, cyh = ryb - hh - g, ryt + hh + g
                x_candidates.update((cxl, cxh))
                y_candidates.update((cyl, cyh))
                # Tenuto da parte per la modalità veloce (vedi sotto): edge
                # per-pezzo nello stesso ordine di `rects`/spatial_index.
                rect_edges.append((cxl, cxh, cyl, cyh, rcx, rcy))

            xs = sorted(x for x in x_candidates if xmin - 1e-6 <= x <= xmax + 1e-6)
            ys = sorted(y for y in y_candidates if ymin - 1e-6 <= y <= ymax + 1e-6)

            # ── MODALITÀ VELOCE APPROSSIMATA (quantità molto alte) ───────────
            # Il prodotto incrociato xs × ys serve a non perdere incastri
            # stretti tra due pezzi diversi (X di un pezzo + Y di un altro),
            # ma cresce al QUADRATO col numero di pezzi già piazzati sul
            # foglio: con quantità molto alte esplode (milioni di candidati
            # per un solo pezzo, e peggiora pezzo dopo pezzo).
            #
            # Sopra una soglia di combinazioni, invece di incrociare TUTTI i
            # pezzi con tutti, si incrociano solo: i bordi di ciascun pezzo
            # con se stesso, con le pareti del foglio, e con un numero
            # limitato di pezzi spazialmente vicini (via l'indice a celle già
            # costruito per le collisioni). Gli incastri stretti tra pezzi
            # vicini restano coperti; quelli tra pezzi lontani (che quasi
            # sempre collidono comunque con qualcos'altro nel mezzo) vengono
            # scartati a monte invece che testati e respinti uno per uno.
            # Risultato: nesting via via più veloce con quantità alte, a
            # fronte di un impaccamento leggermente meno denso nei casi limite
            # (pezzo che avrebbe trovato posto SOLO combinando i bordi di due
            # pezzi entrambi fuori dal vicinato considerato — raro in pratica).
            if start is not None:
                if axis == 0:
                    xs = [x for x in xs if x >= start]
                else:
                    ys = [y for y in ys if y >= start]
            _n_full_candidates = len(xs) * len(ys)
            _fast_mode = _n_full_candidates > self.BLF_FAST_MODE_THRESHOLD

            if _fast_mode:
                if not s.get('_fast_mode_notified'):
                    s['_fast_mode_notified'] = True
                    FreeCAD.Console.PrintMessage(
                        f"  [BLF] Foglio con molti pezzi già piazzati: uso ricerca "
                        f"posizione approssimata (vicinato limitato) per restare "
                        f"veloce invece di testare tutte le {_n_full_candidates} "
                        f"combinazioni possibili.\n"
                    )

                def _clip_x(v):
                    return v if xmin - 1e-6 <= v <= xmax + 1e-6 else None

                def _clip_y(v):
                    return v if ymin - 1e-6 <= v <= ymax + 1e-6 else None

                pts = {(xmin, ymin), (xmin, ymax), (xmax, ymin), (xmax, ymax)}
                for _edge in rect_edges:
                    if _edge is None:
                        continue
                    cxl, cxh, cyl, cyh, rcx, rcy = _edge
                    for xv in (cxl, cxh):
                        xv = _clip_x(xv)
                        if xv is None:
                            continue
                        for yv in (cyl, cyh):
                            yv = _clip_y(yv)
                            if yv is not None:
                                pts.add((xv, yv))
                        yv0 = _clip_y(ymin)
                        if yv0 is not None:
                            pts.add((xv, yv0))
                    for yv in (cyl, cyh):
                        yv = _clip_y(yv)
                        if yv is None:
                            continue
                        xv0 = _clip_x(xmin)
                        if xv0 is not None:
                            pts.add((xv0, yv))

                # Incastri stretti: solo contro pezzi nel vicinato spaziale,
                # non contro tutti gli altri pezzi del foglio.
                if spatial_index is not None and spatial_cell:
                    radius = self.BLF_FAST_MODE_NEIGHBOR_CELLS
                    max_neigh = self.BLF_FAST_MODE_MAX_NEIGHBORS
                    for i, _edge in enumerate(rect_edges):
                        if _edge is None:
                            continue
                        cxl, cxh, cyl, cyh, rcx, rcy = _edge
                        cell_x = math.floor(rcx / spatial_cell)
                        cell_y = math.floor(rcy / spatial_cell)
                        neigh = []
                        for gx in range(cell_x - radius, cell_x + radius + 1):
                            for gy in range(cell_y - radius, cell_y + radius + 1):
                                for j in spatial_index.get((gx, gy), ()):
                                    if j != i and rect_edges[j] is not None:
                                        neigh.append(j)
                        if len(neigh) > max_neigh:
                            neigh.sort(key=lambda j: (rect_edges[j][4] - rcx) ** 2
                                                      + (rect_edges[j][5] - rcy) ** 2)
                            neigh = neigh[:max_neigh]
                        for j in neigh:
                            ocxl, ocxh, ocyl, ocyh, _, _ = rect_edges[j]
                            for xv in (cxl, cxh):
                                xv = _clip_x(xv)
                                if xv is None:
                                    continue
                                for yv in (ocyl, ocyh):
                                    yv = _clip_y(yv)
                                    if yv is not None:
                                        pts.add((xv, yv))

                if start is not None:
                    pts = {p for p in pts if p[axis] >= start}
                xy_iter = sorted(pts, key=lambda p: (p[axis], p[1 - axis]))
                _n_candidates_total = len(pts)
            else:
                # Vero Bottom-Left: priorità alla coordinata di scansione scelta.
                if self.scan_direction == 'vertical':
                    xy_iter = ((x, y) for y in ys for x in xs)
                else:
                    xy_iter = ((x, y) for x in xs for y in ys)
                _n_candidates_total = _n_full_candidates

            _candidate_counter = 0
            for x, y in xy_iter:
                _candidate_counter += 1
                # La GUI viene pompata a intervalli temporali, non ad ogni
                # candidato: questo mantiene Stop/popup reattivi senza
                # rallentare il BLF con migliaia di processEvents().
                if (_candidate_counter & 0x3FF) == 0:
                    _pump_gui_events()
                    if self._cancel_check is not None:
                        try:
                            if self._cancel_check():
                                raise NestingCancelled()
                        except NestingCancelled:
                            raise
                        except Exception:
                            pass
                    # Heartbeat: se la ricerca per QUESTO pezzo sta durando
                    # (quantità molto alte → tanti pezzi già piazzati →
                    # tanti candidati bordo-bordo da testare per il pezzo
                    # successivo), un log ogni ~1s mostra che il motore sta
                    # ancora lavorando invece di sembrare bloccato senza
                    # nessuna riga nuova nel popup.
                    _now_hb = time.monotonic()
                    if _now_hb - _last_heartbeat >= 1.0:
                        _last_heartbeat = _now_hb
                        FreeCAD.Console.PrintMessage(
                            f"    … ricerca posizione per {part.Label if part is not None else '?'}: "
                            f"{_candidate_counter}/{_n_candidates_total} candidati testati "
                            f"({_now_hb - _search_started:.1f}s)\n"
                        )
                if self._collides(x, y, w, h, _candidate_rects(x, y),
                                  incoming_r=incoming_r, gap=g):
                    continue
                # I candidati arrivano già in ordine Bottom-Left: il primo
                # libero è quello giusto, inutile provare gli altri.
                blf_memo[memo_key] = (x, y)
                return (x, y)

            if _fast_mode and incoming_r is None:
                blf_memo[memo_key] = None
                return None

            # Fallback locale: ricerca ±1 mm attorno ai contatti gap-aware.
            # Serve soprattutto per casi di collisione circolare/bbox in cui
            # il punto matematico di contatto non coincide con un bordo bbox.
            local_x = set(xs)
            local_y = set(ys)
            for x in list(xs):
                local_x.update((x - 1.0, x + 1.0))
            for y in list(ys):
                local_y.update((y - 1.0, y + 1.0))
            local_x = sorted(x for x in local_x if xmin - 1e-6 <= x <= xmax + 1e-6)
            local_y = sorted(y for y in local_y if ymin - 1e-6 <= y <= ymax + 1e-6)

            best = None
            _local_counter = 0
            for x in local_x:
                for y in local_y:
                    _local_counter += 1
                    if (_local_counter & 0x3FF) == 0:
                        _pump_gui_events()
                        if self._cancel_check is not None:
                            try:
                                if self._cancel_check():
                                    raise NestingCancelled()
                            except NestingCancelled:
                                raise
                            except Exception:
                                pass
                    if self._collides(x, y, w, h, _candidate_rects(x, y),
                                      incoming_r=incoming_r, gap=g):
                        continue
                    pos = (x, y)
                    if best is None or (pos[axis], pos[1 - axis]) < (best[axis], best[1 - axis]):
                        best = pos
            blf_memo[memo_key] = best
            return best

        # Primo foglio: crea solo se sheets è vuoto
        if not sheets:
            self._choose_first_sheet()
            _new_sheet()

        all_placed = []

        # ── CRESCENT NESTING ANALITICO ────────────────────────────────────────
        # Per coppie di mezzalune: calcola incastro testa-coda analiticamente,
        # senza rasterizzazione. Veloce e preciso. Se riesce, rimuove i pezzi
        # piazzati da sorted_parts e continua con il BLF per i residui.
        try:
            from AdvancedNesting.Commands.PairInterlock import try_pair_interlock as try_crescent_nesting, detect_pair_candidate as detect_crescent, clear_cache
            clear_cache()   # svuota cache prima di ogni nesting
            # Passiamo tutti i pezzi al PairInterlock: la mezzaluna e' il
            # pezzo che innesca la ricerca, mentre il partner puo' essere
            # concavo oppure convesso. Il PairInterlock filtra i seed in modo
            # che almeno uno dei due sia una vera mezzaluna.
            _remaining = list(sorted_parts)
            _col_x     = 0.0
            _all_placed_names  = set()
            _all_crescent_names = {
                p.Name for p in _remaining
                if detect_crescent(p).get('is_crescent')
            }

            while len(_remaining) >= 2:
                _cr_result, _leftover, _w_col, _best_ang = try_crescent_nesting(
                    self, list(_remaining), sheets, col_offset_x=_col_x,
                    gap=self.gap_between
                )
                if not _cr_result:
                    break

                # FIX (raggruppamento a incastro): NON si può assumere che
                # try_crescent_nesting/try_pair_interlock abbia piazzato i
                # primi _n elementi di _remaining. La ricerca della coppia
                # (vedi PairInterlock._best_layout_for_pair) prova
                # candidates[i] con QUALSIASI candidates[j] successivo che
                # rispetti la tolleranza dimensionale ±15%, quindi con 3+
                # pezzi "quasi gemelli" di dimensioni leggermente diverse
                # la coppia realmente disegnata può non essere
                # (_remaining[0], _remaining[1]).
                # Usare _remaining[:_n] in quel caso marcava come "piazzato"
                # (e toglieva dalla coda) un pezzo mai disegnato — che quindi
                # spariva dal foglio/export — mentre il pezzo realmente
                # disegnato restava in coda e veniva ripiazzato una seconda
                # volta più avanti dal BLF, causando una sovrapposizione.
                # Fix: deriviamo i pezzi realmente piazzati per differenza
                # (identità, non uguaglianza) tra _remaining e _leftover,
                # che è l'unico dato affidabile restituito dalla funzione.
                _leftover_ids = {id(p) for p in _leftover}
                _placed_this = [p for p in _remaining if id(p) not in _leftover_ids]
                if len(_placed_this) != _cr_result:
                    # Rete di sicurezza: se per qualche motivo il conteggio
                    # non torna, non indoviniamo — meglio fermare la catena
                    # incastro-testa-coda e lasciare i pezzi al BLF normale
                    # piuttosto che rischiare doppioni/sparizioni.
                    FreeCAD.Console.PrintMessage(
                        f"  [PAIR-INTERLOCK] mismatch pezzi piazzati "
                        f"({len(_placed_this)} attesi {_cr_result}) — arresto catena, "
                        f"residui al BLF normale\n"
                    )
                    break
                _all_placed_names |= {p.Name for p in _placed_this}
                all_placed.extend(_placed_this)
                self.statistics['parts_placed'] += len(_placed_this)

                # Calcola offset colonna X usando w_ref restituito dalla catena
                _col_x += (_w_col or 0) + self._gap_for(_placed_this[0])

                _remaining = _leftover

                # Se la nuova colonna non entra nel foglio: stop
                if _col_x + (self.border_margin * 2) >= self.sw:
                    FreeCAD.Console.PrintMessage(
                        f"  [CRESCENT] Foglio pieno in X"
                        f" — {len(_remaining)} pezzi al BLF\n"
                    )
                    break

            # Rimuove dal BLF i pezzi effettivamente piazzati nella catena.
            # I leftover (non piazzati) restano in sorted_parts per il BLF
            # ma vengono trattati come pezzi normali (senza posizione fissa).
            sorted_parts = [p for p in sorted_parts
                            if p.Name not in _all_placed_names]
        except Exception as _ce:
            import traceback
            FreeCAD.Console.PrintMessage(
                f"  [CRESCENT] skip: {_ce}\n{traceback.format_exc()}\n"
            )

        # ── CRESCENT CAVITY FILL ──────────────────────────────────────────────
        # Dopo aver piazzato la catena di mezzalune, tenta di inserire i pezzi
        # rimanenti nelle cavità concave lasciate dagli archi (tasche tra archi
        # adiacenti), prima di passare al BLF generico.
        # Questa fase è molto più efficace del BLF per le cavità a forma di
        # mezzaluna perché scansiona solo la zona d'interesse e usa blob-finding
        # per identificare esattamente gli spazi liberi concavi.
        _crescent_placed_names = set()
        try:
            from AdvancedNesting.Commands.CrescentNesting import detect_crescent
            _crescent_placed_names = {
                p.Name for p in self.parts
                if detect_crescent(p).get('is_crescent') and p not in sorted_parts
            }
        except Exception:
            pass

        if _crescent_placed_names and sorted_parts and sheets:
            try:
                from AdvancedNesting.Commands.CrescentCavityFill import fill_crescent_cavities
                sorted_parts_after_ccf = fill_crescent_cavities(
                    self, sheets, _crescent_placed_names, list(sorted_parts)
                )
                # I pezzi piazzati dal CCF vengono rimossi da sorted_parts
                _ccf_placed_names = {p.Name for p in sorted_parts} - \
                                    {p.Name for p in sorted_parts_after_ccf}
                if _ccf_placed_names:
                    for _p in sorted_parts:
                        if _p.Name in _ccf_placed_names:
                            all_placed.append(_p)
                            self.statistics['parts_placed'] += 1
                    sorted_parts = [p for p in sorted_parts
                                    if p.Name not in _ccf_placed_names]
                    FreeCAD.Console.PrintMessage(
                        f"  [CCF] {len(_ccf_placed_names)} pezzi inseriti nelle"
                        f" cavità concave degli archi\n"
                    )
            except Exception as _ccf_e:
                import traceback
                FreeCAD.Console.PrintMessage(
                    f"  [CCF] skip: {_ccf_e}\n{traceback.format_exc()}\n"
                )
        # ─────────────────────────────────────────────────────────────────────

        _n_parts_blf = len(sorted_parts)
        _cavity_placed_names = set()
        for _blf_idx, part in enumerate(sorted_parts):
            # Punto sicuro per stop/avanzamento: un'iterazione = un pezzo
            # non ancora toccato, nessuna struttura dati a metà scrittura.
            self._tick(_blf_idx, _n_parts_blf,
                       f"Bottom-Left Fill — pezzo {_blf_idx + 1}/{_n_parts_blf}: {part.Label}")
            placed = False

            # ── TENTATIVO CAVITÀ ATTIVO (prima dello spazio "aperto") ──────
            # Vedi _try_fit_in_cavity: prova a infilare il pezzo dentro un
            # foro/cavità reale di un pezzo già piazzato. Se funziona,
            # risparmiamo materiale invece di usare spazio libero altrove.
            _cav = self._try_fit_in_cavity(part, sheets)
            if _cav is not None:
                _si, _cx, _cy, _angle = _cav
                self._place_part(part, _cx, _cy, _angle,
                                 sheet_label=sheets[_si].get('label'))
                _w_real, _h_real = self._bbox(part, _angle)
                _entry = self._make_placed_entry(part, _cx, _cy, _w_real, _h_real, _angle)
                sheets[_si]['rects'].append(_entry)
                FreeCAD.Console.PrintMessage(
                    f"  ✓ [CAVITÀ] {part.Label} → foglio {_si+1} ({_cx:.0f},{_cy:.0f})"
                    f" ang={_angle}° (dentro un foro/cavità di un pezzo già piazzato)\n"
                )
                all_placed.append(part)
                self.statistics['parts_placed'] += 1
                _cavity_placed_names.add(part.Name)
                continue

            for angle in self._angles_for(part):
                w, h = self._bbox(part, angle)
                if not w or not h:
                    continue
                # Prova su tutti i fogli esistenti, dal primo all'ultimo
                for si in range(len(sheets)):
                    # Pre-check rapido: se il foglio è saturo, skip immediato
                    if (not _fits_sheet(w, h, si) or
                            _sheet_area_used(si) + w * h > _sheet_area(si) * 1.02):
                        continue
                    pos = _find_blf(w, h, si, incoming_r=self._get_circumscribed_radius(part)[0], part=part)
                    if pos:
                        cx, cy = pos
                        self._place_part(part, cx, cy, angle,
                                         sheet_label=sheets[si].get('label'))
                        entry = self._make_placed_entry(part, cx, cy, w, h, angle)
                        sheets[si]['rects'].append(entry)
                        FreeCAD.Console.PrintMessage(
                            f"  ✓ {part.Label} → foglio {si+1} ({cx:.0f},{cy:.0f})"
                            f" {w:.0f}×{h:.0f} ang={angle}°\n"
                        )
                        placed = True
                        break

                if placed:
                    break

            if not placed:
                # ── Tentativo head-to-tail 180° prima di aprire un nuovo foglio ──
                # Se il pezzo non è entrato con nessun angolo nei fogli esistenti,
                # proviamo la tecnica head-to-tail: ruotiamo di 180° e sfruttiamo
                # le «tasche» concave lasciate da pezzi simili già piazzati.
                # Tentiamo su tutti i fogli esistenti (dal primo all'ultimo).
                for si_htt in range(len(sheets)):
                    if self._try_head_to_tail(part, sheets, sheet_i=si_htt):
                        placed = True
                        all_placed.append(part)
                        self.statistics['parts_placed'] += 1
                        break
                if placed:
                    continue

                # Nessun foglio esistente ha spazio → nuovo foglio
                si = _new_sheet(sorted_parts[_blf_idx:])
                for angle in (self._angles_for(part) if si is not None else []):
                    w, h = self._bbox(part, angle)
                    if not w or not h:
                        continue
                    if not _fits_sheet(w, h, si):
                        continue
                    pos = _find_blf(w, h, si, incoming_r=self._get_circumscribed_radius(part)[0], part=part)
                    if pos:
                        cx, cy = pos
                        self._place_part(part, cx, cy, angle,
                                         sheet_label=sheets[si].get('label'))
                        entry = self._make_placed_entry(part, cx, cy, w, h, angle)
                        sheets[si]['rects'].append(entry)
                        FreeCAD.Console.PrintMessage(
                            f"  ✓ {part.Label} → foglio {si+1} [nuovo] ({cx:.0f},{cy:.0f})\n"
                        )
                        placed = True
                        break

                if not placed:
                    FreeCAD.Console.PrintWarning(
                        f"  ✗ {part.Label}: non entra in nessun foglio aperto "
                        f"né in magazzino\n"
                    )

            if placed:
                all_placed.append(part)
                self.statistics['parts_placed'] += 1
            else:
                self.statistics['parts_failed'] += 1

        # ── FASE GAP-FILL (v14.3) ────────────────────────────────────────────
        # Raccoglie i pezzi falliti e tenta di inserirli nei vuoti inter-pezzo
        # reali (spazi tra sagome, non tra bbox) su tutti i fogli già aperti.
        failed_parts = [p for p in sorted_parts if p not in all_placed]
        if failed_parts:
            recovered = self._pack_gap_fill(sheets, failed_parts)
            # I pezzi recuperati vanno in all_placed; quelli ancora falliti restano fuori
            newly_placed = [p for p in failed_parts if p not in recovered]
            all_placed.extend(newly_placed)
            self.statistics['parts_placed'] += len(newly_placed)
            self.statistics['parts_failed']  = len(recovered)
            # Salva la lista dei pezzi non piazzati per la UI
            self.statistics['unplaced_labels'] = [p.Label for p in recovered]
        else:
            self.statistics['unplaced_labels'] = []

        # ── FASE COMPACT: chiusura dei vuoti inter-pezzo ─────────────────────
        # Il BLF sceglie il primo punto valido, ma non sempre chiude i piccoli
        # corridoi lasciati tra pezzi già posizionati. Questa fase fa un
        # rilassamento locale: per ogni pezzo prova contatti sui bordi dei
        # vicini (sinistra/destra/sopra/sotto), mantenendo gap e margini.
        # Non modifica la rotazione né la geometria del pezzo.
        try:
            self._compact_placed_layout(sheets, all_placed,
                                         skip_names=_cavity_placed_names)
        except NestingCancelled:
            raise
        except Exception as _compact_e:
            import traceback
            FreeCAD.Console.PrintWarning(
                f"  [COMPACT] skip: {_compact_e}\n{traceback.format_exc()}\n"
            )

        # FIX FOGLI MULTIPLI: salva la struttura aggiornata per le chiamate successive
        self._shared_sheets = sheets
        self._last_sheets   = sheets  # alias per compatibilità

        outside = self._remove_outside(sheets, all_placed)
        if outside:
            self.statistics['parts_placed'] -= len(outside)
            self.statistics['parts_failed'] += len(outside)
            self.statistics['unplaced_labels'] += [p.Label for p in outside]

        used_sheets = [x for x in sheets
                       if any(not isinstance(r, Blocked) for r in x['rects'])] or sheets
        self._stat_sheets = used_sheets
        n_sheets = len(used_sheets)
        self.statistics['sheets_used'] = n_sheets
        self._calc_stats(all_placed, n_sheets)

        # ── AGGIORNA Quantity RESIDUA sui pezzi originali ────────────────────
        # Per ogni pezzo-tipo originale (non _inst), calcola quante sue copie
        # sono state piazzate e scrive la quantità residua su Quantity.
        # Questo permette alla UI di mostrare il residuo corretto e al
        # secondo nest di ripartire dal numero giusto.
        try:
            self._aggiorna_quantity_residua(all_placed)
        except Exception as _qe:
            FreeCAD.Console.PrintWarning(
                f"[NestingEngine] Aggiornamento Quantity residua fallito: {_qe}\n"
            )

        return all_placed

    def _compact_placed_layout(self, sheets, all_placed, skip_names=None):
        """
        Compattazione post-BLF VELOCE.

        La versione precedente faceva una ricerca continua con bisezione e
        Shape.distToShape() per ogni direzione/pezzo/vicino. Su 30-100 pezzi
        questo generava migliaia di chiamate OCC e poteva sembrare un freeze.

        Qui facciamo l'opposto:
          1. usiamo i bbox SOLO per generare pochi candidati di contatto;
          2. verifichiamo la posizione candidata con la Shape reale;
          3. accettiamo il migliore spostamento utile;
          4. una sola passata (con un secondo giro solo se sono avvenuti
             spostamenti).

        Non vengono eseguite scansioni continue né bisezioni OCC.

        `skip_names`: nomi di pezzi già piazzati dentro un foro/cavità reale
        di un altro pezzo (fase [CAVITÀ]). Un pezzo del genere ha per
        definizione il bbox sovrapposto a quello del suo host, quindi ogni
        verifica di spostamento scatena un distToShape() contro di lui —
        se l'host ha un contorno articolato (molti bordi) questo confronto
        è lentissimo, e per un pezzo già incastrato in un foro non porta
        comunque a nessun miglioramento reale (non può spostarsi oltre i
        limiti del foro). Li escludiamo quindi del tutto dalla compattazione.
        """
        if not sheets or not all_placed:
            return 0
        skip_names = skip_names or set()

        import math
        eps = 1e-5
        max_neighbors = 6
        max_passes = 2

        obj_by_name = {}
        for p in all_placed:
            try:
                obj_by_name[p.Name] = p
            except Exception:
                pass

        def _entry_obj(entry):
            try:
                if len(entry) > 7 and hasattr(entry[7], 'Shape'):
                    return entry[7]
            except Exception:
                pass
            try:
                return self._placed_obj_by_key.get(
                    (round(float(entry[0]), 0), round(float(entry[1]), 0)))
            except Exception:
                return None

        def _bbox(obj):
            try:
                b = obj.Shape.BoundBox
                return (float(b.XMin), float(b.XMax),
                        float(b.YMin), float(b.YMax))
            except Exception:
                return None

        def _inside(obj, sheet):
            b = _bbox(obj)
            if b is None:
                return False
            xo = float(sheet.get('x_off', 0.0))
            yo = float(sheet.get('y_off', 0.0))
            sw = float(sheet.get('width', self.sw) or self.sw)
            sh = float(sheet.get('height', self.sh) or self.sh)
            bm = float(self.border_margin or 0.0)
            g = float(self.gap_between or 0.0)
            for cx, cy, bw, bh, _g in sheet.get('blocked', ()):
                if (b[0] < cx + bw / 2.0 + g - eps and b[1] > cx - bw / 2.0 - g + eps and
                        b[2] < cy + bh / 2.0 + g - eps and b[3] > cy - bh / 2.0 - g + eps):
                    return False
            return (b[0] >= xo + bm - eps and b[1] <= xo + sw - bm + eps and
                    b[2] >= yo + bm - eps and b[3] <= yo + sh - bm + eps)

        def _shape_clear(obj, sheet, others, dx, dy, gap):
            """Una sola verifica OCC per candidato, con broad-phase bbox."""
            try:
                old = obj.Placement
                base = old.Base
                obj.Placement = Placement(
                    Vector(base.x + dx, base.y + dy, base.z), old.Rotation)
                if not _inside(obj, sheet):
                    obj.Placement = old
                    return False
                shape = obj.Shape
                bb = shape.BoundBox
                for other, other_entry in others:
                    ob = other.Shape.BoundBox
                    if (bb.XMax < ob.XMin - gap - eps or
                        bb.XMin > ob.XMax + gap + eps or
                        bb.YMax < ob.YMin - gap - eps or
                        bb.YMin > ob.YMax + gap + eps):
                        continue
                    try:
                        dist = float(shape.distToShape(other.Shape)[0])
                    except Exception:
                        obj.Placement = old
                        return False
                    if dist <= gap + eps:
                        # Per gap=0, distToShape=0 include anche il contatto;
                        # controlliamo common() solo in questo caso limite.
                        if gap <= eps:
                            try:
                                common = shape.common(other.Shape)
                                size = max(float(getattr(common, 'Area', 0.0)),
                                           float(getattr(common, 'Volume', 0.0)),
                                           float(getattr(common, 'Length', 0.0)))
                                if size > 1e-5:
                                    obj.Placement = old
                                    return False
                            except Exception:
                                obj.Placement = old
                                return False
                        else:
                            obj.Placement = old
                            return False
                obj.Placement = old
                return True
            except Exception:
                try:
                    obj.Placement = old
                except Exception:
                    pass
                return False

        def _score(b, neighbors):
            # Score leggero: distanza bbox totale dai vicini selezionati.
            val = 0.0
            for other, _ in neighbors:
                ob = _bbox(other)
                if ob is None:
                    continue
                dx = max(0.0, max(ob[0] - b[1], b[0] - ob[1]))
                dy = max(0.0, max(ob[2] - b[3], b[2] - ob[3]))
                val += dx + dy
            return val

        moved_total = 0
        # FIX (stesso bug di ieri nel pair-interlock, qui nel compattamento):
        # COMPACT-FAST è pensato per essere un accelerator veloce (vedi
        # docstring sopra), ma non aveva NESSUN limite di tempo complessivo.
        # Ogni chiamata a distToShape()/common() è economica per una coppia
        # di rettangoli semplici, ma diventa lenta su contorni articolati
        # (es. pezzi con molti archi come "Unfold", o quando un pezzo ha
        # diversi vicini con contorni complessi). Con 18 pezzi il costo
        # totale restava tollerabile (~1-2 minuti); con un solo pezzo in
        # più (19) il numero di coppie valutate è cresciuto abbastanza da
        # far salire il tempo a quasi 9 minuti — un aumento sproporzionato
        # rispetto a "un pezzo in più" che indica un costo non lineare non
        # protetto da nessun limite. Qui aggiungiamo lo stesso tipo di
        # budget usato in Commands/PairInterlock.py: se il tempo massimo
        # viene superato, ci si ferma tenendo gli spostamenti già trovati
        # (mai un peggioramento, solo una compattazione meno esaustiva).
        _compact_deadline = time.time() + 15.0
        _compact_budget_hit = False
        for pass_no in range(max_passes):
            if _compact_budget_hit:
                break
            moved_this_pass = 0
            for sheet in sheets:
                if _compact_budget_hit:
                    break
                rects = sheet.get('rects', [])
                if len(rects) < 2:
                    continue

                entries = []
                for i, entry in enumerate(rects):
                    obj = _entry_obj(entry)
                    if obj is not None and getattr(obj, 'Name', None) in obj_by_name:
                        entries.append((i, entry, obj))

                for idx, entry, obj in entries:
                    if time.time() >= _compact_deadline:
                        _compact_budget_hit = True
                        FreeCAD.Console.PrintMessage(
                            "  [COMPACT-FAST] budget 15.0s raggiunto — "
                            "compattazione interrotta con i risultati trovati finora\n")
                        break
                    if getattr(obj, 'Name', None) in skip_names:
                        # Pezzo piazzato dentro un foro/cavità: già incastrato,
                        # non ha senso (né è economico) provare a compattarlo.
                        continue
                    # PERF/UI FIX: come per CAVITÀ/GAP-FILL/FILL-HOLE, questo
                    # ciclo usa chiamate dirette al kernel OCC (distToShape)
                    # su contorni reali — su forme complesse può durare a
                    # lungo senza mai cedere il controllo alla GUI né
                    # rispondere a "Stop".
                    _pump_gui_events()
                    if self._cancel_check is not None:
                        try:
                            if self._cancel_check():
                                raise NestingCancelled()
                        except NestingCancelled:
                            raise
                        except Exception:
                            pass
                    old = obj.Placement
                    own = _bbox(obj)
                    if own is None:
                        continue

                    # Vicini più vicini: la selezione è solo bbox, non OCC.
                    cx = (own[0] + own[1]) * 0.5
                    cy = (own[2] + own[3]) * 0.5
                    near = []
                    for j, e2, o2 in entries:
                        if j == idx or o2 is obj:
                            continue
                        b2 = _bbox(o2)
                        if b2 is None:
                            continue
                        d = math.hypot((b2[0] + b2[1]) * 0.5 - cx,
                                       (b2[2] + b2[3]) * 0.5 - cy)
                        near.append((d, o2, e2, b2))
                    near.sort(key=lambda x: x[0])
                    near = near[:max_neighbors]
                    neighbors = [(x[1], x[2]) for x in near]
                    if not neighbors:
                        continue

                    g_self = max(0.0, float(self._gap_for(obj) or 0.0))
                    candidates = {(0.0, 0.0)}

                    # Genera SOLO contatti cardinali verso i vicini. Sono
                    # proprio questi che chiudono il corridoio della foto.
                    for _, other, _, ob in near:
                        # verso sinistra/destra: allinea i bordi con gap
                        candidates.add((ob[0] - own[1] - g_self, 0.0))
                        candidates.add((ob[1] - own[0] + g_self, 0.0))
                        # verso basso/alto
                        candidates.add((0.0, ob[2] - own[3] - g_self))
                        candidates.add((0.0, ob[3] - own[2] + g_self))

                    # Piccoli spostamenti diagonali sono utili per le tasche,
                    # ma sono limitati a pochi candidati e non usano bisezione.
                    for _, other, _, ob in near[:3]:
                        candidates.add((ob[0] - own[1] - g_self,
                                        ob[2] - own[3] - g_self))
                        candidates.add((ob[1] - own[0] + g_self,
                                        ob[3] - own[2] + g_self))

                    # Filtra mosse enormi o quasi nulle.
                    filtered = []
                    for dx, dy in candidates:
                        if abs(dx) + abs(dy) < 0.05:
                            continue
                        if abs(dx) > self._res_w or abs(dy) > self._res_h:
                            continue
                        filtered.append((dx, dy))

                    old_score = _score(own, neighbors)
                    best = None
                    best_score = old_score
                    for dx, dy in filtered:
                        if not _shape_clear(obj, sheet, neighbors, dx, dy, g_self):
                            continue
                        bnew = _bbox(obj)
                        if bnew is None:
                            continue
                        sc = _score(bnew, neighbors)
                        obj.Placement = old
                        if sc < best_score - 1e-4:
                            best_score = sc
                            best = (dx, dy)

                    if best is None:
                        obj.Placement = old
                        continue

                    dx, dy = best
                    base = old.Base
                    obj.Placement = Placement(
                        Vector(base.x + dx, base.y + dy, base.z), old.Rotation)
                    # La posizione definitiva viene verificata UNA volta.
                    if not _shape_clear(obj, sheet, neighbors, 0.0, 0.0, g_self):
                        obj.Placement = old
                        continue

                    nb = _bbox(obj)
                    if nb is None:
                        obj.Placement = old
                        continue
                    ncx = (nb[0] + nb[1]) * 0.5
                    ncy = (nb[2] + nb[3]) * 0.5
                    rects[idx] = (ncx, ncy) + tuple(entry[2:])
                    self._placed_obj_by_key[(round(ncx, 0), round(ncy, 0))] = obj
                    self._placed_obj_by_key.pop(
                        (round(cx, 0), round(cy, 0)), None)
                    moved_total += 1
                    moved_this_pass += 1

            if moved_this_pass == 0:
                break

        if moved_total:
            FreeCAD.Console.PrintMessage(
                f"  [COMPACT-FAST] {moved_total} scorrimenti geometrici eseguiti\n")
        else:
            FreeCAD.Console.PrintMessage(
                "  [COMPACT-FAST] nessuno spostamento necessario\n")
        return moved_total

    def _aggiorna_quantity_residua(self, all_placed):
        """
        Dopo il nest, aggiorna la proprietà Quantity di ogni pezzo originale
        con il numero di copie NON piazzate (residuo da tagliare).

        Logica:
          - Un pezzo "originale" è quello senza '_inst' nel nome.
          - Le sue copie sono gli _inst creati da PartExpander con lo stesso base_name.
          - copie_piazzate = quante istanze di quel tipo sono in all_placed.
          - Quantity_residua = Quantity_originale - copie_piazzate originale incluso.
          - Se Quantity_residua <= 0 → 0 (tutto tagliato).

        Salva anche nel statistics il mapping per la UI.
        """
        import re

        def _base(label):
            # Rimuove suffisso _instN o _N finale
            label = re.sub(r'_inst\d+$', '', label)
            parts = label.rsplit('_', 1)
            if len(parts) == 2 and parts[1].isdigit():
                return parts[0]
            return label

        # Raggruppa all_placed per base_name
        placed_per_base = {}
        for p in all_placed:
            b = _base(p.Label)
            placed_per_base[b] = placed_per_base.get(b, 0) + 1

        # Identifica i pezzi originali (no _inst nel nome)
        doc = FreeCAD.ActiveDocument
        if not doc:
            return

        residui = {}  # base_name → qty_residua
        for obj in doc.Objects:
            if not hasattr(obj, 'PartType'):
                continue
            if '_inst' in obj.Name:
                continue  # skip istanze temporanee

            base = _base(obj.Label)
            qty_originale = max(1, int(getattr(obj, 'Quantity', 1) or 1))
            piazzati = placed_per_base.get(base, 0)

            # piazzati include l'originale stesso + le sue istanze
            qty_residua = max(0, qty_originale - piazzati)

            try:
                obj.Quantity = qty_residua
            except Exception:
                pass

            residui[base] = qty_residua
            FreeCAD.Console.PrintMessage(
                f"  [Qty] {base}: originale={qty_originale}, "
                f"piazzati={piazzati}, residuo={qty_residua}\n"
            )

        # Salva nel statistics per la UI
        self.statistics['qty_residua'] = residui
        self.statistics['parts_placed_real'] = sum(placed_per_base.values())
        self.statistics['parts_failed_real'] = sum(
            max(0, max(1, int(getattr(o, 'Quantity', 1) or 1)) - placed_per_base.get(_base(o.Label), 0))
            for o in doc.Objects
            if hasattr(o, 'PartType') and '_inst' not in o.Name
        )

    # ── statistiche ──────────────────────────────────────────────────────────

    def _calc_stats(self, placed_parts, sheets_used=1):
        sheet_area = self.sw * self.sh
        used = 0
        y_max_used = 0.0
        for p in placed_parts:
            # FIX: usa l'area REALE della shape (non bbox che per forme concave
            # è enormemente sovrastimata → efficienza >100% impossibile)
            try:
                real_area = float(p.Shape.Area)
                if real_area > 0:
                    used += real_area
                    continue
            except Exception:
                pass
            w, h = self._bbox(p, 0)
            if w and h:
                used += w * h
            # coordinata Y massima occupata dai pezzi sul foglio
            try:
                py = p.Placement.Base.y + h if h else p.Placement.Base.y
                if py > y_max_used:
                    y_max_used = py
            except Exception:
                pass
        total = sheet_area * sheets_used
        stat_sheets = getattr(self, '_stat_sheets', None)
        if stat_sheets:
            total = sum(poligono(*x['shape']).area if x.get('shape')
                        else self._sheet_size(x)[0] * self._sheet_size(x)[1]
                        for x in stat_sheets)
        eff   = (used / total * 100) if total > 0 else 0
        self.statistics.update({
            'sheets_used':      sheets_used,
            'total_sheet_area': total,
            'used_area':        used,
            'efficiency':       eff,
            'waste':            max(0, total - used),
            'y_max_used':       y_max_used,
        })
        FreeCAD.Console.PrintMessage(
            f"\n  Completato: {len(placed_parts)} pezzi su {sheets_used} fogli"
            f" — Efficienza {eff:.1f}%\n"
        )

    # ── FILL-HOLE / CAVITY FILL per DeepNest ─────────────────────────────────
    def _deepnest_fill_holes(self, sheets_meta, all_placed, unplaced_parts):
        """
        Riempie i fori/cavita' reali lasciati dalle parti gia' piazzate.

        Usa la stessa rasterizzazione della sagoma reale del motore BLF:
        contorni interni (compresi cerchi) vengono trattati con even/odd,
        quindi il materiale dei pezzi occupa solo la zona realmente piena e
        il foro resta disponibile per un pezzo piu' piccolo.

        E' una fase SECONDARIA: DeepNest resta responsabile del layout
        principale; qui recuperiamo spazio che il NFP principale non usa.
        """
        if not unplaced_parts or not sheets_meta:
            return [], list(unplaced_parts)

        # Costruisce una struttura compatibile con _build_real_occupancy().
        sheets = []
        for i, meta in enumerate(sheets_meta):
            sheets.append({
                'x_off': meta.get('x_off', 0.0),
                'y_off': meta.get('y_off', 0.0),
                'label': meta.get('label', f'Foglio_{i+1:02d}'),
                'rects': [],
                'width': meta.get('width', self.sw),
                'height': meta.get('height', self.sh),
                'sheet_obj': meta.get('sheet_obj'),
            })

        # Ricostruisce le entry dai pezzi gia' piazzati, usando il loro
        # NestSheetName per sapere su quale foglio si trovano.
        for part in all_placed:
            label = getattr(part, 'NestSheetName', '')
            si = None
            for i, sh in enumerate(sheets):
                if sh['label'] == label:
                    si = i
                    break
            if si is None:
                # fallback: primo foglio
                si = 0
            try:
                # FIX: Shape.BoundBox di un Part::Feature e' GIA' in coordinate
                # globali (include il Placement). Prima si sommava anche
                # Placement.Base: il centro risultava spostato e la griglia di
                # occupazione dei fogli precedenti marcava la zona SBAGLIATA
                # (rischio di sovrapposizioni). Inoltre il pezzo non veniva
                # registrato in _placed_obj_by_key, quindi era trattato come
                # bbox pieno invece di usare la sagoma reale (fori compresi).
                bb = part.Shape.BoundBox
                cx = (bb.XMin + bb.XMax) / 2.0
                cy = (bb.YMin + bb.YMax) / 2.0
                sheets[si]['rects'].append(
                    (cx, cy, bb.XLength, bb.YLength, self._gap_for(part)))
                self._placed_obj_by_key[(round(cx, 0), round(cy, 0))] = part
            except Exception:
                pass

        # L'occupancy matcher della fase esistente puo' identificare l'oggetto
        # per centro; per Fill-Hole aggiungiamo una mappa esplicita locale.
        remaining = list(unplaced_parts)
        recovered = []
        res = self.HTT_GRID_MM

        for si, sh in enumerate(sheets):
            if not remaining:
                break
            try:
                occupied, f_cols, f_rows = self._build_real_occupancy(sh, res)
            except Exception as e:
                FreeCAD.Console.PrintWarning(f"  [FILL-HOLE] foglio {si+1}: {e}\n")
                continue

            # pezzi grandi prima: lasciare i piccoli per gli spazi residui.
            candidates = sorted(
                remaining,
                key=lambda p: (self._bbox(p, 0)[0] or 0) * (self._bbox(p, 0)[1] or 0),
                reverse=True)

            # PERF/UI FIX: questo passaggio (FILL-HOLE / riempimento cavità)
            # non chiamava MAI self._tick(), a differenza del BLF e della GA
            # di DeepNest — per foglio+pezzi numerosi restava quindi senza
            # aggiornare il popup di avanzamento né controllare "Stop" per
            # tutta la sua durata, dando l'impressione che il programma si
            # fosse bloccato proprio in questa fase.
            _fh_total = max(1, len(candidates))
            for _fh_idx, part in enumerate(candidates, start=1):
                self._tick(_fh_idx, _fh_total,
                           f"Riempimento cavità — foglio {si+1}, {part.Label}")
                if part not in remaining:
                    continue
                placed = False
                for angle in self._angles_for(part):
                    try:
                        p_grid, p_cols, p_rows, pw, ph = self._rasterize_shape(part, angle, res)
                    except Exception:
                        continue
                    if not p_grid or not pw or not ph:
                        continue
                    if pw > sh['width'] - 2*self.border_margin or ph > sh['height'] - 2*self.border_margin:
                        continue

                    # PERF FIX: stesso pre-filtro applicato a GAP-FILL — conta
                    # le celle libere totali prima di lanciare la scansione
                    # completa (utile soprattutto quando restano pezzi con
                    # cavità reale enorme, es. rondelle, o quando il foglio è
                    # già quasi pieno).
                    try:
                        import numpy as _np_fh
                        _free_fh = int(_np_fh.count_nonzero(
                            ~_np_fh.asarray(occupied, dtype=bool)))
                        if _free_fh < p_cols * p_rows:
                            continue
                    except Exception:
                        pass

                    pos = self._find_fit_in_occupancy(
                        occupied, p_grid, p_cols, p_rows, pw, ph, f_cols, f_rows,
                        size=(sh['width'], sh['height']))
                    if pos is None:
                        continue
                    oc, or_ = pos
                    cx = sh['x_off'] + oc*res + pw/2.0
                    cy = sh['y_off'] + or_*res + ph/2.0
                    try:
                        self._place_part(part, cx, cy, angle, sheet_label=sh['label'])
                        w_real, h_real = self._bbox(part, angle)
                        sh['rects'].append(self._make_placed_entry(
                            part, cx, cy, w_real or pw, h_real or ph, angle))
                        self._update_occupancy(
                            occupied, p_grid, p_cols, p_rows, oc, or_,
                            f_cols, f_rows, part=part)
                        recovered.append(part)
                        remaining.remove(part)
                        placed = True
                        FreeCAD.Console.PrintMessage(
                            f"  ✓ [FILL-HOLE] {part.Label} → foglio {si+1} "
                            f"({cx:.0f},{cy:.0f}) {pw:.0f}×{ph:.0f} ang={angle}°\n")
                        break
                    except Exception as e:
                        FreeCAD.Console.PrintWarning(
                            f"  [FILL-HOLE] piazzamento {part.Label}: {e}\n")
                if not placed:
                    continue

        return recovered, remaining

    # ── DeepNest: NFP (Minkowski/pyclipper) + algoritmo genetico ─────────────

    def pack_deepnest(self, population=None, generations=None):
        """Wrapper sottile: esegue l'implementazione reale sotto cProfile
        se PROFILE_ENABLED (vedi _run_profiled), cosi' anche l'algoritmo
        DeepNest genetico ha lo stesso report diagnostico del BLF."""
        return self._run_profiled(self._pack_deepnest_impl, population, generations)

    def _pack_deepnest_impl(self, population=None, generations=None):
        """
        Nesting con l'algoritmo DeepNest: per ogni pezzo viene estratto il
        contorno reale (poligono, non bbox); il piazzamento usa il No-Fit-
        Polygon calcolato con la somma di Minkowski (libreria Clipper via
        pyclipper — la stessa tecnica dell'addon nativo di DeepNest), mentre
        un algoritmo genetico (selezione, crossover, mutazione) evolve
        l'ordine di inserimento e la rotazione di ciascun pezzo, come la
        classe GeneticAlgorithm di svgnest.js. Vedi Core/DeepNestEngine.py.

        Se la libreria 'pyclipper' non è installata, ripiega automaticamente
        su pack_bottom_left() (rete di sicurezza — non è più un algoritmo
        selezionabile dal menu, solo un fallback tecnico).
        """
        FreeCAD.Console.PrintMessage("\n[NESTING - DeepNest (NFP + genetico)]\n")
        from AdvancedNesting.Core.DeepNestEngine import (DeepNestPacker, extract_outer_polygon,
                                         PYCLIPPER_AVAILABLE, _polygon_area2)

        if not PYCLIPPER_AVAILABLE:
            FreeCAD.Console.PrintWarning(
                "  [DeepNest] libreria 'pyclipper' non trovata — uso Bottom-Left "
                "Fill come ripiego.\n  Installa con: pip3 install pyclipper --user\n"
            )
            return self._pack_blf()

        doc = FreeCAD.ActiveDocument
        parts = list(self.parts)
        if not parts:
            self.statistics['unplaced_labels'] = []
            return []

        self._choose_first_sheet()
        # DeepNest calcola su un'unica misura di foglio. Se un pezzo non entra
        # in quello scelto, o il lavoro lo supera e il magazzino offre altre
        # misure, si usa il Bottom-Left che sceglie il foglio caso per caso.
        options = [self._size_options(p) for p in parts]
        too_big = any(o and not entra(o, self.sw, self.sh, self.border_margin)
                      for o in options)
        other_sizes = any(
            v['quantita'] > 0 and (abs(v['larghezza'] - self.sw) > 1.0 or
                                   abs(v['altezza'] - self.sh) > 1.0)
            for v in self._stock)
        overflow = not too_big and other_sizes and not basta_per_tutto(
            options, self.sw, self.sh, self.border_margin, self.gap_between)
        multi = too_big or overflow
        sagomati = any(v['quantita'] > 0 and v.get('contorno') for v in self._stock)
        motivo = ''
        if (self._first_stock or {}).get('contorno') or (multi and sagomati):
            motivo = 'sfridi sagomati in magazzino'
        elif multi and self.sheet_choice == MANUALE:
            motivo = 'più misure con scelta foglio manuale'
        if motivo:
            FreeCAD.Console.PrintMessage(
                f"  [DeepNest] {motivo} — uso Bottom-Left Fill.\n")
            return self._pack_blf()
        if multi:
            FreeCAD.Console.PrintMessage(
                "  [DeepNest] più misure di foglio: compongo un foglio alla volta.\n")

        # PROFILO VELOCE ADATTIVO: evita 8x6 valutazioni su commesse grandi.
        # I lavori piccoli mantengono più ricerca; aumentando i pezzi riduciamo
        # la GA perché il costo NFP cresce rapidamente.
        if population is None or generations is None:
            n = len(parts)
            if n <= 10:
                population = 10 if population is None else population
                generations = 8 if generations is None else generations
            elif n <= 30:
                population = 8 if population is None else population
                generations = 5 if generations is None else generations
            else:
                population = 6 if population is None else population
                generations = 3 if generations is None else generations
        population = max(4, int(population))
        generations = max(1, int(generations))
        FreeCAD.Console.PrintMessage(
            f"  [DeepNest] profilo veloce: popolazione={population}, "
            f"generazioni={generations}, pezzi={len(parts)}\n"
        )

        # ── raggruppa i pezzi geometricamente identici ───────────────────────
        # OTTIMIZZAZIONE VELOCITA': in un nesting reale è comunissimo avere
        # N copie fisiche dello stesso pezzo (stessa lamiera, quantità
        # multipla). Prima di questa modifica il contorno reale (poligono)
        # veniva estratto — e l'NFP ricalcolato — separatamente per OGNI
        # istanza fisica, anche quando la forma era identica: con 30 copie
        # dello stesso pezzo il lavoro cresceva come 30×30 combinazioni
        # invece di 1 sola. Qui i pezzi vengono prima raggruppati per
        # "firma" geometrica (dimensioni bbox + area, arrotondate); il
        # contorno viene estratto una sola volta per gruppo, e lo stesso
        # group_id viene passato al motore DeepNest al posto dell'indice
        # fisico grezzo — la cache NFP del packer (già basata sulla forma)
        # fa il resto.
        def _shape_signature(shape):
            bb = shape.BoundBox
            try:
                area = round(shape.Area, 3)
            except Exception:
                area = 0.0
            return (round(bb.XLength, 3), round(bb.YLength, 3),
                    round(bb.ZLength, 3), area)

        group_of_sig = {}      # firma -> group_id
        group_parts = {}       # group_id -> lista di parti fisiche (istanze)
        part_group_id = []     # per ogni part in parts[], il group_id assegnato
        for part in parts:
            sig = _shape_signature(part.Shape)
            gid = group_of_sig.get(sig)
            if gid is None:
                gid = len(group_of_sig)
                group_of_sig[sig] = gid
                group_parts[gid] = []
            group_parts[gid].append(part)
            part_group_id.append(gid)

        if len(group_parts) < len(parts):
            FreeCAD.Console.PrintMessage(
                f"  [DeepNest] {len(parts)} pezzi raggruppati in "
                f"{len(group_parts)} forme uniche (contorno/NFP calcolati "
                f"una sola volta per forma, non per istanza)\n"
            )

        # ── estrae il contorno reale (poligono) una sola volta per gruppo ────
        # FIX (angoli suggeriti globali → per-forma): ogni gruppo (= forma
        # unica) usa SOLO i propri angoli (base comune + i suoi eventuali
        # SuggestedAngles), non l'unione di quelli di tutte le forme
        # presenti nel piano. angles_by_group viene passato al GA più sotto
        # così anche la scelta casuale di rotazione durante crossover/
        # mutazione resta per-forma invece che su una lista globale fusa.
        variants = {}
        angles_by_group = {}
        uniform_angles_by_group = {}
        for gid, group in group_parts.items():
            sample = group[0]
            group_angles = self._angles_for(sample)
            angles_by_group[gid] = group_angles
            variants[gid] = {}
            for angle in group_angles:
                self._tick()
                try:
                    poly = extract_outer_polygon(sample.Shape, angle)
                    ref = DeepNestPacker._ref_point(poly)
                    norm = DeepNestPacker._normalize(poly, ref)
                    variants[gid][angle] = (norm, ref)
                except Exception as e:
                    FreeCAD.Console.PrintWarning(
                        f"  [DeepNest] contorno non estratto ({sample.Label}, {angle}°): {e}\n"
                    )
            # Varianti extra a +45 gradi, usate SOLO dagli individui uniformi
            # della GA (non entrano in angles_by_group: crossover e mutazione
            # restano a passi di 90). Solo per forme ruotabili.
            uniform_angles_by_group[gid] = list(group_angles)
            if (getattr(self, 'uniform_45_seeds', True)   # False = solo passi di 90
                    and len(group_angles) > 1 and variants[gid]):
                for angle in sorted({(a + 45) % 360 for a in group_angles} - set(group_angles)):
                    self._tick()
                    try:
                        poly = extract_outer_polygon(sample.Shape, angle)
                        ref = DeepNestPacker._ref_point(poly)
                        norm = DeepNestPacker._normalize(poly, ref)
                        variants[gid][angle] = (norm, ref)
                        uniform_angles_by_group[gid].append(angle)
                    except Exception:
                        pass
            if not variants[gid]:
                # Fallback: rettangolo bbox se l'estrazione fallisce per tutti gli angoli
                w, h = self._bbox(sample, 0)
                w = w or 10.0
                h = h or 10.0
                rect = [(0.0, 0.0), (w, 0.0), (w, h), (0.0, h)]
                variants[gid][0] = (rect, (0.0, 0.0))

        # Una entry per ISTANZA fisica (con ripetizioni), ma col group_id
        # condiviso: è così che il motore genetico sa che sono la stessa forma.
        part_ids = list(part_group_id)

        def _nest_su(w, h, ids):
            packer = DeepNestPacker(
                w, h, self.border_margin, self.gap_between,
                self.rotation_angles, population=population, generations=generations,
                log=FreeCAD.Console.PrintMessage,
                angles_by_group=angles_by_group,
                uniform_angles_by_group=uniform_angles_by_group,
                time_budget=30.0,   # secondi: oltre, si usa il miglior layout trovato
            )

            packer.fill_first = multi

            # Tiene viva l'interfaccia grafica durante il calcolo (che gira
            # nel thread principale di FreeCAD): senza questo, per tutta la
            # durata della GA la finestra risulta "non risponde".
            # Aggiorna anche il popup "Esecuzione in corso" (barra + possibilità
            # di Stop): il callback viene richiamato una volta per ogni
            # individuo valutato, quindi popolazione*generazioni chiamate in
            # totale — usato come stima approssimativa di avanzamento.
            # IL CALCOLO GIRA IN UN THREAD SEPARATO: la GA (poligoni + Clipper)
            # non tocca FreeCAD ne' Qt, quindi puo' girare in background mentre
            # il thread principale continua a gestire finestra, contatore del
            # tempo e tasto Stop (Clipper rilascia il GIL: misurato, il thread
            # principale resta reattivo anche durante le somme di Minkowski).
            # Regole: il worker NON deve mai chiamare Qt/FreeCAD — log e
            # avanzamento passano da strutture condivise lette qui, sul thread
            # principale.
            import threading
            _ga_total = max(1, population * generations)
            _st = {'evals': 0, 'done': 0, 'total': 1, 'result': None, 'exc': None}
            _log_buf = []
            _cancel = threading.Event()

            packer.log = _log_buf.append

            def _w_tick(done, total):
                _st['done'], _st['total'] = done, max(1, total)
                if _cancel.is_set():
                    raise NestingCancelled()

            def _w_gen():
                _st['evals'] += 1
                if _cancel.is_set():
                    raise NestingCancelled()

            def _worker():
                try:
                    _st['result'] = packer.run(ids, variants,
                                               on_generation=_w_gen, on_tick=_w_tick)
                except BaseException as e:      # incluso NestingCancelled
                    _st['exc'] = e

            def _drain_log():
                while _log_buf:
                    FreeCAD.Console.PrintMessage(_log_buf.pop(0))

            _th = threading.Thread(target=_worker, name="DeepNestGA", daemon=True)
            _th.start()
            try:
                while _th.is_alive():
                    _th.join(0.05)
                    _drain_log()
                    frac = (_st['evals'] + _st['done'] / _st['total']) / _ga_total
                    self._tick(int(min(0.99, frac) * 1000), 1000,
                               f"DeepNest — individuo {min(_st['evals'] + 1, _ga_total)}/{_ga_total}, "
                               f"pezzo {_st['done']}/{_st['total']}")
                    _pump_gui_events(force=True)
            except BaseException:
                # Stop dell'utente (o errore): ferma il worker e aspetta che esca,
                # tenendo viva la finestra nel frattempo.
                _cancel.set()
                while _th.is_alive():
                    _th.join(0.05)
                    _pump_gui_events(force=True)
                _drain_log()
                raise
            _drain_log()
            if _st['exc'] is not None:
                raise _st['exc']
            return _st['result']

        if multi:
            def _nest(w, h, ids):
                FreeCAD.Console.PrintMessage(
                    f"  [DeepNest] foglio {w:.0f}×{h:.0f}, {len(ids)} pezzi da piazzare\n")
                return _nest_su(w, h, ids)[0]

            aree, ingombri = {}, {}
            for gid, per_angolo in variants.items():
                poly = next(iter(per_angolo.values()))[0]
                aree[gid] = abs(_polygon_area2(poly)) / 2.0
                ingombri[gid] = self._size_options(group_parts[gid][0])
            placements, voci = componi_fogli(
                part_ids, aree, ingombri, self._stock, self.border_margin, _nest)
            misure = [(v['larghezza'], v['altezza'], v) for v in voci]
            sheets_used = len(voci)
        else:
            placements, sheets_used, ga_stats = _nest_su(self.sw, self.sh, part_ids)
            FreeCAD.Console.PrintMessage(
                f"  [DeepNest] risultato: {sheets_used} fogli, "
                f"fitness={ga_stats.get('fitness', 0):.1f}\n"
            )
            misure = [(self.sw, self.sh, self._first_stock)] * sheets_used

        # ── crea i fogli necessari (stessa griglia usata dal BLF) ────────────
        sheets_meta = []
        for idx, (w, h, voce) in enumerate(misure, start=1):
            x_off, y_off = self._next_origin(sheets_meta)
            sheet_obj = self._make_sheet(doc, idx, x_off, y_off, size=(w, h), stock=voce)
            sheets_meta.append({'x_off': x_off, 'y_off': y_off, 'width': w, 'height': h,
                                'rects': [], 'label': sheet_obj.Label, 'sheet_obj': sheet_obj})
            self._res_w, self._res_h = max(self._res_w, w), max(self._res_h, h)

        # ── applica i piazzamenti ai pezzi FreeCAD ───────────────────────────
        # p['part_idx'] è ora un group_id (condiviso da più istanze fisiche
        # identiche, vedi raggruppamento sopra): si consuma una coda di
        # istanze fisiche per gruppo, nell'ordine in cui compaiono nei
        # piazzamenti. Le istanze dello stesso gruppo sono geometricamente
        # indistinguibili quindi l'ordine di assegnazione non ha importanza.
        group_queue = {gid: list(members) for gid, members in group_parts.items()}
        all_placed = []
        unplaced_labels = []
        for p in placements:
            gid = p['part_idx']
            queue = group_queue.get(gid)
            if not queue:
                continue  # non dovrebbe accadere: più placement che istanze nel gruppo
            part = queue.pop(0)
            if p['sheet'] is None:
                unplaced_labels.append(part.Label)
                continue
            angle = p['angle']
            _norm, ref = variants[gid][angle]
            rx, ry = ref
            s = sheets_meta[p['sheet']]
            # Traslazione finale nel frame "shape ruotata di angle attorno
            # all'origine" — lo stesso frame usato da extract_outer_polygon
            # e da _bbox_outer, quindi coerente con _place_part.
            tx = s['x_off'] + p['dx'] - rx
            ty = s['y_off'] + p['dy'] - ry
            try:
                part.Placement = Placement(Vector(tx, ty, 0), Rotation(Vector(0, 0, 1), angle))
                if not hasattr(part, 'NestSheetName'):
                    part.addProperty('App::PropertyString', 'NestSheetName',
                                      'Nesting', 'Foglio di nesting assegnato')
                part.NestSheetName = s['label']
                all_placed.append(part)
            except Exception as e:
                FreeCAD.Console.PrintWarning(f"  [DeepNest] piazzamento fallito {part.Label}: {e}\n")
                unplaced_labels.append(part.Label)

        # FILL-HOLE ATTIVO: prima del risultato finale prova a recuperare
        # i pezzi non piazzati dentro fori/cavita' reali dei pezzi gia' nestati.
        # E' intenzionalmente dopo DeepNest/NFP: non rallenta il calcolo GA.
        if unplaced_labels:
            by_label = {p.Label: p for p in parts}
            unplaced_parts = [by_label[x] for x in unplaced_labels if x in by_label]
            try:
                recovered, still_unplaced = self._deepnest_fill_holes(
                    sheets_meta, all_placed, unplaced_parts)
                if recovered:
                    all_placed.extend(recovered)
                    recovered_names = {p.Label for p in recovered}
                    unplaced_labels = [x for x in unplaced_labels if x not in recovered_names]
                    FreeCAD.Console.PrintMessage(
                        f"  [FILL-HOLE] recuperati {len(recovered)} pezzi nei fori/cavita'.\n")
            except NestingCancelled:
                # FIX: NestingCancelled è una Exception come le altre — senza
                # questo except dedicato veniva intercettata dal generico
                # "except Exception" sotto e "ingoiata" con un warning: la
                # pressione di "Stop" durante il riempimento cavità non
                # fermava realmente il nesting.
                raise
            except Exception as _fh:
                FreeCAD.Console.PrintWarning(f"  [FILL-HOLE] skip: {_fh}\n")

        # CONSOLIDAMENTO FILL-HOLE: il blocco qui sopra scatta solo per i pezzi
        # RIMASTI NON PIAZZATI, ma DeepNest apre sempre un nuovo foglio invece
        # di lasciare un pezzo senza posto: in pratica "unplaced_labels" resta
        # quasi sempre vuoto e il riempimento dei fori non partiva mai. Qui lo
        # si applica ai pezzi dell'ULTIMO foglio: si prova a rimetterli nei
        # fori/cavita' reali dei fogli precedenti; se l'ultimo foglio si svuota
        # del tutto viene eliminato (un foglio in meno).
        if sheets_used > 1 and sheets_meta:
            try:
                last_meta = sheets_meta[-1]
                last_label = last_meta['label']
                on_last = [p for p in all_placed
                           if getattr(p, 'NestSheetName', '') == last_label]
                earlier = [p for p in all_placed
                           if getattr(p, 'NestSheetName', '') != last_label]
                if on_last:
                    recovered2, left = self._deepnest_fill_holes(
                        sheets_meta[:-1], earlier, on_last)
                    if recovered2:
                        FreeCAD.Console.PrintMessage(
                            f"  [FILL-HOLE] consolidamento: {len(recovered2)}/"
                            f"{len(on_last)} pezzi dell'ultimo foglio spostati "
                            f"nei fori dei fogli precedenti.\n")
                        if not left:
                            sheet_obj = last_meta.get('sheet_obj')
                            try:
                                if sheet_obj is not None:
                                    doc.removeObject(sheet_obj.Name)
                            except Exception as _rm:
                                FreeCAD.Console.PrintWarning(
                                    f"  [FILL-HOLE] rimozione foglio vuoto fallita: {_rm}\n")
                            sheets_meta.pop()
                            sheets_used -= 1
                            FreeCAD.Console.PrintMessage(
                                f"  [FILL-HOLE] ultimo foglio svuotato e rimosso: "
                                f"fogli usati = {sheets_used}\n")
                    else:
                        FreeCAD.Console.PrintMessage(
                            "  [FILL-HOLE] consolidamento: nessun foro utile per i "
                            "pezzi dell'ultimo foglio.\n")
            except NestingCancelled:
                raise
            except Exception as _fc:
                FreeCAD.Console.PrintWarning(f"  [FILL-HOLE] consolidamento saltato: {_fc}\n")

        self.statistics['parts_placed'] = len(all_placed)
        self.statistics['parts_failed'] = len(unplaced_labels)
        self.statistics['unplaced_labels'] = unplaced_labels
        self.statistics['sheets_used'] = max(sheets_used, 1)
        self._stat_sheets = sheets_meta
        self._calc_stats(all_placed, max(sheets_used, 1))

        try:
            self._aggiorna_quantity_residua(all_placed)
        except Exception as _qe:
            FreeCAD.Console.PrintWarning(
                f"[DeepNest] Aggiornamento Quantity residua fallito: {_qe}\n"
            )

        return all_placed

