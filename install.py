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
import subprocess
import sys
import tempfile
import uuid
import venv


APP_ID = "devqueue-wsl"
MARKER_NAME = ".devqueue-install"
LAUNCHER_MARKER = "# DevQueue managed launcher v2"
LEGACY_LAUNCHER_MARKERS = ("# DevQueue managed launcher v1",)
PYTHON_RECORD = "python-path"
# `python -m devqueue` would put the current directory first on sys.path, so running devq inside a
# source checkout imported the checkout instead of the installed app. Drop "" before importing.
BOOTSTRAP = (
    'import runpy, sys; sys.path[:] = [p for p in sys.path if p not in ("", ".")]; '
    'runpy.run_module("devqueue", run_name="__main__", alter_sys=True)'
)


def runtime_python(app_parent: Path) -> Path:
    """Interpreter of DevQueue's own venv, independent of any project virtualenv."""
    return app_parent / "venv" / "bin" / "python3"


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
            head = stream.read(256).splitlines()
            return any(marker in head for marker in (LAUNCHER_MARKER, *LEGACY_LAUNCHER_MARKERS))
    except (OSError, UnicodeError):
        return False


def make_launcher(app_dir: Path, python: Path | None = None) -> str:
    # Quote installation paths as shell literals. Never interpolate them as code.
    quoted_app = shlex.quote(str(app_dir))
    quoted_python = shlex.quote(str(python or runtime_python(app_dir.parent)))
    return (
        "#!/bin/sh\n"
        f"{LAUNCHER_MARKER}\n"
        f"DEVQUEUE_INSTALL_PATH={quoted_app}\n"
        'if [ -n "${PYTHONPATH:-}" ]; then\n'
        '    export PYTHONPATH="$DEVQUEUE_INSTALL_PATH:$PYTHONPATH"\n'
        "else\n"
        '    export PYTHONPATH="$DEVQUEUE_INSTALL_PATH"\n'
        "fi\n"
        f"exec {quoted_python} -c {shlex.quote(BOOTSTRAP)} \"$@\"\n"
    )


def _interpreter_version(python: Path) -> str | None:
    try:
        result = subprocess.run(
            [str(python), "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
            capture_output=True, text=True, timeout=20, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def ensure_runtime(app_parent: Path) -> Path:
    """Create (or repair) DevQueue's private venv from the real base interpreter.

    A venv created from inside another venv is based on the base interpreter, so the project
    virtualenv that happened to run the installer is never recorded. No pip, no packages.
    """
    venv_dir = app_parent / "venv"
    python = runtime_python(app_parent)
    wanted = "%d.%d" % sys.version_info[:2]
    if _interpreter_version(python) == wanted:
        return python
    if venv_dir.is_symlink() or (venv_dir.exists() and not venv_dir.is_dir()):
        raise RuntimeError(f"Refusing to replace an unexpected runtime path: {venv_dir}")
    venv.EnvBuilder(system_site_packages=False, clear=venv_dir.exists(), symlinks=True,
                    with_pip=False).create(venv_dir)
    if _interpreter_version(python) != wanted:
        raise RuntimeError(f"The private Python runtime is not usable: {python}")
    return python


def write_python_record(app_parent: Path, python: Path) -> None:
    """Let shims notice a broken interpreter before they hand a command to devq."""
    descriptor, name = tempfile.mkstemp(prefix=".python-path-", dir=app_parent)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write(str(python) + "\n")
    os.chmod(name, 0o644)
    os.replace(name, app_parent / PYTHON_RECORD)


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

        python = ensure_runtime(app_parent)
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
                    stream.write(make_launcher(app_dir, python))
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
                write_python_record(app_parent, python)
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
