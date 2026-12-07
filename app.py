"""NZXT Function Elite TKL panel: FastAPI on 127.0.0.1 + tray icon. Run: py -3.13 app.py"""
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import psutil
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

import nzxt_protocol as p
from device import Device, DeviceError
import layout
from layout import DISPLAY, GROUPS, LAYOUT

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
PORT = 8765
SETTINGS = ROOT / "settings.json"
LNK = Path(os.environ.get("APPDATA", ".")) / r"Microsoft\Windows\Start Menu\Programs\Startup\NZXT Panel.lnk"
KEYMAP = json.loads((ROOT / "key_map.json").read_text(encoding="utf-8"))



def already_running():
    """True if another panel answers on our port (a second copy must not grab the keyboard)."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/status", timeout=1) as r:
            return "connected" in json.load(r)
    except Exception:
        return False


if __name__ == "__main__" and already_running():   # before Device() opens the keyboard
    webbrowser.open(f"http://127.0.0.1:{PORT}/")
    sys.exit(0)

dev = Device()
lock = threading.Lock()
cache = {}              # profile -> state dict
glob = {}               # brightness + serial
glob_fail = {"at": 0.0, "msg": ""}   # last failed read_global: do not retry on every request
known = {"active": None}             # last active profile the keyboard reported (read 44)
live = {"name": None, "paused": False, "stop": None}


# ---------- settings ----------
def load():
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except Exception:
        return {"presets": {}, "active_profile": 0}


def save(d):
    tmp = SETTINGS.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
    os.replace(tmp, SETTINGS)


# ---------- helpers ----------
def res(ok, verified=None, message="", details=None):
    r = {"ok": ok, "verified": verified, "message": message}
    if details:
        r["details"] = details
    return r


def fail(e):
    """An exception -> a result the UI can show (never an HTTP 500)."""
    if isinstance(e, DeviceError):
        return res(False, None, str(e))
    if isinstance(e, KeyError):
        return res(False, None, f"bad value: missing or unknown {e}")
    if isinstance(e, (ValueError, TypeError, AttributeError)):
        return res(False, None, f"bad value: {e}")
    return res(False, None, f"{type(e).__name__}: {e}")


def run(fn):
    """Run on the device thread; turn errors into a result the UI can show."""
    try:
        return dev.submit(fn)
    except Exception as e:
        return fail(e)


def post(path):
    """POST endpoint taking a JSON object. The handler may build packets (and so raise
    ValueError); that comes back as {"ok": false, ...}, not as an HTTP 500."""
    def deco(fn):
        async def ep(req: Request):
            try:
                b = await req.json()
                if not isinstance(b, dict):
                    raise ValueError("the request body must be a JSON object")
                return await run_in_threadpool(fn, b)
            except Exception as e:
                return fail(e)
        app.post(path)(ep)
        return fn
    return deco


def done(P, ok, same, details=None):
    cache.pop(P, None)
    if not ok:
        return res(False, None, "keyboard did not confirm the write", details)
    return res(True, bool(same), "verified" if same else "MISMATCH: read-back differs", details)


def hx(b):
    return "none" if b is None else bytes(b).hex(" ")


def active_profile():
    """The keyboard's active profile (read 44). settings.json only if the keyboard cannot say."""
    try:
        a = dev.submit(lambda d: d.read_active(), 10)
        if a in range(4):
            known["active"] = a
            return a
    except Exception:
        pass
    return load().get("active_profile", 0)


def active_in(d):
    """Same, inside a device job."""
    try:
        a = d.read_active()
    except DeviceError:
        a = None
    return a if a in range(4) else load().get("active_profile", 0)


def prof(b):
    P = b.get("profile")
    if P is None:
        P = active_profile()
    if isinstance(P, bool) or not isinstance(P, int) or not 0 <= P <= 3:
        raise ValueError("profile must be 0-3")
    return P


def rel_raw(mm):
    return max(1, min(p.RELEASE_MAX, round(float(mm) / 0.08) - 1))


