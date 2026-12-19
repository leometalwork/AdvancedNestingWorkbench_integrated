# Advanced Nesting Workbench — Analisi Completa v9.0

## Architettura moduli

```
ANW-v9/
├── AdvancedNestingWorkbench.py   # Entry point FreeCAD workbench
├── InitGui.py                    # Registrazione GUI
├── qt_compat.py                  # Compatibilità Qt5/Qt6
├── Core/
│   ├── NestingEngine.py          # BLF + Griglia uniforme (posizionamento foglio)
│   ├── GeneticAlgorithm.py       # Algoritmo genetico (ottimizzazione avanzata)
│   └── Statistics.py             # Statistiche efficienza
├── Commands/
│   ├── CavityDetectorV2.py       # *** v3.0: rileva cavità circolari + rettangolari/quadrate ***
│   ├── CavityNestingEngineV2.py  # *** ENGINE PRINCIPALE v9.0 — logica guest/host corretta ***
│   ├── CavityNestingCommandV2.py # Comando FreeCAD (entry point UI)
│   └── ...                       # Altri comandi
└── UI/
    └── Panels.py                 # Pannelli UI FreeCAD v9.0
```

---

## Logica GUEST / HOST — v9.0 (CORRETTA)

### PRE-NESTING: Scansione e classificazione DXF

1. **Classificazione per dimensioni esterne** — BBox decrescente.
2. **Cavità interne** circolari, quadrate o rettangolari → classificate come "HOSTING".
3. **Perimetro esterno** di ogni pezzo → classificato come "GUEST".

### Tabella ruoli

| Ruolo      | Condizione                                                          |
|------------|---------------------------------------------------------------------|
| PURE_HOST  | Area ≥ 35% dell'area massima AND cavità ≥ 25% area del pezzo       |
| DUAL       | Ha cavità ma di dimensioni minori, o pezzo non abbastanza grande    |
| GUEST_ONLY | Nessuna cavità rilevata                                             |

### Regola cardine

> **Un pezzo marcato come "guest" nel PRIMO posizionamento NON può
> essere considerato hosting.**
> Un DUAL che entra in una cavità (= diventa guest) NON apre
> le proprie cavità interne — in nessun caso.

### Ordine di esecuzione

```
FASE 1  →  PURE_HOST posizionati per primi sul foglio (BLF, area decrescente).
           Cavità interne → subito marcate "hosting LIBERO".

FASE 2  →  Selezione candidati guest prioritari:
           pezzi senza cavità con dimensioni compatibili con le cavità libere.
           Prima GUEST_ONLY, poi DUAL compatibili.

FASE 3  →  Inserimento candidati guest nelle cavità PURE_HOST.
           Collisioni = solo contorno esterno del guest (NO cavità interne).

FASE 4  →  Aggiornamento stato slot: "OCCUPATO" | "LIBERO".

FASE 5  →  DUAL non entrati come guest → foglio (BLF).
           Le loro cavità vengono aperte come slot secondari.
           I DUAL già guest NON aprono cavità (regola cardine).
           Guest residui tentano gli slot secondari.

FASE 6  →  Pezzi residui → BLF sul foglio.
```

---

## Novità v9.0 rispetto a v8.0

### CavityDetectorV2 (v3.0)
- **Rilevamento cavità rettangolari e quadrate**: oltre ai cerchi, il detector
  ora analizza i wire chiusi a 4 edge lineari interni al contorno esterno.
- Ogni cavità ha `cavity_shape`: `circle` | `square` | `rect`.
- `width` e `height` della cavità sempre disponibili.
- Stampa classificazione dettagliata per ogni pezzo.

### CavityNestingEngineV2 (v9.0)
- **Fase 2 (selezione candidati)**: i pezzi vengono pre-filtrati per compatibilità
  geometrica con le cavità libere prima di tentare l'inserimento.
- **Fit in slot rettangolare**: `_fit_in_slot` ora gestisce sia slot circolari
  che rettangolari/quadrati con scansione BLF dedicata.
- **Fase 4 tracking**: `_update_slot_status` aggiorna e stampa lo stato
  occupato/libero di ogni slot dopo l'inserimento.
- **Stampa classificazione ordinata per dimensioni esterne** (BBox decrescente)
  con etichette esplicite "GUEST" (perimetro) / "HOSTING" (cavità interne).

---

## Parametri configurabili

| Parametro        | Default | Descrizione                                    |
|------------------|---------|------------------------------------------------|
| border_margin    | 2.0 mm  | Distanza minima dal bordo foglio               |
| gap_between      | 2.0 mm  | Distanza minima tra pezzi sul foglio           |
| cavity_gap       | = gap   | Distanza minima tra pezzi dentro una cavità    |
| AREA_RATIO_HOST  | 0.35    | Soglia area relativa per PURE_HOST             |
| CAVITY_SIZE_RATIO| 0.25    | Soglia area cavità/pezzo per "cavità grande"   |

---

## Novità v14.3 — GAP-FILL inter-pezzo con sagoma reale

### Problema risolto

Dopo il BLF i pezzi grandi occupano il foglio ma lasciano spazi irregolari tra i
loro contorni REALI (triangoli, zone a L, ecc.). Il collision check a bbox
registrava l'intero rettangolo come occupato, anche se fisicamente c'era materiale
libero in cui potrebbero entrare pezzi più piccoli. Questo causava l'apertura di
fogli aggiuntivi non necessari e un utilizzo del foglio molto basso (es. 22% di Y).

### Soluzione implementata

Tre nuovi metodi in `NestingEngine.py`:

| Metodo | Funzione |
|--------|----------|
| `_build_real_occupancy(sheet, res)` | Costruisce griglia booleana usando `_rasterize_shape()` per ogni pezzo già piazzato. Solo le celle con materiale reale vengono marcate + gap di sicurezza. |
| `_find_fit_in_occupancy(...)` | Scansione BL-first nella griglia libera per trovare il primo posto valido per il candidato. |
| `_update_occupancy(...)` | Aggiorna la griglia dopo il posizionamento, marcando le celle del nuovo pezzo + gap. |
| `_pack_gap_fill(sheets, failed_parts)` | Orchestratore: per ogni foglio, chiama i tre metodi sopra per ri-tentare i pezzi falliti dal BLF. |

### Integrazione nel flusso

`_pack_blf()` ora, dopo il loop principale, raccoglie i pezzi falliti e chiama
`_pack_gap_fill()`. I pezzi recuperati vengono aggiunti ad `all_placed` e conteggiati
nelle statistiche. I pezzi ancora non piazzati dopo il gap-fill aprono un nuovo foglio
normalmente.

### Parametro di risoluzione

Il gap-fill usa la stessa costante `HTT_GRID_MM = 8.0` mm/cella dell'HTT.
Valori più bassi (es. 4.0) danno fit più precisi ma aumentano il tempo di calcolo.
