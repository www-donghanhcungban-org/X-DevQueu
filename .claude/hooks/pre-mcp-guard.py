#!/usr/bin/env python3
# baseline-file: base-ai-coding
"""PreToolUse(mcp__.*[Mm]erge.*): giữ luật merge của AGENTS.md §2/§4 khi agent đi qua tool MCP thay vì `gh`.

  deny: tool bật auto-merge (tên có `enable` và `auto_merge`/`automerge`, mọi server) — không bao giờ bật auto-merge.
  deny: tool merge PR/MR (tên có `merge_pull_request`, `merge_merge_request` hoặc `merge_pr`) không ghim head:
        thiếu `expectedHeadSha` dạng SHA hex 40/64 — khoá duy nhất server GitHub MCP chính thức đọc để ghim head.
Chỉ nhận diện các tên trên (không phải mọi server MCP có thể có). Tool tắt auto-merge và tool khác: cho qua. Payload rác → cho qua (pre-bash-guard + CI + ruleset là lớp còn lại).
Chỉ thư viện chuẩn; luôn exit 0. Lấy từ X-Templates (pre-mcp-guard, ADR-0036).
"""
import json
import re
import sys

SHA = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?")
MERGE = re.compile(r"merge_(pull_request|merge_request|pr)\b")


def decide(tool, inp):
    name = tool.lower()
    if "enable" in name and ("auto_merge" in name or "automerge" in name):
        return "không bật auto-merge (AGENTS.md §2); merge ghim head sau khi CI xanh"
    if MERGE.search(name):
        head = inp.get("expectedHeadSha") if isinstance(inp, dict) else None
        if not (isinstance(head, str) and SHA.fullmatch(head)):
            return ("merge PR phải ghim head (AGENTS.md §4): truyền `expectedHeadSha` = SHA head đã CI xanh, "
                    "hoặc dùng `gh pr merge <N> --squash --match-head-commit <SHA>`")
    return ""


def main():
    try:
        d = json.load(sys.stdin)
        why = decide(str(d.get("tool_name") or ""), d.get("tool_input"))
    except Exception:  # noqa: BLE001 — fail-open có chủ đích: lớp chặn cuối là ruleset + CI
        return
    if why:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": why}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
