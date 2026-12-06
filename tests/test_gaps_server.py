"""Daemon branches: start-up guards, recovery, request validation, scheduling failures, socket handler."""
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from devqueue.queueing import QueueStore
from devqueue.resources import MIB
from devqueue.server import Daemon


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        patch = mock.patch("devqueue.server.Path.home", return_value=self.home)
        patch.start()
        self.addCleanup(patch.stop)

    def close(self, daemon):
        for name in ("policy_lock", "lock_file"):
            handle = getattr(daemon, name, None)
            if handle is not None and not handle.closed:
                handle.close()

    def make(self, name="plain-test", state=None, store=None, backend_cls="PlainBackend", config=None):
        daemon = Daemon.__new__(Daemon)
        self.addCleanup(self.close, daemon)
        patches = [mock.patch(f"devqueue.server.{backend_cls}", autospec=True)]
        if store is not None:
            patches.append(mock.patch("devqueue.server.QueueStore", return_value=store))
        with patches[0] as backend:
            backend.return_value.status.return_value = {"backend": name}
            backend.return_value.common_memory_bytes.return_value = 0
            if len(patches) > 1:
                with patches[1]:
                    Daemon.__init__(daemon, state or self.root / "state", name, config or {})
            else:
                Daemon.__init__(daemon, state or self.root / "state", name, config or {})
        return daemon


class InitTests(Base):
    def test_foreign_owned_directories_are_refused(self):
        daemon = Daemon.__new__(Daemon)
        self.addCleanup(self.close, daemon)
        with mock.patch("devqueue.server.os.getuid", return_value=os.getuid() + 1):
            with self.assertRaisesRegex(PermissionError, "State directory"):
                Daemon.__init__(daemon, self.root / "s1", "plain-test", {})
        daemon2 = Daemon.__new__(Daemon)
        self.addCleanup(self.close, daemon2)
        real = os.getuid()
        with mock.patch("devqueue.server.os.getuid", side_effect=[real, real + 1]), \
                mock.patch("devqueue.server.SystemdBackend", autospec=True):
            with self.assertRaisesRegex(PermissionError, "Policy lock"):
                Daemon.__init__(daemon2, self.root / "s2", "systemd", {})

    def prior_policy(self, text):
        folder = self.home / ".local/state/devqueue-policy"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        (folder / "policy.lock").write_text(text)

    def test_invalid_prior_policy_identity(self):
        for text in ("not json", "{}", "[1]"):
            self.prior_policy(text)
            daemon = Daemon.__new__(Daemon)
            self.addCleanup(self.close, daemon)
            with mock.patch("devqueue.server.SystemdBackend", autospec=True):
                with self.assertRaisesRegex(RuntimeError, "Invalid prior policy identity"):
                    Daemon.__init__(daemon, self.root / "new", "systemd", {})
            self.close(daemon)

    def test_unresolved_launchers_in_other_state_block_switching(self):
        other = self.root / "other"
        (other / "launchers").mkdir(parents=True)
        (other / "launchers/x.json").write_text("{}")
        self.prior_policy(json.dumps({"state_dir": str(other)}))
        daemon = Daemon.__new__(Daemon)
        self.addCleanup(self.close, daemon)
        with mock.patch("devqueue.server.SystemdBackend", autospec=True):
            with self.assertRaisesRegex(RuntimeError, "Unresolved launcher records"):
                Daemon.__init__(daemon, self.root / "new", "systemd", {})
        self.close(daemon)
        (other / "launchers/x.json").unlink()
        ok = self.make("systemd", self.root / "new2", backend_cls="SystemdBackend")
        self.assertIsNotNone(ok.policy_lock)

    def test_recovery_of_interrupted_jobs(self):
        store = mock.MagicMock()
        store.recovery_jobs = [SimpleNamespace(id="good"), SimpleNamespace(id="bad")]
        store.has_running.return_value = True
        with mock.patch("devqueue.server.PlainBackend", autospec=True) as backend:
            backend.return_value.recover_job.side_effect = [None, RuntimeError("stuck")]
            daemon = Daemon.__new__(Daemon)
            self.addCleanup(self.close, daemon)
            with mock.patch("devqueue.server.QueueStore", return_value=store):
                Daemon.__init__(daemon, self.root / "state", "plain-test", {})
        states = [c.kwargs.get("state") for c in store.update_job.call_args_list]
        self.assertEqual(states, ["interrupted", "blocked"])
        self.assertEqual(daemon.fatal_error, "stuck")
        backend.return_value.leave_heavy.assert_not_called()  # a job still counts as running


