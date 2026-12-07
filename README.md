# NZXT Function Elite TKL panel

A local replacement for NZXT CAM's keyboard features. The panel binds to 127.0.0.1:8765 only.

## Install
```
py -3.13 -m pip install fastapi uvicorn pystray pillow psutil hidapi
py -3.13 -m pip install soundcard numpy    # optional, only for the audio effect
```

## Run
```
py -3.13 app.py
```
A tray icon appears. Left-click it (or choose "Open panel") to open the browser UI. Close NZXT CAM first, or use the panel's "Close CAM" button, because CAM holds the keyboard's HID interface.

Tests: `py -3.13 -m unittest` (they use `fake_hid.py`, a simulated keyboard; nothing touches a real device).

## Add an effect
Drop a file in `effects/` (names starting with `_` are ignored). It needs:
```python
NAME = "My effect"
OPTIONS = {"colour": {"type": "colour", "default": [255, 0, 0], "label": "Colour"},
           "speed":  {"type": "range", "default": 5, "min": 1, "max": 10, "step": 1, "label": "Speed"}}

def effect(keys, options):          # keys = list of key bit indices
    def frame(t):                   # t = seconds since start
        return {k: (255, 0, 0) for k in keys}   # {bit: (r, g, b)}
    return frame
```
Frames are sent as live frames and are never saved. The frame rate is capped by the number of distinct colours in the frame (30 fps for 1 packet, 15 fps for 2, 10 fps for 3-4 (tested limits)) to avoid flicker. Identical frames are skipped.
