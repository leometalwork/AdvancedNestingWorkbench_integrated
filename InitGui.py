# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
import FreeCAD
import FreeCADGui as Gui
import os
import sys
import importlib
import locator
_wb_dir = os.path.dirname(locator.__file__)

# ── FIX "name '_wb_dir' is not defined" ──────────────────────────────────────
# FreeCAD esegue InitGui.py con exec() usando dizionari globals/locals
# SEPARATI: le variabili definite a livello di modulo finiscono nei "locals" e
# NON sono visibili da funzioni, metodi e corpo delle classi (che cercano nei
# "globals"). Qui tutto cio' che serve fuori dal livello di modulo viene
# pubblicato esplicitamente nei veri globals con _anw_publish().
def _anw_publish(**kw):
    globals().update(kw)

_anw_publish(FreeCAD=FreeCAD, Gui=Gui, os=os, sys=sys, importlib=importlib)


def _anw_find_wb_dir():
    """Cartella del workbench: indipendente da variabili di modulo."""
    import os
    import FreeCAD
    name = "AdvancedNestingWorkbench"
    cands = []
    try:
        cands.append(os.path.dirname(os.path.abspath(__file__)))
    except NameError:
        pass
    cands.append(os.path.join(FreeCAD.getUserAppDataDir(), "Mod", name))
    cands.append(os.path.join(FreeCAD.getResourceDir(), "Mod", name))
    for c in cands:
        if os.path.isfile(os.path.join(c, "InitGui.py")):
            return c
    for c in cands:
        if os.path.isdir(c):
            return c
    return cands[-1]


_anw_publish(_anw_find_wb_dir=_anw_find_wb_dir)

# ── Invalida cache moduli ANW ad ogni avvio ──────────────────────────────────
# Garantisce che FreeCAD rilegga i .py aggiornati invece dei .pyc obsoleti.
import sys as _sys
_anw_prefixes = ('Core.', 'Commands.', 'UI.', 'Core/', 'Commands/', 'UI/')
_anw_to_remove = [_k for _k in list(_sys.modules.keys())
                  if any(_k.startswith(_p) for _p in _anw_prefixes)
                  or _k in ('Core', 'Commands', 'UI')]
for _k in _anw_to_remove:
    _sys.modules.pop(_k, None)
del _anw_prefixes, _anw_to_remove


# ── Librerie locali del Workbench: priorità assoluta ─────────────────────────
# FreeCAD 1.1.1 Snap usa Python 3.12.3. Il Workbench deve cercare prima
# in AdvancedNestingWorkbench/libs, poi eventualmente nel Python esterno.
_wb_name = "AdvancedNestingWorkbench"
_wb_dir = _anw_find_wb_dir()
_local_libs = os.path.join(_wb_dir, "libs")
_anw_publish(_wb_name=_wb_name, _wb_dir=_wb_dir, _local_libs=_local_libs)
if os.path.isdir(_local_libs) and _local_libs not in sys.path:
    sys.path.insert(0, _local_libs)
    importlib.invalidate_caches()
    FreeCAD.Console.PrintMessage(f"[AdvancedNesting][LIBS] locale: {_local_libs}\n")

# ── Verifica e installa ezdxf se mancante ─────────────────────────────────────
def _ensure_ezdxf():
    import os, sys
    try:
        import ezdxf
        return True
    except ImportError:
        pass

    _wb_name_inner = "AdvancedNestingWorkbench"
    _wb_dir_inner = os.path.join(FreeCAD.getUserAppDataDir(), "Mod", _wb_name_inner)
    if not os.path.isdir(_wb_dir_inner):
        _wb_dir_inner = os.path.join(FreeCAD.getResourceDir(), "Mod", _wb_name_inner)
    _libs_dir = os.path.join(_wb_dir_inner, "libs")
    os.makedirs(_libs_dir, exist_ok=True)
    if _libs_dir not in sys.path:
        sys.path.insert(0, _libs_dir)

    try:
        import ezdxf
        return True
    except ImportError:
        pass

    FreeCAD.Console.PrintMessage("[AdvancedNesting] Installazione ezdxf in corso...\n")

    def _try_pip_module():
        try:
            import pip._internal.cli.main as _pip_main
            _pip_main.main(["install", "ezdxf", "--target", _libs_dir, "--quiet", "--no-warn-script-location"])
            import ezdxf
            return True
        except Exception:
            return False

    if _try_pip_module(): return True

    def _try_pip_subprocess():
        import subprocess
        candidates = [
            [sys.executable, "-c", f"import pip._internal.cli.main as m; m.main(['install','ezdxf','--target','{_libs_dir}','--quiet','--no-warn-script-location'])"],
            ["pip3", "install", "ezdxf", "--target", _libs_dir, "--quiet", "--no-warn-script-location"],
            ["pip",  "install", "ezdxf", "--target", _libs_dir, "--quiet", "--no-warn-script-location"],
        ]
        for cmd in candidates:
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
                if r.returncode == 0:
                    import ezdxf
                    return True
            except Exception:
                continue
        return False

    if _try_pip_subprocess(): return True
    return False

