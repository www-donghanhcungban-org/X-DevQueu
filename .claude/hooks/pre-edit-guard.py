#!/usr/bin/env python3
# baseline-file: base-ai-coding
"""PreToolUse(Edit|Write|MultiEdit|NotebookEdit): chống "làm cổng xanh bằng cách nới cấu hình" và ghi bí mật.

  deny: ghi file bí mật (.env*, *.pem, *.key, secrets/, .npmrc, .pypirc, .netrc, .envrc, id_rsa*). LUÔN bật.
  ask : (TẮT mặc định; bật bằng env BASELINE_EDIT_GUARD_ASK=1) sửa file cấu hình cổng/CI/quyền (workflow, ruleset, settings/hook của harness, lint/type/coverage config);
        sửa migration ĐÃ TỒN TẠI (migration đã áp thì tạo migration mới); sửa test đã có theo hướng làm yếu
        (thêm skip/xfail/only hoặc bớt assert).
Chỉ thư viện chuẩn; lỗi payload → cho qua (fail-open). Đường dẫn được chuẩn hoá (./, .., symlink).
"""
import fnmatch
import json
import os
import re
import sys

SECRET = ["*/.env", "*/.env.*", "*.pem", "*.key", "*.p12", "*.pfx", "*/secrets/*", "*/.npmrc", "*/.pypirc",
          "*/.netrc", "*/.envrc", "*id_rsa*", "*id_ed25519*"]
GATE = [".github/workflows/*", ".github/rulesets/*", ".github/dependabot.yml", ".claude/settings*.json",
        ".claude/hooks/*", ".codex/hooks.json", "scripts/gate.sh", "scripts/check_claude_hooks.py",
        ".github/lint/requirements.txt", "ruff.toml", "pyproject.toml", "tox.ini", "setup.cfg", ".coveragerc", ".eslintrc*",
        "eslint.config.*", "tsconfig*.json", "biome.json", ".pre-commit-config.yaml", "jest.config.*",
        "vitest.config.*", "pytest.ini", "git-hooks/*"]
MIGRATION = re.compile(r"(^|/)(migrations?|db/migrate|alembic/versions)/")
TESTFILE = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)(test_[^/]*|[^/]*_test\.[a-z]+|[^/]*\.(test|spec)\.[a-z]+)$")
WEAKEN = re.compile(r"@pytest\.mark\.(skip|xfail)|\bpytest\.skip\(|@unittest\.skip|\bself\.skipTest\(|\.skip\(|\btest\.only\(|\bfit\(|\bfdescribe\(|\bxit\(|\bxdescribe\(|"
                    r"\bit\.only\(|\bdescribe\.only\(|\bt\.Skip\(|@flaky|@Ignore|#\[ignore\]")
ASSERT = re.compile(r"\bassert\w*\b|\bexpect\(|\.should\b|\bt\.(Error|Fatal)")


def decide(kind, reason):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": kind,
                                             "permissionDecisionReason": reason}}, ensure_ascii=False))
    sys.exit(0)


def rel(path, root):
    p = os.path.realpath(path if os.path.isabs(path) else os.path.join(root, path))
    r = os.path.realpath(root)
    return (os.path.relpath(p, r) if p.startswith(r + os.sep) else p).replace(os.sep, "/")


def changes(ti, abs_path):
    """Cặp (cũ, mới) của mọi kiểu sửa: Edit (old/new_string), MultiEdit (edits[]), Write (cả file)."""
    if isinstance(ti.get("edits"), list):
        return [(str(e.get("old_string") or ""), str(e.get("new_string") or "")) for e in ti["edits"] if isinstance(e, dict)]
    if "old_string" in ti or "new_string" in ti:
        return [(str(ti.get("old_string") or ""), str(ti.get("new_string") or ""))]
    if "content" in ti:
        try:
            with open(abs_path, encoding="utf-8", errors="replace") as original:
                return [(original.read(), str(ti.get("content") or ""))]
        except OSError:
            return []
    return []


def main():
    try:
        data = json.load(sys.stdin)
        ti = data.get("tool_input") or {}
        path = ti.get("file_path") or ti.get("notebook_path") or ""
    except Exception:  # noqa: BLE001 -- fail-open có chủ đích: payload lạ không được chặn agent
        return
    if not isinstance(path, str) or not path:
        return
    root = os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or os.getcwd()
    r = rel(path, root)
    full = "/" + r.lstrip("/")
    is_sample = re.search(r"\.(example|sample|template|dist)$", r) is not None
    if not is_sample and any(fnmatch.fnmatch(full, pat) or fnmatch.fnmatch(r, pat) for pat in SECRET):
        decide("deny", "File bí mật: không ghi key/token/mật khẩu bằng công cụ sửa file. Dùng biến môi trường hoặc kho bí mật.")
    if os.environ.get("BASELINE_EDIT_GUARD_ASK") != "1":
        return
    if any(fnmatch.fnmatch(r, pat) or fnmatch.fnmatch(os.path.basename(r), pat) for pat in GATE):
        decide("ask", f"{r} là cấu hình cổng/CI/quyền/hook. Đừng nới cấu hình để làm cổng xanh — nêu lý do trong commit/PR.")
    abs_path = os.path.join(root, r)
    if not os.path.isfile(abs_path):
        return
    if MIGRATION.search(r):
        decide("ask", f"{r} là migration đã tồn tại. Migration đã áp không được sửa — hãy tạo migration mới.")
    if TESTFILE.search(r):
        for old, new in changes(ti, abs_path):
            if len(WEAKEN.findall(new)) > len(WEAKEN.findall(old)):
                decide("ask", f"Sửa {r} thêm skip/xfail/only. Không làm yếu bài kiểm để cổng xanh — sửa nguyên nhân gốc.")
            if len(ASSERT.findall(old)) > len(ASSERT.findall(new)):
                decide("ask", f"Sửa {r} làm giảm số assertion. Giải thích vì sao bài kiểm vẫn đủ mạnh.")


if __name__ == "__main__":
    main()
