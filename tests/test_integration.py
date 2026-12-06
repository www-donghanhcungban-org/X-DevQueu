"""Real daemon/CLI integration without writing any host resource controls.

The plain-test executor runs real process groups. Its CPU/RAM enforcement is
deliberately disabled. A temporary read-only proc/cgroup fixture supplies memory
measurements to the real admission policy, so these tests can run in containers
where /sys/fs/cgroup is not mounted. Exact systemd quotas have separate tests.
"""

from __future__ import annotations

import base64
import json
import errno
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from unittest.mock import patch

from devqueue.common import rpc
from devqueue.queueing import TERMINAL_STATES


PROJECT_ROOT = Path(__file__).resolve().parents[1]
JOB_MEMORY = 16 * 1024**2


@unittest.skipUnless(sys.platform == "linux", "The plain-test process-group harness requires Linux")
class DaemonCliIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM):
                pass
        except OSError as exc:
            if exc.errno in (errno.EPERM, errno.EACCES, errno.EAFNOSUPPORT, errno.EPROTONOSUPPORT, errno.ENOSYS):
                raise unittest.SkipTest(
                    f"Host disallows Unix sockets ({exc}); real daemon/CLI tests must run on Ubuntu/WSL."
                ) from exc
            raise

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="dq-it-")
        self.root = Path(self.temporary.name)
        self.state = self.root / "state"
        self.config = self.root / "config"
        (self.config / "devqueue").mkdir(parents=True)
        (self.config / "devqueue" / "config.json").write_text(
            json.dumps({"cleanup_timeout": 0.1, "max_heavy_jobs": 1}), encoding="utf-8"
        )

        fixture = self.root / "fixture"
        proc = fixture / "proc"
        (proc / "self").mkdir(parents=True)
        (proc / "meminfo").write_text(
            "MemTotal: 2097152 kB\nMemAvailable: 1843200 kB\n", encoding="ascii"
        )
        (proc / "self" / "cgroup").write_text("0::/\n", encoding="ascii")
        cgroup = fixture / "cgroup"
        cgroup.mkdir()
        (cgroup / "cgroup.controllers").write_text("cpu memory pids io\n", encoding="ascii")

        # The adapter only replaces filesystem locations. It does not replace
        # admission calculations, queue decisions, RPC, execution, or the CLI.
        (fixture / "sitecustomize.py").write_text(textwrap.dedent("""
            import os
            from pathlib import Path
            import devqueue.resources as resources
            OriginalPolicy = resources.MemoryPolicy
            class FixturePolicy(OriginalPolicy):
                def __init__(self, *args, **kwargs):
                    base = Path(os.environ['DEVQUEUE_INTEGRATION_FIXTURE'])
                    kwargs['proc_dir'] = base / 'proc'
                    kwargs['cgroup_root'] = base / 'cgroup'
                    super().__init__(*args, **kwargs)
            resources.MemoryPolicy = FixturePolicy
        """), encoding="utf-8")

        self.env = dict(os.environ)
        for name in ("DEVQUEUE_JOB_ID", "DEVQUEUE_SESSION", "DEVQUEUE_STATE_DIR"):
            self.env.pop(name, None)
        self.env.update({
            "PYTHONPATH": os.pathsep.join((str(fixture), str(PROJECT_ROOT))),
            "XDG_CONFIG_HOME": str(self.config),
            "DEVQUEUE_INTEGRATION_FIXTURE": str(fixture),
            "PYTHONUNBUFFERED": "1",
        })
        self.command = [sys.executable, "-m", "devqueue", "--state-dir", str(self.state)]
        self.daemon_log = self.root / "daemon.log"
        self.log_stream = self.daemon_log.open("wb")
        self.process = subprocess.Popen(
            self.command + ["serve", "--backend", "plain-test"],
            cwd=self.root, env=self.env, stdout=self.log_stream, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        self.tracked_child_pids: list[int] = []
        self.addCleanup(self._cleanup)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                self.fail("Daemon failed to start:\n" + self.daemon_log.read_text(errors="replace"))
            try:
                status = self.request({"action": "status"})
                self.assertFalse(status["policy"]["enforcement"])
                self.assertIsNone(status["memory"]["error"])
                return
            except (OSError, RuntimeError):
                time.sleep(0.03)
        self.fail("Daemon did not become ready:\n" + self.daemon_log.read_text(errors="replace"))

    def _cleanup(self) -> None:
        if self.process.poll() is None:
            try:
                self.request({"action": "stop"})
            except (OSError, RuntimeError):
                self.process.terminate()
            try:
                self.process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(self.process.pid, signal.SIGKILL)
                self.process.wait(timeout=2)
        # These PIDs were recorded by commands created by this test; no host
        # processes or persisted arbitrary PIDs are selected for cleanup.
        for pid in self.tracked_child_pids:
            if self.pid_is_live(pid):
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        self.log_stream.close()
        self.temporary.cleanup()

    def request(self, message: dict):
        return rpc(self.state, message, timeout=1)

    def submit(self, command: list[str], session: str = "A", timeout: float = 5) -> dict:
        return self.request({
            "action": "submit", "session": session, "command": command,
            "cwd": str(self.root), "env": dict(self.env),
            "memory_bytes": JOB_MEMORY, "timeout": timeout,
        })

    def wait_for(self, predicate, description: str, timeout: float = 8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = predicate()
            if value:
                return value
            if self.process.poll() is not None:
                self.fail("Daemon exited while waiting for " + description + ":\n" +
                          self.daemon_log.read_text(errors="replace"))
            time.sleep(0.03)
        self.fail(f"Timed out waiting for {description}: {self.request({'action': 'status'})}")

    def wait_terminal(self, job_id: str, timeout: float = 8) -> dict:
        def completed():
            job = self.request({"action": "get", "id": job_id})
            return job if job["state"] in TERMINAL_STATES else None
        return self.wait_for(completed, f"job {job_id} to finish", timeout)

    def run_cli(self, *arguments: str, timeout: float = 8) -> subprocess.CompletedProcess:
        return subprocess.run(
            self.command + list(arguments), cwd=self.root, env=self.env,
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
        )

    @staticmethod
    def pid_is_live(pid: int) -> bool:
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
        except FileNotFoundError:
            return False
        state = stat[stat.rfind(")") + 2:].split()[0]
        return state not in ("Z", "X")

    def test_three_jobs_never_overlap_and_all_complete(self) -> None:
        events = self.root / "events.jsonl"
        code = textwrap.dedent("""
            import json, pathlib, sys, time
            events = pathlib.Path(sys.argv[1])
            label = sys.argv[2]
            def record(kind):
                with events.open('a') as output:
                    output.write(json.dumps([label, kind, time.monotonic_ns()]) + '\\n')
            record('start')
            time.sleep(0.25)
            record('end')
        """)
        jobs = [self.submit([sys.executable, "-c", code, str(events), label], label)
                for label in ("A", "B", "C")]
        for job in jobs:
            self.assertEqual(self.wait_terminal(job["id"])["state"], "succeeded")
        records = [json.loads(line) for line in events.read_text().splitlines()]
        self.assertEqual(len(records), 6)
        intervals = {}
        for label, kind, instant in records:
            intervals.setdefault(label, {})[kind] = instant
        self.assertEqual(set(intervals), {"A", "B", "C"})
        ordered = sorted(intervals.values(), key=lambda item: item["start"])
        for earlier, later in zip(ordered, ordered[1:]):
            self.assertLessEqual(earlier["end"], later["start"])
        self.assertFalse(self.request({"action": "status"})["policy"]["active"])

    def test_cli_returns_job_exit_code_and_preserves_stdout_stderr(self) -> None:
        code = "import sys; print('output from test'); print('stderr from test', file=sys.stderr); sys.exit(7)"
        result = self.run_cli("run", "--memory", "16M", "--", sys.executable, "-c", code)
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertIn("output from test", result.stdout)
        self.assertIn("stderr from test", result.stdout)
        jobs = self.request({"action": "status"})["jobs"]
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["exit_code"], 7)
        self.assertEqual(jobs[0]["state"], "failed")
        log = self.request({"action": "logs", "id": jobs[0]["id"], "offset": 0})
        self.assertIn("output from test", base64.b64decode(log["data_base64"]).decode())

    def test_nested_cli_reuses_one_grant_without_a_second_queue_entry(self) -> None:
        result = self.run_cli(
            "run", "--memory", "16M", "--", sys.executable, "-m", "devqueue", "run", "--",
            sys.executable, "-c", "import sys; print('nested finished'); sys.exit(9)",
        )
        self.assertEqual(result.returncode, 9, result.stderr)
        self.assertIn("nested finished", result.stdout)
        self.assertIn("Nested command uses the existing", result.stdout)
        status = self.request({"action": "status"})
        self.assertEqual(len(status["jobs"]), 1)
        self.assertEqual(status["jobs"][0]["exit_code"], 9)
        self.assertFalse(status["policy"]["active"])

    def test_cancellation_stops_descendants_before_next_job_runs(self) -> None:
        child_ready = self.root / "child-ready"
        parent_ready = self.root / "parent-ready"
        child_code = (
            "import os,signal,time; from pathlib import Path; "
            "signal.signal(signal.SIGTERM,signal.SIG_IGN); "
            f"Path({str(child_ready)!r}).write_text(str(os.getpid())); time.sleep(30)"
        )
        parent_code = (
            "import os,subprocess,sys,time; from pathlib import Path; "
            f"subprocess.Popen([sys.executable,'-c',{child_code!r}]); "
            f"Path({str(parent_ready)!r}).write_text(str(os.getpid())); time.sleep(30)"
        )
        first = self.submit([sys.executable, "-c", parent_code])
        self.wait_for(lambda: child_ready.exists() and parent_ready.exists(), "parent and child startup")
        parent_pid, child_pid = int(parent_ready.read_text()), int(child_ready.read_text())
        self.tracked_child_pids.extend((parent_pid, child_pid))
        self.assertTrue(self.pid_is_live(child_pid))
        self.request({"action": "cancel", "id": first["id"]})

        # The successor detects a still-running predecessor child, so a released
        # slot before cleanup cannot be concealed by checking only eventual exit.
        next_code = textwrap.dedent(f"""
            from pathlib import Path
            import sys
            path = Path('/proc/{child_pid}/stat')
            if path.exists():
                raw = path.read_text()
                state = raw[raw.rfind(')') + 2:].split()[0]
                if state not in ('Z', 'X'):
                    sys.exit(42)
            print('successor ran after cleanup')
        """)
        second = self.submit([sys.executable, "-c", next_code], session="B")
        done = self.wait_terminal(first["id"])
        self.assertEqual((done["state"], done["exit_code"]), ("cancelled", 130))
        self.assertEqual(self.wait_terminal(second["id"])["exit_code"], 0)
        self.assertFalse(self.pid_is_live(parent_pid))
        self.assertFalse(self.pid_is_live(child_pid))

    def test_execution_timeout_returns_124_and_releases_slot(self) -> None:
        result = self.run_cli(
            "run", "--memory", "16M", "--timeout", "0.25", "--",
            sys.executable, "-c", "import time; time.sleep(10)",
        )
        self.assertEqual(result.returncode, 124, result.stderr)
        status = self.request({"action": "status"})
        self.assertEqual(status["jobs"][0]["state"], "failed")
        self.assertIn("exceeded", status["jobs"][0]["error"])
        self.assertFalse(status["policy"]["active"])
        next_job = self.submit([sys.executable, "-c", "print('next')"])
        self.assertEqual(self.wait_terminal(next_job["id"])["exit_code"], 0)

    def test_policy_returns_to_idle_without_claiming_test_backend_enforcement(self) -> None:
        release = self.root / "release"
        code = f"import pathlib,time\nwhile not pathlib.Path({str(release)!r}).exists(): time.sleep(.02)"
        initial = self.request({"action": "status"})["policy"]
        self.assertFalse(initial["active"])
        job = self.submit([sys.executable, "-c", code])
        policy = self.wait_for(
            lambda: (data if (data := self.request({"action": "status"})["policy"])["active"] else None),
            "active grant",
        )
        self.assertFalse(policy["enforcement"])
        self.assertIsNone(policy["common_cpu_percent"])
        release.touch()
        self.assertEqual(self.wait_terminal(job["id"])["exit_code"], 0)
        final = self.request({"action": "status"})["policy"]
        self.assertFalse(final["active"])
        self.assertFalse(final["enforcement"])

    def test_oversized_memory_request_is_rejected_before_submission(self) -> None:
        result = self.run_cli(
            "run", "--memory", "1T", "--", sys.executable, "-c", "raise SystemExit(42)"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("exceeds the heavy 70% budget", result.stderr)
        self.assertEqual(self.request({"action": "status"})["jobs"], [])

    def test_second_daemon_cannot_steal_the_same_queue(self) -> None:
        result = self.run_cli("serve", "--backend", "plain-test", timeout=3)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Another DevQueue daemon already owns", result.stderr)
        self.assertIsNone(self.process.poll())
        job = self.submit([sys.executable, "-c", "print('original daemon still works')"])
        self.assertEqual(self.wait_terminal(job["id"])["exit_code"], 0)


@unittest.skipUnless(sys.platform == "linux", "The plain-test process-group harness requires Linux")
class DaemonWorkerIntegrationTests(unittest.TestCase):
    """Exercise real worker processes even when a host prohibits socket creation.

    Transport and CLI assertions remain in the explicitly separate class above.
    Only the locations of read-only memory measurements are injected here.
    """

    def setUp(self) -> None:
        from devqueue.resources import MemoryPolicy
        from devqueue.server import Daemon

        self.temporary = tempfile.TemporaryDirectory(prefix="dq-worker-it-")
        self.root = Path(self.temporary.name)
        self.state = self.root / "state"
        self.proc = self.root / "proc"
        (self.proc / "self").mkdir(parents=True)
        (self.proc / "self" / "cgroup").write_text("0::/\n")
        self.set_available_mib(1800)
        cgroup = self.root / "cgroup"
        cgroup.mkdir()
        (cgroup / "cgroup.controllers").write_text("cpu memory pids io\n")
        policy = MemoryPolicy(proc_dir=self.proc, cgroup_root=cgroup)
        with patch("devqueue.server.MemoryPolicy", return_value=policy):
            self.daemon = Daemon(self.state, "plain-test", {"cleanup_timeout": 0.1, "max_heavy_jobs": 1})
        self.worker = threading.Thread(target=self.daemon.worker, daemon=True)
        self.worker.start()
        self.addCleanup(self._cleanup)

    def _cleanup(self) -> None:
        self.daemon.handle({"action": "stop"})
        self.worker.join(timeout=8)
        if self.worker.is_alive():
            for proc in list(self.daemon.active_procs.values()):
                if proc.poll() is None:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            self.worker.join(timeout=3)
        for thread in list(self.daemon.executions):
            thread.join(timeout=5)
        self.daemon.lock_file.close()
        self.temporary.cleanup()
        self.assertFalse(self.worker.is_alive(), "Daemon worker did not stop during test cleanup")

    def set_available_mib(self, amount: int) -> None:
        path = self.proc / "meminfo"
        temporary = path.with_suffix(".new")
        temporary.write_text(f"MemTotal: 2097152 kB\nMemAvailable: {amount * 1024} kB\n")
        temporary.replace(path)

    def submit(self, command: list[str], session: str = "A", timeout: float = 5) -> dict:
        env = dict(os.environ)
        for name in ("DEVQUEUE_JOB_ID", "DEVQUEUE_SESSION", "DEVQUEUE_STATE_DIR"):
            env.pop(name, None)
        return self.daemon.handle({
            "action": "submit", "session": session, "command": command,
            "cwd": str(self.root), "env": env,
            "memory_bytes": JOB_MEMORY, "timeout": timeout,
        })

    def wait_for(self, predicate, description: str, timeout: float = 8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = predicate()
            if value:
                return value
            time.sleep(0.03)
        self.fail(f"Timed out waiting for {description}: {self.daemon.status()}")

    def wait_terminal(self, job_id: str) -> dict:
        def complete():
            job = self.daemon.handle({"action": "get", "id": job_id})
            return job if job["state"] in TERMINAL_STATES else None
        return self.wait_for(complete, "a terminal job state")

    def test_worker_serializes_three_real_jobs_and_records_output(self) -> None:
        events = self.root / "events.jsonl"
        code = textwrap.dedent("""
            import json, pathlib, sys, time
            path = pathlib.Path(sys.argv[1])
            def record(kind):
                with path.open('a') as stream:
                    stream.write(json.dumps([sys.argv[2], kind, time.monotonic_ns()]) + '\\n')
            record('start')
            time.sleep(.15)
            print('completed-' + sys.argv[2])
            record('end')
        """)
        jobs = [self.submit([sys.executable, "-c", code, str(events), label], label)
                for label in ("A", "B", "C")]
        for job in jobs:
            self.assertEqual(self.wait_terminal(job["id"])["exit_code"], 0)
            data = self.daemon.handle({"action": "logs", "id": job["id"]})
            self.assertIn("completed-" + job["session"], base64.b64decode(data["data_base64"]).decode())
        records = [json.loads(line) for line in events.read_text().splitlines()]
        self.assertEqual(len(records), 6)
        self.assertEqual([record[1] for record in records], ["start", "end"] * 3)
        self.assertEqual({record[0] for record in records}, {"A", "B", "C"})
        self.assertFalse(self.daemon.status()["policy"]["active"])

    def test_two_heavy_jobs_run_in_parallel_and_the_third_waits(self) -> None:
        self.daemon.max_heavy = 2
        self.daemon.store.max_active = 2
        events = self.root / "events.jsonl"
        code = textwrap.dedent("""
            import json, pathlib, sys, time
            path = pathlib.Path(sys.argv[1])
            def record(kind):
                with path.open('a') as stream:
                    stream.write(json.dumps([sys.argv[2], kind, time.monotonic_ns()]) + '\\n')
            record('start')
            time.sleep(.4)
            record('end')
        """)
        jobs = [self.submit([sys.executable, "-c", code, str(events), label], label)
                for label in ("A", "B", "C")]
        for job in jobs:
            self.assertEqual(self.wait_terminal(job["id"])["exit_code"], 0)
        spans: dict[str, dict[str, int]] = {}
        for label, kind, instant in (json.loads(line) for line in events.read_text().splitlines()):
            spans.setdefault(label, {})[kind] = instant
        first, second, third = sorted(spans.values(), key=lambda item: item["start"])
        self.assertLess(second["start"], first["end"])  # the first two overlap
        self.assertGreaterEqual(third["start"], min(first["end"], second["end"]))  # the cap is two
        self.assertFalse(self.daemon.status()["policy"]["active"])

    def test_failed_job_preserves_exit_code_and_next_job_runs(self) -> None:
        first = self.submit([sys.executable, "-c", "import sys; print('failure log'); sys.exit(7)"])
        second = self.submit([sys.executable, "-c", "print('after failure')"], "B")
        failed = self.wait_terminal(first["id"])
        self.assertEqual((failed["state"], failed["exit_code"]), ("failed", 7))
        self.assertIn("failure log", base64.b64decode(
            self.daemon.handle({"action": "logs", "id": first["id"]})["data_base64"]).decode())
        self.assertEqual(self.wait_terminal(second["id"])["exit_code"], 0)

    def test_timeout_stops_real_process_and_returns_slot_to_idle(self) -> None:
        pid_file = self.root / "timed-pid"
        code = f"import os,time; from pathlib import Path; Path({str(pid_file)!r}).write_text(str(os.getpid())); time.sleep(20)"
        job = self.submit([sys.executable, "-c", code], timeout=0.3)
        result = self.wait_terminal(job["id"])
        self.assertEqual((result["state"], result["exit_code"]), ("failed", 124))
        self.assertIn("exceeded", result["error"])
        self.assertFalse(DaemonCliIntegrationTests.pid_is_live(int(pid_file.read_text())))
        self.assertFalse(self.daemon.status()["policy"]["active"])

    def test_cancel_active_cleans_child_before_successor_and_cancels_pending(self) -> None:
        child_file = self.root / "child-pid"
        child_code = (
            "import os,signal,time; from pathlib import Path; "
            "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            f"Path({str(child_file)!r}).write_text(str(os.getpid())); time.sleep(20)"
        )
        parent_code = (
            "import subprocess,sys,time; "
            f"subprocess.Popen([sys.executable,'-c',{child_code!r}]); time.sleep(20)"
        )
        first = self.submit([sys.executable, "-c", parent_code])
        self.wait_for(child_file.exists, "a real descendant process")
        child_pid = int(child_file.read_text())
        marker = self.root / "must-not-run"
        pending = self.submit([sys.executable, "-c", f"from pathlib import Path; Path({str(marker)!r}).touch()"], "B")
        self.daemon.handle({"action": "cancel", "id": pending["id"]})
        self.daemon.handle({"action": "cancel", "id": first["id"]})
        code = textwrap.dedent(f"""
            from pathlib import Path
            import sys
            path = Path('/proc/{child_pid}/stat')
            if path.exists():
                raw = path.read_text()
                state = raw[raw.rfind(')') + 2:].split()[0]
                if state not in ('Z', 'X'): sys.exit(42)
        """)
        successor = self.submit([sys.executable, "-c", code], "C")
        self.assertEqual(self.wait_terminal(first["id"])["exit_code"], 130)
        self.assertEqual(self.wait_terminal(pending["id"])["state"], "cancelled")
        self.assertEqual(self.wait_terminal(successor["id"])["exit_code"], 0)
        self.assertFalse(marker.exists())
        self.assertFalse(DaemonCliIntegrationTests.pid_is_live(child_pid))

    def test_job_waits_for_fresh_memory_reading_without_starting_early(self) -> None:
        self.set_available_mib(100)
        output = self.root / "memory-admitted"
        job = self.submit([sys.executable, "-c", f"from pathlib import Path; Path({str(output)!r}).touch()"])
        self.wait_for(lambda: self.daemon.waiting_reason, "memory admission wait reason")
        self.assertEqual(self.daemon.handle({"action": "get", "id": job["id"]})["state"], "queued")
        self.assertFalse(output.exists())
        self.assertFalse(self.daemon.status()["policy"]["active"])
        self.set_available_mib(1800)
        self.assertEqual(self.wait_terminal(job["id"])["exit_code"], 0)
        self.assertTrue(output.exists())

    def test_daemon_lock_prevents_duplicate_scheduler(self) -> None:
        from devqueue.server import Daemon
        with self.assertRaisesRegex(RuntimeError, "already owns"):
            Daemon(self.state, "plain-test", {})
        job = self.submit([sys.executable, "-c", "print('lock owner remains usable')"])
        self.assertEqual(self.wait_terminal(job["id"])["exit_code"], 0)


if __name__ == "__main__":
    unittest.main()
