import unittest
import nzxt_protocol as p

ALL = p.ALL_KEYS.hex()
PERIM = "ffffffffff1f" + "00" * 10


def pkt(head, body=""):
    return bytes.fromhex(head + body).ljust(64, b"\0")


class Framing(unittest.TestCase):
    def test_single(self):
        self.assertEqual(p.split(bytes([0x41, 0, 0x64])), [pkt("438300", "410064")])

    def test_long_write_heads(self):  # 89 entries of 5 bytes + 4 = the captured actuation write
        body = bytes([0x75, 0x20, 1, 89]) + bytes(445)
        heads = [x[:3].hex() for x in p.split(body)]
        self.assertEqual(heads, ["43bd07", "433d06", "433d05", "433d04", "433d03", "433d02", "433d01", "431600"])
        self.assertEqual(p.join(p.split(body)), body)

    def test_long_read_heads(self):  # 01 60 + 96 entries
        body = bytes([1, 0x60]) + bytes(480)
        self.assertEqual(p.split(body)[-1][:3].hex(), "433700")
        self.assertEqual(p.join(p.split(body)), body)

    def test_join_rejects_bad(self):
        a, b = p.split(bytes(100))
        with self.assertRaises(ValueError):
            p.join([b, a])

    def test_reply_skips_echo_and_stale(self):
        echo = pkt("43e500", "40")
        done = bytearray(pkt("438200", "0164"))
        done[10:14] = b"\xaa\xbb\xcc\xdd"  # stale bytes after LEN
        self.assertEqual(p.reply_body([echo, bytes(done)]), bytes([1, 0x64]))
        self.assertIsNone(p.reply_body([echo]))

    def test_read_data(self):
        self.assertEqual(p.read_data(bytes([1, 2, 3]), 2), bytes([3]))
        self.assertIsNone(p.read_data(bytes([2, 3]), 3))
        with self.assertRaises(ValueError):
            p.read_data(bytes([1, 1, 3]), 2)


class Builders(unittest.TestCase):
    def test_static_white_saved(self):
        body = p.lighting("keys", [p.layer({"mode": "static", "colours": [[255, 255, 255]]})])
        self.assertEqual(body.hex(), "3001" + "01" + ALL + "0000ffffff")
        self.assertEqual(p.split(body)[0][:3].hex(), "439800")

    def test_perimeter_wave(self):
        body = p.lighting("perimeter", [p.layer({"mode": "wave", "source": "rainbow", "speed": 70}, "perimeter")])
        self.assertEqual(body.hex(), "3301" + "05" + PERIM + "0000" + "00" + "46" + "01" + "00")

    def test_brightness_off_polling(self):
        self.assertEqual(p.split(p.brightness("keys", 150))[0], pkt("438300", "410064"))
        self.assertEqual(p.brightness("perimeter", 5), bytes([0x41, 1, 5]))
        self.assertEqual(p.split(p.lighting_off("keys"))[0], pkt("438300", "320100"))
        self.assertEqual(p.lighting_off("perimeter")[0], 0x35)
        self.assertEqual(p.polling(8000), bytes([0x5D, 1, 0]))
        self.assertEqual(p.reactive_off(), bytes([0x39, 1, 0]))

    def test_ripple(self):
        self.assertEqual(p.reactive({"kind": "ripple", "speed": 70, "size": 3, "source": "rainbow"}).hex(),
                         "3701" + "07" + ALL + "0000" + "460003" + "00")
        self.assertEqual(len(p.reactive({"kind": "fade"})), 3 + 16 + 2 + 2 + 1 + 1 - 1)  # no size byte

    def test_locks_and_switch(self):
        self.assertEqual(p.win_lock(True, 2), bytes([0x55, 2, 1]))
        self.assertEqual(p.fn_lock(False, 0), bytes([0x57, 0, 0]))
        self.assertEqual(p.switch_profile(2, 0, 0), [bytes([0x45, 2]), bytes([0x55, 2, 0]), bytes([0x57, 2, 0])])

    def test_snap(self):
        self.assertEqual(p.snap([(1, 0x31, 0x33)]).hex(), "88010103" + "0100003133" + "00" * 10)
        with self.assertRaises(ValueError):
            p.snap([(1, 5, 5)])

    def test_remap(self):
        self.assertEqual(p.remap(0x21, 0x0F).hex(), "5001210004" + "0f")
        self.assertEqual(p.remap(0x21, 2, media=True).hex(), "500121000302")
        self.assertEqual(p.remap(0x21, p.COPILOT)[-1], 0x5F)
        self.assertEqual(p.dual(0x21, 0x0F).hex(), "960121000" + "40f")
        self.assertEqual([x.hex() for x in p.reset_remap(0x21)], ["5201210000", "9801210000"])
        for bad in (0x30, 200):
            with self.assertRaises(ValueError):
                p.remap(0x21, bad)
        with self.assertRaises(ValueError):
            p.remap(0x21, 7, media=True)
        p.remap(0x30, 0x31)  # Caps Lock may be remapped FROM

    def test_snap_has_three_slots(self):
        with self.assertRaises(ValueError):
            p.snap([(1, 5, 6)] * 4)
        self.assertEqual(len(p.snap([(1, 5, 6)] * 3)), 4 + 15)

    def test_fn_is_never_remapped(self):
        for call in (lambda: p.remap(90, 5), lambda: p.remap(5, 90), lambda: p.dual(90, 5), lambda: p.dual(5, 90)):
            with self.assertRaises(ValueError):
                call()

    def test_reads(self):
        self.assertEqual(p.split(p.read_brightness("keys"))[0], pkt("438200", "4000"))
        self.assertEqual(p.split(p.read_polling(2))[0], pkt("438200", "5c02"))
        self.assertEqual(p.split(p.read_snap(0))[0], pkt("438300", "880200"))
        self.assertEqual(p.split(p.read_perf(1))[0], pkt("438300", "752101"))
        self.assertEqual(p.split(p.read_remap(0x51, 0, 0))[0], pkt("438400", "51005100"))

    def test_profile_and_key_checks(self):
        for bad in (4, -1, True, 1.0):
            with self.assertRaises(ValueError):
                p.polling(8000, bad)
        with self.assertRaises(ValueError):
            p.remap(0x1D, 5)  # unused slot is not a key

    def test_clamp(self):
        self.assertEqual(p.layer({"mode": "pulse", "speed": 1, "source": "rainbow"})[-2:], bytes([5, 0]))
        w = p.layer({"mode": "wave", "source": "rainbow", "size": 9})
        self.assertEqual(w[19:22], bytes([0, 70, 2]))


