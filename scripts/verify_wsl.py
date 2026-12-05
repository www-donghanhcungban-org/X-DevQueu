#!/usr/bin/env python3
"""Check the actual kernel limits of a short job on the user's Ubuntu/WSL."""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from devqueue.common import rpc, state_directory
from devqueue.queueing import TERMINAL_STATES


def cgroup_of(unit: str) -> Path:
    tool = shutil.which("systemctl")
    if not tool:
        raise RuntimeError("Không tìm thấy systemctl.")
    result = subprocess.run(
        [tool, "--user", "show", "--property=ControlGroup", "--value", "--", unit],
        text=True, capture_output=True, timeout=5,
    )
    if result.returncode:
        if "could not be found" in result.stderr or "not loaded" in result.stderr:
            raise FileNotFoundError(unit)
        raise RuntimeError(result.stderr.strip() or "Không đọc được cgroup từ systemd.")
    path = result.stdout.strip()
    if not path:
        raise FileNotFoundError(f"Chưa tìm thấy cgroup của {unit}.")
    return Path("/sys/fs/cgroup") / path.lstrip("/")


def cpu_quota(group: Path) -> float:
    amount, period = (group / "cpu.max").read_text().split()
    if amount == "max":
        raise RuntimeError(f"CPUQuota chưa được áp dụng: {group}.")
    return int(amount) / int(period)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir")
    args = parser.parse_args()
    state = state_directory(args.state_dir)
    job_id = None
    try:
        status = rpc(state, {"action": "status"})
        if status["policy"]["backend"] != "systemd":
            raise RuntimeError("Cần backend systemd thật để xác nhận giới hạn kernel.")
        if any(j["state"] in ("queued", "running", "blocked") for j in status["jobs"]):
            raise RuntimeError("Hãy chạy phép kiểm tra khi hàng đợi đang trống.")
        job = rpc(state, {
            "action": "submit", "session": "verify-wsl",
            "command": [sys.executable, "-c", "import time; time.sleep(4)"],
            "cwd": os.getcwd(), "env": dict(os.environ),
            "memory_bytes": 64 * 1024**2, "timeout": 15,
        })
        job_id = job["id"]
        deadline = time.monotonic() + 20
        measured = None
        while time.monotonic() < deadline:
            job = rpc(state, {"action": "get", "id": job_id})
            if job["state"] in TERMINAL_STATES:
                raise RuntimeError(f"Tác vụ kết thúc trước khi kiểm tra: {job['state']} / {job.get('error')}")
            if job["state"] == "running":
                try:
                    group = cgroup_of(job["unit"])
                    cap = int((group / "memory.max").read_text())
                    capacity = rpc(state, {"action": "status"})["policy"]["cpu_capacity"]
                    heavy = cpu_quota(cgroup_of("devqueue-heavy.slice"))
                    common = cpu_quota(cgroup_of("devqueue-common.slice"))
                    if not math.isclose(heavy, capacity * 0.7, rel_tol=0.01, abs_tol=0.001):
                        raise RuntimeError("Trần CPU của nhóm nặng không khớp 70%.")
                    if not math.isclose(common, capacity * 0.3, rel_tol=0.01, abs_tol=0.001):
                        raise RuntimeError("Trần CPU của nhóm chung không khớp 30%.")
                    if cap != 64 * 1024**2:
                        raise RuntimeError("MemoryMax không khớp ngân sách đã xin.")
                    measured = {"cpu_capacity": capacity, "heavy_cpu_quota": heavy,
                                "common_cpu_quota": common, "job_memory_max": cap}
                    break
                except FileNotFoundError:
                    pass
            time.sleep(0.1)
        if measured is None:
            raise RuntimeError("Chưa đủ điều kiện RAM hoặc tác vụ chưa khởi chạy trong 20 giây.")
        while time.monotonic() < deadline:
            job = rpc(state, {"action": "get", "id": job_id})
            if job["state"] in TERMINAL_STATES:
                break
            time.sleep(0.1)
        if job["state"] != "succeeded":
            raise RuntimeError(f"Tác vụ kiểm tra chưa hoàn tất thành công: {job['state']}.")
        idle = cpu_quota(cgroup_of("devqueue-common.slice"))
        if not math.isclose(idle, measured["cpu_capacity"], rel_tol=0.01, abs_tol=0.001):
            raise RuntimeError("Nhóm chung chưa trở lại 100%.")
        measured["idle_common_cpu_quota"] = idle
        print("ĐẠT: kernel đã áp CPU 70/30, khôi phục chung 100%, và MemoryMax đúng ngân sách.")
        print(json.dumps(measured, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"Chưa xác nhận được: {exc}", file=sys.stderr)
        return 1
    finally:
        if job_id:
            try:
                job = rpc(state, {"action": "get", "id": job_id})
                if job["state"] not in TERMINAL_STATES:
                    rpc(state, {"action": "cancel", "id": job_id})
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
