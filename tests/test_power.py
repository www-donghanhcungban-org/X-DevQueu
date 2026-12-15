"""Nút đổi chế độ nguồn, đọc lại trạng thái và chọn theo cạnh AC/DC."""
import sys
import unittest
from unittest.mock import Mock

from devqueue import widget


def power(selected="fast", source="AC", effective="fast", saver=False):
    return {"source": source, "selected": selected, "effective": effective, "percent": 53, "saver": saver}


class PowerTests(unittest.TestCase):
    def test_guids_and_unknown(self):
        for mode, guid in widget.POWER_GUIDS.items():
            self.assertEqual(widget.power_guid_mode(guid), mode)
        self.assertIsNone(widget.power_guid_mode("unknown"))

    def test_auto_switch_on_plug_and_startup_only(self):
        self.assertEqual(widget.automatic_power(True, None, power("eco")), "fast")
        self.assertEqual(widget.automatic_power(True, "DC", power("balanced")), "fast")
        self.assertEqual(widget.automatic_power(True, "AC", power("fast", "DC")), "balanced")
        self.assertIsNone(widget.automatic_power(True, "AC", power("balanced", "DC")))
        self.assertIsNone(widget.automatic_power(True, "AC", power("eco")))
        self.assertIsNone(widget.automatic_power(True, "DC", power("fast", "DC")))
        self.assertIsNone(widget.automatic_power(False, "DC", power("eco")))
        self.assertIsNone(widget.automatic_power(True, "DC", power(None)))
        self.assertIsNone(widget.automatic_power(True, "DC", power("fast", None)))

    def test_quick_toggle_returns_to_balanced_and_cards_select_directly(self):
        for source in ("AC", "DC"):
            for before, target, toggle, expected in (
                    ("fast", "eco", True, "eco"), ("fast", "fast", True, "balanced"),
                    ("balanced", "fast", True, "fast"), ("eco", "eco", True, "balanced"),
                    ("eco", "eco", False, "eco"), ("fast", "balanced", False, "balanced")):
                device = Mock()
                current, after = power(before, source), power(expected, source)
                device.read.side_effect = [current, after]
                self.assertEqual(widget.select_power(device, target, current, toggle), (after, None))
                device.set_mode.assert_called_once_with(source, expected)

    def test_invalid_sources_and_stale_click_do_not_change_preferences(self):
        for reading, button in ((power(source=None), "fast"), (power(None), "fast"),
                                (power("fast", "DC"), "eco"), (power("eco"), "eco"), (power(), "x")):
            device = Mock()
            device.read.return_value = reading
            state, error = widget.select_power(device, button, power())
            device.set_mode.assert_not_called()
            self.assertEqual(state, reading)
            self.assertTrue(error)

    def test_report_real_state_on_failure_or_source_change(self):
        for failure, reading in ((OSError(), power()), (AttributeError(), power()),
                                 (None, power()), (None, power("eco", "DC"))):
            device = Mock()
            device.set_mode.side_effect = failure
            device.read.side_effect = [power(), reading]
            state, error = widget.select_power(device, "eco", power())
            self.assertEqual(state, reading)
            self.assertTrue(error)

    def test_report_effective_instead_of_assuming_selected(self):
        self.assertIn("Chưa", widget.power_note(power(None)))
        self.assertIn("Trình tiết kiệm", widget.power_note(power(saver=True)))
        self.assertIn("Đã chọn", widget.power_note(power(effective=None)))
        self.assertIn("Tiết kiệm pin", widget.power_note(power(effective="eco")))
        self.assertIn("Hiệu năng cao", widget.power_note(power()))

    def test_limit_animations_only_while_saving(self):
        config = {**widget.DEFAULTS, "natureFps": 16}
        for selected, saver, want in (("eco", False, 6), ("balanced", True, 6),
                                      ("balanced", False, 16), ("fast", False, 16)):
            self.assertEqual(widget.scene_runtime(config, power(selected, saver=saver))["natureFps"], want)
        self.assertEqual(config["natureFps"], 16)

    def test_clicks_inside_offset_strip_respect_boundaries_and_gaps(self):
        box = (116, 535, 30, 32, "switch:eco")
        for x, y, result in ((116, 535, "switch:eco"), (145.9, 566.9, "switch:eco"),
                             (146, 535, None), (120, 567, None), (110, 550, None)):
            self.assertEqual(widget.hit_action([box], x, y), result)

    @unittest.skipUnless(sys.platform == "win32", "cần Windows")
    def test_windows_reader_never_writes(self):
        state = widget.WindowsPower().read()
        self.assertIn(state["source"], ("AC", "DC", None))
        self.assertIn(state["selected"], (*widget.POWER_MODES, None))
        self.assertTrue(state["percent"] is None or 0 <= state["percent"] <= 100)