_ezdxf_ok = _ensure_ezdxf()

# ── Shapely: aggiunge automaticamente il path utente Python 3.x ──────────────
# FreeCAD Snap usa Python 3.12 ma non vede ~/.local/lib/python3.x/site-packages.
# Questo blocco aggiunge i path piu' comuni in modo silenzioso.
def _ensure_shapely():
    try:
        import shapely
        return True
    except ImportError:
        pass

    import os, sys, importlib

    home = os.path.expanduser("~")
    candidates = []
    for v in ["3.12", "3.11", "3.10", "3.9", "3.13"]:
        candidates += [
            os.path.join(home, ".local", "lib", f"python{v}", "site-packages"),
            f"/usr/lib/python{v}/dist-packages",
            f"/usr/local/lib/python{v}/dist-packages",
        ]

    for p in candidates:
        if os.path.isdir(os.path.join(p, "shapely")):
            if p not in sys.path:
                sys.path.insert(0, p)
            importlib.invalidate_caches()
            try:
                import shapely
                FreeCAD.Console.PrintMessage(
                    f"[AdvancedNesting] shapely {shapely.__version__} trovata in {p}\n"
                )
                return True
            except ImportError:
                continue

    FreeCAD.Console.PrintWarning(
        "[AdvancedNesting] shapely non trovata.\n"
        "  Installa dal terminale: pip3 install shapely --user\n"
        "  Il nesting funziona comunque (bbox fallback attivo).\n"
    )
    return False

_shapely_ok = _ensure_shapely()

