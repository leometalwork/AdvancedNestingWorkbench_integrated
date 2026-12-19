# Advanced Nesting Workbench — Patch: DXFAnalyzer v1.0

## Problema riscontrato

Quando si importa un file DXF con forma **irregolare/concava** (es. `4745857-colomba.dxf`,
una silhouette a forma di colomba, 331 segmenti LINE, ~292×276 mm),
il workbench presentava tre criticità:

| # | Problema | Effetto |
|---|----------|---------|
| 1 | **Collision detection solo a bbox rettangolare** | Pezzi irregolari venivano accostati usando il loro rettangolo di ingombro; una forma convessa come la colomba lasciava zone vuote o rischiava sovrapposizioni se la bbox non era rappresentativa |
| 2 | **Nessun rilevamento fori per DXF solo-LINE** | Il `CavityDetectorV2` cercava cerchi (`CIRCLE` entity) o wire chiusi, ma un DXF esportato come poligonale di linee non contiene `CIRCLE` entities; i fori tracciati come poligoni non venivano classificati |
| 3 | **Nessuna rotazione automatica all'import** | Il pezzo veniva importato sempre a 0°, anche se ruotato di un certo angolo avrebbe occupato un'area di bounding box significativamente minore |

---

## Soluzione implementata

### Nuovo file: `Commands/DXFAnalyzer.py`

Modulo autonomo con tre classi:

```
DXFShapeAnalyzer     ← analyzer principale (entry point: .analyze(part))
ShapeAnalysis        ← dataclass risultato (cerchio, bbox, fori, angolo)
HoleInfo             ← descrizione singolo foro/cavità interna
```

#### 1. Cerchio circoscritto (anti-collisione)

```
centroide = media di tutti i punti campionati sul contorno esterno
raggio    = distanza massima dal centroide a qualsiasi punto del contorno
```

Il cerchio circoscritto **garantisce** che due pezzi con distanza centro-centro
≥ r₁ + r₂ + gap non si sovrappongano MAI, indipendentemente dalla forma.

Per la colomba:
- Centroide: (195.14, 124.80)
- Raggio circoscritto: **185.79 mm** (ø 371.59 mm)

#### 2. Classificazione fori ospitanti

Il detector distingue:

| Tipo | Condizione |
|------|-----------|
| `circle` | Edge circolare chiuso (360°) completamente interno al contorno esterno |
| `square` | Wire chiuso rettangolare con ratio lati > 0.85, interno al contorno |
| `rect`   | Wire chiuso rettangolare con ratio lati ≤ 0.85, interno al contorno |

Per la colomba: **0 fori** (DXF composto solo da 331 LINE senza loop interni chiusi).

Ogni `HoleInfo` espone:
- `.can_fit_circle(r, clearance)` → bool
- `.can_fit_rect(w, h, clearance)` → bool

#### 3. Auto-orientamento (minimum bounding box)

Scansione degli angoli 0°…179° a passi di 5° (configurabile).
Per ogni angolo: ruota tutti i punti campionati, calcola w×h del bbox ruotato.

Per la colomba:
- Angolo ottimale: **165°**
- BBox originale: 291.49 × 275.74 mm = 80 375 mm²
- BBox ottimale: 240.63 × 280.10 mm = 67 402 mm²
- Riduzione area: **16.1%** → rotazione applicata automaticamente

La soglia di applicazione automatica è **5%** (configurabile).

---

## File modificati

### `Commands/PartCommands.py`

**Aggiunto** caricamento opzionale di `DXFShapeAnalyzer` (graceful degradation
se il modulo non è disponibile):

```python
def _load_dxf_analyzer():
    try:
        from Commands.DXFAnalyzer import DXFShapeAnalyzer
        return DXFShapeAnalyzer
    except ImportError:
        ...
```

**Aggiunto** helper `_apply_rotation_around_outer_center(part, analysis)`:
applica la rotazione ottimale ruotando attorno al centroide del contorno esterno,
con la stessa logica di `RotatePartCommand` (coerenza con il resto del workbench).

**Aggiunto** nel loop di `ImportDXFCommand.Activated()`, dopo la creazione della parte:

```python
analysis = DXFShapeAnalyzer.analyze(parte, rotation_step=5)
DXFShapeAnalyzer.tag_part_with_analysis(parte, analysis)
DXFShapeAnalyzer.add_circumscribed_circle_visual(doc, parte, analysis)

# Auto-orientamento se riduzione BBox > 5%
if analysis.best_angle != 0 and opt_area < orig_area * 0.95:
    _apply_rotation_around_outer_center(parte, analysis)
```

Le proprietà aggiunte alla parte FreeCAD (visibili nel pannello Proprietà):

| Proprietà | Tipo | Descrizione |
|-----------|------|-------------|
| `CircRadius` | Float | Raggio cerchio circoscritto (mm) |
| `CircDiameter` | Float | Diametro cerchio circoscritto (mm) |
| `CircCenterX/Y` | Float | Centro del cerchio circoscritto |
| `BestAngle` | Float | Angolo ottimale nesting (°) |
| `HoleCount` | Integer | Numero fori interni rilevati |
| `HoleSummary` | String | Riepilogo testuale fori |

Viene anche aggiunto un oggetto **visivo** `CircumCircle_<NomeParte>` (arancione,
non selezionabile) che mostra il cerchio circoscritto nel documento FreeCAD.

### `Core/NestingEngine.py`

**Aggiunto** metodo statico `_get_circumscribed_radius(part)`:
legge `CircRadius`, `CircCenterX`, `CircCenterY` dalla parte se presenti.

