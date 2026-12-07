"""One thread owns the keyboard. Everything else submits jobs and waits for the answer."""
import queue
import threading
import time
from concurrent.futures import Future

import hid

import nzxt_protocol as p

# tested: live frames flicker above these rates when they need more than one packet
MAX_FPS = {1: 30, 2: 15, 3: 10, 4: 10}   # by number of 64-byte packets (tested)
TIMEOUT = 1.0


class DeviceError(Exception):
    pass


def fps_for(packets):
    return MAX_FPS.get(packets, 10)


class Device:
    def __init__(self):
        self.q = queue.Queue()
        self.dev = None
        self.connected = False
        self.frame = None            # latest live frame (a body), None = nothing to draw
        self.last_sent = None
        self.last_at = 0.0
        self.status_cb = lambda: None
        self.stop = False
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()

    # ---- called from other threads ----
    def submit(self, fn, timeout=15):
        """Run fn(device) on the device thread; return its result or raise its error."""
        f = Future()
        self.q.put((fn, f))
        return f.result(timeout)

    def set_frame(self, colours):
        """Latest live frame wins; identical frames are skipped. colours = {bit: rgb} or None."""
        self.frame = None if colours is None else p.live(colours)

    # ---- device thread ----
    def _open(self):
        for d in hid.enumerate(p.VID, p.PID):
            if d["interface_number"] == p.INTERFACE:
                h = hid.device()
                h.open_path(d["path"])
                self.dev = h
                self.last_sent = None
                return True
        return False

    def _close(self):
        try:
            self.dev and self.dev.close()
        except Exception:
            pass
        self.dev = None

    def _set_connected(self, v):
        if v != self.connected:
            self.connected = v
            self.status_cb()

    def _run(self):
        while not self.stop:
            if self.dev is None:
                try:
                    ok = self._open()
                except Exception:
                    ok = False
                self._set_connected(ok)
                if not ok:
                    self._drain_jobs(DeviceError("keyboard not found"))
                    time.sleep(1)
                    continue
            try:
                try:
                    fn, f = self.q.get(timeout=0.02)
                except queue.Empty:
                    self._live_step()
                    continue
                try:
                    f.set_result(fn(self))
                except OSError:
                    f.set_exception(DeviceError("keyboard disconnected"))
                    raise
                except Exception as e:
                    f.set_exception(e)
            except OSError:          # unplugged: reconnect on the next loop
                self._close()
                self._set_connected(False)

    def _drain_jobs(self, err):
        while True:
            try:
                _, f = self.q.get_nowait()
            except queue.Empty:
                return
            f.set_exception(err)

    def _live_step(self):
        body = self.frame
        if body is None or body == self.last_sent:
            return
        n = len(p.split(body))
        if time.time() - self.last_at < 1 / fps_for(n):
            return
        self.xfer(body, fast=n > 1)
        self.last_sent, self.last_at = body, time.time()

    def xfer(self, body, fast=False):
        """Send one command, return the reply body (None if no reply in time).
        Drains stale input first. Normal: wait for the echo after each packet. Fast: write all
        packets, wait only for the final reply (less flicker for multi-packet live frames)."""
        d = self.dev
        while d.read(64, 5):
            pass
        pk = p.split(body)
        for i, x in enumerate(pk):
            d.write(x)               # byte 0 (0x43) is the report id, as nzxt_rgb.py does
            if not fast and i < len(pk) - 1:
                self._read_until(lambda got: any(g[1] == p.ECHO for g in got), 0.3)
        got = []
        self._read_until(lambda g: p.reply_body(g) is not None, TIMEOUT, got)
        return p.reply_body(got)

    def _read_until(self, done, timeout, got=None):
        got = [] if got is None else got
        end = time.time() + timeout
        while time.time() < end:
            r = self.dev.read(64, 20)
            if r:
                got.append(bytes(r))
                if done(got):
                    break
        return got

    # ---- helpers used inside jobs ----
    def write(self, body):
        """Settings write: True if the keyboard answered with success."""
        r = self.xfer(body)
        return r is not None and p.write_ok(r)

    def read(self, body, profile):
        """Read command with `01 P data` replies -> data or None (empty)."""
        r = self.xfer(body)
        if r is None:
            raise DeviceError("no reply")
        return p.read_data(r, profile)

    def raw_read(self, body):
        r = self.xfer(body)
        if r is None:
            raise DeviceError("no reply")
        return r

    def read_snap(self, profile):
        return self.read(p.read_snap(profile), profile)

    def wrapped(self, profile, bodies):
        """Remap / reset / key performance writes: CAM resends the snap bytes (as read)
        before and after. Returns True only if every write succeeded."""
        snap = self.read_snap(profile)
        reload = p.snap_reload(snap, profile) if snap else None
        ok = True
        reload and self.write(reload)
        for b in bodies:
            ok = self.write(b) and ok
        reload and self.write(reload)
        return ok

    def read_profile(self, P):
        """Everything we show for one profile, as plain data."""
        out = {"profile": P}
        for zone in ("keys", "perimeter"):
            data = self.read(p.read_lighting(zone, P), P)
            out[zone] = None if data is None else [p.decode_layer(x, zone) | {"hex": x.hex()}
                                                   for x in p.split_layers(data)]
        data = self.read(p.read_reactive(P), P)
        out["reactive"] = None if data is None else p.decode_reactive(data) | {"hex": data.hex()}
        out["polling"] = {v: k for k, v in p.POLLING.items()}.get(self.read(p.read_polling(P), P)[0])
        out["idle"] = self.read(p.read_idle(P), P)[0]
        out["win_lock"] = self.read(p.read_win_lock(P), P)[0]
        out["fn_lock"] = self.read(p.read_fn_lock(P), P)[0]
        out["perf"] = [list(e) for e in p.parse_perf(self.raw_read(p.read_perf(P)))]
        out["perf_info"] = {str(k): {"act": p.actuation_mm(a), "rt": m != 0, "release": p.release_mm(b1) if m else None}
                            for k, b1, _, a, m in out["perf"] if k in p.KEY_BITS}
        snap = self.read_snap(P)
        out["snap"] = p.parse_snap(snap) if snap else []
        out["snap_hex"] = snap.hex() if snap else ""
        remaps = []
        for key, sub, typ in p.parse_remaps(self.read(p.read_remaps(P), P)):
            e = {"key": key, "sub": sub, "type": typ}
            r = self.read(p.read_remap(key, sub, P), P)
            e["read_type"], e["target"] = (r[0], r[1]) if r and len(r) >= 2 else (None, None)
            if sub == 0:
                s = self.read(p.read_second(key, sub, P), P)
                e["second"] = list(s) if s else None
            remaps.append(e)
        out["remaps"] = remaps
        return out

    def read_global(self):
        return {"brightness": {z: self.raw_read(p.read_brightness(z))[0] for z in p.ZONES},
                "serial": self.raw_read(p.read_serial()).hex(),
                "firmware": self.raw_read(p.read_firmware()).hex(" ")}

    def read_active(self):
        r = self.raw_read(p.read_active_profile())
        if not r:
            raise DeviceError("no reply")
        return r[0]