# ── pyclipper: richiesto dal motore DeepNest (NFP via somma di Minkowski) ────
def _ensure_pyclipper():
    try:
        import pyclipper
        return True
    except ImportError:
        pass

    # ── Tentativo 1: cerca pyclipper già installato nel Python di sistema ────
    # Stesso meccanismo di _ensure_shapely(): utile quando FreeCAD è uno
    # snap/AppImage il cui Python embedded non ha pip, ma l'utente può
    # comunque installare il pacchetto con il Python di sistema.
    import importlib
    home = os.path.expanduser("~")
    _path_candidates = []
    for v in ["3.12", "3.11", "3.10", "3.9", "3.13"]:
        _path_candidates += [
            os.path.join(home, ".local", "lib", f"python{v}", "site-packages"),
            f"/usr/lib/python{v}/dist-packages",
            f"/usr/local/lib/python{v}/dist-packages",
        ]
    def _has_pyclipper(p):
        if not os.path.isdir(p):
            return False
        if os.path.isdir(os.path.join(p, "pyclipper")):
            return True
        try:
            return any(fn.startswith("pyclipper") for fn in os.listdir(p))
        except OSError:
            return False

    for p in _path_candidates:
        if _has_pyclipper(p):
            if p not in sys.path:
                sys.path.insert(0, p)
            importlib.invalidate_caches()
            try:
                import pyclipper
                FreeCAD.Console.PrintMessage(
                    f"[AdvancedNesting] pyclipper trovata in {p}\n"
                )
                return True
            except ImportError:
                continue

    _wb_name_inner = "AdvancedNestingWorkbench"
    _wb_dir_inner = os.path.join(FreeCAD.getUserAppDataDir(), "Mod", _wb_name_inner)
    if not os.path.isdir(_wb_dir_inner):
        _wb_dir_inner = os.path.join(FreeCAD.getResourceDir(), "Mod", _wb_name_inner)
    _libs_dir = os.path.join(_wb_dir_inner, "libs")
    os.makedirs(_libs_dir, exist_ok=True)
    if _libs_dir not in sys.path:
        sys.path.insert(0, _libs_dir)

    try:
        import pyclipper
        return True
    except ImportError:
        pass

    FreeCAD.Console.PrintMessage("[AdvancedNesting] Installazione pyclipper in corso...\n")

    _last_errors = []

    def _try_pip_module():
        """Tentativo in-process (senza aprire un sottoprocesso).
        La console di FreeCAD spesso non espone un vero stdout/stderr con
        .isatty(): alcuni moduli interni di pip lo chiamano e vanno in
        AttributeError. Si aggira avvolgendo temporaneamente stdout/stderr
        con un wrapper che risponde isatty()=False, poi si ripristina.
        """
        import io as _io

        class _TTYSafe:
            def __init__(self, orig):
                self._orig = orig

            def __getattr__(self, name):
                return getattr(self._orig, name)

            def isatty(self):
                return False

        orig_out, orig_err = sys.stdout, sys.stderr
        try:
            if not hasattr(sys.stdout, 'isatty'):
                sys.stdout = _TTYSafe(sys.stdout)
            if not hasattr(sys.stderr, 'isatty'):
                sys.stderr = _TTYSafe(sys.stderr)
            import pip._internal.cli.main as _pip_main
            rc = _pip_main.main(["install", "pyclipper", "--target", _libs_dir,
                                  "--no-user", "--quiet", "--no-warn-script-location"])
            if rc != 0:
                _last_errors.append(f"pip._internal (in-process): return code {rc}")
                return False
            import importlib
            importlib.invalidate_caches()
            import pyclipper
            return True
        except Exception as e:
            _last_errors.append(f"pip._internal (in-process): {e}")
            return False
        finally:
            sys.stdout, sys.stderr = orig_out, orig_err

    if _try_pip_module():
        return True

    def _try_pip_subprocess():
        import subprocess
        # --no-user: sul sistema dell'utente pip ha --user attivo di default
        # (impostazione "externally managed" di Debian/Ubuntu), che va in
        # conflitto con --target se non lo si disattiva esplicitamente.
        # --break-system-packages: necessario sulle stesse distro per
        # accettare comunque l'installazione.
        base_args = ["install", "pyclipper", "--target", _libs_dir, "--no-user",
                     "--quiet", "--no-warn-script-location"]
        env = dict(os.environ)
        env.pop("PIP_USER", None)
        env["PIP_USER"] = "0"
        candidates = [
            ["pip3"] + base_args + ["--break-system-packages"],
            ["pip3"] + base_args,
            ["pip"] + base_args + ["--break-system-packages"],
            ["pip"] + base_args,
        ]
        for cmd in candidates:
            try:
                r = subprocess.run(cmd, capture_output=True, text=True,
                                    timeout=180, env=env)
                if r.returncode == 0:
                    import importlib
                    importlib.invalidate_caches()
                    import pyclipper
                    return True
                else:
                    tail = (r.stderr or r.stdout or "").strip().splitlines()
                    _last_errors.append(
                        f"{' '.join(cmd[:2])}...: rc={r.returncode} — "
                        f"{tail[-1] if tail else '(nessun output)'}"
                    )
            except FileNotFoundError:
                continue
            except Exception as e:
                _last_errors.append(f"{' '.join(cmd[:2])}...: {e}")
        return False

    if _try_pip_subprocess():
        return True

    FreeCAD.Console.PrintWarning(
        "[AdvancedNesting] pyclipper non trovata — installazione automatica fallita.\n"
        "  Se il problema persiste, prova manualmente da un terminale normale:\n"
        f"    pip3 install pyclipper --target \"{_libs_dir}\" --no-user --break-system-packages\n"
        "  poi riavvia FreeCAD.\n"
        "  Senza pyclipper il nesting DeepNest ripiega automaticamente su Bottom-Left Fill.\n"
    )
    if _last_errors:
        FreeCAD.Console.PrintWarning(
            "  [AdvancedNesting] Dettaglio tentativi falliti:\n" +
            "".join(f"    - {e}\n" for e in _last_errors)
        )
    return False

_pyclipper_ok = _ensure_pyclipper()


