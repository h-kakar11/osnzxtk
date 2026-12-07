"""API tests against the simulated keyboard in fake_hid (no real device is touched)."""
import tempfile
import time
import unittest
from pathlib import Path

import fake_hid

KB = fake_hid.install()

from fastapi.testclient import TestClient  # noqa: E402

import app  # noqa: E402
import nzxt_protocol as p  # noqa: E402
from device import DeviceError  # noqa: E402

app.SETTINGS = Path(tempfile.mkdtemp()) / "settings.json"
client = TestClient(app.app, base_url="http://127.0.0.1:8765")
H = {"X-Panel": "1"}


def post(path, body):
    r = client.post("/api/" + path, json=body, headers=H)
    assert r.status_code == 200, (path, r.status_code, r.text)     # never an HTTP 500
    return r.json()


def sent(*first):
    """Command bodies the keyboard received that start with these bytes."""
    n = bytes(first)
    return [b for b in KB.log if b[:len(n)] == n]


class Base(unittest.TestCase):
    def setUp(self):
        KB.reset()
        app.cache.clear()
        app.glob.clear()
        app.glob_fail.update(at=0.0, msg="")
        app.known["active"] = None
        app.live.update(name=None, paused=False, stop=None)
        deadline = time.time() + 5          # let the device thread connect
        while not app.dev.connected and time.time() < deadline:
            time.sleep(0.01)
        self.assertTrue(app.dev.connected)


class Snap(Base):
    def test_three_slots_only(self):
        r = post("snap", {"profile": 0, "pairs": [[1, 49, 51], [1, 34, 36], [0, 0, 0], [1, 17, 18]]})
        self.assertFalse(r["ok"])
        self.assertEqual(sent(0x88, 0x01), [])                  # nothing was written
        with self.assertRaises(ValueError):
            p.snap([(1, 49, 51)] * 4)

    def test_three_slots_verified(self):
        r = post("snap", {"profile": 0, "pairs": [[1, 49, 51], [0, 0, 0], [1, 34, 36]]})
        self.assertTrue(r["ok"] and r["verified"], r)
        self.assertEqual(p.parse_snap(KB.profiles[0]["snap"]), [(1, 49, 51), (0, 0, 0), (1, 34, 36)])


class Remap(Base):
    def test_dual_media_rejected(self):
        r = post("remap", {"profile": 0, "key": 33, "target": 4, "media": True, "dual": True})
        self.assertFalse(r["ok"])
        self.assertEqual(sent(0x96), [])                        # no "mute" -> F4 write

    def test_media_and_dual_still_work(self):
        self.assertTrue(post("remap", {"profile": 0, "key": 33, "target": 4, "media": True})["verified"])
        self.assertTrue(post("remap", {"profile": 0, "key": 34, "target": 49, "dual": True})["verified"])

    def test_fn_blocked(self):
        for body in ({"key": 90, "target": 49}, {"key": 49, "target": 90}, {"key": 90, "target": 49, "dual": True}):
            self.assertFalse(post("remap", {"profile": 0, **body})["ok"], body)
        self.assertEqual(sent(0x50) + sent(0x96), [])


class ActiveProfile(Base):
    def test_default_is_the_keyboards_value(self):
        KB.active = 2                                           # settings.json says 0
        r = post("lighting", {"zone": "keys", "layers": [{"mode": "static", "colours": [[1, 2, 3]]}]})
        self.assertTrue(r["verified"], r)
        self.assertEqual(sent(0x30)[0][1], 2)

    def test_profile_switch_reads_back(self):
        r = post("profile", {"profile": 3})
        self.assertTrue(r["ok"] and r["verified"], r)
        self.assertEqual(KB.active, 3)
        self.assertEqual(client.get("/api/active").json(), {"ok": True, "profile": 3})

    def test_profile_switch_mismatch(self):
        KB.ignore_switch = True
        r = post("profile", {"profile": 3})
        self.assertTrue(r["ok"])
        self.assertIs(r["verified"], False)
        self.assertIn("MISMATCH", r["message"])

    def test_stop_effect_reloads_the_keyboards_profile(self):
        KB.active = 2
        app.live["name"] = "x"
        app.stop_effect()
        self.assertEqual(sent(0x45)[-1], bytes([0x45, 2]))
        self.assertEqual(sent(0x55)[-1][1], 2)


