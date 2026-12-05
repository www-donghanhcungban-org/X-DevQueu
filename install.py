#!/usr/bin/env python3
"""Install DevQueue for the current Linux user without pip or sudo."""

from __future__ import annotations

import argparse
import ast
import fcntl
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import tempfile
import uuid


APP_ID = "devqueue-wsl"
MARKER_NAME = ".devqueue-install"
LAUNCHER_MARKER = "# DevQueue managed launcher v1"


def owned_app(path: Path) -> bool:
    if path.is_symlink() or not path.is_dir():
        return False
    try:
        marker = json.loads((path / MARKER_NAME).read_text(encoding="utf-8"))
        return marker.get("app_id") == APP_ID and marker.get("format") == 1
    except (OSError, ValueError, AttributeError):
        return False


def owned_launcher(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    try:
        with path.open("r", encoding="utf-8") as stream:
            return LAUNCHER_MARKER in stream.read(256).splitlines()
    except (OSError, UnicodeError):
        return False


def make_launcher(app_dir: Path) -> str:
    # Quote installation paths as shell literals. Never interpolate them as code.
    quoted_app = shlex.quote(str(app_dir))
    quoted_python = shlex.quote(sys.executable)
    return (
        "#!/bin/sh\n"
        f"{LAUNCHER_MARKER}\n"
        f"DEVQUEUE_INSTALL_PATH={quoted_app}\n"
        'if [ -n "${PYTHONPATH:-}" ]; then\n'
        '    export PYTHONPATH="$DEVQUEUE_INSTALL_PATH:$PYTHONPATH"\n'
        "else\n"
        '    export PYTHONPATH="$DEVQUEUE_INSTALL_PATH"\n'
        "fi\n"
        f'exec {quoted_python} -m devqueue "$@"\n'
    )


def install(prefix: Path, source: Path) -> tuple[Path, Path]:
    package_dir = source / "devqueue"
    if not (package_dir / "__main__.py").is_file():
        raise RuntimeError("The extracted package is incomplete: devqueue/__main__.py is missing.")

    prefix = prefix.expanduser().resolve()
    app_parent = prefix / "share" / "devqueue"
    app_dir = app_parent / "app"
    bin_dir = prefix / "bin"
    launcher = bin_dir / "devq"
    app_parent.mkdir(parents=True, exist_ok=True)
    bin_dir.mkdir(parents=True, exist_ok=True)

    lock_flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    lock_fd = os.open(app_parent / ".install.lock", lock_flags, 0o600)
    with os.fdopen(lock_fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (app_dir.exists() or app_dir.is_symlink()) and not owned_app(app_dir):
            raise RuntimeError(f"Refusing to replace an unrelated application directory: {app_dir}")
        if (launcher.exists() or launcher.is_symlink()) and not owned_launcher(launcher):
            raise RuntimeError(f"Refusing to replace an unrelated executable: {launcher}")

        with tempfile.TemporaryDirectory(prefix=".install-stage-", dir=app_parent) as tmp:
            stage = Path(tmp) / "app"
            stage.mkdir()
            shutil.copytree(
                package_dir,
                stage / "devqueue",
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
            )
            for python_file in (stage / "devqueue").rglob("*.py"):
                ast.parse(python_file.read_text(encoding="utf-8"), filename=str(python_file))
            for filename in ("README.md", "LICENSE"):
                if (source / filename).is_file():
                    shutil.copy2(source / filename, stage / filename)
            if (source / "examples").is_dir():
                shutil.copytree(source / "examples", stage / "examples")
            (stage / MARKER_NAME).write_text(
                json.dumps({"app_id": APP_ID, "format": 1}, indent=2) + "\n",
                encoding="utf-8",
            )

            launcher_fd, launcher_tmp_name = tempfile.mkstemp(prefix=".devq-stage-", dir=bin_dir)
            launcher_tmp = Path(launcher_tmp_name)
            try:
                with os.fdopen(launcher_fd, "w", encoding="utf-8") as stream:
                    stream.write(make_launcher(app_dir))
                    stream.flush()
                    os.fsync(stream.fileno())
                launcher_tmp.chmod(0o755)
                backup = app_parent / f".app-backup-{uuid.uuid4().hex}"
                old_app_moved = False
                new_app_installed = False
                try:
                    if app_dir.exists():
                        os.replace(app_dir, backup)
                        old_app_moved = True
                    os.replace(stage, app_dir)
                    new_app_installed = True
                    os.replace(launcher_tmp, launcher)
                except BaseException:
                    # Only remove the fresh staged directory owned by this installation.
                    if new_app_installed:
                        shutil.rmtree(app_dir)
                    if old_app_moved:
                        os.replace(backup, app_dir)
                    raise
                if old_app_moved:
                    shutil.rmtree(backup)
            finally:
                launcher_tmp.unlink(missing_ok=True)
    return app_dir, launcher


def main() -> int:
    parser = argparse.ArgumentParser(description="Install DevQueue for the current Linux user.")
    parser.add_argument(
        "--prefix", type=Path, default=Path.home() / ".local",
        help="installation prefix; default: ~/.local",
    )
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("Run this installer inside Ubuntu/WSL, not Windows Python.")
    if sys.version_info < (3, 10):
        parser.error("Python 3.10 or newer is required.")
    try:
        app_dir, launcher = install(args.prefix, Path(__file__).resolve().parent)
    except (OSError, RuntimeError, SyntaxError, ValueError) as exc:
        print(f"Installation failed: {exc}", file=sys.stderr)
        return 1
    print(f"Installed DevQueue application: {app_dir}")
    print(f"Installed command: {launcher}")
    print("Existing job state and configuration were preserved. No service was started.")
    print("Next, run:")
    print(f"  {shlex.quote(str(launcher))} doctor")
    print(f"  {shlex.quote(str(launcher))} service-install")
    print("If devq is not on PATH, add this directory to your shell PATH:")
    print(f"  {launcher.parent}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
