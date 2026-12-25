# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Eric Leonardo Riccio
"""Compatibility module for the optional crescent cavity stage.
The robust generic real-shape FILL-HOLE pass in Core.NestingEngine is used instead.
"""
def fill_crescent_cavities(engine, sheets, crescent_names, parts):
    return list(parts)
