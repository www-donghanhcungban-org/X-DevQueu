#!/usr/bin/env python3
"""Install, start and verify a source checkout for the current Ubuntu/WSL user."""
from __future__ import annotations

import argparse
import ast
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from typing import Callable, Iterator

try:
    import fcntl
except ImportError:  # Give Windows Python users an actionable message.
    fcntl = None


BUSY_STATES = {"queued", "running", "blocked"}
SERVICE_NAME = "devqueue.service"
SERVICE_MARKER = "# Managed by DevQueue"


class SetupError(RuntimeError):
    """A deployment stage did not complete safely."""


@dataclass(frozen=True)
class Options:
    source: Path
    prefix: Path
    state_dir: Path
    skip_verify: bool = False
    wait_seconds: float = 30
    enable_auto: bool = True


@dataclass(frozen=True)
class Result:
    reused: bool
    verified: bool
    launcher: Path
    state_dir: Path
    auto_enabled: bool = False


class Commands:
    def __init__(self, log):
        self.log = log

    def run(self, argv: list[str], *, cwd: Path, timeout: float) -> subprocess.CompletedProcess:
        self.log.write("\n$ " + shlex.join(argv) + "\n")
        self.log.flush()
        try:
            result = subprocess.run(
                argv, cwd=cwd, env={**os.environ, "LC_ALL": "C"},
                capture_output=True, text=True, timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            self.log.write(f"Timed out after {timeout:g} seconds.\n")
            self.log.flush()
            raise SetupError(f"Lệnh quá thời gian {timeout:g} giây: {shlex.join(argv)}") from exc
        self.log.write(result.stdout or "")
        self.log.write(result.stderr or "")
        self.log.write(f"\nExit status: {result.returncode}\n")
        self.log.flush()
        return result


def check_platform() -> None:
    if sys.platform != "linux" or fcntl is None:
        raise SetupError("Chạy helper bằng Python trong Ubuntu/WSL, không chạy bằng Python của Windows.")
    if sys.version_info < (3, 10):
        raise SetupError("Cần Python 3.10 trở lên trong Ubuntu.")
    if os.geteuid() == 0:
        raise SetupError("Chạy bằng tài khoản Linux thông thường, không dùng sudo hoặc tài khoản root.")


def default_state_directory() -> Path:
    if os.environ.get("DEVQUEUE_STATE_DIR"):
        return Path(os.environ["DEVQUEUE_STATE_DIR"]).expanduser().resolve()
    base = Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local/state")))
    return (base / "devqueue").expanduser().resolve()


def package_digest(directory: Path) -> str | None:
    if directory.is_symlink() or not directory.is_dir():
        return None
    digest = hashlib.sha256()
    files = []
    for path in directory.rglob("*"):
        if "__pycache__" in path.parts or path.suffix in (".pyc", ".pyo"):
            continue
        if path.is_symlink():
            raise SetupError(f"Gói ứng dụng có đường dẫn symlink cần kiểm tra riêng: {path}")
        if path.is_file():
            files.append(path)
    if not files:
        return None
    for path in sorted(files):
        relative = path.relative_to(directory).as_posix().encode()
        data = path.read_bytes()
        digest.update(len(relative).to_bytes(8, "big") + relative)
        digest.update(len(data).to_bytes(8, "big") + data)
    return digest.hexdigest()


def package_version(directory: Path) -> str:
    tree = ast.parse((directory / "__init__.py").read_text(encoding="utf-8"))
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "__version__" for target in statement.targets
        ) and isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str):
            return statement.value.value
    raise SetupError("Không tìm thấy phiên bản tĩnh __version__ trong checkout.")


def unit_escape(value: str, executable: bool = False) -> str:
    value = value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    if executable:
        value = value.replace("$", "$$")
    return '"' + value + '"'


