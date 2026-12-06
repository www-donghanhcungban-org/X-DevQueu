import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from devqueue import agent_hook, auto_cli, cli
from devqueue.common import bypass_enabled, set_bypass


def cli_status_fixture():
    return {"version": "x", "policy": {"backend": "plain-test", "heavy_cpu_percent": 90, "common_cpu_percent": 10},
            "memory": {"available": 1, "heavy_cap": 1, "common_cap": 1, "reserve": 1}, "jobs": []}


class BypassTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.state = Path(self.dir.name)
        self.addCleanup(self.dir.cleanup)

    def test_flag_roundtrip(self):
        self.assertFalse(bypass_enabled(self.state))
        set_bypass(self.state, True)
        self.assertTrue(bypass_enabled(self.state))
        set_bypass(self.state, False)
        set_bypass(self.state, False)
        self.assertFalse(bypass_enabled(self.state))
        self.assertFalse(bypass_enabled(None))

    def test_cli_off_on(self):
        with mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(cli.main(["--state-dir", str(self.state), "off"]), 0)
            self.assertTrue(bypass_enabled(self.state))
            self.assertEqual(cli.main(["--state-dir", str(self.state), "on"]), 0)
        self.assertFalse(bypass_enabled(self.state))

    def test_run_executes_directly_when_off(self):
        set_bypass(self.state, True)
        args = mock.Mock(command=["--", "echo", "hi"])
        with mock.patch("os.execvpe") as execute, mock.patch("sys.stderr", io.StringIO()):
            cli._run(self.state, args)
        self.assertEqual(execute.call_args[0][:2], ("echo", ["echo", "hi"]))

    def test_status_text_mentions_off(self):
        status = dict(cli_status_fixture())
        status["bypass"] = True
        with mock.patch("sys.stdout", io.StringIO()) as out:
            cli._print_status(status)
        self.assertIn("COORDINATION OFF", out.getvalue())

    def test_status_json_reports_bypass_when_daemon_down(self):
        set_bypass(self.state, True)
        with mock.patch("sys.stdout", io.StringIO()) as out, mock.patch("sys.stderr", io.StringIO()) as err:
            code = cli.main(["--state-dir", str(self.state), "status", "--json"])
        self.assertEqual(code, 1)
        self.assertIn("DevQueue is not running", err.getvalue())  # setup_wsl.py relies on this
        self.assertIs(json.loads(out.getvalue())["bypass"], True)
        with mock.patch("sys.stderr", io.StringIO()) as err:
            self.assertEqual(cli.main(["--state-dir", str(self.state), "status"]), 1)
        self.assertIn("not running", err.getvalue())

    def test_hook_allows_when_off(self):
        config = {"enabled": True, "state_dir": str(self.state)}
        payload = {"tool_input": {"command": "scripts/dev-task.sh gate-fast"}}
        self.assertIsNotNone(agent_hook.decide(payload, config, {}))
        set_bypass(self.state, True)
        self.assertIsNone(agent_hook.decide(payload, config, {}))


if __name__ == "__main__":
    unittest.main()
