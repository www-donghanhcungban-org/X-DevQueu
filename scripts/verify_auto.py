#!/usr/bin/env python3
"""Verify automatic Bash/tool/hook routing against the real systemd queue in CI."""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from devqueue.common import rpc
from devqueue.queueing import TERMINAL_STATES
from verify_systemd import check_policy, read_json, require, wait_for, write_json

SCRIPT = Path(__file__).resolve()
SCOPE_PATTERN = re.compile(r"devqueue-(?:job|session)-[a-f0-9]{32}\.scope")
SENTINEL = "literal value with $dollar, spaces, and 'quotes'"
RC_SENTINEL = "existing Bash configuration survived"
NESTED_ARGS = ["test", "--", "devqueue-ci-nested-once", "nested argument", "$literal-nested"]


def process_record(units_file: Path) -> dict:
    group = next(line[3:] for line in Path("/proc/self/cgroup").read_text().splitlines()
                 if line.startswith("0::"))
    unit = next((part for part in reversed(Path(group).parts) if SCOPE_PATTERN.fullmatch(part)), None)
    if unit:
        descriptor = os.open(units_file, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
        try:
            os.write(descriptor, (unit + "\n").encode())
        finally:
            os.close(descriptor)
    return {
        "pid": os.getpid(), "cgroup": group, "unit": unit,
        "job_id": os.environ.get("DEVQUEUE_JOB_ID"), "session": os.environ.get("DEVQUEUE_SESSION"),
        "fallback": os.environ.get("DEVQUEUE_AUTO_FALLBACK"),
        "cwd": os.getcwd(), "env_marker": os.environ.get("DEVQUEUE_AUTO_TEST_SENTINEL"),
        "rc_marker": os.environ.get("DEVQUEUE_AUTO_RC_SENTINEL"),
        "rc_count": os.environ.get("DEVQUEUE_AUTO_RC_COUNT"),
        "npm_on_path": shutil.which("npm"), "monotonic_ns": time.monotonic_ns(),
    }


# An actual executable, deliberately independent of the application's imports.
# Its absolute Python shebang avoids accidentally testing an auto-python rule.
FAKE_NPM = r'''
import json, os, re, shutil, subprocess, sys, time
from pathlib import Path
folder = Path(os.environ["DEVQUEUE_AUTO_CASE_DIR"])
units_file = Path(os.environ["DEVQUEUE_AUTO_TEST_UNITS"])
arguments = sys.argv[1:]
nested = "devqueue-ci-nested-once" in arguments
group = next(line[3:] for line in Path("/proc/self/cgroup").read_text().splitlines() if line.startswith("0::"))
unit = next((p for p in reversed(Path(group).parts) if re.fullmatch(r"devqueue-(?:job|session)-[a-f0-9]{32}\.scope", p)), None)
if unit:
    fd = os.open(units_file, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
    try:
        os.write(fd, (unit + "\n").encode())
    finally:
        os.close(fd)
def save(name, value):
    path = folder / name
    temporary = path.with_name(path.name + "." + str(os.getpid()) + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)
record = {
    "argv": arguments, "cwd": os.getcwd(), "pid": os.getpid(), "cgroup": group, "unit": unit,
    "job_id": os.environ.get("DEVQUEUE_JOB_ID"), "session": os.environ.get("DEVQUEUE_SESSION"),
    "env_marker": os.environ.get("DEVQUEUE_AUTO_TEST_SENTINEL"),
    "rc_marker": os.environ.get("DEVQUEUE_AUTO_RC_SENTINEL"),
    "rc_count": os.environ.get("DEVQUEUE_AUTO_RC_COUNT"),
    "npm_on_path": shutil.which("npm"), "monotonic_ns": time.monotonic_ns(),
}
save("nested.json" if nested else "started.json", record)
if nested:
    raise SystemExit(0)
if os.environ.get("DEVQUEUE_AUTO_TEST_NEST") == "1":
    result = subprocess.run(["npm", "test", "--", "devqueue-ci-nested-once", "nested argument", "$literal-nested"])
    save("nested-exit.json", {"exit_code": result.returncode})
    if result.returncode:
        raise SystemExit(result.returncode)
if os.environ.get("DEVQUEUE_AUTO_TEST_HOLD") == "1":
    deadline = time.monotonic() + 75
    while not (folder / "release").exists():
        if time.monotonic() >= deadline:
            raise RuntimeError("The CI release gate did not open.")
        time.sleep(0.05)
record["monotonic_ns"] = time.monotonic_ns()
record["exit_code"] = int(os.environ.get("DEVQUEUE_AUTO_TEST_EXIT", "0"))
save("finished.json", record)
raise SystemExit(record["exit_code"])
'''


def verify(args) -> int:
    state, work = Path(args.state_dir).resolve(), Path(args.work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    units_file = work.parent / "owned-units.txt"
    tools_dir, config_home = work / "tools", work / "config"
    tools_dir.mkdir()
    config_home.mkdir()
    npm = tools_dir / "npm"
    npm.write_text(f"#!{sys.executable}\n" + FAKE_NPM, encoding="utf-8")
    npm.chmod(0o755)
    rc_file = work / "existing.bashrc"
    original_rc = (
        "# Existing unrelated startup configuration.\n"
        f"export DEVQUEUE_AUTO_RC_SENTINEL={shlex.quote(RC_SENTINEL)}\n"
        'export DEVQUEUE_AUTO_RC_COUNT="$(( ${DEVQUEUE_AUTO_RC_COUNT:-0} + 1 ))"\n'
    ).encode()
    rc_file.write_bytes(original_rc)
    folders = {name: work / name for name in ("a", "b", "c", "git-success", "git-failure", "disabled")}
    for folder in folders.values():
        folder.mkdir()
    projects = {name: work / f"project {name} with spaces" for name in ("a", "b", "c")}
    for project in projects.values():
        project.mkdir()
    git_repo = work / "git fixture with spaces"
    git_repo.mkdir()
    git = shutil.which("git")
    bash = shutil.which("bash")
    require(bool(git and bash), "Real git and Bash are required for automatic-routing acceptance.")
    fixture_env = dict(os.environ)
    fixture_env["XDG_CONFIG_HOME"] = str(config_home)
    fixture_env["PATH"] = str(tools_dir) + os.pathsep + os.environ.get("PATH", "")
    fixture_env["DEVQUEUE_AUTO_TEST_SENTINEL"] = SENTINEL
    fixture_env["DEVQUEUE_AUTO_TEST_UNITS"] = str(units_file)
    fixture_env["DEVQUEUE_AUTO_RC_COUNT"] = "0"
    for key in ("DEVQUEUE_JOB_ID", "DEVQUEUE_SESSION", "DEVQUEUE_AUTO_SHELL", "DEVQUEUE_AUTO_FALLBACK"):
        fixture_env.pop(key, None)

    def git_command(*arguments):
        return subprocess.run([git, *arguments], cwd=git_repo, env=fixture_env,
                              check=True, text=True, capture_output=True, timeout=15)

    git_command("init", "--quiet")
    git_command("config", "user.name", "DevQueue CI")
    git_command("config", "user.email", "devqueue-ci@example.invalid")
    git_command("config", "commit.gpgsign", "false")
    hook = git_repo / ".git/hooks/pre-commit"
    git_command("config", "core.hooksPath", str(hook.parent))
    hook_args = ["test", "--", "existing-hook argument", "$literal-hook"]
    hook_bytes = (
        "#!/bin/sh\n" + shlex.join([sys.executable, str(SCRIPT), "_record"])
        + ' "$DEVQUEUE_AUTO_CASE_DIR/hook-common.json" "$DEVQUEUE_AUTO_TEST_UNITS"\n'
        + "exec " + shlex.join(["npm", *hook_args]) + "\n"
    ).encode()
    hook.write_bytes(hook_bytes)
    hook.chmod(0o755)
    (git_repo / "fixture.txt").write_text("first fixture commit\n")
    git_command("add", "fixture.txt")

    before = rpc(state, {"action": "status"})
    require(before["policy"]["backend"] == "systemd" and before["policy"]["enforcement"],
            "Automatic routing must use the real systemd backend.")
    require(not any(j["state"] in ("queued", "running", "blocked") for j in before["jobs"]),
            "The dedicated acceptance queue must start idle.")
    initial_ids = {j["id"] for j in before["jobs"]}
    capacity = before["policy"]["cpu_capacity"]
    slots = before["policy"]["max_heavy_jobs"]
    require(slots == 2, "The acceptance daemon must use the default of two heavy slots.")
    processes, logs = [], []
    attempted_enable, disabled = False, False

    def auto_command(action, *extra):
        return subprocess.run([args.devq, "--state-dir", str(state), "auto", action, *extra],
                              env=fixture_env, cwd=work, text=True, capture_output=True, timeout=20)

    def new_jobs():
        return [j for j in rpc(state, {"action": "status"})["jobs"] if j["id"] not in initial_ids]

    def job_for(arguments, exclude=()):
        matches = [j for j in new_jobs() if j["command"] == [str(npm), *arguments] and j["id"] not in exclude]
        require(len(matches) <= 1, "An automatic or nested invocation created duplicate queue entries.")
        return matches[0] if matches else None

    def marker(folder, name, proc):
        value = read_json(folder / name)
        if value is None and proc.poll() is not None:
            raise RuntimeError(f"{folder.name} exited with {proc.returncode} before {name}; see its shell.log.")
        return value

    def start_shell(case, cwd, command, *, hold=False, nested=False, exit_code=0):
        folder = folders[case]
        env = {**fixture_env, "DEVQUEUE_AUTO_CASE_DIR": str(folder),
               "DEVQUEUE_AUTO_TEST_HOLD": "1" if hold else "0",
               "DEVQUEUE_AUTO_TEST_NEST": "1" if nested else "0", "DEVQUEUE_AUTO_TEST_EXIT": str(exit_code)}
        script = "\n".join([
            shlex.join([sys.executable, str(SCRIPT), "_record", str(folder / "common.json"), str(units_file)]),
            shlex.join(command), "devqueue_ci_result=$?",
            shlex.join([sys.executable, str(SCRIPT), "_exit", str(folder / "shell-exit.json")]) + ' "$devqueue_ci_result"',
            'exit "$devqueue_ci_result"', "",
        ])
        log = (folder / "shell.log").open("w", encoding="utf-8")
        logs.append(log)
        proc = subprocess.Popen([bash, "--noprofile", "--rcfile", str(rc_file), "-i"],
                                cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT, text=True)
        processes.append(proc)
        proc.stdin.write(script)
        proc.stdin.close()
        return proc

    def check_common(info):
        parts = Path(info["cgroup"]).parts
        require("devqueue-common.slice" in parts and "devqueue-heavy.slice" not in parts,
                "Interactive Bash startup did not automatically enter the common cgroup.")
        require(info["job_id"] is None and not info["fallback"], "Bash startup used a heavy identity or fallback.")
        require(info["rc_marker"] == RC_SENTINEL and info["rc_count"] == "1",
                "The original Bash configuration did not run exactly once.")
        require(info["npm_on_path"] == str(shim_dir / "npm"), "Generated shims are not first on the shell's PATH.")

    def check_tool(info, arguments, cwd, job):
        require(info["argv"] == arguments and info["cwd"] == str(cwd), "Automatic dispatch changed literal argv or cwd.")
        require(info["env_marker"] == SENTINEL, "Automatic dispatch changed the submitted environment.")
        require(info["job_id"] == job["id"] and info["unit"] == job["unit"], "The real executable is outside its queue grant.")
        parts = Path(info["cgroup"]).parts
        require("devqueue-heavy.slice" in parts and "devqueue-common.slice" not in parts, "npm test did not enter heavy scope.")
        require(info["npm_on_path"] == str(shim_dir / "npm"), "A nested/hook command lost the shim PATH.")

    try:
        attempted_enable = True
        enabled = auto_command("enable", "--rc-file", str(rc_file))
        (work / "enable.log").write_text(enabled.stdout + enabled.stderr)
        require(enabled.returncode == 0, "auto enable failed; see enable.log.")
        config = read_json(config_home / "devqueue/auto.json")
        require(config and config.get("enabled") and config.get("rc_file") == str(rc_file),
                "Auto mode was not enabled for the isolated Bash configuration.")
        shim_dir = Path(config["shim_dir"])
        require((shim_dir / "npm").is_file(), "Expected managed npm shim is missing.")
        require(not (shim_dir / "git").exists(), "git must not be shimmed unless a custom rule registers it.")
        require(hook.read_bytes() == hook_bytes, "Enabling auto mode changed an existing Git hook.")

        arguments = {
            name: ["test", "--", f"scenario-{name}", "argument with spaces", "$literal", "$(literal-command)", "semi;colon", "Đồng hành"]
            for name in ("a", "b", "c")
        }
        process_a = start_shell("a", projects["a"], ["npm", *arguments["a"]], hold=True, nested=True)
        common_a = wait_for("automatic common Bash A", lambda: marker(folders["a"], "common.json", process_a))
        check_common(common_a)
        started_a = wait_for("normal npm test A", lambda: marker(folders["a"], "started.json", process_a))
        job_a = job_for(arguments["a"])
        require(job_a is not None and job_a["state"] == "running", "Normal npm test A has no running queue entry.")
        check_tool(started_a, arguments["a"], projects["a"], job_a)
        nested_a = wait_for("nested npm through the shim", lambda: marker(folders["a"], "nested.json", process_a))
        check_tool(nested_a, NESTED_ARGS, projects["a"], job_a)
        wait_for("nested npm to finish", lambda: read_json(folders["a"] / "nested-exit.json"))
        require(read_json(folders["a"] / "nested-exit.json")["exit_code"] == 0, "Nested npm failed.")
        require(len(new_jobs()) == 1, "Nested npm consumed a second grant instead of reusing its parent.")
        check_policy(capacity, slots, True)

        process_b = start_shell("b", projects["b"], ["npm", *arguments["b"]], hold=True)
        common_b = wait_for("automatic common Bash B", lambda: marker(folders["b"], "common.json", process_b))
        check_common(common_b)
        require(common_a["unit"] != common_b["unit"] and common_a["session"] != common_b["session"],
                "Separate automatic terminals did not get distinct common sessions.")
        started_b = wait_for("normal npm test B in the second slot", lambda: marker(folders["b"], "started.json", process_b))
        job_b = job_for(arguments["b"])
        require(job_b["state"] == "running" and job_for(arguments["a"])["state"] == "running",
                "The second heavy slot did not run B alongside A.")
        check_tool(started_b, arguments["b"], projects["b"], job_b)
        check_policy(capacity, slots, True)

        process_c = start_shell("c", projects["c"], ["npm", *arguments["c"]], hold=True)
        common_c = wait_for("automatic common Bash C", lambda: marker(folders["c"], "common.json", process_c))
        check_common(common_c)
        job_c = wait_for("normal npm test C to queue", lambda: job_for(arguments["c"]))
        require(job_c["state"] == "queued" and not (folders["c"] / "started.json").exists(),
                "Three normal npm test commands ran heavily at the same time.")
        require(len(new_jobs()) == 3, "Automatic terminals created unexpected queue entries.")
        check_policy(capacity, slots, True)
        (folders["a"] / "release").touch()
        require(process_a.wait(timeout=20) == 0, "Normal npm test A did not preserve a successful exit.")
        finished_a = read_json(folders["a"] / "finished.json")
        started_c = wait_for("normal npm test C after A", lambda: marker(folders["c"], "started.json", process_c))
        job_c = job_for(arguments["c"])
        check_tool(started_c, arguments["c"], projects["c"], job_c)
        require(started_c["monotonic_ns"] >= finished_a["monotonic_ns"], "C started before a heavy slot was free.")
        require(job_for(arguments["a"])["state"] == "succeeded", "C began before A's queue grant closed.")
        (folders["b"] / "release").touch()
        (folders["c"] / "release").touch()
        require(process_b.wait(timeout=20) == 0, "Normal npm test B failed.")
        require(process_c.wait(timeout=20) == 0, "Normal npm test C failed.")

        commit = ["git", "commit", "--quiet", "-m", "automatic hook fixture"]
        success = start_shell("git-success", git_repo, commit)
        require(success.wait(timeout=30) == 0, "Git commit with the existing successful hook failed.")
        hook_common = read_json(folders["git-success"] / "hook-common.json")
        check_common(hook_common)
        success_job = job_for(hook_args)
        require(success_job and success_job["state"] == "succeeded" and success_job["exit_code"] == 0,
                "The successful pre-commit hook did not receive one completed grant.")
        check_tool(read_json(folders["git-success"] / "started.json"), hook_args, git_repo, success_job)
        first_commit = git_command("rev-parse", "HEAD").stdout.strip()
        (git_repo / "fixture.txt").write_text("second fixture commit must be refused\n")
        git_command("add", "fixture.txt")
        failure = start_shell("git-failure", git_repo, commit, exit_code=7)
        git_failure_exit = failure.wait(timeout=30)
        require(git_failure_exit != 0, "Git committed despite its existing hook failing.")
        check_common(read_json(folders["git-failure"] / "hook-common.json"))
        failure_job = job_for(hook_args, exclude=(success_job["id"],))
        require(failure_job and failure_job["state"] == "failed" and failure_job["exit_code"] == 7,
                "The failing hook did not preserve npm's exit status 7.")
        check_tool(read_json(folders["git-failure"] / "started.json"), hook_args, git_repo, failure_job)
        require(git_command("rev-parse", "HEAD").stdout.strip() == first_commit, "A failing hook changed the Git HEAD.")
        jobs = new_jobs()
        require(len(jobs) == 4 and all(j["command"][0] == str(npm) for j in jobs),
                "Expected four heavy npm entries; Git itself or a nested invocation was queued.")
        require(hook.read_bytes() == hook_bytes, "Auto mode modified the existing pre-commit hook.")
        wait_for("automatic queue to return idle", lambda: not rpc(state, {"action": "status"})["policy"]["active"])
        check_policy(capacity, slots, False)

        off = auto_command("disable")
        (work / "disable.log").write_text(off.stdout + off.stderr)
        require(off.returncode == 0, "auto disable failed; see disable.log.")
        disabled = True
        require(rc_file.read_bytes() == original_rc, "Disabling auto mode did not preserve the original Bash file exactly.")
        require(hook.read_bytes() == hook_bytes, "Disabling auto mode changed the existing Git hook.")
        disabled_env = {**fixture_env, "PATH": str(shim_dir) + os.pathsep + fixture_env["PATH"],
                        "DEVQUEUE_AUTO_CASE_DIR": str(folders["disabled"]), "DEVQUEUE_AUTO_TEST_EXIT": "0",
                        "DEVQUEUE_AUTO_TEST_HOLD": "0", "DEVQUEUE_AUTO_TEST_NEST": "0"}
        passthrough = subprocess.run([str(shim_dir / "npm"), "test", "--", "after-disable"],
                                     cwd=projects["a"], env=disabled_env, text=True, capture_output=True, timeout=15)
        require(passthrough.returncode == 0, "A shim remaining on PATH stopped working after disable.")
        require(read_json(folders["disabled"] / "started.json")["job_id"] is None and len(new_jobs()) == 4,
                "Disabled integration still queued a command.")
        report = {
            "backend": "systemd", "automatic_bash_common_scopes": [common_a["unit"], common_b["unit"]],
            "original_rc_runs_per_shell": 1, "literal_argv_cwd_environment_preserved": True,
            "nested_npm_reused_grant": True, "automatic_heavy_jobs_do_not_overlap": True,
            "git_remained_common": True, "existing_hook_unchanged": True,
            "successful_commit": first_commit, "failed_hook_exit": 7, "git_failure_exit": git_failure_exit,
            "heavy_job_count": len(jobs), "heavy_job_ids": [j["id"] for j in jobs],
            "disable_preserved_rc": True, "disabled_shims_pass_through": True,
        }
        write_json(work / "auto-report.json", report)
        print(json.dumps(report, indent=2), flush=True)
        print("PASS: normal Bash/npm/git-hook workflows automatically obey the real queue.", flush=True)
        return 0
    finally:
        for folder in folders.values():
            (folder / "release").touch()
        try:
            for job in new_jobs():
                if job["command"] and job["command"][0] == str(npm) and job["state"] not in TERMINAL_STATES:
                    rpc(state, {"action": "cancel", "id": job["id"]})
        except Exception as exc:
            print(f"Queue cleanup continues in the CI harness: {exc}", file=sys.stderr)
        for proc in processes:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.terminate()
        for log in logs:
            log.close()
        if attempted_enable and not disabled:
            off = auto_command("disable")
            (work / "disable.log").write_text(off.stdout + off.stderr)
            if off.returncode:
                print("Automatic integration cleanup failed; inspect disable.log.", file=sys.stderr)


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "_record":
        write_json(Path(sys.argv[2]), process_record(Path(sys.argv[3])))
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "_exit":
        write_json(Path(sys.argv[2]), {"exit_code": int(sys.argv[3])})
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--devq", required=True)
    parser.add_argument("--state-dir", required=True)
    parser.add_argument("--work-dir", required=True)
    return verify(parser.parse_args())


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Automatic routing verification failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
