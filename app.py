"""NZXT Function Elite TKL panel: FastAPI on 127.0.0.1 + tray icon. Run: py -3.13 app.py"""
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import psutil
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import nzxt_protocol as p
from device import Device, DeviceError
from layout import LAYOUT

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
PORT = 8765
SETTINGS = ROOT / "settings.json"
LNK = Path(os.environ.get("APPDATA", ".")) / r"Microsoft\Windows\Start Menu\Programs\Startup\NZXT Panel.lnk"
KEYMAP = json.loads((ROOT / "key_map.json").read_text(encoding="utf-8"))

dev = Device()
lock = threading.Lock()
cache = {}              # profile -> state dict
glob = {}               # brightness + serial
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
def res(ok, verified=None, message=""):
    return {"ok": ok, "verified": verified, "message": message}


def run(fn):
    """Run on the device thread; turn errors into a result the UI can show."""
    try:
        return dev.submit(fn)
    except DeviceError as e:
        return res(False, None, str(e))
    except (ValueError, KeyError, TypeError) as e:
        return res(False, None, f"bad value: {e}")
    except Exception as e:
        return res(False, None, f"{type(e).__name__}: {e}")


def done(P, ok, same):
    cache.pop(P, None)
    if not ok:
        return res(False, None, "keyboard did not confirm the write")
    return res(True, bool(same), "verified" if same else "MISMATCH: read-back differs")


def prof(b):
    P = b.get("profile", load().get("active_profile", 0))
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
            "profile": load().get("active_profile", 0)}


# ---------- reading ----------
def read_state(P):
    st = dev.submit(lambda d: d.read_profile(P), 60)
    cache[P] = st
    return st


def preload():
    while True:
        try:
            if dev.connected and not glob:
                glob.update(dev.submit(lambda d: d.read_global(), 30))
                for P in range(4):
                    read_state(P)
        except Exception:
            pass
        time.sleep(2)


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


def stop_effect(restore=True):
    if live["stop"]:
        live["stop"].set()
        live["stop"] = None
    was = live["name"]
    live["name"], live["paused"] = None, False
    dev.set_frame(None)
    if was and restore:
        def back(d):
            P = load().get("active_profile", 0)
            win = d.read(p.read_win_lock(P), P)[0]
            fn = d.read(p.read_fn_lock(P), P)[0]
            for b in p.switch_profile(P, win, fn):
                d.write(b)
        try:
            dev.submit(back)
        except Exception:
            pass


def start_effect(name, options):
    stop_effect(restore=False)
    m = discover()[name]
    o = {k: v["default"] for k, v in m.OPTIONS.items()} | (options or {})
    frame = m.effect(list(LAYOUT), o)
    ev = threading.Event()
    live.update(name=name, paused=False, stop=ev)

    def loop():
        t0 = time.time()
        while not ev.is_set():
            if not live["paused"]:
                try:
                    dev.set_frame(frame(time.time() - t0))
                except Exception as e:
                    print("effect error:", e)
                    break
            time.sleep(1 / 60)
        getattr(frame, "close", lambda: None)()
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
            "polling": sorted(p.POLLING, reverse=True)}


@app.get("/api/active")
def api_active():
    try:
        a = dev.submit(lambda d: d.read_active(), 10)
        if a in range(4):
            return {"ok": True, "profile": a}
    except Exception:
        pass
    return {"ok": False, "profile": load().get("active_profile", 0)}


@app.get("/api/state")
def api_state(profile: int = 0, refresh: bool = False):
    P = prof({"profile": profile})
    if refresh:
        cache.pop(P, None)
    try:
        st = cache.get(P) or read_state(P)
        if not glob:
            glob.update(dev.submit(lambda d: d.read_global(), 30))
        return {"ok": True, "state": st, "global": glob}
    except Exception as e:
        return res(False, None, str(e))


@app.post("/api/profile")
async def api_profile(req: Request):
    P = prof(await req.json())

    def job(d):
        win = d.read(p.read_win_lock(P), P)[0]
        fn = d.read(p.read_fn_lock(P), P)[0]
        ok = all([d.write(b) for b in p.switch_profile(P, win, fn)])
        return res(ok, None, f"active profile {P + 1}" if ok else "switch failed")
    r = run(job)
    if r["ok"]:
        s = load()
        s["active_profile"] = P
        save(s)
    return r


@app.post("/api/lighting")
async def api_lighting(req: Request):
    b = await req.json()
    P, zone = prof(b), b["zone"]
    layers = b.get("layers") or []
    body = p.lighting(zone, [p.layer(x, zone) for x in layers], P) if layers else p.lighting_off(zone, P)

    def job(d):
        ok = d.write(body)
        if not layers:
            return done(P, ok, True)
        got = d.read(p.read_lighting(zone, P), P)
        return done(P, ok, got == body[2:])
    return run(job)


