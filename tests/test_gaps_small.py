"""Branches of the small modules that the behavioural tests do not reach."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from devqueue import agent_hook, agents, outside
from devqueue.queueing import QueueStore


class AgentHookGapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.shims = Path(self.tmp.name) / "shims"
        self.shims.mkdir()
        self.config = {"enabled": True, "shim_dir": str(self.shims), "rules": []}
        self.env = {"PATH": f"{self.shims}:/usr/bin:/bin"}

    def verdict(self, command, config=None):
        return agent_hook.evaluate(command, config or self.config, self.env)

    def test_grouping_wrappers_and_timeout_forms_are_seen_through(self):
        gate = "bash scripts/dev-task.sh gate"
        for command in (f"({gate})", f"{{ {gate}; }}", f"env FOO=1 {gate}", f"nohup {gate}", f"time {gate}",
                        f"timeout 600 {gate}", f"timeout -k 5 600 {gate}", f"timeout -s KILL 10 {gate}",
                        f"command {gate}", f"FOO=1 nice -- {gate}"):
            with self.subTest(command):
                self.assertIsNotNone(self.verdict(command))

    def test_managed_segments_and_dangling_shell_flag_pass(self):
        self.assertIsNone(self.verdict("true && devq run -- bash scripts/dev-task.sh gate"))
        self.assertIsNone(self.verdict("bash -c"))
        self.assertIsNone(self.verdict("timeout 5"))

    def test_unbalanced_nested_script_text_fails_open(self):
        self.assertIsNone(self.verdict('bash -c "echo \'unbalanced"'))

    def test_recursion_depth_is_bounded(self):
        self.assertIsNone(agent_hook._inspect(["bash", "scripts/dev-task.sh", "gate"], self.config, self.shims,
                                              "/usr/bin", dict(agent_hook.DEFAULT_ENTRYPOINTS), depth=4))
        self.assertIsNone(agent_hook._inspect([], self.config, self.shims, "/usr/bin", {}))

    def test_junk_entrypoint_entries_are_ignored(self):
        config = dict(self.config, entrypoints=["x", {"script": 5}, {"script": "make-all.sh", "args": []}])
        self.assertIsNotNone(self.verdict("bash make-all.sh", config))
        self.assertIsNone(self.verdict("ls", config))

    def test_shim_lookup_when_tool_is_nowhere_or_the_filesystem_misbehaves(self):
        self.assertFalse(agent_hook._shim_effective("nonexistent-tool-xyz", self.shims, "/nowhere:/also/nowhere"))
        with mock.patch.object(Path, "resolve", side_effect=OSError("boom")):
            self.assertFalse(agent_hook._shim_effective("sh", self.shims, "/bin"))

    def test_an_internal_os_error_fails_open(self):
        with mock.patch.object(agent_hook, "_verdict_for_text", side_effect=OSError("boom")):
            self.assertIsNone(self.verdict("bash scripts/dev-task.sh gate"))


class AgentsGapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        (self.home / ".claude").mkdir()
        self.settings = self.home / ".claude/settings.json"

    def test_malformed_configuration_is_rejected_before_writing(self):
        self.settings.write_text("[1]")
        with self.assertRaisesRegex(ValueError, "not a JSON object"):
            agents.enable(self.home, Path("/x/devq"), Path("/x/s"))
        self.settings.write_text(json.dumps({"hooks": []}))
        with self.assertRaisesRegex(ValueError, "not an object"):
            agents.enable(self.home, Path("/x/devq"), Path("/x/s"))
        self.settings.write_text("{}")
        with mock.patch.object(agents, "MAX_BYTES", 1):
            self.settings.write_text(json.dumps({"x": "y" * 50}))
            with self.assertRaisesRegex(ValueError, "unexpectedly large"):
                agents.enable(self.home, Path("/x/devq"), Path("/x/s"))

    def test_disable_without_files_or_without_our_entry_changes_nothing(self):
        self.assertEqual(agents.disable(self.home), [])
        self.settings.write_text(json.dumps({"theme": "dark"}))
        self.assertEqual(agents.disable(self.home), [])
        self.assertEqual(json.loads(self.settings.read_text()), {"theme": "dark"})

    def test_status_reports_unreadable_configuration(self):
        self.settings.write_text("{broken")
        item = agents.status(self.home)[0]
        self.assertFalse(item["installed"])
        self.assertTrue(item["error"])


class OutsideGapTests(unittest.TestCase):
    def test_snapshot_skips_processes_that_vanish(self):
        real = os.listdir
        with mock.patch.object(outside.os, "listdir", side_effect=lambda p: [*real(p), "999999999"]):
            self.assertNotIn(999999999, outside._snapshot())

    def test_sample_ignores_new_and_idle_processes(self):
        def snap(include_new, ticks):
            data = {1: (ticks, "0::/init.scope", "idle", "idle", 0)}
            if include_new:
                data[2] = (50, "0::/init.scope", "new", "new", 0)
            return data
        with mock.patch.object(outside, "_snapshot", side_effect=[snap(False, 5), snap(True, 5)]), \
                mock.patch.object(outside.time, "sleep"):
            data = outside.sample(0.0, 1.0)
        self.assertEqual((data["outside_cpu_percent"], data["groups"]), (0.0, []))
        self.assertIsNone(outside.summary_line(data))


class QueueGapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "state"
        self.store = QueueStore(self.state)

    def job(self, **kwargs):
        return self.store.add_job("s", ["true"], self.tmp.name, {"PATH": "/bin"}, **kwargs)

    def reload_with(self, document):
        (self.state / "jobs.json").write_text(json.dumps(document))
        return QueueStore(self.state)

    def test_corrupt_state_files_are_refused(self):
        record = self.job().snapshot()
        for document, message in (([], "Unsupported"), ({"version": 99, "jobs": []}, "Unsupported"),
                                  ({"version": 1, "jobs": "x"}, "Invalid jobs"),
                                  ({"version": 1, "jobs": ["x"]}, "Invalid job record"),
                                  ({"version": 1, "jobs": [dict(record, state="bogus")]}, "Invalid or duplicate"),
                                  ({"version": 1, "jobs": [record, record]}, "Invalid or duplicate")):
            with self.subTest(message, document=str(document)[:40]):
                with self.assertRaisesRegex(ValueError, message):
                    self.reload_with(document)

    def test_terminal_jobs_reload_unchanged(self):
        record = dict(self.job().snapshot(), state="succeeded", exit_code=0)
        store = self.reload_with({"version": 1, "jobs": [record]})
        self.assertEqual(store.get_job(record["id"]).state, "succeeded")

    def test_add_job_validation(self):
        bad = [dict(session=" "), dict(command=[]), dict(command=["a\0b"]), dict(memory_bytes=0),
               dict(memory_bytes=True), dict(env={"A": 1}), dict(timeout_seconds=0), dict(timeout_seconds=float("inf"))]
        for override in bad:
            args = dict(session="s", command=["true"], cwd=self.tmp.name, env={"PATH": "/bin"})
            args.update(override)
            with self.subTest(override), self.assertRaises(ValueError):
                self.store.add_job(**args)

    def test_update_job_rejects_unknown_fields_bad_states_and_a_second_runner(self):
        first, second = self.job(), self.job()
        with self.assertRaisesRegex(ValueError, "Unknown or immutable"):
            self.store.update_job(first.id, nonsense=1)
        with self.assertRaisesRegex(ValueError, "Invalid job state"):
            self.store.update_job(first.id, state="bogus")
        self.store.update_job(first.id, state="running")
        with self.assertRaisesRegex(RuntimeError, "exclusive slot"):
            self.store.update_job(second.id, state="running")


if __name__ == "__main__":
    unittest.main()
