"""Execution backends for DevQueue.

The production backend uses the current user's systemd manager.  Its CPU
policy covers the two managed slices only; it does not control Windows or
unrelated Linux processes.  PlainBackend is deliberately test-only.
"""
from __future__ import annotations

import math
import json
from decimal import Decimal, ROUND_FLOOR
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from typing import Any


CGROUP_ROOT = Path("/sys/fs/cgroup")
PARENT_SLICE = "devqueue.slice"
COMMON_SLICE = "devqueue-common.slice"
HEAVY_SLICE = "devqueue-heavy.slice"
# Recent systemd-run versions expand $VARIABLE in --scope command arguments.
# Send the literal argv through a temporary environment entry, removed before
# exec. This also supports older systemd without --expand-environment=no.
_ARGV_ENV = "DEVQUEUE_EXEC_ARGV"
_LAUNCH_ENV = "DEVQUEUE_LAUNCH_ARGV"
_EXEC_HELPER = (
    "import json,os; "
    "args=json.loads(os.environ.pop('DEVQUEUE_EXEC_ARGV')); "
    "os.execvpe(args[0],args,os.environ)"
)
_GATE_HELPER = (
    "import json,os,sys\n"
    "fd=int(sys.argv[1])\n"
    "token=os.read(fd,1)\n"
    "os.close(fd)\n"
    "if token != b'R': sys.exit(125)\n"
    "args=json.loads(os.environ.pop('DEVQUEUE_LAUNCH_ARGV'))\n"
    "os.execvpe(args[0],args,os.environ)\n"
)


class BackendError(RuntimeError):
    """A workload cannot be safely launched or its completion verified."""


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None


def _current_cgroup() -> Path:
    for line in (_read(Path("/proc/self/cgroup")) or "").splitlines():
        if line.startswith("0::"):
            return CGROUP_ROOT / line[3:].lstrip("/")
    return CGROUP_ROOT


def _ancestors(path: Path):
    """Walk a cgroup path to its mount root, without escaping the mount."""
    try:
        path.relative_to(CGROUP_ROOT)
    except ValueError:
        return
    while True:
        yield path
        if path == CGROUP_ROOT:
            return
        path = path.parent


def _cpuset_count(value: str) -> int:
    result: set[int] = set()
    for entry in value.split(","):
        if not entry:
            continue
        if "-" in entry:
            start, end = (int(v) for v in entry.split("-", 1))
            result.update(range(start, end + 1))
        else:
            result.add(int(entry))
    return len(result)


