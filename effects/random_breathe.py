"""Random breathe: keys fall into a few groups, each breathes in its own colour and phase."""
import colorsys
import math
import random

NAME = "Random breathe"
OPTIONS = {"groups": {"type": "range", "min": 1, "max": 8, "step": 1, "default": 4, "label": "groups (more = slower frames)"},
           "speed": {"type": "range", "min": 0.1, "max": 2, "step": 0.1, "default": 0.3, "label": "cycles/s"}}


def effect(keys, o):
    n = int(o["groups"])
    group = {k: random.randrange(n) for k in keys}
    hue = [random.random() for _ in range(n)]
    phase = [random.random() for _ in range(n)]
    rgb = [tuple(int(c * 255) for c in colorsys.hsv_to_rgb(h, 1, 1)) for h in hue]

    def frame(t):
        v = [round((0.5 - 0.5 * math.cos(2 * math.pi * (t * o["speed"] + phase[i]))) * 12) / 12 for i in range(n)]
        return {k: tuple(int(c * v[group[k]]) for c in rgb[group[k]]) for k in keys}
    return frame
