# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""Pop-up dei micro joint, mostrato all'esportazione DXF."""
from AdvancedNesting.qt_compat import (QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QGroupBox,
                       QLabel, QCheckBox, QDoubleSpinBox, QSpinBox, QPushButton,
                       QScrollArea, QWidget)
from AdvancedNesting.Core import MicroJoint


def chiedi_micro_joint(tipi, parent=None):
    """Ritorna la configurazione scelta, o None se l'utente annulla."""
    cfg = MicroJoint.carica()
    dlg = QDialog(parent)
    dlg.setWindowTitle("Micro joint")
    dlg.setMinimumWidth(380)
    root = QVBoxLayout(dlg)
    chk = QCheckBox("Attiva micro joint nel file esportato")
    chk.setChecked(cfg["enabled"])
    root.addWidget(chk)

    box = QGroupBox("Impostazioni")
    g = QGridLayout(box)

    def riga(r, testo, w):
        g.addWidget(QLabel(testo), r, 0)
        g.addWidget(w, r, 1)
        return w

    def intero(v, lo=0):
        s = QSpinBox(); s.setRange(lo, 20); s.setValue(int(v)); return s

    def mm(v, hi, dec=2):
        s = QDoubleSpinBox(); s.setRange(0.0, hi); s.setDecimals(dec)
        s.setSingleStep(0.05 if dec == 2 else 5); s.setValue(float(v)); return s

    n_outer = riga(0, "Numero sul perimetro esterno:", intero(cfg["n_outer"]))
    holes = QCheckBox("Attiva sui fori grandi"); holes.setChecked(cfg["holes"])
    g.addWidget(holes, 1, 0, 1, 2)
    hole_min = riga(2, "Foro grande da (lato più lungo, mm):", mm(cfg["hole_min"], 5000, 1))
    n_hole = riga(3, "Numero per ogni foro grande:", intero(cfg["n_hole"]))
    width = riga(4, "Larghezza micro joint (mm):", mm(cfg["width"], 5))
    kerf = riga(5, "Kerf del laser (mm):", mm(cfg["kerf"], 2))
    root.addWidget(box)

    per = QGroupBox("Per tipo di pezzo (-1 = come generale, 0 = nessuno)")
    inner = QWidget()
    pg = QGridLayout(inner)
    campi = {}
    for r, nome in enumerate(sorted(tipi)):
        s = intero(cfg["per_type"].get(nome, -1), -1)
        pg.addWidget(QLabel(nome), r, 0)
        pg.addWidget(s, r, 1)
        campi[nome] = s
    area = QScrollArea(); area.setWidgetResizable(True); area.setWidget(inner)
    area.setMinimumHeight(120)
    QVBoxLayout(per).addWidget(area)
    root.addWidget(per)

    row = QHBoxLayout()
    ok, no = QPushButton("Esporta"), QPushButton("Annulla")
    row.addStretch(); row.addWidget(no); row.addWidget(ok)
    root.addLayout(row)
    scelta = {}

    def conferma():
        scelta["ok"] = True
        dlg.accept()

    ok.clicked.connect(conferma)
    no.clicked.connect(dlg.reject)
    dlg.exec_()
    if not scelta:
        return None
    per_type = dict(cfg["per_type"])
    for nome, s in campi.items():
        if s.value() < 0:
            per_type.pop(nome, None)
        else:
            per_type[nome] = s.value()
    cfg.update(enabled=chk.isChecked(), n_outer=n_outer.value(), holes=holes.isChecked(),
               hole_min=hole_min.value(), n_hole=n_hole.value(), width=width.value(),
               kerf=kerf.value(), per_type=per_type)
    MicroJoint.salva(cfg)
    return cfg