# ── numpy: usato per vettorizzare ray-casting e controlli griglia (10-50x) ───
# Import protetto da try/except in Core/NestingEngine.py: se manca, il codice
# ripiega automaticamente su cicli Python puri (più lento ma funzionante).
def _ensure_numpy():
    try:
        import numpy
        return True
    except ImportError:
        pass

    import importlib
    home = os.path.expanduser("~")
    _path_candidates = []
    for v in ["3.12", "3.11", "3.10", "3.9", "3.13"]:
        _path_candidates += [
            os.path.join(home, ".local", "lib", f"python{v}", "site-packages"),
            f"/usr/lib/python{v}/dist-packages",
            f"/usr/local/lib/python{v}/dist-packages",
        ]

    def _has_numpy(p):
        if not os.path.isdir(p):
            return False
        if os.path.isdir(os.path.join(p, "numpy")):
            return True
        try:
            return any(fn.startswith("numpy") for fn in os.listdir(p))
        except OSError:
            return False

    for p in _path_candidates:
        if _has_numpy(p):
            if p not in sys.path:
                sys.path.insert(0, p)
            importlib.invalidate_caches()
            try:
                import numpy
                FreeCAD.Console.PrintMessage(
                    f"[AdvancedNesting] numpy {numpy.__version__} trovata in {p}\n"
                )
                return True
            except ImportError:
                continue

    _wb_name_inner = "AdvancedNestingWorkbench"
    _wb_dir_inner = os.path.join(FreeCAD.getUserAppDataDir(), "Mod", _wb_name_inner)
    if not os.path.isdir(_wb_dir_inner):
        _wb_dir_inner = os.path.join(FreeCAD.getResourceDir(), "Mod", _wb_name_inner)
    _libs_dir = os.path.join(_wb_dir_inner, "libs")
    os.makedirs(_libs_dir, exist_ok=True)
    if _libs_dir not in sys.path:
        sys.path.insert(0, _libs_dir)

    try:
        import numpy
        return True
    except ImportError:
        pass

    FreeCAD.Console.PrintMessage("[AdvancedNesting] Installazione numpy in corso...\n")

    _last_errors = []

    def _try_pip_module():
        import io as _io

        class _TTYSafe:
            def __init__(self, orig):
                self._orig = orig

            def __getattr__(self, name):
                return getattr(self._orig, name)

            def isatty(self):
                return False

        orig_out, orig_err = sys.stdout, sys.stderr
        try:
            if not hasattr(sys.stdout, 'isatty'):
                sys.stdout = _TTYSafe(sys.stdout)
            if not hasattr(sys.stderr, 'isatty'):
                sys.stderr = _TTYSafe(sys.stderr)
            import pip._internal.cli.main as _pip_main
            rc = _pip_main.main(["install", "numpy", "--target", _libs_dir,
                                  "--no-user", "--quiet", "--no-warn-script-location"])
            if rc != 0:
                _last_errors.append(f"pip._internal (in-process): return code {rc}")
                return False
            import importlib
            importlib.invalidate_caches()
            import numpy
            return True
        except Exception as e:
            _last_errors.append(f"pip._internal (in-process): {e}")
            return False
        finally:
            sys.stdout, sys.stderr = orig_out, orig_err

    if _try_pip_module():
        return True

    def _try_pip_subprocess():
        import subprocess
        base_args = ["install", "numpy", "--target", _libs_dir, "--no-user",
                     "--quiet", "--no-warn-script-location"]
        env = dict(os.environ)
        env.pop("PIP_USER", None)
        env["PIP_USER"] = "0"
        candidates = [
            ["pip3"] + base_args + ["--break-system-packages"],
            ["pip3"] + base_args,
            ["pip"] + base_args + ["--break-system-packages"],
            ["pip"] + base_args,
        ]
        for cmd in candidates:
            try:
                r = subprocess.run(cmd, capture_output=True, text=True,
                                    timeout=180, env=env)
                if r.returncode == 0:
                    import importlib
                    importlib.invalidate_caches()
                    import numpy
                    return True
                else:
                    tail = (r.stderr or r.stdout or "").strip().splitlines()
                    _last_errors.append(
                        f"{' '.join(cmd[:2])}...: rc={r.returncode} — "
                        f"{tail[-1] if tail else '(nessun output)'}"
                    )
            except FileNotFoundError:
                continue
            except Exception as e:
                _last_errors.append(f"{' '.join(cmd[:2])}...: {e}")
        return False

    if _try_pip_subprocess():
        return True

    FreeCAD.Console.PrintWarning(
        "[AdvancedNesting] numpy non trovata — installazione automatica fallita.\n"
        "  Se il problema persiste, prova manualmente da un terminale normale:\n"
        f"    pip3 install numpy --target \"{_libs_dir}\" --no-user --break-system-packages\n"
        "  poi riavvia FreeCAD.\n"
        "  Senza numpy il nesting funziona comunque, ma il ray-casting e i controlli\n"
        "  griglia usano cicli Python puri invece della versione vettorizzata (più lenti).\n"
    )
    if _last_errors:
        FreeCAD.Console.PrintWarning(
            "  [AdvancedNesting] Dettaglio tentativi falliti:\n" +
            "".join(f"    - {e}\n" for e in _last_errors)
        )
    return False

_numpy_ok = _ensure_numpy()


