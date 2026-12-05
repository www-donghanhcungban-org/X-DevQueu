"""Error paths of memory admission and argument classification."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from devqueue import autorun, resources
from devqueue.resources import MemoryPolicy, ResourceReadError, calculate_memory_budget, memory_effective_limits, parse_size

GIB = 1024 ** 3


class Fake:
    """A throw-away /proc and cgroup v2 tree."""
    def __init__(self, test, total_kb=32 * 1024 * 1024, available_kb=24 * 1024 * 1024, membership="0::/user.slice"):
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.proc, self.cgroup = root / "proc", root / "cgroup"
        (self.proc / "self").mkdir(parents=True)
        self.cgroup.mkdir()
        (self.cgroup / "cgroup.controllers").write_text("cpu memory\n")
        (self.cgroup / "user.slice").mkdir()
        (self.proc / "meminfo").write_text(f"MemTotal: {total_kb} kB\nMemAvailable: {available_kb} kB\nOther: x\n")
        (self.proc / "self/cgroup").write_text(membership + "\n")


class ParseAndBudgetTests(unittest.TestCase):
    def test_parse_size_rejects_non_strings_and_oversized_input(self):
        for value in (5, None, "1" * 200):
            with self.subTest(str(value)[:10]), self.assertRaises(ValueError):
                parse_size(value)
        self.assertEqual(parse_size("1.5GiB"), int(1.5 * GIB))

    def test_budget_input_validation(self):
        with self.assertRaisesRegex(ValueError, "nonnegative"):
            calculate_memory_budget(-1, 1)
        with self.assertRaisesRegex(ValueError, "positive"):
            calculate_memory_budget(GIB, GIB, min_job_bytes=0)
        with self.assertRaisesRegex(ValueError, "positive"):
            MemoryPolicy(min_job_bytes=0)


class MeminfoAndCgroupTests(unittest.TestCase):
    def test_meminfo_failures(self):
        fake = Fake(self)
        (fake.proc / "meminfo").unlink()
        with self.assertRaisesRegex(ResourceReadError, "Cannot read /proc/meminfo"):
            resources._memory_info(fake.proc)
        for text in ("MemTotal: 5 MB\nMemAvailable: 1 kB\n", "MemTotal: abc kB\nMemAvailable: 1 kB\n",
                     "MemTotal: 5 kB\n", "no colon here\n"):
            with self.subTest(text):
                (fake.proc / "meminfo").write_text(text)
                with self.assertRaises(ResourceReadError):
                    resources._memory_info(fake.proc)

    def limits(self, fake, **kwargs):
        return memory_effective_limits(proc_dir=fake.proc, cgroup_root=fake.cgroup, **kwargs)

    def test_cgroup_discovery_failures(self):
        fake = Fake(self)
        self.assertEqual(self.limits(fake), (None, None))
        (fake.cgroup / "cgroup.controllers").unlink()
        with self.assertRaisesRegex(ResourceReadError, "cgroup v2 hierarchy"):
            self.limits(fake)
        (fake.cgroup / "cgroup.controllers").write_text("cpu\n")
        (fake.proc / "self/cgroup").unlink()
        with self.assertRaisesRegex(ResourceReadError, "Cannot read current cgroup"):
            self.limits(fake)
        for membership, message in (("1:name=x:/a", "not found"), ("0::relative", "not found"), ("0::/../escape", "Invalid cgroup")):
            with self.subTest(membership):
                (fake.proc / "self/cgroup").write_text(membership + "\n")
                with self.assertRaisesRegex(ResourceReadError, message):
                    self.limits(fake)

    def test_explicit_current_cgroup_is_validated(self):
        fake = Fake(self)
        self.assertEqual(self.limits(fake, current_cgroup=fake.cgroup / "user.slice"), (None, None))
        with self.assertRaisesRegex(ResourceReadError, "outside the configured"):
            self.limits(fake, current_cgroup=Path(fake.tmp.name) / "elsewhere")
        with self.assertRaisesRegex(ResourceReadError, "unavailable"):
            self.limits(fake, current_cgroup=fake.cgroup / "missing")

    def test_unreadable_ancestor_limit_is_an_error_and_finite_limits_are_used(self):
        fake = Fake(self)
        (fake.cgroup / "user.slice/memory.max").mkdir()  # reading a directory raises OSError
        with self.assertRaisesRegex(ResourceReadError, "ancestor memory limit"):
            self.limits(fake)
        (fake.cgroup / "user.slice/memory.max").rmdir()
        (fake.cgroup / "user.slice/memory.max").write_text(str(8 * GIB))
        (fake.cgroup / "user.slice/memory.current").write_text(str(2 * GIB))
        self.assertEqual(self.limits(fake), (8 * GIB, 6 * GIB))
        (fake.cgroup / "user.slice/memory.current").write_text("junk")
        with self.assertRaisesRegex(ResourceReadError, "ancestor memory allowance"):
            self.limits(fake)


class PolicyTests(unittest.TestCase):
    def test_admit_validates_and_grants_the_whole_allocatable_without_a_request(self):
        fake = Fake(self)
        policy = MemoryPolicy(proc_dir=fake.proc, cgroup_root=fake.cgroup)
        with self.assertRaisesRegex(ValueError, "positive"):
            policy.admit(0)
        granted, reason = policy.admit(None)
        self.assertEqual(reason, "")
        self.assertGreaterEqual(granted, policy.min_job_bytes)
        self.assertEqual(policy.admit(GIB)[0], GIB)

    def test_unreadable_machine_state_fails_closed(self):
        fake = Fake(self)
        (fake.proc / "meminfo").unlink()
        granted, reason = MemoryPolicy(proc_dir=fake.proc, cgroup_root=fake.cgroup).admit(GIB)
        self.assertIsNone(granted)
        self.assertIn("could not be checked", reason)


class ClassifyGapTests(unittest.TestCase):
    def test_cargo_option_forms(self):
        self.assertTrue(autorun.classify("cargo", ["--", "build"]))
        self.assertFalse(autorun.classify("cargo", ["--color=", "build"]))
        self.assertFalse(autorun.classify("cargo", ["--manifest-path"]))

    def test_python_dangling_option_value(self):
        self.assertFalse(autorun.classify("python3", ["-W"]))

    def test_make_option_forms(self):
        for argv in (["--", "all"], ["-B", "all"], ["-Cdir", "all"], ["-j4", "all"], ["-j", "4", "all"], ["-C", "dir", "all"]):
            with self.subTest(argv):
                self.assertTrue(autorun.classify("make", argv), argv)
        for argv in (["-C"], ["-f", "-"], ["-j=x", "all"], ["--bogus", "all"]):
            with self.subTest(argv):
                self.assertFalse(autorun.classify("make", argv), argv)

    def test_entrypoint_validation(self):
        self.assertEqual(autorun.validate_entrypoints(None), [])
        for bad in ("x", [1], [{"script": "a/b", "args": []}], [{"script": "a", "args": "x"}], [{"script": "a"}],
                    [{"script": "a", "args": []}] * 65):
            with self.subTest(str(bad)[:30]), self.assertRaises(ValueError):
                autorun.validate_entrypoints(bad)

    def test_tool_lookup_skips_unusable_path_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "good"
            good.mkdir()
            tool = good / "mytool"
            tool.write_text("#!/bin/sh\n")
            tool.chmod(0o755)
            bad = Path(tmp) / "bad"
            bad.mkdir()
            real = Path.resolve

            def resolve(self, *args, **kwargs):
                if self.name == "bad":
                    raise OSError("loop")
                return real(self, *args, **kwargs)
            env = {"PATH": os.pathsep.join([str(bad), str(good)])}
            with mock.patch.object(Path, "resolve", resolve):
                self.assertEqual(autorun.resolve_real_tool("mytool", Path(tmp) / "shims", env), str(tool))
            with self.assertRaisesRegex(ValueError, "NUL"):
                autorun.resolve_real_tool("mytool", Path(tmp) / "shims", {"PATH": "a\0b"})


if __name__ == "__main__":
    unittest.main()