def effective_cpu_capacity(cgroup: Path | None = None) -> float:
    """CPU equivalents visible to this user, excluding our own lane quotas.

    Reading ancestors matters in containers and installations where an admin
    has limited user.slice.  Excluding DevQueue's own tree avoids treating the
    active common lane's 30% quota as the machine's entire capacity.
    """
    try:
        capacity = float(len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        capacity = float(os.cpu_count() or 1)
    for path in _ancestors(cgroup or _current_cgroup()):
        if PARENT_SLICE in path.parts:
            continue
        cpuset = _read(path / "cpuset.cpus.effective")
        if cpuset:
            try:
                count = _cpuset_count(cpuset)
                if count:
                    capacity = min(capacity, float(count))
            except ValueError:
                pass
        quota = _read(path / "cpu.max")
        if quota:
            try:
                amount, period = quota.split()
                if amount != "max" and int(period) > 0:
                    capacity = min(capacity, int(amount) / int(period))
            except (ValueError, ZeroDivisionError):
                pass
    return max(0.01, capacity)


def effective_memory_headroom(cgroup: Path | None = None) -> int | None:
    """Return remaining hard-limit bytes in ancestors, or None if unlimited.

    This does not reserve memory.  The caller must also inspect MemAvailable
    immediately before admission and retain its configured reserve.
    """
    remaining: int | None = None
    for path in _ancestors(cgroup or _current_cgroup()):
        if PARENT_SLICE in path.parts:
            continue
        maximum = _read(path / "memory.max")
        current = _read(path / "memory.current")
        if maximum not in (None, "max") and current is not None:
            try:
                available = max(0, int(maximum) - int(current))
            except ValueError:
                continue
            remaining = available if remaining is None else min(remaining, available)
    return remaining


def _memory_info() -> dict[str, int]:
    values: dict[str, int] = {}
    for line in (_read(Path("/proc/meminfo")) or "").splitlines():
        fields = line.replace(":", "").split()
        if len(fields) >= 2 and fields[0] in ("MemTotal", "MemAvailable"):
            try:
                values[fields[0]] = int(fields[1]) * 1024
            except ValueError:
                pass
    return values


def _runtime_python_check() -> dict[str, Any]:
    """An installed copy records its private interpreter; fail if that interpreter has disappeared."""
    record = Path(__file__).resolve().parent.parent.parent / "python-path"
    try:
        recorded = record.read_text(encoding="utf-8").strip()
    except OSError:
        return {"name": "runtime_python", "ok": True, "detail": "not an installed copy; using " + sys.executable}
    ok = bool(recorded) and os.access(recorded, os.X_OK)
    return {"name": "runtime_python", "ok": ok,
            "detail": recorded if ok else f"recorded interpreter is missing: {recorded}; rerun scripts/setup_wsl.py"}


def diagnose() -> dict[str, Any]:
    """Read-only environment inspection; no services or properties change."""
    kernel = os.uname().release
    wsl = "microsoft" in kernel.lower() or "WSL_INTEROP" in os.environ
    checks: list[dict[str, Any]] = []
    controllers = (_read(CGROUP_ROOT / "cgroup.controllers") or "").split()
    checks.append({"name": "cgroup_v2", "ok": (CGROUP_ROOT / "cgroup.controllers").is_file(),
                   "detail": ", ".join(controllers) or "cgroup v2 mount not found"})
    systemctl = shutil.which("systemctl")
    systemd_run = shutil.which("systemd-run")
    checks.append({"name": "systemd_tools", "ok": bool(systemctl and systemd_run),
                   "detail": "systemctl and systemd-run are required"})
    user_root: Path | None = None
    user_bus = False
    bus_detail = "systemctl not found"
    if systemctl:
        try:
            result = subprocess.run(
                [systemctl, "--user", "show", "--property=ControlGroup", "--value", "--", "-.slice"],
                capture_output=True, text=True, timeout=5,
                env={**os.environ, "LC_ALL": "C"},
            )
            user_bus = result.returncode == 0 and bool(result.stdout.strip())
            bus_detail = result.stdout.strip() or result.stderr.strip()
            if user_bus:
                user_root = CGROUP_ROOT / result.stdout.strip().lstrip("/")
        except (OSError, subprocess.TimeoutExpired) as exc:
            bus_detail = str(exc)
    checks.append({"name": "systemd_user_manager", "ok": user_bus, "detail": bus_detail})
    delegated = (_read((user_root or _current_cgroup()) / "cgroup.controllers") or "").split()
    checks.append({"name": "cpu_and_memory_controllers", "ok": "cpu" in delegated and "memory" in delegated,
                   "detail": ", ".join(delegated) or "controllers are not delegated to this user"})
    checks.append(_runtime_python_check())
    mem = _memory_info()
    return {
        "ready": all(check["ok"] for check in checks),
        "checks": checks, "wsl": wsl, "kernel": kernel,
        "cpu_capacity": effective_cpu_capacity(user_root),
        "memory_total_bytes": mem.get("MemTotal"),
        "memory_available_bytes": mem.get("MemAvailable"),
        "memory_cgroup_headroom_bytes": effective_memory_headroom(user_root),
        "scope": "Managed Linux sessions in this WSL distribution and user account; not Windows processes.",
    }


def _job_unit(job: Any) -> str:
    job_id = str(job.id)
    if not re.fullmatch(r"[a-f0-9]{32}", job_id):
        raise BackendError("Invalid job identifier; refusing to control a systemd unit")
    expected = f"devqueue-job-{job_id}.scope"
    if getattr(job, "unit", expected) != expected:
        raise BackendError("Job unit does not match its identifier")
    return expected


MAX_HEAVY_JOBS = 2


def heavy_cpu_cores(capacity: float) -> float:
    """CPU cores for ONE heavy job: n/2 - 1, at least 1, never above half of n."""
    return min(max(capacity / 2 - 1, 1.0), capacity / 2)


def heavy_lane_cores(capacity: float, slots: int = MAX_HEAVY_JOBS) -> float:
    """Cores for the whole heavy lane: one job's share per slot, always leaving common work some CPU."""
    return min(slots * heavy_cpu_cores(capacity), max(capacity / 2, capacity - 1))


def heavy_cpu_fraction(capacity: float, slots: int = MAX_HEAVY_JOBS) -> float:
    return heavy_lane_cores(capacity, slots) / capacity


def _job_environment(job: Any, state_dir: Path, capacity: float) -> dict[str, str]:
    env = dict(job.env)
    env.update({
        "DEVQUEUE_JOB_ID": str(job.id),
        "DEVQUEUE_SESSION": str(job.session),
        "DEVQUEUE_STATE_DIR": str(state_dir),
        "DEVQUEUE_CPU_BUDGET": f"{heavy_cpu_cores(capacity):g}",
        "DEVQUEUE_WORKERS": str(max(1, math.floor(heavy_cpu_cores(capacity)))),
    })
    return env


def _common_environment(session: str, state_dir: Path, backend_name: str) -> dict[str, str]:
    env = dict(os.environ)
    for key in ("DEVQUEUE_JOB_ID", "DEVQUEUE_WORKERS", "DEVQUEUE_MEMORY_BYTES", "DEVQUEUE_CPU_BUDGET",
                "DEVQUEUE_EXEC_ARGV", "DEVQUEUE_LAUNCH_ARGV", "DEVQUEUE_TEST_MODE"):
        env.pop(key, None)
    env.update({"DEVQUEUE_SESSION": session, "DEVQUEUE_STATE_DIR": str(state_dir),
                "DEVQUEUE_BACKEND": backend_name})
    return env


def _open_log(job: Any):
    path = Path(job.log_path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
    return os.fdopen(fd, "wb", buffering=0)


def _boot_id() -> str:
    try:
        value = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
    except OSError as exc:
        raise BackendError("Cannot read boot identity; refusing an untracked launcher") from exc
    if not re.fullmatch(r"[a-f0-9-]{36}", value):
        raise BackendError("Invalid kernel boot identity")
    return value


def _process_identity(pid: int) -> dict[str, Any] | None:
    try:
        value = (Path("/proc") / str(pid) / "stat").read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise BackendError(f"Cannot verify launcher PID {pid}") from exc
    try:
        fields = value.rsplit(")", 1)[1].split()
        return {"start_time": int(fields[19]), "state": fields[0],
                "pgrp": int(fields[2]), "session": int(fields[3])}
    except (IndexError, ValueError) as exc:
        raise BackendError(f"Invalid process identity for launcher PID {pid}") from exc


def _atomic_private_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".launcher-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


class SystemdBackend:
    name = "systemd"
    enforcement = True

    def __init__(self, state_dir: Path, config: dict[str, Any] | None = None):
        self.state_dir = Path(state_dir).expanduser().resolve()
        self.config = config or {}
        # Resolve with the daemon's trusted environment, never a submitted job's PATH.
        self.systemctl = shutil.which("systemctl")
        self.systemd_run = shutil.which("systemd-run")
        self.cpu_capacity = effective_cpu_capacity()
        self._ready = False
        self._active = False
        self._holders = 0
        self._slot_lock = threading.Lock()
        self.slots = int(self.config.get("max_heavy_jobs", MAX_HEAVY_JOBS))
        self.warnings: list[str] = []
        self._user_root: Path | None = None
        self._launchers: dict[str, subprocess.Popen] = {}

    def _launcher_path(self, job: Any) -> Path:
        _job_unit(job)
        return self.state_dir / "launchers" / f"{job.id}.json"

    def _record_launcher(self, job: Any, proc: subprocess.Popen) -> None:
        identity = _process_identity(proc.pid)
        if identity is None or identity["state"] == "Z":
            raise BackendError("The gated launcher exited before its identity could be recorded")
        if identity["pgrp"] != proc.pid or identity["session"] != proc.pid:
            raise BackendError("The launcher does not have its own process group")
        _atomic_private_json(self._launcher_path(job), {
            "version": 1, "pid": proc.pid, "start_time": identity["start_time"],
            "boot_id": _boot_id(), "unit": _job_unit(job),
        })

    def _read_launcher(self, job: Any) -> dict[str, Any] | None:
        path = self._launcher_path(job)
        try:
            descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise BackendError("Cannot read durable launcher identity") from exc
        try:
            if os.fstat(descriptor).st_uid != os.getuid():
                raise BackendError("Launcher identity belongs to another user")
            with os.fdopen(descriptor, "r", encoding="utf-8") as stream:
                descriptor = -1
                value = json.load(stream)
        except (OSError, ValueError, UnicodeError) as exc:
            raise BackendError("Invalid durable launcher identity; recovery remains blocked") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        if (not isinstance(value, dict) or type(value.get("version")) is not int or value.get("version") != 1
                or type(value.get("pid")) is not int or value["pid"] <= 1
                or type(value.get("start_time")) is not int or value["start_time"] <= 0
                or not isinstance(value.get("boot_id"), str)
                or not re.fullmatch(r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}", value["boot_id"])
                or value.get("unit") != _job_unit(job)):
            raise BackendError("Launcher identity is inconsistent with this job")
        return value

    def _verified_launcher(self, record: dict[str, Any]) -> dict[str, Any] | None:
        if record["boot_id"] != _boot_id():
            return None  # No process from an earlier kernel boot can survive.
        identity = _process_identity(record["pid"])
        if identity is None:
            return None
        if identity["start_time"] != record["start_time"]:
            raise BackendError("Launcher PID was reused; refusing to signal an unrelated process")
        if identity["pgrp"] != record["pid"] or identity["session"] != record["pid"]:
            raise BackendError("Launcher process-group identity changed; recovery remains blocked")
        return identity

    def _stop_launcher(self, record: dict[str, Any] | None, proc: subprocess.Popen | None) -> None:
        if record is None:
            if proc is not None and proc.poll() is None:
                # This is a directly owned, still-gated child: without a durable
                # record its gate was never released and it cannot register a scope.
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)
            return
        identity = self._verified_launcher(record)
        if identity is None or identity["state"] == "Z":
            return
        pid = record["pid"]
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        deadline = time.monotonic() + min(2.0, float(self.config.get("cleanup_timeout", 10)))
        while time.monotonic() < deadline:
            identity = self._verified_launcher(record)
            if identity is None or identity["state"] == "Z":
                return
            time.sleep(0.03)
        # Re-verify before escalation; never trust a persisted numeric PID alone.
        identity = self._verified_launcher(record)
        if identity is not None and identity["state"] != "Z":
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            identity = self._verified_launcher(record)
            if identity is None or identity["state"] == "Z":
                return
            time.sleep(0.03)
        raise BackendError("Launcher has not stopped; a late scope registration remains possible")

    def _assert_launcher_stopped(self, record: dict[str, Any] | None, proc: subprocess.Popen | None) -> None:
        if record is not None and record["boot_id"] == _boot_id():
            identity = self._verified_launcher(record)
            if identity is not None and identity["state"] != "Z":
                raise BackendError("Launcher is still alive; the next slot remains blocked")
            if _live_process_group(record["pid"]):
                raise BackendError("Unexplained launcher descendants remain; the next slot remains blocked")
        if proc is not None and proc.poll() is None:
            raise BackendError("The known launcher has not exited")

    def _ctl(self, *arguments: str, check: bool = True, timeout: float | None = None):
        if not self.systemctl:
            raise BackendError("systemctl was not found. Enable systemd in Ubuntu WSL 2 first.")
        try:
            result = subprocess.run(
                [self.systemctl, "--user", *arguments],
                capture_output=True, text=True,
                timeout=timeout or float(self.config.get("systemctl_timeout", 15)),
                env={**os.environ, "LC_ALL": "C"},
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BackendError(f"systemd user manager did not respond: {exc}") from exc
        if check and result.returncode:
            detail = result.stderr.strip() or result.stdout.strip()
            raise BackendError(f"systemd operation failed: {detail}")
        return result

    def _properties(self, unit: str) -> dict[str, str]:
        result = self._ctl("show", "--property=LoadState", "--property=ActiveState",
                           "--property=ControlGroup", "--", unit, check=False)
        props = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        if result.returncode and not props:
            # A genuine not-found unit is safe; a lost bus or permission error is not.
            detail = result.stderr.lower()
            if "could not be found" in detail or "not loaded" in detail:
                return {"LoadState": "not-found", "ActiveState": "inactive", "ControlGroup": ""}
            raise BackendError(result.stderr.strip() or "Cannot inspect the systemd unit")
        if not props:
            raise BackendError("systemd returned no unit state; refusing to assume completion")
        return props

    def _group(self, unit: str) -> Path | None:
        value = self._properties(unit).get("ControlGroup", "")
        return CGROUP_ROOT / value.lstrip("/") if value else None

    def _set(self, unit: str, *properties: str) -> None:
        self._ctl("set-property", "--runtime", "--", unit, *properties)

    def _quota(self, fraction: float) -> str:
        # systemd's percentage parser accepts at most two fractional digits.
        # Floor, rather than round, so a fractional CPU budget stays a cap.
        percent = Decimal(str(self.cpu_capacity)) * Decimal(str(fraction)) * 100
        return f"{percent.quantize(Decimal('0.01'), rounding=ROUND_FLOOR):.2f}%"

    @staticmethod
    def _quota_cores(cores: float | Decimal) -> str:
        # Exact decimal cores, floored: a float fraction multiplied back by capacity can land just under the target.
        percent = Decimal(str(cores)) * 100
        return f"{percent.quantize(Decimal('0.01'), rounding=ROUND_FLOOR):.2f}%"

    def _verify_quota(self, unit: str, fraction: float) -> None:
        path = self._group(unit)
        value = _read(path / "cpu.max") if path else None
        try:
            amount, period = (value or "").split()
            actual = int(amount) / int(period)
        except (ValueError, ZeroDivisionError) as exc:
            raise BackendError(f"CPU limit is not enforced for {unit}; check cgroup v2 CPU delegation") from exc
        expected = self.cpu_capacity * fraction
        if not math.isclose(actual, expected, rel_tol=0.01, abs_tol=0.001):
            raise BackendError(f"Unexpected CPU quota on {unit}: {actual:g}, expected {expected:g} CPUs")

    def ensure_ready(self) -> None:
        if not self.systemd_run:
            raise BackendError("systemd-run was not found. Enable systemd in Ubuntu WSL 2 first.")
        if not (CGROUP_ROOT / "cgroup.controllers").is_file():
            raise BackendError("cgroup v2 is required. Use WSL 2 with systemd enabled.")
        root_value = self._ctl("show", "--property=ControlGroup", "--value", "--", "-.slice").stdout.strip()
        if not root_value:
            raise BackendError("The systemd user manager did not report its cgroup")
        self._user_root = CGROUP_ROOT / root_value.lstrip("/")
        self.cpu_capacity = effective_cpu_capacity(self._user_root)
        self._ctl("start", PARENT_SLICE, COMMON_SLICE, HEAVY_SLICE)
        self._set(PARENT_SLICE, "CPUAccounting=yes")
        self._set(HEAVY_SLICE, "CPUWeight=700", "MemoryAccounting=yes", "TasksAccounting=yes")
        self._set(COMMON_SLICE, "CPUWeight=300", "MemoryAccounting=yes")
        # A common-session launch must not reset a heavy job's live CPU policy.
        for unit in (COMMON_SLICE, HEAVY_SLICE):
            path = self._group(unit)
            if not path or not (path / "cpu.max").is_file():
                raise BackendError(f"CPU controller is not available to {unit}; no job was launched")
        heavy_group = self._group(HEAVY_SLICE)
        if not heavy_group or not (heavy_group / "memory.current").is_file():
            raise BackendError("Memory controller is not delegated; a memory cap cannot be enforced")
        delegated = (_read(self._user_root / "cgroup.controllers") or "").split()
        self.warnings = []
        if "io" in delegated:
            try:
                self._set(HEAVY_SLICE, "IOWeight=1000")
                self._set(COMMON_SLICE, "IOWeight=100")
            except BackendError:
                self.warnings.append("I/O weighting is unavailable; CPU and memory enforcement remain required.")
        else:
            self.warnings.append("No delegated I/O controller; WSL disk performance is not guaranteed.")
        self._ready = True

    def enter_heavy(self) -> None:
        with self._slot_lock:
            self._enter_heavy_locked()

    def _enter_heavy_locked(self) -> None:
        if self._holders:
            self._holders += 1
            return
        if not self._ready:
            self.ensure_ready()
        self.assert_idle()
        lane_cores = heavy_lane_cores(self.cpu_capacity, self.slots)
        heavy = lane_cores / self.cpu_capacity
        common = 1.0 - heavy
        common_cores = Decimal(str(self.cpu_capacity)) - Decimal(str(lane_cores))
        try:
            self._set(HEAVY_SLICE, f"CPUQuota={self._quota_cores(lane_cores)}")
            self._set(COMMON_SLICE, f"CPUQuota={self._quota_cores(common_cores)}")
            self._verify_quota(HEAVY_SLICE, heavy)
            self._verify_quota(COMMON_SLICE, common)
        except BackendError as exc:
            try:
                self._set(COMMON_SLICE, f"CPUQuota={self._quota(1.0)}")
            except BackendError as restore_exc:
                raise BackendError(f"{exc}; restoring common CPU also failed: {restore_exc}") from exc
            raise
        self._holders = 1
        self._active = True

    def leave_heavy(self) -> None:
        with self._slot_lock:
            if self._holders > 1:
                self._holders -= 1
                return
            if not self._ready:
                self.ensure_ready()
            self.assert_idle()
            self._set(COMMON_SLICE, f"CPUQuota={self._quota(1.0)}")
            self._verify_quota(COMMON_SLICE, 1.0)
            self._holders = 0
            self._active = False

    def start_job(self, job: Any, memory_bytes: int) -> subprocess.Popen:
        if not self._active:
            raise BackendError("The heavy CPU slot must be acquired before launching a job")
        page_size = int(os.sysconf("SC_PAGE_SIZE"))
        memory_bytes = int(memory_bytes) // page_size * page_size
        if memory_bytes <= 0:
            raise BackendError("The admitted memory budget must be at least one page")
        unit = _job_unit(job)
        command = [self.systemd_run, "--user", "--scope", "--quiet", "--collect",
                   f"--unit={unit}", f"--slice={HEAVY_SLICE}",
                   f"--property=MemoryMax={int(memory_bytes)}",
                   f"--property=CPUQuota={self._quota_cores(heavy_cpu_cores(self.cpu_capacity))}",
                   f"--property=TasksMax={int(self.config.get('tasks_max', 4096))}",
                   "--", sys.executable, "-I", "-c", _EXEC_HELPER]
        env = _job_environment(job, self.state_dir, self.cpu_capacity)
        env["DEVQUEUE_BACKEND"] = self.name
        env["DEVQUEUE_MEMORY_BYTES"] = str(memory_bytes)
        env[_ARGV_ENV] = json.dumps(job.command, ensure_ascii=False)
        env[_LAUNCH_ENV] = json.dumps(command, ensure_ascii=False)
        read_fd, write_fd = os.pipe()
        proc = None
        try:
            with _open_log(job) as output:
                proc = subprocess.Popen(
                    [sys.executable, "-I", "-c", _GATE_HELPER, str(read_fd)],
                    cwd=job.cwd, env=env, stdin=subprocess.DEVNULL,
                    stdout=output, stderr=subprocess.STDOUT, start_new_session=True, pass_fds=(read_fd,),
                )
            self._launchers[str(job.id)] = proc
            os.close(read_fd)
            read_fd = -1
            # The child cannot exec systemd-run until this identity is durable.
            # If the daemon dies before the write, closing the pipe causes EOF
            # and the gated child exits without launching the workload.
            self._record_launcher(job, proc)
            os.write(write_fd, b"R")
        except (OSError, BackendError) as exc:
            if write_fd >= 0:  # pragma: no branch  # write_fd is always still open when the launch try-block fails
                os.close(write_fd)
                write_fd = -1
            if proc is not None:
                self.cleanup_job(job, proc, cancel=True)
            raise BackendError(f"Unable to launch tracked job: {exc}") from exc
        finally:
            if read_fd >= 0:
                os.close(read_fd)
            if write_fd >= 0:  # pragma: no branch  # on normal flow the gate write end is always still open here
                os.close(write_fd)
        # Acknowledging creation closes the cancellation race with a pending scope.
        deadline = time.monotonic() + 10
        try:
            while proc.poll() is None:
                props = self._properties(unit)
                value = props.get("ControlGroup", "")
                if value:
                    group = CGROUP_ROOT / value.lstrip("/")
                    maximum = _read(group / "memory.max")
                    if maximum is None and (proc.poll() is not None or not group.exists()):
                        break  # the job already finished and systemd removed its cgroup
                    if maximum != str(int(memory_bytes)):
                        raise BackendError("The job's memory limit could not be verified")
                    self._verify_job_cpu(group, proc)
                    return proc
                if time.monotonic() >= deadline:
                    raise BackendError("Timed out waiting for the heavy job's systemd scope")
                time.sleep(0.03)
            return proc
        except BackendError:
            self.cleanup_job(job, proc, cancel=True)
            raise

    def _verify_job_cpu(self, group: Path, proc: subprocess.Popen) -> None:
        value = _read(group / "cpu.max")
        if value is None and (proc.poll() is not None or not group.exists()):
            return  # a very short job already finished; its cgroup can vanish before the launcher is reaped
        try:
            amount, period = (value or "").split()
            actual = int(amount) / int(period)
        except (ValueError, ZeroDivisionError) as exc:
            raise BackendError("The job's CPU limit could not be verified; check cgroup v2 CPU delegation") from exc
        if not math.isclose(actual, heavy_cpu_cores(self.cpu_capacity), rel_tol=0.01, abs_tol=0.001):
            raise BackendError("The job's CPU limit differs from its n/2-1 share")

    def _is_empty(self, unit: str) -> bool:
        props = self._properties(unit)
        group_value = props.get("ControlGroup", "")
        if group_value:
            group = CGROUP_ROOT / group_value.lstrip("/")
            events = _read(group / "cgroup.events")
            if events is not None:
                values = dict(line.split() for line in events.splitlines() if len(line.split()) == 2)
                return values.get("populated") == "0"
            if group.exists():
                raise BackendError("Cannot verify whether the job's cgroup is empty")
        return props.get("LoadState") == "not-found" or props.get("ActiveState") in ("inactive", "failed")

    def cleanup_job(self, job: Any, proc: subprocess.Popen | None = None, cancel: bool = False) -> None:
        unit = _job_unit(job)
        proc = proc if proc is not None else self._launchers.get(str(job.id))
        record = self._read_launcher(job)
        # Stop and verify the original launcher before inspecting the scope. This
        # closes the restart window where registration was still in flight.
        self._stop_launcher(record, proc)
        timeout = float(self.config.get("cleanup_timeout", 10))
        # Stop only this task's exact scope, including any remaining descendants.
        if not self._is_empty(unit):
            self._ctl("stop", "--no-block", "--", unit)
        deadline = time.monotonic() + timeout
        while not self._is_empty(unit) and time.monotonic() < deadline:
            time.sleep(0.05)
        if not self._is_empty(unit):
            # systemctl kill defaults to all unit processes across old/new versions.
            self._ctl("kill", "--signal=SIGKILL", "--", unit)
            kill_deadline = time.monotonic() + 3
            while not self._is_empty(unit) and time.monotonic() < kill_deadline:
                time.sleep(0.05)
        if not self._is_empty(unit):
            raise BackendError("The prior job still has live processes; the next CPU slot remains blocked")
        if proc is not None:
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                # The scope is now verified empty; only the known launcher remains.
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)
            # A launcher interrupted before registration must not create a late scope.
            if not self._is_empty(unit):
                raise BackendError("A job scope appeared during launcher shutdown; recovery is required")
        self._assert_launcher_stopped(record, proc)
        self._launcher_path(job).unlink(missing_ok=True)
        self._launchers.pop(str(job.id), None)

    def recover_job(self, job: Any) -> None:
        self.cleanup_job(job, None, cancel=True)

    def assert_idle(self) -> None:
        if not self._is_empty(HEAVY_SLICE):
            raise BackendError("The heavy slice still contains live processes, possibly from another queue state; scheduling remains blocked")

    def run_common(self, session: str, command: list[str]) -> int:
        if not command:
            raise BackendError("A common session command is required")
        self.ensure_ready()
        unit = f"devqueue-session-{uuid.uuid4().hex}.scope"
        env = _common_environment(session, self.state_dir, self.name)
        env[_ARGV_ENV] = json.dumps(command, ensure_ascii=False)
        # This is an interactive scope: inherited stdio/terminal are intentional.
        result = subprocess.run([self.systemd_run, "--user", "--scope", "--quiet", "--collect",
                                 f"--unit={unit}", f"--slice={COMMON_SLICE}", "--",
                                 sys.executable, "-I", "-c", _EXEC_HELPER], env=env)
        return result.returncode

    def memory_headroom(self) -> int | None:
        return effective_memory_headroom(self._user_root)

    def common_memory_bytes(self) -> int:
        group = self._group(COMMON_SLICE)
        if group is None:
            return 0
        try:
            value = (group / "memory.current").read_text(encoding="utf-8").strip()
        except FileNotFoundError as exc:
            props = self._properties(COMMON_SLICE)
            if props.get("LoadState") == "not-found" or props.get("ActiveState") in ("inactive", "failed"):
                return 0
            raise BackendError("Cannot measure common-session memory; admission must wait") from exc
        except OSError as exc:
            raise BackendError("Cannot read common-session memory; admission must wait") from exc
        try:
            return int(value)
        except ValueError as exc:
            raise BackendError("Invalid common-session memory accounting") from exc

    def metrics(self, job: Any) -> dict[str, Any]:
        try:
            group = self._group(_job_unit(job))
            if group is None:
                return {}
            cpu = dict(line.split() for line in (_read(group / "cpu.stat") or "").splitlines() if len(line.split()) == 2)
            memory = _read(group / "memory.current")
            pids = _read(group / "pids.current")
            return {"cpu_seconds": int(cpu.get("usage_usec", "0")) / 1_000_000,
                    "memory_bytes": int(memory) if memory is not None else None,
                    "tasks": int(pids) if pids is not None else None}
        except (BackendError, ValueError):
            return {}

    def status(self) -> dict[str, Any]:
        heavy_percent = round(heavy_cpu_fraction(self.cpu_capacity, self.slots) * 100, 3)
        expected = {"heavy": heavy_percent, "common": round(100 - heavy_percent, 3) if self._active else 100}
        actual: dict[str, float | None] = {"heavy": None, "common": None}
        if self._ready:
            for name, unit in (("heavy", HEAVY_SLICE), ("common", COMMON_SLICE)):
                try:
                    group = self._group(unit)
                    fields = (_read(group / "cpu.max") if group else "").split()
                    actual[name] = round(int(fields[0]) / int(fields[1]) / self.cpu_capacity * 100, 3)
                except (BackendError, AttributeError, IndexError, ValueError, ZeroDivisionError):
                    actual[name] = None
        # Before the first job the unused heavy slice may have cpu.max=max.
        # Idle-mode verification concerns common100; active mode requires both
        # measured caps. Expected mode alone is never evidence of enforcement.
        verified_groups = ["heavy", "common"] if self._active else ["common"]
        verified = self._ready and all(
            actual[name] is not None and math.isclose(
                actual[name], expected[name], rel_tol=0.01, abs_tol=0.01
            )
            for name in verified_groups
        )
        return {"backend": self.name, "enforcement": True, "cpu_capacity": self.cpu_capacity,
                "heavy_cpu_percent": expected["heavy"], "common_cpu_percent": expected["common"],
                "max_heavy_jobs": self.slots,
                "heavy_job_cpu_cores": heavy_cpu_cores(self.cpu_capacity),
                "expected_cpu_percent": expected, "actual_cpu_percent": actual,
                "quota_verified": verified, "quota_verified_groups": verified_groups,
                "active": self._active,
                "slices": {"heavy": HEAVY_SLICE, "common": COMMON_SLICE},
                "scope": "managed sessions only; Linux CPU capacity available to this user",
                "warnings": list(self.warnings)}


def _live_process_group(pgid: int) -> list[int]:
    """List non-zombie members of one private test process group/session."""
    result: list[int] = []
    try:
        entries = Path("/proc").iterdir()
        for entry in entries:
            if not entry.name.isdigit():
                continue
            stat = _read(entry / "stat")
            if not stat or ")" not in stat:
                continue
            fields = stat.rsplit(")", 1)[1].split()
            try:
                if fields[0] != "Z" and int(fields[2]) == pgid and int(fields[3]) == pgid:
                    result.append(int(entry.name))
            except (IndexError, ValueError):
                pass
    except OSError as exc:
        raise BackendError(f"Cannot inspect test process group: {exc}") from exc
    return result


class PlainBackend:
    """Linux test harness. It never claims CPU or memory enforcement."""
    name = "plain-test"
    enforcement = False

    def __init__(self, state_dir: Path, config: dict[str, Any] | None = None):
        self.state_dir = Path(state_dir).expanduser().resolve()
        self.config = config or {}
        self.cpu_capacity = effective_cpu_capacity()
        self._active = False
        self._holders = 0
        self._slot_lock = threading.Lock()
        self._children: dict[str, subprocess.Popen] = {}
        self._never_launched: set[str] = set()

    def ensure_ready(self) -> None:
        if not Path("/proc/self/stat").exists():
            raise BackendError("plain-test backend requires Linux /proc")

    def enter_heavy(self) -> None:
        with self._slot_lock:
            if self._holders == 0:
                self.assert_idle()
            self._holders += 1
            self._active = True

    def leave_heavy(self) -> None:
        with self._slot_lock:
            if self._holders > 1:
                self._holders -= 1
                return
            self.assert_idle()
            self._holders = 0
            self._active = False

    def start_job(self, job: Any, memory_bytes: int) -> subprocess.Popen:
        if not self._active:
            raise BackendError("The test slot must be acquired before a job is launched")
        env = _job_environment(job, self.state_dir, self.cpu_capacity)
        env["DEVQUEUE_BACKEND"] = self.name
        env["DEVQUEUE_MEMORY_BYTES"] = str(memory_bytes)
        env["DEVQUEUE_TEST_MODE"] = "1"
        try:
            with _open_log(job) as output:
                proc = subprocess.Popen(job.command, cwd=job.cwd, env=env, stdin=subprocess.DEVNULL,
                                        stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as exc:
            self._never_launched.add(str(job.id))
            raise BackendError(f"Unable to launch test job: {exc}") from exc
        self._children[str(job.id)] = proc
        return proc

    def cleanup_job(self, job: Any, proc: subprocess.Popen | None = None, cancel: bool = False) -> None:
        trusted = self._children.get(str(job.id))
        if trusted is None and proc is None and str(job.id) in self._never_launched:
            self._never_launched.discard(str(job.id))
            return
        if trusted is None or (proc is not None and trusted is not proc):
            raise BackendError("No trusted process handle for plain-test cleanup; refusing to signal an arbitrary PID")
        pgid = trusted.pid
        if _live_process_group(pgid):
            try:
                os.killpg(pgid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + float(self.config.get("cleanup_timeout", 3))
        while _live_process_group(pgid) and time.monotonic() < deadline:
            time.sleep(0.03)
        if _live_process_group(pgid):
            try:
                os.killpg(pgid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        try:
            trusted.wait(timeout=3)
        except subprocess.TimeoutExpired as exc:
            raise BackendError("The test job did not stop; the slot remains blocked") from exc
        deadline = time.monotonic() + 3
        while _live_process_group(pgid) and time.monotonic() < deadline:
            time.sleep(0.03)
        if _live_process_group(pgid):
            raise BackendError("The test job still has live descendants; the slot remains blocked")
        self._children.pop(str(job.id), None)

    def recover_job(self, job: Any) -> None:
        # Persisted PIDs can be recycled. Only systemd's named scopes support safe
        # restart recovery in this MVP; tests must never signal a stale PID.
        raise BackendError("plain-test cannot safely recover a prior running job after restart; production requires systemd")

    def assert_idle(self) -> None:
        for process in self._children.values():
            if process.poll() is None or _live_process_group(process.pid):
                raise BackendError("The prior test job still has live processes; scheduling remains blocked")

    def run_common(self, session: str, command: list[str]) -> int:
        env = _common_environment(session, self.state_dir, self.name)
        env["DEVQUEUE_TEST_MODE"] = "1"
        return subprocess.run(command, env=env).returncode

    def memory_headroom(self) -> int | None:
        return effective_memory_headroom()

    def common_memory_bytes(self) -> int:
        return 0

    def metrics(self, job: Any) -> dict[str, Any]:
        return {}

    def status(self) -> dict[str, Any]:
        return {"backend": self.name, "enforcement": False, "cpu_capacity": self.cpu_capacity,
                "heavy_cpu_percent": None, "common_cpu_percent": None,
                "expected_cpu_percent": {"heavy": None, "common": None},
                "actual_cpu_percent": {"heavy": None, "common": None},
                "quota_verified": False, "quota_verified_groups": [],
                "active": self._active, "scope": "test harness; no CPU or memory enforcement",
                "warnings": ["plain-test verifies queue behavior only. Use systemd for the CPU policy."]}