def cam_pids():
    return [x for x in psutil.process_iter(["name"]) if (x.info["name"] or "").lower() in ("nzxt cam.exe", "cam_helper.exe")]


def status():
    cam = any((x.info["name"] or "").lower() == "nzxt cam.exe" for x in cam_pids())
    return {"connected": dev.connected, "cam": cam, "effect": live["name"], "paused": live["paused"],
            "profile": known["active"] if known["active"] is not None else load().get("active_profile", 0)}


# ---------- reading ----------
def read_state(P):
    st = dev.submit(lambda d: d.read_profile(P), 60)
    cache[P] = st
    return st


def preload():
    """Read the keyboard once it is connected. On an error: say so, then wait longer each time."""
    delay = 2
    while True:
        try:
            if dev.connected and (not glob or any(P not in cache for P in range(4))):
                if not glob:
                    glob.update(dev.submit(lambda d: d.read_global(), 30))
                for P in range(4):
                    if P not in cache:
                        read_state(P)
            delay = 2
        except Exception as e:
            delay = min(delay * 2, 60)
            print(f"keyboard read failed ({type(e).__name__}: {e}); trying again in {delay} s", flush=True)
        time.sleep(delay)


# ---------- effects ----------
def discover():
    out = {}
    for f in sorted((ROOT / "effects").glob("*.py")):
        if f.name.startswith("_"):
            continue
        try:
            spec = importlib.util.spec_from_file_location("fx_" + f.stem, f)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            out[f.stem] = m
        except Exception as e:
            print("effect", f.name, "failed to load:", e)
    return out


def restore_profile(timeout=15):
    """Reload the saved profile (45 P and the locks): live frames are gone, the keys show it again."""
    def back(d):
        P = active_in(d)
        win = d.read(p.read_win_lock(P), P)[0]
        fn = d.read(p.read_fn_lock(P), P)[0]
        for b in p.switch_profile(P, win, fn):
            d.write(b)
    try:
        dev.submit(back, timeout)
    except Exception as e:
        print("could not reload the saved profile:", e, flush=True)


def stop_effect(restore=True, timeout=15):
    if live["stop"]:
        live["stop"].set()
        live["stop"] = None
    was = live["name"]
    live["name"], live["paused"] = None, False
    dev.set_frame(None)
    if was and restore:
        restore_profile(timeout)


def start_effect(name, options):
    stop_effect(restore=False)
    m = discover()[name]
    o = {k: v["default"] for k, v in m.OPTIONS.items()} | (options or {})
    frame = m.effect(list(LAYOUT), o)
    ev = threading.Event()
    live.update(name=name, paused=False, stop=ev)

    def loop():
        t0, failed = time.time(), False
        while not ev.is_set():
            if not live["paused"]:
                try:
                    dev.set_frame(frame(time.time() - t0))
                except Exception as e:
                    print("effect error:", e, flush=True)
                    failed = True
                    break
            time.sleep(1 / 60)
        getattr(frame, "close", lambda: None)()
        if failed and live["stop"] is ev:     # do not leave the keys frozen on the last frame
            stop_effect()
    threading.Thread(target=loop, daemon=True).start()


# ---------- API ----------
app = FastAPI()


@app.middleware("http")
async def guard(req: Request, call_next):
    if req.headers.get("host", "") not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
        return JSONResponse({"error": "bad host"}, 403)
    if req.method != "GET" and req.headers.get("x-panel") != "1":
        return JSONResponse({"error": "missing X-Panel header"}, 403)
    return await call_next(req)


@app.get("/api/status")
def api_status():
    return status()


@app.get("/api/layout")
def api_layout():
    return {"layout": {str(k): v for k, v in LAYOUT.items()}, "names": KEYMAP,
            "polling": sorted(p.POLLING, reverse=True),
            "display": {str(k): v for k, v in DISPLAY.items()},
            "rects": {str(k): v for k, v in layout.rects().items()},
            "ring": {str(k): v for k, v in layout.ring().items()},
            "groups": GROUPS, "bounds": layout.BOUNDS}


