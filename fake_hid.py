"""A fake `hid` module with a simulated NZXT keyboard behind it, for tests and for running the
panel without hardware. It answers like the real one: a `43 e5 00 <cmd>` echo after every
packet, then the reply framed as `43 <0x80|len> <countdown> <body>`.

    writes reply `01` or `01 P`; reads reply `01 P <data>`, or `02 P` when empty;
    brightness, active profile, serial and firmware reply raw bytes (no status).

Usage:  import fake_hid; kb = fake_hid.install()   # before importing device / app
"""
import collections
import sys
import threading
import time
import types

import nzxt_protocol as p

SERIAL = bytes(range(0x30, 0x40))
FIRMWARE = bytes([1, 2, 3, 4])


def blank_profile():
    perf = {k: [k, 0, 0, 4, 0] for k in p.KEY_BITS}
    for k in p.UNUSED_PERF_SLOTS:
        perf[k] = [k, 0, 0, 0, 0]
    perf[p.PADDING] = [p.PADDING, 0, 0, 0, 0]
    return {"keys": None, "perimeter": None, "reactive": None, "polling": 0, "idle": 0, "win": 0, "fn": 0,
            "snap": bytes([3]) + bytes(15), "remaps": {}, "seconds": {}, "perf": perf}


class Keyboard:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.profiles = [blank_profile() for _ in range(4)]
        self.profiles[0]["keys"] = p.layer({"mode": "static", "colours": [[255, 255, 255]]})
        self.profiles[0]["perimeter"] = p.layer({"mode": "static", "colours": [[0, 0, 255]]}, "perimeter")
        self.active = 0
        self.bright = {0: 100, 1: 100}
        self.live = None
        self.unplugged = False
        self.reset_style = "remove"     # "remove": key leaves the 53 list | "self": 04 target=key | "ignore"
        self.ignore_off = False         # the keyboard ignores "off" writes
        self.ignore_switch = False      # the keyboard ignores 45 P
        self.mute_global = False        # no reply to the serial / firmware reads
        self.log = []                   # every command body received
        self.packets = []
        self.out = collections.deque()

    # ---- the wire ----
    def write(self, data):
        if self.unplugged:
            raise OSError("unplugged")
        with self.lock:
            pk = bytes(data)
            self.out.append(bytes([0x43, 0xE5, 0x00, pk[3]]).ljust(64, b"\0"))      # echo after every packet
            self.packets.append(pk)
            if pk[2] != 0:
                return len(pk)
            body = p.join(self.packets)
            self.packets = []
            self.log.append(body)
            r = self.handle(body)
            if r is not None:
                self.out.extend(p.split(r))
            return len(pk)

    def read(self):
        if self.unplugged:
            raise OSError("unplugged")
        with self.lock:
            if self.out:
                return list(self.out.popleft())
        return []

    # ---- commands ----
    def handle(self, b):
        c = b[0]
        if len(b) == 1:                                                 # raw reads, no status byte
            if c == 0x03:
                return None if self.mute_global else SERIAL
            if c == 0x01:
                return None if self.mute_global else FIRMWARE
            if c == 0x44:
                return bytes([self.active])
            return None
        if c == 0x40:
            return bytes([self.bright[b[1]]])
        if c == 0x41:
            self.bright[b[1]] = b[2]
            return b"\x01"
        if c == 0x10:
            self.live = b[1:]
            return b"\x01"
        if c == 0x75:
            return self.perf(b)
        P = b[1] if c != 0x88 else b[2]
        pr = self.profiles[P] if P < 4 else None
        ok, empty = bytes([1, P]), bytes([2, P])
        if c == 0x45:
            if not self.ignore_switch:
                self.active = P
            return ok
        if c in (0x30, 0x33):
            pr["keys" if c == 0x30 else "perimeter"] = b[2:]
            return ok
        if c in (0x31, 0x34):
            v = pr["keys" if c == 0x31 else "perimeter"]
            return empty if v is None else ok + v
        if c in (0x32, 0x35):
            if not self.ignore_off:
                pr["keys" if c == 0x32 else "perimeter"] = None
            return ok
        if c == 0x37:
            pr["reactive"] = b[2:]
            return ok
        if c == 0x38:
            return empty if pr["reactive"] is None else ok + pr["reactive"]
        if c == 0x39:
            if not self.ignore_off:
                pr["reactive"] = None
            return ok
        for w, r, key in ((0x5D, 0x5C, "polling"), (0x5B, 0x5A, "idle"), (0x55, 0x54, "win"), (0x57, 0x56, "fn")):
            if c == w:
                pr[key] = b[2]
                return ok
            if c == r:
                return ok + bytes([pr[key]])
        if c == 0x88:
            if b[1] == 1:
                pr["snap"] = bytes(b[3:])
                return ok
            return ok + pr["snap"]
        if c == 0x50:
            pr["remaps"][b[2]] = (b[4], b[5])
            return ok
        if c == 0x96:
            pr["seconds"][b[2]] = (b[4], b[5])
            return ok
        if c == 0x52:
            if self.reset_style == "remove":
                pr["remaps"].pop(b[2], None)
            elif self.reset_style == "self":
                pr["remaps"][b[2]] = (4, b[2])
            return ok
        if c == 0x98:
            pr["seconds"].pop(b[2], None)
            return ok
        if c == 0x53:
            if not pr["remaps"]:
                return empty
            return ok + b"".join(bytes([k, 0, t]) for k, (t, _) in pr["remaps"].items())
        if c == 0x51:
            r = pr["remaps"].get(b[2])
            return empty if r is None else ok + bytes(r)
        if c == 0x97:
            r = pr["seconds"].get(b[2])
            return empty if r is None else ok + bytes(r)
        return None

    def perf(self, b):
        P = b[2]
        table = self.profiles[P]["perf"]
        if b[1] == 0x21:
            return bytes([1, len(table)]) + b"".join(bytes(e) for e in table.values())
        for i in range(b[3]):
            k, rel, _, act, mode = b[4 + 5 * i:9 + 5 * i]
            table[k] = [k, rel, 0, act, mode]
        return bytes([1, P])


KB = Keyboard()


class _Device:
    def open_path(self, path):
        if KB.unplugged:
            raise OSError("unplugged")

    def write(self, data):
        return KB.write(data)

    def read(self, n, timeout_ms=0):
        r = KB.read()
        if not r:
            time.sleep(min(timeout_ms, 2) / 1000)
        return r

    def close(self):
        pass


def install():
    """Put the fake `hid` module in sys.modules (once) and return the keyboard."""
    m = types.ModuleType("hid")
    m.enumerate = lambda vid=0, pid=0: [] if KB.unplugged else [{"interface_number": p.INTERFACE, "path": b"fake"}]
    m.device = _Device
    sys.modules["hid"] = m
    return KB
