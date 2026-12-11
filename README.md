# NZXT Function Elite TKL panel

## This is a CLI tool that allows you to have full control of your NZXT Function Elite TKL.

I made this due to the lack of features that NZXT CAM had for my keyboard. things like limited rgb options, limited polling rate choices, limited effects, and more. All of these were limited in NZXT CAM. 

I used Wireshark with USBcap1&2 to analyse the different packets sent and received for all operations on the keyboard and app. This CLI is a compilation of the decompiled packets. 

Features included: 

- your own effects for RGB 
- easy addition of these features. (you can ask your favorite agent to make you an effect, and it can.
- infinite colors (NZXT previously had a limited selection, multiple purples were wired to the same hex color)
- infinite speed settings for effects
- alterations in polling rate, actuation point and sensitivities
- custom bindings
- macros (coming soon in V0.3)
- brightness alterations
- and many more.



Ensure NZXT CAM Process is terminated - A local replacement for NZXT CAM's keyboard features - The panel binds to 127.0.0.1:8765 only - Some effects may flicker, V0.3 (coming soon) fixes this - Windows 11 (Tested and engineered) only


To Install 
```
winget install python3.13
py -3.13 -m pip install fastapi uvicorn pystray pillow psutil hidapi
py -3.13 -m pip install soundcard numpy    # optional, only for the audio effect
```

Run
```python
py -3.13 app.py
```
A tray icon appears. Left-click it (or choose "Open panel") to open the browser UI. Close NZXT CAM first, or use the panel's "Close CAM" button, because CAM holds the keyboard's HID interface and prioritises itself as a task.

Tests: `py -3.13 -m unittest` (they use `fake_hid.py`, a simulated keyboard; nothing touches a real device).

## Add an effect
Drop a file in `effects/` (names starting with `_` are ignored). It needs:
```python
# Name the effect and give it its base options
NAME = "My effect"
OPTIONS = {"colour": {"type": "colour", "default": [255, 0, 0], "label": "Colour"},
           "speed":  {"type": "range", "default": 5, "min": 1, "max": 10, "step": 1, "label": "Speed"}}

# define the effect as a variable
def effect(keys, options):          # keys = list of key bit indices
    def frame(t):                   # t = seconds since start
        return {k: (255, 0, 0) for k in keys}   # {bit: (r, g, b)}
    return frame
```
