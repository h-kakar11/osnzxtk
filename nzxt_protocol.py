"""NZXT Function Elite TKL protocol: pure functions that build and parse bytes. No USB here.

Framing. Every packet is 64 bytes, zero padded:
    43 | LEN | LEFT | BODY (at most 61 body bytes per packet)
    LEN  = 0x80 | body bytes on the first packet, plain body bytes on later packets
    LEFT = packets still to come, counting down to 00 (07 06 ... 00)
Replies use the same framing. Before each real reply the keyboard sends a `43 e5 00 <cmd>`
echo: skip it. A reply body starts with a status byte: 01 OK, 02 empty / not set.
The brightness read (40) and the serial read (03) have no status byte.

PROFILE is the byte after most commands: CAM's onboard profiles 1-4 are bytes 00-03.
CAM's software profile (ff) is live only and is never used here. Live lighting (10) and
brightness (41/40) have no profile byte.

Only the commands in this file exist. Numbers are clamped to their range before they go
into a packet. A key or profile out of range raises ValueError instead, because clamping
it would silently change a different key or profile.
"""
from collections import Counter

VID, PID, INTERFACE = 0x1E71, 0x212B, 1
REPORT, PACKET, CHUNK, ECHO = 0x43, 64, 61, 0xE5
OK, EMPTY = 0x01, 0x02

ALL_KEYS = bytes.fromhex("ffffff5fffdfff7fff6f277608430840")
ALL_PERIMETER = bytes.fromhex("ffffffffff1f") + bytes(10)  # 45 LEDs


