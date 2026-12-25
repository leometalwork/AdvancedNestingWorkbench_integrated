# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
UI/ProgressDialog.py
=====================
Popup "Esecuzione in corso" mostrato mentre gira un nesting:
  - barra di avanzamento
  - "terminale" (log in tempo reale, rispecchia la Console di FreeCAD)
  - tasto Stop per interrompere il nesting in un punto sicuro

Il motore di nesting (Core/NestingEngine.py) gira sempre nel thread
principale (vedi commenti su _keep_ui_alive / QApplication.processEvents
già presenti nel motore): questo popup NON usa un QThread, si aggiorna
richiamando processEvents() nei punti sicuri del motore stesso, esattamente
come già faceva il resto della workbench per restare "viva" durante il
calcolo.

Uso tipico (vedi UI/Panels.py e Commands/NestingCommands.py):

    dlg = NestProgressDialog(parent)
    dlg.show()
    mirror = ConsoleMirror(dlg)
    mirror.install()
    try:
        engine = NestingEngine(..., progress_callback=dlg.set_progress,
                                cancel_check=lambda: dlg.cancel_requested)
        engine.pack_deepnest()
        dlg.mark_finished(True, "✔ Nesting completato")
    except NestingCancelled:
        dlg.mark_finished(False, "⏹ Interrotto dall'utente")
    except Exception as e:
        dlg.mark_finished(False, f"✖ Errore: {e}")
    finally:
        mirror.uninstall()
