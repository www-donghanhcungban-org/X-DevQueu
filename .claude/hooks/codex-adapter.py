#!/usr/bin/env python3
# baseline-file: base-ai-coding
"""PreToolUse của Codex (`.codex/hooks.json`) → chạy đúng các guard của Claude Code, trả quyết định theo giao thức Codex.

  Bash          → pre-bash-guard.py (lệnh ở `tool_input.command`); lệnh chứa thân patch (`apply_patch <<'EOF'`) thì
                  xét thêm từng file như apply_patch, đường file tính theo `cd <đường> &&` đứng trước nếu có (Codex áp
                  patch ở đó); tiền tố khác `cd` đơn giản (biến, glob, nối lệnh) → chặn vì không biết thư mục thật
  apply_patch   → pre-edit-guard.py cho TỪNG file trong thân patch (`*** Add/Update/Delete File:`, `*** Move to:`,
                  header được thụt lề như Codex chấp nhận); một file bị chặn là chặn cả lời gọi. Mỗi file nhận đúng
                  dòng `-`/`+` của mình (`old_string`/`new_string`), không phải cả thân patch
  mcp__*        → pre-mcp-guard.py
Payload Codex (đọc learn.chatgpt.com/docs/hooks 2026-11-30): `tool_name`, `tool_input`, `cwd`. Chặn bằng
`hookSpecificOutput.permissionDecision: "deny"`; Codex chưa hỗ trợ `ask` nên `ask` của guard đổi thành `deny`.
Codex không có `CLAUDE_PROJECT_DIR`: gốc dự án = `git rev-parse --show-toplevel` từ `cwd`. Payload lạ, guard thiếu hoặc
guard lỗi → không in gì (fail-open, như hook phía Claude). Chỉ thư viện chuẩn; luôn exit 0. Ý tưởng từ X-Templates
(`xt_adapter.py`, ADR-0064). Giới hạn: `write_stdin` vào phiên TTY không phát PreToolUse — guard không thấy.
"""
import json
import os
import re
import shlex
import subprocess
import sys

HOOKS = os.path.dirname(os.path.abspath(__file__))
HEADER = re.compile(r"\*\*\* (Add File|Update File|Delete File|Move to): (.+?)\s*")
CD_PREFIX = re.compile(r"cd\s+(.+?)\s*&&")
APPLY = re.compile(r"\bapply_?patch\b")  # Codex nhận cả `applypatch`
UNRESOLVABLE = re.compile(r"[$`~*?;&|()<>\\\n]")  # biến, glob, nối lệnh: không biết thư mục thật


def project_root(cwd):
    try:
        r = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                           timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return cwd
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else cwd


def patch_files(patch):
    """[(đường, dòng cũ, dòng mới)] theo từng file; header nhận cả khi thụt lề (Codex `trim()` trước khi so)."""
    files, cur = [], None
    for raw in patch.replace("\r\n", "\n").split("\n"):
        m = HEADER.fullmatch(raw.strip())
        if m:
            if m.group(1) == "Move to" and cur is not None:  # đổi tên: đích nhận cùng nội dung với nguồn
                cur = [m.group(2), cur[1], cur[2]]
            else:
                cur = [m.group(2), [], []]
            files.append(cur)
        elif cur is not None and raw[:1] in ("-", "+"):
            cur[1 if raw[0] == "-" else 2].append(raw[1:])
    return [(p, "\n".join(old), "\n".join(new)) for p, old, new in files]


def run_guard(script, payload, root):
    """Lý do chặn (chuỗi) hoặc "" nếu guard cho qua/không chạy được."""
    path = os.path.join(HOOKS, script)
    if not os.path.isfile(path):
        return ""
    try:
        p = subprocess.run([sys.executable, "-I", "-B", path], input=json.dumps(payload), capture_output=True,
                           text=True, timeout=20, check=False, env=dict(os.environ, CLAUDE_PROJECT_DIR=root))
    except (OSError, subprocess.SubprocessError):
        return ""
    if p.returncode == 2:  # pre-bash-guard: exit 2 + lý do ở stderr
        return p.stderr.strip() or f"{script} chặn"
    try:
        out = json.loads(p.stdout)["hookSpecificOutput"]
    except (ValueError, KeyError, TypeError):
        return ""
    if isinstance(out, dict) and out.get("permissionDecision") in ("deny", "ask"):
        return str(out.get("permissionDecisionReason") or f"{script} chặn")
    return ""


def patch_base(cmd, cwd):
    """(thư mục gốc để áp đường file của patch, lý do chặn). Codex áp `cd <dir> && apply_patch <<EOF` theo `cwd/<dir>`;
    chỉ nhận tiền tố rỗng hoặc đúng một `cd <đường> &&` đơn giản — tiền tố khác không phân tích chắc được → chặn."""
    m = APPLY.search(cmd)
    prefix = cmd[:m.start()].strip() if m else ""
    if not prefix:
        return cwd, ""
    cd = CD_PREFIX.fullmatch(prefix)
    if cd and not UNRESOLVABLE.search(cd.group(1)):
        try:
            parts = shlex.split(cd.group(1))
        except ValueError:
            parts = []
        if len(parts) == 1:
            return os.path.join(cwd, parts[0]), ""
    return cwd, ("apply_patch qua Bash có tiền tố không phân tích chắc được (chỉ nhận `cd <đường> &&`): "
                 "dùng công cụ apply_patch trực tiếp để guard xét được từng file")


def check_patch(patch, cwd, root):
    for rel, old, new in patch_files(patch):
        ti = {"file_path": os.path.join(cwd, rel), "old_string": old, "new_string": new}
        why = run_guard("pre-edit-guard.py", {"tool_input": ti, "cwd": root}, root)
        if why:
            return why
    return ""


def decide(data):
    tool = str(data.get("tool_name") or "")
    ti = data.get("tool_input")
    ti = ti if isinstance(ti, dict) else {}
    cmd = ti.get("command")
    cwd = str(data.get("cwd") or os.getcwd())
    root = project_root(cwd)
    if tool == "Bash":
        why = run_guard("pre-bash-guard.py", {"tool_input": {"command": cmd}}, root)
        # xét patch khi gọi apply_patch hoặc có khung patch (bắt cả tên lệnh che bằng nháy `ap""ply_patch`);
        # header lẻ trong echo/commit message không có khung → không chặn nhầm
        if why or not (isinstance(cmd, str) and "*** " in cmd and (APPLY.search(cmd) or "*** Begin Patch" in cmd)):
            return why
        base, why = patch_base(cmd, cwd)
        return why or check_patch(cmd, base, root)
    if tool == "apply_patch":
        return check_patch(cmd, cwd, root) if isinstance(cmd, str) else ""
    if tool.startswith("mcp__"):
        return run_guard("pre-mcp-guard.py", {"tool_name": tool, "tool_input": ti}, root)
    return ""


def main():
    try:
        data = json.load(sys.stdin)
        why = decide(data) if isinstance(data, dict) else ""
    except Exception:  # noqa: BLE001 — fail-open có chủ đích, như hook phía Claude
        return
    if why:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": why}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
