from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from devqueue.resources import (
    GIB,
    MIB,
    MemoryPolicy,
    calculate_memory_budget,
    memory_effective_limits,
    parse_size,
)


class SizeParserTests(unittest.TestCase):
    def test_binary_units_fractions_and_zero_reserve(self) -> None:
        expected = {
            "512M": 512 * MIB,
            "4G": 4 * GIB,
            "4GiB": 4 * GIB,
            " 1.5 gib ": GIB + GIB // 2,
            "1.5K": 1536,
            ".5MiB": MIB // 2,
            "0.1G": 107374182,
            "123": 123,
            "0": 0,
        }
        for value, size in expected.items():
            with self.subTest(value=value):
                self.assertEqual(parse_size(value), size)

    def test_ambiguous_or_invalid_sizes_fail(self) -> None:
        for value in ("", "-1G", "70%", "NaN", "Infinity", "1e9", "4watts", "1.2.3G", ".5B", "8EiB"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_size(value)


class MemoryBudgetTests(unittest.TestCase):
    def test_common_unused_headroom_is_preserved(self) -> None:
        snapshot = calculate_memory_budget(
            1000 * MIB, 600 * MIB, common_usage=100 * MIB, reserve=100 * MIB
        )
        self.assertEqual(snapshot["budget"], 900 * MIB)
        self.assertEqual(snapshot["heavy_cap"], 630 * MIB)
        self.assertEqual(snapshot["common_cap"], 270 * MIB)
        self.assertEqual(snapshot["common_unused"], 170 * MIB)
        self.assertEqual(snapshot["allocatable"], 330 * MIB)
        self.assertEqual(snapshot["reason"], "")

    def test_common_over_budget_blocks_admission_without_reducing_existing_memory(self) -> None:
        snapshot = calculate_memory_budget(
            1000 * MIB, 900 * MIB, common_usage=400 * MIB, reserve=100 * MIB
        )
        self.assertEqual(snapshot["common_usage"], 400 * MIB)
        self.assertEqual(snapshot["allocatable"], 0)
        self.assertIn("will not be reclaimed", snapshot["reason"])

    def test_ancestor_limit_sets_total_and_headroom_is_subtracted_only_once(self) -> None:
        snapshot = calculate_memory_budget(
            16 * GIB,
            14 * GIB,
            ancestor_limit=5 * GIB,
            ancestor_headroom=3 * GIB,
            reserve=GIB,
        )
        self.assertEqual(snapshot["total"], 5 * GIB)
        self.assertEqual(snapshot["available"], 3 * GIB)
        self.assertEqual(snapshot["budget"], 4 * GIB)
        self.assertEqual(snapshot["allocatable"], 3 * GIB - GIB - snapshot["common_cap"])

    def test_whichever_available_limit_is_lower_wins(self) -> None:
        common_cap = calculate_memory_budget(20 * GIB, 20 * GIB, reserve=GIB)["common_cap"]
        for available, ancestor_headroom in ((2 * GIB, 10 * GIB), (10 * GIB, 2 * GIB)):
            with self.subTest(available=available, ancestor_headroom=ancestor_headroom):
                snapshot = calculate_memory_budget(
                    20 * GIB, available, ancestor_headroom=ancestor_headroom,
                    common_usage=common_cap, reserve=GIB,
                )
                self.assertEqual(snapshot["allocatable"], GIB)

    def test_default_reserve_is_larger_of_512mib_or_ten_percent(self) -> None:
        self.assertEqual(calculate_memory_budget(4 * GIB, 4 * GIB)["reserve"], 512 * MIB)
        self.assertEqual(calculate_memory_budget(16 * GIB, 16 * GIB)["reserve"], 16 * GIB // 10)
        self.assertEqual(calculate_memory_budget(4 * GIB, 4 * GIB, reserve=0)["reserve"], 0)

    def test_shortage_never_produces_negative_or_over_cap_grants(self) -> None:
        snapshot = calculate_memory_budget(4 * GIB, 100 * MIB)
        self.assertEqual(snapshot["allocatable"], 0)
        self.assertIn("Waiting", snapshot["reason"])
        tiny = calculate_memory_budget(100 * MIB, 100 * MIB)
        self.assertEqual(tiny["budget"], 0)
        self.assertEqual(tiny["allocatable"], 0)


class LiveMemoryPolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.proc = self.root / "proc"
        (self.proc / "self").mkdir(parents=True)
        self.cgroups = self.root / "cgroup"
        self.cgroups.mkdir()
        (self.cgroups / "cgroup.controllers").write_text("cpu memory pids\n")
        self.membership("/user.slice/daemon.service")
        self.meminfo(16 * GIB, 12 * GIB)
        self.policy = MemoryPolicy(reserve_bytes=GIB, proc_dir=self.proc, cgroup_root=self.cgroups)

    def membership(self, relative: str) -> Path:
        (self.proc / "self" / "cgroup").write_text(f"0::{relative}\n")
        path = self.cgroups / relative.lstrip("/")
        path.mkdir(parents=True, exist_ok=True)
        return path

    def meminfo(self, total: int, available: int) -> None:
        (self.proc / "meminfo").write_text(
            f"MemTotal: {total // 1024} kB\nMemAvailable: {available // 1024} kB\n"
        )

    def limit(self, relative: str, maximum: int | str, current: int) -> Path:
        path = self.cgroups / relative.lstrip("/")
        path.mkdir(parents=True, exist_ok=True)
        (path / "memory.max").write_text(str(maximum))
        (path / "memory.current").write_text(str(current))
        return path

    def test_different_ancestors_can_determine_total_and_remaining_headroom(self) -> None:
        self.limit("/user.slice", 8 * GIB, 3 * GIB)
        self.limit("/", 12 * GIB, 11 * GIB)
        self.assertEqual(
            memory_effective_limits(proc_dir=self.proc, cgroup_root=self.cgroups),
            (8 * GIB, GIB),
        )
        snapshot = self.policy.snapshot()
        self.assertEqual(snapshot["total"], 8 * GIB)
        self.assertEqual(snapshot["available"], GIB)
        self.assertEqual(snapshot["allocatable"], 0)

    def test_private_common_lane_limit_is_not_used_as_whole_machine_budget(self) -> None:
        self.membership("/user.slice/devqueue.slice/devqueue-common.slice/session.scope")
        self.limit("/user.slice", 8 * GIB, 2 * GIB)
        self.limit("/user.slice/devqueue.slice", 2 * GIB, GIB)
        self.limit("/user.slice/devqueue.slice/devqueue-common.slice", 64 * MIB, 63 * MIB)
        limit, headroom = memory_effective_limits(proc_dir=self.proc, cgroup_root=self.cgroups)
        self.assertEqual((limit, headroom), (8 * GIB, 6 * GIB))

    def test_memory_already_granted_to_other_heavy_jobs_is_not_granted_again(self) -> None:
        granted, reason = self.policy.admit(6 * GIB, committed=5 * GIB)
        self.assertIsNone(granted)
        self.assertIn("already granted to other heavy jobs", reason)
        self.assertEqual(self.policy.admit(6 * GIB, committed=0), (6 * GIB, ""))

    def test_job_without_a_request_gets_its_share_of_the_heavy_lane(self) -> None:
        alone, _ = self.policy.admit(None, slots=1)
        shared, _ = self.policy.admit(None, slots=2)
        self.assertEqual(alone, 6 * GIB + GIB // 2)
        self.assertEqual(shared, 5 * GIB + GIB // 4)

    def test_live_sampling_waits_then_admits_after_memory_is_released(self) -> None:
        self.meminfo(16 * GIB, 2 * GIB)
        granted, reason = self.policy.admit(GIB)
        self.assertIsNone(granted)
        self.assertIn("Waiting", reason)
        self.meminfo(16 * GIB, 12 * GIB)
        self.assertEqual(self.policy.admit(GIB), (GIB, ""))

    def test_automatic_grants_require_minimum_but_small_explicit_request_can_fit(self) -> None:
        self.meminfo(1000 * MIB, 500 * MIB)
        policy = MemoryPolicy(reserve_bytes=100 * MIB, proc_dir=self.proc, cgroup_root=self.cgroups)
        self.assertEqual(policy.snapshot()["allocatable"], 130 * MIB)
        granted, reason = policy.admit(None)
        self.assertIsNone(granted)
        self.assertIn("automatic jobs require", reason)
        self.assertEqual(policy.admit(64 * MIB), (64 * MIB, ""))

    def test_requested_memory_over_lane_cap_is_impossible(self) -> None:
        snapshot = self.policy.snapshot()
        granted, reason = self.policy.admit(snapshot["heavy_cap"] + 1)
        self.assertIsNone(granted)
        self.assertIn("exceeds the heavy-lane cap", reason)

    def test_unreadable_finite_ancestor_allowance_fails_closed(self) -> None:
        path = self.limit("/user.slice", 8 * GIB, 3 * GIB)
        (path / "memory.current").unlink()
        snapshot = self.policy.snapshot()
        self.assertIsNotNone(snapshot["error"])
        self.assertEqual(snapshot["allocatable"], 0)
        granted, reason = self.policy.admit(GIB)
        self.assertIsNone(granted)
        self.assertIn("could not be checked", reason)

    def test_missing_memavailable_and_invalid_cgroup_paths_fail_closed(self) -> None:
        (self.proc / "meminfo").write_text("MemTotal: 16777216 kB\n")
        self.assertIsNotNone(self.policy.snapshot()["error"])
        self.meminfo(16 * GIB, 12 * GIB)
        (self.proc / "self" / "cgroup").write_text("0::/../../outside\n")
        self.assertIsNotNone(self.policy.snapshot()["error"])

    def test_policy_does_not_change_existing_memory_limit_files(self) -> None:
        path = self.limit("/user.slice", 8 * GIB, 3 * GIB)
        original_maximum = (path / "memory.max").read_bytes()
        original_current = (path / "memory.current").read_bytes()
        self.policy.admit(None, common_usage=5 * GIB)
        self.assertEqual((path / "memory.max").read_bytes(), original_maximum)
        self.assertEqual((path / "memory.current").read_bytes(), original_current)


if __name__ == "__main__":
    unittest.main()
