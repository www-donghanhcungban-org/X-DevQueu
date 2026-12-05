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
