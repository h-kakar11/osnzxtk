"""Christmas lights: red / green / gold / blue keys that take turns to glow (4 colours = 4 layers)."""
import math

NAME = "Christmas lights"
OPTIONS = {"speed": {"type": "range", "min": 0.1, "max": 2, "step": 0.1, "default": 0.5, "label": "cycles/s"}}
COLOURS = [(255, 0, 0), (0, 255, 0), (255, 170, 0), (0, 80, 255)]


def effect(keys, o):
    group = {k: i % 4 for i, k in enumerate(sorted(keys))}

    def frame(t):
        v = [round((0.55 + 0.45 * math.cos(2 * math.pi * (t * o["speed"] - i / 4))) * 6) / 6 for i in range(4)]
        return {k: tuple(int(c * v[group[k]]) for c in COLOURS[group[k]]) for k in keys}
    return frame