# ── Diagnostica librerie effettivamente caricate ─────────────────────────────
def _report_local_libs():
    try:
        import importlib.util

        # Ricalcola il path locale qui invece di affidarsi alla variabile
        # globale _local_libs: su alcuni reload del workbench quella variabile
        # può non essere ancora visibile in questo scope, causando un
        # NameError identico per tutte le librerie (bug osservato nei log).
        _wb_name_diag = "AdvancedNestingWorkbench"
        _wb_dir_diag = os.path.join(FreeCAD.getUserAppDataDir(), "Mod", _wb_name_diag)
        if not os.path.isdir(_wb_dir_diag):
            _wb_dir_diag = os.path.join(FreeCAD.getResourceDir(), "Mod", _wb_name_diag)
        _local_libs_diag = os.path.join(_wb_dir_diag, "libs")

        FreeCAD.Console.PrintMessage("[AdvancedNesting][LIBS] Python " + sys.version.split()[0] + "\n")
        for _name in ("ezdxf", "pyclipper", "pyparsing", "numpy", "shapely"):
            try:
                _mod = importlib.import_module(_name)
                _origin = getattr(_mod, "__file__", "?")
                _ver = getattr(_mod, "__version__", "?")
                try:
                    _where = "LOCAL" if os.path.abspath(_origin).startswith(os.path.abspath(_local_libs_diag) + os.sep) else "EXTERNAL"
                except Exception:
                    _where = "?"
                FreeCAD.Console.PrintMessage(
                    f"[AdvancedNesting][LIBS] {_name} {_ver} -> {_where}: {_origin}\n"
                )
            except Exception as _e:
                FreeCAD.Console.PrintWarning(
                    f"[AdvancedNesting][LIBS] {_name}: NON DISPONIBILE ({_e})\n"
                )
    except Exception as _e:
        FreeCAD.Console.PrintWarning(f"[AdvancedNesting][LIBS] diagnostica fallita: {_e}\n")

_report_local_libs()

# ── Trova la cartella del workbench ──────────────────────────────────────────
_wb_name = "AdvancedNestingWorkbench"
_wb_dir = _anw_find_wb_dir()

if os.path.isdir(_wb_dir) and _wb_dir not in sys.path:
    sys.path.insert(0, _wb_dir)

# ── Logo del workbench (SVG in resources/) ───────────────────────────────────
_anw_icon = os.path.join(_wb_dir, "resources", "AdvancedNesting.svg")
if not os.path.isfile(_anw_icon):
    _anw_icon = ""
_anw_publish(_wb_name=_wb_name, _wb_dir=_wb_dir, _anw_icon=_anw_icon)

class AdvancedNestingWorkbench(Gui.Workbench):
    """Workbench Nesting Professionale v3.0 - UI Redesign"""

    MenuText = "Advanced Nesting"
    ToolTip  = "Nesting automatico 2D professionale"
    Icon     = _anw_icon

    def Initialize(self):
        # Carica moduli
        try:
            import Commands.SheetCommands as _sc
            import Commands.PartCommands as _pc
            import Commands.NestingCommands as _nc
            import Commands.ExportCommands as _ec
            import UI.Panels as _panels
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"Errore caricamento moduli: {e}\n")

        # ── Toolbar Riorganizzata ──────────────────────────────────
        self.appendToolbar("Nesting - Setup",
                           ["Nesting_ShowPanel", "Sheet_Create", "Sheet_GridConfig", "Part_ImportDXF"])
        
        self.appendToolbar("Nesting - Gestione",
                           ["Part_Add", "Part_Delete", "Nesting_Clear"])

        self.appendToolbar("Nesting - Algoritmi",
                           ["Nesting_Auto", "Nesting_Statistics"])
        
        self.appendToolbar("Nesting - Esporta",
                           ["Export_DXF", "Export_SVG", "Export_Report"])

        # ── Menu Riorganizzato ───────────────────────────────────
        self.appendMenu("Nesting", [
            "Nesting_ShowPanel",
            "Separator",
            "Sheet_Create",
            "Sheet_GridConfig",
            "Separator",
            "Part_ImportDXF",
            "Part_Add",
            "Part_Delete",
            "Separator",
            "Nesting_Clear",
            "Separator",
            "Nesting_Auto",
            "Nesting_Statistics",
            "Separator",
            "Export_DXF",
            "Export_SVG",
            "Export_Report",
        ])

        FreeCAD.Console.PrintMessage("Advanced Nesting Workbench v3.0 caricato\n")

    def Activated(self):
        try:
            from UI.Panels import NestingDock
            NestingDock.show()
        except Exception:
            pass

    def GetClassName(self):
        return "Gui::PythonWorkbench"

Gui.addWorkbench(AdvancedNestingWorkbench())
