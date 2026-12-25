# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
import FreeCAD
import FreeCADGui as Gui
from AdvancedNesting.Commands.NestingEngine import NestingEngine
from AdvancedNesting.Core.Statistics import NestingStatistics
from AdvancedNesting.Core.NestingErrors import NestingCancelled
from AdvancedNesting.UI.ProgressDialog import NestProgressDialog, ConsoleMirror
import time

# Cache di preparazione: evita di ricalcolare la stessa analisi geometrica
# per copie/pezzi identici nello stesso documento e tra avvii consecutivi.
_PREP_ANALYSIS_CACHE = {}


def _pump_gui_events_safe():
    """Rilascia il thread UI — evita freeze percepito durante la fase di
    preparazione (STEP 2: ri-analisi angoli dei pezzi non ancora marcati)."""
    try:
        from AdvancedNesting.qt_compat import QApplication
        app = QApplication.instance()
        if app is not None:
            app.processEvents()
    except Exception:
        pass


def _get_panel():
    """Ritorna il NestingPanel attivo se esiste, altrimenti None."""
    try:
        from AdvancedNesting.UI.Panels import NestingDock
        dock = NestingDock._instance
        if dock is not None:
            return dock.widget()
    except Exception:
        pass
    return None


def _get_engine_params():
    """
    Legge i parametri dal pannello grafico se aperto,
    altrimenti usa valori di default.
    Ritorna: (margin, population, generations, algo_index, allow_rotation, border, gap, scan_dir)
    """
    panel = _get_panel()
    if panel is not None:
        try:
            border    = panel.spin_border.value()
            gap       = panel.spin_gap.value()
            algo_idx  = panel.algo.currentIndex()
            scan_dir  = 'vertical' if hasattr(panel, 'scan_dir') and panel.scan_dir.currentIndex() == 1 else 'horizontal'
            return gap, 50, 100, algo_idx, True, border, gap, scan_dir
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"Pannello: parametri non leggibili ({e}), uso default\n")
    return 2.0, 50, 100, 0, True, 2.0, 2.0, 'vertical'  # default: vertical (in lunghezza)


def _get_sheet_and_parts(doc):
    sheets = [o for o in doc.Objects
              if hasattr(o, 'SheetType') and o.SheetType == "CuttingSheet"]
    parts  = [o for o in doc.Objects if hasattr(o, 'PartType')]
    return sheets, parts


