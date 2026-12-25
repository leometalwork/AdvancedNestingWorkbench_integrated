# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
qt_compat.py - Import Qt compatibile con FreeCAD Snap/Flatpak/AppImage/sistema

Strategia:
  1. sys.modules  → Qt già caricato da FreeCAD (SNAP-SAFE, zero shiboken2)
  2. PySide2 diretto
  3. PySide6 diretto
  4. PySide  diretto (Qt4 legacy)
"""
import sys


def _from_sys_modules():
    """Recupera Qt da sys.modules (già caricato da FreeCAD internamente)."""
    for mod_w, mod_c, mod_g in [
        ("PySide2.QtWidgets", "PySide2.QtCore", "PySide2.QtGui"),
        ("PySide6.QtWidgets", "PySide6.QtCore", "PySide6.QtGui"),
    ]:
        if mod_w in sys.modules and mod_c in sys.modules:
            try:
                W = sys.modules[mod_w]
                C = sys.modules[mod_c]
                G = sys.modules.get(mod_g)
                return _pack(C, G, W)
            except Exception:
                pass
    if "PySide.QtGui" in sys.modules and "PySide.QtCore" in sys.modules:
        try:
            C = sys.modules["PySide.QtCore"]
            G = sys.modules["PySide.QtGui"]
            return _pack(C, G, G)   # PySide1: Widgets sono in QtGui
        except Exception:
            pass
    return None


def _direct(lib):
    try:
        if lib == "PySide2":
            from PySide2 import QtCore as C, QtGui as G, QtWidgets as W
            return _pack(C, G, W)
        if lib == "PySide6":
            from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
            return _pack(C, G, W)
        if lib == "PySide":
            from PySide import QtCore as C, QtGui as G
            return _pack(C, G, G)
    except Exception:
        return None


def _pack(C, G, W):
    g  = lambda mod, name, d=None: getattr(mod, name, d)
    gw = lambda name, d=None: g(W, name, d)
    gc = lambda name, d=None: g(C, name, d)
    gg = lambda name, d=None: g(G, name, d) if G else d

    return (
        # QtCore
        gc("Qt"),          gc("QTimer"),      gc("QSize"),
        gc("QPointF"),     gc("QRectF"),      gc("QObject"),
        # QtGui
        gg("QColor"),      gg("QFont"),       gg("QIcon"),
        gg("QPainter"),    gg("QPen"),        gg("QBrush"),
        gg("QPixmap"),     gg("QImage"),      gg("QPolygonF"),
        gg("QLinearGradient"),
        # QtWidgets
        gw("QWidget"),          gw("QVBoxLayout"),      gw("QHBoxLayout"),
        gw("QGridLayout"),      gw("QLabel"),            gw("QPushButton"),
        gw("QSpinBox"),         gw("QDoubleSpinBox"),    gw("QTableWidget"),
        gw("QTableWidgetItem"), gw("QHeaderView"),       gw("QGroupBox"),
        gw("QProgressBar"),     gw("QComboBox"),         gw("QCheckBox"),
        gw("QFrame"),           gw("QScrollArea"),       gw("QSizePolicy"),
        gw("QToolButton"),      gw("QAbstractItemView"), gw("QMessageBox"),
        gw("QDockWidget"),      gw("QFileDialog"),       gw("QInputDialog"),
        gw("QApplication"),     gw("QDialog"),           gw("QDialogButtonBox"),
        gw("QListWidget"),      gw("QListWidgetItem"),   gw("QLineEdit"),
        gw("QSplitter"),        gw("QTabWidget"),        gw("QTextEdit"),
        gw("QRadioButton"),     gw("QButtonGroup"),      gw("QSlider"),
        gw("QScrollBar"),       gw("QMenu"),             gw("QAction"),
        gw("QStackedWidget"),
    )


_res = _from_sys_modules()
if not _res: _res = _direct("PySide2")
if not _res: _res = _direct("PySide6")
if not _res: _res = _direct("PySide")

if _res:
    (Qt, QTimer, QSize, QPointF, QRectF, QObject,
     QColor, QFont, QIcon, QPainter, QPen, QBrush,
     QPixmap, QImage, QPolygonF, QLinearGradient,
     QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
     QLabel, QPushButton, QSpinBox, QDoubleSpinBox,
     QTableWidget, QTableWidgetItem, QHeaderView,
     QGroupBox, QProgressBar, QComboBox, QCheckBox,
     QFrame, QScrollArea, QSizePolicy, QToolButton,
     QAbstractItemView, QMessageBox, QDockWidget,
     QFileDialog, QInputDialog, QApplication,
     QDialog, QDialogButtonBox, QListWidget, QListWidgetItem,
     QLineEdit, QSplitter, QTabWidget, QTextEdit,
     QRadioButton, QButtonGroup, QSlider, QScrollBar,
     QMenu, QAction, QStackedWidget) = _res
else:
    raise ImportError(
        "qt_compat: impossibile caricare Qt.\n"
        "Esegui questo modulo dall'interno di FreeCAD."
    )
