# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
ParamsWizard.py - Popup "guidato" per i parametri di nesting.

Richiesta utente: il tab "Parametri" del pannello deve poter apparire come
un POPUP, a STEP (uno per ogni gruppo di informazioni), invece di essere
tutto assieme in un'unica schermata. Ogni step si conferma premendo INVIO
(o il pulsante Avanti) e si passa al successivo; sull'ultimo step INVIO
conferma e chiude applicando i valori.

Il wizard NON sostituisce i widget del pannello (self.sw, self.sh, self.smat,
self.sthick, self.spin_border, self.spin_gap, self.spin_min_hole, self.algo,
self.scan_dir, self.chk_diag_rot su NestingPanel) — li LEGGE per pre-compilare
gli step e li SCRIVE di nuovo alla conferma finale. Così tutto il resto del
codice (NestingCommands._get_engine_params, SheetCommands, ecc.) che già
legge quei widget continua a funzionare senza modifiche.
"""

import FreeCAD
from AdvancedNesting.qt_compat import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QGroupBox,
    QGridLayout, QDoubleSpinBox, QComboBox, QCheckBox, QStackedWidget,
    QSizePolicy, Qt,
)


class ParamsWizardDialog(QDialog):
    """Popup a step per i parametri di nesting (foglio, materiale/spessore,
    distanze, algoritmo). Invio = Avanti (o Fine sull'ultimo step)."""

    def __init__(self, parent=None, initial=None):
        super().__init__(parent)
        self.setWindowTitle("Parametri di Nesting — guidati")
        self.setMinimumWidth(420)
        self.result_values = None
        initial = initial or {}

        root = QVBoxLayout(self)

        # ── Indicatore step ────────────────────────────────────────────
        self.lbl_step = QLabel()
        self.lbl_step.setStyleSheet("font-weight:bold; color:#495057;")
        root.addWidget(self.lbl_step)

        self.stack = QStackedWidget()
        root.addWidget(self.stack)

        # STEP 1 — Foglio: dimensioni
        p1 = QGroupBox("1) Dimensioni foglio")
        g1 = QGridLayout(p1)
        g1.addWidget(QLabel("Altezza (mm):"), 0, 0)
        self.sw = QDoubleSpinBox(); self.sw.setRange(1, 100000); self.sw.setDecimals(0)
        self.sw.setValue(float(initial.get('sw', 2500)))
        g1.addWidget(self.sw, 0, 1)
        g1.addWidget(QLabel("Larghezza (X, mm):"), 1, 0)
        self.sh = QDoubleSpinBox(); self.sh.setRange(1, 100000); self.sh.setDecimals(0)
        self.sh.setValue(float(initial.get('sh', 1250)))
        g1.addWidget(self.sh, 1, 1)
        g1.addWidget(QLabel("Orientamento foglio:"), 2, 0)
        self.sheet_orient = QComboBox()
        self.sheet_orient.addItems(["Landscape — orizzontale", "Portrait — verticale", "Automatico — come il foglio"])
        initial_or = initial.get("sheet_orient", 0)
        self.sheet_orient.setCurrentIndex(int(initial_or))
        g1.addWidget(self.sheet_orient, 2, 1)
        self.stack.addWidget(p1)

        # STEP 2 — Materiale e spessore
        p2 = QGroupBox("2) Materiale e spessore")
        g2 = QGridLayout(p2)
        g2.addWidget(QLabel("Materiale:"), 0, 0)
        self.smat = QComboBox(); self.smat.setEditable(True)
        self.smat.addItems(["Lamiera Fe", "Acciaio Inox", "Alluminio",
                             "Acciaio Zincato", "Rame", "Ottone", "Titanio", "Altro"])
        if initial.get('smat'):
            idx = self.smat.findText(initial['smat'])
            if idx >= 0:
                self.smat.setCurrentIndex(idx)
            else:
                self.smat.setEditText(initial['smat'])
        g2.addWidget(self.smat, 0, 1)
        g2.addWidget(QLabel("Spessore (mm):"), 1, 0)
        self.sthick = QDoubleSpinBox(); self.sthick.setRange(0, 100); self.sthick.setDecimals(1)
        self.sthick.setValue(float(initial.get('sthick', 0.0)))
        g2.addWidget(self.sthick, 1, 1)
        self.stack.addWidget(p2)

        # STEP 3 — Distanze
        p3 = QGroupBox("3) Distanze (mm)")
        g3 = QGridLayout(p3)
        g3.addWidget(QLabel("Bordo:"), 0, 0)
        self.spin_border = QDoubleSpinBox(); self.spin_border.setRange(0, 100)
        self.spin_border.setValue(float(initial.get('border', 2.0)))
        g3.addWidget(self.spin_border, 0, 1)
        g3.addWidget(QLabel("Gap pezzi:"), 1, 0)
        self.spin_gap = QDoubleSpinBox(); self.spin_gap.setRange(0, 100)
        self.spin_gap.setValue(float(initial.get('gap', 2.0)))
        g3.addWidget(self.spin_gap, 1, 1)
        g3.addWidget(QLabel("Foro minimo sfruttabile:"), 2, 0)
        self.spin_min_hole = QDoubleSpinBox(); self.spin_min_hole.setRange(0, 500)
        self.spin_min_hole.setSuffix(" mm")
        self.spin_min_hole.setValue(float(initial.get('min_hole', 60.0)))
        g3.addWidget(self.spin_min_hole, 2, 1)
        self.stack.addWidget(p3)

        # STEP 4 — Algoritmo
        p4 = QGroupBox("4) Algoritmo di nesting")
        g4 = QGridLayout(p4)
        g4.addWidget(QLabel("Metodo:"), 0, 0)
        self.algo = QComboBox()
        self.algo.addItems(["Bottom to Left", "DeepNest veloce (NFP + genetico)",
                            "DeepNest intensivo (archi in fila)",
                            "Unificato — sagoma reale (nuovo)"])
        self.algo.setCurrentIndex(int(initial.get('algo_idx', 0)))
        g4.addWidget(self.algo, 0, 1)
        g4.addWidget(QLabel("Direzione scansione:"), 1, 0)
        self.scan_dir = QComboBox()
        self.scan_dir.addItems(["↔ In larghezza (orizzontale)", "↕ In lunghezza (verticale)"])
        self.scan_dir.setCurrentIndex(int(initial.get('scan_idx', 1)))
        g4.addWidget(self.scan_dir, 1, 1)
        self.chk_diag_rot = QCheckBox("Rotazioni 45°/135° (forme concave)")
        self.chk_diag_rot.setChecked(bool(initial.get('diag_rot', False)))
        g4.addWidget(self.chk_diag_rot, 2, 0, 1, 2)
        self.chk_coppie = QCheckBox("Interlock attivo (incastro a coppie)")
        self.chk_coppie.setChecked(bool(initial.get('interlock', True)))
        g4.addWidget(self.chk_coppie, 3, 0, 1, 2)
        g4.addWidget(QLabel("Orientamento coppie:"), 4, 0)
        self.verso = QComboBox()
        self.verso.addItems(["Automatico", "0°", "45°", "90°"])
        self.verso.setCurrentIndex(int(initial.get('verso', 0)))
        self.verso.setToolTip("Vale per Unificato e DeepNest, non per Bottom to Left.")
        g4.addWidget(self.verso, 4, 1)
        self.verso.setEnabled(self.chk_coppie.isChecked())
        self.chk_coppie.toggled.connect(self.verso.setEnabled)
        self.stack.addWidget(p4)

        self._pages = [p1, p2, p3, p4]

        # ── Pulsanti navigazione ───────────────────────────────────────
        nav = QHBoxLayout()
        self.btn_back = QPushButton("← Indietro")
        self.btn_next = QPushButton("Avanti →")
        self.btn_cancel = QPushButton("Annulla")
        nav.addWidget(self.btn_cancel)
        nav.addStretch()
        nav.addWidget(self.btn_back)
        nav.addWidget(self.btn_next)
        root.addLayout(nav)

        self.btn_back.clicked.connect(self._go_back)
        self.btn_next.clicked.connect(self._go_next)
        self.btn_cancel.clicked.connect(self.reject)

        # INVIO in un campo qualsiasi = "Avanti" (o "Fine" sull'ultimo step),
        # esattamente come richiesto: ogni step si conferma con Invio.
        for combo in (self.smat, self.algo, self.scan_dir):
            le = combo.lineEdit() if combo.isEditable() else None
            if le is not None:
                le.returnPressed.connect(self._go_next)
        for spin in (self.sw, self.sh, self.sthick, self.spin_border,
                     self.spin_gap, self.spin_min_hole):
            spin.lineEdit().returnPressed.connect(self._go_next)

        self._update_step_ui()

    # ── Navigazione step ────────────────────────────────────────────────
    def _update_step_ui(self):
        i = self.stack.currentIndex()
        n = self.stack.count()
        self.lbl_step.setText(f"Step {i + 1} di {n}")
        self.btn_back.setEnabled(i > 0)
        self.btn_next.setText("✓ Fine" if i == n - 1 else "Avanti →")

    def _go_back(self):
        i = self.stack.currentIndex()
        if i > 0:
            self.stack.setCurrentIndex(i - 1)
            self._update_step_ui()

    def _go_next(self):
        i = self.stack.currentIndex()
        if i < self.stack.count() - 1:
            self.stack.setCurrentIndex(i + 1)
            self._update_step_ui()
        else:
            self._finish()

    def _finish(self):
        self.result_values = {
            'sw': self.sw.value(), 'sh': self.sh.value(),
            'sheet_orient': self.sheet_orient.currentIndex(),
            'smat': self.smat.currentText(), 'sthick': self.sthick.value(),
            'border': self.spin_border.value(), 'gap': self.spin_gap.value(),
            'min_hole': self.spin_min_hole.value(),
            'algo_idx': self.algo.currentIndex(),
            'scan_idx': self.scan_dir.currentIndex(),
            'diag_rot': self.chk_diag_rot.isChecked(),
            'interlock': self.chk_coppie.isChecked(),
            'verso': self.verso.currentIndex(),
        }
        self.accept()

    def keyPressEvent(self, event):
        # Sicurezza extra: Invio da qualunque punto del dialogo (non solo
        # dai campi con lineEdit) avanza comunque allo step successivo,
        # invece del comportamento di default di QDialog (che chiuderebbe
        # subito la finestra sul primo pulsante di default).
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._go_next()
            return
        super().keyPressEvent(event)


def open_params_wizard(panel):
    """Apre il wizard pre-compilato con i valori attuali di `panel`
    (l'istanza di NestingPanel) e, se confermato, li riscrive sui widget
    del pannello — cosi' il resto del codice (che legge panel.sw, panel.algo,
    ecc.) non deve sapere nulla del wizard."""
    initial = {
        'sw': getattr(panel, 'sw', None) and panel.sw.value(),
        'sheet_orient': getattr(panel, 'sheet_orient', None) and panel.sheet_orient.currentIndex(),
        'sh': getattr(panel, 'sh', None) and panel.sh.value(),
        'smat': getattr(panel, 'smat', None) and panel.smat.currentText(),
        'sthick': getattr(panel, 'sthick', None) and panel.sthick.value(),
        'border': getattr(panel, 'spin_border', None) and panel.spin_border.value(),
        'gap': getattr(panel, 'spin_gap', None) and panel.spin_gap.value(),
        'min_hole': getattr(panel, 'spin_min_hole', None) and panel.spin_min_hole.value(),
        'algo_idx': getattr(panel, 'algo', None) and panel.algo.currentIndex(),
        'scan_idx': getattr(panel, 'scan_dir', None) and panel.scan_dir.currentIndex(),
        'diag_rot': getattr(panel, 'chk_diag_rot', None) and panel.chk_diag_rot.isChecked(),
        'interlock': panel.chk_coppie.isChecked(),
        'verso': panel.cmb_verso.currentIndex(),
    }
    dlg = ParamsWizardDialog(panel, initial=initial)
    if dlg.exec_() != QDialog.Accepted or dlg.result_values is None:
        return None

    v = dlg.result_values
    try:
        panel.sw.setValue(v['sw']); panel.sh.setValue(v['sh'])
        if hasattr(panel, 'sheet_orient'): panel.sheet_orient.setCurrentIndex(v.get('sheet_orient', 0))
        panel.smat.setCurrentText(v['smat']); panel.sthick.setValue(v['sthick'])
        panel.spin_border.setValue(v['border']); panel.spin_gap.setValue(v['gap'])
        panel.spin_min_hole.setValue(v['min_hole'])
        panel.algo.setCurrentIndex(v['algo_idx'])
        panel.scan_dir.setCurrentIndex(v['scan_idx'])
        panel.chk_diag_rot.setChecked(v['diag_rot'])
        panel.chk_coppie.setChecked(v['interlock'])
        panel.cmb_verso.setCurrentIndex(v['verso'])
    except Exception as e:
        FreeCAD.Console.PrintWarning(f"[ParamsWizard] applicazione valori: {e}\n")
    return v