@app.post("/api/brightness")
async def api_brightness(req: Request):
    b = await req.json()
    zone, v = b["zone"], int(max(0, min(100, b["value"])))

    def job(d):
        ok = d.write(p.brightness(zone, v))
        got = d.raw_read(p.read_brightness(zone))[0]
        glob.setdefault("brightness", {})[zone] = got
        return done(0, ok, got == v)
    return run(job)


@app.post("/api/reactive")
async def api_reactive(req: Request):
    b = await req.json()
    P = prof(b)
    if not b.get("spec"):
        return run(lambda d: done(P, d.write(p.reactive_off(P)), True))
    body = p.reactive(b["spec"], P)

    def job(d):
        ok = d.write(body)
        return done(P, ok, d.read(p.read_reactive(P), P) == body[2:])
    return run(job)


@app.post("/api/perf")
async def api_perf(req: Request):
    b = await req.json()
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


@app.post("/api/snap")
async def api_snap(req: Request):
    b = await req.json()
    P = prof(b)
    body = p.snap([tuple(x) for x in b["pairs"]], P)

    def job(d):
        ok = d.write(body)
        return done(P, ok, d.read_snap(P) == body[3:])
    return run(job)


@app.post("/api/remap")
async def api_remap(req: Request):
    b = await req.json()
    P, key, target = prof(b), int(b["key"]), int(b["target"])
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


@app.post("/api/reset")
async def api_reset(req: Request):
    b = await req.json()
    P, key = prof(b), int(b["key"])
    bodies = p.reset_remap(key, P)

    def job(d):
        ok = d.wrapped(P, bodies)
        gone = key not in [k for k, _, _ in p.parse_remaps(d.read(p.read_remaps(P), P))]
        return done(P, ok, gone)
    return run(job)


def setting(read, build, conv):
    async def ep(req: Request):
        b = await req.json()
        P, v = prof(b), b["value"]
        body = build(v, P)

        def job(d):
            ok = d.write(body)
            return done(P, ok, d.read(read(P), P)[0] == conv(v))
        return run(job)
    return ep


app.post("/api/polling")(setting(p.read_polling, p.polling, lambda v: p.POLLING[int(v)]))
app.post("/api/idle")(setting(p.read_idle, lambda v, P: p.idle(v, P), lambda v: max(0, min(255, int(v)))))
app.post("/api/win")(setting(p.read_win_lock, p.win_lock, int))
app.post("/api/fn")(setting(p.read_fn_lock, p.fn_lock, int))


@app.post("/api/restore")
async def api_restore(req: Request):
    """Static white, brightness 100, no remaps, rapid trigger off, 8000 Hz. Actuation stays as read."""
    P = prof(await req.json())

    def job(d):
        oks = []
        for z in p.ZONES:
            oks.append(d.write(p.brightness(z, 100)))
            oks.append(d.write(p.lighting(z, [p.layer({"mode": "static", "colours": [[255, 255, 255]]}, z)], P)))
        for key in [k for k, _, _ in p.parse_remaps(d.read(p.read_remaps(P), P) or b"")]:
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


@app.post("/api/effects/start")
async def api_fx_start(req: Request):
    b = await req.json()
    try:
        start_effect(b["name"], b.get("options"))
        return res(True, None, f"running {b['name']}")
    except Exception as e:
        stop_effect(restore=False)
        return res(False, None, f"{type(e).__name__}: {e}")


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


@app.post("/api/startup")
async def api_startup(req: Request):
    on = (await req.json())["value"]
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


@app.post("/api/presets")
async def api_preset_save(req: Request):
    b = await req.json()
    s = load()
    s.setdefault("presets", {})[str(b["name"])[:40]] = b["data"]
    save(s)
    return res(True, None, "preset saved")


@app.post("/api/presets/delete")
async def api_preset_del(req: Request):
    s = load()
    s.get("presets", {}).pop((await req.json())["name"], None)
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

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    threading.Thread(target=preload, daemon=True).start()

    img = Image.new("RGBA", (64, 64), (24, 24, 32, 255))
    dr = ImageDraw.Draw(img)
    for i, c in enumerate([(160, 0, 255), (0, 200, 255), (255, 60, 120)]):
        dr.rectangle([6 + i * 18, 20, 20 + i * 18, 44], fill=c)

    def open_panel(*_):
        webbrowser.open(f"http://127.0.0.1:{PORT}/")

    def quit_(icon, *_):
        stop_effect(restore=False)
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
