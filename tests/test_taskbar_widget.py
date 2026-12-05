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
        self.assertEqual(widget.summarize(data), {"ok": True, "running": 2, "queued": 2, "count": 4})

    def test_bad_data_is_error(self):
        for data in (None, [], {"jobs": "x"}):
            self.assertFalse(widget.summarize(data)["ok"])
        self.assertEqual(widget.summarize({"jobs": ["x", {"state": "queued"}]})["count"], 1)

    def test_color_and_label(self):
        idle, run = widget.summarize({"jobs": []}), widget.summarize({"jobs": [{"state": "running"}]})
        wait, bad = widget.summarize({"jobs": [{"state": "queued"}]}), widget.summarize(None)
        self.assertEqual(len({widget.color(s) for s in (idle, run, wait, bad)}), 4)
        self.assertEqual([widget.label(s) for s in (idle, run, bad)], ["0", "1", "!"])
        self.assertEqual(widget.label({"ok": True, "count": 120}), "99+")


class ConfigTests(unittest.TestCase):
    def test_defaults_and_clamping(self):
        self.assertEqual(widget.load_config(None), widget.DEFAULTS)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "c.json"
            self.assertEqual(widget.load_config(path), widget.DEFAULTS)
            path.write_text(json.dumps({"size": 500, "intervalSeconds": 0, "offsetX": "bad", "distro": "Debian"}))
            config = widget.load_config(path)
            self.assertEqual((config["size"], config["intervalSeconds"], config["offsetX"], config["distro"]),
                             (64, 1, 0, "Debian"))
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
