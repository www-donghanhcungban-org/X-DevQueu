#!/usr/bin/env bash
# baseline-file: base-ai-coding
# Cổng chất lượng — MỘT nguồn cho cả cục bộ và CI (.github/workflows/ci.yml gọi đúng lệnh này).
# Dùng: bash scripts/gate.sh [shell|config|lint|test|all] (mặc định all). Exit ≠ 0 nếu có phần đỏ.
# Dự án cài Baseline: thêm lệnh test/lint của dự án vào hàm project_checks bên dưới.
set -uo pipefail
CDPATH='' cd -- "$(dirname "$0")/.." || exit 1
fail=0
step() { echo "── $*"; }
bad() { echo "✗ $*" >&2; fail=1; }

# Chỉ file của Baseline: script riêng của dự án đích (scripts/*.py, *.sh khác) kiểm trong project_checks.
# File của Baseline mang dòng đánh dấu BASELINE_MARK; file trùng tên của dự án đích (vd. scripts/install.sh,
# tests/test_install.py riêng) không có dòng này nên được bỏ qua.
BASELINE_MARK="baseline-file: base-ai-coding"
is_baseline() { [ -f "$1" ] && grep -qxF "# $BASELINE_MARK" "$1"; }  # đúng nguyên dòng, không phải chuỗi con
BASELINE_SH=(.claude/hooks/*.sh scripts/gate.sh scripts/install.sh git-hooks/*)
BASELINE_PY=(.claude/hooks/*.py scripts/check_claude_hooks.py scripts/token_usage.py)
# Test của Baseline (không chép sang dự án đích; tests/ của dự án đích chạy trong project_checks).
BASELINE_TESTS=(tests/test_guard.py tests/test_edit_guard.py tests/test_commit_msg.py tests/test_install.py tests/test_agent_hooks.py tests/test_codex_adapter.py tests/test_token_usage.py)
# Fail-closed: mặc định luật CHẶT (mọi file Baseline có dòng đánh dấu). Chỉ dự án đích mới
# được nới, và chỉ khi có file .baseline-installed do install.sh ghi — xoá dòng đánh dấu không tắt được kiểm.
BASELINE_SOURCE=1
if [ -f .baseline-installed ] && ! is_baseline scripts/install.sh; then BASELINE_SOURCE=0; fi

mark_checks() {
  step "mark: file Baseline mang dòng đánh dấu (file trùng tên của dự án được bỏ qua — có báo)"
  local f
  for f in "${BASELINE_SH[@]}" "${BASELINE_PY[@]}" "${BASELINE_TESTS[@]}"; do
    [ -f "$f" ] || continue
    is_baseline "$f" && continue
    if [ "$BASELINE_SOURCE" = 1 ]; then bad "file Baseline thiếu dòng '# $BASELINE_MARK': $f (dự án đích? chạy lại scripts/install.sh để tạo .baseline-installed)"
    else echo "⚠ bỏ qua $f: không có dòng đánh dấu (coi là file của dự án)"; fi
  done
}

shell_checks() {
  step "shell: bash -n cho hook, script, git hook của Baseline"
  for f in "${BASELINE_SH[@]}"; do
    is_baseline "$f" || continue
    bash -n "$f" || bad "cú pháp bash: $f"
  done
  for f in "${BASELINE_SH[@]}" "${BASELINE_PY[@]}"; do
    is_baseline "$f" && [ ! -x "$f" ] && bad "thiếu quyền chạy (chmod +x): $f"
  done
}

config_checks() {
  mark_checks
  step "config: JSON hợp lệ, giới hạn kích thước"
  local hook_args=()
  if [ "$BASELINE_SOURCE" = 1 ]; then hook_args+=(--strict); fi
  if is_baseline scripts/check_claude_hooks.py; then
    python3 scripts/check_claude_hooks.py . "${hook_args[@]}" || bad "cấu hình hook Claude/Codex"
  else
    bad "thiếu trình kiểm tra Baseline scripts/check_claude_hooks.py"
  fi
  for f in .github/rulesets/*.json; do
    [ -f "$f" ] || continue
    python3 -c "import json,sys; json.load(open(sys.argv[1], encoding='utf-8'))" "$f" || bad "JSON lỗi: $f"
  done
  [ -f AGENTS.md ] && [ "$(wc -l < AGENTS.md)" -le 200 ] || bad "AGENTS.md thiếu hoặc quá 200 dòng"
  if [ -f PROGRESS.md ]; then
    [ "$(wc -c < PROGRESS.md)" -le 8192 ] || bad "PROGRESS.md > 8 KB"
  fi
  step "config: tệp được nhắc trong AGENTS.md/CLAUDE.md phải tồn tại"
  python3 - <<'PYREF' || bad "hướng dẫn hoặc tham chiếu không hợp lệ"
from pathlib import Path
import re
import sys

prefix = r"(?:docs|scripts|\.claude|\.codex|\.github)/"
references = re.compile(r"`(" + prefix + r"[^\s`*<]+)`|\]\((" + prefix + r"[^)#\s]+)(?:#[^)]*)?\)")
ok = True
for name in ("AGENTS.md", "CLAUDE.md"):
    try:
        content = Path(name).read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        print(error, file=sys.stderr)
        ok = False
        continue
    for code, link in references.findall(content):
        path = re.sub(r":\d+$", "", code) if code else link
        if not Path(path).exists():
            print(f"tham chiếu chết: {path}", file=sys.stderr)
            ok = False
raise SystemExit(0 if ok else 1)
PYREF
}

test_checks() {
  step "test: unittest của Baseline (guard, Git hooks, installer và cấu hình)"
  local mods=() t
  for t in "${BASELINE_TESTS[@]}"; do
    if is_baseline "$t"; then mods+=("$t")
    elif [ "$BASELINE_SOURCE" = 1 ]; then bad "thiếu test Baseline hoặc dòng đánh dấu: $t"
    fi
  done
  if [ ${#mods[@]} -gt 0 ]; then
    python3 -m unittest "${mods[@]}" || bad "unittest đỏ"
  else
    echo "(không có test của Baseline — test của dự án chạy trong project_checks)"
  fi
}

lint_checks() {
  step "lint: ruff (luật mặc định) cho Python của Baseline"
  # Chỉ file của Baseline; Python của dự án đích lint trong project_checks theo cấu hình riêng.
  local targets=() t
  for t in "${BASELINE_PY[@]}" "${BASELINE_TESTS[@]}"; do
    is_baseline "$t" && targets+=("$t")
  done
  [ ${#targets[@]} -gt 0 ] || { echo "(không có file Python của Baseline)"; return; }
  if command -v ruff >/dev/null 2>&1; then
    ruff check --isolated --output-format concise "${targets[@]}" || bad "ruff đỏ"
  elif [ -n "${CI:-}" ]; then
    bad "CI thiếu ruff (job lint phải chạy: pip install -r .github/lint/requirements.txt)"
  else
    echo "⚠ bỏ qua lint cục bộ: chưa cài ruff (pip install -r .github/lint/requirements.txt) — CI vẫn chạy"
  fi
}

project_checks() {
  # Lệnh kiểm của DevQueue: unit test và test tiến trình (cùng lệnh với .github/workflows/tests.yml).
  python3 -m unittest discover -s tests
}

run_project_checks() {
  [ "$BASELINE_SOURCE" = 0 ] || return 0
  local result
  (set -e; project_checks)
  result=$?
  if [ "$result" -ne 0 ]; then bad "project_checks thất bại (mã thoát $result)"; fi
}

case "${1:-all}" in
  shell) shell_checks ;;
  config) config_checks ;;
  lint) lint_checks ;;
  test) test_checks; run_project_checks ;;
  all) shell_checks; config_checks; lint_checks; test_checks; run_project_checks ;;
  *) echo "dùng: gate.sh [shell|config|lint|test|all]" >&2; exit 2 ;;
esac
[ "$fail" = 0 ] && echo "✓ gate xanh" || echo "✗ gate đỏ" >&2
exit "$fail"
