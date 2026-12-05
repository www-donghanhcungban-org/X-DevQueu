"""Reversible, per-user Bash startup and command-shim integration.

This module changes only its own files and one marked block in the selected
Bash rc file. It does not start a daemon or move an already-running shell.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import stat
import tempfile
import uuid

from .autorun import DEFAULT_TOOLS, validate_entrypoints, validate_rules


APP_ID = "X-DevQueu"
FORMAT = 1
BEGIN_MARKER = "# >>> X-DevQueu auto mode >>>"
END_MARKER = "# <<< X-DevQueu auto mode <<<"
OWNER_MARKER = "X-DevQueu managed auto directory v1\n"
SCRIPT_MARKER = "# X-DevQueu managed Bash integration v1\n"
SHIM_MARKER = "# X-DevQueu managed command shim v1\n"
SAFE_TOOL = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*\Z")
BASH_KEYWORDS = frozenset({
    "case", "coproc", "do", "done", "elif", "else", "esac", "fi", "for",
    "function", "if", "in", "select", "then", "time", "until", "while",
})


def _absolute(value: str | Path) -> Path:
    result = Path(os.path.abspath(Path(value).expanduser()))
    if any(character in str(result) for character in ("\0", "\r", "\n")):
        raise ValueError("Integration paths cannot contain NUL or line breaks.")
    return result


def auto_config_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    return _absolute(base / "devqueue/auto.json")


def _paths() -> tuple[Path, Path, Path, Path]:
    config = auto_config_path()
    root = config.parent / "auto"
    return config, root, root / "bin", root / "auto.bash"


def _snapshot(path: Path) -> tuple[bytes, int] | None:
    if path.is_symlink():
        raise RuntimeError(f"Refusing an integration symlink: {path}")
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
        raise RuntimeError(f"Expected a regular file owned by this user: {path}")
    return path.read_bytes(), stat.S_IMODE(info.st_mode)


def _directory(path: Path) -> None:
    if path.is_symlink():
        raise RuntimeError(f"Refusing an integration directory symlink: {path}")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise RuntimeError(f"Integration directory belongs to another user: {path}")
    if stat.S_IMODE(info.st_mode) & 0o022:
        raise RuntimeError(f"Integration directory is writable by other users: {path}")


def _atomic_write(path: Path, data: bytes, mode: int) -> None:
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _apply(updates: list[tuple[Path, tuple[bytes, int] | None, tuple[bytes, int] | None]]) -> None:
    """Replace files atomically and restore earlier replacements if one fails."""
    completed = []
    try:
        for path, before, after in updates:
            if before == after:
                continue
            if _snapshot(path) != before:
                raise RuntimeError(f"File changed during integration setup; retry after saving it: {path}")
            if after is None:
                path.unlink()
            else:
                _atomic_write(path, *after)
            completed.append((path, before, after))
    except BaseException:
        for path, before, after in reversed(completed):
            # Do not undo a concurrent edit made after our own replacement.
            if _snapshot(path) != after:
                continue
            if before is None:
                path.unlink(missing_ok=True)
            else:
                _atomic_write(path, *before)
        raise


@contextmanager
def _locked():
    config, _, _, _ = _paths()
    _directory(config.parent)
    lock = config.parent / "auto.lock"
    descriptor = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise RuntimeError(f"Invalid integration lock: {lock}")
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def _decode_config(snapshot: tuple[bytes, int] | None) -> dict | None:
    if snapshot is None:
        return None
    try:
        value = json.loads(snapshot[0])
    except (ValueError, UnicodeError) as exc:
        raise RuntimeError("The auto integration configuration is invalid JSON; preserve it and fix it before continuing.") from exc
    if (not isinstance(value, dict) or value.get("managed_by") != APP_ID
            or value.get("format") != FORMAT or type(value.get("enabled")) is not bool):
        raise RuntimeError("Refusing to replace an unrelated or unsupported auto integration configuration.")
    _, _, shims, _ = _paths()
    for name in ("launcher", "state_dir", "shim_dir", "rc_file"):
        item = value.get(name)
        if not isinstance(item, str) or not Path(item).is_absolute() or str(_absolute(item)) != item:
            raise RuntimeError(f"Invalid integration configuration path: {name}")
    if Path(value["shim_dir"]) != shims:
        raise RuntimeError("The configured shim directory does not belong to this integration.")
    value["rules"] = validate_rules(value.get("rules", []))
    return value


def load_auto_config() -> dict | None:
    return _decode_config(_snapshot(auto_config_path()))


def edit_rules(add_rules=(), remove_rules=(), add_entrypoints=(), remove_entrypoints=()) -> dict:
    """Add/remove literal rules and gate entrypoints under the integration lock.

    Only the configuration changes here; callers run ``enable`` afterwards so shims exist for any new tool.
    Returns the new configuration. Adding an existing registration or removing a missing one is a no-op.
    """
    config_path, _, _, _ = _paths()
    with _locked():
        before = _snapshot(config_path)
        current = _decode_config(before)
        if current is None:
            raise RuntimeError("Automatic mode is not configured; run devq auto enable first.")
        rules = [r for r in current["rules"] if r not in validate_rules(list(remove_rules))]
        rules += [r for r in validate_rules(list(add_rules)) if r not in rules]
        entries = validate_entrypoints(current.get("entrypoints", []))
        entries = [e for e in entries if e not in validate_entrypoints(list(remove_entrypoints))]
        entries += [e for e in validate_entrypoints(list(add_entrypoints)) if e not in entries]
        data = dict(current)
        data["rules"] = validate_rules(rules)
        data["entrypoints"] = validate_entrypoints(entries)
        if not data["entrypoints"]:
            data.pop("entrypoints")
        _apply([(config_path, before,
                 ((json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode(), 0o600))])
    return data


def _tools(rules: list[dict]) -> list[str]:
    result = list(dict.fromkeys([*DEFAULT_TOOLS, *(item["tool"] for item in rules)]))
    if not all(SAFE_TOOL.fullmatch(name) for name in result):
        raise ValueError("Automatic tool names must use letters, digits, underscore, dot or hyphen and start with a letter or underscore.")
    return result


def _rc_sections(text: str) -> tuple[str, str, bool]:
    """Return untouched text around one complete managed block."""
    lines = text.splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == BEGIN_MARKER]
    ends = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == END_MARKER]
    if not starts and not ends and BEGIN_MARKER not in text and END_MARKER not in text:
        return "", text, False
    if (len(starts) != 1 or len(ends) != 1 or ends[0] <= starts[0]
            or text.count(BEGIN_MARKER) != 1 or text.count(END_MARKER) != 1):
        raise RuntimeError("The Bash rc file has duplicate or incomplete DevQueue markers; fix the marked block before continuing.")
    end = ends[0] + 1
    # The generated block owns one blank separator line after its end marker.
    if end < len(lines) and lines[end] in ("\n", "\r\n"):
        end += 1
    return "".join(lines[:starts[0]]), "".join(lines[end:]), True


def _rc_block(script: Path) -> str:
    quoted = shlex.quote(str(script))
    return (
        f"{BEGIN_MARKER}\n"
        "# Managed by X-DevQueu; remove with: devq auto disable\n"
        f"if [ -n \"${{BASH_VERSION:-}}\" ] && [ -r {quoted} ]; then\n"
        f"    . {quoted}\n"
        "fi\n"
        f"{END_MARKER}\n\n"
    )


def _python_record(launcher: Path) -> Path:
    """Where the installer records the launcher's interpreter (absent for hand-made layouts)."""
    return launcher.parent.parent / "share" / "devqueue" / "python-path"


