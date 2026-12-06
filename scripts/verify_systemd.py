#!/usr/bin/env python3
"""Exercise real common scopes, queued jobs, and nested grants on CI's user manager."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from devqueue.common import rpc
from devqueue.backend import heavy_lane_cores
from devqueue.queueing import TERMINAL_STATES

SCRIPT = Path(__file__).resolve()
CGROUP_ROOT = Path("/sys/fs/cgroup")
MEMORY_BYTES = 64 * 1024**2
SCOPE_PATTERN = re.compile(r"devqueue-(?:job|session)-[a-f0-9]{32}\.scope")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def wait_for(description, check, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.1)
    raise RuntimeError(f"Timed out waiting for {description}.")


def write_json(path: Path, value: dict) -> None:
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def record_unit(units_file: Path, unit: str) -> None:
    require(bool(SCOPE_PATTERN.fullmatch(unit)), f"Unexpected DevQueue scope: {unit}")
    # Atomic append also works when common and heavy workers register concurrently.
    descriptor = os.open(units_file, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
    try:
        os.write(descriptor, (unit + "\n").encode())
    finally:
        os.close(descriptor)


def identity(units_file: Path) -> dict:
    lines = Path("/proc/self/cgroup").read_text().splitlines()
    group = next(line[3:] for line in lines if line.startswith("0::"))
    unit = next((part for part in reversed(Path(group).parts)
                 if SCOPE_PATTERN.fullmatch(part)), "")
    record_unit(units_file, unit)
    return {"pid": os.getpid(), "cgroup": group, "unit": unit,
            "job_id": os.environ.get("DEVQUEUE_JOB_ID"),
            "session": os.environ.get("DEVQUEUE_SESSION"),
            "monotonic_ns": time.monotonic_ns()}


def cgroup_of(unit: str) -> Path:
    result = subprocess.run(
        ["systemctl", "--user", "show", "--property=ControlGroup", "--value", "--", unit],
        check=True, text=True, capture_output=True, timeout=5,
    )
    group = result.stdout.strip()
    require(group.startswith("/") and ".." not in Path(group).parts,
            f"Invalid cgroup for {unit}: {group!r}")
    return CGROUP_ROOT / group.lstrip("/")


def quota(group: Path) -> float:
    amount, period = (group / "cpu.max").read_text().split()
    require(amount != "max", f"CPU quota is not active in {group}.")
    return int(amount) / int(period)


def check_policy(capacity: float, slots: int, active: bool) -> dict:
    heavy_lane = heavy_lane_cores(capacity, slots)
    common_expected = capacity - heavy_lane if active else capacity
    common = quota(cgroup_of("devqueue-common.slice"))
    require(math.isclose(common, common_expected, rel_tol=0.01, abs_tol=0.001),
            f"Common CPU quota {common} does not equal {common_expected} of {capacity}.")
    result = {"common_cpu_quota": common}
    if active:
        heavy = quota(cgroup_of("devqueue-heavy.slice"))
        require(math.isclose(heavy, heavy_lane, rel_tol=0.01, abs_tol=0.001),
                f"Heavy lane CPU quota {heavy} does not equal {slots} x (n/2-1) of {capacity}.")
        result["heavy_cpu_quota"] = heavy
    return result


def check_common(info: dict, session: str) -> None:
    require(info["session"] == session and info["job_id"] is None,
            "Common session inherited an incorrect session or heavy-job identity.")
    parts = Path(info["cgroup"]).parts
    require("devqueue-common.slice" in parts and "devqueue-heavy.slice" not in parts,
            "A common process is outside the common CPU cgroup.")
    require(cgroup_of(info["unit"]) == CGROUP_ROOT / info["cgroup"].lstrip("/"),
            "Common process cgroup does not match its systemd scope.")


def check_heavy(info: dict, job: dict) -> int:
    require(info["job_id"] == job["id"] and info["unit"] == job["unit"] and info["session"] == job["session"],
            "Nested command did not retain the original job ID and scope.")
    parts = Path(info["cgroup"]).parts
    require("devqueue-heavy.slice" in parts and "devqueue-common.slice" not in parts,
            "Heavy command remains inside the common CPU group.")
    group = cgroup_of(job["unit"])
    require(group == CGROUP_ROOT / info["cgroup"].lstrip("/"),
            "Heavy process cgroup does not match the daemon's grant.")
    actual_memory = int((group / "memory.max").read_text())
    require(actual_memory == MEMORY_BYTES, "The real job memory.max differs from its request.")
    return actual_memory


def worker(mode: str, arguments: list[str]) -> int:
    if mode == "_leaf":
        folder, units_file = map(Path, arguments)
        write_json(folder / "started.json", identity(units_file))
        wait_for("the test's release gate", lambda: (folder / "release").exists(), timeout=75)
        write_json(folder / "finished.json", identity(units_file))
        return 0
    devq, state, directory, unit_path = arguments[:4]
    folder, units_file = Path(directory), Path(unit_path)
    if mode == "_submit":
        write_json(folder / "common.json", identity(units_file))
        command = [devq, "--state-dir", state, "run", "--session", arguments[4],
                   "--memory", "64M", "--timeout", "90", "--", sys.executable,
                   str(SCRIPT), "_heavy", devq, state, directory, unit_path]
    else:
        # This devq invocation is already in a granted heavy scope. It must exec
        # the leaf in that same scope, without creating another queue entry.
        command = [devq, "--state-dir", state, "run", "--memory", "64M", "--timeout", "90",
                   "--", sys.executable, str(SCRIPT), "_leaf", directory, unit_path]
    os.execv(devq, command)
    return 1


def verify_inside_common(args) -> int:
    state, work = Path(args.state_dir), Path(args.work_dir)
    units_file = work / "owned-units.txt"
    folders = {name: work / name for name in ("a", "b", "c")}
    for folder in folders.values():
        folder.mkdir(parents=True, exist_ok=True)
    sessions = {name: f"{args.session_prefix}-job-{name}" for name in folders}
    common_sessions = {name: f"{args.session_prefix}-common-{name}" for name in folders}
    before = rpc(state, {"action": "status"})
    require(before["policy"]["backend"] == "systemd" and before["policy"]["enforcement"],
            "Real systemd enforcement is mandatory; no fallback is accepted.")
    require(not any(j["state"] in ("queued", "running", "blocked") for j in before["jobs"]),
            "The dedicated verification queue must start idle.")
    initial_ids = {j["id"] for j in before["jobs"]}
    capacity = before["policy"]["cpu_capacity"]
    slots = before["policy"]["max_heavy_jobs"]
    require(slots == 2, "The verification daemon must use the default of two heavy slots.")
    common_a = identity(units_file)
    write_json(folders["a"] / "common.json", common_a)
    check_common(common_a, common_sessions["a"])
    check_policy(capacity, slots, False)
    common_group = cgroup_of("devqueue-common.slice")
    common_memory_before = {name: (common_group / name).read_text().strip()
                            for name in ("memory.max", "memory.high")}
    processes = []
    log_files = []

    def launch(name: str, command: list[str]):
        log = (folders[name] / "cli.log").open("w", encoding="utf-8")
        log_files.append(log)
        proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        processes.append(proc)
        return proc

    def marker(name: str, filename: str, proc):
        value = read_json(folders[name] / filename)
        if value is None and proc.poll() is not None:
            raise RuntimeError(f"Session {name} exited with {proc.returncode} before {filename}; see cli.log.")
        return value

    def find_job(name: str):
        matches = [j for j in rpc(state, {"action": "status"})["jobs"]
                   if j["session"] == sessions[name]]
        require(len(matches) <= 1, "A nested invocation created an extra queue entry.")
        return matches[0] if matches else None

    def idle_status():
        status = rpc(state, {"action": "status"})
        return status if not status["policy"]["active"] else None

    try:
        process_a = launch("a", [args.devq, "--state-dir", str(state), "run", "--session", sessions["a"],
                                  "--memory", "64M", "--timeout", "90", "--", sys.executable,
                                  str(SCRIPT), "_heavy", args.devq, str(state), str(folders["a"]), str(units_file)])
        started_a = wait_for("heavy A's nested command", lambda: marker("a", "started.json", process_a))
        job_a = find_job("a")
        require(job_a is not None and job_a["state"] == "running", "Heavy A has no running queue grant.")
        memory_a = check_heavy(started_a, job_a)
        policy_a = check_policy(capacity, slots, True)

        # This call originates inside common A, while its CPU parent is capped below 100%.
        # Creating common B must keep the original machine capacity and quotas.
        process_b = launch("b", [args.devq, "--state-dir", str(state), "session", "--name", common_sessions["b"],
                                  "--", sys.executable, str(SCRIPT), "_submit", args.devq, str(state),
                                  str(folders["b"]), str(units_file), sessions["b"]])
        common_b = wait_for("nested common B", lambda: marker("b", "common.json", process_b))
        check_common(common_b, common_sessions["b"])
        require(common_a["unit"] != common_b["unit"], "Two common sessions unexpectedly share one scope.")
        started_b = wait_for("heavy B's nested command", lambda: marker("b", "started.json", process_b))
        job_b = find_job("b")
        job_a = find_job("a")
        require(job_a["state"] == "running" and job_b["state"] == "running",
                "The second heavy slot did not start B alongside A.")
        require(not (folders["a"] / "finished.json").exists(), "A finished before B started; no overlap was shown.")
        memory_b = check_heavy(started_b, job_b)
        require(find_job("a")["state"] == "running", "Opening common B ended heavy A unexpectedly.")
        policy_after_nested_common = check_policy(capacity, slots, True)
        common_memory_during = {name: (common_group / name).read_text().strip() for name in common_memory_before}
        require(common_memory_during == common_memory_before, "Heavy admission reduced existing common memory limits.")

        # Two heavy jobs fill both slots, so a third must wait for one to finish.
        process_c = launch("c", [args.devq, "--state-dir", str(state), "session", "--name", common_sessions["c"],
                                  "--", sys.executable, str(SCRIPT), "_submit", args.devq, str(state),
                                  str(folders["c"]), str(units_file), sessions["c"]])
        common_c = wait_for("nested common C", lambda: marker("c", "common.json", process_c))
        check_common(common_c, common_sessions["c"])
        require(len({common_a["unit"], common_b["unit"], common_c["unit"]}) == 3,
                "Common sessions unexpectedly share a scope.")
        job_c = wait_for("heavy C to queue", lambda: find_job("c"))
        require(job_c["state"] == "queued", "Heavy C started although both heavy slots were taken.")
        require(not (folders["c"] / "started.json").exists(), "Three heavy commands run at once.")
        new_jobs = [j for j in rpc(state, {"action": "status"})["jobs"] if j["id"] not in initial_ids]
        require({j["id"] for j in new_jobs} == {job_a["id"], job_b["id"], job_c["id"]},
                "Nested heavy commands did not reuse the existing grant.")

        (folders["a"] / "release").touch()
        require(process_a.wait(timeout=20) == 0, "Heavy A failed; see its CLI log.")
        finished_a = read_json(folders["a"] / "finished.json")
        started_c = wait_for("heavy C after A completes", lambda: marker("c", "started.json", process_c))
        job_c = find_job("c")
        require(find_job("a")["state"] == "succeeded", "Heavy C started before A's grant was closed.")
        require(started_c["monotonic_ns"] >= finished_a["monotonic_ns"], "C started before a slot was free.")
        group_a = CGROUP_ROOT / started_a["cgroup"].lstrip("/")
        try:
            events = dict(line.split() for line in (group_a / "cgroup.events").read_text().splitlines())
        except FileNotFoundError:
            events = {"populated": "0"}  # --collect has already removed this finished scope.
        require(events["populated"] == "0", "A's descendants remain alive after C starts.")
        memory_c = check_heavy(started_c, job_c)
        check_policy(capacity, slots, True)
        (folders["b"] / "release").touch()
        (folders["c"] / "release").touch()
        require(process_b.wait(timeout=20) == 0, "Heavy B or its common session failed; see its CLI log.")
        require(process_c.wait(timeout=20) == 0, "Heavy C or its common session failed; see its CLI log.")
        after = wait_for("idle policy restoration", idle_status)
        idle_policy = check_policy(capacity, slots, False)
        require(all(find_job(name)["state"] == "succeeded" for name in folders), "A queued job did not succeed.")
        final_jobs = [j for j in after["jobs"] if j["id"] not in initial_ids]
        require(len(final_jobs) == 3, "Nested commands created additional jobs.")
        common_memory_after = {name: (common_group / name).read_text().strip() for name in common_memory_before}
        require(common_memory_after == common_memory_before, "Existing common memory limits were changed.")
        report = {"backend": "systemd", "cpu_capacity": capacity, "heavy_a": policy_a,
                  "after_nested_common": policy_after_nested_common, "idle": idle_policy,
                  "job_memory_max": [memory_a, memory_b, memory_c], "jobs": [j["id"] for j in final_jobs],
                  "common_scopes": [common_a["unit"], common_b["unit"], common_c["unit"]],
                  "common_memory_before": common_memory_before, "common_memory_during": common_memory_during,
                  "common_memory_after": common_memory_after,
                  "nested_grant_reused": True, "two_heavy_jobs_overlap": True, "third_heavy_job_waited": True}
        write_json(work / "enforcement.json", report)
        print(json.dumps(report, indent=2), flush=True)
        print("PASS: real common scopes, nested common launch, two heavy slots, nested grant, CPU and memory limits.", flush=True)
        return 0
    finally:
        for folder in folders.values():
            (folder / "release").touch()
        try:
            for job in rpc(state, {"action": "status"})["jobs"]:
                if job["session"] in sessions.values() and job["state"] not in TERMINAL_STATES:
                    record_unit(units_file, job["unit"])
                    rpc(state, {"action": "cancel", "id": job["id"]})
        except Exception as exc:
            print(f"Cleanup will continue in the CI harness: {exc}", file=sys.stderr)
        for proc in processes:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.terminate()
        for log in log_files:
            log.close()


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] in ("_leaf", "_heavy", "_submit"):
        return worker(sys.argv[1], sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--devq", required=True)
    parser.add_argument("--state-dir", required=True)
    parser.add_argument("--work-dir", required=True)
    parser.add_argument("--inside-common", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--session-prefix", default=f"ci-systemd-{uuid.uuid4().hex[:8]}", help=argparse.SUPPRESS)
    args = parser.parse_args()
    work = Path(args.work_dir)
    work.mkdir(parents=True, exist_ok=True)
    if args.inside_common:
        return verify_inside_common(args)
    # The caller is a transient user service; this enters the first real common
    # scope before performing any queue submission or nested common launch.
    command = [args.devq, "--state-dir", args.state_dir, "session", "--name", f"{args.session_prefix}-common-a",
               "--", sys.executable, str(SCRIPT), "--devq", args.devq, "--state-dir", args.state_dir,
               "--work-dir", args.work_dir, "--session-prefix", args.session_prefix, "--inside-common"]
    return subprocess.run(command, timeout=150).returncode


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Real systemd verification failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
