"""Cấu hình chung, dữ liệu ảnh thật và chuyển động của bộ phong cảnh."""
import ctypes
import json
import math
import struct
import sys
import tempfile
import unittest
from pathlib import Path

from devqueue import widget
from devqueue import widget_fauna as f
from devqueue import widget_nature as nature
from devqueue import widget_vistas as v


def jpeg_size(path):
    with path.open("rb") as stream:
        if stream.read(2) != b"\xff\xd8":
            raise AssertionError(path)
        while True:
            marker = stream.read(2)
            size, = struct.unpack(">H", stream.read(2))
            if marker in (b"\xff\xc0", b"\xff\xc2"):
                _, h, w = struct.unpack(">BHH", stream.read(5))
                return w, h
            stream.seek(size-2, 1)


class Vistas(unittest.TestCase):
    def test_assets_match_catalog_and_fit_without_upsampling(self):
        entries = json.loads((v.ROOT/"catalog.json").read_text(encoding="utf-8"))
        self.assertEqual(len(entries), 152)
        self.assertEqual(len(nature.VISTAS), len(entries))
        self.assertEqual(len({row["group"] for row in entries}), 23)
        self.assertEqual(len({row["source"] for row in entries}), len(entries))
        self.assertEqual(len(v.PROFILES), 48)
        self.assertEqual({row["id"] for row in entries if not row.get("photoOnly")}, set(v.PROFILES))
        self.assertFalse(set(nature.VISTAS) & set(nature.CLASSICS))
        self.assertEqual({p.name for p in v.ROOT.glob("*.jpg")},
                         {key+suffix for key in nature.VISTAS for suffix in (".jpg", ".small.jpg")})
        credits = (v.ROOT/"CREDITS.md").read_text(encoding="utf-8")
        for row in entries:
            key = row["id"]
            self.assertIn(row["source"], credits)
            if "credit" in row:
                self.assertIn(row["credit"], credits)
            self.assertGreaterEqual(row["sourceWidth"], 3840)
            self.assertGreaterEqual(row["sourceHeight"], 2400)
            self.assertEqual(jpeg_size(v.ROOT/(key+".jpg")), (3840, 2400))
            self.assertEqual(jpeg_size(v.ROOT/(key+".small.jpg")), (720, 450))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(nature.read_vistas(Path(tmp)), {})

    def test_playlist_is_shared_starting_at_selection(self):
        cfg = dict(widget.DEFAULTS, natureScene="cinema", natureEpoch=1001)
        self.assertEqual(nature.rotation(cfg), tuple(nature.VISTAS))

        def clock(t):
            return nature.scene_choice(cfg, t)[0]

        self.assertEqual(clock(1300.9), "moraine")
        self.assertEqual(clock(1301), "woodland")
        self.assertEqual(clock(1001+len(nature.VISTAS)*300), "moraine")
        cfg.update(naturePlaylist="reef,missing,reef,moon,milkyway", natureOffset=1)
        self.assertEqual(nature.rotation(cfg), ("reef", "milkyway"))
        self.assertEqual(clock(1040), "milkyway")
        self.assertEqual(clock(1301), "reef")
        cfg.update(naturePlaylist="invalid")
        self.assertEqual(nature.rotation(cfg), tuple(nature.VISTAS))
        options = list(widget.scene_options(cfg))[-1]
        self.assertEqual(options[2], 1)
        self.assertEqual(options[3][2]["natureScene"], "cinema")

    def test_all_species_in_motion(self):
        species = set()
        for key in nature.VISTAS:
            for strip in (True, False):
                for t in (0., .2, 2., 12.4, 18.2, 20., 117.42):
                    for animal in f.actors(key, t, strip):
                        self.assertTrue(all(map(math.isfinite, animal)))
                        self.assertGreater(animal.size, 0)
                        self.assertLessEqual(animal.opacity, 1)
                        species.add(animal.kind)
        self.assertEqual(species, set(range(len(f.PARTS))))
        self.assertLess(f.jump("lagoon", 0).y, f.jump("lagoon", .7).y)
        self.assertLess(f.jump("lagoon", 0, .84).x, f.jump("lagoon", 0).x)
        self.assertNotEqual(list(f.actors("reef", 1)), list(f.actors("reef", 2)))

    def test_personal_still_collection_preserves_playlist_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp)
            base = [{"id": "turtle", "title": "Rùa"}]
            (library/"catalog.json").write_text(json.dumps(base), encoding="utf-8")
            self.assertEqual(nature.read_vistas(library), {"turtle": "Rùa"})
            extra = [{"id": "neon", "title": "Phố đêm"}, *base]
            (library/"stills.json").write_text(json.dumps(extra), encoding="utf-8")
            self.assertEqual(list(nature.read_vistas(library)), ["neon", "turtle"])

    @unittest.skipUnless(sys.platform == "win32", "cần GDI+")
    def test_still_draws_directly_without_an_opengl_context(self):
        gp, token = nature.gdiplus(), ctypes.c_size_t()
        self.assertEqual(gp.GdiplusStartup(ctypes.byref(token), (ctypes.c_uint32*6)(1), None), 0)
        self.addCleanup(gp.GdiplusShutdown, token.value)
        pixels = (ctypes.c_ubyte*(640*400*4))()
        v.draw_still(gp, pixels, 640, 400, "turtle")
        original = bytes(pixels)
        self.assertTrue(any(original))
        v.draw_still(gp, pixels, 640, 400, "moraine")
        self.assertNotEqual(original, bytes(pixels))

    def test_crop_and_transition(self):
        self.assertEqual(v.view_rect(3840, 2400, .2), (0., 0., 1., 1.))
        for w, h in [(3840, 120), (2160, 3840), (3840, 2160), (2560, 1600)]:
            x, y, sx, sy = v.view_rect(w, h, .01)
            self.assertAlmostEqual(sx*3840/(sy*2400), w/h)
            self.assertGreaterEqual(min(x, y), 0.)
            self.assertLessEqual(max(x+sx, y+sy), 1.)
        self.assertEqual([v.fade_amount(i) for i in [-1., v.FADE/2, v.FADE, 30]], [0., .5, 1., 1.])

    @unittest.skipUnless(sys.platform == "win32", "cần GDI+ và WGL")
    def test_windows_motion_still_fallback_and_transition(self):
        gp = nature.gdiplus()
        token = ctypes.c_size_t()
        self.assertEqual(gp.GdiplusStartup(ctypes.byref(token), (ctypes.c_uint32*6)(1), None), 0)
        self.addCleanup(gp.GdiplusShutdown, token.value)
        surface = v.Vista(gp, 512, 320)
        self.addCleanup(surface.close)
        pixels = (ctypes.c_ubyte*(512*320*4))()

        def render(t, scene, moving=True):
            surface.render(t, pixels, scene, moving)
            return bytes(pixels)

        if surface.engine:
            start = render(4., "moraine")
            self.assertNotEqual(start, render(5., "moraine"))
            before = bytes(pixels)
            self.assertEqual(before, render(6., "abyss"))
            self.assertNotEqual(before, render(9., "abyss"))
            self.assertEqual(render(11., "reef", False), render(14., "reef", False))
            self.assertIsNotNone(surface.engine)
            surface.close()
        fallback = render(3., "turtle")
        self.assertEqual(fallback, render(5., "turtle"))
        self.assertTrue(any(fallback))
        self.assertNotEqual(fallback, render(6., "nebula"))
