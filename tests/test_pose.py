"""Verify the resident photo subjects themselves, before the weather pass."""

import ctypes as c
import math
import sys
import unittest
import zlib

from devqueue import widget_nature as nature
from devqueue import widget_pose as motion
from devqueue import widget_vistas as v


class PhotoMotion(unittest.TestCase):
    def test_all_subjects_have_articulation_and_full_size_weights(self):
        expected = {"fox", "arctic", "tiger", "squirrel", "yak", "panda", "geese", "toucan", "elephant",
                    "giraffe", "zebra", "pride", "shoal", "goldfish", "clown", "shark", "turtle", "tang"}
        self.assertEqual(set(motion.SCENES), expected)
        self.assertTrue(expected.issubset(nature.VISTAS))
        self.assertEqual({file.stem for file in v.ROOT.glob("*.skin")}, expected-{"shoal"})
        for name in expected:
            with self.subTest(scene=name):
                if name != "shoal":
                    data = motion.decode_skin((v.ROOT/(name+".skin")).read_bytes())
                    self.assertEqual(len(data), 3840*2400+2*960*600)
                    self.assertNotEqual(data[:3840*2400].count(0), 3840*2400)
                poses = [motion.pose(name, t) for t in (0., 1.17, 2.16, 737619.78)]
                self.assertEqual(poses[1], motion.pose(name, 1.17))
                for group in zip(*poses, strict=True):
                    actor = group[0]
                    self.assertNotEqual(actor.bones, group[1].bones)
                    self.assertLessEqual(len(actor.bones), 56)
                    self.assertLessEqual(len(actor.eyes), 8)
                    self.assertTrue(all(len(b) == 16 for b in actor.bones))
                    self.assertTrue(all(len(e) == 8 for e in actor.eyes))
                    for pose in group:
                        self.assertTrue(all(math.isfinite(x) for v in pose.bones+pose.eyes for x in v))

    def test_corrupt_data_cannot_be_sent_to_opengl(self):
        for data in [b"DQ01", b"DQ01"+zlib.compress(b"short"), b"bad!"+zlib.compress(b"")]:
            with self.assertRaises(ValueError):
                motion.decode_skin(data)

    def test_independent_clocks(self):
        flock = motion.pose("geese", 2.)
        self.assertEqual({g.owner for g in flock}, set(range(1, 7)))
        self.assertEqual(len({g.bones[1][12] for g in flock}), 6)
        self.assertGreaterEqual(len(motion.pose("shoal", .5)[0].bones), 50)
        lion, left, right = motion.pose("pride", 2.16)[0].eyes
        self.assertEqual(left[5], right[5])
        self.assertNotEqual(left[5], lion[5])
        self.assertGreater(motion.blink(2.16), .85)
        self.assertLess(motion.blink(2.64), .01)

    @unittest.skipUnless(sys.platform == "win32", "GDI+ and WGL")
    def test_gpu_subject_pixels_move_without_weather_and_still_mode_freezes(self):
        gp = nature.gdiplus()
        token = c.c_size_t()
        self.assertEqual(gp.GdiplusStartup(c.byref(token), (c.c_uint32*6)(1), None), 0)
        self.addCleanup(gp.GdiplusShutdown, token.value)
        try:
            engine = v.Landscape(720, 450)
        except OSError as exc:
            if "OpenGL" in str(exc):
                self.skipTest(str(exc))
            raise
        self.addCleanup(engine.close)
        pixels = (c.c_ubyte*(720*450*4))()

        def capture():
            engine.gl.glReadPixels(0, 0, 720, 450, 0x80E1, 0x1401, pixels)
            return bytes(pixels)

        for name in motion.SCENES:
            with self.subTest(scene=name):
                engine.render(gp, 1., pixels, name, False)
                self.assertTrue(engine.can_pose)
                frozen = bytes(pixels)
                engine.render(gp, 5., pixels, name, False)
                self.assertEqual(frozen, bytes(pixels))
                engine.skin(name, .25)
                start = capture()
                engine.skin(name, 2.16)
                end = capture()
                self.assertNotEqual(start, end)
                self.assertGreater(sum(a != b for a, b in zip(start[::16], end[::16])), 100)
                self.assertEqual(engine.gl.glGetError(), 0)
        engine.render(gp, 12., pixels, "moraine", True)
        self.assertFalse(engine.can_pose)
        engine.render(gp, 15., pixels, "fox", True)
        self.assertTrue(engine.can_pose)
        self.assertEqual(min(bytes(pixels)[3::4]), 255)
