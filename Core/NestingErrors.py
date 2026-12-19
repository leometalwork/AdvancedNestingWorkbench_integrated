# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""
Core/NestingErrors.py
======================
Eccezioni condivise dal motore di nesting.

Tenute in un modulo a parte (invece che dentro NestingEngine.py o
DeepNestEngine.py) per evitare import circolari: sia NestingEngine.py
sia DeepNestEngine.py hanno bisogno di sollevare/riconoscere
NestingCancelled, ma NestingEngine.py importa già DeepNestEngine.py.
"""


class NestingCancelled(Exception):
    """
    Sollevata quando l'utente preme "Stop" sul popup di avanzamento
    mentre un nesting è in corso. Deve propagarsi fino al chiamante
    (Panels.py / NestingCommands.py) che la intercetta per mostrare
    "Interrotto dall'utente" invece di trattarla come un errore.
    """
    pass
