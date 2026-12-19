# PATCH — Pulizia codice morto + indice spaziale davvero incrementale

## Data: 2026-09-12
## File modificati:
- `Core/NestingEngine.py`

---

## Contesto

Prima di questa patch è stata fatta un'analisi completa dello ZIP esistente
rispetto ai requisiti (UI incrementale, popup, performance, nesting) invece
di aggiungere un'ennesima correzione alla cieca. Risultato: la quasi totalità
dei requisiti era già implementata correttamente nelle patch precedenti.
Sono stati trovati solo due scostamenti reali, corretti qui.

---

## FIX 1 — Rimossi 2 metodi `pack_deepnest` duplicati (codice morto)

**Sintomo:** nessuno visibile a runtime — in Python, quando una classe
definisce lo stesso metodo più volte, resta attivo solo l'ultimo; i
precedenti sono semplicemente irraggiungibili.

**Trovato:** `NestingEngine` conteneva **tre** definizioni di
`pack_deepnest` (righe originali 2617, 2830, 3064). Solo l'ultima
(quella con `_deepnest_fill_holes`) veniva davvero eseguita.

**Rischio:** le due versioni morte (172 e 118 righe) restano nel file e
possono trarre in inganno future modifiche — si rischia di editare la
versione sbagliata credendo di cambiare il comportamento reale.

**Fix:** rimosse entrambe le definizioni morte. Mantenuti `_calc_stats`
(che si trovava in mezzo, ed è usato da tutte le versioni) e
`_deepnest_fill_holes` (usato dalla versione attiva). Nessun cambio di
comportamento: il codice eseguito a runtime è identico a prima.

---

## FIX 2 — Indice spaziale in `_find_blf` reso davvero incrementale

**Sintomo:** nessun bug visibile, ma spreco di CPU su nesting con molti
pezzi: l'indice a celle usato per filtrare le collisioni candidate veniva
**ricostruito da zero** (scansione O(k) di tutti i rects già piazzati) ad
**ogni singola chiamata** di `_find_blf` — cioè per ogni pezzo, per ogni
angolo di rotazione provato, per ogni foglio esistente.

**Fix:** l'indice ora vive in `_spatial_cache`, un dizionario creato una
sola volta all'inizio di `_pack_blf()` e mantenuto per l'intera esecuzione.
La funzione `_get_spatial_index(s, rects, g)`:
- alla prima richiesta per un foglio costruisce cella e indice sui rects
  presenti in quel momento;
- alle richieste successive indicizza **solo i rects aggiunti dall'ultima
  chiamata** (append-only durante il loop di piazzamento), con costo O(1)
  ammortizzato per pezzo invece di O(k) per ogni ricerca;
- il "raggio di query" (per la finestra di ricerca conservativa) è tenuto
  come massimo incrementale (`max_half`, `max_gap`) invece di essere
  ricalcolato con un `max()` su tutta la lista ogni volta.

**Correttezza:** i rects di un foglio vengono solo aggiunti (mai rimossi o
riordinati) durante il loop di piazzamento di `_pack_blf`; l'unica fase che
sposta pezzi già piazzati (`_compact_placed_layout`) gira **dopo** l'ultima
chiamata a `_find_blf` di quella stessa esecuzione, quindi non c'è rischio
di indice "stantio" rispetto a pezzi spostati. La cache vive per la durata
di una singola `_pack_blf()` (chiave = `id()` del dizionario-foglio, che
resta lo stesso oggetto per tutta l'esecuzione) e viene ricreata da zero ad
ogni nuova chiamata di `pack_bottom_left()`/`pack_deepnest()` (ogni comando
UI crea un nuovo `NestingEngine`), quindi anche l'inserimento incrementale
("+ AGGIUNGI AL NEST", che crea un engine nuovo ad ogni click) non risente
di alcuna cache tra un click e l'altro — comportamento identico a prima,
solo più veloce entro la singola esecuzione.

---

## Riepilogo

| File | Modifica |
|------|----------|
| `Core/NestingEngine.py` | Rimossi 2 `pack_deepnest` morti (righe originali 2617-2788, 2830-2947) |
| `Core/NestingEngine.py` | `_find_blf`: indice spaziale a celle ora incrementale (`_spatial_cache` + `_get_spatial_index`) invece di ricostruito ad ogni chiamata |

Nessun'altra modifica: il resto della struttura (UI, popup, timer, log,
inserimento incrementale, gate sulla ricerca cavità, COMPACT non aggressivo)
era già conforme ai requisiti e non è stato toccato.
