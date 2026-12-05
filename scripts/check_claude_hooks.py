#!/usr/bin/env python3
# baseline-file: base-ai-coding
"""Đối chiếu đăng ký hook Claude và Codex mà không thực thi lệnh trong cấu hình."""

import argparse
import json
import shlex
import sys
from pathlib import Path

HOOKS = (
    ("PreToolUse", "Bash", "pre-bash-guard.py", ("python3", "-I", "-B")),
    ("PreToolUse", "Edit|Write|MultiEdit|NotebookEdit", "pre-edit-guard.py", ("python3", "-I", "-B")),
    ("PreToolUse", "mcp__.*[Mm]erge.*", "pre-mcp-guard.py", ("python3", "-I", "-B")),
)


CODEX_CONFIG = Path(".codex/hooks.json")
CODEX_ADAPTER = Path(".claude/hooks/codex-adapter.py")
CODEX_MATCHER = "^(Bash|apply_patch|mcp__.*[Mm]erge.*)$"
CODEX_COMMAND = (
    'f="$(git rev-parse --show-toplevel 2>/dev/null)/.claude/hooks/codex-adapter.py"; '
    '[ -f "$f" ] && python3 -I -B "$f"; exit 0'
)


def planned_path(root, relative, plan_source):
    target = root / relative
    if plan_source and not target.exists() and not target.is_symlink():
        return plan_source / relative
    return target


def codex_registration(config):
    groups = config.get("hooks", {}).get("PreToolUse", [])
    for group in groups:
        if group.get("matcher") == CODEX_MATCHER:
            for hook in group.get("hooks", []):
                if hook.get("type") == "command" and hook.get("command") == CODEX_COMMAND:
                    return True
    return False


def check_codex(args):
    path = planned_path(args.root, CODEX_CONFIG, args.plan_source)
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
        registered = codex_registration(config)
    except FileNotFoundError:
        print("✗ thiếu cấu hình Codex: .codex/hooks.json", file=sys.stderr)
        return 1
    except (OSError, ValueError, AttributeError, TypeError):
        print("✗ JSON lỗi hoặc sai cấu trúc: .codex/hooks.json", file=sys.stderr)
        return 1
    adapter = planned_path(args.root, CODEX_ADAPTER, args.plan_source)
    if not registered or not adapter.is_file():
        marker = "✗" if args.strict else "⚠"
        print(f"{marker} Thiếu đăng ký PreToolUse hoặc adapter Codex. Xem docs/cai-dat.md.", file=sys.stderr)
        return int(args.strict)
    print("✓ Cấu hình có guard Codex")
    return 0


def registered(groups, matcher, script, launcher):
    if not isinstance(groups, list):
        return False
    expected = set(matcher.split("|")) if matcher else {"*"}
    path = f".claude/hooks/{script}"
    roots = ("${CLAUDE_PROJECT_DIR}", "$CLAUDE_PROJECT_DIR")
    paths = tuple(spelling for root in roots for spelling in
                  (f'"{root}/{path}"', f'"{root}"/{path}', f'"{root}""/{path}"'))
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
            continue
        actual = group.get("matcher", "")
        if actual == "":
            actual = "*"
        if not isinstance(actual, str) or set(actual.split("|")) != expected:
            continue
        for hook in group["hooks"]:
            if not isinstance(hook, dict) or hook.get("type") != "command":
                continue
            command = hook.get("command")
            if not isinstance(command, str) or "\n" in command or "\r" in command:
                continue
            try:
                tokens = shlex.split(command, posix=False)
                words = shlex.split(command)
            except ValueError:
                continue
            # Biến thư mục cần được mở rộng trong nháy kép để hỗ trợ đường dẫn có khoảng trắng.
            raw_path = "".join(tokens[len(launcher):])
            if raw_path in paths and len(words) == len(launcher) + 1 and tuple(words[:-1]) == launcher:
                return True
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--plan-source", type=Path)
    args = parser.parse_args()
    settings = planned_path(args.root, ".claude/settings.json", args.plan_source)
    try:
        config = json.loads(settings.read_text(encoding="utf-8"))
    except FileNotFoundError:
        config = {}
    except (OSError, ValueError):
        print("✗ Không đọc được JSON hợp lệ tại .claude/settings.json", file=sys.stderr)
        return 1
    if not isinstance(config, dict):
        print("✗ .claude/settings.json phải là một đối tượng JSON", file=sys.stderr)
        return 1

    hooks = config.get("hooks")
    hooks = hooks if isinstance(hooks, dict) else {}
    issues = []
    for event, matcher, script, launcher in HOOKS:
        relative = Path(".claude/hooks") / script
        target = args.root / relative
        label = f"{event} [{matcher or '*'}] {relative.as_posix()}"
        if not registered(hooks.get(event), matcher, script, launcher):
            issues.append(f"{label}: cần đối chiếu đăng ký trong .claude/settings.json")
        if not target.is_file():
            if args.plan_source and not target.exists() and not target.is_symlink() and (args.plan_source / relative).is_file():
                print(f"  sẽ chép: {relative.as_posix()}")
            else:
                issues.append(f"{label}: thiếu script")
    for issue in issues:
        print(f"{'✗' if args.strict else '⚠'} {issue}. Xem docs/cai-dat.md.", file=sys.stderr)
    if not issues:
        print(f"✓ Cấu hình đủ {len(HOOKS)} đăng ký hook Claude Code")
    codex_status = check_codex(args)
    return int(codex_status or (args.strict and bool(issues)))


if __name__ == "__main__":
    sys.exit(main())
