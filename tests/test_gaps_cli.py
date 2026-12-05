"""CLI branches: log following, nested runs, the user service, dispatch of every action."""
import base64
import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from devqueue import cli


def logs(state="running", data=b"", offset=0, **extra):
    return {"data_base64": base64.b64encode(data).decode(), "offset": offset, "state": state,
            "exit_code": extra.pop("exit_code", None), **extra}


class Capture:
    def __enter__(self):
        self.out, self.err = io.StringIO(), io.StringIO()
        self._stack = contextlib.ExitStack()
        self._stack.enter_context(contextlib.redirect_stdout(self.out))
        self._stack.enter_context(contextlib.redirect_stderr(self.err))
        self._stack.enter_context(mock.patch("devqueue.cli.time.sleep"))
        return self

    def __exit__(self, *exc):
        self._stack.close()


class FollowTests(unittest.TestCase):
    state = Path("/nonexistent")

    def test_text_stdout_without_buffer(self):
        with Capture() as cap, mock.patch("devqueue.cli.rpc", side_effect=[
                logs("running", b"hi\n", 3), logs("succeeded", b"", 3, exit_code=0)]):
            self.assertEqual(cli._follow(self.state, "j1"), 0)
        self.assertEqual(cap.out.getvalue(), "hi\n")

    def test_error_and_missing_exit_code(self):
        with Capture() as cap, mock.patch("devqueue.cli.rpc", return_value=logs("failed", error="boom")):
            self.assertEqual(cli._follow(self.state, "j1"), 125)
        self.assertIn("boom", cap.err.getvalue())
        with Capture(), mock.patch("devqueue.cli.rpc", return_value=logs("cancelled")):
            self.assertEqual(cli._follow(self.state, "j1"), 130)

    def test_no_wait_and_blocked(self):
        with Capture(), mock.patch("devqueue.cli.rpc", return_value=logs("running")):
            self.assertEqual(cli._follow(self.state, "j1", wait=False), 0)
        with Capture() as cap, mock.patch("devqueue.cli.rpc", return_value=logs("blocked", error="stuck")):
            self.assertEqual(cli._follow(self.state, "j1"), 125)
        self.assertIn("stuck", cap.err.getvalue())

    def test_interrupt_without_wait(self):
        with Capture(), mock.patch("devqueue.cli.rpc", side_effect=KeyboardInterrupt):
            self.assertEqual(cli._follow(self.state, "j1", wait=False), 130)

    def test_interrupt_cancels_then_continues(self):
        calls = [KeyboardInterrupt(), {"state": "cancelling"}, logs("cancelled", exit_code=130)]
        with Capture() as cap, mock.patch("devqueue.cli.rpc", side_effect=calls) as rpc:
            self.assertEqual(cli._follow(self.state, "j1"), 130)
        self.assertEqual(rpc.call_args_list[1].args[1]["action"], "cancel")
        self.assertIn("Cancelling", cap.err.getvalue())

    def test_second_interrupt_stops_following(self):
        calls = [KeyboardInterrupt(), {"state": "cancelling"}, KeyboardInterrupt()]
        with Capture() as cap, mock.patch("devqueue.cli.rpc", side_effect=calls):
            self.assertEqual(cli._follow(self.state, "j1"), 130)
        self.assertIn("cleanup continues", cap.err.getvalue())


