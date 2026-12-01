"""Breathe: every column breathes a little later than the one before (bands = how many steps)."""
import math

from layout import LAYOUT

NAME = "Breathe"
OPTIONS = {"colour": {"type": "colour", "default": "#a000ff"},
           "speed": {"type": "range", "min": 0.1, "max": 2, "step": 0.1, "default": 0.4, "label": "cycles/s"},
           "bands": {"type": "range", "min": 1, "max": 6, "step": 1, "default": 1, "label": "colour bands (1 = fastest)"}}


def effect(keys, o):
    r, g, b = bytes.fromhex(o["colour"].lstrip("#"))
    n = int(o["bands"])
    band = {k: min(n - 1, int(LAYOUT.get(k, (0, 0))[0] / 17 * n)) for k in keys}

    def frame(t):
        out = {}
        for k in keys:
            ph = t * o["speed"] - band[k] / n
            v = round((0.5 - 0.5 * math.cos(2 * math.pi * ph)) * 12) / 12   # 13 levels: fewer layers
            out[k] = (int(r * v), int(g * v), int(b * v))
        return out
    return frame