def _run(doc, algo_idx, margin, population, generations, allow_rotation, border_margin=2.0, gap_between=2.0, scan_direction='horizontal'):
    """Esegue il nesting e aggiorna il pannello."""

    # Reset completo del nesting precedente:
    # 1. Rimuove copie (_q*, _inst, _copy_)
    # 2. Rimette le originali in griglia (Placement reset)
    from FreeCAD import Placement, Vector, Rotation
    da_rimuovere = [o for o in doc.Objects
                    if hasattr(o, 'PartType') and
                    ('_q' in o.Name or '_inst' in o.Name or '_copy_' in o.Name)]
    for o in da_rimuovere:
        try:
            doc.removeObject(o.Name)
        except Exception:
            pass
    parts_orig = [o for o in doc.Objects if hasattr(o, 'PartType')]
    for i, part in enumerate(parts_orig):
        col = i % 5
        row = i // 5
        part.Placement = Placement(Vector(col * 120, row * 120, 0), Rotation(0, 0, 0))
    if da_rimuovere or parts_orig:
        doc.recompute()

    sheets, parts = _get_sheet_and_parts(doc)

    # ── AUTO-CREAZIONE FOGLIO STANDARD (1250x2500) ──────────────────────────
    # Se non esiste NESSUN foglio (né creato manualmente né da un nesting
    # precedente), lo crea automaticamente con le misure standard, così
    # "Avvio Nest" funziona anche senza passare prima da "Crea Foglio".
    # Se un foglio esiste già (creato a mano o in precedenza), NON viene
    # toccato: si usa quello esistente, senza crearne uno nuovo.
    if not sheets:
        try:
            from AdvancedNesting.Commands.SheetCommands import _create_or_update_sheet
            STD_WIDTH, STD_HEIGHT = 2500.0, 1250.0
            auto_sheet = _create_or_update_sheet(doc, STD_WIDTH, STD_HEIGHT)
            doc.recompute()
            FreeCAD.Console.PrintMessage(
                f"  [Foglio] Nessun foglio presente — creato automaticamente "
                f"{STD_WIDTH:.0f}x{STD_HEIGHT:.0f} mm ({auto_sheet.Label})\n"
            )
            sheets, parts = _get_sheet_and_parts(doc)
        except Exception as e:
            FreeCAD.Console.PrintWarning(
                f"Nessun foglio trovato e creazione automatica fallita ({e}) — "
                f"crea prima un foglio\n"
            )
            return

    if not parts:
        FreeCAD.Console.PrintWarning("Nessuna parte trovata — importa almeno un DXF\n")
        return

    sheet = sheets[0]
    # Rotazioni base
    angles = [0, 90, 180, 270] if allow_rotation else [0]

    # ── STEP 1: propaga SuggestedAngles tra copie dello stesso PartType ──────
    # Se mezza_luna ha SuggestedAngles="45,135" ma mezza_luna_2 non ce l'ha
    # (importata senza analisi, drag-drop, seconda importazione ecc.),
    # le copie ereditano la proprietà dal primo pezzo analizzato.
    try:
        ptype_angles = {}
        for obj in doc.Objects:
            if not hasattr(obj, 'PartType'):
                continue
            sa = getattr(obj, 'SuggestedAngles', '')
            if sa:
                pt = obj.PartType
                if pt not in ptype_angles:
                    ptype_angles[pt] = set()
                try:
                    for tok in sa.split(','):
                        ptype_angles[pt].add(int(tok.strip()))
                except Exception:
                    pass
        for obj in doc.Objects:
            if not hasattr(obj, 'PartType'):
                continue
            pt = obj.PartType
            if pt not in ptype_angles:
                continue
            if not getattr(obj, 'SuggestedAngles', ''):
                ang_str = ','.join(str(a) for a in sorted(ptype_angles[pt]))
                try:
                    if not hasattr(obj, 'SuggestedAngles'):
                        obj.addProperty('App::PropertyString',
                                        'SuggestedAngles', 'Part', '')
                    obj.SuggestedAngles = ang_str
                except Exception:
                    pass
    except Exception:
        pass

    # ── STEP 2: costruisce la base comune di angoli per il motore ───────────
    # PERFORMANCE: la preparazione NON deve rieseguire l'analisi geometrica
    # completa su 50/100 copie. Prima ogni oggetto senza SuggestedAngles veniva
    # analizzato singolarmente. Ora usiamo tre livelli: proprietà già presente,
    # cache per PartType/geometria, poi analisi completa una sola volta per gruppo.
    if allow_rotation:
        prep_t0 = time.monotonic()
        try:
            panel = _get_panel()
            use_diag = (hasattr(panel, 'chk_diag_rot') and
                        panel.chk_diag_rot.isChecked()) if panel else False
            if use_diag:
                for a in [45, 135]:
                    if a not in angles:
                        angles.append(a)
                angles.sort()
            else:
                from AdvancedNesting.Commands.DXFAnalyzer import DXFShapeAnalyzer

                # Raggruppa prima per PartType: le copie generate dalla quantità
                # hanno la stessa geometria e devono condividere SuggestedAngles.
                groups = {}
                for obj in doc.Objects:
                    if not (hasattr(obj, 'Shape') and hasattr(obj, 'PartType')):
                        continue
                    sa = getattr(obj, 'SuggestedAngles', '')
                    if sa:
                        continue
                    try:
                        bb = obj.Shape.BoundBox
                        fp = (getattr(obj, 'PartType', ''),
                              round(float(bb.XLength), 3),
                              round(float(bb.YLength), 3),
                              round(float(bb.ZLength), 3),
                              len(getattr(obj.Shape, 'Edges', []) or []))
                    except Exception:
                        fp = (getattr(obj, 'PartType', ''), id(obj))
                    groups.setdefault(fp, []).append(obj)

                analyzed_groups = 0
                for fp, objs in groups.items():
                    if not objs:
                        continue
                    # Cache persistente per sessione: prima scelta.
                    cached = _PREP_ANALYSIS_CACHE.get(fp)
                    if cached is not None:
                        ang_str = cached
                    else:
                        # Una sola analisi completa per la geometria rappresentata
                        # dal gruppo. Il risultato viene propagato alle copie.
                        info = DXFShapeAnalyzer.analyze(objs[0], rotation_step=15)
                        if info.suggested_extra_angles:
                            ang_str = ','.join(str(int(x)) for x in info.suggested_extra_angles)
                        else:
                            ang_str = 'NONE'
                        _PREP_ANALYSIS_CACHE[fp] = ang_str
                        analyzed_groups += 1
                    for obj in objs:
                        try:
                            if not hasattr(obj, 'SuggestedAngles'):
                                obj.addProperty('App::PropertyString', 'SuggestedAngles', 'Part', '')
                            obj.SuggestedAngles = ang_str
                        except Exception:
                            pass
                    _pump_gui_events_safe()

                angles.sort()
                elapsed = time.monotonic() - prep_t0
                if analyzed_groups:
                    FreeCAD.Console.PrintMessage(
                        f"  [Preparazione] {len(groups)} gruppi geometrici, "
                        f"{analyzed_groups} analizzati realmente; copie riutilizzate. "
                        f"Tempo: {elapsed:.2f}s\n")
                else:
                    FreeCAD.Console.PrintMessage(
                        f"  [Preparazione] analisi geometrica gia' disponibile/cache. "
                        f"Tempo: {elapsed:.2f}s\n")
        except Exception as e:
            FreeCAD.Console.PrintWarning(f"  [Preparazione] analisi angoli saltata ({e})\n")

    # FIX: algo_idx era letto dal pannello ma MAI usato — si eseguiva
    # sempre e solo pack_deepnest(), anche selezionando "Bottom to Left"
    # dalla tendina (index 0, default). Il riempimento cavità del BLF
    # (_pack_blf → _pack_gap_fill, rasterizzazione reale con ray-casting
    # even/odd sui fori) esisteva già nel motore ma non veniva mai
    # raggiunto da nessun comando della UI.
    algo_name = "Bottom-Left Fill" if algo_idx == 0 else "DeepNest (NFP + genetico)"
    FreeCAD.Console.PrintMessage(f"\nFoglio     : {sheet.Label}\n")
    FreeCAD.Console.PrintMessage(f"Algoritmo  : {algo_name}\n")
    FreeCAD.Console.PrintMessage(f"Parti      : {len(parts)} (con quantità espanse)\n")
    FreeCAD.Console.PrintMessage(f"Margine    : {margin} mm\n")
    FreeCAD.Console.PrintMessage(f"Rotazioni  : {angles}\n\n")

    # ── Popup "Esecuzione in corso" ──────────────────────────────────────
    # Stesso popup usato dal pannello (barra + terminale + Stop). Qui la
    # parent è la finestra principale di FreeCAD, perché questi comandi
    # possono partire da un menu/toolbar senza che il pannello sia aperto.
    dlg = None
    mirror = None
    try:
        mw = Gui.getMainWindow()
        dlg = NestProgressDialog(mw, title="Nesting in corso…")
        mirror = ConsoleMirror(dlg)
        mirror.install()
        dlg.show()
        from AdvancedNesting.qt_compat import QApplication
        QApplication.instance() and QApplication.instance().processEvents()
    except Exception as e:
        FreeCAD.Console.PrintWarning(f"[Nesting] Popup non disponibile: {e}\n")
        dlg = None

    try:
        engine = NestingEngine(sheet, parts,
                              margin=gap_between,
                              gap_between=gap_between,
                              border_margin=border_margin,
                              rotation_angles=angles,
                              scan_direction=scan_direction,
                              progress_callback=(dlg.set_progress if dlg else None),
                              cancel_check=((lambda: dlg.cancel_requested) if dlg else None))

        if algo_idx == 0:
            # Bottom-Left Fill: _pack_blf() piazza per area decrescente, poi
            # _pack_gap_fill() recupera i pezzi non entrati usando la sagoma
            # reale rasterizzata — le cavità/fori dei pezzi già piazzati
            # risultano "libere" (ray-casting even/odd) e vengono riempite.
            engine.pack_bottom_left()
        else:
            # DeepNest: NFP (Minkowski/pyclipper) + algoritmo genetico.
            # Fase FILL-HOLE finale (_deepnest_fill_holes) con la stessa
            # rasterizzazione reale per recuperare i pezzi rimasti nei fori.
            engine.pack_deepnest()

        doc.recompute()
        Gui.SendMsgToActiveView("ViewFit")

        if dlg:
            dlg.mark_finished(True, "✔ Nesting completato")

        # Aggiorna le statistiche nel pannello
        panel = _get_panel()
        if panel:
            try:
                eff   = engine.statistics.get('efficiency', 0)
                waste = engine.statistics.get('waste', 0)
                panel.card_area.setValue(f"{eff:.1f}%")
                panel.card_waste.setValue(f"{waste:.0f}mm²")
                panel.progress.setValue(100)
                panel.progress.setFormat("✔ Completato!")
                panel._set_status("Nesting completato ✔", "#a6e3a1")
                panel.refresh()
            except Exception as e:
                FreeCAD.Console.PrintWarning(f"Aggiornamento pannello: {e}\n")

    except NestingCancelled:
        FreeCAD.Console.PrintWarning("[Nesting] Interrotto dall'utente\n")
        if dlg:
            dlg.mark_finished(False, "⏹ Interrotto dall'utente")
    except Exception:
        if dlg:
            dlg.mark_finished(False, "✖ Errore durante il nesting")
        raise
    finally:
        if mirror:
            try:
                mirror.uninstall()
            except Exception:
                pass


