"""Runtime for automatic Bash sessions and literal command dispatch."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

from . import diag, integration
from .autorun import classify, resolve_real_tool
from .backend import SystemdBackend
from .common import bypass_enabled, load_config, rpc, state_directory


def add_parser(subparsers) -> None:
    auto = subparsers.add_parser("auto", help="Enable automatic Bash sessions and test/build routing.")
    sub = auto.add_subparsers(dest="auto_action", required=True)
    enable = sub.add_parser("enable", help="Enable automatic mode for new interactive Bash terminals.")
    enable.add_argument("--rc-file", type=Path, help="Bash rc file; defaults to ~/.bashrc.")
    disable = sub.add_parser("disable", help="Remove the managed Bash block; existing shims become pass-through.")
    disable.add_argument("--rc-file", type=Path)
    status = sub.add_parser("status", help="Inspect automatic mode and its registered tools.")
    status.add_argument("--json", action="store_true")
    agents = sub.add_parser("agents", help="Register the queue guard hook with Claude Code and Codex (user level).")
    agents.add_argument("agents_action", choices=("enable", "disable", "status"))
    agents.add_argument("--json", action="store_true")
    rule = sub.add_parser("rule", help="List, add, remove or import literal heavy-command rules.")
    rule_sub = rule.add_subparsers(dest="rule_action", required=True)
    rule_list = rule_sub.add_parser("list", help="Show registered rules and gate entrypoints.")
    rule_list.add_argument("--json", action="store_true")
    for name, text in (("add", "Queue every command starting with TOOL ARGS… (literal prefix)."),
                       ("remove", "Stop queueing the registration TOOL ARGS….")):
        item = rule_sub.add_parser(name, help=text)
        item.add_argument("--entrypoint", action="store_true",
                          help="Treat the first word as a gate script name for the agent hook, not a tool.")
        item.add_argument("words", nargs=argparse.REMAINDER, help="TOOL [ARG…]; put -- before arguments that start with -.")
    rule_import = rule_sub.add_parser("import", help="Merge rules/entrypoints from a JSON file, e.g. examples/auto-rules.json.")
    rule_import.add_argument("file", type=Path)
    dispatch = sub.add_parser("dispatch", help="Internal entry point for generated command shims.")
    dispatch.add_argument("--tool", required=True)
    dispatch.add_argument("command", nargs=argparse.REMAINDER)
    sub.add_parser("needs-session", help="Internal Bash startup check.")
    enter = sub.add_parser("enter", help="Internal Bash session launcher.")
    enter.add_argument("--shell", required=True)
    enter.add_argument("--login", action="store_true")
    enter.add_argument("--rc-file", type=Path)


def installed_launcher() -> Path:
    app = Path(__file__).resolve().parent.parent
    marker = app / ".devqueue-install"
    try:
        identity = json.loads(marker.read_text())
    except (OSError, ValueError) as exc:
        raise RuntimeError(
            "Install DevQueue first with python3 scripts/setup_wsl.py, then use the installed devq command. "
            f"(This copy at {app} is not an installed app; devq launchers older than v2 also run the source "
            "checkout when started from inside it.)") from exc
    if identity.get("app_id") != "devqueue-wsl" or identity.get("format") != 1:
        raise RuntimeError("The installed application marker does not identify DevQueue.")
    launcher = app.parent.parent.parent / "bin/devq"
    if (launcher.is_symlink() or not launcher.is_file() or not os.access(launcher, os.X_OK)
            or launcher.read_text().split("\n", 2)[:2] not in (
                ["#!/bin/sh", "# DevQueue managed launcher v1"], ["#!/bin/sh", "# DevQueue managed launcher v2"])):
        raise RuntimeError(f"The installed DevQueue launcher is missing or unrelated: {launcher}")
    return launcher


def _validate_daemon(status: dict) -> dict:
    policy = status.get("policy", {})
    if policy.get("backend") != "systemd" or not policy.get("enforcement"):
        raise RuntimeError("Automatic mode requires the enforcing systemd backend; run devq doctor.")
    if status.get("stopping") or status.get("error"):
        raise RuntimeError("The queue is stopping or blocked: " + str(status.get("error") or "shutdown requested"))
    return status


def ensure_running(state: Path) -> dict:
    """Use an existing daemon, or start only our installed user service."""
    try:
        return _validate_daemon(rpc(state, {"action": "status"}, timeout=1))
    except RuntimeError as exc:
        if not isinstance(exc.__cause__, (ConnectionRefusedError, FileNotFoundError)):
            raise
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    unit = config_home / "systemd/user/devqueue.service"
    if unit.is_symlink() or not unit.is_file() or not unit.read_text().startswith("# Managed by DevQueue\n"):
        raise RuntimeError("The DevQueue user service is not installed. Run python3 scripts/setup_wsl.py first.")
    tool = shutil.which("systemctl")
    if not tool:
        raise RuntimeError("systemctl is unavailable; enable systemd in WSL and run devq doctor.")
    started = subprocess.run([tool, "--user", "start", "devqueue.service"],
                             capture_output=True, text=True, timeout=15)
    if started.returncode:
        raise RuntimeError("Cannot start the DevQueue user service: " + (started.stderr.strip() or started.stdout.strip()))
    deadline = time.monotonic() + 5
    while True:
        try:
            return _validate_daemon(rpc(state, {"action": "status"}, timeout=1))
        except RuntimeError as exc:
            if (not isinstance(exc.__cause__, (ConnectionRefusedError, FileNotFoundError))
                    or time.monotonic() >= deadline):
                raise RuntimeError("The DevQueue service is not ready at this state directory; inspect devq doctor and devq status.") from exc
            time.sleep(.15)


def _membership() -> set[str]:
    parts: set[str] = set()
    for line in Path("/proc/self/cgroup").read_text().splitlines():
        if line.startswith("0::"):
            parts.update(Path(line[3:]).parts)
    return parts


def needs_session() -> int:
    try:
        config = integration.load_auto_config()
        if not config or not config["enabled"] or os.environ.get("DEVQUEUE_AUTO_FALLBACK") == "1":
            return 1
        return 1 if _membership() & {"devqueue-common.slice", "devqueue-heavy.slice"} else 0
    except (OSError, RuntimeError, ValueError) as exc:
        diag.record(state_directory(), "needs_session_error", error=exc)
        print(f"devq: Cannot inspect the automatic session: {exc}", file=sys.stderr)
        return 2


def _without_shims(path: str, shim_dir: Path) -> str:
    owned = shim_dir.resolve()
    return os.pathsep.join(entry for entry in path.split(os.pathsep)
                           if Path(entry or ".").resolve() != owned)


def dispatch(state: Path, args, run) -> int:
    config = integration.load_auto_config()
    shims = Path(config["shim_dir"]) if config else integration.auto_config_path().parent / "auto/bin"
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    real = resolve_real_tool(args.tool, shims)
    env = dict(os.environ)
    path = _without_shims(env.get("PATH", os.defpath), shims)
    enabled = bool(config and config["enabled"])
    # Restore shim precedence for child scripts/hooks after nvm/venv changed
    # the caller's PATH; the real executable was selected using that same PATH.
    env["PATH"] = str(shims) + os.pathsep + path if enabled else path
    if not enabled or bypass_enabled(state) or not classify(args.tool, command, config.get("rules", [])):
        os.execvpe(real, [real, *command], env)
        return 0  # exec only returns in tests
    if Path(config["state_dir"]).resolve() != state.resolve():
        raise RuntimeError("The automatic integration uses another state directory; re-enable it with the intended --state-dir.")
    ensure_running(state)
    os.environ["PATH"] = env["PATH"]
    return run(state, argparse.Namespace(command=[real, *command], session=None, memory=None,
                                         timeout=None, detach=False))


_SHELL_HELPER = r'''import os, pathlib, sys
parts = set()
for line in pathlib.Path('/proc/self/cgroup').read_text().splitlines():
    if line.startswith('0::'):
        parts.update(pathlib.Path(line[3:]).parts)
if 'devqueue-common.slice' not in parts or 'devqueue-heavy.slice' in parts:
    raise SystemExit('DevQueue common shell did not enter its cgroup')
fd = os.open(sys.argv[1], os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
os.close(fd)
env = dict(os.environ)
env['DEVQUEUE_AUTO_SHELL'] = '1'
env.pop('DEVQUEUE_AUTO_FALLBACK', None)
os.execvpe(sys.argv[2], sys.argv[2:], env)
'''


def _shell_command(args) -> list[str]:
    shell = Path(args.shell)
    if not shell.is_absolute() or not shell.is_file() or not os.access(shell, os.X_OK):
        raise ValueError("Automatic mode needs an absolute executable Bash path.")
    rc = (args.rc_file or Path.home() / ".bashrc").expanduser().absolute()
    if args.login and rc == Path.home() / ".bashrc":
        return [str(shell), "--login", "-i"]
    return [str(shell), "--noprofile", "--rcfile", str(rc), "-i"]


def enter(state: Path, args) -> int:
    command = _shell_command(args)
    # The rc script execs this command. If starting the scope fails, replace
    # ourselves with a usable shell instead of closing the user's terminal.
    failure = "The common scope exited before the shell started."
    shell_started = False
    try:
        ensure_running(state)
        with tempfile.TemporaryDirectory(prefix="auto-shell-", dir=state) as directory:
            marker = Path(directory) / "started"
            try:
                code = SystemdBackend(state, load_config()).run_common(
                    "terminal-" + uuid.uuid4().hex[:12],
                    [sys.executable, "-I", "-c", _SHELL_HELPER, str(marker), *command],
                )
            except KeyboardInterrupt:
                if marker.exists():
                    shell_started = True
                    return 130
                raise
            except Exception as exc:
                if marker.exists():
                    shell_started = True
                    raise
                failure = str(exc)
            else:
                if marker.exists():
                    shell_started = True
                    return code
                failure += f" Exit status: {code}."
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        if shell_started:
            raise
        failure = str(exc)
    diag.record(state, "enter_fallback", error=failure)
    print("[devq] Automatic common session could not start: " + failure, file=sys.stderr)
    print("[devq] Opening a fallback shell. Heavy commands still require the queue; inspect devq doctor.", file=sys.stderr)
    env = dict(os.environ)
    env["DEVQUEUE_AUTO_FALLBACK"] = "1"
    env.pop("DEVQUEUE_AUTO_SHELL", None)
    os.execvpe(command[0], command, env)
    return 125


def _sync_shims(state: Path) -> None:
    config = integration.load_auto_config()
    if config and config.get("enabled"):
        integration.enable(Path(config["launcher"]), Path(config["state_dir"]), Path(config["rc_file"]))


def rule_command(state: Path, args) -> int:
    if args.rule_action == "list":
        config = integration.load_auto_config()
        if config is None:
            raise RuntimeError("Automatic mode is not configured; run devq auto enable first.")
        data = {"rules": config["rules"], "entrypoints": config.get("entrypoints", [])}
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            for item in data["rules"]:
                print("rule        " + " ".join([item["tool"], *item["args"]]) + ("" if item["args"] else "  (every call)"))
            for item in data["entrypoints"]:
                print("entrypoint  " + item["script"] + ("  " + " ".join(item["args"]) if item["args"] else "  (every call)"))
            print(f"{len(data['rules'])} rules, {len(data['entrypoints'])} entrypoints; limit 128 rules.")
        return 0
    if args.rule_action == "import":
        data = json.loads(args.file.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("The file must be a JSON object with 'rules' and/or 'entrypoints'.")
        config = integration.edit_rules(add_rules=data.get("rules", []), add_entrypoints=data.get("entrypoints", []))
    else:
        words = args.words[1:] if args.words[:1] == ["--"] else args.words
        if not words:
            raise ValueError("Give TOOL [ARG…] (or SCRIPT [ARG…] with --entrypoint).")
        adding = args.rule_action == "add"
        if args.entrypoint:
            item = [{"script": words[0], "args": words[1:]}]
            config = integration.edit_rules(add_entrypoints=item if adding else (), remove_entrypoints=() if adding else item)
        else:
            item = [{"tool": words[0], "args": words[1:]}]
            config = integration.edit_rules(add_rules=item if adding else (), remove_rules=() if adding else item)
    _sync_shims(state)
    print(f"Rules: {len(config['rules'])}, entrypoints: {len(config.get('entrypoints', []))}. Shims updated; "
          "open a new terminal for new tools.")
    return 0


def agents_command(state: Path, args) -> int:
    from . import agents
    home = Path.home()
    if args.agents_action == "enable":
        config = integration.load_auto_config()
        if not config or not config.get("enabled"):
            raise RuntimeError("Enable automatic mode first: devq auto enable")
        paths = agents.enable(home, installed_launcher(), state)
        print("Queue guard registered in:\n  " + "\n  ".join(map(str, paths)))
        print("Claude Code: restart sessions to load it. Codex: review and trust the hook with /hooks.")
        print("Originals are kept next to each file as *.devq-backup; undo with: devq auto agents disable")
        return 0
    if args.agents_action == "disable":
        paths = agents.disable(home)
        print("Queue guard removed from:\n  " + "\n  ".join(map(str, paths)) if paths else "Queue guard was not registered.")
        return 0
    data = agents.status(home)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        for item in data:
            print(f"{item['agent']:7} {'registered' if item['installed'] else 'absent    '} {item['path']}"
                  + (f"  ERROR: {item['error']}" if item["error"] else ""))
    return 0


def handle(state: Path, args, run) -> int:
    if args.auto_action == "needs-session":
        return needs_session()
    if args.auto_action == "dispatch":
        try:
            return dispatch(state, args, run)
        except Exception as exc:
            diag.record(state, "dispatch_error", tool=args.tool, error=exc)
            raise
    if args.auto_action == "enter":
        return enter(state, args)
    if args.auto_action == "agents":
        return agents_command(state, args)
    if args.auto_action == "rule":
        return rule_command(state, args)
    if args.auto_action == "enable":
        launcher = installed_launcher()
        ensure_running(state)
        data = integration.enable(launcher, state, args.rc_file)
        print("Automatic mode enabled. Open a new Bash terminal; test/build commands will queue automatically.")
        print("Bash configuration: " + str(data.get("rc_file", args.rc_file or Path.home() / ".bashrc")))
        return 0
    if args.auto_action == "disable":
        integration.disable(args.rc_file)
        print("Automatic mode disabled. Open a new terminal to leave the existing managed session.")
        return 0
    data = integration.status()
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print("Automatic mode: " + ("enabled" if data.get("enabled") else "disabled"))
        for key in ("rc_file", "state_dir", "shim_dir"):
            if data.get(key):
                print(f"{key}: {data[key]}")
        if data.get("tools"):
            print("Tools: " + ", ".join(data["tools"]))
        print("Details and literal custom rules: " + str(integration.auto_config_path()))
    return 0
