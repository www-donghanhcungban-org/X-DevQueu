"""A durable, fair, queue with a bounded number of slots for local development jobs.

Only public job metadata is written to disk.  In particular, a submitted
environment is never persisted, so queued jobs cannot safely resume after a
daemon restart.  Previously active jobs require backend reconciliation before
another job can be granted a slot (``max_active`` of them, one by default).
"""

from __future__ import annotations

import copy
import json
import math
import os
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Iterator


ACTIVE_STATES = frozenset({"running", "blocked"})
TERMINAL_STATES = frozenset({"succeeded", "failed", "cancelled", "interrupted"})
JOB_STATES = ACTIVE_STATES | TERMINAL_STATES | {"queued"}


@dataclass
class Job:
    id: str
    session: str
    command: list[str]
    cwd: str
    env: dict[str, str] = field(repr=False)
    requested_memory_bytes: int | None
    submitted_at: float
    state: str = "queued"
    started_at: float | None = None
    finished_at: float | None = None
    exit_code: int | None = None
    error: str | None = None
    unit: str = ""
    log_path: str = ""
    allocated_memory_bytes: int | None = None
    timeout_seconds: float = 1800.0

    def __post_init__(self) -> None:
        self.command = list(self.command)
        self.env = dict(self.env)
        if not self.unit:
            self.unit = f"devqueue-job-{self.id}.scope"

    def snapshot(self) -> dict[str, Any]:
        """Return public metadata, without environment variables or aliases.

        Commands and working directories are deliberately included: clients
        need them to identify jobs.  Callers should still avoid putting secrets
        directly into command-line arguments.
        """
        return {
            item.name: copy.deepcopy(getattr(self, item.name))
            for item in fields(self)
            if item.name != "env"
        }


