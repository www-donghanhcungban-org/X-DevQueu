"""Consequential deployment orchestration with no host service mutations."""
from __future__ import annotations

from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/setup_wsl.py"
SPEC = importlib.util.spec_from_file_location("devqueue_setup_wsl", SCRIPT)
setup = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = setup
SPEC.loader.exec_module(setup)


class FakeCommands:
    """Simulate external commands; installation writes only this test's temp tree."""
    def __init__(self, options, home, config_home):
        self.options, self.home, self.config_home = options, home, config_home
        self.app = options.prefix / "share/devqueue/app"
        self.launcher = options.prefix / "bin/devq"
        self.unit = config_home / "systemd/user/devqueue.service"
        self.calls = []
        self.service_active = False
        self.jobs = []
        self.doctor_exit = 0
        self.doctor_ready = True
        self.installed_doctor_exit = 0
        self.verify_exit = 0
        self.auto_exit = 0
        self.hidden_status = False
        self.daemon_pid = 4242
        self.main_pid = 4242
        self.fragment_override = None
        self.lock_was_released_before_service_start = False

    def install_files(self):
        if self.app.exists():
            shutil.rmtree(self.app)
        self.app.mkdir(parents=True)
        shutil.copytree(self.options.source / "devqueue", self.app / "devqueue")
        (self.app / ".devqueue-install").write_text(json.dumps({"app_id": "devqueue-wsl", "format": 1}))
        self.launcher.parent.mkdir(parents=True, exist_ok=True)
        self.launcher.write_text(setup.expected_launcher(self.app))
        self.launcher.chmod(0o755)

    def write_unit(self):
        self.unit.parent.mkdir(parents=True, exist_ok=True)
        environment = "Environment=" + setup.unit_escape("PYTHONPATH=" + str(self.app))
        start = "ExecStart=" + " ".join(setup.unit_escape(arg, True) for arg in [
            setup.runtime_python(self.app), "-m", "devqueue", "--state-dir", str(self.options.state_dir), "serve",
        ])
        self.unit.write_text(setup.SERVICE_MARKER + "\n[Service]\n" + environment + "\n" + start + "\n")

    def mark_existing(self):
        self.install_files()
        self.write_unit()
        self.service_active = True

    def run(self, argv, *, cwd, timeout):
        self.calls.append((list(argv), Path(cwd), timeout))
        assert timeout > 0
        if argv[-1] == "doctor":
            installed = argv[0] == str(self.launcher)
            code = self.installed_doctor_exit if installed else self.doctor_exit
            ready = self.doctor_ready and code == 0
            return subprocess.CompletedProcess(argv, code, json.dumps({
                "ready": ready, "wsl": True,
                "checks": [{"name": "systemd_user_manager", "ok": ready, "detail": "ready" if ready else "no user bus"}],
            }), "")
        if len(argv) > 1 and argv[1] == str(self.options.source / "install.py"):
            self.install_files()
            return subprocess.CompletedProcess(argv, 0, "installed\n", "")
        if argv[-1] == "service-install":
            lock_path = self.home / ".local/state/devqueue-policy/policy.lock"
            with lock_path.open("r+") as lock:
                try:
                    setup.fcntl.flock(lock, setup.fcntl.LOCK_EX | setup.fcntl.LOCK_NB)
                    self.lock_was_released_before_service_start = True
                finally:
                    setup.fcntl.flock(lock, setup.fcntl.LOCK_UN)
            self.write_unit()
            self.service_active = True
            return subprocess.CompletedProcess(argv, 0, "service started\n", "")
        if argv[-2:] == ["auto", "enable"]:
            return subprocess.CompletedProcess(argv, self.auto_exit, "auto enabled\n" if not self.auto_exit else "",
                                               "unrelated Bash block" if self.auto_exit else "")
        if argv[-2:] == ["status", "--json"]:
            if not self.service_active or self.hidden_status:
                return subprocess.CompletedProcess(argv, 1, "", "devq: DevQueue is not running. Start 'devq serve'.")
            return subprocess.CompletedProcess(argv, 0, json.dumps({
                "version": "0.2.0", "daemon_pid": self.daemon_pid,
                "jobs": self.jobs, "error": "", "stopping": False,
                "policy": {"backend": "systemd", "active": False},
            }), "")
        if "show" in argv and "--user" in argv:
            fragment = self.fragment_override or (str(self.unit) if self.unit.exists() else "")
            values = {
                "LoadState": "loaded" if fragment else "not-found",
                "ActiveState": "active" if self.service_active else "inactive",
                "FragmentPath": fragment, "MainPID": str(self.main_pid if self.service_active else 0),
            }
            return subprocess.CompletedProcess(argv, 0, "\n".join(f"{key}={value}" for key, value in values.items()), "")
        if len(argv) > 1 and argv[1] == str(self.options.source / "scripts/verify_wsl.py"):
            return subprocess.CompletedProcess(argv, self.verify_exit,
                                               "ĐẠT: kernel verification\n" if self.verify_exit == 0 else "",
                                               "CPU quota mismatch" if self.verify_exit else "")
        raise AssertionError("Unexpected external command in test: " + repr(argv))