**Aggiunto** metodo `_make_placed_entry(part, cx, cy, w, h, angle)`:
costruisce la tupla `placed_rects` con priorità:
1. `('circumscribed', r)` se la parte ha `CircRadius` → **nuovo**
2. `('circle', r)` se è un cerchio puro geometrico → esistente
3. bbox rettangolare → fallback

**Aggiornato** `_collides()`: gestisce il tag `'circumscribed'` con la stessa
logica circolare già usata per `'circle'`.

**Aggiornati** tutti i punti di inserimento in `placed_rects` in `pack_fast()`
e `_pack_blf()` per usare `_make_placed_entry()` al posto del codice inline.

### `Commands/__init__.py`

Aggiunto import opzionale di `DXFShapeAnalyzer`, `ShapeAnalysis`, `HoleInfo`.

---

## Struttura finale

```
AdvancedNestingWorkbench/
├── Commands/
│   ├── DXFAnalyzer.py          ← NUOVO
│   ├── PartCommands.py         ← MODIFICATO
│   └── __init__.py             ← MODIFICATO
├── Core/
│   └── NestingEngine.py        ← MODIFICATO
└── PATCH_DXF_ANALYZER.md       ← QUESTO FILE
```

---

## Installazione

Sostituire i file modificati nella cartella del workbench FreeCAD:

```
~/.local/share/FreeCAD/Mod/AdvancedNestingWorkbench/
```

oppure scompattare l'intero archivio `AdvancedNestingWorkbench_v2_patched.tar.gz`
nella cartella `Mod/` di FreeCAD.

---

## Compatibilità

- FreeCAD 1.0+ (testato su v1.1 con Python 3.12)
- Nessuna dipendenza esterna aggiuntiva
- Graceful degradation: se `DXFAnalyzer` non viene caricato,
  il workbench funziona esattamente come prima (nessuna regressione)

---

## Patch v1.1 — Fix export DXF e collisioni (da nesting_Foglio_01.dxf)

### Problemi osservati nel DXF esportato

Analisi del file `nesting_Foglio_01.dxf`:
- **10 cerchi CIRCLE** nel layer `Sketch`, di cui 1 con `r=185.79` = cerchio circoscritto della colomba
- **Tutte le forme sovrapposte** attorno alle coordinate (~220, ~124) invece di essere distribuite sul foglio 2440×1220 mm
- **Draft→Sketch attivo di default** → causa principale delle sovrapposizioni

### Fix applicati in questa sessione

#### `Commands/ExportCommands.py`

**Filtro oggetti di analisi:**
```python
if o.Name.startswith('CircumCircle_'):
    continue   # mai esportato
if '_tmp_' in o.Name:
    continue   # oggetti temporanei workbench
```

**Draft→Sketch disabilitato di default:**
```python
self.chk_via_sketch.setChecked(False)  # era True
# Label aggiornato con avviso rosso: "ignora Placement — sconsigliato"
```
`Draft.make_sketch()` ricrea la geometria **ignorando `obj.Placement`**, quindi tutti i pezzi finivano all'origine. Ora di default si usa il writer OCC diretto.

**Placement applicato in entrambi i writer (OCC e ezdxf):**
```python
shape = obj.Shape.copy()
if obj.Placement and not obj.Placement.isNull():
    shape.transformShape(obj.Placement.toMatrix(), False)
```
Questo trasforma ogni shape nello spazio globale prima di scrivere gli edge nel DXF, garantendo che le coordinate corrispondano alla posizione di nesting.

#### `Commands/PartCommands.py`

**Cerchio circoscritto NON aggiunto al documento:**
```python
# Prima: DXFShapeAnalyzer.add_circumscribed_circle_visual(doc, parte, analysis)
# Ora: solo calcolo interno, nessun Part::Feature creato
```
Il cerchio esiste solo in memoria durante l'analisi. Non può essere racconto da nessun export path.

#### `Core/NestingEngine.py` — collision detection bidirezionale

`_collides` ora accetta `incoming_r=None`:
- **Cerchio vs cerchio** (entrambe le parti con `CircRadius`): `dist < r1 + r2 + gap`
- **Cerchio entrante vs bbox piazzato**: distanza punto-rettangolo
- **Bbox entrante vs cerchio piazzato**: distanza punto-rettangolo (pre-esistente)
- **Bbox vs bbox**: overlap rettangolare (pre-esistente)

`_find_blf` riceve `incoming_r` come parametro e lo propaga a `_collides`.

Tutti i call site in `pack_fast` e `_pack_blf` ora passano:
```python
incoming_r = self._get_circumscribed_radius(part)[0]
```

#### `Commands/CavityNestingEngineV2.py`

`_build_placed_rects` usa `CircRadius` con priorità su `_is_pure_circle`:
```python
circ_r = float(part.CircRadius) if hasattr(part, 'CircRadius') else 0.0
if circ_r > 0:
    entries.append((cx, cy, rw, rh, 'circumscribed', circ_r))
```

### File modificati in v1.1

| File | Modifica |
|------|----------|
| `Commands/ExportCommands.py` | Filtro CircumCircle_, Placement fix (OCC+ezdxf), via_sketch off |
| `Commands/PartCommands.py` | Rimossa creazione visuale cerchio circoscritto |
| `Core/NestingEngine.py` | `_collides` bidirezionale, `_find_blf` incoming_r |
| `Commands/CavityNestingEngineV2.py` | `_build_placed_rects` usa CircRadius |
