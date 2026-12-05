"""Last partial branches in autorun, auto_cli status output and the CLI status command."""
import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from devqueue import auto_cli, autorun, cli


class LastBranchTests(unittest.TestCase):
    def test_make_options_with_inline_values(self):
        self.assertTrue(autorun._make_task(("--directory=sub", "test")))
        self.assertTrue(autorun._make_task(("-C", "sub", "test")))

    def test_sync_shims_does_nothing_while_disabled(self):
        with mock.patch.object(auto_cli.integration, "load_auto_config", return_value={"enabled": False}), \
                mock.patch.object(auto_cli.integration, "enable") as enable:
            auto_cli._sync_shims(Path("/x"))
        enable.assert_not_called()

    def test_auto_status_skips_missing_fields(self):
        args = mock.Mock(auto_action="status", json=False)
        out = io.StringIO()
        with mock.patch.object(auto_cli.integration, "status", return_value={"enabled": False, "state_dir": "s"}), \
                contextlib.redirect_stdout(out):
            auto_cli.handle(Path("/x"), args, mock.Mock())
        text = out.getvalue()
        self.assertIn("state_dir: s", text)
        self.assertNotIn("rc_file", text)
        self.assertNotIn("Tools:", text)

    def test_plain_status_without_outside_sampling(self):
        status = {"version": "t", "jobs": [], "policy": {"backend": "plain-test", "heavy_cpu_percent": 70, "common_cpu_percent": 30},
                  "memory": {"available": 1, "heavy_cap": 1, "common_cap": 1, "reserve": 1}}
        out = io.StringIO()
        with mock.patch("devqueue.cli.rpc", return_value=status), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["--state-dir", "/x", "status"]), 0)
        self.assertNotIn("outside the queue", out.getvalue())


if __name__ == "__main__":
    unittest.main()