class HandleTests(Base):
    def setUp(self):
        super().setUp()
        self.daemon = self.make()
        self.daemon.memory_snapshot = lambda: {"heavy_cap": 100 * MIB, "error": ""}
        self.cwd = str(self.root)

    def submit(self, **fields):
        message = {"action": "submit", "command": ["true"], "cwd": self.cwd, "env": {"A": "b"}, **fields}
        return self.daemon.handle(message)

    def test_submit_validation(self):
        bad = [
            {"command": []}, {"command": ["a\0b"]}, {"command": "true"}, {"command": ["x" * 70000]},
            {"session": ""}, {"session": "x" * 101}, {"session": "a\nb"}, {"session": 5},
            {"cwd": "/nonexistent-dir"}, {"cwd": None},
            {"env": []}, {"env": {"A=": "b"}}, {"env": {"A": 1}}, {"env": {"": "x"}},
            {"memory_bytes": 0}, {"memory_bytes": "1G"}, {"memory_bytes": 1}, {"memory_bytes": 10 ** 12},
            {"timeout": True}, {"timeout": "5"}, {"timeout": 0}, {"timeout": float("inf")},
        ]
        for fields in bad:
            with self.subTest(fields), self.assertRaises(ValueError):
                self.submit(**fields)
        self.assertIn("id", self.submit(memory_bytes=4096 * 4, timeout=5))
        self.daemon.stopping.set()
        with self.assertRaisesRegex(ValueError, "stopping"):
            self.submit()

    def test_job_actions(self):
        for message in ({"action": "get"}, {"action": "get", "id": "nope"}, {"action": "bogus"}):
            with self.subTest(message), self.assertRaises(ValueError):
                self.daemon.handle(message)
        job = self.submit()
        self.assertEqual(self.daemon.handle({"action": "get", "id": job["id"]})["id"], job["id"])
        with self.assertRaisesRegex(ValueError, "offset"):
            self.daemon.handle({"action": "logs", "id": job["id"], "offset": -1})
        logs = self.daemon.handle({"action": "logs", "id": job["id"]})
        self.assertEqual(logs["data_base64"], "")
        cancelled = self.daemon.handle({"action": "cancel", "id": job["id"]})
        self.assertEqual(cancelled["state"], "cancelled")
        self.daemon.store.update_job(job["id"], state="succeeded", exit_code=0)
        self.assertEqual(self.daemon.handle({"action": "cancel", "id": job["id"]})["state"], "succeeded")
        other = self.submit()
        self.daemon.store.update_job(other["id"], state="running")
        self.daemon.handle({"action": "cancel", "id": other["id"]})
        self.assertIn(other["id"], self.daemon.cancel_ids)
        self.assertEqual(self.daemon.handle({"action": "stop"}), {"stopping": True})

    def test_cancelled_job_without_exit_code_gets_130(self):
        job = self.submit()
        self.daemon.store.update_job(job["id"], state="cancelled", exit_code=None)
        with mock.patch.object(self.daemon.store, "cancel_queued", return_value=False):
            self.daemon.handle({"action": "cancel", "id": job["id"]})
        self.assertEqual(self.daemon.store.get_job(job["id"]).exit_code, 130)


