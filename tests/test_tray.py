import json
import tempfile
import unittest
from pathlib import Path

from devqueue import widget, widget_tray


class TrayTests(unittest.TestCase):
    tray = (3130, 2280, 3840, 2400)

    @staticmethod
    def button(kind, left, right):
        return "SystemTrayIcon", "SystemTray." + kind, (left, 2280, right, 2400)

    def setUp(self):
        self.rows = [self.button(kind, left, right) for kind, left, right in (
            ("NormalButton", 3210, 3320), ("AccentButton", 3330, 3390), ("OmniButtonCenter", 3400, 3460),
            ("AccentButton", 3470, 3606), ("OmniButton", 3626, 3800), ("ShowDesktopButton", 3810, 3840))]

    def test_join_only_moves_the_chevron_and_input_indicator(self):
        self.assertEqual(widget_tray.control("Show Hidden Icons"), "overflow")
        self.assertEqual(widget_tray.control("Tray Input Indicator English (United States)"), "language")
        self.assertEqual(widget_tray.control("Hiển thị các biểu tượng ẩn"), "overflow")
        self.assertIsNone(widget_tray.control("Other taskbar app"))
        rows = [("SystemTrayIcon", "overflow", (3130, 2280, 3210, 2400)),
                ("SystemTrayIcon", "language", (3210, 2280, 3320, 2400)), *self.rows[1:]]
        self.assertTrue(widget_tray.can_join(rows, self.tray, 3330))
        self.assertFalse(widget_tray.can_join(rows[1:], self.tray, 3330))
        self.assertFalse(widget_tray.can_join(rows+[self.rows[0]], self.tray, 3330))
        self.assertEqual(widget.available_space([(1200, 1300), (3145, 3190)], 3130, 3330), 2030)
        self.assertEqual(widget.available_space(None, 3130, 3330), 3330)

    def test_physical_pixels_and_hit_centers(self):
        bounds, centers = widget_tray.layout(reversed(self.rows), self.tray, 2.5)
        self.assertEqual(bounds, (3330, 2289, 470, 102))
        self.assertEqual(centers, [12, 40, 83.2, 153.2])
        self.assertGreater(bounds[0], self.rows[0][2][2])
        self.assertLess(bounds[0]+bounds[2], self.rows[-1][2][0])

    def test_unknown_or_ambiguous_tray_keeps_windows_controls(self):
        for rows in ([], self.rows[2:], self.rows[:3]+self.rows[4:],
                     self.rows+[self.button("NormalButton", 3325, 3335)],
                     self.rows+[self.button("NormalButton", 3460, 3470)],
                     self.rows[:4]+[self.button("OmniButton", 3640, 3800)],
                     self.rows[:4]+[self.button("OmniButton", 3600, 3800)],
                     self.rows[:4]+[self.button("OmniButton", 3626, 3650)]):
            self.assertIsNone(widget_tray.layout(rows, self.tray, 2.5))
        for bounds in ((3500, 2280, 3840, 2400), (3130, 2380, 3840, 2400), (3130, 2280, 3770, 2400)):
            self.assertIsNone(widget_tray.layout(self.rows, bounds, 2.5))

    def test_status_preserves_zero_and_missing_readings(self):
        empty = {"source": None, "percent": None, "charging": False}
        self.assertEqual(widget_tray.readings((None, None), (None, None), empty), ("–", "–", "–", ""))
        low = dict(empty, source="DC", percent=0)
        self.assertEqual(widget_tray.readings((True, 0), (0, False), low), ("0%", "0%", "0%", "Yếu"))
        ok = dict(low, percent=21)
        self.assertEqual(widget_tray.readings((False, None), (40, True), ok), ("Ngắt", "Tắt", "21%", "Pin"))

    def test_plugged_does_not_imply_charging(self):
        power = {"source": "AC", "percent": 53, "charging": False}
        self.assertEqual(widget_tray.readings((True, None), (4, False), power), ("Wi-Fi", "4%", "53%", "AC"))
        for pct, status in ((95, "Sạc"), (100, "Đầy")):
            power.update(percent=pct, charging=True)
            self.assertEqual(widget_tray.readings((True, 90), (12, False), power)[3], status)

    def test_tray_module_and_independent_toggle_survive_install(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            path = target / "config.json"
            path.write_text('{"nature": false, "custom": 42}')
            cfg = widget.load_config(path)
            self.assertTrue(cfg["systemTray"])
            cfg["systemTray"] = False
            self.assertTrue(widget.save_style(path, cfg, ("systemTray",)))
            self.assertFalse(widget.load_config(path)["systemTray"])
            self.assertEqual(json.loads(path.read_text()), {"nature": False, "custom": 42, "systemTray": False})
            self.assertIn(widget.TRAY_FILE, widget.SCENE_FILES)
            self.assertIsNone(widget.load_sidecar(widget.TRAY_FILE, target))
            self.assertTrue(callable(widget.load_sidecar(widget.TRAY_FILE).NativeTray))
