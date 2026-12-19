# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
install_shapely.py
==================
Installa shapely nell'ambiente Python di FreeCAD.
Esegui dalla Console Python di FreeCAD:

  exec(open('/path/to/workbench_v13/install_shapely.py').read())

Oppure dal menu Macro -> Esegui Macro.
"""

import sys
import os

def install_shapely():
    print("=" * 50)
    print("Installazione shapely per Advanced Nesting")
    print("=" * 50)

    # Controlla se è già installata
    try:
        import shapely
        print(f"✅ shapely già installata: {shapely.__version__}")
        return True
    except ImportError:
        print("shapely non trovata — avvio installazione...")

    exe = sys.executable
    print(f"Python: {exe}")

    # Metodo 1: pip._internal (funziona in FreeCAD embedded Python)
    try:
        from pip._internal.cli.main import main as pip_main
        print("Uso pip._internal...")
        ret = pip_main(['install', 'shapely', '--break-system-packages', '-q'])
        if ret == 0:
            import shapely
            print(f"✅ shapely installata: {shapely.__version__}")
            return True
    except Exception as e:
        print(f"  pip._internal fallito: {e}")

    # Metodo 2: subprocess con percorso diretto a pip
    try:
        import subprocess, shutil
        pip_bin = shutil.which('pip3') or shutil.which('pip')
        if pip_bin:
            print(f"Uso pip diretto: {pip_bin}")
            result = subprocess.run(
                [pip_bin, 'install', 'shapely', '--break-system-packages', '-q'],
                capture_output=True, text=True
            )
            if result.returncode == 0:
                import importlib
                importlib.invalidate_caches()
                import shapely
                print(f"✅ shapely installata: {shapely.__version__}")
                return True
            else:
                print(f"  pip diretto fallito: {result.stderr.strip()}")
    except Exception as e:
        print(f"  subprocess fallito: {e}")

    # Metodo 3: subprocess con python + pip come script
    try:
        import subprocess
        pip_script = os.path.join(os.path.dirname(exe), 'pip3')
        if not os.path.isfile(pip_script):
            pip_script = os.path.join(os.path.dirname(exe), 'pip')
        if os.path.isfile(pip_script):
            print(f"Uso pip script: {pip_script}")
            result = subprocess.run(
                [pip_script, 'install', 'shapely', '--break-system-packages', '-q'],
                capture_output=True, text=True
            )
            if result.returncode == 0:
                import importlib
                importlib.invalidate_caches()
                import shapely
                print(f"✅ shapely installata: {shapely.__version__}")
                return True
    except Exception as e:
        print(f"  pip script fallito: {e}")

    # Metodo 4: pip.main (vecchie versioni pip < 10)
    try:
        import pip
        if hasattr(pip, 'main'):
            print("Uso pip.main() (pip < 10)...")
            pip.main(['install', 'shapely', '-q'])
            import shapely
            print(f"✅ shapely installata: {shapely.__version__}")
            return True
    except Exception as e:
        print(f"  pip.main fallito: {e}")

    print()
    print("❌ Installazione automatica fallita.")
    print("   Installa manualmente dal terminale di sistema:")
    print(f"   pip3 install shapely")
    print(f"   oppure: {exe.replace('python', 'pip')} install shapely")
    return False


install_shapely()
