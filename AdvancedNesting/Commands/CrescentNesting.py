# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""Optional crescent accelerator. Safe no-op when the special analytic path is not needed."""
_CACHE = {}

def clear_cache():
    _CACHE.clear()

def detect_crescent(part):
    """Conservative detector: only reports a crescent when a single face is clearly concave."""
    try:
        shape = part.Shape
        faces = list(getattr(shape, "Faces", []) or [])
        if not faces:
            return {"is_crescent": False}
        face = max(faces, key=lambda f: float(getattr(f, "Area", 0.0)))
        bb = face.BoundBox
        box_area = max(bb.XLength * bb.YLength, 1e-9)
        # A strongly concave planar face has noticeably less area than its bbox.
        ratio = float(face.Area) / box_area
        return {"is_crescent": bool(ratio < 0.72 and len(getattr(face, "Wires", [])) <= 1), "ratio": ratio}
    except Exception:
        return {"is_crescent": False}

def try_crescent_nesting(engine, parts, sheets, col_offset_x=0.0):
    # Deliberately conservative: the generic real-shape BLF/fill engine is safer
    # than guessing a special crescent placement.
    return 0, list(parts), 0.0, 0