def _installer():
    """Load the checkout's install.py so the launcher text has a single definition."""
    spec = importlib.util.spec_from_file_location("devqueue_install", Path(__file__).resolve().parents[1] / "install.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def expected_launcher(app_dir: Path) -> str:
    return _installer().make_launcher(app_dir)


def runtime_python(app_dir: Path) -> str:
    return str(_installer().runtime_python(app_dir.parent))


@contextmanager
def policy_guard(home: Path) -> Iterator[tuple[bool, dict]]:
    """Use the daemon's own lock without truncating its recovery metadata.

    The path intentionally does not follow XDG_STATE_HOME: server.py uses this
    same per-UID path for all choices of --state-dir.
    """
    directory = home / ".local/state/devqueue-policy"
    if directory.is_symlink():
        raise SetupError(f"Thư mục policy là symlink; cần kiểm tra trước: {directory}")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.stat().st_uid != os.getuid():
        raise SetupError(f"Thư mục policy thuộc tài khoản khác: {directory}")
    fd = os.open(directory / "policy.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    acquired = False
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or not stat.S_ISREG(info.st_mode):
            raise SetupError("Tệp policy lock không phải tệp thường của tài khoản hiện tại.")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except BlockingIOError:
            pass
        raw = os.read(fd, 65537)
        if len(raw) > 65536:
            raise SetupError("Policy metadata quá lớn; cần kiểm tra trước khi triển khai.")
        try:
            metadata = json.loads(raw) if raw.strip() else {}
        except (ValueError, UnicodeError) as exc:
            raise SetupError("Policy metadata chưa đọc được; đợi daemon ổn định rồi thử lại.") from exc
        if not isinstance(metadata, dict):
            raise SetupError("Policy metadata không hợp lệ; giữ nguyên để kiểm tra phục hồi.")
        previous_state = metadata.get("state_dir")
        if previous_state is not None and (not isinstance(previous_state, str) or not Path(previous_state).is_absolute()):
            raise SetupError("Policy metadata có state_dir không hợp lệ; giữ nguyên để kiểm tra phục hồi.")
        yield acquired, metadata
    finally:
        if acquired:
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


class Deployment:
    def __init__(
        self, options: Options, commands: Commands, *, home: Path | None = None,
        config_home: Path | None = None, emit: Callable[[str], None] = print,
    ):
        self.options = options
        self.commands = commands
        self.home = home or Path.home()
        self.config_home = config_home or Path(os.environ.get("XDG_CONFIG_HOME", str(self.home / ".config")))
        self.unit = self.config_home / "systemd/user" / SERVICE_NAME
        self.app = options.prefix / "share/devqueue/app"
        self.launcher = options.prefix / "bin/devq"
        self.emit = emit
        self.completed: list[str] = []
        self.systemctl = ""
        self.scratch: Path | None = None

    @property
    def source_cli(self) -> list[str]:
        return [sys.executable, "-m", "devqueue", "--state-dir", str(self.options.state_dir)]

    @property
    def installed_cli(self) -> list[str]:
        return [str(self.launcher), "--state-dir", str(self.options.state_dir)]

    def command(self, argv: list[str], *, installed: bool = False, timeout: float = 20):
        return self.commands.run(
            argv, cwd=self.scratch if installed else self.options.source, timeout=timeout
        )

    def checked(self, argv: list[str], *, installed: bool = False, timeout: float = 20):
        result = self.command(argv, installed=installed, timeout=timeout)
        if result.returncode:
            detail = (result.stderr or result.stdout or "Không có thông tin bổ sung.").strip()[-2000:]
            raise SetupError(f"Lệnh thất bại (mã {result.returncode}): {shlex.join(argv)}\n{detail}")
        return result

    def doctor(self, *, installed: bool) -> dict:
        argv = (self.installed_cli if installed else self.source_cli) + ["doctor"]
        result = self.command(argv, installed=installed)
        try:
            report = json.loads(result.stdout)
        except (ValueError, TypeError) as exc:
            raise SetupError(f"Doctor không trả báo cáo hợp lệ (mã {result.returncode}).\n{result.stderr.strip()}") from exc
        if result.returncode != 0 or not isinstance(report, dict) or report.get("ready") is not True:
            failed = [str(check.get("name")) + ": " + str(check.get("detail", ""))
                      for check in report.get("checks", []) if not check.get("ok")] if isinstance(report, dict) else []
            detail = "\n".join(failed) or result.stderr.strip() or "Môi trường chưa sẵn sàng."
            raise SetupError(f"Doctor chưa đạt (mã {result.returncode}; mã 2 nghĩa là thiếu điều kiện).\n{detail}")
        return report

    def service_properties(self, timeout: float = 8) -> dict[str, str]:
        result = self.command([
            self.systemctl, "--user", "show", "--property=LoadState,ActiveState,FragmentPath,MainPID",
            "--", SERVICE_NAME,
        ], timeout=timeout)
        properties = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        if result.returncode and properties.get("LoadState") != "not-found":
            raise SetupError("Không đọc được trạng thái dịch vụ người dùng: " + result.stderr.strip())
        if "LoadState" not in properties or "ActiveState" not in properties:
            raise SetupError("systemd không trả đủ thông tin LoadState/ActiveState của dịch vụ.")
        return properties

    def assert_service_identity(self, status: dict, timeout: float = 8) -> None:
        properties = self.service_properties(timeout=timeout)
        self.assert_owned_unit(properties)
        try:
            pid = int(properties.get("MainPID", "0"))
        except ValueError as exc:
            raise SetupError("systemd trả MainPID không hợp lệ.") from exc
        if properties["ActiveState"] != "active" or pid <= 0 or status.get("daemon_pid") != pid:
            raise SetupError("Hàng đợi chưa thuộc đúng MainPID của dịch vụ DevQueue đang hoạt động.")
        if status.get("version") != package_version(self.options.source / "devqueue"):
            raise SetupError("Daemon đang chạy phiên bản khác checkout; cập nhật khi hàng đợi trống.")

    def assert_owned_unit(self, properties: dict[str, str]) -> str:
        if self.unit.is_symlink():
            raise SetupError(f"Từ chối thay unit symlink: {self.unit}")
        text = self.unit.read_text() if self.unit.exists() else ""
        if text and not text.startswith(SERVICE_MARKER):
            raise SetupError(f"Có dịch vụ cùng tên không thuộc DevQueue: {self.unit}")
        fragment = properties.get("FragmentPath", "")
        if fragment and Path(fragment).resolve() != self.unit.resolve():
            raise SetupError(f"Dịch vụ cùng tên được nạp từ vị trí khác: {fragment}")
        if properties.get("LoadState") not in ("loaded", "not-found"):
            raise SetupError("Dịch vụ có trạng thái cấu hình cần xử lý trước: " + properties.get("LoadState", "unknown"))
        return text

    def installed_matches(self, unit_text: str) -> bool:
        if self.app.is_symlink() or self.launcher.is_symlink():
            return False
        try:
            marker = json.loads((self.app / ".devqueue-install").read_text())
            if marker.get("app_id") != "devqueue-wsl" or marker.get("format") != 1:
                return False
            if self.launcher.read_text() != expected_launcher(self.app):
                return False
            if package_digest(self.options.source / "devqueue") != package_digest(self.app / "devqueue"):
                return False
        except (OSError, ValueError, AttributeError):
            return False
        expected_environment = "Environment=" + unit_escape("PYTHONPATH=" + str(self.app))
        expected_start = "ExecStart=" + " ".join(unit_escape(arg, True) for arg in [
            runtime_python(self.app), "-m", "devqueue", "--state-dir", str(self.options.state_dir), "serve",
        ])
        lines = unit_text.splitlines()
        return expected_environment in lines and expected_start in lines

    def queue_status(self, *, installed: bool, allow_missing: bool = False, timeout: float = 8) -> dict | None:
        argv = (self.installed_cli if installed else self.source_cli) + ["status", "--json"]
        result = self.command(argv, installed=installed, timeout=timeout)
        if result.returncode:
            if allow_missing and "DevQueue is not running" in result.stderr:
                return None
            raise SetupError("Không đọc được hàng đợi: " + (result.stderr or result.stdout).strip()[-1000:])
        try:
            status = json.loads(result.stdout)
        except ValueError as exc:
            raise SetupError("Hàng đợi không trả JSON hợp lệ.") from exc
        if not isinstance(status, dict) or not isinstance(status.get("jobs"), list):
            raise SetupError("Hàng đợi không trả đầy đủ trạng thái tác vụ.")
        return status

    def assert_idle(self, status: dict) -> None:
        jobs = [job for job in status["jobs"] if job.get("state") in BUSY_STATES]
        if jobs:
            identifiers = ", ".join(str(job.get("id", "?")) for job in jobs[:5])
            raise SetupError(
                f"Hàng đợi còn {len(jobs)} tác vụ đang chờ/chạy/blocked ({identifiers}). "
                "Đợi chúng kết thúc và ngừng gửi tác vụ mới rồi chạy lại helper."
            )
        if status.get("stopping") or status.get("error") or status.get("policy", {}).get("active"):
            raise SetupError("Bộ điều phối chưa ở trạng thái rảnh ổn định: " + str(status.get("error") or "đang chuyển trạng thái"))
        if status.get("policy", {}).get("backend") != "systemd":
            raise SetupError("Hàng đợi hiện tại không dùng backend systemd; dừng phiên thử nghiệm trước khi triển khai.")

    def assert_offline_clean(self, metadata: dict) -> None:
        directories = {self.options.state_dir}
        if metadata.get("state_dir"):
            directories.add(Path(metadata["state_dir"]).expanduser().resolve())
        for directory in directories:
            if any((directory / "launchers").glob("*.json")):
                raise SetupError(f"Còn launcher cần phục hồi ở {directory}; khởi động bản cũ với đúng --state-dir để xử lý trước.")
            history = directory / "jobs.json"
            if history.exists():
                try:
                    value = json.loads(history.read_text())
                    if not isinstance(value, dict) or value.get("version") != 1 or "jobs" not in value:
                        raise ValueError("invalid queue state envelope")
                    jobs = value["jobs"]
                    states = BUSY_STATES | {"succeeded", "failed", "cancelled", "interrupted"}
                    if not isinstance(jobs, list) or not all(
                        isinstance(job, dict) and isinstance(job.get("id"), str)
                        and isinstance(job.get("state"), str) and job["state"] in states for job in jobs
                    ):
                        raise ValueError("invalid jobs list")
                except (OSError, ValueError) as exc:
                    raise SetupError(f"Không đọc được lịch sử cần kiểm tra phục hồi: {history}") from exc
                if any(job.get("state") in BUSY_STATES for job in jobs):
                    raise SetupError(f"Lịch sử ở {history} còn tác vụ chưa kết thúc; phục hồi hàng đợi cũ trước khi cập nhật.")

    def wait_ready(self) -> dict:
        deadline = time.monotonic() + self.options.wait_seconds
        last_error = "Chưa nhận được trạng thái."
        while time.monotonic() < deadline:
            try:
                status = self.queue_status(installed=True, allow_missing=True, timeout=min(5, max(.1, deadline - time.monotonic())))
                if status is not None:
                    if status.get("error"):
                        raise SetupError("Bộ điều phối báo lỗi: " + str(status["error"]))
                    if status.get("policy", {}).get("backend") != "systemd":
                        raise SetupError("Dịch vụ sẵn sàng với backend khác systemd.")
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    self.assert_service_identity(status, timeout=min(5, remaining))
                    return status
            except SetupError as exc:
                last_error = str(exc)
            time.sleep(min(.3, max(0, deadline - time.monotonic())))
        raise SetupError(f"Dịch vụ chưa sẵn sàng sau {self.options.wait_seconds:g} giây. {last_error}")

    def verify(self) -> bool:
        self.assert_idle(self.queue_status(installed=True))
        if self.options.skip_verify:
            self.emit("Đã bỏ qua verify_wsl theo --skip-verify; chưa xác nhận quota kernel trên máy này.")
            return False
        self.emit("Đang xác nhận CPU nặng n/2-1, chung trở lại 100% và MemoryMax bằng một tác vụ thử...")
        result = self.checked([
            sys.executable, str(self.options.source / "scripts/verify_wsl.py"),
            "--state-dir", str(self.options.state_dir),
            "--devq", str(self.launcher),
        ], installed=True, timeout=50)
        if result.stdout.strip():
            self.emit(result.stdout.strip())
        self.completed.append("kernel verification")
        return True

    def enable_automatic_mode(self) -> bool:
        if not self.options.enable_auto:
            self.emit("Đã bỏ qua tích hợp Bash theo --no-auto; vẫn có thể dùng devq session/devq run.")
            return False
        self.emit("Đang bật phiên Bash và hàng đợi test/build tự động cho những terminal mở mới...")
        result = self.checked(self.installed_cli + ["auto", "enable"], installed=True, timeout=30)
        if result.stdout.strip():
            self.emit(result.stdout.strip())
        self.completed.append("automatic Bash integration enabled")
        return True

    def run(self) -> Result:
        check_platform()
        if not math.isfinite(self.options.wait_seconds) or not 0 < self.options.wait_seconds <= 120:
            raise SetupError("--wait-seconds phải lớn hơn 0 và không quá 120 giây.")
        for path in (self.options.source / "install.py", self.options.source / "scripts/verify_wsl.py",
                     self.options.source / "devqueue/__main__.py"):
            if not path.is_file():
                raise SetupError(f"Checkout thiếu tệp bắt buộc: {path}")
        if len(os.fsencode(str(self.options.state_dir / "queue.sock"))) > 100:
            raise SetupError("Đường dẫn state quá dài cho Unix socket; chọn --state-dir ngắn hơn.")
        with tempfile.TemporaryDirectory(prefix="devqueue-setup-cwd-") as temporary:
            self.scratch = Path(temporary)
            self.emit("Đang kiểm tra Python, systemd user manager và cgroups trước khi cài...")
            self.doctor(installed=False)
            self.completed.append("preflight")
            self.systemctl = shutil.which("systemctl") or ""
            if not self.systemctl:
                raise SetupError("Không tìm thấy systemctl sau bước doctor.")
            properties = self.service_properties()
            unit_text = self.assert_owned_unit(properties)
            with policy_guard(self.home) as (acquired, metadata):
                if not acquired:
                    status = self.queue_status(installed=False)
                    self.assert_idle(status)
                    if metadata.get("state_dir") and Path(metadata["state_dir"]).resolve() != self.options.state_dir:
                        raise SetupError("Một bộ điều phối đang dùng --state-dir khác; dùng đúng cấu hình đang chạy.")
                    if properties["ActiveState"] != "active" or not self.installed_matches(unit_text):
                        raise SetupError(
                            "Daemon đang chạy nhưng bản cài/unit chưa trùng checkout đích. "
                            "Ngừng gửi tác vụ, đợi hàng đợi trống, chạy 'systemctl --user stop devqueue.service', "
                            "rồi chạy lại helper. Helper không cập nhật mã bên dưới daemon đang chạy."
                        )
                    self.doctor(installed=True)
                    self.assert_service_identity(status)
                    self.completed.append("existing idle service reused")
                    self.emit("Bản cài và dịch vụ đang chạy đã trùng checkout; giữ nguyên và kiểm tra lại.")
                    verified = self.verify()
                    automatic = self.enable_automatic_mode()
                    return Result(True, verified, self.launcher, self.options.state_dir, automatic)

                # While this lock is held, a production daemon cannot acquire the
                # policy and start using files that the installer is replacing.
                if properties["ActiveState"] not in ("inactive", "failed"):
                    raise SetupError("Dịch vụ đang chuyển trạng thái; đợi hoặc dừng dịch vụ khi hàng đợi trống rồi thử lại.")
                existing = self.queue_status(installed=False, allow_missing=True)
                if existing is not None:
                    self.assert_idle(existing)
                    raise SetupError("Có daemon ngoài dịch vụ đang chạy; dừng daemon đó khi rảnh rồi chạy lại helper.")
                self.assert_offline_clean(metadata)
                self.emit("Đang cài mã ứng dụng cho tài khoản hiện tại...")
                self.checked([
                    sys.executable, str(self.options.source / "install.py"),
                    "--prefix", str(self.options.prefix),
                ], timeout=60)
                self.completed.append("application installed")
                self.doctor(installed=True)
                self.completed.append("installed doctor passed")

            # Release only the deployment's lock; its existing metadata is intact.
            self.emit("Đang cài và khởi động dịch vụ systemd của người dùng...")
            self.checked(self.installed_cli + ["service-install"], installed=True, timeout=30)
            self.completed.append("service installed and start requested")
            status = self.wait_ready()
            self.assert_idle(status)
            self.completed.append("service ready")
            verified = self.verify()
            automatic = self.enable_automatic_mode()
            return Result(False, verified, self.launcher, self.options.state_dir, automatic)

    def collect_service_log(self) -> None:
        journal = shutil.which("journalctl")
        if journal:
            try:
                self.command([journal, "--user", "-u", SERVICE_NAME, "-n", "60", "--no-pager"], timeout=5)
            except (OSError, SetupError):
                pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, default=Path.home() / ".local")
    parser.add_argument("--state-dir", type=Path)
    parser.add_argument("--wait-seconds", type=float, default=30)
    parser.add_argument("--skip-verify", action="store_true", help="Start service without claiming kernel verification.")
    parser.add_argument("--no-auto", action="store_true", help="Keep explicit devq session/run; do not modify Bash startup.")
    args = parser.parse_args(argv)
    try:
        check_platform()
    except SetupError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    options = Options(
        source=Path(__file__).resolve().parents[1], prefix=args.prefix.expanduser().resolve(),
        state_dir=args.state_dir.expanduser().resolve() if args.state_dir else default_state_directory(),
        skip_verify=args.skip_verify, wait_seconds=args.wait_seconds, enable_auto=not args.no_auto,
    )
    descriptor, filename = tempfile.mkstemp(prefix="devqueue-setup-", suffix=".log")
    log_path = Path(filename)
    with os.fdopen(descriptor, "w", encoding="utf-8") as log:
        deployment = Deployment(options, Commands(log))
        try:
            result = deployment.run()
        except (SetupError, OSError, ValueError) as exc:
            log.write("\nDEPLOYMENT INCOMPLETE: " + str(exc) + "\n")
            if any(stage.startswith("service ") for stage in deployment.completed):
                deployment.collect_service_log()
            print(f"Chưa hoàn tất triển khai: {exc}", file=sys.stderr)
            if deployment.completed:
                print("Các bước đã hoàn tất: " + ", ".join(deployment.completed), file=sys.stderr)
            print(f"Log chi tiết: {log_path}", file=sys.stderr)
            print("Xem dịch vụ: systemctl --user status devqueue.service --no-pager", file=sys.stderr)
            return 1
    print("Dịch vụ DevQueue đã sẵn sàng." if result.verified else "Dịch vụ DevQueue đã sẵn sàng; bước xác nhận kernel đã được bỏ qua.")
    if result.auto_enabled:
        print("Tự động đã bật. Mở terminal Bash mới rồi chạy npm test, pytest, cargo build… như bình thường.")
    print(f"Lệnh: {result.launcher}")
    print(f"Trạng thái: {result.state_dir}")
    print(f"Log triển khai: {log_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
