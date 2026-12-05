import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from devqueue import auto_cli, cli, diag, server


class DiagTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "s"

    def test_record_is_private_json_without_leaking_arguments(self):
        diag.record(self.state, "dispatch_error", tool="npm", error="boom " * 1000)
        path = diag.log_path(self.state)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        entry = json.loads(path.read_text())
        self.assertEqual((entry["event"], entry["tool"]), ("dispatch_error", "npm"))
        self.assertLessEqual(len(entry["error"]), diag.MAX_FIELD)

    def test_rotation_keeps_one_backup_and_tail_reads_both(self):
        with mock.patch.object(diag, "MAX_BYTES", 200):
            for index in range(12):
                diag.record(self.state, "e", n=index)
        self.assertTrue((self.state / "devq.log.1").exists())
        lines = diag.tail(self.state, 100)
        self.assertEqual(json.loads(lines[-1])["n"], "11")
        self.assertEqual(len(diag.tail(self.state, 2)), 2)

    def test_logging_failure_never_raises(self):
        blocker = Path(self.tmp.name) / "file"
        blocker.write_text("x")
        diag.record(blocker / "nested", "e")  # parent is a file: must be swallowed

    def test_dispatch_error_is_logged_and_reraised(self):
        args = mock.Mock(auto_action="dispatch", tool="npm")
        with mock.patch.object(auto_cli, "dispatch", side_effect=RuntimeError("no daemon")):
            with self.assertRaises(RuntimeError):
                auto_cli.handle(self.state, args, None)
        entry = json.loads(diag.tail(self.state)[-1])
        self.assertEqual((entry["event"], entry["tool"], entry["error"]), ("dispatch_error", "npm", "no daemon"))

    def test_daemon_error_logged_once_per_distinct_message(self):
        daemon = server.Daemon(self.state, "plain-test", {})
        self.addCleanup(daemon.lock_file.close)
        daemon.fatal_error = "Scheduling stopped: x"
        daemon.fatal_error = "Scheduling stopped: x"
        daemon.fatal_error = ""
        self.assertEqual([json.loads(l)["event"] for l in diag.tail(self.state)], ["daemon_error"])

    def test_cli_diag_prints_entries_or_a_hint(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main(["--state-dir", str(self.state), "diag"]), 0)
        self.assertIn("No diagnostic entries", out.getvalue())
        diag.record(self.state, "enter_fallback", error="x")
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["--state-dir", str(self.state), "diag", "--lines", "5"])
        self.assertIn("enter_fallback", out.getvalue())


if __name__ == "__main__":
    unittest.main()
