from __future__ import annotations

import io
import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from devqueue.cli import _run
from devqueue.queueing import QueueStore
from devqueue.resources import MIB
from devqueue.server import Daemon


class ExecReplaced(BaseException):
    """Simulate successful exec without allowing a test process replacement."""


class ServerGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    @staticmethod
    def close_locks(daemon) -> None:
        for name in ("policy_lock", "lock_file"):
            handle = getattr(daemon, name, None)
            if handle is not None and not handle.closed:
                handle.close()

    def bare_daemon(self):
        daemon = Daemon.__new__(Daemon)
        daemon.store = QueueStore(self.root / "queue")
        daemon.backend = mock.Mock(spec=[
            "enter_heavy", "leave_heavy", "start_job", "cleanup_job",
            "recover_job", "common_memory_bytes",
        ])
        daemon.backend.common_memory_bytes.return_value = 100 * MIB
        daemon.memory = mock.Mock(spec=["admit"])
        daemon.stopping = threading.Event()
        daemon.cancel_ids = set()
        daemon.waiting_reason = ""
        daemon.fatal_error = ""
        daemon.active_procs = {}
        daemon.executions = set()
        daemon.in_flight = set()
        daemon.held = set()
        daemon.slot_lock = threading.RLock()
        daemon.outcomes = {}
        daemon.max_heavy = 1
        return daemon

    def test_global_production_lock_covers_different_state_directories(self) -> None:
        first = Daemon.__new__(Daemon)
        second = Daemon.__new__(Daemon)
        self.addCleanup(self.close_locks, first)
        self.addCleanup(self.close_locks, second)
        with mock.patch("devqueue.server.Path.home", return_value=self.root / "home"), \
                mock.patch("devqueue.server.SystemdBackend", autospec=True) as backend:
            Daemon.__init__(first, self.root / "state-a", "systemd", {})
            with self.assertRaisesRegex(RuntimeError, "already controls.*CPU policy"):
                Daemon.__init__(second, self.root / "state-b", "systemd", {})
            # The second daemon must stop before touching the shared slices.
            self.assertEqual(backend.call_count, 1)
            self.assertFalse(first.policy_lock.closed)
            self.assertTrue((self.root / "home/.local/state/devqueue-policy/policy.lock").is_file())

    def test_nested_grant_requires_matching_actual_scope_even_with_test_environment(self) -> None:
        job_id = "a" * 32
        unit = f"devqueue-job-{job_id}.scope"
        job = {"id": job_id, "unit": unit, "state": "running"}
        args = SimpleNamespace(
            command=["--", "python3", "-c", "pass"], detach=False,
            session=None, memory=None, timeout=30,
        )

        def response(state, request):
            if request["action"] == "get":
                return dict(job)
            if request["action"] == "status":
                return {"policy": {"backend": "systemd"}}
            raise AssertionError("A nested command must not create a second queue entry")

        cases = (
            ("wrong scope", "0::/user.slice/devqueue-common.slice/session.scope\n", False, False),
            ("matching scope", f"0::/user.slice/devqueue.slice/devqueue-heavy.slice/{unit}\n", False, True),
            ("forged test flag", "0::/user.slice/devqueue-common.slice/session.scope\n", True, False),
        )
        for name, membership, test_flag, accepted in cases:
            environment = {"DEVQUEUE_JOB_ID": job_id}
            if test_flag:
                environment["DEVQUEUE_TEST_MODE"] = "1"
            with self.subTest(name=name), \
                    mock.patch.dict(os.environ, environment, clear=True), \
                    mock.patch("devqueue.cli.rpc", side_effect=response), \
                    mock.patch("devqueue.cli.Path.read_text", return_value=membership), \
                    mock.patch("devqueue.cli.sys.stderr", new_callable=io.StringIO), \
                    mock.patch("devqueue.cli.os.execvpe", side_effect=ExecReplaced) as execute:
                if accepted:
                    with self.assertRaises(ExecReplaced):
                        _run(self.root, args)
                    execute.assert_called_once_with("python3", ["python3", "-c", "pass"], environment)
                else:
                    with self.assertRaisesRegex(RuntimeError, "does not match.*cgroup"):
                        _run(self.root, args)
                    execute.assert_not_called()

    def test_prelaunch_cancel_returns_130_without_starting_a_process(self) -> None:
        daemon = self.bare_daemon()
        job = daemon.store.add_job("A", ["true"], str(self.root), {}, 512 * MIB)
        daemon.store.next_job()
        daemon.cancel_ids.add(job.id)
        daemon.execute(job, 512 * MIB)
        daemon.backend.start_job.assert_not_called()
        daemon.backend.enter_heavy.assert_not_called()
        daemon.backend.cleanup_job.assert_not_called()
        daemon.memory.admit.assert_not_called()
        self.assertEqual((job.state, job.exit_code), ("cancelled", 130))
        self.assertIsNotNone(job.finished_at)
        self.assertFalse(daemon.store.has_running())

    def test_failed_enter_heavy_never_releases_another_jobs_hold(self) -> None:
        daemon = self.bare_daemon()
        job = daemon.store.add_job("A", ["true"], str(self.root), {}, 512 * MIB)
        daemon.store.next_job()
        daemon.backend.enter_heavy.side_effect = RuntimeError("heavy slice not idle")
        daemon.execute(job, 512 * MIB)
        daemon.backend.leave_heavy.assert_not_called()
        self.assertEqual(job.state, "failed")
        self.assertNotIn(job.id, daemon.held)

    def test_execution_thread_failure_is_recorded_and_keeps_the_slot_blocked(self) -> None:
        daemon = self.bare_daemon()
        job = daemon.store.add_job("A", ["true"], str(self.root), {}, 512 * MIB)
        daemon.store.next_job()
        daemon.in_flight.add(job.id)
        daemon.state_dir = self.root
        with mock.patch.object(daemon, "execute", side_effect=OSError("disk full")):
            daemon._run_execution(job, 512 * MIB)
        self.assertEqual(daemon.fatal_error, "")  # nothing was stranded, so no daemon-level fault is reported
        self.assertEqual((job.state, job.exit_code), ("failed", 125))  # nothing acquired: nothing to reconcile
        self.assertIn("disk full", job.error)
        self.assertNotIn(job.id, daemon.in_flight)
        job2 = daemon.store.add_job("B", ["true"], str(self.root), {}, 512 * MIB)
        daemon.store.next_job()
        daemon.held.add(job2.id)  # it holds a heavy slot, so cleanup must be verified before it is freed
        with mock.patch.object(daemon, "execute", side_effect=OSError("disk full")):
            daemon._run_execution(job2, 512 * MIB)
        self.assertEqual(job2.state, "blocked")
        self.assertIn("disk full", daemon.fatal_error)  # a stranded slot is a daemon-level fault
        # Even persistence failing while recording must not escape the thread.
        daemon.fatal_error = ""
        with mock.patch.object(daemon, "execute", side_effect=OSError("disk full")), \
                mock.patch.object(daemon.store, "update_job", side_effect=OSError("still full")):
            daemon._run_execution(job2, 512 * MIB)
        self.assertIn("disk full", daemon.fatal_error)

    def test_finished_job_keeps_its_real_result_when_only_the_final_write_fails(self) -> None:
        daemon = self.bare_daemon()
        job = daemon.store.add_job("A", ["true"], str(self.root), {}, 512 * MIB)
        daemon.store.next_job()
        daemon.state_dir = self.root
        daemon.outcomes[job.id] = ("succeeded", 0, None)
        with mock.patch.object(daemon, "execute", side_effect=OSError("disk full")):
            daemon._run_execution(job, 512 * MIB)
        self.assertEqual((job.state, job.exit_code), ("succeeded", 0))
        self.assertNotIn(job.id, daemon.outcomes)

    def test_new_memory_shortage_after_cpu_transition_requeues_without_launch(self) -> None:
        daemon = self.bare_daemon()
        job = daemon.store.add_job("A", ["true"], str(self.root), {}, 512 * MIB)
        transitioned = False

        def enter_heavy():
            nonlocal transitioned
            transitioned = True

        def admit(requested, common_usage=0, **_):
            self.assertEqual(common_usage, 100 * MIB)
            return (None, "Waiting: memory was consumed during the CPU transition.") if transitioned else (512 * MIB, "")

        daemon.backend.enter_heavy.side_effect = enter_heavy
        daemon.memory.admit.side_effect = admit
        initial, _ = daemon.memory.admit(
            job.requested_memory_bytes, common_usage=daemon.backend.common_memory_bytes()
        )
        daemon.store.update_job(job.id, allocated_memory_bytes=initial)
        daemon.store.next_job()
        daemon.execute(job, initial)
        daemon.backend.start_job.assert_not_called()
        daemon.backend.cleanup_job.assert_not_called()
        daemon.backend.enter_heavy.assert_called_once_with()
        daemon.backend.leave_heavy.assert_called_once_with()
        self.assertEqual(daemon.memory.admit.call_count, 2)
        self.assertEqual(job.state, "queued")
        self.assertIsNone(job.started_at)
        self.assertIsNone(job.allocated_memory_bytes)
        self.assertIsNone(job.finished_at)
        self.assertFalse(daemon.store.has_running())
        self.assertIn("memory was consumed", daemon.waiting_reason)
        # Only CPU-lane transitions and accounting were requested from the
        # backend; no existing process was stopped or memory limit reduced.
        self.assertEqual(
            [call[0] for call in daemon.backend.mock_calls],
            ["common_memory_bytes", "enter_heavy", "common_memory_bytes", "leave_heavy"],
        )


if __name__ == "__main__":
    unittest.main()
