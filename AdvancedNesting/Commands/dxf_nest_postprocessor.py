#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
=============================================================================
DXF Nesting Postprocessor - FreeCAD AdvancedNestingWorkbench Fix
=============================================================================
Risolve il bug di FreeCAD 1.1.0 + AdvancedNestingWorkbench dove le geometrie
esterne dei pezzi (LINE rette) vengono perse nell'esportazione DXF del nest.

Bug: il workbench esporta solo le SPLINE (geometrie interne/curve) ma 
     ignora le LINE che formano il contorno esterno rettilineo dei pezzi.

Fix: converte le SPLINE degeneri a 2 punti (segmenti retti) in LINE standard,
     e converte le SPLINE circolari (tipo NURBS) in entità CIRCLE quando 
     possibile, altrimenti le mantiene come SPLINE.

Uso:
    python3 dxf_nest_postprocessor.py <input_nest.dxf> [output.dxf]

    Se output non specificato, crea input_FIXED.dxf nella stessa cartella.

Compatibilità:
    - FreeCAD 1.1.0 snap su Ubuntu Core 24
    - AdvancedNestingWorkbench (qualsiasi versione)
    - Python 3.12+
    - Nessuna dipendenza esterna richiesta

Autore: generato automaticamente
=============================================================================
"""

import sys
import os
import re
import math
from pathlib import Path


# ---------------------------------------------------------------------------
# Utility: parse DXF come lista di (group_code, value)
# ---------------------------------------------------------------------------

def parse_dxf_pairs(text):
    """Parsa un testo DXF in lista di tuple (code:int, value:str)."""
    lines = text.splitlines()
    pairs = []
    i = 0
    while i < len(lines) - 1:
        code_line = lines[i].strip()
        val_line  = lines[i + 1].strip()
        if code_line.isdigit() or (code_line.lstrip('-').isdigit()):
            pairs.append((int(code_line), val_line))
        i += 2
    return pairs


def pairs_to_text(pairs):
    """Riconverte lista di tuple (code, value) in testo DXF."""
    lines = []
    for code, value in pairs:
        lines.append(f"  {code}")
        lines.append(str(value))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Riconosci se una SPLINE è degenere (segmento retto a 2 punti)
# ---------------------------------------------------------------------------

def is_degenerate_spline(entity_pairs):
    """
    Restituisce True se la SPLINE ha esattamente 2 punti di controllo
    (è di fatto un segmento rettilineo).
    """
    # group 73 = numero di punti di controllo
    for code, val in entity_pairs:
        if code == 73:
            try:
                return int(val) == 2
            except ValueError:
                return False
    return False


def spline_to_line(entity_pairs):
    """
    Converte una SPLINE degenere a 2 punti in una LINE DXF.
    Restituisce lista di coppie (code, value) della LINE.
    """
    layer = "0"
    color = 256
    xs, ys, zs = [], [], []

    for code, val in entity_pairs:
        if code == 8:
            layer = val
        elif code == 62:
            try:
                color = int(val)
            except ValueError:
                pass
        elif code == 10:
            try:
                xs.append(float(val))
            except ValueError:
                pass
        elif code == 20:
            try:
                ys.append(float(val))
            except ValueError:
                pass
        elif code == 30:
            try:
                zs.append(float(val))
            except ValueError:
                pass

    if len(xs) < 2 or len(ys) < 2:
        return None  # non abbastanza dati

    x1, y1 = xs[0], ys[0]
    x2, y2 = xs[-1], ys[-1]
    z1 = zs[0] if zs else 0.0
    z2 = zs[-1] if len(zs) > 1 else 0.0

    line_pairs = [
        (0,   "LINE"),
        (8,   layer),
        (62,  str(color)),
        (100, "AcDbEntity"),
        (100, "AcDbLine"),
        (10,  f"{x1:.9f}"),
        (20,  f"{y1:.9f}"),
        (30,  f"{z1:.9f}"),
        (11,  f"{x2:.9f}"),
        (21,  f"{y2:.9f}"),
        (31,  f"{z2:.9f}"),
    ]
    return line_pairs


# ---------------------------------------------------------------------------
# Riconosci se una SPLINE è un cerchio (NURBS circolare)
# ---------------------------------------------------------------------------

def is_circular_spline(entity_pairs, tolerance=1.0):
    """
    Restituisce (True, cx, cy, r) se la SPLINE approssima un cerchio,
    altrimenti (False, None, None, None).
    
    Stima il centro e il raggio dai punti di controllo.
    """
    xs, ys = [], []
    for code, val in entity_pairs:
        if code == 10:
            try:
                xs.append(float(val))
            except ValueError:
                pass
        elif code == 20:
            try:
                ys.append(float(val))
            except ValueError:
                pass

    if len(xs) < 6:
        return False, None, None, None

    # Stima centro come media dei punti
    cx = sum(xs) / len(xs)
    cy = sum(ys) / len(ys)

    # Calcola distanze dal centro stimato
    dists = [math.sqrt((x - cx) ** 2 + (y - cy) ** 2) for x, y in zip(xs, ys)]
    r_mean = sum(dists) / len(dists)
    r_std  = math.sqrt(sum((d - r_mean) ** 2 for d in dists) / len(dists))

    # Se la deviazione standard è piccola rispetto al raggio, è un cerchio
    if r_mean > 0 and (r_std / r_mean) < 0.05:  # < 5% variazione
        return True, cx, cy, r_mean

    return False, None, None, None


def spline_to_circle(entity_pairs, cx, cy, r):
    """
    Converte una SPLINE circolare in una entità CIRCLE DXF.
    """
    layer = "0"
    color = 256

    for code, val in entity_pairs:
        if code == 8:
            layer = val
        elif code == 62:
            try:
                color = int(val)
            except ValueError:
                pass

    circle_pairs = [
        (0,   "CIRCLE"),
        (8,   layer),
        (62,  str(color)),
        (100, "AcDbEntity"),
        (100, "AcDbCircle"),
        (10,  f"{cx:.9f}"),
        (20,  f"{cy:.9f}"),
        (30,  "0.000000000"),
        (40,  f"{r:.9f}"),
    ]
    return circle_pairs


# ---------------------------------------------------------------------------
# Parser blocchi entità dalla sezione ENTITIES
# ---------------------------------------------------------------------------

def split_into_entities(pairs):
    """
    Divide la lista di coppie DXF in blocchi di entità.
    Ogni blocco inizia con (0, NOME_ENTITA).
    Restituisce lista di liste di coppie.
    """
    blocks = []
    current = []

    for pair in pairs:
        code, val = pair
        if code == 0 and current:
            blocks.append(current)
            current = [pair]
        else:
            current.append(pair)

    if current:
        blocks.append(current)

    return blocks


# ---------------------------------------------------------------------------
# Postprocessor principale
# ---------------------------------------------------------------------------

def postprocess_dxf(input_path, output_path, verbose=True):
    """
    Legge il DXF di nesting, corregge le SPLINE degeneri e circolari,
    e scrive il DXF corretto.
    
    Returns: dict con statistiche della correzione
    """
    log = []

    def info(msg):
        if verbose:
            print(f"  [INFO] {msg}")
        log.append(msg)

    # Leggi file
    with open(input_path, 'r', errors='replace') as f:
        raw_text = f.read()

    info(f"File letto: {input_path} ({len(raw_text)} bytes)")

    # Separa sezioni
    # Teniamo tutto intatto tranne la sezione ENTITIES
    entities_match = re.search(
        r'(ENTITIES\s*\n)(.*?)(\n\s*0\s*\nENDSEC)',
        raw_text, re.DOTALL
    )

    if not entities_match:
        raise ValueError("Sezione ENTITIES non trovata nel file DXF!")

    before_entities = raw_text[:entities_match.start()] + entities_match.group(1)
    entities_raw    = entities_match.group(2)
    after_entities  = entities_match.group(3) + raw_text[entities_match.end():]

    # Parse entità
    entity_pairs = parse_dxf_pairs(entities_raw)
    entity_blocks = split_into_entities(entity_pairs)

    info(f"Entità trovate: {len(entity_blocks)}")

    # Statistiche
    stats = {
        "spline_to_line":   0,
        "spline_to_circle": 0,
        "spline_kept":      0,
        "other_entities":   0,
        "total_in":         0,
        "total_out":        0,
    }

    # Processa ogni entità
    new_entity_blocks = []

    for block in entity_blocks:
        if not block:
            continue

        entity_type = block[0][1] if block[0][0] == 0 else None
        stats["total_in"] += 1

        if entity_type == "SPLINE":
            if is_degenerate_spline(block):
                # SPLINE a 2 punti → LINE
                converted = spline_to_line(block)
                if converted:
                    new_entity_blocks.append(converted)
                    stats["spline_to_line"] += 1
                    info(f"SPLINE degenere → LINE convertita")
                else:
                    new_entity_blocks.append(block)
                    stats["spline_kept"] += 1
                    info(f"SPLINE degenere: dati insufficienti, mantenuta")
            else:
                is_circle, cx, cy, r = is_circular_spline(block)
                if is_circle:
                    converted = spline_to_circle(block, cx, cy, r)
                    new_entity_blocks.append(converted)
                    stats["spline_to_circle"] += 1
                    info(f"SPLINE circolare → CIRCLE (cx={cx:.1f}, cy={cy:.1f}, r={r:.1f})")
                else:
                    new_entity_blocks.append(block)
                    stats["spline_kept"] += 1
        else:
            new_entity_blocks.append(block)
            stats["other_entities"] += 1

    stats["total_out"] = len(new_entity_blocks)

    # Ricostruisci sezione ENTITIES
    new_entity_lines = []
    for block in new_entity_blocks:
        for code, val in block:
            new_entity_lines.append(f"  {code}")
            new_entity_lines.append(str(val))

    new_entities_text = "\n".join(new_entity_lines)

    # Ricomponi il DXF completo
    output_text = before_entities + new_entities_text + after_entities

    # Scrivi output
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(output_text)

    info(f"File scritto: {output_path} ({len(output_text)} bytes)")

    return stats, log


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    print("=" * 60)
    print("  DXF Nesting Postprocessor")
    print("  FreeCAD AdvancedNestingWorkbench Bug Fix")
    print("=" * 60)

    # Argomenti
    if len(sys.argv) < 2:
        print("\nUso: python3 dxf_nest_postprocessor.py <input.dxf> [output.dxf]")
        print("\nEsempio:")
        print("  python3 dxf_nest_postprocessor.py nesting_Foglio_01.dxf")
        print("  python3 dxf_nest_postprocessor.py nesting_Foglio_01.dxf output_fixed.dxf")
        sys.exit(1)

    input_path = Path(sys.argv[1])

    if not input_path.exists():
        print(f"\nERRORE: File non trovato: {input_path}")
        sys.exit(1)

    if len(sys.argv) >= 3:
        output_path = Path(sys.argv[2])
    else:
        output_path = input_path.parent / (input_path.stem + "_FIXED" + input_path.suffix)

    print(f"\nInput:  {input_path}")
    print(f"Output: {output_path}")
    print("\nElaborazione...")

    try:
        stats, log = postprocess_dxf(str(input_path), str(output_path), verbose=True)
    except Exception as e:
        print(f"\nERRORE durante l'elaborazione: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

    print("\n" + "=" * 60)
    print("  RIEPILOGO CORREZIONI")
    print("=" * 60)
    print(f"  Entità in ingresso:         {stats['total_in']}")
    print(f"  SPLINE → LINE (rette):      {stats['spline_to_line']}")
    print(f"  SPLINE → CIRCLE (cerchi):   {stats['spline_to_circle']}")
    print(f"  SPLINE mantenute (curve):   {stats['spline_kept']}")
    print(f"  Altre entità (invariate):   {stats['other_entities']}")
    print(f"  Entità in uscita:           {stats['total_out']}")
    print("=" * 60)

    total_fixed = stats['spline_to_line'] + stats['spline_to_circle']
    if total_fixed > 0:
        print(f"\n✓ Corrette {total_fixed} entità.")
        print(f"✓ File salvato: {output_path}")
    else:
        print("\n⚠ Nessuna correzione necessaria (o nessuna entità riconoscibile).")
        print(f"  File comunque salvato: {output_path}")

    print()


if __name__ == "__main__":
    main()
