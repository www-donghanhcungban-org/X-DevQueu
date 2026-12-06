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
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from devqueue.backend import heavy_lane_cores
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


def verify_common_session(state_dir: Path, devq: str | Path | None = None) -> dict:
    """Verify scope migration directly from the installer's calling environment."""
    launcher = str(Path(devq).expanduser()) if devq is not None else shutil.which("devq")
    if not launcher:
        raise RuntimeError("Không tìm thấy devq; thêm thư mục cài đặt vào PATH hoặc truyền --devq /đường/dẫn/devq.")
    session = f"verify-common-{uuid.uuid4().hex}"
    child = (
        "import json,os; from pathlib import Path; "
        "group=next((line[3:] for line in Path('/proc/self/cgroup').read_text().splitlines() "
        "if line.startswith('0::')), ''); "
        "print(json.dumps({'cgroup':group,'session':os.environ.get('DEVQUEUE_SESSION'),"
        "'job_marker_present':'DEVQUEUE_JOB_ID' in os.environ}))"
    )
    command = [launcher, "--state-dir", str(state_dir), "session", "--name", session,
               "--", sys.executable, "-I", "-c", child]
    try:
        result = subprocess.run(command, text=True, capture_output=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(
            "Không khởi chạy được phiên chung từ terminal hiện tại; kiểm tra đường dẫn devq, "
            "systemd user session và quyền tạo scope, rồi chạy lại phép kiểm tra."
        ) from exc
    if result.returncode:
        detail = result.stderr.strip()[:1000]
        raise RuntimeError(
            "Phiên chung không khởi chạy thành công từ terminal hiện tại; kiểm tra systemd user session "
            f"và quyền chuyển tiến trình vào scope (mã thoát {result.returncode}). {detail}"
        )
    try:
        report = json.loads(result.stdout)
    except (json.JSONDecodeError, TypeError) as exc:
        raise RuntimeError("Phiên chung không trả về kết quả kiểm tra cgroup hợp lệ; hãy chạy lại devq session.") from exc
    if not isinstance(report, dict) or report.get("session") != session or report.get("job_marker_present") is not False:
        raise RuntimeError("Phiên chung không có định danh mới hoặc còn mang định danh tác vụ nặng; chưa xác nhận cài đặt.")
    group = report.get("cgroup")
    if (not isinstance(group, str) or not group.startswith("/")
            or "devqueue-common.slice" not in Path(group).parts or "devqueue-heavy.slice" in Path(group).parts):
        raise RuntimeError(
            "Tiến trình phiên chung chưa vào devqueue-common.slice; kiểm tra quyền tạo scope "
            "từ terminal hiện tại trước khi sử dụng."
        )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir")
    parser.add_argument("--devq", help="Đường dẫn launcher devq đã cài; mặc định tìm trong PATH.")
    args = parser.parse_args()
    state = state_directory(args.state_dir)
    job_id = None
    try:
        status = rpc(state, {"action": "status"})
        if status["policy"]["backend"] != "systemd":
            raise RuntimeError("Cần backend systemd thật để xác nhận giới hạn kernel.")
        if any(j["state"] in ("queued", "running", "blocked") for j in status["jobs"]):
            raise RuntimeError("Hãy chạy phép kiểm tra khi hàng đợi đang trống.")
        common_session = verify_common_session(state, args.devq)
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
                    policy = rpc(state, {"action": "status"})["policy"]
                    capacity, slots = policy["cpu_capacity"], policy["max_heavy_jobs"]
                    heavy = cpu_quota(cgroup_of("devqueue-heavy.slice"))
                    common = cpu_quota(cgroup_of("devqueue-common.slice"))
                    if not math.isclose(heavy, heavy_lane_cores(capacity, slots), rel_tol=0.01, abs_tol=0.001):
                        raise RuntimeError("Trần CPU của nhóm nặng không khớp slot × (n/2-1) nhân.")
                    if not math.isclose(common, capacity - heavy_lane_cores(capacity, slots), rel_tol=0.01, abs_tol=0.001):
                        raise RuntimeError("Trần CPU của nhóm chung không khớp phần còn lại.")
                    if cap != 64 * 1024**2:
                        raise RuntimeError("MemoryMax không khớp ngân sách đã xin.")
                    measured = {"cpu_capacity": capacity, "heavy_cpu_quota": heavy,
                                "common_cpu_quota": common, "job_memory_max": cap,
                                "common_session": common_session}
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
        print("ĐẠT: kernel đã áp CPU nặng n/2-1, khôi phục chung 100%, và MemoryMax đúng ngân sách.")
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
