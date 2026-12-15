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


class TrayClickTests(unittest.TestCase):
    def test_buttons_stay_put_through_every_frame_of_bell_animation(self):
        # Tọa độ quan sát ở DPI 250%. Khi chuông hiện, Wi-Fi đi từ 3330 tới 3260.
        for compact in (True, False):
            left = 2515 if compact else 2345
            for delta in range(71):
                slot = widget.joined_slot([(0, 1238)], 3130-delta, 3840, 3330-delta, 3800-delta, 2.5, compact)
                self.assertEqual(slot, (left, 3330-delta-left, compact))
                targets = [(slot[0]+a*2.5, 0, (b-a)*2.5, 100, name) for a, b, name in widget.TRAY_TARGETS]
                self.assertEqual(widget.hit_action(targets, left+35, 50), "overflow")
                self.assertEqual(widget.hit_action(targets, left+117, 50), "language")
                self.assertTrue(widget.compatible_tray((3130, 2280, 3840, 2400),
                                                        (3130-delta, 2280, 3840, 2400), 2.5))

    def test_delayed_tile_scan_does_not_split_the_strip_when_bell_closes(self):
        old_tiles = [(0, 1238), (3075, 3125), (3155, 3235)]
        slot = widget.joined_slot(old_tiles, 3130, 3840, 3330, 3800, 2.5, True, scanned_left=3060)
        self.assertEqual(slot, (2515, 815, True))
        new_tiles = [(0, 1238), (3145, 3195), (3225, 3305)]
        self.assertEqual(widget.joined_slot(new_tiles, 3130, 3840, 3330, 3800, 2.5, True, scanned_left=3130), slot)

    def test_dpi_and_crowded_tray(self):
        for scale in (1, 1.25, 1.5, 2, 2.5, 3):
            before = widget.joined_slot([], 920*scale, 1200*scale, 996*scale, 1184*scale, scale, True)
            after = widget.joined_slot([], 892*scale, 1200*scale, 968*scale, 1156*scale, scale, True)
            self.assertEqual(before[0], after[0])
            self.assertEqual(before[1]-after[1], 28*scale)
        self.assertEqual(widget.joined_slot([(0, 580)], 800, 1100, 900, 1084, 1, False), (580, 320, True))
        self.assertIsNone(widget.joined_slot([(0, 620)], 800, 1100, 900, 1084, 1, False))

    def test_hidden_or_relocated_taskbar_drops_previous_geometry(self):
        tray = (3130, 2280, 3840, 2400)
        self.assertTrue(widget.compatible_tray(tray, tray, 2.5))
        for new in (None, (3130, 0, 3840, 120), (3030, 2280, 3840, 2400), (3130, 2280, 3770, 2400)):
            self.assertFalse(widget.compatible_tray(tray, new, 2.5))
        self.assertEqual(widget_tray.control("Show Hidden Icons Hide"), "overflow")
        self.assertEqual(widget_tray.control("Hide hidden icons"), "overflow")

    def test_down_and_up_must_match_even_when_controls_move(self):
        clicks = widget.ClickTracker()
        self.assertFalse(clicks.release("overflow", 1))
        for pressed, released in (("overflow", "language"), ("language", "switch:fast"),
                                  ("switch:eco", "details"), ("language", None)):
            clicks.pressed = pressed
            self.assertFalse(clicks.release(released, 2))
            self.assertFalse(clicks.release(pressed, 3))
        clicks.pressed = {"natureScene": "moon"}
        self.assertTrue(clicks.release({"natureScene": "moon"}, 4))

    def test_one_in_flight_and_no_immediate_reopen(self):
        clicks = widget.ClickTracker()
        clicks.pressed = "overflow"
        self.assertTrue(clicks.release("overflow", 10))
        clicks.busy = False
        clicks.pressed = "overflow"
        self.assertFalse(clicks.release("overflow", 10.1))
        clicks.pressed = "language"
        self.assertTrue(clicks.release("language", 10.5))
        clicks.pressed = "language"
        self.assertFalse(clicks.release("language", 11.5))
        clicks.pressed = "menu"
        self.assertTrue(clicks.release("menu", 11.5))
