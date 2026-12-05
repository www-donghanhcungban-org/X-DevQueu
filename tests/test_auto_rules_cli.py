"""devq auto rule: edit literal rules/entrypoints under the integration lock and keep shims in sync."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from devqueue import auto_cli, autorun, integration

ROOT = Path(__file__).resolve().parents[1]


class RuleCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.launcher = root / "devq"
        self.launcher.write_text("#!/bin/sh\nexit 0\n")
        self.launcher.chmod(0o755)
        self.rc = root / "bashrc"
        self.rc.write_text("# rc\n")
        self.state = root / "state"
        patcher = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(root / "config"), "HOME": str(root)})
        patcher.start()
        self.addCleanup(patcher.stop)
        integration.enable(self.launcher, self.state, self.rc)

    def run_cli(self, *argv):
        parser = __import__("argparse").ArgumentParser()
        sub = parser.add_subparsers(dest="auto_action")
        auto_cli.add_parser(sub)
        ns = parser.parse_args(["auto", *argv])
        with mock.patch("builtins.print"):
            return auto_cli.rule_command(self.state, ns)

    def rules(self):
        return integration.load_auto_config()["rules"]

    def shim(self, tool):
        return integration.auto_config_path().parent / "auto/bin" / tool

    def test_add_creates_rule_and_shim_and_is_idempotent(self):
        self.assertFalse(self.shim("gradle").exists())
        self.run_cli("rule", "add", "gradle", "build")
        self.run_cli("rule", "add", "gradle", "build")
        self.assertEqual(self.rules().count({"tool": "gradle", "args": ["build"]}), 1)
        self.assertTrue(self.shim("gradle").exists())
        self.assertTrue(autorun.classify("gradle", ["build", "-x", "test"], self.rules()))

    def test_remove_drops_only_the_exact_registration(self):
        self.run_cli("rule", "add", "gradle", "build")
        self.run_cli("rule", "add", "gradle", "test")
        self.run_cli("rule", "remove", "gradle", "build")
        self.assertEqual(self.rules(), [{"tool": "gradle", "args": ["test"]}])
        self.run_cli("rule", "remove", "gradle", "nothing")  # missing: no-op, no error
        self.assertEqual(len(self.rules()), 1)

    def test_dash_prefixed_arguments_need_double_dash(self):
        self.run_cli("rule", "add", "--", "rollup", "-c")
        self.assertIn({"tool": "rollup", "args": ["-c"]}, self.rules())

    def test_entrypoints_are_stored_for_the_agent_hook(self):
        self.run_cli("rule", "add", "--entrypoint", "dev-task.sh", "gate")
        config = integration.load_auto_config()
        self.assertEqual(config["entrypoints"], [{"script": "dev-task.sh", "args": ["gate"]}])
        self.run_cli("rule", "remove", "--entrypoint", "dev-task.sh", "gate")
        self.assertNotIn("entrypoints", integration.load_auto_config())

    def test_import_merges_the_shipped_catalog_without_duplicates(self):
        file = ROOT / "examples/auto-rules.json"
        self.run_cli("rule", "import", str(file))
        first = self.rules()
        self.run_cli("rule", "import", str(file))
        self.assertEqual(self.rules(), first)
        self.assertGreater(len(first), 90)
        self.assertTrue(self.shim("bazel").exists())
        self.assertTrue(integration.load_auto_config()["entrypoints"])

    def test_invalid_input_is_rejected_without_changing_the_config(self):
        before = integration.auto_config_path().read_bytes()
        with self.assertRaises(ValueError):
            self.run_cli("rule", "add", "bad name!", "x")
        with self.assertRaises(ValueError):
            self.run_cli("rule", "add", "--entrypoint", "dir/script.sh")
        self.assertEqual(integration.auto_config_path().read_bytes(), before)

    def test_rule_limit_is_enforced(self):
        rules = [{"tool": f"t{i}", "args": []} for i in range(129)]
        with self.assertRaises(ValueError):
            integration.edit_rules(add_rules=rules)

    def test_list_reports_rules(self):
        self.run_cli("rule", "add", "gradle", "build")
        out = []
        parser = __import__("argparse").ArgumentParser()
        sub = parser.add_subparsers(dest="auto_action")
        auto_cli.add_parser(sub)
        with mock.patch("builtins.print", side_effect=lambda *a, **k: out.append(" ".join(map(str, a)))):
            auto_cli.rule_command(self.state, parser.parse_args(["auto", "rule", "list"]))
        self.assertTrue(any(line.startswith("rule        gradle build") for line in out))


if __name__ == "__main__":
    unittest.main()
