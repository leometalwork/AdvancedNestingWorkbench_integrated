# AdvancedNestingWorkbench — librerie

Target FreeCAD: 1.1.1.44227+647 Snap, Python 3.12.3, x86_64.

## Regola di caricamento

`AdvancedNestingWorkbench/libs` viene inserita all'inizio di `sys.path` prima del caricamento delle dipendenze.
Il Workbench quindi usa le copie locali quando presenti. Solo per una libreria assente/non caricabile viene usato un percorso Python esterno già disponibile.

## Librerie locali incluse

- ezdxf 0.15.1
- pyclipper 1.4.0 (CPython 3.12 x86_64 — compatibile con questo FreeCAD)
- pyparsing 3.1.4

## Librerie non incluse nel pacchetto attuale

- numpy
- shapely
- matplotlib (opzionale; usata solo dalle funzioni di rendering ezdxf)

NumPy e Shapely sono dipendenze effettive del motore di nesting. Se sono già installate nel Python 3.12 di FreeCAD, vengono usate come fallback esterno e il log mostra chiaramente `EXTERNAL`.

## Nota ezdxf

La cartella locale contiene anche estensioni native `ezdxf/acc/*cpython-36m*.so`, che non sono compatibili con Python 3.12. ezdxf 0.15.1 rileva il mancato caricamento dell'estensione e usa automaticamente l'implementazione Python; non devono essere usate come binari CPython 3.6.
