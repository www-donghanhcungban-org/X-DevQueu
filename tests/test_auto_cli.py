from __future__ import annotations

from contextlib import contextmanager, redirect_stderr
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from devqueue import auto_cli, cli


class ExecReplaced(BaseException):
    """A successful exec never returns to the dispatching code."""


class AutomaticRuntimeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="devq-auto-cli-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.state = self.root / "state"
        self.state.mkdir()
        self.config_home = self.root / "config"
        self.shims = self.config_home / "devqueue/auto/bin"
        self.shims.mkdir(parents=True)
        self.tools = self.root / "toolchain/bin"
        self.tools.mkdir(parents=True)
        self.config = {
            "enabled": True, "state_dir": str(self.state),
            "shim_dir": str(self.shims), "rules": [],
        }
        self.status = {"policy": {"backend": "systemd", "enforcement": True}}
        self.env = {"PATH": str(self.tools) + os.pathsep + str(self.shims),
                    "XDG_CONFIG_HOME": str(self.config_home)}

    def executable(self, name):
        path = self.tools / name
        path.write_text("#!/bin/sh\nexit 0\n")
        path.chmod(0o755)
        return path

    def offline_error(self):
        error = RuntimeError("DevQueue is not running")
        error.__cause__ = FileNotFoundError("queue.sock")
        return error

    def shell_args(self):
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("Automatic shell integration requires Bash")
        return SimpleNamespace(shell=bash, login=False, rc_file=self.root / "bash rc")

    @contextmanager
    def enter_mocks(self, behavior):
        backend = mock.Mock()
        backend.run_common.side_effect = behavior
        with mock.patch.object(auto_cli, "ensure_running", return_value=self.status), \
                mock.patch.object(auto_cli, "load_config", return_value={}), \
                mock.patch.object(auto_cli, "SystemdBackend", return_value=backend), \
                mock.patch.object(auto_cli.os, "execvpe", side_effect=ExecReplaced) as execute, \
                redirect_stderr(io.StringIO()):
            yield backend, execute

    def test_parser_preserves_dispatch_delimiters_and_routes_the_auto_handler(self):
        arguments = ["--state-dir", str(self.state), "auto", "dispatch", "--tool", "npm",
                     "--", "test", "--", "literal with spaces", ""]
        parsed = cli.parser().parse_args(arguments)
        self.assertEqual(parsed.command, ["--", "test", "--", "literal with spaces", ""])
        self.assertEqual(parsed.tool, "npm")
        enable = cli.parser().parse_args(["auto", "enable", "--rc-file", str(self.root / "rc")])
        self.assertEqual(enable.rc_file, self.root / "rc")
        enter = cli.parser().parse_args(["auto", "enter", "--shell", "/bin/bash", "--login"])
        self.assertTrue(enter.login)
        with mock.patch.object(auto_cli, "handle", return_value=29) as handle:
            self.assertEqual(cli.main(arguments), 29)
        self.assertEqual(handle.call_args.args[0], self.state)
        self.assertEqual(handle.call_args.args[1].command, parsed.command)
        self.assertIs(handle.call_args.args[2], cli._run)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stopped:
            cli.parser().parse_args(["auto"])
        self.assertEqual(stopped.exception.code, 2)

    def test_real_passthrough_preserves_argv_stdin_cwd_environment_and_exit(self):
        tool = self.tools / "git"
        tool.write_text(
            "#!" + sys.executable + "\n"
            "import json, os, sys\n"
            "print(json.dumps({'argv': sys.argv[1:], 'stdin': sys.stdin.read(), "
            "'cwd': os.getcwd(), 'sentinel': os.environ['AUTO_SENTINEL'], "
            "'path': os.environ['PATH']}))\n"
            "raise SystemExit(37)\n"
        )
        tool.chmod(0o755)
        alias = self.root / "shim-alias"
        alias.symlink_to(self.shims, target_is_directory=True)
        literal = ["commit", "--", "", "name with spaces", "$(literal)", "semi;colon", "Đồng hành\nline"]
        child = """
import json, os
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from devqueue import auto_cli
config = json.loads(os.environ['AUTO_CASE_CONFIG'])
args = SimpleNamespace(tool='git', command=['--', *json.loads(os.environ['AUTO_CASE_ARGV'])])
def forbidden(*args, **kwargs):
    raise AssertionError('A pass-through command must not contact or enter the heavy queue')
with mock.patch.object(auto_cli.integration, 'load_auto_config', return_value=config), \
     mock.patch.object(auto_cli, 'ensure_running', side_effect=forbidden):
    auto_cli.dispatch(Path(os.environ['AUTO_CASE_STATE']), args, forbidden)
raise AssertionError('Pass-through must replace the dispatcher')
"""
        for config in (self.config, {**self.config, "enabled": False}, None):
            with self.subTest(enabled=config and config["enabled"]):
                environment = {
                    **os.environ, "PYTHONPATH": str(Path(cli.__file__).resolve().parent.parent),
                    "XDG_CONFIG_HOME": str(self.config_home),
                    "PATH": os.pathsep.join(map(str, (self.tools, alias, self.shims))),
                    "AUTO_CASE_CONFIG": json.dumps(config), "AUTO_CASE_ARGV": json.dumps(literal),
                    "AUTO_CASE_STATE": str(self.state), "AUTO_SENTINEL": "keep literal $VALUE",
                }
                result = subprocess.run(
                    [sys.executable, "-B", "-c", child], input="stdin stays open\nsecond line\n",
                    text=True, capture_output=True, cwd=self.root, env=environment, timeout=10,
                )
                self.assertEqual(result.returncode, 37, result.stderr)
                actual = json.loads(result.stdout)
                self.assertEqual(actual["argv"], literal)
                self.assertEqual(actual["stdin"], "stdin stays open\nsecond line\n")
                self.assertEqual(actual["cwd"], str(self.root))
                self.assertEqual(actual["sentinel"], "keep literal $VALUE")
                expected_path = str(self.tools)
                if config and config["enabled"]:
                    expected_path = str(self.shims) + os.pathsep + expected_path
                self.assertEqual(actual["path"], expected_path)

    def test_heavy_dispatch_delegates_unchanged_nested_arguments_to_run(self):
        real = self.executable("npm")
        literal = ["test", "--", "", "argument with spaces", "semi;colon", "$(literal)"]
        arguments = SimpleNamespace(tool="npm", command=["--", *literal])
        run = mock.Mock(return_value=19)
        with mock.patch.dict(os.environ, {**self.env, "DEVQUEUE_JOB_ID": "existing-grant"}, clear=True), \
                mock.patch.object(auto_cli.integration, "load_auto_config", return_value=self.config), \
                mock.patch.object(auto_cli, "ensure_running", return_value=self.status) as ensure, \
                mock.patch.object(auto_cli.os, "execvpe") as execute:
            self.assertEqual(auto_cli.dispatch(self.state, arguments, run), 19)
            ensure.assert_called_once_with(self.state)
            self.assertEqual(os.environ["DEVQUEUE_JOB_ID"], "existing-grant")
            self.assertEqual(os.environ["PATH"], str(self.shims) + os.pathsep + str(self.tools))
        execute.assert_not_called()
        run.assert_called_once()
        passed_state, passed_args = run.call_args.args
        self.assertEqual(passed_state, self.state)
        self.assertEqual(vars(passed_args), {
            "command": [str(real), *literal], "session": None, "memory": None,
            "timeout": 1800.0, "detach": False,
        })
        self.assertEqual(arguments.command, ["--", *literal])

    def test_heavy_command_cannot_bypass_a_missing_daemon_or_wrong_state_directory(self):
        self.executable("npm")
        for mismatch in (False, True):
            config = {**self.config, "state_dir": str(self.root / "another-state")} if mismatch else self.config
            with self.subTest(mismatch=mismatch), \
                    mock.patch.dict(os.environ, self.env, clear=True), \
                    mock.patch.object(auto_cli.integration, "load_auto_config", return_value=config), \
                    mock.patch.object(auto_cli, "ensure_running", side_effect=RuntimeError("daemon unavailable")) as ensure, \
                    mock.patch.object(auto_cli.os, "execvpe") as execute:
                run = mock.Mock()
                with self.assertRaisesRegex(RuntimeError, "another state directory" if mismatch else "daemon unavailable"):
                    auto_cli.dispatch(self.state, SimpleNamespace(tool="npm", command=["--", "test"]), run)
                run.assert_not_called()
                execute.assert_not_called()
                self.assertEqual(ensure.call_count, 0 if mismatch else 1)

    def test_session_detection_uses_real_cgroup_segments_instead_of_environment_claims(self):
        forged = {"DEVQUEUE_AUTO_SHELL": "1", "DEVQUEUE_JOB_ID": "forged",
                  "DEVQUEUE_TEST_MODE": "1", "DEVQUEUE_BACKEND": "plain-test"}
        cases = (
            ("0::/user.slice/app.slice/session.scope\n", 0),
            ("0::/user.slice/devqueue-common.slice/session.scope\n", 1),
            ("0::/user.slice/devqueue-heavy.slice/job.scope\n", 1),
            ("0::/user.slice/fake-devqueue-heavy.slice/session.scope\n", 0),
            ("1:cpu:/devqueue-common.slice/session.scope\n", 0),
        )
        for membership, expected in cases:
            with self.subTest(membership=membership), \
                    mock.patch.dict(os.environ, forged, clear=True), \
                    mock.patch.object(auto_cli.integration, "load_auto_config", return_value=self.config), \
                    mock.patch.object(Path, "read_text", return_value=membership):
                self.assertEqual(auto_cli.needs_session(), expected)
        for config, fallback in ((None, False), ({**self.config, "enabled": False}, False), (self.config, True)):
            with self.subTest(config=config, fallback=fallback), \
                    mock.patch.dict(os.environ, {"DEVQUEUE_AUTO_FALLBACK": "1"} if fallback else {}, clear=True), \
                    mock.patch.object(auto_cli.integration, "load_auto_config", return_value=config), \
                    mock.patch.object(auto_cli, "_membership") as membership:
                self.assertEqual(auto_cli.needs_session(), 1)
                membership.assert_not_called()

    def test_nested_dispatch_reuses_only_the_matching_real_job_scope(self):
        real = self.executable("npm")
        unit = "devqueue-job-active.scope"
        job = {"id": "active", "state": "running", "unit": unit}

        def response(state, request):
            if request["action"] == "get":
                return dict(job)
            if request["action"] == "status":
                return self.status
            raise AssertionError("Nested dispatch must not submit a second job")

        for accepted in (False, True):
            membership = (f"0::/user.slice/devqueue-heavy.slice/{unit}\n" if accepted
                          else "0::/user.slice/devqueue-common.slice/session.scope\n")
            environment = {**self.env, "DEVQUEUE_JOB_ID": "active", "DEVQUEUE_TEST_MODE": "1"}
            with self.subTest(accepted=accepted), mock.patch.dict(os.environ, environment, clear=True), \
                    mock.patch.object(auto_cli.integration, "load_auto_config", return_value=self.config), \
                    mock.patch.object(auto_cli, "ensure_running", return_value=self.status), \
                    mock.patch.object(cli, "rpc", side_effect=response) as rpc, \
                    mock.patch.object(Path, "read_text", return_value=membership), \
                    mock.patch.object(auto_cli.os, "execvpe", side_effect=ExecReplaced) as execute, \
                    redirect_stderr(io.StringIO()):
                error = ExecReplaced if accepted else RuntimeError
                with self.assertRaises(error):
                    auto_cli.dispatch(self.state, SimpleNamespace(tool="npm", command=["--", "test", "--", "literal"]), cli._run)
                if accepted:
                    self.assertEqual(execute.call_args.args[:2], (str(real), [str(real), "test", "--", "literal"]))
                    self.assertEqual(execute.call_args.args[2]["DEVQUEUE_JOB_ID"], "active")
                else:
                    execute.assert_not_called()
                self.assertEqual([call.args[1]["action"] for call in rpc.call_args_list], ["get", "status"])

    def test_existing_daemon_must_enforce_systemd_and_be_healthy(self):
        rejected = (
            {"policy": {"backend": "plain-test", "enforcement": False}},
            {"policy": {"backend": "systemd", "enforcement": False}},
            {**self.status, "stopping": True}, {**self.status, "error": "cleanup blocked"},
        )
        for status in (*rejected, self.status):
            with self.subTest(status=status), mock.patch.object(auto_cli, "rpc", return_value=status), \
                    mock.patch.object(auto_cli.subprocess, "run") as start:
                if status in rejected:
                    with self.assertRaises(RuntimeError):
                        auto_cli.ensure_running(self.state)
                else:
                    self.assertEqual(auto_cli.ensure_running(self.state), self.status)
                start.assert_not_called()

    def test_missing_or_unrelated_service_is_never_started(self):
        unit = self.config_home / "systemd/user/devqueue.service"
        unit.parent.mkdir(parents=True)
        for text in (None, "# A different application\n[Service]\n"):
            if text is not None:
                unit.write_text(text)
            with self.subTest(unit=text), mock.patch.dict(os.environ, self.env, clear=True), \
                    mock.patch.object(auto_cli, "rpc", side_effect=self.offline_error()), \
                    mock.patch.object(auto_cli.subprocess, "run") as start:
                with self.assertRaisesRegex(RuntimeError, "user service is not installed"):
                    auto_cli.ensure_running(self.state)
                start.assert_not_called()

    def test_only_managed_service_is_started_and_readiness_is_checked(self):
        unit = self.config_home / "systemd/user/devqueue.service"
        unit.parent.mkdir(parents=True)
        unit.write_text("# Managed by DevQueue\n[Service]\n")
        result = subprocess.CompletedProcess([], 0, stdout="", stderr="")
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch.object(auto_cli, "rpc", side_effect=[self.offline_error(), self.status]) as rpc, \
                mock.patch.object(auto_cli.shutil, "which", return_value="/usr/bin/systemctl"), \
                mock.patch.object(auto_cli.subprocess, "run", return_value=result) as start:
            self.assertEqual(auto_cli.ensure_running(self.state), self.status)
        start.assert_called_once_with(["/usr/bin/systemctl", "--user", "start", "devqueue.service"],
                                      capture_output=True, text=True, timeout=15)
        self.assertEqual(rpc.call_count, 2)

    def test_shell_fallback_is_available_when_scope_never_started(self):
        arguments = self.shell_args()

        def failed_scope(*unused):
            raise RuntimeError("scope creation failed")

        for behavior in (lambda *unused: 125, failed_scope):
            with self.subTest(behavior=behavior), \
                    mock.patch.dict(os.environ, {"DEVQUEUE_AUTO_SHELL": "1", "SENTINEL": "keep"}, clear=True), \
                    self.enter_mocks(behavior) as (_, execute):
                with self.assertRaises(ExecReplaced):
                    auto_cli.enter(self.state, arguments)
                expected = [arguments.shell, "--noprofile", "--rcfile", str(arguments.rc_file), "-i"]
                self.assertEqual(execute.call_args.args[:2], (arguments.shell, expected))
                environment = execute.call_args.args[2]
                self.assertEqual(environment["DEVQUEUE_AUTO_FALLBACK"], "1")
                self.assertNotIn("DEVQUEUE_AUTO_SHELL", environment)
                self.assertEqual(environment["SENTINEL"], "keep")

    def test_real_shell_exit_125_and_130_are_returned_without_opening_another_shell(self):
        arguments = self.shell_args()
        for code in (0, 7, 125, 130):
            def finish(session, command):
                Path(command[4]).touch()
                return code
            with self.subTest(code=code), self.enter_mocks(finish) as (_, execute):
                self.assertEqual(auto_cli.enter(self.state, arguments), code)
                execute.assert_not_called()

    def test_exception_after_shell_started_cannot_trigger_fallback(self):
        def fail_after_start(session, command):
            Path(command[4]).touch()
            raise RuntimeError("scope failed after shell started")
        with self.enter_mocks(fail_after_start) as (_, execute):
            with self.assertRaisesRegex(RuntimeError, "after shell started"):
                auto_cli.enter(self.state, self.shell_args())
            execute.assert_not_called()

    def test_keyboard_interrupt_after_shell_started_returns_130(self):
        def interrupted(session, command):
            Path(command[4]).touch()
            raise KeyboardInterrupt
        with self.enter_mocks(interrupted) as (_, execute):
            self.assertEqual(auto_cli.enter(self.state, self.shell_args()), 130)
            execute.assert_not_called()

    def test_marker_cleanup_failure_after_shell_exit_cannot_trigger_fallback(self):
        directory = self.state / "fake-temp"
        directory.mkdir()
        temporary = mock.MagicMock()
        temporary.__enter__.return_value = str(directory)
        temporary.__exit__.side_effect = OSError("marker cleanup failed")

        def finish(session, command):
            Path(command[4]).touch()
            return 125

        with self.enter_mocks(finish) as (_, execute), \
                mock.patch.object(auto_cli.tempfile, "TemporaryDirectory", return_value=temporary):
            with self.assertRaisesRegex(OSError, "marker cleanup failed"):
                auto_cli.enter(self.state, self.shell_args())
            execute.assert_not_called()

    def test_installed_launcher_is_found_at_the_custom_prefix_and_must_be_owned(self):
        prefix = self.root / "custom prefix"
        app = prefix / "share/devqueue/app"
        (app / "devqueue").mkdir(parents=True)
        (app / ".devqueue-install").write_text(json.dumps({"app_id": "devqueue-wsl", "format": 1}))
        launcher = prefix / "bin/devq"
        launcher.parent.mkdir()
        launcher.write_text("#!/bin/sh\n# DevQueue managed launcher v1\nexit 0\n")
        launcher.chmod(0o755)
        with mock.patch.object(auto_cli, "__file__", str(app / "devqueue/auto_cli.py")):
            self.assertEqual(auto_cli.installed_launcher(), launcher)
            launcher.write_text("#!/bin/sh\n# Unrelated executable\nexit 0\n")
            with self.assertRaisesRegex(RuntimeError, "missing or unrelated"):
                auto_cli.installed_launcher()
            launcher.unlink()
            launcher.symlink_to(self.executable("other-devq"))
            with self.assertRaisesRegex(RuntimeError, "missing or unrelated"):
                auto_cli.installed_launcher()


if __name__ == "__main__":
    unittest.main()