class SchedulingTests(Base):
    def setUp(self):
        super().setUp()
        self.daemon = self.make()
        self.daemon.memory = mock.Mock(spec=["admit", "snapshot"])
        self.daemon.memory.admit.return_value = (64 * MIB, "")
        self.daemon.memory.snapshot.return_value = {"heavy_cap": 100 * MIB, "error": None}
        self.backend = self.daemon.backend

    def job(self):
        self.daemon.store.add_job("s", ["true"], str(self.root), {}, None, timeout_seconds=5)
        return self.daemon.store.next_job()

    def state_of(self, job):
        return self.daemon.store.get_job(job.id).state

    def test_recover_cancelled_blocked_jobs(self):
        job = self.job()
        self.daemon.store.update_job(job.id, state="blocked")
        self.daemon._recover_cancelled_blocked()  # not marked for cancellation
        self.assertEqual(self.state_of(job), "blocked")
        self.daemon.cancel_ids.add(job.id)
        self.daemon.active_procs[job.id] = object()
        self.daemon._recover_cancelled_blocked()  # still has an active process
        self.assertEqual(self.state_of(job), "blocked")
        self.daemon.active_procs.clear()
        self.backend.recover_job.side_effect = RuntimeError("busy")
        self.daemon._recover_cancelled_blocked()
        self.assertIn("Cleanup still blocked", self.daemon.fatal_error)
        self.daemon.cancel_ids.add(job.id)
        self.backend.recover_job.side_effect = None
        self.daemon._recover_cancelled_blocked()
        self.assertEqual((self.state_of(job), self.daemon.fatal_error), ("cancelled", ""))

    def test_cancel_during_launch_is_left_to_the_execution_thread(self):
        job = self.job()
        self.backend.leave_heavy.reset_mock()  # Daemon.__init__ restores the idle policy once
        self.daemon.in_flight.add(job.id)
        self.daemon.cancel_ids.add(job.id)
        self.daemon._recover_cancelled_blocked()
        self.backend.recover_job.assert_not_called()
        self.backend.leave_heavy.assert_not_called()
        self.assertEqual(self.state_of(job), "running")
        self.assertIn(job.id, self.daemon.cancel_ids)

    def test_recovery_does_not_release_the_hold_of_a_live_job(self):
        job = self.job()
        self.daemon.store.update_job(job.id, state="blocked")
        self.daemon.cancel_ids.add(job.id)
        self.daemon.held.add("another-job")
        self.backend.leave_heavy.reset_mock()  # Daemon.__init__ restores the idle policy once
        self.daemon._recover_cancelled_blocked()
        self.backend.recover_job.assert_called_once()
        self.backend.leave_heavy.assert_not_called()
        self.assertEqual(self.state_of(job), "cancelled")

    def test_recovery_releases_the_cancelled_jobs_own_hold_even_while_another_job_runs(self):
        job = self.job()
        self.daemon.store.update_job(job.id, state="blocked")
        self.daemon.cancel_ids.add(job.id)
        self.daemon.held.update({job.id, "another-job"})
        self.backend.leave_heavy.reset_mock()
        self.daemon._recover_cancelled_blocked()
        self.backend.leave_heavy.assert_called_once_with()
        self.assertEqual(self.daemon.held, {"another-job"})

    def test_recovery_keeps_the_error_while_another_job_is_still_blocked(self):
        job, other = self.job(), self.job()
        self.daemon.store.update_job(job.id, state="blocked")
        self.daemon.store.update_job(other.id, state="blocked")
        self.daemon.fatal_error = "Execution thread failed: disk full"
        self.daemon.cancel_ids.add(job.id)
        self.daemon._recover_cancelled_blocked()
        self.assertEqual(self.state_of(job), "cancelled")
        self.assertIn("disk full", self.daemon.fatal_error)

    def test_default_memory_share_is_fixed_by_the_slot_count_not_by_who_else_is_queued(self):
        self.daemon.store.add_job("s", ["true"], str(self.root), {}, None, timeout_seconds=5)
        self.daemon.stopping = mock.Mock()
        self.daemon.stopping.is_set.side_effect = [False, True]
        with mock.patch("devqueue.server.threading.Thread"):
            self.daemon.worker()
        self.assertEqual(self.daemon.memory.admit.call_args.kwargs["slots"], self.daemon.max_heavy)

    def test_thread_start_failure_hands_the_job_back_and_frees_its_slot(self):
        self.daemon.store.add_job("s", ["true"], str(self.root), {}, None, timeout_seconds=5)
        with mock.patch("devqueue.server.threading.Thread") as thread:
            thread.return_value.start.side_effect = RuntimeError("can't start new thread")
            self.daemon.stopping = mock.Mock()
            self.daemon.stopping.is_set.side_effect = [False, True]
            self.daemon.worker()
        self.assertIn("can't start new thread", self.daemon.fatal_error)
        self.assertEqual((self.daemon.in_flight, self.daemon.executions), (set(), set()))
        self.assertEqual(self.daemon.store.list_jobs()[0]["state"], "queued")

    def test_requeue_failure_after_thread_start_failure_is_traced_not_raised_over_the_cause(self):
        self.daemon.store.add_job("s", ["true"], str(self.root), {}, None, timeout_seconds=5)
        self.daemon.stopping = mock.Mock()
        self.daemon.stopping.is_set.side_effect = [False, True]
        real_update = self.daemon.store.update_job
        def update(job_id, **changes):
            if changes.get("state") == "queued":
                raise OSError("still full")
            return real_update(job_id, **changes)
        with mock.patch("devqueue.server.threading.Thread") as thread, \
                mock.patch.object(self.daemon.store, "update_job", side_effect=update), \
                mock.patch("devqueue.server.diag.record") as record:
            thread.return_value.start.side_effect = RuntimeError("can't start new thread")
            self.daemon.worker()
        self.assertIn("can't start new thread", self.daemon.fatal_error)
        self.assertTrue(any("still full" in str(call) for call in record.call_args_list))

    def queue(self, *requests):
        # One session per job: only another session's job may pass a blocked one.
        self.sessions = getattr(self, "sessions", 0)
        jobs = []
        for request in requests:
            self.sessions += 1
            jobs.append(self.daemon.store.add_job(
                f"s{self.sessions}", ["true"], str(self.root), {}, request, timeout_seconds=5))
        return jobs

    def admit_by_request(self, limit):
        self.daemon.memory.admit.side_effect = lambda requested, **_: (
            (requested or 1, "") if (requested or 1) <= limit else (None, f"Waiting: needs {requested}"))

    def test_a_small_job_passes_a_big_one_that_memory_cannot_fit_yet(self):
        big, small = self.queue(10 * MIB, 1 * MIB)
        self.admit_by_request(5 * MIB)
        candidate, memory = self.daemon._choose_candidate()
        self.assertEqual((candidate.id, memory), (small.id, 1 * MIB))
        self.assertIn("needs", self.daemon.waiting_reason)  # status still names the job that was passed over
        self.assertIn(big.id, self.daemon.blocked_since)

    def test_several_big_jobs_are_all_passed_and_the_first_one_names_the_wait(self):
        first, second, small = self.queue(10 * MIB, 8 * MIB, 1 * MIB)
        self.admit_by_request(5 * MIB)
        candidate, _ = self.daemon._choose_candidate()
        self.assertEqual(candidate.id, small.id)
        self.assertIn("10485760", self.daemon.waiting_reason)  # the head's request, not the second job's
        self.assertEqual(set(self.daemon.blocked_since), {first.id, second.id})

    def test_the_head_goes_first_when_it_fits(self):
        head, other = self.queue(1 * MIB, 1 * MIB)
        self.admit_by_request(5 * MIB)
        self.assertEqual(self.daemon._choose_candidate()[0].id, head.id)
        self.assertEqual(self.daemon.waiting_reason, "")

    def test_a_job_passed_over_too_long_is_not_overtaken_again(self):
        big, small = self.queue(10 * MIB, 1 * MIB)
        self.admit_by_request(5 * MIB)
        self.daemon.blocked_since[big.id] = time.monotonic() - self.daemon.backfill_patience - 1
        self.assertIsNone(self.daemon._choose_candidate())  # the queue waits for memory to free up for it
        self.assertIn("needs", self.daemon.waiting_reason)

    def test_nothing_queued_means_nothing_to_choose_and_stale_waits_are_forgotten(self):
        self.daemon.blocked_since["gone"] = 1.0
        self.assertIsNone(self.daemon._choose_candidate())
        self.assertEqual((self.daemon.blocked_since, self.daemon.waiting_reason), ({}, ""))

    def test_worker_starts_the_small_job_while_the_big_one_keeps_its_place(self):
        big, small = self.queue(10 * MIB, 1 * MIB)
        self.admit_by_request(5 * MIB)
        self.daemon.stopping = mock.Mock()
        self.daemon.stopping.is_set.side_effect = [False, True]
        with mock.patch("devqueue.server.threading.Thread"):
            self.daemon.worker()
        self.assertEqual((self.state_of(small), self.state_of(big)), ("running", "queued"))

    def test_a_blocked_front_job_lets_another_sessions_front_job_go_but_never_its_own_later_job(self):
        a1 = self.daemon.store.add_job("A", ["true"], str(self.root), {}, 10 * MIB, timeout_seconds=5)
        self.daemon.store.add_job("A", ["true"], str(self.root), {}, 1 * MIB, timeout_seconds=5)
        b1 = self.daemon.store.add_job("B", ["true"], str(self.root), {}, 1 * MIB, timeout_seconds=5)
        self.admit_by_request(5 * MIB)
        self.assertEqual(self.daemon._choose_candidate()[0].id, b1.id)
        self.assertIn(a1.id, self.daemon.blocked_since)
        self.daemon.store.update_job(b1.id, state="succeeded")
        self.assertIsNone(self.daemon._choose_candidate())  # only A's own later job is left: it must wait

    def test_a_full_house_keeps_the_starvation_clock_running(self):
        big, _ = self.queue(10 * MIB, 1 * MIB)
        self.admit_by_request(5 * MIB)
        self.daemon._choose_candidate()
        since = self.daemon.blocked_since[big.id]
        for other in self.queue(None, None):
            self.daemon.store.next_job(other.id)  # both slots are now taken
        self.assertEqual(self.daemon.store.queued_candidates(), [])
        self.assertIsNone(self.daemon._choose_candidate())
        self.assertEqual(self.daemon.blocked_since, {big.id: since})

    def test_a_request_that_can_never_fit_fails_instead_of_blocking_the_queue(self):
        huge, big, small = self.queue(200 * MIB, 10 * MIB, 1 * MIB)
        self.admit_by_request(5 * MIB)
        self.assertEqual(self.daemon._choose_candidate()[0].id, small.id)
        failed = self.daemon.store.get_job(huge.id)
        self.assertEqual((failed.state, failed.exit_code), ("failed", 125))
        self.assertIn("needs", failed.error)
        self.assertIsNotNone(failed.finished_at)
        self.assertNotIn(huge.id, self.daemon.blocked_since)
        self.assertIn("10485760", self.daemon.waiting_reason)  # the first job still waiting names the wait
        self.assertEqual(self.state_of(big), "queued")

    def test_an_unreadable_budget_never_fails_a_request(self):
        huge, = self.queue(200 * MIB)
        self.admit_by_request(5 * MIB)
        self.daemon.memory.snapshot.return_value = {"heavy_cap": 100 * MIB, "error": "no /proc"}
        self.assertIsNone(self.daemon._choose_candidate())
        self.assertEqual(self.state_of(huge), "queued")

    def test_a_job_without_a_memory_request_is_never_failed_for_size(self):
        job, = self.queue(None)
        self.daemon.memory.admit.return_value = (None, "low memory")
        self.daemon.memory.snapshot.return_value = {"heavy_cap": 0, "error": None}
        self.assertIsNone(self.daemon._choose_candidate())
        self.assertEqual((self.state_of(job), self.daemon.waiting_reason), ("queued", "low memory"))
        self.daemon.memory.snapshot.assert_not_called()

    def test_backfill_patience_must_be_a_finite_non_negative_number(self):
        for index, bad in enumerate((float("nan"), float("inf"), -1, True, "soon")):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.make(state=self.root / f"bad{index}", config={"backfill_patience_seconds": bad})

    def test_zero_patience_turns_backfill_off(self):
        daemon = self.make(state=self.root / "zero", config={"backfill_patience_seconds": 0})
        daemon.memory = self.daemon.memory
        self.daemon = daemon
        big, small = self.queue(10 * MIB, 1 * MIB)
        self.admit_by_request(5 * MIB)
        self.assertIsNone(daemon._choose_candidate())
        self.assertEqual((self.state_of(big), self.state_of(small)), ("queued", "queued"))
        self.assertIn("needs", daemon.waiting_reason)

    def run_worker_once(self):
        self.daemon.stopping = mock.Mock()
        self.daemon.stopping.is_set.side_effect = [False, True]
        with mock.patch("devqueue.server.threading.Thread"):
            self.daemon.worker()

    def test_a_started_job_clears_a_scheduling_error_but_not_another_one(self):
        self.queue(None)
        self.daemon.fatal_error = "Scheduling stopped: disk"
        self.run_worker_once()
        self.assertEqual(self.daemon.fatal_error, "")
        self.queue(None)
        self.daemon.fatal_error = "Execution thread failed: disk full"
        self.run_worker_once()
        self.assertEqual(self.daemon.fatal_error, "Execution thread failed: disk full")
        self.assertEqual(self.daemon.store.active_count(), 2)

    def test_worker_survives_scheduling_errors(self):
        self.daemon.store.queued_candidates = mock.Mock(side_effect=RuntimeError("disk"))
        self.daemon.stopping = mock.Mock()
        self.daemon.stopping.is_set.side_effect = [False, True]
        self.daemon.worker()
        self.assertIn("Scheduling stopped: disk", self.daemon.fatal_error)

    def test_cancelled_while_waiting_for_cpu_slot(self):
        job = self.job()
        self.daemon.memory.admit.return_value = (None, "low memory")
        self.backend.enter_heavy.side_effect = lambda: self.daemon.stopping.set()
        self.daemon.execute(job, 64 * MIB)
        self.assertEqual(self.state_of(job), "cancelled")
        job = self.job()
        self.daemon.stopping.clear()
        self.backend.enter_heavy.side_effect = None
        self.daemon.execute(job, 64 * MIB)
        self.assertEqual((self.state_of(job), self.daemon.waiting_reason), ("queued", "low memory"))

    def test_cancelled_just_before_launch(self):
        job = self.job()
        self.backend.enter_heavy.side_effect = lambda: self.daemon.cancel_ids.add(job.id)
        self.daemon.execute(job, 64 * MIB)  # caught by the first check
        self.assertEqual(self.state_of(job), "cancelled")
        job = self.job()
        self.daemon.cancel_ids.clear()
        original = self.daemon.store.update_job

        def update(job_id, **changes):
            result = original(job_id, **changes)
            if "started_at" in changes:
                self.daemon.cancel_ids.add(job_id)
            return result
        self.backend.enter_heavy.side_effect = None
        with mock.patch.object(self.daemon.store, "update_job", side_effect=update):
            self.daemon.execute(job, 64 * MIB)
        self.assertEqual(self.state_of(job), "cancelled")
        self.backend.leave_heavy.assert_called()

    def test_execution_error_paths(self):
        job = self.job()
        self.backend.start_job.side_effect = RuntimeError("no scope")
        self.daemon.execute(job, 64 * MIB)
        self.assertEqual(self.state_of(job), "failed")
        self.assertIn("no scope", self.daemon.store.get_job(job.id).error)
        job = self.job()
        self.backend.cleanup_job.side_effect = RuntimeError("alive")
        self.daemon.execute(job, 64 * MIB)
        self.assertEqual(self.state_of(job), "blocked")
        self.assertEqual(self.daemon.fatal_error, "alive")

    def test_finalization_failure_blocks(self):
        job = self.job()
        proc = mock.Mock(returncode=0)
        proc.poll.return_value = 0
        self.backend.start_job.return_value = proc
        self.backend.leave_heavy.side_effect = RuntimeError("cgroup")
        self.daemon.execute(job, 64 * MIB)
        self.assertEqual(self.state_of(job), "blocked")
        self.assertIn("Finalization blocked", self.daemon.fatal_error)


