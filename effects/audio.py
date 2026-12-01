"""Audio reactive (optional, needs `pip install soundcard numpy`): columns light up with the loudness
of whatever your speakers play. Green, then red at the top = 3 layers, so it can run fast."""
import threading

from layout import LAYOUT

NAME = "Audio reactive"
OPTIONS = {"gain": {"type": "range", "min": 1, "max": 20, "step": 1, "default": 6, "label": "gain"}}


def effect(keys, o):
    import numpy as np
    import soundcard as sc
    mic = sc.get_microphone(sc.default_speaker().name, include_loopback=True)
    level = [0.0]
    stop = threading.Event()

    def listen():
        with mic.recorder(samplerate=44100, blocksize=1024) as rec:
            while not stop.is_set():
                x = rec.record(numframes=1024)
                level[0] = max(level[0] * 0.8, float(np.sqrt((x ** 2).mean())) * o["gain"])
    threading.Thread(target=listen, daemon=True).start()

    def frame(t):
        lit = LAYOUT_W * min(1.0, level[0])
        return {k: ((255, 0, 0) if LAYOUT.get(k, (0, 0))[0] > LAYOUT_W * 0.75 else (0, 255, 0))
                if LAYOUT.get(k, (0, 0))[0] < lit else (0, 0, 0) for k in keys}
    frame.close = stop.set
    return frame


LAYOUT_W = 17
