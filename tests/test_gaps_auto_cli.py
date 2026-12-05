"""auto_cli branches: launcher discovery, service start-up, session checks, shells, rules, agents, dispatch."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from devqueue import auto_cli, integration


def parse(*argv):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action")
    auto_cli.add_parser(sub)
    return parser.parse_args(["auto", *argv])


def refused():
    error = RuntimeError("down")
    error.__cause__ = ConnectionRefusedError()
    return error


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.root / "config"), "HOME": str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        self.state = self.root / "state"
        self.state.mkdir()

    def capture(self, func, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = func(*args)
        return result, out.getvalue(), err.getvalue()

    def enable_auto(self):
        launcher = self.root / "devq"
        launcher.write_text("#!/bin/sh\nexit 0\n")
        launcher.chmod(0o755)
        rc = self.root / "bashrc"
        rc.write_text("# rc\n")
        integration.enable(launcher, self.state, rc)


class LauncherTests(Base):
    def fake_app(self):
        app = self.root / "a/b/c/app"
        (app / "devqueue").mkdir(parents=True)
        return app

    def test_missing_and_wrong_marker(self):
        app = self.fake_app()
        with mock.patch.object(auto_cli, "__file__", str(app / "devqueue/auto_cli.py")):
            with self.assertRaises(RuntimeError):
                auto_cli.installed_launcher()
            (app / ".devqueue-install").write_text(json.dumps({"app_id": "other", "format": 1}))
            with self.assertRaisesRegex(RuntimeError, "does not identify"):
                auto_cli.installed_launcher()
            (app / ".devqueue-install").write_text(json.dumps({"app_id": "devqueue-wsl", "format": 1}))
            with self.assertRaisesRegex(RuntimeError, "missing or unrelated"):
                auto_cli.installed_launcher()


class EnsureRunningTests(Base):
    def install_unit(self):
        unit = self.root / "config/systemd/user/devqueue.service"
        unit.parent.mkdir(parents=True)
        unit.write_text("# Managed by DevQueue\n[Unit]\n")

    def test_systemctl_missing_and_start_failure(self):
        self.install_unit()
        with mock.patch.object(auto_cli, "rpc", side_effect=refused()):
            with mock.patch.object(auto_cli.shutil, "which", return_value=None):
                with self.assertRaisesRegex(RuntimeError, "systemctl is unavailable"):
                    auto_cli.ensure_running(self.state)
            failed = mock.Mock(returncode=1, stderr="nope\n", stdout="")
            with mock.patch.object(auto_cli.shutil, "which", return_value="/bin/systemctl"), \
                    mock.patch.object(auto_cli.subprocess, "run", return_value=failed):
                with self.assertRaisesRegex(RuntimeError, "nope"):
                    auto_cli.ensure_running(self.state)

    def test_waits_for_readiness_then_gives_up(self):
        self.install_unit()
        ok = mock.Mock(returncode=0)
        ready = {"policy": {"backend": "systemd", "enforcement": True}}
        with mock.patch.object(auto_cli.shutil, "which", return_value="/bin/systemctl"), \
                mock.patch.object(auto_cli.subprocess, "run", return_value=ok), \
                mock.patch.object(auto_cli.time, "sleep") as sleep:
            with mock.patch.object(auto_cli, "rpc", side_effect=[refused(), refused(), ready]):
                self.assertEqual(auto_cli.ensure_running(self.state), ready)
            sleep.assert_called_once()
            with mock.patch.object(auto_cli, "rpc", side_effect=[refused()] * 3), \
                    mock.patch.object(auto_cli.time, "monotonic", side_effect=[0, 0, 99]):
                with self.assertRaisesRegex(RuntimeError, "not ready"):
                    auto_cli.ensure_running(self.state)
            with mock.patch.object(auto_cli, "rpc", side_effect=[refused(), RuntimeError("other")]):
                with self.assertRaisesRegex(RuntimeError, "not ready"):
                    auto_cli.ensure_running(self.state)


class SessionTests(Base):
    def test_needs_session_reports_inspection_errors(self):
        with mock.patch.object(auto_cli.integration, "load_auto_config", side_effect=OSError("denied")), \
                mock.patch.object(auto_cli.diag, "record") as record, \
                mock.patch.object(auto_cli, "state_directory", return_value=self.state):
            code, _, err = self.capture(auto_cli.needs_session)
        self.assertEqual(code, 2)
        self.assertIn("denied", err)
        record.assert_called_once()

    def test_shell_command_validation_and_login(self):
        with self.assertRaises(ValueError):
            auto_cli._shell_command(argparse.Namespace(shell="bash", login=False, rc_file=None))
        shell = self.root / "sh"
        shell.write_text("#!/bin/sh\n")
        shell.chmod(0o755)
        login = auto_cli._shell_command(argparse.Namespace(shell=str(shell), login=True, rc_file=None))
        self.assertEqual(login, [str(shell), "--login", "-i"])

    def test_enter_fallbacks(self):
        shell = self.root / "sh"
        shell.write_text("#!/bin/sh\n")
        shell.chmod(0o755)
        args = argparse.Namespace(shell=str(shell), login=False, rc_file=self.root / "rc")
        with mock.patch.object(auto_cli, "ensure_running", side_effect=RuntimeError("no daemon")), \
                mock.patch.object(auto_cli.os, "execvpe") as execvpe:
            code, _, err = self.capture(auto_cli.enter, self.state, args)
        self.assertEqual(code, 125)
        self.assertIn("no daemon", err)
        execvpe.assert_called_once()
        backend = mock.Mock()
        backend.return_value.run_common.side_effect = KeyboardInterrupt
        with mock.patch.object(auto_cli, "ensure_running"), mock.patch.object(auto_cli, "SystemdBackend", backend), \
                mock.patch.object(auto_cli, "load_config", return_value={}):
            with self.assertRaises(KeyboardInterrupt):
                self.capture(auto_cli.enter, self.state, args)


class DispatchTests(Base):
    def test_unmanaged_or_light_command_runs_the_real_tool(self):
        args = argparse.Namespace(tool="true", command=["--", "x"])
        with mock.patch.object(auto_cli, "resolve_real_tool", return_value="/bin/true"), \
                mock.patch.object(auto_cli.os, "execvpe") as execvpe:
            self.assertEqual(auto_cli.dispatch(self.state, args, mock.Mock()), 0)
        self.assertEqual(execvpe.call_args.args[:2], ("/bin/true", ["/bin/true", "x"]))


class RuleAndAgentTests(Base):
    def test_rule_list_variants_and_errors(self):
        with self.assertRaisesRegex(RuntimeError, "not configured"):
            auto_cli.rule_command(self.state, parse("rule", "list"))
        self.enable_auto()
        integration.edit_rules(add_rules=[{"tool": "zzz", "args": []}], add_entrypoints=[
            {"script": "a.sh", "args": ["go"]}, {"script": "b.sh", "args": []}])
        _, out, _ = self.capture(auto_cli.rule_command, self.state, parse("rule", "list"))
        self.assertIn("rule        zzz  (every call)", out)
        self.assertIn("entrypoint  a.sh  go", out)
        self.assertIn("entrypoint  b.sh  (every call)", out)
        _, out, _ = self.capture(auto_cli.rule_command, self.state, parse("rule", "list", "--json"))
        self.assertIn('"entrypoints"', out)

    def test_rule_import_and_add_errors(self):
        self.enable_auto()
        bad = self.root / "bad.json"
        bad.write_text("[1]")
        with self.assertRaisesRegex(ValueError, "JSON object"):
            auto_cli.rule_command(self.state, parse("rule", "import", str(bad)))
        with self.assertRaisesRegex(ValueError, "Give TOOL"):
            auto_cli.rule_command(self.state, parse("rule", "add"))

    def test_agents_enable_disable_status(self):
        with self.assertRaisesRegex(RuntimeError, "Enable automatic mode"):
            auto_cli.agents_command(self.state, parse("agents", "enable"))
        self.enable_auto()
        with mock.patch.object(auto_cli, "installed_launcher", return_value=self.root / "devq"):
            _, out, _ = self.capture(auto_cli.agents_command, self.state, parse("agents", "enable"))
        self.assertIn("Queue guard registered", out)
        _, out, _ = self.capture(auto_cli.agents_command, self.state, parse("agents", "status"))
        self.assertIn("registered", out)
        _, out, _ = self.capture(auto_cli.agents_command, self.state, parse("agents", "status", "--json"))
        self.assertTrue(json.loads(out))
        with mock.patch("devqueue.agents.status", return_value=[
                    {"agent": "codex", "installed": False, "path": "p", "error": "bad json"}]):
            _, out, _ = self.capture(auto_cli.agents_command, self.state, parse("agents", "status"))
        self.assertIn("ERROR: bad json", out)
        _, out, _ = self.capture(auto_cli.agents_command, self.state, parse("agents", "disable"))
        self.assertIn("Queue guard removed", out)
        _, out, _ = self.capture(auto_cli.agents_command, self.state, parse("agents", "disable"))
        self.assertIn("was not registered", out)


class HandleTests(Base):
    def test_routes(self):
        run = mock.Mock()
        with mock.patch.object(auto_cli, "needs_session", return_value=1):
            self.assertEqual(auto_cli.handle(self.state, parse("needs-session"), run), 1)
        with mock.patch.object(auto_cli, "enter", return_value=4):
            self.assertEqual(auto_cli.handle(self.state, parse("enter", "--shell", "/bin/sh"), run), 4)
        with mock.patch.object(auto_cli, "agents_command", return_value=5):
            self.assertEqual(auto_cli.handle(self.state, parse("agents", "status"), run), 5)
        with mock.patch.object(auto_cli, "rule_command", return_value=6):
            self.assertEqual(auto_cli.handle(self.state, parse("rule", "list"), run), 6)
        with mock.patch.object(auto_cli, "dispatch", side_effect=ValueError("x")), \
                mock.patch.object(auto_cli.diag, "record") as record:
            with self.assertRaises(ValueError):
                auto_cli.handle(self.state, parse("dispatch", "--tool", "t", "--", "a"), run)
        record.assert_called_once()

    def test_enable_disable_status(self):
        launcher = self.root / "devq"
        with mock.patch.object(auto_cli, "installed_launcher", return_value=launcher), \
                mock.patch.object(auto_cli, "ensure_running"), \
                mock.patch.object(auto_cli.integration, "enable", return_value={"rc_file": "rc"}):
            _, out, _ = self.capture(auto_cli.handle, self.state, parse("enable"), mock.Mock())
        self.assertIn("Automatic mode enabled", out)
        with mock.patch.object(auto_cli.integration, "disable") as disable:
            _, out, _ = self.capture(auto_cli.handle, self.state, parse("disable"), mock.Mock())
        disable.assert_called_once()
        data = {"enabled": True, "rc_file": "rc", "state_dir": "s", "shim_dir": "d", "tools": ["npm", "pytest"]}
        with mock.patch.object(auto_cli.integration, "status", return_value=data):
            _, out, _ = self.capture(auto_cli.handle, self.state, parse("status"), mock.Mock())
            self.assertIn("Tools: npm, pytest", out)
            _, out, _ = self.capture(auto_cli.handle, self.state, parse("status", "--json"), mock.Mock())
            self.assertEqual(json.loads(out)["enabled"], True)


if __name__ == "__main__":
    unittest.main()
