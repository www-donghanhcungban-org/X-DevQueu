#!/usr/bin/env python3
# baseline-file: base-ai-coding
"""Đo một lần chạy CLI và lưu các bộ đếm. Đọc nhiệm vụ từ stdin."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def count(usage, field):
    value = usage.get(field)
    if type(value) is not int or value < 0:
        raise ValueError(f"thiếu bộ đếm hợp lệ: {field}")
    return value


def read_usage(stream, client, show_reply=print):
    if client == "codex":
        usage = None
        for line in stream:
            event = json.loads(line)
            if event["type"] == "item.completed" and event["item"].get("type") == "agent_message":
                show_reply(event["item"]["text"])
            if event["type"] == "turn.failed":
                raise ValueError("lượt Codex thất bại")
            if event["type"] == "turn.completed":
                # CLI báo tổng lũy kế của thread. Lấy snapshot cuối.
                usage = event["usage"]
        if not isinstance(usage, dict):
            raise ValueError("thiếu turn.completed có usage")
        total = count(usage, "input_tokens")
        cached = count(usage, "cached_input_tokens")
        written = (
            count(usage, "cache_write_input_tokens")
            if "cache_write_input_tokens" in usage
            else None
        )
    else:
        result = json.load(stream)
        if (
            result.get("type") != "result"
            or result.get("subtype") != "success"
            or result.get("is_error")
        ):
            raise ValueError("thiếu result thành công của Claude")
        if result.get("result"):
            show_reply(result["result"])
        usage = result["usage"]
        cached = count(usage, "cache_read_input_tokens")
        written = count(usage, "cache_creation_input_tokens")
        total = count(usage, "input_tokens") + cached + written
    if not total or cached + (written or 0) > total:
        raise ValueError("bộ đếm input không nhất quán")
    return {
        "input_tokens": total,
        "cached_input_tokens": cached,
        "cache_write_input_tokens": written,
        "output_tokens": count(usage, "output_tokens"),
    }


def record(args):
    if args.path.exists() or args.path.is_symlink():
        raise ValueError("tệp kết quả đã tồn tại, chọn tên mới")
    if args.client == "codex":
        cmd = ["codex", "exec", "--json", "--model", args.model, "-"]
    else:
        cmd = ["claude", "-p", "--output-format", "json", "--model", args.model]
    args.path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=args.path.parent, encoding="utf-8") as temp:
        started = time.monotonic()
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True) as proc:
            try:
                sample = read_usage(proc.stdout, args.client)
            finally:
                proc.stdout.close()
            if proc.wait() != 0:
                raise ValueError("CLI kết thúc với lỗi")
        sample.update(
            client=args.client, model=args.model, elapsed_seconds=round(time.monotonic() - started, 3)
        )
        json.dump(sample, temp, indent=2)
        temp.write("\n")
        temp.flush()
        os.link(temp.name, args.path)
    print(args.path, file=sys.stderr)


def compare(before, after):
    if (before["client"], before["model"]) != (after["client"], after["model"]):
        raise ValueError("cần hai mẫu cùng CLI và model")
    summary = {}
    for label, sample in (("before", before), ("after", after)):
        total = count(sample, "input_tokens")
        cached = count(sample, "cached_input_tokens")
        if not total or cached > total:
            raise ValueError("mẫu không có input hợp lệ")
        summary[label] = {
            "input_tokens": total,
            "cached_input_tokens": cached,
            "uncached_input_tokens": total - cached,
            "cache_read_percent": round(100 * cached / total, 2),
            "output_tokens": count(sample, "output_tokens"),
        }
    for key in ("input_tokens", "uncached_input_tokens", "output_tokens"):
        summary[key + "_saved"] = summary["before"][key] - summary["after"][key]
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    save = commands.add_parser("record", help="chạy CLI, chỉ lưu usage nếu hoàn tất")
    save.add_argument("client", choices=("codex", "claude"))
    save.add_argument("model")
    save.add_argument("path", type=Path)
    report = commands.add_parser("compare", help="so hai mẫu đã kiểm cùng tiêu chí")
    report.add_argument("before", type=Path)
    report.add_argument("after", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "record":
            record(args)
        else:
            samples = [json.loads(p.read_text(encoding="utf-8")) for p in (args.before, args.after)]
            print(json.dumps(compare(*samples), indent=2))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(f"Đo token thất bại: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