@app.get("/api/active")
def api_active():
    try:
        a = dev.submit(lambda d: d.read_active(), 10)
        if a in range(4):
            known["active"] = a
            return {"ok": True, "profile": a}
    except Exception:
        pass
    return {"ok": False, "profile": load().get("active_profile", 0)}


@app.get("/api/state")
def api_state(profile: int | None = None, refresh: bool = False):
    try:
        P = prof({"profile": profile})
        if refresh:
            cache.pop(P, None)
        st = cache.get(P) or read_state(P)
    except Exception as e:
        return fail(e)
    out = {"ok": True, "state": st, "global": glob}
    if not glob:      # serial / brightness may fail on their own: the profile state is still good
        if time.time() - glob_fail["at"] < 30 and glob_fail["msg"]:
            out["error"] = glob_fail["msg"]
        else:
            try:
                glob.update(dev.submit(lambda d: d.read_global(), 30))
            except Exception as e:
                glob_fail.update(at=time.time(), msg=f"could not read brightness / serial / firmware: {e}")
                out["error"] = glob_fail["msg"]
    return out


@post("/api/profile")
def api_profile(b):
    P = prof(b)

    def job(d):
        win = d.read(p.read_win_lock(P), P)[0]
        fn = d.read(p.read_fn_lock(P), P)[0]
        ok = all([d.write(x) for x in p.switch_profile(P, win, fn)])
        a = d.read_active()
        r = done(P, ok, a == P, f"keyboard reports profile {a + 1}" if a in range(4) else f"keyboard reports {a}")
        r["active"] = a
        return r
    r = run(job)
    a = r.get("active")
    if a in range(4):
        known["active"] = a
        s = load()
        s["active_profile"] = a
        save(s)
    return r


@post("/api/lighting")
def api_lighting(b):
    P, zone = prof(b), b["zone"]
    if zone not in p.ZONES:
        raise ValueError(f"unknown zone: {zone!r}")
    layers = [build_layer(x, zone) for x in b.get("layers") or []]
    body = p.lighting(zone, layers, P) if layers else p.lighting_off(zone, P)

    def job(d):
        ok = d.write(body)
        got = d.read(p.read_lighting(zone, P), P)
        same = got == body[2:] if layers else got is None   # off: 02 (empty) is the answer
        return done(P, ok, same, None if same else f"sent {hx(body[2:])}; read {hx(got)}")
    return run(job)


def build_layer(x, zone):
    """A layer spec for p.layer(), or {"raw": hex} = one layer exactly as read from the keyboard."""
    if "mode" not in x and "raw" in x:
        raw = bytes.fromhex(x["raw"])
        if len(p.split_layers(raw)) != 1:
            raise ValueError("raw must be exactly one layer")
        return raw
    return p.layer(x, zone)


@post("/api/brightness")
def api_brightness(b):
    zone, v = b["zone"], int(max(0, min(100, b["value"])))
    body = p.brightness(zone, v)

    def job(d):
        ok = d.write(body)
        got = d.raw_read(p.read_brightness(zone))[0]
        glob.setdefault("brightness", {})[zone] = got
        return done(0, ok, got == v, f"wrote {v}; read {got}")
    return run(job)


@post("/api/reactive")
def api_reactive(b):
    P = prof(b)
    if not b.get("spec"):
        def off(d):
            ok = d.write(p.reactive_off(P))
            return done(P, ok, d.read(p.read_reactive(P), P) is None)   # 02 = empty = off
        return run(off)
    body = p.reactive(b["spec"], P)

    def job(d):
        ok = d.write(body)
        got = d.read(p.read_reactive(P), P)
        same = got == body[2:]
        return done(P, ok, same, None if same else f"sent {hx(body[2:])}; read {hx(got)}")
    return run(job)


