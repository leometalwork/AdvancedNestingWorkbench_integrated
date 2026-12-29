# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
MagazzinoManager.py - Gestione Magazzino Lamiere per AdvancedNestingWorkbench
FIX v16:
  - trova_corrispondenza: cerca anche voci a quantita=0
  - trova_tutte_corrispondenze: somma tutte le voci dello stesso tipo
  - analisi_stock: accetta qty_totale e parts_placed_real dal motore
  - scala_dopo_taglio_multiplo: scala piu voci in sequenza
"""

import os
import json
import shutil
import uuid
from datetime import datetime

MATERIALI = [
    "Lamiera Fe", "Acciaio Inox", "Alluminio", "Acciaio Zincato",
    "Rame", "Ottone", "Titanio", "Altro",
]
SPESSORI_STANDARD = [0.5, 0.8, 1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0]
DIMENSIONI_STANDARD = [(2000,1000),(2500,1000),(2500,1250),(3000,1500),(4000,2000)]
SOGLIA_SFRIDIO_MIN_MM = 100

def _data_dir():
    import FreeCAD
    return os.path.join(FreeCAD.getUserAppDataDir(), "AdvancedNesting")

# Vecchia posizione, dentro la cartella dell'addon (fino alla 1.0.3)
_OLD_JSON_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "data", "magazzino.json")


# ── I/O JSON ──────────────────────────────────────────────────────────────────

class MagazzinoError(Exception):
    pass

def _json_path():
    return os.path.join(_data_dir(), "magazzino.json")

def _segnala(msg):
    import FreeCAD
    FreeCAD.Console.PrintError(f"[Magazzino] {msg}\n")
    try:
        from AdvancedNesting.qt_compat import QtWidgets
        QtWidgets.QMessageBox.critical(None, "Magazzino", msg)
    except Exception:
        pass
    return MagazzinoError(msg)

def _ensure_file():
    path = _json_path()
    if os.path.exists(path):
        return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(_OLD_JSON_PATH):
        shutil.copyfile(_OLD_JSON_PATH, path)   # migrazione, una volta sola
    else:
        _save({"version": "1.0", "last_updated": "", "stock": []})
    return path

def _load():
    path = _ensure_file()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data.setdefault("stock", [])
        return data
    except Exception as e:
        # Mai proseguire con un elenco vuoto: il salvataggio lo cancellerebbe.
        raise _segnala(f"Impossibile leggere {path}: {e}\nIl file non è stato modificato.")

def _save(data):
    path = _json_path()
    data["last_updated"] = datetime.now().isoformat(timespec="seconds")
    tmp = path + ".tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception as e:
        raise _segnala(f"Impossibile salvare {path}: {e}")


# ── CRUD ──────────────────────────────────────────────────────────────────────

def get_stock():
    return _load()["stock"]

def aggiungi_lamiera(materiale, larghezza, altezza, spessore, quantita, note=""):
    data = _load()
    voce = {
        "id":        str(uuid.uuid4())[:8],
        "tipo":      "lamiera",
        "materiale": materiale.strip(),
        "larghezza": float(larghezza),
        "altezza":   float(altezza),
        "spessore":  float(spessore),
        "quantita":  int(quantita),
        "note":      note.strip(),
        "data_ins":  datetime.now().strftime("%Y-%m-%d"),
    }
    data["stock"].append(voce)
    _save(data)
    return voce

def aggiungi_sfridio(materiale, larghezza, altezza, spessore, quantita=1,
                     note="", progetto="", foglio_originale="",
                     contorno=None, fori=None):
    data = _load()
    voce = {
        "id":        "sfr-" + str(uuid.uuid4())[:8],
        "tipo":      "sfridio",
        "materiale": materiale.strip(),
        "larghezza": float(larghezza),
        "altezza":   float(altezza),
        "spessore":  float(spessore),
        "quantita":  int(quantita),
        "note":      note.strip(),
        "data_ins":  datetime.now().strftime("%Y-%m-%d"),
        "origine": {
            "foglio_originale": foglio_originale,
            "progetto":         progetto,
            "data_taglio":      datetime.now().strftime("%Y-%m-%d"),
        }
    }
    if contorno:
        voce["contorno"] = [list(p) for p in contorno]
        voce["fori"] = [[list(p) for p in f] for f in (fori or [])]
    data["stock"].append(voce)
    _save(data)
    return voce

def aggiorna_quantita(voce_id, nuova_quantita):
    data = _load()
    for v in data["stock"]:
        if v["id"] == voce_id:
            v["quantita"] = max(0, int(nuova_quantita))
            _save(data)
            return True
    return False

def rimuovi_voce(voce_id):
    data = _load()
    prima = len(data["stock"])
    data["stock"] = [v for v in data["stock"] if v["id"] != voce_id]
    if len(data["stock"]) < prima:
        _save(data)
        return True
    return False

def scala_dopo_taglio(voce_id, fogli_usati):
    """Scala una singola voce dopo il taglio."""
    data = _load()
    for v in data["stock"]:
        if v["id"] == voce_id:
            v["quantita"] = max(0, v["quantita"] - int(fogli_usati))
            _save(data)
            return v["quantita"]
    return None

def scala_scorte(scarico):
    """Scala più voci con un solo salvataggio: o tutte o nessuna."""
    data = _load()
    per_id = {v["id"]: v for v in data["stock"]}
    for voce_id, n in scarico.items():
        if voce_id not in per_id or per_id[voce_id]["quantita"] < n:
            raise MagazzinoError("Stock insufficiente o modificato.")
    for voce_id, n in scarico.items():
        per_id[voce_id]["quantita"] -= n
    _save(data)

def scala_dopo_taglio_multiplo(voci, fogli_da_scalare):
    """
    Scala lo stock usando piu voci dello stesso tipo in sequenza.
    Esaurisce le voci con qty>0 dalla prima all'ultima.
    Ritorna la qty_totale rimanente.
    """
    rimanenti = int(fogli_da_scalare)
    data = _load()
    for voce in voci:
        if rimanenti <= 0:
            break
        for v in data["stock"]:
            if v["id"] == voce["id"] and v["quantita"] > 0:
                da_togliere = min(v["quantita"], rimanenti)
                v["quantita"] -= da_togliere
                rimanenti -= da_togliere
                break
    _save(data)
    ids = {x["id"] for x in voci}
    return sum(v["quantita"] for v in _load()["stock"] if v["id"] in ids)


# ── RICERCA ───────────────────────────────────────────────────────────────────

def _match(v, larghezza, altezza, spessore, materiale, tol_dim=1.0, tol_sp=0.1):
    def uguali(w, h):
        return abs(v["larghezza"] - w) <= tol_dim and abs(v["altezza"] - h) <= tol_dim
    # Una lamiera rettangolare girata di 90° è la stessa lamiera
    dim_ok = uguali(larghezza, altezza) or (
        not v.get("contorno") and uguali(altezza, larghezza))
    sp_ok  = (abs(v["spessore"] - spessore) <= tol_sp) if (spessore and spessore > 0) else True
    mat_str = materiale.strip().lower() if materiale else ""
    mat_ok  = (v["materiale"].strip().lower() == mat_str) if mat_str else True
    return dim_ok and sp_ok and mat_ok

def _sort_key(v, spessore):
    return (0 if v["tipo"] == "lamiera" else 1,
            abs(v["spessore"] - spessore) if spessore else 0)

def trova_corrispondenza(larghezza, altezza, spessore, materiale,
                         tol_dim=1.0, tol_sp=0.1):
    """Prima voce corrispondente (anche a qty=0)."""
    candidati = [v for v in get_stock()
                 if _match(v, larghezza, altezza, spessore, materiale, tol_dim, tol_sp)]
    candidati.sort(key=lambda v: _sort_key(v, spessore))
    return candidati[0] if candidati else None

def trova_tutte_corrispondenze(larghezza, altezza, spessore, materiale,
                               tol_dim=1.0, tol_sp=0.1):
    """
    Tutte le voci corrispondenti + somma totale quantita.
    Ritorna: (voci, qty_totale)
    """
    voci = [v for v in get_stock()
            if _match(v, larghezza, altezza, spessore, materiale, tol_dim, tol_sp)]
    voci.sort(key=lambda v: _sort_key(v, spessore))
    return voci, sum(v["quantita"] for v in voci)

def trova_per_id(voce_id):
    for v in get_stock():
        if v["id"] == voce_id:
            return v
    return None


# ── ANALISI STOCK vs NESTING ──────────────────────────────────────────────────

def analisi_stock(voce_magazzino, fogli_necessari, pezzi_totali,
                  parts_placed_real=None, parts_failed_real=None,
                  qty_totale=None):
    """
    Calcola il bilancio stock vs nesting.

    qty_totale       : somma di TUTTE le voci corrispondenti (priorita su voce singola)
    parts_placed_real: pezzi piazzati dal motore (priorita assoluta su qualsiasi stima)
    parts_failed_real: pezzi non piazzati dal motore
    """
    # Stock reale = somma tutte le voci dello stesso tipo
    if qty_totale is not None:
        in_stock = qty_totale
    elif voce_magazzino is not None:
        in_stock = voce_magazzino["quantita"]
    else:
        in_stock = 0

    # Dati reali motore hanno priorita assoluta
    if parts_placed_real is not None:
        pezzi_producibili = parts_placed_real
        pezzi_mancanti    = (parts_failed_real if parts_failed_real is not None
                             else max(0, pezzi_totali - pezzi_producibili))
    else:
        pezzi_producibili = 0
        pezzi_mancanti    = pezzi_totali

    if voce_magazzino is None:
        return {
            "trovato": False, "in_stock": 0,
            "fogli_necessari": fogli_necessari, "fogli_mancanti": fogli_necessari,
            "fogli_surplus": 0, "pezzi_totali": pezzi_totali,
            "pezzi_producibili": pezzi_producibili, "pezzi_mancanti": pezzi_mancanti,
            "ok": False,
        }

    fogli_mancanti = max(0, fogli_necessari - in_stock)
    fogli_surplus  = max(0, in_stock - fogli_necessari)

    if parts_placed_real is None:
        ratio = min(in_stock / fogli_necessari, 1.0) if fogli_necessari > 0 else 1.0
        pezzi_producibili = int(pezzi_totali * ratio)
        pezzi_mancanti    = max(0, pezzi_totali - pezzi_producibili)

    return {
        "trovato": True, "voce_id": voce_magazzino["id"], "tipo": voce_magazzino["tipo"],
        "in_stock": in_stock, "fogli_necessari": fogli_necessari,
        "fogli_mancanti": fogli_mancanti, "fogli_surplus": fogli_surplus,
        "pezzi_totali": pezzi_totali, "pezzi_producibili": pezzi_producibili,
        "pezzi_mancanti": pezzi_mancanti, "ok": fogli_mancanti == 0,
    }


# ── BILANCIO FOGLI (misure miste) ─────────────────────────────────────────────

def bilancio_fogli(fogli, stock=None):
    """
    Assegna ogni foglio del nesting a una voce di magazzino.

    fogli: [{'nome', 'larghezza', 'altezza', 'spessore', 'materiale', 'stock_id'}]
    Ritorna (scarico {voce_id: quantita}, coperti {nomi}, mancanti [fogli]).
    """
    stock = get_stock() if stock is None else stock
    per_id = {v["id"]: v for v in stock}
    scarico, coperti, mancanti = {}, set(), []

    def libera(v):
        return v["quantita"] - scarico.get(v["id"], 0) > 0

    for f in fogli:
        def stessa(v):
            return _match(v, f["larghezza"], f["altezza"],
                          f.get("spessore", 0.0), f.get("materiale", ""))
        v = per_id.get(f.get("stock_id"))
        if not (v and stessa(v) and libera(v)):
            v = next((x for x in sorted(stock, key=lambda x: _sort_key(x, f.get("spessore", 0.0)))
                      if not x.get("contorno") and stessa(x) and libera(x)), None)
        if v:
            scarico[v["id"]] = scarico.get(v["id"], 0) + 1
            coperti.add(f["nome"])
        else:
            mancanti.append(f)
    return scarico, coperti, mancanti


# ── SFRIDIO ───────────────────────────────────────────────────────────────────

def calcola_sfridio_proposto(sheet_w, sheet_h, statistics):
    sheets_used = statistics.get("sheets_used", 1)
    y_max_used  = statistics.get("y_max_used", None)

    if y_max_used is not None and y_max_used > 0:
        h_sfridio = sheet_h - y_max_used
    else:
        used_area         = statistics.get("used_area", 0)
        sheet_area        = sheet_w * sheet_h
        area_usata_altri  = sheet_area * (sheets_used - 1) if sheets_used > 1 else 0
        area_usata_ultimo = max(0, used_area - area_usata_altri)
        h_usata_stimata   = (area_usata_ultimo / sheet_w) if sheet_w > 0 else sheet_h
        h_sfridio         = sheet_h - h_usata_stimata

    if h_sfridio >= SOGLIA_SFRIDIO_MIN_MM:
        return {"valido": True, "larghezza": sheet_w, "altezza": round(h_sfridio, 0)}
    return {"valido": False, "motivo": f"Sfridio stimato troppo piccolo ({h_sfridio:.0f} mm)"}
