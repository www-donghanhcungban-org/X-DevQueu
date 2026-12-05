"""Register the queue guard hook with Claude Code and Codex at user level (merge, never overwrite)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import tempfile
from typing import Any

MARK = "agent-hook"
TAG = "# devq-queue-guard"
MAX_BYTES = 1024 * 1024
CODEX_HOME = re.compile(r"\.codex(-\d+)?")


def hook_command(launcher: Path, state_dir: Path) -> str:
    # Exit code 2 means "block" to both agents. A launcher that predates this subcommand (argparse exits 2),
    # is missing or crashes must therefore never reach the agent: every failure becomes exit 0 (allow).
    return shlex.join([str(launcher), "--state-dir", str(state_dir), MARK]) + " 2>/dev/null || exit 0 " + TAG


def targets(home: Path) -> list[dict[str, Any]]:
    found = [{"agent": "claude", "path": home / ".claude" / "settings.json", "matcher": "Bash", "codex": False}]
    for directory in sorted(home.iterdir()):
        if CODEX_HOME.fullmatch(directory.name) and directory.is_dir() and not directory.is_symlink():
            found.append({"agent": "codex", "path": directory / "hooks.json", "matcher": "^Bash$", "codex": True})
    return found


def _load(path: Path) -> dict[str, Any]:
    if path.is_symlink():
        raise ValueError(f"Refusing to follow a symlink: {path}")
    if not path.exists():
        return {}
    if path.stat().st_size > MAX_BYTES:
        raise ValueError(f"Hook configuration is unexpectedly large: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Hook configuration is not a JSON object: {path}")
    return data


def _ours(group: Any) -> bool:
    return isinstance(group, dict) and any(
        isinstance(h, dict) and isinstance(h.get("command"), str) and h["command"].rstrip().endswith(TAG)
        for h in group.get("hooks", []) if isinstance(group.get("hooks"), list))


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = path.with_name(path.name + ".devq-backup")
    if path.exists() and not backup.exists():
        backup.write_bytes(path.read_bytes())
        backup.chmod(0o600)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    descriptor, temporary = tempfile.mkstemp(prefix=".devq-", dir=path.parent)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.chmod(temporary, mode)
    os.replace(temporary, path)


def _without_ours(data: dict[str, Any]) -> dict[str, Any]:
    hooks = data.get("hooks")
    if isinstance(hooks, dict) and isinstance(hooks.get("PreToolUse"), list):
        hooks["PreToolUse"] = [g for g in hooks["PreToolUse"] if not _ours(g)]
        if not hooks["PreToolUse"]:
            del hooks["PreToolUse"]
        if not hooks:
            del data["hooks"]
    return data


def enable(home: Path, launcher: Path, state_dir: Path) -> list[Path]:
    changed = []
    for target in targets(home):
        data = _without_ours(_load(target["path"]))
        entry: dict[str, Any] = {"type": "command", "command": hook_command(launcher, state_dir), "timeout": 10}
        if target["codex"]:
            entry["statusMessage"] = "devq queue guard"
        hooks = data.setdefault("hooks", {})
        if not isinstance(hooks, dict):
            raise ValueError(f"'hooks' is not an object in {target['path']}")
        hooks.setdefault("PreToolUse", []).append({"matcher": target["matcher"], "hooks": [entry]})
        _write(target["path"], data)
        changed.append(target["path"])
    return changed


def disable(home: Path) -> list[Path]:
    changed = []
    for target in targets(home):
        if not target["path"].exists():
            continue
        data = _load(target["path"])
        cleaned = _without_ours(json.loads(json.dumps(data)))
        if cleaned != data:
            _write(target["path"], cleaned)
            changed.append(target["path"])
    return changed


def status(home: Path) -> list[dict[str, Any]]:
    result = []
    for target in targets(home):
        try:
            data = _load(target["path"])
            hooks = data.get("hooks", {}).get("PreToolUse", []) if isinstance(data.get("hooks"), dict) else []
            installed = any(_ours(g) for g in hooks)
            error = None
        except (OSError, ValueError) as exc:
            installed, error = False, str(exc)
        result.append({"agent": target["agent"], "path": str(target["path"]), "installed": installed, "error": error})
    return result