@post("/api/perf")
def api_perf(b):
    P = prof(b)
    ents = [(int(e["key"]), bool(e["rt"]), rel_raw(e["release"]) if e["rt"] else 0, p.actuation_raw(float(e["act"])))
            for e in b["entries"]]
    body = p.perf(ents, P)

    def job(d):
        ok = d.wrapped(P, [body])
        got = {e[0]: e for e in p.parse_perf(d.raw_read(p.read_perf(P)))}
        same = all(k in got and got[k][1] == r and got[k][3] == a and got[k][4] == (2 if rt else 0)
                   for k, rt, r, a in ents)
        return done(P, ok, same)
    return run(job)


@post("/api/snap")
def api_snap(b):
    """The keyboard has 3 fixed slots (on/off, key 1, key 2): more than 3 is refused."""
    P = prof(b)
    body = p.snap([tuple(x) for x in b["pairs"]], P)

    def job(d):
        ok = d.write(body)
        got = d.read_snap(P)
        same = got == body[3:]
        return done(P, ok, same, None if same else f"sent {hx(body[3:])}; read {hx(got)}")
    return run(job)


@post("/api/remap")
def api_remap(b):
    P, key, target = prof(b), int(b["key"]), int(b["target"])
    if b.get("dual") and b.get("media"):
        raise ValueError("a media key cannot be a hold function")
    if b.get("dual"):
        body = p.dual(key, target, P)

        def job(d):
            ok = d.wrapped(P, [body])
            s = d.read(p.read_second(key, 0, P), P)
            return done(P, ok, s is not None and list(s)[-1] == target)
    else:
        media = bool(b.get("media"))
        body = p.remap(key, target, P, media)

        def job(d):
            ok = d.wrapped(P, [body])
            r = d.read(p.read_remap(key, 0, P), P)
            return done(P, ok, r is not None and len(r) >= 2 and r[0] == (3 if media else 4) and r[1] == target)
    return run(job)


@post("/api/reset")
def api_reset(b):
    P, key = prof(b), int(b["key"])
    bodies = p.reset_remap(key, P)

    def job(d):
        ok = d.wrapped(P, bodies)
        # Not known yet which one the keyboard does: the key leaves the 53 list, or it stays
        # as type 04 with the key itself as target. Anything else is a mismatch.
        listed = [k for k, _, _ in p.parse_remaps(d.read(p.read_remaps(P), P))]
        same = key not in listed
        if not same:
            r = d.read(p.read_remap(key, 0, P), P)
            same = r is not None and len(r) >= 2 and r[0] == 4 and r[1] == key
        return done(P, ok, same)
    return run(job)


def setting(path, read, build, conv):
    @post(path)
    def ep(b):
        P, v = prof(b), b["value"]
        body = build(v, P)

        def job(d):
            ok = d.write(body)
            return done(P, ok, d.read(read(P), P)[0] == conv(v))
        return run(job)


setting("/api/polling", p.read_polling, p.polling, lambda v: p.POLLING[int(v)])
setting("/api/idle", p.read_idle, lambda v, P: p.idle(v, P), lambda v: max(0, min(255, int(v))))
setting("/api/win", p.read_win_lock, p.win_lock, int)
setting("/api/fn", p.read_fn_lock, p.fn_lock, int)


@post("/api/restore")
def api_restore(b):
    """Static white, brightness 100, NO key binds at all (media binds on End, PgUp, PgDn, Insert,
    Scroll Lock and Pause too), snap pairs off, Win and Fn locks off, rapid trigger off, 8000 Hz.
    Actuation stays as read."""
    P = prof(b)

    def job(d):
        oks = []
        for z in p.ZONES:
            oks.append(d.write(p.brightness(z, 100)))
            oks.append(d.write(p.lighting(z, [p.layer({"mode": "static", "colours": [[255, 255, 255]]}, z)], P)))
        oks.append(d.write(p.snap([], P)))
        oks.append(d.write(p.win_lock(False, P)))
        oks.append(d.write(p.fn_lock(False, P)))
        for key in [k for k, _, _ in p.parse_remaps(d.read(p.read_remaps(P), P))]:
            oks.append(d.wrapped(P, p.reset_remap(key, P)))
        oks.append(d.write(p.polling(8000, P)))
        ents = [(k, False, 0, a) for k, _, _, a, m in p.parse_perf(d.raw_read(p.read_perf(P)))
                if m != 0 and k != p.PADDING and k not in p.UNUSED_PERF_SLOTS]
        ents and oks.append(d.wrapped(P, [p.perf(ents, P)]))
        cache.pop(P, None)
        return res(all(oks), None, "defaults restored" if all(oks) else "some writes were not confirmed")
    return run(job)


