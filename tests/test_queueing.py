from __future__ import annotations

import json
import os
import stat
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from devqueue.queueing import QueueStore


class CandidateOrderTests(unittest.TestCase):
    def test_sessions_take_turns_and_each_session_keeps_its_own_order(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = QueueStore(Path(directory), max_active=2)
            a1 = store.add_job("A", ["true"], directory, {}, None)
            a2 = store.add_job("A", ["true"], directory, {}, None)
            b1 = store.add_job("B", ["true"], directory, {}, None)
            # Every session's front job comes before any session's later job.
            self.assertEqual([j.id for j in store.queued_candidates()], [a1.id, b1.id, a2.id])
            self.assertEqual(store.peek_next_job().id, a1.id)
            store.next_job()  # A has just been served, so B is next, then A's remaining job
            self.assertEqual([j.id for j in store.queued_candidates()], [b1.id, a2.id])

    def test_a_named_job_can_start_ahead_of_the_head_but_only_if_queued_and_a_slot_is_free(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = QueueStore(Path(directory), max_active=1)
            head = store.add_job("A", ["true"], directory, {}, None)
            second = store.add_job("A", ["true"], directory, {}, None)
            self.assertIsNone(store.next_job("missing"))
            started = store.next_job(second.id)
            self.assertEqual((started.id, started.state, head.state), (second.id, "running", "queued"))
            self.assertIsNone(store.next_job(head.id))  # the only slot is taken
            self.assertEqual(store.queued_candidates(), [])
            self.assertEqual([j.id for j in store.queued_jobs()], [head.id])  # listed even with no free slot
            store.update_job(second.id, state="succeeded")
            self.assertIsNone(store.next_job(second.id))  # no longer queued


    def test_later_jobs_keep_submission_order_across_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = QueueStore(Path(directory), max_active=2)
            a1, a2, b1, b2, a3 = (store.add_job(s, ["true"], directory, {}, None) for s in "AABBA")
            self.assertEqual([j.id for j in store.queued_candidates()], [a1.id, b1.id, a2.id, b2.id, a3.id])
            self.assertEqual([j.id for j in store.queued_jobs()], [a1.id, a2.id, b1.id, b2.id, a3.id])


class MaxActiveTests(unittest.TestCase):
    def test_max_active_must_be_a_positive_integer(self) -> None:
        for bad in (0, -1, True, 1.5, "2"):
            with tempfile.TemporaryDirectory() as directory, self.assertRaises(ValueError):
                QueueStore(Path(directory), max_active=bad)

    def test_two_slots_admit_two_active_jobs_and_no_more(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = QueueStore(Path(directory), max_active=2)
            for session in "ABC":
                store.add_job(session, ["true"], directory, {}, None)
            self.assertIsNotNone(store.next_job())
            self.assertIsNotNone(store.next_job())
            self.assertIsNone(store.next_job())
            self.assertEqual(store.active_count(), 2)


class QueueStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.state_dir = Path(self.temporary.name) / "state"
        self.store = QueueStore(self.state_dir)

    def add(self, session: str = "A", **kwargs):
        return self.store.add_job(
            session,
            ["python3", "-c", "pass"],
            self.temporary.name,
            {"PATH": "/usr/bin", "TEST_PRIVATE_TOKEN": "do-not-save-this-value"},
            **kwargs,
        )

    def finish(self, job) -> None:
        self.store.update_job(job.id, state="succeeded", exit_code=0)

    def test_fair_turns_between_sessions_keep_each_session_fifo(self) -> None:
        a1, a2, a3 = self.add("A"), self.add("A"), self.add("A")
        b1, b2 = self.add("B"), self.add("B")
        order = []
        while (job := self.store.next_job()) is not None:
            order.append(job.id)
            self.finish(job)
        self.assertEqual(order, [a1.id, b1.id, a2.id, b2.id, a3.id])

    def test_new_sessions_do_not_jump_ahead_of_older_waiting_turns(self) -> None:
        a1, a2 = self.add("A"), self.add("A")
        b1 = self.add("B")
        self.assertEqual(self.store.next_job().id, a1.id)
        c1 = self.add("C")
        self.finish(a1)
        self.assertEqual(self.store.next_job().id, b1.id)
        self.finish(b1)
        self.assertEqual(self.store.next_job().id, a2.id)
        self.finish(a2)
        self.assertEqual(self.store.next_job().id, c1.id)

    def test_peek_does_not_start_job_and_blocked_job_keeps_slot(self) -> None:
        first, second = self.add("A"), self.add("B")
        self.assertIs(self.store.peek_next_job(), first)
        self.assertEqual(first.state, "queued")
        self.assertIsNone(first.started_at)
        self.assertFalse(self.store.has_running())
        self.assertIs(self.store.next_job(), first)
        self.assertIsNotNone(first.started_at)
        self.store.update_job(first.id, state="blocked", error="Cleanup still needed")
        self.assertTrue(self.store.has_running())
        self.assertIsNone(self.store.peek_next_job())
        self.assertIsNone(self.store.next_job())
        self.assertFalse(self.store.cancel_queued(first.id))
        self.store.update_job(first.id, state="interrupted")
        self.assertIs(self.store.next_job(), second)

    def test_restart_interrupts_pending_jobs_and_requires_active_recovery(self) -> None:
        active = self.add("A")
        pending = self.add("B")
        self.assertIs(self.store.next_job(), active)
        restarted = QueueStore(self.state_dir)
        self.assertEqual([job.id for job in restarted.recovery_jobs], [active.id])
        self.assertEqual(restarted.get_job(active.id).state, "running")
        self.assertEqual(restarted.get_job(pending.id).state, "interrupted")
        self.assertIsNotNone(restarted.get_job(pending.id).finished_at)
        self.assertIn("Resubmit", restarted.get_job(pending.id).error)
        self.assertEqual(restarted.get_job(active.id).env, {})
        self.assertEqual(restarted.get_job(pending.id).env, {})
        fresh = restarted.add_job("C", ["true"], self.temporary.name, {})
        self.assertIsNone(restarted.next_job())
        restarted.update_job(active.id, state="blocked", error="Group still populated")
        self.assertEqual([job.id for job in restarted.recovery_jobs], [active.id])
        restarted.update_job(active.id, state="interrupted", error="Group cleaned up")
        self.assertEqual(restarted.recovery_jobs, [])
        self.assertIs(restarted.next_job(), fresh)

    def test_previously_blocked_job_also_requires_restart_recovery(self) -> None:
        active = self.add()
        self.store.next_job()
        self.store.update_job(active.id, state="blocked", error="Backend unavailable")
        restarted = QueueStore(self.state_dir)
        self.assertEqual([job.id for job in restarted.recovery_jobs], [active.id])
        self.assertTrue(restarted.has_running())

    def test_environment_is_private_in_snapshots_repr_and_disk(self) -> None:
        command = ["example", "--check"]
        environment = {"SECRET": "distinctive-secret-value"}
        job = self.store.add_job("A", command, self.temporary.name, environment, timeout_seconds=42)
        command.append("unwanted-argument")
        environment["SECRET"] = "changed-outside-queue"
        self.assertEqual(job.command, ["example", "--check"])
        self.assertEqual(job.env["SECRET"], "distinctive-secret-value")
        self.assertNotIn("distinctive-secret-value", repr(job))
        public = job.snapshot()
        self.assertNotIn("env", public)
        self.assertEqual(public["timeout_seconds"], 42)
        public["command"].append("mutation")
        self.assertEqual(job.command, ["example", "--check"])
        saved = self.store.state_path.read_text(encoding="utf-8")
        self.assertNotIn("distinctive-secret-value", saved)
        self.assertNotIn("SECRET", saved)
        self.assertNotIn("env", json.loads(saved)["jobs"][0])
        self.assertEqual(stat.S_IMODE(self.state_dir.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.store.state_path.stat().st_mode), 0o600)

    def test_failed_persistence_never_grants_an_unsaved_slot(self) -> None:
        job = self.add()
        with mock.patch("devqueue.queueing.os.replace", side_effect=OSError("disk failure")):
            with self.assertRaisesRegex(OSError, "disk failure"):
                self.store.next_job()
        self.assertEqual(job.state, "queued")
        self.assertIsNone(job.started_at)
        self.assertFalse(self.store.has_running())
        self.assertEqual(json.loads(self.store.state_path.read_text())["jobs"][0]["state"], "queued")
        self.assertEqual(list(self.state_dir.glob(".jobs-*.tmp")), [])
        self.assertIs(self.store.next_job(), job)

    def test_failed_terminal_save_does_not_release_running_slot(self) -> None:
        active, pending = self.add("A"), self.add("B")
        self.store.next_job()
        with mock.patch("devqueue.queueing.os.replace", side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                self.finish(active)
        self.assertEqual(active.state, "running")
        self.assertIsNone(active.finished_at)
        self.assertIsNone(self.store.next_job())
        self.finish(active)
        self.assertIs(self.store.next_job(), pending)

    def test_concurrent_dispatchers_can_only_acquire_one_slot(self) -> None:
        for session in ("A", "B", "C", "D"):
            self.add(session)
        barrier = threading.Barrier(8)

        def dispatch(_):
            barrier.wait(timeout=5)
            return self.store.next_job()

        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(dispatch, range(8)))
        self.assertEqual(sum(job is not None for job in results), 1)
        self.assertEqual(sum(job["state"] == "running" for job in self.store.list_jobs()), 1)

    def test_cancelled_pending_job_is_not_selected(self) -> None:
        cancelled, remaining = self.add("A"), self.add("B")
        self.assertTrue(self.store.cancel_queued(cancelled.id))
        self.assertFalse(self.store.cancel_queued(cancelled.id))
        self.assertFalse(self.store.cancel_queued("missing"))
        self.assertEqual(cancelled.state, "cancelled")
        self.assertIsNotNone(cancelled.finished_at)
        self.assertIs(self.store.next_job(), remaining)

    def test_history_retention_never_discards_pending_or_running_jobs(self) -> None:
        self.store.HISTORY_LIMIT = 3
        completed_ids = []
        for _ in range(6):
            job = self.add()
            self.store.next_job()
            self.finish(job)
            completed_ids.append(job.id)
        active = self.add("A")
        self.store.next_job()
        pending = [self.add("B"), self.add("C")]
        snapshots = self.store.list_jobs()
        retained_ids = {job["id"] for job in snapshots}
        self.assertEqual(retained_ids, set(completed_ids[-3:]) | {active.id} | {job.id for job in pending})
        self.assertEqual([job["id"] for job in snapshots[:2]], [pending[1].id, pending[0].id])

    def test_invalid_state_file_fails_closed_instead_of_forgetting_active_jobs(self) -> None:
        self.add()
        self.store.next_job()
        self.store.state_path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(json.JSONDecodeError):
            QueueStore(self.state_dir)

    def test_bad_timeout_is_rejected_before_creating_job(self) -> None:
        for timeout in (0, -1, float("nan"), float("inf"), True):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                self.add(timeout_seconds=timeout)
        self.assertEqual(self.store.list_jobs(), [])


if __name__ == "__main__":
    unittest.main()
