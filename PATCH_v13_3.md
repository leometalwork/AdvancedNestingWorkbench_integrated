# Patch v13.3 — Changelog

## Fix applicati

### ExportCommands.py
- **FIX A — Filtro copie (_objects_for_sheet):**
  Il filtro `include_copies=False` cercava solo `'_q'` nel nome.
  PartExpander usa `_inst`, NestingEngine usa `_copy_` → copie non venivano
  mai escluse. Ora tutti e tre i suffissi sono filtrati correttamente.

- **FIX B — `doc.recompute()` prima della raccolta oggetti:**
  Aggiunto all'inizio di `_objects_for_sheet()`. I Placement delle istanze
  create da PartExpander/_expand_parts sono validi solo dopo recompute.
  Senza, il test bbox-vs-foglio usava il Placement pre-nesting e
  i pezzi venivano esclusi dall'export anche se correttamente posizionati.

- **FIX C — `$LIMMAX` nel DXF esportato (writer ezdxf):**
  Il writer ora scrive `$LIMMIN`, `$LIMMAX`, `$EXTMIN`, `$EXTMAX` reali
  letti da SheetWidth/SheetHeight. Prima usciva sempre (420,297) — A3 default.

- **FIX D — `$LIMMAX` nel DXF esportato (writer OCC/R12):**
  Stessa correzione nel writer fallback per FreeCAD senza ezdxf.

### CavityNestingEngineV2.py
- **FIX E — Import shapely con graceful fallback:**
  Se `shapely` non è disponibile il motore continua con bbox (nessun crash).
  Con shapely: collision detection precisa su forme irregolari.

- **FIX F — `_fits_any_slot()` con Shapely:**
  Per forme irregolari, testa la forma OCC reale traslata nel centro della
  cavità contro il cerchio Shapely. Elimina i falsi negativi su profili
  concavi, forme a L/T, poligoni irregolari. Fallback automatico a bbox
  se shapely non disponibile.

- **FIX G — `_shapely_fits_circle()` + `_part_to_shapely()` + `_get_shapely()`:**
  Nuovi metodi per conversione Part→Shapely con cache e test preciso
  cerchio-contenimento-forma.

- **FIX H — `_coords_in_sheet()` in CavityNestingEngineV2:**
  Nuovo metodo che verifica che ogni coordinata di piazzamento sia dentro
  i margini del foglio reale (border_margin su tutti i lati).
  Usato in `_try_slots()` prima di confermare il posizionamento.

- **FIX I — `_collision_in_slot()` robusto:**
  Gestisce tuple con lunghezza variabile negli occupanti (backward compat).

### Core/NestingEngine.py
- **FIX J — Post-placement verification in `_place_part()`:**
  Dopo aver calcolato il Placement, verifica con `Placement.multVec()` che
  il centro mondo corrisponda al target (cx, cy). Se lo scostamento supera
  0.5mm, applica una correzione alla Base del Placement.
  Risolve i casi in cui il calcolo `cx - ocx` non porta esattamente al
  centro target a causa di arrotondamenti OCC o coordinate DXF assolute.

## Installazione shapely (una tantum in FreeCAD)
Nella console Python di FreeCAD:
```python
import subprocess, sys
subprocess.run([sys.executable, '-m', 'pip', 'install', 'shapely', '--break-system-packages'])
```

## File modificati
- Commands/ExportCommands.py
- Commands/CavityNestingEngineV2.py
- Core/NestingEngine.py
