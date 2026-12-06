from __future__ import annotations

import argparse
import base64
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import __version__
from .backend import PlainBackend, SystemdBackend, diagnose
from .common import bypass_enabled, human_bytes, load_config, rpc, set_bypass, state_directory
from .queueing import TERMINAL_STATES
from .resources import parse_size


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        prog="devq", description="Fair heavy-job queue for Ubuntu/WSL: up to 2 heavy jobs, n/2-1 CPUs each."
    )
    result.add_argument("--version", action="version", version=f"DevQueue {__version__}")
    result.add_argument("--state-dir", help="Queue state directory; shared by all participating sessions.")
    sub = result.add_subparsers(dest="action", required=True)
    sub.add_parser("doctor", help="Inspect WSL/systemd/cgroup prerequisites without changing them.")
    serve = sub.add_parser("serve", help="Run the local daemon in the foreground.")
    serve.add_argument("--backend", choices=("systemd", "plain-test"), default="systemd",
                       help="plain-test is exclusively for logic tests: no resource enforcement.")
    run = sub.add_parser("run", help="Queue a noninteractive heavy command, stream logs, return its exit code.")
    run.add_argument("--session")
    run.add_argument("--memory", type=parse_size, help="Required maximum RAM, e.g. 4G; queues until it fits.")
    run.add_argument("--timeout", type=float, default=None,
                     help="Execution timeout in seconds; excludes queue wait. "
                          "Default: config default_timeout_seconds, else 1800.")
    run.add_argument("--detach", action="store_true", help="Submit and print the job ID without waiting.")
    run.add_argument("command", nargs=argparse.REMAINDER)
    session = sub.add_parser("session", help="Start a common terminal/agent in the shared CPU group.")
    session.add_argument("--name", required=True)
    session.add_argument("command", nargs=argparse.REMAINDER)
    status = sub.add_parser("status", help="Show job queue and both resource budgets.")
    status.add_argument("--json", action="store_true")
    status.add_argument("--watch", action="store_true")
    status.add_argument("--outside", action="store_true",
                        help="Also sample ~1 s of CPU used outside the queue (work that bypassed it).")
    logs = sub.add_parser("logs")
    logs.add_argument("id")
    logs.add_argument("--follow", action="store_true")
    cancel = sub.add_parser("cancel")
    cancel.add_argument("id")
    sub.add_parser("off", help="Switch coordination off: devq run, auto shims and the agent hook run commands directly.")
    sub.add_parser("on", help="Switch coordination back on.")
    sub.add_parser("stop", help="Cancel queued/active jobs, restore the common CPU budget, stop daemon.")
    sub.add_parser("service-install", help="Install and start a user systemd service.")
    sub.add_parser("service-uninstall", help="Stop/remove only the DevQueue user service.")
    dashboard = sub.add_parser("dashboard", help="Serve a read-only dashboard on 127.0.0.1.")
    dashboard.add_argument("--port", type=int, default=8765)
    diag_parser = sub.add_parser("diag", help="Show recent diagnostic log entries (dispatch, session and daemon errors).")
    diag_parser.add_argument("--lines", type=int, default=50, help="Number of newest entries to show.")
    sub.add_parser("agent-hook", help="PreToolUse hook for AI agents: deny heavy commands that bypass the queue.")
    outside = sub.add_parser("outside", help="Show processes outside DevQueue that are using CPU (they bypass the queue).")
    outside.add_argument("--seconds", type=float, default=2.0, help="Sampling window; default 2.")
    outside.add_argument("--threshold", type=float, default=50.0, help="Report groups at or above this CPU percent.")
    outside.add_argument("--json", action="store_true")
    outside.add_argument("--watch", action="store_true",
                         help="Keep running; log each burst of outside load with its starting script to outside.log.")
    outside.add_argument("--interval", type=float, default=10.0, help="--watch sampling window in seconds.")
    outside.add_argument("--summary", action="store_true", help="Summarize outside.log by starting script.")
    outside.add_argument("--lines", type=int, default=15, help="--summary rows.")
    sub.add_parser("watch-service-install", help="Install and start the always-on outside-load watcher (user systemd).")
    sub.add_parser("watch-service-uninstall", help="Stop and remove only the outside-load watcher service.")
    sub.add_parser("widget", add_help=False,  # đối số do `main` chuyển thẳng cho devqueue.widget
                   help="Windows taskbar widget (CPU, RAM, queue RUN/WAIT/OUT): install, uninstall, status.")
    from .auto_cli import add_parser
    add_parser(sub)
    return result


