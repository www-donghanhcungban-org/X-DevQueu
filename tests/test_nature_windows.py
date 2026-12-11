"""Kiểm tra GDI+ và mặt nạ qua chuyển cảnh trên Windows thật."""
import ctypes
import sys
import unittest

from devqueue import widget_nature as nature


@unittest.skipUnless(sys.platform == "win32", "cần GDI+ của Windows")
class TransitionMaskTest(unittest.TestCase):
    def test_top_cutout_remains_clear_during_scene_transitions(self):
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
                            stage.show(scene, index + 8, animate=True)
                            for dt in (0.05, 1.0, 1.5):
                                stage.frame(dt, top=top)
                                pixel = ctypes.c_uint32()
                                self.assertEqual(gp.GdipBitmapGetPixel(surface.bitmap, 14, 14, ctypes.byref(pixel)), 0)
                                self.assertEqual(pixel.value >> 24, 0, (scene, dt, hex(pixel.value)))
                                self.assertEqual(gp.GdipBitmapGetPixel(surface.bitmap, 24, 8, ctypes.byref(pixel)), 0)
                                self.assertEqual(pixel.value, 0xFFC82814, (scene, dt, hex(pixel.value)))
                            self.assertIsNone(stage.previous)
                    finally:
                        top.close()
                        stage.close()
                        surface.close()
        finally:
            gp.GdiplusShutdown(token.value)
