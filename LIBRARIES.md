# AdvancedNestingWorkbench — librerie / libraries

Target FreeCAD: 1.1.x, Python 3.12, tested on Snap (x86_64).

## Come vengono fornite le dipendenze / How dependencies are provided

Il workbench **non include librerie di terze parti**, **non esegue pip** all'avvio e **non
modifica `sys.path`**. Le dipendenze sono dichiarate in `package.xml` (`<depend type="python">`):
le installa l'Addon Manager di FreeCAD (solo pacchetti della sua allow-list) oppure l'utente a mano
(vedi `README.md`). Il workbench usa quello che trova nell'ambiente Python di FreeCAD.

The workbench ships **no third-party library**, never runs pip at startup and never touches
`sys.path`. Dependencies are declared in `package.xml`; the Addon Manager installs them, or the
user installs them manually (see `README.md`).

| Pacchetto | Uso | Se manca |
|---|---|---|
| ezdxf | import/export DXF diretto, chiusura contorni | si usano importDXF di FreeCAD e il writer OCC |
| numpy | rasterizzazione e controlli di griglia vettorizzati | nesting piu' lento (cicli Python) |
| shapely | geometria dei contorni reali | alcune funzioni ripiegano sui bounding box |
| pyclipper (opzionale) | NFP del metodo DeepNest | il metodo DeepNest ripiega su Bottom-Left Fill |

Al caricamento il workbench scrive nella Report view le versioni trovate e cosa manca.