@unittest.skipUnless(sys.platform == "linux", "Deployment helper targets Linux")
class SetupOrchestrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="dq-setup-it-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / "source checkout"
        (self.source / "devqueue").mkdir(parents=True)
        (self.source / "scripts").mkdir()
        (self.source / "devqueue/__main__.py").write_text("# test package\n")
        (self.source / "devqueue/__init__.py").write_text('__version__ = "0.2.0"\n')
        (self.source / "install.py").write_text("# external command replaced by FakeCommands\n")
        (self.source / "scripts/verify_wsl.py").write_text("# external command replaced by FakeCommands\n")
        self.home = self.root / "home"
        self.home.mkdir()
        self.config = self.home / ".config"
        self.options = setup.Options(self.source, self.root / "install prefix", self.root / "state", wait_seconds=.08)
        self.runner = FakeCommands(self.options, self.home, self.config)
        self.output = []
        self.deployment = setup.Deployment(self.options, self.runner, home=self.home, config_home=self.config, emit=self.output.append)
        self.addCleanup(patch.stopall)
        patch.object(setup, "check_platform").start()
        patch.object(setup.shutil, "which", side_effect=lambda name: "/usr/bin/" + name).start()

    @contextmanager
    def busy_guard(self, _home):
        yield False, {"state_dir": str(self.options.state_dir)}

    def mutating_commands(self):
        return [argv for argv, _, _ in self.runner.calls if argv[-1] == "service-install"
                or (len(argv) > 1 and argv[1] == str(self.source / "install.py"))]

    def test_fresh_install_runs_in_order_and_verifies_after_readiness(self):
        result = self.deployment.run()
        self.assertFalse(result.reused)
        self.assertTrue(result.verified)
        self.assertTrue(result.auto_enabled)
        commands = [argv for argv, _, _ in self.runner.calls]
        install_index = next(i for i, argv in enumerate(commands) if len(argv) > 1 and argv[1] == str(self.source / "install.py"))
        service_index = next(i for i, argv in enumerate(commands) if argv[-1] == "service-install")
        verify_index = next(i for i, argv in enumerate(commands) if len(argv) > 1 and argv[1] == str(self.source / "scripts/verify_wsl.py"))
        self.assertLess(install_index, service_index)
        self.assertLess(service_index, verify_index)
        auto_index = next(i for i, argv in enumerate(commands) if argv[-2:] == ["auto", "enable"])
        self.assertLess(verify_index, auto_index)
        self.assertTrue(self.runner.lock_was_released_before_service_start)
        self.assertIn(str(self.options.prefix), commands[install_index])
        for argv, cwd, _ in self.runner.calls:
            if argv[0] == str(self.runner.launcher):
                self.assertNotEqual(cwd, self.source, "checkout must not shadow the installed package")

    def test_doctor_exit_two_stops_before_installation(self):
        self.runner.doctor_exit = 2
        self.runner.doctor_ready = False
        with self.assertRaisesRegex(setup.SetupError, "mã 2"):
            self.deployment.run()
        self.assertEqual(self.mutating_commands(), [])
        self.assertFalse(self.options.prefix.exists())

    def test_installed_doctor_failure_does_not_start_service(self):
        self.runner.installed_doctor_exit = 2
        with self.assertRaisesRegex(setup.SetupError, "Doctor chưa đạt"):
            self.deployment.run()
        self.assertTrue(self.runner.launcher.exists())
        self.assertFalse(self.runner.service_active)
        self.assertFalse(any(argv[-1] == "service-install" for argv, _, _ in self.runner.calls))

    def test_active_jobs_pause_without_install_restart_or_cancellation(self):
        self.runner.mark_existing()
        self.runner.jobs = [{"id": "running-1", "state": "running"}]
        with patch.object(setup, "policy_guard", self.busy_guard):
            with self.assertRaisesRegex(setup.SetupError, "Hàng đợi còn"):
                self.deployment.run()
        self.assertEqual(self.mutating_commands(), [])
        self.assertTrue(self.runner.service_active)

    def test_exact_idle_existing_deployment_is_reused_without_restart(self):
        self.runner.mark_existing()
        with patch.object(setup, "policy_guard", self.busy_guard):
            result = self.deployment.run()
        self.assertTrue(result.reused)
        self.assertTrue(result.verified)
        self.assertEqual(self.mutating_commands(), [])

    def test_update_while_daemon_running_requires_explicit_idle_stop(self):
        self.runner.mark_existing()
        (self.source / "devqueue/new_module.py").write_text("VALUE = 1\n")
        with patch.object(setup, "policy_guard", self.busy_guard):
            with self.assertRaisesRegex(setup.SetupError, "stop devqueue.service"):
                self.deployment.run()
        self.assertEqual(self.mutating_commands(), [])

    def test_inactive_managed_installation_can_be_updated(self):
        self.runner.mark_existing()
        self.runner.service_active = False
        (self.source / "devqueue/new_module.py").write_text("VALUE = 1\n")
        result = self.deployment.run()
        self.assertFalse(result.reused)
        self.assertTrue((self.runner.app / "devqueue/new_module.py").exists())
        self.assertTrue(result.verified)

    def test_unrelated_unit_is_not_overwritten(self):
        self.runner.unit.parent.mkdir(parents=True)
        self.runner.unit.write_text("[Service]\nExecStart=/some/other/program\n")
        with self.assertRaisesRegex(setup.SetupError, "không thuộc DevQueue"):
            self.deployment.run()
        self.assertEqual(self.mutating_commands(), [])
        self.assertIn("/some/other/program", self.runner.unit.read_text())

    def test_loaded_unit_from_another_location_is_not_shadowed(self):
        self.runner.fragment_override = "/etc/systemd/user/devqueue.service"
        with self.assertRaisesRegex(setup.SetupError, "vị trí khác"):
            self.deployment.run()
        self.assertEqual(self.mutating_commands(), [])

    def test_unresolved_launcher_blocks_update_without_erasing_metadata(self):
        launchers = self.options.state_dir / "launchers"
        launchers.mkdir(parents=True)
        record = launchers / "previous.json"
        record.write_text('{"preserve": true}')
        with self.assertRaisesRegex(setup.SetupError, "launcher cần phục hồi"):
            self.deployment.run()
        self.assertEqual(record.read_text(), '{"preserve": true}')
        self.assertEqual(self.mutating_commands(), [])

    def test_corrupt_job_history_is_reported_without_traceback_or_installation(self):
        self.options.state_dir.mkdir(parents=True)
        path = self.options.state_dir / "jobs.json"
        for malformed in ({"version": 1, "jobs": ["invalid job"]}, {}, {"version": 1, "jobs": [{"id": "x", "state": []}]}):
            with self.subTest(malformed=malformed):
                original = json.dumps(malformed)
                path.write_text(original)
                with self.assertRaisesRegex(setup.SetupError, "lịch sử cần kiểm tra phục hồi"):
                    self.deployment.run()
                self.assertEqual(path.read_text(), original)
        self.assertEqual(self.mutating_commands(), [])

    def test_readiness_timeout_does_not_claim_or_run_verification(self):
        self.runner.hidden_status = True
        with self.assertRaisesRegex(setup.SetupError, "chưa sẵn sàng"):
            self.deployment.run()
        self.assertTrue(self.runner.service_active)
        self.assertFalse(any(len(argv) > 1 and argv[1] == str(self.source / "scripts/verify_wsl.py")
                             for argv, _, _ in self.runner.calls))
        self.assertNotIn("kernel verification", self.deployment.completed)

    def test_queue_from_a_different_pid_does_not_satisfy_service_readiness(self):
        self.runner.daemon_pid = 9999
        with self.assertRaisesRegex(setup.SetupError, "MainPID"):
            self.deployment.run()
        self.assertNotIn("service ready", self.deployment.completed)

    def test_verifier_failure_never_becomes_verified_success(self):
        self.runner.verify_exit = 1
        with self.assertRaisesRegex(setup.SetupError, "CPU quota mismatch"):
            self.deployment.run()
        self.assertNotIn("kernel verification", self.deployment.completed)
        self.assertTrue(self.runner.service_active)

    def test_explicit_skip_verification_reports_unverified_result(self):
        options = setup.Options(self.source, self.options.prefix, self.options.state_dir, skip_verify=True, wait_seconds=.08)
        self.deployment.options = options
        result = self.deployment.run()
        self.assertFalse(result.verified)
        self.assertTrue(any("chưa xác nhận quota kernel" in line for line in self.output))
        self.assertFalse(any(len(argv) > 1 and argv[1] == str(self.source / "scripts/verify_wsl.py")
                             for argv, _, _ in self.runner.calls))

    def test_no_auto_skips_bash_mutation_but_keeps_verified_service(self):
        self.deployment.options = setup.Options(self.source, self.options.prefix, self.options.state_dir,
                                                wait_seconds=.08, enable_auto=False)
        result = self.deployment.run()
        self.assertTrue(result.verified)
        self.assertFalse(result.auto_enabled)
        self.assertFalse(any(argv[-2:] == ["auto", "enable"] for argv, _, _ in self.runner.calls))

    def test_auto_failure_is_reported_after_kernel_verification(self):
        self.runner.auto_exit = 1
        with self.assertRaisesRegex(setup.SetupError, "unrelated Bash block"):
            self.deployment.run()
        self.assertIn("kernel verification", self.deployment.completed)
        self.assertNotIn("automatic Bash integration enabled", self.deployment.completed)
        self.assertTrue(self.runner.service_active)


