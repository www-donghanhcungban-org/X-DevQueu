import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from devqueue import server
from devqueue.autorun import DEFAULT_TOOLS
from devqueue.integration import _shim


class ShimFallbackTests(unittest.TestCase):
    def test_missing_launcher_runs_the_real_tool_without_shim_dir(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            shims, real = root / "shims", root / "real"
            shims.mkdir(), real.mkdir()
            (real / "mytool").write_text('#!/bin/sh\necho REAL "$@"\n')
            (real / "mytool").chmod(0o755)
            shim = shims / "mytool"
            shim.write_text(_shim(root / "missing-devq", root / "state", "mytool", shims))
            shim.chmod(0o755)
            result = subprocess.run([str(shim), "a b", "$x"], capture_output=True, text=True,
                                    env={"PATH": f"{shims}:{real}:/usr/bin:/bin"})
        self.assertEqual((result.returncode, result.stdout), (0, "REAL a b $x\n"))

    def test_git_has_no_default_shim(self):
        self.assertNotIn("git", DEFAULT_TOOLS)


class TimeoutDefaultTests(unittest.TestCase):
    def test_config_default_applies_when_client_sends_none(self):
        with tempfile.TemporaryDirectory() as raw:
            daemon = server.Daemon(Path(raw) / "s", "plain-test", {"default_timeout_seconds": 77})
            base = {"action": "submit", "command": ["true"], "cwd": raw, "env": {}}
            self.addCleanup(daemon.lock_file.close)
            self.assertEqual(daemon.handle(base)["timeout_seconds"], 77.0)
            self.assertEqual(daemon.handle({**base, "timeout": None})["timeout_seconds"], 77.0)
            self.assertEqual(daemon.handle({**base, "timeout": 5})["timeout_seconds"], 5.0)
            with self.assertRaises(ValueError):
                daemon.handle({**base, "timeout": "5"})


class StatusLockTests(unittest.TestCase):
    def test_metrics_run_outside_the_queue_lock(self):
        with tempfile.TemporaryDirectory() as raw:
            daemon = server.Daemon(Path(raw) / "s", "plain-test", {})
            self.addCleanup(daemon.lock_file.close)
            job = daemon.store.add_job("A", ["true"], raw, {})
            daemon.store.update_job(job.id, state="running")
            seen = []
            def probe(_job):
                seen.append(daemon.store.condition._is_owned())
                return {}
            with mock.patch.object(daemon.backend, "metrics", probe):
                daemon.status()
            daemon.store.update_job(job.id, state="failed")
        self.assertEqual(seen, [False])


if __name__ == "__main__":
    unittest.main()
