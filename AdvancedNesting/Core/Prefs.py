# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
Prefs.py - Persistenza impostazioni e ultime cartelle usate.
Salva in FreeCAD:  User parameter:BaseApp/Preferences/Mod/AdvancedNesting
"""
import os
import json
import FreeCAD

PREF = "User parameter:BaseApp/Preferences/Mod/AdvancedNesting"


def _p():
    return FreeCAD.ParamGet(PREF)


# ── Ultime cartelle ─────────────────────────────────────────────
def get_last_dir(key, fallback=None):
    """Ultima cartella usata per `key` (es. 'ExportDir', 'ImportDir').
    Se non esiste piu' torna `fallback` (o la home)."""
    home = fallback or os.path.expanduser("~")
    try:
        d = _p().GetString("LastDir_" + key, "")
        if d and os.path.isdir(d):
            return d
    except Exception:
        pass
    return home


def set_last_dir(key, path):
    """Memorizza la cartella (se `path` e' un file usa la sua cartella)."""
    try:
        if not path:
            return
        d = path if os.path.isdir(path) else os.path.dirname(path)
        if d and os.path.isdir(d):
            _p().SetString("LastDir_" + key, d)
            FreeCAD.saveParameter()     # su disco subito, non solo alla chiusura
    except Exception:
        pass


# ── Impostazioni pannello ───────────────────────────────────────
def load_panel_settings():
    try:
        raw = _p().GetString("PanelSettings", "")
        return json.loads(raw) if raw else None
    except Exception:
        return None


def save_panel_settings(d):
    try:
        _p().SetString("PanelSettings", json.dumps(d))
    except Exception:
        pass