@unittest.skipUnless(sys.platform == "linux", "Deployment lock uses Linux flock")
class DeploymentGuardTests(unittest.TestCase):
    def test_policy_guard_preserves_existing_recovery_metadata(self):
        with tempfile.TemporaryDirectory(prefix="dq-policy-setup-") as directory:
            home = Path(directory)
            path = home / ".local/state/devqueue-policy/policy.lock"
            path.parent.mkdir(parents=True)
            original = json.dumps({"state_dir": str(home / "previous-state"), "retained": "untouched"})
            path.write_text(original)
            with setup.policy_guard(home) as (acquired, metadata):
                self.assertTrue(acquired)
                self.assertEqual(metadata["retained"], "untouched")
                self.assertEqual(path.read_text(), original)
            self.assertEqual(path.read_text(), original)

    def test_busy_policy_guard_does_not_overwrite_owner_metadata(self):
        with tempfile.TemporaryDirectory(prefix="dq-policy-setup-") as directory:
            home = Path(directory)
            path = home / ".local/state/devqueue-policy/policy.lock"
            path.parent.mkdir(parents=True)
            original = json.dumps({"state_dir": str(home / "active-state")})
            path.write_text(original)
            with path.open("r+") as owner:
                setup.fcntl.flock(owner, setup.fcntl.LOCK_EX | setup.fcntl.LOCK_NB)
                with setup.policy_guard(home) as (acquired, metadata):
                    self.assertFalse(acquired)
                    self.assertEqual(metadata["state_dir"], str(home / "active-state"))
                self.assertEqual(path.read_text(), original)

    def test_root_user_gets_actionable_refusal(self):
        with patch.object(setup.os, "geteuid", return_value=0):
            with self.assertRaisesRegex(setup.SetupError, "không dùng sudo"):
                setup.check_platform()


if __name__ == "__main__":
    unittest.main()
