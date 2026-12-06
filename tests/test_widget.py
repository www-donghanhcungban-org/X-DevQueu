import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from devqueue import widget


RUNNING = mock.Mock(stdout="Ubuntu\r\n".encode("utf-16-le"))  # đầu ra `wsl.exe -l -q --running`
STOPPED = mock.Mock(stdout=b"")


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
    STATUS = {"jobs": []}
    MEM = (32 * 1024 ** 3, 12 * 1024 ** 3)  # Windows: tổng, còn trống

    def test_cpu_busy_from_system_times(self):
        before, after = (100, 1000, 500), (150, 1200, 600)  # idle, kernel (gồm idle), user
        self.assertAlmostEqual(widget.cpu_busy(before, after), (300 - 50) / 300 * 100)
        self.assertIsNone(widget.cpu_busy(None, after))
        self.assertIsNone(widget.cpu_busy(before, None))
        self.assertIsNone(widget.cpu_busy(before, before))
        self.assertEqual(widget.cpu_busy(before, (400, 1200, 600)), 0.0)  # idle vượt tổng: chặn ở 0
        self.assertEqual(widget.cpu_busy(before, (100, 1200, 600)), 100.0)

    def test_boxes_use_windows_cpu_and_ram(self):
        summary = widget.summarize(self.STATUS)
        (cpu,), (ram,), (running, waiting, out) = widget.boxes(summary, 12.4, mem=self.MEM)
        self.assertEqual((cpu[:2], ram[:2]), (("CPU", "12%"), ("RAM", "20.0/32G")))
        self.assertEqual((running[:2], waiting[:2], out[:2]), (("RUN", "0"), ("WAIT", "0"), ("OUT", "--")))
        self.assertEqual(widget.boxes(summary, None)[0][0][1], "--")
        self.assertAlmostEqual(cpu[3], 0.124)
        self.assertAlmostEqual(ram[3], 20 / 32)
        self.assertEqual((running[3], waiting[3]), (None, None))

    def test_cpu_and_ram_do_not_depend_on_wsl(self):
        down = widget.boxes(widget.summarize(None), 40.0, mem=self.MEM)
        self.assertEqual((down[0][0][1], down[1][0][1]), ("40%", "20.0/32G"))
        self.assertEqual([column[:2] for column in down[2]], [("RUN", "!"), ("WAIT", "!"), ("OUT", "--")])

    def test_ghz_in_cpu_title(self):
        summary = widget.summarize(self.STATUS)
        self.assertEqual(widget.boxes(summary, 5.0, mhz=3412.0)[0][0][0], "CPU 3.4GHz")
        self.assertEqual(widget.boxes(summary, 5.0, mhz=None)[0][0][0], "CPU")
        self.assertEqual((widget.ghz_text(0), widget.ghz_text(None), widget.ghz_text(2000)), ("", "", "2.0GHz"))

    def test_light_and_dark_themes_differ(self):
        summary = widget.summarize(self.STATUS)
        dark, light = widget.boxes(summary, 10.0, False), widget.boxes(summary, 10.0, True)
        self.assertNotEqual(dark[0][0][2], light[0][0][2])
        self.assertNotEqual(widget.THEMES[False]["bg"], widget.THEMES[True]["bg"])

    def test_is_light(self):
        self.assertFalse(widget.is_light((32, 32, 32)))
        self.assertFalse(widget.is_light((16, 48, 90)))
        self.assertTrue(widget.is_light((243, 243, 243)))

    def test_load_color_levels(self):
        theme = widget.THEMES[False]
        levels = [widget.load_color(f, theme) for f in (None, 0.1, 0.7, 0.9)]
        self.assertEqual(len(set(levels)), 4)
        self.assertEqual(widget.boxes(widget.summarize(self.STATUS), 150.0)[0][0][3], 1.0)
        self.assertEqual(widget.boxes(widget.summarize(self.STATUS), None, mem=(0.0, 0.0))[1][0][1], "--")
        self.assertEqual(widget.boxes(widget.summarize(self.STATUS), None, mem=(None, 1.0))[1][0][1], "--")

    def test_queue_box_has_running_and_waiting_columns(self):
        def queue(*jobs):
            return widget.boxes(widget.summarize({"jobs": [{"state": s} for s in jobs]}), None)[2]
        running, waiting, _ = queue("running", "blocked", "queued", "queued", "queued", "succeeded")
        self.assertEqual((running[:2], waiting[:2]), (("RUN", "2"), ("WAIT", "3")))
        self.assertAlmostEqual(running[3], 0.2)
        self.assertAlmostEqual(waiting[3], 0.3)
        self.assertEqual(queue("queued")[0][:2], ("RUN", "0"))  # chỉ chờ, chưa chạy
        self.assertEqual(queue("running")[1][:2], ("WAIT", "0"))
        idle, busy, wait_only = queue()[0][2], queue("running")[0][2], queue("queued")[1][2]
        self.assertEqual(len({idle, busy, wait_only}), 3)  # xám, xanh, cam
        self.assertEqual(queue(*["queued"] * 30)[1][3], 1.0)
        self.assertEqual(queue(*["queued"] * 120)[1][1], "99+")
        bad = widget.boxes(widget.summarize(None), None)[2]
        self.assertEqual([column[1] for column in bad], ["!", "!", "--"])
        self.assertEqual(bad[0][2], widget.THEMES[False]["red"])

    def test_summarize_outside(self):
        data = {"outside_cpu_percent": 973.9, "groups": [{"processes": 15, "cpu_percent": 934.9},
                                                       {"processes": 2}, "x", {"processes": "bad"}]}
        self.assertEqual(widget.summarize_outside(data), {"ok": True, "processes": 17, "cpu": 973.9})
        for bad in (None, [], {"groups": []}, {"outside_cpu_percent": 1.0}, {"outside_cpu_percent": True, "groups": []}):
            self.assertFalse(widget.summarize_outside(bad)["ok"])
        self.assertEqual(widget.summarize_outside({"outside_cpu_percent": 0, "groups": []})["processes"], 0)

    def test_out_column_levels(self):
        def out(processes, cpu, capacity=20.0):
            summary = dict(widget.summarize({"jobs": []}), capacity=capacity)
            return widget.boxes(summary, None, outside={"ok": True, "processes": processes, "cpu": cpu})[2][2]
        theme = widget.THEMES[False]
        self.assertEqual(out(0, 0.0)[1:3], ("0", theme["grey"]))
        light_load, heavy_load = out(3, 200.0), out(17, 1200.0)
        self.assertEqual((light_load[1], light_load[2]), ("3", theme["amber"]))
        self.assertEqual((heavy_load[1], heavy_load[2]), ("17", theme["red"]))
        self.assertAlmostEqual(heavy_load[3], 0.6)
        self.assertEqual(out(150, 100.0)[1], "99+")
        self.assertEqual(out(5, 100.0, capacity=None)[3], 1.0)  # không rõ số lõi: coi như đầy
        failed = widget.boxes(widget.summarize({"jobs": []}), None, outside={"ok": False, "processes": 0, "cpu": 0.0})
        self.assertEqual(failed[2][2][1], "--")

    def test_summarize_keeps_bypass_when_daemon_down(self):
        self.assertTrue(widget.summarize({"error": "x", "bypass": True})["bypass"])
        self.assertFalse(widget.summarize(None)["bypass"])

    def test_set_coordination_runs_devq_on_off_and_survives_failures(self):
        with mock.patch.object(widget.subprocess, "run", side_effect=[RUNNING, mock.Mock(returncode=0)]) as run:
            self.assertTrue(widget.set_coordination(widget.DEFAULTS, False))
        self.assertEqual(run.call_args.args[0][-1], "devq off")
        with mock.patch.object(widget.subprocess, "run", side_effect=[RUNNING, mock.Mock(returncode=1)]) as run:
            self.assertFalse(widget.set_coordination(widget.DEFAULTS, True))
        self.assertEqual(run.call_args.args[0][-1], "devq on")
        with mock.patch.object(widget.subprocess, "run", side_effect=[RUNNING, OSError()]):
            self.assertFalse(widget.set_coordination(widget.DEFAULTS, True))
        with mock.patch.object(widget.subprocess, "run", side_effect=[STOPPED]) as run:  # WSL tắt: không đánh thức
            self.assertFalse(widget.set_coordination(widget.DEFAULTS, True))
        self.assertEqual(run.call_count, 1)

    def test_fetch_outside_runs_devq_outside_and_survives_failures(self):
        out = mock.Mock(stdout=json.dumps({"outside_cpu_percent": 50.0, "groups": [{"processes": 2}]}).encode())
        with mock.patch.object(widget.subprocess, "run", side_effect=[RUNNING, out]) as run:
            self.assertEqual(widget.fetch_outside(widget.DEFAULTS), {"ok": True, "processes": 2, "cpu": 50.0})
        self.assertEqual(run.call_args.args[0][-1], "devq outside --json --seconds 1 --threshold 10")
        with mock.patch.object(widget.subprocess, "run", side_effect=OSError()):
            self.assertFalse(widget.fetch_outside(widget.DEFAULTS)["ok"])
        with mock.patch.object(widget.subprocess, "run", side_effect=[RUNNING, mock.Mock(stdout=b"nope")]):
            self.assertFalse(widget.fetch_outside(widget.DEFAULTS)["ok"])
        with mock.patch.object(widget.subprocess, "run", side_effect=[STOPPED]) as run:  # WSL tắt: không đánh thức
            self.assertFalse(widget.fetch_outside(widget.DEFAULTS)["ok"])
        self.assertEqual(run.call_count, 1)

    def test_capacity_read_from_policy(self):
        self.assertEqual(widget.summarize({"jobs": [], "policy": {"cpu_capacity": 20.0}})["capacity"], 20.0)
        for policy in ({"cpu_capacity": 0}, {"cpu_capacity": "x"}, {}, "bad"):
            self.assertIsNone(widget.summarize({"jobs": [], "policy": policy})["capacity"])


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
            path.write_text(json.dumps({"nature": False, "natureMinutes": 0, "natureFps": 500}))
            config = widget.load_config(path)
            self.assertEqual((config["nature"], config["natureMinutes"], config["natureFps"]), (False, 1, 60))
            path.write_text(json.dumps({"nature": 1, "natureMinutes": 600, "natureFps": 1}))
            config = widget.load_config(path)
            self.assertEqual((config["nature"], config["natureMinutes"], config["natureFps"]), (True, 120, 5))
            path.write_text("[1]")
            self.assertEqual(widget.load_config(path), widget.DEFAULTS)
            path.write_text("{oops")
            self.assertEqual(widget.load_config(path), widget.DEFAULTS)