def _shim(launcher: Path, state_dir: Path, tool: str, shim_dir: Path) -> str:
    argv = [str(launcher), "--state-dir", str(state_dir), "auto", "dispatch", "--tool", tool, "--"]
    record = shlex.quote(str(_python_record(launcher)))
    # If the launcher was removed or its interpreter is gone, behave as the real tool instead of breaking it.
    fallback = (
        f"if [ ! -x {shlex.quote(str(launcher))} ] || {{ [ -f {record} ] && [ ! -x \"$(cat {record})\" ]; }}; then\n"
        f"    __d={shlex.quote(str(shim_dir))}; __p=; __o=$IFS; IFS=:\n"
        '    for __e in $PATH; do [ "$__e" = "$__d" ] || __p="${__p:+$__p:}$__e"; done\n'
        "    IFS=$__o; PATH=$__p; export PATH\n"
        f'    exec {tool} "$@"\n'
        "fi\n"
    )
    return "#!/bin/sh\n" + SHIM_MARKER + fallback + "exec " + shlex.join(argv) + ' "$@"\n'


def _bash_script(launcher: Path, state_dir: Path, shims: Path, rc_file: Path, tools: list[str]) -> str:
    command = shlex.join([str(launcher), "--state-dir", str(state_dir), "auto"])
    shim_q, bin_q = shlex.quote(str(shims)), shlex.quote(str(launcher.parent))
    launcher_q = shlex.quote(str(launcher))
    record_q = shlex.quote(str(_python_record(launcher)))
    lines = [
        SCRIPT_MARKER.rstrip("\n"),
        '# Only an interactive Bash should alter its startup or command lookup.',
        '[[ -n ${BASH_VERSION:-} && $- == *i* ]] || return 0',
        f'case ":${{PATH-}}:" in *:{bin_q}:*) ;; *) export PATH="${{PATH-}}":{bin_q} ;; esac',
        f'case "${{PATH-}}" in {shim_q}|{shim_q}:*) ;; *) export PATH={shim_q}:"${{PATH-}}" ;; esac',
        '',
    ]
    for tool in tools:
        # Tool names were validated before being emitted as Bash syntax. Keep
        # inherited/user-defined functions and aliases, rather than overwriting.
        # Custom registrations may name a keyword or builtin; only PATH shims
        # apply to those names so they cannot break the shell's own commands.
        if tool in BASH_KEYWORDS:
            continue
        lines.extend([
            f'if ! builtin declare -F -- {tool} >/dev/null 2>&1 && ! builtin alias -- {tool} >/dev/null 2>&1 && [[ $(builtin type -t -- {tool}) != builtin ]]; then',
            # The function keyword keeps an existing alias from expanding the
            # name while Bash parses the body, before the guard can skip it.
            f'    function {tool} {{ if [[ -x {launcher_q} ]] && ! {{ [[ -f {record_q} ]] && [[ ! -x $(<{record_q}) ]]; }}; then command {command} dispatch --tool {shlex.quote(tool)} -- "$@"; else command {tool} "$@"; fi; }}',
            'fi',
        ])
    lines.extend([
        '',
        '# "bash -ic CMD" must run CMD: replacing this shell would silently drop it.',
        f'if [[ -z ${{BASH_EXECUTION_STRING+x}} ]] && command {command} needs-session; then',
        '    if shopt -q login_shell; then',
        f'        exec {command} enter --shell "$BASH" --rc-file {shlex.quote(str(rc_file))} --login',
        '    else',
        f'        exec {command} enter --shell "$BASH" --rc-file {shlex.quote(str(rc_file))}',
        '    fi',
        'else',
        '    __devq_auto_result=$?',
        '    if [[ $__devq_auto_result -ne 1 ]]; then',
        '        printf "%s\\n" "DevQueue: auto session is unavailable; inspect devq auto status or devq doctor." >&2',
        '    fi',
        '    unset __devq_auto_result',
        'fi',
        '',
    ])
    return "\n".join(lines)