class ServeTests(Base):
    def request(self, state, payload, shutdown=True):
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(5)
            sock.connect(str(state / "queue.sock"))
            try:
                sock.sendall(payload)
                if shutdown:
                    sock.shutdown(socket.SHUT_WR)
            except (BrokenPipeError, ConnectionResetError):  # server rejected the peer and closed first; its reply is still readable
                pass
            return json.loads(sock.makefile().readline())

    def run_serve(self, daemon, probe):
        errors = []

        def drive():
            try:
                probe()
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)
            finally:
                daemon.stopping.set()
        timer = threading.Timer(0.4, drive)
        timer.start()
        daemon.serve()
        timer.join()
        if errors:
            raise errors[0]

    def test_handler_rejections_and_clean_shutdown(self):
        daemon = self.make("systemd", backend_cls="SystemdBackend")
        state = daemon.state_dir

        def probe():
            self.assertFalse(self.request(state, b"no newline")["ok"])
            self.assertIn("object", self.request(state, b"[1]\n")["error"])
            with mock.patch("devqueue.server.os.getuid", return_value=os.getuid() + 1):
                self.assertIn("Only the daemon's user", self.request(state, b'{"action":"status"}\n')["error"])
        with mock.patch.object(daemon.store, "has_running", return_value=True):
            self.run_serve(daemon, probe)
        self.assertTrue(daemon.policy_lock.closed)
        daemon.backend.leave_heavy.assert_called_once()  # only the start-up call; none at shutdown

    def test_plain_backend_serve_from_worker_thread(self):
        daemon = self.make()
        result = []
        thread = threading.Thread(target=lambda: result.append(daemon.serve()))
        thread.start()
        threading.Timer(0.4, daemon.stopping.set).start()
        thread.join(5)
        self.assertEqual(result, [None])

    def test_long_state_directory_is_refused(self):
        daemon = self.make(state=self.root / ("d" * 100))
        with self.assertRaisesRegex(ValueError, "shorter state directory"):
            daemon.serve()


if __name__ == "__main__":
    unittest.main()
