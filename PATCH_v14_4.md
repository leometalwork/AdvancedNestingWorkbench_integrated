# PATCH v14.4 — Fix Quarto di Cerchio e Forme ad Arco

## Data: 2026-04-25
## File modificati:
- `Core/NestingEngine.py`
- `Commands/DXFAnalyzer.py`

---

## Problemi risolti

### BUG 1 — La seconda copia di un quarto di cerchio non viene piazzata
**Sintomo:** con forme a quarto di cerchio (ARC 90°) o analoghe, la prima
copia viene nestata correttamente ma la seconda non trova spazio anche se
visivamente c'è abbondante spazio libero nel foglio.

**Causa:** `_collides()` usa solo bbox rettangolare. Un quarto di cerchio
ruotato a 45° ha una bbox quasi quadrata (es. 1909×1909 mm) che ingloba
il 75% del foglio, ma la sagoma reale occupa solo ~1/4 di quella area.
Il motore vedeva una "collisione" falsa e scartava la seconda copia.

**Fix (3 livelli):**
1. `_get_circumscribed_radius`: soglia abbassata da 1.15 → 1.05 — ora
   riconosce i quarti di cerchio come forme concave e attiva la collision
   detection circolare (molto più precisa della bbox rettangolare).
2. `DXFAnalyzer.analyze()`: soglia fill_ratio alzata da 0.55 → 0.75 — ora
   suggerisce angoli 45°/135° anche per quarti di cerchio (fill ~78%),
   scrivendoli in `SuggestedAngles` sulla parte.
3. `_get_circumscribed_radius`: usa `discretize()` per calcolare `half_diag`
   precisa degli archi (coerente con le altre patch).

---

### BUG 2 — BBox errata per archi parziali dopo rotazione
**Sintomo:** la bbox dichiarata del pezzo ruotato non corrisponde alla sagoma
reale → il nesting posiziona i pezzi troppo vicini (sovrapposizione) o
troppo distanti (spazio sprecato).

**Causa:** `edge.BoundBox` in OCC considera solo i vertici agli estremi
dell'arco, ignorando i punti massimi/minimi intermedi. Per un arco che
"sbuca" oltre la chord line, la bbox risultante è sbagliata.

**Fix:** `_outer_contour_bbox()` e `_outer_contour_center_abs()` ora usano
`edge.discretize(N)` per campionare punti lungo l'arco e calcolare il range
reale (XMin, XMax, YMin, YMax) con i valori effettivi della curva.

---

### BUG 3 — Sagoma tracciata fuori posizione nel DXF esportato
**Sintomo:** nel DXF il pezzo appare spostato rispetto alla sua posizione
attesa, con il "punto di riferimento" sbagliato.

**Causa:** offset DXF residuo nelle coordinate OCC locali della shape — archi
con centri non nell'origine hanno piccoli scostamenti (0.1-0.5 mm) che
si accumulano in `_place_part`. La soglia di correzione 0.5 mm era troppo
alta per catturarli.

**Fix:** `_place_part()` abbassa la soglia di correzione post-placement da
0.5 mm → 0.1 mm, catturando gli scostamenti residui degli archi parziali.

---

### BUG 4 — _find_blf cercava il minimo globale invece del primo punto libero
**Sintomo:** performance degradata e posizionamento subottimale con molti
pezzi; forme concave a volte non trovavano spazio anche se disponibile.

**Causa:** `_find_blf` iterava TUTTO il foglio per trovare il "best" globale
(y minima poi x minima), anche dopo aver trovato un punto libero. Questo è
semanticamente identico a BL-first MA molto più lento (O(N²)), e in presenza
di `incoming_r` (collision circolare) poteva saltare posizioni valide.

**Fix:** `_find_blf` ora restituisce immediatamente il **primo** punto libero
trovato in ordine Y-crescente poi X-crescente. In BLF questo è per definizione
la posizione bottom-left ottimale.

---

## Riepilogo modifiche per file

### `Core/NestingEngine.py`
| Metodo | Modifica |
|--------|----------|
| `__init__` | Versione aggiornata a v14.4 nel messaggio di log |
| `_outer_contour_bbox()` | FIX: usa `discretize()` per archi parziali |
| `_outer_contour_center_abs()` | FIX: usa `discretize()` per centro reale archi |
| `_place_part()` | FIX: soglia correzione 0.5→0.1 mm |
| `_get_circumscribed_radius()` | FIX: soglia 1.15→1.05, usa `discretize()` per half_diag |
| `_find_blf()` (inner) | FIX: BL-first vero — return al primo punto libero |

### `Commands/DXFAnalyzer.py`
| Metodo | Modifica |
|--------|----------|
| `analyze()` | FIX: soglia fill_ratio 0.55→0.75 per SuggestedAngles |
