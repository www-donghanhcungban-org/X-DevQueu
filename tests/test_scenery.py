"""Cảnh, lựa chọn, tài nguyên triển khai và smoke test OpenGL."""
import ctypes
import json
import sys
import tempfile
import unittest
from pathlib import Path

from devqueue import widget, widget_desktop, widget_lake
from devqueue import widget_nature as nature


class ScenePreferences(unittest.TestCase):
    def test_clock_matches_on_both_surfaces_and_pins_do_not_change_seed(self):
        config = dict(widget.DEFAULTS)
        names = [nature.scene_choice(config, 300*i)[0] for i in range(len(nature.GALLERY))]
        self.assertEqual(set(names), set(nature.GALLERY))
        config["natureOffset"] = 1
        self.assertEqual(nature.scene_choice(config, 0), ("shore", 1))
        config["natureScene"] = "invalid"
        self.assertEqual(nature.scene_choice(config, 0), ("shore", 1))
        for name in names:
            config["natureScene"] = name
            self.assertEqual(nature.scene_choice(config, 0)[0], name)
            self.assertEqual(nature.scene_choice(config, 0), nature.scene_choice(config, 70000))

    def test_toggles_independent_and_rotation_reversible(self):
        cfg = {**widget.DEFAULTS, "natureScene": "alpine"}
        controls = list(widget.scene_options(cfg))
        self.assertEqual([row[2] for row in controls], [2, 0, 2, None, None])
        for i, row in enumerate(controls):
            for j, change in enumerate(row[3]):
                altered = {**cfg, **change}
                self.assertEqual(list(widget.scene_options(altered))[i][2], j)
                if i == 4:
                    self.assertEqual(altered["natureScene"], "auto")
                else:
                    self.assertEqual(altered["natureScene"], "alpine")
        cfg.update(controls[0][3][0])
        cfg.update(controls[1][3][1])
        self.assertEqual([row[2] for row in widget.scene_options(cfg)][:2], [0, 1])

    def test_config_keeps_old_keys_and_clamps_values(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "config.json"
            path.write_text(json.dumps({"size": 40, "extra": 123, "natureOpacity": 1, "natureDesktop": 1}))
            cfg = widget.load_config(path)
            self.assertEqual(cfg["natureOpacity"], 35)
            self.assertFalse(cfg["natureDesktop"])
            cfg.update(natureScene="moon", natureDesktop=True, natureOpacity=400)
            self.assertTrue(widget.save_style(path, cfg, widget.LANDSCAPE))
            self.assertEqual(widget.load_config(path)["natureOpacity"], 100)
            self.assertEqual(json.loads(path.read_text())["extra"], 123)
            self.assertEqual(widget.load_config(path)["natureScene"], "moon")

    def test_install_copies_gallery_and_runtime(self):
        class Registry:
            def set(self, key, value):
                pass

        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            widget.install(target, Registry(), "pythonw.exe")
            for name in widget.SCENE_FILES:
                self.assertEqual((target/name).read_bytes(), Path(widget.__file__).with_name(name).read_bytes())
            self.assertTrue((target/"scenes.png").read_bytes().startswith(b"\x89PNG"))
            self.assertTrue(callable(widget_desktop.main))

    def test_bright_text_has_dark_halo_on_the_lake(self):
        image = bytearray(12)
        nature._glyph(image, 3, 1, 0, 3, [0, 1, 0], nature.ICE, 1)
        self.assertEqual(tuple(image[4:7]), nature.ICE[::-1])
        self.assertLess(image[0], 40)

    @unittest.skipUnless(sys.platform == "win32", "cần WGL")
    def test_lake_moves_and_switches_light_in_place(self):
        try:
            lake = widget_lake.Lake(320, 180)
        except OSError as error:
            if "OpenGL" in str(error):
                self.skipTest(str(error))
            raise
        try:
            pixels = (ctypes.c_ubyte * (320*180*4))()
            lake.render(31., pixels, 0)
            first = bytes(pixels)
            self.assertEqual(min(first[3::4]), 255)
            lake.render(33., pixels, 0)
            self.assertNotEqual(first[-40000:], bytes(pixels)[-40000:])
            lake.render(31., pixels, 2)
            self.assertNotEqual(first[:40000], bytes(pixels)[:40000])
        finally:
            lake.close()