"""
import FreeCAD
import time

from AdvancedNesting.qt_compat import (
    Qt, QTimer, QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QProgressBar, QTextEdit, QPushButton, QApplication,
)


class NestProgressDialog(QDialog):
    """Popup non modale: 'Esecuzione in corso' con barra + terminale + Stop."""

    def __init__(self, parent=None, title="Nesting in corso…"):
        super(NestProgressDialog, self).__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(600, 400)
        try:
            # Modale rispetto alla finestra FreeCAD (l'utente non può
            # armeggiare col documento mentre il nesting gira), ma NON
            # avviamo un event loop separato con exec_()/exec(): il popup
            # resta vivo perché il motore richiama processEvents() nei
            # suoi punti sicuri (vedi Core/NestingEngine.py: _tick).
            self.setWindowModality(Qt.ApplicationModal)
        except Exception:
            pass

        self.cancel_requested = False
        self._finished = False

        layout = QVBoxLayout(self)

        status_row = QHBoxLayout()
        self.lbl_status = QLabel("⏳ Preparazione…")
        self.lbl_status.setStyleSheet("font-weight: bold; font-size: 12px;")
        status_row.addWidget(self.lbl_status, 1)
        self.lbl_elapsed = QLabel("Tempo: 0.00 s")
        self.lbl_elapsed.setStyleSheet("font-weight: bold; font-family: monospace;")
        status_row.addWidget(self.lbl_elapsed)
        layout.addLayout(status_row)

        self._started_at = time.perf_counter()
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.timeout.connect(self._refresh_elapsed)
        self._elapsed_timer.start(100)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)  # indeterminata finché non conosciamo il totale
        layout.addWidget(self.progress)

        layout.addWidget(QLabel("Log:"))

        self.terminal = QTextEdit()
        self.terminal.setReadOnly(True)
        self.terminal.setLineWrapMode(QTextEdit.NoWrap)
        self.terminal.setStyleSheet(
            "QTextEdit {"
            "  background-color: #1e1e1e;"
            "  color: #d4d4d4;"
            "  font-family: 'Consolas', 'Courier New', monospace;"
            "  font-size: 11px;"
            "  border: 1px solid #333;"
            "}"
        )
        layout.addWidget(self.terminal, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        self.btn_stop = QPushButton("⏹  Stop")
        self.btn_stop.setToolTip("Interrompe il nesting alla fine del pezzo/generazione in corso")
        self.btn_stop.setStyleSheet(
            "QPushButton {"
            "  background-color: #dc3545; color: white; font-weight: bold;"
            "  padding: 5px 18px; border-radius: 4px; border: none;"
            "}"
            "QPushButton:hover { background-color: #c82333; }"
            "QPushButton:disabled { background-color: #6c757d; color: #dddddd; }"
        )
        self.btn_stop.clicked.connect(self.request_cancel)
        btn_row.addWidget(self.btn_stop)

        self.btn_close = QPushButton("Chiudi")
        self.btn_close.setEnabled(False)
        self.btn_close.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_close)

        layout.addLayout(btn_row)

        # Numero massimo di righe tenute nel terminale, per evitare che un
        # nesting con moltissimi pezzi/generazioni rallenti la UI facendo
        # crescere il widget all'infinito.
        self._max_lines = 4000

        # ── Flush "vero" tempo reale ─────────────────────────────────────
        # Il motore (Core/NestingEngine.py) chiama processEvents() solo nei
        # suoi punti sicuri (fine pezzo, ogni ~1024 candidati BLF, ogni
        # individuo del GA...): tra un punto e l'altro può stampare diversi
        # messaggi (es. dentro _try_fit_in_cavity, gap-fill, PairInterlock)
        # che restano scritti nel widget ma non ancora ridisegnati a schermo.
        # Risultato visibile: il popup sembra "congelarsi" e poi scaricare
        # tante righe in blocco. Per evitarlo, append_log() pompa la GUI
        # a intervalli regolari e brevi (throttle a tempo, non ad ogni
        # motore-tick) appena arriva una riga nuova.
        #
        # NB: NON va fatto un processEvents() ad OGNI singola riga senza
        # throttle: ridisegnare per intero un QTextEdit che cresce ad ogni
        # append ha un costo proporzionale alla sua dimensione, quindi
        # farlo ad ogni riga per N righe costa O(N^2) — con quantità di
        # pezzi molto più alte (quindi molte più righe di log) il popup
        # torna a sembrare bloccato, stavolta per il motivo opposto
        # (troppi repaint forzati) invece che per la mancanza di repaint.
        # Il throttle a tempo (_flush_min_interval) tiene il log percepito
        # come "in tempo reale" (decine di aggiornamenti al secondo) senza
        # far scalare il costo con il numero di righe.
        self._flush_guard = False
        self._last_flush_ts = 0.0
        self._flush_min_interval = 0.06  # ~16 Hz

    # ── API richiamata dal motore di nesting ─────────────────────────────

    def _refresh_elapsed(self):
        try:
            elapsed = time.perf_counter() - self._started_at
            if elapsed < 60.0:
                txt = f"Tempo: {elapsed:.2f} s"
            else:
                m = int(elapsed // 60)
                sec = elapsed - m * 60
                txt = f"Tempo: {m} min {sec:05.2f} s"
            self.lbl_elapsed.setText(txt)
        except Exception:
            pass

    def request_cancel(self):
        """Collegato al tasto Stop. Non interrompe nulla direttamente:
        alza solo un flag che il motore controlla nei suoi punti sicuri
        (fine pezzo / fine valutazione GA) tramite cancel_check()."""
        if self.cancel_requested or self._finished:
            return
        self.cancel_requested = True
        self.btn_stop.setEnabled(False)
        self.btn_stop.setText("⏳ Interruzione…")
        self.lbl_status.setText("⏹ Interruzione richiesta — attendo un punto sicuro…")
        self.append_log("\n⏹  STOP richiesto dall'utente — il nesting si fermerà "
                         "a breve, appena possibile.\n")

    def append_log(self, text):
        """Aggiunge testo al 'terminale'. Chiamato sia dal ConsoleMirror
        (per rispecchiare i messaggi della Console di FreeCAD) sia,
        opzionalmente, direttamente dal codice chiamante."""
        if not text:
            return
        lines = text.splitlines() or [text]
        # Un solo append() con le righe già unite, invece di un append()
        # per riga: meno operazioni di layout sul documento quando un
        # singolo messaggio contiene già più righe (es. summary multi-riga).
        self.terminal.append("\n".join(lines))
        doc = self.terminal.document()
        if doc.blockCount() > self._max_lines:
            cursor = self.terminal.textCursor()
            cursor.movePosition(cursor.Start)
            extra = doc.blockCount() - self._max_lines
            cursor.movePosition(cursor.Down, cursor.KeepAnchor, extra)
            cursor.removeSelectedText()
        sb = self.terminal.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())
        self._flush_throttled()

    def _flush_throttled(self, force=False):
        """Ridisegna il popup poco dopo che arriva una riga di log, senza
        aspettare il prossimo processEvents() del motore (che può essere
        lontano, vedi sopra) MA anche senza farlo ad ogni singola riga
        senza limiti (costerebbe O(N^2) su nesting con molte righe di
        log, vedi sopra). Aggiorna al massimo ogni _flush_min_interval
        secondi; il testo è comunque già scritto nel widget, quindi anche
        le righe "saltate" dal throttle sono visibili al prossimo giro.
        force=True ignora il throttle (usato a fine nesting)."""
        if self._flush_guard:
            return
        now = time.monotonic()
        if not force and (now - self._last_flush_ts) < self._flush_min_interval:
            return
        self._last_flush_ts = now
        self._flush_guard = True
        try:
            app = QApplication.instance()
            if app is not None:
                app.processEvents()
        except Exception:
            pass
        finally:
            self._flush_guard = False

    def set_progress(self, current, total, message=""):
        """progress_callback passato a NestingEngine(...)."""
        if total:
            if self.progress.maximum() == 0:
                self.progress.setRange(0, 100)
            pct = max(0, min(100, int(round(current * 100.0 / total))))
            self.progress.setValue(pct)
            self.progress.setFormat(f"{pct}%")
        if message:
            self.lbl_status.setText(message)

    def mark_finished(self, success=True, message=None):
        """Da chiamare quando il nesting è terminato (con successo,
        interrotto o in errore): sblocca il tasto Chiudi."""
        self._finished = True
        try:
            self._elapsed_timer.stop()
            self._refresh_elapsed()
        except Exception:
            pass
        self.progress.setRange(0, 100)
        if success:
            self.progress.setValue(100)
            self.progress.setFormat("100%")
        self.btn_stop.setEnabled(False)
        self.btn_close.setEnabled(True)
        if message:
            self.lbl_status.setText(message)
            self.append_log("\n" + message + "\n")
        self._flush_throttled(force=True)

    # ── Comportamento finestra ────────────────────────────────────────────

    def closeEvent(self, event):
        # Mentre il nesting è in corso, la X in alto chiede lo Stop invece
        # di chiudere di colpo il popup (che lascerebbe il motore a girare
        # senza più feedback visibile).
        if not self._finished:
            self.request_cancel()
            event.ignore()
        else:
            event.accept()


class ConsoleMirror:
    """
    Rispecchia l'output della Console di FreeCAD nel terminale del popup.

    FreeCAD.Console (modulo __FreeCADConsole__) NON espone in modo
    affidabile un'API 'addObserver' lato Python su tutte le build/versioni
    (Snap, AppImage, conda...) — su molte installazioni l'unica cosa
    disponibile è GetObservers(), pensata per l'introspezione C++, non per
    registrare observer da Python.

    Il modo universale e robusto per intercettare i messaggi è invece
    avvolgere temporaneamente PrintMessage/PrintWarning/PrintError (che
    esistono SEMPRE ed è così che tutto il motore già scrive in console)
    con dei wrapper che chiamano prima l'originale — così il pannello
    "Report view" di FreeCAD continua a funzionare normalmente — e poi
    inoltrano lo stesso testo al terminale del popup.
    """

    def __init__(self, dialog):
        self._dialog = dialog
        self._installed = False
        self._orig_message = None
        self._orig_warning = None
        self._orig_error = None

    def install(self):
        """Attiva lo specchio. Se per qualche motivo non è possibile
        (build particolare di FreeCAD), il popup resta comunque
        pienamente funzionante — barra e Stop — semplicemente senza
        rispecchiare la Console."""
        if self._installed:
            return
        console = FreeCAD.Console
        try:
            self._orig_message = console.PrintMessage
            self._orig_warning = console.PrintWarning
            self._orig_error   = console.PrintError

            def _wrap(orig):
                def _fn(msg):
                    try:
                        orig(msg)
                    finally:
                        self._safe_append(msg)
                return _fn

            console.PrintMessage = _wrap(self._orig_message)
            console.PrintWarning = _wrap(self._orig_warning)
            console.PrintError   = _wrap(self._orig_error)
            self._installed = True
        except Exception as e:
            self._installed = False
            try:
                FreeCAD.Console.PrintWarning(
                    f"[Nesting] Terminale live non disponibile ({e}) — "
                    f"il popup funziona comunque (barra + Stop)\n"
                )
            except Exception:
                pass

    def uninstall(self):
        """Ripristina PrintMessage/PrintWarning/PrintError originali.
        Va sempre chiamato in un finally, altrimenti la Console di FreeCAD
        resta agganciata a un popup già chiuso."""
        if not self._installed:
            return
        console = FreeCAD.Console
        try:
            if self._orig_message is not None:
                console.PrintMessage = self._orig_message
            if self._orig_warning is not None:
                console.PrintWarning = self._orig_warning
            if self._orig_error is not None:
                console.PrintError = self._orig_error
        except Exception:
            pass
        self._installed = False

    def _safe_append(self, msg):
        try:
            self._dialog.append_log(msg)
        except Exception:
            pass
