from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "prune_merged_branches.sh"

STUB_GH = """#!/usr/bin/env bash
# Stub gh: repo view -> main; pr list --state merged -> $MERGED;
# pr list --state open --head/--base X -> số PR nếu X = $OPEN_HEAD/$OPEN_BASE; X = $FAIL_HEAD/$FAIL_BASE -> lỗi.
state="" head="" base=""
while [ $# -gt 0 ]; do
  case "$1" in
    repo) echo main; exit 0 ;;
    --state) state=$2; shift ;;
    --head) head=$2; shift ;;
    --base) base=$2; shift ;;
  esac
  shift
done
if { [ -n "$head" ] && [ "$head" = "$FAIL_HEAD" ]; } || { [ -n "$base" ] && [ "$base" = "$FAIL_BASE" ]; }; then
  echo "gh: lỗi giả" >&2; exit 1
fi
if [ "$state" = merged ]; then printf '%b' "$MERGED"
elif [ -n "$head" ] && [ "$head" = "$OPEN_HEAD" ]; then echo 7
elif [ -n "$base" ] && [ "$base" = "$OPEN_BASE" ]; then echo 8
fi
exit 0
"""


def run(*command: str, cwd: Path, env: dict | None = None) -> str:
    result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, encoding="utf-8", check=True)
    return result.stdout.strip()


class PruneMergedBranchesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.remote, self.repo = root / "remote.git", root / "work"
        run("git", "init", "-q", "--bare", "-b", "main", str(self.remote), cwd=root)
        run("git", "clone", "-q", str(self.remote), str(self.repo), cwd=root)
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
        self.merged: list[tuple[str, str]] = []
        for name in ("done", "moved", "busy"):
            run("git", "checkout", "-q", "-b", name, "main", cwd=self.repo)
            run("git", "commit", "-q", "--allow-empty", "-m", name, cwd=self.repo)
            self.merged.append((name, run("git", "rev-parse", "HEAD", cwd=self.repo)))
            run("git", "push", "-q", "origin", name, cwd=self.repo)
        run("git", "checkout", "-q", "moved", cwd=self.repo)
        run("git", "commit", "-q", "--allow-empty", "-m", "after merge", cwd=self.repo)
        run("git", "push", "-q", "origin", "moved", cwd=self.repo)
        run("git", "checkout", "-q", "main", cwd=self.repo)

    def prune(self, *arguments: str, **extra_env: str) -> subprocess.CompletedProcess[str]:
        merged = "".join(f"{name}\\t{sha}\\n" for name, sha in self.merged)
        env = {
            **os.environ, "GH": str(self.stub), "MERGED": merged,
            "OPEN_HEAD": "busy", "OPEN_BASE": "", "FAIL_HEAD": "", "FAIL_BASE": "", **extra_env,
        }
        return subprocess.run(
            ["bash", "scripts/prune_merged_branches.sh", *arguments],
            cwd=self.repo, env=env, capture_output=True, encoding="utf-8", check=False,
        )

    def remote_branches(self) -> set[str]:
        lines = run("git", "ls-remote", "--heads", "origin", cwd=self.repo).splitlines()
        return {line.split("refs/heads/")[1] for line in lines}

    def local_branches(self) -> set[str]:
        return set(run("git", "branch", "--format=%(refname:short)", cwd=self.repo).split())

    def test_dry_run_changes_nothing(self) -> None:
        result = self.prune()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("sẽ xóa  origin/done", result.stdout)
        self.assertNotIn("CẢNH BÁO", result.stderr)
        self.assertEqual(self.remote_branches(), {"main", "done", "moved", "busy"})

    def test_dry_run_keeps_remote_tracking_refs(self) -> None:
        run("git", "branch", "-D", "busy", cwd=self.remote)  # origin/busy cục bộ thành ref cũ
        before = run("git", "for-each-ref", "refs/remotes", cwd=self.repo)
        self.assertIn("refs/remotes/origin/busy", before)
        self.assertEqual(self.prune().returncode, 0)
        self.assertEqual(run("git", "for-each-ref", "refs/remotes", cwd=self.repo), before)
        self.assertEqual(self.prune("--apply").returncode, 0)
        self.assertNotIn("refs/remotes/origin/busy", run("git", "for-each-ref", "refs/remotes", cwd=self.repo))

    def test_apply_deletes_only_exact_merged_heads(self) -> None:
        result = self.prune("--apply")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.remote_branches(), {"main", "moved", "busy"})
        self.assertIn("có commit sau khi merge", result.stdout)
        self.assertIn("còn PR mở", result.stdout)
        self.assertEqual(self.local_branches(), {"main", "moved", "busy"})

    def test_branch_with_several_merged_prs_is_handled_once(self) -> None:
        self.merged.append(("moved", run("git", "rev-parse", "moved", cwd=self.repo)))
        self.merged.append(self.merged[0])  # done xuất hiện hai lần
        result = self.prune("--apply")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.remote_branches(), {"main", "busy"})
        self.assertEqual(result.stdout.count("đã xóa  origin/moved"), 1)
        self.assertEqual(result.stdout.count("đã xóa  origin/done"), 1)
        self.assertNotIn("có commit sau khi merge", result.stdout)

    def test_stacked_pr_base_is_kept(self) -> None:
        result = self.prune("--apply", OPEN_BASE="done")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("giữ     done (là base của PR mở)", result.stdout)
        self.assertIn("done", self.remote_branches())
        self.assertIn("done", self.local_branches())

    def test_gh_failure_keeps_branch_and_exits_nonzero(self) -> None:
        for variable in ("FAIL_HEAD", "FAIL_BASE"):
            with self.subTest(variable=variable):
                result = self.prune("--apply", **{variable: "done"})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("LỖI    done (gh lỗi khi kiểm PR mở, giữ nhánh)", result.stderr)
                self.assertIn("done", self.remote_branches())
                self.assertIn("done", self.local_branches())

    def test_failed_deletion_exits_nonzero(self) -> None:
        hook = self.remote / "hooks" / "pre-receive"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        result = self.prune("--apply")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("LỖI    origin/done", result.stderr)
        self.assertIn("done", self.remote_branches())

    def test_current_branch_and_default_branch_are_never_deleted(self) -> None:
        run("git", "checkout", "-q", "done", cwd=self.repo)
        self.merged.append(("main", run("git", "rev-parse", "main", cwd=self.repo)))
        result = self.prune("--apply")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("giữ     done (đang checkout)", result.stdout)
        self.assertLessEqual({"main", "done"}, self.remote_branches())
        self.assertNotRegex(result.stdout, r"xóa\s+(origin/)?main\b")
        self.assertLessEqual({"main", "done"}, self.local_branches())

    def test_warns_when_merged_list_reaches_limit(self) -> None:
        self.merged = [("main", run("git", "rev-parse", "main", cwd=self.repo))] * 300
        result = self.prune()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("CẢNH BÁO: gh trả đủ 300 PR đã merge", result.stderr)

    def test_help_prints_only_header_comment(self) -> None:
        header = []
        for line in SCRIPT.read_text(encoding="utf-8").splitlines()[1:]:
            if not line.startswith("#"):
                break
            header.append(line[2:] if line.startswith("# ") else line[1:])
        result = self.prune("--help")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.splitlines(), header)
        self.assertNotIn("set -uo", result.stdout)


if __name__ == "__main__":
    unittest.main()