class NatureLoaderTests(unittest.TestCase):
    def test_loads_the_scene_module_next_to_the_widget(self):
        module = widget.load_nature()
        self.assertEqual(module.SCENES[0], "ocean")
        self.assertTrue(hasattr(module, "Panel"))

    def test_missing_scene_module_disables_the_scenes(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertIsNone(widget.load_nature(Path(directory)))


class FetchTests(unittest.TestCase):
    def test_fetch_parses_wsl_output_and_survives_failures(self):
        out = mock.Mock(stdout=json.dumps({"jobs": [{"state": "running"}]}).encode())
        with mock.patch.object(widget.subprocess, "run", side_effect=[RUNNING, out]) as run:
            self.assertEqual(widget.fetch(widget.DEFAULTS)["count"], 1)
        self.assertEqual(run.call_args.args[0], ["wsl.exe", "-d", "Ubuntu", "--", "bash", "-lc", "devq status --json"])
        for error in (OSError(), subprocess.TimeoutExpired("x", 1)):
            with mock.patch.object(widget.subprocess, "run", side_effect=error):
                self.assertFalse(widget.fetch(widget.DEFAULTS)["ok"])
        with mock.patch.object(widget.subprocess, "run", side_effect=[RUNNING, mock.Mock(stdout=b"nope")]):
            self.assertFalse(widget.fetch(widget.DEFAULTS)["ok"])

    def test_fetch_does_not_wake_a_stopped_distro(self):
        with mock.patch.object(widget.subprocess, "run", side_effect=[STOPPED]) as run:
            self.assertFalse(widget.fetch(widget.DEFAULTS)["ok"])
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0], ["wsl.exe", "-l", "-q", "--running"])

    def test_parse_running_and_distro_running(self):
        raw = "﻿Ubuntu\r\ndocker-desktop\r\n".encode("utf-16-le")
        self.assertEqual(widget.parse_running(raw), {"ubuntu", "docker-desktop"})
        self.assertEqual(widget.parse_running(b""), set())
        with mock.patch.object(widget.subprocess, "run", return_value=mock.Mock(stdout=raw)):
            self.assertTrue(widget.distro_running("UBUNTU"))
            self.assertFalse(widget.distro_running("Debian"))
        with mock.patch.object(widget.subprocess, "run", side_effect=OSError()):
            self.assertFalse(widget.distro_running("Ubuntu"))


if __name__ == "__main__":
    unittest.main()


class ConfigHardeningTests(unittest.TestCase):
    def load(self, **values):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps(values), encoding="utf-8")
            return widget.load_config(path)

    def test_unsafe_distro_and_command_fall_back_to_defaults(self):
        for bad in ("--exec", "-d x", "a;b", "", "x" * 80):
            self.assertEqual(self.load(distro=bad)["distro"], widget.DEFAULTS["distro"], bad)
        for bad in ("devq; rm -rf ~", "devq $(id)", "devq `id`", "devq | tee", "", "devq\nid"):
            self.assertEqual(self.load(command=bad)["command"], widget.DEFAULTS["command"], bad)

    def test_safe_values_are_kept(self):
        config = self.load(distro="Ubuntu-24.04", command="/home/u/.local/bin/devq --state-dir ~/s")
        self.assertEqual((config["distro"], config["command"]), ("Ubuntu-24.04", "/home/u/.local/bin/devq --state-dir ~/s"))
