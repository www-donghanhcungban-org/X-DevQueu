"""A per-user daemon. It owns job lifetimes; clients never own a lease."""

from __future__ import annotations

import base64
import fcntl
import json
import math
import os
import signal
import socket
import socketserver
import struct
import threading
import time
from pathlib import Path
from typing import Any

from .backend import MAX_HEAVY_JOBS, PlainBackend, SystemdBackend
from .common import MAX_MESSAGE
from .queueing import ACTIVE_STATES, QueueStore, TERMINAL_STATES
from .resources import MemoryPolicy
from . import __version__, diag


class Daemon:
    def __init__(self, state_dir: Path, backend_name: str, config: dict[str, Any]):
        self.state_dir = state_dir
        self.config = config
        state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        if state_dir.stat().st_uid != os.getuid():
            raise PermissionError("State directory belongs to another user.")
        state_dir.chmod(0o700)
        descriptor = os.open(state_dir / "daemon.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        self.lock_file = os.fdopen(descriptor, "w")
        try:
            fcntl.flock(self.lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.lock_file.close()
            raise RuntimeError("Another DevQueue daemon already owns this queue.") from None
        self.policy_lock = None
        if backend_name == "systemd":
            # Slices belong to the user manager, so changing --state-dir must not
            # create a second independent 70/30 policy controller.
            policy_dir = Path.home() / ".local/state/devqueue-policy"
            policy_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            if policy_dir.stat().st_uid != os.getuid():
                raise PermissionError("Policy lock directory belongs to another user.")
            policy_dir.chmod(0o700)
            fd = os.open(policy_dir / "policy.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            self.policy_lock = os.fdopen(fd, "r+")
            try:
                fcntl.flock(self.policy_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                self.policy_lock.close()
                raise RuntimeError("Another DevQueue daemon already controls this user's CPU policy.") from None
            previous_text = self.policy_lock.read().strip()
            if previous_text:
                try:
                    previous_state = Path(json.loads(previous_text)["state_dir"]).resolve()
                except (ValueError, KeyError, TypeError) as exc:
                    raise RuntimeError("Invalid prior policy identity; inspect the policy lock before recovery.") from exc
                if previous_state != state_dir.resolve() and any(
                    (previous_state / "launchers").glob("*.json")
                ):
                    raise RuntimeError(
                        f"Unresolved launcher records exist in {previous_state}. "
                        "Restart using that --state-dir and reconcile it before switching queues."
                    )
        self.max_heavy = int(config.get("max_heavy_jobs", MAX_HEAVY_JOBS))
        self.store = QueueStore(state_dir, max_active=self.max_heavy)
        self.backend = (SystemdBackend if backend_name == "systemd" else PlainBackend)(state_dir, config)
        self.memory = MemoryPolicy(reserve_bytes=config.get("reserve_memory_bytes"))
        self.stopping = threading.Event()
        self.cancel_ids: set[str] = set()
        self.waiting_reason = ""
        self.fatal_error = ""
        self.active_procs: dict[str, Any] = {}
        self.executions: set[threading.Thread] = set()
        self.in_flight: set[str] = set()
        self.outcomes: dict[str, tuple[str, int, str | None]] = {}
        self.blocked_since: dict[str, float] = {}
        patience = config.get("backfill_patience_seconds", 300)
        if isinstance(patience, bool) or not isinstance(patience, (int, float)) \
                or not math.isfinite(patience) or patience < 0:
            raise ValueError("backfill_patience_seconds must be a finite number of seconds, zero or more")
        self.backfill_patience = float(patience)
        self.slot_lock = threading.RLock()  # makes "who holds a slot" and enter/leave one atomic step
        self.held: set[str] = set()  # jobs that took a heavy hold and have not released it
        self.http_server = None
        self.server = None
        self.backend.ensure_ready()
        for job in self.store.recovery_jobs:
            try:
                self.backend.recover_job(job)
                self.store.update_job(
                    job.id, state="interrupted", finished_at=time.time(), exit_code=125,
                    error="Daemon restarted; previous scope stopped. Resubmit this job.",
                )
            except Exception as exc:
                self.store.update_job(job.id, state="blocked", error=f"Recovery blocked: {exc}")
                self.fatal_error = str(exc)
        if not self.store.has_running():
            self.backend.leave_heavy()
        if self.policy_lock is not None:
            self.policy_lock.seek(0)
            json.dump({"state_dir": str(state_dir.resolve())}, self.policy_lock)
            self.policy_lock.truncate()
            self.policy_lock.flush()
            os.fsync(self.policy_lock.fileno())

    @property
    def fatal_error(self) -> str:
        return self._fatal_error

    @fatal_error.setter
    def fatal_error(self, value: str) -> None:
        # Recorded once per distinct message; the scheduler loop retries every 0.5 s.
        if value and value != getattr(self, "_fatal_error", ""):
            diag.record(self.state_dir, "daemon_error", error=value)
        self._fatal_error = value

    def memory_snapshot(self) -> dict[str, Any]:
        return self.memory.snapshot(common_usage=self.backend.common_memory_bytes())

    def status(self) -> dict[str, Any]:
        with self.store.condition:
            jobs = self.store.list_jobs()
            current = next((self.store.get_job(j["id"]) for j in jobs if j["state"] in ("running", "blocked")), None)
        # systemctl can take seconds; never block submit/cancel/worker meanwhile.
        metrics = self.backend.metrics(current) if current else {}
        return {
            "version": __version__,
            "daemon_pid": os.getpid(),
            "policy": self.backend.status(),
            "memory": self.memory_snapshot(),
            "jobs": jobs,
            "metrics": metrics,
            "waiting_reason": self.waiting_reason,
            "error": self.fatal_error,
            "stopping": self.stopping.is_set(),
        }

    def handle(self, message: dict[str, Any]) -> Any:
        action = message.get("action")
        if action == "status":
            return self.status()
        if action == "submit":
            if self.stopping.is_set():
                raise ValueError("Daemon is stopping.")
            command = message.get("command")
            if not isinstance(command, list) or not command or not all(
                isinstance(part, str) and "\0" not in part for part in command
            ):
                raise ValueError("Command must be a nonempty list of literal arguments.")
            if sum(len(part) for part in command) > 65536:
                raise ValueError("Command is too long.")
            session = message.get("session", "default")
            if not isinstance(session, str) or not session or len(session) > 100 or any(ord(c) < 32 for c in session):
                raise ValueError("Session name must contain 1–100 printable characters.")
            cwd = message.get("cwd")
            if not isinstance(cwd, str) or not Path(cwd).is_dir():
                raise ValueError("Working directory does not exist.")
            env = message.get("env")
            if not isinstance(env, dict) or not all(
                isinstance(k, str) and isinstance(v, str) and k and "=" not in k
                and "\0" not in k and "\0" not in v for k, v in env.items()
            ):
                raise ValueError("Invalid environment.")
            requested = message.get("memory_bytes")
            if requested is not None and (type(requested) is not int or requested <= 0):
                raise ValueError("Memory request must be a positive integer in bytes.")
            if requested is not None and requested < os.sysconf("SC_PAGE_SIZE"):
                raise ValueError("Memory request must be at least one operating-system page.")
            raw_timeout = message.get("timeout")
            if raw_timeout is None:
                raw_timeout = self.config.get("default_timeout_seconds", 1800)
            if isinstance(raw_timeout, bool) or not isinstance(raw_timeout, (int, float)):
                raise ValueError("Timeout must be a number of seconds.")
            timeout = float(raw_timeout)
            if not math.isfinite(timeout) or timeout <= 0:
                raise ValueError("Timeout must be finite and positive.")
            if requested is not None:
                snapshot = self.memory_snapshot()
                cap = snapshot["heavy_cap"]
                if not snapshot.get("error") and requested > cap:
                    raise ValueError(
                        f"Requested memory ({requested} bytes) exceeds the heavy 70% budget "
                        f"({cap} bytes). Reduce the request or change WSL's overall memory allocation."
                    )
            job = self.store.add_job(session, command, cwd, env, requested, timeout_seconds=timeout)
            return job.snapshot()
        if action in ("get", "cancel", "logs"):
            job_id = message.get("id")
            if not isinstance(job_id, str):
                raise ValueError("Job ID is required.")
            job = self.store.get_job(job_id)
            if job is None:
                raise ValueError("Job not found.")
            if action == "get":
                return job.snapshot()
            if action == "cancel":
                with self.store.condition:
                    if not self.store.cancel_queued(job.id) and job.state not in TERMINAL_STATES:
                        self.cancel_ids.add(job.id)
                        self.store.condition.notify_all()
                    elif job.state == "cancelled" and job.exit_code is None:
                        self.store.update_job(job.id, exit_code=130)
                return self.store.get_job(job.id).snapshot()
            offset = message.get("offset", 0)
            if type(offset) is not int or offset < 0:
                raise ValueError("Invalid log offset.")
            try:
                with Path(job.log_path).open("rb") as stream:
                    stream.seek(offset)
                    data = stream.read(32768)
                    new_offset = stream.tell()
            except FileNotFoundError:
                data, new_offset = b"", offset
            return {"data_base64": base64.b64encode(data).decode("ascii"), "offset": new_offset,
                    "state": job.state, "exit_code": job.exit_code, "error": job.error}
        if action == "stop":
            self.stopping.set()
            with self.store.condition:
                for snapshot in self.store.list_jobs():
                    self.store.cancel_queued(snapshot["id"])
                self.store.condition.notify_all()
            return {"stopping": True}
        raise ValueError("Unknown action.")

    def _recover_cancelled_blocked(self) -> None:
        for data in self.store.list_jobs():
            if data["state"] not in ("blocked", "running") or data["id"] not in self.cancel_ids:
                continue
            if data["id"] in self.in_flight or data["id"] in self.active_procs:
                continue  # an execution thread owns this job and will clean it up itself
            job = self.store.get_job(data["id"])
            try:
                self.backend.recover_job(job)
                with self.slot_lock:
                    if job.id in self.held or not self.held:  # never release a hold that belongs to another job
                        self._leave(job.id)
                self.store.update_job(job.id, state="cancelled", finished_at=time.time(), exit_code=130,
                                      error="Cancelled after reconciling the previous scope.")
                if not any(item["state"] == "blocked" for item in self.store.list_jobs()):
                    self.fatal_error = ""  # keep the message while another job is still blocked
            except Exception as exc:
                self.fatal_error = f"Cleanup still blocked: {exc}"
            finally:
                self.cancel_ids.discard(job.id)

    def worker(self) -> None:
        while not self.stopping.is_set():
            self._recover_cancelled_blocked()
            try:
                with self.store.condition:
                    chosen = self._choose_candidate()
                    if chosen is None:
                        self.store.condition.wait(timeout=0.5)
                        continue
                    candidate, memory = chosen
                    page = os.sysconf("SC_PAGE_SIZE")
                    memory = memory // page * page
                    # An allocation write must not leave a phantom active grant
                    # if persistence fails before a process can be launched.
                    self.store.update_job(candidate.id, allocated_memory_bytes=memory)
                    job = self.store.next_job(candidate.id)
                self.in_flight.add(job.id)
                thread = threading.Thread(target=self._run_execution, args=(job, memory), daemon=True)
                self.executions.add(thread)
                try:
                    thread.start()
                    if self.fatal_error.startswith("Scheduling stopped"):
                        self.fatal_error = ""  # a transient scheduling failure has recovered
                except BaseException:
                    # No thread owns this job, so hand it back instead of stranding the slot.
                    self.in_flight.discard(job.id)
                    self.executions.discard(thread)
                    try:
                        self.store.update_job(job.id, state="queued", started_at=None,
                                              allocated_memory_bytes=None, error=None)
                    except Exception as requeue:  # keep the original start error as the one reported
                        diag.record(self.state_dir, "daemon_error", error=f"Could not requeue job {job.id}: {requeue}")
                    raise
            except Exception as exc:
                self.fatal_error = f"Scheduling stopped: {exc}"
                # A failed persistence or resource transition must never open a second slot.
                self.stopping.wait(0.5)

    def _choose_candidate(self):
        """Pick the job to start now, letting a smaller job pass one that RAM cannot fit yet.

        Walks the queue in start order and takes the first job memory admits. A job that was
        passed over for ``backfill_patience`` seconds is never overtaken again, so it cannot be
        starved: the queue then waits for memory to free up for it. A zero patience turns
        backfill off. A request that can never fit is failed instead of blocking the queue.
        """
        # Forget waits only of jobs that left the queue: a full house must not reset the clocks.
        queued_ids = {job.id for job in self.store.queued_jobs()}
        for stale in set(self.blocked_since) - queued_ids:
            del self.blocked_since[stale]
        common_usage, committed = self.backend.common_memory_bytes(), self.committed_memory()
        head_reason = ""
        for candidate in self.store.queued_candidates():
            memory, reason = self.memory.admit(
                candidate.requested_memory_bytes, common_usage=common_usage,
                committed=committed, slots=self.max_heavy,
            )
            if memory is not None:
                self.blocked_since.pop(candidate.id, None)
                self.waiting_reason = head_reason  # still names the job that was passed over, if any
                return candidate, memory
            if self._can_never_fit(candidate, common_usage):
                self.store.update_job(candidate.id, state="failed", exit_code=125, error=reason,
                                      finished_at=time.time())
                continue
            head_reason = head_reason or reason  # the first job still waiting names the wait
            now = time.monotonic()  # one reading, so a first wait is exactly zero, not slightly negative
            waited = now - self.blocked_since.setdefault(candidate.id, now)
            if waited >= self.backfill_patience:
                break
        self.waiting_reason = head_reason
        return None

    def _can_never_fit(self, job, common_usage: int) -> bool:
        requested = job.requested_memory_bytes
        if not requested:
            return False
        snapshot = self.memory.snapshot(common_usage=common_usage)
        return not snapshot.get("error") and requested > snapshot["heavy_cap"]

    def committed_memory(self, exclude: str | None = None) -> int:
        """Bytes already granted to active heavy jobs other than ``exclude``."""
        with self.store.condition:
            return sum(
                job["allocated_memory_bytes"] or 0
                for job in self.store.list_jobs()
                if job["state"] in ACTIVE_STATES and job["id"] != exclude
            )

    def _leave(self, job_id: str) -> None:
        with self.slot_lock:
            self.backend.leave_heavy()
            self.held.discard(job_id)

    def _run_execution(self, job, memory: int) -> None:
        try:
            self.execute(job, memory)
        except Exception as exc:
            # Never let a worker thread die silently while it holds a heavy slot.
            message = f"Execution thread failed: {exc}"
            owns_resources = job.id in self.held or job.id in self.active_procs
            if owns_resources:  # only a stranded slot is a daemon-level fault worth reporting indefinitely
                self.fatal_error = message
            try:
                if owns_resources:  # keep the slot until cleanup is verified
                    self.store.update_job(job.id, state="blocked", error=message)
                else:  # nothing is held: record the real result if execute already had one
                    state, code, error = self.outcomes.get(job.id, ("failed", 125, message))
                    self.store.update_job(job.id, state=state, exit_code=code, error=error, finished_at=time.time())
            except Exception as persist:  # the slot stays held until restart reconciliation; leave a trace
                diag.record(self.state_dir, "daemon_error", error=f"Could not record job {job.id}: {persist}")
        finally:
            self.outcomes.pop(job.id, None)
            self.in_flight.discard(job.id)
            with self.store.condition:
                self.executions.discard(threading.current_thread())
                self.store.condition.notify_all()

    def execute(self, job, memory: int) -> None:
        proc = None
        entered = False  # only a job that took a heavy hold may release one
        final_state, code, error = "failed", 125, None
        try:
            if self.stopping.is_set() or job.id in self.cancel_ids:
                self.store.update_job(job.id, state="cancelled", exit_code=130,
                                      finished_at=time.time(), error="Cancelled before launch.")
                return
            # Claim before entering so recovery of another job never sees this live job as holdless.
            with self.slot_lock:
                self.held.add(job.id)
                try:
                    self.backend.enter_heavy()
                except BaseException:
                    self.held.discard(job.id)
                    raise
            entered = True
            # CPU transitions can take time. Measure RAM again immediately
            # before the command starts; a queued estimate is not a reservation.
            fresh_memory, reason = self.memory.admit(
                job.requested_memory_bytes, common_usage=self.backend.common_memory_bytes(),
                committed=self.committed_memory(exclude=job.id), slots=self.max_heavy,
            )
            if fresh_memory is None:
                self._leave(job.id)
                entered = False
                self.waiting_reason = reason
                with self.store.condition:
                    if self.stopping.is_set() or job.id in self.cancel_ids:
                        self.store.update_job(job.id, state="cancelled", exit_code=130,
                                              finished_at=time.time(), error="Cancelled before launch.")
                    else:
                        self.store.update_job(job.id, state="queued", started_at=None,
                                              allocated_memory_bytes=None, error=None)
                return
            memory = min(memory, fresh_memory)
            memory = memory // os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PAGE_SIZE")
            self.store.update_job(job.id, allocated_memory_bytes=memory, started_at=time.time())
            if self.stopping.is_set() or job.id in self.cancel_ids:
                self._leave(job.id)
                entered = False
                self.store.update_job(job.id, state="cancelled", exit_code=130,
                                      finished_at=time.time(), error="Cancelled before launch.")
                return
            began = time.monotonic()
            proc = self.backend.start_job(job, memory)
            self.active_procs[job.id] = proc
            while proc.poll() is None:
                if self.stopping.is_set() or job.id in self.cancel_ids:
                    final_state, code, error = "cancelled", 130, "Cancelled by the user or daemon shutdown."
                    break
                if time.monotonic() - began >= job.timeout_seconds:
                    final_state, code, error = "failed", 124, f"Job exceeded {job.timeout_seconds:g} seconds."
                    break
                self.stopping.wait(0.1)
            else:
                result = proc.returncode
                code = result if result >= 0 else 128 - result
                final_state = "succeeded" if code == 0 else "failed"
            self.backend.cleanup_job(job, proc, cancel=proc.poll() is None)
        except Exception as exc:
            error = f"Execution error: {exc}"
            try:
                self.backend.cleanup_job(job, proc, cancel=True)
            except Exception as cleanup:
                self.store.update_job(job.id, state="blocked", error=f"{error}; cleanup blocked: {cleanup}")
                self.fatal_error = str(cleanup)
                return
        finally:
            self.active_procs.pop(job.id, None)
            self.cancel_ids.discard(job.id)
        # Restore the common CPU allowance only after every scoped child has stopped.
        self.outcomes[job.id] = (final_state, code, error)
        try:
            if entered:
                self._leave(job.id)
            self.store.update_job(
                job.id, state=final_state, exit_code=code, error=error, finished_at=time.time()
            )
        except Exception as exc:
            self.fatal_error = f"Finalization blocked: {exc}"
            self.store.update_job(job.id, state="blocked", error=self.fatal_error)

    def serve(self) -> None:
        daemon = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                self.request.settimeout(10)
                try:
                    credentials = self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                    _, uid, _ = struct.unpack("3i", credentials)
                    if uid != os.getuid():
                        raise PermissionError("Only the daemon's user can access this queue.")
                    raw = self.rfile.readline(MAX_MESSAGE + 1)
                    if len(raw) > MAX_MESSAGE or not raw.endswith(b"\n"):
                        raise ValueError("Invalid or oversized request.")
                    message = json.loads(raw)
                    if not isinstance(message, dict):
                        raise ValueError("Request must be an object.")
                    result = {"ok": True, "result": daemon.handle(message)}
                except Exception as exc:
                    result = {"ok": False, "error": str(exc)}
                self.wfile.write(json.dumps(result, ensure_ascii=False).encode() + b"\n")

        class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
            daemon_threads = True
            def server_bind(self):
                super().server_bind()
                os.chmod(self.server_address, 0o600)

        address = self.state_dir / "queue.sock"
        if len(os.fsencode(address)) > 100:
            raise ValueError("Use a shorter state directory (Unix socket path is too long).")
        address.unlink(missing_ok=True)
        self.server = Server(str(address), Handler)
        server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        worker_thread = threading.Thread(target=self.worker, daemon=True)
        server_thread.start()
        worker_thread.start()
        previous_handlers = {}
        if threading.current_thread() is threading.main_thread():
            for signum in (signal.SIGTERM, signal.SIGINT):
                previous_handlers[signum] = signal.signal(signum, lambda *_: self.stopping.set())
        print(f"DevQueue ready: {address} [{self.backend.status()['backend']}]", flush=True)
        try:
            while not self.stopping.wait(0.5):
                pass
        finally:
            with self.store.condition:
                for data in self.store.list_jobs():
                    self.store.cancel_queued(data["id"])
                self.store.condition.notify_all()
            # Never release the policy lock while a cleanup worker can still
            # own live processes. A service-manager kill is reconciled on restart.
            worker_thread.join()
            list(map(threading.Thread.join, list(self.executions)))
            self.server.shutdown()
            self.server.server_close()
            address.unlink(missing_ok=True)
            if not self.store.has_running():
                self.backend.leave_heavy()
            if self.policy_lock is not None:
                self.policy_lock.close()
            self.lock_file.close()
            for signum, previous in previous_handlers.items():
                signal.signal(signum, previous)
