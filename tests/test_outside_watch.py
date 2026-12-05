"""Always-on watcher: origin tracing, burst logging, summary and the watcher service unit."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock

from devqueue import cli, diag, outside


def group(pid, name="python3", cpu=900.0):
    return {"name": name, "cpu_percent": cpu, "processes": 16, "rss_bytes": 3 * 2 ** 20, "example": "python3 -m unittest x y z w",
            "cgroup": "init.scope", "top_pid": pid}


class OriginTests(unittest.TestCase):
    def test_chain_of_a_live_process_and_missing_process(self):
        chain = outside.origin(os.getpid())
        self.assertTrue(chain)
        self.assertLessEqual(len(chain), 8)
        self.assertEqual(outside.origin(2 ** 30), [])
        self.assertEqual(len(outside.origin(os.getpid(), depth=1)), 1)

    def test_init_is_the_end_of_the_chain(self):
        self.assertEqual(len(outside.origin(1)), 1)

    def test_root_cause_skips_wrappers(self):
        chain = ["python3 -m unittest t", "bash -c if", "xargs -r -P 20", "bash /w/scripts/dev-task.sh gate-fast"]
        self.assertEqual(outside._root_cause(chain), "bash /w/scripts/dev-task.sh gate-fast")
        self.assertEqual(outside._root_cause(chain + ["bash /w/hooks/guard.sh"]), "bash /w/hooks/guard.sh")
        self.assertEqual(outside._root_cause(["bash -c x", "xargs -P 2", "bash -x"]), "bash -x")
        self.assertEqual(outside._root_cause(["bash -lc x"]), "bash -lc x")
        self.assertEqual(outside._root_cause([]), "?")
        self.assertTrue(outside._is_wrapper(""))
        self.assertTrue(outside._is_wrapper("bash -lc x"))
        self.assertFalse(outside._is_wrapper("bash --norc script.sh"))
        self.assertEqual(outside._root_cause(["", "python3 a"]), "python3 a")

    def test_short_keeps_only_the_first_words(self):
        self.assertEqual(outside._short("a b c d e f"), "a b c d")


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)

    def run_watch(self, results):
        stop = threading.Event()
        calls = iter(results)

        def sampler(interval, threshold):
            try:
                data = next(calls)
            except StopIteration:
                stop.set()
                return {"groups": []}
            return {"groups": data}
        outside.watch(self.state, 0, 100.0, stop=stop, sampler=sampler)

    def events(self):
        return [json.loads(line) for line in diag.tail(self.state, 100, outside.LOG_NAME)]

    def test_each_burst_is_logged_once_and_again_after_it_ends(self):
        me = os.getpid()
        self.run_watch([[group(me)], [group(me)], [], [group(me)], [group(2 ** 30, "node")]])
        events = self.events()
        self.assertEqual([e["program"] for e in events], ["python3", "python3", "node"])
        self.assertEqual(events[0]["cpu_percent"], "900")
        self.assertEqual(events[0]["cwd"], os.getcwd())
        self.assertEqual(events[2]["cwd"], "?")
        self.assertEqual(events[2]["root"], "?")

    def test_summary(self):
        self.assertIn("No outside", outside.summarize(self.state))
        me = os.getpid()
        self.run_watch([[group(me)], [], [group(me)], [], [group(2 ** 30, "node", 400.0)]])
        with open(self.state / outside.LOG_NAME, "a") as stream:
            stream.write("not json\n" + json.dumps({"event": "other"}) + "\n")
        text = outside.summarize(self.state)
        self.assertIn("python3", text)
        self.assertRegex(text, r"\n\s+2\s+900\s+python3")
        self.assertEqual(len(outside.summarize(self.state, limit=1).splitlines()), 2)


class SampleTopPidTests(unittest.TestCase):
    def test_top_pid_is_the_busiest_member(self):
        before = {1: (0, "0::/a", "py", "py a", 4096), 2: (0, "0::/a", "py", "py b", 4096), 3: (0, "0::/a", "py", "py c", 4096)}
        after = {1: (50, "0::/a", "py", "py a", 4096), 2: (200, "0::/a", "py", "py b", 4096), 3: (100, "0::/a", "py", "py c", 4096)}
        with mock.patch.object(outside, "_snapshot", side_effect=[before, after]), \
                mock.patch.object(outside, "_age", return_value=100.0), \
                mock.patch.object(outside.time, "sleep"), mock.patch.object(outside, "HZ", 100):
            data = outside.sample(1.0, 0)
        self.assertEqual(data["groups"][0]["top_pid"], 2)
        self.assertNotIn("_top", data["groups"][0])


class MinAgeAndThresholdTests(unittest.TestCase):
    SNAP_BEFORE = {1: (0, "0::/a", "old", "old", 4096), 2: (0, "0::/a", "young", "young", 4096)}
    SNAP_AFTER = {1: (60, "0::/a", "old", "old", 4096), 2: (90, "0::/a", "young", "young", 4096)}

    def run_sample(self, ages, threshold=50.0):
        with mock.patch.object(outside, "_snapshot", side_effect=[self.SNAP_BEFORE, self.SNAP_AFTER]), \
                mock.patch.object(outside, "_age", side_effect=lambda pid: ages[pid]), \
                mock.patch.object(outside.time, "sleep"), mock.patch.object(outside, "HZ", 100):
            return outside.sample(1.0, threshold)

    def test_processes_younger_than_five_seconds_are_ignored(self):
        data = self.run_sample({1: 60.0, 2: 4.9})
        self.assertEqual([g["name"] for g in data["groups"]], ["old"])

    def test_unknown_age_is_kept_and_five_seconds_counts(self):
        data = self.run_sample({1: 5.0, 2: None})
        self.assertEqual({g["name"] for g in data["groups"]}, {"old", "young"})

    def test_default_threshold_is_fifty_inclusive(self):
        self.assertEqual(self.run_sample({1: 60.0, 2: 60.0}, threshold=60.0)["groups"][0]["name"], "young")
        self.assertEqual([g["name"] for g in self.run_sample({1: 60.0, 2: 60.0})["groups"]], ["young", "old"])
        self.assertEqual(outside.sample.__defaults__[1], 50.0)

    def test_idle_memory_hog_is_reported_and_small_idle_process_is_not(self):
        big, small = 5 * 2 ** 30, 100 * 2 ** 20
        before = {1: (0, "0::/a", "hog", "hog", big), 2: (0, "0::/a", "tiny", "tiny", small)}
        after = {1: (0, "0::/a", "hog", "hog", big), 2: (0, "0::/a", "tiny", "tiny", small)}
        with mock.patch.object(outside, "_snapshot", side_effect=[before, after]), \
                mock.patch.object(outside, "_age", return_value=60.0), \
                mock.patch.object(outside.time, "sleep"):
            data = outside.sample(1.0)
        self.assertEqual([g["name"] for g in data["groups"]], ["hog"])
        self.assertIn("5.0GiB", outside.summary_line(data))
        self.assertNotIn("GiB", outside.summary_line({"outside_cpu_percent": 90.0, "groups": [group(1)]}))

    def test_real_age_of_this_process_and_vanished_pid(self):
        self.assertGreaterEqual(outside._age(os.getpid()), 0.0)
        self.assertIsNone(outside._age(999999999))


class CliTests(unittest.TestCase):
    def test_summary_and_watch_dispatch(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch("devqueue.outside.summarize", return_value="TABLE") as summary:
            self.assertEqual(cli.main(["--state-dir", "/x", "outside", "--summary", "--lines", "3"]), 0)
        summary.assert_called_once_with(Path("/x"), 3)
        with mock.patch("devqueue.outside.watch") as watch:
            self.assertEqual(cli.main(["--state-dir", "/x", "outside", "--watch", "--interval", "5"]), 0)
        watch.assert_called_once_with(Path("/x"), 5.0, 50.0)

    def test_watcher_service_unit(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp}), \
                mock.patch("devqueue.cli.shutil.which", return_value="/bin/systemctl"), \
                mock.patch("devqueue.cli.subprocess.run") as run, mock.patch("devqueue.integration.disable") as disable, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            unit = Path(tmp) / "systemd/user/devqueue-watch.service"
            self.assertEqual(cli.main(["--state-dir", "/x", "watch-service-uninstall"]), 0)  # nothing installed
            self.assertEqual(cli.main(["--state-dir", "/x", "watch-service-install"]), 0)
            text = unit.read_text()
            self.assertIn("outside", text)
            self.assertIn("--watch", text)
            self.assertIn("DevQueue outside-load watcher", text)
            self.assertEqual(cli.main(["--state-dir", "/x", "watch-service-uninstall"]), 0)
            self.assertFalse(unit.exists())
            disable.assert_not_called()  # only the main service switches automatic mode off
            self.assertIn("devqueue-watch.service removed", out.getvalue())
            self.assertGreaterEqual(run.call_count, 4)


if __name__ == "__main__":
    unittest.main()
