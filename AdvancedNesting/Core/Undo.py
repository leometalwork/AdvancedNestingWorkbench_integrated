# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""Un'azione dell'utente = una transazione, quindi un solo Annulla."""
import functools
import FreeCAD

_depth = 0


def begin(name):
    """Apre la transazione (le chiamate annidate usano quella esterna)."""
    global _depth
    if _depth == 0:
        doc = FreeCAD.ActiveDocument
        if doc is None:
            return False
        doc.openTransaction(name)
    _depth += 1
    return True


def end(ok=True):
    global _depth
    if _depth == 0:
        return
    _depth -= 1
    if _depth == 0:
        doc = FreeCAD.ActiveDocument
        if doc is not None:
            doc.commitTransaction() if ok else doc.abortTransaction()


def undoable(name):
    def wrap(func):
        @functools.wraps(func)
        def inner(*args, **kwargs):
            opened = begin(name)
            ok = False
            try:
                result = func(*args, **kwargs)
                ok = True
                return result
            finally:
                if opened:
                    end(ok)
        return inner
    return wrap
