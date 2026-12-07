"""bit -> (x, row) in key widths, from the photo of the compact layout."""
LAYOUT = {
    0: (0, 0), 1: (1, 0), 2: (2, 0), 3: (3, 0), 4: (4, 0), 5: (5, 0), 6: (6, 0), 7: (7, 0),
    8: (8, 0), 9: (9, 0), 10: (10, 0), 11: (11, 0), 12: (12, 0), 15: (13, 0),
    13: (14, 0), 14: (15, 0), 115: (16, 0),
    16: (0, 1), 17: (1, 1), 18: (2, 1), 19: (3, 1), 20: (4, 1), 21: (5, 1), 22: (6, 1),
    23: (7, 1), 24: (8, 1), 25: (9, 1), 26: (10, 1), 27: (11, 1), 28: (12, 1),
    30: (13.5, 1), 46: (15, 1), 126: (16, 1),
    32: (0.75, 2), 33: (2, 2), 34: (3, 2), 35: (4, 2), 36: (5, 2), 37: (6, 2), 38: (7, 2),
    39: (8, 2), 40: (9, 2), 41: (10, 2), 42: (11, 2), 43: (12, 2), 44: (13, 2),
    62: (15, 2), 104: (16, 2),
    48: (0.9, 3), 49: (2.25, 3), 50: (3.25, 3), 51: (4.25, 3), 52: (5.25, 3), 53: (6.25, 3),
    54: (7.25, 3), 55: (8.25, 3), 56: (9.25, 3), 57: (10.25, 3), 58: (11.25, 3),
    59: (12.25, 3), 60: (13.25, 3), 61: (14.2, 3), 47: (15, 3), 99: (16, 3),
    64: (0.6, 4), 65: (1.75, 4), 66: (2.75, 4), 67: (3.75, 4), 68: (4.75, 4), 69: (5.75, 4),
    70: (6.75, 4), 71: (7.75, 4), 72: (8.75, 4), 73: (9.75, 4), 74: (10.75, 4),
    75: (11.75, 4), 77: (13.4, 4), 78: (15, 4), 105: (16, 4),
    80: (0.6, 5), 81: (1.9, 5), 82: (3.1, 5), 85: (6.9, 5), 89: (10.4, 5), 90: (11.6, 5),
    92: (12.9, 5), 93: (14, 5), 94: (15, 5), 110: (16, 5),
}


# ---- drawing data for the panel (the UI draws what is here; positions stay as above) ----
DISPLAY = {0: "Esc", 13: "PrtSc", 14: "ScrLk", 15: "F13", 115: "Pause", 16: "`", 27: "-", 28: "=",
           30: "Bksp", 32: "Tab", 43: "[", 44: "]", 46: "Ins", 47: "NZXT", 48: "Caps", 58: ";", 59: "'",
           60: "#", 61: "↵", 62: "Del", 64: "Shift", 65: "\\", 73: ",", 74: ".", 75: "/", 77: "Shift",
           78: "↑", 80: "Ctrl", 81: "Win", 82: "Alt", 85: "Space", 89: "AltGr", 90: "Fn", 92: "Ctrl",
           93: "←", 94: "↓", 99: "PgUp", 104: "End", 105: "PgDn", 110: "→", 126: "Home"}
DISPLAY.update({i: f"F{i}" for i in range(1, 13)})
DISPLAY.update({17 + i: str((i + 1) % 10) for i in range(10)})                  # 1 2 ... 9 0
DISPLAY.update({b: c for b, c in zip(range(33, 43), "QWERTYUIOP")})
DISPLAY.update({b: c for b, c in zip(range(49, 58), "ASDFGHJKL")})
DISPLAY.update({b: c for b, c in zip(range(66, 73), "ZXCVBNM")})
DISPLAY[95] = "Copilot"                                                          # a target, not on the drawing

GROUPS = {"Letters": list(range(33, 43)) + list(range(49, 58)) + list(range(66, 73)),
          "WASD": [34, 49, 50, 51],
          "F-row": list(range(1, 13)) + [15],
          "Numbers": list(range(17, 27)),
          "Arrows": [78, 93, 94, 110]}

WIDTH = {30: 2, 32: 1.5, 48: 1.75, 64: 1.25, 77: 2.3, 80: 1.2, 81: 1.2, 82: 1.2, 85: 5.9, 89: 1.1, 90: 1.1, 92: 1.1}
ROW_GAP = 0.5                      # space between the F-row and the rest


def rects():
    """bit -> [left, top, width, height] in key widths. The enter key is drawn two rows tall."""
    out = {b: [x - WIDTH.get(b, 1) / 2, row + (ROW_GAP if row else 0), WIDTH.get(b, 1), 1] for b, (x, row) in LAYOUT.items()}
    out[61] = [13.75, 2 + ROW_GAP, 0.75, 2]
    return out


def ring(n=45, left=-1.1, top=-0.7, right=17.1, bottom=7.2):
    """The perimeter LEDs as n points on a rectangle round the keys, clockwise from the top left.
    The real order of the LEDs round the case is not known: bit 0 is placed first."""
    w, h = right - left, bottom - top
    out = {}
    for i in range(n):
        d = i / n * 2 * (w + h)
        if d < w:
            pt = (left + d, top)
        elif d < w + h:
            pt = (right, top + d - w)
        elif d < 2 * w + h:
            pt = (right - (d - w - h), bottom)
        else:
            pt = (left, bottom - (d - 2 * w - h))
        out[i] = [round(pt[0], 3), round(pt[1], 3)]
    return out


BOUNDS = [-1.5, -1.1, 17.5, 7.6]   # left, top, right, bottom
