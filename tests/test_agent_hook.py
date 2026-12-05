import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from devqueue import agent_hook, agents, outside

ROOT = Path(__file__).resolve().parents[1]
RULES = json.loads((ROOT / "examples/auto-rules.json").read_text())["rules"]
SHIM = "/shims"


class Env:
    """A PATH with a real shim dir containing python3/npm so _shim_effective can see it."""
    def __init__(self, test):
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        self.shims = Path(self.tmp.name) / "shims"
        self.venv = Path(self.tmp.name) / "venv/bin"
        for directory in (self.shims, self.venv):
            directory.mkdir(parents=True)
            for tool in ("python3", "npm", "vitest"):
                (directory / tool).write_text("#!/bin/sh\n")
                (directory / tool).chmod(0o755)
        self.config = {"enabled": True, "shim_dir": str(self.shims), "rules": RULES}

    def path(self, *first):
        return os.pathsep.join([*map(str, first), str(self.shims), "/usr/bin", "/bin"])


class EvaluateTests(unittest.TestCase):
    def setUp(self):
        self.env = Env(self)

    def verdict(self, command, path=None):
        return agent_hook.evaluate(command, self.env.config, {"PATH": path or self.env.path()})

    def test_shimmed_tools_are_left_to_the_shim(self):
        self.assertIsNone(self.verdict("python3 -m unittest tests.x"))
        self.assertIsNone(self.verdict("npm run type-check"))

    def test_virtualenv_ahead_of_the_shim_bypasses_it(self):
        found = self.verdict("python3 -m unittest tests.x", self.env.path(self.env.venv))
        self.assertIn("no DevQueue shim", found.why)

    def test_path_qualified_tools_bypass_the_shim(self):
        found = self.verdict(f"{self.env.venv}/python3 -m unittest tests.x")
        self.assertIn("by path", found.why)
        self.assertIsNotNone(self.verdict("FOO=1 ./node_modules/.bin/vitest run"))

    def test_gate_scripts_and_fan_out_are_caught(self):
        self.assertIsNotNone(self.verdict("cd /r && bash scripts/dev-task.sh gate-fast"))
        self.assertIsNotNone(self.verdict("./scripts/vitest-ci.sh --coverage"))
        self.assertIsNotNone(self.verdict(
            "xargs -r -P 20 -n 1 bash -o pipefail -c 'if [ -n \"$X\" ]; then python3 -m coverage run -m unittest \"$1\"; "
            f"else {self.env.venv}/python3 -m unittest \"$1\"; fi'"))
        self.assertIsNotNone(self.verdict("bash -lc 'bash scripts/dev-task.sh gate'"))

    def test_light_and_managed_commands_pass(self):
        for command in ("ls -la && git status", "bash scripts/dev-task.sh status", "npm run dev",
                        "git commit -m 'a && bash scripts/dev-task.sh gate'",
                        "echo 'bash scripts/dev-task.sh gate'",
                        "devq run -- bash scripts/dev-task.sh gate",
                        "FOO=1 devq run --memory 4G -- bash scripts/dev-task.sh gate"):
            with self.subTest(command):
                self.assertIsNone(self.verdict(command))

    def test_custom_entrypoints_from_config(self):
        self.env.config["entrypoints"] = [{"script": "make-all.sh", "args": []}]
        self.assertIsNotNone(self.verdict("bash tools/make-all.sh"))

    def test_disabled_config_and_parse_errors_fail_open(self):
        self.assertIsNone(agent_hook.evaluate("bash scripts/dev-task.sh gate", None))
        self.assertIsNone(agent_hook.evaluate("bash scripts/dev-task.sh gate", {"enabled": False}))
        self.assertIsNone(self.verdict("echo 'unbalanced"))
        self.env.config["agent_hook"] = False
        self.assertIsNone(self.verdict("bash scripts/dev-task.sh gate"))


class HookProtocolTests(unittest.TestCase):
    def setUp(self):
        self.env = Env(self)

    def run_hook(self, stdin_text):
        out = io.StringIO()
        with mock.patch.object(agent_hook.integration, "load_auto_config", return_value=self.env.config), \
                mock.patch.dict(os.environ, {"PATH": self.env.path()}):
            code = agent_hook.main(io.StringIO(stdin_text), out)
        return code, out.getvalue()

    def test_deny_has_exactly_the_three_fields_codex_accepts(self):
        payload = {"tool_name": "Bash", "tool_input": {"command": "bash scripts/dev-task.sh gate"}}
        code, text = self.run_hook(json.dumps(payload))
        self.assertEqual(code, 0)
        answer = json.loads(text)
        self.assertEqual(list(answer), ["hookSpecificOutput"])
        body = answer["hookSpecificOutput"]
        self.assertEqual(set(body), {"hookEventName", "permissionDecision", "permissionDecisionReason"})
        self.assertEqual((body["hookEventName"], body["permissionDecision"]), ("PreToolUse", "deny"))
        self.assertIn("devq run -- bash -c", body["permissionDecisionReason"])

    def test_allowed_commands_and_garbage_input_produce_no_output_and_exit_zero(self):
        for stdin_text in (json.dumps({"tool_input": {"command": "ls"}}), "not json", "", "[]",
                           json.dumps({"tool_input": {"command": 5}}), json.dumps({"tool_input": None})):
            with self.subTest(stdin_text):
                self.assertEqual(self.run_hook(stdin_text), (0, ""))


class AgentRegistrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        (self.home / ".claude").mkdir()
        (self.home / ".codex").mkdir()
        (self.home / ".codex-2").mkdir()
        (self.home / ".codex-extra").mkdir()  # not an account home: must be ignored
        self.launcher, self.state = Path("/x/bin/devq"), Path("/x/state")

    def read(self, relative):
        return json.loads((self.home / relative).read_text())

    def test_enable_merges_without_losing_existing_settings_and_is_idempotent(self):
        existing = {"theme": "dark", "hooks": {"PreToolUse": [{"matcher": "Edit", "hooks": [{"type": "command", "command": "mine"}]}],
                                               "Stop": [{"hooks": [{"type": "command", "command": "stop"}]}]}}
        (self.home / ".claude/settings.json").write_text(json.dumps(existing))
        agents.enable(self.home, self.launcher, self.state)
        agents.enable(self.home, self.launcher, self.state)
        data = self.read(".claude/settings.json")
        self.assertEqual(data["theme"], "dark")
        self.assertEqual(data["hooks"]["Stop"], existing["hooks"]["Stop"])
        groups = data["hooks"]["PreToolUse"]
        self.assertEqual(groups[0], existing["hooks"]["PreToolUse"][0])
        self.assertEqual(sum(1 for g in groups if agents._ours(g)), 1)
        self.assertTrue((self.home / ".claude/settings.json.devq-backup").exists())
        for name in (".codex", ".codex-2"):
            entry = self.read(f"{name}/hooks.json")["hooks"]["PreToolUse"][0]
            self.assertEqual(entry["matcher"], "^Bash$")
            self.assertEqual(entry["hooks"][0]["statusMessage"], "devq queue guard")
        self.assertFalse((self.home / ".codex-extra/hooks.json").exists())

    def test_disable_removes_only_our_entries(self):
        original = {"hooks": {"PreToolUse": [{"matcher": "Edit", "hooks": [{"type": "command", "command": "mine"}]}]}}
        (self.home / ".claude/settings.json").write_text(json.dumps(original))
        agents.enable(self.home, self.launcher, self.state)
        agents.disable(self.home)
        self.assertEqual(self.read(".claude/settings.json"), original)
        self.assertEqual(self.read(".codex/hooks.json"), {})
        self.assertFalse(any(item["installed"] for item in agents.status(self.home)))

    def test_hook_command_can_never_exit_with_the_blocking_code(self):
        import subprocess
        blocker = self.home / "exit2"
        blocker.write_text("#!/bin/sh\nexit 2\n")
        blocker.chmod(0o755)
        for launcher in (Path("/nonexistent/devq"), Path("/bin/false"), blocker):
            result = subprocess.run(["sh", "-c", agents.hook_command(launcher, self.state)],
                                    input="{}", capture_output=True, text=True, timeout=20)
            self.assertEqual((result.returncode, result.stdout), (0, ""), launcher)

    def test_status_reports_registration(self):
        self.assertFalse(any(item["installed"] for item in agents.status(self.home)))
        agents.enable(self.home, self.launcher, self.state)
        self.assertTrue(all(item["installed"] for item in agents.status(self.home)))

    def test_refuses_symlinks_and_invalid_json_without_writing(self):
        real = self.home / "elsewhere.json"
        real.write_text("{}")
        (self.home / ".claude/settings.json").symlink_to(real)
        with self.assertRaises(ValueError):
            agents.enable(self.home, self.launcher, self.state)
        self.assertEqual(real.read_text(), "{}")
        (self.home / ".claude/settings.json").unlink()
        (self.home / ".claude/settings.json").write_text("{broken")
        with self.assertRaises(ValueError):
            agents.enable(self.home, self.launcher, self.state)
        self.assertEqual((self.home / ".claude/settings.json").read_text(), "{broken")


class OutsideTests(unittest.TestCase):
    def test_sample_separates_queue_cgroups_from_the_rest(self):
        def snap(ticks_outside, ticks_inside):
            return {
                1: (ticks_outside, "0::/init.scope", "python3", "python3 -m unittest", 2**20),
                2: (ticks_inside, "0::/user.slice/devqueue.slice/job", "node", "node x", 2**20),
            }
        hz = outside.HZ
        with mock.patch.object(outside, "_snapshot", side_effect=[snap(0, 0), snap(hz, hz)]), \
                mock.patch.object(outside.time, "sleep"), \
                mock.patch.object(outside.time, "monotonic", side_effect=[0.0, 1.0]):
            data = outside.sample(1.0, 30.0)
        self.assertEqual(data["outside_cpu_percent"], 100.0)
        self.assertEqual(data["inside_cpu_percent"], 100.0)
        self.assertEqual([g["name"] for g in data["groups"]], ["python3"])
        self.assertIn("outside the queue", outside.summary_line(data))


if __name__ == "__main__":
    unittest.main()
