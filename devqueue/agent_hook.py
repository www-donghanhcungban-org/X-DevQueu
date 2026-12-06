"""PreToolUse hook for AI agents (Claude Code, Codex): refuse heavy commands that bypass the queue.

PATH shims only see commands resolved through PATH in a shell that inherited them. Agents run
non-interactive shells, call tools by absolute/virtualenv path and start gate scripts that fan out
with ``xargs -P``; those escape the shims. The hook inspects the command text *before* it runs and,
when it would start heavy work outside DevQueue, denies it with the exact ``devq run`` command to use.

Design constraints:
- Fail open: any parsing or I/O problem allows the command (a broken hook must never block work).
- Deny, never rewrite: ``updatedInput`` can only be returned together with ``allow``, which would
  bypass the user's own permission prompt for that command.
- Output is exactly ``hookSpecificOutput`` with three fields; Codex treats unknown fields as a failed
  hook and then runs the tool anyway.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import sys
from typing import Any, Mapping, Sequence

from . import integration
from .common import bypass_enabled
from .autorun import classify

# Gate/test entrypoints that fan out many heavy processes (script basename -> first-argument prefixes;
# an empty tuple means every invocation). Extend with "entrypoints" in auto.json.
DEFAULT_ENTRYPOINTS: dict[str, tuple[str, ...]] = {
    "dev-task.sh": ("gate", "gate-fast", "test", "test-all", "coverage", "e2e", "quality", "bootstrap"),
    "vitest-ci.sh": (),
}
SEPARATORS = {"&&", "||", ";", "|", "&", ";;", "|&"}
WRAPPERS = {"env", "time", "nohup", "exec", "command", "nice", "ionice", "setsid", "stdbuf", "chrt"}
SHELLS = {"bash", "sh", "zsh", "dash"}
XARGS_VALUE_OPTIONS = {"-P", "-n", "-I", "-L", "-s", "-d", "-E", "-a", "--max-procs", "--max-args", "--delimiter"}
MANAGED = {"devq"}
KEYWORDS = {"if", "then", "elif", "else", "do", "while", "until", "!", "time"}


def _tokens(command: str) -> list[str]:
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    return list(lexer)


def _segments(command: str) -> list[list[str]]:
    result: list[list[str]] = [[]]
    for token in _tokens(command):
        if token in SEPARATORS or set(token) <= set("&|;") and token:
            result.append([])
        elif token in {"(", ")", "{", "}"}:
            continue
        else:
            result[-1].append(token)
    return [segment for segment in result if segment]


def _strip_prefix(argv: list[str]) -> list[str]:
    """Drop VAR=value assignments and transparent wrappers in front of the real program."""
    while argv:
        head = argv[0]
        if head in KEYWORDS:
            argv = argv[1:]
        elif "=" in head and not head.startswith(("-", "/", ".")) and head.split("=", 1)[0].replace("_", "").isalnum():
            argv = argv[1:]
        elif os.path.basename(head) in WRAPPERS:
            argv = argv[1:]
            while argv and (argv[0].startswith("-") or ("=" in argv[0] and not argv[0].startswith("/"))):
                argv = argv[1:]
        elif os.path.basename(head) == "timeout":
            argv = argv[1:]
            while argv and argv[0].startswith("-"):  # options, some with a value: -k 5, -s KILL
                argv = argv[2:] if argv[0] in {"-k", "-s", "--kill-after", "--signal"} else argv[1:]
            argv = argv[1:]  # the duration
        else:
            break
    return argv


class Verdict:
    def __init__(self, segment: str, why: str):
        self.segment, self.why = segment, why


def _shim_effective(tool: str, shim_dir: Path, path: str) -> bool:
    """True when a PATH lookup of ``tool`` reaches the DevQueue shim before any real executable."""
    try:
        owned = shim_dir.resolve()
        for entry in path.split(os.pathsep):
            directory = Path(entry or os.curdir)
            candidate = directory / tool
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return directory.resolve() == owned
    except OSError:
        return False
    return False


def _entrypoint_hit(script: str, args: Sequence[str], entrypoints: Mapping[str, Sequence[str]]) -> bool:
    prefixes = entrypoints.get(os.path.basename(script))
    if prefixes is None:
        return False
    return not prefixes or bool(args and args[0] in prefixes)


def _inspect(argv: list[str], config: Mapping[str, Any], shim_dir: Path, path: str,
             entrypoints: Mapping[str, Sequence[str]], depth: int = 0) -> Verdict | None:
    argv = _strip_prefix(argv)
    if not argv or depth > 3:
        return None
    program, rest = argv[0], argv[1:]
    base = os.path.basename(program)
    text = shlex.join(argv)
    if base in MANAGED:
        return None
    if base in SHELLS:
        flag = next((i for i, a in enumerate(rest[:4]) if a.startswith("-") and not a.startswith("--") and "c" in a[1:]), None)
        if flag is not None:
            if flag + 1 < len(rest):
                return _verdict_for_text(rest[flag + 1], config, shim_dir, path, entrypoints, depth + 1)
            return None
        script = next((a for a in rest if not a.startswith("-")), None)
        if script and _entrypoint_hit(script, rest[rest.index(script) + 1:], entrypoints):
            return Verdict(text, "gate script that starts many heavy processes")
        return None
    if base == "xargs":
        index = 0
        while index < len(rest) and rest[index].startswith("-"):
            index += 2 if rest[index] in XARGS_VALUE_OPTIONS else 1
        return _inspect(rest[index:], config, shim_dir, path, entrypoints, depth + 1)
    if _entrypoint_hit(program, rest, entrypoints):
        return Verdict(text, "gate script that starts many heavy processes")
    try:
        heavy = classify(base, rest, config.get("rules", []))
    except ValueError:
        return None
    if not heavy:
        return None
    if "/" in program:
        return Verdict(text, "called by path, so the PATH shim is bypassed")
    if not _shim_effective(base, shim_dir, path):
        return Verdict(text, "no DevQueue shim is first on PATH for this tool")
    return None


def _verdict_for_text(command: str, config: Mapping[str, Any], shim_dir: Path, path: str,
                      entrypoints: Mapping[str, Sequence[str]], depth: int = 0) -> Verdict | None:
    for segment in _segments(command):
        verdict = _inspect(segment, config, shim_dir, path, entrypoints, depth)
        if verdict:
            return verdict
    return None


def evaluate(command: str, config: Mapping[str, Any] | None, env: Mapping[str, str] | None = None) -> Verdict | None:
    """Return the first heavy segment that would run outside the queue, or None to allow."""
    if not config or not config.get("enabled") or config.get("agent_hook") is False:
        return None
    if bypass_enabled(config.get("state_dir")):
        return None
    env = os.environ if env is None else env
    try:
        first = _strip_prefix(_tokens(command))
    except ValueError:
        return None
    if first and os.path.basename(first[0]) in MANAGED:
        return None
    entrypoints: dict[str, Sequence[str]] = dict(DEFAULT_ENTRYPOINTS)
    for item in config.get("entrypoints", []) or []:
        if isinstance(item, dict) and isinstance(item.get("script"), str):
            entrypoints[item["script"]] = tuple(a for a in item.get("args", []) if isinstance(a, str))
    shim_dir = Path(config.get("shim_dir") or "")
    try:
        return _verdict_for_text(command, config, shim_dir, env.get("PATH", os.defpath), entrypoints)
    except (ValueError, OSError):
        return None


def _reason(command: str, verdict: Verdict) -> str:
    suggestion = "devq run -- bash -c " + shlex.quote(command)
    return (
        f"Lệnh nặng chưa vào hàng đợi devq ({verdict.why}): {verdict.segment}. "
        f"Chạy lại bằng: {suggestion} "
        "(thêm --memory 4G --timeout 900 nếu cần). Hàng đợi chỉ cho tối đa hai tác vụ nặng mỗi lúc để các phiên khác "
        "không tranh CPU/RAM; đây là chặn có chủ đích, đừng lách bằng cách đổi cách gọi."
    )


def decide(payload: Mapping[str, Any], config: Mapping[str, Any] | None, env: Mapping[str, str] | None = None) -> dict | None:
    """The hook's JSON answer for one PreToolUse payload, or None to stay silent (allow)."""
    tool_input = payload.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str) or not command.strip():
        return None
    verdict = evaluate(command, config, env)
    if verdict is None:
        return None
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": _reason(command, verdict),
    }}


def main(stdin=None, stdout=None) -> int:
    """Entry point for ``devq agent-hook``; always exits 0 so a failure never blocks the agent."""
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    try:
        payload = json.load(stdin)
        answer = decide(payload, integration.load_auto_config())
    except Exception:  # noqa: BLE001 - fail open by design
        return 0
    if answer:
        stdout.write(json.dumps(answer, ensure_ascii=False))
        stdout.write("\n")
    return 0