def _owned_root(root: Path) -> None:
    existed = root.exists() or root.is_symlink()
    if existed:
        _directory(root)
        marker = _snapshot(root / ".managed")
        if marker is None or marker[0] != OWNER_MARKER.encode():
            raise RuntimeError(f"Refusing an unrelated auto integration directory: {root}")
    else:
        _directory(root)
        _atomic_write(root / ".managed", OWNER_MARKER.encode(), 0o600)
    for child in root.iterdir():
        if child.name not in {".managed", "bin", "backups", "auto.bash"}:
            raise RuntimeError(f"Unexpected file in the managed auto integration directory: {child}")


def _check_managed_file(path: Path, prefix: bytes) -> tuple[bytes, int] | None:
    snapshot = _snapshot(path)
    if snapshot is not None and not snapshot[0].startswith(prefix):
        raise RuntimeError(f"Refusing to replace an unrelated integration file: {path}")
    return snapshot


def enable(launcher: Path, state_dir: Path, rc_file: Path | None = None) -> dict:
    launcher, state_dir = _absolute(launcher), _absolute(state_dir)
    chosen_rc = _absolute(rc_file or Path.home() / ".bashrc")
    launcher_snapshot = _snapshot(launcher)
    if launcher_snapshot is None or not os.access(launcher, os.X_OK):
        raise RuntimeError(f"Install an executable DevQueue launcher before enabling automatic mode: {launcher}")
    config_path, root, shims, script = _paths()
    if chosen_rc in (config_path, script) or root == chosen_rc or root in chosen_rc.parents:
        raise ValueError("The Bash rc file must be outside DevQueue's managed auto directory.")
    with _locked():
        config_before = _snapshot(config_path)
        previous = _decode_config(config_before)
        if previous and previous["enabled"] and Path(previous["rc_file"]) != chosen_rc:
            raise RuntimeError("Automatic mode is already enabled for another Bash rc file; disable it before selecting a different file.")
        rc_before = _snapshot(chosen_rc)
        if rc_before is not None and not rc_before[1] & 0o200:
            raise RuntimeError(f"The Bash rc file is read-only: {chosen_rc}")
        original_rc = rc_before[0].decode("utf-8") if rc_before else ""
        before, after, had_block = _rc_sections(original_rc)
        if had_block and previous is None:
            raise RuntimeError("A DevQueue Bash block exists without its configuration; preserve it and restore the configuration before enabling.")
        rules = validate_rules(previous.get("rules", []) if previous else [])
        tools = _tools(rules)
        expected_script = _bash_script(launcher, state_dir, shims, chosen_rc, tools).encode()
        expected_rc = (before + _rc_block(script) + after).encode()
        # Validate every existing owned file before changing the selected rc.
        _owned_root(root)
        _directory(shims)
        _directory(root / "backups")
        script_before = _check_managed_file(script, SCRIPT_MARKER.encode())
        for child in shims.iterdir():
            _check_managed_file(child, ("#!/bin/sh\n" + SHIM_MARKER).encode())
        shim_updates = []
        for tool in tools:
            path = shims / tool
            old = _check_managed_file(path, ("#!/bin/sh\n" + SHIM_MARKER).encode())
            shim_updates.append((path, old, (_shim(launcher, state_dir, tool, shims).encode(), 0o755)))
        data = dict(previous or {})
        data.update({
            "managed_by": APP_ID, "format": FORMAT, "enabled": True,
            "launcher": str(launcher), "state_dir": str(state_dir), "shim_dir": str(shims),
            "rc_file": str(chosen_rc), "rules": rules, "tools": tools,
        })
        if not previous or not previous["enabled"]:
            data["rc_created"] = rc_before is None
        app_changed = script_before != (expected_script, 0o600) or any(old != new for _, old, new in shim_updates)
        rc_after = expected_rc, rc_before[1] if rc_before else 0o600
        if rc_before != rc_after or app_changed:
            backup = root / "backups" / f"bashrc-{uuid.uuid4().hex}.bak"
            _atomic_write(backup, rc_before[0] if rc_before else b"", 0o600)
            data["last_rc_backup"] = str(backup)
        config_after = (json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode(), 0o600
        chosen_rc.parent.mkdir(parents=True, exist_ok=True)
        _apply([
            *shim_updates, (script, script_before, (expected_script, 0o600)),
            (config_path, config_before, config_after), (chosen_rc, rc_before, rc_after),
        ])
    return status()


def disable(rc_file: Path | None = None) -> dict:
    config_path, _, _, _ = _paths()
    with _locked():
        config_before = _snapshot(config_path)
        data = _decode_config(config_before)
        if data is None:
            return status()
        chosen_rc = _absolute(rc_file) if rc_file is not None else Path(data["rc_file"])
        if str(chosen_rc) != data["rc_file"]:
            raise RuntimeError("The selected Bash rc file is not the one owned by this auto integration.")
        rc_before = _snapshot(chosen_rc)
        updates = []
        if rc_before is not None:
            before, after, had_block = _rc_sections(rc_before[0].decode("utf-8"))
            if had_block:
                remaining = (before + after).encode()
                rc_after = None if not remaining and data.get("rc_created") else (remaining, rc_before[1])
                updates.append((chosen_rc, rc_before, rc_after))
        data["enabled"] = False
        config_after = (json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode(), 0o600
        # Disable dispatch before removing shell startup. Existing shells and
        # retained shims can then transparently execute the real tools.
        _apply([(config_path, config_before, config_after), *updates])
    return status()


def status() -> dict:
    config_path, _, shims, script = _paths()
    data = load_auto_config()
    if data is None:
        return {"installed": False, "enabled": False, "config_path": str(config_path), "tools": [], "rules": []}
    rc = _snapshot(Path(data["rc_file"]))
    had_block = _rc_sections(rc[0].decode("utf-8"))[2] if rc else False
    return {
        **data, "installed": True, "config_path": str(config_path),
        "shell_script": str(script), "rc_hook_installed": had_block,
        "shim_dir": str(shims),
    }