class Lighting(Base):
    def odd_layer(self):
        raw = bytearray(p.layer({"mode": "wave", "source": "rainbow"}))
        raw[21] = 5                                             # size 5: layer() would clamp it to 2
        raw = bytes(raw)
        self.assertFalse(p.decode_layer(raw)["exact"])
        self.assertEqual(len(p.split_layers(raw)), 1)
        return raw

    def test_kept_layer_is_returned_and_sent_back_unchanged(self):
        raw = self.odd_layer()
        KB.profiles[0]["keys"] = raw
        st = client.get("/api/state?profile=0").json()["state"]
        lay = st["keys"][0]
        self.assertFalse(lay["exact"])
        self.assertEqual(lay["hex"], raw.hex())
        r = post("lighting", {"profile": 0, "zone": "keys", "layers": [{"raw": lay["hex"]}]})
        self.assertTrue(r["ok"] and r["verified"], r)
        self.assertEqual(KB.profiles[0]["keys"], raw)

    def test_raw_next_to_a_new_layer(self):
        raw = self.odd_layer()
        r = post("lighting", {"profile": 0, "zone": "keys",
                              "layers": [{"raw": raw.hex()}, {"mode": "static", "colours": [[1, 2, 3]]}]})
        self.assertTrue(r["verified"], r)
        self.assertEqual(len(p.split_layers(KB.profiles[0]["keys"])), 2)

    def test_raw_must_be_exactly_one_layer(self):
        one = p.layer({"mode": "static", "colours": [[1, 2, 3]]})
        for raw in (one + one, "", "zz", one.hex()[:-2]):
            r = post("lighting", {"profile": 0, "zone": "keys", "layers": [{"raw": raw if isinstance(raw, str) else raw.hex()}]})
            self.assertFalse(r["ok"], raw)
        self.assertEqual(sent(0x30), [])


class BadInput(Base):
    def test_no_http_500(self):
        cases = [("lighting", {"profile": 0, "zone": "keys", "layers": [{"mode": "nope"}]}),
                 ("lighting", {"profile": 0, "zone": "sides", "layers": []}),
                 ("lighting", {"profile": 0}),
                 ("lighting", {"profile": 9, "zone": "keys", "layers": []}),
                 ("lighting", {"profile": 0, "zone": "keys", "layers": [{"mode": "static", "colours": [[1, 2]]}]}),
                 ("lighting", {"profile": 0, "zone": "keys", "layers": [5]}),
                 ("reactive", {"profile": 0, "spec": {"kind": "boom"}}),
                 ("perf", {"profile": 0, "entries": [{"key": 29, "rt": False, "release": 1, "act": 1}]}),
                 ("perf", {"profile": 0, "entries": []}),
                 ("snap", {"profile": 0, "pairs": [[1, 5, 5]]}),
                 ("snap", {"profile": 0, "pairs": [[1, 5]]}),
                 ("remap", {"profile": 0, "key": 33, "target": 300}),
                 ("polling", {"profile": 0, "value": 3}),
                 ("brightness", {"zone": "keys", "value": "x"}),
                 ("idle", {"profile": 0})]
        for path, body in cases:
            r = post(path, body)
            self.assertIs(r["ok"], False, (path, body, r))
            self.assertTrue(r["message"])
        r = client.post("/api/lighting", content="not json", headers=H)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["ok"])
        self.assertEqual(KB.log, [])                            # nothing reached the keyboard

    def test_disconnect_during_a_job_fails_fast(self):
        def job(d):
            raise OSError("unplugged")
        t = time.time()
        with self.assertRaises(DeviceError) as e:
            app.dev.submit(job)
        self.assertLess(time.time() - t, 2)
        self.assertIn("disconnected", str(e.exception))


