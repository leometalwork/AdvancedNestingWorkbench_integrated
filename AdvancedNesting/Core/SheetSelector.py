# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
SheetSelector.py - Scelta del foglio quando un pezzo non entra in quelli aperti.
Logica pura (senza FreeCAD).

Ordine:
  1. fogli scelti a mano nel popup (piano), nell'ordine scelto
  2. il più piccolo sfrido che basta per TUTTO il lavoro restante
  3. lamiera intera: la più piccola che basta per tutto, altrimenti la più grande
  4. nessuna lamiera: lo sfrido più grande che ospita il pezzo
  5. scorte finite: misura di lamiera a catalogo (risulterà "foglio mancante")
  6. misura del foglio iniziale, se il pezzo ci entra
Se nessuna opzione ospita il pezzo ritorna None: niente fogli vuoti.
"""

FATTORE_RIEMPIMENTO = 0.85   # quota di foglio che si assume sfruttabile
from AdvancedNesting.Core.SheetShape import rettangoli_bloccati, area as area_voce

TOL = 1.0
MAX_PEZZI_PROVA = 400        # oltre, si usa la stima per area

# Modalità di scelta del foglio (proprietà SheetChoice del foglio)
AUTO, MANUALE = "auto", "manuale"
MODI = [(AUTO, "Automatica — dal magazzino"),
        (MANUALE, "Manuale — foglio impostato")]


def entra(sizes, w, h, border):
    """True se almeno una rotazione (pw, ph) del pezzo entra nel foglio w x h."""
    return any(pw <= w - 2 * border + 1e-6 and ph <= h - 2 * border + 1e-6
               for pw, ph in sizes)


def basta_per_tutto(remaining, w, h, border, gap, blocked=()):
    """
    True se tutti i pezzi stanno insieme nel foglio w x h: prova di incastro
    degli ingombri rettangolari (MaxRects). È prudente: il nesting reale può
    solo fare di meglio usando fori e cavità.
    """
    items = []
    for sizes in remaining:
        ok = [(pw, ph) for pw, ph in sizes if entra([(pw, ph)], w, h, border)]
        if not ok:
            return False
        items.append(ok)
    if not items or (len(items) == 1 and not blocked):
        return True
    W, H = w - 2 * border + gap, h - 2 * border + gap
    area = lambda o: (o[0][0] + gap) * (o[0][1] + gap)
    total = sum(area(o) for o in items)
    if total > W * H:
        return False
    if len(items) > MAX_PEZZI_PROVA:
        return total <= W * H * FATTORE_RIEMPIMENTO

    free = [(0.0, 0.0, W, H)]
    for bx, by, bw, bh in blocked:
        free = _taglia(free, bx - border, by - border, bw + gap, bh + gap)
    for options in sorted(items, key=area, reverse=True):
        best = None
        for pw, ph in options:
            rw, rh = pw + gap, ph + gap
            for x, y, fw, fh in free:
                if rw <= fw + 1e-6 and rh <= fh + 1e-6:
                    key = (y + rh, x)          # in basso a sinistra, come il motore
                    if best is None or key < best[0]:
                        best = (key, x, y, rw, rh)
        if best is None:
            return False
        free = _taglia(free, *best[1:])
    return True


def _taglia(free, x, y, w, h):
    """Toglie il rettangolo occupato dai rettangoli liberi."""
    out = []
    for fx, fy, fw, fh in free:
        if x >= fx + fw or x + w <= fx or y >= fy + fh or y + h <= fy:
            out.append((fx, fy, fw, fh))
            continue
        if x > fx:
            out.append((fx, fy, x - fx, fh))
        if x + w < fx + fw:
            out.append((x + w, fy, fx + fw - x - w, fh))
        if y > fy:
            out.append((fx, fy, fw, y - fy))
        if y + h < fy + fh:
            out.append((fx, y + h, fw, fy + fh - y - h))
    out = list(set(out))
    return [a for a in out
            if not any(a != b and a[0] >= b[0] and a[1] >= b[1]
                       and a[0] + a[2] <= b[0] + b[2]
                       and a[1] + a[3] <= b[1] + b[3] for b in out)]


def ospita(v, items, border, gap):
    """True se i pezzi stanno nella voce di magazzino, rispettandone la sagoma."""
    w, h = v["larghezza"], v["altezza"]
    blocked = ()
    if v.get("contorno"):
        blocked = rettangoli_bloccati(v["contorno"], v.get("fori"), w, h,
                                      max(0.0, border - gap))
    return basta_per_tutto(items, w, h, border, gap, blocked)


def lavoro_oltre_i_fogli_aperti(remaining, sheets, border, gap):
    """
    Toglie dal lavoro restante i pezzi che troveranno posto nello spazio
    libero dei fogli già aperti. remaining[0] (il pezzo da piazzare) resta.
    """
    free = []
    for s in sheets:
        usable = max(0.0, s["width"] - 2 * border) * max(0.0, s["height"] - 2 * border)
        busy = sum((r[2] + gap) * (r[3] + gap) for r in s.get("rects", []))
        free.append(usable * FATTORE_RIEMPIMENTO - busy)
    rest = [remaining[0]]
    for sizes in remaining[1:]:
        need = min(((pw + gap) * (ph + gap) for pw, ph in sizes), default=0.0)
        for i, s in enumerate(sheets):
            if need <= free[i] and entra(sizes, s["width"], s["height"], border):
                free[i] -= need
                break
        else:
            rest.append(sizes)
    return rest


def compatibile(v, materiale, spessore):
    """Materiale/spessore vuoti sul foglio iniziale = qualsiasi."""
    mat = (materiale or "").strip().lower()
    if mat and str(v.get("materiale", "")).strip().lower() != mat:
        return False
    if spessore and spessore > 0 and abs(float(v.get("spessore", 0)) - spessore) > 0.1:
        return False
    return True


def conta_usati(sheets, stock):
    """Quanti fogli già aperti consumano ciascuna voce di magazzino."""
    used = {}
    for s in sheets:
        sid = s.get("stock_id")
        if not sid:
            for v in stock:
                if (not v.get("contorno") and abs(v["larghezza"] - s["width"]) <= TOL
                        and abs(v["altezza"] - s["height"]) <= TOL
                        and used.get(v["id"], 0) < v["quantita"]):
                    sid = v["id"]
                    break
        if sid:
            used[sid] = used.get(sid, 0) + 1
    return used


def scegli_foglio(remaining, stock, sheets, plan, first_size, border, gap,
                  modo=AUTO):
    """
    remaining : lista (per pezzo) di ingombri possibili [(w,h), ...];
                remaining[0] è il pezzo che deve entrare.
    stock     : voci di magazzino già filtrate per materiale/spessore.
    Ritorna (w, h, voce|None, motivo) oppure None.
    """
    part = remaining[0]
    used = conta_usati(sheets, stock)
    rest = lavoro_oltre_i_fogli_aperti(remaining, sheets, border, gap)

    def fits(v):
        return ospita(v, [part], border, gap)

    def holds_all(v):
        return ospita(v, rest, border, gap)

    area = area_voce

    def out(v, motivo):
        return (float(v["larghezza"]), float(v["altezza"]), v, motivo)

    disponibili = [v for v in stock if v["quantita"] - used.get(v["id"], 0) > 0]
    avail = [v for v in disponibili if fits(v)]
    by_id = {v["id"]: v for v in avail}

    for p in plan:
        v = by_id.get(p.get("id"))
        if v and used.get(v["id"], 0) < int(p.get("quantita", 0)):
            return out(v, "scelto nel piano fogli")

    if avail:
        # pezzi che nessun foglio può ospitare non devono condizionare la scelta
        rest = [rest[0]] + [s for s in rest[1:]
                            if any(ospita(v, [s], border, gap) for v in disponibili)]
        tutti = [v for v in avail if holds_all(v)]
        if tutti:
            return out(min(tutti, key=_ordine), "il più piccolo che contiene il resto")
        return out(min(avail, key=lambda v: (area(v), v["tipo"] != "sfridio")),
                   "il più piccolo che ospita il pezzo")

    # Scorte finite: il nesting va completato lo stesso. Il foglio risulta
    # "non in magazzino" e si decide alla Conferma Taglio se tagliarlo.
    catalog = [v for v in stock if v["tipo"] != "sfridio" and fits(v)]
    if catalog:
        v = max(catalog, key=area)
        return (float(v["larghezza"]), float(v["altezza"]), None,
                "scorte finite: foglio da procurare")
    if entra(part, first_size[0], first_size[1], border):
        return (first_size[0], first_size[1], None, "misura del foglio iniziale")
    return None


def _ordine(v):
    """Prima gli sfridi, poi le lamiere; tra loro il più piccolo."""
    return (v["tipo"] != "sfridio", area_voce(v))


def scegli_primo_foglio(parts, stock, border, gap, modo):
    """
    Foglio 1 in modalità automatica: (w, h, voce, motivo), oppure None se il
    magazzino non ha nulla di adatto (si tiene il foglio impostato).
    """
    if modo == MANUALE:
        return None
    avail = [v for v in stock if v["quantita"] > 0]
    parts = [p for p in parts if any(ospita(v, [p], border, gap) for v in avail)]
    if not parts:
        return None
    parts.sort(key=lambda o: max(w * h for w, h in o), reverse=True)

    def out(v, motivo):
        return (float(v["larghezza"]), float(v["altezza"]), v, motivo)

    for v in sorted(avail, key=_ordine):
        if ospita(v, parts, border, gap):
            return out(v, "il più piccolo che contiene tutto il lavoro")
    v = min((v for v in avail if ospita(v, [parts[0]], border, gap)),
            key=lambda v: (area_voce(v), v["tipo"] != "sfridio"))
    return out(v, "il più piccolo che ospita il pezzo maggiore")


def componi_fogli(part_ids, aree, ingombri, stock, border, nest, riserva=None):
    """
    Riempie un foglio alla volta quando il magazzino ha più misure.
    Si usa il foglio più grande e, per l'ultimo, il più piccolo che contiene
    tutto il resto (prima gli sfridi).

    nest(w, h, ids) -> piazzamenti [{'part_idx', 'angle', 'sheet', 'dx', 'dy'}]
    Ritorna (piazzamenti, [voce di magazzino per foglio]).
    """
    restano, piazzati, fogli, usati = list(part_ids), [], [], {}

    def tutti_dentro(res):
        return all(p['sheet'] == 0 for p in res)

    # fogli da procurare: le lamiere a catalogo, poi il foglio impostato
    catalogo = [v for v in stock if v['tipo'] != 'sfridio' and not v.get('contorno')]
    if riserva:
        catalogo.append({'id': '', 'tipo': 'lamiera', 'quantita': 0,
                         'larghezza': riserva[0], 'altezza': riserva[1]})

    while restano:
        liberi = [v for v in stock if v['quantita'] - usati.get(v['id'], 0) > 0]
        grande = max(restano, key=lambda i: aree[i])

        def ci_sta(v):
            return entra(ingombri[grande], v['larghezza'], v['altezza'], border)

        adatti = ([v for v in liberi if ci_sta(v)]
                  or [v for v in catalogo if ci_sta(v)] or liberi or catalogo)
        if not adatti:
            break
        voce = max(adatti, key=area_voce)
        res = nest(voce['larghezza'], voce['altezza'], restano)

        if tutti_dentro(res):
            serve = sum(aree[i] for i in restano)
            minori = sorted((v for v in liberi if serve <= area_voce(v) < area_voce(voce)
                             or (v['tipo'] == 'sfridio' and v is not voce
                                 and serve <= area_voce(v))), key=_ordine)
            misure = []
            for v in minori:
                misura = (v['larghezza'], v['altezza'])
                if misura in misure:
                    continue
                misure.append(misura)
                prova = nest(misura[0], misura[1], restano)
                if tutti_dentro(prova):
                    voce, res = v, prova
                    break
                if len(misure) == 3:
                    break

        primo = [p for p in res if p['sheet'] == 0]
        if not primo:
            break
        for p in primo:
            piazzati.append(dict(p, sheet=len(fogli)))
            restano.remove(p['part_idx'])
        fogli.append(voce)
        usati[voce['id']] = usati.get(voce['id'], 0) + 1

    piazzati += [{'part_idx': i, 'angle': 0, 'sheet': None, 'dx': 0.0, 'dy': 0.0}
                 for i in restano]
    return piazzati, fogli