class NestedRunTests(unittest.TestCase):
    def run_cli(self, argv, rpc_results, env=None, cgroup=None):
        env = {"DEVQUEUE_JOB_ID": "job1", **(env or {})}
        patches = [mock.patch.dict(os.environ, env), mock.patch("devqueue.cli.rpc", side_effect=rpc_results),
                   mock.patch("devqueue.cli.os.execvpe", side_effect=SystemExit(0))]
        if cgroup is not None:
            patches.append(mock.patch("devqueue.cli.Path.read_text", return_value=cgroup))
        with Capture() as cap, contextlib.ExitStack() as stack:
            for item in patches:
                stack.enter_context(item)
            try:
                code = cli.main(["--state-dir", "/nonexistent", *argv])
            except SystemExit as exit_:
                code = exit_.code
        return code, cap

    def test_nested_inside_matching_cgroup_execs(self):
        results = [{"state": "running", "unit": "devqueue-job-1.scope"}, {"policy": {"backend": "systemd"}}]
        code, cap = self.run_cli(["run", "--", "true"], results,
                                 cgroup="0::/devqueue.slice/devqueue-job-1.scope\n")
        self.assertEqual(code, 0)
        self.assertIn("existing CPU/RAM grant", cap.err.getvalue())

    def test_nested_in_wrong_cgroup_and_inactive_grant(self):
        results = [{"state": "running", "unit": "devqueue-job-1.scope"}, {"policy": {"backend": "systemd"}}]
        code, cap = self.run_cli(["run", "--", "true"], results, cgroup="0::/other\n")
        self.assertEqual(code, 1)
        self.assertIn("does not match", cap.err.getvalue())
        code, cap = self.run_cli(["run", "--", "true"], [{"state": "queued", "unit": "u"}])
        self.assertEqual(code, 1)
        self.assertIn("no longer active", cap.err.getvalue())

    def test_nested_detach_refused_on_plain_backend(self):
        results = [{"state": "running", "unit": "u"}, {"policy": {"backend": "plain-test"}}]
        code, cap = self.run_cli(["run", "--detach", "--", "true"], results)
        self.assertEqual(code, 1)
        self.assertIn("--detach", cap.err.getvalue())

    def test_session_inside_job_refused(self):
        code, cap = self.run_cli(["session", "--name", "x", "--", "true"], [])
        self.assertEqual(code, 1)
        self.assertIn("outside a heavy job", cap.err.getvalue())


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        self.unit = self.root / "systemd/user/devqueue.service"

    def test_unit_escape(self):
        self.assertEqual(cli._unit_escape('a\\b"c%d$e'), '"a\\\\b\\"c%%d$e"')
        self.assertEqual(cli._unit_escape("$x", True), '"$$x"')

    def test_missing_systemctl(self):
        with mock.patch("devqueue.cli.shutil.which", return_value=None), self.assertRaises(RuntimeError):
            cli._service(self.root, True)

    def test_install_then_uninstall(self):
        with Capture() as cap, mock.patch("devqueue.cli.shutil.which", return_value="/bin/systemctl"), \
                mock.patch("devqueue.cli.subprocess.run") as run, mock.patch("devqueue.integration.disable") as disable:
            self.assertEqual(cli._service(self.root, True), 0)
            text = self.unit.read_text()
            self.assertTrue(text.startswith("# Managed by DevQueue"))
            self.assertEqual(run.call_count, 2)
            self.assertEqual(cli._service(self.root, True), 0)  # replaces its own unit
            run.reset_mock()
            self.assertEqual(cli._service(self.root, False), 0)
            self.assertFalse(self.unit.exists())
            self.assertEqual(run.call_count, 2)
            self.assertEqual(cli._service(self.root, False), 0)  # nothing left to remove
            self.assertEqual(disable.call_count, 2)
        self.assertIn("No DevQueue user service", cap.out.getvalue())

    def test_refuses_unrelated_unit_and_symlink(self):
        self.unit.parent.mkdir(parents=True)
        self.unit.write_text("[Unit]\n")
        with mock.patch("devqueue.cli.shutil.which", return_value="/bin/systemctl"):
            with self.assertRaises(RuntimeError):
                cli._service(self.root, True)
            self.unit.unlink()
            self.unit.symlink_to(self.root / "elsewhere")
            with self.assertRaises(RuntimeError):
                cli._service(self.root, False)


class DispatchTests(unittest.TestCase):
    def call(self, argv, rpc_result=None, **patches):
        with Capture() as cap, mock.patch("devqueue.cli.rpc", return_value=rpc_result):
            code = cli.main(["--state-dir", "/nonexistent", *argv])
        return code, cap

    def test_logs_cancel_stop(self):
        with mock.patch("devqueue.cli._follow", return_value=7) as follow:
            self.assertEqual(self.call(["logs", "j1", "--follow"])[0], 7)
            follow.assert_called_once_with(Path("/nonexistent"), "j1", wait=True)
        code, cap = self.call(["cancel", "j1"], {"id": "j1", "state": "cancelling"})
        self.assertEqual(code, 0)
        self.assertIn("j1: cancelling", cap.out.getvalue())
        code, cap = self.call(["stop"], {})
        self.assertEqual((code, "Stopping" in cap.out.getvalue()), (0, True))

    def test_service_and_dashboard_and_outside(self):
        with mock.patch("devqueue.cli._service", return_value=0) as service:
            self.assertEqual(self.call(["service-install"])[0], 0)
            self.call(["service-uninstall"])
            self.assertEqual([c.args[1] for c in service.call_args_list], [True, False])
        with mock.patch("devqueue.dashboard.serve_dashboard") as serve:
            self.assertEqual(self.call(["dashboard", "--port", "9"])[0], 0)
            serve.assert_called_once()
        with mock.patch("devqueue.outside.report", return_value=3) as report:
            self.assertEqual(self.call(["outside", "--seconds", "0.1"])[0], 3)
            report.assert_called_once()

    def test_session_uses_backend_by_policy(self):
        for backend, name in (("plain-test", "PlainBackend"), ("systemd", "SystemdBackend")):
            with mock.patch.dict(os.environ, {}, clear=False), mock.patch(f"devqueue.cli.{name}") as klass, \
                    mock.patch("devqueue.cli.load_config", return_value={}):
                os.environ.pop("DEVQUEUE_JOB_ID", None)
                klass.return_value.run_common.return_value = 5
                code, _ = self.call(["session", "--name", "n", "--", "true"], {"policy": {"backend": backend}})
                self.assertEqual(code, 5)

    def test_status_watch_and_outside_json(self):
        status = {"jobs": [], "policy": {"backend": "plain-test", "heavy_cpu_percent": 70, "common_cpu_percent": 30},
                  "memory": {"available": 1, "heavy_cap": 1, "common_cap": 1, "reserve": 1}}
        sample = {"threshold": 30.0, "groups": []}
        with mock.patch("devqueue.outside.sample", return_value=sample), \
                Capture() as cap, mock.patch("devqueue.cli.rpc", side_effect=[dict(status), dict(status), SystemExit]):
            cap.out.isatty = lambda: True
            with self.assertRaises(SystemExit):
                cli.main(["--state-dir", "/x", "status", "--watch", "--outside", "--json"])
        self.assertIn('"outside"', cap.out.getvalue())

    def test_interrupt_in_action_returns_130(self):
        with Capture(), mock.patch("devqueue.cli.rpc", side_effect=KeyboardInterrupt):
            self.assertEqual(cli.main(["--state-dir", "/x", "stop"]), 130)


if __name__ == "__main__":
    unittest.main()