class QueueStore:
    """Thread-safe queue whose successful grants have been saved to disk.

    ``condition`` uses an RLock and is public so the daemon can wait for changes.
    Methods acquire it internally and can also be called while holding it.
    Job objects are live records; mutate them only through ``update_job``.
    """

    HISTORY_LIMIT = 200
    STATE_VERSION = 1

    def __init__(self, state_dir: Path, max_active: int = 1) -> None:
        if isinstance(max_active, bool) or not isinstance(max_active, int) or max_active < 1:
            raise ValueError("max_active must be a positive integer")
        self.max_active = max_active
        self.state_dir = Path(state_dir).expanduser().absolute()
        self.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.state_dir.chmod(0o700)
        self.logs_dir = self.state_dir / "logs"
        self.logs_dir.mkdir(exist_ok=True, mode=0o700)
        self.logs_dir.chmod(0o700)
        self.state_path = self.state_dir / "jobs.json"
        self.condition = threading.Condition(threading.RLock())
        self._jobs: dict[str, Job] = {}
        self._last_served: dict[str, int] = {}
        self._served_sequence = 0
        self._recovery_ids: set[str] = set()
        self._load()

    def _load(self) -> None:
        if not self.state_path.exists():
            return
        with self.state_path.open("r", encoding="utf-8") as stream:
            document = json.load(stream)
        if not isinstance(document, dict) or document.get("version") != self.STATE_VERSION:
            raise ValueError("Unsupported or invalid queue state file")
        records = document.get("jobs")
        if not isinstance(records, list):
            raise ValueError("Invalid jobs in queue state file")
        self._served_sequence = int(document.get("served_sequence", 0))
        self._last_served = {
            str(session): int(sequence)
            for session, sequence in document.get("last_served", {}).items()
        }
        public_fields = {item.name for item in fields(Job)} - {"env"}
        changed = False
        recovered_at = time.time()
        for record in records:
            if not isinstance(record, dict):
                raise ValueError("Invalid job record in queue state file")
            # Even a hand-edited state file cannot restore environment values.
            job = Job(**{key: value for key, value in record.items() if key in public_fields}, env={})
            if job.state not in JOB_STATES or job.id in self._jobs:
                raise ValueError("Invalid or duplicate job in queue state file")
            if job.state == "queued":
                job.state = "interrupted"
                job.finished_at = recovered_at
                job.error = (
                    "Daemon restarted while this job was queued. Resubmit it; "
                    "job environments are not persisted."
                )
                changed = True
            elif job.state in ACTIVE_STATES:
                self._recovery_ids.add(job.id)
            self._jobs[job.id] = job
        self.state_path.chmod(0o600)
        if changed:
            self._save()

    def _retained_jobs(self) -> dict[str, Job]:
        finished = [job for job in self._jobs.values() if job.state in TERMINAL_STATES]
        # Preserve newest insertions when timestamps happen to be identical.
        finished.reverse()
        finished.sort(
            key=lambda job: job.finished_at if job.finished_at is not None else job.submitted_at,
            reverse=True,
        )
        retained_ids = {job.id for job in finished[: self.HISTORY_LIMIT]}
        return {
            job_id: job
            for job_id, job in self._jobs.items()
            if job.state not in TERMINAL_STATES or job_id in retained_ids
        }

    def _save(self) -> None:
        """Write atomically, and trim memory only after the write succeeds."""
        retained = self._retained_jobs()
        retained_sessions = {job.session for job in retained.values()}
        last_served = {
            session: sequence
            for session, sequence in self._last_served.items()
            if session in retained_sessions
        }
        document = {
            "version": self.STATE_VERSION,
            "served_sequence": self._served_sequence,
            "last_served": last_served,
            "jobs": [job.snapshot() for job in retained.values()],
        }
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".jobs-", suffix=".tmp", dir=self.state_dir
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                os.fchmod(stream.fileno(), 0o600)
                json.dump(document, stream, ensure_ascii=False, separators=(",", ":"))
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_path, self.state_path)
            directory_fd = os.open(self.state_dir, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            temporary_path.unlink(missing_ok=True)
        self._jobs = retained
        self._last_served = last_served
        self._recovery_ids.intersection_update(retained)

    @contextmanager
    def _mutation(self) -> Iterator[None]:
        """Roll back in-memory changes when persistence reports a failure.

        A post-replace fsync failure can leave a newer disk snapshot.  The
        operation still fails and no slot is granted; restart reconciliation
        treats a potentially persisted active record conservatively.
        """
        previous_jobs = dict(self._jobs)
        previous_values = {
            job_id: {item.name: copy.deepcopy(getattr(job, item.name)) for item in fields(job)}
            for job_id, job in previous_jobs.items()
        }
        previous_served = dict(self._last_served)
        previous_sequence = self._served_sequence
        previous_recovery = set(self._recovery_ids)
        try:
            yield
            self._save()
        except BaseException:
            for job_id, job in previous_jobs.items():
                for name, value in previous_values[job_id].items():
                    setattr(job, name, value)
            self._jobs = previous_jobs
            self._last_served = previous_served
            self._served_sequence = previous_sequence
            self._recovery_ids = previous_recovery
            raise
        self.condition.notify_all()

    def add_job(
        self,
        session: str,
        command: list[str],
        cwd: str,
        env: dict[str, str],
        memory_bytes: int | None = None,
        timeout_seconds: float = 1800.0,
    ) -> Job:
        if not isinstance(session, str) or not session.strip():
            raise ValueError("A nonempty session name is required")
        if not isinstance(command, (list, tuple)) or not command or not all(
            isinstance(argument, str) and "\0" not in argument for argument in command
        ) or not command[0]:
            raise ValueError("A nonempty command argument list is required")
        if memory_bytes is not None and (
            isinstance(memory_bytes, bool) or not isinstance(memory_bytes, int) or memory_bytes <= 0
        ):
            raise ValueError("Requested memory must be a positive byte count")
        if not isinstance(env, dict) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in env.items()
        ):
            raise ValueError("Environment keys and values must be strings")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or (
            not math.isfinite(timeout_seconds) or timeout_seconds <= 0
        ):
            raise ValueError("Timeout must be a positive finite number of seconds")
        with self.condition:
            job_id = uuid.uuid4().hex
            job = Job(
                id=job_id,
                session=session,
                command=list(command),
                cwd=str(cwd),
                env=dict(env),
                requested_memory_bytes=memory_bytes,
                submitted_at=time.time(),
                log_path=str(self.logs_dir / f"{job_id}.log"),
                timeout_seconds=float(timeout_seconds),
            )
            with self._mutation():
                self._jobs[job.id] = job
                # New sessions join at the current turn, rather than jumping
                # ahead of sessions that have already waited for a turn.
                self._last_served.setdefault(session, self._served_sequence)
            return job

    def queued_candidates(self) -> list[Job]:
        """Queued jobs in the order they should start, or none while every slot is taken.

        Every session's front job comes first, sessions taking turns (served longest ago
        first), so the first entry is the job ``peek_next_job`` names. Later jobs of a session
        follow, still in submission order. The daemon walks past a job only when it cannot be
        admitted, to let a smaller one fill the gap; that is the one case where a session's
        later job may start before its earlier one.
        """
        with self.condition:
            if self.active_count() >= self.max_active:
                return []
            queued = self.queued_jobs()
            fronts: dict[str, str] = {}
            for job in queued:
                fronts.setdefault(job.session, job.id)
            position = {job.id: index for index, job in enumerate(queued)}
            return sorted(queued, key=lambda job: (
                fronts[job.session] != job.id, self._last_served.get(job.session, 0), position[job.id]))

    def queued_jobs(self) -> list[Job]:
        """Every queued job in submission order, whether or not a slot is free."""
        with self.condition:
            return [job for job in self._jobs.values() if job.state == "queued"]

    def peek_next_job(self) -> Job | None:
        """Inspect the next eligible job without granting a slot or timestamp.

        The daemon can hold ``condition`` around admission checks and a later
        ``next_job`` call to keep this selection stable.
        """
        with self.condition:
            candidates = self.queued_candidates()
            return candidates[0] if candidates else None

    def next_job(self, job_id: str | None = None) -> Job | None:
        """Start the head job, or the named queued job when the daemon lets it pass the head."""
        with self.condition:
            job = self.peek_next_job() if job_id is None else self._jobs.get(job_id)
            if job is None or job.state != "queued" or self.active_count() >= self.max_active:
                return None
            with self._mutation():
                job.state = "running"
                job.started_at = time.time()
                self._served_sequence += 1
                self._last_served[job.session] = self._served_sequence
            return job

    def get_job(self, job_id: str) -> Job | None:
        with self.condition:
            return self._jobs.get(job_id)

    def list_jobs(self) -> list[dict[str, Any]]:
        with self.condition:
            jobs = list(reversed(self._jobs.values()))
            jobs.sort(key=lambda job: job.submitted_at, reverse=True)
            return [job.snapshot() for job in jobs]

    def update_job(self, job_id: str, **changes: Any) -> Job:
        mutable_fields = {item.name for item in fields(Job)} - {"id"}
        unknown = set(changes) - mutable_fields
        if unknown:
            raise ValueError(f"Unknown or immutable job fields: {', '.join(sorted(unknown))}")
        if "state" in changes and changes["state"] not in JOB_STATES:
            raise ValueError("Invalid job state")
        with self.condition:
            job = self._jobs[job_id]
            target_state = changes.get("state", job.state)
            if target_state in ACTIVE_STATES and job.state not in ACTIVE_STATES:
                if self.active_count() >= self.max_active:
                    raise RuntimeError(f"All {self.max_active} heavy slot(s) are already in use")
            with self._mutation():
                for name, value in changes.items():
                    setattr(job, name, copy.deepcopy(value))
                if target_state in TERMINAL_STATES:
                    if job.finished_at is None:
                        job.finished_at = time.time()
                    self._recovery_ids.discard(job.id)
            return job

    def cancel_queued(self, job_id: str) -> bool:
        with self.condition:
            job = self._jobs.get(job_id)
            if job is None or job.state != "queued":
                return False
            self.update_job(job_id, state="cancelled", finished_at=time.time())
            return True

    def active_count(self) -> int:
        """A blocked job retains its slot until backend cleanup is verified."""
        with self.condition:
            return sum(job.state in ACTIVE_STATES for job in self._jobs.values())

    def has_running(self) -> bool:
        return self.active_count() > 0

    @property
    def recovery_jobs(self) -> list[Job]:
        with self.condition:
            return [
                job
                for job_id, job in self._jobs.items()
                if job_id in self._recovery_ids and job.state in ACTIVE_STATES
            ]
