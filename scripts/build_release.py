#!/usr/bin/env python3
"""Build reproducible source archives from one committed Git tree, not local files."""
from __future__ import annotations

import argparse
import ast
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


def git(source: Path, *arguments: str) -> bytes:
    result = subprocess.run(
        ["git", "-C", str(source), *arguments], capture_output=True, check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace").strip() or "git failed")
    return result.stdout


def version_at(source: Path, commit: str) -> str:
    tree = ast.parse(git(source, "show", f"{commit}:devqueue/__init__.py").decode("utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "__version__" for target in node.targets
        ):
            version = ast.literal_eval(node.value)
            if isinstance(version, str) and re.fullmatch(r"\d+\.\d+\.\d+(?:[a-zA-Z0-9.-]+)?", version):
                return version
    raise RuntimeError("The committed tree has no supported DevQueue version.")


def build(source: Path, output: Path, ref: str = "HEAD") -> dict:
    source, output = source.resolve(), output.resolve()
    commit = git(source, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode().strip()
    if not re.fullmatch(r"[a-f0-9]{40,64}", commit):
        raise RuntimeError("Git did not return a full commit ID.")
    version = version_at(source, commit)
    stem = f"X-DevQueu-{version}"
    output.mkdir(parents=True, exist_ok=True)
    zip_path = output / f"{stem}.zip"
    tar_path = output / f"{stem}.tar.gz"
    zip_path.write_bytes(git(source, "archive", "--format=zip", f"--prefix={stem}/", commit))
    tar_bytes = git(source, "archive", "--format=tar", f"--prefix={stem}/", commit)
    # Suppress the gzip filename and wall clock timestamp for repeatable output.
    with tar_path.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as archive:
            archive.write(tar_bytes)
    artifacts = [
        {"name": path.name, "size_bytes": path.stat().st_size,
         "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        for path in (zip_path, tar_path)
    ]
    manifest = {
        "project": "X-DevQueu", "version": version, "commit": commit,
        "artifacts": artifacts,
        "installation": "python3 scripts/setup_wsl.py",
    }
    manifest_path = output / "release-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    checksum_lines = [f"{item['sha256']}  {item['name']}" for item in artifacts]
    checksum_lines.append(f"{hashlib.sha256(manifest_path.read_bytes()).hexdigest()}  {manifest_path.name}")
    (output / "SHA256SUMS").write_text("\n".join(checksum_lines) + "\n", encoding="ascii")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output-dir", type=Path, default=Path("dist"))
    parser.add_argument("--ref", default="HEAD", help="Commit or ref to archive; local changes are excluded.")
    arguments = parser.parse_args()
    try:
        manifest = build(arguments.source, arguments.output_dir, arguments.ref)
    except (OSError, RuntimeError, SyntaxError, ValueError) as exc:
        print(f"Release build failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