@app.get("/api/effects")
def api_effects():
    return {"effects": {k: {"name": m.NAME, "options": m.OPTIONS} for k, m in discover().items()},
            "running": live["name"], "paused": live["paused"]}


@post("/api/effects/start")
def api_fx_start(b):
    try:
        start_effect(b["name"], b.get("options"))
        return res(True, None, f"running {b['name']}")
    except Exception as e:
        stop_effect(restore=False)
        restore_profile()          # the previous effect's last frame must not stay on the keys
        return fail(e)


@app.post("/api/effects/stop")
def api_fx_stop():
    stop_effect()
    return res(True, None, "stopped, profile reloaded")


@app.post("/api/effects/pause")
def api_fx_pause():
    live["paused"] = not live["paused"]
    return res(True, None, "paused" if live["paused"] else "resumed")


@app.post("/api/cam/close")
def api_cam_close():
    n = 0
    for x in cam_pids():
        try:
            x.kill()
            n += 1
        except Exception:
            pass
    return res(True, None, f"closed {n} CAM process(es)")


@app.get("/api/startup")
def api_startup_get():
    return {"enabled": LNK.exists()}


@post("/api/startup")
def api_startup(b):
    on = b["value"]
    if not on:
        LNK.unlink(missing_ok=True)
        return res(True, None, "removed from startup")
    exe = Path(sys.executable)
    exe = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{LNK}');$s.TargetPath='{exe}';"
          f"$s.Arguments='\"{ROOT / 'app.py'}\"';$s.WorkingDirectory='{ROOT}';$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=False, capture_output=True)
    return res(LNK.exists(), None, "added to startup" if LNK.exists() else "could not create shortcut")


@app.get("/api/presets")
def api_presets():
    return load().get("presets", {})


@post("/api/presets")
def api_preset_save(b):
    s = load()
    s.setdefault("presets", {})[str(b["name"])[:40]] = b["data"]
    save(s)
    return res(True, None, "preset saved")


@post("/api/presets/delete")
def api_preset_del(b):
    s = load()
    s.get("presets", {}).pop(b["name"], None)
    save(s)
    return res(True, None, "preset deleted")


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


# ---------- tray ----------
def main():
    import pystray
    from PIL import Image, ImageDraw

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning", log_config=None))
    threading.Thread(target=server.run, daemon=True).start()
    threading.Thread(target=preload, daemon=True).start()

    img = Image.new("RGBA", (64, 64), (24, 24, 32, 255))
    dr = ImageDraw.Draw(img)
    for i, c in enumerate([(160, 0, 255), (0, 200, 255), (255, 60, 120)]):
        dr.rectangle([6 + i * 18, 20, 20 + i * 18, 44], fill=c)

    def open_panel(*_):
        webbrowser.open(f"http://127.0.0.1:{PORT}/")

    def quit_(icon, *_):
        stop_effect(timeout=5)          # reload the saved profile: no frozen live frame
        dev.stop = True
        server.should_exit = True
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("Open panel", open_panel, default=True),
        pystray.MenuItem("Pause live effect", lambda *_: live.update(paused=not live["paused"]),
                         checked=lambda _: live["paused"]),
        pystray.MenuItem("Quit", quit_))
    pystray.Icon("nzxt-panel", img, "NZXT panel", menu).run()


if __name__ == "__main__":
    main()
