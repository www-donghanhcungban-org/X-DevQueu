"""Find processes that use CPU outside DevQueue's cgroups, i.e. work that escaped the queue."""
from __future__ import annotations

import json
import os
import time
from typing import Any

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


def sample(seconds: float = 2.0, threshold: float = 30.0) -> dict[str, Any]:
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
        if percent <= 0:
            continue
        group = groups.setdefault(name, {"name": name, "cpu_percent": 0.0, "processes": 0, "rss_bytes": 0,
                                         "example": cmdline, "cgroup": cgroup.rsplit("/", 1)[-1] or "/"})
        group["cpu_percent"] += percent
        group["processes"] += 1
        group["rss_bytes"] += rss
    noisy = sorted((g for g in groups.values() if g["cpu_percent"] >= threshold), key=lambda g: -g["cpu_percent"])
    return {"outside_cpu_percent": round(sum(g["cpu_percent"] for g in groups.values()), 1),
            "inside_cpu_percent": round(inside, 1), "threshold": threshold, "groups": noisy}


def summary_line(data: dict[str, Any]) -> str | None:
    if not data["groups"]:
        return None
    top = ", ".join(f"{g['name']}×{g['processes']} {g['cpu_percent']:.0f}%" for g in data["groups"][:3])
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
