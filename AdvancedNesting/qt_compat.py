# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""Nomi Qt presi dallo shim PySide di FreeCAD."""
from PySide import QtCore, QtGui, QtWidgets

_NAMES = """Qt
QTimer
QSize
QPointF
QRectF
QObject
QColor
QFont
QIcon
QPainter
QPen
QBrush
QPixmap
QImage
QPolygonF
QLinearGradient
QWidget
QVBoxLayout
QHBoxLayout
QGridLayout
QLabel
QPushButton
QSpinBox
QDoubleSpinBox
QTableWidget
QTableWidgetItem
QHeaderView
QGroupBox
QProgressBar
QComboBox
QCheckBox
QFrame
QScrollArea
QSizePolicy
QToolButton
QAbstractItemView
QMessageBox
QDockWidget
QFileDialog
QInputDialog
QApplication
QDialog
QDialogButtonBox
QListWidget
QListWidgetItem
QLineEdit
QSplitter
QTabWidget
QTextEdit
QRadioButton
QButtonGroup
QSlider
QScrollBar
QMenu
QAction
QStackedWidget""".split()

for _name in _NAMES:
    for _module in (QtCore, QtWidgets, QtGui):
        if hasattr(_module, _name):
            globals()[_name] = getattr(_module, _name)
            break
    else:
        globals()[_name] = None