class Values(unittest.TestCase):
    def test_actuation(self):
        for raw, mm in [(0, .6), (1, .7), (4, 1), (0x10, 2), (0x1C, 3), (0x1D, 3.14), (0x27, 4)]:
            self.assertEqual(p.actuation_mm(raw), mm)
            self.assertEqual(p.actuation_raw(mm), raw)
        self.assertEqual(p.actuation_raw(9), 0x27)
        self.assertEqual(p.release_mm(0x18), 2.0)

    def test_perf(self):
        self.assertEqual(p.perf([(0x31, False, 0, 4)]).hex(), "752001" + "01" + "3100000400")
        self.assertEqual(p.perf([(0x31, True, 0x18, 4)]).hex(), "752001" + "01" + "3118000402")
        self.assertEqual(p.perf([(0x31, True, 99, 99)])[-4:].hex(), "27002702")
        with self.assertRaises(ValueError):
            p.perf([(0x1D, False, 0, 0)])

    def test_parse_perf(self):
        body = bytes([1, 2]) + bytes.fromhex("1600040210" + "0000" + "0000"[:0]) + bytes.fromhex("ff02271400")
        self.assertEqual(p.parse_perf(bytes([1, 2]) + bytes.fromhex("16000402") + bytes([0x10]) + bytes.fromhex("ff02271400"))[1],
                         (0xFF, 2, 0x27, 0x14, 0))
        with self.assertRaises(ValueError):
            p.parse_perf(bytes([1, 5, 0]))


class Lighting(unittest.TestCase):
    def test_decode_roundtrip(self):
        for spec in ({"mode": "wave", "source": "list", "colours": [[1, 2, 3], [4, 5, 6]], "direction": "down", "size": 1},
                     {"mode": "gradient", "colours": [[1, 2, 3], [4, 5, 6], [7, 8, 9]], "radial": True},
                     {"mode": "marquee", "source": "gradient", "colours": [[1, 2, 3], [4, 5, 6]]},
                     {"mode": "static", "colours": [[9, 8, 7]]}):
            raw = p.layer(spec)
            d = p.decode_layer(raw)
            self.assertTrue(d["exact"], d)
            self.assertEqual(p.split_layers(raw + raw), [raw, raw])

    def test_unknown_layer_kept(self):
        raw = bytes([0x01]) + p.ALL_KEYS + b"\0\0" + bytes([1, 2])  # too short for static
        self.assertFalse(p.decode_layer(raw)["exact"])

    def test_decode_reactive(self):
        d = p.reactive({"kind": "ripple", "speed": 70, "size": 3, "source": "rainbow"})[2:]
        r = p.decode_reactive(d)
        self.assertTrue(r["exact"])
        self.assertEqual((r["kind"], r["speed"], r["size"]), ("ripple", 70, 3))

    def test_live(self):
        red, blue = (255, 0, 0), (0, 0, 255)
        body = p.live({0: red, 1: red, 2: blue, 3: (0, 0, 0)})
        self.assertEqual(body[0], 0x10)
        layers = p.split_layers(body[1:])
        self.assertEqual([x[-3:] for x in layers], [bytes(red), bytes(blue)])
        self.assertEqual(p.bits_of(layers[0][1:17]), [0, 1])
        self.assertEqual(len(p.split_layers(p.live({0: (0, 0, 0)})[1:])), 1)  # all black = one empty layer
        many = {i: (i, 0, 0) for i in range(1, 40)}
        self.assertEqual(len(p.split_layers(p.live(many)[1:])), 10)


class FinalUpdate(unittest.TestCase):
    def test_builders(self):
        # CAM sends 43 81 00 03 etc.: "81 00" is the packet header, the body is one byte
        self.assertEqual(p.read_active_profile(), bytes([0x44]))
        self.assertEqual(p.read_firmware(), bytes([0x01]))
        self.assertEqual(p.read_serial(), bytes([0x03]))
        self.assertEqual(p.split(p.read_serial())[0], pkt("438100", "03"))
        self.assertEqual(p.split(p.read_active_profile())[0], pkt("438100", "44"))
        self.assertEqual(p.read_idle(2), bytes([0x5A, 2]))
        self.assertEqual(p.idle(999, 1), bytes([0x5B, 1, 255]))
        self.assertEqual(p.idle(-5, 1), bytes([0x5B, 1, 0]))

    def test_media_stop_and_no_unverified(self):
        self.assertEqual([p.MEDIA[i] for i in (3, 4, 5, 6)], ["stop", "mute", "next track", "previous track"])
        p.remap(0x10, 6, media=True)
        self.assertFalse(hasattr(p, "POLLING_UNVERIFIED"))

    def test_fps(self):
        import fake_hid
        fake_hid.install()          # device.py imports hid
        import device
        self.assertEqual([device.fps_for(n) for n in (1, 2, 3, 4)], [30, 15, 10, 10])


if __name__ == "__main__":
    unittest.main()
