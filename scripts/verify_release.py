#!/usr/bin/env python3
"""Verify checksums and smoke-install one committed release in a temporary prefix."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import subprocess
import sys
import tempfile
import zipfile


def verify(directory: Path) -> dict:
    directory = directory.resolve()
    manifest = json.loads((directory / "release-manifest.json").read_text(encoding="utf-8"))
    for item in manifest["artifacts"]:
        name = item["name"]
        if Path(name).name != name:
            raise RuntimeError("An artifact name is not a filename.")
        data = (directory / name).read_bytes()
        if len(data) != item["size_bytes"] or hashlib.sha256(data).hexdigest() != item["sha256"]:
            raise RuntimeError(f"Checksum or size mismatch: {name}")
    archive_name = next(item["name"] for item in manifest["artifacts"] if item["name"].endswith(".zip"))
    with tempfile.TemporaryDirectory(prefix="devqueue-release-check-") as temporary:
        temporary = Path(temporary)
        source = temporary / "extracted"
        with zipfile.ZipFile(directory / archive_name) as archive:
            for entry in archive.infolist():
                path = PurePosixPath(entry.filename)
                if path.is_absolute() or ".." in path.parts or "\\" in entry.filename:
                    raise RuntimeError("Unsafe archive path.")
                if stat.S_ISLNK(entry.external_attr >> 16):
                    raise RuntimeError("Release archives must not contain symlinks.")
            archive.extractall(source)
        app_source = source / f"X-DevQueu-{manifest['version']}"
        required = ["install.py", "scripts/setup_wsl.py", "scripts/verify_wsl.py",
                    "devqueue/dashboard.html", "README.md", "docs/WSL_DEPLOYMENT.md",
                    "docs/AUTO_MODE.md", "devqueue/auto_cli.py", "devqueue/integration.py",
                    "devqueue/autorun.py", "scripts/verify_auto.py", "devqueue/widget.py"]
        for name in required:
            if not (app_source / name).is_file():
                raise RuntimeError(f"Release is missing {name}")
        prefix = temporary / "installation with spaces"
        subprocess.run([sys.executable, str(app_source / "install.py"), "--prefix", str(prefix)],
                       cwd=temporary, check=True, capture_output=True, text=True, timeout=30)
        launcher = prefix / "bin/devq"
        # Empty cwd avoids importing the checkout instead of the installed app.
        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        version = subprocess.run([str(launcher), "--version"], cwd=temporary, env=env,
                                 check=True, capture_output=True, text=True, timeout=10).stdout.strip()
        if version != f"DevQueue {manifest['version']}":
            raise RuntimeError(f"Installed version differs from the release manifest: {version}")
        subprocess.run([str(launcher), "--help"], cwd=temporary, env=env,
                       check=True, capture_output=True, text=True, timeout=10)
        subprocess.run([str(launcher), "auto", "--help"], cwd=temporary, env=env,
                       check=True, capture_output=True, text=True, timeout=10)
        if not (prefix / "share/devqueue/app/devqueue/dashboard.html").is_file():
            raise RuntimeError("The installed dashboard asset is missing.")
    return {"verified": True, "version": manifest["version"], "commit": manifest["commit"],
            "checks": ["sha256", "required_files", "temporary_install", "launcher_version", "cli_help", "dashboard_asset"]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=Path("dist"))
    arguments = parser.parse_args()
    try:
        report = verify(arguments.directory)
    except (OSError, ValueError, KeyError, StopIteration, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"Release verification failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
