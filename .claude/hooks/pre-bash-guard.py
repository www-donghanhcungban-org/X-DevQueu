#!/usr/bin/env python3
# baseline-file: base-ai-coding
"""PreToolUse(Bash): chặn hành động không đảo ngược. Chỉ dùng thư viện chuẩn. Fail-open khi payload lỗi.

Exit 2 + stderr = chặn và báo lý do cho agent. Bị chặn là kết luận: không thử lệnh khác cho cùng hiệu ứng.
Đây là lớp chặn theo mẫu chuỗi, không phải sandbox; hàng rào chính vẫn là permissions.deny và ruleset GitHub.

Trước khi so khớp, nối dòng kết thúc bằng dấu gạch ngược. Chữ chỉ được bỏ khi CẢ lệnh là MỘT lệnh đơn ghi thông
điệp (`git commit|tag`, `gh pr|issue|release create|edit|comment|review`), không nối/chuyển hướng/chạy lệnh khác
(`;`, `&`, `|`, `>`, `<(`, `$(`, backtick, eval, `sh -c`…). Khi đó bỏ: giá trị trong nháy sau -m/--message/--body/
--title…, và thân heredoc của `git commit -F -`/`gh … --body-file -` nếu heredoc là phần cuối và thân không bị thay
thế lệnh. Mọi trường hợp khác kiểm NGUYÊN VĂN (chặn nhầm còn hơn lọt) — ghi file có chữ lệnh cấm thì dùng công cụ Write.
Riêng luật đọc/chép bí mật bỏ qua token chỉ nêu tên file (PATTERN của grep/rg, giá trị --exclude/--include/--glob).
"""
import json
import os
import re
import shlex
import sys

_Q = r"""(?:"(?:[^"\\]|\\.)*"|'[^']*')"""
_MSG = re.compile(r"""(\s(?:-m|-t|-b|--message|--body|--title|--notes|--subject)(?:\s+|=))""" + _Q)
# Thân heredoc: <<EOF … EOF, <<'EOF', <<-EOF. group(1)=nháy quanh dấu kết thúc.
_HEREDOC = re.compile(r"""<<-?\s*(['"]?)(\w+)\1[^\n]*\n.*?\n\s*\2\s*(?:\n|$)""", re.DOTALL)
_HEREDOC_SAFE = re.compile(r"""^\s*(git\s+(commit|tag)\b.*\s-F\s*-|gh\s+\S+\s+\S+.*--body-file\s+-)""")
_RUNS = re.compile(r"""\||\$\(|`|\beval\b|\b(exec|source|xargs|watch|env|nohup|timeout|ssh)\b|\b\w*sh\s+-\w*c""")
_SUBST = re.compile(r"\$\(|`")
# Lệnh được phép bỏ chữ: chỉ lệnh ghi thông điệp commit/tag/PR/issue/release.
_MSG_CMD = re.compile(r"""^\s*(git\s+(commit|tag)|gh\s+(pr|issue|release)\s+(create|edit|comment|review))\b""")
# Nối lệnh, chuyển hướng, process substitution, xuống dòng: có thì không bỏ chữ.
_CHAIN = re.compile(r"""[;&\n>]|<\(""")

# Đường dẫn file bí mật (mẫu .env.example/.sample/.template/.dist được phép).
_SECRET = (r"""(\.env(\.(?!example\b|sample\b|template\b|dist\b)[\w-]+)?|[\w.-]*\.pem|[\w.-]*\.key|"""
           r"""id_rsa|id_ed25519|\.netrc|\.npmrc|\.pypirc)""")