def _command(arguments: list[str]) -> list[str]:
    command = arguments[1:] if arguments and arguments[0] == "--" else arguments
    if not command:
        raise ValueError("Provide a command after --.")
    return command


def _print_status(data: dict) -> None:
    policy, memory = data["policy"], data["memory"]
    print(f"DevQueue {data['version']} | {policy['backend']}")
    if data.get("bypass"):
        print("COORDINATION OFF: commands run directly (devq on to restore).")
    if policy.get("enforcement"):
        actual = policy.get("actual_cpu_percent", {})
        def percent(name: str) -> str:
            value = actual.get(name)
            return f"{value:g}%" if isinstance(value, (int, float)) else "unknown"
        print(f"CPU limits (kernel): heavy {percent('heavy')} | common {percent('common')}")
        if not policy.get("quota_verified", False):
            print("CPU limits are unverified or differ from the current policy; check the queue error below.")
    else:
        print(f"CPU policy (test only, not enforced): heavy {policy['heavy_cpu_percent']}% | "
              f"common {policy['common_cpu_percent']}%")
    print(
        f"RAM: available {human_bytes(memory['available'])} | "
        f"heavy budget {human_bytes(memory['heavy_cap'])} | "
        f"common budget {human_bytes(memory['common_cap'])} | reserve {human_bytes(memory['reserve'])}"
    )
    if data.get("waiting_reason"):
        print(f"WAITING: {data['waiting_reason']}")
    if data.get("error"):
        print(f"BLOCKED: {data['error']}")
    print()
    for job in data["jobs"][:30]:
        print(f"{job['id']}  {job['state']:<11} {job['session']:<14} {shlex.join(job['command'])}")
    if not data["jobs"]:
        print("No jobs yet.")


def _follow(state: Path, job_id: str, wait: bool = True) -> int:
    offset = 0
    last_state = None
    cancelling = False
    while True:
        try:
            data = rpc(state, {"action": "logs", "id": job_id, "offset": offset})
            chunk = base64.b64decode(data["data_base64"])
            if chunk:
                binary = getattr(sys.stdout, "buffer", None)
                if binary is not None:
                    binary.write(chunk)
                    binary.flush()
                else:
                    sys.stdout.write(chunk.decode("utf-8", errors="replace"))
                    sys.stdout.flush()
            offset = data["offset"]
            if wait and data["state"] != last_state:
                print(f"[devq] {job_id}: {data['state']}", file=sys.stderr)
                last_state = data["state"]
            if data["state"] in TERMINAL_STATES and not chunk:
                if data.get("error"):
                    print(f"[devq] {data['error']}", file=sys.stderr)
                return data["exit_code"] if data["exit_code"] is not None else (
                    130 if data["state"] == "cancelled" else 125
                )
            if not wait and not chunk:
                return 0
            if data["state"] == "blocked":
                print(f"[devq] Resource cleanup is blocked: {data.get('error')}", file=sys.stderr)
                return 125
            time.sleep(0.15 if wait else 0)
        except KeyboardInterrupt:
            if not wait:
                return 130
            if cancelling:
                print(f"\n[devq] Stopped following; cleanup continues. Job: {job_id}", file=sys.stderr)
                return 130
            cancelling = True
            print("\n[devq] Cancelling and waiting for scoped children to stop...", file=sys.stderr)
            rpc(state, {"action": "cancel", "id": job_id})


