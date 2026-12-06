"""Gap-filling tests for devqueue.backend; nothing here touches real systemd or cgroups."""
import itertools
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from devqueue import backend
from tests.test_backend import make_job

BOOT = "12345678-1234-1234-1234-123456789abc"
ERR = backend.BackendError


def fake_time(step=1.0):
    counter = itertools.count()
    return SimpleNamespace(monotonic=lambda: next(counter) * step, sleep=lambda seconds: None)


def seq(*values):
    """Side-effect function yielding each value once, then repeating the last."""
    iterator = iter(values)
    last = [None]

    def call(*args, **kwargs):
        try:
            last[0] = next(iterator)
        except StopIteration:
            pass
        return last[0]
    return call


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


class Base(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.temp = Path(holder.name).resolve()

    def systemd(self):
        instance = backend.SystemdBackend(self.temp)
        instance.systemd_run = "/bin/systemd-run"
        instance.systemctl = "/bin/systemctl"
        instance.cpu_capacity = 4
        return instance


class CgroupHelperTests(Base):
    def test_current_cgroup_and_ancestors(self):
        with patch.object(backend, "CGROUP_ROOT", self.temp):
            with patch.object(backend, "_read", return_value="1:name=x:/y\n0::/a/b"):
                self.assertEqual(backend._current_cgroup(), self.temp / "a" / "b")
            with patch.object(backend, "_read", return_value=None):
                self.assertEqual(backend._current_cgroup(), self.temp)
            self.assertEqual(list(backend._ancestors(Path("/elsewhere"))), [])
            self.assertEqual(list(backend._ancestors(self.temp / "a")), [self.temp / "a", self.temp])

    def test_cpuset_count(self):
        self.assertEqual(backend._cpuset_count("0-3,5,,7"), 6)

    def test_cpu_capacity_variants(self):
        root = self.temp
        leaf = root / "leaf"
        write(leaf / "cpuset.cpus.effective", "0-1")
        write(leaf / "cpu.max", "150000 100000")
        write(root / "cpuset.cpus.effective", "bad")
        write(root / "cpu.max", "100000 0")
        with patch.object(backend, "CGROUP_ROOT", root), patch.object(os, "sched_getaffinity", return_value=set(range(8))):
            self.assertEqual(backend.effective_cpu_capacity(leaf), 1.5)
        write(leaf / "cpuset.cpus.effective", ",")
        write(leaf / "cpu.max", "garbage")
        with patch.object(backend, "CGROUP_ROOT", root), patch.object(os, "sched_getaffinity", side_effect=OSError):
            with patch.object(os, "cpu_count", return_value=None):
                self.assertEqual(backend.effective_cpu_capacity(leaf), 1.0)
        write(leaf / "cpu.max", "max 100000")
        write(root / "cpu.max", "1 100000")
        with patch.object(backend, "CGROUP_ROOT", root), patch.object(os, "sched_getaffinity", side_effect=AttributeError):
            with patch.object(os, "cpu_count", return_value=4):
                self.assertEqual(backend.effective_cpu_capacity(leaf), 0.01)

    def test_cpu_capacity_default_cgroup(self):
        with patch.object(backend, "_current_cgroup", return_value=Path("/nowhere")):
            self.assertGreater(backend.effective_cpu_capacity(), 0)

    def test_memory_headroom_skips_bad_values_and_takes_minimum(self):
        root = self.temp
        mid = root / "mid"
        leaf = mid / "leaf"
        write(leaf / "memory.max", "x")
        write(leaf / "memory.current", "1")
        write(mid / "memory.max", "1000")
        write(mid / "memory.current", "400")
        write(root / "memory.max", "max")
        with patch.object(backend, "CGROUP_ROOT", root):
            self.assertEqual(backend.effective_memory_headroom(leaf), 600)
            write(root / "memory.max", "300")
            write(root / "memory.current", "100")
            self.assertEqual(backend.effective_memory_headroom(leaf), 200)
            write(root / "memory.max", "5")
            self.assertEqual(backend.effective_memory_headroom(leaf), 0)
        with patch.object(backend, "_current_cgroup", return_value=Path("/nowhere")):
            self.assertIsNone(backend.effective_memory_headroom())

    def test_memory_info(self):
        text = "MemTotal: 10 kB\nMemAvailable: 4 kB\nMemFree: 1 kB\nBogus: x kB\nMemTotal: zz kB\nlone"
        with patch.object(backend, "_read", return_value=text):
            self.assertEqual(backend._memory_info(), {"MemTotal": 10240, "MemAvailable": 4096})
        with patch.object(backend, "_read", return_value=None):
            self.assertEqual(backend._memory_info(), {})

    def test_read_returns_none_on_error(self):
        self.assertIsNone(backend._read(self.temp / "missing"))


class RuntimeAndDiagnoseTests(Base):
    def test_runtime_python_check(self):
        fake_file = str(self.temp / "a" / "b" / "backend.py")
        with patch.object(backend, "__file__", fake_file):
            self.assertTrue(backend._runtime_python_check()["ok"])
            record = write(self.temp / "python-path", "/definitely/missing/python\n")
            result = backend._runtime_python_check()
            self.assertFalse(result["ok"])
            self.assertIn("missing", result["detail"])
            record.write_text(os.sys.executable)
            self.assertTrue(backend._runtime_python_check()["ok"])
            record.write_text("")
            self.assertFalse(backend._runtime_python_check()["ok"])

    def _diagnose(self, which, run, env=None, release="6.1-generic"):
        root = self.temp / "cg"
        write(root / "cgroup.controllers", "cpu memory")
        write(root / "user" / "cgroup.controllers", "cpu memory")
        with patch.object(backend, "CGROUP_ROOT", root), \
                patch.object(os, "uname", return_value=SimpleNamespace(release=release)), \
                patch.object(backend.shutil, "which", side_effect=which), \
                patch.object(backend.subprocess, "run", **run), \
                patch.object(backend, "_runtime_python_check", return_value={"name": "rp", "ok": True, "detail": ""}), \
                patch.object(backend, "_memory_info", return_value={"MemTotal": 5, "MemAvailable": 3}), \
                patch.object(backend, "effective_cpu_capacity", return_value=2.0), \
                patch.object(backend, "effective_memory_headroom", return_value=None), \
                patch.dict(os.environ, env or {}):
            return backend.diagnose()

    def test_diagnose_ready(self):
        report = self._diagnose(lambda name: "/bin/" + name,
                                {"return_value": subprocess.CompletedProcess([], 0, "/user\n", "")},
                                release="5.15-Microsoft-standard")
        self.assertTrue(report["ready"])
        self.assertTrue(report["wsl"])
        self.assertEqual(report["memory_total_bytes"], 5)

    def test_diagnose_without_systemctl_and_via_env(self):
        report = self._diagnose(lambda name: None, {"side_effect": AssertionError}, env={"WSL_INTEROP": "1"})
        self.assertFalse(report["ready"])
        self.assertTrue(report["wsl"])
        self.assertEqual(report["checks"][2]["detail"], "systemctl not found")

    def test_diagnose_bus_failures(self):
        report = self._diagnose(lambda name: "/bin/" + name, {"side_effect": OSError("boom")})
        self.assertEqual(report["checks"][2]["detail"], "boom")
        self.assertFalse(report["ready"])
        report = self._diagnose(lambda name: "/bin/" + name,
                                {"return_value": subprocess.CompletedProcess([], 1, "", "no bus")})
        self.assertEqual(report["checks"][2]["detail"], "no bus")
        # No delegated controllers anywhere: falls back to the current cgroup.
        with patch.object(backend, "CGROUP_ROOT", self.temp / "empty"), \
                patch.object(backend, "_current_cgroup", return_value=self.temp / "empty"), \
                patch.object(backend.shutil, "which", return_value=None), \
                patch.object(backend, "_runtime_python_check", return_value={"name": "r", "ok": True, "detail": ""}):
            report = backend.diagnose()
        self.assertFalse(report["checks"][0]["ok"])


class IdentityTests(Base):
    def test_job_unit_validation(self):
        with self.assertRaises(ERR):
            backend._job_unit(SimpleNamespace(id="nope"))
        with self.assertRaises(ERR):
            backend._job_unit(SimpleNamespace(id="a" * 32, unit="other.scope"))

    def test_boot_id(self):
        with patch.object(Path, "read_text", side_effect=OSError("x")):
            with self.assertRaises(ERR):
                backend._boot_id()
        with patch.object(Path, "read_text", return_value="bad"):
            with self.assertRaisesRegex(ERR, "Invalid kernel"):
                backend._boot_id()

    def test_process_identity(self):
        with patch.object(Path, "read_text", side_effect=FileNotFoundError):
            self.assertIsNone(backend._process_identity(1))
        with patch.object(Path, "read_text", side_effect=PermissionError):
            with self.assertRaisesRegex(ERR, "Cannot verify"):
                backend._process_identity(1)
        with patch.object(Path, "read_text", return_value="garbage"):
            with self.assertRaisesRegex(ERR, "Invalid process identity"):
                backend._process_identity(1)
        with patch.object(Path, "read_text", return_value="1 (x) S " + " ".join(["a"] * 30)):
            with self.assertRaisesRegex(ERR, "Invalid process identity"):
                backend._process_identity(1)
        fields = ["S", "1", "7", "8"] + ["0"] * 15 + ["99"] + ["0"] * 5
        with patch.object(Path, "read_text", return_value="5 (a b) " + " ".join(fields)):
            self.assertEqual(backend._process_identity(5),
                             {"start_time": 99, "state": "S", "pgrp": 7, "session": 8})

    def test_record_launcher_rejects_bad_processes(self):
        instance = self.systemd()
        job = make_job(self.temp)
        proc = SimpleNamespace(pid=50)
        for identity, message in (
            (None, "exited before"),
            ({"state": "Z", "pgrp": 50, "session": 50, "start_time": 1}, "exited before"),
            ({"state": "S", "pgrp": 1, "session": 50, "start_time": 1}, "own process group"),
            ({"state": "S", "pgrp": 50, "session": 1, "start_time": 1}, "own process group"),
        ):
            with patch.object(backend, "_process_identity", return_value=identity):
                with self.assertRaisesRegex(ERR, message):
                    instance._record_launcher(job, proc)

    def _record(self):
        return {"version": 1, "pid": 4242, "start_time": 7, "boot_id": BOOT, "unit": None}

    def test_read_launcher(self):
        instance = self.systemd()
        job = make_job(self.temp)
        path = instance._launcher_path(job)
        self.assertIsNone(instance._read_launcher(job))
        record = {**self._record(), "unit": job.unit}
        backend._atomic_private_json(path, record)
        self.assertEqual(instance._read_launcher(job), record)
        with patch.object(os, "getuid", return_value=os.getuid() + 1):
            with self.assertRaisesRegex(ERR, "another user"):
                instance._read_launcher(job)
        path.write_text("{not json")
        with self.assertRaisesRegex(ERR, "Invalid durable"):
            instance._read_launcher(job)
        with patch.object(os, "open", side_effect=PermissionError):
            with self.assertRaisesRegex(ERR, "Cannot read"):
                instance._read_launcher(job)
        bad_values = [
            [], {**record, "version": 2}, {**record, "version": True}, {**record, "pid": 1},
            {**record, "pid": "5"}, {**record, "start_time": 0}, {**record, "boot_id": 5},
            {**record, "boot_id": "nope"}, {**record, "unit": "x.scope"},
        ]
        for value in bad_values:
            with self.subTest(value=value):
                path.write_text(json.dumps(value))
                with self.assertRaisesRegex(ERR, "inconsistent"):
                    instance._read_launcher(job)

    def test_verified_launcher(self):
        instance = self.systemd()
        record = {**self._record()}
        with patch.object(backend, "_boot_id", return_value="other"):
            self.assertIsNone(instance._verified_launcher(record))
        ident = {"start_time": 7, "state": "S", "pgrp": 4242, "session": 4242}
        with patch.object(backend, "_boot_id", return_value=BOOT):
            with patch.object(backend, "_process_identity", return_value=None):
                self.assertIsNone(instance._verified_launcher(record))
            with patch.object(backend, "_process_identity", return_value={**ident, "start_time": 8}):
                with self.assertRaisesRegex(ERR, "reused"):
                    instance._verified_launcher(record)
            with patch.object(backend, "_process_identity", return_value={**ident, "pgrp": 1}):
                with self.assertRaisesRegex(ERR, "identity changed"):
                    instance._verified_launcher(record)
            with patch.object(backend, "_process_identity", return_value=ident):
                self.assertEqual(instance._verified_launcher(record), ident)


class StopLauncherTests(Base):
    def setUp(self):
        super().setUp()
        self.instance = self.systemd()
        self.record = {"version": 1, "pid": 4242, "start_time": 7, "boot_id": BOOT, "unit": "u"}
        self.running = {"state": "S"}
        self.zombie = {"state": "Z"}

    def test_without_record(self):
        self.instance._stop_launcher(None, None)
        proc = Mock()
        proc.poll.return_value = 0
        self.instance._stop_launcher(None, proc)
        proc.terminate.assert_not_called()
        proc.poll.return_value = None
        self.instance._stop_launcher(None, proc)
        proc.terminate.assert_called_once()
        proc = Mock()
        proc.poll.return_value = None
        proc.wait.side_effect = [subprocess.TimeoutExpired("x", 2), 0]
        self.instance._stop_launcher(None, proc)
        proc.kill.assert_called_once()

    def run_stop(self, verified, killpg=None, config=None):
        self.instance.config = config or {"cleanup_timeout": 2}
        self.instance._verified_launcher = Mock(side_effect=verified)
        with patch.object(backend, "time", fake_time()), patch.object(os, "killpg", side_effect=killpg) as kill:
            try:
                self.instance._stop_launcher(self.record, None)
            finally:
                self.kill = kill

    def test_already_gone(self):
        self.run_stop(seq(None))
        self.kill.assert_not_called()
        self.run_stop(seq(self.zombie))
        self.kill.assert_not_called()

    def test_term_lookup_error(self):
        self.run_stop(seq(self.running), killpg=ProcessLookupError)
        self.kill.assert_called_once_with(4242, signal.SIGTERM)

    def test_stops_after_term(self):
        self.run_stop(seq(self.running, None))
        self.run_stop(seq(self.running, self.zombie))
        self.kill.assert_called_once()

    def test_escalates_to_kill(self):
        self.run_stop(seq(self.running, self.running, self.running, None))
        self.assertEqual([c.args[1] for c in self.kill.call_args_list], [signal.SIGTERM, signal.SIGKILL])
        self.run_stop(seq(self.running, self.running, self.running, self.zombie))

    def test_reverify_skips_kill(self):
        self.run_stop(seq(self.running, self.running, None))
        self.assertEqual(self.kill.call_count, 1)
        self.run_stop(seq(self.running, self.running, self.zombie))
        self.assertEqual(self.kill.call_count, 1)

    def test_never_stops(self):
        with self.assertRaisesRegex(ERR, "has not stopped"):
            self.run_stop(seq(self.running), killpg=[None, ProcessLookupError()])
        self.assertEqual(self.kill.call_count, 2)

    def test_assert_launcher_stopped(self):
        instance = self.instance
        instance._assert_launcher_stopped(None, None)
        with patch.object(backend, "_boot_id", return_value="other"):
            instance._assert_launcher_stopped(self.record, None)
        with patch.object(backend, "_boot_id", return_value=BOOT), \
                patch.object(backend, "_live_process_group", return_value=[]):
            instance._verified_launcher = Mock(return_value=self.running)
            with self.assertRaisesRegex(ERR, "still alive"):
                instance._assert_launcher_stopped(self.record, None)
            instance._verified_launcher = Mock(return_value=self.zombie)
            instance._assert_launcher_stopped(self.record, None)
            instance._verified_launcher = Mock(return_value=None)
            instance._assert_launcher_stopped(self.record, None)
            proc = Mock()
            proc.poll.return_value = None
            with self.assertRaisesRegex(ERR, "has not exited"):
                instance._assert_launcher_stopped(self.record, proc)
            proc.poll.return_value = 0
            instance._assert_launcher_stopped(self.record, proc)
        with patch.object(backend, "_boot_id", return_value=BOOT), \
                patch.object(backend, "_live_process_group", return_value=[9]):
            with self.assertRaisesRegex(ERR, "descendants"):
                instance._assert_launcher_stopped(self.record, None)


class SystemctlTests(Base):
    def test_ctl(self):
        instance = self.systemd()
        instance.systemctl = None
        with self.assertRaisesRegex(ERR, "systemctl was not found"):
            instance._ctl("x")
        instance.systemctl = "/bin/systemctl"
        for exc in (OSError("bad"), subprocess.TimeoutExpired("x", 1)):
            with patch.object(backend.subprocess, "run", side_effect=exc):
                with self.assertRaisesRegex(ERR, "did not respond"):
                    instance._ctl("x")
        failing = subprocess.CompletedProcess([], 1, "out-detail", "")
        with patch.object(backend.subprocess, "run", return_value=failing):
            with self.assertRaisesRegex(ERR, "out-detail"):
                instance._ctl("x")
            self.assertIs(instance._ctl("x", check=False), failing)
        failing = subprocess.CompletedProcess([], 1, "", "err-detail")
        with patch.object(backend.subprocess, "run", return_value=failing) as run:
            with self.assertRaisesRegex(ERR, "err-detail"):
                instance._ctl("x", timeout=3)
            self.assertEqual(run.call_args.kwargs["timeout"], 3)

    def test_properties_and_group(self):
        instance = self.systemd()
        ok = subprocess.CompletedProcess([], 0, "LoadState=loaded\nControlGroup=/a/b\njunk", "")
        instance._ctl = Mock(return_value=ok)
        self.assertEqual(instance._properties("u")["LoadState"], "loaded")
        with patch.object(backend, "CGROUP_ROOT", self.temp):
            self.assertEqual(instance._group("u"), self.temp / "a" / "b")
        instance._ctl.return_value = subprocess.CompletedProcess([], 0, "LoadState=x\nControlGroup=", "")
        self.assertIsNone(instance._group("u"))
        instance._ctl.return_value = subprocess.CompletedProcess([], 1, "", "Unit x could not be found.")
        self.assertEqual(instance._properties("u")["LoadState"], "not-found")
        instance._ctl.return_value = subprocess.CompletedProcess([], 1, "", "Unit is not loaded")
        self.assertEqual(instance._properties("u")["ActiveState"], "inactive")
        instance._ctl.return_value = subprocess.CompletedProcess([], 1, "", "denied\n")
        with self.assertRaisesRegex(ERR, "denied"):
            instance._properties("u")
        instance._ctl.return_value = subprocess.CompletedProcess([], 1, "", "")
        with self.assertRaisesRegex(ERR, "Cannot inspect"):
            instance._properties("u")
        instance._ctl.return_value = subprocess.CompletedProcess([], 0, "", "")
        with self.assertRaisesRegex(ERR, "no unit state"):
            instance._properties("u")

    def test_set(self):
        instance = self.systemd()
        instance._ctl = Mock()
        instance._set("u", "A=1")
        instance._ctl.assert_called_once_with("set-property", "--runtime", "--", "u", "A=1")

    def test_verify_quota(self):
        instance = self.systemd()
        group = self.temp / "g"
        instance._group = Mock(return_value=None)
        with self.assertRaisesRegex(ERR, "not enforced"):
            instance._verify_quota("u", 0.7)
        instance._group.return_value = group
        for text in (None, "max 100000", "1 0"):
            if text is not None:
                write(group / "cpu.max", text)
            with self.assertRaisesRegex(ERR, "not enforced"):
                instance._verify_quota("u", 0.7)
        write(group / "cpu.max", "100000 100000")
        with self.assertRaisesRegex(ERR, "Unexpected CPU quota"):
            instance._verify_quota("u", 0.7)
        write(group / "cpu.max", "280000 100000")
        instance._verify_quota("u", 0.7)


class EnsureReadyTests(Base):
    def build(self, io=True, cpu=True, memory=True, common=True):
        self.builds = getattr(self, "builds", 0) + 1
        root = self.temp / f"cg{self.builds}"
        write(root / "cgroup.controllers", "cpu memory")
        write(root / "user" / "cgroup.controllers", "cpu memory io" if io else "cpu memory")
        groups = {}
        for unit in (backend.COMMON_SLICE, backend.HEAVY_SLICE):
            directory = root / "user" / unit
            directory.mkdir(parents=True)
            if cpu:
                write(directory / "cpu.max", "max 100000")
            if memory:
                write(directory / "memory.current", "1")
            groups[unit] = directory
        if not common:
            groups[backend.COMMON_SLICE] = None
        instance = self.systemd()
        instance._ctl = Mock(return_value=SimpleNamespace(stdout="/user\n"))
        instance._set = Mock()
        instance._group = lambda unit: groups[unit]
        return root, instance

    def ready(self, instance, root):
        with patch.object(backend, "CGROUP_ROOT", root), patch.object(backend, "effective_cpu_capacity", return_value=2.0):
            instance.ensure_ready()

    def test_success_with_and_without_io(self):
        root, instance = self.build()
        self.ready(instance, root)
        self.assertTrue(instance._ready)
        self.assertEqual(instance.warnings, [])
        self.assertEqual(instance.cpu_capacity, 2.0)
        root, instance = self.build(io=False)
        self.ready(instance, root)
        self.assertIn("No delegated I/O", instance.warnings[0])

    def test_io_failure_is_only_a_warning(self):
        root, instance = self.build()
        instance._set = Mock(side_effect=lambda unit, *props: (_ for _ in ()).throw(ERR("x"))
                             if any("IOWeight" in p for p in props) else None)
        self.ready(instance, root)
        self.assertIn("I/O weighting is unavailable", instance.warnings[0])

    def test_failures(self):
        root, instance = self.build()
        instance.systemd_run = None
        with self.assertRaisesRegex(ERR, "systemd-run was not found"):
            instance.ensure_ready()
        root, instance = self.build()
        with patch.object(backend, "CGROUP_ROOT", self.temp / "none"):
            with self.assertRaisesRegex(ERR, "cgroup v2 is required"):
                instance.ensure_ready()
        root, instance = self.build()
        instance._ctl.return_value = SimpleNamespace(stdout="\n")
        with patch.object(backend, "CGROUP_ROOT", root):
            with self.assertRaisesRegex(ERR, "did not report"):
                instance.ensure_ready()
        for kwargs, message in (({"cpu": False}, "CPU controller"), ({"common": False}, "CPU controller"),
                                ({"memory": False}, "Memory controller")):
            with self.subTest(kwargs=kwargs):
                root, instance = self.build(**kwargs)
                with self.assertRaisesRegex(ERR, message):
                    self.ready(instance, root)
                self.assertFalse(instance._ready)
        root, instance = self.build()
        instance._group = lambda unit: None if unit == backend.HEAVY_SLICE else self.temp
        with self.assertRaises(ERR):
            self.ready(instance, root)


class HeavySlotTests(Base):
    def test_enter_and_leave_run_ensure_ready_when_needed(self):
        instance = self.systemd()
        instance.ensure_ready = Mock()
        instance.assert_idle = Mock()
        instance._set = Mock()
        instance._verify_quota = Mock()
        instance.enter_heavy()
        instance.leave_heavy()
        self.assertEqual(instance.ensure_ready.call_count, 2)
        self.assertFalse(instance._active)

    def test_restore_failure_is_reported_with_original(self):
        instance = self.systemd()
        instance._ready = True
        instance.assert_idle = Mock()
        instance._set = Mock(side_effect=[None, None, ERR("restore broke")])
        instance._verify_quota = Mock(side_effect=ERR("verify broke"))
        with self.assertRaisesRegex(ERR, "verify broke.*restore broke"):
            instance.enter_heavy()
        self.assertFalse(instance._active)

    def test_assert_idle(self):
        instance = self.systemd()
        instance._is_empty = Mock(return_value=True)
        instance.assert_idle()
        instance._is_empty.return_value = False
        with self.assertRaisesRegex(ERR, "heavy slice"):
            instance.assert_idle()


class StartJobTests(Base):
    def setUp(self):
        super().setUp()
        self.instance = self.systemd()
        self.instance._active = True
        self.page = int(os.sysconf("SC_PAGE_SIZE"))
        self.job = make_job(self.temp)

    def start(self, poll, props=None, clock=None, maximum=None, record=None, cpu="default"):
        proc = Mock(pid=4321)
        proc.poll.side_effect = poll
        self.instance._record_launcher = record or Mock()
        self.instance.cleanup_job = Mock()
        self.instance._properties = Mock(side_effect=props or seq({"ControlGroup": "/job"}))
        root = self.temp / "cg"
        if maximum is not None:
            write(root / "job" / "memory.max", maximum)
            if cpu == "default":
                cpu = f"{int(backend.heavy_cpu_cores(self.instance.cpu_capacity) * 100000)} 100000"
            if cpu is not None:
                write(root / "job" / "cpu.max", cpu)
        with patch.object(backend, "CGROUP_ROOT", root), patch.object(backend, "time", clock or fake_time()), \
                patch.object(backend.subprocess, "Popen", return_value=proc), patch.object(os, "write", return_value=1):
            return self.instance.start_job(self.job, self.page), proc

    def test_preconditions(self):
        self.instance._active = False
        with self.assertRaisesRegex(ERR, "must be acquired"):
            self.instance.start_job(self.job, 100)
        self.instance._active = True
        with self.assertRaisesRegex(ERR, "at least one page"):
            self.instance.start_job(self.job, 1)

    def test_popen_failure(self):
        with patch.object(backend.subprocess, "Popen", side_effect=OSError("nope")):
            with self.assertRaisesRegex(ERR, "Unable to launch"):
                self.instance.start_job(self.job, self.page)

    def test_record_failure_cleans_up(self):
        proc = Mock(pid=1)
        self.instance._record_launcher = Mock(side_effect=ERR("no identity"))
        self.instance.cleanup_job = Mock()
        with patch.object(backend.subprocess, "Popen", return_value=proc):
            with self.assertRaisesRegex(ERR, "no identity"):
                self.instance.start_job(self.job, self.page)
        self.instance.cleanup_job.assert_called_once_with(self.job, proc, cancel=True)

    def test_scope_verified_after_waiting(self):
        result, proc = self.start(seq(None), props=seq({}, {"ControlGroup": "/job"}), maximum=str(self.page))
        self.assertIs(result, proc)

    def test_missing_or_unreadable_job_cpu_limit_cleans_up(self):
        for cpu in (None, "max 100000", "garbage"):
            with self.subTest(cpu=cpu):
                self.instance.cleanup_job = Mock()
                with self.assertRaisesRegex(ERR, "CPU limit could not be verified"):
                    self.start(seq(None), maximum=str(self.page), cpu=cpu)
                self.instance.cleanup_job.assert_called_once()

    def test_job_that_exits_before_its_cpu_limit_can_be_read_is_not_a_failure(self):
        result, proc = self.start([None, 0], maximum=str(self.page), cpu=None)
        self.assertIs(result, proc)

    def test_cpu_limit_is_not_demanded_once_the_cgroup_is_gone_even_if_the_launcher_is_not_reaped(self):
        proc = Mock()
        proc.poll.return_value = None
        gone = self.temp / "cg" / "vanished"  # never created: systemd already removed it
        self.assertIsNone(self.instance._verify_job_cpu(gone, proc))
        present = self.temp / "cg" / "present"
        present.mkdir(parents=True)  # the cgroup is alive but exposes no cpu.max: that is a real failure
        with self.assertRaisesRegex(ERR, "CPU limit could not be verified"):
            self.instance._verify_job_cpu(present, proc)

    def test_memory_limit_is_not_demanded_once_the_cgroup_is_gone(self):
        result, proc = self.start(seq(None))  # no cgroup directory at all and the launcher still looks alive
        self.assertIs(result, proc)

    def test_wrong_job_cpu_limit_cleans_up(self):
        with self.assertRaisesRegex(ERR, "differs from its n/2-1 share"):
            self.start(seq(None), maximum=str(self.page), cpu="12345 100000")
        self.instance.cleanup_job.assert_called_once()

    def test_memory_mismatch_cleans_up(self):
        with self.assertRaisesRegex(ERR, "could not be verified"):
            self.start(seq(None), maximum="1")
        self.instance.cleanup_job.assert_called_once()

    def test_scope_vanishes_before_memory_file(self):
        result, proc = self.start([None, 0])
        self.assertIs(result, proc)

    def test_timeout_waiting_for_scope(self):
        with self.assertRaisesRegex(ERR, "Timed out"):
            self.start(seq(None), props=seq({}), clock=fake_time(5))
        self.instance.cleanup_job.assert_called_once()

    def test_launcher_exits_before_scope(self):
        result, proc = self.start([None, 0], props=seq({}))
        self.assertIs(result, proc)


class IsEmptyAndCleanupTests(Base):
    def setUp(self):
        super().setUp()
        self.instance = self.systemd()
        self.job = make_job(self.temp)

    def test_is_empty(self):
        instance = self.instance
        root = self.temp / "cg"
        write(root / "g1" / "cgroup.events", "populated 0\nfrozen 0\nodd")
        write(root / "g2" / "cgroup.events", "populated 1")
        (root / "g3").mkdir()
        with patch.object(backend, "CGROUP_ROOT", root):
            instance._properties = Mock(return_value={"ControlGroup": "/g1"})
            self.assertTrue(instance._is_empty("u"))
            instance._properties.return_value = {"ControlGroup": "/g2"}
            self.assertFalse(instance._is_empty("u"))
            instance._properties.return_value = {"ControlGroup": "/g3"}
            with self.assertRaisesRegex(ERR, "Cannot verify"):
                instance._is_empty("u")
            for props, expected in (
                ({"ControlGroup": "/gone", "LoadState": "not-found"}, True),
                ({"ControlGroup": "", "ActiveState": "failed"}, True),
                ({"ActiveState": "inactive"}, True),
                ({"ActiveState": "active", "LoadState": "loaded"}, False),
            ):
                instance._properties.return_value = props
                self.assertEqual(instance._is_empty("u"), expected)

    def run_cleanup(self, empties, proc=None, timeout=10, launcher=None):
        instance = self.instance
        instance.config = {"cleanup_timeout": timeout}
        instance._read_launcher = Mock(return_value=launcher)
        instance._stop_launcher = Mock()
        instance._assert_launcher_stopped = Mock()
        instance._ctl = Mock()
        instance._is_empty = Mock(side_effect=empties)
        with patch.object(backend, "time", fake_time()):
            instance.cleanup_job(self.job, proc)

    def test_already_empty_uses_tracked_launcher(self):
        proc = Mock()
        self.instance._launchers[self.job.id] = proc
        self.run_cleanup(seq(True))
        self.instance._stop_launcher.assert_called_once_with(None, proc)
        self.instance._ctl.assert_not_called()
        self.assertNotIn(self.job.id, self.instance._launchers)
        proc.wait.assert_called_once()

    def test_stop_then_poll_until_empty(self):
        self.run_cleanup(seq(False, False, True))
        self.instance._ctl.assert_called_once()
        self.assertEqual(self.instance._ctl.call_args.args[0], "stop")

    def test_kill_escalation(self):
        self.run_cleanup(seq(False, False, False, True), timeout=0)
        self.assertEqual([c.args[0] for c in self.instance._ctl.call_args_list], ["stop", "kill"])

    def test_never_empty(self):
        with self.assertRaisesRegex(ERR, "still has live"):
            self.run_cleanup(seq(False), timeout=2)

    def test_launcher_wait_paths(self):
        proc = Mock()
        self.run_cleanup(seq(True), proc=proc)
        proc = Mock()
        proc.wait.side_effect = [subprocess.TimeoutExpired("x", 2), 0]
        self.run_cleanup(seq(True), proc=proc)
        proc.terminate.assert_called_once()
        proc = Mock()
        proc.wait.side_effect = subprocess.TimeoutExpired("x", 2)
        with self.assertRaises(subprocess.TimeoutExpired):
            self.run_cleanup(seq(True), proc=proc)
        proc = Mock()
        proc.wait.side_effect = [subprocess.TimeoutExpired("x", 2)] * 2 + [0]
        self.run_cleanup(seq(True), proc=proc)
        proc.kill.assert_called_once()

    def test_late_scope_after_launcher_exit(self):
        with self.assertRaisesRegex(ERR, "appeared during launcher"):
            self.run_cleanup(seq(True, True, True, True, False), proc=Mock())

    def test_recover_job_delegates(self):
        self.instance.cleanup_job = Mock()
        self.instance.recover_job(self.job)
        self.instance.cleanup_job.assert_called_once_with(self.job, None, cancel=True)


class CommonAndMetricsTests(Base):
    def test_run_common_requires_command(self):
        with self.assertRaisesRegex(ERR, "command is required"):
            self.systemd().run_common("s", [])

    def test_memory_headroom_wrapper(self):
        instance = self.systemd()
        with patch.object(backend, "effective_memory_headroom", return_value=77) as headroom:
            self.assertEqual(instance.memory_headroom(), 77)
            headroom.assert_called_once_with(None)

    def test_common_memory_bytes(self):
        instance = self.systemd()
        instance._group = Mock(return_value=None)
        self.assertEqual(instance.common_memory_bytes(), 0)
        group = self.temp / "common"
        group.mkdir()
        instance._group.return_value = group
        instance._properties = Mock(return_value={"ActiveState": "inactive"})
        self.assertEqual(instance.common_memory_bytes(), 0)
        instance._properties.return_value = {"LoadState": "not-found"}
        self.assertEqual(instance.common_memory_bytes(), 0)
        (group / "memory.current").mkdir()  # reading a directory raises an OSError
        with self.assertRaisesRegex(ERR, "Cannot read common"):
            instance.common_memory_bytes()
        (group / "memory.current").rmdir()
        write(group / "memory.current", "abc")
        with self.assertRaisesRegex(ERR, "Invalid common"):
            instance.common_memory_bytes()

    def test_metrics(self):
        instance = self.systemd()
        job = make_job(self.temp)
        instance._group = Mock(return_value=None)
        self.assertEqual(instance.metrics(job), {})
        group = self.temp / "job"
        write(group / "cpu.stat", "usage_usec 2500000\nuser_usec 1\nbroken")
        write(group / "memory.current", "42")
        write(group / "pids.current", "3")
        instance._group.return_value = group
        self.assertEqual(instance.metrics(job), {"cpu_seconds": 2.5, "memory_bytes": 42, "tasks": 3})
        (group / "memory.current").unlink()
        (group / "pids.current").unlink()
        (group / "cpu.stat").unlink()
        self.assertEqual(instance.metrics(job), {"cpu_seconds": 0.0, "memory_bytes": None, "tasks": None})
        write(group / "memory.current", "zz")
        self.assertEqual(instance.metrics(job), {})
        instance._group.side_effect = ERR("gone")
        self.assertEqual(instance.metrics(job), {})

    def test_status_handles_group_errors(self):
        instance = self.systemd()
        instance._ready = True
        instance._group = Mock(side_effect=ERR("no bus"))
        status = instance.status()
        self.assertEqual(status["actual_cpu_percent"], {"heavy": None, "common": None})
        instance._group = Mock(return_value=None)
        self.assertFalse(instance.status()["quota_verified"])


class LiveProcessGroupTests(Base):
    def test_live_process_group(self):
        entries = []
        for name, stat in (("abc", None), ("10", None), ("11", "no paren"),
                           ("12", "12 (x) S 1 5 5 0"), ("13", "13 (x) Z 1 5 5"),
                           ("14", "14 (x) S 1 5"), ("15", "15 (x) S 1 q 5"), ("16", "16 (x) S 1 6 5")):
            entry = self.temp / name
            if stat is not None:
                write(entry / "stat", stat)
            entries.append(entry)
        with patch.object(Path, "iterdir", lambda self: iter(entries)):
            self.assertEqual(backend._live_process_group(5), [12])
        with patch.object(Path, "iterdir", side_effect=OSError("denied")):
            with self.assertRaisesRegex(ERR, "Cannot inspect"):
                backend._live_process_group(5)


class PlainBackendTests(Base):
    def setUp(self):
        super().setUp()
        self.instance = backend.PlainBackend(self.temp)
        self.job = make_job(self.temp)

    def test_ensure_ready(self):
        self.instance.ensure_ready()
        with patch.object(Path, "exists", return_value=False):
            with self.assertRaisesRegex(ERR, "requires Linux"):
                self.instance.ensure_ready()

    def test_start_requires_slot(self):
        with self.assertRaisesRegex(ERR, "must be acquired"):
            self.instance.start_job(self.job, 1)

    def test_cleanup_for_never_launched_and_foreign_handles(self):
        self.instance._never_launched.add(self.job.id)
        self.instance.cleanup_job(self.job)
        self.assertNotIn(self.job.id, self.instance._never_launched)
        self.instance._children[self.job.id] = Mock(pid=1)
        with self.assertRaisesRegex(ERR, "No trusted"):
            self.instance.cleanup_job(self.job, Mock())

    def cleanup(self, live, wait=None, killpg=None, timeout=3):
        trusted = Mock(pid=4242)
        if wait is not None:
            trusted.wait.side_effect = wait
        self.instance.config = {"cleanup_timeout": timeout}
        self.instance._children[self.job.id] = trusted
        with patch.object(backend, "time", fake_time()), \
                patch.object(backend, "_live_process_group", side_effect=live), \
                patch.object(os, "killpg", side_effect=killpg) as kill:
            try:
                self.instance.cleanup_job(self.job, trusted)
            finally:
                self.kill = kill

    def test_cleanup_clean_exit(self):
        self.cleanup(seq([], []))
        self.kill.assert_not_called()
        self.assertNotIn(self.job.id, self.instance._children)

    def test_cleanup_term_then_exit(self):
        self.cleanup(seq([1], [1], [], [], []), killpg=ProcessLookupError)
        self.assertEqual(self.kill.call_count, 1)
        self.assertNotIn(self.job.id, self.instance._children)

    def test_cleanup_kill_and_blocked(self):
        with self.assertRaisesRegex(ERR, "still has live descendants"):
            self.cleanup(seq([1]), killpg=ProcessLookupError, timeout=0)
        self.assertEqual([c.args[1] for c in self.kill.call_args_list], [signal.SIGTERM, signal.SIGKILL])
        self.assertIn(self.job.id, self.instance._children)

    def test_cleanup_wait_timeout(self):
        with self.assertRaisesRegex(ERR, "did not stop"):
            self.cleanup(seq([1], [], []), wait=subprocess.TimeoutExpired("x", 3))

    def test_assert_idle(self):
        self.instance.assert_idle()
        live = Mock(pid=4242)
        live.poll.return_value = None
        self.instance._children["a"] = live
        with self.assertRaisesRegex(ERR, "still has live"):
            self.instance.assert_idle()
        live.poll.return_value = 0
        with patch.object(backend, "_live_process_group", return_value=[1]):
            with self.assertRaisesRegex(ERR, "still has live"):
                self.instance.assert_idle()
        with patch.object(backend, "_live_process_group", return_value=[]):
            self.instance.assert_idle()

    def test_run_common_and_misc(self):
        with patch.object(backend.subprocess, "run", return_value=Mock(returncode=3)) as run:
            self.assertEqual(self.instance.run_common("s", ["x"]), 3)
        self.assertEqual(run.call_args.kwargs["env"]["DEVQUEUE_TEST_MODE"], "1")
        with patch.object(backend, "effective_memory_headroom", return_value=5):
            self.assertEqual(self.instance.memory_headroom(), 5)
        self.assertEqual(self.instance.common_memory_bytes(), 0)
        self.assertEqual(self.instance.metrics(self.job), {})
        self.assertFalse(self.instance.status()["enforcement"])


if __name__ == "__main__":
    unittest.main()
