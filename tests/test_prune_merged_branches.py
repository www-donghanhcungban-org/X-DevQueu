from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "prune_merged_branches.sh"

STUB_GH = """#!/usr/bin/env bash
# Stub gh: repo view -> main; pr list --state merged -> $MERGED; pr list --state open --head X -> $OPEN_<X>
if [ "$1 $2" = "repo view" ]; then echo main
elif [ "$1 $2 $3 $4" = "pr list --state merged" ]; then printf '%b' "$MERGED"
elif [ "$1 $2 $3 $4" = "pr list --state open" ]; then [ "$5 $6" = "--head $OPEN_BRANCH" ] && echo 7
fi
exit 0
"""


def run(*command: str, cwd: Path, env: dict | None = None) -> str:
    result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, check=True)
    return result.stdout.strip()


class PruneMergedBranchesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        remote, self.repo = root / "remote.git", root / "work"
        run("git", "init", "-q", "--bare", "-b", "main", str(remote), cwd=root)
        run("git", "clone", "-q", str(remote), str(self.repo), cwd=root)
        for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false")):
            run("git", "config", key, value, cwd=self.repo)
        run("git", "commit", "-q", "--allow-empty", "-m", "base", cwd=self.repo)
        run("git", "push", "-q", "origin", "main", cwd=self.repo)
        (self.repo / "scripts").mkdir()
        (self.repo / "scripts" / "prune_merged_branches.sh").write_text(SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
        stub = root / "gh"
        stub.write_text(STUB_GH, encoding="utf-8")
        stub.chmod(0o755)
        self.stub = stub
        self.shas: dict[str, str] = {}
        for name in ("done", "moved", "busy"):
            run("git", "checkout", "-q", "-b", name, "main", cwd=self.repo)
            run("git", "commit", "-q", "--allow-empty", "-m", name, cwd=self.repo)
            self.shas[name] = run("git", "rev-parse", "HEAD", cwd=self.repo)
            run("git", "push", "-q", "origin", name, cwd=self.repo)
        run("git", "checkout", "-q", "moved", cwd=self.repo)
        run("git", "commit", "-q", "--allow-empty", "-m", "after merge", cwd=self.repo)
        run("git", "push", "-q", "origin", "moved", cwd=self.repo)
        run("git", "checkout", "-q", "main", cwd=self.repo)

    def prune(self, *arguments: str) -> str:
        merged = "".join(f"{name}\\t{sha}\\n" for name, sha in self.shas.items())
        env = {**os.environ, "GH": str(self.stub), "MERGED": merged, "OPEN_BRANCH": "busy"}
        return run("bash", "scripts/prune_merged_branches.sh", *arguments, cwd=self.repo, env=env)

    def remote_branches(self) -> set[str]:
        lines = run("git", "ls-remote", "--heads", "origin", cwd=self.repo).splitlines()
        return {line.split("refs/heads/")[1] for line in lines}

    def test_dry_run_changes_nothing(self) -> None:
        output = self.prune()
        self.assertIn("sẽ xóa  origin/done", output)
        self.assertEqual(self.remote_branches(), {"main", "done", "moved", "busy"})

    def test_apply_deletes_only_exact_merged_heads(self) -> None:
        output = self.prune("--apply")
        self.assertEqual(self.remote_branches(), {"main", "moved", "busy"})
        self.assertIn("có commit sau khi merge", output)
        self.assertIn("còn PR mở", output)
        local = run("git", "branch", "--format=%(refname:short)", cwd=self.repo).split()
        self.assertEqual(set(local), {"main", "moved", "busy"})

    def test_current_branch_and_default_branch_are_never_deleted(self) -> None:
        run("git", "checkout", "-q", "done", cwd=self.repo)
        self.shas["main"] = run("git", "rev-parse", "main", cwd=self.repo)
        output = self.prune("--apply")
        self.assertIn("đang checkout", output)
        self.assertIn("main", self.remote_branches())
        self.assertIn("done", run("git", "branch", "--format=%(refname:short)", cwd=self.repo).split())


if __name__ == "__main__":
    unittest.main()