def _run(state: Path, args) -> int:
    command = _command(args.command)
    if bypass_enabled(state):
        print("[devq] Coordination is off (devq on to restore); running directly.", file=sys.stderr)
        os.execvpe(command[0], command, dict(os.environ))
        return 0  # exec only returns in tests
    inherited = os.environ.get("DEVQUEUE_JOB_ID")
    if inherited:
        job = rpc(state, {"action": "get", "id": inherited})
        if job["state"] != "running":
            raise RuntimeError("The inherited heavy-job grant is no longer active.")
        policy = rpc(state, {"action": "status"})["policy"]
        if policy["backend"] != "plain-test":
            membership = Path("/proc/self/cgroup").read_text()
            if not any(
                line.startswith("0::") and job["unit"] in Path(line[3:]).parts
                for line in membership.splitlines()
            ):
                raise RuntimeError("Inherited job ID does not match this process's cgroup.")
        if args.detach:
            raise ValueError("A nested job must stay inside the existing grant; --detach is not supported.")
        print("[devq] Nested command uses the existing CPU/RAM grant and deadline.", file=sys.stderr)
        # Replace this nested wrapper; the original cgroup and environment stay in effect.
        os.execvpe(command[0], command, dict(os.environ))
    request = {
        "action": "submit", "session": args.session or os.environ.get("DEVQUEUE_SESSION", "default"),
        "command": command, "cwd": os.getcwd(), "env": dict(os.environ),
        "memory_bytes": args.memory,
    }
    if args.timeout is not None:
        request["timeout"] = args.timeout
    job = rpc(state, request)
    if args.detach:
        print(job["id"])
        return 0
    print(f"[devq] Registered {job['id']} in session {job['session']}.", file=sys.stderr)
    return _follow(state, job["id"])


def _unit_escape(value: str, executable: bool = False) -> str:
    value = value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    if executable:
        value = value.replace("$", "$$")
    return '"' + value + '"'