# ─────────────────────────────────────────────────────────────────────────────

class AutoNestCommand:
    def GetResources(self):
        return {'Pixmap': '', 'MenuText': 'Nesting Automatico',
                'ToolTip': 'DeepNest: NFP + algoritmo genetico'}

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        if not doc:
            FreeCAD.Console.PrintWarning("Nessun documento aperto\n")
            return
        FreeCAD.Console.PrintMessage("\n=== NESTING AUTOMATICO ===\n")
        margin, pop, gen, _, allow_rot, border, gap, scan_dir = _get_engine_params()
        _run(doc, 0, margin, pop, gen, allow_rot, border, gap, scan_dir)

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


class AutoNestOptimizedCommand:
    def GetResources(self):
        return {'Pixmap': '', 'MenuText': 'Nesting Fill Holes',
                'ToolTip': 'DeepNest: NFP + algoritmo genetico'}

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        if not doc:
            return
        FreeCAD.Console.PrintMessage("\n=== NESTING FILL HOLES ===\n")
        margin, pop, gen, _, allow_rot, border, gap, scan_dir = _get_engine_params()
        _run(doc, 1, margin, pop, gen, allow_rot, border, gap, scan_dir)

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


class GeneticNestCommand:
    def GetResources(self):
        return {'Pixmap': '', 'MenuText': 'Nesting Fill Holes (avanzato)',
                'ToolTip': 'DeepNest: NFP + algoritmo genetico'}

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        if not doc:
            return
        FreeCAD.Console.PrintMessage("\n=== NESTING FILL HOLES AVANZATO ===\n")
        margin, pop, gen, _, allow_rot, border, gap, scan_dir = _get_engine_params()
        _run(doc, 1, margin, pop, gen, allow_rot, border, gap, scan_dir)

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