class OffWrites(Base):
    def test_zone_off_is_read_back(self):
        r = post("lighting", {"profile": 0, "zone": "keys", "layers": []})
        self.assertTrue(r["ok"] and r["verified"], r)
        self.assertIsNone(KB.profiles[0]["keys"])
        self.assertTrue(sent(0x31))                              # it did read

    def test_zone_off_ignored_by_the_keyboard(self):
        KB.ignore_off = True
        r = post("lighting", {"profile": 0, "zone": "keys", "layers": []})
        self.assertTrue(r["ok"])
        self.assertIs(r["verified"], False)

    def test_reactive_off_is_read_back(self):
        spec = {"kind": "ripple", "colours": [[1, 2, 3]], "source": "colour"}
        self.assertTrue(post("reactive", {"profile": 0, "spec": spec})["verified"])
        r = post("reactive", {"profile": 0, "spec": None})
        self.assertTrue(r["verified"], r)
        self.assertTrue(sent(0x38))
        KB.ignore_off = True
        self.assertTrue(post("reactive", {"profile": 0, "spec": spec})["verified"])
        self.assertIs(post("reactive", {"profile": 0, "spec": None})["verified"], False)


class Reset(Base):
    def bind(self):
        self.assertTrue(post("remap", {"profile": 0, "key": 33, "target": 49})["verified"])

    def test_key_leaves_the_list(self):
        self.bind()
        r = post("reset", {"profile": 0, "key": 33})
        self.assertTrue(r["verified"], r)

    def test_key_stays_as_itself(self):
        self.bind()
        KB.reset_style = "self"
        r = post("reset", {"profile": 0, "key": 33})
        self.assertTrue(r["verified"], r)
        self.assertEqual(KB.profiles[0]["remaps"][33], (4, 33))

    def test_anything_else_is_a_mismatch(self):
        self.bind()
        KB.reset_style = "ignore"                                # still bound to A
        r = post("reset", {"profile": 0, "key": 33})
        self.assertTrue(r["ok"])
        self.assertIs(r["verified"], False)


class Effects(Base):
    def test_every_effect_loads_and_breathe_takes_a_list_or_hex(self):
        fx = client.get("/api/effects").json()["effects"]
        self.assertIn("breathe", fx)
        self.assertEqual(fx["breathe"]["options"]["colour"]["default"], [160, 0, 255])
        for colour in ([10, 20, 30], "#0a141e"):
            r = post("effects/start", {"name": "breathe", "options": {"colour": colour}})
            self.assertTrue(r["ok"], r)
            app.stop_effect(restore=False)

    def test_a_failed_start_reloads_the_saved_profile(self):
        KB.active = 1
        r = post("effects/start", {"name": "nope"})
        self.assertFalse(r["ok"])
        self.assertEqual(sent(0x45)[-1], bytes([0x45, 1]))


class Layout(Base):
    def test_drawing_data(self):
        r = client.get("/api/layout").json()
        self.assertEqual(len(r["ring"]), 45)
        self.assertEqual(set(r["rects"]), set(r["layout"]))
        self.assertEqual(r["display"]["47"], "NZXT")
        self.assertEqual(r["display"]["90"], "Fn")
        self.assertEqual(r["groups"]["WASD"], [34, 49, 50, 51])
        self.assertEqual(r["names"]["47"], "f14 but the custom keycap says just NZXT on it")   # key_map.json untouched


class State(Base):
    def test_state_survives_a_failing_global_read(self):
        KB.mute_global = True
        r = client.get("/api/state?profile=0").json()
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["global"], {})
        self.assertTrue(r["error"])
        self.assertEqual(len(r["state"]["snap"]), 3)

    def test_state_has_perf_info(self):
        r = client.get("/api/state?profile=0").json()
        self.assertEqual(r["global"]["serial"], fake_hid.SERIAL.hex())
        self.assertEqual(r["state"]["perf_info"]["33"], {"act": 1.0, "rt": False, "release": None})


class Restore(Base):
    def test_restore_clears_everything(self):
        post("snap", {"profile": 0, "pairs": [[1, 49, 51]]})
        post("win", {"profile": 0, "value": True})
        post("fn", {"profile": 0, "value": True})
        post("remap", {"profile": 0, "key": 33, "target": 49})
        post("remap", {"profile": 0, "key": 104, "target": 4, "media": True})
        r = post("restore", {"profile": 0})
        self.assertTrue(r["ok"], r)
        pr = KB.profiles[0]
        self.assertEqual(p.parse_snap(pr["snap"]), [(0, 0, 0)] * 3)
        self.assertEqual((pr["win"], pr["fn"]), (0, 0))
        self.assertEqual(pr["remaps"], {})


if __name__ == "__main__":
    unittest.main()
