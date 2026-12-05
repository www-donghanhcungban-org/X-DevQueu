import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SPEC = importlib.util.spec_from_file_location(
    "taskbar_widget", Path(__file__).resolve().parents[1] / "scripts" / "widget" / "taskbar_widget.py")
widget = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(widget)


class SummaryTests(unittest.TestCase):
    def test_counts_running_blocked_and_queued_only(self):
        data = {"jobs": [{"state": s} for s in ("running", "blocked", "queued", "queued", "succeeded", "failed")]}
        summary = widget.summarize(data)
        self.assertEqual((summary["ok"], summary["running"], summary["queued"], summary["count"]), (True, 2, 2, 4))

    def test_bad_data_is_error(self):
        for data in (None, [], {"jobs": "x"}):
            self.assertFalse(widget.summarize(data)["ok"])
        self.assertEqual(widget.summarize({"jobs": ["x", {"state": "queued"}]})["count"], 1)


class ResourceTests(unittest.TestCase):
    STATUS = {"jobs": [], "memory": {"total": 20 * 1024 ** 3, "available": 11 * 1024 ** 3},
              "metrics": {"cpu_seconds": 110.0}, "policy": {"cpu_capacity": 20.0}}

    def test_summarize_reads_resources_and_ignores_bad_types(self):
        summary = widget.summarize(self.STATUS)
        self.assertEqual((summary["mem_total"], summary["cpu_seconds"], summary["capacity"]),
                         (20 * 1024 ** 3, 110.0, 20.0))
        odd = widget.summarize({"jobs": [], "memory": [], "metrics": {"cpu_seconds": True}, "policy": "x"})
        self.assertEqual((odd["mem_total"], odd["cpu_seconds"], odd["capacity"]), (None, None, None))

    def test_cpu_percent(self):
        now = widget.summarize(self.STATUS)
        before = dict(now, cpu_seconds=100.0)
        self.assertAlmostEqual(widget.cpu_percent(before, now, 5.0), 10.0)
        self.assertIsNone(widget.cpu_percent(None, now, 5.0))
        self.assertIsNone(widget.cpu_percent(before, now, 0))
        self.assertIsNone(widget.cpu_percent(dict(now, cpu_seconds=200.0), now, 5.0))
        self.assertIsNone(widget.cpu_percent(dict(now, cpu_seconds=None), now, 5.0))
        self.assertEqual(widget.cpu_percent(before, dict(now, capacity=None), 5.0), 100.0)

    def test_boxes(self):
        summary = widget.summarize(self.STATUS)
        cpu, ram, wait = widget.boxes(summary, 12.4)
        self.assertEqual((cpu[:2], ram[:2], wait[:2]), (("CPU", "12%"), ("RAM", "9.0/20G"), ("CHỜ", "0")))
        self.assertEqual(widget.boxes(summary, None)[0][1], "--")
        self.assertAlmostEqual(cpu[3], 0.124)
        self.assertAlmostEqual(ram[3], 0.45)
        self.assertIsNone(wait[3])

    def test_ghz_in_cpu_title(self):
        summary = widget.summarize(self.STATUS)
        self.assertEqual(widget.boxes(summary, 5.0, mhz=3412.0)[0][0], "CPU 3.4GHz")
        self.assertEqual(widget.boxes(summary, 5.0, mhz=None)[0][0], "CPU")
        self.assertEqual((widget.ghz_text(0), widget.ghz_text(None), widget.ghz_text(2000)), ("", "", "2.0GHz"))

    def test_light_and_dark_themes_differ(self):
        summary = widget.summarize(self.STATUS)
        dark, light = widget.boxes(summary, 10.0, False), widget.boxes(summary, 10.0, True)
        self.assertNotEqual(dark[0][2], light[0][2])
        self.assertNotEqual(widget.THEMES[False]["bg"], widget.THEMES[True]["bg"])

    def test_is_light(self):
        self.assertFalse(widget.is_light((32, 32, 32)))
        self.assertFalse(widget.is_light((16, 48, 90)))
        self.assertTrue(widget.is_light((243, 243, 243)))

    def test_load_color_levels(self):
        theme = widget.THEMES[False]
        levels = [widget.load_color(f, theme) for f in (None, 0.1, 0.7, 0.9)]
        self.assertEqual(len(set(levels)), 4)
        self.assertEqual(widget.boxes(widget.summarize(self.STATUS), 150.0)[0][3], 1.0)
        zero = dict(widget.summarize(self.STATUS), mem_total=0.0)
        self.assertEqual(widget.boxes(zero, None)[1][1], "--")

    def test_wait_box_colors_and_limits(self):
        def wait(jobs):
            return widget.boxes(widget.summarize({"jobs": [{"state": s} for s in jobs]}), None)[2]
        colors = {wait([])[2], wait(["running"])[2], wait(["queued"])[2], widget.boxes(widget.summarize(None), None)[2][2]}
        self.assertEqual(len(colors), 4)
        self.assertEqual(wait(["queued"] * 3)[1], "3")
        self.assertAlmostEqual(wait(["queued"] * 3)[3], 0.3)
        self.assertEqual(wait(["queued"] * 30)[3], 1.0)
        self.assertEqual(wait(["queued"] * 120)[1], "99+")
        bad = widget.boxes(widget.summarize(None), None)
        self.assertEqual((bad[1][1], bad[2][1]), ("--", "!"))
        self.assertEqual(widget.boxes(widget.summarize({"jobs": []}), 1.0)[1][1], "--")


class ConfigTests(unittest.TestCase):
    def test_defaults_and_clamping(self):
        self.assertEqual(widget.load_config(None), widget.DEFAULTS)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "c.json"
            self.assertEqual(widget.load_config(path), widget.DEFAULTS)
            path.write_text(json.dumps({"size": 500, "intervalSeconds": 0, "offsetX": "bad", "distro": "Debian"}))
            config = widget.load_config(path)
            self.assertEqual((config["size"], config["intervalSeconds"], config["offsetX"], config["distro"]),
                             (44, 1, 0, "Debian"))
            path.write_text("[1]")
            self.assertEqual(widget.load_config(path), widget.DEFAULTS)
            path.write_text("{oops")
            self.assertEqual(widget.load_config(path), widget.DEFAULTS)


class FetchTests(unittest.TestCase):
    def test_fetch_parses_wsl_output_and_survives_failures(self):
        out = mock.Mock(stdout=json.dumps({"jobs": [{"state": "running"}]}).encode())
        with mock.patch.object(widget.subprocess, "run", return_value=out) as run:
            self.assertEqual(widget.fetch(widget.DEFAULTS)["count"], 1)
        self.assertEqual(run.call_args.args[0], ["wsl.exe", "-d", "Ubuntu", "--", "bash", "-lc", "devq status --json"])
        for error in (OSError(), subprocess.TimeoutExpired("x", 1)):
            with mock.patch.object(widget.subprocess, "run", side_effect=error):
                self.assertFalse(widget.fetch(widget.DEFAULTS)["ok"])
        with mock.patch.object(widget.subprocess, "run", return_value=mock.Mock(stdout=b"nope")):
            self.assertFalse(widget.fetch(widget.DEFAULTS)["ok"])


if __name__ == "__main__":
    unittest.main()
