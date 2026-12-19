# Modifiche v4.0 — Solo Bottom-to-Left + DeepNest

## Rimosso (tutti gli algoritmi tranne Bottom-to-Left)
- Cavità V2 (host/guest): CavityDetectorV2.py, CavityNestingCommandV2.py, CavityNestingEngineV2.py
- NFP Shapely (archi reali): Core/ShapelyNFP.py, metodo pack_shapely_nfp()
- Nesting Unificato (Crescent+NFP): UnifiedNestingEngine.py, CrescentCavityFill.py (+ backup),
  CrescentNesting.py, CVNestingEngine.py, Core/NFPEngine.py, metodo pack_unified() e pack_fill_holes()
- File morti/non referenziati: NestingCompleto.py, GeometricHoleFiller.py, NestingEngine_orig.py,
  Core/NestingEngine_old.py, Core/GeneticAlgorithm.py (mai usato), Core/PartExpander.py (mai usato),
  Commands/Panels.py (duplicato non importato), metodo pack_fast() (mai chiamato dalla UI)
- Comando toolbar "Nesting NFP (Shapely)" e relativa voce di menu

Nota: la fase opzionale "Crescent chain" dentro pack_bottom_left() (incastro
automatico di mezzalune) dipendeva dai moduli Crescent* ora rimossi: è
avvolta in try/except, quindi il BLF continua a funzionare normalmente,
semplicemente senza quella scorciatoia — coerente con la richiesta di
tenere solo il Bottom-to-Left "classico".

## Aggiunto: algoritmo DeepNest
Nuovo file `Core/DeepNestEngine.py` + metodo `NestingEngine.pack_deepnest()`:
- NFP (No-Fit-Polygon) calcolato con la SOMMA DI MINKOWSKI via Clipper
  (libreria `pyclipper`) — la stessa tecnica geometrica su cui si basa
  l'addon nativo C++ di DeepNest (minkowski.cc).
- Algoritmo GENETICO (selezione elitista, crossover a ordine, mutazione)
  che evolve l'ordine di inserimento e la rotazione dei pezzi, come la
  classe GeneticAlgorithm di svgnest.js.
- Placement worker "bottom-left" sulla regione ammissibile calcolata come
  Inner-Fit-Polygon del foglio meno l'unione degli NFP con i pezzi già
  piazzati (stessa euristica "gravity" di placementworker.js).
- Popolazione/generazioni della GA si adattano automaticamente al numero
  di pezzi per restare interattivo.
- Se `pyclipper` non è installato, avvisa in console e ripiega
  automaticamente su Bottom-Left Fill.

Differenze dichiarate rispetto al DeepNest originale:
- Il contenitore è sempre un foglio rettangolare → l'Inner-Fit-Polygon
  contro il foglio è calcolato in forma chiusa (esatto per un contenitore
  convesso rettangolare) invece che con un secondo Minkowski sum: più
  veloce, matematicamente equivalente.
- I fori interni ai pezzi non vengono considerati nel NFP (come già
  accadeva nel Bottom-to-Left storico del workbench).
- Esecuzione mono-thread nel processo di FreeCAD (niente worker paralleli
  come nell'originale Electron/Node).

## UI
- Combo "Metodo" nel pannello Nesting ridotto a due sole voci:
  **Bottom to Left** e **DeepNest (NFP genetico)**.
- `InitGui.py` installa automaticamente `pyclipper` al primo avvio del
  workbench (stesso meccanismo già usato per `ezdxf` e `shapely`); se
  l'installazione fallisce, DeepNest ripiega su Bottom-to-Left con un
  avviso in console.

## Test eseguiti in questo ambiente
- `python3 -m py_compile` su tutti i file `.py` del workbench: OK.
- Test di logica del placement (GA + sottrazione NFP + scelta punto
  bottom-left) con un mock locale di `pyclipper` limitato a rettangoli:
  4 pezzi piazzati correttamente senza sovrapposizioni, con overflow
  automatico su nuova riga/foglio. La vera libreria `pyclipper` non è
  installabile in questo ambiente sandbox (nessun accesso a internet),
  quindi **il primo test reale va fatto dentro FreeCAD** con pezzi DXF
  veri prima di usarlo in produzione.


# PATCH v15.6 — FILL-HOLE reale + DeepNest FAST
- FILL-HOLE: la rasterizzazione ora include anche cerchi/loop chiusi. I fori
  interni non vengono più scartati, quindi il ray-casting even/odd lascia la
  cavità realmente libera.
- DeepNest: profilo GA adattivo quando non vengono passati parametri:
  <=10 pezzi 6×4, 11–30 pezzi 5×3, >30 pezzi 4×2.
  Questo riduce sensibilmente le valutazioni NFP sui lavori grandi.
