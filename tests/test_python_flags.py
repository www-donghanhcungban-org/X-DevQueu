"""Interpreter flags before -m, and versioned interpreters, must not hide a heavy command from the rules."""
import unittest

from devqueue import agent_hook, autorun

RULES = [{"tool": "python3", "args": ["-m", "unittest"]}]


class PythonFlagTests(unittest.TestCase):
    def test_flags_before_module_still_match(self):
        for args in (["-m", "unittest"], ["-P", "-m", "unittest", "x"], ["-I", "-B", "-m", "unittest"],
                     ["-W", "ignore", "-m", "unittest"], ["-Wignore", "-m", "unittest"],
                     ["-X", "dev", "-m", "unittest"], ["-Xdev", "-m", "unittest"],
                     ["--check-hash-based-pycs=never", "-m", "unittest"]):
            with self.subTest(args):
                self.assertTrue(autorun.classify("python3", args, RULES))

    def test_non_matching_python_commands_stay_light(self):
        for args in (["-P", "-m", "http.server"], ["-P", "script.py"], ["-c", "print(1)"], []):
            with self.subTest(args):
                self.assertFalse(autorun.classify("python3", args, RULES))

    def test_versioned_interpreter_is_the_same_tool(self):
        self.assertTrue(autorun.classify("python3.13", ["-P", "-m", "unittest"], RULES))
        self.assertTrue(autorun.classify("python3", ["-m", "unittest"], [{"tool": "python3.12", "args": ["-m", "unittest"]}]))
        self.assertFalse(autorun.classify("python3.13", ["-m", "http.server"], RULES))

    def test_hook_denies_venv_python_with_flags(self):
        config = {"enabled": True, "shim_dir": "/nonexistent-shims", "rules": RULES}
        for command in ("/p/.venv/bin/python3 -P -m unittest tests.test_merge",
                        ".venv/bin/python3.13 -P -m unittest tests.test_merge"):
            with self.subTest(command):
                verdict = agent_hook.evaluate(command, config, {"PATH": "/usr/bin"})
                self.assertIsNotNone(verdict)


if __name__ == "__main__":
    unittest.main()