# Trong một đoạn lệnh (không vượt ; & |).
_S = r"[^;&|\n]*"
RULES = [
    (rf"\bgit\s+push\b{_S}(\s--force\b|\s-[a-zA-Z]*f[a-zA-Z]*\b|--force-with-lease|--mirror|--delete\b|\s-d\b|\s:[\w/.-]|\s\+[\w/.:-])",
     "force-push/xoá nhánh từ xa bị cấm (kể cả refspec `+nhánh` và `:nhánh`)"),
    (rf"\bgit\s+push\b{_S}(\s|:)(refs/heads/)?(main|master)(\s|$)", "không đẩy thẳng main/master — mở PR từ nhánh khác"),
    (rf"\bgit\s+(commit|push|merge|rebase|am|cherry-pick)\b{_S}--no-verify", "không bỏ qua hook (--no-verify)"),
    (rf"\bgit\s+commit\b{_S}\s-[a-zA-Z]*n[a-zA-Z]*\b", "không bỏ qua hook (`git commit -n` = --no-verify)"),
    (rf"\bgit\b{_S}\s-c\s+core\.hooks[Pp]ath\b", "không vô hiệu git hook bằng `-c core.hooksPath`"),
    (rf"\bgit\s+reset\b{_S}--hard\b", "`git reset --hard` xoá thay đổi chưa commit — `git stash` trước hoặc hỏi người"),
    (rf"\bgit\s+clean\b{_S}\s-[a-zA-Z]*f", "`git clean -f` xoá vĩnh viễn file chưa theo dõi — hỏi người"),
    (rf"\bgh\s+pr\s+merge\b{_S}--auto\b", "không bật auto-merge; merge ghim head sau khi CI xanh"),
    (rf"\bgh\s+pr\s+merge\b(?!{_S}--match-head-commit)(?!{_S}--disable-auto)", "gh pr merge phải kèm --match-head-commit <SHA> (merge ghim head)"),
    (rf"\bgh\s+pr\s+merge\b{_S}--admin\b", "không merge bằng quyền admin để vượt cổng"),
    (r"\bsudo\b", "không dùng sudo"),
    (r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f?[a-zA-Z]*\s+(/|~|\$HOME)(\s|/?\*|$)", "không xoá đệ quy gốc/home"),
    (rf"\bmkfs\b|\bdd\s+{_S}of=/dev/", "lệnh phá huỷ thiết bị"),
    (rf"\b(curl|wget)\b{_S}\|\s*(sudo\s+)?(ba|z|da)?sh\b|\b(curl|wget)\b{_S}\|\s*(python[\d.]*|node|perl|ruby)\b",
     "không pipe nội dung mạng vào trình thông dịch"),
    ((r"""\b(cat|less|more|head|tail|bat|base64|xxd|od|hexdump|strings|scp|source|grep|rg|egrep|fgrep|awk|gawk|sed|cut|"""
      r"""sort|uniq|nl|tac|rev|diff|cmp|python[\d.]*|node|perl|ruby|jq|yq|curl|wget|nc|tar|zip|gzip|openssl|gpg)\b"""
      r"""[^;&|\n]*(^|[\s/'"=@<])"""
      + _SECRET + r"""(['"`);&|<>]|\s|$)"""),
     "không đọc/chép file bí mật qua shell (permissions.deny đã cấm Read)"),
    # cp/mv/rsync/ln: chặn khi file bí mật là NGUỒN (còn đối số theo sau); `cp .env.example .env` vẫn được.
    ((r"""\b(cp|mv|rsync|ln|install)\b[^;&|\n]*(^|[\s/'"=])""" + _SECRET + r"""['"]?\s+\S"""),
     "không chép/di chuyển file bí mật qua shell"),
]


def _heredoc(m: re.Match) -> str:
    line_start = m.string.rfind("\n", 0, m.start()) + 1
    line_end = m.string.find("\n", m.start())
    line = m.string[line_start:line_end if line_end != -1 else len(m.string)]
    expands = m.group(1) == "" and _SUBST.search(m.group(0))  # <<EOF không nháy: $(…) trong thân vẫn chạy
    if _HEREDOC_SAFE.search(line) and "|" not in line and not expands:
        return "<<HEREDOC\n"
    return m.group(0)


def strip_text(cmd: str) -> str:
    """Bỏ chữ CHỈ khi cả lệnh là MỘT lệnh đơn ghi thông điệp; mọi trường hợp khác trả nguyên văn."""
    joined = cmd.replace("\\\n", " ")  # nối dòng xuống bằng `\`
    body_free = _HEREDOC.sub(_heredoc, joined).rstrip()
    if body_free.endswith("<<HEREDOC"):
        body_free = body_free[: -len("<<HEREDOC")]  # heredoc an toàn phải là phần cuối, sau nó không còn lệnh
    elif "<<HEREDOC" in body_free:
        return joined
    if not _MSG_CMD.match(body_free):
        return joined
    # Chuỗi trong nháy không có $(…)/backtick là chữ thuần; phần còn lại không được nối/chuyển/chạy lệnh khác.
    outside = re.sub(_Q, lambda q: q.group(0) if _SUBST.search(q.group(0)) else '""', body_free)
    if _CHAIN.search(outside) or _RUNS.search(outside):
        return joined
    return _MSG.sub(lambda m: m.group(1) + '""', body_free)


# Luật bí mật (2 luật cuối) được so trên bản đã bỏ các token CHỈ NÊU TÊN file, không đọc nó:
# giá trị LOẠI TRỪ (--exclude/--exclude-dir; glob `!x` của rg) và PATTERN đầu tiên của grep/rg.
# Chỉ áp cho lệnh đã biết ngữ nghĩa; --include/--glob dương CHỌN file để đọc nên KHÔNG bỏ.
# Nghi ngờ thì giữ nguyên văn (chặn nhầm còn hơn lọt).
_GREP = {"grep", "egrep", "fgrep", "rg"}
_EXCL_CMDS = _GREP | {"tar", "bsdtar", "gtar", "rsync"}
_EXCL_OPTS = ("--exclude", "--exclude-dir")
# Có -e/-f (kể cả gộp: -ie, -eKEY, -fFILE) hoặc --regexp/--file (kể cả viết tắt --reg, --fil) → PATTERN không ở vị trí.
_PAT_GIVEN = re.compile(r"^(-[A-Za-z0-9]*[ef]|--(r|re|reg|rege|regex|regexp|f|fi|fil|file)(=|$))")
# Tuỳ chọn ngắn CÓ đối số tách rời — riêng từng công cụ (GNU grep: -T là cờ, không nhận đối số).
_ARG_OPTS = {
    "grep": {"-A", "-B", "-C", "-D", "-d", "-m", "--context", "--max-count", "--binary-files", "--devices",
             "--directories", "--label", "--exclude", "--exclude-dir", "--include", "--exclude-from"},
    "rg": {"-A", "-B", "-C", "-E", "-g", "-j", "-M", "-m", "-r", "-t", "-T", "--context", "--max-count", "--type",
           "--type-not", "--glob", "--iglob", "--encoding", "--replace", "--threads", "--max-columns"},
}
_SEG = re.compile(r"""([;&|\n]+)""")
_NO_NAMES = re.compile(r"""[\\$`{}()<>]""")  # có chuyển hướng/mở rộng → không đoán token
# Biến môi trường đổi tuỳ chọn của grep/rg từ ngoài dòng lệnh (vd. file cấu hình có --regexp) → không đoán PATTERN.
_OPT_ENV = re.compile(r"""\b(RIPGREP_CONFIG_PATH|GREP_OPTIONS)\b""")
_QUOTED_SEP = re.compile(r"""(?:"(?:[^"\\]|\\.)*"|'[^']*')""")


def _names_only(seg: str) -> str:
    try:
        toks = shlex.split(seg)
    except ValueError:
        return seg  # nháy lệch: giữ nguyên văn
    cmd = os.path.basename(toks[0]) if toks else ""
    if cmd not in _EXCL_CMDS:
        return seg
    kind = "rg" if cmd == "rg" else "grep"
    out, i = [], 0
    pattern_done = cmd not in _GREP or any(_PAT_GIVEN.match(t) for t in toks[1:])
    while i < len(toks):
        t = toks[i]
        if t.startswith(tuple(o + "=" for o in _EXCL_OPTS)) or (
                cmd == "rg" and re.match(r"^--(i?glob)=!", t)):
            i += 1
            continue
        if (t in _EXCL_OPTS or (cmd == "rg" and t in {"-g", "--glob", "--iglob"})) and i + 1 < len(toks) and (
                t in _EXCL_OPTS or toks[i + 1].startswith("!")):
            i += 2
            continue
        if not pattern_done and i > 0:
            if t == "--":
                out.append(t)
                if i + 1 < len(toks):
                    out.append("PATTERN")
                    i += 1
                pattern_done = True
                i += 1
                continue
            if t in _ARG_OPTS[kind]:
                out += toks[i:i + 2]
                i += 2
                continue
            if not t.startswith("-"):
                out.append("PATTERN")
                pattern_done = True
                i += 1
                continue
        out.append(t)
        i += 1
    return f" {shlex.join(out)} "  # giữ ranh giới token với | ; & kế bên


def names_only(code: str) -> str:
    # `\`, mở rộng của shell ($, {…}, backtick, (…)), mọi chuyển hướng `<`/`>`, hoặc dấu tách nằm trong nháy
    # làm phép tách/đoán token sai → giữ nguyên văn.
    if _NO_NAMES.search(code) or _OPT_ENV.search(code) or any(_SEG.search(q.group(0)) for q in _QUOTED_SEP.finditer(code)):
        return code
    parts = _SEG.split(code)
    return "".join(p if _SEG.fullmatch(p) else _names_only(p) for p in parts)


def check(cmd: str):
    code = strip_text(cmd)
    # Luật bí mật so trên 2 bản: nguyên văn, và bản thay chuỗi nháy bằng Q + bỏ `>&`/`<&`/`&>` (không cắt đoạn).
    secret_codes = (names_only(code), re.sub(r">&|<&|&>", " ", names_only(_QUOTED_SEP.sub("Q", code))))
    for n, (pattern, reason) in enumerate(RULES):
        targets = secret_codes if n >= len(RULES) - 2 else (code,)
        if any(re.search(pattern, t) for t in targets):
            return reason
    return None


def main() -> int:
    try:
        cmd = json.load(sys.stdin).get("tool_input", {}).get("command", "")
    except Exception:  # noqa: BLE001 -- fail-open có chủ đích: payload lạ không được chặn agent
        return 0
    if not isinstance(cmd, str):
        return 0
    reason = check(cmd)
    if reason:
        print(f"✗ guard: {reason}. Bị chặn là kết luận — ghi vào PROGRESS và hỏi người, đừng đổi lệnh để lách.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
