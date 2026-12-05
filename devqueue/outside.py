"""Find processes that use CPU outside DevQueue's cgroups, i.e. work that escaped the queue."""
from __future__ import annotations

import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable

from . import diag

HZ = os.sysconf("SC_CLK_TCK")
OWNED = ("devqueue.slice", "devqueue-job-", "devqueue.service")


def _snapshot() -> dict[int, tuple[int, str, str, str, int]]:
    result = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat") as stream:
                stat = stream.read()
            fields = stat[stat.rindex(")") + 2:].split()
            with open(f"/proc/{entry}/cgroup") as stream:
                cgroup = stream.read().strip()
            with open(f"/proc/{entry}/comm") as stream:
                name = stream.read().strip()
            with open(f"/proc/{entry}/cmdline") as stream:
                cmdline = stream.read().replace("\0", " ")[:100]
            with open(f"/proc/{entry}/statm") as stream:
                rss = int(stream.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
            result[int(entry)] = (int(fields[11]) + int(fields[12]), cgroup, name, cmdline, rss)
        except (OSError, ValueError, IndexError):
            continue
    return result


MIN_AGE = 5.0
RSS_MIN = 512 * 2 ** 20     # an idle outside process this large still counts toward its group
RSS_LIMIT = 4 * 2 ** 30     # a group holding this much RAM is reported even with little CPU


def _age(pid: int) -> float | None:
    """Seconds since the process started, or None when it cannot be read."""
    try:
        with open(f"/proc/{pid}/stat") as stream:
            stat = stream.read()
        started = int(stat[stat.rindex(")") + 2:].split()[19]) / HZ
        with open("/proc/uptime") as stream:
            return float(stream.read().split()[0]) - started
    except (OSError, ValueError, IndexError):
        return None


def sample(seconds: float = 2.0, threshold: float = 50.0) -> dict[str, Any]:
    """CPU use of processes outside DevQueue over a short window, grouped by program name."""
    before, started = _snapshot(), time.monotonic()
    time.sleep(seconds)
    after, elapsed = _snapshot(), max(time.monotonic() - started, 0.001)
    groups: dict[str, dict[str, Any]] = {}
    inside = 0.0
    for pid, (ticks, cgroup, name, cmdline, rss) in after.items():
        if pid not in before:
            continue
        percent = (ticks - before[pid][0]) / HZ / elapsed * 100
        if any(marker in cgroup for marker in OWNED):
            inside += percent
            continue
        if percent <= 0 and rss < RSS_MIN:
            continue
        age = _age(pid)
        if age is not None and age < MIN_AGE:
            continue
        group = groups.setdefault(name, {"name": name, "cpu_percent": 0.0, "processes": 0, "rss_bytes": 0,
                                         "example": cmdline, "cgroup": cgroup.rsplit("/", 1)[-1] or "/",
                                         "top_pid": pid, "_top": -1.0})
        if percent > group["_top"]:
            group["_top"], group["top_pid"] = percent, pid
        group["cpu_percent"] += percent
        group["processes"] += 1
        group["rss_bytes"] += rss
    for group in groups.values():
        del group["_top"]
    noisy = sorted((g for g in groups.values() if g["cpu_percent"] >= threshold or g["rss_bytes"] >= RSS_LIMIT),
                   key=lambda g: (-g["cpu_percent"], -g["rss_bytes"]))
    return {"outside_cpu_percent": round(sum(g["cpu_percent"] for g in groups.values()), 1),
            "inside_cpu_percent": round(inside, 1), "threshold": threshold, "groups": noisy}


def summary_line(data: dict[str, Any]) -> str | None:
    if not data["groups"]:
        return None
    top = ", ".join(f"{g['name']}×{g['processes']} {g['cpu_percent']:.0f}%"
                    + (f" {g['rss_bytes'] / 2 ** 30:.1f}GiB" if g["rss_bytes"] >= RSS_LIMIT else "")
                    for g in data["groups"][:3])
    return f"outside the queue: {data['outside_cpu_percent']:.0f}% CPU ({top}); run `devq outside` for details"


def report(seconds: float, threshold: float, as_json: bool) -> int:
    data = sample(seconds, threshold)
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(f"Outside DevQueue: {data['outside_cpu_percent']:.0f}% CPU; inside: {data['inside_cpu_percent']:.0f}%")
        for group in data["groups"]:
            print(f"  {group['cpu_percent']:5.0f}%  {group['name']} x{group['processes']}  "
                  f"{group['rss_bytes'] / 2**20:.0f} MiB  [{group['cgroup']}]  {group['example']}")
        if not data["groups"]:
            print(f"  nothing above {threshold:.0f}% CPU")
    return 0 if not data["groups"] else 3


LOG_NAME = "outside.log"
WRAPPERS = {"xargs", "env", "timeout", "nohup", "setsid"}


def _short(cmdline: str) -> str:
    """First four words only: enough to recognise a script or `-m module`, never a long secret-bearing tail."""
    return " ".join(cmdline.split()[:4])[:120]


def origin(pid: int, depth: int = 8) -> list[str]:
    """The process and its ancestors (nearest first, stops before init), so the starting script can be named."""
    chain: list[str] = []
    for _ in range(depth):
        try:
            with open(f"/proc/{pid}/stat") as stream:
                parent = int(stream.read().rsplit(")", 1)[1].split()[1])
            with open(f"/proc/{pid}/cmdline") as stream:
                chain.append(_short(stream.read().replace("\0", " ")))
        except (OSError, ValueError, IndexError):
            break
        if parent <= 1:
            break
        pid = parent
    return chain


def _is_wrapper(item: str) -> bool:
    words = item.split()
    if not words:
        return True
    program = os.path.basename(words[0])
    if program in {"bash", "sh", "zsh", "dash"}:  # `bash script.sh` runs a script; `bash -c ...` only wraps
        return not any(not word.startswith("-") for word in words[1:]) or any(w.startswith("-") and not w.startswith("--") and "c" in w for w in words[1:3])
    return program in WRAPPERS


def _root_cause(chain: list[str]) -> str:
    """The outermost ancestor that is not just a shell/wrapper: usually the gate script, hook or agent that fanned out."""
    for item in reversed(chain):
        if not _is_wrapper(item):
            return item
    return chain[-1] if chain else "?"


def watch(state_dir: Path, interval: float = 10.0, threshold: float = 150.0,
          stop: threading.Event | None = None, sampler: Callable[..., dict[str, Any]] = sample) -> None:
    """Record every distinct burst of outside-the-queue load in <state-dir>/outside.log until stopped."""
    stop = stop or threading.Event()
    active: set[tuple[str, str]] = set()
    while not stop.is_set():
        data = sampler(interval, threshold)
        seen = set()
        for group in data["groups"]:
            chain = origin(group["top_pid"])
            key = (group["name"], _root_cause(chain))
            seen.add(key)
            if key in active:
                continue
            active.add(key)
            try:
                cwd = os.readlink(f"/proc/{group['top_pid']}/cwd")
            except OSError:
                cwd = "?"
            diag.record(state_dir, "outside_load", log_name=LOG_NAME, program=group["name"],
                        cpu_percent=round(group["cpu_percent"]), processes=group["processes"],
                        rss_mib=round(group["rss_bytes"] / 2**20), cgroup=group["cgroup"],
                        example=_short(group["example"]), root=key[1], chain=" < ".join(chain), cwd=cwd)
        active &= seen  # a burst that ended may be logged again when it recurs


def summarize(state_dir: Path, limit: int = 15) -> str:
    """Group logged bursts by (program, root cause) so the biggest leaks are handled first."""
    table: dict[tuple[str, str], dict[str, Any]] = {}
    for line in diag.tail(state_dir, 100000, LOG_NAME):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("event") != "outside_load":
            continue
        row = table.setdefault((entry.get("program", "?"), entry.get("root", "?")),
                               {"count": 0, "peak": 0, "last": "", "cwd": ""})
        row["count"] += 1
        row["peak"] = max(row["peak"], int(entry.get("cpu_percent", 0)))
        row["last"], row["cwd"] = entry.get("time", ""), entry.get("cwd", "")
    if not table:
        return "No outside-the-queue bursts recorded yet."
    rows = sorted(table.items(), key=lambda item: (-item[1]["count"], -item[1]["peak"]))[:max(1, limit)]
    lines = [f"{'bursts':>6}  {'peak%':>6}  program  <-  started by  (last seen, cwd)"]
    for (program, root), row in rows:
        lines.append(f"{row['count']:>6}  {row['peak']:>6}  {program}  <-  {root}  ({row['last']}, {row['cwd']})")
    return "\n".join(lines)
