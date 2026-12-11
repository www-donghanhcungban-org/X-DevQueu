"""Kiểm tra GDI+ và mặt nạ qua chuyển cảnh trên Windows thật."""
import ctypes
import math
import sys
import unittest
from contextlib import nullcontext
from unittest.mock import patch

from devqueue import widget_nature as nature


@unittest.skipUnless(sys.platform == "win32", "cần GDI+ của Windows")
class TransitionMaskTest(unittest.TestCase):
    def test_slow_frame_advances_both_scenes_in_small_steps(self):
        class GpInput(ctypes.Structure):
            _fields_ = [("version", ctypes.c_uint32), ("callback", ctypes.c_void_p),
                        ("no_thread", ctypes.c_int), ("no_codecs", ctypes.c_int)]

        gp = nature.gdiplus()
        token = ctypes.c_size_t()
        self.assertEqual(gp.GdiplusStartup(ctypes.byref(token), ctypes.byref(GpInput(1, None, 0, 0)), None), 0)
        surface = nature.Surface(gp, 640, 48)
        stage = nature.Stage(gp, surface)
        try:
            stage.show("ocean", 7, animate=False)
            stage.show("forest", 8, animate=True)
            with patch.object(stage.current, "update", wraps=stage.current.update) as current, \
                    patch.object(stage.previous, "update", wraps=stage.previous.update) as previous:
                stage.frame(0.323)
                for update in (current, previous):
                    durations = [call.args[0] for call in update.call_args_list]
                    self.assertEqual(len(durations), 4)
                    self.assertTrue(all(0 < step <= 0.1 for step in durations))
                    self.assertAlmostEqual(sum(durations), 0.323)
                self.assertAlmostEqual(stage.fade, 0.323 / nature.FADE_SECONDS)
        finally:
            stage.close()
            surface.close()
            gp.GdiplusShutdown(token.value)

    def test_all_scenes_keep_icon_cutouts_at_taskbar_scales(self):
        class GpInput(ctypes.Structure):
            _fields_ = [("version", ctypes.c_uint32), ("callback", ctypes.c_void_p),
                        ("no_thread", ctypes.c_int), ("no_codecs", ctypes.c_int)]

        gp = nature.gdiplus()
        gp.GdipBitmapGetPixel.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                         ctypes.POINTER(ctypes.c_uint32)]
        token = ctypes.c_size_t()
        self.assertEqual(gp.GdiplusStartup(ctypes.byref(token), ctypes.byref(GpInput(1, None, 0, 0)), None), 0)
        try:
            for width, height in ((768, 48), (1152, 72), (1536, 96), (1920, 120)):
                surface = nature.Surface(gp, width, height)
                stage = nature.Stage(gp, surface)
                top = nature.Cutout(gp, [(8, 8, 12, 12)], 24, 8, 2, 2, bytes((20, 40, 200, 255)) * 4)
                try:
                    for index, scene in enumerate(nature.SCENES):
                        with self.subTest(width=width, height=height, scene=scene):
                            stage.show(scene, 7 + index, animate=False)
                            stage.frame(0.05, top=top)
                            hole, icon, content = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_uint32()
                            for x, y, pixel in ((14, 14, hole), (24, 8, icon), (width // 2, height // 2, content)):
                                self.assertEqual(gp.GdipBitmapGetPixel(surface.bitmap, x, y, ctypes.byref(pixel)), 0)
                            self.assertEqual(hole.value >> 24, 0)
                            self.assertEqual(icon.value, 0xFFC82814)
                            self.assertGreater(content.value >> 24, 0)
                finally:
                    top.close()
                    stage.close()
                    surface.close()
        finally:
            gp.GdiplusShutdown(token.value)

    def test_batched_closed_paths_match_fallback_pixels(self):
        class GpInput(ctypes.Structure):
            _fields_ = [("version", ctypes.c_uint32), ("callback", ctypes.c_void_p),
                        ("no_thread", ctypes.c_int), ("no_codecs", ctypes.c_int)]

        gp = nature.gdiplus()
        token = ctypes.c_size_t()
        self.assertEqual(gp.GdiplusStartup(ctypes.byref(token), ctypes.byref(GpInput(1, None, 0, 0)), None), 0)
        shapes = [
            nature.poly(((0, 0), (40, 0), (40, 40), (0, 40))),
            nature.poly(((0, 0), (40, 40), (0, 40), (40, 0))),
            nature.poly(((0, 0), (40, 0), (40, 40), (0, 40))) +
            nature.poly(((10, 10), (10, 30), (30, 30), (30, 10))),
            nature.poly(((0, 0), (25, 0), (25, 25), (0, 25))) +
            nature.poly(((15, 15), (40, 15), (40, 40), (15, 40))),
            nature.poly(((0, 0), (0, 0), (40, 0), (40, 40), (0, 40))),
            nature.poly(((0, 0), (40, 40), (40, 40))),
            (("M", 0, 0), ("L", 40, 40)),
            nature.ellipse(20, 20, 20, 15), nature.blob(((0, 0), (20, 40), (40, 0))),
            nature.blob(((0, 0), (25, 5), (40, 35), (10, 40))) +
            nature.blob(((10, 10), (35, 5), (40, 30), (15, 35))),
            (("M", 0, 0), ("L", 20, 0), ("C", 40, 0, 40, 30, 20, 40), ("L", 0, 30), ("Z",)),
        ]
        try:
            for scale in (0.5, 1, 2):
                outputs = []
                width, height = round(620 * scale), round(180 * scale)
                for fallback in (True, False):
                    pixels = ctypes.create_string_buffer(width * height * 4)
                    surface = nature.Surface(gp, width, height, pixels)
                    try:
                        c = surface.canvas
                        c.scale(scale, scale)
                        context = patch.object(gp, "GdipCreatePath2", return_value=1) if fallback else nullcontext()
                        with context:
                            c.fill(nature.rect(0, 0, 620, 180), (255, 255, 255))
                            for i, shape in enumerate(shapes):
                                c.save(); c.translate(5 + 55 * i, 5)
                                c.fill(shape, (200, 30, 50, 140)); c.stroke(shape, (20, 50, 210, 150), 1.3); c.restore()
                                c.save(); c.translate(5 + 55 * i, 65); c.clip(shape)
                                c.fill(nature.rect(-5, -5, 50, 50), (30, 180, 70, 160)); c.restore()
                                c.save(); c.translate(5 + 55 * i, 125); c.rotate(12)
                                c.fill(shape, nature.Linear(0, 0, 40, 40, ((0, (0, 0, 0, 80)),
                                                                          (1, (220, 180, 10, 200)))))
                                c.restore()
                        outputs.append(bytes(pixels))
                    finally:
                        surface.close()
                self.assertEqual(outputs[0], outputs[1], f"scale={scale}")
        finally:
            gp.GdiplusShutdown(token.value)

    def test_giraffe_merged_faces_match_original_pixels(self):
        class GpInput(ctypes.Structure):
            _fields_ = [("version", ctypes.c_uint32), ("callback", ctypes.c_void_p),
                        ("no_thread", ctypes.c_int), ("no_codecs", ctypes.c_int)]

        gp = nature.gdiplus()
        token = ctypes.c_size_t()
        self.assertEqual(gp.GdiplusStartup(ctypes.byref(token), ctypes.byref(GpInput(1, None, 0, 0)), None), 0)
        try:
            for scale in (0.48, 1.2):
                for turn in (0, 3, 6, 9, 12):
                    for phase, graze in ((0.25, 0), (0.75, 1)):
                        with self.subTest(scale=scale, turn=turn, phase=phase, graze=graze):
                            width, height = round(300 * scale) + 8, round(300 * scale) + 8
                            outputs = []
                            for merged in (False, True):
                                nature.turning_beast_mesh.cache_clear()
                                nature.turning_giraffe_neck.cache_clear()
                                pixels = ctypes.create_string_buffer(width * height * 4)
                                surface = nature.Surface(gp, width, height, pixels)
                                try:
                                    c = surface.canvas
                                    c.fill(nature.rect(0, 0, width, height), (194, 191, 143))
                                    c.translate(width / 2, height - 20 * scale)
                                    c.scale(scale, scale)
                                    sp = nature.BEASTS["giraffe"]
                                    context = nullcontext() if merged else patch.object(nature, "merge_quad_strips", lambda x: x)
                                    with context:
                                        nature.draw_turning_ungulate(c, sp, nature.beast_pose(sp, "pace", phase, graze),
                                                                     None, turn * math.pi / 12)
                                    outputs.append(bytes(pixels))
                                finally:
                                    surface.close()
                            self.assertEqual(outputs[0], outputs[1])
        finally:
            nature.turning_beast_mesh.cache_clear()
            nature.turning_giraffe_neck.cache_clear()
            gp.GdiplusShutdown(token.value)

    def test_crab_palm_merged_faces_match_original_pixels(self):
        class GpInput(ctypes.Structure):
            _fields_ = [("version", ctypes.c_uint32), ("callback", ctypes.c_void_p),
                        ("no_thread", ctypes.c_int), ("no_codecs", ctypes.c_int)]

        gp = nature.gdiplus()
        token = ctypes.c_size_t()
        self.assertEqual(gp.GdiplusStartup(ctypes.byref(token), ctypes.byref(GpInput(1, None, 0, 0)), None), 0)
        try:
            for scale in (0.24, 0.48, 0.96, 1.2):
                for turn in (-2, 0, 2):
                    for side in (-1, 1):
                        for wave in (0, 1):
                            with self.subTest(scale=scale, turn=turn, side=side, wave=wave):
                                width, height = round(160 * scale) + 8, round(120 * scale) + 8
                                center, yaw = (side * 30, -48 - 10 * wave, 24), turn * math.pi / 18
                                outputs = []
                                for merged in (False, True):
                                    pixels = ctypes.create_string_buffer(width * height * 4)
                                    surface = nature.Surface(gp, width, height, pixels)
                                    try:
                                        c = surface.canvas
                                        c.fill(nature.rect(0, 0, width, height), (220, 198, 160))
                                        c.translate(width / 2, height - 8)
                                        c.scale(scale, scale)
                                        mesh = (nature.crab_palm(center, yaw) if merged else
                                                nature.turning_ellipsoid(center, (8, 9, 6), yaw))
                                        c.fill(tuple(cmd for face, _, _ in mesh for cmd in face), (150, 44, 20))
                                        for face, light, _ in mesh:
                                            c.fill(face, nature.shade((214, 78, 38), light - 1))
                                        outputs.append(bytes(pixels))
                                    finally:
                                        surface.close()
                                self.assertEqual(outputs[0], outputs[1])
        finally:
            gp.GdiplusShutdown(token.value)

    def test_bubble_batch_matches_separate_drawing_at_multiple_scales(self):
        class GpInput(ctypes.Structure):
            _fields_ = [("version", ctypes.c_uint32), ("callback", ctypes.c_void_p),
                        ("no_thread", ctypes.c_int), ("no_codecs", ctypes.c_int)]

        gp = nature.gdiplus()
        token = ctypes.c_size_t()
        self.assertEqual(gp.GdiplusStartup(ctypes.byref(token), ctypes.byref(GpInput(1, None, 0, 0)), None), 0)
        try:
            for height in (24, 48, 96, 120):
                with self.subTest(height=height):
                    width, scale = height * 8, height / 100
                    outputs = []
                    for grouped in (False, True):
                        pixels = ctypes.create_string_buffer(width * height * 4)
                        surface = nature.Surface(gp, width, height, pixels)
                        try:
                            c = surface.canvas
                            c.unit = scale
                            c.scale(scale, scale)
                            c.fill(nature.rect(0, 0, 800, 100), (12, 92, 145))
                            scene = nature.make_scene("ocean", 800, 7)
                            scene.kelp = []
                            scene.bubbles = [[20, 40, 2, 0], [21, 40, 2, 0], [80, 70, 1.5, 0],
                                             [160, 20, 2.2, 0], [165, 20, 2.2, 0]]
                            if grouped:
                                scene.front(c)
                            else:
                                for x, y, r, _ in scene.bubbles:
                                    c.oval(x, y, r, r, nature.Radial(x - r * 0.35, y - r * 0.4, r * 1.4, r * 1.4,
                                           ((0, (245, 255, 255, 70)), (0.6, (115, 205, 240, 18)),
                                            (1, (205, 238, 255, 85)))))
                                    c.stroke(nature.ellipse(x, y, r, r), (220, 244, 255, 150), 0.5)
                                    c.oval(x - r * 0.35, y - r * 0.35, r * 0.3, r * 0.3, (255, 255, 255, 200))
                            outputs.append(bytes(pixels))
                        finally:
                            surface.close()
                    self.assertEqual(outputs[0], outputs[1])
        finally:
            gp.GdiplusShutdown(token.value)

    def test_cutouts_and_depth_during_scene_transitions(self):
        class GpInput(ctypes.Structure):
            _fields_ = [("version", ctypes.c_uint32), ("callback", ctypes.c_void_p),
                        ("no_thread", ctypes.c_int), ("no_codecs", ctypes.c_int)]

        gp = nature.gdiplus()
        gp.GdipBitmapGetPixel.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                         ctypes.POINTER(ctypes.c_uint32)]
        token = ctypes.c_size_t()
        self.assertEqual(gp.GdiplusStartup(ctypes.byref(token), ctypes.byref(GpInput(1, None, 0, 0)), None), 0)
        try:
            for width, height in ((900, 48), (1800, 96)):
                with self.subTest(width=width, height=height):
                    surface = nature.Surface(gp, width, height)
                    stage = nature.Stage(gp, surface)
                    # Lỗ ở lớp trên cùng phải luôn trong suốt để biểu tượng thật hiện qua.
                    # Ảnh 2×2 giả lập nét biểu tượng được vẽ lại bên cạnh lỗ khoét.
                    top = nature.Cutout(gp, [(8, 8, 12, 12)], 24, 8, 2, 2, bytes((20, 40, 200, 255)) * 4)
                    try:
                        stage.show(nature.SCENES[0], 7, animate=False)
                        stage.frame(0.05, top=top)
                        for index, scene in enumerate(nature.SCENES[1:] + nature.SCENES[:1]):
                            old_scene = id(stage.current)
                            stage.show(scene, index + 8, animate=True)
                            for dt in (0.05, 1.0, 1.5):
                                stage.frame(dt, top=top)
                                pixel = ctypes.c_uint32()
                                self.assertEqual(gp.GdipBitmapGetPixel(surface.bitmap, 14, 14, ctypes.byref(pixel)), 0)
                                self.assertEqual(pixel.value >> 24, 0, (scene, dt, hex(pixel.value)))
                                self.assertEqual(gp.GdipBitmapGetPixel(surface.bitmap, 24, 8, ctypes.byref(pixel)), 0)
                                self.assertEqual(pixel.value, 0xFFC82814, (scene, dt, hex(pixel.value)))
                            self.assertIsNone(stage.previous)
                            namespaces = {key[0] for key in stage.sprites.items}
                            self.assertNotIn(old_scene, namespaces)
                            self.assertIn(id(stage.current), namespaces)
                            self.assertEqual(stage.sprites.bytes, sum(image.width * image.height * 4
                                                                      for image in stage.sprites.items.values()))
                            self.assertLessEqual(stage.sprites.bytes, stage.sprites.budget)
                        stage.show("shore", 100, animate=True)
                        stage.frame(0.05, top=top)
                        discarded = id(stage.previous)
                        retained = id(stage.current)
                        stage.show("forest", 101, animate=True)  # đổi tiếp khi hoà tan chưa xong
                        self.assertNotIn(discarded, {key[0] for key in stage.sprites.items})
                        self.assertIn(retained, {key[0] for key in stage.sprites.items})
                        stage.show("sky", 102, animate=False)
                        self.assertEqual(stage.sprites.bytes, 0)
                    finally:
                        top.close()
                        stage.close()
                        surface.close()

            class Block:
                def __init__(self, x, z, color):
                    self.x, self.z, self.color = x, z, color

                def update(self, dt, scene):
                    pass

                def draw(self, canvas):
                    canvas.fill(nature.rect(self.x, 10, 20, 20), self.color)

            class LayerScene(nature.Scene):
                name = "test-layers"
                fog = 0

                def build(self):
                    self.creatures = [Block(40, 0.8, (200, 20, 20)), Block(80, 0.1, (20, 200, 20))]

                def backdrop(self, canvas):
                    canvas.fill(nature.rect(0, 0, self.w, 100), (20, 20, 200))

            surface = nature.Surface(gp, 200, 100)
            stage = nature.Stage(gp, surface)
            middle = nature.Cutout(gp, [(40, 10, 20, 20), (80, 10, 20, 20)], 0, 0, 0, 0, b"")
            top = nature.Cutout(gp, [(86, 14, 5, 5)], 0, 0, 0, 0, b"")
            try:
                stage.current = LayerScene(200, 1)
                stage.frame(0.05, middle=middle, top=top)
                for x, y, expected in ((45, 15, 0), (82, 15, 0xFF14C814), (88, 16, 0), (120, 15, 0xFF1414C8)):
                    pixel = ctypes.c_uint32()
                    self.assertEqual(gp.GdipBitmapGetPixel(surface.bitmap, x, y, ctypes.byref(pixel)), 0)
                    self.assertEqual(pixel.value, expected, (x, y, hex(pixel.value)))
            finally:
                top.close()
                middle.close()
                stage.close()
                surface.close()
        finally:
            gp.GdiplusShutdown(token.value)
