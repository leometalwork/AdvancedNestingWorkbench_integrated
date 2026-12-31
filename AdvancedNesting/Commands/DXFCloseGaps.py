# SPDX-License-Identifier: MIT
"""Trova i contorni aperti di un DXF e li chiude in una copia del file."""
import math
import os

import ezdxf

GAP_MASSIMO = 5.0    # mm: aperture più grandi non vengono chiuse
_ESATTO = 1e-6


def _estremi(ent):
    """[(x, y), (x, y)] degli estremi di un'entità aperta, altrimenti []."""
    tipo = ent.dxftype()
    if tipo == 'LINE':
        pts = [(ent.dxf.start.x, ent.dxf.start.y), (ent.dxf.end.x, ent.dxf.end.y)]
    elif tipo == 'ARC':
        c, r = ent.dxf.center, ent.dxf.radius
        if abs((ent.dxf.end_angle - ent.dxf.start_angle) % 360.0) < _ESATTO:
            return []
        pts = [(c.x + r * math.cos(math.radians(a)), c.y + r * math.sin(math.radians(a)))
               for a in (ent.dxf.start_angle, ent.dxf.end_angle)]
    elif tipo in ('LWPOLYLINE', 'POLYLINE'):
        if ent.is_closed:
            return []
        v = (list(ent.get_points('xy')) if tipo == 'LWPOLYLINE'
             else [(p[0], p[1]) for p in ent.points()])
        if len(v) < 2:
            return []
        pts = [(v[0][0], v[0][1]), (v[-1][0], v[-1][1])]
    elif tipo in ('SPLINE', 'ELLIPSE'):
        v = list(ent.flattening(0.1))
        pts = [(v[0].x, v[0].y), (v[-1].x, v[-1].y)]
    else:
        return []
    # entità degenere o che si richiude su se stessa
    return [] if math.dist(*pts) <= _ESATTO else pts


def _trova_aperture(msp, tol, ignora_layer):
    """Ritorna (aperture, estremi_rimasti_liberi)."""
    estremi = []                      # (entità, indice 0/1, punto)
    for ent in msp:
        if ent.dxf.layer.lower() in ignora_layer:   # nome esatto, come l'import
            continue
        try:
            estremi += [(ent, i, p) for i, p in enumerate(_estremi(ent))]
        except Exception:
            continue

    coppie = sorted(
        (math.dist(a[2], b[2]), i, j)
        for i, a in enumerate(estremi)
        for j, b in enumerate(estremi[i + 1:], i + 1)
        if math.dist(a[2], b[2]) <= GAP_MASSIMO)
    usati, aperture = set(), []
    for d, i, j in coppie:
        if i in usati or j in usati:
            continue
        usati.update((i, j))
        a, b = estremi[i], estremi[j]
        # le linee entro `tol` le salda già l'importazione
        con_linea = any(e[0].dxftype() in ('LINE', 'LWPOLYLINE', 'POLYLINE') for e in (a, b))
        if d > _ESATTO and not (con_linea and d <= tol):
            aperture.append((d, a, b))
    liberi = [e for k, e in enumerate(estremi) if k not in usati]
    return aperture, liberi


def _allunga_arco(arco, indice, punto):
    """Porta l'estremo dell'arco su `punto`, se sta sulla stessa circonferenza."""
    c = arco.dxf.center
    if abs(math.dist((c.x, c.y), punto) - arco.dxf.radius) > 0.01:
        return False
    nuovo = math.degrees(math.atan2(punto[1] - c.y, punto[0] - c.x)) % 360.0
    inizio, fine = arco.dxf.start_angle, arco.dxf.end_angle
    prima = (fine - inizio) % 360.0
    dopo = (fine - nuovo if indice == 0 else nuovo - inizio) % 360.0
    if abs(dopo - prima) > 90.0:
        return False
    setattr(arco.dxf, 'start_angle' if indice == 0 else 'end_angle', nuovo)
    return True


def _chiudi(msp, a, b):
    # 1) prolunga l'arco: forma e raggio restano esatti
    for x, y in ((a, b), (b, a)):
        if x[0].dxftype() == 'ARC' and _allunga_arco(x[0], x[1], y[2]):
            return
    # 2) sposta l'estremo di una linea
    for x, y in ((a, b), (b, a)):
        ent, indice, _ = x
        if ent.dxftype() == 'LINE':
            altro = ent.dxf.end if indice == 0 else ent.dxf.start
            if math.dist((altro.x, altro.y), y[2]) > _ESATTO:
                setattr(ent.dxf, 'start' if indice == 0 else 'end', (y[2][0], y[2][1], 0))
                return
    # 3) altrimenti aggiunge un segmento di raccordo
    msp.add_line(a[2], b[2], dxfattribs={'layer': a[0].dxf.layer})


def analizza(path, tol, ignora_layer=()):
    """Ritorna (documento, aperture, numero di estremi non chiudibili)."""
    doc = ezdxf.readfile(path)
    aperture, liberi = _trova_aperture(doc.modelspace(), tol, ignora_layer)
    return doc, aperture, len(liberi)


def salva_chiuso(doc, aperture, path, cartella_riserva=None):
    """Chiude le aperture e salva in <cartella>/dxf_chiusi/. L'originale resta."""
    msp = doc.modelspace()
    for _, a, b in aperture:
        _chiudi(msp, a, b)
    nome = os.path.splitext(os.path.basename(path))[0] + '_chiuso.dxf'
    basi = [os.path.dirname(os.path.abspath(path)), cartella_riserva]
    errore = None
    for base in filter(None, basi):
        try:
            cartella = os.path.join(base, 'dxf_chiusi')
            os.makedirs(cartella, exist_ok=True)
            destinazione = os.path.join(cartella, nome)
            doc.saveas(destinazione)
            return destinazione
        except OSError as e:
            errore = e
    raise errore
