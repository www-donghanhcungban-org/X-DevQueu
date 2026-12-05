from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest

from devqueue.autorun import DEFAULT_TOOLS, classify, resolve_real_tool, validate_rules


class CommandClassificationTests(unittest.TestCase):
    def test_default_finite_commands_are_heavy_without_argument_changes(self):
        cases = [
            ("npm", ["test"]), ("npm", ["t", "--", "--runInBand"]),
            ("npm", ["run", "test:unit", "--", "--grep", "name with spaces"]),
            ("npm", ["--prefix", "/code dir", "--workspace=app", "run", "build"]),
            ("npm", ["run", "--workspace", "app", "typecheck"]),
            ("pnpm", ["--filter", "./packages/*", "-r", "run", "test"]),
            ("pnpm", ["-C/code", "build:production"]),
            ("yarn", ["--cwd", "/code", "run", "lint"]),
            ("yarn", ["workspace", "web", "run", "build"]),
            ("pytest", ["-q", "tests/test_a.py"]), ("py.test", []),
            ("python3", ["-B", "-W", "ignore", "-m", "pytest", "-q"]),
            ("python", ["-Xdev", "-mpytest", "tests"]),
            ("cargo", ["+nightly", "--color", "always", "test", "--", "--nocapture"]),
            ("cargo", ["--config", "build.jobs=2", "clippy"]),
            ("go", ["-C", "project", "test", "./..."]),
            ("make", []), ("make", ["-j", "4", "test"]),
            ("make", ["test", "-C", "project", "CFLAGS=-O2"]),
            ("make", ["-j", "build", "clean"]),
            ("cmake", ["--build", "build dir", "--parallel", "4"]),
            ("ctest", ["--output-on-failure"]), ("jest", ["-w", "2"]),
            ("vitest", ["--config", "vitest.config.ts", "run"]),
            ("vitest", ["--run"]), ("tsc", ["--build"]),
            ("eslint", ["src"]), ("ruff", ["--config", "ruff.toml", "check", "."]),
            ("mypy", ["src"]), ("pre-commit", ["run", "--all-files"]),
            ("lint-staged", ["--concurrent", "2"]),
        ]
        for tool, args in cases:
            with self.subTest(tool=tool, args=args):
                original = list(args)
                self.assertTrue(classify(tool, args))
                self.assertEqual(args, original)

    def test_watch_interactive_and_stdin_commands_stay_common(self):
        cases = [
            ("npm", ["run", "dev"]), ("npm", ["run", "test:watch"]),
            ("pnpm", ["build:watch"]), ("yarn", ["serve"]),
            ("npm", ["test", "--", "--watch"]), ("jest", ["--watchAll"]),
            ("vitest", []), ("vitest", ["watch"]), ("vitest", ["run", "--watch"]),
            ("vitest", ["run", "-w"]), ("vitest", ["run", "--ui"]),
            ("yarn", ["--inspect-brk", "run", "test"]),
            ("tsc", ["-w"]), ("pytest", ["--pdb"]),
            ("python3", ["-m", "pytest", "--trace"]),
            ("python", ["-i", "-m", "pytest"]),
            ("npm", ["login"]), ("npm", ["init"]),
            ("eslint", ["--init"]), ("eslint", ["--inspect-config"]),
            ("eslint", ["--stdin", "--stdin-filename", "file.js"]),
            ("ruff", ["check", "-"]), ("make", ["-f", "-", "test"]),
            ("make", ["build", "serve"]), ("cargo", ["watch", "-x", "test"]),
        ]
        for tool, args in cases:
            with self.subTest(tool=tool, args=args):
                self.assertFalse(classify(tool, args))
        self.assertTrue(classify("npm", ["test", "--", "--watch=false"]))

    def test_prefix_option_values_cannot_be_mistaken_for_tasks(self):
        cases = [
            ("npm", ["--prefix", "test"]), ("npm", ["--workspace", "build"]),
            ("npm", ["--unknown-option", "test", "run", "build"]),
            ("pnpm", ["--filter", "build"]), ("yarn", ["--cwd", "test"]),
            ("go", ["-C", "test"]), ("cargo", ["--config", "build"]),
            ("ruff", ["--config", "check"]),
            ("python3", ["-c", "print('test')"]),
            ("python3", ["pytest", "test.py"]),
            ("cmake", ["-DNAME=--build", "src"]),
            ("make", ["--unknown-option", "test"]),
        ]
        for tool, args in cases:
            with self.subTest(tool=tool, args=args):
                self.assertFalse(classify(tool, args))

    def test_unregistered_or_informational_commands_stay_common(self):
        cases = [
            ("git", ["commit", "-m", "message"]), ("git", ["status"]),
            ("python3", ["-m", "http.server"]), ("python", []),
            ("npm", ["install"]), ("npm", ["run"]), ("npm", ["run", "custom"]),
            ("cargo", ["run"]), ("go", ["run", "."]),
            ("make", ["clean"]), ("make", ["-n", "build"]),
            ("pre-commit", ["install"]), ("ruff", ["format"]),
            ("tsc", ["--init"]), ("tsc", ["-v"]),
            ("pytest", ["-V"]), ("mypy", ["-V"]),
        ]
        cases.extend((tool, ["--help"]) for tool in DEFAULT_TOOLS)
        cases.extend((tool, ["--version"]) for tool in DEFAULT_TOOLS)
        for tool, args in cases:
            with self.subTest(tool=tool, args=args):
                self.assertFalse(classify(tool, args))
        self.assertNotIn("git", DEFAULT_TOOLS)

    def test_explicit_rules_match_literal_prefixes_and_override_defaults(self):
        rules = [
            {"tool": "npm", "args": ["run", "custom heavy"]},
            {"tool": "custom-tool", "args": []},
            {"tool": "npm", "args": ["run", "test:watch"]},
            {"tool": "git", "args": ["gc"]},
        ]
        self.assertTrue(classify("npm", ["run", "custom heavy", "--", "$NAME;literal"], rules))
        self.assertFalse(classify("npm", ["run", "custom", "heavy"], rules))
        self.assertFalse(classify("npm", ["--silent", "run", "custom heavy"], rules))
        self.assertTrue(classify("custom-tool", ["anything"], rules))
        self.assertTrue(classify("npm", ["run", "test:watch"], rules))
        self.assertTrue(classify("git", ["gc"], rules))
        self.assertFalse(classify("git", ["commit"], rules))
        copied = validate_rules(rules)
        copied[0]["args"].append("changed")
        self.assertEqual(rules[0]["args"], ["run", "custom heavy"])

    def test_malformed_registrations_fail_instead_of_becoming_broad_rules(self):
        malformed = [
            "npm test", [{"tool": "npm"}], [{"tool": "npm", "args": "test"}],
            [{"tool": "npm", "args": ["test"], "unknown": True}],
            [{"tool": "../npm", "args": []}], [{"tool": "-npm", "args": []}],
            [{"tool": "1tool", "args": []}], [{"tool": "tool+", "args": []}],
            [{"tool": "two words", "args": []}], [{"tool": "npm", "args": ["bad\0arg"]}],
            [{"tool": "npm", "args": [3]}], [{"tool": "npm", "args": ["x" * 16385]}],
        ]
        for rules in malformed:
            with self.subTest(rules=rules), self.assertRaises(ValueError):
                validate_rules(rules)
        self.assertEqual(validate_rules(None), [])
        with self.assertRaises(ValueError):
            classify("npm", "test")


class ExecutableResolutionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="devq-resolve-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.shims = self.root / "auto/bin"
        self.shims.mkdir(parents=True)

    def executable(self, directory, name="npm"):
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        path.write_text("#!/bin/sh\nexit 0\n")
        path.chmod(0o755)
        return path

    def test_current_virtualenv_or_nvm_precedence_is_preserved(self):
        self.executable(self.shims)
        preferred = self.executable(self.root / "nvm/current/bin")
        self.executable(self.root / "system/bin")
        env = {"PATH": os.pathsep.join(map(str, (self.shims, preferred.parent, self.root / "system/bin"))),
               "TOKEN": "not-to-be-touched"}
        original = dict(env)
        self.assertEqual(resolve_real_tool("npm", self.shims, env), str(preferred))
        self.assertEqual(env, original)

    def test_equivalent_shim_directories_and_shim_target_symlinks_are_skipped(self):
        original_shim = self.executable(self.shims)
        directory_alias = self.root / "shim-alias"
        directory_alias.symlink_to(self.shims, target_is_directory=True)
        other = self.root / "other-bin"
        other.mkdir()
        (other / "npm").symlink_to(original_shim)
        real = self.executable(self.root / "real-bin")
        env = {"PATH": os.pathsep.join(map(str, (directory_alias, other, self.shims, real.parent)))}
        self.assertEqual(resolve_real_tool("npm", self.shims, env), str(real))

    def test_toolchain_symlink_name_is_preserved(self):
        binary = self.executable(self.root / "binaries", "tool-runtime")
        selected = self.root / "active/bin"
        selected.mkdir(parents=True)
        alias = selected / "python3"
        alias.symlink_to(binary)
        self.assertEqual(resolve_real_tool("python3", self.shims, {"PATH": str(selected)}), str(alias))

    def test_hardlinks_and_symlink_loops_cannot_reenter_the_shim(self):
        original_shim = self.executable(self.shims)
        hardlinks = self.root / "hardlinks"
        hardlinks.mkdir()
        (hardlinks / "npm").hardlink_to(original_shim)
        looping = self.root / "loop"
        looping.mkdir()
        (looping / "npm").symlink_to(looping / "npm")
        real = self.executable(self.root / "real-bin")
        env = {"PATH": os.pathsep.join(map(str, (hardlinks, looping, real.parent)))}
        self.assertEqual(resolve_real_tool("npm", self.shims, env), str(real))

    def test_empty_and_relative_path_entries_keep_current_directory_semantics(self):
        real = self.executable(self.root / "current")
        fallback = self.executable(self.root / "fallback")
        self.executable(self.shims)
        previous_cwd = Path.cwd()
        try:
            os.chdir(real.parent)
            for entry in ("", ".", "../current"):
                with self.subTest(entry=entry):
                    env = {"PATH": entry + os.pathsep + str(fallback.parent)}
                    self.assertEqual(resolve_real_tool("npm", self.shims, env), str(real))
            os.chdir(self.shims)
            env = {"PATH": os.pathsep + "." + os.pathsep + str(fallback.parent)}
            self.assertEqual(resolve_real_tool("npm", self.shims, env), str(fallback))
        finally:
            os.chdir(previous_cwd)

    def test_missing_or_nonexecutable_original_is_actionable(self):
        self.executable(self.shims)
        directory = self.root / "real"
        path = self.executable(directory)
        path.chmod(0o644)
        with self.assertRaisesRegex(FileNotFoundError, "original 'npm'.*install or activate"):
            resolve_real_tool("npm", self.shims, {"PATH": str(self.shims) + os.pathsep + str(directory)})
        with self.assertRaises(ValueError):
            resolve_real_tool("../npm", self.shims, {"PATH": str(directory)})


if __name__ == "__main__":
    unittest.main()