class PreviewNestCommand:
    def GetResources(self):
        return {'Pixmap': '', 'MenuText': 'Anteprima Nesting',
                'ToolTip': 'Colora le parti per distinguerle'}

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        if not doc:
            return
        parts = [o for o in doc.Objects if hasattr(o, 'PartType')]
        colors = [
            (0.2, 0.4, 0.8), (0.2, 0.8, 0.4), (0.8, 0.4, 0.2),
            (0.8, 0.2, 0.4), (0.8, 0.8, 0.2), (0.2, 0.8, 0.8),
        ]
        for i, part in enumerate(parts):
            c = colors[i % len(colors)]
            part.ViewObject.ShapeColor = (c[0], c[1], c[2], 1.0)
        FreeCAD.Console.PrintMessage(f"✓ Colorati {len(parts)} parti\n")
        Gui.SendMsgToActiveView("ViewFit")

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


class ClearNestCommand:
    def GetResources(self):
        return {'Pixmap': '', 'MenuText': 'Annulla Nesting',
                'ToolTip': 'Ripristina posizioni originali'}

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        if not doc:
            return

        # FIX BUG #4: rimuove sia '_copy_' (vecchio tag) sia '_inst' (PartExpander tag)
        # In precedenza solo '_copy_' veniva rimosso → istanze PartExpander rimaste
        # nel documento venivano incluse nel nesting successivo come pezzi duplicati.
        da_rimuovere = [o for o in doc.Objects
                        if hasattr(o, 'PartType') and
                        ('_copy_' in o.Name or '_inst' in o.Name)]
        for o in da_rimuovere:
            doc.removeObject(o.Name)

        # Riposiziona le parti originali in griglia
        parts = [o for o in doc.Objects if hasattr(o, 'PartType')]
        for i, part in enumerate(parts):
            col = i % 5
            row = i // 5
            part.Placement = Placement(
                Vector(col * 120, row * 120, 0),
                Rotation(0, 0, 0)
            )

        doc.recompute()
        FreeCAD.Console.PrintMessage(f"✓ Reset: {len(parts)} parti, {len(da_rimuovere)} copie rimosse\n")

        panel = _get_panel()
        if panel:
            try:
                panel.progress.setValue(0)
                panel.progress.setFormat("In attesa...")
                panel._set_status("Posizioni ripristinate")
                panel.refresh()
            except Exception:
                pass

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


class StatisticsCommand:
    def GetResources(self):
        return {'Pixmap': '', 'MenuText': 'Statistiche Nesting',
                'ToolTip': 'Mostra statistiche di utilizzo foglio'}

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        if not doc:
            return
        sheets, parts = _get_sheet_and_parts(doc)
        if not sheets:
            FreeCAD.Console.PrintWarning("Nessun foglio trovato\n")
            return
        stats = NestingStatistics(sheets, parts)
        stats.calculate()
        stats.print_report()

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None


# Importa Placement e Vector per ClearNestCommand
from FreeCAD import Placement, Vector, Rotation

# Registra i comandi
Gui.addCommand('Nesting_Auto',           AutoNestCommand())
Gui.addCommand('Nesting_AutoOptimized',  AutoNestOptimizedCommand())
Gui.addCommand('Nesting_Genetic',        GeneticNestCommand())
Gui.addCommand('Nesting_Preview',        PreviewNestCommand())
Gui.addCommand('Nesting_Clear',          ClearNestCommand())
Gui.addCommand('Nesting_Statistics',     StatisticsCommand())


