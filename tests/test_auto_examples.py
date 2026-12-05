import json
from pathlib import Path
import unittest

from devqueue.autorun import classify, validate_rules

ROOT = Path(__file__).resolve().parents[1]


class AutoRulesExampleTests(unittest.TestCase):
    def setUp(self):
        self.rules = json.loads((ROOT / "examples/auto-rules.json").read_text())["rules"]

    def test_example_rules_are_valid(self):
        self.assertEqual(len(validate_rules(self.rules)), len(self.rules))

    def test_long_running_modes_are_never_registered(self):
        for tool, argv in [("webpack", ["serve"]), ("turbo", ["run", "dev"]), ("mocha", ["--watch"]),
                           ("vite", ["dev"]), ("nx", ["serve", "app"]), ("flutter", ["run"])]:
            self.assertFalse(classify(tool, argv, self.rules), (tool, argv))
        self.assertLessEqual(len(self.rules), 128)

    def test_only_coverage_run_is_heavy_not_report_or_erase(self):
        self.assertTrue(classify("python3", ["-m", "coverage", "run", "-m", "unittest"], self.rules))
        for verb in ("report", "erase", "combine", "html"):
            self.assertFalse(classify("python3", ["-m", "coverage", verb], self.rules), verb)

    def test_catalog_extensions_are_queued(self):
        for tool, argv in [("gradle", ["build"]), ("mvn", ["verify", "-q"]), ("bazel", ["test", "//..."]),
                           ("dotnet", ["test"]), ("turbo", ["run", "build"]), ("tox", ["-e", "py313"]),
                           ("python3", ["-m", "pip", "install", "x"]), ("trivy", ["fs", "."])]:
            self.assertTrue(classify(tool, argv, self.rules), (tool, argv))

    def test_entrypoints_are_declared_for_the_agent_hook(self):
        data = json.loads((ROOT / "examples/auto-rules.json").read_text())
        scripts = {item["script"] for item in data["entrypoints"]}
        self.assertEqual(scripts, {"dev-task.sh", "vitest-ci.sh"})

    def test_heavy_commands_are_queued_and_neighbours_are_not(self):
        for tool, argv in [
            ("python3", ["-m", "unittest", "tests.test_x"]),
            ("python", ["-m", "coverage", "run", "-m", "unittest"]),
            ("npm", ["run", "type-check"]),
            ("next", ["build"]),
            ("docker", ["compose", "build"]),
            ("gitleaks", ["detect"]),
        ]:
            self.assertTrue(classify(tool, argv, self.rules), (tool, argv))
        for tool, argv in [
            ("next", ["dev"]),
            ("prettier", ["--write", "x.ts"]),
            ("docker", ["run", "alpine"]),
        ]:
            self.assertFalse(classify(tool, argv, self.rules), (tool, argv))


if __name__ == "__main__":
    unittest.main()