def _service(state: Path, install: bool, unit_name: str = "devqueue.service",
             description: str = "DevQueue local development scheduler", command: tuple[str, ...] = ("serve",)) -> int:
    tool = shutil.which("systemctl")
    if not tool:
        raise RuntimeError("systemctl is unavailable. Enable systemd in Ubuntu WSL first.")
    root = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "systemd/user"
    unit = root / unit_name
    marker = "# Managed by DevQueue"
    if unit.is_symlink() or (unit.exists() and not unit.read_text().startswith(marker)):
        raise RuntimeError(f"Refusing to replace an unrelated unit: {unit}")
    if install:
        root.mkdir(parents=True, exist_ok=True)
        source = Path(__file__).resolve().parent.parent
        text = "\n".join([
            marker,
            "[Unit]", "Description=" + description,
            "[Service]", "Type=simple",
            "Environment=" + _unit_escape("PYTHONPATH=" + str(source)),
            "Environment=PYTHONUNBUFFERED=1",
            "ExecStart=" + " ".join(_unit_escape(x, True) for x in
                [sys.executable, "-m", "devqueue", "--state-dir", str(state), *command]),
            "Restart=on-failure", "RestartSec=2", "TimeoutStopSec=45", "UMask=0077",
            "[Install]", "WantedBy=default.target", "",
        ])
        temporary = unit.with_suffix(".service.tmp")
        temporary.write_text(text)
        temporary.chmod(0o600)
        temporary.replace(unit)
        subprocess.run([tool, "--user", "daemon-reload"], check=True)
        subprocess.run([tool, "--user", "enable", "--now", unit_name], check=True)
        print("DevQueue user service installed. Check: devq status" if unit_name == "devqueue.service"
              else f"{unit_name} installed.")
    else:
        from .integration import disable
        if not unit.exists():
            if unit_name == "devqueue.service":
                disable()
            print("No DevQueue user service is installed." if unit_name == "devqueue.service"
                  else f"{unit_name} is not installed.")
            return 0
        subprocess.run([tool, "--user", "disable", "--now", unit_name], check=True)
        unit.unlink()
        subprocess.run([tool, "--user", "daemon-reload"], check=True)
        if unit_name == "devqueue.service":
            disable()
        print("DevQueue user service removed; saved job metadata/logs retained." if unit_name == "devqueue.service"
              else f"{unit_name} removed; saved logs retained.")
    return 0


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else list(argv)
    if arguments[:1] == ["widget"]:  # tự phân tích đối số (cả --help); chạy sang Windows, không cần daemon
        from .widget import cli as widget_cli
        return widget_cli(arguments[1:])
    args = parser().parse_args(arguments)
    if args.action == "agent-hook":  # no daemon, no state: must be fast and never fail
        from .agent_hook import main as hook_main
        return hook_main()
    state = state_directory(args.state_dir)
    try:
        if args.action in ("off", "on"):
            set_bypass(state, args.action == "off")
            print("Coordination OFF: commands run directly, nothing is queued. CPU/RAM limits and the agent-hook "
                  "guard are disabled until 'devq on'." if args.action == "off"
                  else "Coordination ON: heavy commands go through the queue again.")
            return 0
        if args.action == "outside":
            from . import outside
            if args.summary:
                print(outside.summarize(state, args.lines))
                return 0
            if args.watch:
                outside.watch(state, args.interval, args.threshold)
                return 0
            return outside.report(args.seconds, args.threshold, args.json)
        if args.action == "auto":
            from .auto_cli import handle
            return handle(state, args, _run)
        if args.action == "diag":
            from . import diag
            entries = diag.tail(state, args.lines)
            print("\n".join(entries) if entries else f"No diagnostic entries in {diag.log_path(state)}.")
            return 0
        if args.action == "doctor":
            result = diagnose()
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["ready"] else 2
        if args.action == "serve":
            from .server import Daemon
            Daemon(state, args.backend, load_config()).serve()
            return 0
        if args.action == "run":
            return _run(state, args)
        if args.action == "session":
            if os.environ.get("DEVQUEUE_JOB_ID"):
                raise ValueError("Start common sessions outside a heavy job, so each resource grant stays scoped.")
            status = rpc(state, {"action": "status"})
            backend_class = PlainBackend if status["policy"]["backend"] == "plain-test" else SystemdBackend
            return backend_class(state, load_config()).run_common(args.name, _command(args.command))
        if args.action == "status":
            while True:
                try:
                    data = rpc(state, {"action": "status"})
                except RuntimeError as exc:
                    if not args.json:
                        raise
                    # Daemon down: the widget still needs to know whether coordination is off.
                    print(json.dumps({"error": str(exc), "bypass": bypass_enabled(state)}, ensure_ascii=False))
                    print(f"devq: {exc}", file=sys.stderr)  # scripts/setup_wsl.py matches this text
                    return 1
                data["bypass"] = bypass_enabled(state)
                outside_data = None
                if args.outside:
                    from . import outside
                    outside_data = outside.sample(1.0)
                    data["outside"] = outside_data
                if args.watch and sys.stdout.isatty():
                    print("\033[2J\033[H", end="")
                if args.json:
                    print(json.dumps(data, ensure_ascii=False, indent=2))
                else:
                    _print_status(data)
                    if outside_data is not None:
                        from . import outside
                        print(outside.summary_line(outside_data) or "outside the queue: nothing above the CPU threshold")
                if not args.watch:
                    return 0
                time.sleep(1)
        if args.action == "logs":
            return _follow(state, args.id, wait=args.follow)
        if args.action == "cancel":
            result = rpc(state, {"action": "cancel", "id": args.id})
            print(f"{result['id']}: {result['state']} (cancellation requested)")
            return 0
        if args.action == "stop":
            rpc(state, {"action": "stop"})
            print("Stopping; active job cleanup will finish before the queue closes.")
            return 0
        if args.action in ("service-install", "service-uninstall"):
            return _service(state, args.action == "service-install")
        if args.action in ("watch-service-install", "watch-service-uninstall"):
            return _service(state, args.action == "watch-service-install", "devqueue-watch.service",
                            "DevQueue outside-load watcher", ("outside", "--watch"))
        if args.action == "dashboard":
            from .dashboard import serve_dashboard
            serve_dashboard(state, args.port)
            return 0
    except KeyboardInterrupt:
        return 130
    except (Exception, ) as exc:
        print(f"devq: {exc}", file=sys.stderr)
        return 1
    return 0  # pragma: no cover  # argparse rejects unknown actions, so every action returns above
