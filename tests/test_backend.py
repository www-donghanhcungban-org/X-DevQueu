import os
import json
from decimal import Decimal
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import uuid

from devqueue import backend


def make_job(directory, command=None, env=None):
    identifier = uuid.uuid4().hex
    return SimpleNamespace(
        id=identifier,
        session="session-A",
        unit=f"devqueue-job-{identifier}.scope",
        command=command or [sys.executable, "-c", "print('done')"],
        cwd=str(directory),
        env=dict(os.environ) if env is None else env,
        log_path=str(Path(directory) / "logs" / f"{identifier}.log"),
    )


class ResourceInspectionTests(unittest.TestCase):
    def test_cpu_capacity_ignores_own_thirty_percent_lane(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            user = root / "user.slice" / "user@1000.service"
            common = user / "devqueue.slice" / "devqueue-common.slice"
            common.mkdir(parents=True)
            (root / "cpu.max").write_text("max 100000")
            (user / "cpu.max").write_text("400000 100000")
            (common / "cpu.max").write_text("120000 100000")
            with patch.object(backend, "CGROUP_ROOT", root), patch.object(os, "sched_getaffinity", return_value=set(range(16))):
                self.assertEqual(backend.effective_cpu_capacity(common), 4.0)

    def test_memory_headroom_uses_remaining_parent_limit(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            user = root / "user.slice"
            common = user / "devqueue.slice" / "devqueue-common.slice"
            common.mkdir(parents=True)
            (root / "memory.max").write_text("10000")
            (root / "memory.current").write_text("1000")
            (user / "memory.max").write_text("5000")
            (user / "memory.current").write_text("3000")
            (common / "memory.max").write_text("100")
            (common / "memory.current").write_text("99")
            with patch.object(backend, "CGROUP_ROOT", root):
                self.assertEqual(backend.effective_memory_headroom(common), 2000)


class SystemdPolicyTests(unittest.TestCase):
    def test_quota_uses_supported_precision_for_whole_cpu_capacities(self):
        instance = backend.SystemdBackend(Path("/tmp/devqueue-test"))
        instance.cpu_capacity = 4
        self.assertEqual(instance._quota(1.0), "400.00%")
        self.assertEqual(instance._quota(0.7), "280.00%")
        self.assertEqual(instance._quota(0.3), "120.00%")

    def test_fractional_cpu_quotas_round_down_without_exceeding_budget(self):
        instance = backend.SystemdBackend(Path("/tmp/devqueue-test"))
        cases = [
            (1.234567, 0.7, "86.41%"),
            (1.234567, 0.3, "37.03%"),
            (1.234567, 1.0, "123.45%"),
            (5.714285, 0.7, "399.99%"),
            (0.01, 0.7, "0.70%"),
            (0.01, 0.3, "0.30%"),
        ]
        for capacity, fraction, expected in cases:
            with self.subTest(capacity=capacity, fraction=fraction):
                instance.cpu_capacity = capacity
                rendered = instance._quota(fraction)
                self.assertEqual(rendered, expected)
                self.assertRegex(rendered, r"^\d+\.\d{2}%$")
                actual = Decimal(rendered[:-1])
                requested = Decimal(str(capacity)) * Decimal(str(fraction)) * 100
                self.assertLessEqual(actual, requested)
                self.assertLess(requested - actual, Decimal("0.01"))

    def test_each_heavy_job_gets_half_the_cpus_minus_one(self):
        cases = {1: 0.5, 2: 1.0, 3: 1.0, 4: 1.0, 8: 3.0, 16: 7.0, 20: 9.0}
        for capacity, cores in cases.items():
            self.assertEqual(backend.heavy_cpu_cores(capacity), cores, capacity)
        # The lane holds one share per slot but always leaves common work some CPU.
        self.assertEqual(backend.heavy_lane_cores(20, 2), 18.0)
        self.assertEqual(backend.heavy_lane_cores(20, 1), 9.0)
        self.assertEqual(backend.heavy_lane_cores(2, 2), 1.0)
        self.assertEqual(backend.heavy_lane_cores(1, 2), 0.5)
        self.assertAlmostEqual(backend.heavy_cpu_fraction(20), 0.9)

    def test_status_exposes_recovery_mismatch_without_claiming_common_one_hundred(self):
        instance = backend.SystemdBackend(Path("/tmp/devqueue-test"))
        instance._ready = True
        instance.cpu_capacity = 10
        instance._group = Mock(return_value=Path("/not-read"))
        with patch.object(backend, "_read", side_effect=["700000 100000", "300000 100000"]):
            status = instance.status()
        self.assertEqual(status["common_cpu_percent"], 100)  # Existing API: expected mode.
        self.assertEqual(status["expected_cpu_percent"], {"heavy": 80.0, "common": 100})
        self.assertEqual(status["actual_cpu_percent"], {"heavy": 70.0, "common": 30.0})
        self.assertFalse(status["quota_verified"])

    def test_unready_or_unreadable_status_is_unknown_not_verified(self):
        instance = backend.SystemdBackend(Path("/tmp/devqueue-test"))
        instance._group = Mock()
        status = instance.status()
        self.assertEqual(status["actual_cpu_percent"], {"heavy": None, "common": None})
        self.assertFalse(status["quota_verified"])
        instance._group.assert_not_called()
        instance._ready = True
        instance._group.return_value = Path("/not-read")
        with patch.object(backend, "_read", return_value=None):
            status = instance.status()
        self.assertEqual(status["actual_cpu_percent"], {"heavy": None, "common": None})
        self.assertFalse(status["quota_verified"])

    def test_status_verifies_only_common_when_heavy_lane_is_unused(self):
        instance = backend.SystemdBackend(Path("/tmp/devqueue-test"))
        instance._ready = True
        instance.cpu_capacity = 10
        instance._group = Mock(return_value=Path("/not-read"))
        with patch.object(backend, "_read", side_effect=["max 100000", "1000000 100000"]):
            status = instance.status()
        self.assertEqual(status["actual_cpu_percent"], {"heavy": None, "common": 100.0})
        self.assertTrue(status["quota_verified"])
        self.assertEqual(status["quota_verified_groups"], ["common"])

    def test_status_verifies_both_active_lane_caps(self):
        instance = backend.SystemdBackend(Path("/tmp/devqueue-test"))
        instance._ready = True
        instance._active = True
        instance.cpu_capacity = 10
        instance._group = Mock(return_value=Path("/not-read"))
        with patch.object(backend, "_read", side_effect=["800000 100000", "200000 100000"]):
            status = instance.status()
        self.assertTrue(status["quota_verified"])
        self.assertEqual(status["quota_verified_groups"], ["heavy", "common"])
        with patch.object(backend, "_read", side_effect=["max 100000", "200000 100000"]):
            self.assertFalse(instance.status()["quota_verified"])

    def test_policy_is_aggregate_seventy_thirty_then_common_one_hundred(self):
        instance = backend.SystemdBackend(Path("/tmp/devqueue-test"))
        instance._ready = True
        instance.cpu_capacity = 16
        instance._set = Mock()
        instance._verify_quota = Mock()
        instance.assert_idle = Mock()
        instance.enter_heavy()
        self.assertTrue(instance._active)
        self.assertEqual(instance._set.call_args_list[0].args,
                         (backend.HEAVY_SLICE, "CPUQuota=1400.00%"))
        self.assertEqual(instance._set.call_args_list[1].args,
                         (backend.COMMON_SLICE, "CPUQuota=200.00%"))
        calls = len(instance._set.call_args_list)
        instance.enter_heavy()  # second heavy job shares the lane; no new quota writes
        self.assertEqual(len(instance._set.call_args_list), calls)
        instance.leave_heavy()
        self.assertTrue(instance._active)
        self.assertEqual(len(instance._set.call_args_list), calls)
        instance.leave_heavy()
        self.assertEqual(instance._set.call_args_list[-1].args,
                         (backend.COMMON_SLICE, "CPUQuota=1600.00%"))
        self.assertFalse(instance._active)
        for call in instance._set.call_args_list:
            self.assertFalse(any("Memory" in item for item in call.args))

    def test_failed_policy_verification_restores_common_and_does_not_grant(self):
        instance = backend.SystemdBackend(Path("/tmp/devqueue-test"))
        instance._ready = True
        instance.cpu_capacity = 8
        instance._set = Mock()
        instance._verify_quota = Mock(side_effect=backend.BackendError("quota not applied"))
        instance.assert_idle = Mock()
        with self.assertRaisesRegex(backend.BackendError, "quota not applied"):
            instance.enter_heavy()
        self.assertFalse(instance._active)
        self.assertEqual(instance._set.call_args_list[-1].args,
                         (backend.COMMON_SLICE, "CPUQuota=800.00%"))

    def test_launcher_path_and_literal_arguments_are_not_taken_from_job_path(self):
        with tempfile.TemporaryDirectory() as temp:
            instance = backend.SystemdBackend(Path(temp))
            instance.systemd_run = "/trusted/bin/systemd-run"
            instance._active = True
            instance.cpu_capacity = 4
            job = make_job(temp, ["echo", "$(touch should-not-exist);literal"],
                           env={"PATH": "/untrusted/bin"})
            fake_process = Mock()
            fake_process.poll.return_value = 0
            instance._record_launcher = Mock()
            with patch.object(subprocess, "Popen", return_value=fake_process) as popen, patch.object(os, "write", return_value=1):
                instance.start_job(job, 4097)
            options = popen.call_args.kwargs
            args = json.loads(options["env"][backend._LAUNCH_ENV])
            self.assertEqual(args[0], "/trusted/bin/systemd-run")
            self.assertEqual(json.loads(options["env"][backend._ARGV_ENV]), job.command)
            self.assertEqual(args[-4:], [sys.executable, "-I", "-c", backend._EXEC_HELPER])
            self.assertIn("--property=MemoryMax=4096", args)
            self.assertFalse(any("MemoryHigh" in item for item in args))
            self.assertNotIn("shell", options)
            self.assertEqual(options["env"]["DEVQUEUE_STATE_DIR"], temp)
            self.assertEqual(options["env"]["DEVQUEUE_JOB_ID"], job.id)
            self.assertEqual(options["env"]["DEVQUEUE_BACKEND"], "systemd")
            self.assertEqual(options["env"]["PATH"], "/untrusted/bin")
            self.assertFalse((Path(temp) / "should-not-exist").exists())

    def test_unit_query_permission_failure_is_not_treated_as_empty(self):
        instance = backend.SystemdBackend(Path("/tmp/devqueue-test"))
        instance._ctl = Mock(return_value=subprocess.CompletedProcess([], 1, "", "Access denied"))
        with self.assertRaisesRegex(backend.BackendError, "Access denied"):
            instance._is_empty("devqueue-job-" + "a" * 32 + ".scope")

    def test_untracked_heavy_process_blocks_entry_and_common_restore(self):
        instance = backend.SystemdBackend(Path("/tmp/devqueue-test"))
        instance._ready = True
        instance._is_empty = Mock(return_value=False)
        instance._set = Mock()
        with self.assertRaisesRegex(backend.BackendError, "heavy slice"):
            instance.enter_heavy()
        with self.assertRaisesRegex(backend.BackendError, "heavy slice"):
            instance.leave_heavy()
        instance._set.assert_not_called()
        instance._is_empty.assert_called_with(backend.HEAVY_SLICE)

    def test_common_session_clears_job_identity_and_leaves_cpu_quota_untouched(self):
        instance = backend.SystemdBackend(Path("/tmp/devqueue-test"))
        instance.ensure_ready = Mock()
        instance._set = Mock()
        markers = {"DEVQUEUE_JOB_ID": "old", "DEVQUEUE_WORKERS": "99", "DEVQUEUE_MEMORY_BYTES": "123",
                   "DEVQUEUE_CPU_BUDGET": "99", "DEVQUEUE_TEST_MODE": "1"}
        with patch.dict(os.environ, markers), patch.object(subprocess, "run", return_value=Mock(returncode=0)) as run:
            self.assertEqual(instance.run_common("new-session", ["bash"]), 0)
        env = run.call_args.kwargs["env"]
        for key in markers:
            self.assertNotIn(key, env)
        self.assertEqual(env["DEVQUEUE_BACKEND"], "systemd")
        self.assertEqual(env["DEVQUEUE_SESSION"], "new-session")
        instance._set.assert_not_called()

    def test_invalid_recovery_unit_cannot_stop_another_service(self):
        instance = backend.SystemdBackend(Path("/tmp/devqueue-test"))
        job = make_job("/tmp")
        job.unit = "ssh.service"
        instance._ctl = Mock()
        with self.assertRaises(backend.BackendError):
            instance.recover_job(job)
        instance._ctl.assert_not_called()

    def test_common_memory_is_measured_without_writing_limits(self):
        with tempfile.TemporaryDirectory() as temp:
            group = Path(temp)
            (group / "memory.current").write_text("1234567")
            instance = backend.SystemdBackend(group)
            instance._group = Mock(return_value=group)
            instance._properties = Mock(return_value={"LoadState": "loaded", "ActiveState": "active"})
            instance._set = Mock()
            self.assertEqual(instance.common_memory_bytes(), 1234567)
            instance._set.assert_not_called()
            (group / "memory.current").unlink()
            with self.assertRaises(backend.BackendError):
                instance.common_memory_bytes()

    def test_exec_trampoline_preserves_dollars_and_removes_payload_variable(self):
        literal = "$HOME;$(touch never-created) ${USER}"
        command = [sys.executable, "-c", "import os,sys; print(sys.argv[1]); print('DEVQUEUE_EXEC_ARGV' in os.environ)", literal]
        result = subprocess.run(
            [sys.executable, "-I", "-c", backend._EXEC_HELPER],
            env={**os.environ, backend._ARGV_ENV: json.dumps(command)},
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(result.stdout.splitlines(), [literal, "False"])


class PlainExecutionTests(unittest.TestCase):
    def test_live_test_job_blocks_a_second_grant_and_restoration(self):
        with tempfile.TemporaryDirectory() as temp:
            instance = backend.PlainBackend(Path(temp))
            job = make_job(temp, [sys.executable, "-c", "import time; time.sleep(60)"])
            instance.enter_heavy()
            process = instance.start_job(job, 1024**2)
            try:
                instance.enter_heavy()  # a second job may share the lane
                instance.leave_heavy()
                with self.assertRaises(backend.BackendError):
                    instance.leave_heavy()  # the last holder cannot leave while a process lives
            finally:
                instance.cleanup_job(job, process, cancel=True)
            instance.leave_heavy()


class LauncherCrashGateTests(unittest.TestCase):
    def _gated(self, directory, command):
        read_fd, write_fd = os.pipe()
        try:
            proc = subprocess.Popen(
                [sys.executable, "-I", "-c", backend._GATE_HELPER, str(read_fd)],
                cwd=directory, env={**os.environ, backend._LAUNCH_ENV: json.dumps(command)},
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                pass_fds=(read_fd,), start_new_session=True,
            )
        finally:
            os.close(read_fd)
        return proc, write_fd

    def test_daemon_pipe_eof_never_executes_the_command(self):
        with tempfile.TemporaryDirectory() as temp:
            command = [sys.executable, "-I", "-c", "from pathlib import Path; Path('started').touch()"]
            proc, write_fd = self._gated(temp, command)
            os.close(write_fd)
            self.assertEqual(proc.wait(timeout=5), 125)
            self.assertFalse((Path(temp) / "started").exists())

    def test_identity_is_durable_before_gate_releases_exec(self):
        with tempfile.TemporaryDirectory() as temp:
            instance = backend.SystemdBackend(Path(temp))
            job = make_job(temp)
            literal = "$HOME;$(not-executed)"
            command = [sys.executable, "-I", "-c", "from pathlib import Path; import sys; Path('started').write_text(sys.argv[1])", literal]
            proc, write_fd = self._gated(temp, command)
            try:
                instance._record_launcher(job, proc)
                record = instance._read_launcher(job)
                self.assertEqual(record["pid"], proc.pid)
                self.assertEqual(record["unit"], job.unit)
                self.assertEqual(instance._launcher_path(job).stat().st_mode & 0o777, 0o600)
                self.assertFalse((Path(temp) / "started").exists())
                os.write(write_fd, b"R")
            finally:
                os.close(write_fd)
            self.assertEqual(proc.wait(timeout=5), 0)
            self.assertEqual((Path(temp) / "started").read_text(), literal)

    def test_recovery_stops_a_verified_inflight_launcher_before_scope_query(self):
        with tempfile.TemporaryDirectory() as temp:
            instance = backend.SystemdBackend(Path(temp))
            job = make_job(temp)
            command = [sys.executable, "-I", "-c", "from pathlib import Path; Path('started').touch()"]
            proc, write_fd = self._gated(temp, command)
            try:
                instance._record_launcher(job, proc)
                def scope_empty(unit):
                    identity = backend._process_identity(proc.pid)
                    self.assertTrue(identity is None or identity["state"] == "Z")
                    return True
                instance._is_empty = Mock(side_effect=scope_empty)
                instance.recover_job(job)
                self.assertFalse(instance._launcher_path(job).exists())
                self.assertFalse((Path(temp) / "started").exists())
            finally:
                os.close(write_fd)
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=5)

    def test_reused_persisted_pid_is_never_signalled_or_assumed_finished(self):
        with tempfile.TemporaryDirectory() as temp:
            instance = backend.SystemdBackend(Path(temp))
            job = make_job(temp)
            record = {"version": 1, "pid": 999999, "start_time": 10,
                      "boot_id": backend._boot_id(), "unit": job.unit}
            backend._atomic_private_json(instance._launcher_path(job), record)
            new_identity = {"start_time": 20, "state": "S", "pgrp": 999999, "session": 999999}
            with patch.object(backend, "_process_identity", return_value=new_identity), patch.object(os, "killpg") as kill:
                with self.assertRaisesRegex(backend.BackendError, "reused"):
                    instance.recover_job(job)
                kill.assert_not_called()
            self.assertTrue(instance._launcher_path(job).exists())

    def test_real_process_preserves_output_environment_and_exit_code(self):
        with tempfile.TemporaryDirectory() as temp:
            instance = backend.PlainBackend(Path(temp))
            job = make_job(temp, [sys.executable, "-c",
                                "import os,sys; print(os.environ['DEVQUEUE_SESSION']); sys.exit(7)"])
            instance.enter_heavy()
            process = instance.start_job(job, 1024**2)
            self.assertEqual(process.wait(timeout=5), 7)
            instance.cleanup_job(job, process)
            instance.leave_heavy()
            self.assertIn("session-A", Path(job.log_path).read_text())
            self.assertFalse(instance.status()["enforcement"])

    def test_cleanup_kills_descendant_even_when_command_parent_already_exited(self):
        with tempfile.TemporaryDirectory() as temp:
            instance = backend.PlainBackend(Path(temp), {"cleanup_timeout": 0.1})
            child_script = (
                "import os,signal,time; from pathlib import Path; "
                "signal.signal(signal.SIGTERM,signal.SIG_IGN); "
                "Path('child-ready').write_text(str(os.getpid())); time.sleep(60)"
            )
            parent_script = (
                "import subprocess,sys,time; from pathlib import Path; "
                f"subprocess.Popen([sys.executable,'-c',{child_script!r}]); "
                "\nwhile not Path('child-ready').exists(): time.sleep(.01)"
            )
            job = make_job(temp, [sys.executable, "-c", parent_script])
            instance.enter_heavy()
            process = instance.start_job(job, 1024**2)
            try:
                self.assertEqual(process.wait(timeout=5), 0)
                self.assertTrue(backend._live_process_group(process.pid))
                instance.cleanup_job(job, process)
                self.assertFalse(backend._live_process_group(process.pid))
            finally:
                if backend._live_process_group(process.pid):
                    os.killpg(process.pid, 9)

    def test_restart_recovery_never_signals_unverified_pid(self):
        instance = backend.PlainBackend(Path("/tmp/devqueue-test"))
        job = make_job("/tmp")
        with patch.object(os, "killpg") as killpg:
            with self.assertRaisesRegex(backend.BackendError, "cannot safely recover"):
                instance.recover_job(job)
            with self.assertRaisesRegex(backend.BackendError, "No trusted"):
                instance.cleanup_job(job)
            killpg.assert_not_called()

    def test_failed_spawn_can_finalize_without_a_phantom_running_job(self):
        with tempfile.TemporaryDirectory() as temp:
            instance = backend.PlainBackend(Path(temp))
            job = make_job(temp, [str(Path(temp) / "nonexistent-program")])
            instance.enter_heavy()
            with self.assertRaises(backend.BackendError):
                instance.start_job(job, 1024**2)
            instance.cleanup_job(job)
            instance.leave_heavy()


if __name__ == "__main__":
    unittest.main()