def bits_of(mask):
    """Mask bytes -> bit numbers, LSB first (bit N = byte N // 8, bit N % 8)."""
    return [b for b in range(len(mask) * 8) if mask[b // 8] >> (b % 8) & 1]


KEY_BITS = bits_of(ALL_KEYS)            # the 89 keys (same numbers as key_map.json)
PERIMETER_BITS = bits_of(ALL_PERIMETER)  # 45 LEDs
MAX_LAYERS = 10                          # tested: the keyboard uses only the first 10 layers
UNUSED_PERF_SLOTS = {0x1D, 0x2D, 0x54, 0x57}  # in the 75 table, no key: keep exactly as read
PADDING = 0xFF                           # filler entries in the 75 table: keep exactly as read

ZONES = {"keys": 0x00, "perimeter": 0x01}  # brightness zone byte
MODES = {"static": 0x01, "shift": 0x03, "pulse": 0x04, "wave": 0x05, "marquee": 0x0A, "gradient": 0x0B}
SOURCES = {"rainbow": 0x00, "random": 0x01, "colour": 0x02, "list": 0x03, "gradient": 0x04}
DIRECTIONS = ["right", "left", "down", "up", "radial", "radial_in"]
REACTIVE = {"ripple": 0x07, "fade": 0x08, "line": 0x09}
TRIGGERS = {"press": 0x00, "release": 0x03}  # captures: 00 = press (the task text said 02)
POLLING = {8000: 0x00, 4000: 0x01, 2000: 0x02, 1000: 0x03, 500: 0x04, 250: 0x05, 125: 0x06}
COPILOT = 95                            # remap target that is not a physical key
NOT_TARGETS = {0x30, 0x5A}              # Caps Lock and Fn: never a target (Caps may be a source)
NOT_SOURCES = {0x5A}                    # Fn (key 90) is never remapped: never tested in CAM
RT_ON, RT_OFF = 0x02, 0x00              # key performance MODE byte (01 was read once: unknown)
RELEASE_MAX = 0x27                      # 3.20 mm
ACT_MAX = 0x27                          # 4.0 mm
ACT_POINTS = [(0, 0.6), (1, 0.7), (4, 1.0), (0x10, 2.0), (0x1C, 3.0), (0x1D, 3.14), (0x27, 4.0)]  # confirmed
MEDIA = {0x00: "volume up", 0x01: "volume down", 0x02: "play/pause", 0x03: "stop",
         0x04: "mute", 0x05: "next track", 0x06: "previous track"}


# ---- framing ----------------------------------------------------------------------------
def split(body):
    """Command body -> 64-byte packets with the countdown header."""
    chunks = [body[i:i + CHUNK] for i in range(0, len(body), CHUNK)] or [b""]
    if len(chunks) > 0x100:
        raise ValueError("body too long")
    return [bytes([REPORT, (0x80 if i == 0 else 0) | len(c), len(chunks) - 1 - i]) + c + bytes(CHUNK - len(c))
            for i, c in enumerate(chunks)]


def join(packets):
    """The packets of one message -> its body. Raises ValueError if the framing is broken."""
    body = b""
    for i, p in enumerate(packets):
        n = p[1] & 0x7F
        if p[0] != REPORT or bool(p[1] & 0x80) != (i == 0) or n > CHUNK or p[2] != len(packets) - 1 - i:
            raise ValueError(f"bad packet {i} of {len(packets)}: {bytes(p[:4]).hex(' ')}")
        body += bytes(p[3:3 + n])  # bytes after LEN are stale data from earlier replies
    return body


def reply_body(packets):
    """Packets in the order they were read -> body of the first complete reply, or None if
    it is not complete yet. Skips the 43 e5 echoes and stray packets before a first packet."""
    msg = None
    for p in packets:
        if len(p) < 3 or p[0] != REPORT or p[1] == ECHO:
            continue
        if p[1] & 0x80:
            msg = []
        if msg is None:
            continue
        msg.append(p)
        if p[2] == 0:
            return join(msg)
    return None


def write_ok(body):
    """A write's done reply: 01, or 01 P."""
    return bool(body) and body[0] == OK


def read_data(body, profile):
    """`01 P data` -> data, `02 P` (empty / not set) -> None. Anything else raises ValueError."""
    if len(body) >= 2 and body[1] == profile:
        if body[0] == OK:
            return bytes(body[2:])
        if body[0] == EMPTY:
            return None
    raise ValueError(f"unexpected reply: {bytes(body).hex(' ')}")


# ---- values -----------------------------------------------------------------------------
def clamp(v, lo, hi):
    return max(lo, min(hi, int(v)))


def _profile(p):
    if type(p) is not int or p not in range(4):
        raise ValueError(f"profile must be 0-3, not {p!r}")
    return p


def _key(k):
    if type(k) is not int or k not in KEY_BITS:
        raise ValueError(f"not a key: {k!r}")
    return k


def _rgb(c):
    if len(c) != 3:
        raise ValueError(f"a colour needs 3 values: {c!r}")
    return [clamp(v, 0, 255) for v in c]


def mask_of(bits, zone="keys"):
    """Bit numbers -> 16-byte mask. Bits that are not in the zone are dropped."""
    allowed = set(KEY_BITS if zone == "keys" else PERIMETER_BITS)
    m = bytearray(16)
    for b in bits:
        if b in allowed:
            m[b // 8] |= 1 << (b % 8)
    return bytes(m)


def release_mm(raw):
    """Rapid trigger release: mm = 0.08 x (raw + 1), raw 01-27 = 0.16-3.20 mm. Confirmed."""
    return round(0.08 * (raw + 1), 2)


def _lerp(x, pts):
    x = max(pts[0][0], min(pts[-1][0], x))
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)


def actuation_mm(raw):
    """Actuation byte 00-27 -> mm, straight lines between the confirmed points in ACT_POINTS."""
    return round(_lerp(raw, ACT_POINTS), 2)


def actuation_raw(mm):
    """mm (0.6-4.0) -> nearest byte."""
    return clamp(round(_lerp(mm, [(y, x) for x, y in ACT_POINTS])), 0, ACT_MAX)


# ---- lighting ---------------------------------------------------------------------------
def _colours(colours, least=1):
    colours = [_rgb(c) for c in list(colours)[:10]]  # CAM allows at most 10
    if not colours:
        raise ValueError("needs at least one colour")
    while len(colours) < least:
        colours.append(colours[-1])
    return colours


def _stops(colours):
    colours = _colours(colours, least=2)
    n = len(colours)
    return [n] + [v for i, c in enumerate(colours) for v in c + [i * 255 // (n - 1)]]  # CAM rounds down


def source_bytes(kind, colours=()):
    """Colour source: rainbow | random | colour | list (max 10) | gradient (max 10 stops)."""
    if kind in ("rainbow", "random"):
        return [SOURCES[kind]]
    if kind == "colour":
        return [0x02] + _colours(colours)[0]
    if kind == "list":
        cs = _colours(colours)
        return [0x03, len(cs)] + [v for c in cs for v in c]
    if kind == "gradient":
        return [0x04] + _stops(colours)
    raise ValueError(f"unknown colour source: {kind!r}")


def layer(spec, zone="keys"):
    """One lighting layer, MODE | MASK | 00 00 | PARAMS, from a dict:
    mode, bits (default: whole zone), colours, source, speed, direction, size, radial."""
    mode = spec["mode"]
    colours = spec.get("colours") or [[255, 255, 255]]
    speed = clamp(spec.get("speed", 70), 5, 100)
    direction = DIRECTIONS.index(spec.get("direction", "right"))
    if mode == "static":
        params = _colours(colours)[0]
    elif mode == "gradient":
        params = [0x02 if spec.get("radial") else 0x00] + _stops(colours)
    else:
        src = source_bytes(spec.get("source", "rainbow"), colours)
        if mode in ("shift", "pulse"):
            params = [speed] + src
        elif mode == "wave":
            top = 10 if src[0] == 0x02 else 2  # tested: a bigger size turns the keys black
            params = [direction, speed, clamp(spec.get("size") or (10 if top == 10 else 1), 1, top)] + src
        elif mode == "marquee":
            params = [direction, speed] + src
        else:
            raise ValueError(f"unknown mode: {mode!r}")
    bits = spec.get("bits")
    m = (ALL_KEYS if zone == "keys" else ALL_PERIMETER) if bits is None else mask_of(bits, zone)
    return bytes([MODES[mode]]) + m + b"\x00\x00" + bytes(params)


def _source_len(d, i):
    return {0x00: 1, 0x01: 1, 0x02: 4}.get(d[i]) or {0x03: 2 + 3 * d[i + 1], 0x04: 2 + 4 * d[i + 1]}[d[i]]


def _params_len(mode, d, i):
    if mode == 0x01:
        return 3
    if mode == 0x0B:
        return 2 + 4 * d[i + 1]
    skip = {0x03: 1, 0x04: 1, 0x05: 3, 0x0A: 2}[mode]
    return skip + _source_len(d, i + skip)


def split_layers(data):
    """Layer bytes, as written or read -> list of single layers. ValueError if not known."""
    out, i = [], 0
    try:
        while i < len(data):
            n = 19 + _params_len(data[i], data, i + 19)
            if i + n > len(data):
                raise IndexError
            out.append(bytes(data[i:i + n]))
            i += n
    except (IndexError, KeyError):
        raise ValueError(f"unknown layer bytes at {i}: {bytes(data[i:i + 24]).hex(' ')}") from None
    return out


def _decode_source(p):
    kind = {v: k for k, v in SOURCES.items()}[p[0]]
    step = 4 if kind == "gradient" else 3
    if kind == "colour":
        return kind, [list(p[1:4])]
    if kind in ("list", "gradient"):
        return kind, [list(p[2 + step * i:5 + step * i]) for i in range(p[1])]
    return kind, []


def decode_layer(raw, zone="keys"):
    """One raw layer -> the dict layer() takes, plus "raw" (hex) and "exact": True when
    layer() rebuilds the very same bytes. A layer that is not exact is kept as read."""
    spec = {"mode": f"{raw[0]:02x}", "bits": bits_of(raw[1:17]), "raw": raw.hex()}
    try:
        mode = {v: k for k, v in MODES.items()}[raw[0]]
        p = raw[19:]
        spec["mode"] = mode
        if mode == "static":
            spec["colours"] = [list(p[:3])]
        elif mode == "gradient":
            spec["radial"] = p[0] == 0x02
            spec["colours"] = [list(p[2 + 4 * i:5 + 4 * i]) for i in range(p[1])]
        else:
            skip = {"shift": 1, "pulse": 1, "wave": 3, "marquee": 2}[mode]
            if mode in ("wave", "marquee"):
                spec["direction"] = DIRECTIONS[p[0]]
            spec["speed"] = p[skip - 2] if mode == "wave" else p[skip - 1]
            if mode == "wave":
                spec["size"] = p[2]
            spec["source"], spec["colours"] = _decode_source(p[skip:])
        spec["exact"] = layer(spec, zone) == raw
    except (IndexError, KeyError, ValueError):
        spec["exact"] = False
    return spec


def lighting(zone, layers, profile=1):
    """Saved lighting: keys 30 P / perimeter 33 P + 1-10 raw layers (from layer() or as read)."""
    if not 1 <= len(layers) <= MAX_LAYERS:
        raise ValueError(f"1-{MAX_LAYERS} layers, not {len(layers)}")
    for one in layers:
        if len(split_layers(one)) != 1:
            raise ValueError("each layer must be exactly one layer")
    return bytes([{"keys": 0x30, "perimeter": 0x33}[zone], _profile(profile)]) + b"".join(layers)


def lighting_off(zone, profile=1):
    return bytes([{"keys": 0x32, "perimeter": 0x35}[zone], _profile(profile), 0x00])


def read_lighting(zone, profile=1):
    """Reply: 01 P + the layers exactly as written, or 02 P."""
    return bytes([{"keys": 0x31, "perimeter": 0x34}[zone], _profile(profile)])


def reduce_colours(colours, max_layers=MAX_LAYERS):
    """At most max_layers colours: the most used stay, other keys take the nearest kept one."""
    counts = Counter(colours.values())
    if len(counts) <= max_layers:
        return colours
    keep = [c for c, _ in counts.most_common(max_layers)]
    return {b: c if c in keep else min(keep, key=lambda k: sum((x - y) ** 2 for x, y in zip(c, k)))
            for b, c in colours.items()}


def live(colours):
    """Live key colours, not saved, no profile byte: {bit: (r, g, b)} -> 10 + static layers.
    Keys with the same colour share a layer, black keys need none (a key in no layer is
    off), the biggest layers go first, and more than 10 colours merge into the nearest."""
    colours = reduce_colours({b: tuple(_rgb(c)) for b, c in colours.items() if b in KEY_BITS})
    groups = {}
    for b, c in colours.items():
        if c != (0, 0, 0):
            groups.setdefault(c, []).append(b)
    layers = sorted(groups.items(), key=lambda kv: -len(kv[1])) or [((0, 0, 0), [])]
    return b"\x10" + b"".join(b"\x01" + mask_of(bits) + b"\x00\x00" + bytes(c) for c, bits in layers)


def brightness(zone, value):
    return bytes([0x41, ZONES[zone], clamp(value, 0, 100)])


def read_brightness(zone):
    """Reply body: just the value (no status byte)."""
    return bytes([0x40, ZONES[zone]])


# ---- reactive ---------------------------------------------------------------------------
def reactive(spec, profile=1):
    """37 P KIND MASK 00 00 speed trigger [size] source. Fade has no size byte."""
    kind = spec["kind"]
    params = [clamp(spec.get("speed", 70), 5, 100), TRIGGERS[spec.get("trigger", "press")]]
    if kind != "fade":
        params.append(clamp(spec.get("size") or (3 if kind == "ripple" else 1), 1, 10))
    params += source_bytes(spec.get("source", "rainbow"), spec.get("colours") or [[255, 255, 255]])
    bits = spec.get("bits")
    m = ALL_KEYS if bits is None else mask_of(bits)
    return bytes([0x37, _profile(profile), REACTIVE[kind]]) + m + b"\x00\x00" + bytes(params)


def decode_reactive(data):
    """Read data (after 01 P) -> the dict reactive() takes, plus "exact"."""
    spec = {"kind": f"{data[0]:02x}", "raw": data.hex()}
    try:
        kind = {v: k for k, v in REACTIVE.items()}[data[0]]
        p = data[19:]
        spec.update(kind=kind, bits=bits_of(data[1:17]), speed=p[0],
                    trigger={v: k for k, v in TRIGGERS.items()}[p[1]])
        if kind != "fade":
            spec["size"] = p[2]
        spec["source"], spec["colours"] = _decode_source(p[2 if kind == "fade" else 3:])
        spec["exact"] = reactive(spec, 0)[2:] == data
    except (IndexError, KeyError, ValueError):
        spec["exact"] = False
    return spec


def reactive_off(profile=1):
    return bytes([0x39, _profile(profile), 0x00])


def read_reactive(profile=1):
    return bytes([0x38, _profile(profile)])


# ---- settings ---------------------------------------------------------------------------
def polling(hz, profile=1):
    if hz not in POLLING:
        raise ValueError(f"polling rate must be one of {sorted(POLLING)}")
    return bytes([0x5D, _profile(profile), POLLING[hz]])


def read_polling(profile=1):
    return bytes([0x5C, _profile(profile)])


def win_lock(on, profile=1):
    """Disable the Win key and Alt+Tab."""
    return bytes([0x55, _profile(profile), 1 if on else 0])


def read_win_lock(profile=1):
    return bytes([0x54, _profile(profile)])


def fn_lock(on, profile=1):
    """Disable the Fn key."""
    return bytes([0x57, _profile(profile), 1 if on else 0])


def read_fn_lock(profile=1):
    return bytes([0x56, _profile(profile)])


def switch_profile(profile, win, fn):
    """Make an onboard profile active, as CAM does: 45 P, then that profile's current Win
    lock and Fn lock again. Read it back with read_active_profile() (body 44)."""
    return [bytes([0x45, _profile(profile)]), win_lock(win, profile), fn_lock(fn, profile)]


def read_serial():
    """Body 03 (CAM's packet is 43 81 00 03: 81 00 is the packet header). Reply body: 16 bytes,
    the serial number (no status byte). Read only."""
    return bytes([0x03])


def read_firmware():
    """Body 01 (packet 43 81 00 01). Reply body: raw version bytes, shown as hex. Read only."""
    return bytes([0x01])


def read_active_profile():
    """Body 44 (packet 43 81 00 44). Reply body: the active profile byte 00-03."""
    return bytes([0x44])


def read_idle(profile=1):
    """5a P. Reply 01 P MINUTES."""
    return bytes([0x5A, _profile(profile)])


def idle(minutes, profile=1):
    """5b P MINUTES: dim after this many idle minutes, 0 = off. Clamped 0-255."""
    return bytes([0x5B, _profile(profile), max(0, min(255, int(minutes)))])


# ---- snap override ----------------------------------------------------------------------
def snap(pairs, profile=1):
    """88 01 P 03 + 3 slots of [01 00 00 KEY1 KEY2]; an off slot is 5 zero bytes.
    pairs: up to 3 (on, key1, key2); missing slots are off."""
    if len(pairs) > 3:
        raise ValueError(f"the keyboard has 3 snap slots, not {len(pairs)}")
    body = bytearray([0x88, 0x01, _profile(profile), 0x03])
    for i in range(3):
        on, k1, k2 = pairs[i] if i < len(pairs) else (0, 0, 0)
        if on and _key(k1) == _key(k2):
            raise ValueError("a snap pair needs two different keys")
        body += bytes([1, 0, 0, k1, k2]) if on else bytes(5)
    return bytes(body)


def snap_reload(data, profile=1):
    """The 88 write rebuilt from what `88 02 P` read (data after 01 P), byte for byte.
    CAM sends it before and after every remap, reset and key performance write."""
    if len(data) != 16 or data[0] != 0x03:
        raise ValueError(f"unexpected snap data: {data.hex(' ')}")
    return bytes([0x88, 0x01, _profile(profile)]) + data


def parse_snap(data):
    """Data after 01 P -> 3 (on, key1, key2) slots."""
    if len(data) != 16 or data[0] != 0x03:
        raise ValueError(f"unexpected snap data: {data.hex(' ')}")
    return [(data[1 + 5 * i], data[4 + 5 * i], data[5 + 5 * i]) for i in range(3)]


def read_snap(profile=1):
    return bytes([0x88, 0x02, _profile(profile)])


# ---- remap ------------------------------------------------------------------------------
def _target(target, media):
    if media:
        if target not in MEDIA:
            raise ValueError(f"not a media target: {target!r}")
        return 0x03
    if target in NOT_TARGETS or (target not in KEY_BITS and target != COPILOT):
        raise ValueError(f"not a remap target: {target!r}")
    return 0x04


def _source(key):
    if _key(key) in NOT_SOURCES:
        raise ValueError(f"key {key} (Fn) cannot be remapped")
    return key


def remap(key, target, profile=1, media=False):
    """50 P KEY 00 TYPE TARGET. TYPE 04: KEY acts as the key TARGET (or Copilot 95).
    TYPE 03 (media=True): 00 00 vol up, 01 vol down, 02 play/pause, 03 stop, 04 mute, 05 next, 06 previous."""
    return bytes([0x50, _profile(profile), _source(key), 0x00, _target(target, media), target])


def dual(key, target, profile=1):
    """Dual function (on hold): 96 P KEY 00 04 TARGET. Read it with `97`, reset with `98`."""
    return bytes([0x96, _profile(profile), _source(key), 0x00, _target(target, False), target])


def reset_remap(key, profile=1):
    """Two commands, always both, as CAM sends them: 52 P KEY 00 00, then 98 P KEY 00 00."""
    p, k = _profile(profile), _key(key)
    return [bytes([0x52, p, k, 0x00, 0x00]), bytes([0x98, p, k, 0x00, 0x00])]


def read_remaps(profile=1):
    """Reply: 01 P + 3 bytes per remapped key (KEY SUB TYPE), or 02 P if none."""
    return bytes([0x53, _profile(profile)])


def parse_remaps(data):
    if data is None:
        return []
    if len(data) % 3:
        raise ValueError(f"unexpected remap list: {data.hex(' ')}")
    return [tuple(data[i:i + 3]) for i in range(0, len(data), 3)]


def read_remap(key, sub=0, profile=1):
    """One remap: reply 01 P TYPE TARGET (TYPE 04 key, 03 media). KEY and SUB as listed by 53."""
    return bytes([0x51, _profile(profile), clamp(key, 0, 0xFF), clamp(sub, 0, 0xFF)])


def read_second(key, sub=0, profile=1):
    """The 2nd function of a key: reply 01 P TYPE TARGET, or 02 P if none."""
    return bytes([0x97, _profile(profile), clamp(key, 0, 0xFF), clamp(sub, 0, 0xFF)])


# ---- key performance --------------------------------------------------------------------
def read_perf(profile=1):
    """Reply (several packets): 01 COUNT + COUNT x [KEY B1 B2 ACT MODE]. No profile byte."""
    return bytes([0x75, 0x21, _profile(profile)])


def parse_perf(body):
    """Reply body -> list of (key, b1, b2, act, mode) in the keyboard's order."""
    if len(body) < 2 or body[0] != OK or len(body) < 2 + 5 * body[1]:
        raise ValueError(f"unexpected key performance reply: {bytes(body[:8]).hex(' ')}")
    return [tuple(body[2 + 5 * i:7 + 5 * i]) for i in range(body[1])]


def perf(entries, profile=1):
    """75 20 P COUNT + COUNT x [KEY RELEASE 00 ACT MODE]. Send only the keys that changed.
    entries: (key, rapid_trigger, release, actuation byte; see actuation_raw). Rapid trigger
    on writes the release (01-27) and MODE 02; off writes release 00 and MODE 00. Real keys
    only: unused slots and padding entries are never written."""
    if not 1 <= len(entries) <= 208:
        raise ValueError("1-208 entries")
    body = bytearray([0x75, 0x20, _profile(profile), len(entries)])
    for key, rt, release, act in entries:
        body += bytes([_key(key), clamp(release, 1, RELEASE_MAX) if rt else 0, 0,
                       clamp(act, 0, ACT_MAX), RT_ON if rt else RT_OFF])
    return bytes(body)
